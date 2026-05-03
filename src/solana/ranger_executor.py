"""
Ranger Perps Executor

Executes trades on Solana perpetuals via Ranger SOR API.
Routes through Drift / Jupiter / Flash for best execution.
Replaces futures_executor.py for on-chain Solana execution.

API Reference: https://docs.ranger.finance/ranger-perps
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import httpx

from .wallet import SolanaWallet

logger = logging.getLogger("ranger")

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
RANGER_LOG = DATA_DIR / "ranger_trades.json"


@dataclass
class RangerPosition:
    side: str               # "Long" or "Short"
    entry_price: float
    size_sol: float
    collateral_usdc: float
    stop_loss: float
    take_profit: float
    entry_time: str
    strategy: str
    platform: str           # "Drift", "Jupiter", "Flash"
    tx_signature: str


@dataclass
class RangerClosedTrade:
    strategy: str
    side: str
    entry_price: float
    exit_price: float
    size_sol: float
    collateral_usdc: float
    leverage: float
    pnl_usdc: float
    pnl_pct: float
    entry_time: str
    exit_time: str
    exit_reason: str
    entry_tx: str
    exit_tx: str


class RangerExecutor:
    """Executes trades on Solana perps via Ranger SOR API."""

    def __init__(self, config: dict, wallet: SolanaWallet, api_key: str):
        self.config = config
        self.wallet = wallet
        self.api_key = api_key
        self.leverage = config.get("leverage", 3)
        self.max_position_pct = config.get("max_position_pct", 60)
        self.max_daily_loss_usdc = config.get("max_daily_loss_usdc", 100)
        self.enabled = config.get("enabled", False)
        self.dry_run = config.get("dry_run", True)
        self.slippage_bps = config.get("slippage_bps", 100)  # 1% default

        self.sor_base_url = config.get("sor_base_url", "https://sor-api.ranger.finance")
        self.data_base_url = config.get("data_base_url", "https://data-api.ranger.finance")

        self.position: Optional[RangerPosition] = None
        self.closed_trades: list[RangerClosedTrade] = []
        self._daily_loss: float = 0.0
        self._daily_date: str = ""

        self._client = httpx.AsyncClient(timeout=30.0)
        self._load_state()

    async def _call_sor(self, endpoint: str, data: dict) -> dict:
        """Call Ranger SOR API."""
        headers = {"x-api-key": self.api_key, "Content-Type": "application/json"}
        url = f"{self.sor_base_url}{endpoint}"
        resp = await self._client.post(url, headers=headers, json=data)
        resp.raise_for_status()
        return resp.json()

    async def _call_data(self, endpoint: str, params: dict | None = None) -> dict:
        """Call Ranger Data API."""
        headers = {"x-api-key": self.api_key}
        url = f"{self.data_base_url}{endpoint}"
        resp = await self._client.get(url, headers=headers, params=params)
        resp.raise_for_status()
        return resp.json()

    async def get_positions(self) -> list[dict]:
        """Get current positions from Ranger Data API."""
        try:
            data = await self._call_data("/v1/positions", {
                "public_key": self.wallet.public_key,
                "symbols": ["SOL-PERP"],
            })
            return data.get("positions", [])
        except Exception as e:
            logger.error(f"Failed to get positions: {e}")
            return []

    async def get_trade_quote(self, side: str, size_sol: float, collateral_usdc: float) -> dict:
        """Get a quote for a trade without executing."""
        data = {
            "fee_payer": self.wallet.public_key,
            "symbol": "SOL",
            "side": side,  # "Long" or "Short"
            "size": size_sol,
            "collateral": collateral_usdc,
            "size_denomination": "SOL",
            "collateral_denomination": "USDC",
            "adjustment_type": "Increase",
            "slippage_bps": self.slippage_bps,
        }
        return await self._call_sor("/v1/order_metadata", data)

    async def open_trade(self, side: str, size_sol: float, collateral_usdc: float,
                         stop_loss: float, take_profit: float, strategy: str) -> bool:
        """Open a perps position via Ranger SOR."""

        if not self.enabled:
            logger.info(f"RANGER DISABLED — would {side} {size_sol:.2f} SOL with ${collateral_usdc:.0f} collateral")
            return False

        # Daily loss check
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if today != self._daily_date:
            self._daily_loss = 0.0
            self._daily_date = today
        if self._daily_loss >= self.max_daily_loss_usdc:
            logger.warning(f"CIRCUIT BREAKER: Daily loss ${self._daily_loss:.2f} >= ${self.max_daily_loss_usdc}")
            return False

        # Check existing position
        if self.position:
            logger.warning(f"Already have position: {self.position.side} {self.position.size_sol} SOL")
            return False

        # Ranger side format
        ranger_side = "Short" if side == "short" else "Long"

        if self.dry_run:
            logger.info(
                f"DRY RUN RANGER: {ranger_side} {size_sol:.2f} SOL | "
                f"Collateral: ${collateral_usdc:.0f} | Leverage: ~{collateral_usdc * self.leverage / collateral_usdc:.0f}x | "
                f"SL: ${stop_loss:.2f} | TP: ${take_profit:.2f}"
            )
            # Simulate position for tracking
            self.position = RangerPosition(
                side=ranger_side, entry_price=0, size_sol=size_sol,
                collateral_usdc=collateral_usdc, stop_loss=stop_loss,
                take_profit=take_profit, entry_time=datetime.now(timezone.utc).isoformat(),
                strategy=strategy, platform="dry_run", tx_signature="dry_run",
            )
            self._save_state()
            return True

        try:
            # Call Ranger SOR to increase position
            # NOTE: Drift excluded from hackathon due to security events
            # Route through Jupiter and Flash only
            params = {
                "fee_payer": self.wallet.public_key,
                "symbol": "SOL",
                "side": ranger_side,
                "size": size_sol,
                "collateral": collateral_usdc,
                "size_denomination": "SOL",
                "collateral_denomination": "USDC",
                "adjustment_type": "Increase",
                "slippage_bps": self.slippage_bps,
                "target_venues": ["Jupiter", "Flash"],
            }

            result = await self._call_sor("/v1/increase_position", params)
            tx_message = result.get("message")  # base64 encoded transaction
            avg_price = result.get("average_price", 0)

            if not tx_message:
                logger.error(f"No transaction message in response: {result}")
                return False

            # Sign and submit to Solana
            tx_sig = await self.wallet.sign_and_send(tx_message)

            self.position = RangerPosition(
                side=ranger_side,
                entry_price=avg_price,
                size_sol=size_sol,
                collateral_usdc=collateral_usdc,
                stop_loss=stop_loss,
                take_profit=take_profit,
                entry_time=datetime.now(timezone.utc).isoformat(),
                strategy=strategy,
                platform=result.get("meta", {}).get("venues", [{}])[0].get("venue_name", "unknown"),
                tx_signature=tx_sig,
            )
            self._save_state()

            logger.info(
                f"RANGER {ranger_side}: {size_sol:.2f} SOL @ ${avg_price:.2f} | "
                f"Collateral: ${collateral_usdc:.0f} | SL: ${stop_loss:.2f} | TP: ${take_profit:.2f} | "
                f"TX: {tx_sig}"
            )
            return True

        except Exception as e:
            logger.error(f"Ranger open_trade failed: {e}")
            return False

    async def close_position(self, reason: str = "manual") -> bool:
        """Close the current position."""
        if not self.position:
            return False

        ranger_side = self.position.side

        if self.dry_run:
            logger.info(f"DRY RUN RANGER CLOSE ({reason}): {ranger_side} {self.position.size_sol} SOL")
            self.position = None
            self._save_state()
            return True

        try:
            # Close via Jupiter or Flash (Drift excluded from hackathon)
            params = {
                "fee_payer": self.wallet.public_key,
                "symbol": "SOL",
                "side": ranger_side,
                "adjustment_type": "CloseJupiter",  # Jupiter preferred; "CloseFlash" as fallback
                "slippage_bps": self.slippage_bps,
            }

            result = await self._call_sor("/v1/close_position", params)
            tx_message = result.get("message")

            if not tx_message:
                logger.error(f"No transaction in close response: {result}")
                return False

            tx_sig = await self.wallet.sign_and_send(tx_message)
            exit_price = result.get("average_price", 0)

            # Calculate PnL
            if ranger_side == "Long":
                pnl_pct = ((exit_price - self.position.entry_price) / self.position.entry_price) * 100
            else:
                pnl_pct = ((self.position.entry_price - exit_price) / self.position.entry_price) * 100

            pnl_usdc = self.position.collateral_usdc * pnl_pct * self.leverage / 100

            trade = RangerClosedTrade(
                strategy=self.position.strategy,
                side=ranger_side,
                entry_price=self.position.entry_price,
                exit_price=exit_price,
                size_sol=self.position.size_sol,
                collateral_usdc=self.position.collateral_usdc,
                leverage=self.leverage,
                pnl_usdc=round(pnl_usdc, 2),
                pnl_pct=round(pnl_pct, 2),
                entry_time=self.position.entry_time,
                exit_time=datetime.now(timezone.utc).isoformat(),
                exit_reason=reason,
                entry_tx=self.position.tx_signature,
                exit_tx=tx_sig,
            )
            self.closed_trades.append(trade)

            if pnl_usdc < 0:
                self._daily_loss += abs(pnl_usdc)

            logger.info(
                f"RANGER CLOSED ({reason}): {ranger_side} | "
                f"${self.position.entry_price:.2f} -> ${exit_price:.2f} | "
                f"PnL: ${pnl_usdc:+.2f} ({pnl_pct:+.1f}%) | TX: {tx_sig}"
            )

            self.position = None
            self._save_state()
            self._log_trade(trade)
            return True

        except Exception as e:
            logger.error(f"Ranger close failed: {e}")
            return False

    async def check_sl_tp(self, current_price: float) -> bool:
        """Check if SL/TP is hit. Bot must handle this since there are no on-chain SL/TP orders.

        Returns True if position was closed.
        """
        if not self.position:
            return False

        exit_reason = None

        if self.position.side == "Long":
            if current_price <= self.position.stop_loss:
                exit_reason = "stop_loss"
            elif current_price >= self.position.take_profit:
                exit_reason = "take_profit"
        else:  # Short
            if current_price >= self.position.stop_loss:
                exit_reason = "stop_loss"
            elif current_price <= self.position.take_profit:
                exit_reason = "take_profit"

        if exit_reason:
            return await self.close_position(exit_reason)
        return False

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
        state_file = DATA_DIR / "ranger_state.json"
        if state_file.exists():
            try:
                data = json.loads(state_file.read_text())
                if data.get("position"):
                    self.position = RangerPosition(**data["position"])
                self.closed_trades = [RangerClosedTrade(**t) for t in data.get("closed_trades", [])]
                self._daily_loss = data.get("daily_loss", 0)
                self._daily_date = data.get("daily_date", "")
            except Exception as e:
                logger.error(f"Failed to load ranger state: {e}")

    def _save_state(self):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        state_file = DATA_DIR / "ranger_state.json"
        data = {
            "position": asdict(self.position) if self.position else None,
            "closed_trades": [asdict(t) for t in self.closed_trades[-200:]],
            "daily_loss": self._daily_loss,
            "daily_date": self._daily_date,
        }
        state_file.write_text(json.dumps(data, indent=2))

    def _log_trade(self, trade: RangerClosedTrade):
        trades = []
        if RANGER_LOG.exists():
            try:
                trades = json.loads(RANGER_LOG.read_text())
            except Exception:
                pass
        trades.append(asdict(trade))
        RANGER_LOG.write_text(json.dumps(trades, indent=2))

    async def close_client(self):
        await self._client.aclose()
