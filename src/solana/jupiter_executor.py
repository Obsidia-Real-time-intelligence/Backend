"""
Jupiter Perps Executor

Calls the local TypeScript Jupiter Perps service to execute trades on-chain.
Python generates signals → HTTP → TypeScript builds + signs → Solana.

Start the TS service first: cd jupiter-perps-service && npm start
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import httpx

logger = logging.getLogger("jupiter")

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
JUPITER_LOG = DATA_DIR / "jupiter_trades.json"


@dataclass
class JupiterPosition:
    side: str               # "short" or "long"
    entry_price: float
    size_usd: float
    collateral_usdc: float
    stop_loss: float
    take_profit: float
    entry_time: str
    strategy: str
    tx_signature: str
    position_pubkey: str


@dataclass
class JupiterClosedTrade:
    strategy: str
    side: str
    entry_price: float
    exit_price: float
    size_usd: float
    collateral_usdc: float
    leverage: float
    pnl_usdc: float
    pnl_pct: float
    entry_time: str
    exit_time: str
    exit_reason: str
    entry_tx: str
    exit_tx: str


class JupiterExecutor:
    """Executes trades on Jupiter Perps via the local TypeScript service."""

    def __init__(self, config: dict):
        self.config = config
        self.leverage = config.get("leverage", 3)
        self.max_daily_loss_usdc = config.get("max_daily_loss_usdc", 100)
        self.enabled = config.get("enabled", False)
        self.dry_run = config.get("dry_run", True)

        service_port = config.get("jupiter_service_port", 3456)
        self.service_url = f"http://localhost:{service_port}"

        self.position: Optional[JupiterPosition] = None
        self.closed_trades: list[JupiterClosedTrade] = []
        self._daily_loss: float = 0.0
        self._daily_date: str = ""

        self._client = httpx.AsyncClient(timeout=30.0)
        self._load_state()

    async def check_health(self) -> bool:
        """Check if the TypeScript Jupiter service is running."""
        try:
            resp = await self._client.get(f"{self.service_url}/health")
            data = resp.json()
            logger.info(f"Jupiter service OK: wallet={data.get('wallet', '?')[:12]}...")
            return True
        except Exception as e:
            logger.error(f"Jupiter service not reachable: {e}")
            return False

    async def get_on_chain_position(self) -> list[dict]:
        """Get current positions from Jupiter via TS service."""
        try:
            resp = await self._client.get(f"{self.service_url}/position")
            return resp.json().get("positions", [])
        except Exception as e:
            logger.error(f"Failed to get position: {e}")
            return []

    async def open_trade(self, side: str, collateral_usdc: float,
                         stop_loss: float, take_profit: float,
                         strategy: str, current_price: float) -> bool:
        """Open a perps position on Jupiter."""

        if not self.enabled:
            logger.info(f"JUPITER DISABLED — would {side} with ${collateral_usdc:.0f} collateral")
            return False

        # Daily loss check
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if today != self._daily_date:
            self._daily_loss = 0.0
            self._daily_date = today
        if self._daily_loss >= self.max_daily_loss_usdc:
            logger.warning(f"CIRCUIT BREAKER: Daily loss ${self._daily_loss:.2f}")
            return False

        if self.position:
            logger.warning(f"Already have position: {self.position.side}")
            return False

        size_usd = collateral_usdc * self.leverage

        if self.dry_run:
            logger.info(
                f"DRY RUN JUPITER: {side.upper()} ${size_usd:.0f} notional | "
                f"${collateral_usdc:.0f} collateral | {self.leverage}x | "
                f"SL: ${stop_loss:.2f} | TP: ${take_profit:.2f}"
            )
            self.position = JupiterPosition(
                side=side, entry_price=current_price, size_usd=size_usd,
                collateral_usdc=collateral_usdc, stop_loss=stop_loss,
                take_profit=take_profit,
                entry_time=datetime.now(timezone.utc).isoformat(),
                strategy=strategy, tx_signature="dry_run",
                position_pubkey="dry_run",
            )
            self._save_state()
            return True

        try:
            resp = await self._client.post(f"{self.service_url}/open", json={
                "side": side,
                "collateral_usdc": collateral_usdc,
                "size_usd": size_usd,
            })
            data = resp.json()

            if not data.get("success"):
                logger.error(f"Jupiter open failed: {data.get('error')}")
                return False

            self.position = JupiterPosition(
                side=side,
                entry_price=current_price,
                size_usd=size_usd,
                collateral_usdc=collateral_usdc,
                stop_loss=stop_loss,
                take_profit=take_profit,
                entry_time=datetime.now(timezone.utc).isoformat(),
                strategy=strategy,
                tx_signature=data.get("signature", ""),
                position_pubkey=data.get("position_pubkey", ""),
            )
            self._save_state()

            logger.info(
                f"JUPITER {side.upper()}: ${size_usd:.0f} notional @ ${current_price:.2f} | "
                f"TX: {data.get('signature', '')[:20]}..."
            )
            return True

        except Exception as e:
            logger.error(f"Jupiter open failed: {e}")
            return False

    async def close_position(self, exit_price: float, reason: str = "manual") -> bool:
        """Close the current position."""
        if not self.position:
            return False

        if self.dry_run:
            self._record_close(exit_price, reason, "dry_run")
            return True

        try:
            resp = await self._client.post(f"{self.service_url}/close", json={
                "side": self.position.side,
            })
            data = resp.json()

            if not data.get("success"):
                logger.error(f"Jupiter close failed: {data.get('error')}")
                return False

            self._record_close(exit_price, reason, data.get("signature", ""))
            return True

        except Exception as e:
            logger.error(f"Jupiter close failed: {e}")
            return False

    async def check_sl_tp(self, current_price: float) -> bool:
        """Check if SL/TP hit. Returns True if position was closed."""
        if not self.position:
            return False

        exit_reason = None
        if self.position.side == "long":
            if current_price <= self.position.stop_loss:
                exit_reason = "stop_loss"
            elif current_price >= self.position.take_profit:
                exit_reason = "take_profit"
        else:  # short
            if current_price >= self.position.stop_loss:
                exit_reason = "stop_loss"
            elif current_price <= self.position.take_profit:
                exit_reason = "take_profit"

        if exit_reason:
            return await self.close_position(current_price, exit_reason)
        return False

    def _record_close(self, exit_price: float, reason: str, tx_sig: str):
        pos = self.position
        if not pos:
            return

        if pos.side == "long":
            pnl_pct = ((exit_price - pos.entry_price) / pos.entry_price) * 100
        else:
            pnl_pct = ((pos.entry_price - exit_price) / pos.entry_price) * 100

        pnl_usdc = pos.collateral_usdc * pnl_pct * self.leverage / 100

        trade = JupiterClosedTrade(
            strategy=pos.strategy, side=pos.side,
            entry_price=pos.entry_price, exit_price=exit_price,
            size_usd=pos.size_usd, collateral_usdc=pos.collateral_usdc,
            leverage=self.leverage,
            pnl_usdc=round(pnl_usdc, 2), pnl_pct=round(pnl_pct, 2),
            entry_time=pos.entry_time,
            exit_time=datetime.now(timezone.utc).isoformat(),
            exit_reason=reason, entry_tx=pos.tx_signature, exit_tx=tx_sig,
        )
        self.closed_trades.append(trade)

        if pnl_usdc < 0:
            self._daily_loss += abs(pnl_usdc)

        logger.info(
            f"JUPITER CLOSED ({reason}): {pos.side.upper()} | "
            f"${pos.entry_price:.2f} -> ${exit_price:.2f} | "
            f"PnL: ${pnl_usdc:+.2f} ({pnl_pct:+.1f}%)"
        )

        self.position = None
        self._save_state()
        self._log_trade(trade)

    def get_stats(self) -> dict:
        wins = [t for t in self.closed_trades if t.pnl_usdc > 0]
        losses = [t for t in self.closed_trades if t.pnl_usdc <= 0]
        total_pnl = sum(t.pnl_usdc for t in self.closed_trades)
        return {
            "total_trades": len(self.closed_trades),
            "wins": len(wins),
            "losses": len(losses),
            "win_rate": round(len(wins) / len(self.closed_trades) * 100, 1) if self.closed_trades else 0,
            "total_pnl_usdc": round(total_pnl, 2),
            "leverage": self.leverage,
            "has_position": self.position is not None,
            "position_side": self.position.side if self.position else None,
            "daily_loss": round(self._daily_loss, 2),
            "enabled": self.enabled,
            "dry_run": self.dry_run,
        }

    def _load_state(self):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        state_file = DATA_DIR / "jupiter_state.json"
        if state_file.exists():
            try:
                data = json.loads(state_file.read_text())
                if data.get("position"):
                    self.position = JupiterPosition(**data["position"])
                self.closed_trades = [JupiterClosedTrade(**t) for t in data.get("closed_trades", [])]
                self._daily_loss = data.get("daily_loss", 0)
                self._daily_date = data.get("daily_date", "")
            except Exception as e:
                logger.error(f"Failed to load jupiter state: {e}")

    def _save_state(self):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        state_file = DATA_DIR / "jupiter_state.json"
        data = {
            "position": asdict(self.position) if self.position else None,
            "closed_trades": [asdict(t) for t in self.closed_trades[-200:]],
            "daily_loss": self._daily_loss,
            "daily_date": self._daily_date,
        }
        state_file.write_text(json.dumps(data, indent=2))

    def _log_trade(self, trade: JupiterClosedTrade):
        trades = []
        if JUPITER_LOG.exists():
            try:
                trades = json.loads(JUPITER_LOG.read_text())
            except Exception:
                pass
        trades.append(asdict(trade))
        JUPITER_LOG.write_text(json.dumps(trades, indent=2))

    async def close_client(self):
        await self._client.aclose()
