"""Consistent browser fingerprints: user agent, client hints, and TLS impersonation.

Every fetch tier reads its identity from here so the UA, the ``sec-ch-ua``
brands, and the curl_cffi impersonation target always describe the same
browser.
"""

from __future__ import annotations

import platform
import re
from dataclasses import dataclass, field
from typing import Any

# Engines that ride Chromium's UA and client-hint grammar.
CHROMIUM_ENGINES = {
    "chrome",
    "chrome-beta",
    "chrome-dev",
    "chrome-canary",
    "chromium",
    "edge",
    "edge-beta",
    "brave",
    "vivaldi",
    "opera",
    "opera-gx",
    "arc",
    "yandex",
    "thorium",
    "helium",
    "bundled",
    "custom",
}
FIREFOX_ENGINES = {"firefox", "firefox-esr", "firefox-nightly", "librewolf"}

# curl_cffi chrome targets, newest first. Pick the newest at or below the
# installed major so a Chrome 136 machine never claims to be Chrome 110.
_CHROME_TARGETS: tuple[tuple[int, str], ...] = (
    (136, "chrome136"),
    (133, "chrome133a"),
    (131, "chrome131"),
    (124, "chrome124"),
    (123, "chrome123"),
    (120, "chrome120"),
    (119, "chrome119"),
    (116, "chrome116"),
    (110, "chrome110"),
    (107, "chrome107"),
    (104, "chrome104"),
    (101, "chrome101"),
    (100, "chrome100"),
    (99, "chrome99"),
)

_OS_PROFILE = {
    "darwin": {
        "chrome": "Macintosh; Intel Mac OS X 10_15_7",
        "firefox": "Macintosh; Intel Mac OS X 10.15",
        "hint": '"macOS"',
    },
    "windows": {
        "chrome": "Windows NT 10.0; Win64; x64",
        "firefox": "Windows NT 10.0; Win64; x64",
        "hint": '"Windows"',
    },
    "linux": {
        "chrome": "X11; Linux x86_64",
        "firefox": "X11; Linux x86_64",
        "hint": '"Linux"',
    },
}


@dataclass(frozen=True)
class Fingerprint:
    """One browser identity shared by the HTTP and browser tiers."""

    engine: str
    family: str
    version: str
    major: str
    user_agent: str
    headers: dict[str, str] = field(default_factory=dict)
    impersonate: str = "chrome"
    stealth: str = "standard"

    def meta(self) -> dict[str, Any]:
        return {
            "browser": self.engine,
            "browserVersion": self.version,
            "family": self.family,
            "impersonate": self.impersonate,
            "stealth": self.stealth,
        }


def os_key(os_name: str | None = None) -> str:
    name = (os_name or platform.system() or "").strip().lower()
    if name.startswith("win"):
        return "windows"
    if name in {"linux", "freebsd", "openbsd"}:
        return "linux"
    return "darwin"


def family_of(engine: str) -> str:
    return "firefox" if (engine or "").lower() in FIREFOX_ENGINES else "chromium"


def major_of(version: str) -> str:
    match = re.search(r"(\d+)", version or "")
    return match.group(1) if match else ""


def normalize_version(engine: str, version: str) -> str:
    """Return a dotted version, falling back to a believable default."""
    text = (version or "").strip()
    match = re.search(r"\d+\.\d+(?:\.\d+)*", text)
    if match:
        return match.group(0)
    if text.isdigit():
        return f"{text}.0"
    return "148.0" if family_of(engine) == "firefox" else "136.0"


def impersonate_target(engine: str, major: str) -> str:
    family = family_of(engine)
    if family == "firefox":
        return "firefox135"
    if engine.startswith("edge"):
        return "edge101"
    try:
        installed = int(major)
    except (TypeError, ValueError):
        installed = 136
    for floor, target in _CHROME_TARGETS:
        if installed >= floor:
            return target
    return "chrome"


def _brands(engine: str, major: str) -> str:
    version = major or "136"
    if engine.startswith("edge"):
        return f'"Chromium";v="{version}", "Microsoft Edge";v="{version}", "Not?A_Brand";v="99"'
    if engine.startswith("opera"):
        return f'"Chromium";v="{version}", "Opera";v="{version}", "Not?A_Brand";v="99"'
    if engine in {"chromium", "bundled", "custom", "thorium", "helium"}:
        return f'"Chromium";v="{version}", "Not?A_Brand";v="99"'
    # Chrome, Brave, Vivaldi, Arc, and Yandex all report Chrome's brands.
    return f'"Chromium";v="{version}", "Google Chrome";v="{version}", "Not?A_Brand";v="99"'


def _chromium_ua(engine: str, version: str, major: str, platform_token: str) -> str:
    base = (
        f"Mozilla/5.0 ({platform_token}) AppleWebKit/537.36 (KHTML, like Gecko) "
        f"Chrome/{major}.0.0.0 Safari/537.36"
    )
    if engine.startswith("edge"):
        return f"{base} Edg/{major}.0.0.0"
    if engine.startswith("opera"):
        return f"{base} OPR/{major}.0.0.0"
    if engine == "vivaldi":
        return f"{base} Vivaldi/{version}"
    return base


def _firefox_ua(version: str, major: str, platform_token: str) -> str:
    full = version if re.search(r"\d+\.\d+", version) else f"{major}.0"
    return (
        f"Mozilla/5.0 ({platform_token}; rv:{major}.0) Gecko/20100101 "
        f"Firefox/{full}"
    )


def build(
    engine: str,
    version: str = "",
    *,
    os_name: str | None = None,
    user_agent: str = "",
    impersonate: str = "",
    referer: str = "",
) -> Fingerprint:
    """Build the UA/header set for one engine at one installed version."""
    engine = (engine or "chrome").lower()
    family = family_of(engine)
    normalized = normalize_version(engine, version)
    major = major_of(normalized) or ("148" if family == "firefox" else "136")
    tokens = _OS_PROFILE[os_key(os_name)]

    if family == "firefox":
        ua = user_agent or _firefox_ua(normalized, major, tokens["firefox"])
        headers = {
            "User-Agent": ua,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.5",
            "Accept-Encoding": "gzip, deflate, br, zstd",
            "Upgrade-Insecure-Requests": "1",
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "same-origin" if referer else "none",
            "Sec-Fetch-User": "?1",
        }
    else:
        ua = user_agent or _chromium_ua(engine, normalized, major, tokens["chrome"])
        headers = {
            "User-Agent": ua,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Accept-Encoding": "gzip, deflate, br, zstd",
            "Upgrade-Insecure-Requests": "1",
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "same-origin" if referer else "none",
            "Sec-Fetch-User": "?1",
            "sec-ch-ua": _brands(engine, major),
            "sec-ch-ua-mobile": "?0",
            "sec-ch-ua-platform": tokens["hint"],
        }

    if referer:
        headers["Referer"] = referer

    return Fingerprint(
        engine=engine,
        family=family,
        version=normalized,
        major=major,
        user_agent=ua,
        headers=headers,
        impersonate=impersonate or impersonate_target(engine, major),
        stealth="standard" if family == "firefox" else "patched",
    )
