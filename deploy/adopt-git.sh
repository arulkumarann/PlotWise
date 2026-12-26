#!/usr/bin/env bash
# Run ONCE on the server, from inside the PlotWise folder:   bash deploy/adopt-git.sh
# Turns the folder that was uploaded as a tar.gz into a normal git checkout of the public repo, so every later update is
#   bash deploy/update.sh
# Your .env, the data/ folder (database, EC files) and backend/.venv are NOT in git and are never touched: only the code files
# that the repository tracks are brought in line with the repository.
set -euo pipefail

APP="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$APP"
URL="${1:-https://github.com/arulkumarann/PlotWise.git}"
BRANCH="${BRANCH:-main}"
PY="${PY:-backend/.venv/bin/python}"
BACKUPS="${BACKUPS:-$HOME/plotwise-backups}"

if [ -d .git ]; then echo "This folder is already a git checkout ($(git rev-parse --short HEAD)). Use: bash deploy/update.sh"; exit 0; fi
command -v git >/dev/null || { echo "git is not installed. Run: sudo apt-get install -y git   then run this again."; exit 1; }
[ -f .env ] || { echo "STOP: there is no .env here. Are you in the right folder? ($APP)"; exit 1; }

echo "== 1/4  backup (.env and the database) into $BACKUPS"
mkdir -p "$BACKUPS"; chmod 700 "$BACKUPS"
stamp="$(date +%Y%m%d-%H%M%S)"
cp -p .env "$BACKUPS/env-$stamp"; chmod 600 "$BACKUPS/env-$stamp"
bash "$APP/deploy/backup-db.sh" "$BACKUPS" "adopt-$stamp" || echo "(no database backup made; continuing: the database is not changed by this script)"

echo "== 2/4  connect to the repository ($URL)"
git init -q -b "$BRANCH"
git remote add origin "$URL"
git fetch --quiet origin "$BRANCH"

echo "== 3/4  bring the code files in line with $BRANCH (untracked and ignored files stay as they are)"
git checkout -q -f -B "$BRANCH" "origin/$BRANCH"
git branch -q --set-upstream-to="origin/$BRANCH" "$BRANCH"

echo "== 4/4  check"
left="$(git status --porcelain --untracked-files=no)"
[ -z "$left" ] || { echo "STOP: unexpected differences:"; echo "$left"; exit 1; }
[ -f .env ] || { echo "STOP: .env disappeared. Restore it from $BACKUPS/env-$stamp"; exit 1; }
echo
echo "Done. This folder is now at $(git rev-parse --short HEAD) on $BRANCH, with .env and data/ untouched."
echo "The service still runs the OLD code until you restart it. Restart it safely, with the checks, by running:  bash deploy/update.sh --restart"
