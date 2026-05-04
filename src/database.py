from __future__ import annotations
import re
import sqlite3
import json
from datetime import datetime
from pathlib import Path

from src.services import persistence

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "trading_bot.db"

_DIRECTION_RE = re.compile(
    r"(?:Direction:</b>\s*|—\s*SOL\s+|—\s*)(BULLISH|BEARISH|NEUTRAL)", re.I
)
_PRICE_RE = re.compile(r"Price:\s*</?b>?\s*\$([\d.]+)")


def get_connection() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    conn = get_connection()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS price_data (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            symbol TEXT NOT NULL,
            open REAL, high REAL, low REAL, close REAL, volume REAL,
            timeframe TEXT DEFAULT '1m'
        );

        CREATE TABLE IF NOT EXISTS signals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            signal_type TEXT NOT NULL,
            symbol TEXT NOT NULL,
            value REAL,
            details TEXT,
            score INTEGER DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS alerts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            tier TEXT NOT NULL,
            confluence_score INTEGER,
            message TEXT NOT NULL,
            signals_summary TEXT,
            delivered INTEGER DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS trades_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            symbol TEXT NOT NULL,
            side TEXT NOT NULL,
            reason TEXT,
            confluence_score INTEGER,
            price REAL
        );

        CREATE INDEX IF NOT EXISTS idx_price_ts ON price_data(timestamp, symbol);
        CREATE INDEX IF NOT EXISTS idx_signals_ts ON signals(timestamp, signal_type);
        CREATE INDEX IF NOT EXISTS idx_alerts_ts ON alerts(timestamp);
    """)
    conn.commit()
    conn.close()


def insert_price(symbol: str, ohlcv: dict, timeframe: str = "1m"):
    conn = get_connection()
    conn.execute(
        "INSERT INTO price_data (timestamp, symbol, open, high, low, close, volume, timeframe) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (datetime.utcnow().isoformat(), symbol, ohlcv["open"], ohlcv["high"], ohlcv["low"], ohlcv["close"], ohlcv["volume"], timeframe),
    )
    conn.commit()
    conn.close()


def insert_signal(signal_type: str, symbol: str, value: float, details: dict | None = None, score: int = 0):
    conn = get_connection()
    conn.execute(
        "INSERT INTO signals (timestamp, signal_type, symbol, value, details, score) VALUES (?, ?, ?, ?, ?, ?)",
        (datetime.utcnow().isoformat(), signal_type, symbol, value, json.dumps(details) if details else None, score),
    )
    conn.commit()
    conn.close()


def insert_alert(tier: str, confluence_score: int, message: str, signals_summary: dict | None = None) -> int | None:
    """Persist an alert to Supabase. Returns the new alert id or None.

    Local SQLite alerts table is no longer written — Supabase is canonical.
    """
    side = None
    price = None
    if (m := _DIRECTION_RE.search(message or "")):
        d = m.group(1).upper()
        side = "long" if d == "BULLISH" else "short" if d == "BEARISH" else None
    if (m := _PRICE_RE.search(message or "")):
        try:
            price = float(m.group(1))
        except ValueError:
            price = None
    if not side or not price:
        return None

    return persistence.record_alert(
        strategy_key="rules",
        side=side,
        price=price,
        ai_summary=message,
        ai_confidence=confluence_score,
        delivered_channels=["telegram"],
    )


def mark_alert_delivered(alert_id):
    """No-op — alerts now live in Supabase (delivered_channels[] handles this)."""
    return


def get_recent_alerts(limit: int = 50) -> list[dict]:
    """Read recent alerts from Supabase (no local cache)."""
    try:
        sb = persistence.get_supabase() if hasattr(persistence, "get_supabase") else None
        if sb is None:
            from src.services.supabase_client import get_supabase
            sb = get_supabase()
        res = (
            sb.table("alerts")
            .select("*")
            .order("fired_at", desc=True)
            .limit(limit)
            .execute()
        )
        return res.data or []
    except Exception:
        return []


def get_recent_signals(limit: int = 100) -> list[dict]:
    conn = get_connection()
    rows = conn.execute("SELECT * FROM signals ORDER BY timestamp DESC LIMIT ?", (limit,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_recent_prices(symbol: str, timeframe: str = "4h", limit: int = 200) -> list[dict]:
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM price_data WHERE symbol = ? AND timeframe = ? ORDER BY timestamp DESC LIMIT ?",
        (symbol, timeframe, limit),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]
