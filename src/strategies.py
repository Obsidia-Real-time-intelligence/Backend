"""Backtested strategy evaluator — fires signals with entry / SL / TP."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass

import pandas as pd
import numpy as np

from .analysis.technical import (
    compute_indicators,
    detect_rsi_divergence,
    check_vwap_signal,
    check_ichimoku_signal,
    check_ema_crossover,
    check_bollinger_signal,
    detect_vcp,
)
from .analysis.smc import detect_order_blocks, detect_market_structure
from .analysis.mtf import determine_trend

logger = logging.getLogger(__name__)

# ── Signal dataclass ─────────────────────────────────────────────────────────

@dataclass
class StrategySignal:
    name: str
    side: str           # "LONG" or "SHORT"
    price: float
    stop_loss: float
    take_profit: float
    risk_reward: float
    reason: str = ""


# ── Individual strategy functions ────────────────────────────────────────────

def _atr_of(df: pd.DataFrame) -> float:
    """Return the latest ATR, falling back to average range."""
    if "atr" in df.columns and not pd.isna(df["atr"].iloc[-1]):
        return float(df["atr"].iloc[-1])
    return float((df["high"] - df["low"]).tail(14).mean())


def _rr(entry: float, sl: float, tp: float) -> float:
    """Calculate risk-reward ratio."""
    risk = abs(entry - sl)
    if risk == 0:
        return 0.0
    return round(abs(tp - entry) / risk, 2)


def strategy_ema_cross(df: pd.DataFrame, trend_4h: str) -> StrategySignal | None:
    """EMA 50/200 crossover on the working timeframe, confirmed by 4h trend."""
    cross = check_ema_crossover(df)
    if cross["signal"] == "neutral":
        return None

    price = float(df["close"].iloc[-1])
    atr = _atr_of(df)

    if cross["signal"] == "bullish_cross" and trend_4h in ("bullish", "neutral"):
        sl = price - 2.0 * atr
        tp = price + 3.0 * atr
        return StrategySignal(
            name="ema_cross", side="LONG", price=price,
            stop_loss=round(sl, 2), take_profit=round(tp, 2),
            risk_reward=_rr(price, sl, tp),
            reason=cross["reason"],
        )

    if cross["signal"] == "bearish_cross" and trend_4h in ("bearish", "neutral"):
        sl = price + 2.0 * atr
        tp = price - 3.0 * atr
        return StrategySignal(
            name="ema_cross", side="SHORT", price=price,
            stop_loss=round(sl, 2), take_profit=round(tp, 2),
            risk_reward=_rr(price, sl, tp),
            reason=cross["reason"],
        )

    return None


def strategy_rsi_divergence(df: pd.DataFrame) -> StrategySignal | None:
    """RSI divergence with Bollinger Band confirmation."""
    div = detect_rsi_divergence(df)
    bb = check_bollinger_signal(df)
    price = float(df["close"].iloc[-1])
    atr = _atr_of(df)

    if div["bullish"] and bb["signal"] == "buy":
        sl = price - 1.5 * atr
        tp = price + 3.0 * atr
        return StrategySignal(
            name="rsi_div_bb", side="LONG", price=price,
            stop_loss=round(sl, 2), take_profit=round(tp, 2),
            risk_reward=_rr(price, sl, tp),
            reason=f"Bullish RSI divergence + {bb.get('reason', 'BB lower touch')}",
        )

    if div["bearish"] and bb["signal"] == "sell":
        sl = price + 1.5 * atr
        tp = price - 3.0 * atr
        return StrategySignal(
            name="rsi_div_bb", side="SHORT", price=price,
            stop_loss=round(sl, 2), take_profit=round(tp, 2),
            risk_reward=_rr(price, sl, tp),
            reason=f"Bearish RSI divergence + {bb.get('reason', 'BB upper touch')}",
        )

    return None


def strategy_vwap_bounce(df: pd.DataFrame, trend_4h: str) -> StrategySignal | None:
    """VWAP cross with volume confirmation + higher-TF trend alignment."""
    vwap = check_vwap_signal(df)
    if vwap["signal"] == "neutral":
        return None
    if not vwap.get("volume_confirmed", False):
        return None

    price = float(df["close"].iloc[-1])
    atr = _atr_of(df)

    if vwap["signal"] == "bullish" and trend_4h in ("bullish", "neutral"):
        sl = price - 1.5 * atr
        tp = price + 2.5 * atr
        return StrategySignal(
            name="vwap_bounce", side="LONG", price=price,
            stop_loss=round(sl, 2), take_profit=round(tp, 2),
            risk_reward=_rr(price, sl, tp),
            reason="VWAP bullish cross + volume spike",
        )

    if vwap["signal"] == "bearish" and trend_4h in ("bearish", "neutral"):
        sl = price + 1.5 * atr
        tp = price - 2.5 * atr
        return StrategySignal(
            name="vwap_bounce", side="SHORT", price=price,
            stop_loss=round(sl, 2), take_profit=round(tp, 2),
            risk_reward=_rr(price, sl, tp),
            reason="VWAP bearish cross + volume spike",
        )

    return None


def strategy_ichimoku_tk(df: pd.DataFrame, trend_4h: str) -> StrategySignal | None:
    """Ichimoku TK cross above/below cloud, aligned with 4h trend."""
    ich = check_ichimoku_signal(df)
    if ich["tk_cross"] == "none":
        return None

    price = float(df["close"].iloc[-1])
    atr = _atr_of(df)

    if ich["signal"] == "strong_bullish" and trend_4h in ("bullish", "neutral"):
        sl = price - 2.0 * atr
        tp = price + 4.0 * atr
        return StrategySignal(
            name="ichimoku_tk", side="LONG", price=price,
            stop_loss=round(sl, 2), take_profit=round(tp, 2),
            risk_reward=_rr(price, sl, tp),
            reason="Bullish TK cross above cloud",
        )

    if ich["signal"] == "strong_bearish" and trend_4h in ("bearish", "neutral"):
        sl = price + 2.0 * atr
        tp = price - 4.0 * atr
        return StrategySignal(
            name="ichimoku_tk", side="SHORT", price=price,
            stop_loss=round(sl, 2), take_profit=round(tp, 2),
            risk_reward=_rr(price, sl, tp),
            reason="Bearish TK cross below cloud",
        )

    return None


def strategy_vcp_breakout(df: pd.DataFrame, trend_4h: str) -> StrategySignal | None:
    """Volatility Contraction Pattern — long-only breakout strategy."""
    vcp = detect_vcp(df)
    if not vcp["detected"]:
        return None
    if trend_4h == "bearish":
        return None

    price = float(df["close"].iloc[-1])
    breakout_level = vcp.get("breakout_level")
    pivot_low = vcp.get("pivot_low")

    if breakout_level is None or pivot_low is None:
        return None

    # Only trigger when price is near or just above breakout level
    if price < breakout_level * 0.995:
        return None

    sl = pivot_low
    risk = price - sl
    if risk <= 0:
        return None
    tp = price + risk * 2.5

    return StrategySignal(
        name="vcp_breakout", side="LONG", price=price,
        stop_loss=round(sl, 2), take_profit=round(tp, 2),
        risk_reward=_rr(price, sl, tp),
        reason=f"VCP breakout ({vcp['contractions']} contractions, vol declining)",
    )


def strategy_order_block(df: pd.DataFrame, trend_4h: str) -> StrategySignal | None:
    """SMC order-block proximity entry with structure confirmation."""
    structure = detect_market_structure(df)
    obs = detect_order_blocks(df)
    if not obs:
        return None

    price = float(df["close"].iloc[-1])
    atr = _atr_of(df)

    for ob in reversed(obs):  # most recent first
        dist = abs(price - (ob["high"] + ob["low"]) / 2)
        if dist > atr * 1.5:
            continue  # too far from OB

        if ob["type"] == "bullish" and structure["structure"] in ("uptrend", "ranging") and trend_4h != "bearish":
            sl = ob["low"] - 0.5 * atr
            tp = price + 3.0 * atr
            return StrategySignal(
                name="order_block", side="LONG", price=price,
                stop_loss=round(sl, 2), take_profit=round(tp, 2),
                risk_reward=_rr(price, sl, tp),
                reason=f"Price at bullish OB zone ({ob['low']:.2f}–{ob['high']:.2f})",
            )

        if ob["type"] == "bearish" and structure["structure"] in ("downtrend", "ranging") and trend_4h != "bullish":
            sl = ob["high"] + 0.5 * atr
            tp = price - 3.0 * atr
            return StrategySignal(
                name="order_block", side="SHORT", price=price,
                stop_loss=round(sl, 2), take_profit=round(tp, 2),
                risk_reward=_rr(price, sl, tp),
                reason=f"Price at bearish OB zone ({ob['low']:.2f}–{ob['high']:.2f})",
            )

    return None


# ── Evaluator ────────────────────────────────────────────────────────────────

_STRATEGIES = [
    strategy_ema_cross,
    strategy_rsi_divergence,
    strategy_vwap_bounce,
    strategy_ichimoku_tk,
    strategy_vcp_breakout,
    strategy_order_block,
]

# Strategies that don't need the trend_4h argument
_NO_TREND_ARG = {strategy_rsi_divergence}


class StrategyEvaluator:
    """Run all registered strategies against MTF frames and de-duplicate alerts."""

    def __init__(self, cooldown_seconds: int = 3600):
        self._alerted: dict[str, float] = {}   # name → timestamp
        self._cooldown = cooldown_seconds

    # ── public API ────────────────────────────────────────────────────────

    def evaluate(self, mtf_frames: dict[str, pd.DataFrame], config: dict) -> list[StrategySignal]:
        """Evaluate all strategies and return de-duplicated signals."""
        # Determine higher-TF trend for confirmation
        df_4h = mtf_frames.get("4h")
        if df_4h is not None and len(df_4h) >= 10:
            df_4h = compute_indicators(df_4h, config)
            trend_4h = determine_trend(df_4h)
        else:
            trend_4h = "neutral"

        # Primary working timeframe — prefer 1h, fall back to 15m
        df = mtf_frames.get("1h")
        if df is None or len(df) < 20:
            df = mtf_frames.get("15m")
        if df is None or len(df) < 20:
            return []

        df = compute_indicators(df, config)

        signals: list[StrategySignal] = []
        now = time.time()

        for fn in _STRATEGIES:
            # Skip strategies still in cooldown
            last = self._alerted.get(fn.__name__.replace("strategy_", ""), 0)
            if now - last < self._cooldown:
                continue

            try:
                if fn in _NO_TREND_ARG:
                    sig = fn(df)
                else:
                    sig = fn(df, trend_4h)
            except Exception as exc:
                logger.warning("Strategy %s failed: %s", fn.__name__, exc)
                continue

            if sig is not None and sig.risk_reward >= 1.5:
                signals.append(sig)

        return signals

    def mark_alerted(self, name: str) -> None:
        """Record that a strategy alert has been sent (starts cooldown)."""
        self._alerted[name] = time.time()


# ── Telegram formatter ───────────────────────────────────────────────────────

_STRATEGY_LABELS = {
    "ema_cross": "EMA Crossover",
    "rsi_div_bb": "RSI Divergence + BB",
    "vwap_bounce": "VWAP Bounce",
    "ichimoku_tk": "Ichimoku TK Cross",
    "vcp_breakout": "VCP Breakout",
    "order_block": "Order Block",
}


def format_strategy_telegram(sig: StrategySignal) -> str:
    """Format a strategy signal for Telegram (HTML)."""
    label = _STRATEGY_LABELS.get(sig.name, sig.name)
    icon = "🟢" if sig.side == "LONG" else "🔴"

    lines = [
        f"📊 <b>STRATEGY: {label}</b>",
        f"{icon} {sig.side} @ ${sig.price:.2f}",
        f"🛑 Stop Loss: ${sig.stop_loss:.2f}",
        f"🎯 Take Profit: ${sig.take_profit:.2f}",
        f"⚖️ R:R — {sig.risk_reward:.1f}",
    ]
    if sig.reason:
        lines.append(f"💡 {sig.reason}")

    return "\n".join(lines)
