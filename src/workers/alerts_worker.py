"""Live alerts worker.

Loop: every minute, walk all `live` strategies in Supabase, evaluate the latest
bar against the strategy's DSL conditions, and on a fresh trigger:
  - Insert a row into `alerts`
  - Generate an AI brief, insert into `ai_briefs`
  - Deliver via Telegram (if user has tg_chat_id set)

Run as a long-lived process (systemd / pm2 / docker). Idempotent — uses
`strategies.last_fired_at` to avoid double-firing on the same bar.

Usage:
    python -m src.workers.alerts_worker
    python -m src.workers.alerts_worker --once    # eval once and exit
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
import time
from datetime import datetime, timezone, timedelta

import pandas as pd

from src.services.supabase_client import get_supabase
from src.services.ohlcv_reader import load_bars
from src.services.dsl_executor import precompute, parse_conditions, evaluate_condition
from src.services.ai_brief import generate_brief
from src.services.telegram import send_message, format_alert_message

logger = logging.getLogger("alerts_worker")
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

# Min bars between fires for the same strategy (per timeframe)
COOLDOWN_BARS = {"1m": 60, "5m": 12, "15m": 4, "1h": 1, "4h": 1, "1d": 1}


async def evaluate_strategy(sb, strategy: dict) -> bool:
    """Evaluate one strategy against the latest bar. Returns True if alert fired."""
    dsl = strategy["dsl_json"]
    sym = dsl["symbol"]
    tf = dsl["timeframe"]

    try:
        df = load_bars(sym, tf, months=3)
    except FileNotFoundError:
        logger.debug(f"  [{strategy['name']}] no data for {sym} {tf}")
        return False
    if len(df) < 100:
        return False

    df = precompute(df)
    last = df.iloc[-1]
    bar_time = pd.to_datetime(last["timestamp"]).to_pydatetime()

    # Cooldown check
    cooldown_mins = {"1m": 1, "5m": 5, "15m": 15, "1h": 60, "4h": 240, "1d": 1440}.get(tf, 15)
    last_fired = strategy.get("last_fired_at")
    if last_fired:
        last_dt = datetime.fromisoformat(last_fired.replace("Z", "+00:00"))
        if (bar_time - last_dt).total_seconds() / 60 < cooldown_mins * COOLDOWN_BARS.get(tf, 4):
            return False

    side = dsl["entry"]["side"]
    conditions = parse_conditions(dsl["entry"]["conditions"])
    i = len(df) - 1
    if not all(evaluate_condition(c, last, df, i) for c in conditions):
        return False

    # Apply filters
    filters = dsl.get("filters", {})
    if filters.get("vol_z_min") is not None:
        v = last.get("vol_z")
        if pd.isna(v) or v < filters["vol_z_min"]:
            return False

    # Build alert
    price = float(last["close"])
    atr = float(last.get("atr", 0)) if not pd.isna(last.get("atr", 0)) else 0
    sl_pct = dsl.get("exit", {}).get("stop_loss_pct")
    tp_pct = dsl.get("exit", {}).get("take_profit_pct")
    suggested_sl = (
        price * (1 - sl_pct if side == "long" else 1 + sl_pct) if sl_pct else
        price - atr * 1.5 if side == "long" else price + atr * 1.5
    )
    suggested_tp = (
        price * (1 + tp_pct if side == "long" else 1 - tp_pct) if tp_pct else
        price + atr * 2.5 if side == "long" else price - atr * 2.5
    )

    # Build context for AI brief
    context = {
        "rsi": round(float(last.get("rsi", 0)), 1) if not pd.isna(last.get("rsi", 0)) else None,
        "atr": round(atr, 4),
        "close_vs_ema50": round(price / float(last.get("ema50", price)) - 1, 4) if not pd.isna(last.get("ema50", float("nan"))) else None,
        "close_vs_ema200": round(price / float(last.get("ema200", price)) - 1, 4) if not pd.isna(last.get("ema200", float("nan"))) else None,
        "vol_z": round(float(last.get("vol_z", 0)), 2) if not pd.isna(last.get("vol_z", 0)) else None,
        "rv_16": round(float(last.get("rv_16", 0)), 5) if not pd.isna(last.get("rv_16", 0)) else None,
    }

    # Generate brief
    alert_payload = {
        "strategy_name": strategy["name"],
        "symbol": sym,
        "side": side,
        "price": price,
        "suggested_entry": price,
        "suggested_sl": suggested_sl,
        "suggested_tp": suggested_tp,
    }
    brief = generate_brief(alert_payload, context)

    # Insert alert + brief
    inserted = sb.table("alerts").insert({
        "strategy_id": strategy["id"],
        "user_id": strategy["user_id"],
        "symbol": sym,
        "side": side,
        "fired_at": bar_time.isoformat(),
        "price": price,
        "suggested_entry": price,
        "suggested_sl": round(suggested_sl, 4),
        "suggested_tp": round(suggested_tp, 4),
        "ai_summary": brief["brief"] if brief else None,
        "ai_confidence": brief["confidence"] if brief else None,
    }).execute()
    alert_id = inserted.data[0]["id"] if inserted.data else None

    if alert_id and brief:
        sb.table("ai_briefs").insert({
            "alert_id": alert_id,
            "brief_text": brief["brief"],
            "confidence": brief["confidence"],
            "model_used": brief["model_used"],
            "cost_usd": brief["cost_usd"],
        }).execute()

    # Update strategy.last_fired_at
    sb.table("strategies").update({"last_fired_at": bar_time.isoformat()}).eq(
        "id", strategy["id"]
    ).execute()

    # Telegram delivery
    profile = sb.table("profiles").select("tg_chat_id").eq(
        "user_id", strategy["user_id"]
    ).maybeSingle().execute()
    chat_id = profile.data.get("tg_chat_id") if profile.data else None
    delivered = []
    if chat_id:
        msg = format_alert_message(alert_payload, strategy["name"])
        if await send_message(chat_id, msg):
            delivered.append("telegram")

    if delivered and alert_id:
        sb.table("alerts").update({"delivered_channels": delivered}).eq(
            "id", alert_id
        ).execute()

    logger.info(
        f"  ✓ FIRED [{strategy['name']}] {side.upper()} {sym} @ ${price:.2f} "
        f"({'+'.join(delivered) if delivered else 'no-delivery'})"
    )
    return True


async def evaluate_all_strategies():
    sb = get_supabase()
    res = sb.table("strategies").select("*").eq("status", "live").execute()
    strategies = res.data or []
    logger.info(f"Evaluating {len(strategies)} live strategies")

    fired = 0
    for strat in strategies:
        try:
            if await evaluate_strategy(sb, strat):
                fired += 1
        except Exception as e:
            logger.error(f"  [{strat.get('name', '?')}] failed: {e}")

    if fired:
        logger.info(f"  → {fired} alert(s) fired this cycle")
    return fired


async def loop_forever(interval_seconds: int = 60):
    while True:
        try:
            await evaluate_all_strategies()
        except KeyboardInterrupt:
            raise
        except Exception as e:
            logger.exception(f"Cycle failed: {e}")
        await asyncio.sleep(interval_seconds)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true", help="Evaluate once and exit")
    parser.add_argument("--interval", type=int, default=60, help="Seconds between cycles")
    args = parser.parse_args()

    if not os.environ.get("SUPABASE_SERVICE_ROLE_KEY"):
        logger.error("SUPABASE_SERVICE_ROLE_KEY not set")
        sys.exit(1)

    if args.once:
        asyncio.run(evaluate_all_strategies())
    else:
        logger.info(f"Live alerts worker started — cycle every {args.interval}s")
        asyncio.run(loop_forever(args.interval))


if __name__ == "__main__":
    main()
