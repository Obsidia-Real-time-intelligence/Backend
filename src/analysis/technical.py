from __future__ import annotations
import pandas as pd
import numpy as np
from ta.momentum import RSIIndicator
from ta.volatility import BollingerBands, AverageTrueRange
from ta.trend import EMAIndicator, MACD, IchimokuIndicator
from ta.volume import OnBalanceVolumeIndicator


def compute_indicators(df: pd.DataFrame, config: dict) -> pd.DataFrame:
    """Add all technical indicators to OHLCV dataframe."""
    tc = config.get("technical", {})

    # RSI
    rsi_period = tc.get("rsi_period", 14)
    df["rsi"] = RSIIndicator(df["close"], window=rsi_period).rsi()

    # EMAs
    df["ema_fast"] = EMAIndicator(df["close"], window=tc.get("ema_fast", 50)).ema_indicator()
    df["ema_slow"] = EMAIndicator(df["close"], window=tc.get("ema_slow", 200)).ema_indicator()

    # Bollinger Bands
    bb = BollingerBands(df["close"], window=tc.get("bollinger_period", 20), window_dev=tc.get("bollinger_std", 2))
    df["bb_upper"] = bb.bollinger_hband()
    df["bb_lower"] = bb.bollinger_lband()
    df["bb_mid"] = bb.bollinger_mavg()

    # MACD
    macd = MACD(
        df["close"],
        window_fast=tc.get("macd_fast", 12),
        window_slow=tc.get("macd_slow", 26),
        window_sign=tc.get("macd_signal", 9),
    )
    df["macd"] = macd.macd()
    df["macd_signal"] = macd.macd_signal()
    df["macd_histogram"] = macd.macd_diff()

    # ATR
    atr = AverageTrueRange(df["high"], df["low"], df["close"], window=tc.get("atr_period", 14))
    df["atr"] = atr.average_true_range()

    # VWAP with daily reset (resets cumulative sums at each new day boundary)
    typical_price = (df["high"] + df["low"] + df["close"]) / 3
    tp_vol = typical_price * df["volume"]
    if "timestamp" in df.columns:
        session_date = pd.to_datetime(df["timestamp"]).dt.date
        df["vwap"] = tp_vol.groupby(session_date).cumsum() / df["volume"].groupby(session_date).cumsum()
    else:
        # Fallback: no timestamp column, use cumulative (less accurate)
        df["vwap"] = tp_vol.cumsum() / df["volume"].cumsum()

    # OBV
    df["obv"] = OnBalanceVolumeIndicator(df["close"], df["volume"]).on_balance_volume()

    # Volume analysis
    vol_window = tc.get("volume_sma_period", 20)
    df["volume_sma"] = df["volume"].rolling(window=vol_window).mean()
    df["volume_spike"] = df["volume"] > (df["volume_sma"] * tc.get("volume_spike_multiplier", 2.0))

    # Ichimoku
    ichimoku = IchimokuIndicator(
        df["high"], df["low"],
        window1=tc.get("ichimoku_tenkan", 9),
        window2=tc.get("ichimoku_kijun", 26),
        window3=tc.get("ichimoku_senkou", 52),
    )
    df["ichimoku_conversion"] = ichimoku.ichimoku_conversion_line()
    df["ichimoku_base"] = ichimoku.ichimoku_base_line()
    df["ichimoku_a"] = ichimoku.ichimoku_a()
    df["ichimoku_b"] = ichimoku.ichimoku_b()

    return df


