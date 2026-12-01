"""Discovery of installed browsers across macOS, Linux, and Windows.

Detection is filesystem-only (plus a cached ``--version`` probe), so it stays
cheap enough to run on every fetch. Preference order is deterministic:
Chrome, Edge, Brave, Firefox, then the rest of the Chromium family, then the
bundled Chromium build.
"""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from .config import Settings, data_dir
from .profile import family_of, major_of, normalize_version

DEFAULT_ORDER = (
    "chrome",
    "edge",
    "brave",
    "firefox",
    "chromium",
    "vivaldi",
    "opera",
    "opera-gx",
    "arc",
    "yandex",
    "thorium",
    "helium",
    "bundled",
)

_CACHE_TTL_S = 3600
_MEMORY: dict[str, object] = {"ts": 0.0, "items": []}


@dataclass(frozen=True)
class Browser:
    engine: str
    family: str
    name: str
    path: str
    version: str = ""
    major: str = ""
    bundled: bool = False
    usable: bool = True
    reason: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class _Spec:
    engine: str
    name: str
    mac: tuple[str, ...] = ()
    linux: tuple[str, ...] = ()
    windows: tuple[str, ...] = ()


_SPECS: tuple[_Spec, ...] = (
    _Spec(
        "chrome",
        "Google Chrome",
        mac=("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",),
        linux=("google-chrome-stable", "google-chrome", "/opt/google/chrome/chrome"),
        windows=(
            r"Google\Chrome\Application\chrome.exe",
            r"Google\Chrome Beta\Application\chrome.exe",
        ),
    ),
    _Spec(
        "chrome-canary",
        "Google Chrome Canary",
        mac=("/Applications/Google Chrome Canary.app/Contents/MacOS/Google Chrome Canary",),
        linux=(),
        windows=(r"Google\Chrome SxS\Application\chrome.exe",),
    ),
    _Spec(
        "edge",
        "Microsoft Edge",
        mac=("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",),
        linux=("microsoft-edge-stable", "microsoft-edge", "/opt/microsoft/msedge/msedge"),
        windows=(r"Microsoft\Edge\Application\msedge.exe",),
    ),
    _Spec(
        "brave",
        "Brave",
        mac=("/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",),
        linux=("brave-browser", "brave", "/opt/brave.com/brave/brave"),
        windows=(r"BraveSoftware\Brave-Browser\Application\brave.exe",),
    ),
    _Spec(
        "firefox",
        "Mozilla Firefox",
        mac=("/Applications/Firefox.app/Contents/MacOS/firefox",),
        linux=("firefox", "/usr/lib/firefox/firefox", "/snap/bin/firefox"),
        windows=(r"Mozilla Firefox\firefox.exe",),
    ),
    _Spec(
        "chromium",
        "Chromium",
        mac=("/Applications/Chromium.app/Contents/MacOS/Chromium",),
        linux=("chromium", "chromium-browser", "/snap/bin/chromium"),
        windows=(r"Chromium\Application\chrome.exe",),
    ),
    _Spec(
        "vivaldi",
        "Vivaldi",
        mac=("/Applications/Vivaldi.app/Contents/MacOS/Vivaldi",),
        linux=("vivaldi-stable", "vivaldi", "/opt/vivaldi/vivaldi"),
        windows=(r"Vivaldi\Application\vivaldi.exe",),
    ),
    _Spec(
        "opera",
        "Opera",
        mac=(
            "/Applications/Opera.app/Contents/MacOS/Opera",
            "/Applications/Opera GX.app/Contents/MacOS/Opera",
        ),
        linux=("opera", "/usr/lib/x86_64-linux-gnu/opera/opera"),
        windows=(r"Programs\Opera\opera.exe", r"Programs\Opera GX\opera.exe"),
    ),
    _Spec(
        "arc",
        "Arc",
        mac=("/Applications/Arc.app/Contents/MacOS/Arc",),
        linux=(),
        windows=(),
    ),
    _Spec(
        "yandex",
        "Yandex Browser",
        mac=("/Applications/Yandex.app/Contents/MacOS/Yandex",),
        linux=("yandex-browser",),
        windows=(r"Yandex\YandexBrowser\Application\browser.exe",),
    ),
    _Spec(
        "thorium",
        "Thorium",
        mac=("/Applications/Thorium.app/Contents/MacOS/Thorium",),
        linux=("thorium-browser",),
        windows=(),
    ),
    _Spec(
        "helium",
        "Helium",
        mac=("/Applications/Helium.app/Contents/MacOS/Helium",),
        linux=(),
        windows=(),
    ),
)


