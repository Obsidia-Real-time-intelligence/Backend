"""Strategy DSL executor — turns a JSON strategy spec into a backtest result.

Input shape (matches docs/IMPLEMENTATION.md and web/src/lib/types.ts):

    {
      "name": "...",
      "symbol": "SOL/USDT",
      "timeframe": "15m",
      "entry": {
        "side": "long",
        "conditions": [{"type": "bar_return", "operator": "<=", "value": -0.02}, ...]
      },
      "exit": {
        "type": "time_or_target",
        "max_hold_bars": 4,
        "stop_loss_pct": 0.015,    // optional
        "take_profit_pct": 0.025,  // optional
      },
      "sizing": {"type": "fixed_notional", "notional_usd": 8500, "leverage": 1.0},
      "fees": {"venue": "jupiter_perps", "fee_per_fill_pct": 0.07, "slippage_pct": 0.05},
      "filters": {"vol_z_min": 1.0}      // optional — pre-filter on bar
    }

Output:

    {
      "trades": int, "wins": int, "losses": int, "win_rate": float,
      "total_pnl_pct": float, "max_drawdown_pct": float, "profit_factor": float,
      "sharpe": float, "avg_win_pct": float, "avg_loss_pct": float,
      "longest_losing_streak": int, "avg_hold_bars": float,
      "equity_curve": [{"t": iso, "equity": float}, ...],
      "trade_ledger": [{"side", "entry_time", "exit_time", "entry_price",
                        "exit_price", "pnl_pct", "pnl_usd", "exit_reason"}, ...]
    }

Real-fee, no-lookahead, next-bar entry, intra-bar SL/TP. The same execution
contract used by backtester_v2.py.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

import numpy as np
import pandas as pd

from src.services.ohlcv_reader import load_bars

# ── DSL types ────────────────────────────────────────────────────────────


@dataclass
class Condition:
    type: str
    operator: str
    value: float
    lookback: int | None = None


def parse_conditions(raw: list[dict]) -> list[Condition]:
    return [
        Condition(
            type=c["type"],
            operator=c["operator"],
            value=float(c["value"]),
            lookback=c.get("lookback"),
        )
        for c in raw
    ]


# ── Indicator pre-compute ────────────────────────────────────────────────


def precompute(df: pd.DataFrame) -> pd.DataFrame:
    """Add common columns referenced by the DSL."""
    out = df.copy()
    out["bar_return"] = out["close"] / out["open"] - 1.0
    out["ret_1"] = out["close"].pct_change()
    # RSI
    delta = out["close"].diff()
    up = delta.clip(lower=0).rolling(14).mean()
    dn = (-delta.clip(upper=0)).rolling(14).mean()
    rs = up / dn
    out["rsi"] = 100 - 100 / (1 + rs)
    # Bollinger
    n = 20
    mid = out["close"].rolling(n).mean()
    sd = out["close"].rolling(n).std()
    out["bb_mid"] = mid
    out["bb_upper"] = mid + 2 * sd
    out["bb_lower"] = mid - 2 * sd
    # EMA
    out["ema50"] = out["close"].ewm(span=50, adjust=False).mean()
    out["ema200"] = out["close"].ewm(span=200, adjust=False).mean()
    # ATR
    h, l, c = out["high"], out["low"], out["close"]
    tr = pd.concat(
        [(h - l), (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1
    ).max(axis=1)
    out["atr"] = tr.rolling(14).mean()
    # Cumulative returns over lookback
    for n in (3, 6, 12):
        out[f"cumul_return_{n}"] = out["close"] / out["close"].shift(n) - 1
    # Volume z-score
    out["vol_z"] = (
        out["volume"] - out["volume"].rolling(96).mean()
    ) / out["volume"].rolling(96).std()
    # Realized vol
    out["rv_16"] = out["ret_1"].rolling(16).std()
    return out


def evaluate_condition(c: Condition, row: pd.Series, df: pd.DataFrame, i: int) -> bool:
    if c.type == "bar_return":
        v = row.get("bar_return", float("nan"))
    elif c.type == "cumul_return":
        n = c.lookback or 3
        col = f"cumul_return_{n}" if n in (3, 6, 12) else None
        if col is None:
            v = df["close"].iloc[i] / df["close"].iloc[i - n] - 1 if i >= n else float("nan")
        else:
            v = row[col]
    elif c.type == "rsi":
        v = row.get("rsi", float("nan"))
    elif c.type == "bb_position":
        v = (row["close"] - row["bb_mid"]) / (row["bb_upper"] - row["bb_mid"])
    elif c.type == "ema_position":
        v = (row["close"] - row["ema50"]) / row["ema50"]
    elif c.type == "volume_z":
        v = row.get("vol_z", float("nan"))
    elif c.type == "sr_proximity":
        return True  # TODO: integrate sr_zones table for live check
    elif c.type == "divergence":
        return False  # TODO
    else:
        return False

    if pd.isna(v):
        return False
    op = c.operator
    if op == ">":   return v > c.value
    if op == ">=":  return v >= c.value
    if op == "<":   return v < c.value
    if op == "<=":  return v <= c.value
    if op == "==":  return v == c.value
    return False


# ── Backtest engine ──────────────────────────────────────────────────────


WARMUP = 100


def run_backtest(dsl: dict, max_months: int | None = None) -> dict:
    """Execute a strategy DSL against historical bars. Returns result dict."""
    symbol = dsl["symbol"]
    timeframe = dsl["timeframe"]
    df = load_bars(symbol, timeframe, months=max_months)
    df = precompute(df)

    side = dsl["entry"]["side"]
    conditions = parse_conditions(dsl["entry"]["conditions"])

    exit_cfg = dsl.get("exit", {})
    max_hold = int(exit_cfg.get("max_hold_bars", 4))
    sl_pct = exit_cfg.get("stop_loss_pct")
    tp_pct = exit_cfg.get("take_profit_pct")

    sizing = dsl.get("sizing", {})
    sizing_type = sizing.get("type", "fixed_notional")
    notional_usd = float(sizing.get("notional_usd", 8500))
    leverage = float(sizing.get("leverage", 1.0))

    fees = dsl.get("fees", {})
    fee_per_fill = float(fees.get("fee_per_fill_pct", 0.07)) / 100
    slippage = float(fees.get("slippage_pct", 0.05)) / 100

    filters = dsl.get("filters", {})
    vol_z_min = filters.get("vol_z_min")
    rv_quantile_min = filters.get("rv_quantile_min")
    rv_threshold = (
        df["rv_16"].quantile(rv_quantile_min) if rv_quantile_min is not None else None
    )

    eq = notional_usd
    eq_curve = [{"t": df["timestamp"].iloc[WARMUP].isoformat(), "equity": eq}]
    trades: list[dict] = []
    pos: dict | None = None

    for i in range(WARMUP, len(df) - 1):
        row = df.iloc[i]
        nxt_open = float(df["open"].iloc[i + 1])
        h = float(df["high"].iloc[i])
        l = float(df["low"].iloc[i])

        # ── Manage open position
        if pos is not None:
            ep = None
            reason = None
            held = i - pos["bar"]
            if pos["side"] == "long":
                if sl_pct and l <= pos["sl"]:
                    ep, reason = pos["sl"], "sl"
                elif tp_pct and h >= pos["tp"]:
                    ep, reason = pos["tp"], "tp"
                elif held >= max_hold:
                    ep, reason = float(df["close"].iloc[i]), "time"
            else:
                if sl_pct and h >= pos["sl"]:
                    ep, reason = pos["sl"], "sl"
                elif tp_pct and l <= pos["tp"]:
                    ep, reason = pos["tp"], "tp"
                elif held >= max_hold:
                    ep, reason = float(df["close"].iloc[i]), "time"

            if ep is not None:
                if pos["side"] == "long":
                    fill = ep * (1 - slippage)
                    pnl_pct = (fill - pos["entry"]) / pos["entry"]
                else:
                    fill = ep * (1 + slippage)
                    pnl_pct = (pos["entry"] - fill) / pos["entry"]
                pnl_pct -= fee_per_fill
                pnl_usd = pos["size"] * pnl_pct * leverage
                eq += pnl_usd
                eq_curve.append({"t": df["timestamp"].iloc[i].isoformat(), "equity": round(eq, 2)})
                trades.append(
                    {
                        "side": pos["side"],
                        "entry_time": pos["entry_time"],
                        "exit_time": df["timestamp"].iloc[i].isoformat(),
                        "entry_price": round(pos["entry"], 4),
                        "exit_price": round(fill, 4),
                        "pnl_pct": round(pnl_pct * 100, 4),
                        "pnl_usd": round(pnl_usd, 2),
                        "exit_reason": reason,
                    }
                )
                pos = None

        # ── Look for new entry
        if pos is None:
            # Apply filters
            if vol_z_min is not None and (pd.isna(row.get("vol_z")) or row["vol_z"] < vol_z_min):
                continue
            if rv_threshold is not None and (
                pd.isna(row.get("rv_16")) or row["rv_16"] < rv_threshold
            ):
                continue

            # All conditions must be true
            ok = all(evaluate_condition(c, row, df, i) for c in conditions)
            if not ok:
                continue

            entry_fill = nxt_open * (1 + slippage if side == "long" else 1 - slippage)
            sl = entry_fill * (1 - sl_pct if side == "long" else 1 + sl_pct) if sl_pct else None
            tp = entry_fill * (1 + tp_pct if side == "long" else 1 - tp_pct) if tp_pct else None
            size_usd = notional_usd  # fixed notional default
            if sizing_type == "fixed_pct":
                pct = float(sizing.get("pct", 1.0))
                size_usd = eq * pct
            eq -= size_usd * fee_per_fill * leverage  # entry fee
            pos = {
                "side": side,
                "entry": entry_fill,
                "sl": sl,
                "tp": tp,
                "size": size_usd,
                "bar": i + 1,
                "entry_time": df["timestamp"].iloc[i + 1].isoformat(),
            }

    return _summarize(trades, eq_curve, timeframe, notional_usd, eq)


def _summarize(trades, eq_curve, timeframe, starting_eq, ending_eq) -> dict:
    if not trades:
        return {
            "trades": 0,
            "wins": 0,
            "losses": 0,
            "win_rate": 0.0,
            "total_pnl_pct": 0.0,
            "max_drawdown_pct": 0.0,
            "profit_factor": 0.0,
            "sharpe": 0.0,
            "avg_win_pct": 0.0,
            "avg_loss_pct": 0.0,
            "longest_losing_streak": 0,
            "avg_hold_bars": 0.0,
            "equity_curve": eq_curve,
            "trade_ledger": [],
        }

    pnl_pcts = [t["pnl_pct"] for t in trades]
    wins = [p for p in pnl_pcts if p > 0]
    losses = [p for p in pnl_pcts if p <= 0]
    pnl_usds = [t["pnl_usd"] for t in trades]

    eqs = [pt["equity"] for pt in eq_curve]
    peak = eqs[0]
    mdd = 0.0
    for v in eqs:
        peak = max(peak, v)
        if peak > 0:
            mdd = max(mdd, (peak - v) / peak * 100)

    gross_profit = sum(p for p in pnl_usds if p > 0)
    gross_loss = abs(sum(p for p in pnl_usds if p < 0))
    pf = gross_profit / gross_loss if gross_loss > 0 else 999.0

    # Per-trade returns from the equity curve (one point appended per closed trade).
    rets = []
    for k in range(1, len(eqs)):
        if eqs[k - 1] > 0:
            rets.append((eqs[k] - eqs[k - 1]) / eqs[k - 1])

    # Sharpe — annualize using the actual trade frequency, not bar frequency.
    # rets[] is one return per trade, so the right factor is √(trades_per_year).
    sharpe = 0.0
    if rets and np.std(rets) > 0 and len(eq_curve) >= 2:
        try:
            from datetime import datetime
            t0 = datetime.fromisoformat(str(eq_curve[0]["t"]).replace("Z", "+00:00"))
            t1 = datetime.fromisoformat(str(eq_curve[-1]["t"]).replace("Z", "+00:00"))
            years = max((t1 - t0).total_seconds() / (365.25 * 86400), 1e-6)
            trades_per_year = len(rets) / years
            sharpe = (np.mean(rets) / np.std(rets)) * math.sqrt(trades_per_year)
        except Exception:
            # Fall back to √N annualization (assumes the run spans 1 year)
            sharpe = (np.mean(rets) / np.std(rets)) * math.sqrt(len(rets))

    longest = cur = 0
    for p in pnl_pcts:
        if p <= 0:
            cur += 1
            longest = max(longest, cur)
        else:
            cur = 0

    return {
        "trades": len(trades),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": round(len(wins) / len(trades) * 100, 2),
        "total_pnl_pct": round((ending_eq - starting_eq) / starting_eq * 100, 3),
        "max_drawdown_pct": round(mdd, 2),
        "profit_factor": round(pf, 2),
        "sharpe": round(float(sharpe), 3),
        "avg_win_pct": round(float(np.mean(wins)), 3) if wins else 0.0,
        "avg_loss_pct": round(float(np.mean(losses)), 3) if losses else 0.0,
        "longest_losing_streak": longest,
        "avg_hold_bars": round(
            np.mean([
                trades[i]["entry_time"] != trades[i]["exit_time"]  # placeholder
                for i in range(len(trades))
            ]) if trades else 0,
            1,
        ),
        "equity_curve": eq_curve,
        "trade_ledger": trades,
    }
