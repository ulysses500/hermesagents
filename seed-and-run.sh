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

if [ -n "${API_SERVER_ENABLED:-}" ] && [ -z "${API_SERVER_KEY:-}" ]; then
  echo "[seed] WARNING: API_SERVER_ENABLED is set but API_SERVER_KEY is empty;" \
       "the OpenAI-compatible API on 8642 will accept unauthenticated requests."
fi

# The entrypoint runs as root; the dispatcher drops to `hermes` (UID 10000).
chown -R hermes:hermes "$DATA" 2>/dev/null || true

exec /opt/hermes/docker/entrypoint-dispatch.sh "$@"
