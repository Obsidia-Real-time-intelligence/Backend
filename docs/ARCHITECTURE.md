# Trade Bot — Full Architecture

## What We Built

### 1. Signal Engine (Python) — The Brain
**The core alpha. Generates trading signals from market data.**

| File | What it does |
|------|-------------|
| `src/analysis/technical.py` | Computes all indicators: RSI, MACD, EMA, Bollinger Bands, ATR, VWAP, OBV, Ichimoku |
| `src/analysis/confluence.py` | Combines 15+ signals into a weighted confluence score (green/yellow/orange/red) |
| `src/analysis/smc.py` | Smart Money Concepts: liquidity sweeps, fair value gaps, order blocks, market structure |
| `src/analysis/mtf.py` | Multi-timeframe analysis: aligns 15m, 1h, 4h, 1d trends |
| `src/analysis/derivatives.py` | Derivatives analysis: funding rates, open interest, liquidations, long/short ratio |
| `src/analysis/ai_analyst.py` | AI-driven analysis via Groq/Azure OpenAI with persistent trade memory and self-learning |

### 2. Strategies — The Decision Makers

| File | Strategy | Win Rate | How it works |
|------|----------|----------|-------------|
| `src/strategies_mean_reversion_local.py` | **Prime Short** (our best) | **84%** | 4H RSI>65 + price above Bollinger Band → SHORT, 2xATR SL/TP |
| `src/strategies_mean_reversion_local.py` | Oversold Long | 40% | 1H 5 consecutive down candles + RSI<35 → LONG, 2xATR SL, 3xATR TP |
| `src/strategies.py` | EMA Cross, RSI Divergence, VWAP Bounce, Ichimoku TK, VCP Breakout, Order Block | Various | Technical strategies with 4H trend confirmation |

### 3. Backtester — Proof It Works
**File:** `src/backtester.py`

- Sweeps **2,160 parameter combinations** across RSI thresholds, BB proximity, SL/TP modes, timeframes, directions
- **Realistic execution**: next-bar entry (no lookahead), 0.05% slippage, 0.1% round-trip fees
- Open positions abandoned at end (no fake close)
- Results: `data/backtest_results.json` and `data/backtest_results.csv`

### 4. Paper Trading — Three Competing Traders

| Trader | File | Position Size | Strategy |
|--------|------|--------------|----------|
| **Mean-Reversion** | `src/strategies_mean_reversion_local.py` | 60% | The 84% WR prime_short — main moneymaker |
| AI (Groq) | `src/ai_paper_trading.py` | 10% | AI-driven with trade memory and self-learning |
| Confluence | `src/paper_trading.py` | 5% | 15-signal confluence scoring |

### 5. Execution Layers — Where Trades Happen

#### a) Binance Futures (CEX)
**File:** `src/futures_executor.py`
- ccxt unified API for SOL/USDT perpetual futures
- 3x leverage, isolated margin
- SL/TP placed directly on Binance (survives bot crashes)
- Daily loss circuit breaker ($100 limit)

#### b) Jupiter Perps (Solana On-Chain)
**Files:**
- `jupiter-perps-service/src/server.ts` — TypeScript service using Anchor IDL
- `src/solana/jupiter_executor.py` — Python client that calls the TS service

**How it works:**
```
Python bot → HTTP → TypeScript service → Solana → Jupiter Perps program
(signals)    POST    (builds + signs tx)           (on-chain execution)
```

**Endpoints:**
- `POST /open` — Open SOL-PERP long/short with USDC collateral
- `POST /close` — Close position, receive USDC
- `GET /position` — Check on-chain positions
- `GET /health` — Service status

#### c) Ranger SOR (Aggregator)
**File:** `src/solana/ranger_executor.py`
- Routes through Jupiter + Flash Trade (Drift excluded from hackathon)
- Uses Ranger Smart Order Router for best execution
- Requires Ranger API key

### 6. Data Collection

| Collector | File | Source | Data |
|-----------|------|--------|------|
| OHLCV | `src/collectors/exchange.py` | Binance (free) | 15m, 1h, 4h, 1d candles |
| Funding Rate | `src/collectors/funding.py` | Coinglass | Funding rates, extreme levels |
| Open Interest | `src/collectors/open_interest.py` | Coinglass | OI changes, trends |
| Liquidations | `src/collectors/liquidations.py` | Coinglass/Binance | Liquidation cascades, bias |
| Long/Short | `src/collectors/long_short.py` | Coinglass | Top trader positioning |
| Sentiment | `src/collectors/sentiment.py` | Alternative.me | Fear & Greed Index |
| Macro | `src/collectors/macro.py` | FRED API | DXY, bond yields |

### 7. Alerts & Dashboard

| Component | File | What |
|-----------|------|------|
| Telegram Alerts | `src/alerts/telegram.py` | Real-time trade signals to Telegram |
| Alert Manager | `src/alerts/manager.py` | Cooldowns, rate limiting, confidence filters |
| Web Dashboard | `src/dashboard/app.py` | FastAPI/Uvicorn live dashboard with charts |

### 8. Solana Infrastructure

| File | Purpose |
|------|---------|
| `src/solana/wallet.py` | Solana keypair loading, transaction signing, RPC |
| `src/solana/vault_manager.py` | USDC NAV tracking, APY calculation, vault performance |
| `src/solana/jupiter_executor.py` | Python → TypeScript bridge for Jupiter Perps |
| `src/solana/ranger_executor.py` | Direct Ranger SOR API client |

### 9. Entry Points

| Command | What it runs |
|---------|-------------|
| `python main.py` | Full trading bot (all collectors, all traders, dashboard) |
| `python main_ranger.py` | Ranger vault bot (Jupiter Perps execution, 4H strategy only) |
| `python main_ranger.py --dry-run` | Dry run (signals + logging, no real trades) |
| `python -m src.backtester --months 6 --top 20` | Run backtest sweep |

### 10. Configuration

| File | What |
|------|------|
| `config.yaml` | All strategy parameters, intervals, thresholds, position sizing |
| `.env` | API keys, wallet keys (never committed) |

### 11. Data Files

| File | What |
|------|------|
| `data/paper_trades.json` | Confluence paper trader state + history |
| `data/ai_paper_trades.json` | AI paper trader state + history |
| `data/mean_reversion_trades.json` | MR paper trader state + history |
| `data/ai_trade_memory.json` | AI lessons learned + trade records |
| `data/ai_strategy_context.md` | AI's persistent strategy brain |
| `data/backtest_results.json` | Full backtest sweep results |
| `data/vault_nav_history.json` | Vault NAV snapshots over time |

---

## Key Numbers

| Metric | Value |
|--------|-------|
| Best strategy win rate | **84%** (prime_short, 4H) |
| Backtest equity PnL | **+12.78%** in 6 months |
| Profit factor | **5.71** |
| Max drawdown | **1.0%** |
| Parameter combinations tested | **2,160** |
| Expected annual ROI (3x leverage) | **~32%** |
| Strategies active | 3 (prime_short, oversold_long, confluence) |
| AI providers | 2 (Groq, Azure OpenAI) |
| Execution venues | 3 (Binance Futures, Jupiter Perps, Ranger SOR) |
