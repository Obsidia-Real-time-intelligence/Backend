"""Push the locally-computed S/R levels (data/sr_levels.json) into Supabase
so the dashboard's S/R panel renders. Idempotent — wipes existing rows for
the symbol before inserting fresh.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
sys.path.insert(0, str(ROOT))

from src.services.supabase_client import get_supabase  # noqa: E402

TRADE_BOT_ROOT = Path("/Users/hamheycto/Documents/trade-bot")
SR_FILE = TRADE_BOT_ROOT / "data" / "sr_levels.json"
SYMBOL = "SOL/USDT"


def main() -> None:
    if not SR_FILE.exists():
        print(f"missing {SR_FILE}")
        return

    sb = get_supabase()
    sb.table("sr_zones").delete().eq("symbol", SYMBOL).execute()

    raw = json.loads(SR_FILE.read_text())
    payloads = []
    for tf, levels in raw.get("timeframes", {}).items():
        if not isinstance(levels, list):
            continue
        for lvl in levels:
            payloads.append(
                {
                    "symbol": SYMBOL,
                    "timeframe": tf,
                    "kind": lvl["kind"],
                    "center": lvl["center"],
                    "low": lvl["low"],
                    "high": lvl["high"],
                    "touches": int(lvl.get("touches") or 1),
                    "score": float(lvl.get("score") or 0),
                }
            )

    inserted = 0
    for i in range(0, len(payloads), 500):
        chunk = payloads[i : i + 500]
        sb.table("sr_zones").insert(chunk).execute()
        inserted += len(chunk)
    print(f"inserted {inserted} sr_zones across timeframes")


if __name__ == "__main__":
    main()
