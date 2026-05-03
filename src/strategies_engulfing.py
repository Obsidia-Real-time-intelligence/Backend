"""Engulfing Reversal Strategy — ported from GainzAlgo V2 [Alpha].

⚠️ DEPRECATED (2026-05-01) — Backtest verdict: -26.8% PnL on 1h, -4.2% on
4h over 24 months with real fees. Win rate 31-33% — too low to overcome
the asymmetric R:R. See docs/BACKTEST_VERDICT_2026-05-01.md.

Kept here as REFERENCE CODE only. NOT wired into live trading. Could
potentially work with stricter filters (volume confirmation, multi-bar
trend gate, MACD or RSI alignment), but as ported it loses money.

──────── Original docstring below ────────

A mean-reversion / pattern-based entry that looks for stable engulfing
candles after extended one-directional moves.

Original Pine Script logic, ported with SOL-tuned parameters:

LONG entry:
  - Bullish engulfing on confirmed bar (prev red, current green, current
    close > prev open)
  - "Stable candle" filter: real body > 70% of true range (rejects dojis)
  - RSI < 65 — not extremely overbought (was 80 in original)
  - Price has decreased over last 14 bars (was 10) — i.e., we're catching
    a reversal, not a continuation

SHORT entry: mirror logic.

Risk management:
  - SL: 1.5x ATR away from entry (original was 1x — too tight for SOL)
  - TP: 2x SL distance (R:R 1:2)

This strategy complements the existing prime_short / oversold_long
strategies because it fires on a different mode (engulfing pattern, not
BB extreme). Different entry conditions = uncorrelated signal.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

import pandas as pd

logger = logging.getLogger(__name__)


@dataclass
class EngulfingSignal:
    side: Literal["long", "short"]
    price: float
    rsi: float
    stop_loss: float
    take_profit: float
    risk_reward: float
    timeframe: str
    body_strength: float  # body / true_range (0-1, higher = stronger candle)
    bars_since_reversal: int  # bars since price was higher (long) or lower (short)
    details: str


# ── Parameters (tuned for SOL/USDT) ────────────────────────────────

STABILITY_THRESHOLD = 0.65   # real body must be > 65% of true range
RSI_PERIOD = 14
RSI_OVERBOUGHT = 65          # original was 80 — too lax for SOL mean-reversion
RSI_OVERSOLD = 35            # mirror
LOOKBACK_BARS = 14           # bars to check for prior trend (was 10)
ATR_PERIOD = 14
SL_ATR_MULT = 1.5            # original 1× too tight for SOL
RR_RATIO = 2.0               # 1:2 risk-to-reward

# Cooldown so we don't spam signals on similar bars
COOLDOWN_MINUTES_PER_TF = {
    "15m": 30,
    "1h": 60,
    "4h": 240,
    "1d": 720,
}


class EngulfingEvaluator:
    """Detects engulfing reversal signals across one or more timeframes."""

    def __init__(self):
        # last alert per (timeframe, side) so longs and shorts don't share cooldown
        self._last_alert: dict[tuple[str, str], datetime] = {}

    def evaluate(
        self,
        ohlcv_frames: dict[str, pd.DataFrame | None],
        timeframes: tuple[str, ...] = ("1h", "4h"),
    ) -> list[EngulfingSignal]:
        """Run the strategy on each requested timeframe and return new signals."""
        signals: list[EngulfingSignal] = []
        for tf in timeframes:
            df = ohlcv_frames.get(tf)
            if df is None or len(df) < max(LOOKBACK_BARS + 5, RSI_PERIOD + 5):
                continue
            sig = self._evaluate_one(df, tf)
            if sig is None:
                continue
            if not self._can_alert(tf, sig.side):
                continue
            signals.append(sig)
            self._last_alert[(tf, sig.side)] = datetime.utcnow()
        return signals

    def _can_alert(self, tf: str, side: str) -> bool:
        last = self._last_alert.get((tf, side))
        if last is None:
            return True
        cooldown = timedelta(minutes=COOLDOWN_MINUTES_PER_TF.get(tf, 60))
        return (datetime.utcnow() - last) >= cooldown

    def _evaluate_one(self, df: pd.DataFrame, tf: str) -> EngulfingSignal | None:
        """Evaluate the most recent bar for an engulfing reversal signal."""
        if not {"open", "high", "low", "close"}.issubset(df.columns):
            return None

        # We expect indicator columns to already exist; if not, compute on-the-fly
        rsi = df.get("rsi")
        atr = df.get("atr")
        if rsi is None or atr is None:
            return None

        last = df.iloc[-1]
        prev = df.iloc[-2]

        cur_open = float(last["open"])
        cur_close = float(last["close"])
        cur_high = float(last["high"])
        cur_low = float(last["low"])
        prev_open = float(prev["open"])
        prev_close = float(prev["close"])
        prev_high = float(prev["high"])
        prev_low = float(prev["low"])

        last_rsi_raw = last.get("rsi")
        last_atr_raw = last.get("atr")
        if last_rsi_raw is None or last_atr_raw is None:
            return None
        if pd.isna(last_rsi_raw) or pd.isna(last_atr_raw):
            return None

        rsi_val = float(last_rsi_raw)
        atr_val = float(last_atr_raw)
        if atr_val <= 0:
            return None

        # True range of CURRENT bar
        prev_close_for_tr = float(prev_close)
        true_range = max(
            cur_high - cur_low,
            abs(cur_high - prev_close_for_tr),
            abs(cur_low - prev_close_for_tr),
        )
        if true_range <= 0:
            return None

        body = abs(cur_close - cur_open)
        body_strength = body / true_range
        if body_strength < STABILITY_THRESHOLD:
            return None

        # Trend context — look back N bars to confirm direction we're reversing
        if len(df) <= LOOKBACK_BARS:
            return None
        old_close = float(df["close"].iloc[-LOOKBACK_BARS - 1])

        # ── BULLISH ENGULFING (LONG) ──
        bullish_engulf = (
            prev_close < prev_open       # prev candle was red
            and cur_close > cur_open      # current candle is green
            and cur_close > prev_open     # current close > prev open (engulfing)
        )
        decreased_recently = cur_close < old_close

        if bullish_engulf and decreased_recently and rsi_val < RSI_OVERBOUGHT:
            sl = cur_close - atr_val * SL_ATR_MULT
            tp = cur_close + atr_val * SL_ATR_MULT * RR_RATIO
            sl_dist = cur_close - sl
            return EngulfingSignal(
                side="long",
                price=round(cur_close, 4),
                rsi=round(rsi_val, 1),
                stop_loss=round(sl, 4),
                take_profit=round(tp, 4),
                risk_reward=round(RR_RATIO, 2),
                timeframe=tf,
                body_strength=round(body_strength, 3),
                bars_since_reversal=LOOKBACK_BARS,
                details=(
                    f"Bullish engulfing | RSI {rsi_val:.0f} | "
                    f"body {body_strength:.0%} | down {LOOKBACK_BARS} bars "
                    f"({old_close:.2f}→{cur_close:.2f})"
                ),
            )

        # ── BEARISH ENGULFING (SHORT) ──
        bearish_engulf = (
            prev_close > prev_open       # prev candle was green
            and cur_close < cur_open      # current candle is red
            and cur_close < prev_open     # current close < prev open (engulfing)
        )
        increased_recently = cur_close > old_close

        if bearish_engulf and increased_recently and rsi_val > RSI_OVERSOLD:
            sl = cur_close + atr_val * SL_ATR_MULT
            tp = cur_close - atr_val * SL_ATR_MULT * RR_RATIO
            sl_dist = sl - cur_close
            return EngulfingSignal(
                side="short",
                price=round(cur_close, 4),
                rsi=round(rsi_val, 1),
                stop_loss=round(sl, 4),
                take_profit=round(tp, 4),
                risk_reward=round(RR_RATIO, 2),
                timeframe=tf,
                body_strength=round(body_strength, 3),
                bars_since_reversal=LOOKBACK_BARS,
                details=(
                    f"Bearish engulfing | RSI {rsi_val:.0f} | "
                    f"body {body_strength:.0%} | up {LOOKBACK_BARS} bars "
                    f"({old_close:.2f}→{cur_close:.2f})"
                ),
            )

        return None


def format_engulfing_telegram(sig: EngulfingSignal) -> str:
    """Format an engulfing signal for Telegram."""
    arrow = "▲ LONG" if sig.side == "long" else "▼ SHORT"
    return (
        f"<b>ENGULFING REVERSAL — {arrow} SOL ({sig.timeframe.upper()})</b>\n"
        f"\n"
        f"<b>Entry:</b> ${sig.price:,.2f}\n"
        f"<b>Stop Loss:</b> ${sig.stop_loss:,.2f}\n"
        f"<b>Take Profit:</b> ${sig.take_profit:,.2f}\n"
        f"<b>R:R:</b> {sig.risk_reward:.1f}\n"
        f"\n"
        f"<i>{sig.details}</i>"
    )
