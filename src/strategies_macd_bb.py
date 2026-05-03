"""MACD + Bollinger Band Reversal Strategy — ported from "MACD & BB Strategy by Leo".

⚠️ DEPRECATED (2026-05-01) — Backtest verdict: only 7 signals fired across
24 months on 1h, 0 signals on 4h. The dual condition (BB tag + fresh MACD
cross on same bar) is too strict to be useful. See docs/BACKTEST_VERDICT_2026-05-01.md.

Kept here as REFERENCE CODE. NOT wired into live trading. Could possibly
work with relaxed conditions — e.g., MACD cross within last 3 bars rather
than the previous bar — but as ported it almost never fires.

──────── Original docstring below ────────

Entry logic:
  LONG: previous candle's body tagged (or pierced) lower BB, body still in
        the lower half of the BB, AND MACD just crossed above signal on
        last bar (fresh momentum cross).
  SHORT: mirror at upper BB.

Exit:
  SL: 2× previous bar range from entry
  TP1/2/3: 1×, 2×, 3× previous bar range (we'll use TP2 for backtest)

Designed to fire EARLIER than prime_short (which requires close > BB upper).
This requires only a BB tag + momentum confirmation. Less extreme entry,
more frequent setups, momentum-confirmed.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import pandas as pd


@dataclass
class MacdBbSignal:
    bar: int
    side: Literal["long", "short"]
    entry_price: float        # bar's close (will fill at NEXT bar's open in backtest)
    stop_loss: float
    take_profit_1: float      # 1× prev range
    take_profit_2: float      # 2× prev range
    take_profit_3: float      # 3× prev range
    rsi: float
    macd_hist: float
    prev_range: float


def generate_signals(df: pd.DataFrame, params: dict | None = None) -> list[MacdBbSignal]:
    """Generate entries on each confirmed bar.

    df must have: open, high, low, close, bb_upper, bb_lower, bb_mid, rsi,
    macd, macd_signal, macd_histogram (provided by compute_indicators).
    """
    params = params or {}
    sl_mult = params.get("sl_mult", 2.0)        # SL = N× prev bar range
    tp_target_mult = params.get("tp_mult", 2.0)   # primary TP = N× prev bar range

    signals: list[MacdBbSignal] = []

    if not {"open", "high", "low", "close", "bb_upper", "bb_lower", "bb_mid",
            "macd", "macd_signal"}.issubset(df.columns):
        return signals

    # need 3 prior bars for prev[-1] body check + 2-bar MACD comparison
    for i in range(3, len(df)):
        # current bar (i-1 is the "previous" candle in Pine)
        # In Pine: close[1] = previous bar's close (= our df[i-1])
        # In Pine: macd_line[1], macd_line[2] = i-1 and i-2

        prev_open = df["open"].iloc[i - 1]
        prev_close = df["close"].iloc[i - 1]
        prev_high = df["high"].iloc[i - 1]
        prev_low = df["low"].iloc[i - 1]
        bb_upper_prev = df["bb_upper"].iloc[i - 1]
        bb_lower_prev = df["bb_lower"].iloc[i - 1]
        bb_mid = df["bb_mid"].iloc[i - 1]
        macd_prev = df["macd"].iloc[i - 1]
        signal_prev = df["macd_signal"].iloc[i - 1]
        macd_prev2 = df["macd"].iloc[i - 2]
        signal_prev2 = df["macd_signal"].iloc[i - 2]

        if pd.isna(bb_upper_prev) or pd.isna(macd_prev) or pd.isna(macd_prev2):
            continue

        body_low = min(prev_open, prev_close)
        body_high = max(prev_open, prev_close)
        prev_range = prev_high - prev_low
        if prev_range <= 0:
            continue

        # ── BUY signal ─────
        # body_low <= BB lower (tagged or pierced lower band)
        # body_high <= mid (still in lower half)
        # MACD just crossed UP through signal: macd_prev > signal_prev AND macd_prev2 < signal_prev2
        macd_just_crossed_up = macd_prev > signal_prev and macd_prev2 < signal_prev2
        if (body_low <= bb_lower_prev
                and body_high <= bb_mid
                and macd_just_crossed_up):
            entry = df["close"].iloc[i]
            sl = body_low - prev_range * sl_mult
            tp1 = entry + prev_range * 1
            tp2 = entry + prev_range * tp_target_mult
            tp3 = entry + prev_range * 3
            signals.append(MacdBbSignal(
                bar=i,
                side="long",
                entry_price=float(entry),
                stop_loss=float(sl),
                take_profit_1=float(tp1),
                take_profit_2=float(tp2),
                take_profit_3=float(tp3),
                rsi=float(df["rsi"].iloc[i - 1]) if "rsi" in df.columns and not pd.isna(df["rsi"].iloc[i - 1]) else 0,
                macd_hist=float(df["macd_histogram"].iloc[i - 1]) if "macd_histogram" in df.columns and not pd.isna(df["macd_histogram"].iloc[i - 1]) else 0,
                prev_range=float(prev_range),
            ))
            continue  # don't generate dual signals on same bar

        # ── SELL signal ─────
        # body_high >= BB upper, body_low >= mid
        # MACD just crossed DOWN
        macd_just_crossed_down = macd_prev < signal_prev and macd_prev2 > signal_prev2
        if (body_high >= bb_upper_prev
                and body_low >= bb_mid
                and macd_just_crossed_down):
            entry = df["close"].iloc[i]
            sl = body_high + prev_range * sl_mult
            tp1 = entry - prev_range * 1
            tp2 = entry - prev_range * tp_target_mult
            tp3 = entry - prev_range * 3
            signals.append(MacdBbSignal(
                bar=i,
                side="short",
                entry_price=float(entry),
                stop_loss=float(sl),
                take_profit_1=float(tp1),
                take_profit_2=float(tp2),
                take_profit_3=float(tp3),
                rsi=float(df["rsi"].iloc[i - 1]) if "rsi" in df.columns and not pd.isna(df["rsi"].iloc[i - 1]) else 0,
                macd_hist=float(df["macd_histogram"].iloc[i - 1]) if "macd_histogram" in df.columns and not pd.isna(df["macd_histogram"].iloc[i - 1]) else 0,
                prev_range=float(prev_range),
            ))

    return signals
