#!/usr/bin/env python3
"""Hermes config service — a small local web UI for .env, config, profiles & skills.

Standard library only so it runs on a fresh clone on Linux, macOS, and Windows
(with Python 3.10+) without installing anything.

On startup it creates ``.env`` from ``.env.example`` when ``.env`` is missing,
then serves a responsive single-page app on http://127.0.0.1:9120.

Routes:
  GET  /                  -> UI
  GET  /api/health        -> {"ok": true}
  GET  /api/state         -> env schema/values, config settings, profiles, agents, skills
  POST /api/env           -> update .env variables and sync shared keys to agents
  POST /api/config        -> update config.yaml settings (agent=admin|<slug>)
  POST /api/skills        -> update skills.disabled from an enabled list (agent=...)
  POST /api/profile       -> apply a template to an agent (agent=admin|<slug>)
  POST /api/agents        -> create a named agent from a template (+ Telegram bot)
  POST /api/agents/update -> update an agent's name and Telegram bot credentials
  POST /api/agents/delete -> delete a named agent (admin cannot be deleted)
  POST /api/agents/migrate-bot -> move legacy admin .env Telegram credentials to an agent
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

# Allow running as `python3 configservice/server.py` from the repo root.
HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import agents  # noqa: E402
import catalog  # noqa: E402
import envfile  # noqa: E402
import yamledit  # noqa: E402

MAX_BODY = 2 * 1024 * 1024
STATIC_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".json": "application/json; charset=utf-8",
    ".png": "image/png",
    ".ico": "image/x-icon",
}

LOCK = threading.RLock()
BOOTSTRAP = {"created_from_example": False}
PATHS: dict[str, Path] = {}


def configure_paths(root: Path, overrides: dict[str, str | None] | None = None) -> None:
    overrides = overrides or {}
    root = root.resolve()
    env_file = Path(
        overrides.get("env_file")
        or os.environ.get("HERMES_ENV_FILE")
        or (root / ".env")
    )
    env_example = Path(
        overrides.get("env_example")
        or os.environ.get("HERMES_ENV_EXAMPLE")
        or (root / ".env.example")
    )
    config_file = Path(
        overrides.get("config_file")
        or os.environ.get("HERMES_CONFIG_PATH")
        or (root / "seed" / "config.yaml")
    )
    soul_file = Path(
        overrides.get("soul_file")
        or os.environ.get("HERMES_SOUL_PATH")
        or (root / "seed" / "SOUL.md")
    )
    skills_dir = Path(
        overrides.get("skills_dir")
        or os.environ.get("HERMES_SKILLS_DIR")
        or (root / "seed" / "skills")
    )
    profiles_json = Path(
        overrides.get("profiles_json") or (HERE / "profiles.json")
    )
    profiles_dir = Path(
        overrides.get("profiles_dir")
        or os.environ.get("HERMES_PROFILES_DIR")
        or (root / "seed" / "profiles")
    )
    PATHS.update(
        {
            "root": root,
            "env": env_file,
            "env_example": env_example,
            "config": config_file,
            "soul": soul_file,
            "skills": skills_dir,
            "profiles_json": profiles_json,
            "profiles": profiles_dir,
            "static": HERE / "static",
        }
    )


def ensure_env() -> bool:
    """Copy .env.example to .env when .env is missing. Returns True if created."""
    with LOCK:
        env_path = PATHS["env"]
        example = PATHS["env_example"]
        if env_path.exists():
            return False
        if not example.exists():
            raise FileNotFoundError(f"missing template: {example}")
        env_path.parent.mkdir(parents=True, exist_ok=True)
        env_path.write_text(example.read_text(encoding="utf-8", errors="replace"), encoding="utf-8")
        try:
            os.chmod(env_path, 0o600)
        except OSError:
            pass
        BOOTSTRAP["created_from_example"] = True
        print(f"[config-service] created {env_path} from {example}", flush=True)
        return True


def _ensure_writable_config() -> None:
    path = PATHS["config"]
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", encoding="utf-8")


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _enabled_skills(skill_names: list[str], disabled: list[str]) -> list[str]:
    disabled_set = set(disabled)
    return [name for name in skill_names if name not in disabled_set]


def _agent_settings_summary(agent_id: str, directory: Path, templates: list[dict],
                            skill_names: list[str], admin_template: dict | None = None) -> dict:
    if admin_template is not None:
        meta = {
            "id": "admin",
            "name": "Admin",
            "template": admin_template.get("id") if admin_template else None,
            "profile_name": admin_template["name"] if admin_template else "Custom",
            "tagline": admin_template.get("tagline", "") if admin_template else "Default Hermes profile",
            "description": (
                admin_template.get("description")
                if admin_template
                else "Built-in default Hermes agent. Always exists and has no Telegram bot account."
            ),
            "color": "#64748b",
            "icon": "AD",
            "created_at": "",
        }
        config_path = PATHS["config"]
        telegram = {"bot_token": "", "allowed_users": "", "configured": False}
        telegram_supported = False
    else:
        meta = agents.read_meta(directory, templates)
        config_path = directory / "config.yaml"
        telegram = agents.read_telegram(directory)
        telegram_supported = True
    data = catalog.read_config(config_path)
    disabled = data["skills_disabled"]
    enabled = _enabled_skills(skill_names, disabled)
    return {
        "id": agent_id,
        "name": meta["name"],
        "is_admin": admin_template is not None,
        "profile": meta.get("template"),
        "profile_name": meta.get("profile_name", "Custom"),
        "tagline": meta.get("tagline", ""),
        "description": meta.get("description", ""),
        "color": meta.get("color", "#64748b"),
        "icon": meta.get("icon", "AG"),
        "telegram_supported": telegram_supported,
        "telegram": telegram,
        "settings": data["settings"],
        "skills_disabled": disabled,
        "skills_enabled": enabled,
        "skill_count": len(enabled),
        "plugins_enabled": data["plugins_enabled"],
        "mcp_servers": data["mcp_servers"],
        "path": str(directory),
        "created_at": meta.get("created_at", ""),
    }


def build_state() -> dict:
    with LOCK:
        ensure_env()
        env_text = _read(PATHS["env"])
        example_text = _read(PATHS["env_example"])
        env_values = envfile.parse_env(env_text)
        schema_sections = envfile.parse_example(example_text)

        known_keys: set[str] = set()
        sections: list[dict] = []
        for section in schema_sections:
            fields = []
            for field in section["fields"]:
                known_keys.add(field["key"])
                item = dict(field)
                item["value"] = env_values.get(field["key"], "")
                item["active"] = field["key"] in env_values
                fields.append(item)
            sections.append({"title": section["title"], "fields": fields})

        custom_keys = [k for k in env_values if k not in known_keys]
        if custom_keys:
            fields = []
            for key in custom_keys:
                fields.append(
                    {
                        "key": key,
                        "label": key.replace("_", " ").title(),
                        "description": "Custom variable in .env.",
                        "secret": bool(envfile.SECRET_RE.search(key)),
                        "optional": False,
                        "required": False,
                        "kind": "text",
                        "default_value": "",
                        "value": env_values[key],
                        "active": True,
                    }
                )
            sections.append({"title": "Custom variables", "fields": fields})

        config_data = catalog.read_config(PATHS["config"])
        skills = catalog.scan_skills(PATHS["skills"])
        skill_names = [s["name"] for s in skills]
        disabled = config_data["skills_disabled"]
        disabled_set = set(disabled)
        profiles = catalog.load_profiles(PATHS["profiles_json"])
        profiles_by_id = {p["id"]: p for p in profiles}

        profile_summaries = []
        recommended: dict[str, list[str]] = {name: [] for name in skill_names}
        for profile in profiles:
            profile_summaries.append(
                {
                    "id": profile["id"],
                    "name": profile["name"],
                    "tagline": profile.get("tagline", ""),
                    "description": profile.get("description", ""),
                    "color": profile.get("color", "#6366f1"),
                    "icon": profile.get("icon", profile["name"][:2].upper()),
                    "skills": profile.get("skills", []),
                    "skill_count": len(profile.get("skills", [])),
                }
            )
            for skill in profile.get("skills", []):
                if skill in recommended:
                    recommended[skill].append(profile["id"])

        skill_items = []
        for skill in skills:
            item = dict(skill)
            item["enabled"] = skill["name"] not in disabled_set
            item["recommended_for"] = recommended.get(skill["name"], [])
            skill_items.append(item)

        active_id, skills_match = catalog.active_profile(
            profiles, PATHS["soul"], disabled, skill_names
        )
        admin_template = profiles_by_id.get(active_id) if active_id else None

        admin_agent = _agent_settings_summary(
            "admin", PATHS["soul"].parent, profiles, skill_names, admin_template
        )
        if admin_template is None:
            admin_agent["profile"] = None
            admin_agent["profile_name"] = "Custom"

        agent_list = [admin_agent]
        for directory in agents.list_agent_dirs(PATHS["profiles"]):
            agent_list.append(
                _agent_settings_summary(directory.name, directory, profiles, skill_names)
            )

        return {
            "ok": True,
            "bootstrap": {
                "created_from_example": BOOTSTRAP["created_from_example"],
                "env_exists": PATHS["env"].exists(),
                "env_path": str(PATHS["env"]),
                "example_path": str(PATHS["env_example"]),
            },
            "paths": {
                "root": str(PATHS["root"]),
                "env": str(PATHS["env"]),
                "config": str(PATHS["config"]),
                "soul": str(PATHS["soul"]),
                "skills": str(PATHS["skills"]),
                "profiles": str(PATHS["profiles"]),
            },
            "env": {
                "sections": sections,
                "values": env_values,
            },
            "config": {
                "settings": config_data["settings"],
                "skills_disabled": disabled,
                "plugins_enabled": config_data["plugins_enabled"],
                "mcp_servers": config_data["mcp_servers"],
            },
            "profiles": profile_summaries,
            "agents": agent_list,
            "active_profile": active_id,
            "active_profile_skills_match": skills_match,
            "root_telegram_configured": bool(env_values.get("TELEGRAM_BOT_TOKEN", "").strip()),
            "skills": skill_items,
            "skill_categories": sorted(
                {(s["category"], s["category_label"]) for s in skills}
            ),
            "next_steps": [
                {
                    "label": "Build & start",
                    "command": "docker compose up -d --build",
                    "hint": "Fresh volume: seeds config.yaml, SOUL.md, skills, and active agents from seed/profiles/.",
                },
                {
                    "label": "Apply .env changes",
                    "command": "docker compose up -d --force-recreate",
                    "hint": "Recreate the container so edited/added variables reach the processes.",
                },
                {
                    "label": "Update existing install",
                    "command": "./update.sh",
                    "hint": "Pull Hermes stable and add missing seed files and agent profiles; keeps .env and volume data.",
                },
            ],
        }


def _resolve_agent_config(agent_id: object | None) -> tuple[str, Path]:
    """Return (canonical agent id, config.yaml path) for admin or a named agent."""
    if agent_id is None or (isinstance(agent_id, str) and agent_id.strip() in ("", "admin", "default")):
        return "admin", PATHS["config"]
    clean = agents.validate_agent_id(agent_id)
    directory = agents.agent_dir(PATHS["profiles"], clean)
    return clean, directory / "config.yaml"


def _ensure_config_file(path: Path) -> None:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", encoding="utf-8")


def handle_env(payload: dict) -> dict:
    values = payload.get("values")
    if values is None:
        values = {k: v for k, v in payload.items() if k != "remove"}
    if not isinstance(values, dict):
        raise ValueError("values must be an object mapping variable names to values")
    remove = payload.get("remove") or []
    if not isinstance(remove, list):
        raise ValueError("remove must be a list of variable names")
    with LOCK:
        ensure_env()
        changed = envfile.set_values(PATHS["env"], values, remove=[str(k) for k in remove])
        agents.sync_profile_envs(PATHS["profiles"], PATHS["env"])
    return {"ok": True, "changed": changed}


def handle_config(payload: dict) -> dict:
    updates = payload.get("settings")
    if updates is None:
        updates = payload.get("updates", payload)
    if not isinstance(updates, dict):
        raise ValueError("settings must be an object keyed by dotted config path")
    with LOCK:
        agent_id, config_path = _resolve_agent_config(payload.get("agent"))
        _ensure_config_file(config_path)
        changed = catalog.update_config_settings(config_path, updates)
    return {"ok": True, "agent": agent_id, "changed": changed}


def handle_skills(payload: dict) -> dict:
    enabled = payload.get("enabled")
    disabled = payload.get("disabled")
    skills = catalog.scan_skills(PATHS["skills"])
    names = [s["name"] for s in skills]
    if enabled is None and disabled is not None:
        if not isinstance(disabled, list):
            raise ValueError("disabled must be a list of skill names")
        enabled = [n for n in names if n not in set(str(x) for x in disabled)]
    if not isinstance(enabled, list):
        raise ValueError("enabled must be a list of skill names")
    with LOCK:
        agent_id, config_path = _resolve_agent_config(payload.get("agent"))
        _ensure_config_file(config_path)
        result = catalog.update_skills(
            config_path, [str(x) for x in enabled], names
        )
    return {"ok": True, "agent": agent_id, "changed": result["enabled"]}


def handle_profile(payload: dict) -> dict:
    profile_id = payload.get("id")
    if not isinstance(profile_id, str) or not profile_id.strip():
        raise ValueError("profile id is required")
    profiles = catalog.load_profiles(PATHS["profiles_json"])
    profile = next((p for p in profiles if p["id"] == profile_id), None)
    if profile is None:
        raise ValueError(f"unknown profile: {profile_id}")
    all_names = [s["name"] for s in catalog.scan_skills(PATHS["skills"])]
    requested_agent = payload.get("agent", "admin")
    with LOCK:
        _ensure_writable_config()
        agent_id, _ = _resolve_agent_config(requested_agent)
        if agent_id == "admin":
            if not PATHS["soul"].exists():
                _write(PATHS["soul"], profile["soul"])
            result = catalog.apply_profile(
                profile, PATHS["config"], PATHS["soul"], all_names
            )
            # The built-in admin profile exists without a Telegram bot account.
            admin_text = PATHS["config"].read_text(encoding="utf-8", errors="replace")
            admin_text = yamledit.set_scalar(
                admin_text, "platforms.telegram.enabled", False
            )
            PATHS["config"].write_text(admin_text, encoding="utf-8")
        else:
            directory = agents.agent_dir(PATHS["profiles"], agent_id)
            root_text = _read(PATHS["config"])
            disabled = agents.apply_template(
                directory, profile, profiles, all_names, base_config_text=root_text
            )
            result = {
                "enabled": [n for n in all_names if n not in set(disabled)],
                "disabled": disabled,
            }
    return {
        "ok": True,
        "profile": profile["id"],
        "agent": agent_id,
        "enabled": result["enabled"],
        "disabled": result["disabled"],
    }


def handle_agent_create(payload: dict) -> dict:
    template_id = payload.get("template") or payload.get("profile")
    if not isinstance(template_id, str) or not template_id.strip():
        raise ValueError("template is required")
    profiles = catalog.load_profiles(PATHS["profiles_json"])
    template = next((p for p in profiles if p["id"] == template_id.strip()), None)
    if template is None:
        raise ValueError(f"unknown profile template: {template_id}")
    name = payload.get("name")
    if name is None or (isinstance(name, str) and not name.strip()):
        name = template["name"]
    token = payload.get("telegram_bot_token", payload.get("telegram_token", ""))
    users = payload.get("telegram_allowed_users", payload.get("allowed_users", ""))
    all_names = [s["name"] for s in catalog.scan_skills(PATHS["skills"])]
    with LOCK:
        ensure_env()
        _ensure_writable_config()
        meta = agents.create_agent(
            PATHS["profiles"],
            PATHS["config"],
            PATHS["env"],
            template,
            name,
            token,
            users,
            profiles,
            all_names,
        )
    return {"ok": True, "agent": meta, "created": meta["id"]}


def handle_agent_update(payload: dict) -> dict:
    agent_id = payload.get("id", payload.get("agent"))
    if isinstance(agent_id, str) and agent_id.strip() in ("admin", "default"):
        raise ValueError("the admin profile is built in and has no Telegram bot account")
    with LOCK:
        meta = agents.update_agent(PATHS["profiles"], agent_id, payload)
    return {"ok": True, "agent": meta}


def handle_agent_delete(payload: dict) -> dict:
    agent_id = payload.get("id", payload.get("agent"))
    with LOCK:
        deleted = agents.delete_agent(PATHS["profiles"], agent_id)
    return {"ok": True, "deleted": deleted}


def handle_agent_migrate_bot(payload: dict) -> dict:
    """Move legacy Admin .env Telegram credentials onto a new named agent.

    Admin is the default profile and must not keep a bot account. This is an
    explicit, one-click migration for installs created before named agents.
    """
    with LOCK:
        ensure_env()
        values = envfile.parse_env(_read(PATHS["env"]))
        token = values.get("TELEGRAM_BOT_TOKEN", "").strip()
        users = values.get("TELEGRAM_ALLOWED_USERS", "").strip()
        if not token:
            raise ValueError("admin .env has no TELEGRAM_BOT_TOKEN to migrate")
        profiles = catalog.load_profiles(PATHS["profiles_json"])
        all_names = [s["name"] for s in catalog.scan_skills(PATHS["skills"])]
        disabled = catalog.read_config(PATHS["config"])["skills_disabled"]
        active_id, _ = catalog.active_profile(profiles, PATHS["soul"], disabled, all_names)
        template_id = payload.get("template") or active_id or "assistant"
        template = next((p for p in profiles if p["id"] == template_id), None)
        if template is None:
            raise ValueError(f"unknown profile template: {template_id}")
        name = payload.get("name") or (template["name"] + " Agent")
        _ensure_writable_config()
        meta = agents.create_agent(
            PATHS["profiles"],
            PATHS["config"],
            PATHS["env"],
            template,
            name,
            token,
            users,
            profiles,
            all_names,
        )
        # Remove bot credentials from Admin's shared .env; named agents own bots.
        envfile.set_values(
            PATHS["env"],
            {"TELEGRAM_BOT_TOKEN": "", "TELEGRAM_ALLOWED_USERS": ""},
        )
        config_text = _read(PATHS["config"])
        config_text = yamledit.set_scalar(
            config_text, "platforms.telegram.enabled", False
        )
        PATHS["config"].write_text(config_text, encoding="utf-8")
    return {"ok": True, "agent": meta, "created": meta["id"]}


class Handler(BaseHTTPRequestHandler):
    server_version = "HermesConfigService/1.0"

    def log_message(self, fmt: str, *args: object) -> None:
        print(f"[config-service] {self.address_string()} {fmt % args}", flush=True)

    def _json(self, data: dict, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _error(self, message: str, status: int = 400) -> None:
        self._json({"ok": False, "error": message}, status=status)

    def _serve_static(self, rel: str) -> None:
        static_dir = PATHS["static"].resolve()
        candidate = (static_dir / rel).resolve()
        if not str(candidate).startswith(str(static_dir) + os.sep) and candidate != static_dir:
            self._error("not found", 404)
            return
        if not candidate.is_file():
            self._error("not found", 404)
            return
        content = candidate.read_bytes()
        ctype = STATIC_TYPES.get(candidate.suffix.lower(), "application/octet-stream")
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self) -> None:  # noqa: N802 - stdlib naming
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        try:
            if path == "/api/health":
                self._json({"ok": True})
            elif path == "/api/state":
                self._json(build_state())
            elif path in ("/", "/index.html"):
                self._serve_static("index.html")
            elif path.startswith("/static/"):
                self._serve_static(path[len("/static/") :])
            else:
                # Convenience for root-relative asset references.
                self._serve_static(path.lstrip("/"))
        except FileNotFoundError as exc:
            self._error(str(exc), 500)
        except Exception as exc:  # pragma: no cover - defensive
            print(f"[config-service] GET {path} failed: {exc}", flush=True)
            self._error("internal server error", 500)

    def do_POST(self) -> None:  # noqa: N802 - stdlib naming
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError:
            self._error("invalid Content-Length")
            return
        if length < 0 or length > MAX_BODY:
            self._error("request body too large", 413)
            return
        raw = self.rfile.read(length) if length else b""
        try:
            payload = json.loads(raw.decode("utf-8")) if raw else {}
        except (UnicodeDecodeError, ValueError):
            self._error("request body must be valid JSON")
            return
        if not isinstance(payload, dict):
            self._error("request body must be a JSON object")
            return
        try:
            if path == "/api/env":
                result = handle_env(payload)
            elif path == "/api/config":
                result = handle_config(payload)
            elif path == "/api/skills":
                result = handle_skills(payload)
            elif path == "/api/profile":
                result = handle_profile(payload)
            elif path == "/api/agents":
                result = handle_agent_create(payload)
            elif path == "/api/agents/update":
                result = handle_agent_update(payload)
            elif path == "/api/agents/delete":
                result = handle_agent_delete(payload)
            elif path == "/api/agents/migrate-bot":
                result = handle_agent_migrate_bot(payload)
            else:
                self._error("not found", 404)
                return
            result["state"] = build_state()
            self._json(result)
        except ValueError as exc:
            self._error(str(exc), 400)
        except FileNotFoundError as exc:
            self._error(str(exc), 500)
        except Exception as exc:  # pragma: no cover - defensive
            print(f"[config-service] POST {path} failed: {exc}", flush=True)
            self._error("internal server error", 500)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Hermes config service: initialize .env and configure agents, "
        "profiles, skills, and config.yaml from a local web UI."
    )
    parser.add_argument(
        "--root",
        default=os.environ.get("HERMES_CONFIG_ROOT")
        or os.environ.get("HERMES_ROOT")
        or str(HERE.parent),
        help="Repository root containing .env.example and seed/ (default: repo root)",
    )
    parser.add_argument(
        "--host",
        default=os.environ.get("HERMES_CONFIG_HOST", "127.0.0.1"),
        help="Bind address (default: 127.0.0.1)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("HERMES_CONFIG_PORT", "9120")),
        help="Bind port (default: 9120)",
    )
    parser.add_argument("--env-file", help="Override path to .env")
    parser.add_argument("--env-example", help="Override path to .env.example")
    parser.add_argument("--config-file", help="Override path to seed/config.yaml")
    parser.add_argument("--soul-file", help="Override path to seed/SOUL.md")
    parser.add_argument("--skills-dir", help="Override path to seed/skills")
    parser.add_argument("--profiles-dir", help="Override path to seed/profiles")
    args = parser.parse_args(argv)

    configure_paths(
        Path(args.root),
        {
            "env_file": args.env_file,
            "env_example": args.env_example,
            "config_file": args.config_file,
            "soul_file": args.soul_file,
            "skills_dir": args.skills_dir,
            "profiles_dir": args.profiles_dir,
        },
    )
    ensure_env()

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.daemon_threads = True
    print(
        f"[config-service] Hermes config service on http://{args.host}:{args.port} "
        f"(root: {PATHS['root']})",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[config-service] stopping", flush=True)
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
