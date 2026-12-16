"""Skills, agent profiles, and structured ``config.yaml`` settings."""

from __future__ import annotations

import json
import re
from pathlib import Path

import yamledit

CATEGORY_LABELS = {
    "apple": "Apple / macOS",
    "autonomous-ai-agents": "Autonomous AI Agents",
    "communication": "Communication",
    "creative": "Creative",
    "devops": "DevOps",
    "email": "Email",
    "finance": "Finance",
    "media": "Media",
    "note-taking": "Note Taking",
    "productivity": "Productivity",
    "research": "Research",
    "social-media": "Social Media",
    "software-development": "Software Development",
    "web": "Web",
}

CONFIG_SETTINGS = [
    {
        "path": "model.provider",
        "section": "Model",
        "label": "Provider",
        "type": "text",
        "placeholder": "deepinfra",
        "hint": "Provider id understood by Hermes (e.g. deepinfra, openai, openrouter).",
    },
    {
        "path": "model.default",
        "section": "Model",
        "label": "Model",
        "type": "text",
        "placeholder": "deepseek-ai/DeepSeek-V4.1-Flash-1017",
        "hint": "Pinned model id used for conversations.",
    },
    {
        "path": "model.base_url",
        "section": "Model",
        "label": "API base URL",
        "type": "url",
        "placeholder": "https://api.deepinfra.com/v1/openai",
        "hint": "OpenAI-compatible endpoint for the provider.",
    },
    {
        "path": "model.api_mode",
        "section": "Model",
        "label": "API mode",
        "type": "select",
        "options": ["chat_completions", "responses"],
        "hint": "Wire protocol used to call the model endpoint.",
    },
    {
        "path": "agent.reasoning_effort",
        "section": "Agent",
        "label": "Reasoning effort",
        "type": "select",
        "options": ["none", "low", "medium", "high"],
        "hint": "Lower values reduce latency and token cost; high is the seeded default.",
    },
    {
        "path": "approvals.mode",
        "section": "Agent",
        "label": "Approval mode",
        "type": "text",
        "placeholder": "smart",
        "hint": "Controls when the agent asks before edits, sends, or deletions.",
    },
    {
        "path": "platforms.telegram.enabled",
        "section": "Channels",
        "label": "Telegram gateway",
        "type": "bool",
        "hint": "Requires TELEGRAM_BOT_TOKEN and TELEGRAM_ALLOWED_USERS in .env.",
    },
    {
        "path": "web.search_backend",
        "section": "Web & Search",
        "label": "Search backend",
        "type": "text",
        "placeholder": "searxng",
        "hint": "SearXNG runs inside the container at 127.0.0.1:8888 when set to searxng.",
    },
    {
        "path": "web.keyless_fallback",
        "section": "Web & Search",
        "label": "Keyless search fallback",
        "type": "bool",
        "hint": "Keep off to prevent silent fallback to third-party keyless search tiers.",
    },
    {
        "path": "display.in_app_tips",
        "section": "Display & Telemetry",
        "label": "In-app tips",
        "type": "bool",
    },
    {
        "path": "display.in_app_tours",
        "section": "Display & Telemetry",
        "label": "In-app tours",
        "type": "bool",
    },
    {
        "path": "telemetry.shared_metrics.enabled",
        "section": "Display & Telemetry",
        "label": "Shared metrics",
        "type": "bool",
        "hint": "Keep off to avoid sending telemetry.",
    },
]


def _unquote_yaml(raw: str) -> str:
    value = raw.strip()
    if len(value) >= 2 and value[0] == value[-1] == '"':
        try:
            return json.loads(value)
        except ValueError:
            return value[1:-1]
    if len(value) >= 2 and value[0] == value[-1] == "'":
        return value[1:-1].replace("''", "'")
    return value


