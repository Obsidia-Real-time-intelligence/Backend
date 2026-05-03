"""Fundamental analysis scoring module.

Combines DeFi metrics, market data, derivatives, sentiment, and news
into a single fundamental score (-100 to +100) with bias direction.
"""

from __future__ import annotations


def analyze_fundamentals(
    defi_data: dict | None,
    coingecko_data: dict | None,
    news_data: dict | None,
    sentiment_data: dict | None,
    funding_data: dict | None,
    oi_data: dict | None,
    ls_data: dict | None,
) -> dict:
    """Build a fundamental analysis report with weighted scoring.

    Returns dict with:
      - score: -100 to +100
      - bias: bullish / bearish / neutral
      - components: breakdown of each factor
      - summary: one-line human-readable summary
    """
    components = {}
    weights = {}

    # --- 1. DeFi Health (TVL, stablecoins, DEX volume) --- weight 20%
    defi_score = _score_defi(defi_data or {})
    components["defi_health"] = defi_score
    weights["defi_health"] = 0.20

    # --- 2. Market Position (market cap rank, dominance, ATH distance) --- weight 15%
    market_score = _score_market(coingecko_data or {})
    components["market_position"] = market_score
    weights["market_position"] = 0.15

    # --- 3. Price Momentum (24h, 7d, 30d changes) --- weight 15%
    momentum_score = _score_momentum(coingecko_data or {})
    components["price_momentum"] = momentum_score
    weights["price_momentum"] = 0.15

    # --- 4. Sentiment (Fear & Greed + news) --- weight 20%
    sentiment_score = _score_sentiment(sentiment_data or {}, news_data or {})
    components["sentiment"] = sentiment_score
    weights["sentiment"] = 0.20

    # --- 5. Derivatives positioning (funding, OI, L/S ratio) --- weight 20%
    deriv_score = _score_derivatives(funding_data or {}, oi_data or {}, ls_data or {})
    components["derivatives"] = deriv_score
    weights["derivatives"] = 0.20

    # --- 6. Crypto market health (total mcap change, BTC dominance) --- weight 10%
    macro_score = _score_crypto_macro(coingecko_data or {})
    components["crypto_macro"] = macro_score
    weights["crypto_macro"] = 0.10

    # Weighted total
    total = sum(components[k] * weights[k] for k in components)
    total = max(-100, min(100, round(total)))

    if total > 20:
        bias = "bullish"
    elif total < -20:
        bias = "bearish"
    else:
        bias = "neutral"

    return {
        "score": total,
        "bias": bias,
        "components": {k: {"score": v, "weight": weights[k]} for k, v in components.items()},
        "summary": _build_summary(total, bias, components),
    }


# ─── Component Scorers ───────────────────────────────────────────────


def _score_defi(data: dict) -> int:
    """Score DeFi health: TVL trend, stablecoin inflows, DEX activity."""
    score = 0

    # TVL 1-day change
    tvl_1d = data.get("tvl_change_1d")
    if tvl_1d is not None:
        if tvl_1d > 5:
            score += 40
        elif tvl_1d > 2:
            score += 20
        elif tvl_1d > 0:
            score += 10
        elif tvl_1d > -2:
            score -= 10
        elif tvl_1d > -5:
            score -= 20
        else:
            score -= 40

    # TVL 7-day change
    tvl_7d = data.get("tvl_change_7d")
    if tvl_7d is not None:
        if tvl_7d > 10:
            score += 30
        elif tvl_7d > 3:
            score += 15
        elif tvl_7d < -3:
            score -= 15
        elif tvl_7d < -10:
            score -= 30

    # DEX volume change
    dex_change = data.get("dex_volume_change")
    if dex_change is not None:
        if dex_change > 20:
            score += 30
        elif dex_change > 5:
            score += 15
        elif dex_change < -5:
            score -= 15
        elif dex_change < -20:
            score -= 30

    return max(-100, min(100, score))


def _score_market(data: dict) -> int:
    """Score market position: rank, dominance, ATH distance."""
    score = 0

    # Market cap rank (top 10 = good for SOL)
    rank = data.get("sol_market_cap_rank")
    if rank is not None:
        if rank <= 5:
            score += 20
        elif rank <= 10:
            score += 10
        elif rank > 15:
            score -= 20

    # SOL dominance trend
    sol_dom = data.get("sol_dominance")
    if sol_dom is not None:
        if sol_dom > 3:
            score += 20
        elif sol_dom > 2:
            score += 10
        elif sol_dom < 1:
            score -= 20

    # ATH distance — near ATH = overheated/distribution risk, far from ATH = value zone
    ath_pct = data.get("sol_ath_change_pct")
    if ath_pct is not None:
        if ath_pct > -10:
            score -= 20  # Near ATH, distribution risk — retail FOMO zone
        elif ath_pct > -30:
            score += 5   # Healthy uptrend, not overextended
        elif ath_pct > -50:
            score += 15  # Good value zone
        elif ath_pct > -70:
            score += 10  # Deep discount but risk of further decline
        else:
            score -= 10  # Capitulation — could go lower

    return max(-100, min(100, score))


