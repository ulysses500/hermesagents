#!/bin/sh
# Update Hermes (stable) and the office profile in one step.
#
#   ./update.sh              # repo pull + newest stable base + missing skills
#   ./update.sh --backup     # take a volume tarball first
#   ./update.sh --force      # overwrite skills (implies --backup)
#   ./update.sh --no-build   # files only; no rebuild and no restart
#   ./update.sh --no-backup  # with --force, skip the automatic tarball
#
# Same volume, same .env, same dashboard login. This is an update, not a
# reinstall. Pin a different Hermes base with HERMES_BASE=... ./update.sh
#
# Never replaced: sessions, memories, state.db, workspace files, .env, the
# dashboard login, or your edits to config.yaml/SOUL.md. Those are reported as
# diffs, not overwritten.
set -eu

cd "$(dirname "$0")"

CONTAINER=office-agent
FORCE=0
NO_BUILD=0
BACKUP=0
NO_BACKUP=0
for arg in "$@"; do
  case "$arg" in
    --force) FORCE=1 ;;
    --no-build) NO_BUILD=1 ;;
    --backup) BACKUP=1 ;;
    --no-backup) NO_BACKUP=1 ;;
    -h|--help) sed -n '2,15p' "$0"; exit 0 ;;
    *) echo "update.sh: unknown argument: $arg" >&2; exit 2 ;;
  esac
done

# Overwriting existing skills is the only default-path operation that can lose
# user edits, so --force asks for a snapshot unless --no-backup says otherwise.
if [ "$FORCE" -eq 1 ] && [ "$NO_BACKUP" -eq 0 ]; then
  BACKUP=1
fi
[ "$NO_BACKUP" -eq 1 ] && BACKUP=0

# Older commits tracked a blank .env. Preserve the local file around the pull,
# then drop it from the index: it must never be tracked, and a populated .env
# must not block an update.
env_tracked=0
if git ls-files --error-unmatch .env >/dev/null 2>&1; then
  env_tracked=1
fi

saved_env=
if [ "$env_tracked" -eq 1 ]; then
  saved_env=$(mktemp "${TMPDIR:-/tmp}/office-agent-env.XXXXXX")
  if [ -f .env ]; then
    cp .env "$saved_env"
  fi
  git checkout -- .env 2>/dev/null || true
  echo "[update] .env is tracked by an older commit; preserving your copy"
fi

restore_env() {
  if [ -n "$saved_env" ] && [ -s "$saved_env" ]; then
    cp "$saved_env" .env
    chmod 600 .env
  fi
  if [ -n "$saved_env" ]; then
    rm -f "$saved_env"
  fi
}

# Real tracked edits still stop the run (nothing is deleted). .env is exempt:
# it is configuration, ignored by git, and must never block an update.
if ! git diff --quiet -- . ':(exclude).env' ||
   ! git diff --cached --quiet -- . ':(exclude).env'; then
  echo "[update] tracked files have local changes; commit or stash them first:"
  git status --short
  restore_env
  exit 1
fi

echo "[update] pulling repo..."
if ! git pull --ff-only; then
  restore_env
  exit 1
fi

if [ "$env_tracked" -eq 1 ]; then
  git rm --cached --quiet .env >/dev/null 2>&1 || true
  restore_env
  echo "[update] .env kept locally and no longer tracked"
fi

old_version=$(docker exec "$CONTAINER" hermes --version 2>/dev/null | head -1 || true)

backup=
if [ "$BACKUP" -eq 1 ]; then
  mkdir -p backups
  stamp=$(date +%Y%m%d-%H%M%S)
  backup="backups/office-agent-data-$stamp.tgz"

  # Stop first so the tarball is not taken mid-write (sqlite, sessions).
  docker compose stop "$CONTAINER" >/dev/null 2>&1 || true
  echo "[update] backing up volume -> $backup"
  docker compose run --rm -T --no-deps --entrypoint sh "$CONTAINER" \
    -c 'tar czf - -C /opt/data .' > "$backup"
