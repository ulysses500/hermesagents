#!/usr/bin/env python3
"""Edit ``dashboard.basic_auth`` in a Hermes ``config.yaml``.

Hermes' bundled basic-auth provider reads its credentials from
``dashboard.basic_auth.{username,password,password_hash,secret}`` in
``config.yaml``, and the dashboard exposes no way to change them at runtime.
This script edits that one block **textually** so the rest of the file —
ordering, comments, unrelated settings — is left exactly as it was.

Standard library only. The Hermes virtualenv ships no PyYAML, and pulling in a
YAML round-trip would strip every comment in the operator's config.

Used by:
  * ``seed-and-run.sh``      -> ``ensure``  (first boot, and upgrades)
  * ``set-dashboard-password`` -> ``set-password``
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import os
import secrets
import sys

# Must match plugins/dashboard_auth/basic: stdlib scrypt, n a power of two.
SCRYPT_N = 2**14
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32
SALT_BYTES = 16

INDENT = "  "


def hash_password(password: str) -> str:
    """``scrypt$n$r$p$<salt_b64>$<dk_b64>``, byte-compatible with Hermes."""
    salt = secrets.token_bytes(SALT_BYTES)
    dk = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        dklen=SCRYPT_DKLEN,
        maxmem=0,
    )
    return "scrypt${}${}${}${}${}".format(
        SCRYPT_N,
        SCRYPT_R,
        SCRYPT_P,
        base64.b64encode(salt).decode("ascii"),
        base64.b64encode(dk).decode("ascii"),
    )


def new_secret() -> str:
    return secrets.token_hex(32)


# ---- text helpers ----------------------------------------------------------


def indent_of(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def is_ignorable(line: str) -> bool:
    stripped = line.strip()
    return not stripped or stripped.startswith("#")


def find_key(lines: list[str], start: int, end: int, indent: int, key: str) -> int:
    """Index of ``key:`` at exactly ``indent`` spaces inside [start, end)."""
    want = " " * indent + key + ":"
    for i in range(start, end):
        if lines[i].startswith(want):
            return i
    return -1


def block_end(lines: list[str], start: int, parent_indent: int) -> int:
    """First line after ``start`` that closes the parent block."""
    for i in range(start + 1, len(lines)):
        if is_ignorable(lines[i]):
            continue
        if indent_of(lines[i]) <= parent_indent:
            return i
    return len(lines)


def insert_point(lines: list[str], start: int, end: int) -> int:
    """Where to append a child: end of the block, before trailing blanks."""
    i = end
    while i > start + 1 and is_ignorable(lines[i - 1]):
        i -= 1
    return i


def render_value(value: str) -> str:
    if value and all(c.isalnum() or c in "_./+=:@-" for c in value):
        return value
    escaped = value.replace("'", "''")
    return f"'{escaped}'"


def set_child(
    lines: list[str], parent: int, parent_indent: int, key: str, value: str
) -> None:
    """Set ``key: value`` as a child of the block opened at ``parent``."""
    end = block_end(lines, parent, parent_indent)
    child_indent = parent_indent + len(INDENT)
    idx = find_key(lines, parent + 1, end, child_indent, key)
    entry = f"{' ' * child_indent}{key}: {render_value(value)}\n"
    if idx != -1:
        lines[idx] = entry
        return
    at = insert_point(lines, parent, end)
    lines.insert(at, entry)


def drop_child(lines: list[str], parent: int, parent_indent: int, key: str) -> None:
    end = block_end(lines, parent, parent_indent)
    idx = find_key(lines, parent + 1, end, parent_indent + len(INDENT), key)
    if idx != -1:
        del lines[idx]


def child_block(lines: list[str], parent: int, parent_indent: int, key: str) -> int:
    """Index of a child mapping's ``key:``, creating it empty when absent."""
    end = block_end(lines, parent, parent_indent)
    idx = find_key(lines, parent + 1, end, parent_indent + len(INDENT), key)
    if idx != -1:
        return idx
    at = insert_point(lines, parent, end)
    lines.insert(at, f"{' ' * (parent_indent + len(INDENT))}{key}:\n")
    return at


def ensure_dashboard(lines: list[str]) -> int:
    idx = find_key(lines, 0, len(lines), 0, "dashboard")
    if idx != -1:
        return idx
    if lines and lines[-1].strip():
        lines.append("\n")
    lines.append("dashboard:\n")
    return len(lines) - 1


