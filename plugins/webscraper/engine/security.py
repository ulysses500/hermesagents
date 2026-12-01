"""SSRF protection, rate limiting, robots.txt, audit logging, and redaction."""

from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

from .config import Settings, audit_path, registration_identity


class ScrapeError(Exception):
    """A user-facing scraping failure with a stable code."""

    def __init__(self, message: str, code: str = "scrape_error", status: int = 0):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status

    def as_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.status:
            payload["status"] = self.status
        return payload


_ALLOWED_SCHEMES = {"http", "https"}
_BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
    "metadata",
    "metadata.google.internal",
    "instance-data",
    "kubernetes.default",
    "kubernetes.default.svc",
}
_BLOCKED_SUFFIXES = (
    ".localhost",
    ".local",
    ".localdomain",
    ".internal",
    ".intranet",
    ".corp",
    ".home.arpa",
    ".lan",
    ".test",
    ".invalid",
    ".example",
)
_SECRET_PATTERNS = (
    re.compile(r"(?i)\b(api[_-]?key|access[_-]?token|refresh[_-]?token|password|passwd|secret|session[_-]?id)\b\s*[:=]\s*(\"[^\"]*\"|'[^']*'|[^\s,;]+)"),
    re.compile(r"\b(?:sk|pk|ghp|gho|github_pat|xox[baprs])[-_][A-Za-z0-9_-]{12,}\b"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{12,}\b", re.IGNORECASE),
)
_HEADER_SECRET_RE = re.compile(
    r"(?im)^([ \t]*(?:authorization|proxy-authorization|cookie|set-cookie|x-api-key)[ \t]*[:=][ \t]*).*$"
)

# Names whose values are secrets, so a key pasted into a page cannot be echoed
# back through a result, error, or export.
_SECRET_ENV_NAME = re.compile(
    r"(?i)(?:^|_)(?:API_?KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIALS?|"
    r"PRIVATE_KEY|ACCESS_KEY|CLIENT_SECRET)(?:$|_)"
)
_SECRET_VALUES: list[str] | None = None


def _secret_values() -> list[str]:
    """Environment values that look like credentials, longest first."""
    global _SECRET_VALUES
    if _SECRET_VALUES is None:
        found = set()
        for name, value in os.environ.items():
            if len(value or "") < 8:
                continue
            if _SECRET_ENV_NAME.search(name):
                found.add(value)
        _SECRET_VALUES = sorted(found, key=len, reverse=True)
    return _SECRET_VALUES


def redact(text: Any) -> str:
    """Remove obvious credentials from logs and tool output."""
    if text is None:
        return ""
    value = str(text)
    value = _HEADER_SECRET_RE.sub(lambda m: m.group(1) + "[redacted]", value)
    for pattern in _SECRET_PATTERNS:
        value = pattern.sub(lambda m: (m.group(1) + "=[redacted]") if m.lastindex else "[redacted]", value)
    for secret in _secret_values():
        if secret in value:
            value = value.replace(secret, "[redacted]")
    return value


def redact_url(url: str) -> str:
    try:
        parsed = urlparse(url)
    except Exception:
        return redact(url)
    if parsed.username or parsed.password:
        netloc = parsed.hostname or ""
        if parsed.port:
            netloc += f":{parsed.port}"
        return parsed._replace(netloc=netloc).geturl()
    return url


def _is_blocked_ip(ip: ipaddress._BaseAddress) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return not ip.is_global or ip.is_multicast or ip.is_loopback or ip.is_link_local or ip.is_unspecified


def ip_is_blocked(value: str) -> bool:
    """Public helper for post-connect checks (DNS-rebinding mitigation)."""
    try:
        ip = ipaddress.ip_address(str(value).strip().strip("[]").split("%", 1)[0])
    except ValueError:
        return False
    return _is_blocked_ip(ip)


def validate_url(url: str, settings: Settings) -> str:
    """Validate scheme, host shape, allow/deny lists, and DNS answers.

    Returns the normalized URL. Raises ``ScrapeError`` if the target is unsafe.
    """
    if not isinstance(url, str) or not url.strip():
        raise ScrapeError("A URL is required.", "invalid_url", 400)
    url = url.strip()
    try:
        parsed = urlparse(url)
    except Exception as exc:
        raise ScrapeError(f"Invalid URL: {exc}", "invalid_url", 400) from exc

    if parsed.scheme.lower() not in _ALLOWED_SCHEMES:
        raise ScrapeError("Only http:// and https:// URLs are supported.", "invalid_scheme", 400)
    if parsed.username or parsed.password:
        raise ScrapeError("URLs with embedded credentials are not allowed.", "invalid_url", 400)
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        raise ScrapeError("The URL has no host.", "invalid_url", 400)
    try:
        port = parsed.port
    except ValueError as exc:
        raise ScrapeError("The URL has an invalid port.", "invalid_url", 400) from exc
    if port is not None and not (1 <= port <= 65535):
        raise ScrapeError("The URL has an invalid port.", "invalid_port", 400)

    allowed, reason = settings.host_allowed(host)
    if not allowed:
        raise ScrapeError(reason, "host_not_allowed", 403)

    if not settings.allow_private:
        if host in _BLOCKED_HOSTNAMES or any(host == s.lstrip(".") or host.endswith(s) for s in _BLOCKED_SUFFIXES):
            raise ScrapeError("Local, private, and reserved hostnames are blocked.", "private_host", 403)

        literal = _parse_ip(host)
        if literal is not None:
            if _is_blocked_ip(literal):
                raise ScrapeError("Local and private network addresses are blocked.", "private_host", 403)
        else:
            addresses = _resolve(host, port or (443 if parsed.scheme == "https" else 80))
            if not addresses:
                raise ScrapeError(f"Could not resolve {host}.", "dns_error", 502)
            blocked = [str(ip) for ip in addresses if _is_blocked_ip(ip)]
            if blocked:
                raise ScrapeError(
                    "The host resolves to a local, private, or reserved address and is blocked.",
                    "private_host",
                    403,
                )
    return url


def _parse_ip(host: str):
    try:
        return ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return None


def _resolve(host: str, port: int) -> list[ipaddress._BaseAddress]:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, OSError):
        return []
    addresses = []
    for info in infos:
        raw = info[4][0]
        try:
            addresses.append(ipaddress.ip_address(raw.split("%", 1)[0]))
        except ValueError:
            continue
    return addresses


