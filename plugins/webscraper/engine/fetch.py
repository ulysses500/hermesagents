"""Two-tier fetching: TLS-impersonating HTTP first, Patchright/Chrome fallback."""

from __future__ import annotations

import json
import os
import random
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import urljoin, urlparse

from .config import Settings, profiles_dir, registration_identity
from .security import (
    ScrapeError,
    audit,
    ip_is_blocked,
    rate_limiter,
    redact,
    redact_url,
    resolve_location,
    robots_allowed,
    same_site,
    validate_url,
)

try:  # Optional at import time; declared in plugin.yaml.
    from curl_cffi import requests as cffi_requests
except Exception:  # pragma: no cover - exercised when the dep is absent
    cffi_requests = None

try:
    import httpx
except Exception:  # pragma: no cover
    httpx = None

_HTTP_ALLOWED_TYPES = (
    "text/html",
    "application/xhtml+xml",
    "text/plain",
    "application/xml",
    "text/xml",
    "application/json",
    "application/ld+json",
)
_BLOCK_MARKERS = (
    "just a moment...",
    "just a moment",
    "cf-challenge",
    "attention required! | cloudflare",
    "checking your browser",
    "enable javascript and cookies to continue",
    "unusual traffic",
    "verify you are human",
    "access denied",
    "request blocked",
    "bot detection",
)
_LOCAL_HOST_RE = re.compile(
    r"^(localhost|127\.|10\.|192\.168\.|169\.254\.|0\.0\.0\.0|\[?::1\]?|172\.(1[6-9]|2[0-9]|3[01])\.)",
    re.IGNORECASE,
)


@dataclass
class FetchResult:
    url: str
    final_url: str
    status: int
    headers: dict[str, str]
    text: str
    bytes_read: int
    elapsed_s: float
    engine: str
    content_type: str = ""
    title: str = ""
    blocked: bool = False
    block_reason: str = ""
    redirects: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300 and not self.blocked

    def meta(self) -> dict[str, Any]:
        return {
            "url": redact_url(self.url),
            "finalUrl": redact_url(self.final_url),
            "status": self.status,
            "engine": self.engine,
            "bytes": self.bytes_read,
            "elapsedMs": int(self.elapsed_s * 1000),
            "contentType": self.content_type,
            "blocked": self.blocked,
            "blockReason": self.block_reason,
            "redirects": [redact_url(u) for u in self.redirects],
        }


def chrome_version() -> str:
    """Best-effort installed Chrome major version for a consistent UA."""
    env = os.environ.get("WEBSCRAPER_CHROME_VERSION", "").strip()
    if env:
        return env.split(".")[0]
    plist = Path("/Applications/Google Chrome.app/Contents/Info.plist")
    try:
        import plistlib

        with plist.open("rb") as handle:
            data = plistlib.load(handle)
        return str(data.get("CFBundleShortVersionString", "136")).split(".")[0]
    except Exception:
        return "136"


def browser_user_agent(settings: Settings) -> str:
    if settings.user_agent:
        return settings.user_agent
    version = chrome_version()
    return (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        f"(KHTML, like Gecko) Chrome/{version}.0.0.0 Safari/537.36"
    )


def browser_headers(settings: Settings, url: str, referer: str = "") -> dict[str, str]:
    version = chrome_version()
    headers = {
        "User-Agent": browser_user_agent(settings),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Accept-Encoding": "gzip, deflate, br",
        "Upgrade-Insecure-Requests": "1",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "same-origin" if referer else "none",
        "Sec-Fetch-User": "?1",
        "sec-ch-ua": f'"Chromium";v="{version}", "Google Chrome";v="{version}", "Not?A_Brand";v="99"',
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": '"macOS"',
    }
    if referer:
        headers["Referer"] = referer
    return headers


def _charset(content_type: str, raw: bytes) -> str:
    match = re.search(r"charset=([\w-]+)", content_type or "", re.IGNORECASE)
    if match:
        return match.group(1).strip().strip('"').lower()
    head = raw[:2048].decode("ascii", errors="ignore")
    match = re.search(r"<meta[^>]+charset=[\"']?([\w-]+)", head, re.IGNORECASE)
    if match:
        return match.group(1).strip().lower()
    return "utf-8"