else
  echo "[update] no backup requested (add --backup to take one)"
fi

if [ "$NO_BUILD" -eq 0 ]; then
  base=${HERMES_BASE:-nousresearch/hermes-agent:stable}
  echo "[update] rebuilding image (--pull: Hermes $base)"
  HERMES_BASE=$base docker compose build --pull
  docker compose up -d

  echo "[update] waiting for the container..."
  i=0
  while [ $i -lt 60 ]; do
    if docker exec "$CONTAINER" hermes --version >/dev/null 2>&1; then
      break
    fi
    i=$((i + 1))
    sleep 3
  done

  # `hermes --version` answers before s6 finishes starting the gateway and
  # dashboard. A stalled s6-rc transition (seen when SearXNG is slow to exit)
  # leaves both down, so wait for the services and recover once with a restart.
  services_ready() {
    docker exec "$CONTAINER" sh -c '
      for svc in main-hermes dashboard; do
        SVSTAT="/package/admin/s6/command/s6-svstat"
        [ -x "$SVSTAT" ] || SVSTAT="s6-svstat"
        "$SVSTAT" "/run/service/$svc" 2>/dev/null | grep -q "^up " || exit 1
      done
    ' >/dev/null 2>&1
  }
  i=0
  until services_ready; do
    i=$((i + 1))
    if [ $i -ge 40 ]; then
      echo "[update] services did not come up; restarting the container once" >&2
      docker restart "$CONTAINER" >/dev/null 2>&1 || true
      i=0
      while [ $i -lt 20 ] && ! services_ready; do
        i=$((i + 1))
        sleep 3
      done
      break
    fi
    sleep 3
  done
  if services_ready; then
    echo "[update] gateway and dashboard are up"
  else
    echo "[update] warning: gateway or dashboard is not up; check 'docker logs $CONTAINER'" >&2
  fi
fi

new_version=$(docker exec "$CONTAINER" hermes --version 2>/dev/null | head -1 || true)
echo "[update] Hermes: ${old_version:-(not running)} -> ${new_version:-(no answer)}"

if ! docker compose exec -T "$CONTAINER" true >/dev/null 2>&1; then
  echo "[update] container is not running; skipping profile file copy" >&2
  exit 1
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

# Add agent profiles created in the repo that the volume does not have yet.
# Existing agents are never overwritten (their live .env/config/SOUL/sessions
# belong to the volume).
profiles_added=$(docker compose exec -T "$CONTAINER" sh -c '
  added=0
  mkdir -p /opt/data/profiles
  if [ -d /opt/seed/profiles ]; then
    for p in /opt/seed/profiles/*; do
      [ -d "$p" ] || continue
      name=$(basename "$p")
      if [ ! -d "/opt/data/profiles/$name" ]; then
        cp -a "$p" "/opt/data/profiles/$name"
        chmod 600 "/opt/data/profiles/$name/.env" 2>/dev/null || true
        echo "[update] added agent profile: $name" >&2
        added=$((added + 1))
      fi
    done
  fi
  echo "$added"')

after=$(docker compose exec -T "$CONTAINER" sh -c 'find /opt/data/skills -name SKILL.md | wc -l')
echo "[update] skills: $before -> $after"
echo "[update] new agent profiles: $profiles_added"

# Report, never apply. These files hold the dashboard hash, the MCP list, and
# user customisations; a blind overwrite is how setups get lost.
echo
echo "[update] profile files that differ from this repo's seed (not applied):"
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
  echo "[update] done. Restore the backup with:"
  echo "  docker compose stop $CONTAINER"
  echo "  docker compose run --rm -T --no-deps --entrypoint sh $CONTAINER -c 'tar xzf - -C /opt/data' < $backup"
  echo "  docker compose up -d"
else
  echo "[update] done (no backup taken)."
fi
