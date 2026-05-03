"""OmniSweep Liquidity Sweep Reversal Strategy — ported from "Indicator OmniSweep".

Concept: pivots become "liquidity pools" (resting stop orders). When price
sweeps a pivot (wicks above/below it but closes back through), it grabbed
those stops then reversed. That's a high-conviction reversal.

Logic:
  1. Detect pivot highs/lows (window=N bars left + N bars right)
  2. Track active (un-broken) pivots
  3. SHORT signal: high > pivot_high AND close < pivot_high
     (price wicked above resistance, closed below = sweep + reject)
  4. LONG signal: low < pivot_low AND close > pivot_low
     (price wicked below support, closed above = sweep + reject)
  5. Optional trend filter: only short in downtrend (price < EMA50),
     only long in uptrend.

Adjustments for SOL: pivot strength=10 (was 15 for forex H1) so signals
fire more frequently on lower timeframes.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import pandas as pd


@dataclass
class OmniSweepSignal:
    bar: int
    side: Literal["long", "short"]
    entry_price: float
    stop_loss: float
    take_profit: float
    pivot_level: float        # the swept pivot
    pivot_age_bars: int       # how many bars old was the pivot
    sweep_distance: float     # how far we wicked past the pivot
    risk_reward: float


def _is_pivot_high(highs: pd.Series, i: int, strength: int) -> bool:
    """Check if bar i is a pivot high (highest in [i-strength, i+strength])."""
    if i < strength or i > len(highs) - strength - 1:
        return False
    val = highs.iloc[i]
    if pd.isna(val):
        return False
    for j in range(i - strength, i + strength + 1):
        if j == i:
            continue
        if highs.iloc[j] >= val:
            return False
    return True


def _is_pivot_low(lows: pd.Series, i: int, strength: int) -> bool:
    if i < strength or i > len(lows) - strength - 1:
        return False
    val = lows.iloc[i]
    if pd.isna(val):
        return False
    for j in range(i - strength, i + strength + 1):
        if j == i:
            continue
        if lows.iloc[j] <= val:
            return False
    return True


def generate_signals(df: pd.DataFrame, params: dict | None = None) -> list[OmniSweepSignal]:
    """Detect liquidity sweep reversals.

    Sweep is only confirmed `strength` bars after the pivot bar (need future
    bars to confirm the pivot itself). This is realistic — backtester can use
    confirmed pivots without lookahead.
    """
    params = params or {}
    strength = params.get("pivot_strength", 10)
    use_trend_filter = params.get("use_trend_filter", True)
    ema_len = params.get("trend_ema", 50)
    sl_atr_mult = params.get("sl_atr_mult", 1.5)
    rr_ratio = params.get("rr_ratio", 2.0)

    signals: list[OmniSweepSignal] = []

    if not {"open", "high", "low", "close", "atr"}.issubset(df.columns):
        return signals

    # ── Detect all pivots first (pivot at bar i is confirmed at bar i+strength)
    pivot_highs: list[tuple[int, float]] = []  # (bar_index, value)
    pivot_lows: list[tuple[int, float]] = []
    highs = df["high"]
    lows = df["low"]

    for i in range(strength, len(df) - strength):
        if _is_pivot_high(highs, i, strength):
            pivot_highs.append((i, float(highs.iloc[i])))
        if _is_pivot_low(lows, i, strength):
            pivot_lows.append((i, float(lows.iloc[i])))

    # Trend EMA
    ema = df["close"].ewm(span=ema_len, adjust=False).mean()

    # ── Walk forward, sweep-check each bar against active pivots
    # An active pivot is one that hasn't been "broken" by close
    active_highs: list[tuple[int, float]] = []
    active_lows: list[tuple[int, float]] = []

    # We process bars sequentially, adding pivots as they confirm
    next_high_idx = 0  # next pivot_high to add as it confirms
    next_low_idx = 0

    for i in range(strength + 1, len(df)):
        bar_close = float(df["close"].iloc[i])
        bar_high = float(df["high"].iloc[i])
        bar_low = float(df["low"].iloc[i])
        bar_atr = df["atr"].iloc[i]
        if pd.isna(bar_atr) or bar_atr <= 0:
            continue
        bar_atr = float(bar_atr)

        # Add newly-confirmed pivots (those formed `strength` bars ago)
        # A pivot at bar P is confirmed at bar P + strength
        confirm_bar = i - strength
        while (next_high_idx < len(pivot_highs)
               and pivot_highs[next_high_idx][0] <= confirm_bar):
            active_highs.append(pivot_highs[next_high_idx])
            next_high_idx += 1
        while (next_low_idx < len(pivot_lows)
               and pivot_lows[next_low_idx][0] <= confirm_bar):
            active_lows.append(pivot_lows[next_low_idx])
            next_low_idx += 1

        # Trend gate
        ema_val = float(ema.iloc[i])
        is_uptrend = bar_close > ema_val
        is_downtrend = bar_close < ema_val

        # Remove "broken" pivots (close above pivot_high = no longer resistance)
        active_highs = [(idx, lvl) for idx, lvl in active_highs if bar_close <= lvl]
        active_lows = [(idx, lvl) for idx, lvl in active_lows if bar_close >= lvl]

        # ── SWEEP HIGH (bearish reversal): high > pivot_high, close < pivot_high
        for j in reversed(range(len(active_highs))):
            ph_idx, ph_lvl = active_highs[j]
            if bar_high > ph_lvl and bar_close < ph_lvl:
                if use_trend_filter and not is_downtrend:
                    active_highs.pop(j)
                    continue
                sl = bar_close + bar_atr * sl_atr_mult
                tp = bar_close - (sl - bar_close) * rr_ratio
                signals.append(OmniSweepSignal(
                    bar=i,
                    side="short",
                    entry_price=bar_close,
                    stop_loss=float(sl),
                    take_profit=float(tp),
                    pivot_level=ph_lvl,
                    pivot_age_bars=i - ph_idx,
                    sweep_distance=bar_high - ph_lvl,
                    risk_reward=rr_ratio,
                ))
                active_highs.pop(j)
                break  # one signal per bar

        # ── SWEEP LOW (bullish reversal): low < pivot_low, close > pivot_low
        for j in reversed(range(len(active_lows))):
            pl_idx, pl_lvl = active_lows[j]
            if bar_low < pl_lvl and bar_close > pl_lvl:
                if use_trend_filter and not is_uptrend:
                    active_lows.pop(j)
                    continue
                sl = bar_close - bar_atr * sl_atr_mult
                tp = bar_close + (bar_close - sl) * rr_ratio
                signals.append(OmniSweepSignal(
                    bar=i,
                    side="long",
                    entry_price=bar_close,
                    stop_loss=float(sl),
                    take_profit=float(tp),
                    pivot_level=pl_lvl,
                    pivot_age_bars=i - pl_idx,
                    sweep_distance=pl_lvl - bar_low,
                    risk_reward=rr_ratio,
                ))
                active_lows.pop(j)
                break

    return signals
