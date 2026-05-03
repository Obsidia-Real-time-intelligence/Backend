from __future__ import annotations
from dataclasses import dataclass, field


@dataclass
class Signal:
    name: str
    active: bool
    score: int
    details: str = ""


@dataclass
class ConfluenceResult:
    total_score: int
    tier: str  # green, yellow, orange, red
    signals: list[Signal] = field(default_factory=list)
    direction: str = "neutral"  # bearish or bullish
    confidence_pct: float = 0.0  # 0-100% confidence
    max_possible_score: int = 0

    @property
    def active_signals(self) -> list[Signal]:
        return [s for s in self.signals if s.active]

    def summary(self) -> str:
        lines = [f"Confluence Score: {self.total_score} ({self.tier.upper()}) — {self.direction.upper()} ({self.confidence_pct:.0f}% confidence)"]
        for s in self.active_signals:
            lines.append(f"  +{s.score} {s.name}: {s.details}")
        return "\n".join(lines)


def compute_confluence(
    technical: dict,
    divergence: dict,
    funding: dict,
    oi: dict,
    liquidations: dict,
    sentiment: dict,
    macro: dict,
    smc: dict,
    config: dict,
    # New signal inputs
    macd_divergence: dict | None = None,
    vwap: dict | None = None,
    volume: dict | None = None,
    ichimoku: dict | None = None,
    sr_proximity: dict | None = None,
    order_blocks: list | None = None,
    long_short: dict | None = None,
    mtf: dict | None = None,
    price_change: dict | None = None,
) -> ConfluenceResult:
    """Compute the confluence score from all signal layers."""
    scores_cfg = config.get("confluence", {}).get("scores", {})
    thresholds = config.get("confluence", {}).get("thresholds", {})

    signals = []
    bearish_score = 0
    bullish_score = 0

    # 1. RSI Divergence — computed on 15m primary frame (faster, more signals)
    pts = scores_cfg.get("rsi_divergence", 2)
    if divergence.get("bearish"):
        signals.append(Signal("RSI Bearish Divergence (15m)", True, pts, f"RSI: {divergence.get('current_rsi', 0):.1f}"))
        bearish_score += pts
    elif divergence.get("bullish"):
        signals.append(Signal("RSI Bullish Divergence (15m)", True, pts, f"RSI: {divergence.get('current_rsi', 0):.1f}"))
        bullish_score += pts
    else:
        signals.append(Signal("RSI Divergence", False, 0))

    # 2. MACD Divergence
    macd_divergence = macd_divergence or {}
    pts = scores_cfg.get("macd_divergence", 2)
    if macd_divergence.get("bearish"):
        signals.append(Signal("MACD Bearish Divergence", True, pts, "Histogram divergence"))
        bearish_score += pts
    elif macd_divergence.get("bullish"):
        signals.append(Signal("MACD Bullish Divergence", True, pts, "Histogram divergence"))
        bullish_score += pts
    else:
        signals.append(Signal("MACD Divergence", False, 0))

    # 3. Funding Rate
    funding_signal = funding.get("signal", "neutral")
    if funding_signal == "critical":
        pts = scores_cfg.get("funding_critical", 3)
        direction = funding.get("direction", "")
        signals.append(Signal("Funding Rate Critical", True, pts, funding.get("interpretation", "")))
        if direction == "longs_pay":
            bearish_score += pts
        else:
            bullish_score += pts
    elif funding_signal == "warning":
        pts = scores_cfg.get("funding_warning", 2)
        direction = funding.get("direction", "")
        signals.append(Signal("Funding Rate Warning", True, pts, funding.get("interpretation", "")))
        if direction == "longs_pay":
            bearish_score += pts
        else:
            bullish_score += pts
    else:
        signals.append(Signal("Funding Rate", False, 0))

    # 4. OI Rising
    if oi.get("signal") == "rising_fast":
        pts = scores_cfg.get("oi_rising", 1)
        signals.append(Signal("OI Rising Fast", True, pts, f"Change: {oi.get('change_pct', 0):.1f}%"))
        bearish_score += pts
    else:
        signals.append(Signal("Open Interest", False, 0))

    # 5. Extreme Greed / Fear
    fg_value = sentiment.get("value", 50)
    greed_threshold = config.get("sentiment", {}).get("fear_greed_extreme_greed", 75)
    fear_threshold = config.get("sentiment", {}).get("fear_greed_extreme_fear", 25)

    if fg_value >= greed_threshold:
        pts = scores_cfg.get("extreme_greed", 1)
        signals.append(Signal("Extreme Greed", True, pts, f"Fear & Greed: {fg_value}"))
        bearish_score += pts
    elif fg_value <= fear_threshold:
        pts = scores_cfg.get("extreme_greed", 1)
        signals.append(Signal("Extreme Fear", True, pts, f"Fear & Greed: {fg_value}"))
        bullish_score += pts
    else:
        signals.append(Signal("Sentiment", False, 0))

    # 6. SMC Liquidity Sweep
    pts = scores_cfg.get("smc_liquidity_sweep", 3)
    if smc.get("sweep_high"):
        signals.append(Signal("Liquidity Sweep (High)", True, pts, f"Swept above {smc.get('recent_high', 0):.2f}"))
        bearish_score += pts
    elif smc.get("sweep_low"):
        signals.append(Signal("Liquidity Sweep (Low)", True, pts, f"Swept below {smc.get('recent_low', 0):.2f}"))
        bullish_score += pts
    else:
        signals.append(Signal("SMC Liquidity Sweep", False, 0))

    # 7. DXY Rising/Falling
    dxy = macro.get("dxy", {})
    dxy_threshold = config.get("macro", {}).get("dxy_change_threshold", 1.0)
    if dxy.get("change_pct", 0) > dxy_threshold:
        pts = scores_cfg.get("dxy_rising", 1)
        signals.append(Signal("DXY Rising", True, pts, f"DXY change: {dxy.get('change_pct', 0):.2f}%"))
        bearish_score += pts
    elif dxy.get("change_pct", 0) < -dxy_threshold:
        pts = scores_cfg.get("dxy_rising", 1)
        signals.append(Signal("DXY Falling", True, pts, f"DXY change: {dxy.get('change_pct', 0):.2f}%"))
        bullish_score += pts
    else:
        signals.append(Signal("DXY / Macro", False, 0))

    # 8. Liquidation cascade
    if liquidations.get("is_cascade"):
        pts = 2
        signals.append(Signal("Liquidation Cascade", True, pts, f"Total: ${liquidations.get('total_usd', 0):,.0f}"))
        if liquidations.get("bias") == "long_pain":
            bearish_score += pts
        else:
            bullish_score += pts
    else:
        signals.append(Signal("Liquidations", False, 0))

    # 9. VWAP rejection
    vwap = vwap or {}
    if vwap.get("signal") in ("bullish", "bearish"):
        pts = scores_cfg.get("vwap_rejection", 1)
        vol_str = " (vol confirmed)" if vwap.get("volume_confirmed") else ""
        signals.append(Signal(f"VWAP {vwap['signal'].title()}", True, pts, f"{vwap.get('reason', '')}{vol_str}"))
        if vwap["signal"] == "bearish":
            bearish_score += pts
        else:
            bullish_score += pts
    else:
        signals.append(Signal("VWAP", False, 0))

    # 10. Volume anomaly
    volume = volume or {}
    if volume.get("volume_price_divergence"):
        pts = scores_cfg.get("volume_anomaly", 2)
        div_type = volume.get("divergence_type", "none")
        signals.append(Signal(f"Volume-Price Divergence", True, pts, f"Type: {div_type}"))
        if div_type == "bearish":
            bearish_score += pts
        elif div_type == "bullish":
            bullish_score += pts
    else:
        signals.append(Signal("Volume Analysis", False, 0))

    # 11. Ichimoku Cloud
    ichimoku = ichimoku or {}
    ichi_signal = ichimoku.get("signal", "neutral")
    if ichi_signal in ("strong_bullish", "bullish"):
        pts = scores_cfg.get("ichimoku_cloud", 1)
        signals.append(Signal("Ichimoku Bullish", True, pts, f"Cloud: {ichimoku.get('cloud_position', '?')}, TK: {ichimoku.get('tk_cross', 'none')}"))
        bullish_score += pts
    elif ichi_signal in ("strong_bearish", "bearish"):
        pts = scores_cfg.get("ichimoku_cloud", 1)
        signals.append(Signal("Ichimoku Bearish", True, pts, f"Cloud: {ichimoku.get('cloud_position', '?')}, TK: {ichimoku.get('tk_cross', 'none')}"))
        bearish_score += pts
    else:
        signals.append(Signal("Ichimoku Cloud", False, 0))

    # 12. S/R Level Test
    sr_proximity = sr_proximity or {}
    if sr_proximity.get("near_level"):
        pts = scores_cfg.get("sr_level_test", 2)
        level_type = sr_proximity.get("level_type", "?")
        level = sr_proximity.get("level", 0)
        signals.append(Signal(f"Near {level_type.title()} ${level:.2f}", True, pts, f"Strength: {sr_proximity.get('strength', '?')}"))
        # Near resistance = potential rejection (bearish), near support = potential bounce (bullish)
        if level_type == "resistance":
            bearish_score += pts
        else:
            bullish_score += pts
    else:
        signals.append(Signal("S/R Level Test", False, 0))

    # 13. Order Blocks
    order_blocks = order_blocks or []
    if order_blocks:
        pts = scores_cfg.get("order_block", 2)
        # Check if price is near an order block
        nearest = order_blocks[-1]
        signals.append(Signal(f"Order Block ({nearest['type'].title()})", True, pts, f"Zone: ${nearest['low']:.2f}-${nearest['high']:.2f}"))
        if nearest["type"] == "bearish":
            bearish_score += pts
        else:
            bullish_score += pts
    else:
        signals.append(Signal("Order Blocks", False, 0))

    # 14. Long/Short Ratio Skew
    long_short = long_short or {}
    ls_signal = long_short.get("signal", "neutral")
    if ls_signal == "long_heavy":
        pts = scores_cfg.get("long_short_skew", 2)
        signals.append(Signal("L/S Ratio Skewed Long", True, pts, long_short.get("interpretation", "")))
        bearish_score += pts  # Crowded longs = bearish contrarian
    elif ls_signal == "short_heavy":
        pts = scores_cfg.get("long_short_skew", 2)
        signals.append(Signal("L/S Ratio Skewed Short", True, pts, long_short.get("interpretation", "")))
        bullish_score += pts  # Crowded shorts = bullish contrarian
    else:
        signals.append(Signal("Long/Short Ratio", False, 0))

    # 15. Multi-Timeframe Alignment
    mtf = mtf or {}
    if mtf.get("alignment") == "strong":
        pts = scores_cfg.get("mtf_alignment", 3)
        bias = mtf.get("recommended_bias", "neutral")
        signals.append(Signal("MTF Strong Alignment", True, pts, f"1H/4H/1D all {bias}"))
        if bias == "bearish":
            bearish_score += pts
        elif bias == "bullish":
            bullish_score += pts
    elif mtf.get("alignment") == "partial":
        pts = 1
        bias = mtf.get("recommended_bias", "neutral")
        signals.append(Signal("MTF Partial Alignment", True, pts, f"2/3 timeframes {bias}"))
        if bias == "bearish":
            bearish_score += pts
        elif bias == "bullish":
            bullish_score += pts
    else:
        signals.append(Signal("Multi-Timeframe", False, 0))

    # 16. Rapid Price Change (new signal — catches fast moves the lagging indicators miss)
    price_change = price_change or {}
    pct_change = price_change.get("pct_change_4h", 0)
    rapid_threshold = 3.0  # 3% move in recent candles
    if abs(pct_change) >= rapid_threshold:
        pts = scores_cfg.get("rapid_price_change", 3)
        if pct_change < 0:
            signals.append(Signal("Rapid Price Drop", True, pts, f"{pct_change:+.1f}% in recent 4H candles"))
            bearish_score += pts
        else:
            signals.append(Signal("Rapid Price Surge", True, pts, f"{pct_change:+.1f}% in recent 4H candles"))
            bullish_score += pts
    else:
        signals.append(Signal("Price Momentum", False, 0))

    # Compute dynamic max possible score from all signal weights in config
    max_possible_score = sum(scores_cfg.get(k, 0) for k in (
        "rsi_divergence", "macd_divergence", "funding_critical", "oi_rising",
        "extreme_greed", "smc_liquidity_sweep", "dxy_rising", "vwap_rejection",
        "volume_anomaly", "ichimoku_cloud", "sr_level_test", "order_block",
        "long_short_skew", "mtf_alignment", "rapid_price_change",
    )) + 2  # +2 for liquidation cascade (hardcoded pts above)

    # Determine direction from dominant side
    direction = "bearish" if bearish_score > bullish_score else "bullish" if bullish_score > bearish_score else "neutral"
    dominant_score = max(bearish_score, bullish_score)

    # Total score = dominant direction score only (opposing signals don't add conviction)
    total_score = dominant_score

    # Determine tier
    tier = "green"
    if total_score >= thresholds.get("red", 15):
        tier = "red"
    elif total_score >= thresholds.get("orange", 9):
        tier = "orange"
    elif total_score >= thresholds.get("yellow", 5):
        tier = "yellow"

    # Confidence = dominant score as percentage of max possible single-direction score
    confidence_pct = min((total_score / max_possible_score) * 100, 100) if max_possible_score > 0 else 0

    # Boost confidence if multiple signal categories agree on same direction
    active_count = sum(1 for s in signals if s.active)
    if active_count >= 6:
        confidence_pct = min(confidence_pct * 1.15, 100)
    elif active_count >= 4:
        confidence_pct = min(confidence_pct * 1.05, 100)

    return ConfluenceResult(
        total_score=total_score,
        tier=tier,
        signals=signals,
        direction=direction,
        confidence_pct=round(confidence_pct, 1),
        max_possible_score=max_possible_score,
    )