def detect_rsi_divergence(df: pd.DataFrame, lookback: int = 10) -> dict:
    """Detect bearish and bullish RSI divergence."""
    if len(df) < lookback + 2:
        return {"bearish": False, "bullish": False}

    recent = df.tail(lookback).copy()
    prices = recent["close"].values
    rsi_vals = recent["rsi"].values

    mask = ~np.isnan(rsi_vals)
    if mask.sum() < 4:
        return {"bearish": False, "bullish": False}

    prices = prices[mask]
    rsi_vals = rsi_vals[mask]

    bearish = False
    bullish = False

    highs_idx = _find_peaks(prices)
    if len(highs_idx) >= 2:
        i, j = highs_idx[-2], highs_idx[-1]
        if prices[j] > prices[i] and rsi_vals[j] < rsi_vals[i]:
            bearish = True

    lows_idx = _find_peaks(-prices)
    if len(lows_idx) >= 2:
        i, j = lows_idx[-2], lows_idx[-1]
        if prices[j] < prices[i] and rsi_vals[j] > rsi_vals[i]:
            bullish = True

    return {
        "bearish": bearish,
        "bullish": bullish,
        "current_rsi": float(rsi_vals[-1]),
    }


def detect_macd_divergence(df: pd.DataFrame, lookback: int = 15) -> dict:
    """Detect MACD histogram divergence."""
    if len(df) < lookback + 2 or "macd_histogram" not in df.columns:
        return {"bearish": False, "bullish": False}

    recent = df.tail(lookback).copy()
    prices = recent["close"].values
    hist = recent["macd_histogram"].values

    mask = ~np.isnan(hist)
    if mask.sum() < 4:
        return {"bearish": False, "bullish": False}

    prices = prices[mask]
    hist = hist[mask]

    bearish = False
    bullish = False

    highs_idx = _find_peaks(prices)
    if len(highs_idx) >= 2:
        i, j = highs_idx[-2], highs_idx[-1]
        if prices[j] > prices[i] and hist[j] < hist[i]:
            bearish = True

    lows_idx = _find_peaks(-prices)
    if len(lows_idx) >= 2:
        i, j = lows_idx[-2], lows_idx[-1]
        if prices[j] < prices[i] and hist[j] > hist[i]:
            bullish = True

    return {"bearish": bearish, "bullish": bullish}


def check_vwap_signal(df: pd.DataFrame) -> dict:
    """Check price position relative to VWAP with volume confirmation."""
    if len(df) < 3 or "vwap" not in df.columns:
        return {"signal": "neutral"}

    curr = df.iloc[-1]
    prev = df.iloc[-2]

    if pd.isna(curr["vwap"]):
        return {"signal": "neutral"}

    if prev["close"] <= prev["vwap"] and curr["close"] > curr["vwap"]:
        vol_confirm = curr.get("volume_spike", False)
        return {"signal": "bullish", "reason": "Price crossed above VWAP", "volume_confirmed": bool(vol_confirm)}

    if prev["close"] >= prev["vwap"] and curr["close"] < curr["vwap"]:
        vol_confirm = curr.get("volume_spike", False)
        return {"signal": "bearish", "reason": "Price crossed below VWAP", "volume_confirmed": bool(vol_confirm)}

    return {"signal": "neutral"}


def detect_volume_anomaly(df: pd.DataFrame) -> dict:
    """Detect volume anomalies: spikes, OBV trend, volume-price divergence."""
    if len(df) < 20:
        return {"spike": False, "obv_trend": "neutral", "volume_price_divergence": False, "divergence_type": "none"}

    last = df.iloc[-1]
    spike = bool(last.get("volume_spike", False))

    # OBV trend
    obv_now = df["obv"].iloc[-1]
    obv_prev = df["obv"].iloc[-10]
    if pd.isna(obv_now) or pd.isna(obv_prev):
        obv_trend = "neutral"
    elif obv_now > obv_prev * 1.02:
        obv_trend = "rising"
    elif obv_now < obv_prev * 0.98:
        obv_trend = "falling"
    else:
        obv_trend = "neutral"

    # Volume-price divergence
    price_rising = df["close"].iloc[-1] > df["close"].iloc[-5]
    price_falling = df["close"].iloc[-1] < df["close"].iloc[-5]
    vol_recent = df["volume"].iloc[-5:].mean()
    vol_prior = df["volume"].iloc[-10:-5].mean()
    vol_declining = vol_recent < vol_prior * 0.8
    vol_rising = vol_recent > vol_prior * 1.2

    divergence = False
    divergence_type = "none"
    if price_rising and vol_declining:
        # Price up on weak volume — rally lacks conviction
        divergence = True
        divergence_type = "bearish"
    elif price_falling and vol_rising:
        # Price down on strong volume — heavy selling pressure
        divergence = True
        divergence_type = "bearish"
    elif price_falling and vol_declining:
        # Price down on weak volume — selling exhaustion, potential reversal
        divergence = True
        divergence_type = "bullish"
    elif price_rising and vol_rising:
        # Price up on strong volume — healthy trend confirmation (not divergence)
        pass

    return {
        "spike": spike,
        "obv_trend": obv_trend,
        "volume_price_divergence": divergence,
        "divergence_type": divergence_type,
    }


