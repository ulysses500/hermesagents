#!/bin/sh
# Apply .env changes to the running container automatically.
#
#   ./watch-env.sh              # watch .env, recreate the container on change
#   ./watch-env.sh --once       # apply whatever is in .env right now, then exit
#   ./watch-env.sh --restart    # use `compose restart` (faster; cannot add new keys)
#   ./watch-env.sh --interval 5 # poll every 5 seconds (default 2)
#
# Opt-in on purpose: a restart interrupts in-flight conversations and runs for a
# few seconds, so it should not happen behind your back. Stop with Ctrl-C.
#
# The files themselves sync without this script (the envsync service inside the
# container), but a process reads its environment once at startup — this is the
# piece that makes edits take effect.
set -eu

cd "$(dirname "$0")"

CONTAINER=office-agent
INTERVAL=2
MODE=recreate
ONCE=0

while [ $# -gt 0 ]; do
  case "$1" in
    --once) ONCE=1 ;;
    --restart) MODE=restart ;;
    --recreate) MODE=recreate ;;
    --interval)
      [ $# -ge 2 ] || { echo "watch-env: --interval needs a number" >&2; exit 1; }
      INTERVAL=$2
      shift
      ;;
    -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
    *) echo "watch-env: unknown argument: $1" >&2; exit 1 ;;
  esac
  shift
done

[ -f .env ] || {
  echo "watch-env: no .env here. Run: cp .env.example .env" >&2
  exit 1
}

hash_env() {
  if command -v shasum >/dev/null 2>&1; then
    shasum -a 256 .env | cut -d' ' -f1
  else
    sha256sum .env | cut -d' ' -f1
  fi
}

apply() {
  if [ "$MODE" = restart ]; then
    echo "[watch-env] restarting $CONTAINER (changed values only)"
    docker compose restart "$CONTAINER"
  else
    echo "[watch-env] recreating $CONTAINER (changed and new values)"
    docker compose up -d --force-recreate
  fi
}

if [ "$ONCE" -eq 1 ]; then
  apply
  exit 0
fi

last=$(hash_env)
echo "[watch-env] watching .env every ${INTERVAL}s ($MODE). Ctrl-C to stop."
while :; do
  sleep "$INTERVAL"
  now=$(hash_env)
  [ "$now" = "$last" ] && continue
  # Debounce: an editor may write the file more than once.
  sleep 1
  last=$(hash_env)
  echo "[watch-env] $(date '+%H:%M:%S') .env changed"
  apply || echo "[watch-env] apply failed; will retry on the next change" >&2
done
