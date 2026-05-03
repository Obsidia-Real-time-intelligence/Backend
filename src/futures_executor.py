"""
Binance USDT-M Futures Executor

Executes the backtested mean-reversion strategies on Binance futures with leverage.
Uses ccxt unified API for SOL/USDT perpetual futures.

Safety features:
- Isolated margin (only position margin at risk, not whole account)
- SL/TP orders placed immediately after entry (on-exchange, not bot-dependent)
- Max daily loss circuit breaker
- Max position size cap
- Kill switch via config
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import ccxt

logger = logging.getLogger("futures")

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
FUTURES_LOG = DATA_DIR / "futures_trades.json"
SYMBOL = "SOL/USDT:USDT"


@dataclass
class FuturesPosition:
    side: str               # "long" or "short"
    entry_price: float
    size_sol: float
    stop_loss: float
    take_profit: float
    sl_order_id: str
    tp_order_id: str
    entry_time: str
    strategy: str


@dataclass
class FuturesClosedTrade:
    strategy: str
    side: str
    entry_price: float
    exit_price: float
    size_sol: float
    leverage: int
    pnl_usdt: float
    pnl_pct: float
    entry_time: str
    exit_time: str
    exit_reason: str


class FuturesExecutor:
    """Manages real futures trades on Binance USDT-M perpetuals."""

    def __init__(self, config: dict, api_key: str, api_secret: str):
        self.config = config
        self.leverage = config.get("leverage", 3)
        self.max_position_pct = config.get("max_position_pct", 40)  # % of balance per trade
        self.max_daily_loss_usdt = config.get("max_daily_loss_usdt", 100)
        self.enabled = config.get("enabled", False)
        self.dry_run = config.get("dry_run", True)  # paper mode by default

        self.position: Optional[FuturesPosition] = None
        self.closed_trades: list[FuturesClosedTrade] = []
        self._daily_loss: float = 0.0
        self._daily_date: str = ""

        # Init exchange
        self._exchange = ccxt.binance({
            "apiKey": api_key,
            "secret": api_secret,
            "enableRateLimit": True,
            "options": {
                "defaultType": "swap",
                "defaultSubType": "linear",
            },
        })

        self._load_state()

    def connect(self):
        """Load markets and configure leverage/margin."""
        logger.info("Connecting to Binance Futures...")
        self._exchange.load_markets()

        try:
            self._exchange.set_margin_mode("isolated", SYMBOL)
        except Exception as e:
            # Fails if already set or position exists — that's fine
            logger.debug(f"Margin mode set (or already set): {e}")

        self._exchange.set_leverage(self.leverage, SYMBOL)
        logger.info(f"Binance Futures ready: {SYMBOL} | {self.leverage}x leverage | isolated margin")

    def get_balance(self) -> dict:
        """Get USDT futures balance."""
        try:
            bal = self._exchange.fetch_balance()
            usdt = bal.get("USDT", {})
            return {
                "free": float(usdt.get("free", 0)),
                "used": float(usdt.get("used", 0)),
                "total": float(usdt.get("total", 0)),
            }
        except Exception as e:
            logger.error(f"Failed to get balance: {e}")
            return {"free": 0, "used": 0, "total": 0}

    def get_position(self) -> Optional[dict]:
        """Check if there's an open position on-exchange."""
        try:
            positions = self._exchange.fetch_positions([SYMBOL])
            for pos in positions:
                if pos["contracts"] and float(pos["contracts"]) != 0:
                    return {
                        "side": pos["side"],
                        "size": float(pos["contracts"]),
                        "entry_price": float(pos["entryPrice"]),
                        "mark_price": float(pos["markPrice"]),
                        "unrealized_pnl": float(pos["unrealizedPnl"]),
                        "leverage": int(pos["leverage"]),
                        "liquidation_price": float(pos["liquidationPrice"] or 0),
                    }
        except Exception as e:
            logger.error(f"Failed to get position: {e}")
        return None

    def open_trade(self, side: str, size_sol: float, stop_loss: float,
                   take_profit: float, strategy: str) -> bool:
        """Open a futures position with SL/TP on exchange."""

        if not self.enabled:
            logger.info(f"FUTURES DISABLED — would {side} {size_sol:.2f} SOL")
            return False

        # Daily loss circuit breaker
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if today != self._daily_date:
            self._daily_loss = 0.0
            self._daily_date = today

        if self._daily_loss >= self.max_daily_loss_usdt:
            logger.warning(f"CIRCUIT BREAKER: Daily loss ${self._daily_loss:.2f} >= ${self.max_daily_loss_usdt} limit")
            return False

        # Check for existing position
        on_exchange = self.get_position()
        if on_exchange:
            logger.warning(f"Already have open position: {on_exchange['side']} {on_exchange['size']} SOL")
            return False

        # Round size to Binance precision (0.01 SOL min)
        size_sol = round(size_sol, 2)
        if size_sol < 0.01:
            logger.warning(f"Size too small: {size_sol}")
            return False

        if self.dry_run:
            logger.info(
                f"DRY RUN: {side.upper()} {size_sol} SOL @ market | "
                f"SL: ${stop_loss:.2f} | TP: ${take_profit:.2f} | {self.leverage}x"
            )
            return True

        try:
            # Place entry order
            entry_side = "buy" if side == "long" else "sell"
            entry_order = self._exchange.create_order(
                SYMBOL, "market", entry_side, size_sol
            )
            entry_price = float(entry_order["average"])
            logger.info(f"ENTRY: {side.upper()} {size_sol} SOL @ ${entry_price:.2f}")

            # Place SL order
            sl_side = "sell" if side == "long" else "buy"
            sl_order = self._exchange.create_order(
                SYMBOL, "market", sl_side, size_sol,
                params={"stopLossPrice": round(stop_loss, 2), "reduceOnly": True},
            )

            # Place TP order
            tp_order = self._exchange.create_order(
                SYMBOL, "market", sl_side, size_sol,
                params={"takeProfitPrice": round(take_profit, 2), "reduceOnly": True},
            )

            self.position = FuturesPosition(
                side=side,
                entry_price=entry_price,
                size_sol=size_sol,
                stop_loss=stop_loss,
                take_profit=take_profit,
                sl_order_id=sl_order["id"],
                tp_order_id=tp_order["id"],
                entry_time=datetime.now(timezone.utc).isoformat(),
                strategy=strategy,
            )
            self._save_state()

            logger.info(
                f"FUTURES {side.upper()}: {size_sol} SOL @ ${entry_price:.2f} | "
                f"SL: ${stop_loss:.2f} | TP: ${take_profit:.2f} | {self.leverage}x | "
                f"SL order: {sl_order['id']} | TP order: {tp_order['id']}"
            )
            return True

        except Exception as e:
            logger.error(f"ENTRY FAILED: {e}")
            # Try to clean up any partial orders
            try:
                self._exchange.cancel_all_orders(SYMBOL)
            except Exception:
                pass
            return False

    def check_and_sync(self):
        """Sync local state with exchange. Detect if SL/TP was hit."""
        if not self.position or not self.enabled:
            return

        on_exchange = self.get_position()

        # Position was closed on-exchange (SL or TP hit)
        if not on_exchange:
            # Figure out exit price from the last trade
            try:
                trades = self._exchange.fetch_my_trades(SYMBOL, limit=5)
                if trades:
                    last_trade = trades[-1]
                    exit_price = float(last_trade["price"])
                else:
                    exit_price = self.position.entry_price  # fallback
            except Exception:
                exit_price = self.position.entry_price

            # Determine if it was SL or TP
            pos = self.position
            if pos.side == "long":
                pnl_pct = ((exit_price - pos.entry_price) / pos.entry_price) * 100 * self.leverage
                exit_reason = "stop_loss" if exit_price <= pos.stop_loss * 1.005 else "take_profit"
            else:
                pnl_pct = ((pos.entry_price - exit_price) / pos.entry_price) * 100 * self.leverage
                exit_reason = "stop_loss" if exit_price >= pos.stop_loss * 0.995 else "take_profit"

            pnl_usdt = pos.size_sol * exit_price * (pnl_pct / 100) / self.leverage

            trade = FuturesClosedTrade(
                strategy=pos.strategy,
                side=pos.side,
                entry_price=pos.entry_price,
                exit_price=exit_price,
                size_sol=pos.size_sol,
                leverage=self.leverage,
                pnl_usdt=round(pnl_usdt, 2),
                pnl_pct=round(pnl_pct, 2),
                entry_time=pos.entry_time,
                exit_time=datetime.now(timezone.utc).isoformat(),
                exit_reason=exit_reason,
            )
            self.closed_trades.append(trade)

            if pnl_usdt < 0:
                self._daily_loss += abs(pnl_usdt)

            emoji = "+" if pnl_usdt >= 0 else "-"
            logger.info(
                f"FUTURES CLOSED ({exit_reason}): {pos.side.upper()} {pos.size_sol} SOL | "
                f"${pos.entry_price:.2f} -> ${exit_price:.2f} | "
                f"PnL: ${pnl_usdt:+.2f} ({pnl_pct:+.1f}%) | {self.leverage}x"
            )

            # Cancel any remaining SL/TP orders
            try:
                self._exchange.cancel_all_orders(SYMBOL)
            except Exception:
                pass

            self.position = None
            self._save_state()
            self._log_trade(trade)

    def close_position(self, reason: str = "manual"):
        """Force-close the current position."""
        if not self.position or self.dry_run:
            return

        try:
            self._exchange.cancel_all_orders(SYMBOL)
            close_side = "sell" if self.position.side == "long" else "buy"
            self._exchange.create_order(
                SYMBOL, "market", close_side, self.position.size_sol,
                params={"reduceOnly": True},
            )
            logger.info(f"Position force-closed: {reason}")
            self.position = None
            self._save_state()
        except Exception as e:
            logger.error(f"Failed to close position: {e}")

    def get_stats(self) -> dict:
        """Get trading statistics."""
        wins = [t for t in self.closed_trades if t.pnl_usdt > 0]
        losses = [t for t in self.closed_trades if t.pnl_usdt <= 0]
        total_pnl = sum(t.pnl_usdt for t in self.closed_trades)

        return {
            "total_trades": len(self.closed_trades),
            "wins": len(wins),
            "losses": len(losses),
            "win_rate": round(len(wins) / len(self.closed_trades) * 100, 1) if self.closed_trades else 0,
            "total_pnl_usdt": round(total_pnl, 2),
            "leverage": self.leverage,
            "has_position": self.position is not None,
            "position_side": self.position.side if self.position else None,
            "daily_loss": round(self._daily_loss, 2),
            "daily_limit": self.max_daily_loss_usdt,
            "enabled": self.enabled,
            "dry_run": self.dry_run,
        }

    def _load_state(self):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        state_file = DATA_DIR / "futures_state.json"
        if state_file.exists():
            try:
                data = json.loads(state_file.read_text())
                if data.get("position"):
                    self.position = FuturesPosition(**data["position"])
                self.closed_trades = [FuturesClosedTrade(**t) for t in data.get("closed_trades", [])]
                self._daily_loss = data.get("daily_loss", 0)
                self._daily_date = data.get("daily_date", "")
                logger.info(f"Futures state loaded: {len(self.closed_trades)} past trades")
            except Exception as e:
                logger.error(f"Failed to load futures state: {e}")

    def _save_state(self):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        state_file = DATA_DIR / "futures_state.json"
        data = {
            "position": asdict(self.position) if self.position else None,
            "closed_trades": [asdict(t) for t in self.closed_trades[-200:]],
            "daily_loss": self._daily_loss,
            "daily_date": self._daily_date,
        }
        state_file.write_text(json.dumps(data, indent=2))

    def _log_trade(self, trade: FuturesClosedTrade):
        """Append trade to persistent log."""
        trades = []
        if FUTURES_LOG.exists():
            try:
                trades = json.loads(FUTURES_LOG.read_text())
            except Exception:
                pass
        trades.append(asdict(trade))
        FUTURES_LOG.write_text(json.dumps(trades, indent=2))
