#!/bin/sh
# First-boot seeder for the office-agent profile.
#
# Docker mounts a volume at /opt/data, which hides the image's own copy of that
# directory. We therefore ship the profile at /opt/seed and copy it into the
# volume once, only when the volume is empty. Later boots and redeploys leave
# user data (sessions, workspace, .env, memories) untouched.
set -eu

DATA="${HERMES_DATA_DIR:-/opt/data}"
SEED="/opt/seed"
SEARX_TEMPLATE="${SEARXNG_TEMPLATE:-/opt/searxng-defaults/settings.yml}"

if [ ! -f "$DATA/SOUL.md" ]; then
  echo "[seed] first boot: installing office-agent profile into $DATA"
  mkdir -p "$DATA"
  cp -a "$SEED/." "$DATA/"
else
  echo "[seed] existing profile found in $DATA; leaving it untouched"
fi

# Git cannot carry empty directories, so a fresh clone has no inbox/work/output/
# archive. Create them for every volume, new or existing, because the workspace
# layout is part of the agent's contract in AGENTS.md.
mkdir -p "$DATA/workspace/inbox" "$DATA/workspace/work" \
         "$DATA/workspace/output" "$DATA/workspace/archive"

# Named Hermes agents live under $HERMES_HOME/profiles/<name>/ (seed/profiles/).
# Copy agent profiles that are new in this image without overwriting an existing
# agent's live config, .env, SOUL.md, sessions or memory.
if [ -d "$SEED/profiles" ]; then
  mkdir -p "$DATA/profiles"
  for profile_dir in "$SEED/profiles"/*; do
    [ -d "$profile_dir" ] || continue
    profile_name=$(basename "$profile_dir")
    if [ ! -d "$DATA/profiles/$profile_name" ]; then
      echo "[seed] adding agent profile: $profile_name"
      cp -a "$profile_dir" "$DATA/profiles/$profile_name"
      chmod 600 "$DATA/profiles/$profile_name/.env" 2>/dev/null || true
    fi
  done
fi

# Hermes treats standalone plugins as opt-in. A new volume gets the entry from
# seed/config.yaml; an older volume only needs it once. Add it here so pulling
# the repo is enough - no manual `hermes plugins enable` after an update.
# Skipped when the name already appears in either plugins list, so an explicit
# disable is not overridden.
if ! grep -qE '^[[:space:]]*-[[:space:]]*webscraper([[:space:]]|$)' "$DATA/config.yaml" 2>/dev/null; then
  if hermes plugins enable webscraper --no-allow-tool-override >/dev/null 2>&1; then
    echo "[seed] enabled bundled plugin: webscraper"
  else
    echo "[seed] WARNING: could not enable webscraper; run: hermes plugins enable webscraper" >&2
  fi
fi

# The host .env is authoritative. compose passes it in as container environment,
# but Hermes loads /opt/data/.env with override=True, so a key the dashboard
# wrote there would otherwise beat the host value. Rewrite the volume copy so
# environment values win. Keys that exist only in the volume are left alone, and
# an empty host value does not override (empty means "not set").
if [ -f "$DATA/.env" ]; then
  DATA="$DATA" /usr/bin/python3 - <<'PY'
import os
import re
from pathlib import Path

path = Path(os.environ["DATA"]) / ".env"
assignment = re.compile(r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=")
changed = []
out = []
for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
    match = assignment.match(line)
    if match:
        name = match.group(1)
        current = line.split("=", 1)[1].strip().strip("'\"")
        host = os.environ.get(name, "").strip()
        if host and host != current:
            out.append(f"{name}={host}")
            changed.append(name)
            continue
    out.append(line)
if changed:
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    print("[seed] host .env overrides applied: " + ", ".join(sorted(set(changed))))
PY
fi

# SearXNG settings are created independently of the profile check above, so a
# volume that predates this image still gets them. The secret is generated once
# and then persisted; editing engines later is a file edit on the volume.
if [ ! -f "$DATA/searxng/settings.yml" ] && [ -f "$SEARX_TEMPLATE" ]; then
  echo "[seed] creating $DATA/searxng/settings.yml"
  mkdir -p "$DATA/searxng"
  secret=$(head -c 48 /dev/urandom | od -An -tx1 | tr -d ' \n')
  sed "s/__SEARXNG_SECRET__/${secret}/" "$SEARX_TEMPLATE" > "$DATA/searxng/settings.yml"
fi

# The limiter config is optional while limiter: false, but its absence logs a
# warning on every start. Ship the upstream default alongside the settings.
if [ ! -f "$DATA/searxng/limiter.toml" ] && [ -f /opt/searxng-defaults/limiter.toml ]; then
  cp /opt/searxng-defaults/limiter.toml "$DATA/searxng/limiter.toml"
fi

# Dashboard credentials live in the volume's config.yaml by default: Hermes
# reads dashboard.basic_auth from there, stores the password as a scrypt hash,
# and offers no runtime way to change it. Seeding admin/admin lets the dashboard
# work on a fresh clone; `set-dashboard-password` rotates it in place.
#
# If the host .env sets HERMES_DASHBOARD_BASIC_AUTH_USERNAME/_PASSWORD, those win
# over this block at runtime (Hermes resolves env before config.yaml), so the
# seeded admin/admin is only a fallback.
if [ -f "$DATA/config.yaml" ] && [ -x /usr/local/bin/dashboard-auth.py ]; then
  if /usr/bin/python3 /usr/local/bin/dashboard-auth.py ensure \
       --config "$DATA/config.yaml" --username admin --password admin; then
    if [ -n "${HERMES_DASHBOARD_BASIC_AUTH_PASSWORD:-}${HERMES_DASHBOARD_BASIC_AUTH_PASSWORD_HASH:-}" ]; then
      echo "[seed] dashboard login is pinned by .env (HERMES_DASHBOARD_BASIC_AUTH_*); config.yaml fallback left as admin/admin"
    else
      echo "[seed] dashboard login created: admin/admin"
      echo "[seed] change it with: docker exec -it office-agent set-dashboard-password"
    fi
  fi
fi

if [ -n "${API_SERVER_ENABLED:-}" ] && [ -z "${API_SERVER_KEY:-}" ]; then
  echo "[seed] WARNING: API_SERVER_ENABLED is set but API_SERVER_KEY is empty;" \
       "the OpenAI-compatible API on 8642 will accept unauthenticated requests."
fi

# A committed .env makes a clone start cleanly but can also start *empty*, in
# which case the agent silently never answers. Say exactly what is missing and
# how to fix it, rather than leaving the operator staring at a quiet bot.
if [ -z "${TELEGRAM_BOT_TOKEN:-}" ]; then
  echo "[seed] WARNING: TELEGRAM_BOT_TOKEN is empty — the Telegram bot will not start."
  echo "[seed]          Edit .env in the repo root, then: docker compose up -d --force-recreate"
fi
if [ -z "${DEEPINFRA_API_KEY:-}" ]; then
  echo "[seed] WARNING: DEEPINFRA_API_KEY is empty — the agent has no model access."
  echo "[seed]          Edit .env in the repo root, then: docker compose up -d --force-recreate"
fi

# The entrypoint runs as root; the dispatcher drops to `hermes` (UID 10000).
chown -R hermes:hermes "$DATA" 2>/dev/null || true

exec /opt/hermes/docker/entrypoint-dispatch.sh "$@"
