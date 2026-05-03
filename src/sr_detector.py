"""Automatic Support/Resistance detection across timeframes.

Method: pivot detection → zone clustering → touch-count scoring.

Outputs:
    data/sr_levels.json   ranked S/R zones per timeframe
    data/sr_chart_<tf>.png  visual chart with zones drawn

Run:
    python -m src.sr_detector                     # historical sweep on cached CSVs
    python -m src.sr_detector --live              # poll Binance, refresh every 5min
    python -m src.sr_detector --tf 15m            # single timeframe

For live mode, runs forever; intended to be launched as a daemon.
"""
from __future__ import annotations

import argparse
import json
import logging
import time
from dataclasses import dataclass, asdict
from pathlib import Path

import numpy as np
import pandas as pd

logger = logging.getLogger("sr_detector")
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
CACHE_DIR = DATA_DIR / "ohlcv_cache"

# Per-timeframe pivot strength and clustering tolerance
TF_PARAMS = {
    "15m": {"pivot_n": 10, "tol_pct": 0.30, "min_touches": 2, "lookback_bars": 4000},
    "1h":  {"pivot_n": 8,  "tol_pct": 0.50, "min_touches": 2, "lookback_bars": 2000},
    "4h":  {"pivot_n": 6,  "tol_pct": 0.80, "min_touches": 2, "lookback_bars": 1000},
    "1d":  {"pivot_n": 4,  "tol_pct": 1.50, "min_touches": 2, "lookback_bars": 400},
}


@dataclass
class SRZone:
    timeframe: str
    kind: str           # "support" | "resistance"
    center: float
    low: float
    high: float
    touches: int
    last_touch_bar: int
    last_touch_time: str
    age_bars: int
    score: float


# ── Pivots ─────────────────────────────────────────────────────────────────

def find_pivots(df: pd.DataFrame, n: int) -> tuple[list[tuple[int, float]], list[tuple[int, float]]]:
    """Return (pivot_highs, pivot_lows) where each is list of (bar_idx, price).

    A pivot high is a bar whose high is the max of a 2n+1 window centered on it.
    """
    highs, lows = [], []
    h, l = df["high"].values, df["low"].values
    for i in range(n, len(df) - n):
        if h[i] == max(h[i - n: i + n + 1]):
            highs.append((i, float(h[i])))
        if l[i] == min(l[i - n: i + n + 1]):
            lows.append((i, float(l[i])))
    return highs, lows


# ── Clustering ─────────────────────────────────────────────────────────────

def cluster(pivots: list[tuple[int, float]], tol_pct: float) -> list[dict]:
    """Greedy 1-d cluster pivots within tol_pct of each other into zones.

    Returns list of {center, low, high, touches, last_bar}.
    """
    if not pivots:
        return []
    by_price = sorted(pivots, key=lambda p: p[1])
    clusters = [{"prices": [by_price[0][1]], "bars": [by_price[0][0]]}]
    for bar, price in by_price[1:]:
        cur = clusters[-1]
        center = float(np.mean(cur["prices"]))
        if abs(price - center) / center * 100 <= tol_pct:
            cur["prices"].append(price)
            cur["bars"].append(bar)
        else:
            clusters.append({"prices": [price], "bars": [bar]})

    zones = []
    for c in clusters:
        zones.append({
            "center": float(np.mean(c["prices"])),
            "low": float(min(c["prices"])),
            "high": float(max(c["prices"])),
            "touches": len(c["prices"]),
            "last_bar": int(max(c["bars"])),
        })
    return zones


# ── Scoring ────────────────────────────────────────────────────────────────

def score_zone(zone: dict, n_bars: int) -> float:
    """Higher = stronger zone. Combines touches, recency, and zone tightness."""
    age = n_bars - 1 - zone["last_bar"]
    recency = max(0.0, 1.0 - age / n_bars)             # 1 if just touched, → 0 over data span
    width = (zone["high"] - zone["low"]) / zone["center"] * 100  # %
    tightness = 1.0 / (1.0 + width)                    # tighter zone = higher
    return zone["touches"] * (0.5 + 0.3 * recency + 0.2 * tightness)


# ── Build zones for one timeframe ──────────────────────────────────────────

