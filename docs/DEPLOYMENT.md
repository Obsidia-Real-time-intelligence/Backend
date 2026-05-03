# Obsidia — Production Deployment Guide

End-to-end recipe to ship Obsidia from a fresh checkout to live production.
Estimated total time: **90 minutes** if you have all accounts ready, **half a day**
if you're creating Supabase / Stripe / Telegram from scratch.

---

## Architecture

```
                     ┌─────────────────────────────────────┐
                     │           Vercel (Next.js)          │
                     │   web/  — landing + app frontend    │
                     │   /api/waitlist + /api/checkout     │
                     └────────────┬────────────────────────┘
                                  │  REST + WebSocket
                  ┌───────────────┴────────────────┐
                  │                                │
        ┌─────────▼─────────┐            ┌─────────▼──────────┐
        │  Hetzner / Fly    │            │   Supabase EU/US   │
        │  FastAPI (8000)   │            │  postgres + auth   │
        │  src/dashboard    │            │  RLS-secured       │
        └─────────┬─────────┘            │  realtime channels │
                  │                      └────────────────────┘
   ┌──────────────┴──────────────┐                ▲
   │                             │                │
┌──▼──────────────┐  ┌───────────▼─────────┐      │
│ pull_ohlcv.py   │  │ alerts_worker.py    │──────┘
│ scripts cron    │  │ daemon (per minute) │  service-role writes
└─────────────────┘  └─────────┬───────────┘
                               │
                  ┌────────────▼────────────┐
                  │     Anthropic API       │
                  │  Claude (AI briefs)     │
                  └─────────────────────────┘
                               │
                  ┌────────────▼────────────┐
                  │   Telegram Bot API      │
                  │ alert + signup delivery │
                  └─────────────────────────┘
```

---

## 1. Supabase setup (15 min)

### Create project
- Go to <https://supabase.com> → **New Project**
- Region: closest to your traders (`eu-west-2` for Europe, `us-east-1` for US)
- Save your **DB password**, **Project URL**, **anon key**, **service_role key**

### Run schema
- Open Supabase → **SQL Editor** → New query
- Paste [`docs/SCHEMA.sql`](SCHEMA.sql) entirely → **Run**
- Verify: `select tablename from pg_tables where schemaname = 'public'` → should list 11 tables

