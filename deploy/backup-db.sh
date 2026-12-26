#!/usr/bin/env bash
# bash deploy/backup-db.sh [folder] [label]   -> a consistent copy of the SQLite database (safe while the app runs). Keeps the newest 20.
set -euo pipefail
APP="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="${PY:-$APP/backend/.venv/bin/python}"
DEST="${1:-$HOME/plotwise-backups}"
LABEL="${2:-$(date +%Y%m%d-%H%M%S)}"
mkdir -p "$DEST"
cd "$APP/backend"
"$PY" - "$DEST" "$LABEL" <<'PY'
import sqlite3, sys, pathlib
from app.config import env
url = env().database_url
if not url.startswith("sqlite"):
    sys.exit("The database is not SQLite: use pg_dump for it.")
src = pathlib.Path(url.split("sqlite:///", 1)[1])
if not src.is_file():
    sys.exit(f"No database file at {src}")
dest = pathlib.Path(sys.argv[1]) / f"plotwise-{sys.argv[2]}.db"
a, b = sqlite3.connect(f"file:{src.as_posix()}?mode=ro", uri=True), sqlite3.connect(dest)
a.backup(b); b.close(); a.close()
dest.chmod(0o600)
print(f"database backed up: {dest} ({dest.stat().st_size // 1024} KB)")
PY
ls -1t "$DEST"/plotwise-*.db 2>/dev/null | tail -n +21 | xargs -r rm -f
