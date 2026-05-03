import json
import logging
import math
import os
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from src.database import get_recent_alerts, get_recent_signals
from src.analysis.technical import compute_indicators

TEMPLATE_DIR = Path(__file__).parent / "templates"

app = FastAPI(title="Obsidia API")
templates = Jinja2Templates(directory=str(TEMPLATE_DIR))

# CORS — allow the Next.js frontend (dev + production)
_origins = [
    "http://localhost:3000",
    "https://obsidia.fi",
    "https://www.obsidia.fi",
]
_extra = os.environ.get("CORS_ORIGINS", "")
if _extra:
    _origins.extend(o.strip() for o in _extra.split(",") if o.strip())

app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Shared state — set by main.py orchestrator
_state = {
    "confluence": None,
    "ticker": None,
    "btc_ticker": None,
    "last_update": None,
    "ohlcv_frames": {},
    "sr_levels": [],
    "sr_levels_by_tf": {},
    "fibonacci": {},
    "order_blocks": [],
    "mtf": {},
    "ai_analysis": None,
    "config": {},
    "paper_stats": None,
    "ai_paper_stats": None,
    "scoreboard": None,
    "fundamental": None,
}


def update_state(confluence_result=None, ticker=None, btc_ticker=None,
                 last_update=None, ohlcv_frames=None, sr_levels=None,
                 sr_levels_by_tf=None,
                 fibonacci=None, order_blocks=None, mtf=None,
                 ai_analysis=None, config=None, paper_stats=None,
                 ai_paper_stats=None, scoreboard=None, fundamental=None):
    if confluence_result is not None:
        _state["confluence"] = confluence_result
    if ticker is not None:
        _state["ticker"] = ticker
    if btc_ticker is not None:
        _state["btc_ticker"] = btc_ticker
    if last_update is not None:
        _state["last_update"] = last_update
    if ohlcv_frames is not None:
        _state["ohlcv_frames"] = ohlcv_frames
    if sr_levels is not None:
        _state["sr_levels"] = sr_levels
    if sr_levels_by_tf is not None:
        _state["sr_levels_by_tf"] = sr_levels_by_tf
    if fibonacci is not None:
        _state["fibonacci"] = fibonacci
    if order_blocks is not None:
        _state["order_blocks"] = order_blocks
    if mtf is not None:
        _state["mtf"] = mtf
    if ai_analysis is not None:
        _state["ai_analysis"] = ai_analysis
    if config is not None:
        _state["config"] = config
    if paper_stats is not None:
        _state["paper_stats"] = paper_stats
    if ai_paper_stats is not None:
        _state["ai_paper_stats"] = ai_paper_stats
    if scoreboard is not None:
        _state["scoreboard"] = scoreboard
    if fundamental is not None:
        _state["fundamental"] = fundamental


def update_spike_state(spike_stats=None, mr_stats=None):
    """Update state with spike swap and MR strategy stats."""
    if spike_stats is not None:
        _state["spike_stats"] = spike_stats
    if mr_stats is not None:
        _state["mr_stats"] = mr_stats


def _safe_float(val):
    """Convert to float, return None if NaN."""
    if val is None:
        return None
    f = float(val)
    if math.isnan(f) or math.isinf(f):
        return None
    return round(f, 4)


def _get_ts(row):
    ts = row["timestamp"]
    return int(ts.timestamp()) if hasattr(ts, "timestamp") else int(ts)


def _get_computed_df(timeframe: str, limit: int = 200) -> pd.DataFrame | None:
    """Get OHLCV DataFrame with indicators computed."""
    frames = _state.get("ohlcv_frames", {})
    df = frames.get(timeframe)
    if df is None or len(df) < 10:
        return None
    config = _state.get("config", {})
    df = compute_indicators(df.copy(), config)
    return df.tail(limit)


@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request):
    alerts = get_recent_alerts(20)
    confluence = _state["confluence"]
    ticker = _state["ticker"]

    return templates.TemplateResponse(request, "index.html", {
        "confluence": confluence,
        "ticker": ticker,
        "alerts": alerts,
        "last_update": _state["last_update"],
        "mtf": _state["mtf"],
        "ai_analysis": _state["ai_analysis"],
        "sr_levels": _state["sr_levels"],
        "paper": _state["paper_stats"],
        "scoreboard": _state["scoreboard"],
        "fundamental": _state["fundamental"],
    })


