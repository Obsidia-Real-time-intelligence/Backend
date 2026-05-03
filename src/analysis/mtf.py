from __future__ import annotations
import pandas as pd
from .technical import compute_indicators


def determine_trend(df: pd.DataFrame) -> str:
    """Determine trend from a DataFrame that already has indicators computed."""
    if len(df) < 10:
        return "unknown"

    last = df.iloc[-1]

    # EMA alignment
    ema_bullish = not pd.isna(last.get("ema_fast")) and not pd.isna(last.get("ema_slow")) and last["ema_fast"] > last["ema_slow"]
    ema_bearish = not pd.isna(last.get("ema_fast")) and not pd.isna(last.get("ema_slow")) and last["ema_fast"] < last["ema_slow"]

    # Ichimoku cloud
    cloud_bullish = False
    cloud_bearish = False
    if not pd.isna(last.get("ichimoku_a")) and not pd.isna(last.get("ichimoku_b")):
        cloud_top = max(last["ichimoku_a"], last["ichimoku_b"])
        cloud_bottom = min(last["ichimoku_a"], last["ichimoku_b"])
        cloud_bullish = last["close"] > cloud_top
        cloud_bearish = last["close"] < cloud_bottom

    # Market structure (simple HH/HL vs LH/LL)
    highs = df.tail(10)["high"].values
    lows = df.tail(10)["low"].values
    struct_bullish = len(highs) >= 7 and highs[-1] > highs[-4] and lows[-1] > lows[-4]
    struct_bearish = len(highs) >= 7 and highs[-1] < highs[-4] and lows[-1] < lows[-4]

    bullish_count = sum([ema_bullish, cloud_bullish, struct_bullish])
    bearish_count = sum([ema_bearish, cloud_bearish, struct_bearish])

    if bullish_count >= 2:
        return "bullish"
    elif bearish_count >= 2:
        return "bearish"
    else:
        return "neutral"


def analyze_multi_timeframe(frames: dict[str, pd.DataFrame], config: dict) -> dict:
    """Analyze trend alignment across multiple timeframes.

    Args:
        frames: dict of {"1h": df, "4h": df, "1d": df}
        config: bot config
    """
    trends = {}
    for tf, df in frames.items():
        if df is None or len(df) < 10:
            trends[tf] = "unknown"
            continue
        df = compute_indicators(df, config)
        trends[tf] = determine_trend(df)

    # Compute alignment
    known_trends = [t for t in trends.values() if t not in ("unknown", "neutral")]

    if len(known_trends) >= 2 and all(t == known_trends[0] for t in known_trends):
        alignment = "strong"
        score = 3
        recommended_bias = known_trends[0]
    elif len(known_trends) >= 2 and known_trends.count(known_trends[0]) >= 2:
        alignment = "partial"
        score = 1
        # Majority wins
        from collections import Counter
        counts = Counter(known_trends)
        recommended_bias = counts.most_common(1)[0][0]
    else:
        alignment = "conflicting"
        score = 0
        recommended_bias = "neutral"

    return {
        "trend_15m": trends.get("15m", "unknown"),
        "trend_1h": trends.get("1h", "unknown"),
        "trend_4h": trends.get("4h", "unknown"),
        "trend_1d": trends.get("1d", "unknown"),
        "alignment": alignment,
        "score": score,
        "recommended_bias": recommended_bias,
    }
