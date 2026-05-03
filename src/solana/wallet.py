"""
Solana Wallet Manager

Loads keypair, signs transactions, submits to Solana RPC.
Used by the Ranger executor to sign trade transactions.
"""
from __future__ import annotations

import base64
import json
import logging
from pathlib import Path
from typing import Optional

from solders.keypair import Keypair
from solders.transaction import VersionedTransaction
from solders.message import to_bytes_versioned
from solana.rpc.async_api import AsyncClient
from solana.rpc.commitment import Confirmed

logger = logging.getLogger("solana.wallet")

DEFAULT_RPC = "https://api.mainnet-beta.solana.com"


class SolanaWallet:
    """Manages a Solana keypair and transaction signing."""

    def __init__(self, keypair_path: str | None = None, private_key: str | None = None,
                 rpc_url: str = DEFAULT_RPC):
        self.rpc_url = rpc_url
        self._client: Optional[AsyncClient] = None

        if keypair_path:
            self._keypair = self._load_keypair_file(keypair_path)
        elif private_key:
            self._keypair = self._load_private_key(private_key)
        else:
            raise ValueError("Provide either keypair_path or private_key")

        self.public_key = str(self._keypair.pubkey())
        logger.info(f"Wallet loaded: {self.public_key}")

    @staticmethod
    def _load_keypair_file(path: str) -> Keypair:
        """Load keypair from a Solana CLI JSON file (array of 64 bytes)."""
        data = json.loads(Path(path).read_text())
        return Keypair.from_bytes(bytes(data))

    @staticmethod
    def _load_private_key(key: str) -> Keypair:
        """Load keypair from base58-encoded private key."""
        import base58 as b58
        return Keypair.from_bytes(b58.b58decode(key))

    async def get_client(self) -> AsyncClient:
        if self._client is None:
            self._client = AsyncClient(self.rpc_url)
        return self._client

    async def sign_and_send(self, base64_tx: str) -> str:
        """Sign a base64-encoded transaction and submit to Solana.

        The Ranger SOR API returns unsigned versioned transactions as base64.
        We deserialize, sign with our keypair, and send.

        Returns the transaction signature.
        """
        # Decode the base64 transaction
        tx_bytes = base64.b64decode(base64_tx)
        tx = VersionedTransaction.from_bytes(tx_bytes)

        # Sign the transaction
        tx.sign([self._keypair])

        client = await self.get_client()

        # Send the signed transaction
        resp = await client.send_transaction(tx)

        if resp.value:
            sig = str(resp.value)
            logger.info(f"Transaction sent: {sig}")
            return sig
        else:
            raise RuntimeError(f"Failed to send transaction: {resp}")

    async def get_sol_balance(self) -> float:
        """Get SOL balance for gas."""
        client = await self.get_client()
        resp = await client.get_balance(self._keypair.pubkey())
        return resp.value / 1e9  # lamports to SOL

    async def close(self):
        if self._client:
            await self._client.close()
            self._client = None
