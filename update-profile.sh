#!/bin/sh
# Update the office profile (skills, workspace layout) from this repo.
#
#   ./update-profile.sh             # add new skills, create dirs, report config diffs
#   ./update-profile.sh --force     # also overwrite existing skill files
#   ./update-profile.sh --no-build  # skip the image rebuild (fast; skills only)
#
# The Hermes version does not change here: the build runs without --pull, so the
# cached base is reused. Use ./update-hermes.sh for that.
#
# Never touched: sessions, memories, state.db, workspace files, .env, the
# dashboard login, or your edits to config.yaml/SOUL.md. Those are reported as
# diffs, not overwritten.
set -eu

cd "$(dirname "$0")"

CONTAINER=office-agent
FORCE=0
NO_BUILD=0
for arg in "$@"; do
  case "$arg" in
    --force) FORCE=1 ;;
    --no-build) NO_BUILD=1 ;;
    -h|--help) sed -n '2,15p' "$0"; exit 0 ;;
    *) echo "unknown argument: $arg" >&2; exit 1 ;;
  esac
done

# A populated, tracked .env blocks git pull. Refuse early instead of leaving a
# half-pulled checkout.
if [ -n "$(git status --porcelain -- .env)" ]; then
  echo "[profile] .env has local edits and is tracked by git."
  echo "          Move the values to the dashboard, or: git stash push .env"
  exit 1
fi
if ! git diff --quiet || ! git diff --cached --quiet; then
  echo "[profile] tracked files have local changes; commit or stash them first:"
  git status --short
  exit 1
fi

echo "[profile] pulling repo..."
git pull --ff-only

mkdir -p backups
stamp=$(date +%Y%m%d-%H%M%S)
backup="backups/office-agent-data-$stamp.tgz"

# Stop first so the tarball is not taken mid-write (sqlite, sessions).
docker compose stop "$CONTAINER" >/dev/null 2>&1 || true
echo "[profile] backing up volume -> $backup"
docker compose run --rm -T --no-deps --entrypoint sh "$CONTAINER" \
  -c 'tar czf - -C /opt/data .' > "$backup"

if [ "$NO_BUILD" -eq 0 ]; then
  echo "[profile] rebuilding image (no --pull: Hermes version unchanged)"
  docker compose build
fi
docker compose up -d

echo "[profile] waiting for the container..."
i=0
while [ $i -lt 60 ]; do
  if docker exec "$CONTAINER" hermes --version >/dev/null 2>&1; then
    break
  fi
  i=$((i + 1))
  sleep 3
done

before=$(docker compose exec -T "$CONTAINER" sh -c 'find /opt/data/skills -mindepth 2 -maxdepth 2 -name SKILL.md | wc -l')

# cp -n adds only missing skill files; --force replaces existing ones too.
if [ "$FORCE" -eq 1 ]; then
  copy='cp -a /opt/seed/skills/. /opt/data/skills/'
else
  copy='cp -rn /opt/seed/skills/. /opt/data/skills/'
fi

docker compose exec -T "$CONTAINER" sh -c "
  mkdir -p /opt/data/workspace/inbox /opt/data/workspace/work \
           /opt/data/workspace/output /opt/data/workspace/archive
  $copy"

after=$(docker compose exec -T "$CONTAINER" sh -c 'find /opt/data/skills -mindepth 2 -maxdepth 2 -name SKILL.md | wc -l')
echo "[profile] skills: $before -> $after"

# Report, never apply. These files hold the dashboard hash, the MCP list, and
# user customisations; a blind overwrite is how setups get lost.
echo
echo "[profile] profile files that differ from this repo's seed (not applied):"
docker compose exec -T "$CONTAINER" sh -c '
  for f in config.yaml SOUL.md workspace/AGENTS.md; do
    if ! diff -q "/opt/data/$f" "/opt/seed/$f" >/dev/null 2>&1; then
      echo
      echo "--- $f"
      diff -u "/opt/data/$f" "/opt/seed/$f" | sed -n "1,80p" || true
    fi
  done'

echo
echo "[profile] done. Restore the backup with:"
echo "  docker compose stop $CONTAINER"
echo "  docker compose run --rm -T --no-deps --entrypoint sh $CONTAINER -c 'tar xzf - -C /opt/data' < $backup"
echo "  docker compose up -d"
