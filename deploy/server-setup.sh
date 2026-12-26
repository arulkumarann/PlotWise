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
PORT=8765   # not 8000: another program on this server may already use it
if ss -ltn "sport = :$PORT" | grep -q LISTEN && ! systemctl is-active --quiet plotwise; then
  echo "STOP: port $PORT is already used by another program:"
  sudo ss -ltnp "sport = :$PORT"
  exit 1
fi
sed -e "s|__USER__|$USER|g" -e "s|__APP__|$APP|g" -e "s|__PORT__|$PORT|g" deploy/plotwise.service | sudo tee /etc/systemd/system/plotwise.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable plotwise >/dev/null 2>&1
sudo systemctl restart plotwise
sleep 6
if ! systemctl is-active --quiet plotwise; then
  echo "STOP: the service did not start. Last log lines:"
  sudo journalctl -u plotwise -n 30 --no-pager
  exit 1
fi
curl -fsS "http://127.0.0.1:$PORT/api/health" && echo "  <- server is up"
code="$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/api/analyses")"
if [ "$code" != "401" ]; then
  echo "SAFETY STOP: the server answered $code without a login (it must be 401). Not opening it to the internet."
  sudo tailscale funnel --https=443 off >/dev/null 2>&1 || true
  sudo ss -ltnp "sport = :$PORT"
  exit 1
fi
echo "login is enforced (401 without it)"

sudo tailscale funnel --https=443 off >/dev/null 2>&1 || true   # drop any older mapping first
sudo tailscale funnel --bg "$PORT" || { echo "Funnel could not start. Enable HTTPS and Funnel for this machine in the Tailscale admin console, then run again."; exit 1; }
HOST="$(tailscale status --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')"
sleep 3
pub="$(curl -s -o /dev/null -w '%{http_code}' "https://$HOST/api/analyses" || true)"
echo
echo "Public address (put this in Vercel as VITE_API_URL):  https://$HOST"
echo "Public check: /api/analyses without a login -> $pub (401 is correct)"
[ "$pub" = "401" ] || echo "WARNING: not 401. Do not share the link; send this output to Arul's assistant."