# ---- commands --------------------------------------------------------------


def cmd_ensure(config: str, username: str, password: str) -> int:
    with open(config, encoding="utf-8") as fh:
        lines = fh.readlines()

    dash = ensure_dashboard(lines)
    basic = child_block(lines, dash, 0, "basic_auth")

    end = block_end(lines, basic, len(INDENT))
    has_user = find_key(lines, basic + 1, end, 2 * len(INDENT), "username") != -1
    has_pass = (
        find_key(lines, basic + 1, end, 2 * len(INDENT), "password_hash") != -1
        or find_key(lines, basic + 1, end, 2 * len(INDENT), "password") != -1
    )
    has_secret = find_key(lines, basic + 1, end, 2 * len(INDENT), "secret") != -1

    changed = False
    if not has_user:
        set_child(lines, basic, len(INDENT), "username", username)
        changed = True
    if not has_pass:
        set_child(lines, basic, len(INDENT), "password", password)
        changed = True
    if not has_secret:
        set_child(lines, basic, len(INDENT), "secret", new_secret())
        changed = True

    if changed:
        with open(config, "w", encoding="utf-8") as fh:
            fh.writelines(lines)
        return 0
    # Distinct exit code: nothing to do, so the caller does not announce
    # default credentials that the operator already replaced.
    return 10


def cmd_set_password(config: str, password: str, username: str = "") -> int:
    with open(config, encoding="utf-8") as fh:
        lines = fh.readlines()

    dash = ensure_dashboard(lines)
    basic = child_block(lines, dash, 0, "basic_auth")

    # A plaintext password would shadow nothing (hash wins), but leaving it
    # at rest defeats the point of storing a hash.
    drop_child(lines, basic, len(INDENT), "password")
    set_child(lines, basic, len(INDENT), "password_hash", hash_password(password))
    if username:
        set_child(lines, basic, len(INDENT), "username", username)

    # Rotating the signing key logs every existing browser session out, so a
    # changed password cannot be bypassed by an old cookie.
    set_child(lines, basic, len(INDENT), "secret", new_secret())

    with open(config, "w", encoding="utf-8") as fh:
        fh.writelines(lines)
    return 0


def read_basic_auth(lines: list[str]) -> dict:
    """Current dashboard block as plain values, for status reporting."""
    dash = find_key(lines, 0, len(lines), 0, "dashboard")
    if dash == -1:
        return {}
    end = block_end(lines, dash, 0)
    basic = find_key(lines, dash + 1, end, len(INDENT), "basic_auth")
    if basic == -1:
        return {}
    out: dict[str, str] = {}
    for i in range(basic + 1, block_end(lines, basic, len(INDENT))):
        line = lines[i]
        if is_ignorable(line) or indent_of(line) != 2 * len(INDENT):
            continue
        key, _, value = line.strip().partition(":")
        out[key.strip()] = value.strip()
    return out


def cmd_status(config: str) -> int:
    import json

    try:
        with open(config, encoding="utf-8") as fh:
            lines = fh.readlines()
    except OSError:
        print(json.dumps({"username": "", "password_is_default": False, "has_hash": False}))
        return 0

    block = read_basic_auth(lines)
    print(
        json.dumps(
            {
                "username": block.get("username", ""),
                # The seeder writes the password in plaintext; rotating it
                # replaces that with a hash. Plaintext therefore means
                # "never changed" without needing to reverse anything.
                "password_is_default": bool(block.get("password"))
                and not bool(block.get("password_hash")),
                "has_hash": bool(block.get("password_hash")),
                "has_secret": bool(block.get("secret")),
            }
        )
    )
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("ensure", "set-password", "status"))
    parser.add_argument("--config", required=True)
    parser.add_argument("--username", default="")
    parser.add_argument("--password", default="admin")
    args = parser.parse_args(argv)

    if not os.path.exists(args.config):
        print(f"dashboard-auth: no config at {args.config}", file=sys.stderr)
        return 1

    if args.command == "ensure":
        return cmd_ensure(args.config, args.username or "admin", args.password)
    if args.command == "status":
        return cmd_status(args.config)
    return cmd_set_password(args.config, args.password, args.username)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
