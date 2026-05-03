from __future__ import annotations
import pandas as pd
import numpy as np


def detect_liquidity_sweep(df: pd.DataFrame, lookback: int = 20) -> dict:
    """Detect liquidity sweeps — price breaks past a key high/low then reverses."""
    if len(df) < lookback + 2:
        return {"sweep_high": False, "sweep_low": False}

    window = df.tail(lookback + 2)
    historical = window.iloc[:-2]
    recent_candle = window.iloc[-1]

    recent_high = historical["high"].max()
    recent_low = historical["low"].min()

    sweep_high = recent_candle["high"] > recent_high and recent_candle["close"] < recent_high
    sweep_low = recent_candle["low"] < recent_low and recent_candle["close"] > recent_low

    return {
        "sweep_high": bool(sweep_high),
        "sweep_low": bool(sweep_low),
        "recent_high": float(recent_high),
        "recent_low": float(recent_low),
        "current_close": float(recent_candle["close"]),
    }


def detect_fair_value_gaps(df: pd.DataFrame, min_gap_pct: float = 0.5) -> list[dict]:
    """Detect Fair Value Gaps (FVGs)."""
    gaps = []
    if len(df) < 3:
        return gaps

    for i in range(1, len(df) - 1):
        prev_candle = df.iloc[i - 1]
        curr_candle = df.iloc[i]
        next_candle = df.iloc[i + 1]

        # Bullish FVG
        if prev_candle["high"] < next_candle["low"]:
            gap_size = next_candle["low"] - prev_candle["high"]
            gap_pct = (gap_size / curr_candle["close"]) * 100
            if gap_pct >= min_gap_pct:
                gaps.append({
                    "type": "bullish",
                    "top": float(next_candle["low"]),
                    "bottom": float(prev_candle["high"]),
                    "gap_pct": round(gap_pct, 2),
                    "timestamp": str(curr_candle.get("timestamp", i)),
                })

        # Bearish FVG
        if prev_candle["low"] > next_candle["high"]:
            gap_size = prev_candle["low"] - next_candle["high"]
            gap_pct = (gap_size / curr_candle["close"]) * 100
            if gap_pct >= min_gap_pct:
                gaps.append({
                    "type": "bearish",
                    "top": float(prev_candle["low"]),
                    "bottom": float(next_candle["high"]),
                    "gap_pct": round(gap_pct, 2),
                    "timestamp": str(curr_candle.get("timestamp", i)),
                })

    return gaps


def detect_market_structure(df: pd.DataFrame) -> dict:
    """Determine if market is in uptrend, downtrend, or ranging."""
    if len(df) < 10:
        return {"structure": "unknown"}

    recent = df.tail(10)
    highs = recent["high"].values
    lows = recent["low"].values

    higher_highs = highs[-1] > highs[-4] and highs[-4] > highs[-7] if len(highs) >= 7 else False
    higher_lows = lows[-1] > lows[-4] and lows[-4] > lows[-7] if len(lows) >= 7 else False
    lower_highs = highs[-1] < highs[-4] and highs[-4] < highs[-7] if len(highs) >= 7 else False
    lower_lows = lows[-1] < lows[-4] and lows[-4] < lows[-7] if len(lows) >= 7 else False

    if higher_highs and higher_lows:
        return {"structure": "uptrend"}
    elif lower_highs and lower_lows:
        return {"structure": "downtrend"}
    else:
        return {"structure": "ranging"}


def detect_order_blocks(df: pd.DataFrame, lookback: int = 50) -> list[dict]:
    """Detect order blocks — the last opposing candle before a strong impulsive move.

    Bullish OB: last bearish candle before a strong bullish move
    Bearish OB: last bullish candle before a strong bearish move
    """
    if len(df) < 10:
        return []

    use_len = min(lookback, len(df))
    recent = df.tail(use_len).copy()
    atr = recent["atr"].iloc[-1] if "atr" in recent.columns and not pd.isna(recent["atr"].iloc[-1]) else (recent["high"] - recent["low"]).mean()

    order_blocks = []
    strong_move_threshold = atr * 2  # Body must be > 2x ATR for "strong" move

    for i in range(1, len(recent) - 1):
        curr = recent.iloc[i]
        next_c = recent.iloc[i + 1]
        curr_body = abs(curr["close"] - curr["open"]) if "open" in curr.index else (max(curr["close"], curr["high"]) - min(curr["close"], curr["low"]))
        next_body = abs(next_c["close"] - next_c["open"]) if "open" in next_c.index else (max(next_c["close"], next_c["high"]) - min(next_c["close"], next_c["low"]))

        # Check if next candle is a strong impulsive move
        if next_body < strong_move_threshold:
            continue

        curr_bearish = curr["close"] < curr.get("open", curr["high"])
        curr_bullish = curr["close"] > curr.get("open", curr["low"])
        next_bullish = next_c["close"] > next_c.get("open", next_c["low"])
        next_bearish = next_c["close"] < next_c.get("open", next_c["high"])

        current_price = float(recent["close"].iloc[-1])

        # Bullish OB: bearish candle followed by strong bullish move
        if curr_bearish and next_bullish:
            ob = {
                "type": "bullish",
                "high": float(curr["high"]),
                "low": float(curr["low"]),
                "timestamp": str(curr.get("timestamp", i)),
                "mitigated": current_price < float(curr["low"]),
            }
            order_blocks.append(ob)

        # Bearish OB: bullish candle followed by strong bearish move
        if curr_bullish and next_bearish:
            ob = {
                "type": "bearish",
                "high": float(curr["high"]),
                "low": float(curr["low"]),
                "timestamp": str(curr.get("timestamp", i)),
                "mitigated": current_price > float(curr["high"]),
            }
            order_blocks.append(ob)

    # Return only unmitigated, most recent ones
    unmitigated = [ob for ob in order_blocks if not ob["mitigated"]]
    return unmitigated[-5:]  # Last 5 unmitigated order blocks
