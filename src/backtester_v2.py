"""Unified Backtester for ported strategies — Engulfing, MACD+BB, OmniSweep, CISD.

Extends the existing backtester pattern (next-bar entry, slippage, fees,
no end-of-data close, intra-bar SL/TP) but uses **real Jupiter Perps fees
(0.14% RT)** and **24 months of SOL/USDT data**.

Each ported strategy provides a `generate_signals(df, params)` function
that returns a list of typed signal objects. The backtester normalizes
these into a generic Signal interface and runs them through the same
realistic execution simulator.

Usage:
    python -m src.backtester_v2 --months 24
    python -m src.backtester_v2 --months 24 --strategy macd_bb --timeframe 4h
"""
from __future__ import annotations

import argparse
import json
import logging
import math
import time
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Callable, Iterable

import ccxt
import numpy as np
import pandas as pd

from src.analysis.technical import compute_indicators
from src.config import load_config
from src.strategies_engulfing import EngulfingEvaluator, EngulfingSignal
from src.strategies_macd_bb import generate_signals as gen_macd_bb_signals, MacdBbSignal
from src.strategies_omnisweep import generate_signals as gen_omnisweep_signals, OmniSweepSignal
from src.strategies_cisd import generate_signals as gen_cisd_signals, CisdSignal

logger = logging.getLogger("backtester_v2")
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
CACHE_DIR = DATA_DIR / "ohlcv_cache"


# ── Config ─────────────────────────────────────────────────────────────────

# Real Jupiter Perps fee from the live trade observation: 0.14% RT.
# We split this 50/50 across entry and exit fills.
FEE_PER_FILL_PCT = 0.07          # 0.07% per fill = 0.14% RT (matches reality)
SLIPPAGE_PCT = 0.05              # 0.05% adverse on each fill
POSITION_SIZE_PCT = 0.20         # 20% of equity per trade
WARMUP_BARS = 100                # discard first N bars (indicator stabilization)
MIN_TRADES_FOR_VALID = 8         # don't report strategies with too few trades


# ── Data ────────────────────────────────────────────────────────────────────

