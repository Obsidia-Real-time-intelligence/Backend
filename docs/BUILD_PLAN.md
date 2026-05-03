# Obsidia — Platform Build Plan

A single source of truth for what we're building, how it's structured, and what ships when.

---

## Table of Contents
1. [Product Definition](#1-product-definition)
2. [Architecture Overview](#2-architecture-overview)
3. [Repository Strategy](#3-repository-strategy)
4. [Tech Stack Decisions](#4-tech-stack-decisions)
5. [Build Phases](#5-build-phases)
6. [Database Schema](#6-database-schema)
7. [API Contracts](#7-api-contracts)
8. [Auth Flow](#8-auth-flow)
9. [Deployment Strategy](#9-deployment-strategy)
10. [Environment Variables](#10-environment-variables)
11. [Security & Rate Limiting](#11-security--rate-limiting)
12. [Open Decisions](#12-open-decisions)

---

## 1. Product Definition

### What Obsidia Is
Trading intelligence infrastructure for the on-chain economy. Real-time market signals, whale alerts, liquidation cascades, AI-driven analysis, and an open-source backtester — built natively for Solana.

### What It Is Not
- Not a signal service (we don't tell people what to trade)
- Not a managed trading fund (we don't touch user capital)
- Not a copy-trading platform (no agent marketplace until proven traction)

### Core Value Proposition
> "We surface what the market is doing. You decide what to do about it."

### Initial Audience
- **Phase 1:** Solana retail traders (India + global)
- **Phase 2:** Quant traders, dev tool users
- **Phase 3:** DeFi protocols, institutional API consumers

---

## 2. Architecture Overview

### The Macho Combo

```
                    ┌──────────────────────┐
                    │      Browser         │
                    └──────────┬───────────┘
                               │ HTTPS
                               ↓
                    ┌──────────────────────┐
                    │   Next.js (Vercel)   │  ← Public-facing
                    │   • Landing page     │
                    │   • Auth & dashboard │
                    │   • Server Actions   │
                    │   • Waitlist forms   │
                    └──────────┬───────────┘
                               │
                ┌──────────────┴──────────────┐
                ↓                             ↓
      ┌──────────────────┐         ┌──────────────────────┐
      │  Supabase / DB   │         │  FastAPI (Railway)   │  ← Private
      │  • Users         │         │  • Trading engine    │
      │  • Waitlist      │         │  • Backtester        │
      │  • Strategies    │         │  • Signal collectors │
      │  • Backtest jobs │         │  • AI analysis       │
      └──────────────────┘         └──────────────────────┘
                                             │
                                             ↓
                                    ┌──────────────────────┐
                                    │  External Services   │
                                    │  • Binance / Helius  │
                                    │  • Coinglass / Jito  │
                                    │  • Groq / Anthropic  │
                                    └──────────────────────┘
```

### Layer Responsibilities

| Layer | Responsibility |
|---|---|
| **Next.js (Vercel)** | Everything user-facing — UI, auth, sessions, forms, dashboards |
| **FastAPI (Railway)** | Trading logic, backtester, signal engine, AI inference, data collectors |
| **Supabase** | Postgres for users + waitlist + strategies, Auth provider, real-time subscriptions |
| **External APIs** | Market data, AI providers, on-chain data |

### Key Architectural Decisions

| Decision | Choice | Why |
|---|---|---|
| Frontend | Next.js 15 App Router | Server Components, SEO, mature ecosystem |
| Backend | FastAPI (existing) | Already built, perfect for trading/ML |
| DB | Supabase Postgres | Free tier, includes Auth, real-time |
| Auth | Supabase Auth (or Clerk) | Drop-in, social login, JWT |
| FastAPI ↔ Next.js | Internal token + private network | Hidden from public |
| Deploy frontend | Vercel | Best Next.js host |
| Deploy backend | Railway / Fly.io | Easy Python deploy |
| Domain | Cloudflare Registrar | At-cost pricing |

---

## 3. Repository Strategy

### Recommendation: Two Repos

```
github.com/Captain272/obsidia-web     ← Next.js frontend
github.com/Captain272/obsidia-api     ← FastAPI backend (rename from trade-bot)
```

**Why two repos:**
- Independent deploy cycles
- Independent CI/CD
- Cleaner permissions (frontend dev can work without trading code)
- Standard pattern at scale

**Alternative: Monorepo (Turborepo)**
- All in one repo, separated by `apps/web` and `apps/api`
- Slightly more complex setup, but easier dependency sharing
- Defer this until you actually need it

**For v1: Two repos. Migrate to monorepo later if needed.**

### Existing Codebase Path
```
trade-bot/  →  rename to  →  obsidia-api/
                              ↓
                     Strip out the dashboard templates
                     (move them to obsidia-web)
                     Keep all trading logic
                     Keep all collectors
                     Keep the backtester
                     Add internal-token middleware
```

---

## 4. Tech Stack Decisions

### Frontend (obsidia-web)

| Concern | Choice |
|---|---|
| Framework | Next.js 15 (App Router) |
| Language | TypeScript |
| Styling | Tailwind CSS |
| UI components | shadcn/ui |
| Animation/effects | Magic UI + Aceternity UI |
| Forms | react-hook-form + zod |
| State | React Server Components (default), Zustand if needed |
| Auth client | `@supabase/ssr` |
| HTTP to FastAPI | Native `fetch()` from Server Actions only |
| Deploy | Vercel |

### Backend (obsidia-api)

| Concern | Choice |
|---|---|
| Framework | FastAPI (existing) |
| Language | Python 3.11+ |
| Server | Uvicorn |
| Trading logic | Pandas + ccxt + custom signal engine |
| AI providers | Groq → Azure OpenAI → Google → Anthropic (existing fallback chain) |
| Background jobs | Python asyncio (existing), Celery later if needed |
| Storage | Existing JSON files for trade history |
| Deploy | Railway or Fly.io |

### Database

| Concern | Choice |
|---|---|
| Provider | Supabase (Postgres) |
| ORM | Drizzle on Next.js side (server actions) |
| Direct DB access from FastAPI | Optional — can stay file-based for v1 |
| Real-time updates | Supabase Realtime subscriptions |

### Auth

| Concern | Choice |
|---|---|
| Provider | Supabase Auth (cheaper, integrates with DB) |
| Login methods | Email magic link + Google OAuth + X (Twitter) OAuth |
| Session strategy | JWT cookies via `@supabase/ssr` |
| Protected routes | Next.js middleware |

**Alternative auth:** Clerk ($25/mo at scale, prettier UI). Pick Supabase for now — free, sufficient.

### Domain & DNS

| Item | Value |
|---|---|
| Primary domain | `obsidia.fi` (registered at Cloudflare) |
| Frontend | `obsidia.fi` → Vercel |
| API | `api.obsidia.fi` → Railway (private behind token) |
| SNS handle | `obsidia.sol` (optional, for on-chain identity) |

---

## 5. Build Phases

### Phase 0 — Foundation (This Week)

**Goal:** Validate demand. Ship a landing page + waitlist.

| Day | Task |
|---|---|
| Mon | Spin up `obsidia-web` Next.js project. Set up Tailwind + shadcn. |
| Mon | Buy `obsidia.fi` on Cloudflare. |
| Tue | Build landing page (hero + capabilities + manifesto + waitlist). |
| Tue | Set up Supabase project. Create `waitlist` table. |
| Wed | Connect waitlist form → Supabase. Deploy to Vercel. |
| Wed | LAUNCH — post launch thread, share in Discord/Reddit. |
| Thu-Fri | Engagement, monitor signups. |
| Sat | DM strategy. |
| Sun | Review metrics. Decide if Phase 1 starts. |

**Deliverables:** Live landing page, working waitlist, no auth yet, no FastAPI integration yet.

---

### Phase 1 — Connect The Brain (Week 2-3)

**Goal:** Pipe FastAPI data into the public dashboard.

- Add internal-token middleware to FastAPI
- Deploy FastAPI to Railway as `api.obsidia.fi` (private)
- Next.js Server Components fetch from FastAPI internal endpoints
- Public dashboard at `/dashboard` shows live confluence score, paper trading scoreboard
- No login required for public dashboard (transparency play)

**Deliverables:** Public live dashboard with real data flowing through Next.js.

---

### Phase 2 — Auth + User Accounts (Week 3-4)

**Goal:** Users can sign up, see a personalized view.

- Supabase Auth integrated (email + Google + X)
- Login / Signup pages
- Protected `/app/*` routes via Next.js middleware
- User's email saved on signup
- Welcome email via Resend (transactional)

**Deliverables:** Working auth, protected dashboard area, "logged in vs anonymous" UX.

---

### Phase 3 — User-Facing Backtester (Week 4-6)

**Goal:** Users can configure and run their own backtests.

- `/app/backtester` UI — strategy params form
- Server Action posts to FastAPI `/internal/backtest`
- FastAPI runs backtest in background worker, returns job ID
- Next.js polls or subscribes to job status via Supabase Realtime
- Results saved to `backtest_results` table
- User sees equity curve, win rate, trade list, can save/share

**Deliverables:** Hosted backtester. Users run their own strategies.

---

### Phase 4 — Premium Tiers + Payments (Month 2-3)

**Goal:** Revenue.

- Stripe integration
- Three tiers: Free / Pro ($19) / Intel ($49)
- Tier gating on features (more backtests, custom alerts, API access)
- Indian payments via Razorpay or Stripe India

**Deliverables:** Paid product. First paying customer.

---

### Phase 5 — Marketplace (Month 6+, Optional)

**Goal:** Other creators publish strategies. Platform fee model.

Defer this. Only build if Phases 1-4 prove traction.

---

## 6. Database Schema

### `waitlist` (Phase 0)
```sql
create table waitlist (
  id uuid primary key default gen_random_uuid(),
  email text unique not null,
  problem_statement text,
  trading_focus text, -- 'spot' | 'perps' | 'both'
  source text,        -- 'twitter' | 'reddit' | 'discord' | 'direct'
  created_at timestamptz default now()
);
```

### `users` (Phase 2 — managed by Supabase Auth)
```
auth.users  (Supabase manages this)
  id, email, created_at, ...

public.profiles (we extend it)
  user_id (references auth.users),
  username text unique,
  display_name text,
  avatar_url text,
  tier text default 'free',  -- 'free' | 'pro' | 'intel'
  created_at timestamptz
```

### `strategies` (Phase 3)
```sql
create table strategies (
  id uuid primary key default gen_random_uuid(),
  user_id uuid references auth.users not null,
  name text not null,
  description text,
  config jsonb not null,  -- entry rules, exit rules, params
  is_public boolean default false,
  created_at timestamptz default now(),
  updated_at timestamptz default now()
);
```

### `backtest_jobs` (Phase 3)
```sql
create table backtest_jobs (
  id uuid primary key default gen_random_uuid(),
  user_id uuid references auth.users not null,
  strategy_id uuid references strategies,
  status text not null,  -- 'queued' | 'running' | 'complete' | 'failed'
  config jsonb not null,
  result jsonb,          -- equity curve, trades, metrics
  error text,
  created_at timestamptz default now(),
  completed_at timestamptz
);
```

### `subscriptions` (Phase 4)
```sql
create table subscriptions (
  user_id uuid references auth.users primary key,
  stripe_customer_id text,
  stripe_subscription_id text,
  tier text not null,
  status text not null,  -- 'active' | 'past_due' | 'canceled'
  current_period_end timestamptz,
  created_at timestamptz default now()
);
```

---

## 7. API Contracts

### Next.js → FastAPI (Internal)

All requests go from Next.js Server Actions / Server Components only.
Header: `X-Internal-Token: <secret>`

#### `POST /internal/backtest`
```ts
// Request
{
  strategy_id: string,
  config: {
    timeframe: '4h',
    rsi_threshold: 65,
    bb_period: 20,
    bb_std: 2,
    sl_atr_mult: 2,
    tp_atr_mult: 2,
    leverage: 3,
    direction: 'short' | 'long' | 'both',
    months: 6
  }
}

// Response (immediate)
{
  job_id: string,
  status: 'queued'
}
```

#### `GET /internal/backtest/{job_id}`
```ts
// Response (when complete)
{
  status: 'complete',
  result: {
    win_rate: 0.84,
    equity_pnl_pct: 12.78,
    profit_factor: 5.71,
    sharpe: 5.22,
    max_drawdown: 0.01,
    trades: [...],
    equity_curve: [...]
  }
}
```

#### `GET /internal/signals/live`
```ts
// Real-time signals for the live dashboard
{
  confluence_score: 14,
  tier: 'red',
  direction: 'bearish',
  active_signals: [...],
  ticker: { sol_price: 82.34, btc_price: 95000 },
  last_update: '2026-04-20T12:34:56Z'
}
```

### Public API (Future, Phase 4+)

`api.obsidia.fi/public/v1/*` with rate limiting + API keys.

---

## 8. Auth Flow

### Signup
1. User clicks "Get Started" → `/auth/signup`
2. Enters email or clicks "Continue with Google"
3. Supabase Auth handles flow, redirects back with session
4. Next.js middleware reads session, creates row in `profiles` if first time
5. Redirect to `/app/dashboard`

### Protected Routes
```ts
// middleware.ts
import { createServerClient } from '@supabase/ssr'

export async function middleware(req: NextRequest) {
  const supabase = createServerClient(...)
  const { data: { user } } = await supabase.auth.getUser()

  if (!user && req.nextUrl.pathname.startsWith('/app')) {
    return NextResponse.redirect(new URL('/auth/login', req.url))
  }
}

export const config = {
  matcher: ['/app/:path*']
}
```

### FastAPI Side
FastAPI doesn't handle user auth directly. Next.js Server Actions verify the user, then call FastAPI with internal token + user_id in body.

---

## 9. Deployment Strategy

### Frontend (Vercel)
- Push to `main` branch on `obsidia-web` → auto-deploys
- Preview deploys on every PR
- Environment variables set in Vercel dashboard
- Custom domain `obsidia.fi` connected
- Cost: free tier sufficient for v1, then $20/mo Pro

### Backend (Railway or Fly.io)
- Push to `main` on `obsidia-api` → auto-deploys
- Single Dockerfile-based deploy
- Custom domain `api.obsidia.fi`
- Internal-only access (token-protected)
- Cost: $5-20/mo on Railway

### Database (Supabase)
- Free tier: 500MB DB, 50K monthly active users, 2GB storage
- Sufficient through Phase 3
- Pro tier: $25/mo when needed

### CDN / DNS (Cloudflare)
- Domain registration
- DNS management
- Free SSL
- Cost: ~$10/yr for `.com`, ~$30/yr for `.fi`

---

## 10. Environment Variables

### `obsidia-web/.env.local`
```bash
# Supabase
NEXT_PUBLIC_SUPABASE_URL=...
NEXT_PUBLIC_SUPABASE_ANON_KEY=...
SUPABASE_SERVICE_ROLE_KEY=...   # server-side only

# FastAPI (internal)
FASTAPI_INTERNAL_URL=https://api.obsidia.fi
FASTAPI_INTERNAL_TOKEN=...

# Email (transactional)
RESEND_API_KEY=...

# Stripe (Phase 4)
STRIPE_SECRET_KEY=...
NEXT_PUBLIC_STRIPE_PUBLISHABLE_KEY=...
STRIPE_WEBHOOK_SECRET=...
```

### `obsidia-api/.env`
(Existing keys retained)
```bash
# Internal auth
INTERNAL_API_TOKEN=...

# Existing
GROQ_API_KEY=...
AZURE_OPENAI_API_KEY=...
COINGLASS_API_KEY=...
HELIUS_API_KEY=...
SOLANA_PRIVATE_KEY=...
... (etc)
```

---

## 11. Security & Rate Limiting

### Public APIs (None for now)
If we expose any in Phase 4+:
- API keys per user
- Rate limit: 60 req/min for Free, 600 for Pro
- Tools: `slowapi` on FastAPI

### Internal APIs
- Token auth required
- IP allow-list to Vercel egress IPs (optional, paranoid mode)

### Frontend
- Server Actions only — never expose `SUPABASE_SERVICE_ROLE_KEY` client-side
- All form inputs validated with `zod`
- CSRF: handled by Next.js Server Actions automatically

### Database
- Row Level Security (RLS) on all user tables
- Service role used only in Server Actions

### Secrets
- All secrets in Vercel / Railway env vars
- Nothing committed to git
- Rotate tokens quarterly

---

## 12. Open Decisions

| Decision | Options | Default | When to Decide |
|---|---|---|---|
| Auth provider | Supabase vs Clerk | Supabase | Phase 2 |
| Email provider | Resend vs SendGrid | Resend | Phase 2 |
| Payment provider (India) | Razorpay vs Stripe India | TBD | Phase 4 |
| Background job queue | asyncio vs Celery vs Inngest | asyncio | Phase 3 if scale demands |
| Analytics | Vercel Analytics vs Plausible vs PostHog | Vercel Analytics + PostHog | Phase 1 |
| Error tracking | Sentry vs Highlight | Sentry | Phase 1 |
| User feedback | Canny vs custom | Canny | Phase 2 |
| Repo strategy | Two repos vs monorepo | Two repos | Now |

---

## Appendix: Time Estimates

| Phase | Total Hours | Calendar Time |
|---|---|---|
| Phase 0 (Foundation) | 15-20 | 1 week |
| Phase 1 (Connect Brain) | 20-30 | 2 weeks |
| Phase 2 (Auth) | 15-20 | 1 week |
| Phase 3 (User Backtester) | 40-60 | 2-3 weeks |
| Phase 4 (Payments) | 30-40 | 2-3 weeks |

**To paid product: ~12-15 weeks of focused solo work.**

---

## Appendix: Cost Estimates

### Phase 0-2 (months 1-2)
- Domain: $30/yr
- Vercel: free
- Supabase: free
- Railway: $5-10/mo
- Cloudflare: free
- **~$40/mo total**

### Phase 3-4 (months 3-6)
- Vercel Pro: $20/mo
- Supabase Pro: $25/mo (when needed)
- Railway: $20/mo
- Stripe fees: 2.9% + $0.30 per transaction
- Resend: $20/mo
- Sentry: $26/mo (or free tier)
- **~$100/mo total**

---

*Last updated: April 20, 2026*
*Owner: [Your Name]*
*Project: Obsidia — Trading Intelligence Infrastructure*
