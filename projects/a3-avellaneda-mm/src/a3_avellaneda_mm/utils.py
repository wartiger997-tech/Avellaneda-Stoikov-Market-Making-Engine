"""Small helpers for rounding and id generation."""
from __future__ import annotations

import uuid
from decimal import Decimal, ROUND_DOWN


def quantize_price(price: Decimal, tick_size: Decimal) -> Decimal:
    """Round price down to the nearest tick."""
    if tick_size <= 0:
        return price
    return (price / tick_size).quantize(Decimal("1"), rounding=ROUND_DOWN) * tick_size


def quantize_size(size: Decimal, lot_size: Decimal) -> Decimal:
    """Round size down to the nearest lot."""
    if lot_size <= 0:
        return size
    return (size / lot_size).quantize(Decimal("1"), rounding=ROUND_DOWN) * lot_size


def generate_client_order_id(prefix: str = "a3") -> str:
    """Generate an idempotent, human-readable client order id."""
    return f"{prefix}-{uuid.uuid4().hex[:12]}"