def _system() -> str:
    name = platform.system().lower()
    if name.startswith("win"):
        return "windows"
    if name == "darwin":
        return "mac"
    return "linux"


def _windows_roots() -> list[Path]:
    roots: list[Path] = []
    for env_name in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        raw = os.environ.get(env_name)
        if raw:
            roots.append(Path(raw))
    return roots


def _resolve(spec: _Spec) -> list[str]:
    """Existing executable paths for one spec, in the platform's order."""
    system = _system()
    found: list[str] = []
    if system == "mac":
        for raw in spec.mac:
            path = Path(raw).expanduser()
            if path.is_file() and os.access(path, os.X_OK):
                found.append(str(path))
    elif system == "windows":
        for root in _windows_roots():
            for relative in spec.windows:
                path = root / relative
                if path.is_file():
                    found.append(str(path))
    else:
        for name in spec.linux:
            if os.path.isabs(name):
                path = Path(name)
                if path.is_file() and os.access(path, os.X_OK):
                    found.append(str(path))
                continue
            located = shutil.which(name)
            if located:
                found.append(located)
    # Deduplicate while preserving order (symlinks can repeat a binary).
    seen: set[str] = set()
    unique: list[str] = []
    for item in found:
        real = os.path.realpath(item)
        if real in seen:
            continue
        seen.add(real)
        unique.append(item)
    return unique


def _version_from_plist(path: str) -> str:
    candidate = Path(path)
    # .../App.app/Contents/MacOS/Binary -> .../App.app/Contents/Info.plist
    plist = candidate.parent.parent / "Info.plist"
    if not plist.is_file():
        return ""
    try:
        import plistlib

        with plist.open("rb") as handle:
            data = plistlib.load(handle)
        return str(data.get("CFBundleShortVersionString", "") or "")
    except Exception:
        return ""


