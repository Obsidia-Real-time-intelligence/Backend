"""Compute return/win_rate/sharpe/max_dd from trades_paper and update strategies.

Also synthesizes a backtest row per strategy with an equity curve so the
strategy detail page renders something. The equity curve is built from the
trade history (compound pnl) — not a true backtest, but the UI's only
input is `result_json.equity_curve` shaped as [{t, equity}, ...].
"""
from __future__ import annotations

import math
import statistics as stats
import sys
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
sys.path.insert(0, str(ROOT))

from src.services.supabase_client import get_supabase  # noqa: E402

OWNER_ID = "4f0ed219-c4a1-4ad2-b411-437205a7c780"
INITIAL_NOTIONAL = 100.0  # SOL — matches paper trader convention


def compute_stats(trades: list[dict]) -> tuple[dict, list[dict]]:
    if not trades:
        return (
            {
                "trade_count": 0,
                "return_pct": 0,
                "win_rate": 0,
                "sharpe": 0,
                "max_drawdown_pct": 0,
            },
            [],
        )

    # Sort by close time (fall back to opened_at)
    trades.sort(key=lambda t: t.get("closed_at") or t.get("opened_at") or "")

    pnl_pcts = [float(t.get("pnl_pct") or 0) for t in trades]
    wins = sum(1 for p in pnl_pcts if p > 0)

    # Compound equity curve, starting at 100
    equity = 100.0
    curve: list[dict] = []
    peak = 100.0
    max_dd = 0.0
    for t, p in zip(trades, pnl_pcts):
        equity *= 1 + p / 100.0
        peak = max(peak, equity)
        dd = (peak - equity) / peak * 100 if peak > 0 else 0.0
        max_dd = max(max_dd, dd)
        ts = t.get("closed_at") or t.get("opened_at") or datetime.utcnow().isoformat()
        curve.append({"t": ts, "equity": round(equity, 4)})

    return_pct = equity - 100.0
    win_rate = wins / len(trades) * 100

    if len(pnl_pcts) > 1 and stats.pstdev(pnl_pcts) > 0:
        sharpe = (
            stats.mean(pnl_pcts) / stats.pstdev(pnl_pcts) * math.sqrt(len(pnl_pcts))
        )
    else:
        sharpe = 0.0

    return (
        {
            "trade_count": len(trades),
            "return_pct": round(return_pct, 3),
            "win_rate": round(win_rate, 2),
            "sharpe": round(sharpe, 3),
            "max_drawdown_pct": round(max_dd, 2),
        },
        curve,
    )


def main() -> None:
    sb = get_supabase()

    strategies = (
        sb.table("strategies")
        .select("id,name")
        .eq("user_id", OWNER_ID)
        .execute()
        .data
    )

    for s in strategies:
        sid, name = s["id"], s["name"]

        trades = (
            sb.table("trades_paper")
            .select("pnl_pct,opened_at,closed_at")
            .eq("strategy_id", sid)
            .execute()
            .data
            or []
        )

        metrics, curve = compute_stats(trades)
        sb.table("strategies").update(metrics).eq("id", sid).execute()
        print(
            f"  {name:30s} trades={metrics['trade_count']:>3} "
            f"ret={metrics['return_pct']:>+7.2f}%  WR={metrics['win_rate']:>5.1f}%  "
            f"sharpe={metrics['sharpe']:>+5.2f}  maxDD={metrics['max_drawdown_pct']:>5.2f}%"
        )

        if not curve:
            continue

        # Replace any prior synthetic backtest, then insert fresh
        sb.table("backtests").delete().eq("strategy_id", sid).execute()
        sb.table("backtests").insert(
            {
                "user_id": OWNER_ID,
                "strategy_id": sid,
                "params_json": {"source": "live_trades_synthetic"},
                "result_json": {
                    "equity_curve": curve,
                    "stats": metrics,
                    "initial_notional_sol": INITIAL_NOTIONAL,
                },
            }
        ).execute()


if __name__ == "__main__":
    main()
