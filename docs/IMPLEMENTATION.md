# Obsidia v2 — Implementation Spec

Authoritative implementation reference for the v2 pivot. Supersedes prior
"AI trading bot" framing. References [BUILD_PLAN.md](BUILD_PLAN.md) and
[ARCHITECTURE.md](ARCHITECTURE.md) for legacy/infra context.

> **One-line positioning:** The honest backtester for Solana traders.
> Bring your strategy → we test it on 5 years of real-fee data →
> alert you when it fires live → AI co-pilot explains what's happening.

---

## Table of Contents

1. [Product Pivot — What Changed](#1-product-pivot--what-changed)
2. [Three Pillars](#2-three-pillars)
3. [Target User & Pricing](#3-target-user--pricing)
4. [System Architecture](#4-system-architecture)
5. [Data Model](#5-data-model)
6. [Strategy DSL](#6-strategy-dsl)
7. [Multi-Timeframe Alignment (MTF)](#7-multi-timeframe-alignment-mtf)
8. [Build Phases](#8-build-phases)
9. [What We Stop Building](#9-what-we-stop-building)
10. [Open Decisions](#10-open-decisions)

---

## 1. Product Pivot — What Changed

| Before | After |
|---|---|
| "AI trading bot for SOL" | "Honest backtester + alert engine for Solana traders" |
| Custom Lightweight Charts dashboard | Embed TradingView widget; we add markers/levels via TV's API |
| We run our strategies | **Customers** bring/build their own strategies |
| 24mo of 15m SOL data | **5 years × {1m, 5m, 15m, 1h, 4h, 1d}** across SOL/BTC/ETH/JUP/PYTH (+ more) |
| Single-timeframe strategies | First-class **MTF alignment** with no-lookahead guarantees |
| "Buy our bot" | "Co-pilot — humans stay in control. Backtest, alert, optionally execute." |

**Why this works:**
- TradingView already won the chart race. Don't fight there.
- The "honest backtester" position is genuinely under-served — every Pine
  script promises 84% WR, none survive real fees on long history.
- Multi-timeframe alignment without lookahead is technically hard and
  badly modeled by every retail backtester. Defensible moat.

---

## 2. Three Pillars

### Pillar 1 — Honest Backtester (the moat)

- 5 years of OHLCV: SOL/USDT, BTC/USDT, ETH/USDT, JUP/USDT, PYTH/USDT
  (extend to 20+ pairs over time)
- Timeframes: 1m, 5m, 15m, 1h, 4h, 1d
- **Real Jupiter Perps fees** (0.07% per fill = 0.14% RT) baked in
- **Real Drift / Hyperliquid fee tables** as alternate venues
- Realistic slippage (0.05% adverse default, configurable)
- Funding rate cost modeling on holds > 8h
- No lookahead, next-bar entry, intra-bar SL/TP
- Output: equity curve, MDD, PF, Sharpe, monthly P&L heatmap, trade ledger

### Pillar 2 — Strategy Alert Engine (daily-use hook)

- Customer saves a strategy → runs against live data 24/7
- Entry condition fires → Telegram + Discord + Email alert within 60s
- Alert payload: chart screenshot (TV API), AI brief, suggested entry/SL/TP
- Customer chooses: paper-trade / copy entry / one-click execute on Drift
- This is what they pay $29/mo for

### Pillar 3 — AI Co-pilot (upsell + retention)

- Claude-powered brief on every alert: synthesizes 16+ signals into plain English
- Daily morning brief covering all customer's saved strategies
- "Why didn't my strategy fire today?" — explains missed conditions
- Premium feature, drives Trader-tier upgrades

---

## 3. Target User & Pricing

### Primary ICP

Active Solana perps traders, 5-50 trades/week, $5k-$100k accounts on
Drift / Jupiter / Mango. Currently uses TradingView + intuition + CT
alpha. Loses money to overtrading. ~50k people fit this profile.

### Secondary ICP

Hobbyist quants who write Pine scripts and want honest backtesting infra.

### Pricing

| Tier | Price | Limits | Target |
|---|---|---|---|
| **Free** | $0 | 3 strategies, 1yr data, 1 alert/day, daily AI brief | Top-of-funnel |
| **Pro** | $29/mo | Unlimited strategies, 5yr data, real-time alerts, all signals | Active trader |
| **Trader** | $99/mo | + AI co-pilot per alert, Drift execution, paper-trade ledger, API | Daily trader |
| **Quant** | $299/mo | + custom data, multi-account, ClickHouse query API | Pros / small funds |

Path to $10k MRR = ~330 paying customers at $30 ARPU. 0.66% conversion of TAM.

---

## 4. System Architecture

```
┌─────────────────────── FRONTEND (Next.js) ───────────────────────┐
│  obsidia.fi                                                       │
│  ├─ Marketing pages (landing, pricing, blog)                      │
│  ├─ Strategy builder (form UI → JSON DSL)                         │
│  ├─ Backtest results viewer (Recharts + TV widget for trades)     │
│  ├─ Live dashboard (TV widget + AI brief sidebar)                 │
│  └─ Alert history + portfolio view                                │
└────────────────────────────────────────────────────────────────────┘
                                  ↓ REST + WebSocket
┌──────────────────── BACKEND (FastAPI, existing) ──────────────────┐
│  /api/backtest      run a strategy on stored data                  │
│  /api/strategies    CRUD                                            │
│  /api/alerts        live alert delivery                             │
│  /api/ai-brief      Claude-powered analysis                        │
│  /api/data          OHLCV fetch (cached)                           │
└────────────────────────────────────────────────────────────────────┘
                                  ↓
┌────────────── DATA LAYER ──────────────┐    ┌─── EXTERNAL ───┐
│  Postgres: users, strategies, alerts   │    │ Binance (hist) │
│  Redis: live bar cache, rate limits    │    │ Jupiter (live) │
│  S3/Parquet: 5yr OHLCV (compressed)    │    │ Drift / HL     │
│  ClickHouse (later): analytics queries │    │ Anthropic API  │
└────────────────────────────────────────┘    └────────────────┘
                                  ↑
┌─────────── BACKGROUND WORKERS ────────────┐
│  worker_data.py    pull live OHLCV / min  │
│  worker_alerts.py  evaluate live strats   │
│  worker_ai.py      generate briefs        │
│  worker_digest.py  weekly summary emails  │
└────────────────────────────────────────────┘
```

**TradingView integration:** use the free embeddable widget on viewer
pages. We push markers/levels/zones onto the chart via TV's
`createPriceLine` API. We do NOT rebuild charting.

---

## 5. Data Model

```sql
users          (id, email, tg_chat_id, plan, stripe_customer_id, created_at)
strategies     (id, user_id, name, dsl_json, status, created_at, last_fired_at)
backtests      (id, strategy_id, params_json, result_json, created_at)
alerts         (id, strategy_id, fired_at, payload_json, delivered_at, channels)
trades_paper   (id, strategy_id, entry_price, exit_price, pnl, side, created_at)
ai_briefs      (id, alert_id, brief_text, confidence, model_used, cost_usd)
ohlcv_meta     (symbol, timeframe, first_bar, last_bar, bar_count, last_synced_at)
sr_zones       (symbol, timeframe, kind, center, low, high, touches, score, computed_at)
```

**OHLCV bars** live in Parquet on disk (S3 later), partitioned by
`symbol/timeframe/year`. Don't put 5yr × 6tf × 20 pairs in Postgres.

**SR zones** materialized table: per-symbol/per-TF S/R zones updated
hourly, joined into backtests and alert evaluation.

---

## 6. Strategy DSL

JSON schema, form-built in UI, hand-editable for power users.

### Base shape

```json
{
  "name": "Bounce after big drop",
  "symbol": "SOL/USDT",
  "timeframe": "15m",
  "entry": {
    "side": "long",
    "conditions": [
      { "type": "bar_return", "operator": "<=", "value": -0.02 }
    ]
  },
  "exit": {
    "type": "time_or_target",
    "max_hold_bars": 4,
    "stop_loss_pct": null,
    "take_profit_pct": null
  },
  "sizing": {
    "type": "fixed_notional",
    "notional_usd": 8500,
    "leverage": 1.0
  },
  "fees": {
    "venue": "jupiter_perps",
    "fee_per_fill_pct": 0.07,
    "slippage_pct": 0.05
  },
  "filters": {
    "vol_z_min": 1.0,
    "rv_quantile_min": 0.5,
    "session_utc": [13, 23]
  }
}
```

### Condition types (Phase 1)

- `bar_return` — single-bar % move
- `cumul_return` — n-bar cumulative move
- `rsi` — RSI threshold
- `bb_position` — close vs upper/lower BB
- `ema_position` — close vs EMA
- `volume_z` — volume z-score
- `sr_proximity` — distance to nearest S/R zone (uses `sr_zones` table)
- `divergence` — RSI/MACD divergence flag

### htf_filter block (Phase 1 stub, Phase 4 active)

See [Section 7](#7-multi-timeframe-alignment-mtf) for full spec.

---

## 7. Multi-Timeframe Alignment (MTF)

### The concept

Trading on a single timeframe gives lots of small wins/losses that cancel
out — break-even or worse. The fix is two timeframes used together:

- **Higher timeframe (HTF)** finds a key level (S/R, supply/demand, MA,
  order block). This sets your bias and target.
- **Lower timeframe (LTF)** waits for confirmation at that level
  (structure shift, engulfing candle, smaller imbalance, OTE).

Why it works: enter on LTF (tight stop) but target the next HTF level
(big reward). 5R+ trades instead of 1.3-2R, less holding time, entries
on expansion not consolidation.

### Standard pairings (UI presets)

```python
PAIRINGS = {
    "scalp":          {"htf": "15m", "ltf": "1m"},
    "intraday_fast":  {"htf": "1h",  "ltf": "5m"},
    "intraday":       {"htf": "4h",  "ltf": "15m"},
    "swing":          {"htf": "1d",  "ltf": "1h"},
    "position":       {"htf": "1w",  "ltf": "4h"},
}
```

UI: customer picks pairing from dropdown → DSL auto-fills both timeframes.

### Alignment rule

The size/strength of LTF confirmation must match the size of HTF level.
Don't pair a major HTF zone (×15 touches) with a tiny LTF candle.
Implementation: `trigger_size_atr` minimum, scaled by HTF zone strength.

### DSL extension

```json
{
  "name": "MTF: 4H S/R + 15m structure shift",
  "symbol": "SOL/USDT",
  "timeframe": "15m",                         // ← LTF: entry trigger

  "htf_filter": {                             // ← Optional MTF block
    "timeframe": "4h",                        // ← HTF: bias + target
    "bias_source": "sr_zone_proximity",       // sr_zone | ema | structure | order_block | fib
    "bias_rules": [
      {
        "type": "near_support",
        "max_distance_pct": 0.5,              // price within 0.5% of HTF support
        "min_zone_strength": 5                // ≥5 touches on 4H S/R
      }
    ],
    "target_source": "next_htf_level",        // TP placed at next 4H zone
    "alignment_check": {
      "trigger_size_atr": 0.7,                // confirmation candle ≥ 0.7×ATR
      "rule": "trigger_must_match_zone"       // small candle + huge HTF zone = reject
    }
  },

  "entry": { /* LTF trigger */ },
  "exit": {
    "type": "htf_target_or_time",             // TP = HTF level (not %)
    "max_hold_bars": 16,
    "stop_loss_atr": 1.0
  }
}
```

### Critical: no-lookahead enforcement

**Most "MTF backtesters" cheat — they peek at future HTF data.** Pine
Script's `request.security` is a known footgun. Our backtester MUST get
this right because the brand position depends on it.

**The rule:** at LTF bar `i`, the only HTF data available is the HTF bar
that **closed strictly before** the LTF bar's timestamp.

```python
def aligned_htf_value(df_ltf, df_htf, ltf_index, column):
    """Return the HTF column value safe to use at LTF bar `ltf_index`.

    Uses the most recent HTF bar that CLOSED before this LTF bar.
    The current (still-forming) HTF bar is not visible.
    """
    ltf_time = df_ltf["timestamp"].iloc[ltf_index]
    closed_htf = df_htf[df_htf["timestamp"] < ltf_time]
    if len(closed_htf) == 0:
        return None
    return closed_htf[column].iloc[-1]
```

**Tests required for every release:**

1. **Time-shift invariance:** running the backtest with a +1 bar HTF
   delay must produce IDENTICAL results to undelayed (because we never
   used the still-forming bar anyway).
2. **Future-leak detector:** synthetic test where HTF bar at time T has
   close = price-at-LTF-bar-(T+1). If backtest performance changes when
   we corrupt future bars, we have a leak.
3. **Resampling consistency:** HTF bars derived from LTF must match
   exchange-provided HTF bars for matching timestamps (within rounding).

### Marketing angle

> *"The only honest MTF backtester. We modeled no-lookahead correctly
> and have the test suite to prove it. Every Pine script you've ever
> seen is probably wrong."*

This is grant-committee-credible and CT-shareable.

---

## 8. Build Phases

### Phase 0 — Decisions (this week)

- [ ] Lock positioning line and pricing
- [ ] Pick stack (Next.js + FastAPI + Postgres + Parquet — most exists)
- [ ] Buy `obsidia.fi` if not owned
- [ ] Sketch strategy-builder UI on paper

### Phase 1 — Honest Backtester MVP (weeks 1-3)

- Pull 5yr OHLCV: SOL/BTC/ETH/JUP/PYTH × {1m, 5m, 15m, 1h, 4h, 1d} via ccxt → Parquet
- Strategy DSL parser + executor (extend `backtester_v2.py`)
- **DSL `htf_filter` block accepted by parser, no-op in executor** (forward-compat)
- TV embed widget on results page (entry/exit markers via TV marker API)
- 5 preset strategies seeded from existing winners
- Auth (Clerk) + Stripe (Pro plan only)
- **Goal:** 50 sign-ups, 5 paying customers

### Phase 2 — Live Alerts (weeks 4-6)

- `worker_alerts.py` evaluates all live strategies on each new bar
- Telegram + Discord + Email delivery
- Alert history page
- Daily AI morning brief (Claude)
- **Goal:** 200 sign-ups, 20 paying, $580 MRR

### Phase 3 — AI Co-pilot + Execution (weeks 7-9)

- AI brief per alert (Claude tool-use — sees alert + current market state)
- One-click paper trade
- Drift execution (read-only first, execute behind feature flag)
- Trader tier launches
- **Goal:** 500 sign-ups, 50 paying, $2k MRR

### Phase 4 — MTF Activation + Polish (weeks 10-12)

- **Activate `htf_filter` in backtester** (full MTF logic)
- **No-lookahead test suite ships and passes**
- **Activate `htf_filter` in alerts engine**
- Strategy marketplace (creators publish, others clone)
- Discord/Twitter share cards (viral loop)
- Public leaderboard of top backtested strategies
- **Marketing event:** "MTF goes live" post + thread + landing page update
- Apply for Colosseum / Frontier with traction numbers

### Phase 5 — Scale (weeks 13+)

- ClickHouse for analytics queries (Quant tier)
- Multi-account API
- Custom data ingestion (Quant tier)
- Mobile-first alert UX

---

## 9. What We Stop Building

- ❌ Custom Lightweight Charts (delete; embed TV widget)
- ❌ Anything competing with TV's chart core
- ❌ "Our trading bot" framing — pivot to co-pilot language everywhere
- ❌ Hand-tuned per-strategy paper traders (`ai_paper_trading.py` etc.) —
  consolidate into one strategy-DSL-driven executor
- ❌ Single-timeframe-only strategies as the headline product

What survives from current codebase:
- ✅ `backtester_v2.py` — extend to DSL
- ✅ `sr_detector.py` — feeds `htf_filter` directly
- ✅ `analysis/technical.py`, `analysis/smc.py`, `analysis/mtf.py`
- ✅ `analysis/ai_analyst.py` — becomes the AI brief engine
- ✅ `futures_executor.py` — Drift/Jupiter execution path
- ✅ `dashboard/app.py` — repurpose as customer dashboard

---

## 10. Open Decisions

1. **Hosting** — Hetzner $5/mo VPS for now? Migrate to Fly/Railway when paid users land?
2. **Frontend stack** — keep existing Next.js `web/` repo or new app folder?
3. **Auth** — Clerk vs Supabase Auth (recommend Clerk for speed)
4. **Solana venue priority** — Drift first (best APIs, active traders) or Jupiter Perps (brand)?
5. **Free tier abuse strategy** — IP rate-limit + email verify; defer until problem
6. **Data ingestion source** — Binance via ccxt for free 5yr historical;
   live data from Jupiter / Drift WebSocket
7. **Strategy execution sandboxing** — DSL-only initially (no arbitrary code).
   Pine-Script-subset parser as Phase 5+ stretch.

---

## Appendix A — Mapping Old Code → New Spec

| Existing module | v2 role |
|---|---|
| `src/backtester_v2.py` | Becomes DSL executor — accepts JSON strategies, emits results |
| `src/sr_detector.py` | Powers `htf_filter` `sr_zone_proximity` bias source |
| `src/analysis/mtf.py` | Foundation for HTF bias detection (extend with no-lookahead) |
| `src/analysis/ai_analyst.py` | AI brief engine for Pillar 3 |
| `src/strategies_omnisweep.py` | Becomes a preset strategy users can clone |
| `src/strategies_cisd.py` | Same — preset clone |
| `src/dashboard/` | Repurposed as customer dashboard frontend |
| `src/futures_executor.py` | Trader-tier execution path |
| `src/paper_trading.py` | Replaced by DSL-driven `trades_paper` ledger |

---

## Appendix B — MTF No-Lookahead Test Suite (Phase 4 deliverable)

```python
# tests/test_mtf_no_lookahead.py

def test_time_shift_invariance():
    """Delaying HTF input by 1 bar must NOT change backtest results."""
    result_a = backtest(strategy, df_ltf, df_htf)
    result_b = backtest(strategy, df_ltf, df_htf.shift_bars(1))
    assert result_a.equity_curve == result_b.equity_curve

def test_future_corruption_detector():
    """Corrupting FUTURE HTF bars must NOT change historical backtest results."""
    result_a = backtest(strategy, df_ltf, df_htf)
    df_htf_corrupted = df_htf.copy()
    df_htf_corrupted.loc[future_indices, "close"] = 999999
    result_b = backtest(strategy, df_ltf, df_htf_corrupted)
    assert result_a.equity_curve == result_b.equity_curve  # if not, leak exists

def test_resampling_consistency():
    """4H bars resampled from 15m must match exchange-provided 4H within rounding."""
    df_4h_resampled = resample(df_15m, "4h")
    df_4h_native = fetch_from_exchange("4h")
    assert (df_4h_resampled["close"] - df_4h_native["close"]).abs().max() < 0.01
```

These tests become part of CI. They're also our marketing proof:
*"run our test suite against any other backtester — they'll fail."*

---

*Last updated: 2026-05-02*
*Status: pivot in progress, Phase 0 active*
