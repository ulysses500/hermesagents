#!/bin/sh
# One step after cloning: create .env if needed, open it in your editor, then
# say exactly what is still missing and how to start.
#
#   git clone https://github.com/ulysses500/hermesagents.git && \
#     cd hermesagents && ./setup.sh
#
# Never overwrites an existing .env and never prints a value.
set -eu

cd "$(dirname "$0")"

start=0
edit=1
check=0

usage() {
  cat <<'EOF'
Usage: ./setup.sh [--start] [--no-edit] [--check]

  (no flags)  create .env if missing, open it in $VISUAL/$EDITOR, then
              report empty keys and the next command
  --start     do that, then run: docker compose up -d --build
  --no-edit   create + report only; do not open an editor
  --check     report only; create and open nothing

Editor order: $VISUAL, $EDITOR, nano, vim, vi.
EOF
}

for arg in "$@"; do
  case "$arg" in
    --start) start=1 ;;
    --no-edit) edit=0 ;;
    --check) check=1; edit=0 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "setup.sh: unknown option: $arg" >&2; usage >&2; exit 2 ;;
  esac
done

env_file=.env
template=.env.example

if [ ! -f "$template" ]; then
  echo "setup.sh: $template is missing; run this from the repository root." >&2
  exit 1
fi

if [ ! -f "$env_file" ]; then
  if [ "$check" -eq 1 ]; then
    echo "No .env yet (--check makes no changes; it would be copied from $template)."
  else
    cp "$template" "$env_file"
    chmod 600 "$env_file"
    echo "Created $env_file from $template (mode 600)."
  fi
else
  echo "Using the existing $env_file; nothing was overwritten."
fi

if [ "$edit" -eq 1 ] && [ -f "$env_file" ]; then
  editor=
  if [ -n "${VISUAL:-}" ]; then
    editor=$VISUAL
  elif [ -n "${EDITOR:-}" ]; then
    editor=$EDITOR
  elif command -v nano >/dev/null 2>&1; then
    editor=nano
  elif command -v vim >/dev/null 2>&1; then
    editor=vim
  elif command -v vi >/dev/null 2>&1; then
    editor=vi
  fi

  if [ -n "$editor" ]; then
    # $editor may carry arguments ("code --wait"), so it is intentionally
    # word-split. A non-zero exit still leaves the file usable.
    $editor "$env_file" || echo "setup.sh: editor exited non-zero; continuing." >&2
  else
    echo "No terminal editor found. Edit this file by hand:" >&2
    echo "  $(pwd)/$env_file" >&2
  fi
fi

# Names only: never echo a value, even a partial one.
value_of() {
  sed -n "s/^[[:space:]]*\(export[[:space:]]*\)\{0,1\}$1=//p" "$env_file" 2>/dev/null \
    | tail -n 1 \
    | sed 's/^["'"'"']//; s/["'"'"']$//'
}

missing=
for key in DEEPINFRA_API_KEY HERMES_DASHBOARD_BASIC_AUTH_USERNAME \
           HERMES_DASHBOARD_BASIC_AUTH_PASSWORD TELEGRAM_BOT_TOKEN; do
  [ -f "$env_file" ] || continue
  if [ -z "$(value_of "$key")" ]; then
    missing="$missing $key"
  fi
done

if [ -n "$missing" ]; then
  echo
  echo "Still empty:$missing"
  case "$missing" in
    *DEEPINFRA_API_KEY*) echo "  DEEPINFRA_API_KEY   required - the agent has no model access without it" ;;
  esac
  case "$missing" in
    *HERMES_DASHBOARD_BASIC_AUTH_PASSWORD*)
      echo "  dashboard password  empty means the seeded admin/admin fallback" ;;
  esac
  case "$missing" in
    *TELEGRAM_BOT_TOKEN*) echo "  TELEGRAM_BOT_TOKEN  optional - only for the Telegram bot" ;;
  esac
fi

if [ "$start" -eq 1 ]; then
  echo
  echo "Starting the container..."
  docker compose up -d --build
else
  echo
  echo "Next: docker compose up -d --build"
fi
