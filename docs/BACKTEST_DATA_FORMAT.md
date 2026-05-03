# Backtest Data Format Reference

Quick reference for tweaking strategy logic. Every strategy in `src/strategies_*.py`
receives a pandas DataFrame with the same shape — this doc tells you exactly
what's in it.

---

## Source

OHLCV is fetched from **Binance via ccxt**, cached to `data/ohlcv_cache/`:

```
data/ohlcv_cache/
├── SOL_USDT_15m_24m.csv    ← 24 months of 15-min bars
├── SOL_USDT_1h_24m.csv     ← 24 months of 1-hour bars  (17,280 bars)
├── SOL_USDT_4h_24m.csv     ← 24 months of 4-hour bars  (4,320 bars)
└── ...
```

Cache is auto-refreshed if older than 24 hours.

---

## Raw OHLCV — 6 Columns

Direct from Binance:

| Column | Type | Example | Notes |
|---|---|---|---|
| `timestamp` | datetime | `2026-05-01 12:00:00` | Bar OPEN time (UTC) |
| `open` | float | `84.01` | Opening price |
| `high` | float | `84.06` | High of the bar |
| `low` | float | `83.92` | Low of the bar |
| `close` | float | `83.96` | Closing price |
| `volume` | float | `8721.72` | Volume (in SOL) |

**Date range available (24m):** `2024-05-11` → `2026-05-01` (~720 days)

---

## After `compute_indicators(df, config)` — 24 Columns

The strategies receive this enriched version. Indicators are computed
in `src/analysis/technical.py`.

### 📊 Trend Indicators

| Column | Default Period | What It Is |
|---|---|---|
| `ema_fast` | 50 | Fast EMA (50 periods) |
| `ema_slow` | 200 | Slow EMA (200 periods) |
| `vwap` | session | Volume-weighted average price |

### 📈 Oscillators / Momentum

| Column | Default | Range |
|---|---|---|
| `rsi` | 14 | 0–100 (>70 overbought, <30 oversold) |
| `macd` | 12,26 | unbounded (EMA fast - EMA slow) |
| `macd_signal` | 9 | unbounded (EMA of macd) |
| `macd_histogram` | — | unbounded (macd - macd_signal) |

### 📦 Bollinger Bands

| Column | Default | What It Is |
|---|---|---|
| `bb_upper` | 20, 2σ | Upper band (sma + 2× stdev) |
| `bb_mid` | 20 | Middle band (SMA) |
| `bb_lower` | 20, 2σ | Lower band |

### 🌪️ Volatility

| Column | Default | What It Is |
|---|---|---|
| `atr` | 14 | Average True Range (in price units) |

### 💱 Volume

| Column | Default | What It Is |
|---|---|---|
| `obv` | — | On-Balance Volume (cumulative) |
| `volume_sma` | 20 | Volume SMA |
| `volume_spike` | bool | True when volume > 2× SMA |

### ☁️ Ichimoku

| Column | Default | What It Is |
|---|---|---|
| `ichimoku_conversion` | 9 | Tenkan-sen |
| `ichimoku_base` | 26 | Kijun-sen |
| `ichimoku_a` | — | Senkou Span A (leading) |
| `ichimoku_b` | 52 | Senkou Span B (leading) |

---

## Sample Last Row (4H — May 1, 2026)

```
timestamp:               2026-05-01 12:00:00
open:                    84.01
high:                    84.06
low:                     83.92
close:                   83.96
volume:                  8,721.72

# Trend
ema_fast (50):           84.58
ema_slow (200):           85.20
vwap:                    83.91

# Oscillators
rsi (14):                48.99
macd:                     -0.35
macd_signal:              -0.52
macd_histogram:            0.17

# Bands
bb_upper (20, 2σ):       84.92
bb_mid (20):             83.61
bb_lower (20, 2σ):       82.31

# Volatility
atr (14):                 0.95

# Volume
obv:                  -35,295,881
volume_sma:           283,957
volume_spike:          False

# Ichimoku
ichimoku_conversion:     83.27
ichimoku_base:           83.62
ichimoku_a:              83.44
ichimoku_b:              84.74
```

---

## How To Use In A Strategy