def detect_sr(df: pd.DataFrame, tf: str) -> list[SRZone]:
    p = TF_PARAMS[tf]
    df = df.tail(p["lookback_bars"]).reset_index(drop=True)
    highs, lows = find_pivots(df, p["pivot_n"])

    res_clusters = cluster(highs, p["tol_pct"])
    sup_clusters = cluster(lows, p["tol_pct"])

    n = len(df)
    zones: list[SRZone] = []
    for c in res_clusters:
        if c["touches"] < p["min_touches"]:
            continue
        zones.append(SRZone(
            timeframe=tf, kind="resistance",
            center=round(c["center"], 4),
            low=round(c["low"], 4),
            high=round(c["high"], 4),
            touches=c["touches"],
            last_touch_bar=c["last_bar"],
            last_touch_time=str(df["timestamp"].iloc[c["last_bar"]]),
            age_bars=n - 1 - c["last_bar"],
            score=round(score_zone(c, n), 3),
        ))
    for c in sup_clusters:
        if c["touches"] < p["min_touches"]:
            continue
        zones.append(SRZone(
            timeframe=tf, kind="support",
            center=round(c["center"], 4),
            low=round(c["low"], 4),
            high=round(c["high"], 4),
            touches=c["touches"],
            last_touch_bar=c["last_bar"],
            last_touch_time=str(df["timestamp"].iloc[c["last_bar"]]),
            age_bars=n - 1 - c["last_bar"],
            score=round(score_zone(c, n), 3),
        ))
    zones.sort(key=lambda z: (-z.score, z.center))
    return zones


# ── Data loading ───────────────────────────────────────────────────────────

def load_csv(symbol: str, tf: str, months: int = 24) -> pd.DataFrame:
    path = CACHE_DIR / f"{symbol.replace('/', '_')}_{tf}_{months}m.csv"
    if not path.exists():
        # try resampling from 15m if higher TF missing
        path15 = CACHE_DIR / f"{symbol.replace('/', '_')}_15m_{months}m.csv"
        if not path15.exists():
            raise FileNotFoundError(f"No data for {tf} and no 15m to resample from at {path15}")
        df = pd.read_csv(path15)
        df["timestamp"] = pd.to_datetime(df["timestamp"])
        return resample(df, tf)
    df = pd.read_csv(path)
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    return df


def resample(df15: pd.DataFrame, tf: str) -> pd.DataFrame:
    rule = {"15m": "15min", "1h": "1h", "4h": "4h", "1d": "1D"}[tf]
    s = df15.set_index("timestamp")
    out = pd.DataFrame({
        "open": s["open"].resample(rule).first(),
        "high": s["high"].resample(rule).max(),
        "low": s["low"].resample(rule).min(),
        "close": s["close"].resample(rule).last(),
        "volume": s["volume"].resample(rule).sum(),
    }).dropna().reset_index()
    return out


