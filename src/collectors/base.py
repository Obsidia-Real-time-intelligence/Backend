from __future__ import annotations
import logging
import ssl
from abc import ABC, abstractmethod

import aiohttp
import certifi

logger = logging.getLogger(__name__)

# Shared SSL context using certifi root certificates
_ssl_ctx = ssl.create_default_context(cafile=certifi.where())


def create_session() -> aiohttp.ClientSession:
    """Create an aiohttp session with proper SSL certificates."""
    connector = aiohttp.TCPConnector(ssl=_ssl_ctx)
    return aiohttp.ClientSession(connector=connector)


class BaseCollector(ABC):
    """Base class for all data collectors."""

    def __init__(self, name: str):
        self.name = name
        self.logger = logging.getLogger(f"collector.{name}")

    @abstractmethod
    async def collect(self) -> dict:
        """Collect data and return a dict of results."""
        ...

    async def safe_collect(self) -> dict | None:
        try:
            data = await self.collect()
            self.logger.debug(f"{self.name} collected successfully")
            return data
        except Exception as e:
            self.logger.error(f"{self.name} collection failed: {e}")
            return None