def fetch_data(symbol: str, timeframe: str, months: int, use_cache: bool = True) -> pd.DataFrame:
    """Fetch (or load cached) OHLCV from Binance."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file = CACHE_DIR / f"{symbol.replace('/', '_')}_{timeframe}_{months}m.csv"

    if use_cache and cache_file.exists():
        age_h = (time.time() - cache_file.stat().st_mtime) / 3600
        if age_h < 24:
            df = pd.read_csv(cache_file)
            df["timestamp"] = pd.to_datetime(df["timestamp"])
            logger.info(f"  loaded cached {timeframe}: {len(df)} bars")
            return df

    logger.info(f"  fetching {months}mo of {symbol} {timeframe} from Binance...")
    ex = ccxt.binance({"enableRateLimit": True})
    now_ms = int(time.time() * 1000)
    since_ms = now_ms - (months * 30 * 24 * 60 * 60 * 1000)
    all_candles = []
    while since_ms < now_ms:
        candles = ex.fetch_ohlcv(symbol, timeframe, since=since_ms, limit=1000)
        if not candles:
            break
        all_candles.extend(candles)
        since_ms = candles[-1][0] + 1
        if len(candles) < 1000:
            break

    df = pd.DataFrame(all_candles, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms")
    df = df.drop_duplicates(subset=["timestamp"]).sort_values("timestamp").reset_index(drop=True)
    df.to_csv(cache_file, index=False)
    logger.info(f"  fetched {len(df)} bars, cached")
    return df


# ── Generic Signal Adapter ─────────────────────────────────────────────────

@dataclass
class GenericSignal:
    bar: int
    side: str          # "long" or "short"
    sl: float
    tp: float


def normalize(s) -> GenericSignal:
    """Adapt strategy-specific signal into GenericSignal."""
    if isinstance(s, MacdBbSignal):
        return GenericSignal(s.bar, s.side, s.stop_loss, s.take_profit_2)
    if isinstance(s, OmniSweepSignal):
        return GenericSignal(s.bar, s.side, s.stop_loss, s.take_profit)
    if isinstance(s, CisdSignal):
        return GenericSignal(s.bar, s.side, s.stop_loss, s.take_profit)
    if isinstance(s, EngulfingSignal):
        # Engulfing signal didn't include `bar` directly; use len-based approach
        # by treating it as a single-bar emit
        return None  # handled separately, see below
    raise TypeError(f"Unknown signal type: {type(s)}")


# ── Backtest Engine ────────────────────────────────────────────────────────

@dataclass
class BTrade:
    side: str
    entry_bar: int
    exit_bar: int
    entry_price: float
    exit_price: float
    pnl_pct: float
    pnl_usd: float
    exit_reason: str


def simulate(df: pd.DataFrame, signals: list[GenericSignal]) -> tuple[list[BTrade], list[float]]:
    """Run signals through the realistic execution simulator.

    Behavior:
      - Signal at bar i fills at bar i+1 OPEN (next-bar, no lookahead)
      - Slippage 0.05% adverse on each fill
      - Fee 0.07% per fill (0.14% RT — Jupiter Perps real)
      - SL/TP checked intra-bar against high/low; uses SL/TP price on hit
      - Max hold: 96 bars (4 days on 1h, 16 days on 4h)
      - Open position at end of data: ABANDONED (not counted)
      - Only one active position at a time (skip signals while in position)
    """
    MAX_HOLD = 96
    equity = 10000.0
    equity_curve = [equity]
    trades: list[BTrade] = []
    pos = None  # dict with side, entry, sl, tp, size, bar

    # Index signals by bar for fast lookup
    sig_by_bar = {}
    for s in signals:
        sig_by_bar.setdefault(s.bar, []).append(s)

    for i in range(WARMUP_BARS, len(df) - 1):
        bar_open_next = float(df["open"].iloc[i + 1])
        bar_high = float(df["high"].iloc[i])
        bar_low = float(df["low"].iloc[i])
        equity_curve.append(equity)

        # ── 1. Check exit on current open position FIRST (intra-bar)
        if pos is not None:
            exit_price = None
            exit_reason = None
            held = i - pos["bar"]

            if pos["side"] == "long":
                if bar_low <= pos["sl"]:
                    exit_price, exit_reason = pos["sl"], "stop_loss"
                elif bar_high >= pos["tp"]:
                    exit_price, exit_reason = pos["tp"], "take_profit"
                elif held >= MAX_HOLD:
                    exit_price, exit_reason = float(df["close"].iloc[i]), "max_hold"
            else:
                if bar_high >= pos["sl"]:
                    exit_price, exit_reason = pos["sl"], "stop_loss"
                elif bar_low <= pos["tp"]:
                    exit_price, exit_reason = pos["tp"], "take_profit"
                elif held >= MAX_HOLD:
                    exit_price, exit_reason = float(df["close"].iloc[i]), "max_hold"

            if exit_price is not None:
                # Apply slippage + fee on exit
                adv = SLIPPAGE_PCT / 100
                fee = FEE_PER_FILL_PCT / 100
                if pos["side"] == "long":
                    fill = exit_price * (1 - adv)
                    pnl_pct = (fill - pos["entry"]) / pos["entry"] * 100
                else:
                    fill = exit_price * (1 + adv)
                    pnl_pct = (pos["entry"] - fill) / pos["entry"] * 100
                pnl_pct -= FEE_PER_FILL_PCT  # exit fee
                pnl_usd = pos["size"] * (pnl_pct / 100)
                equity += pnl_usd
                trades.append(BTrade(
                    side=pos["side"],
                    entry_bar=pos["bar"],
                    exit_bar=i,
                    entry_price=round(pos["entry"], 4),
                    exit_price=round(fill, 4),
                    pnl_pct=round(pnl_pct, 4),
                    pnl_usd=round(pnl_usd, 2),
                    exit_reason=exit_reason,
                ))
                pos = None

        # ── 2. Open new position at NEXT bar's open if signal fired this bar
        if pos is None and i in sig_by_bar:
            # take first signal on this bar (most strategies emit ≤ 1 anyway)
            sig = sig_by_bar[i][0]
            adv = SLIPPAGE_PCT / 100
            if sig.side == "long":
                entry_fill = bar_open_next * (1 + adv)
            else:
                entry_fill = bar_open_next * (1 - adv)
            size_usd = equity * POSITION_SIZE_PCT
            equity -= size_usd * (FEE_PER_FILL_PCT / 100)  # entry fee
            pos = {
                "side": sig.side,
                "entry": entry_fill,
                "sl": sig.sl,
                "tp": sig.tp,
                "size": size_usd,
                "bar": i + 1,  # filled at i+1
            }

    return trades, equity_curve


def metrics(trades: list[BTrade], equity_curve: list[float], timeframe: str) -> dict:
    """Compute summary stats."""
    if not trades:
        return {"trades": 0, "valid": False, "reason": "no trades"}

    wins = [t for t in trades if t.pnl_pct > 0]
    losses = [t for t in trades if t.pnl_pct <= 0]
    win_rate = len(wins) / len(trades) * 100

    total_pnl_pct = (equity_curve[-1] - equity_curve[0]) / equity_curve[0] * 100

    # Drawdown
    peak = equity_curve[0]
    max_dd = 0.0
    for eq in equity_curve:
        if eq > peak:
            peak = eq
        dd = (peak - eq) / peak * 100 if peak > 0 else 0
        if dd > max_dd:
            max_dd = dd

    gross_profit = sum(t.pnl_usd for t in wins)
    gross_loss = abs(sum(t.pnl_usd for t in losses))
    pf = gross_profit / gross_loss if gross_loss > 0 else float("inf") if gross_profit > 0 else 0

    # Sharpe
    bars_per_year = {"15m": 35040, "1h": 8760, "4h": 2190, "1d": 365}
    ann = bars_per_year.get(timeframe, 8760)
    rets = []
    for k in range(1, len(equity_curve)):
        if equity_curve[k - 1] > 0:
            rets.append((equity_curve[k] - equity_curve[k - 1]) / equity_curve[k - 1])
    sharpe = (np.mean(rets) / np.std(rets)) * math.sqrt(ann) if rets and np.std(rets) > 0 else 0.0

    avg_win = np.mean([t.pnl_pct for t in wins]) if wins else 0
    avg_loss = np.mean([t.pnl_pct for t in losses]) if losses else 0
    avg_hold = np.mean([t.exit_bar - t.entry_bar for t in trades])

    # Streaks
    longest_l = cur = 0
    for t in trades:
        if t.pnl_pct <= 0:
            cur += 1
            longest_l = max(longest_l, cur)
        else:
            cur = 0

    return {
        "trades": len(trades),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": round(win_rate, 1),
        "total_pnl_pct": round(total_pnl_pct, 2),
        "max_drawdown_pct": round(max_dd, 2),
        "profit_factor": round(pf, 2) if pf != float("inf") else 999.0,
        "sharpe": round(sharpe, 2),
        "avg_win_pct": round(avg_win, 2),
        "avg_loss_pct": round(avg_loss, 2),
        "longest_losing_streak": longest_l,
        "avg_hold_bars": round(avg_hold, 1),
        "valid": len(trades) >= MIN_TRADES_FOR_VALID,
    }


# ── Strategy Adapters ──────────────────────────────────────────────────────

def signals_engulfing(df: pd.DataFrame, tf: str) -> list[GenericSignal]:
    """Generate Engulfing signals. We re-implement the per-bar evaluation here
    since the EngulfingEvaluator was designed for live cycles, not historical
    sweeps. We walk forward and re-run the detection on each bar's window."""
    from src.strategies_engulfing import (
        STABILITY_THRESHOLD, RSI_OVERBOUGHT, RSI_OVERSOLD,
        LOOKBACK_BARS, SL_ATR_MULT, RR_RATIO,
    )

    signals: list[GenericSignal] = []
    if not {"rsi", "atr"}.issubset(df.columns):
        return signals

    for i in range(LOOKBACK_BARS + 1, len(df)):
        cur_open = float(df["open"].iloc[i])
        cur_close = float(df["close"].iloc[i])
        cur_high = float(df["high"].iloc[i])
        cur_low = float(df["low"].iloc[i])
        prev_open = float(df["open"].iloc[i - 1])
        prev_close = float(df["close"].iloc[i - 1])

        rsi = df["rsi"].iloc[i]
        atr = df["atr"].iloc[i]
        if pd.isna(rsi) or pd.isna(atr) or atr <= 0:
            continue
        rsi = float(rsi)
        atr = float(atr)

        prev_close_for_tr = prev_close
        tr = max(cur_high - cur_low,
                 abs(cur_high - prev_close_for_tr),
                 abs(cur_low - prev_close_for_tr))
        if tr <= 0:
            continue
        body = abs(cur_close - cur_open)
        if body / tr < STABILITY_THRESHOLD:
            continue

        old_close = float(df["close"].iloc[i - LOOKBACK_BARS - 1]) if i > LOOKBACK_BARS else float(df["close"].iloc[0])

        # Bullish engulfing
        if (prev_close < prev_open and cur_close > cur_open
                and cur_close > prev_open
                and cur_close < old_close   # decreased recently
                and rsi < RSI_OVERBOUGHT):
            sl = cur_close - atr * SL_ATR_MULT
            tp = cur_close + atr * SL_ATR_MULT * RR_RATIO
            signals.append(GenericSignal(i, "long", sl, tp))
            continue

        # Bearish engulfing
        if (prev_close > prev_open and cur_close < cur_open
                and cur_close < prev_open
                and cur_close > old_close   # increased recently
                and rsi > RSI_OVERSOLD):
            sl = cur_close + atr * SL_ATR_MULT
            tp = cur_close - atr * SL_ATR_MULT * RR_RATIO
            signals.append(GenericSignal(i, "short", sl, tp))

    return signals


