"""Domain types used across the engine."""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum, auto
from typing import Callable, List, Optional


class Side(Enum):
    BUY = "BUY"
    SELL = "SELL"


class OrderStatus(Enum):
    PENDING = auto()
    OPEN = auto()
    PARTIAL = auto()
    FILLED = auto()
    CANCELLED = auto()
    REJECTED = auto()


@dataclass
class Order:
    id: str
    client_order_id: str
    side: Side
    price: Decimal
    size: Decimal
    filled: Decimal = field(default_factory=lambda: Decimal("0"))
    status: OrderStatus = OrderStatus.PENDING
    created_at: float = 0.0
    updated_at: float = 0.0

    @property
    def remaining(self) -> Decimal:
        return self.size - self.filled

    @property
    def is_buy(self) -> bool:
        return self.side == Side.BUY


@dataclass
class Fill:
    order_id: str
    side: Side
    price: Decimal
    size: Decimal
    fee: Decimal
    timestamp: float


@dataclass
class PriceSize:
    price: Decimal
    size: Decimal


@dataclass
class Proposal:
    buys: List[PriceSize] = field(default_factory=list)
    sells: List[PriceSize] = field(default_factory=list)


# Callback signature: order, fill_price, fill_size, fee
FillCallback = Callable[[Order, Decimal, Decimal, Decimal], None]