def check_ichimoku_signal(df: pd.DataFrame) -> dict:
    """Analyze Ichimoku Cloud signals."""
    if len(df) < 52:
        return {"signal": "neutral", "cloud_position": "unknown", "tk_cross": "none"}

    last = df.iloc[-1]
    required = ["ichimoku_a", "ichimoku_b", "ichimoku_conversion", "ichimoku_base"]
    if any(pd.isna(last.get(col)) for col in required):
        return {"signal": "neutral", "cloud_position": "unknown", "tk_cross": "none"}

    cloud_top = max(last["ichimoku_a"], last["ichimoku_b"])
    cloud_bottom = min(last["ichimoku_a"], last["ichimoku_b"])
    price = last["close"]

    if price > cloud_top:
        cloud_position = "above"
    elif price < cloud_bottom:
        cloud_position = "below"
    else:
        cloud_position = "inside"

    # TK Cross
    prev = df.iloc[-2]
    tk_cross = "none"
    if not pd.isna(prev.get("ichimoku_conversion")) and not pd.isna(prev.get("ichimoku_base")):
        if prev["ichimoku_conversion"] <= prev["ichimoku_base"] and last["ichimoku_conversion"] > last["ichimoku_base"]:
            tk_cross = "bullish"
        elif prev["ichimoku_conversion"] >= prev["ichimoku_base"] and last["ichimoku_conversion"] < last["ichimoku_base"]:
            tk_cross = "bearish"

    signal = "neutral"
    if cloud_position == "above" and tk_cross == "bullish":
        signal = "strong_bullish"
    elif cloud_position == "above":
        signal = "bullish"
    elif cloud_position == "below" and tk_cross == "bearish":
        signal = "strong_bearish"
    elif cloud_position == "below":
        signal = "bearish"

    return {"signal": signal, "cloud_position": cloud_position, "tk_cross": tk_cross}


def detect_support_resistance(df: pd.DataFrame, window: int = 50, config: dict | None = None) -> list[dict]:
    """Detect support and resistance levels using pivot point clustering."""
    if len(df) < window:
        return []

    tc = (config or {}).get("technical", {})
    atr_factor = tc.get("sr_cluster_atr_factor", 0.5)
    recent = df.tail(window)
    current_atr = df["atr"].iloc[-1] if "atr" in df.columns and not pd.isna(df["atr"].iloc[-1]) else (recent["high"] - recent["low"]).mean()
    tolerance = current_atr * atr_factor

    pivots = []
    highs = recent["high"].values
    lows = recent["low"].values

    for i in range(2, len(recent) - 2):
        if highs[i] > highs[i-1] and highs[i] > highs[i-2] and highs[i] > highs[i+1] and highs[i] > highs[i+2]:
            pivots.append({"level": float(highs[i]), "type": "resistance"})
        if lows[i] < lows[i-1] and lows[i] < lows[i-2] and lows[i] < lows[i+1] and lows[i] < lows[i+2]:
            pivots.append({"level": float(lows[i]), "type": "support"})

    if not pivots:
        return []

    pivots.sort(key=lambda x: x["level"])
    clusters = []
    current_cluster = [pivots[0]]

    for p in pivots[1:]:
        if abs(p["level"] - current_cluster[-1]["level"]) <= tolerance:
            current_cluster.append(p)
        else:
            clusters.append(current_cluster)
            current_cluster = [p]
    clusters.append(current_cluster)

    levels = []
    for cluster in clusters:
        avg_level = sum(p["level"] for p in cluster) / len(cluster)
        support_count = sum(1 for p in cluster if p["type"] == "support")
        resistance_count = len(cluster) - support_count
        level_type = "support" if support_count >= resistance_count else "resistance"
        levels.append({
            "level": round(avg_level, 2),
            "strength": len(cluster),
            "type": level_type,
        })

    levels.sort(key=lambda x: x["strength"], reverse=True)
    return levels[:6]


