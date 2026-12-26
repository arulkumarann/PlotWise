"""Copy the local database and saved EC files into a folder ready to upload to the server.

  python deploy/make_snapshot.py --out OUT --server-root /home/arul/PlotWise

Writes OUT/data/plotwise.db (a consistent copy even while the app is running) and OUT/data/ec/.
The saved EC paths inside the database are rewritten from this PC's folders to the server's.
"""
from __future__ import annotations

import argparse
import shutil
import sqlite3
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("--src", default=str(Path(__file__).resolve().parents[1] / "data"), help="the data folder to copy")
ap.add_argument("--out", required=True)
ap.add_argument("--server-root", required=True, help="where PlotWise will live on the server, e.g. /home/arul/PlotWise")
a = ap.parse_args()

src = Path(a.src).resolve()
out = Path(a.out).resolve() / "data"
if out.exists():
    shutil.rmtree(out)
out.mkdir(parents=True)

con = sqlite3.connect(f"file:{(src / 'plotwise.db').as_posix()}?mode=ro", uri=True)
dst = sqlite3.connect(out / "plotwise.db")
con.backup(dst)  # safe while the app is writing
con.close()

old = str(src / "ec")
new = a.server_root.rstrip("/") + "/data/ec"
fixed = 0
for table, col in (("ec_tasks", "pdf_path"), ("ec_tasks", "html_path")):
    for rid, p in dst.execute(f"select id, {col} from {table} where {col} != ''").fetchall():
        if p.lower().startswith(old.lower()):
            dst.execute(f"update {table} set {col} = ? where id = ?", (new + p[len(old):].replace("\\", "/"), rid))
            fixed += 1
        else:
            dst.execute(f"update {table} set {col} = '' where id = ?", (rid,))  # a file outside the app folder: do not point at it
dst.commit()
dst.execute("vacuum")
dst.close()
if (src / "ec").exists():
    shutil.copytree(src / "ec", out / "ec")
print(f"database copied, {fixed} EC file paths rewritten to {new}")