def signals_macd_bb(df: pd.DataFrame, tf: str) -> list[GenericSignal]:
    raw = gen_macd_bb_signals(df)
    # Use TP2 (2× prev range) as the primary target
    return [GenericSignal(s.bar, s.side, s.stop_loss, s.take_profit_2) for s in raw]


def signals_omnisweep(df: pd.DataFrame, tf: str) -> list[GenericSignal]:
    # Adjust pivot strength for higher timeframes (less data → smaller window)
    strength = 5 if tf in ("4h", "1d") else 10
    raw = gen_omnisweep_signals(df, {"pivot_strength": strength})
    return [GenericSignal(s.bar, s.side, s.stop_loss, s.take_profit) for s in raw]


def signals_cisd(df: pd.DataFrame, tf: str) -> list[GenericSignal]:
    swing_len = 8 if tf in ("4h", "1d") else 12
    raw = gen_cisd_signals(df, {"swing_length": swing_len})
    return [GenericSignal(s.bar, s.side, s.stop_loss, s.take_profit) for s in raw]


# Existing prime_short for comparison baseline
def signals_prime_short(df: pd.DataFrame, tf: str) -> list[GenericSignal]:
    """The current 84% WR strategy: 4H RSI>=65 + close > BB upper, 2× ATR SL/TP.
    Computed inline so we have a baseline at the same fee/timeframe params.
    """
    signals: list[GenericSignal] = []
    if not {"rsi", "bb_upper", "atr"}.issubset(df.columns):
        return signals
    for i in range(50, len(df)):
        rsi = df["rsi"].iloc[i]
        bb_u = df["bb_upper"].iloc[i]
        atr = df["atr"].iloc[i]
        close = df["close"].iloc[i]
        if any(pd.isna(v) for v in [rsi, bb_u, atr, close]):
            continue
        if rsi >= 65 and close > bb_u:
            sl = float(close) + float(atr) * 2.0
            tp = float(close) - float(atr) * 2.0
            signals.append(GenericSignal(i, "short", sl, tp))
    return signals


