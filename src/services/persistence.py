"""Thin write-through layer to Supabase for the bot's runtime.

The bot's existing strategies (paper_trading, ai_paper_trading, spike, MR, etc.)
keep their local state files for crash recovery, but every state-changing event
is also pushed to Supabase here so the frontend sees real-time data.

Errors are caught and logged — Supabase outages must never crash the bot.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

from src.services.supabase_client import get_supabase
from src.services import system_strategies as SYS

logger = logging.getLogger("persistence")

# Owner of the system strategies. Pulled from Supabase profiles when seeded.
SYSTEM_OWNER_ID = "4f0ed219-c4a1-4ad2-b411-437205a7c780"

# Map free-text strategy keys → strategy UUIDs in Supabase.
STRATEGY_KEY_MAP: dict[str, str] = {
    "spike": SYS.SPIKE,
    "spike_realtime": SYS.SPIKE,
    "mean_reversion": SYS.MEAN_REVERSION,
    "mr": SYS.MEAN_REVERSION,
    "rules": SYS.RULES_CONFLUENCE,
    "rules_confluence": SYS.RULES_CONFLUENCE,
    "ai": SYS.AI_CONFLUENCE,
    "ai_confluence": SYS.AI_CONFLUENCE,
}

_VALID_EXIT_REASONS = {"tp", "sl", "time", "manual"}


def _resolve_strategy_id(strategy_key: str) -> Optional[str]:
    sid = STRATEGY_KEY_MAP.get(strategy_key.lower())
    if not sid:
        logger.warning("Unknown strategy key for Supabase: %s", strategy_key)
    return sid


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalise_exit_reason(reason: Optional[str]) -> Optional[str]:
    if not reason:
        return None
    r = reason.lower()
    if "stop_loss" in r or r == "sl":
        return "sl"
    if "take_profit" in r or r in ("tp", "tp1", "tp2"):
        return "tp"
    if "time" in r:
        return "time"
    return "manual"


def record_alert(
    *,
    strategy_key: str,
    side: str,
    price: float,
    symbol: str = "SOL/USDT",
    ai_summary: Optional[str] = None,
    ai_confidence: Optional[int] = None,
    suggested_entry: Optional[float] = None,
    suggested_sl: Optional[float] = None,
    suggested_tp: Optional[float] = None,
    delivered_channels: Optional[list[str]] = None,
) -> Optional[str]:
    """Insert an alert. Returns Supabase row id (or None on failure)."""
    strategy_id = _resolve_strategy_id(strategy_key)
    if not strategy_id:
        return None
    if side not in ("long", "short"):
        logger.warning("Invalid side for alert: %s", side)
        return None

    payload = {
        "user_id": SYSTEM_OWNER_ID,
        "strategy_id": strategy_id,
        "symbol": symbol,
        "side": side,
        "price": price,
        "fired_at": _now_iso(),
        "ai_summary": (ai_summary or "")[:1000] or None,
        "ai_confidence": (
            min(max(int(ai_confidence), 0), 10) if ai_confidence is not None else None
        ),
        "suggested_entry": suggested_entry,
        "suggested_sl": suggested_sl,
        "suggested_tp": suggested_tp,
        "delivered_channels": delivered_channels or [],
    }

    try:
        res = get_supabase().table("alerts").insert(payload).execute()
        return res.data[0]["id"] if res.data else None
    except Exception as e:  # noqa: BLE001
        logger.warning("Supabase alert insert failed: %s", e)
        return None


def record_trade(
    *,
    strategy_key: str,
    side: str,
    entry_price: float,
    qty: float,
    opened_at: str,
    closed_at: Optional[str] = None,
    exit_price: Optional[float] = None,
    pnl_usd: Optional[float] = None,
    pnl_pct: Optional[float] = None,
    exit_reason: Optional[str] = None,
    symbol: str = "SOL/USDT",
    is_live: bool = False,
) -> Optional[str]:
    """Insert a closed-trade record. Use after the bot finalises a trade."""
    strategy_id = _resolve_strategy_id(strategy_key)
    if not strategy_id:
        return None
    if side not in ("long", "short"):
        logger.warning("Invalid side for trade: %s", side)
        return None
    if entry_price <= 0 or qty <= 0:
        logger.warning("Skipping degenerate trade: entry=%s qty=%s", entry_price, qty)
        return None

    payload = {
        "user_id": SYSTEM_OWNER_ID,
        "strategy_id": strategy_id,
        "symbol": symbol,
        "side": side,
        "entry_price": entry_price,
        "qty": qty,
        "notional_usd": round(entry_price * qty, 2),
        "exit_price": exit_price,
        "pnl_usd": pnl_usd,
        "pnl_pct": pnl_pct,
        "exit_reason": _normalise_exit_reason(exit_reason),
        "opened_at": opened_at,
        "closed_at": closed_at,
        "is_live": is_live,
    }

    try:
        res = get_supabase().table("trades_paper").insert(payload).execute()
        # Bump the strategy's last_fired_at + trade_count so the dashboard refreshes.
        _bump_strategy_counters(strategy_id)
        return res.data[0]["id"] if res.data else None
    except Exception as e:  # noqa: BLE001
        logger.warning("Supabase trade insert failed: %s", e)
        return None


def _bump_strategy_counters(strategy_id: str) -> None:
    """Increment trade_count + last_fired_at on the strategies row.

    Fire-and-forget; failures are silenced.
    """
    try:
        sb = get_supabase()
        cur = (
            sb.table("strategies")
            .select("trade_count")
            .eq("id", strategy_id)
            .single()
            .execute()
        )
        new_count = (cur.data.get("trade_count") or 0) + 1
        sb.table("strategies").update(
            {"trade_count": new_count, "last_fired_at": _now_iso()}
        ).eq("id", strategy_id).execute()
    except Exception:  # noqa: BLE001
        pass


def load_recent_trades(*, strategy_key: str, limit: int = 200) -> list[dict]:
    """Fetch the strategy's most recent closed trades from Supabase.

    Returns raw row dicts (newest first). Each row carries:
      side, entry_price, exit_price, qty, pnl_usd, pnl_pct,
      opened_at, closed_at, exit_reason, symbol, is_live
    """
    strategy_id = _resolve_strategy_id(strategy_key)
    if not strategy_id:
        return []
    try:
        res = (
            get_supabase()
            .table("trades_paper")
            .select(
                "side,entry_price,exit_price,qty,pnl_usd,pnl_pct,"
                "opened_at,closed_at,exit_reason,symbol,is_live"
            )
            .eq("strategy_id", strategy_id)
            .order("closed_at", desc=True)
            .limit(limit)
            .execute()
        )
        # Return oldest-first so callers can keep their natural append order
        return list(reversed(res.data or []))
    except Exception as e:  # noqa: BLE001
        logger.warning("Supabase trade fetch failed: %s", e)
        return []


def update_strategy_status(strategy_key: str, status: str) -> None:
    """live / paused / draft."""
    strategy_id = _resolve_strategy_id(strategy_key)
    if not strategy_id:
        return
    if status not in ("live", "paused", "draft"):
        return
    try:
        get_supabase().table("strategies").update({"status": status}).eq(
            "id", strategy_id
        ).execute()
    except Exception as e:  # noqa: BLE001
        logger.warning("Supabase status update failed: %s", e)
