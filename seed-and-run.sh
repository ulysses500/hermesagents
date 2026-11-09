#!/bin/sh
# First-boot seeder for the office-agent profile.
#
# Railway mounts a volume at /opt/data, which hides the image's own copy of
# that directory. We therefore ship the profile at /opt/seed and copy it into
# the volume once, only when the volume is empty. Later boots and redeploys
# leave user data (sessions, workspace, .env, memories) untouched.
set -eu

DATA="${HERMES_DATA_DIR:-/opt/data}"
SEED="/opt/seed"

if [ ! -f "$DATA/SOUL.md" ]; then
  echo "[seed] first boot: installing office-agent profile into $DATA"
  mkdir -p "$DATA"
  cp -a "$SEED/." "$DATA/"
else
  echo "[seed] existing profile found in $DATA; leaving it untouched"
fi

if [ -n "${API_SERVER_ENABLED:-}" ] && [ -z "${API_SERVER_KEY:-}" ]; then
  echo "[seed] WARNING: API_SERVER_ENABLED is set but API_SERVER_KEY is empty;" \
       "the OpenAI-compatible API on 8642 will accept unauthenticated requests."
fi

# The entrypoint runs as root; the dispatcher drops to `hermes` (UID 10000).
chown -R hermes:hermes "$DATA" 2>/dev/null || true

exec /opt/hermes/docker/entrypoint-dispatch.sh "$@"