def compute_fibonacci_levels(df: pd.DataFrame, lookback: int = 100) -> dict:
    """Compute Fibonacci retracement levels from recent swing high/low."""
    if len(df) < min(lookback, 10):
        return {"levels": {}, "nearest_level": None}

    lookback = min(lookback, len(df))
    recent = df.tail(lookback)
    highest = float(recent["high"].max())
    lowest = float(recent["low"].min())
    current_price = float(df["close"].iloc[-1])

    diff = highest - lowest
    if diff == 0:
        return {"levels": {}, "nearest_level": None}

    high_idx = recent["high"].idxmax()
    low_idx = recent["low"].idxmin()
    retracing_down = high_idx > low_idx

    fib_ratios = [0.236, 0.382, 0.5, 0.618, 0.786]
    levels = {}

    if retracing_down:
        for r in fib_ratios:
            levels[str(r)] = round(highest - diff * r, 2)
    else:
        for r in fib_ratios:
            levels[str(r)] = round(lowest + diff * r, 2)

    nearest = min(levels.items(), key=lambda x: abs(x[1] - current_price))

    return {
        "levels": levels,
        "highest": highest,
        "lowest": lowest,
        "nearest_level": {"ratio": nearest[0], "price": nearest[1], "distance_pct": round(abs(nearest[1] - current_price) / current_price * 100, 2)},
        "retracing_down": retracing_down,
    }


def check_sr_proximity(df: pd.DataFrame, sr_levels: list[dict], atr_factor: float = 0.3) -> dict:
    """Check if price is near a key support/resistance level."""
    if not sr_levels or len(df) < 2:
        return {"near_level": False}

    price = float(df["close"].iloc[-1])
    atr = float(df["atr"].iloc[-1]) if "atr" in df.columns and not pd.isna(df["atr"].iloc[-1]) else 0

    for level in sr_levels:
        distance = abs(price - level["level"])
        if distance <= atr * atr_factor:
            approaching_from = "below" if price < level["level"] else "above"
            return {
                "near_level": True,
                "level": level["level"],
                "level_type": level["type"],
                "strength": level["strength"],
                "approaching_from": approaching_from,
            }

    return {"near_level": False}


def _find_peaks(data: np.ndarray, min_distance: int = 2) -> list[int]:
    """Simple peak detection."""
    peaks = []
    for i in range(1, len(data) - 1):
        if data[i] > data[i - 1] and data[i] > data[i + 1]:
            if not peaks or (i - peaks[-1]) >= min_distance:
                peaks.append(i)
    return peaks


def check_bollinger_signal(df: pd.DataFrame) -> dict:
    """Check if price is near Bollinger Bands (within 0.5% proximity)."""
    if len(df) < 2:
        return {"signal": "neutral"}

    last = df.iloc[-1]
    if pd.isna(last["bb_upper"]) or pd.isna(last.get("rsi")):
        return {"signal": "neutral"}

    price = last["close"]
    bb_upper = last["bb_upper"]
    bb_lower = last["bb_lower"]

    # Trigger when price is within 0.5% of the band, not just touching it
    upper_proximity = (bb_upper - price) / price * 100 if price > 0 else 999
    lower_proximity = (price - bb_lower) / price * 100 if price > 0 else 999

    if upper_proximity <= 0.5 and last["rsi"] > 68:
        return {"signal": "sell", "reason": f"Price within {upper_proximity:.1f}% of upper BB + RSI {last['rsi']:.0f}"}
    elif lower_proximity <= 0.5 and last["rsi"] < 32:
        return {"signal": "buy", "reason": f"Price within {lower_proximity:.1f}% of lower BB + RSI {last['rsi']:.0f}"}

    return {"signal": "neutral"}


