"""Multiple Hermes agent profiles (``seed/profiles/<name>/``).

Admin is the built-in default Hermes home (``seed/`` -> ``/opt/data``) and has
no Telegram bot. Every named agent created here gets its own Hermes profile
directory under ``seed/profiles/`` with the same layout Hermes expects under
``$HERMES_HOME/profiles/<name>/``: ``config.yaml``, ``.env``, ``SOUL.md``,
``profile.yaml``, plus a small ``agent.json`` with config-service metadata.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import time
import unicodedata
from pathlib import Path

import envfile
import yamledit

IDENTITY_FILES = ("config.yaml", ".env", "SOUL.md", "profile.yaml", "auth.json", "state.db")
RESERVED_IDS = {"admin", "default"}
META_FILE = "agent.json"

# Keys that belong to one agent's channel/dashboard identity and must never be
# copied from the admin .env into a named agent, nor overwritten by env sync.
PROFILE_ENV_EXCLUDED_PREFIXES = (
    "TELEGRAM_",
    "WHATSAPP_",
    "HERMES_DASHBOARD",
    "API_SERVER_",
)

TELEGRAM_KEYS = ("TELEGRAM_BOT_TOKEN", "TELEGRAM_ALLOWED_USERS")


def is_shared_env_key(key: str) -> bool:
    return not any(key.startswith(prefix) for prefix in PROFILE_ENV_EXCLUDED_PREFIXES)


def shared_env(root_env_path: Path) -> dict[str, str]:
    try:
        text = root_env_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    return {k: v for k, v in envfile.parse_env(text).items() if is_shared_env_key(k)}


def read_telegram(agent_dir: Path) -> dict:
    env_path = agent_dir / ".env"
    try:
        text = env_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    values = envfile.parse_env(text)
    token = values.get("TELEGRAM_BOT_TOKEN", "")
    users = values.get("TELEGRAM_ALLOWED_USERS", "")
    return {
        "bot_token": token,
        "allowed_users": users,
        "configured": bool(token.strip()),
    }


def slugify(name: str) -> str:
    normalized = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", normalized.lower()).strip("-")
    slug = slug[:40].strip("-")
    return slug or "agent"


def unique_slug(profiles_dir: Path, base: str) -> str:
    candidate = base
    index = 2
    while candidate in RESERVED_IDS or (profiles_dir / candidate).exists():
        candidate = f"{base}-{index}"
        index += 1
    return candidate


def _clean_text(value: object, field: str, max_len: int = 4096) -> str:
    if value is None:
        return ""
    if not isinstance(value, (str, int, float)):
        raise ValueError(f"{field} must be a string")
    text = str(value).strip()
    if "\n" in text or "\r" in text or "\x00" in text:
        raise ValueError(f"{field} cannot contain newlines or NUL bytes")
    if len(text) > max_len:
        raise ValueError(f"{field} is too long")
    return text


def validate_name(value: object) -> str:
    name = _clean_text(value, "agent name", 60)
    if not name:
        raise ValueError("agent name is required")
    return name


def validate_agent_id(agent_id: object) -> str:
    if not isinstance(agent_id, str) or not agent_id.strip():
        raise ValueError("agent id is required")
    value = agent_id.strip()
    if "/" in value or "\\" in value or value in (".", ".."):
        raise ValueError("invalid agent id")
    return value


def agent_dir(profiles_dir: Path, agent_id: str) -> Path:
    agent_id = validate_agent_id(agent_id)
    directory = profiles_dir / agent_id
    # Guard against path traversal even if an id somehow contains separators.
    base = profiles_dir.resolve()
    resolved = directory.resolve()
    if base != resolved and base not in resolved.parents:
        raise ValueError("invalid agent id")
    if not directory.is_dir():
        raise ValueError(f"unknown agent: {agent_id}")
    return directory


def list_agent_dirs(profiles_dir: Path) -> list[Path]:
    if not profiles_dir.is_dir():
        return []
    found: list[Path] = []
    for child in sorted(profiles_dir.iterdir(), key=lambda p: p.name.lower()):
        if not child.is_dir() or child.name.startswith("."):
            continue
        if any((child / marker).exists() for marker in IDENTITY_FILES):
            found.append(child)
    return found


def detect_template(soul_text: str, templates: list[dict]) -> str | None:
    stripped = (soul_text or "").strip()
    if not stripped:
        return None
    for template in templates:
        if (template.get("soul") or "").strip() == stripped:
            return template["id"]
    return None


def read_meta(directory: Path, templates: list[dict]) -> dict:
    templates_by_id = {t["id"]: t for t in templates}
    meta: dict = {}
    meta_path = directory / META_FILE
    if meta_path.exists():
        try:
            loaded = json.loads(meta_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                meta = loaded
        except (OSError, ValueError):
            meta = {}
    template_id = meta.get("template")
    if not isinstance(template_id, str) or template_id not in templates_by_id:
        try:
            soul = (directory / "SOUL.md").read_text(encoding="utf-8", errors="replace")
        except OSError:
            soul = ""
        detected = detect_template(soul, templates)
        template_id = detected or "custom"
    template = templates_by_id.get(template_id)
    default_name = directory.name.replace("-", " ").replace("_", " ").title()
    name = meta.get("name")
    if not isinstance(name, str) or not name.strip():
        name = default_name
    result = {
        "id": directory.name,
        "name": name.strip(),
        "template": template_id,
        "profile_name": template["name"] if template else "Custom",
        "tagline": template.get("tagline", "") if template else "",
        "description": template.get("description", "") if template else "",
        "color": template.get("color", "#64748b") if template else "#64748b",
        "icon": template.get("icon", "AG") if template else "AG",
        "created_at": meta.get("created_at", ""),
    }
    return result


def write_meta(directory: Path, meta: dict) -> None:
    path = directory / META_FILE
    path.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _write_profile_env(
    env_path: Path,
    root_env_path: Path,
    telegram_token: str,
    telegram_users: str,
) -> None:
    lines = [
        "# Agent profile environment.",
        "# Shared provider keys sync from the admin .env; Telegram credentials belong to this agent only.",
    ]
    for key, value in shared_env(root_env_path).items():
        lines.append(f"{key}={envfile.format_value(value)}")
    lines.append(f"TELEGRAM_BOT_TOKEN={envfile.format_value(telegram_token)}")
    lines.append(f"TELEGRAM_ALLOWED_USERS={envfile.format_value(telegram_users)}")
    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    try:
        os.chmod(env_path, 0o600)
    except OSError:
        pass


def _write_profile_config(
    config_path: Path,
    base_text: str,
    template: dict,
    skill_names: list[str],
    telegram_enabled: bool | None = None,
) -> list[str]:
    text = base_text
    text = yamledit.set_block_scalar(text, "agent.system_prompt", template["system_prompt"])
    wanted = set(template.get("skills", [])) & set(skill_names)
    disabled = sorted(set(skill_names) - wanted)
    text = yamledit.set_list(text, "skills.disabled", disabled)
    if telegram_enabled is not None:
        text = yamledit.set_scalar(text, "platforms.telegram.enabled", bool(telegram_enabled))
    config_path.write_text(text, encoding="utf-8")
    return disabled


def create_agent(
    profiles_dir: Path,
    root_config_path: Path,
    root_env_path: Path,
    template: dict,
    name: object,
    telegram_token: object,
    telegram_users: object,
    templates: list[dict],
    skill_names: list[str],
) -> dict:
    clean_name = validate_name(name)
    token = _clean_text(telegram_token, "Telegram bot token")
    users = _clean_text(telegram_users, "allowed Telegram users")
    profiles_dir.mkdir(parents=True, exist_ok=True)
    slug = unique_slug(profiles_dir, slugify(clean_name))
    directory = profiles_dir / slug
    directory.mkdir(parents=False, exist_ok=False)

    try:
        (directory / "SOUL.md").write_text(
            (template.get("soul") or "").rstrip("\n") + "\n", encoding="utf-8"
        )
        try:
            base_text = root_config_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            base_text = ""
        _write_profile_config(
            directory / "config.yaml",
            base_text,
            template,
            skill_names,
            telegram_enabled=True,
        )
        description = template.get("description", "") or template.get("tagline", "")
        (directory / "profile.yaml").write_text(
            f"description: {json.dumps(description)}\n", encoding="utf-8"
        )
        _write_profile_env(directory / ".env", root_env_path, token, users)
        meta = {
            "id": slug,
            "name": clean_name,
            "template": template["id"],
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        write_meta(directory, meta)
        return read_meta(directory, templates)
    except Exception:
        # Creation is all-or-nothing; don't leave a half-built profile behind.
        shutil.rmtree(directory, ignore_errors=True)
        raise


def update_agent(profiles_dir: Path, agent_id: object, payload: dict) -> dict:
    clean_id = validate_agent_id(agent_id)
    if clean_id in RESERVED_IDS or clean_id == "admin":
        raise ValueError("the admin profile is built in and has no Telegram bot account")
    directory = agent_dir(profiles_dir, clean_id)
    meta: dict = {}
    meta_path = directory / META_FILE
    if meta_path.exists():
        try:
            loaded = json.loads(meta_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                meta = loaded
        except (OSError, ValueError):
            meta = {}
    meta.setdefault("id", clean_id)
    meta.setdefault("template", "custom")

    if "name" in payload:
        meta["name"] = validate_name(payload.get("name"))
    write_meta(directory, meta)

    updates: dict[str, str] = {}
    if "telegram_bot_token" in payload:
        updates["TELEGRAM_BOT_TOKEN"] = _clean_text(
            payload.get("telegram_bot_token"), "Telegram bot token"
        )
    if "telegram_allowed_users" in payload:
        updates["TELEGRAM_ALLOWED_USERS"] = _clean_text(
            payload.get("telegram_allowed_users"), "allowed Telegram users"
        )
    if updates:
        env_path = directory / ".env"
        if not env_path.exists():
            env_path.write_text("", encoding="utf-8")
        envfile.set_values(env_path, updates)
        try:
            os.chmod(env_path, 0o600)
        except OSError:
            pass
    return meta


def delete_agent(profiles_dir: Path, agent_id: object) -> str:
    clean_id = validate_agent_id(agent_id)
    if clean_id in RESERVED_IDS or clean_id == "admin":
        raise ValueError("the admin profile is built in and cannot be deleted")
    directory = agent_dir(profiles_dir, clean_id)
    shutil.rmtree(directory)
    return clean_id


def apply_template(
    directory: Path,
    template: dict,
    templates: list[dict],
    skill_names: list[str],
    base_config_text: str | None = None,
) -> list[str]:
    (directory / "SOUL.md").write_text(
        (template.get("soul") or "").rstrip("\n") + "\n", encoding="utf-8"
    )
    config_path = directory / "config.yaml"
    if config_path.exists():
        text = config_path.read_text(encoding="utf-8", errors="replace")
    else:
        text = base_config_text or ""
    disabled = _write_profile_config(config_path, text, template, skill_names)
    meta = read_meta(directory, templates)
    meta["template"] = template["id"]
    meta.pop("profile_name", None)
    meta.pop("tagline", None)
    meta.pop("description", None)
    meta.pop("color", None)
    meta.pop("icon", None)
    write_meta(directory, meta)
    return disabled


def sync_profile_envs(profiles_dir: Path, root_env_path: Path) -> None:
    """Mirror shared (non-channel) env keys from the admin .env to every agent."""
    shared = shared_env(root_env_path)
    for directory in list_agent_dirs(profiles_dir):
        env_path = directory / ".env"
        try:
            text = env_path.read_text(encoding="utf-8", errors="replace") if env_path.exists() else ""
        except OSError:
            text = ""
        current = envfile.parse_env(text)
        updates: dict[str, str] = dict(shared)
        remove = [
            key
            for key in current
            if is_shared_env_key(key) and key not in shared
        ]
        if env_path.exists():
            envfile.set_values(env_path, updates, remove=remove)
            try:
                os.chmod(env_path, 0o600)
            except OSError:
                pass
        elif shared:
            _write_profile_env(env_path, root_env_path, "", "")
