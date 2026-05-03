"""CISD — Change In State of Delivery (ICT concept) — ported from "CISD" indicator.

The premise: a "Change in State of Delivery" is a market structure shift
where price first sweeps a swing high/low (grabs liquidity), then prints
a candle that closes through the open of the previous opposite-color
candle — confirming a reversal.

Strong CISD = CISD + recent liquidity sweep (highest conviction).

Logic:
  1. Track swing highs/lows (N-bar pivots).
  2. Track "wicked" levels (when high >= old swing_high or low <= old swing_low).
  3. Detect "potential CISD" candles:
       - Bear potential: prev red, current green (color flip)
       - Bull potential: prev green, current red
  4. CISD confirmed when current close BREAKS the recorded potential level
     (cleanly through the structure).
  5. Tolerance filter (0.7 default): the move must be "clean enough" — the
     ratio of (highest_close - level) / (top_of_red_block - level) > 0.7.
  6. STRONG signal: CISD + opposing-side liquidity sweep within last N bars.

We backtest the STRONG variant only — that's the high-conviction signal.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import pandas as pd


@dataclass
class CisdSignal:
    bar: int
    side: Literal["long", "short"]
    entry_price: float
    stop_loss: float
    take_profit: float
    cisd_level: float          # the level whose break confirmed the CISD
    swept_level: float         # the swept liquidity level
    sweep_age_bars: int


def _detect_pivots(df: pd.DataFrame, length: int) -> tuple[dict[int, float], dict[int, float]]:
    """Return {bar_idx: value} maps for confirmed swing highs & lows.

    A pivot at bar i is confirmed at bar i+length (so it CAN be used at
    that later bar without lookahead bias).
    """
    highs_map: dict[int, float] = {}
    lows_map: dict[int, float] = {}
    highs = df["high"]
    lows = df["low"]
    n = len(df)

    for i in range(length, n - length):
        h = highs.iloc[i]
        l = lows.iloc[i]
        if pd.isna(h) or pd.isna(l):
            continue
        is_pivot_high = True
        is_pivot_low = True
        for j in range(i - length, i + length + 1):
            if j == i:
                continue
            if highs.iloc[j] > h:
                is_pivot_high = False
            if lows.iloc[j] < l:
                is_pivot_low = False
        if is_pivot_high:
            highs_map[i] = float(h)
        if is_pivot_low:
            lows_map[i] = float(l)

    return highs_map, lows_map


def generate_signals(df: pd.DataFrame, params: dict | None = None) -> list[CisdSignal]:
    """Detect Strong CISD signals (CISD + recent liquidity sweep)."""
    params = params or {}
    length = params.get("swing_length", 12)
    tolerance = params.get("tolerance", 0.7)
    expiry_bars = params.get("expiry_bars", 100)
    liquidity_lookback = params.get("liquidity_lookback", 10)
    sl_atr_mult = params.get("sl_atr_mult", 1.5)
    rr_ratio = params.get("rr_ratio", 2.0)

    signals: list[CisdSignal] = []

    if not {"open", "high", "low", "close", "atr"}.issubset(df.columns):
        return signals

    pivot_highs, pivot_lows = _detect_pivots(df, length)

    # Track:
    #   - active pivots (not yet wicked, not expired)
    #   - last wicked levels + when they were wicked
    active_pivot_highs: list[tuple[int, float]] = []  # (bar_idx, level)
    active_pivot_lows: list[tuple[int, float]] = []
    last_wicked_high_bar: int | None = None
    last_wicked_high_lvl: float | None = None
    last_wicked_low_bar: int | None = None
    last_wicked_low_lvl: float | None = None

    # Bear/bull potential candidates (from color-flip candles)
    bear_potential: list[tuple[int, float]] = []  # (bar_idx, open_price)
    bull_potential: list[tuple[int, float]] = []

    for i in range(length + 1, len(df)):
        bar_open = float(df["open"].iloc[i])
        bar_close = float(df["close"].iloc[i])
        bar_high = float(df["high"].iloc[i])
        bar_low = float(df["low"].iloc[i])
        bar_atr = df["atr"].iloc[i]
        if pd.isna(bar_atr) or bar_atr <= 0:
            continue
        bar_atr = float(bar_atr)

        # Confirm new pivots (formed `length` bars ago)
        confirm_idx = i - length
        if confirm_idx in pivot_highs:
            active_pivot_highs.append((confirm_idx, pivot_highs[confirm_idx]))
        if confirm_idx in pivot_lows:
            active_pivot_lows.append((confirm_idx, pivot_lows[confirm_idx]))

        # Drop expired pivots
        active_pivot_highs = [(b, l) for b, l in active_pivot_highs if i - b < expiry_bars]
        active_pivot_lows = [(b, l) for b, l in active_pivot_lows if i - b < expiry_bars]

        # Check if current bar wicks any active pivot
        for j in reversed(range(len(active_pivot_highs))):
            b, lvl = active_pivot_highs[j]
            if bar_high >= lvl:
                last_wicked_high_bar = i
                last_wicked_high_lvl = lvl
                active_pivot_highs.pop(j)
        for j in reversed(range(len(active_pivot_lows))):
            b, lvl = active_pivot_lows[j]
            if bar_low <= lvl:
                last_wicked_low_bar = i
                last_wicked_low_lvl = lvl
                active_pivot_lows.pop(j)

        prev_open = float(df["open"].iloc[i - 1])
        prev_close = float(df["close"].iloc[i - 1])

        # Bear potential: prev red, current green → record current OPEN
        if prev_close < prev_open and bar_close > bar_open:
            bear_potential.insert(0, (i, bar_open))
        # Bull potential: prev green, current red → record current OPEN
        if prev_close > prev_open and bar_close < bar_open:
            bull_potential.insert(0, (i, bar_open))

        # ── BEARISH CISD: close below a bear_potential level
        for j in range(len(bear_potential)):
            cand_bar, cand_lvl = bear_potential[j]
            if bar_close < cand_lvl:
                # Tolerance check: highest close from cand_bar to here vs first red bar's open
                highest = float(df["close"].iloc[cand_bar:i + 1].max())
                # find top of red-candle run starting after cand_bar
                top = 0.0
                k = cand_bar + 1
                while k < len(df):
                    o = float(df["open"].iloc[k])
                    c = float(df["close"].iloc[k])
                    if c < o:  # red candle
                        top = max(top, o)
                        k += 1
                    else:
                        break
                if top <= cand_lvl:
                    bear_potential.clear()
                    break
                ratio = (highest - cand_lvl) / (top - cand_lvl)
                if ratio > tolerance:
                    # Confirmed bearish CISD — check for STRONG (recent sweep)
                    is_strong = (
                        last_wicked_high_bar is not None
                        and (i - last_wicked_high_bar) <= liquidity_lookback
                        and last_wicked_high_lvl is not None
                        and bar_close < last_wicked_high_lvl
                    )
                    if is_strong:
                        sl = bar_close + bar_atr * sl_atr_mult
                        tp = bar_close - (sl - bar_close) * rr_ratio
                        signals.append(CisdSignal(
                            bar=i,
                            side="short",
                            entry_price=bar_close,
                            stop_loss=float(sl),
                            take_profit=float(tp),
                            cisd_level=cand_lvl,
                            swept_level=last_wicked_high_lvl,
                            sweep_age_bars=i - last_wicked_high_bar,
                        ))
                bear_potential.clear()
                break
            else:
                # Doesn't close below this candidate — try next
                continue
        # If first candidate wasn't broken, we can't process older ones either

        # ── BULLISH CISD: close above a bull_potential level
        for j in range(len(bull_potential)):
            cand_bar, cand_lvl = bull_potential[j]
            if bar_close > cand_lvl:
                lowest = float(df["close"].iloc[cand_bar:i + 1].min())
                bottom = 0.0
                k = cand_bar + 1
                while k < len(df):
                    o = float(df["open"].iloc[k])
                    c = float(df["close"].iloc[k])
                    if c > o:  # green
                        bottom = min(bottom, o) if bottom > 0 else o
                        k += 1
                    else:
                        break
                if bottom <= 0 or bottom >= cand_lvl:
                    bull_potential.clear()
                    break
                ratio = (cand_lvl - lowest) / (cand_lvl - bottom)
                if ratio > tolerance:
                    is_strong = (
                        last_wicked_low_bar is not None
                        and (i - last_wicked_low_bar) <= liquidity_lookback
                        and last_wicked_low_lvl is not None
                        and bar_close > last_wicked_low_lvl
                    )
                    if is_strong:
                        sl = bar_close - bar_atr * sl_atr_mult
                        tp = bar_close + (bar_close - sl) * rr_ratio
                        signals.append(CisdSignal(
                            bar=i,
                            side="long",
                            entry_price=bar_close,
                            stop_loss=float(sl),
                            take_profit=float(tp),
                            cisd_level=cand_lvl,
                            swept_level=last_wicked_low_lvl,
                            sweep_age_bars=i - last_wicked_low_bar,
                        ))
                bull_potential.clear()
                break

    return signals
