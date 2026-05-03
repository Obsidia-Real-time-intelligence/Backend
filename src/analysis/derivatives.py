from __future__ import annotations


def analyze_funding_rate(funding_data: dict, config: dict) -> dict:
    """Analyze funding rate for signals."""
    dc = config.get("derivatives", {})
    rate = funding_data.get("avg_funding_rate", 0)
    warning_threshold = dc.get("funding_rate_warning", 0.03)
    critical_threshold = dc.get("funding_rate_critical", 0.05)

    abs_rate = abs(rate) * 100

    signal = "neutral"
    if abs_rate >= critical_threshold:
        signal = "critical"
    elif abs_rate >= warning_threshold:
        signal = "warning"

    direction = "longs_pay" if rate > 0 else "shorts_pay" if rate < 0 else "neutral"

    return {
        "rate": rate,
        "rate_pct": abs_rate,
        "signal": signal,
        "direction": direction,
        "interpretation": _interpret_funding(rate, signal),
    }


def _interpret_funding(rate: float, signal: str) -> str:
    if signal == "neutral":
        return "Funding rate is normal — no extreme leverage"
    if rate > 0:
        return "High positive funding — market overleveraged LONG, vulnerable to liquidation cascade"
    return "High negative funding — market overleveraged SHORT, potential short squeeze"


def analyze_open_interest(current_oi: dict, previous_oi: float | None, config: dict) -> dict:
    """Analyze OI changes."""
    dc = config.get("derivatives", {})
    threshold = dc.get("oi_change_threshold", 10)

    current_val = current_oi.get("total_oi_usd", 0)
    if previous_oi is None or previous_oi == 0:
        return {"oi_usd": current_val, "change_pct": 0, "signal": "no_baseline"}

    change_pct = ((current_val - previous_oi) / previous_oi) * 100

    signal = "neutral"
    if change_pct > threshold:
        signal = "rising_fast"
    elif change_pct < -threshold:
        signal = "dropping_fast"

    return {
        "oi_usd": current_val,
        "previous_oi_usd": previous_oi,
        "change_pct": round(change_pct, 2),
        "signal": signal,
    }


def analyze_liquidations(liq_data: dict, oi_usd: float = 0) -> dict:
    """Analyze liquidation data for cascade signals.

    Cascade threshold is dynamic: 1% of total OI, with $50M floor and $500M ceiling.
    """
    total = liq_data.get("total_liquidations_usd", 0)
    long_liq = liq_data.get("long_liquidations_usd", 0)
    short_liq = liq_data.get("short_liquidations_usd", 0)

    # Dynamic threshold based on OI — 1% of OI is a meaningful liquidation event
    if oi_usd > 0:
        cascade_threshold = max(50_000_000, min(oi_usd * 0.01, 500_000_000))
        significant_threshold = max(10_000_000, min(oi_usd * 0.002, 100_000_000))
    else:
        cascade_threshold = 50_000_000
        significant_threshold = 10_000_000

    cascade = total > cascade_threshold
    significant = total > significant_threshold

    return {
        "total_usd": total,
        "long_usd": long_liq,
        "short_usd": short_liq,
        "is_cascade": cascade,
        "is_significant": significant,
        "bias": liq_data.get("bias", "neutral"),
    }


def analyze_long_short_ratio(ls_data: dict, config: dict) -> dict:
    """Analyze long/short ratio for squeeze signals."""
    dc = config.get("derivatives", {})
    skew_threshold = dc.get("long_short_skew_threshold", 65)

    top_long_pct = ls_data.get("top_long_pct", 50)
    global_long_pct = ls_data.get("global_long_pct", 50)

    signal = "neutral"
    interpretation = "Long/short ratio is balanced"

    if top_long_pct > skew_threshold:
        signal = "long_heavy"
        interpretation = f"Top traders {top_long_pct:.0f}% long — crowded, vulnerable to liquidation cascade"
    elif top_long_pct < (100 - skew_threshold):
        signal = "short_heavy"
        interpretation = f"Top traders {100 - top_long_pct:.0f}% short — crowded, vulnerable to short squeeze"

    return {
        "top_long_pct": top_long_pct,
        "global_long_pct": global_long_pct,
        "signal": signal,
        "interpretation": interpretation,
    }
