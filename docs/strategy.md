# Strategy Documentation — Ranger Vault Bot

> ## ⚠️ Updated 2026-05-01 — Backtest Reality Check
>
> The original 84% WR / +12.78% PnL figures throughout this document were
> from a **6-month favorable window**. Re-validated on **24 months with
> real Jupiter Perps fees (0.14% RT)**, the same `prime_short` strategy
> shows **48.7% WR / -6.11% PnL** — it does not generalize across all
> market regimes.
>
> **The honest backtest winner** is now the OmniSweep liquidity-sweep
> reversal: 50%+ WR, ~+10% combined PnL across both timeframes, +0.72 to
> +1.02 Sharpe. See [BACKTEST_VERDICT_2026-05-01](BACKTEST_VERDICT_2026-05-01.md)
> for the full 24-month numbers.
>
> Sections below preserve the original 6-month analysis as historical
> record. Read with the verdict doc as the current truth.

---

## Table of Contents
1. [Investment Thesis](#1-investment-thesis)
2. [Strategy 1: Real-Time Spike Detection](#2-strategy-1-real-time-spike-detection)
3. [Strategy 2: 4H Mean-Reversion (Prime Short)](#3-strategy-2-4h-mean-reversion-prime-short)
4. [Strategy 3: Oversold Long (Supporting)](#4-strategy-3-oversold-long-supporting)
5. [Backtesting Methodology](#5-backtesting-methodology)
6. [Parameter Optimization](#6-parameter-optimization)
7. [Signal Engine & Confluence Scoring](#7-signal-engine--confluence-scoring)
8. [AI Analysis Layer](#8-ai-analysis-layer)
9. [Execution & Order Routing](#9-execution--order-routing)
10. [Risk Management Framework](#10-risk-management-framework)
11. [Paper Trading Competition Results](#11-paper-trading-competition-results)
12. [Expected Performance & Edge Decay](#12-expected-performance--edge-decay)

---

## 1. Investment Thesis

**Core Observation:** SOL-PERP exhibits strong mean-reversion behavior when price extends beyond Bollinger Bands with overbought/oversold RSI. These exhaustion moves are predictable and exploitable on the 4-hour timeframe.

**Why SOL:**
- High volatility creates frequent mean-reversion setups
- Deep liquidity on Jupiter Perps and centralized venues
- Strong intraday range ($2-5 daily) enables fixed-dollar profit targets
- Perpetual funding dynamics create additional directional bias signals

**Why Mean-Reversion Over Trend-Following:**
- SOL spends ~70% of time range-bound on 4H charts
- Trend strategies require extended directional moves that rarely survive fees on lower timeframes
- Mean-reversion has a natural "target" (Bollinger midline or fixed dollar amount) vs open-ended trend targets
- Our backtest confirms: **all top 25 strategies are mean-reversion shorts on 4H**

**Two-Strategy Approach:**
We run two complementary strategies simultaneously to capture different market regimes:
1. **Spike Detection** — captures micro-reversions (seconds to minutes) using spot swaps
2. **4H Mean-Reversion** — captures macro-reversions (hours to days) using leveraged perps

---

## 2. Strategy 1: Real-Time Spike Detection

### Overview
Monitors SOL/USDT price every 5 seconds via Binance API. When a sudden price spike is detected (price drops from a running high), it sells SOL for USDC and buys back at a lower target.

### Signal Logic

**SELL Signal (Spike Top Detection):**
```
All conditions must be true:
  1. Price range in last 5 minutes >= $0.30         (sufficient volatility)
  2. Time since last trade >= 120 seconds            (cooldown respected)
  3. Drop from running high >= 0.3% AND >= $0.30     (spike confirmed)
  4. SOL balance >= 0.1 SOL                          (position size check)
```

**EXIT Conditions (Three Scenarios):**

| Exit Type | Condition | Outcome |
|-----------|-----------|---------|
| **Target Hit** | Price drops $0.50 from sell price | Profit: buy back cheaper |
| **Stop Loss** | Price rises $1.00 above sell price | Loss: cut and exit |
| **Timeout** | Held for 3600 seconds (1 hour) | Exit at market |

### Parameters

| Parameter | Value | Rationale |
|-----------|-------|-----------|
| Poll interval | 5 seconds | Fast enough to catch spikes, slow enough to avoid rate limits |
| Drop from high | 0.3% | Confirmed spike — not just noise |
| Target drop | $0.50 | Conservative target that hits frequently |
| Stop loss | $1.00 | 2:1 loss-to-target ratio, prevents large drawdowns |
| Max hold time | 1 hour | Prevents thesis drift — if it hasn't reverted in 1 hour, the move is real |
| Cooldown | 120 seconds | Prevents overtrading on choppy price action |
| High reset | 180 seconds | Running high resets every 3 minutes to track new local highs |
| Position size | 100% of SOL | Spot-only, no leverage — full capital deployment on high-frequency strategy |
| Swap fee | 0.18% | Jupiter swap fee (actual ~0.15-0.20%) |

### Execution Flow

```
1. Fetch price from Binance (5s interval)
2. Update running high/low tracking window
3. Check if spike top conditions met
4. SELL: Convert 100% SOL -> USDC via Jupiter Swap
5. Set target buy price = sell_price - $0.50
6. Monitor every 5 seconds for target/SL/timeout
7. BUY: Convert USDC -> SOL via Jupiter Swap
8. Record trade result, enter cooldown
```

### Edge Analysis
- SOL price action shows micro mean-reversions dozens of times per day
- The 0.3% drop-from-high filter ensures we only sell after confirmed spike tops, not during the spike itself
- $0.50 target is conservative — backtests show $1.00 targets work but with lower frequency
- 100% position size is acceptable because this is spot-only (no liquidation risk)

---

## 3. Strategy 2: 4H Mean-Reversion (Prime Short)

### Overview
The primary strategy. Monitors 4-hour candles for overbought conditions using RSI and Bollinger Bands. When SOL is overextended, opens a leveraged SHORT position via Jupiter Perps targeting a 2x ATR reversion.

### Signal Logic

**Entry Signal (all conditions must be true):**
```
1. 4H RSI >= 65                                    (overbought territory)
2. 4H Close > Upper Bollinger Band (20, 2 std dev) (price extended beyond BB)
```

**Exit Conditions:**

| Exit Type | Condition | Calculation |
|-----------|-----------|-------------|
| **Take Profit** | Price drops 2x ATR from entry | TP = entry - 2 x ATR(14) |
| **Stop Loss** | Price rises 2x ATR from entry | SL = entry + 2 x ATR(14) |
| **Max Hold** | 48 hours (12 bars on 4H) | Time-based forced exit |

### Parameters

| Parameter | Value | Rationale |
|-----------|-------|-----------|
| Timeframe | 4H | Only timeframe where strategy survives fees |
| RSI threshold | 65 | Lower than standard 70 — catches more setups while maintaining edge |
| RSI period | 14 | Standard, well-validated |
| BB period | 20 | Standard, sufficient lookback |
| BB std dev | 2 | Standard, defines statistical extremes |
| SL/TP | 2x ATR(14) each | 1:1 R:R with 84% win rate = strong positive EV |
| Leverage | 3x | Conservative — health factor always > 1.33 |
| Margin mode | Isolated | Only position collateral at risk |
| Position size | 60% of vault | Large enough to matter, small enough to survive 2 consecutive losses |
| Max hold | 48 hours | Mean-reversion should complete within this window |

### Why 1:1 Risk:Reward Works

Traditional trading advice says "minimum 2:1 R:R." This doesn't apply here because:
- **84% win rate** at 1:1 R:R gives expected value of +0.68 per dollar risked
- At 2:1 R:R with same RSI/BB filter, win rate drops to ~55% (EV = +0.65 — worse)
- Tighter TP (2x ATR) gets filled more reliably than stretched targets
- The edge is in **frequency of wins**, not size of wins

**Expected Value per Trade:**
```
EV = (0.84 x win_amount) - (0.16 x loss_amount)
EV = (0.84 x 2xATR) - (0.16 x 2xATR)
EV = 0.68 x 2xATR

At SOL ATR ~ $2.50:
EV = 0.68 x $5.00 = $3.40 per trade (unlevered)
EV = $3.40 x 3 = $10.20 per trade (3x leverage)
```

### Why Shorts Dominate

Our backtest conclusively shows short strategies outperform longs on SOL 4H:
- Crypto assets have asymmetric volatility — spikes up are sharp but reversals from overbought are more consistent
- Funding rates are typically positive (longs pay shorts), adding to short PnL
- Liquidation cascades tend to happen on long positions, creating sharp downward moves that hit our TP

---

## 4. Strategy 3: Oversold Long (Supporting)

### Overview
A secondary strategy that fires during extreme sell-offs. Provides additional trade volume and captures bounce plays.

### Signal Logic

**Entry:**
```
1. 5 consecutive down candles on 1H timeframe
2. RSI < 35 (oversold)
```

**Exit:**

| Parameter | Value |
|-----------|-------|
| Stop Loss | Entry - 2x ATR(14) |
| Take Profit | Entry + 3x ATR(14) |
| R:R | 1.5:1 |

### Backtest Results

| Metric | Value |
|--------|-------|
| Win Rate | 40.5% |
| Equity PnL | +2.44% |
| Frequency | ~2.4 trades/week |

### Why We Include It
- 40.5% WR at 1.5:1 R:R = positive EV (+0.115 per dollar risked)
- Fires during different market conditions than Prime Short
- Adds trade volume during periods when Prime Short has no signals

---

## 5. Backtesting Methodology

### Data
- **Source:** Binance SOL/USDT via CCXT
- **Period:** 6 months (October 2025 — April 2026)
- **Timeframes tested:** 15m, 1h, 4h
- **Warmup:** First 200 bars discarded (indicator stabilization)

### Execution Simulation

We use **realistic execution** to prevent overfitting:

| Realism Check | Implementation |
|---------------|----------------|
| **No lookahead bias** | Signal on bar[i], entry at bar[i+1] open |
| **Slippage** | 0.05% adverse per fill (entry and exit) |
| **Fees** | 0.05% per fill = 0.1% round-trip (taker rate) |
| **Position sizing** | 20% of equity per trade (compounding) |
| **End-of-data** | Open positions abandoned, NOT force-closed |
| **Intra-bar execution** | SL/TP checked against bar high/low |

### Why This Matters

Most crypto backtests are unrealistic:
- They enter at signal bar close (lookahead)
- They ignore slippage
- They force-close positions at data end (inflates returns)
- They use fixed lot sizes (no compounding effect)

Our backtester avoids all of these. The 84% win rate is **after** slippage and fees.

### Performance Metrics Computed

| Metric | Formula |
|--------|---------|
| Win Rate | wins / total_trades x 100 |
| Equity PnL | (final_equity - start) / start x 100 |
| Max Drawdown | Peak-to-trough decline in equity curve |
| Profit Factor | gross_profits / abs(gross_losses) |
| Sharpe Ratio | Annualized (bar returns, TF-adjusted) |
| Avg Win/Loss | Mean PnL per winning/losing trade |
| Longest Losing Streak | Max consecutive losses |

**Annualization factors:**
- 15m: 35,040 bars/year
- 1h: 8,760 bars/year
- 4h: 2,190 bars/year

### Minimum Trade Filter
Only parameter combinations with **10+ trades** are included in results. This prevents low-sample-size flukes from appearing in rankings.

---

## 6. Parameter Optimization

### Sweep Grid

| Parameter | Values | Count |
|-----------|--------|-------|
| RSI threshold | 65, 68, 70, 72, 75 | 5 |
| BB proximity | 0.3%, 0.5%, 1.0% | 3 |
| Take profit | $0.50, $1.00, $1.50, BB-mid | 4 |
| Stop loss | 1%, 2%, 3%, 1.5x ATR | 4 |
| Timeframe | 15m, 1h, 4h | 3 |
| Direction | Short, Long, Both | 3 |
| **Total** | | **2,160** |

### Key Findings

**1. Timeframe is the dominant factor:**
```
4H strategies:  All top 25 results
1H strategies:  Marginal after fees — some positive but low Sharpe
15m strategies: All negative after fees — killed by 0.1% RT cost
```

**2. Short > Long on SOL:**
```
Best short WR:  84.0%
Best long WR:   40.5%
Best both WR:   52.3%
```

**3. ATR-based SL outperforms fixed %:**
```
1.5x ATR SL:  Adapts to volatility, fewer premature stops
2% fixed SL:  Works in low-vol, gets stopped in high-vol
3% fixed SL:  Too wide — losses too large when wrong
```

**4. Fixed $ TP outperforms BB-mid:**
```
$1.00 TP:  Most consistent — clear target, fast fills
BB-mid TP: Variable — sometimes too ambitious, sometimes too conservative
$0.50 TP:  Highest WR (92%) but tiny profits barely cover fees
```

### Winning Configuration

| Parameter | Optimal Value |
|-----------|---------------|
| Timeframe | 4H |
| Direction | Short only |
| RSI threshold | 65 |
| BB proximity | Price above upper BB (any %) |
| Take profit | 2x ATR |
| Stop loss | 2x ATR |

---

## 7. Signal Engine & Confluence Scoring

### Overview
The signal engine combines 50+ data points into a single confluence score that determines trade conviction. This powers the rule-based paper trader and provides context to the AI trader.

### Technical Indicators

| Indicator | Period | Usage |
|-----------|--------|-------|
| RSI | 14 | Overbought/oversold + divergence detection |
| MACD | 12/26/9 | Trend momentum + divergence |
| Bollinger Bands | 20, 2 std dev | Volatility extremes + squeeze detection |
| EMA | 50/200 | Trend direction + golden/death cross |
| ATR | 14 | Volatility measurement, SL/TP sizing |
| VWAP | Session | Institutional fair value level |
| OBV | - | Volume confirmation |
| Ichimoku | 9/26/52 | Cloud support/resistance, TK cross |

### Smart Money Concepts (SMC)

| Signal | Detection | Points |
|--------|-----------|--------|
| Liquidity sweep (high) | Price wicked above recent high then reversed | 3 |
| Liquidity sweep (low) | Price wicked below recent low then reversed | 3 |
| Order blocks | Large candle zones that act as S/R | 2 |
| Fair value gaps | Imbalance zones between candle wicks | Context |
| Market structure | Higher highs/lows or lower highs/lows | Context |

### Derivatives Data

| Signal | Source | Points | Threshold |
|--------|--------|--------|-----------|
| Funding rate critical | Coinglass | 3 | > 0.05% |
| Funding rate warning | Coinglass | 2 | > 0.03% |
| OI rising fast | Coinglass | 1 | > 10% change |
| Liquidation cascade | Coinglass/Binance | 2 | is_cascade = true |
| L/S ratio skewed | Coinglass | 2 | > 65% one side |

### Sentiment & Macro

| Signal | Source | Points |
|--------|--------|--------|
| Extreme greed (>75) | Alternative.me | 1 (bearish) |
| Extreme fear (<25) | Alternative.me | 1 (bullish) |
| DXY rising (>1%) | FRED API | 1 (bearish) |
| DXY falling (<-1%) | FRED API | 1 (bullish) |

### Multi-Timeframe Alignment

| Signal | Condition | Points |
|--------|-----------|--------|
| Strong alignment | 1H + 4H + 1D trends agree | 3 |
| Rapid price change | abs(4H change) >= 3% | 3 |

### Confluence Tier Classification

| Tier | Score | Action |
|------|-------|--------|
| **RED** | >= 15 | Highest conviction — strong signal |
| **ORANGE** | >= 9 | High conviction — tradeable |
| **YELLOW** | >= 5 | Moderate — watchlist only |
| **GREEN** | < 5 | Low conviction — no action |

### Confidence Calculation

```
base_confidence = (total_score / max_possible_score) x 100

Boosted by signal diversity:
  >= 6 active signals -> x1.15 (max 100%)
  >= 4 active signals -> x1.05
  <  4 active signals -> no boost
```

### Direction Logic
- Bearish and bullish signals are scored separately
- **Only the dominant direction counts** — opposing signals cancel, not add
- This prevents mixed signals from inflating the score

---

## 8. AI Analysis Layer

### Architecture
```
Confluence score + all market data
  -> Formatted prompt with derivatives, technical, sentiment data
  -> LLM (Groq -> Azure OpenAI -> Google -> Anthropic fallback chain)
  -> Structured response: bias, confidence (1-10), trade_setup
```

### AI Output Format

```json
{
  "bias": "bearish",
  "confidence": 8,
  "trade_setup": {
    "action": "short",
    "entry": 142.50,
    "stop_loss": 145.00,
    "take_profit": 138.00,
    "reasoning": "RSI overbought + funding rate critical + liquidation cascade imminent"
  }
}
```

### AI Entry Criteria
- **Confidence >= 7/10** required to enter a trade
- AI can recommend "wait" to close existing positions (confidence >= 8/10)
- AI has persistent trade memory — reviews past trades and adjusts future analysis
- Runs every 300 seconds (5 minutes) when confluence score warrants analysis

### Provider Fallback Chain
1. **Groq** (primary) — fastest, free tier
2. **Azure OpenAI** — enterprise fallback
3. **Google** — tertiary
4. **Anthropic** — final fallback

---

## 9. Execution & Order Routing

### Venue Selection

| Venue | Strategy | Type | Method |
|-------|----------|------|--------|
| **Jupiter Swap** | Spike Detection | Spot | SOL <-> USDC swaps |
| **Jupiter Perps** | Mean-Reversion | Perps | SOL-PERP long/short via Anchor IDL |
| **Ranger SOR** | Mean-Reversion | Aggregator | Routes across Jupiter + Flash Trade |

### Jupiter Perps Execution

```
Python Signal Engine -> HTTP POST -> TypeScript Service -> Anchor IDL -> Solana -> Jupiter Perps Program
```

**TypeScript Service Endpoints:**
- `POST /open` — Open SOL-PERP position with USDC collateral
- `POST /close` — Close position, receive USDC
- `GET /position` — Query on-chain position state
- `GET /health` — Service health check

**Why TypeScript Bridge:**
Jupiter Perps uses Anchor IDL which is best supported in TypeScript/JavaScript. The Python bot handles signals and risk management; the TS service handles transaction construction and signing.

### Ranger SOR Integration

The Ranger Smart Order Router aggregates liquidity across:
- **Jupiter Perps** — primary venue
- **Flash Trade** — secondary venue
- *Drift excluded from hackathon scope*

This ensures best execution price across available venues.

### Order Flow

```
1. Signal engine detects entry condition
2. Risk checks pass (position limits, daily loss, cooldown)
3. Order sent to Ranger SOR API with:
   - Direction (long/short)
   - Collateral amount (USDC)
   - Leverage (3x)
4. Ranger routes to best venue
5. Transaction signed by Solana wallet
6. Position opened on-chain
7. Bot monitors SL/TP every 60 seconds
8. Exit order sent when SL/TP/timeout hit
```

---

## 10. Risk Management Framework

### Position-Level Controls

| Control | Value | Rationale |
|---------|-------|-----------|
| Max leverage | 3x | Health factor > 1.33 at all times |
| Margin mode | Isolated | Only position collateral at risk — no cross-margin contagion |
| Stop loss | Every trade | SL placed at entry, checked every 60s |
| Take profit | Every trade | TP placed at entry |
| Max hold time | 48 hours | Prevents thesis drift |
| Position size (perps) | 60% of vault | Survives 2 consecutive max losses |
| Position size (spike) | 100% of SOL | Spot only — no liquidation risk |

### Portfolio-Level Controls

| Control | Value | Rationale |
|---------|-------|-----------|
| Daily loss limit | $100 USDC | Circuit breaker — bot stops trading |
| Min balance | $50 USDC | Don't trade with insufficient capital |
| Trade cooldown | Strategy-specific | Prevents overtrading |
| Max alerts/hour | 4 | Prevents alert fatigue |

### Health Factor Analysis

With 3x leverage on isolated margin:
```
Collateral = Position Size / Leverage
Maintenance Margin = ~3% of position (Jupiter Perps)
Health Factor = Collateral / Maintenance Margin

Example: $1000 position at 3x
  Collateral = $333.33
  Maintenance = $30.00
  Health Factor = 333.33 / 30.00 = 11.1

Even at max loss (2x ATR ~ $5 on $150 SOL ~ 3.3%):
  Remaining collateral = $333.33 - $33.33 = $300.00
  Health Factor = 300 / 30 = 10.0

Health factor never approaches danger zone (< 1.05)
```

### Drawdown Scenarios

**Worst case: 4 consecutive losses (statistically rare at 84% WR)**
```
P(4 losses in a row) = (0.16)^4 = 0.066% = 1 in 1,525

Loss per trade at 3x: ~10% of position = ~6% of vault
4 consecutive: ~24% drawdown
Daily loss limit ($100) would stop trading before this on small accounts
```

**Expected max drawdown from backtest: 1.0%**

### What We Don't Do

| Anti-Pattern | Why We Avoid It |
|--------------|-----------------|
| No looping/recursive leverage | Amplifies losses exponentially |
| No Ponzi yield farming | Unsustainable, protocol risk |
| No DEX LP positions | Impermanent loss + smart contract risk |
| No cross-margin | One bad position shouldn't wipe the vault |
| No martingale/averaging down | Doubling down on losers destroys accounts |

---

## 11. Paper Trading Competition Results

Three independent paper traders have been running on live market data since March 9, 2026, each starting with 100 SOL.

### Rule-Based Trader (Confluence Scoring)

| Metric | Value |
|--------|-------|
| Balance | 81.95 SOL (-18.05%) |
| Total Trades | 37 |
| Win Rate | 50% |
| Best Win | +$80.79 (+4.51%) |
| Worst Loss | -$77.85 (-4.09%) |
| Take Profit Hits | 10 |
| Stop Loss Hits | 8 |
| Signal Flips | 17 (47% of exits) |

**Analysis:** Overtrades due to frequent signal flips. Profitable on the short side during SOL downtrend ($94 -> $80) but gives back gains on whipsaw entries. Needs tighter entry filters.

### AI Trader (Groq)

| Metric | Value |
|--------|-------|
| Balance | 98.84 SOL (-1.16%) |
| Total Trades | 8 |
| Win Rate | 37.5% |
| Best Win | +$51.88 (+3.03%) |
| Worst Loss | -$45.82 (-2.69%) |

**Analysis:** Highly selective — only 8 trades in 5 weeks. Preserved capital much better than the rule-based trader (-1.16% vs -18.05%). The AI's strength is knowing when NOT to trade.

### Mean-Reversion (Backtested)

| Metric | Value |
|--------|-------|
| 6-Month Equity PnL | +12.78% |
| Win Rate | 84.0% |
| Profit Factor | 5.71 |
| Sharpe Ratio | 5.22 |
| Max Drawdown | 1.0% |

**Analysis:** The primary strategy. Backtested with realistic execution. Executes through Jupiter Perps and Ranger SOR on-chain.

### Key Takeaways
1. **Selectivity wins** — The AI trader's 8 trades beat the rule-based trader's 37 trades
2. **Short bias works** — Both traders performed best on short positions during the downtrend
3. **Signal flips kill returns** — 47% of rule-based exits were signal flips (entering and immediately reversing)
4. **Mean-reversion has the clearest edge** — Backtested with statistical rigor, not dependent on confluence noise

---

## 12. Expected Performance & Edge Decay

### Projected Returns (3x Leverage)

| Vault Size | Monthly Est. | Annual ROI |
|------------|-------------|------------|
| $1,000 | ~$160 | ~32% |
| $10,000 | ~$1,600 | ~32% |
| $100,000 | ~$16,000 | ~32% |

Based on 6-month backtest with realistic execution (slippage + fees).

### Trade Frequency

| Period | Prime Short | Oversold Long | Spike Detection |
|--------|-------------|---------------|-----------------|
| Weekly | 1-2 trades | 2-3 trades | 10+ trades |
| Monthly | 4-7 trades | 8-12 trades | 40+ trades |
| Avg gap | 4-5 days | 2-3 days | Daily |

### Edge Decay Considerations

**Why the edge could persist:**
- Mean-reversion on SOL 4H is a structural feature of crypto markets (high retail participation, overleveraged longs)
- Funding rate dynamics reinforce short positions
- The strategy trades infrequently (1-2/week) — not enough volume to move markets

**Why the edge could decay:**
- More sophisticated market makers on Solana DeFi
- Reduced SOL volatility as the market matures
- Changes in Jupiter Perps fee structure or liquidity
- Black swan events that invalidate mean-reversion (persistent trend)

**Mitigation:**
- Continuous backtesting with rolling windows
- AI layer adapts analysis based on trade memory
- Parameter re-optimization quarterly
- Daily loss circuit breaker limits downside during regime changes

---

*Last updated: April 2026*
*Ranger Hackathon Submission — github.com/Captain272/trade-bot*