def parse_frontmatter(text: str) -> dict[str, str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    end = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end = i
            break
    if end is None:
        return {}
    block = lines[1:end]
    meta: dict[str, str] = {}
    i = 0
    while i < len(block):
        line = block[i]
        if not line.strip() or line.startswith((" ", "\t")):
            i += 1
            continue
        match = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", line)
        if not match:
            i += 1
            continue
        key, raw = match.group(1), match.group(2).strip()
        if raw in (">", "|", ">-", "|-", ">+", "|+"):
            parts: list[str] = []
            i += 1
            while i < len(block):
                nxt = block[i]
                if nxt.strip() and not nxt.startswith((" ", "\t")):
                    break
                if nxt.strip():
                    parts.append(nxt.strip())
                i += 1
            joiner = "\n" if raw.startswith("|") else " "
            meta[key] = joiner.join(parts).strip()
            continue
        meta[key] = _unquote_yaml(raw)
        i += 1
    return meta


def scan_skills(skills_dir: Path) -> list[dict]:
    skills: list[dict] = []
    if not skills_dir.exists():
        return skills
    for path in sorted(skills_dir.glob("*/*/SKILL.md")):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        meta = parse_frontmatter(text)
        category = path.parent.parent.name
        name = meta.get("name") or path.parent.name
        description = meta.get("description", "").strip()
        description = re.sub(r"\s+", " ", description)
        skills.append(
            {
                "name": name,
                "category": category,
                "category_label": CATEGORY_LABELS.get(
                    category, category.replace("-", " ").title()
                ),
                "description": description,
                "platforms": meta.get("platforms", ""),
            }
        )
    skills.sort(key=lambda s: (s["category_label"], s["name"]))
    return skills


def load_profiles(profiles_json: Path) -> list[dict]:
    data = json.loads(profiles_json.read_text(encoding="utf-8"))
    base = profiles_json.parent
    profiles: list[dict] = []
    for entry in data.get("profiles", []):
        profile = dict(entry)
        soul_file = profile.get("soul_file")
        if soul_file:
            profile["soul"] = (base / soul_file).read_text(encoding="utf-8")
        else:
            profile["soul"] = ""
        profiles.append(profile)
    return profiles


def get_mcp_servers(config_text: str) -> list[dict]:
    lines = config_text.splitlines()
    start = None
    for i, line in enumerate(lines):
        if line.rstrip() == "mcp_servers:":
            start = i
            break
    if start is None:
        return []
    servers: list[dict] = []
    for line in lines[start + 1 :]:
        if line.strip() and not line.startswith(" "):
            break
        match = re.match(r"^  ([A-Za-z0-9_-]+):\s*$", line)
        if match:
            servers.append({"name": match.group(1)})
    return servers


def read_config(config_path: Path) -> dict:
    text = config_path.read_text(encoding="utf-8", errors="replace") if config_path.exists() else ""
    settings = []
    for spec in CONFIG_SETTINGS:
        item = dict(spec)
        if spec["type"] == "bool":
            item["value"] = yamledit.get_bool(text, spec["path"], False)
        else:
            item["value"] = yamledit.get_scalar(text, spec["path"])
        settings.append(item)
    return {
        "settings": settings,
        "skills_disabled": yamledit.get_list(text, "skills.disabled"),
        "plugins_enabled": yamledit.get_list(text, "plugins.enabled"),
        "mcp_servers": [s["name"] for s in get_mcp_servers(text)],
    }


def coerce_setting(spec: dict, value: object) -> object:
    kind = spec["type"]
    if kind == "bool":
        if isinstance(value, bool):
            return value
        text = str(value).strip().lower()
        if text in ("true", "1", "yes", "on"):
            return True
        if text in ("false", "0", "no", "off"):
            return False
        raise ValueError(f"{spec['label']}: expected true or false")
    if kind == "select" and spec.get("options"):
        text = str(value).strip()
        if text not in spec["options"]:
            raise ValueError(
                f"{spec['label']}: choose one of {', '.join(spec['options'])}"
            )
        return text
    text = str(value).strip()
    if len(text) > 2000 or "\n" in text or "\r" in text:
        raise ValueError(f"{spec['label']}: value is invalid")
    if kind == "url" and text and not re.match(r"^https?://", text):
        raise ValueError(f"{spec['label']}: must start with http:// or https://")
    if spec["path"] in ("model.provider", "model.default", "model.api_mode",
                        "agent.reasoning_effort", "approvals.mode") and not text:
        raise ValueError(f"{spec['label']}: cannot be empty")
    return text


def update_config_settings(config_path: Path, updates: dict[str, object]) -> list[str]:
    specs = {spec["path"]: spec for spec in CONFIG_SETTINGS}
    text = config_path.read_text(encoding="utf-8", errors="replace") if config_path.exists() else ""
    changed: list[str] = []
    for path, raw in updates.items():
        spec = specs.get(path)
        if spec is None:
            raise ValueError(f"unknown setting: {path}")
        value = coerce_setting(spec, raw)
        before = (
            yamledit.get_bool(text, path, False)
            if spec["type"] == "bool"
            else yamledit.get_scalar(text, path)
        )
        if before != value:
            text = yamledit.set_scalar(text, path, value)
            changed.append(path)
    if changed and config_path.exists():
        config_path.write_text(text, encoding="utf-8")
    return changed


def active_profile(profiles: list[dict], soul_path: Path, disabled: list[str],
                   all_skill_names: list[str]) -> tuple[str | None, bool]:
    """Return (profile id or None, skills_match_profile)."""
    try:
        soul = soul_path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        soul = ""
    disabled_set = set(disabled)
    matches: list[tuple[str, bool]] = []
    for profile in profiles:
        soul_match = profile["soul"].strip() == soul
        wanted_disabled = set(all_skill_names) - set(profile["skills"])
        skills_match = wanted_disabled == disabled_set
        if soul_match or skills_match:
            matches.append((profile["id"], skills_match))
    # Prefer a soul match; it identifies the persona even after custom skill edits.
    for profile in profiles:
        if profile["soul"].strip() == soul:
            wanted_disabled = set(all_skill_names) - set(profile["skills"])
            return profile["id"], wanted_disabled == disabled_set
    if matches:
        return matches[0]
    return None, False


def apply_profile(profile: dict, config_path: Path, soul_path: Path,
                  all_skill_names: list[str]) -> dict:
    soul_path.write_text(profile["soul"].rstrip("\n") + "\n", encoding="utf-8")
    text = config_path.read_text(encoding="utf-8", errors="replace")
    text = yamledit.set_block_scalar(text, "agent.system_prompt", profile["system_prompt"])
    wanted = set(profile["skills"]) & set(all_skill_names)
    disabled = sorted(set(all_skill_names) - wanted)
    text = yamledit.set_list(text, "skills.disabled", disabled)
    config_path.write_text(text, encoding="utf-8")
    return {"disabled": disabled, "enabled": sorted(wanted)}


def update_skills(config_path: Path, enabled: list[str],
                  all_skill_names: list[str]) -> dict:
    valid = set(all_skill_names)
    unknown = sorted(set(enabled) - valid)
    if unknown:
        raise ValueError("unknown skill(s): " + ", ".join(unknown[:5]))
    wanted = set(enabled) & valid
    disabled = sorted(valid - wanted)
    text = config_path.read_text(encoding="utf-8", errors="replace")
    text = yamledit.set_list(text, "skills.disabled", disabled)
    config_path.write_text(text, encoding="utf-8")
    return {"disabled": disabled, "enabled": sorted(wanted)}
