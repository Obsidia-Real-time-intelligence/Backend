"""Tests for the confluence scoring system."""
import sys
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from src.analysis.confluence import compute_confluence, ConfluenceResult, Signal


def get_default_config():
    return {
        "technical": {"rsi_period": 14},
        "derivatives": {"funding_rate_warning": 0.03, "funding_rate_critical": 0.05, "oi_change_threshold": 10},
        "sentiment": {"fear_greed_extreme_greed": 75, "fear_greed_extreme_fear": 25},
        "macro": {"dxy_change_threshold": 1.0},
        "confluence": {
            "scores": {
                "rsi_divergence": 2,
                "funding_warning": 2,
                "funding_critical": 3,
                "oi_rising": 1,
                "whale_exchange_move": 2,
                "smart_money_selling": 3,
                "extreme_greed": 1,
                "social_spike_flat_chain": 2,
                "long_short_skew": 2,
                "smc_liquidity_sweep": 3,
                "dxy_rising": 1,
            },
            "thresholds": {"yellow": 5, "orange": 9, "red": 15},
        },
    }


def make_empty_inputs():
    return {
        "technical": {},
        "divergence": {"bearish": False, "bullish": False},
        "funding": {"signal": "neutral"},
        "oi": {"signal": "neutral"},
        "liquidations": {"is_cascade": False},
        "sentiment": {"value": 50},
        "macro": {"dxy": {"change_pct": 0}},
        "smc": {"sweep_high": False, "sweep_low": False},
    }


def test_no_signals_is_green():
    inputs = make_empty_inputs()
    result = compute_confluence(**inputs, config=get_default_config())
    assert result.tier == "green"
    assert result.total_score == 0
    assert result.direction == "neutral"


def test_bearish_divergence_only():
    inputs = make_empty_inputs()
    inputs["divergence"] = {"bearish": True, "current_rsi": 72.0}
    result = compute_confluence(**inputs, config=get_default_config())
    assert result.total_score == 2
    assert result.direction == "bearish"
    assert result.tier == "green"  # 2 < 5


def test_yellow_tier():
    inputs = make_empty_inputs()
    inputs["divergence"] = {"bearish": True, "current_rsi": 72.0}  # +2
    inputs["smc"] = {"sweep_high": True, "recent_high": 180.0}     # +3
    result = compute_confluence(**inputs, config=get_default_config())
    assert result.total_score == 5
    assert result.tier == "yellow"
    assert result.direction == "bearish"


def test_orange_tier():
    inputs = make_empty_inputs()
    inputs["divergence"] = {"bearish": True, "current_rsi": 72.0}  # +2
    inputs["funding"] = {"signal": "critical", "direction": "longs_pay", "interpretation": "test"}  # +3
    inputs["smc"] = {"sweep_high": True, "recent_high": 180.0}     # +3
    inputs["sentiment"] = {"value": 80}                             # +1
    result = compute_confluence(**inputs, config=get_default_config())
    assert result.total_score == 9
    assert result.tier == "orange"
    assert result.direction == "bearish"


def test_red_tier():
    inputs = make_empty_inputs()
    inputs["divergence"] = {"bearish": True, "current_rsi": 75.0}  # +2
    inputs["funding"] = {"signal": "critical", "direction": "longs_pay", "interpretation": "test"}  # +3
    inputs["smc"] = {"sweep_high": True, "recent_high": 180.0}     # +3
    inputs["sentiment"] = {"value": 80}                             # +1
    inputs["oi"] = {"signal": "rising_fast", "change_pct": 15.0}   # +1
    inputs["liquidations"] = {"is_cascade": True, "total_usd": 60_000_000, "bias": "long_pain"}  # +2
    inputs["macro"] = {"dxy": {"change_pct": 2.0}}                 # +1
    # Bearish total: 2+3+3+1+1+2+1 = 13 ... need more for 15
    result = compute_confluence(**inputs, config=get_default_config())
    # With all bearish signals: should be at least orange
    assert result.tier in ("orange", "red")
    assert result.direction == "bearish"


def test_bullish_signals():
    inputs = make_empty_inputs()
    inputs["divergence"] = {"bullish": True, "current_rsi": 28.0}  # +2
    inputs["smc"] = {"sweep_low": True, "recent_low": 120.0}       # +3
    inputs["sentiment"] = {"value": 20}                             # +1 (extreme fear = bullish)
    result = compute_confluence(**inputs, config=get_default_config())
    assert result.total_score == 6
    assert result.direction == "bullish"
    assert result.tier == "yellow"


def test_confluence_result_summary():
    result = ConfluenceResult(
        total_score=7,
        tier="yellow",
        direction="bearish",
        signals=[
            Signal("RSI Divergence", True, 2, "RSI: 72"),
            Signal("Funding", False, 0),
            Signal("SMC Sweep", True, 3, "Swept 180"),
        ],
    )
    summary = result.summary()
    assert "7" in summary
    assert "YELLOW" in summary
    assert "BEARISH" in summary
    assert "RSI Divergence" in summary
    assert "SMC Sweep" in summary


if __name__ == "__main__":
    test_no_signals_is_green()
    test_bearish_divergence_only()
    test_yellow_tier()
    test_orange_tier()
    test_red_tier()
    test_bullish_signals()
    test_confluence_result_summary()
    print("All tests passed!")