def decode_body(raw: bytes, content_type: str) -> str:
    charset = _charset(content_type, raw)
    for candidate in (charset, "utf-8", "latin-1"):
        try:
            return raw.decode(candidate, errors="replace")
        except LookupError:
            continue
    return raw.decode("utf-8", errors="replace")


def _looks_blocked(status: int, text: str) -> tuple[bool, str]:
    if status in (401, 403, 429, 503):
        return True, f"HTTP {status}"
    head = (text or "")[:120000].lower()
    for marker in _BLOCK_MARKERS:
        if marker in head:
            # Avoid false positives from scripts discussing captchas on ordinary pages.
            if marker in ("access denied", "request blocked") and len(head) > 50000:
                continue
            return True, f"Page looks blocked ({marker})"
    return False, ""


def looks_like_js_shell(text: str) -> bool:
    if not text:
        return True
    body = re.sub(r"(?is)<(script|style|noscript|template)[^>]*>.*?</\1>", " ", text)
    body = re.sub(r"(?is)<!--.*?-->", " ", body)
    words = re.sub(r"<[^>]+>", " ", body)
    words = re.sub(r"\s+", " ", words).strip()
    word_count = len(words.split())
    scripts = len(re.findall(r"(?i)<script\b", text))
    if word_count < 60 and scripts >= 2:
        return True
    if word_count < 250 and scripts >= 4:
        return True
    if word_count < 200 and re.search(r'(?i)id=["\'](?:root|app|__next|__nuxt)["\']', text):
        return True
    return False


def fetch_http(
    url: str,
    settings: Settings,
    *,
    headers: dict[str, str] | None = None,
    timeout_s: float | None = None,
    skip_robots: bool = False,
    referer: str = "",
    should_cancel: Callable[[], bool] | None = None,
) -> FetchResult:
    """Fetch a URL with a browser-grade TLS fingerprint and manual redirect checks."""
    started = time.monotonic()
    current = validate_url(url, settings)
    if not skip_robots and settings.respect_robots:
        decision = robots_allowed(current, settings, should_cancel)
        if not decision.allowed:
            raise ScrapeError(decision.reason, "robots_blocked", 403)

    host = urlparse(current).hostname or ""
    rate_limiter(settings).acquire(host, should_cancel)
    timeout = timeout_s or settings.timeout_s
    redirects: list[str] = []
    request_headers = dict(headers or browser_headers(settings, current, referer))

    for _hop in range(settings.max_redirects + 1):
        if should_cancel and should_cancel():
            raise ScrapeError("Scrape cancelled.", "cancelled", 499)
        status, response_headers, body, final_url, primary_ip = _request_once(
            current,
            settings,
            request_headers,
            timeout,
            should_cancel,
        )
        if primary_ip and not settings.allow_private and ip_is_blocked(primary_ip):
            audit(
                {
                    "event": "ssrf_block",
                    "url": redact_url(current),
                    "ip": primary_ip,
                    "reason": "connected to a non-public address",
                }
            )
            raise ScrapeError(
                "The connection resolved to a local, private, or reserved address and was rejected.",
                "private_host",
                403,
            )

        location = _header(response_headers, "location")
        if status in (301, 302, 303, 307, 308) and location:
            nxt = resolve_location(current, location, settings)
            redirects.append(nxt)
            if len(redirects) > settings.max_redirects:
                raise ScrapeError("Too many redirects.", "too_many_redirects", 502)
            current = nxt
            request_headers = browser_headers(settings, current, current)
            continue

        content_type = _header(response_headers, "content-type")
        base_type = content_type.split(";", 1)[0].strip().lower()
        if base_type and not any(base_type == allowed or base_type.startswith(allowed + "+") for allowed in _HTTP_ALLOWED_TYPES):
            raise ScrapeError(
                f"Unsupported content type: {base_type}. This tool scrapes HTML, XML, JSON, and plain text.",
                "unsupported_content_type",
                415,
            )

        text = decode_body(body, content_type)
        blocked, reason = _looks_blocked(status, text)
        elapsed = time.monotonic() - started
        result = FetchResult(
            url=url,
            final_url=final_url,
            status=status,
            headers={k.lower(): v for k, v in response_headers.items()},
            text=text,
            bytes_read=len(body),
            elapsed_s=elapsed,
            engine="curl_cffi" if cffi_requests is not None else "httpx",
            content_type=content_type,
            blocked=blocked,
            block_reason=reason,
            redirects=redirects,
        )
        audit(
            {
                "event": "fetch",
                "url": redact_url(url),
                "final": redact_url(final_url),
                "status": status,
                "engine": result.engine,
                "bytes": result.bytes_read,
                "blocked": blocked,
                "ip": primary_ip or "",
            }
        )
        return result

    raise ScrapeError("Too many redirects.", "too_many_redirects", 502)


