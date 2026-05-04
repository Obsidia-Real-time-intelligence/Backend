"""One-shot backfill — local SQLite + JSON files → Supabase.

Reads:
  data/trading_bot.db        alerts table   (rules confluence)
  data/paper_trades.json     closed_trades  (rules confluence)
  data/ai_paper_trades.json  closed_trades  (ai confluence)
  data/realtime_spike_trades.json           (spike)

Writes (with strategy_id pointing at the system strategies seeded earlier):
  alerts        (rules confluence only — ai/spike never produced alert rows)
  trades_paper  (rules + ai + spike)

Idempotent guard: empties the system strategies' alert and trade rows for
this bot user before re-inserting, so re-runs land in the same state.
"""
from __future__ import annotations

import json
import re
import sqlite3
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
sys.path.insert(0, str(ROOT))

from src.services.supabase_client import get_supabase  # noqa: E402
from src.services import system_strategies as SYS  # noqa: E402

OWNER_ID = "4f0ed219-c4a1-4ad2-b411-437205a7c780"
TRADE_BOT_ROOT = Path("/Users/hamheycto/Documents/trade-bot")
SQLITE_DB = TRADE_BOT_ROOT / "data" / "trading_bot.db"
DATA_DIR = TRADE_BOT_ROOT / "data"

DIRECTION_RE = re.compile(
    r"(?:Direction:</b>\s*|—\s*SOL\s+|—\s*)(BULLISH|BEARISH|NEUTRAL)", re.I
)
PRICE_RE = re.compile(r"Price:\s*</?b>?\s*\$([\d.]+)")


def map_exit_reason(raw: str | None) -> str | None:
    if not raw:
        return None
    r = raw.lower()
    if "stop_loss" in r or r == "sl":
        return "sl"
    if "take_profit" in r or r in ("tp", "tp1", "tp2"):
        return "tp"
    if "flip" in r or "manual" in r:
        return "manual"
    if "time" in r:
        return "time"
    return "manual"


def map_side_from_message(msg: str) -> str | None:
    m = DIRECTION_RE.search(msg)
    if not m:
        return None
    d = m.group(1).upper()
    if d == "BULLISH":
        return "long"
    if d == "BEARISH":
        return "short"
    return None


def map_price_from_message(msg: str) -> float | None:
    m = PRICE_RE.search(msg)
    return float(m.group(1)) if m else None


def backfill_alerts(sb) -> int:
    if not SQLITE_DB.exists():
        print("  no SQLite db — skipping alerts backfill")
        return 0

    sb.table("alerts").delete().eq("strategy_id", SYS.RULES_CONFLUENCE).execute()

    conn = sqlite3.connect(SQLITE_DB)
    rows = conn.execute(
        "select timestamp, tier, confluence_score, message from alerts"
    ).fetchall()
    conn.close()

    payloads = []
    skipped = 0
    for ts, tier, score, msg in rows:
        side = map_side_from_message(msg or "")
        price = map_price_from_message(msg or "")
        if side is None or price is None:
            skipped += 1
            continue
        payloads.append(
            {
                "user_id": OWNER_ID,
                "strategy_id": SYS.RULES_CONFLUENCE,
                "symbol": "SOL/USDT",
                "side": side,
                "fired_at": ts,
                "price": price,
                "ai_confidence": min(int(score or 0), 10),
                "ai_summary": (msg or "")[:1000],
                "delivered_channels": ["telegram"],
            }
        )

    # Insert in batches of 500
    inserted = 0
    for i in range(0, len(payloads), 500):
        chunk = payloads[i : i + 500]
        sb.table("alerts").insert(chunk).execute()
        inserted += len(chunk)

    print(f"  alerts: inserted {inserted}, skipped {skipped} (no direction/price)")
    return inserted


