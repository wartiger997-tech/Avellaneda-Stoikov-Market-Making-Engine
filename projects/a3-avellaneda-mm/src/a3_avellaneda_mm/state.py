"""Lightweight SQLite persistence for restart safety."""
from __future__ import annotations

import json
import sqlite3
from decimal import Decimal
from typing import Any, Dict, List, Optional

from .types import Order, OrderStatus, Side


class StateStore:
    """Key/value SQLite store for engine state."""

    def __init__(self, path: str = "a3_state.db"):
        self.path = path
        self._init_db()

    def _init_db(self) -> None:
        with sqlite3.connect(self.path) as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS engine_state (key TEXT PRIMARY KEY, value TEXT)"
            )

    def save(self, key: str, value: Any) -> None:
        with sqlite3.connect(self.path) as conn:
            conn.execute(
                "INSERT INTO engine_state (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, json.dumps(value, default=str)),
            )

    def load(self, key: str, default: Any = None) -> Any:
        with sqlite3.connect(self.path) as conn:
            row = conn.execute(
                "SELECT value FROM engine_state WHERE key=?", (key,)
            ).fetchone()
        if row is None:
            return default
        return json.loads(row[0])

    def save_balances(self, balances: Dict[str, Decimal]) -> None:
        self.save("balances", {k: str(v) for k, v in balances.items()})

    def load_balances(self) -> Optional[Dict[str, Decimal]]:
        raw = self.load("balances")
        if raw is None:
            return None
        return {k: Decimal(v) for k, v in raw.items()}

    def _order_to_dict(self, order: Order) -> dict:
        return {
            "id": order.id,
            "client_order_id": order.client_order_id,
            "side": order.side.value,
            "price": str(order.price),
            "size": str(order.size),
            "filled": str(order.filled),
            "status": order.status.name,
            "created_at": order.created_at,
            "updated_at": order.updated_at,
        }

    def _order_from_dict(self, data: dict) -> Order:
        return Order(
            id=data["id"],
            client_order_id=data["client_order_id"],
            side=Side(data["side"]),
            price=Decimal(data["price"]),
            size=Decimal(data["size"]),
            filled=Decimal(data["filled"]),
            status=OrderStatus[data["status"]],
            created_at=data["created_at"],
            updated_at=data["updated_at"],
        )

    def save_orders(self, orders: List[Order]) -> None:
        self.save("orders", [self._order_to_dict(o) for o in orders])

    def load_orders(self) -> List[Order]:
        raw = self.load("orders", [])
        return [self._order_from_dict(o) for o in raw]


class NullStateStore:
    """No-op store for unit tests."""

    def save(self, key: str, value: Any) -> None:
        pass

    def load(self, key: str, default: Any = None) -> Any:
        return default

    def save_balances(self, balances: Dict[str, Decimal]) -> None:
        pass

    def load_balances(self) -> Optional[Dict[str, Decimal]]:
        return None

    def save_orders(self, orders: List[Order]) -> None:
        pass

    def load_orders(self) -> List[Order]:
        return []
