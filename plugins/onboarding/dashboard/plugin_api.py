"""First-run onboarding: the model key and the dashboard login.

The dashboard SPA has no setup hook, so ``onboarding.js`` (injected into
``web_dist/index.html``) renders the prompt and calls these routes. Everything
here is deliberately narrow: two known fields, no arbitrary configuration
writes, because a public-ish HTTP surface that can rewrite config.yaml is a
bigger target than it is worth.

  GET  /status  -> what is still missing, and where each value is stored
  POST /save    -> write the model key and/or rotate the dashboard password

Mounted by Hermes' plugin host at ``/api/plugins/onboarding/``; the dashboard
session gate applies before a request reaches this code.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import Optional

from fastapi import APIRouter
from pydantic import BaseModel

logger = logging.getLogger(__name__)

router = APIRouter()

CONFIG_PATH = Path(os.environ.get("HERMES_CONFIG_PATH", "/opt/data/config.yaml"))
ENV_PATH = Path("/opt/data/.env")
HELPER = "/usr/local/bin/dashboard-auth.py"
DASHBOARD_SERVICE = "/run/service/dashboard"
MODEL_KEY = "DEEPINFRA_API_KEY"

MIN_PASSWORD_LEN = 4


# ---- helpers ---------------------------------------------------------------


def _env_has_value(path: Path, key: str) -> bool:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    prefix = key + "="
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("#"):
            continue
        if line.startswith(prefix) and line[len(prefix):].strip().strip("'\""):
            return True
    return False


def _env_auth_managed() -> dict:
    """Dashboard login pinned by the container environment (host ``.env``).

    Hermes resolves ``HERMES_DASHBOARD_BASIC_AUTH_*`` before ``config.yaml``, so
    while these are set anything written to ``dashboard.basic_auth`` is inert.
    The popup uses this to stop offering a password change.
    """
    username = os.environ.get("HERMES_DASHBOARD_BASIC_AUTH_USERNAME", "").strip()
    password = os.environ.get("HERMES_DASHBOARD_BASIC_AUTH_PASSWORD", "").strip()
    password_hash = os.environ.get(
        "HERMES_DASHBOARD_BASIC_AUTH_PASSWORD_HASH", ""
    ).strip()
    return {"managed": bool(password or password_hash), "username": username}


def _auth_status() -> dict:
    """Read the dashboard block through the same editor used by the CLI helper."""
    try:
        proc = subprocess.run(
            ["/usr/bin/python3", HELPER, "status", "--config", str(CONFIG_PATH)],
            capture_output=True, text=True, timeout=10,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return json.loads(proc.stdout)
        logger.warning("onboarding: status helper failed: %s", proc.stderr.strip())
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        logger.warning("onboarding: status helper error: %s", exc)
    return {"username": "admin", "password_is_default": False, "has_hash": True}


def _save_model_key(value: str) -> None:
    from hermes_cli.credential_lifecycle import save_provider_env_credential

    save_provider_env_credential(MODEL_KEY, value)


def _restart_dashboard() -> None:
    """Signal s6 after this request has been answered.

    The plugin host is a child of the dashboard process, so it dies when the
    service restarts. A new session keeps this sleeper out of the service's
    process group, which is what lets it deliver the signal at all.
    """
    subprocess.Popen(  # noqa: S603 - fixed argv, no user input
        ["/bin/sh", "-c", f"sleep 2; /command/s6-svc -r {DASHBOARD_SERVICE}"],
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


# ---- routes ----------------------------------------------------------------


@router.get("/status")
def status() -> dict:
    auth = _auth_status()
    managed = _env_auth_managed()
    return {
        # A key supplied by the host .env counts as set: asking for it again
        # would only produce a prompt the environment immediately overrides.
        "model_key_set": _env_has_value(ENV_PATH, MODEL_KEY)
        or bool(os.environ.get(MODEL_KEY, "").strip()),
        "model_key_from_env": bool(os.environ.get(MODEL_KEY, "").strip()),
        "username": managed["username"] or auth.get("username") or "admin",
        "password_is_default": False
        if managed["managed"]
        else bool(auth.get("password_is_default")),
        "auth_managed_by_env": managed["managed"],
        "env_path": str(ENV_PATH),
        "config_path": str(CONFIG_PATH),
        "model_key_name": MODEL_KEY,
    }


class SaveBody(BaseModel):
    model_key: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None


@router.post("/save")
def save(body: SaveBody) -> dict:
    written: list[str] = []
    errors: list[str] = []
    skipped: list[str] = []

    model_key = (body.model_key or "").strip()
    username = (body.username or "").strip()
    password = body.password or ""
    managed = _env_auth_managed()["managed"]

    if model_key:
        try:
            _save_model_key(model_key)
            written.append(f"{MODEL_KEY} -> {ENV_PATH}")
        except Exception as exc:  # pragma: no cover - surfaced to the modal
            logger.exception("onboarding: saving the model key failed")
            errors.append(f"model key: {exc}")

    if (password or username) and managed:
        # The environment wins over config.yaml, so writing here would look
        # successful and then have no effect on the next start.
        skipped.append(
            "dashboard login is set in .env "
            "(HERMES_DASHBOARD_BASIC_AUTH_USERNAME/_PASSWORD); "
            "edit .env on the host, then docker compose up -d --force-recreate"
        )
    elif password or username:
        if password and len(password) < MIN_PASSWORD_LEN:
            errors.append(f"password must be at least {MIN_PASSWORD_LEN} characters")
        else:
            argv = ["/usr/bin/python3", HELPER, "set-password", "--config", str(CONFIG_PATH)]
            if password:
                argv += ["--password", password]
            if username:
                argv += ["--username", username]
            try:
                proc = subprocess.run(argv, capture_output=True, text=True, timeout=15)
                if proc.returncode == 0:
                    written.append(f"dashboard login -> {CONFIG_PATH}")
                else:
                    errors.append(f"dashboard login: {proc.stderr.strip() or 'helper failed'}")
            except (OSError, subprocess.SubprocessError) as exc:
                errors.append(f"dashboard login: {exc}")

    restarting = bool(password) and not errors and not managed
    if restarting:
        _restart_dashboard()

    return {
        "ok": not errors,
        "written": written,
        "skipped": skipped,
        "errors": errors,
        "restarting": restarting,
    }