```python
def generate_signals(df: pd.DataFrame, params: dict) -> list[Signal]:
    signals = []
    for i in range(50, len(df)):  # warmup for indicators
        # Most-recent bar
        rsi = df["rsi"].iloc[i]
        bb_u = df["bb_upper"].iloc[i]
        atr = df["atr"].iloc[i]
        close = df["close"].iloc[i]

        # Always handle NaN — early bars don't have indicators
        if pd.isna(rsi) or pd.isna(atr):
            continue

        # Your entry condition
        if rsi >= 70 and close > bb_u:
            sl = close + atr * 2.0   # SL above for shorts
            tp = close - atr * 2.0   # TP below
            signals.append(GenericSignal(bar=i, side="short", sl=sl, tp=tp))

    return signals
```

### Backtester Behavior (No Lookahead)

- A signal at bar `i` fills at bar `i+1`'s **open** price
- 0.05% slippage adverse on each fill
- 0.07% fee per fill (= 0.14% RT — matches real Jupiter Perps)
- SL/TP are checked **intra-bar** against `high`/`low`
- Max hold: 96 bars
- Open positions at end of data: abandoned (not counted)

---

## Tips For Tweaking Strategies

### Looking back N bars
```python
old_close = df["close"].iloc[i - N]      # bar N ago
recent_atr = df["atr"].iloc[i - 5:i].mean()  # avg ATR over last 5 bars
```

### Detecting crossovers
```python
# MACD just crossed UP through signal
crossed_up = (df["macd"].iloc[i-1] > df["macd_signal"].iloc[i-1] and
              df["macd"].iloc[i-2] < df["macd_signal"].iloc[i-2])
```

### Detecting touches/sweeps
```python
# Price touched lower BB
touched_lower = df["low"].iloc[i] <= df["bb_lower"].iloc[i]

# Bullish wick rejection from lower BB
bull_wick = (df["low"].iloc[i] < df["bb_lower"].iloc[i] and
             df["close"].iloc[i] > df["bb_lower"].iloc[i])
```

### Multi-bar pattern detection
```python
# 3 consecutive higher closes
all_higher = all(df["close"].iloc[i-k] > df["close"].iloc[i-k-1] for k in range(3))

# Volume increasing
vol_up = (df["volume"].iloc[i] > df["volume"].iloc[i-1] >
          df["volume"].iloc[i-2])
```

### Computing custom indicators on the fly
```python
# 50-period stdev of close (volatility proxy)
volatility = df["close"].rolling(50).std()

# Rate of change
roc = (df["close"].iloc[i] - df["close"].iloc[i-N]) / df["close"].iloc[i-N] * 100

# Custom EMA
custom_ema = df["close"].ewm(span=21, adjust=False).mean()
```

---

## What's NOT In The DataFrame (Advanced)

These come from separate collectors in `src/collectors/`:
- Funding rate (Coinglass)
- Open interest (Coinglass)
- Liquidations (Coinglass + Binance)
- Long/short ratio (Coinglass)
- Fear & Greed Index (Alternative.me)
- DXY / macro (FRED API)
- News headlines (CryptoPanic etc.)
- DeFi metrics (DefiLlama)

These are passed to the AI analyst (`src/analysis/ai_analyst.py`) and the
confluence scorer (`src/analysis/confluence.py`), but the **strategy
generator functions only see OHLCV + technical indicators**.

If you want a strategy that reacts to funding rate spikes etc., it
needs a different interface — those signals would need to be merged
into the DataFrame at backtest time, OR the strategy would take a
second `signals` dict alongside the OHLCV `df`.

---

## Quick Backtester Commands

```bash
# Run all strategies, 24 months, 1h+4h
python -m src.backtester_v2 --months 24

# Single strategy, single timeframe
python -m src.backtester_v2 --months 24 --strategy omnisweep --timeframes 4h

# Force re-fetch from Binance (ignore cache)
python -m src.backtester_v2 --months 24 --no-cache

# Different data window
python -m src.backtester_v2 --months 12 --timeframes 15m,1h,4h
```

Results saved to `data/backtest_v2_results.json`.

---

*Last updated: 2026-05-01*
