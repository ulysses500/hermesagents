#!/bin/sh
# Update Hermes (stable) and the office profile in one step.
#
#   ./update.sh              # repo pull + newest stable base + missing skills
#   ./update.sh --backup     # take a volume tarball first
#   ./update.sh --force      # overwrite skills (implies --backup)
#   ./update.sh --no-build   # files only; do not rebuild or restart
#
# Same volume, same .env, same dashboard login. This is an update, not a
# reinstall. Pin a base with HERMES_BASE=... ./update.sh
set -eu

cd "$(dirname "$0")"

exec ./update-profile.sh --pull "$@"
