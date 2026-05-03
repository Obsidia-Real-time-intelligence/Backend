"""OHLCV reader — loads bars from Parquet files for backtester / live worker.

Falls back to legacy CSV cache (data/ohlcv_cache/*.csv) if Parquet not present —
this keeps existing 24mo SOL data working until the full pull finishes.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

import pandas as pd

logger = logging.getLogger("ohlcv")

BASE_DIR = Path(__file__).resolve().parent.parent.parent
PARQUET_DIR = BASE_DIR / "data" / "ohlcv"
LEGACY_CSV_DIR = BASE_DIR / "data" / "ohlcv_cache"


def load_bars(
    symbol: str,
    timeframe: str,
    months: int | None = None,
) -> pd.DataFrame:
    """Load OHLCV bars for a symbol+timeframe.

    Resolution order:
      1. Parquet at data/ohlcv/{SYMBOL}/{TF}.parquet  (preferred)
      2. CSV at data/ohlcv_cache/{SYMBOL}_{TF}_{MONTHS}m.csv  (legacy fallback)

    If `months` given, returns only the most recent N months of bars.
    """
    safe = symbol.replace("/", "_")
    pq = PARQUET_DIR / safe / f"{timeframe}.parquet"

    if pq.exists():
        df = pd.read_parquet(pq)
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    else:
        # Legacy CSV fallback
        csv_months = months or 24
        csv = LEGACY_CSV_DIR / f"{safe}_{timeframe}_{csv_months}m.csv"
        if not csv.exists():
            # Try any months we have
            for m in (24, 12, 6):
                alt = LEGACY_CSV_DIR / f"{safe}_{timeframe}_{m}m.csv"
                if alt.exists():
                    csv = alt
                    break
            else:
                raise FileNotFoundError(
                    f"No OHLCV data for {symbol} {timeframe}. "
                    f"Run: python scripts/pull_ohlcv.py --symbols {symbol}"
                )
        df = pd.read_csv(csv)
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)

    df = df.sort_values("timestamp").reset_index(drop=True)

    if months is not None:
        cutoff = df["timestamp"].max() - pd.Timedelta(days=30 * months)
        df = df[df["timestamp"] >= cutoff].reset_index(drop=True)

    return df


def list_available() -> list[dict]:
    """List all (symbol, timeframe, bar_count, range) tuples available locally."""
    out = []
    if PARQUET_DIR.exists():
        for sym_dir in PARQUET_DIR.iterdir():
            if not sym_dir.is_dir():
                continue
            for pq in sym_dir.glob("*.parquet"):
                df = pd.read_parquet(pq, columns=["timestamp"])
                out.append(
                    {
                        "symbol": sym_dir.name.replace("_", "/"),
                        "timeframe": pq.stem,
                        "bars": len(df),
                        "first": df["timestamp"].min(),
                        "last": df["timestamp"].max(),
                        "source": "parquet",
                    }
                )
    if LEGACY_CSV_DIR.exists():
        for csv in LEGACY_CSV_DIR.glob("*.csv"):
            parts = csv.stem.split("_")
            if len(parts) < 4:
                continue
            symbol = f"{parts[0]}/{parts[1]}"
            tf = parts[2]
            out.append(
                {
                    "symbol": symbol,
                    "timeframe": tf,
                    "bars": None,
                    "first": None,
                    "last": None,
                    "source": "csv",
                }
            )
    return out