### Enable Google OAuth
- Authentication → Providers → Google → Enable
- Plug in Client ID + Secret from [Google Cloud Console](https://console.cloud.google.com/apis/credentials)
- Add redirect URI in Google Console: `https://YOUR_PROJECT.supabase.co/auth/v1/callback`
- Authentication → URL Configuration:
  - Site URL: `https://obsidia.fi`
  - Redirect URLs: add `https://obsidia.fi/auth/callback` and `http://localhost:3000/auth/callback`

---

## 2. Telegram bot setup (5 min)

### Create the bot
- Message [@BotFather](https://t.me/BotFather) → `/newbot`
- Choose name: "Obsidia Alerts"
- Choose handle: `@ObsidiaAlertsBot` (or similar — must end in `Bot`)
- Save the bot token

### Get your admin chat ID
- Message your new bot once (any text)
- Visit `https://api.telegram.org/bot<TOKEN>/getUpdates`
- Copy `chat.id` from the JSON — this is your founder admin chat ID

---

## 3. Frontend deploy — Vercel (10 min)

```bash
cd web
vercel link        # connect to your Vercel project
vercel env add NEXT_PUBLIC_SUPABASE_URL
vercel env add NEXT_PUBLIC_SUPABASE_ANON_KEY
vercel env add NEXT_PUBLIC_API_URL          # https://api.obsidia.fi
vercel env add TELEGRAM_BOT_TOKEN production # server-only
vercel env add TELEGRAM_ADMIN_CHAT_ID production
vercel env add STRIPE_SECRET_KEY production
vercel --prod
```

Domain → add `obsidia.fi` and `www.obsidia.fi` in Vercel project settings.
Update Supabase redirect URLs to match.

---

## 4. Backend deploy — Hetzner CPX21 ($6/mo) or Fly.io free tier (15 min)

### One-time setup on the box
```bash
# SSH into box
sudo apt-get update && sudo apt-get install -y python3.12 python3-pip git
git clone https://github.com/your-org/obsidia.git /opt/obsidia
cd /opt/obsidia
pip3 install -r requirements.txt
cp .env.example .env  # edit with your secrets
```

### .env (root, NEVER commit)
```bash
# REQUIRED for backend
SUPABASE_URL=https://YOUR_PROJECT.supabase.co
SUPABASE_SERVICE_ROLE_KEY=eyJhbGci...
ANTHROPIC_API_KEY=sk-ant-...

# Telegram
TELEGRAM_BOT_TOKEN=...
TELEGRAM_ADMIN_CHAT_ID=...

# CORS — let Vercel hit FastAPI
CORS_ORIGINS=https://obsidia.fi,https://www.obsidia.fi
```

### Pull historical data (overnight, one time + daily refresh)
```bash
# First run — pulls everything
python scripts/pull_ohlcv.py

# Set up daily refresh in cron
crontab -e
# Add:
# 0 3 * * *  cd /opt/obsidia && /usr/bin/python3 scripts/pull_ohlcv.py --refresh >> /var/log/obsidia/pull.log 2>&1
```

### Run FastAPI as a systemd service
Create `/etc/systemd/system/obsidia-api.service`:

```ini
[Unit]
Description=Obsidia FastAPI backend
After=network.target

[Service]
Type=simple
User=ubuntu
WorkingDirectory=/opt/obsidia
EnvironmentFile=/opt/obsidia/.env
ExecStart=/usr/bin/python3 -m uvicorn src.dashboard.app:app --host 0.0.0.0 --port 8000 --workers 2
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl enable --now obsidia-api
sudo systemctl status obsidia-api    # verify
```

### Run alerts worker as a daemon
Create `/etc/systemd/system/obsidia-alerts.service`:

```ini
[Unit]
Description=Obsidia live alerts worker
After=network.target obsidia-api.service

[Service]
Type=simple
User=ubuntu
WorkingDirectory=/opt/obsidia
EnvironmentFile=/opt/obsidia/.env
ExecStart=/usr/bin/python3 -m src.workers.alerts_worker --interval 60
Restart=always
RestartSec=30

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl enable --now obsidia-alerts
sudo journalctl -u obsidia-alerts -f   # tail logs
```

### Reverse proxy (nginx)
```nginx
server {
    listen 443 ssl http2;
    server_name api.obsidia.fi;
    ssl_certificate /etc/letsencrypt/live/api.obsidia.fi/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/api.obsidia.fi/privkey.pem;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

```bash
sudo certbot --nginx -d api.obsidia.fi
```

---

## 5. Verify end-to-end (10 min)

### Checklist
- [ ] Land on <https://obsidia.fi> — page loads, no console errors
- [ ] Click "Join waitlist" → submit a test email → check Telegram for the founder ping
- [ ] Sign in with Google → land on `/app/dashboard` with empty state
- [ ] Create a strategy in `/app/strategies/new` → click "Run backtest"
  - FastAPI logs: `Backtest [SOL/USDT 15m]` line
  - UI: results page renders equity curve + trade table
  - Click "Save strategy" → routes to `/app/strategies/<id>` → shown in Supabase
- [ ] Set the strategy to `live` (in Supabase or via UI)
- [ ] Wait 1-2 minutes → if conditions match the latest bar:
  - `alerts_worker` logs: `✓ FIRED ...`
  - `alerts` table row appears in Supabase
  - Telegram message arrives with AI brief
- [ ] Check `/app/alerts` → alert visible with AI summary

### Health probes for monitoring
```bash
curl https://api.obsidia.fi/api/health      # → {"status":"ok"}
curl https://obsidia.fi/api/waitlist        # → {"count":N}
```

Wire these into BetterUptime / Healthchecks.io for 24/7 monitoring.

---

## 6. Day-2 ops

### Logs
- FastAPI: `journalctl -u obsidia-api -f`
- Alerts worker: `journalctl -u obsidia-alerts -f`
- OHLCV cron: `tail -f /var/log/obsidia/pull.log`
- Frontend: Vercel dashboard → Logs tab

### Backups
- Supabase has automatic daily backups (paid tier)
- Parquet files: rsync to S3 weekly
  ```bash
  aws s3 sync /opt/obsidia/data/ohlcv s3://obsidia-backups/ohlcv --delete
  ```

### Adding a new symbol
```bash
python scripts/pull_ohlcv.py --symbols NEW/USDT
```
Auto-updates `ohlcv_meta` so the dashboard sees it immediately.

### Rotating Supabase service role key
1. Supabase → Settings → API → Reset service_role key
2. Update `.env` on backend box
3. `sudo systemctl restart obsidia-api obsidia-alerts`

### Scaling the alerts worker
At 100+ live strategies, switch from polling to a queue:
- Move `evaluate_strategy` into a Celery / RQ task
- Trigger from a 1-min cron or Supabase realtime listener on `strategies` updates

---

## 7. Production checklist

Before announcing publicly:

- [ ] All env vars set on Vercel + backend
- [ ] Supabase RLS verified on all tables: `select tablename, rowsecurity from pg_tables where schemaname = 'public';`
- [ ] Google OAuth tested on production domain
- [ ] Telegram bot replies in real time
- [ ] Stripe in test mode → test purchase → webhook hits
- [ ] Privacy / Terms / Disclaimer pages reachable
- [ ] OG image renders on social previews ([metatags.io](https://metatags.io/))
- [ ] Favicon shows on bookmarks
- [ ] /api/health returns 200
- [ ] Sentry hooked on frontend + backend
- [ ] Daily OHLCV pull cron tested
- [ ] Alerts worker survives a crash (`systemctl restart` + reconnect)
- [ ] Database backups confirmed
- [ ] DMARC/SPF/DKIM on `obsidia.fi` for transactional email

---

## Reference: file map

| Component | Location |
|---|---|
| Frontend | `web/` (Next.js 16, Tailwind 4, shadcn) |
| FastAPI app | `src/dashboard/app.py` |
| DSL executor | `src/services/dsl_executor.py` |
| OHLCV reader | `src/services/ohlcv_reader.py` |
| Supabase client (server) | `src/services/supabase_client.py` |
| AI brief | `src/services/ai_brief.py` |
| Telegram | `src/services/telegram.py` (Python) + `web/src/lib/telegram.ts` (TS) |
| Live alerts worker | `src/workers/alerts_worker.py` |
| OHLCV pull cron | `scripts/pull_ohlcv.py` |
| DB schema | `docs/SCHEMA.sql` |
| Punchlist | `docs/LAUNCH_PUNCHLIST.md` |
| Spec | `docs/IMPLEMENTATION.md` |
