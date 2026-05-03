# Launch Punchlist

Single source of truth for what's left before Obsidia is a real product, in
priority order. Each item: **status** · **owner** · **estimate** · **what
blocks it**. Mark items `✅ done` as you finish. Don't add new items at the
top — append to the right tier.

> **Definition of "done"**: works end-to-end on production for at least one
> real user, not "endpoint exists." If it can't be demoed in one click, it's
> not done.

---

## 🔴 P0 — Blockers for grant submission / demo

These break the core narrative. Without them the pitch is theater.

| # | Task | Status | Estimate | What blocks it |
|---|---|---|---|---|
| 1 | Run [`docs/SCHEMA.sql`](SCHEMA.sql) in Supabase to create all tables | ⬜ Pending user | 5 min | Nothing — user runs it |
| 2 | Pull 5yr OHLCV (SOL/BTC/ETH/JUP/PYTH × 6 TFs) into Parquet | ⬜ Pending | 4h (overnight script) | Nothing |
| 3 | FastAPI `/api/backtests` endpoint — wire `backtester_v2.py` to accept DSL JSON, return result | ⬜ Pending | 6h | Nothing |
| 4 | Frontend: swap `useRunBacktest` mock for real call → save result to `backtests` table | ⬜ Pending | 1h | (3) |
| 5 | Live worker `worker_alerts.py` — eval saved strategies each minute, insert to `alerts` table | ⬜ Pending | 1d | Nothing |
| 6 | AI brief generation — Claude call per alert, store in `ai_briefs` | ⬜ Pending | 4h | (5) |
| 7 | Telegram delivery for one alert — uses existing bot token | ⬜ Pending | 2h | (5), (6) |
| 8 | Notify-self on waitlist signup (Telegram ping to founder) | ⬜ Pending | 30 min | Nothing |
| 9 | Privacy + Terms + Risk disclosure pages | ⬜ Pending | 2h | Nothing |
| 10 | Favicon + OG image (purple shard PNG, 512×512) | ⬜ Pending | 30 min | Nothing |

---

## 🟠 P1 — Core UX gaps (next 14 days)

The app feels half-built without these. Each is small but compounds.

| # | Task | Status | Estimate |
|---|---|---|---|
| 11 | "Edit strategy" route + form pre-fill | ⬜ Pending | 3h |
| 12 | Pause / Activate / Delete buttons on strategy detail (wire `useUpdateStrategyStatus`) | ⬜ Pending | 1h |
| 13 | Mark alert as read on detail-page open | ⬜ Pending | 30 min |
| 14 | First-run onboarding — empty dashboard shows 3-step wizard | ⬜ Pending | 4h |
| 15 | Search bar in topbar — actual search across strategies + symbols + alerts | ⬜ Pending | 4h |
| 16 | Bell icon → in-app notification dropdown reading from `notifications` table | ⬜ Pending | 3h |
| 17 | Mobile sidebar — `Sheet` from shadcn, hamburger trigger | ⬜ Pending | 2h |
| 18 | Live SOL/BTC ticker via Binance WebSocket (replace hardcoded $84.06) | ⬜ Pending | 3h |
| 19 | Real S/R zones from `sr_zones` table (replace hardcoded array on dashboard) | ⬜ Pending | 1h |
| 20 | `htf_filter` UI in strategy builder (the MTF block from spec) | ⬜ Pending | 6h |

---

## 🟡 P2 — Trust + monetization (next 30 days)

These don't block users but block revenue and credibility.

| # | Task | Status | Estimate |
|---|---|---|---|
| 21 | Stripe Checkout real implementation — replace `/api/checkout` stub | ⬜ Pending | 1d |
| 22 | Stripe webhook → update `profiles.plan` on subscription events | ⬜ Pending | 4h |
| 23 | Subscription tier UI in `/app/settings` — show current plan, manage payment | ⬜ Pending | 3h |
| 24 | Marketplace subscribe flow — Stripe + write to `subscriptions` table | ⬜ Pending | 6h |
| 25 | Creator payouts — 70/30 revenue split, monthly Stripe Connect transfer | ⬜ Pending | 2d |
| 26 | Email confirmation on waitlist (Resend) | ⬜ Pending | 2h |
| 27 | Daily AI brief newsletter (Resend cron) | ⬜ Pending | 1d |
| 28 | Status page (status.obsidia.fi via BetterUptime or self-hosted) | ⬜ Pending | 2h |
| 29 | Sentry error tracking on frontend + backend | ⬜ Pending | 2h |
| 30 | PostHog or Vercel Analytics | ⬜ Pending | 1h |

---

## 🟢 P3 — Marketing + content (parallel, next 30 days)

These don't ship in code but make the codebase mean something.

| # | Task | Status | Estimate |
|---|---|---|---|
| 31 | Demo Loom (3 min): backtest → alert → AI brief flow | ⬜ Pending | 2h |
| 32 | Public read-only dashboard at `obsidia.fi/demo` — no login, shows live data | ⬜ Pending | 4h |
| 33 | `/blog` route + first 3 posts (24mo backtest verdict, MTF no-lookahead, founder note) | ⬜ Pending | 6h |
| 34 | `/changelog` auto-pulled from git tags | ⬜ Pending | 2h |
| 35 | `/docs` — strategy DSL spec + API reference | ⬜ Pending | 1d |
| 36 | Twitter automation — post a backtest verdict every Monday | ⬜ Pending | 4h |
| 37 | Press kit page with logos / palette / screenshots | ⬜ Pending | 2h |

---

## 🔵 P4 — Solana-native features (after MRR > $1k)

Defer until paying users exist. Don't build before need.

| # | Task | Status | Estimate |
|---|---|---|---|
| 38 | Drift one-click execution from alert detail | ⬜ Pending | 3d |
| 39 | Jupiter Perps execution path | ⬜ Pending | 3d |
| 40 | Wallet connect (Phantom / Backpack) | ⬜ Pending | 1d |
| 41 | On-chain proof-of-strategy (publish strategy hash to Solana) | ⬜ Pending | 1w |
| 42 | Strategy NFT — mint a creator's strategy as proof-of-authorship | ⬜ Pending | 1w |

---

## ⚫ P5 — Backlog / nice-to-have

Ideas to keep but not act on.

- Strategy forking (clone + tweak someone else's)
- Backtest comparison view (run A vs B side-by-side)
- Natural-language strategy input ("buy SOL when RSI<30")
- Strategy versioning + diff view
- Team accounts / shared strategies
- Mobile native app (React Native)
- API rate limiting + Quant tier API access
- Custom data ingestion (Quant tier)
- ClickHouse for analytics queries
- Webhook receiver for TradingView alerts → Obsidia strategies

---

## 🟣 Active work tracking

When working an item, move it here. One in-progress at a time.

> Currently working: _none_ · _Updated 2026-05-03_

---

## 📊 Burn-down

```
Week 1 target: P0 items 1-10 done   → real backtest + alert + Telegram loop
Week 2 target: P1 items 11-20 done  → app feels production
Week 3 target: P2 items 21-25 done  → can take payment
Week 4 target: P2 items 26-30 done  → ops + analytics live
                                    → Submit grants with traction numbers
```
