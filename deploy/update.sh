#!/usr/bin/env bash
# Run on the server, from inside the PlotWise folder:   bash deploy/update.sh        (or: bash deploy/update.sh some-branch)
# Pulls the newest code from GitHub, restarts the service, and checks that it answers and still asks for a login.
# If anything is wrong it puts the previous code back and restarts again. Your .env and data/ are never touched.
set -euo pipefail

APP="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$APP"
BRANCH="${1:-main}"
PORT="${PORT:-8765}"
SERVICE="${SERVICE:-plotwise}"
PY="${PY:-$APP/backend/.venv/bin/python}"
PIP="${PIP:-$APP/backend/.venv/bin/pip}"
SUDO="${SUDO-sudo}"  # SUDO= (empty) is allowed for a run without sudo

[ -d .git ] || { echo "This folder is not a git checkout yet. Run once:  bash deploy/adopt-git.sh"; exit 1; }
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  echo "STOP: files were changed by hand on the server, so nothing was updated:"; git status --short --untracked-files=no
  echo "Undo them with:  git checkout -- <file>   (or ask for help), then run this again."; exit 1
fi

before="$(git rev-parse HEAD)"
git fetch --quiet origin "$BRANCH"
target="$(git rev-parse FETCH_HEAD)"
if [ "$before" = "$target" ]; then echo "Already up to date at $(git rev-parse --short HEAD). Nothing to do."; exit 0; fi
git merge-base --is-ancestor "$before" "$target" || { echo "STOP: the server is on a different line of history than $BRANCH. Nothing was changed."; exit 1; }
echo "Updating $(git rev-parse --short "$before") -> $(git rev-parse --short "$target")"
git log --oneline "$before..$target" | head -15

echo "== backup the database first"
bash "$APP/deploy/backup-db.sh" "${BACKUPS:-$HOME/plotwise-backups}" "before-$(git rev-parse --short "$target")" || echo "(no database backup made: only SQLite is backed up here)"

rollback() {
  echo; echo "UPDATE FAILED: $1"; echo "Putting the previous code back ($(git rev-parse --short "$before"))..."
  git reset -q --hard "$before"
  "$PIP" install --quiet -r backend/requirements.txt || true
  $SUDO systemctl restart "$SERVICE" || true
  sleep 5
  if curl -fsS "http://127.0.0.1:$PORT/api/health" >/dev/null 2>&1; then echo "The previous version is running again. Send the lines above to your assistant."; else echo "The previous version did not come back either. Run:  sudo journalctl -u $SERVICE -n 40 --no-pager"; fi
  exit 1
}

echo "== bring in the new code"
git merge --ff-only -q "$target" || rollback "could not fast-forward"
"$PIP" install --quiet -r backend/requirements.txt || rollback "installing the Python packages failed"
(cd backend && "$PY" -c "import app.main") || rollback "the new code does not start (import failed)"

echo "== restart and check"
$SUDO systemctl restart "$SERVICE" || rollback "the service could not be restarted"
sleep 6
systemctl is-active --quiet "$SERVICE" || rollback "the service is not running"
curl -fsS "http://127.0.0.1:$PORT/api/health" >/dev/null || rollback "/api/health does not answer"
code="$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/api/analyses")"
[ "$code" = "401" ] || rollback "the API answered $code without a login (it must be 401)"
echo "ok: running $(git rev-parse --short HEAD), health answers, login is enforced (401 without it)"

if command -v tailscale >/dev/null 2>&1; then
  host="$(tailscale status --json 2>/dev/null | "$PY" -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))' 2>/dev/null || true)"
  if [ -n "$host" ]; then
    pub="$(curl -s -o /dev/null -w '%{http_code}' "https://$host/api/analyses" || true)"
    [ "$pub" = "401" ] && echo "ok: the public address also answers 401 without a login" || echo "WARNING: the public address answered '$pub' (expected 401). Check the Tailscale Funnel."
  fi
fi
echo "Done. The website (Vercel) updates itself from GitHub."
