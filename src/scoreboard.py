"""Scoreboard — compares Rule-Based vs AI paper trading performance."""
from __future__ import annotations
import logging

logger = logging.getLogger(__name__)


COMPETITION_TARGET_SOL = 10.0  # Both need to gain 10 SOL
COMPETITION_START = 100.0


def build_scoreboard(rule_stats: dict, ai_stats: dict, current_price: float) -> dict:
    """Build a head-to-head comparison of both trading systems."""

    rule_return = rule_stats.get("total_return_pct", 0)
    ai_return = ai_stats.get("total_return_pct", 0)

    # Determine the leader
    if abs(rule_return - ai_return) < 0.01:
        leader = "tied"
    elif rule_return > ai_return:
        leader = "rules"
    else:
        leader = "ai"

    lead_margin = abs(rule_return - ai_return)

    return {
        "current_price": current_price,
        "leader": leader,
        "lead_margin_pct": round(lead_margin, 2),
        "rules": {
            "name": "Rule-Based",
            "balance_sol": rule_stats.get("balance_sol", 100),
            "return_pct": rule_return,
            "total_trades": rule_stats.get("total_trades", 0),
            "win_rate": rule_stats.get("win_rate", 0),
            "wins": rule_stats.get("wins", 0),
            "losses": rule_stats.get("losses", 0),
            "total_pnl_usd": rule_stats.get("total_pnl_usd", 0),
            "avg_win_pct": rule_stats.get("avg_win_pct", 0),
            "avg_loss_pct": rule_stats.get("avg_loss_pct", 0),
            "open_position": rule_stats.get("open_position"),
        },
        "ai": {
            "name": "AI Trader",
            "balance_sol": ai_stats.get("balance_sol", 100),
            "return_pct": ai_return,
            "total_trades": ai_stats.get("total_trades", 0),
            "win_rate": ai_stats.get("win_rate", 0),
            "wins": ai_stats.get("wins", 0),
            "losses": ai_stats.get("losses", 0),
            "total_pnl_usd": ai_stats.get("total_pnl_usd", 0),
            "avg_win_pct": ai_stats.get("avg_win_pct", 0),
            "avg_loss_pct": ai_stats.get("avg_loss_pct", 0),
            "open_position": ai_stats.get("open_position"),
        },
        "competition": {
            "target_sol": COMPETITION_TARGET_SOL,
            "rules_progress_pct": round(((rule_stats.get("balance_sol", 100) - COMPETITION_START) / COMPETITION_TARGET_SOL) * 100, 1),
            "ai_progress_pct": round(((ai_stats.get("balance_sol", 100) - COMPETITION_START) / COMPETITION_TARGET_SOL) * 100, 1),
            "rules_needs": round(max(0, COMPETITION_START + COMPETITION_TARGET_SOL - rule_stats.get("balance_sol", 100)), 2),
            "ai_needs": round(max(0, COMPETITION_START + COMPETITION_TARGET_SOL - ai_stats.get("balance_sol", 100)), 2),
        },
    }


def format_scoreboard_telegram(scoreboard: dict) -> str:
    """Format the scoreboard for Telegram alerts."""
    r = scoreboard["rules"]
    a = scoreboard["ai"]
    leader = scoreboard["leader"]
    margin = scoreboard["lead_margin_pct"]

    # Header
    if leader == "rules":
        header = f"🏆 Rule-Based leads by {margin:.1f}%"
    elif leader == "ai":
        header = f"🤖 AI leads by {margin:.1f}%"
    else:
        header = "🤝 Tied!"

    def pos_str(pos):
        if not pos:
            return "No position"
        pnl = pos.get("unrealized_pnl_pct")
        pnl_str = f" ({pnl:+.1f}%)" if pnl is not None else ""
        return f"{pos['side'].upper()} @ ${pos['entry_price']:.2f}{pnl_str}"

    comp = scoreboard.get("competition", {})
    target = comp.get("target_sol", 10)

    lines = [
        f"📊 <b>SCOREBOARD</b> — {header}",
        f"🎯 Target: +{target:.0f} SOL each | Deadline: 1 week",
        "",
        f"<b>📐 Rule-Based</b> (100 SOL start)",
        f"  Balance: {r['balance_sol']:.2f} SOL ({r['return_pct']:+.2f}%)",
        f"  Trades: {r['total_trades']} | W/L: {r['wins']}/{r['losses']} | WR: {r['win_rate']:.0f}%",
        f"  🎯 Progress: {comp.get('rules_progress_pct', 0):.0f}% | Needs: {comp.get('rules_needs', 10):.1f} SOL",
        f"  Position: {pos_str(r['open_position'])}",
        "",
        f"<b>🤖 AI Trader</b> (100 SOL start)",
        f"  Balance: {a['balance_sol']:.2f} SOL ({a['return_pct']:+.2f}%)",
        f"  Trades: {a['total_trades']} | W/L: {a['wins']}/{a['losses']} | WR: {a['win_rate']:.0f}%",
        f"  🎯 Progress: {comp.get('ai_progress_pct', 0):.0f}% | Needs: {comp.get('ai_needs', 10):.1f} SOL",
        f"  Position: {pos_str(a['open_position'])}",
    ]

    return "\n".join(lines)