def check_ema_crossover(df: pd.DataFrame) -> dict:
    """Check for EMA crossovers (golden cross / death cross)."""
    if len(df) < 3:
        return {"signal": "neutral"}

    curr = df.iloc[-1]
    prev = df.iloc[-2]

    if pd.isna(curr["ema_fast"]) or pd.isna(curr["ema_slow"]):
        return {"signal": "neutral"}

    if prev["ema_fast"] <= prev["ema_slow"] and curr["ema_fast"] > curr["ema_slow"]:
        return {"signal": "bullish_cross", "reason": "Golden cross: EMA50 crossed above EMA200"}

    if prev["ema_fast"] >= prev["ema_slow"] and curr["ema_fast"] < curr["ema_slow"]:
        return {"signal": "bearish_cross", "reason": "Death cross: EMA50 crossed below EMA200"}

    return {"signal": "neutral"}


def detect_vcp(df: pd.DataFrame, min_contractions: int = 3, lookback: int = 50) -> dict:
    """Detect Volatility Contraction Pattern (VCP).

    VCP occurs when price forms a series of tightening consolidations with
    decreasing volume — each swing high-to-low range contracts by ~40-60%.

    Returns:
        dict with detected (bool), contractions (int), contraction_ratios,
        pivot_low (last contraction low), and breakout_level (last swing high).
    """
    if len(df) < lookback:
        return {"detected": False, "contractions": 0}

    data = df.tail(lookback)
    highs = data["high"].values
    lows = data["low"].values
    volumes = data["volume"].values

    # Find swing highs and lows (simple 3-bar pivot)
    swing_highs = []
    swing_lows = []
    for i in range(2, len(highs) - 2):
        if highs[i] >= highs[i - 1] and highs[i] >= highs[i - 2] and highs[i] >= highs[i + 1] and highs[i] >= highs[i + 2]:
            swing_highs.append((i, highs[i]))
        if lows[i] <= lows[i - 1] and lows[i] <= lows[i - 2] and lows[i] <= lows[i + 1] and lows[i] <= lows[i + 2]:
            swing_lows.append((i, lows[i]))

    if len(swing_highs) < 2 or len(swing_lows) < 2:
        return {"detected": False, "contractions": 0}

    # Calculate contraction ranges
    ranges = []
    for j in range(min(len(swing_highs), len(swing_lows))):
        h_idx, h_val = swing_highs[j]
        # Find nearest swing low after or near this high
        nearest_low = None
        for l_idx, l_val in swing_lows:
            if abs(l_idx - h_idx) <= 10:
                nearest_low = l_val
                break
        if nearest_low is not None:
            ranges.append(h_val - nearest_low)

    if len(ranges) < min_contractions:
        return {"detected": False, "contractions": 0}

    # Check if ranges are contracting
    contraction_ratios = []
    contracting_count = 0
    for i in range(1, len(ranges)):
        if ranges[i - 1] > 0:
            ratio = ranges[i] / ranges[i - 1]
            contraction_ratios.append(round(ratio, 2))
            if 0.2 < ratio < 0.85:  # Each range 20-85% of previous
                contracting_count += 1

    # Check volume declining in latter half
    half = len(volumes) // 2
    vol_first_half = float(np.mean(volumes[:half])) if half > 0 else 1
    vol_second_half = float(np.mean(volumes[half:])) if half > 0 else 1
    volume_declining = vol_second_half < vol_first_half * 0.9

    detected = contracting_count >= (min_contractions - 1) and volume_declining

    last_high = swing_highs[-1][1] if swing_highs else None
    last_low = swing_lows[-1][1] if swing_lows else None

    return {
        "detected": detected,
        "contractions": contracting_count,
        "contraction_ratios": contraction_ratios,
        "volume_declining": volume_declining,
        "breakout_level": float(last_high) if last_high else None,
        "pivot_low": float(last_low) if last_low else None,
    }