@app.get("/scoreboard", response_class=HTMLResponse)
async def scoreboard_page(request: Request):
    """Full scoreboard page with trade history."""
    scoreboard = _state.get("scoreboard")
    paper_stats = _state.get("paper_stats") or {}
    ai_paper_stats = _state.get("ai_paper_stats") or {}

    spike_stats = _state.get("spike_stats") or {}

    return templates.TemplateResponse(request, "scoreboard.html", {
        "scoreboard": scoreboard,
        "rule_trades": paper_stats.get("recent_trades", []),
        "ai_trades": ai_paper_stats.get("recent_trades", []),
        "spike": spike_stats,
    })


@app.get("/api/status")
async def api_status():
    confluence = _state["confluence"]
    return {
        "score": confluence.total_score if confluence else 0,
        "tier": confluence.tier if confluence else "green",
        "direction": confluence.direction if confluence else "neutral",
        "active_signals": [{"name": s.name, "score": s.score, "details": s.details} for s in confluence.active_signals] if confluence else [],
        "ticker": _state["ticker"],
        "last_update": _state["last_update"],
        "mtf": _state["mtf"],
        "ai_analysis": _state["ai_analysis"],
    }


@app.get("/api/ohlcv")
async def api_ohlcv(timeframe: str = "4h", limit: int = 200):
    """Return OHLCV data in TradingView lightweight-charts format."""
    frames = _state.get("ohlcv_frames", {})
    df = frames.get(timeframe)
    if df is None:
        return []

    df = df.tail(limit)
    return [{"time": _get_ts(row), "open": _safe_float(row["open"]), "high": _safe_float(row["high"]), "low": _safe_float(row["low"]), "close": _safe_float(row["close"])} for _, row in df.iterrows()]


@app.get("/api/volume")
async def api_volume(timeframe: str = "4h", limit: int = 200):
    """Return volume data."""
    frames = _state.get("ohlcv_frames", {})
    df = frames.get(timeframe)
    if df is None:
        return []

    df = df.tail(limit)
    return [{"time": _get_ts(row), "value": _safe_float(row["volume"]), "color": "rgba(38,166,91,0.5)" if row["close"] >= row["open"] else "rgba(239,68,68,0.5)"} for _, row in df.iterrows()]


@app.get("/api/indicators")
async def api_indicators(timeframe: str = "4h", limit: int = 200):
    """Return all indicator data for chart overlays and sub-charts."""
    df = _get_computed_df(timeframe, limit)
    if df is None:
        return {}

    def series(col):
        return [{"time": _get_ts(row), "value": _safe_float(row[col])} for _, row in df.iterrows() if _safe_float(row.get(col)) is not None]

    return {
        "ema_fast": series("ema_fast"),
        "ema_slow": series("ema_slow"),
        "bb_upper": series("bb_upper"),
        "bb_lower": series("bb_lower"),
        "bb_mid": series("bb_mid"),
        "vwap": series("vwap"),
        "rsi": series("rsi"),
        "macd": series("macd"),
        "macd_signal": series("macd_signal"),
        "macd_histogram": [{"time": _get_ts(row), "value": _safe_float(row["macd_histogram"]), "color": "#22c55e88" if _safe_float(row.get("macd_histogram", 0)) and _safe_float(row["macd_histogram"]) >= 0 else "#ef444488"} for _, row in df.iterrows() if _safe_float(row.get("macd_histogram")) is not None],
    }


@app.get("/api/prices")
async def api_prices():
    """Return live SOL + BTC prices for dashboard ticker."""
    ticker = _state.get("ticker") or {}
    btc = _state.get("btc_ticker") or {}
    confluence = _state.get("confluence")
    return {
        "sol_price": ticker.get("last"),
        "sol_change_24h": ticker.get("change_24h"),
        "btc_price": btc.get("last"),
        "btc_change_24h": btc.get("change_24h"),
        "score": confluence.total_score if confluence else 0,
        "tier": confluence.tier if confluence else "green",
        "direction": confluence.direction if confluence else "neutral",
        "confidence_pct": confluence.confidence_pct if confluence else 0,
        "last_update": _state.get("last_update"),
    }


@app.get("/api/levels")
async def api_levels(timeframe: str | None = None):
    """Return S/R levels, Fibonacci, and order blocks.

    If `timeframe` is provided and per-TF detection is available, returns
    levels specific to that timeframe. Otherwise falls back to the legacy
    single list (15m-derived) for backward compatibility.
    """
    by_tf = _state.get("sr_levels_by_tf") or {}
    if timeframe and timeframe in by_tf:
        sr = by_tf[timeframe]
    else:
        sr = _state.get("sr_levels", [])
    return {
        "sr_levels": sr,
        "sr_levels_by_tf": by_tf,
        "fibonacci": _state.get("fibonacci", {}),
        "order_blocks": _state.get("order_blocks", []),
    }


