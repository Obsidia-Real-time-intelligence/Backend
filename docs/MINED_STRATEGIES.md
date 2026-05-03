# Strategy Review — Algos Pack Mining

Audit of the 262-file pack from PipswithSRK. Out of 262 files only ~32 had
readable source (Pine Script `.txt`, MQL `.mq4/.mq5`). The rest were
encrypted MetaTrader binaries (`.ex4` / `.ex5`) we can't reverse.

What follows is the verdict on the readable strategies — keep, port, or skip.

---

## ✅ Worth Porting To Obsidia

### 1. Engulfing Reversal (from "GainzAlgo V2 [Alpha]")
**File:** `GainzAlgo V2 [Alpha].txt`
**Type:** Pattern + RSI + trend reversal
**Status:** **PORTING NOW** as `src/strategies_engulfing.py`

#### Entry Logic
**LONG (BUY):**
- Bullish engulfing: prev red candle, current green, current close > prev open
- Stable candle: real body > 70% of true range (filters dojis)
- RSI < 80 (not extremely overbought)
- Price has decreased over last 10 bars (this is a reversal candle, not continuation)
- Bar must be confirmed (no in-progress)

**SHORT (SELL):** Mirror image with RSI > 20.

#### Exit
- SL: 1× ATR distance away
- TP: Configurable R:R (default 1:2)

#### Why Worth Porting
- Different entry mode from our existing strategies (we don't trade engulfing patterns)
- The "stable candle" filter (body > 70% of range) is a clever filter against weak dojis
- Trend-context filter (decreased over N bars) ensures we're catching reversals not continuations
- Works on any timeframe — could be paired with 1H or 4H confluence

#### Adjustments For SOL
- Default RSI thresholds (80/20) are too extreme for SOL on 4H — drop to 65/35
- Default 10-bar lookback may be too short — try 14
- ATR-based SL is good. R:R 2.0 default is reasonable.

---

### 2. MACD + Bollinger Band Reversal ("MACD & BB Strategy by Leo")
**File:** `MACD & BB Strategy by Leo.txt`
**Type:** Mean-reversion + momentum confluence
**Status:** **PORT NEXT** as `src/strategies_macd_bb.py`

#### Entry Logic
**BUY:**
- Previous candle's lower body (min of open, close) tagged or pierced the lower Bollinger Band
- Previous candle's upper body still ≤ BB midline (price hasn't snapped back yet)
- MACD just crossed above signal line on last bar (fresh momentum cross)

**SELL:** Mirror at upper BB.

#### Exit
- SL: 2× previous bar range (placed below previous low for longs, above previous high for shorts)
- TP1: 1× previous bar range (1R)
- TP2: 2× previous bar range (2R)
- TP3: 3× previous bar range (3R)

#### Why Worth Porting
- Cleaner than our existing strategies — explicit BB tag + MACD cross confirmation
- Our `prime_short` requires CLOSE > BB upper (already extended). This requires only BB **touch** + momentum still warming up — earlier entry, higher reward potential
- 3 staggered TPs let you scale out for risk management

#### Adjustments For SOL
- Bollinger lookback default is 100 bars (long) — works on hourly, may need 20 for 4H
- Multiplier 2.0 is standard, leave as-is

---

## ⚠️ Maybe Worth Porting

### 3. OmniSweep Liquidity Sweep Detector
**File:** `Indicator OmniSweep for TradingView.txt`
**Type:** SMC liquidity sweep visualization
**Status:** Could augment our existing `src/analysis/smc.py`
**Effort:** Medium (~2 hours to study + port)
**Verdict:** Defer — our SMC already detects sweeps. Mining this only worthwhile if we find their detection logic is more accurate.

### 4. CISD (Change In State of Delivery)
**File:** `CISD.txt`
**Type:** ICT concept — market structure shift detection
**Status:** Niche but legitimate ICT methodology
**Effort:** High (200+ lines of complex Pine logic)
**Verdict:** Defer — too specific, would need a full ICT framework to use properly.

---

## ❌ Skip Entirely

| File | Why Skip |
|---|---|
| `Crypto Wolf Traders.txt` | Generic indicator with multiple toggles, no novel edge |
| `WIN FOREVER.txt` / `WIN FOREVER (1).txt` | Marketing names, lots of moving averages, no real edge |
| `Indicator Gold Scalper V4.1` | Forex-specific, optimized for XAUUSD (not SOL) |
| `Indicator NDW REGnADX` | Generic ADX strategy |
| `MayFair Fx Reversal` / `Mayfair + Price Action` | Forex H1/M15 strategies, won't translate |
| `Smart Money Algo Pro E5 - CHADBULL` | Massive (5000 lines) but mostly visualization, not strategy logic |
| `XAUUSD_SIMPLE_STRATEGY7.mq4` | Simple BB+MA+RSI but optimized for XAU not SOL — duplicates what we have |
| `apex trend.txt` | Trend continuation, generic |
| `little finger by hamza.txt` | No documented logic, looks experimental |
| `Tarzan.mq5` / `PIPQind.mq5` | UTF-16 encoded, unreadable |
| `scalper cash maker.mq4` | Forex M5 scalper, 5 sec hold time, irrelevant |

---

## ❌ Compiled Binaries (220+ Files) — Not Reverse-Engineerable

The bulk of the pack is `.ex4` / `.ex5` compiled MetaTrader EAs. These cannot be
read without specialized decompilers (and most are obfuscated even then).
They're also forex/MT4-bound so even if decompiled they wouldn't run on Solana.

Examples skipped: `MONSTER.ex5`, `JAGUAR X-PRO V7`, `Gold Star MT5`,
`AI Gold Sniper EA.ex4`, `GODFATHER 2.0`, `Harvest FX EA`, etc. Marketing
names, no source available.

---

## Action Items

1. ✅ **Port GainzAlgo Engulfing Reversal** → `src/strategies_engulfing.py`
2. **Port MACD + BB Strategy** → `src/strategies_macd_bb.py` (next session)
3. **Test ported strategies on 6 months of SOL data** with realistic execution
4. **If WR ≥ 55% after fees** → wire into mean-reversion paper trader as additional signal sources

---

*Mined: 2026-05-01 · ~30 min review of 32 readable files out of 262 total*
