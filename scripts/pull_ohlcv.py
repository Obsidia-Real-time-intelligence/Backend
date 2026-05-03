#!/usr/bin/env python3
"""
pull_ohlcv.py — Production OHLCV data pull for Obsidia backtester.

Fetches the maximum available history (Binance: typically 5+ years for major
pairs) at multiple timeframes and persists to Parquet for fast columnar reads
during backtests. Updates the `ohlcv_meta` row in Supabase so the dashboard
knows what's loaded.

Usage:
    python scripts/pull_ohlcv.py                        # everything
    python scripts/pull_ohlcv.py --symbols SOL/USDT     # one symbol
    python scripts/pull_ohlcv.py --refresh              # incremental update
    python scripts/pull_ohlcv.py --years 2              # only last N years

Layout on disk:
    data/ohlcv/{SYMBOL}/{TF}.parquet
    data/ohlcv/SOL_USDT/15m.parquet
    data/ohlcv/SOL_USDT/1h.parquet
    ...

Designed to be safe to re-run — checks `ohlcv_meta.last_bar_at` and only
fetches bars after that timestamp on incremental runs.
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from pathlib import Path

import ccxt
import pandas as pd
from datetime import datetime, timezone

logger = logging.getLogger("pull_ohlcv")
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data" / "ohlcv"
DATA_DIR.mkdir(parents=True, exist_ok=True)

# ── What to pull ─────────────────────────────────────────────────────────

DEFAULT_SYMBOLS = [
    "SOL/USDT",
    "BTC/USDT",
    "ETH/USDT",
    "JUP/USDT",
    "PYTH/USDT",
]

# Binance bar limits per call: max 1000 candles
TIMEFRAMES = ["15m", "1h", "4h", "1d"]  # skip 1m/5m by default — huge files, niche use
TIMEFRAMES_ALL = ["1m", "5m", "15m", "1h", "4h", "1d"]

# Binance max history per symbol — varies by listing date
BINANCE_LISTING_DATES = {
    "SOL/USDT": datetime(2020, 8, 11, tzinfo=timezone.utc),
    "BTC/USDT": datetime(2017, 8, 17, tzinfo=timezone.utc),
    "ETH/USDT": datetime(2017, 8, 17, tzinfo=timezone.utc),
    "JUP/USDT": datetime(2024, 1, 31, tzinfo=timezone.utc),
    "PYTH/USDT": datetime(2023, 11, 21, tzinfo=timezone.utc),
}


def parquet_path(symbol: str, timeframe: str) -> Path:
    safe = symbol.replace("/", "_")
    d = DATA_DIR / safe
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{timeframe}.parquet"


def load_existing(symbol: str, timeframe: str) -> pd.DataFrame:
    p = parquet_path(symbol, timeframe)
    if p.exists():
        df = pd.read_parquet(p)
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
        return df
    return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "volume"])


def fetch_range(
    ex: ccxt.binance,
    symbol: str,
    timeframe: str,
    since_ms: int,
    until_ms: int | None = None,
) -> pd.DataFrame:
    """Fetch bars from `since_ms` forward in 1000-bar batches."""
    rows: list[list] = []
    cursor = since_ms
    end = until_ms or int(time.time() * 1000)

    while cursor < end:
        try:
            batch = ex.fetch_ohlcv(symbol, timeframe, since=cursor, limit=1000)
        except ccxt.BaseError as e:
            logger.warning(f"  [{symbol} {timeframe}] {e} — backing off 5s")
            time.sleep(5)
            continue

        if not batch:
            break
        rows.extend(batch)
        last = batch[-1][0]
        if last <= cursor:  # safety — never go backwards
            break
        cursor = last + 1
        if len(batch) < 1000:
            break
        # Be polite to Binance
        time.sleep(0.05)

    if not rows:
        return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "volume"])

    df = pd.DataFrame(rows, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    return df


def pull(symbol: str, timeframe: str, years: int | None, refresh: bool) -> dict:
    """Pull (or incrementally extend) OHLCV for one symbol/timeframe."""
    ex = ccxt.binance({"enableRateLimit": True, "timeout": 30000})

    existing = load_existing(symbol, timeframe)
    listing = BINANCE_LISTING_DATES.get(symbol, datetime(2017, 1, 1, tzinfo=timezone.utc))

    # Determine `since_ms`
    if refresh and not existing.empty:
        since = existing["timestamp"].max() + pd.Timedelta(seconds=1)
        logger.info(f"  [{symbol} {timeframe}] refresh from {since}")
    else:
        if years is not None:
            since = datetime.now(timezone.utc) - pd.Timedelta(days=365 * years)
            since = max(since, listing)
        else:
            since = listing
        logger.info(f"  [{symbol} {timeframe}] full pull from {since}")

    since_ms = int(since.timestamp() * 1000)

    new_df = fetch_range(ex, symbol, timeframe, since_ms)
    if new_df.empty:
        logger.info(f"  [{symbol} {timeframe}] no new bars")
        return {
            "symbol": symbol,
            "timeframe": timeframe,
            "new_bars": 0,
            "total_bars": len(existing),
            "first_bar": existing["timestamp"].min().isoformat() if not existing.empty else None,
            "last_bar": existing["timestamp"].max().isoformat() if not existing.empty else None,
        }

    combined = (
        pd.concat([existing, new_df])
        .drop_duplicates(subset=["timestamp"])
        .sort_values("timestamp")
        .reset_index(drop=True)
    )

    p = parquet_path(symbol, timeframe)
    combined.to_parquet(p, index=False, compression="snappy")
    bytes_ = p.stat().st_size
    logger.info(
        f"  [{symbol} {timeframe}] +{len(new_df)} new · total={len(combined)} bars "
        f"({bytes_ / 1024:.1f} KB) → {p.name}"
    )

    return {
        "symbol": symbol,
        "timeframe": timeframe,
        "new_bars": len(new_df),
        "total_bars": len(combined),
        "first_bar": combined["timestamp"].min().isoformat(),
        "last_bar": combined["timestamp"].max().isoformat(),
        "bytes": bytes_,
    }


def update_supabase_meta(results: list[dict]) -> None:
    """Upsert ohlcv_meta rows so the dashboard sees what's available."""
    url = os.environ.get("SUPABASE_URL") or os.environ.get("NEXT_PUBLIC_SUPABASE_URL")
    # SERVICE ROLE key needed to write — ANON has SELECT only on public tables
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
    if not url or not key:
        logger.warning(
            "  Supabase URL or SERVICE_ROLE_KEY not set — skipping ohlcv_meta upsert. "
            "Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY in .env to enable."
        )
        return

    try:
        from supabase import create_client  # type: ignore
    except ImportError:
        logger.warning(
            "  `supabase` python package not installed. Install with: "
            "pip install supabase  (skipping meta upsert)"
        )
        return

    sb = create_client(url, key)
    for r in results:
        if r.get("first_bar") is None:
            continue
        sb.table("ohlcv_meta").upsert(
            {
                "symbol": r["symbol"],
                "timeframe": r["timeframe"],
                "first_bar_at": r["first_bar"],
                "last_bar_at": r["last_bar"],
                "bar_count": r["total_bars"],
                "last_synced_at": datetime.now(timezone.utc).isoformat(),
            },
            on_conflict="symbol,timeframe",
        ).execute()
    logger.info(f"  Updated ohlcv_meta for {len(results)} (symbol, tf) pairs")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbols", nargs="*", default=DEFAULT_SYMBOLS,
                        help="Symbols to pull (e.g. SOL/USDT BTC/USDT)")
    parser.add_argument("--timeframes", nargs="*", default=TIMEFRAMES,
                        choices=TIMEFRAMES_ALL,
                        help="Timeframes to pull")
    parser.add_argument("--all-tfs", action="store_true",
                        help="Include 1m and 5m (large files)")
    parser.add_argument("--years", type=int, default=None,
                        help="How many years of history to fetch (default: max available)")
    parser.add_argument("--refresh", action="store_true",
                        help="Incremental update — only fetch bars newer than last pulled")
    args = parser.parse_args()

    timeframes = TIMEFRAMES_ALL if args.all_tfs else args.timeframes

    logger.info(
        f"Starting OHLCV pull — {len(args.symbols)} symbols × {len(timeframes)} timeframes"
    )
    logger.info(f"  Symbols: {', '.join(args.symbols)}")
    logger.info(f"  Timeframes: {', '.join(timeframes)}")
    logger.info(f"  Mode: {'refresh' if args.refresh else 'full'}")
    logger.info(f"  Years: {'max' if args.years is None else args.years}")

    started = time.time()
    results: list[dict] = []

    for symbol in args.symbols:
        for tf in timeframes:
            try:
                r = pull(symbol, tf, args.years, args.refresh)
                results.append(r)
            except Exception as e:
                logger.error(f"  [{symbol} {tf}] FAILED: {e}")

    elapsed = time.time() - started
    total_bars = sum(r.get("total_bars", 0) for r in results)
    new_bars = sum(r.get("new_bars", 0) for r in results)
    total_bytes = sum(r.get("bytes", 0) for r in results)
    logger.info(
        f"\nDONE in {elapsed:.0f}s. "
        f"{new_bars:,} new bars, {total_bars:,} total, "
        f"{total_bytes / 1024 / 1024:.1f} MB on disk"
    )

    update_supabase_meta(results)

    return 0


if __name__ == "__main__":
    sys.exit(main())