def _probe_version(path: str) -> str:
    plist_version = _version_from_plist(path)
    if plist_version:
        return plist_version
    try:
        completed = subprocess.run(
            [path, "--version"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        output = f"{completed.stdout or ''} {completed.stderr or ''}".strip()
    except Exception:
        return ""
    match = re.search(r"(\d+\.\d+(?:\.\d+)?)", output)
    return match.group(1) if match else ""


def _playwright_cache() -> Path:
    override = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "").strip()
    if override and override != "0":
        return Path(override).expanduser()
    home = Path.home()
    system = platform.system().lower()
    if system == "darwin":
        return home / "Library" / "Caches" / "ms-playwright"
    if system.startswith("win"):
        local = os.environ.get("LOCALAPPDATA") or str(home)
        return Path(local) / "ms-playwright"
    return home / ".cache" / "ms-playwright"


def _bundled_builds(prefix: str) -> list[Path]:
    cache = _playwright_cache()
    try:
        return sorted(cache.glob(f"{prefix}-*"))
    except Exception:
        return []


# Layout of a downloaded Chromium build, by platform. Patchright resolves its
# own pinned revision, which is not necessarily the build that is installed —
# Hermes ships one under PLAYWRIGHT_BROWSERS_PATH for its own browser tool.
_CHROMIUM_EXE_GLOBS = (
    "chrome-linux*/chrome",
    "chrome-linux*/headless_shell",
    "chrome-mac*/Chromium.app/Contents/MacOS/Chromium",
    "chrome-win*/chrome.exe",
)


def _bundled_chromium_executable() -> Path | None:
    """The real binary inside the newest chromium-* build, if one is installed."""
    for build in reversed(_bundled_builds("chromium")):
        for pattern in _CHROMIUM_EXE_GLOBS:
            for exe in sorted(build.glob(pattern)):
                try:
                    if exe.is_file() and os.access(exe, os.X_OK):
                        return exe
                except OSError:
                    continue
    # Headless-shell-only installs live in their own revision directory.
    for build in reversed(_bundled_builds("chromium_headless_shell")):
        for exe in sorted(build.glob("chrome-*/headless_shell")):
            try:
                if exe.is_file() and os.access(exe, os.X_OK):
                    return exe
            except OSError:
                continue
    return None


def firefox_build_available() -> bool:
    return bool(_bundled_builds("firefox"))


def bundled_chromium_available() -> bool:
    return _bundled_chromium_executable() is not None


def _bundled_firefox_version() -> str:
    """Firefox version of Playwright's bundled build, from application.ini."""
    for build in reversed(_bundled_builds("firefox")):
        try:
            for ini in build.rglob("application.ini"):
                text = ini.read_text("utf-8", errors="ignore")
                match = re.search(r"^Version=(\d+(?:\.\d+)+)", text, re.MULTILINE)
                if match:
                    return match.group(1)
        except Exception:
            continue
    return "148.0"


def _bundled_chromium_version() -> str:
    override = os.environ.get("WEBSCRAPER_CHROME_VERSION", "").strip()
    if override:
        return override
    exe = _bundled_chromium_executable()
    if exe is not None:
        probed = normalize_version("chrome", _probe_version(str(exe)))
        if probed:
            return probed
    # Revision numbers (e.g. chromium-1228) are not Chrome versions.
    return "136"


_BROWSER_BASENAME = re.compile(
    r"(?i)^(?:chrome|chromium|google[ -]chrome|chromium-browser|msedge|microsoft[ -]edge|"
    r"brave|brave[ -]browser|firefox|vivaldi|opera|arc|yandex|thorium|helium)(?:\.exe|\.app)?$"
)


def _custom_browser(settings: Settings) -> Browser | None:
    raw = (settings.browser_path or "").strip()
    if not raw:
        return None
    path = Path(raw).expanduser()
    if not path.is_file() or not os.access(path, os.X_OK):
        return None
    # A configured path may only point at a browser. Refusing other executables
    # keeps the setting from becoming a generic "run this binary" switch.
    if not _BROWSER_BASENAME.match(path.name):
        return None
    engine = (settings.browser_engine or "").strip().lower()
    if engine in {"", "auto", "custom"}:
        engine = "firefox" if "firefox" in path.name.lower() else "chrome"
    version = _probe_version(str(path)) or normalize_version(engine, "")
    family = family_of(engine)
    return Browser(
        engine=engine,
        family=family,
        name=path.name,
        path=str(path),
        version=version,
        major=major_of(version) or ("148" if family == "firefox" else "136"),
    )


def _bundled_firefox_browser() -> Browser | None:
    if not firefox_build_available():
        return None
    version = normalize_version("firefox", _bundled_firefox_version())
    return Browser(
        engine="firefox",
        family="firefox",
        name="Playwright Firefox",
        path="",
        version=version,
        major=major_of(version) or "148",
        bundled=True,
    )


def _bundled_chromium_browser() -> Browser | None:
    exe = _bundled_chromium_executable()
    if exe is None:
        return None
    version = _bundled_chromium_version()
    return Browser(
        engine="bundled",
        family="chromium",
        name="Bundled Chromium",
        path=str(exe),
        version=version,
        major=major_of(version) or "136",
        bundled=True,
    )


def _detect_uncached() -> list[Browser]:
    found: list[Browser] = []
    for spec in _SPECS:
        for path in _resolve(spec):
            version = _probe_version(path)
            family = family_of(spec.engine)
            usable = True
            reason = ""
            if family == "firefox":
                # Render tier always uses Playwright's Firefox build, never the
                # system binary, so a system Firefox alone is not usable.
                usable = False
                reason = "Rendered through Playwright's Firefox build; needs playwright install firefox"
            found.append(
                Browser(
                    engine=spec.engine,
                    family=family,
                    name=spec.name,
                    path=path,
                    version=version,
                    major=major_of(version) or ("148" if family == "firefox" else ""),
                    usable=usable,
                    reason=reason,
                )
            )
    bundled_chromium = _bundled_chromium_browser()
    if bundled_chromium is not None:
        found.append(bundled_chromium)
    bundled_firefox = _bundled_firefox_browser()
    if bundled_firefox is not None:
        found.append(bundled_firefox)
    return found


def detect(*, refresh: bool = False) -> list[Browser]:
    """Installed browsers, cached in memory and on disk."""
    now = time.time()
    if not refresh and _MEMORY.get("items") and now - float(_MEMORY.get("ts") or 0) < _CACHE_TTL_S:
        return list(_MEMORY["items"])  # type: ignore[arg-type]

    cache_file = data_dir() / "browsers.json"
    if not refresh:
        try:
            payload = json.loads(cache_file.read_text("utf-8"))
            if now - float(payload.get("ts", 0)) < _CACHE_TTL_S:
                items = [Browser(**item) for item in payload.get("browsers", [])]
                _MEMORY["ts"], _MEMORY["items"] = now, items
                return items
        except Exception:
            pass

    items = _detect_uncached()
    _MEMORY["ts"], _MEMORY["items"] = now, items
    try:
        cache_file.write_text(
            json.dumps({"ts": now, "browsers": [item.to_dict() for item in items]}, indent=2),
            "utf-8",
        )
    except Exception:
        pass
    return items


def _order(settings: Settings) -> list[str]:
    requested = [name.strip().lower() for name in (settings.browser_engine_order or []) if name and name.strip()]
    return requested or list(DEFAULT_ORDER)


def _sort_key(order: list[str]):
    index = {name: position for position, name in enumerate(order)}

    def key(browser: Browser) -> tuple[int, int]:
        # The bundled Firefox build is a real Firefox; bundled Chromium is the
        # last resort, so it sorts after every named engine.
        if browser.bundled and browser.engine != "firefox":
            return (len(order) + 1, 0)
        return (index.get(browser.engine, len(order)), 0)

    return key


def candidates(settings: Settings, *, refresh: bool = False, usable_only: bool = True) -> list[Browser]:
    """Ordered browsers to try for this run."""
    installed = detect(refresh=refresh)
    custom = _custom_browser(settings)
    if custom is not None:
        installed = [custom] + [item for item in installed if os.path.realpath(item.path) != os.path.realpath(custom.path)]

    requested = (settings.browser_engine or "auto").strip().lower()
    if requested not in {"", "auto"}:
        installed = [item for item in installed if item.engine == requested or (custom is not None and item is custom)]

    if usable_only:
        installed = [item for item in installed if item.usable]

    order = _order(settings)
    return sorted(installed, key=_sort_key(order))


def selected(settings: Settings, *, refresh: bool = False) -> Browser | None:
    """The one browser this run will prefer, or None when nothing is usable."""
    found = candidates(settings, refresh=refresh)
    return found[0] if found else None


def describe(settings: Settings | None = None) -> list[dict]:
    """Every detected browser with its usability, for diagnostics."""
    settings = settings or Settings()
    return [browser.to_dict() for browser in detect(refresh=True)]


def ensure_firefox(settings: Settings, *, timeout_s: int = 300) -> tuple[bool, str]:
    """Install Playwright's Firefox build when allowed. Returns (ok, message)."""
    if firefox_build_available():
        return True, ""
    if not settings.browser_auto_install:
        return False, (
            "Firefox rendering needs Playwright's Firefox build. Run: "
            f"{sys.executable} -m playwright install firefox"
        )
    try:
        completed = subprocess.run(
            [sys.executable, "-m", "playwright", "install", "firefox"],
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
    except Exception as exc:
        return False, f"Could not install Playwright Firefox: {exc}"
    if firefox_build_available():
        return True, ""
    detail = (completed.stderr or completed.stdout or "").strip().splitlines()
    tail = detail[-1] if detail else f"exit {completed.returncode}"
    return False, f"Playwright Firefox install failed: {tail}"


def invalidate() -> None:
    _MEMORY["ts"] = 0.0
    _MEMORY["items"] = []
    try:
        (data_dir() / "browsers.json").unlink(missing_ok=True)
    except Exception:
        pass