def resolve_location(base: str, location: str, settings: Settings) -> str:
    """Resolve a redirect target and re-validate it before following."""
    if not location:
        raise ScrapeError("The server returned an empty redirect.", "bad_redirect", 502)
    target = urljoin(base, location.strip())
    target = urlparse(target)._replace(fragment="").geturl()
    return validate_url(target, settings)


def same_site(a: str, b: str) -> bool:
    """True when two URLs share host:port (subdomains count as distinct by default)."""
    pa, pb = urlparse(a), urlparse(b)
    return (pa.hostname or "").lower() == (pb.hostname or "").lower() and (pa.port or None) == (pb.port or None)


class DomainRateLimiter:
    """Thread-safe token bucket per domain."""

    def __init__(self, per_minute: int = 20, burst: int = 3):
        self.rate = max(0.01, per_minute / 60.0)
        self.burst = max(1, burst)
        self._lock = threading.Lock()
        self._buckets: dict[str, tuple[float, float]] = {}

    def acquire(self, host: str, should_cancel=None, max_wait_s: float = 45.0) -> None:
        host = (host or "").lower()
        waited = 0.0
        while True:
            if should_cancel and should_cancel():
                raise ScrapeError("Scrape cancelled.", "cancelled", 499)
            with self._lock:
                tokens, last = self._buckets.get(host, (float(self.burst), time.monotonic()))
                now = time.monotonic()
                tokens = min(float(self.burst), tokens + (now - last) * self.rate)
                if tokens >= 1.0:
                    self._buckets[host] = (tokens - 1.0, now)
                    return
                wait = (1.0 - tokens) / self.rate
                self._buckets[host] = (tokens, now)
            if waited + wait > max_wait_s:
                raise ScrapeError(
                    f"Rate limit for {host} is saturated; try again in {int(wait)}s.",
                    "rate_limited",
                    429,
                )
            if should_cancel:
                end = time.monotonic() + min(wait, 1.0)
                while time.monotonic() < end:
                    if should_cancel():
                        raise ScrapeError("Scrape cancelled.", "cancelled", 499)
                    time.sleep(0.05)
                waited += min(wait, 1.0)
            else:
                time.sleep(min(wait, 1.0))
                waited += min(wait, 1.0)