def _load_closed(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return json.loads(path.read_text()).get("closed_trades", [])


def backfill_trades(sb, strategy_id: str, label: str, trades: list[dict]) -> int:
    sb.table("trades_paper").delete().eq("strategy_id", strategy_id).execute()
    payloads = []
    for t in trades:
        side = t.get("side")
        if side not in ("long", "short"):
            continue
        entry = float(t.get("entry_price", 0))
        size = float(t.get("size_sol", 0))
        if entry <= 0 or size <= 0:
            continue
        payloads.append(
            {
                "user_id": OWNER_ID,
                "strategy_id": strategy_id,
                "symbol": "SOL/USDT",
                "side": side,
                "entry_price": entry,
                "qty": size,
                "notional_usd": round(entry * size, 2),
                "exit_price": t.get("exit_price"),
                "pnl_usd": t.get("pnl_usd"),
                "pnl_pct": t.get("pnl_pct"),
                "exit_reason": map_exit_reason(t.get("exit_reason")),
                "opened_at": t.get("entry_time"),
                "closed_at": t.get("exit_time"),
                "is_live": False,
            }
        )

    inserted = 0
    for i in range(0, len(payloads), 500):
        chunk = payloads[i : i + 500]
        sb.table("trades_paper").insert(chunk).execute()
        inserted += len(chunk)
    print(f"  trades [{label}]: inserted {inserted} (of {len(trades)})")
    return inserted


def backfill_spike(sb) -> int:
    """Spike file uses sold_top / bought_bottom format — map to long/short."""
    path = DATA_DIR / "realtime_spike_trades.json"
    if not path.exists():
        print(f"  trades [spike]: file missing — skip")
        return 0
    raw = json.loads(path.read_text())
    if not isinstance(raw, list):
        return 0

    sb.table("trades_paper").delete().eq("strategy_id", SYS.SPIKE).execute()

    payloads = []
    for t in raw:
        direction = t.get("direction")
        if direction == "sold_top":
            # Sold high, bought back lower — this is a short
            side = "short"
            entry = float(t.get("sell_price", 0))
            exit_p = float(t.get("buy_price", 0))
        elif direction == "bought_bottom":
            side = "long"
            entry = float(t.get("buy_price", 0))
            exit_p = float(t.get("sell_price", 0))
        else:
            continue
        size = float(t.get("sol_amount", 0))
        if entry <= 0 or size <= 0:
            continue

        reason_raw = t.get("exit_reason", "")
        payloads.append(
            {
                "user_id": OWNER_ID,
                "strategy_id": SYS.SPIKE,
                "symbol": "SOL/USDT",
                "side": side,
                "entry_price": entry,
                "qty": size,
                "notional_usd": round(entry * size, 2),
                "exit_price": exit_p,
                "pnl_usd": t.get("pnl_usd"),
                "pnl_pct": t.get("pnl_pct"),
                "exit_reason": map_exit_reason(reason_raw),
                "opened_at": t.get("entry_time"),
                "closed_at": t.get("exit_time"),
                "is_live": False,
            }
        )

    inserted = 0
    for i in range(0, len(payloads), 500):
        chunk = payloads[i : i + 500]
        sb.table("trades_paper").insert(chunk).execute()
        inserted += len(chunk)
    print(f"  trades [spike]: inserted {inserted} (of {len(raw)})")
    return inserted


def main() -> None:
    sb = get_supabase()

    print("Backfilling alerts (Rules Confluence)…")
    backfill_alerts(sb)

    print("\nBackfilling closed trades…")
    backfill_trades(
        sb, SYS.RULES_CONFLUENCE, "rules", _load_closed(DATA_DIR / "paper_trades.json")
    )
    backfill_trades(
        sb, SYS.AI_CONFLUENCE, "ai", _load_closed(DATA_DIR / "ai_paper_trades.json")
    )
    backfill_trades(
        sb,
        SYS.MEAN_REVERSION,
        "mr",
        _load_closed(DATA_DIR / "mean_reversion_trades.json"),
    )
    backfill_spike(sb)

    print("\nDone. Final counts:")
    for table in ("alerts", "trades_paper"):
        c = sb.table(table).select("id", count="exact", head=True).execute().count
        print(f"  {table}: {c}")


if __name__ == "__main__":
    main()