def fetch_live(symbol: str, tf: str, limit: int = 1000) -> pd.DataFrame:
    """Pull fresh OHLCV from Binance for live mode."""
    import ccxt
    ex = ccxt.binance({"enableRateLimit": True})
    candles = ex.fetch_ohlcv(symbol, tf, limit=limit)
    df = pd.DataFrame(candles, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms")
    return df


# ── Plotting ───────────────────────────────────────────────────────────────

def plot_chart(df: pd.DataFrame, zones: list[SRZone], tf: str, out_path: Path,
               max_zones_per_side: int = 5):
    import matplotlib.pyplot as plt
    df = df.tail(min(len(df), 600)).reset_index(drop=True)
    fig, ax = plt.subplots(figsize=(14, 7))
    ax.plot(df["timestamp"], df["close"], color="#1f2937", lw=0.8)
    ax.fill_between(df["timestamp"], df["low"], df["high"], color="#1f2937", alpha=0.08)

    # Show only top zones to avoid clutter
    res = [z for z in zones if z.kind == "resistance"][:max_zones_per_side]
    sup = [z for z in zones if z.kind == "support"][:max_zones_per_side]

    for z in res:
        ax.axhspan(z.low, z.high, color="#ef4444", alpha=0.18, zorder=1)
        ax.axhline(z.center, color="#dc2626", ls="--", lw=0.7)
        ax.text(df["timestamp"].iloc[-1], z.center,
                f"  R ${z.center:.2f} ×{z.touches}",
                color="#991b1b", fontsize=8, va="center")
    for z in sup:
        ax.axhspan(z.low, z.high, color="#10b981", alpha=0.18, zorder=1)
        ax.axhline(z.center, color="#059669", ls="--", lw=0.7)
        ax.text(df["timestamp"].iloc[-1], z.center,
                f"  S ${z.center:.2f} ×{z.touches}",
                color="#065f46", fontsize=8, va="center")

    cur_price = df["close"].iloc[-1]
    ax.axhline(cur_price, color="#3b82f6", ls=":", lw=1)
    ax.text(df["timestamp"].iloc[0], cur_price, f" now ${cur_price:.2f}", color="#1d4ed8", fontsize=9)

    ax.set_title(f"SOL/USDT — {tf} — Auto S/R (top {max_zones_per_side} ea.)")
    ax.grid(alpha=0.2)
    fig.autofmt_xdate()
    fig.tight_layout()
    fig.savefig(out_path, dpi=120)
    plt.close(fig)
    logger.info(f"  chart → {out_path}")


# ── Dashboard adapter ──────────────────────────────────────────────────────

def to_dashboard_levels(zones: list[SRZone], top_n: int = 8) -> list[dict]:
    """Convert SRZone list to the dashboard format consumed by paper_trading.py
    and templates/index.html.

    Schema: {level, strength, type, low, high} where low/high are the cluster
    bounds — the frontend uses these to render colored bands, not just lines.
    Returns top-N by score, sorted ascending by price.
    """
    top = zones[:top_n]
    out = [{
        "level": round(z.center, 2),
        "strength": z.touches,
        "type": z.kind,
        "low": round(z.low, 4),
        "high": round(z.high, 4),
    } for z in top]
    out.sort(key=lambda d: d["level"])
    return out


# ── Save / load ────────────────────────────────────────────────────────────

def save_levels(all_zones: dict[str, list[SRZone]], path: Path = DATA_DIR / "sr_levels.json"):
    out = {
        "generated_at": pd.Timestamp.utcnow().isoformat(),
        "timeframes": {tf: [asdict(z) for z in zs] for tf, zs in all_zones.items()},
    }
    path.write_text(json.dumps(out, indent=2, default=str))
    logger.info(f"  levels → {path}")


# ── Live alert helper (use in trader) ──────────────────────────────────────

def proximity_alerts(price: float, all_zones: dict[str, list[SRZone]],
                     proximity_pct: float = 0.5) -> list[dict]:
    """Return zones within proximity_pct% of price — for live alerting."""
    hits = []
    for tf, zs in all_zones.items():
        for z in zs:
            dist_pct = abs(price - z.center) / z.center * 100
            if dist_pct <= proximity_pct:
                hits.append({
                    "tf": tf, "kind": z.kind, "center": z.center,
                    "touches": z.touches, "score": z.score,
                    "dist_pct": round(dist_pct, 3),
                })
    hits.sort(key=lambda h: h["dist_pct"])
    return hits


# ── Main ───────────────────────────────────────────────────────────────────

def run_once(symbol: str = "SOL/USDT", tfs: list[str] | None = None,
             use_live: bool = False, save_charts: bool = True):
    tfs = tfs or list(TF_PARAMS.keys())
    all_zones: dict[str, list[SRZone]] = {}

    for tf in tfs:
        if use_live:
            df = fetch_live(symbol, tf, limit=TF_PARAMS[tf]["lookback_bars"])
        else:
            df = load_csv(symbol, tf, months=24)
        zones = detect_sr(df, tf)
        all_zones[tf] = zones
        cur = df["close"].iloc[-1]
        sup = [z for z in zones if z.kind == "support" and z.center < cur][:3]
        res = [z for z in zones if z.kind == "resistance" and z.center > cur][:3]
        logger.info(f"\n  {tf:>3}  current=${cur:.2f}   ({len(zones)} zones, {len(df)} bars)")
        for z in res[::-1]:
            print(f"      R  ${z.center:>7.2f}  ±{(z.high-z.low)/2:.2f}  touches={z.touches}  age={z.age_bars}b  score={z.score}")
        print(f"     —— now ${cur:.2f} ——")
        for z in sup:
            print(f"      S  ${z.center:>7.2f}  ±{(z.high-z.low)/2:.2f}  touches={z.touches}  age={z.age_bars}b  score={z.score}")

        if save_charts:
            plot_chart(df, zones, tf, DATA_DIR / f"sr_chart_{tf}.png")

    save_levels(all_zones)

    cur = df["close"].iloc[-1]
    alerts = proximity_alerts(cur, all_zones, proximity_pct=0.5)
    if alerts:
        logger.info(f"\n  ⚠ price near {len(alerts)} zone(s):")
        for a in alerts:
            logger.info(f"      {a['tf']:>3} {a['kind']:>10}  ${a['center']}  ({a['dist_pct']}% away)")

    return all_zones


def run_live(symbol: str = "SOL/USDT", interval_sec: int = 300):
    logger.info(f"Live mode: polling {symbol} every {interval_sec}s")
    while True:
        try:
            run_once(symbol=symbol, use_live=True, save_charts=True)
        except Exception as e:
            logger.error(f"  cycle failed: {e}")
        time.sleep(interval_sec)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbol", default="SOL/USDT")
    parser.add_argument("--tf", default=None, help="single timeframe (15m,1h,4h,1d)")
    parser.add_argument("--live", action="store_true", help="poll Binance, refresh every 5min")
    parser.add_argument("--interval", type=int, default=300)
    parser.add_argument("--no-charts", action="store_true")
    args = parser.parse_args()

    tfs = [args.tf] if args.tf else None
    if args.live:
        run_live(symbol=args.symbol, interval_sec=args.interval)
    else:
        run_once(symbol=args.symbol, tfs=tfs, save_charts=not args.no_charts)
