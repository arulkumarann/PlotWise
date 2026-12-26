#!/usr/bin/env bash
# Run on the Ubuntu server, from inside the PlotWise folder:   bash deploy/server-setup.sh
# Safe to run again: it installs what is missing, then (re)starts the service and the public Tailscale address.
set -euo pipefail

APP="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$APP"
echo "== PlotWise folder: $APP"

echo "== 1/5  system packages"
sudo apt-get update -y
sudo apt-get install -y python3-venv python3-pip

echo "== 2/5  Python environment"
[ -d backend/.venv ] || python3 -m venv backend/.venv
backend/.venv/bin/pip install --quiet --upgrade pip
backend/.venv/bin/pip install --quiet -r backend/requirements.txt

echo "== 3/5  browser for the EC portal (about 300 MB the first time)"
sudo backend/.venv/bin/python -m playwright install-deps chromium
backend/.venv/bin/python -m playwright install chromium

echo "== 4/5  settings file"
if [ ! -f .env ]; then
  cp deploy/env.server.example .env
  chmod 600 .env
fi
need=""
for k in PLOTWISE_USER PLOTWISE_PASSWORD; do
  grep -Eq "^${k}=.+" .env || need="$need $k"
done
if [ -n "$need" ]; then
  echo
  echo "STOP: fill in these in $APP/.env, then run this script again:$need"
  echo "      nano $APP/.env"
  exit 0
fi

echo "== 5/5  service and public address"
sed -e "s|__USER__|$USER|g" -e "s|__APP__|$APP|g" deploy/plotwise.service | sudo tee /etc/systemd/system/plotwise.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now plotwise
sudo systemctl restart plotwise
sleep 4
curl -fsS http://127.0.0.1:8000/api/health && echo "  <- server is up"

sudo tailscale funnel --bg 8000 || { echo "Funnel could not start. Enable HTTPS and Funnel for this machine in the Tailscale admin console, then run again."; exit 1; }
HOST="$(tailscale status --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')"
echo
echo "Public address (put this in Vercel as VITE_API_URL):  https://$HOST"
curl -fsS "https://$HOST/api/health" && echo "  <- reachable from the internet" || echo "Not reachable yet from here; wait a minute and open the address above in a browser."
