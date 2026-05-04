"""Replace the placeholder {kind:"system"} DSLs on each in-house strategy
with a realistic, distinct DSL so the edit page + backtester actually
differentiate them.

The engines themselves are still hardcoded Python — these DSLs document the
behaviour and let users tweak parameters / re-backtest.
"""
from __future__ import annotations

import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
sys.path.insert(0, str(ROOT))

from src.services.supabase_client import get_supabase  # noqa: E402
from src.services import system_strategies as SYS  # noqa: E402

# Realistic DSL approximations of each engine's actual logic.
DSLS: dict[str, dict] = {
    SYS.SPIKE: {
        "name": "Realtime Spike",
        "symbol": "SOL/USDT",
        # 1m runs live in production; 5m is the backtest proxy until a 1m
        # OHLCV cache is pulled.
        "timeframe": "5m",
        "entry": {
            "side": "short",
            "conditions": [
                {"type": "bar_return", "operator": ">=", "value": 0.015}
            ],
        },
        "exit": {
            "type": "time_or_target",
            "max_hold_bars": 4,
            "stop_loss_pct": 0.012,
            "take_profit_pct": 0.008,
        },
        "sizing": {"type": "fixed_notional", "notional_usd": 4250, "leverage": 1},
        "fees": {
            "venue": "jupiter_perps",
            "fee_per_fill_pct": 0.07,
            "slippage_pct": 0.05,
        },
    },
    SYS.MEAN_REVERSION: {
        "name": "Mean Reversion (perps)",
        "symbol": "SOL/USDT",
        "timeframe": "15m",
        "entry": {
            "side": "long",
            "conditions": [
                {"type": "bb_position", "operator": "<=", "value": -2.0},
                {"type": "rsi", "operator": "<=", "value": 35},
            ],
        },
        "exit": {
            "type": "time_or_target",
            "max_hold_bars": 8,
            "stop_loss_pct": 0.02,
            "take_profit_pct": 0.015,
        },
        "sizing": {"type": "fixed_notional", "notional_usd": 8500, "leverage": 1},
        "fees": {
            "venue": "jupiter_perps",
            "fee_per_fill_pct": 0.07,
            "slippage_pct": 0.05,
        },
    },
    SYS.RULES_CONFLUENCE: {
        "name": "Rules Confluence",
        "symbol": "SOL/USDT",
        "timeframe": "15m",
        "entry": {
            "side": "long",
            "conditions": [
                {"type": "rsi", "operator": "<=", "value": 30},
                {"type": "ema_position", "operator": "<=", "value": -0.005},
                {"type": "volume_z", "operator": ">=", "value": 1.5},
            ],
        },
        "exit": {
            "type": "time_or_target",
            "max_hold_bars": 12,
            "stop_loss_pct": 0.018,
            "take_profit_pct": 0.025,
        },
        "sizing": {"type": "fixed_notional", "notional_usd": 8500, "leverage": 1},
        "fees": {
            "venue": "jupiter_perps",
            "fee_per_fill_pct": 0.07,
            "slippage_pct": 0.05,
        },
    },
    SYS.AI_CONFLUENCE: {
        "name": "AI Confluence",
        "symbol": "SOL/USDT",
        "timeframe": "15m",
        "entry": {
            "side": "long",
            "conditions": [
                {"type": "cumul_return", "operator": "<=", "value": -0.03, "lookback": 4},
                {"type": "divergence", "operator": ">=", "value": 1},
            ],
        },
        "exit": {
            "type": "time_or_target",
            "max_hold_bars": 16,
            "stop_loss_pct": 0.025,
            "take_profit_pct": 0.04,
        },
        "sizing": {"type": "fixed_notional", "notional_usd": 8500, "leverage": 1},
        "fees": {
            "venue": "jupiter_perps",
            "fee_per_fill_pct": 0.07,
            "slippage_pct": 0.05,
        },
    },
}


def main() -> None:
    sb = get_supabase()
    for sid, dsl in DSLS.items():
        sb.table("strategies").update(
            {
                "dsl_json": dsl,
                "symbol": dsl["symbol"],
                "timeframe": dsl["timeframe"],
            }
        ).eq("id", sid).execute()
        print(f"  updated {dsl['name']:30s} → {sid}")


if __name__ == "__main__":
    main()
