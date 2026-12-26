# Deploying PlotWise (server + website)

The repository is public: **nothing secret or personal may ever be committed** (`.env`, `data/`, `misc/`, EC files, WhatsApp media, backups, databases). They are git-ignored; keep it that way.

```
you push to GitHub (main)
   ├─ Vercel builds the website from `frontend/`            (automatic)
   └─ the server:  cd ~/PlotWise && bash deploy/update.sh   (one command, you run it)
```

## Every update (after you push to `main`)
On the server:
```bash
cd ~/PlotWise
bash deploy/update.sh
```
It refuses if someone edited files by hand on the server, backs up the database, pulls, installs packages, checks the new code starts, restarts the service, and checks that `/api/health` answers and `/api/analyses` still returns **401 without a login** (also through the public Funnel address).
If any check fails it puts the previous code back and restarts it. The database only ever gets new columns and tables, so going back is safe.
Your `.env`, `data/` and `backend/.venv` are never touched.

## One time: turn the uploaded folder into a git checkout
The server folder was first uploaded as a tar.gz, so it has no git history. Once:
```bash
cd ~/PlotWise
sudo apt-get install -y git        # only if `git --version` says it is missing
bash deploy/adopt-git.sh           # backs up .env and the database, then connects the folder to GitHub
bash deploy/update.sh              # brings in the newest code and restarts, with the checks above
```
If the folder has no `deploy/` yet (very old upload), upload `deploy/adopt-git.sh`, `deploy/backup-db.sh` and `deploy/update.sh` once with `scp`.
Do not re-run `deploy/server-setup.sh` for updates: it resets the Tailscale Funnel.

## One time: the website (Vercel) follows `main`
Vercel project **plot-wise** → Settings → Environments → Production → Branch Tracking: set the production branch to `main`.
`VITE_API_URL` stays `https://arul-server.tail896dbc.ts.net`. Root directory stays `frontend`.

## One time: media storage (Cloudflare R2)
WhatsApp photos, voice notes and PDFs are saved to a **private** R2 bucket, never to the server's disk. Dualhook forgets a received file after 7 days, so this must be on.
1. Cloudflare dashboard → R2 → create a bucket (for example `plotwise-media`). Leave public access **off**.
2. R2 → Manage API tokens → create a token with **Object Read & Write**, limited to that bucket. Copy the Account ID, Access Key ID and Secret Access Key.
3. On the server, add these lines to `~/PlotWise/.env` (nano; never paste them in chat or commit them):
   ```
   R2_ACCOUNT_ID=...
   R2_ACCESS_KEY_ID=...
   R2_SECRET_ACCESS_KEY=...
   R2_BUCKET=plotwise-media
   ```
   `DUALHOOK_API_KEY` must also be in `.env` (it is used for the two read-only calls that fetch received media).
4. `sudo systemctl restart plotwise`. The Leads page warns if media is waiting but storage is not set up.

## Backups and going back
- `bash deploy/backup-db.sh` makes a consistent copy of the SQLite database in `~/plotwise-backups` (newest 20 are kept; `update.sh` does it for you before each update).
- Manual rollback to a commit: `git reset --hard <commit> && sudo systemctl restart plotwise`.
- If something is wrong: `sudo journalctl -u plotwise -n 60 --no-pager`.