def _header(headers: Any, name: str) -> str:
    try:
        for key, value in headers.items():
            if key.lower() == name.lower():
                return value
    except Exception:
        pass
    try:
        return headers.get(name) or headers.get(name.title()) or ""
    except Exception:
        return ""


def _request_once(
    url: str,
    settings: Settings,
    headers: dict[str, str],
    timeout: float,
    should_cancel: Callable[[], bool] | None,
) -> tuple[int, Any, bytes, str, str]:
    if cffi_requests is not None:
        session_kwargs: dict[str, Any] = {"impersonate": "chrome", "timeout": timeout}
        if settings.proxy:
            session_kwargs["proxies"] = {"http": settings.proxy, "https": settings.proxy}
        session = cffi_requests.Session(**session_kwargs)
        try:
            response = session.get(
                url,
                headers=headers,
                allow_redirects=False,
                timeout=timeout,
                stream=True,
            )
            body = _read_limited_cffi(response, settings.max_bytes, should_cancel)
            return (
                int(response.status_code),
                response.headers,
                body,
                str(response.url or url),
                str(getattr(response, "primary_ip", "") or ""),
            )
        except ScrapeError:
            raise
        except Exception as exc:
            raise ScrapeError(f"HTTP fetch failed: {_clean_exc(exc)}", "fetch_failed", 502) from exc
        finally:
            try:
                session.close()
            except Exception:
                pass

    if httpx is None:
        raise ScrapeError(
            "No HTTP client available. Install curl_cffi or httpx in the Hermes environment.",
            "missing_dependency",
            500,
        )
    client_kwargs: dict[str, Any] = {"timeout": timeout, "follow_redirects": False}
    if settings.proxy:
        client_kwargs["proxy"] = settings.proxy
    try:
        with httpx.Client(**client_kwargs) as client:
            with client.stream("GET", url, headers=headers) as response:
                body = _read_limited_httpx(response, settings.max_bytes, should_cancel)
                return (
                    int(response.status_code),
                    response.headers,
                    body,
                    str(response.url),
                    "",
                )
    except ScrapeError:
        raise
    except Exception as exc:
        raise ScrapeError(f"HTTP fetch failed: {_clean_exc(exc)}", "fetch_failed", 502) from exc


def _read_limited_cffi(response: Any, limit: int, should_cancel) -> bytes:
    chunks: list[bytes] = []
    total = 0
    try:
        iterator = response.iter_content()
    except Exception:
        content = getattr(response, "content", b"") or b""
        return content[:limit]
    for chunk in iterator:
        if should_cancel and should_cancel():
            raise ScrapeError("Scrape cancelled.", "cancelled", 499)
        if not chunk:
            continue
        total += len(chunk)
        if total > limit:
            raise ScrapeError(
                f"Response exceeded the {limit // (1024 * 1024)} MB size cap.",
                "response_too_large",
                413,
            )
        chunks.append(chunk)
    return b"".join(chunks)


def _read_limited_httpx(response: Any, limit: int, should_cancel) -> bytes:
    chunks: list[bytes] = []
    total = 0
    for chunk in response.iter_bytes():
        if should_cancel and should_cancel():
            raise ScrapeError("Scrape cancelled.", "cancelled", 499)
        total += len(chunk)
        if total > limit:
            raise ScrapeError(
                f"Response exceeded the {limit // (1024 * 1024)} MB size cap.",
                "response_too_large",
                413,
            )
        chunks.append(chunk)
    return b"".join(chunks)


