#!/bin/sh
# Update the office profile (skills, workspace layout) from this repo.
#
#   ./update-profile.sh             # pull, rebuild, add missing skills
#   ./update-profile.sh --pull      # same, and move Hermes to the stable base
#   ./update-profile.sh --no-build  # pull and add missing skills only
#   ./update-profile.sh --backup    # tarball the volume before changing anything
#   ./update-profile.sh --force     # overwrite existing skills (implies --backup)
#
# Without --pull the Hermes version does not change: the build reuses the
# cached base. --pull moves it to stable (or $HERMES_BASE).
#
# Never touched: sessions, memories, state.db, workspace files, .env, the
# dashboard login, or your edits to config.yaml/SOUL.md. Those are reported as
# diffs, not overwritten. A backup is optional because the default copy only
# adds missing files; --force and --backup take one.
set -eu

cd "$(dirname "$0")"

CONTAINER=office-agent
FORCE=0
NO_BUILD=0
BACKUP=0
NO_BACKUP=0
PULL=0
for arg in "$@"; do
  case "$arg" in
    --force) FORCE=1 ;;
    --no-build) NO_BUILD=1 ;;
    --backup) BACKUP=1 ;;
    --no-backup) NO_BACKUP=1 ;;
    --pull) PULL=1 ;;
    -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
    *) echo "unknown argument: $arg" >&2; exit 1 ;;
  esac
done

# Overwriting existing skills is the only default-path operation that can lose
# user edits, so --force asks for a snapshot unless --no-backup says otherwise.
if [ "$FORCE" -eq 1 ] && [ "$NO_BACKUP" -eq 0 ]; then
  BACKUP=1
fi
[ "$NO_BACKUP" -eq 1 ] && BACKUP=0

# Tracked files with local changes would make `git pull --ff-only` fail after
# the backup has already been taken. Refuse early instead of leaving a
# half-pulled checkout. .env is ignored, so it never blocks the pull.
if ! git diff --quiet || ! git diff --cached --quiet; then
  echo "[profile] tracked files have local changes; commit or stash them first:"
  git status --short
  exit 1
fi

echo "[profile] pulling repo..."
git pull --ff-only

old_version=$(docker exec "$CONTAINER" hermes --version 2>/dev/null | head -1 || true)

backup=
if [ "$BACKUP" -eq 1 ]; then
  mkdir -p backups
  stamp=$(date +%Y%m%d-%H%M%S)
  backup="backups/office-agent-data-$stamp.tgz"

  # Stop first so the tarball is not taken mid-write (sqlite, sessions).
  docker compose stop "$CONTAINER" >/dev/null 2>&1 || true
  echo "[profile] backing up volume -> $backup"
  docker compose run --rm -T --no-deps --entrypoint sh "$CONTAINER" \
    -c 'tar czf - -C /opt/data .' > "$backup"
else
  echo "[profile] no backup requested (add --backup to take one)"
fi

if [ "$NO_BUILD" -eq 0 ]; then
  if [ "$PULL" -eq 1 ]; then
    base=${HERMES_BASE:-nousresearch/hermes-agent:stable}
    echo "[profile] rebuilding image (--pull: Hermes $base)"
    HERMES_BASE=$base docker compose build --pull
  else
    echo "[profile] rebuilding image (no --pull: Hermes version unchanged)"
    docker compose build
  fi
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

if [ "$PULL" -eq 1 ]; then
  new_version=$(docker exec "$CONTAINER" hermes --version 2>/dev/null | head -1 || true)
  echo "[profile] Hermes: ${old_version:-(not running)} -> ${new_version:-(no answer)}"
fi

before=$(docker compose exec -T "$CONTAINER" sh -c 'find /opt/data/skills -name SKILL.md | wc -l')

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

after=$(docker compose exec -T "$CONTAINER" sh -c 'find /opt/data/skills -name SKILL.md | wc -l')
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
if [ -n "$backup" ]; then
  echo "[profile] done. Restore the backup with:"
  echo "  docker compose stop $CONTAINER"
  echo "  docker compose run --rm -T --no-deps --entrypoint sh $CONTAINER -c 'tar xzf - -C /opt/data' < $backup"
  echo "  docker compose up -d"
else
  echo "[profile] done (no backup taken)."
fi