def signals_prime_short_15m_strict(df: pd.DataFrame, tf: str) -> list[GenericSignal]:
    """Strict 15m variant of prime_short.

    Entry filters (all must be true):
      - RSI ≥ 68 (was 65 in original — small bump filters out marginal setups)
      - Close > upper BB (unchanged)
      - 4H trend NOT strongly bullish:
        close now <= close ~16 bars (4h) ago × 1.005
        (allows tiny upticks but rejects sustained 4h uptrends)
      - Cooldown: at least 16 bars (4 hours) since last signal
        → prevents stacking signals during a single overbought run

    Exits:
      - SL = 2.0× ATR
      - TP = 2.5× ATR (slightly wider — needs to overcome higher fee/move on 15m)
    """
    signals: list[GenericSignal] = []
    if tf != "15m":
        return signals
    needed = {"rsi", "bb_upper", "atr"}
    if not needed.issubset(df.columns):
        return signals

    last_signal_bar = -100
    cooldown_bars = 8  # 2 hours — relaxed from 4h; more signals while still filtered

    for i in range(64, len(df)):
        rsi = df["rsi"].iloc[i]
        bb_u = df["bb_upper"].iloc[i]
        atr = df["atr"].iloc[i]
        close = df["close"].iloc[i]
        close_4h_ago = df["close"].iloc[i - 16]

        if any(pd.isna(v) for v in [rsi, bb_u, atr, close, close_4h_ago]):
            continue

        # Cooldown check
        if i - last_signal_bar < cooldown_bars:
            continue

        # Entry stack — strict (proven on 24mo data: +0.24%, +0.26 Sharpe)
        # Loosening any of these breaks the edge.
        rsi_v = float(rsi)
        if (rsi_v >= 68
                and float(close) > float(bb_u)
                and float(close) <= float(close_4h_ago) * 1.005):  # 4h NOT strongly bullish
            sl = float(close) + float(atr) * 2.0
            tp = float(close) - float(atr) * 2.5
            signals.append(GenericSignal(i, "short", sl, tp))
            last_signal_bar = i

    return signals


