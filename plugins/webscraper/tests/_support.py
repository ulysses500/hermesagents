"""Test support: import the hyphenated plugin directory as a package."""

from __future__ import annotations

import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

if "wsp" not in sys.modules:
    package = types.ModuleType("wsp")
    package.__path__ = [str(ROOT)]  # type: ignore[attr-defined]
    sys.modules["wsp"] = package


def settings(**overrides):
    from wsp.engine.config import Settings

    base = dict(
        respect_robots=False,
        max_pages=10,
        max_records=100,
        delay_ms=0,
        timeout_s=10,
        rate_per_minute=600,
        rate_burst=20,
        allow_private=True,
    )
    base.update(overrides)
    return Settings(**base)