@app.get("/api/fundamental")
async def api_fundamental():
    """Return fundamental analysis data."""
    return _state.get("fundamental") or {
        "score": 0, "bias": "neutral", "components": {}, "summary": "Waiting for data..."
    }


@app.get("/api/scoreboard")
async def api_scoreboard():
    """Return head-to-head scoreboard: Rule-Based vs AI trader."""
    return _state.get("scoreboard") or {
        "leader": "tied",
        "lead_margin_pct": 0,
        "rules": {"name": "Rule-Based", "balance_sol": 100, "return_pct": 0, "total_trades": 0, "win_rate": 0},
        "ai": {"name": "AI Trader", "balance_sol": 100, "return_pct": 0, "total_trades": 0, "win_rate": 0},
    }


@app.get("/api/spike")
async def api_spike():
    """Return real-time spike swap strategy stats."""
    return _state.get("spike_stats") or {
        "total_trades": 0, "wins": 0, "losses": 0, "win_rate": 0,
        "total_pnl_sol": 0, "total_pnl_usd": 0,
        "has_position": False, "current_price": 0, "running_high": 0,
    }


@app.get("/api/mr")
async def api_mr():
    """Return MR perps strategy stats."""
    return _state.get("mr_stats") or {
        "total_trades": 0, "wins": 0, "losses": 0, "win_rate": 0,
        "total_pnl_usdc": 0, "has_position": False,
    }


# ════════════════════════════════════════════════════════════════════════
#  v2 API — backtests, alerts, strategies (Strategy DSL driven)
# ════════════════════════════════════════════════════════════════════════

_v2_logger = logging.getLogger("api.v2")


class BacktestRequest(BaseModel):
    dsl: dict
    user_id: str | None = None       # passed from authenticated frontend
    strategy_id: str | None = None   # if running an existing saved strategy
    max_months: int | None = 24


@app.post("/api/backtests")
async def api_run_backtest(req: BacktestRequest):
    """Run a strategy DSL backtest, optionally persist to Supabase.

    Frontend flow:
      1. Strategy builder collects DSL JSON.
      2. POST /api/backtests with {dsl, user_id?, strategy_id?}.
      3. Server runs DSL executor against historical bars.
      4. Returns full result (equity curve + trades + stats).
      5. If user_id+strategy_id supplied AND SUPABASE_SERVICE_ROLE_KEY set,
         persists a row to `backtests` and updates `strategies` aggregates.
    """
    from src.services.dsl_executor import run_backtest

    if not isinstance(req.dsl, dict) or "symbol" not in req.dsl or "timeframe" not in req.dsl:
        raise HTTPException(400, "dsl must contain symbol + timeframe")

    try:
        result = run_backtest(req.dsl, max_months=req.max_months)
    except FileNotFoundError as e:
        raise HTTPException(404, str(e))
    except Exception as e:
        _v2_logger.exception("Backtest failed")
        raise HTTPException(500, f"Backtest failed: {e}")

    # Persist if we have credentials + identifiers
    persisted_id = None
    if req.user_id and os.environ.get("SUPABASE_SERVICE_ROLE_KEY"):
        try:
            from src.services.supabase_client import get_supabase
            sb = get_supabase()
            row = {
                "user_id": req.user_id,
                "params_json": req.dsl,
                "result_json": result,
                "return_pct": result["total_pnl_pct"],
                "win_rate": result["win_rate"],
                "sharpe": result["sharpe"],
                "max_drawdown_pct": result["max_drawdown_pct"],
                "trade_count": result["trades"],
            }
            if req.strategy_id:
                row["strategy_id"] = req.strategy_id

            inserted = sb.table("backtests").insert(row).execute()
            persisted_id = inserted.data[0]["id"] if inserted.data else None

            # Update aggregates on the parent strategy
            if req.strategy_id:
                sb.table("strategies").update({
                    "return_pct": result["total_pnl_pct"],
                    "win_rate": result["win_rate"],
                    "sharpe": result["sharpe"],
                    "max_drawdown_pct": result["max_drawdown_pct"],
                    "trade_count": result["trades"],
                    "last_backtest_at": "now()",
                }).eq("id", req.strategy_id).execute()
        except Exception as e:
            _v2_logger.warning(f"Backtest persist failed: {e}")

    return {"backtest_id": persisted_id, "result": result}


@app.get("/api/health")
async def api_health():
    """Cheap health probe used by uptime monitors."""
    return {"status": "ok", "service": "obsidia-api"}
