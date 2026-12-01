"""Runtime settings, data paths, and secret-scope helpers for the webscraper plugin."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlparse

PLUGIN_ID = "webscraper"
DEFAULT_DATA_DIR = Path.home() / ".hermes" / "state" / PLUGIN_ID
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def _private_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    try:  # Browser profiles and run data are per-user.
        os.chmod(path, 0o700)
    except OSError:
        pass
    return path


def _data_dir() -> Path:
    override = os.environ.get("WEBSCRAPER_DATA_DIR", "").strip()
    if override:
        root = Path(override).expanduser()
    else:
        root = None
        try:  # Hermes plugin storage follows the active profile.
            from plugins.plugin_storage import plugin_data_dir  # type: ignore

            root = plugin_data_dir(PLUGIN_ID)
        except Exception:
            hermes_home = os.environ.get("HERMES_HOME", "").strip()
            root = (Path(hermes_home) if hermes_home else Path.home() / ".hermes") / "state" / PLUGIN_ID
    return _private_dir(root)


def data_dir() -> Path:
    return _data_dir()


def runs_dir() -> Path:
    return _private_dir(data_dir() / "runs")


def profiles_dir() -> Path:
    return _private_dir(data_dir() / "profiles")


def audit_path() -> Path:
    return data_dir() / "audit.jsonl"


def safe_component(value: str, fallback: str = "run") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", (value or "").strip()).strip(".-")
    return (cleaned or fallback)[:80]


def safe_child(root: Path, name: str, fallback: str = "run") -> Path:
    """A direct child of ``root`` that cannot escape it.

    The name is reduced to a safe component, then the resolved path is checked
    against the resolved root so a pre-existing symlink cannot redirect a write.
    """
    root.mkdir(parents=True, exist_ok=True)
    candidate = root / safe_component(name, fallback)
    try:
        resolved = candidate.resolve()
        anchor = root.resolve()
    except OSError:
        return candidate
    if resolved != anchor and anchor not in resolved.parents:
        raise ValueError(f"Refusing to write outside the plugin data directory: {name!r}")
    return candidate


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on", "y"}


def _env_int(name: str, default: int, lo: int = 0, hi: int = 2**31 - 1) -> int:
    try:
        value = int(os.environ.get(name, ""))
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, value))


def _env_list(name: str) -> list[str]:
    raw = os.environ.get(name, "")
    return [part.strip().lower() for part in raw.split(",") if part.strip()]


def _ctx_value(ctx: Any, key: str, default: Any) -> Any:
    if ctx is None:
        return default
    getter = getattr(ctx, "get_config", None)
    if not callable(getter):
        return default
    try:
        value = getter(key, default=default)
        return default if value is None else value
    except Exception:
        return default


def _as_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "on", "y"}


def _as_list(value: Any) -> list[str]:
    if isinstance(value, str):
        return [part.strip().lower() for part in value.split(",") if part.strip()]
    if isinstance(value, (list, tuple, set)):
        return [str(item).strip().lower() for item in value if str(item).strip()]
    return []


def _as_int(value: Any, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(value)))
    except (TypeError, ValueError):
        return default


@dataclass
class Settings:
    """Effective settings for one scrape."""

    respect_robots: bool = True
    max_pages: int = 10
    max_records: int = 2000
    delay_ms: int = 800
    timeout_s: float = 25.0
    browser_mode: str = "auto"  # auto | http | browser
    browser_headless: bool = True
    max_bytes: int = 8 * 1024 * 1024
    max_redirects: int = 5
    max_concurrency: int = 3
    rate_per_minute: int = 20
    rate_burst: int = 3
    allowed_domains: list[str] = field(default_factory=list)
    blocked_domains: list[str] = field(default_factory=list)
    allow_private: bool = False
    proxy: str = ""
    browser_profile: str = "default"
    browser_load_assets: bool = False
    browser_wait_ms: int = 600
    browser_engine: str = "auto"  # auto | chrome | edge | brave | firefox | chromium | ...
    browser_engine_order: list[str] = field(default_factory=list)
    browser_path: str = ""
    browser_auto_install: bool = False
    impersonate: str = "auto"  # auto | a curl_cffi target such as chrome136
    user_agent: str = ""
    respect_meta_robots: bool = True

    @classmethod
    def from_env(cls, ctx: Any = None) -> "Settings":
        allowed = _as_list(_ctx_value(ctx, "allowed_domains", None)) or _env_list("WEBSCRAPER_ALLOWED_DOMAINS")
        blocked = _as_list(_ctx_value(ctx, "blocked_domains", None)) or _env_list("WEBSCRAPER_BLOCKED_DOMAINS")
        mode = str(_ctx_value(ctx, "browser_mode", "") or os.environ.get("WEBSCRAPER_BROWSER_MODE", "auto")).lower()
        if mode not in {"auto", "http", "browser"}:
            mode = "auto"
        return cls(
            respect_robots=_env_bool("WEBSCRAPER_RESPECT_ROBOTS", _as_bool(_ctx_value(ctx, "respect_robots", True), True)),
            max_pages=_env_int(
                "WEBSCRAPER_MAX_PAGES", _as_int(_ctx_value(ctx, "max_pages", 10), 10, 1, 50), 1, 50
            ),
            max_records=_env_int(
                "WEBSCRAPER_MAX_RECORDS",
                _as_int(_ctx_value(ctx, "max_records", 2000), 2000, 1, 10000),
                1,
                10000,
            ),
            delay_ms=_env_int(
                "WEBSCRAPER_DELAY_MS", _as_int(_ctx_value(ctx, "delay_ms", 800), 800, 0, 60000), 0, 60000
            ),
            timeout_s=float(_env_int("WEBSCRAPER_TIMEOUT_S", 25, 5, 120)),
            browser_mode=mode,
            browser_headless=_env_bool(
                "WEBSCRAPER_BROWSER_HEADLESS", _as_bool(_ctx_value(ctx, "browser_headless", True), True)
            ),
            max_bytes=_env_int("WEBSCRAPER_MAX_BYTES", 8 * 1024 * 1024, 64 * 1024, 64 * 1024 * 1024),
            max_redirects=_env_int("WEBSCRAPER_MAX_REDIRECTS", 5, 0, 10),
            max_concurrency=_env_int("WEBSCRAPER_MAX_CONCURRENCY", 3, 1, 8),
            rate_per_minute=_env_int("WEBSCRAPER_RATE_PER_MIN", 20, 1, 600),
            rate_burst=_env_int("WEBSCRAPER_RATE_BURST", 3, 1, 20),
            allowed_domains=allowed,
            blocked_domains=blocked,
            allow_private=_env_bool("WEBSCRAPER_ALLOW_PRIVATE", False),
            proxy=os.environ.get("WEBSCRAPER_PROXY", "").strip(),
            browser_profile=os.environ.get("WEBSCRAPER_BROWSER_PROFILE", "default").strip() or "default",
            browser_load_assets=_env_bool("WEBSCRAPER_BROWSER_ASSETS", False),
            browser_wait_ms=_env_int("WEBSCRAPER_BROWSER_WAIT_MS", 600, 0, 15000),
            browser_engine=str(
                _ctx_value(ctx, "browser_engine", "") or os.environ.get("WEBSCRAPER_BROWSER_ENGINE", "auto")
            ).strip().lower()
            or "auto",
            browser_engine_order=_as_list(_ctx_value(ctx, "browser_engine_order", None))
            or _env_list("WEBSCRAPER_BROWSER_ORDER"),
            browser_path=os.environ.get("WEBSCRAPER_BROWSER_PATH", "").strip(),
            browser_auto_install=_env_bool(
                "WEBSCRAPER_BROWSER_AUTO_INSTALL", _as_bool(_ctx_value(ctx, "browser_auto_install", False), False)
            ),
            impersonate=str(
                _ctx_value(ctx, "impersonate", "") or os.environ.get("WEBSCRAPER_IMPERSONATE", "auto")
            ).strip()
            or "auto",
            user_agent=os.environ.get("WEBSCRAPER_USER_AGENT", "").strip(),
            respect_meta_robots=_env_bool("WEBSCRAPER_RESPECT_META_ROBOTS", True),
        )

    def host_allowed(self, host: str) -> tuple[bool, str]:
        host = (host or "").lower().rstrip(".")
        if not host:
            return False, "The URL has no host."
        for blocked in self.blocked_domains:
            if host == blocked or host.endswith("." + blocked):
                return False, f"{host} is in the blocked-domains list."
        if self.allowed_domains:
            for allowed in self.allowed_domains:
                if host == allowed or host.endswith("." + allowed):
                    return True, ""
            return False, f"{host} is not in the allowed-domains list."
        return True, ""


def host_of(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower()
    except Exception:
        return ""


def registration_identity() -> str:
    return f"{PLUGIN_ID}/1.0 (+https://hermes-agent.local)"
