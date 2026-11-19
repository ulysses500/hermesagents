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


def tick(state: dict[str, dict[str, str]]) -> None:
    host = parse(HOST)
    volume = parse(VOLUME)

    if host is None and volume is None:
        return
    if host is None:
        # The bind mount is missing (compose should have refused to start).
        # Treat the volume as the only truth and say so once per change.
        if volume is None:
            return
        host = dict(volume)

    state_known = bool(state["host"] or state["volume"])

    if volume is None:
        # Wait for Hermes to create its own .env on first start rather than
        # racing it: the next tick merges into whatever it wrote.
        return

    if not state_known:
        # First run against an existing volume (the base image seeds a large
        # commented .env of its own). The host file is the source of truth, so
        # push its non-empty keys into the volume once. Volume-only keys stay
        # where they are and enter the baseline, so they are not replayed.
        to_volume = {k: v for k, v in host.items() if v}
        if to_volume:
            apply(VOLUME, to_volume)
            for name in sorted(to_volume):
                print(f"[envsync] host -> volume: {name}", flush=True)
        state["host"] = dict(host)
        state["volume"] = parse(VOLUME) or {}
        save_state(state["host"], state["volume"])
        return

    host_changes = changed(state["host"], host)
    volume_changes = changed(state["volume"], volume)

    to_volume = {
        k: v for k, v in host_changes.items() if v is None or v != ""
    }
    to_host = {
        k: v for k, v in volume_changes.items() if k not in host_changes
    }

    if to_volume:
        apply(VOLUME, to_volume)
    if to_host:
        apply(HOST, to_host)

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

    # Re-read: another writer may have touched a file between read and write.
    state["host"] = parse(HOST) or {}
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
