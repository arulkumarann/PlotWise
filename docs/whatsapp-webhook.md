# WhatsApp receiver (Phase 1, step 1: receive and store)

PlotWise exposes one public address that Meta (through the provider) posts WhatsApp events to. Everything is stored
exactly as received, then parsed into messages. **Nothing in this app sends a message from Subham's number.**

```
Subham's phone (WhatsApp Business app)  ->  Meta  ->  provider (Dualhook)  ->  https://<host>/api/whatsapp/webhook/<WA_WEBHOOK_KEY>
```

Only Meta's standard webhook format is used, so the provider can be swapped (or Meta used directly) by changing the URL in the provider.
Fields handled: `messages`, `history`, `smb_message_echoes`, `smb_app_state_sync`, `account_update`.

## What it does
| Route | Login | Purpose |
|---|---|---|
| `GET  /api/whatsapp/webhook/<key>` | no | Meta's check: answers the `hub.challenge` number as plain text if `hub.verify_token` is right, else 403 |
| `POST /api/whatsapp/webhook/<key>` | no | stores the raw body, answers 200 immediately, parses afterwards |
| `GET  /api/whatsapp/status` | yes | counts, history progress, last account event, which settings exist (never their values) |
| `POST /api/whatsapp/reprocess` | yes | replays every stored body through the parser after a parser fix. Nothing is duplicated; rows an older parser stored wrongly (sent/received direction, edits with no text) are corrected, and `repaired` says how many |

The webhook is outside the shared login because Meta cannot sign in. It is protected by the secret `<key>` in the URL (wrong key = 404)
and by the verify token. If `WA_APP_SECRET` is set, the `X-Hub-Signature-256` signature is also required. If `WA_WEBHOOK_KEY` is
empty the webhook refuses everything (503), so a half-configured server is never open.

Tables created automatically at start-up: `wa_events` (raw bodies), `wa_messages`, `wa_contacts`.
Raw bodies and messages contain personal data: they live only in the database (`data/`, git-ignored). Never commit them.

## Set it up on the server (once)
1. Get the code onto the server and on the branch the service runs, then in the PlotWise folder make two secrets and add them to `.env`:
   ```bash
   python3 -c "import secrets; print(secrets.token_urlsafe(32))"   # run twice: one for WA_VERIFY_TOKEN, one for WA_WEBHOOK_KEY
   nano .env            # add WA_VERIFY_TOKEN=...  WA_WEBHOOK_KEY=...   (see .env.example). Keep this file private.
   sudo systemctl restart plotwise
   ```
   Do not re-run `deploy/server-setup.sh` just for this: it resets the Tailscale Funnel on 443. A restart is enough.
2. Check it on the server itself (use any made-up number as the challenge):
   ```bash
   KEY=$(grep ^WA_WEBHOOK_KEY= .env | cut -d= -f2); TOK=$(grep ^WA_VERIFY_TOKEN= .env | cut -d= -f2)
   curl -s "http://127.0.0.1:8765/api/whatsapp/webhook/$KEY?hub.mode=subscribe&hub.verify_token=$TOK&hub.challenge=123456"   # prints 123456
   curl -s -o /dev/null -w '%{http_code}\n' "http://127.0.0.1:8765/api/analyses"                                              # still 401
   ```
3. Check it from outside (Funnel), same command with `https://<machine>.<tailnet>.ts.net` instead of `http://127.0.0.1:8765`.
4. In Dualhook ("Connect WhatsApp" > Endpoint): Webhook URL = `https://<machine>.<tailnet>.ts.net/api/whatsapp/webhook/<WA_WEBHOOK_KEY>`,
   Verify token = `WA_VERIFY_TOKEN`. Press **Test endpoint**. That test only checks the handshake and connects no number.

## Before Subham's real number is connected
- The receiver must be up and stay up. History is sent once, within 24 hours of connecting, and is not repeated.
- Subham has agreed to the suspension risk. Dualhook has confirmed India and history delivery to our URL.
- He must open the WhatsApp Business app at least every 13 days or the number disconnects (Meta's `account_update` shows inactivity reasons at about 14 days).

## Moving to another host later
Everything is configured by environment variables and files; nothing is tied to this server.
1. New host: same code branch, `.env` with the **same** `WA_VERIFY_TOKEN` and `WA_WEBHOOK_KEY` (so only the host part of the URL changes), run behind any public https address.
2. Copy `data/` (the SQLite database with `wa_events`, `wa_messages` and the EC files). For a consistent copy of a running database use `sqlite3 data/plotwise.db ".backup /tmp/plotwise.db"` on the old server. (`deploy/make_snapshot.py` only goes the other way, from a PC to a server.) or set `DATABASE_URL` to Postgres.
3. Change the URL in the provider, and test with the commands above. Do not move during onboarding or the 24-hour history window.
4. Stop the old service once the provider posts to the new one.