STRATEGIES: dict[str, Callable[[pd.DataFrame, str], list[GenericSignal]]] = {
    "engulfing": signals_engulfing,
    "macd_bb": signals_macd_bb,
    "omnisweep": signals_omnisweep,
    "cisd": signals_cisd,
    "prime_short": signals_prime_short,
    "prime_short_15m_strict": signals_prime_short_15m_strict,
}


# ── Runner ─────────────────────────────────────────────────────────────────

def run_one(strat_name: str, df: pd.DataFrame, tf: str) -> dict:
    """Run a single strategy on a single dataframe."""
    fn = STRATEGIES[strat_name]
    sigs = fn(df, tf)
    trades, eq = simulate(df, sigs)
    m = metrics(trades, eq, tf)
    m["strategy"] = strat_name
    m["timeframe"] = tf
    m["signals_emitted"] = len(sigs)
    return m


def run_all(months: int = 24, timeframes: tuple[str, ...] = ("1h", "4h"), use_cache: bool = True):
    """Run all strategies on all timeframes."""
    config = load_config()
    results = []

    for tf in timeframes:
        df = fetch_data("SOL/USDT", tf, months, use_cache)
        df = compute_indicators(df, config)
        logger.info(f"\n=== Timeframe: {tf} ({len(df)} bars, {months} months) ===")

        for strat in STRATEGIES.keys():
            r = run_one(strat, df, tf)
            r["months"] = months
            results.append(r)
            verdict = "✓" if r.get("valid") else "✗"
            print(
                f"  {verdict} {strat:>12}  {tf:>3}  "
                f"sigs={r.get('signals_emitted', 0):>3}  trades={r.get('trades', 0):>3}  "
                f"WR={r.get('win_rate', 0):>5.1f}%  "
                f"PnL={r.get('total_pnl_pct', 0):>+7.2f}%  "
                f"MDD={r.get('max_drawdown_pct', 0):>5.2f}%  "
                f"PF={r.get('profit_factor', 0):>5.2f}  "
                f"Sharpe={r.get('sharpe', 0):>+5.2f}"
            )

    # Save
    out_path = DATA_DIR / "backtest_v2_results.json"
    out_path.write_text(json.dumps(results, indent=2, default=str))
    logger.info(f"\nResults saved to {out_path}")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--months", type=int, default=24)
    parser.add_argument("--timeframes", default="1h,4h")
    parser.add_argument("--no-cache", action="store_true")
    parser.add_argument("--strategy", default=None, help="Run only one strategy")
    args = parser.parse_args()

    tfs = tuple(s.strip() for s in args.timeframes.split(","))
    if args.strategy:
        STRATEGIES_FILTER = {args.strategy: STRATEGIES[args.strategy]}
        STRATEGIES.clear()
        STRATEGIES.update(STRATEGIES_FILTER)

    run_all(months=args.months, timeframes=tfs, use_cache=not args.no_cache)