def _clean_exc(exc: Exception) -> str:
    text = str(exc).strip() or exc.__class__.__name__
    text = re.sub(r"\s+", " ", redact(text))[:300]
    return text


# --------------------------------------------------------------------------- browser


class _ProfileLock:
    def __init__(self, name: str):
        self.name = name
        self.path = profiles_dir() / f"{name}.lock"
        self.fd: int | None = None

    def acquire(self) -> bool:
        try:
            self.fd = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.write(self.fd, str(os.getpid()).encode())
            return True
        except FileExistsError:
            try:
                if time.time() - self.path.stat().st_mtime > 900:
                    self.path.unlink(missing_ok=True)
                    return self.acquire()
            except Exception:
                pass
            return False
        except Exception:
            return False

    def release(self) -> None:
        if self.fd is not None:
            try:
                os.close(self.fd)
            except Exception:
                pass
            self.fd = None
        try:
            self.path.unlink(missing_ok=True)
        except Exception:
            pass


def _private_browser_host(host: str) -> bool:
    host = (host or "").lower()
    if not host or host in {"localhost", "metadata", "metadata.google.internal"}:
        return True
    if host.endswith((".local", ".internal", ".localhost", ".home.arpa")):
        return True
    return bool(_LOCAL_HOST_RE.match(host))


def _proxy_config(proxy: str) -> dict[str, str] | None:
    if not proxy:
        return None
    parsed = urlparse(proxy if "://" in proxy else "http://" + proxy)
    if not parsed.hostname:
        return None
    server = f"{parsed.scheme or 'http'}://{parsed.hostname}"
    if parsed.port:
        server += f":{parsed.port}"
    config = {"server": server}
    if parsed.username:
        config["username"] = parsed.username
    if parsed.password:
        config["password"] = parsed.password
    return config


