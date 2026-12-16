"""Read and edit Hermes ``.env`` files without disturbing comments or order.

The config service deliberately edits the file *textually* instead of parsing
and re-serialising it: ``.env.example`` carries the operator documentation, and
a round-trip through a parser would throw all of it away.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

ASSIGNMENT = re.compile(r"^(\s*)(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$")
COMMENTED_ASSIGNMENT = re.compile(
    r"^\s*#\s*(?:export\s+)?([A-Z][A-Z0-9_]*)\s*=(.*)$"
)
SECTION = re.compile(r"^\s*#\s*-{3,}\s*([A-Za-z0-9].*?)\s*-{3,}\s*$")
KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

# Human-friendly labels for the keys declared in .env.example. Anything else
# falls back to a title-cased version of the key.
LABELS = {
    "DEEPINFRA_API_KEY": "DeepInfra API key",
    "TELEGRAM_BOT_TOKEN": "Telegram bot token",
    "TELEGRAM_ALLOWED_USERS": "Allowed Telegram users",
    "HERMES_DASHBOARD_BASIC_AUTH_USERNAME": "Dashboard username",
    "HERMES_DASHBOARD_BASIC_AUTH_PASSWORD": "Dashboard password",
    "HERMES_DASHBOARD_BASIC_AUTH_PASSWORD_HASH": "Dashboard password hash",
    "HERMES_DASHBOARD_BASIC_AUTH_SECRET": "Dashboard session secret",
    "HERMES_DASHBOARD": "Enable dashboard",
    "API_SERVER_ENABLED": "Enable OpenAI-compatible API",
    "API_SERVER_KEY": "API server key",
    "WHATSAPP_CLOUD_ACCESS_TOKEN": "WhatsApp access token",
    "WHATSAPP_CLOUD_PHONE_NUMBER_ID": "WhatsApp phone number ID",
    "WHATSAPP_CLOUD_VERIFY_TOKEN": "WhatsApp verify token",
    "WHATSAPP_CLOUD_APP_SECRET": "WhatsApp app secret",
    "WHATSAPP_CLOUD_ALLOWED_USERS": "Allowed WhatsApp users",
}

REQUIRED_KEYS = {"DEEPINFRA_API_KEY"}

SECRET_RE = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|HASH)")
BOOL_KEYS = {"HERMES_DASHBOARD", "API_SERVER_ENABLED"}


def _unquote(raw: str) -> str:
    value = raw.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        quote = value[0]
        value = value[1:-1]
        if quote == '"':
            value = value.replace("\\n", "\n").replace('\\"', '"').replace("\\\\", "\\")
        return value
    # Strip an unquoted inline comment only when preceded by whitespace.
    if " #" in value:
        value = value.split(" #", 1)[0].rstrip()
    return value


def parse_env(text: str) -> dict[str, str]:
    """Return the active KEY=value pairs from a dotenv document."""
    values: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = ASSIGNMENT.match(line)
        if match:
            values[match.group(2)] = _unquote(match.group(3))
    return values


def format_value(value: str) -> str:
    """Render a value safely for a dotenv line."""
    if value == "":
        return ""
    if re.fullmatch(r"[A-Za-z0-9_./:@+=,~%-]+", value):
        return value
    if "'" not in value and "\n" not in value and "\r" not in value:
        return f"'{value}'"
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "")
    return f'"{escaped}"'


def _validate_value(value: object) -> str:
    if value is None:
        return ""
    if not isinstance(value, (str, int, float, bool)):
        raise ValueError("value must be a string")
    text = str(value)
    if "\n" in text or "\r" in text or "\x00" in text:
        raise ValueError("values cannot contain newlines or NUL bytes")
    if len(text) > 8192:
        raise ValueError("value is too long")
    return text


def set_values(
    path: Path,
    updates: dict[str, object],
    remove: list[str] | None = None,
) -> list[str]:
    """Apply ``updates`` and ``remove`` to ``path`` in place.

    Existing active lines are updated (or left byte-identical when the value
    did not change). Commented optional keys are uncommented when they receive
    a value and left untouched when cleared. Unknown keys are appended.
    """
    remove_set = set(remove or [])
    for key in remove_set:
        if not KEY_RE.match(key):
            raise ValueError(f"invalid variable name: {key!r}")
    clean_updates: dict[str, str] = {}
    for key, value in updates.items():
        if not KEY_RE.match(key):
            raise ValueError(f"invalid variable name: {key!r}")
        if key in remove_set:
            continue
        clean_updates[key] = _validate_value(value)

    text = path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""
    current = parse_env(text)
    lines = text.splitlines()

    changed: list[str] = []
    seen_active: set[str] = set()
    out: list[str] = []

    for line in lines:
        active = ASSIGNMENT.match(line) if not line.lstrip().startswith("#") else None
        if active:
            key = active.group(2)
            if key in remove_set:
                changed.append(f"removed {key}")
                continue
            if key in clean_updates:
                seen_active.add(key)
                new_value = clean_updates[key]
                if current.get(key) == new_value:
                    out.append(line)
                else:
                    out.append(f"{key}={format_value(new_value)}")
                    changed.append(f"set {key}")
                continue
            out.append(line)
            continue

        commented = COMMENTED_ASSIGNMENT.match(line)
        if commented:
            key = commented.group(1)
            if key in remove_set:
                changed.append(f"removed {key}")
                continue
            if key in clean_updates and clean_updates[key] != "":
                seen_active.add(key)
                out.append(f"{key}={format_value(clean_updates[key])}")
                changed.append(f"set {key}")
                continue
            out.append(line)
            continue

        out.append(line)

    for key, value in clean_updates.items():
        if key in seen_active:
            continue
        # A blank value for a key that only exists as a comment stays absent.
        if value == "" and key in remove_set:
            continue
        if value == "" and key not in current:
            # Still record an explicit empty key when it is a known active key
            # in the template; unknown blank keys are not useful.
            continue
        out.append(f"{key}={format_value(value)}")
        changed.append(f"set {key}")

    # Remove active lines that somehow were not matched (e.g. export prefix in
    # a commented form) is already handled above. Drop trailing blank buildup.
    new_text = "\n".join(out).rstrip("\n") + "\n"
    if new_text != text:
        path.write_text(new_text, encoding="utf-8")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    return changed


def parse_example(text: str) -> list[dict]:
    """Turn ``.env.example`` into a section/field schema for the UI."""
    sections: list[dict] = []
    current_section: dict | None = None
    pending: list[str] = []
    seen_keys: set[str] = set()

    def ensure_section(title: str) -> dict:
        section = {"title": title, "fields": []}
        sections.append(section)
        return section

    for raw in text.splitlines():
        line = raw.rstrip()
        stripped = line.strip()
        if not stripped:
            pending = []
            continue

        section_match = SECTION.match(line)
        if section_match:
            title = section_match.group(1).strip()
            current_section = ensure_section(title or "General")
            pending = []
            continue

        if stripped.startswith("#"):
            commented = COMMENTED_ASSIGNMENT.match(line)
            if commented and commented.group(1) not in seen_keys:
                key = commented.group(1)
                default = _unquote(commented.group(2))
                _add_field(
                    sections, current_section, "General", key, default, True,
                    pending, seen_keys,
                )
                pending = []
                continue
            comment = stripped.lstrip("#").strip()
            if comment and not set(comment) <= {"-", "="}:
                pending.append(comment)
            continue

        active = ASSIGNMENT.match(line)
        if active:
            key = active.group(2)
            if key in seen_keys:
                continue
            value = _unquote(active.group(3))
            _add_field(
                sections, current_section, "General", key, value, False,
                pending, seen_keys,
            )
            pending = []

    return sections


def _add_field(
    sections: list[dict],
    current_section: dict | None,
    default_title: str,
    key: str,
    default_value: str,
    optional: bool,
    comments: list[str],
    seen_keys: set[str],
) -> None:
    section = current_section
    if section is None:
        section = {"title": default_title, "fields": []}
        sections.append(section)
    seen_keys.add(key)

    description = " ".join(comments).strip()
    # Collapse lines that only contain a command/URL into the description too;
    # cap it so one oversized paragraph cannot dominate the form.
    if len(description) > 420:
        description = description[:417].rstrip() + "…"

    kind = "text"
    if key in BOOL_KEYS or default_value.lower() in ("true", "false"):
        kind = "bool"
    elif key.endswith("_URL"):
        kind = "url"

    label = LABELS.get(key)
    if not label:
        label = key.replace("_", " ").title()

    section["fields"].append(
        {
            "key": key,
            "label": label,
            "description": description,
            "secret": bool(SECRET_RE.search(key)),
            "optional": optional,
            "required": key in REQUIRED_KEYS,
            "kind": kind,
            "default_value": default_value,
        }
    )