def _score_momentum(data: dict) -> int:
    """Score price momentum across timeframes."""
    score = 0

    change_24h = data.get("sol_price_change_24h_pct")
    if change_24h is not None:
        if change_24h > 10:
            score += 30
        elif change_24h > 3:
            score += 20
        elif change_24h > 0:
            score += 5
        elif change_24h > -3:
            score -= 5
        elif change_24h > -10:
            score -= 20
        else:
            score -= 30

    change_7d = data.get("sol_price_change_7d_pct")
    if change_7d is not None:
        if change_7d > 15:
            score += 30
        elif change_7d > 5:
            score += 15
        elif change_7d < -5:
            score -= 15
        elif change_7d < -15:
            score -= 30

    change_30d = data.get("sol_price_change_30d_pct")
    if change_30d is not None:
        if change_30d > 30:
            score += 20
        elif change_30d > 10:
            score += 10
        elif change_30d < -10:
            score -= 10
        elif change_30d < -30:
            score -= 20

    return max(-100, min(100, score))


def _score_sentiment(sentiment: dict, news: dict) -> int:
    """Score combined sentiment: Fear & Greed + news tone."""
    score = 0

    # Fear & Greed Index (0-100)
    fng_value = sentiment.get("value", 50)
    if fng_value >= 75:
        score -= 20  # Extreme greed = contrarian bearish
    elif fng_value >= 55:
        score += 15  # Mild greed = bullish
    elif fng_value >= 40:
        score += 0   # Neutral
    elif fng_value >= 25:
        score += 15  # Fear = contrarian bullish
    else:
        score += 25  # Extreme fear = strong contrarian bullish

    # News sentiment
    news_sentiment = news.get("sentiment_summary", "no_data")
    if news_sentiment == "bullish":
        score += 25
    elif news_sentiment == "bearish":
        score -= 25
    # SOL-specific mention volume (more mentions = more attention)
    sol_mentions = news.get("sol_mentions", 0)
    if sol_mentions >= 5:
        score += 10  # High SOL news activity

    return max(-100, min(100, score))


def _score_derivatives(funding: dict, oi: dict, ls: dict) -> int:
    """Score derivatives data for positioning bias."""
    score = 0

    # Funding rate: high positive = overleveraged longs (bearish contrarian)
    funding_signal = funding.get("signal", "neutral")
    funding_direction = funding.get("direction", "neutral")
    if funding_signal in ("warning", "critical"):
        if funding_direction == "longs_pay":
            score -= 30  # Overleveraged longs
        elif funding_direction == "shorts_pay":
            score += 30  # Overleveraged shorts

    # OI change: rising OI + rising price = bullish; rising OI + falling price = bearish
    oi_signal = oi.get("signal", "neutral")
    if oi_signal == "rising_fast":
        score += 10  # New money entering — direction TBD
    elif oi_signal == "dropping_fast":
        score -= 10  # Positions closing — deleverage

    # Long/short ratio
    top_long_pct = ls.get("top_long_pct", 50)
    if top_long_pct > 65:
        score -= 25  # Crowded longs — contrarian bearish
    elif top_long_pct < 35:
        score += 25  # Crowded shorts — contrarian bullish
    elif top_long_pct > 55:
        score += 5
    elif top_long_pct < 45:
        score -= 5

    return max(-100, min(100, score))


def _score_crypto_macro(data: dict) -> int:
    """Score broader crypto market health."""
    score = 0

    # Total market cap change
    mcap_change = data.get("market_cap_change_24h_pct")
    if mcap_change is not None:
        if mcap_change > 3:
            score += 30
        elif mcap_change > 1:
            score += 15
        elif mcap_change > -1:
            score += 0
        elif mcap_change > -3:
            score -= 15
        else:
            score -= 30

    # BTC dominance: rising BTC dom = altcoin bearish
    btc_dom = data.get("btc_dominance")
    if btc_dom is not None:
        if btc_dom > 60:
            score -= 25  # BTC sucking liquidity from alts
        elif btc_dom > 55:
            score -= 10
        elif btc_dom < 45:
            score += 25  # Alt season
        elif btc_dom < 50:
            score += 10

    return max(-100, min(100, score))


# ─── Summary Builder ─────────────────────────────────────────────────


def _build_summary(total: int, bias: str, components: dict) -> str:
    """One-line human-readable fundamental summary."""
    strongest = max(components, key=lambda k: abs(components[k]))
    strongest_label = strongest.replace("_", " ").title()
    strongest_val = components[strongest]
    direction = "bullish" if strongest_val > 0 else "bearish"

    return (
        f"Fundamental score {total:+d} ({bias}). "
        f"Strongest signal: {strongest_label} ({direction}, {strongest_val:+d})"
    )
