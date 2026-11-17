#!/bin/sh
# Update Hermes itself, from Hermes' published image.
#
#   ./update-hermes.sh                 # current stable from Docker Hub
#   ./update-hermes.sh v0.24.0         # a specific release
#   ./update-hermes.sh nousresearch/hermes-agent:rc.1
#
# Only the image changes. /opt/data (config, skills, workspace, sessions) is
# never read or written here, so this is safe to run whenever upstream ships.
# For new skills or profile files use ./update-profile.sh instead.
set -eu

cd "$(dirname "$0")"

CONTAINER=office-agent

arg=${1:-}
if [ -n "$arg" ]; then
  case "$arg" in
    */*:*) BASE=$arg ;;          # full image reference
    *:*)   BASE=nousresearch/hermes-agent:$arg ;;
    *)     BASE=nousresearch/hermes-agent:$arg ;;
  esac
else
  BASE=${HERMES_BASE:-nousresearch/hermes-agent:stable}
fi

old=$(docker exec "$CONTAINER" hermes --version 2>/dev/null | head -1 || true)
[ -n "$old" ] || old="(not running)"

echo "[hermes] image: $BASE"
echo "[hermes] before: $old"

# --pull is what actually fetches a newer base. Without it the cached layer is
# reused and the version does not move.
HERMES_BASE=$BASE docker compose build --pull
HERMES_BASE=$BASE docker compose up -d

echo "[hermes] waiting for the container..."
i=0
while [ $i -lt 60 ]; do
  new=$(docker exec "$CONTAINER" hermes --version 2>/dev/null | head -1 || true)
  if [ -n "$new" ] && echo "$new" | grep -q "Hermes Agent"; then
    break
  fi
  i=$((i + 1))
  sleep 3
done

new=$(docker exec "$CONTAINER" hermes --version 2>/dev/null | head -1 || true)
echo "[hermes] after:  ${new:-(no answer; check: docker compose logs -f $CONTAINER)}"

if [ "$old" = "$new" ]; then
  echo "[hermes] version unchanged — already current for $BASE"
else
  echo "[hermes] updated"
fi
