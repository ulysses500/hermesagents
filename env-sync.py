#!/usr/bin/env python3
"""Keep the host ``.env`` and the volume ``.env`` in sync.

Host file:   ``/opt/host.env``   bind mount of the repo's ``./.env``
Volume file: ``/opt/data/.env``  what the dashboard writes and Hermes reads

The two are merged key by key rather than copied wholesale, so comments,
ordering, and unrelated lines survive. A key changed on one side is applied to
the other; when both sides changed the same key, the host wins, because the
host file is the declared source of truth. Removals propagate too: a key
deleted on one side is deleted from the other.

Syncing files cannot change a running process's environment. After a change:

    docker compose restart office-agent     # apply changed / added values
    docker compose up -d --force-recreate   # only needed for a brand-new key

Standard library only; runs as root under s6 so it can write a host-owned file
on Linux as well as on Docker Desktop.
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

HOST = Path(os.environ.get("HOST_ENV_FILE", "/opt/host.env"))
VOLUME = Path(os.environ.get("VOLUME_ENV_FILE", "/opt/data/.env"))
STATE = Path(os.environ.get("ENV_SYNC_STATE", "/opt/data/.envsync-state.json"))
EXAMPLE = Path(os.environ.get("ENV_EXAMPLE_FILE", "/opt/env-defaults/.env.example"))
INTERVAL = float(os.environ.get("ENV_SYNC_INTERVAL", "2"))

ASSIGNMENT = re.compile(r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$")


def parse(path: Path) -> dict[str, str] | None:
    """KEY -> value, or None when the file does not exist."""
    if not path.exists():
        return None
    values: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = ASSIGNMENT.match(stripped)
        if match:
            values[match.group(1)] = match.group(2).strip().strip("'\"")
    return values


def apply(path: Path, changes: dict[str, str | None]) -> None:
    """Apply per-key changes in place, leaving every other line untouched.

    Written in place, not by rename: the host file is a bind mount, and
    replacing it would detach the container's view.
    """
    if not changes:
        return
    text = path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""
    out: list[str] = []
    seen: set[str] = set()
    for line in text.splitlines():
        stripped = line.lstrip()
        match = None if stripped.startswith("#") else ASSIGNMENT.match(stripped)
        if match and match.group(1) in changes:
            name = match.group(1)
            seen.add(name)
            value = changes[name]
            if value is not None:
                out.append(f"{name}={value}")
            continue
        out.append(line)
    for name, value in changes.items():
        if name in seen or value is None:
            continue
        out.append(f"{name}={value}")
    path.write_text("\n".join(out).rstrip("\n") + "\n", encoding="utf-8")


def load_state() -> dict[str, dict[str, str]]:
    try:
        data = json.loads(STATE.read_text(encoding="utf-8"))
        return {"host": data.get("host", {}), "volume": data.get("volume", {})}
    except (OSError, ValueError):
        return {"host": {}, "volume": {}}


def save_state(host: dict[str, str], volume: dict[str, str]) -> None:
    try:
        STATE.write_text(json.dumps({"host": host, "volume": volume}), encoding="utf-8")
    except OSError as exc:
        print(f"[envsync] cannot write state: {exc}", flush=True)


def changed(before: dict[str, str], after: dict[str, str]) -> dict[str, str | None]:
    keys = set(before) | set(after)
    return {k: after.get(k) for k in keys if before.get(k) != after.get(k)}


_ALLOWED: set[str] | None = None


def allowlist() -> set[str]:
    """Keys the host may inherit from the volume.

    ``.env.example`` is the curated surface shipped in the image. Without it,
    backfill would copy Hermes' internal generated keys into the host file.
    """
    global _ALLOWED
    if _ALLOWED is None:
        _ALLOWED = set(parse(EXAMPLE) or {})
        if not _ALLOWED:
            print(f"[envsync] no allowlist at {EXAMPLE}; backfill disabled", flush=True)
    return _ALLOWED


def tick(state: dict[str, dict[str, str]]) -> None:
    host = parse(HOST)
    volume = parse(VOLUME)

    if host is None:
        # compose refuses to start without the bind mount; nothing to do.
        return
    if volume is None:
        # Hermes creates its own .env on first start; merge on a later tick
        # rather than racing that write.
        return

    first = not (state["host"] or state["volume"])

    if first:
        # Existing volume (the base image ships a large commented .env) and/or
        # an existing host file. Host wins for every non-empty key.
        push = {k: v for k, v in host.items() if v}
        if push:
            apply(VOLUME, push)
            for name in sorted(push):
                print(f"[envsync] host -> volume: {name}", flush=True)
            volume = parse(VOLUME) or {}
    else:
        host_changes = changed(state["host"], host)
        volume_changes = changed(state["volume"], volume)

        to_volume = {k: v for k, v in host_changes.items() if v is None or v != ""}
        if to_volume:
            apply(VOLUME, to_volume)
            volume = parse(VOLUME) or {}

        to_host = {
            k: v
            for k, v in volume_changes.items()
            if k not in host_changes and (k in allowlist() or k in host)
        }
        if to_host:
            apply(HOST, to_host)
            host = parse(HOST) or {}

        for name in sorted(to_volume):
            if to_volume[name] is None:
                print(f"[envsync] removed from volume: {name}", flush=True)
            else:
                print(f"[envsync] host -> volume: {name}", flush=True)
        for name in sorted(to_host):
            if to_host[name] is None:
                print(f"[envsync] removed from host: {name}", flush=True)
            else:
                print(f"[envsync] volume -> host: {name}", flush=True)

    # Backfill: a user-facing key that only the volume has. This covers volumes
    # written before the sync existed, and dashboard saves made while the host
    # file was empty. The allowlist keeps Hermes' internal generated keys
    # (TERMINAL_*, BROWSER*, API_SERVER_KEY) out of the host file.
    backfill = {
        k: v
        for k, v in volume.items()
        if k in allowlist() and v and not host.get(k)
    }
    if backfill:
        apply(HOST, backfill)
        host = parse(HOST) or {}
        for name in sorted(backfill):
            print(f"[envsync] volume -> host (backfill): {name}", flush=True)

    state["host"] = host
    state["volume"] = parse(VOLUME) or {}
    save_state(state["host"], state["volume"])


def main() -> None:
    state = load_state()
    print(f"[envsync] watching {HOST} <-> {VOLUME} every {INTERVAL:g}s", flush=True)
    while True:
        try:
            tick(state)
        except Exception as exc:  # keep the service alive; report once per tick
            print(f"[envsync] sync failed: {exc}", flush=True)
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