def fetch_browser(
    url: str,
    settings: Settings,
    *,
    wait_ms: int | None = None,
    referer: str = "",
    should_cancel: Callable[[], bool] | None = None,
) -> FetchResult:
    """Render a page in Patchright/Chrome with a persistent local profile."""
    started = time.monotonic()
    target = validate_url(url, settings)
    if settings.respect_robots:
        decision = robots_allowed(target, settings, should_cancel)
        if not decision.allowed:
            raise ScrapeError(decision.reason, "robots_blocked", 403)
    rate_limiter(settings).acquire(urlparse(target).hostname or "", should_cancel)

    try:
        from patchright.sync_api import sync_playwright
    except Exception as exc:
        raise ScrapeError(
            "The browser tier needs Patchright. Install it with: uv pip install patchright",
            "missing_dependency",
            500,
        ) from exc

    lock = _ProfileLock(settings.browser_profile)
    owned_lock = lock.acquire()
    if owned_lock:
        profile_dir = profiles_dir() / settings.browser_profile
    else:
        profile_dir = profiles_dir() / f"ephemeral-{os.getpid()}-{int(time.time() * 1000) % 100000}"
    profile_dir.mkdir(parents=True, exist_ok=True)

    blocked_requests = {"count": 0}
    wait = settings.browser_wait_ms if wait_ms is None else max(0, wait_ms)

    try:
        with sync_playwright() as playwright:
            launch_kwargs: dict[str, Any] = {
                "channel": "chrome",
                "headless": settings.browser_headless,
                "user_data_dir": str(profile_dir),
                "user_agent": browser_user_agent(settings),
                "locale": "en-US",
                "timezone_id": "America/New_York",
                "viewport": {"width": 1440, "height": 900},
                "screen": {"width": 1440, "height": 900},
                "args": [
                    "--disable-blink-features=AutomationControlled",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--disable-dev-shm-usage",
                ],
                "ignore_https_errors": False,
            }
            proxy = _proxy_config(settings.proxy)
            if proxy:
                launch_kwargs["proxy"] = proxy
            context = playwright.chromium.launch_persistent_context(**launch_kwargs)

            def route_handler(route: Any, request: Any) -> None:
                try:
                    req_url = request.url
                    parsed = urlparse(req_url)
                    if parsed.scheme not in {"http", "https", "data", "blob", "about"}:
                        blocked_requests["count"] += 1
                        route.abort()
                        return
                    if parsed.scheme in {"http", "https"} and _private_browser_host(parsed.hostname or ""):
                        blocked_requests["count"] += 1
                        route.abort()
                        return
                    if not settings.browser_load_assets and request.resource_type in {
                        "image",
                        "media",
                        "font",
                    }:
                        route.abort()
                        return
                    route.continue_()
                except Exception:
                    try:
                        route.continue_()
                    except Exception:
                        pass

            context.route("**/*", route_handler)
            page = context.pages[0] if context.pages else context.new_page()
            context.set_default_timeout(min(45000, int(settings.timeout_s * 1000)))
            response = page.goto(target, wait_until="domcontentloaded", timeout=int(settings.timeout_s * 1000), referer=referer or None)
            if wait:
                page.wait_for_timeout(wait)
            _human_scroll(page, should_cancel)
            status = int(response.status) if response is not None else 0
            text = page.content()
            final_url = page.url or target
            if not settings.allow_private:
                validate_url(final_url, settings)
            title = page.title()
            elapsed = time.monotonic() - started
            blocked, reason = _looks_blocked(status, text)
            result = FetchResult(
                url=url,
                final_url=final_url,
                status=status,
                headers=dict(response.headers) if response is not None else {},
                text=text,
                bytes_read=len(text.encode("utf-8", errors="replace")),
                elapsed_s=elapsed,
                engine="patchright",
                content_type="text/html",
                title=title,
                blocked=blocked,
                block_reason=reason,
            )
            audit(
                {
                    "event": "fetch",
                    "url": redact_url(url),
                    "final": redact_url(final_url),
                    "status": status,
                    "engine": "patchright",
                    "bytes": result.bytes_read,
                    "blocked": blocked,
                    "blockedRequests": blocked_requests["count"],
                }
            )
            context.close()
            return result
    except ScrapeError:
        raise
    except Exception as exc:
        raise ScrapeError(f"Browser fetch failed: {_clean_exc(exc)}", "browser_failed", 502) from exc
    finally:
        if owned_lock:
            lock.release()
        else:
            try:
                import shutil

                shutil.rmtree(profile_dir, ignore_errors=True)
            except Exception:
                pass


def _human_scroll(page: Any, should_cancel) -> None:
    try:
        height = page.evaluate("() => Math.max(document.body.scrollHeight, 1200)")
        steps = random.randint(2, 4)
        for step in range(steps):
            if should_cancel and should_cancel():
                return
            delta = max(180, min(900, height // (steps + 1)))
            page.mouse.wheel(0, delta)
            page.wait_for_timeout(random.randint(120, 320))
        page.evaluate("() => window.scrollTo(0, 0)")
    except Exception:
        pass


def fetch(
    url: str,
    settings: Settings,
    *,
    mode: str | None = None,
    should_cancel: Callable[[], bool] | None = None,
    referer: str = "",
) -> FetchResult:
    """Fetch with the configured strategy, escalating from HTTP to browser."""
    strategy = (mode or settings.browser_mode or "auto").lower()
    if strategy == "browser":
        return fetch_browser(url, settings, referer=referer, should_cancel=should_cancel)

    http_error: ScrapeError | None = None
    if strategy in {"auto", "http"}:
        try:
            result = fetch_http(url, settings, referer=referer, should_cancel=should_cancel)
            if strategy == "http":
                return result
            if result.ok and not looks_like_js_shell(result.text):
                return result
        except ScrapeError as exc:
            http_error = exc
            if strategy == "http" or exc.code in {
                "cancelled",
                "private_host",
                "host_not_allowed",
                "invalid_url",
                "invalid_scheme",
                "invalid_port",
                "robots_blocked",
                "response_too_large",
                "unsupported_content_type",
                "rate_limited",
            }:
                raise

    try:
        return fetch_browser(url, settings, referer=referer, should_cancel=should_cancel)
    except ScrapeError as browser_error:
        if http_error is not None and browser_error.code == "missing_dependency":
            raise http_error
        raise
