"""Optional testnet price feed for the dry-run connector.

The dry-run connector never submits live orders.  It uses a public testnet
rest endpoint only to obtain a mid-price, then runs fills through the local
matching engine so capital is never at risk.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from decimal import Decimal
from typing import Optional


class TestnetPriceFeed:
    """Public Binance testnet ticker price (no API key required)."""

    def __init__(self, symbol: str = "ETHUSDT", testnet: bool = True):
        self.symbol = symbol.upper()
        self.testnet = testnet
        self._last_price: Optional[Decimal] = None

    @property
    def url(self) -> str:
        if self.testnet:
            return f"https://testnet.binance.vision/api/v3/ticker/price?symbol={self.symbol}"
        return f"https://api.binance.com/api/v3/ticker/price?symbol={self.symbol}"

    def fetch(self) -> Optional[Decimal]:
        try:
            with urllib.request.urlopen(self.url, timeout=5) as response:
                data = json.loads(response.read().decode())
                price = Decimal(str(data.get("price", 0)))
                self._last_price = price
                return price
        except (urllib.error.URLError, json.JSONDecodeError, KeyError) as exc:
            # Network-less environments fall back to the last known price.
            return self._last_price