_RATE_LIMITERS: dict[tuple[int, int], DomainRateLimiter] = {}
_RATE_LOCK = threading.Lock()


def rate_limiter(settings: Settings) -> DomainRateLimiter:
    key = (settings.rate_per_minute, settings.rate_burst)
    with _RATE_LOCK:
        limiter = _RATE_LIMITERS.get(key)
        if limiter is None:
            limiter = DomainRateLimiter(*key)
            _RATE_LIMITERS[key] = limiter
        return limiter


@dataclass
class RobotsDecision:
    allowed: bool
    reason: str = ""


class RobotsCache:
    """Small in-memory robots.txt cache."""

    def __init__(self, ttl_s: int = 3600):
        self.ttl_s = ttl_s
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[float, Any]] = {}

    def allowed(self, url: str, settings: Settings, should_cancel=None) -> RobotsDecision:
        if not settings.respect_robots:
            return RobotsDecision(True)
        parsed = urlparse(url)
        if parsed.scheme not in _ALLOWED_SCHEMES:
            return RobotsDecision(True)
        root = f"{parsed.scheme}://{parsed.netloc}"
        key = root
        with self._lock:
            entry = self._cache.get(key)
            if entry and entry[0] > time.monotonic():
                parser = entry[1]
            else:
                parser = None
        if parser is None:
            parser = self._load(root, settings, should_cancel)
            with self._lock:
                self._cache[key] = (time.monotonic() + self.ttl_s, parser)
        if parser is False:
            return RobotsDecision(True, "robots.txt unavailable; allowed")
        try:
            allowed = parser.can_fetch(registration_identity(), url)
        except Exception:
            allowed = True
        if not allowed:
            return RobotsDecision(False, "Blocked by robots.txt.")
        return RobotsDecision(True)

    def _load(self, root: str, settings: Settings, should_cancel=None):
        robots_url = root + "/robots.txt"
        try:
            # Imported lazily to avoid a config <-> fetch import cycle.
            from .fetch import fetch_http

            result = fetch_http(
                robots_url,
                settings,
                headers={"Accept": "text/plain,*/*;q=0.5"},
                timeout_s=min(8.0, settings.timeout_s),
                skip_robots=True,
                should_cancel=should_cancel,
            )
            if not result.ok or result.status >= 400 or not result.text:
                return False
            from urllib.robotparser import RobotFileParser

            parser = RobotFileParser()
            parser.set_url(robots_url)
            parser.parse(result.text.splitlines())
            return parser
        except Exception:
            return False


_ROBOTS = RobotsCache()


def robots_allowed(url: str, settings: Settings, should_cancel=None) -> RobotsDecision:
    return _ROBOTS.allowed(url, settings, should_cancel)


_AUDIT_LOCK = threading.Lock()


def audit(event: dict[str, Any]) -> None:
    """Append a content-free audit line. Never raises."""
    try:
        record = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "plugin": "webscraper",
            **{k: redact(v) if isinstance(v, str) else v for k, v in event.items()},
        }
        path: Path = audit_path()
        line = json.dumps(record, ensure_ascii=False, default=str)
        with _AUDIT_LOCK:
            with path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
    except Exception:
        pass


def clip(value: Any, limit: int) -> str:
    text = "" if value is None else str(value)
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rstrip() + "…"
