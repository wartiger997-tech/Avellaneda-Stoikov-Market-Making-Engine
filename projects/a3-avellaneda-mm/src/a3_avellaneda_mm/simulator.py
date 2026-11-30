"""Deterministic local matching engine reverse-engineered from the HFT simulator."""
from __future__ import annotations

import random
from decimal import Decimal
from typing import Callable, List, Optional

from .types import FillCallback, Order, OrderStatus, Side
from .utils import generate_client_order_id, quantize_size


class LocalMatchingEngine:
    """Level-1 order book with external market flow and client-order matching.

    Each step generates a random market order that consumes depth.  When depth
    on a side is exhausted the price shifts by one tick and depth resets.
    Client limit orders resting at the best price are matched before the
    external depth is consumed.
    """

    def __init__(self, config):
        self.cfg = config
        self.time: float = 0.0
        self.rng = random.Random(config.seed)

        self.best_bid: Decimal = Decimal("100")
        self.best_ask: Decimal = Decimal("100.01")
        self.bid_depth: Decimal = config.default_book_depth
        self.ask_depth: Decimal = config.default_book_depth

        self.own_orders: List[Order] = []
        self.external_trades: List[dict] = []
        self.fill_callbacks: List[FillCallback] = []

    @property
    def mid_price(self) -> Decimal:
        return (self.best_bid + self.best_ask) / Decimal("2")

    def add_fill_callback(self, callback: FillCallback) -> None:
        self.fill_callbacks.append(callback)

    def add_order(self, order: Order) -> None:
        order.status = OrderStatus.OPEN
        order.created_at = self.time
        order.updated_at = self.time
        self.own_orders.append(order)

    def cancel_order(self, order_id: str) -> bool:
        for order in self.own_orders:
            if order.id == order_id and order.status in (OrderStatus.OPEN, OrderStatus.PARTIAL):
                order.status = OrderStatus.CANCELLED
                order.updated_at = self.time
                return True
        return False

    def get_open_orders(self) -> List[Order]:
        return [o for o in self.own_orders if o.status in (OrderStatus.OPEN, OrderStatus.PARTIAL)]

    def get_recent_trades(self, n: Optional[int] = None) -> List[dict]:
        trades = self.external_trades
        if n is not None:
            trades = trades[-n:]
        return trades

    def step(self, dt: float = 1.0) -> Decimal:
        """Advance the market by one time step and return the new mid price."""
        self.time += dt

        side = Side.BUY if self.rng.random() < 0.5 else Side.SELL
        raw_qty = self.rng.uniform(
            float(self.cfg.market_order_size_min), float(self.cfg.market_order_size_max)
        )
        qty = quantize_size(Decimal(str(raw_qty)), self.cfg.qty_tick_size)

        self._process_market_order(side, qty)
        return self.mid_price

    def _process_market_order(self, side: Side, qty: Decimal) -> None:
        if side == Side.BUY:
            price = self.best_ask
            qty = self._match_own_orders(Side.SELL, price, qty)
            if qty > 0:
                if self.ask_depth > qty:
                    self.ask_depth -= qty
                    self.external_trades.append(
                        {"timestamp": self.time, "price": price, "amount": qty, "side": "buy"}
                    )
                else:
                    consumed = self.ask_depth
                    self.external_trades.append(
                        {
                            "timestamp": self.time,
                            "price": price,
                            "amount": consumed,
                            "side": "buy",
                        }
                    )
                    qty -= self.ask_depth
                    self.ask_depth = Decimal("0")
                    self._shift_price_up()
        else:
            price = self.best_bid
            qty = self._match_own_orders(Side.BUY, price, qty)
            if qty > 0:
                if self.bid_depth > qty:
                    self.bid_depth -= qty
                    self.external_trades.append(
                        {"timestamp": self.time, "price": price, "amount": qty, "side": "sell"}
                    )
                else:
                    consumed = self.bid_depth
                    self.external_trades.append(
                        {
                            "timestamp": self.time,
                            "price": price,
                            "amount": consumed,
                            "side": "sell",
                        }
                    )
                    qty -= self.bid_depth
                    self.bid_depth = Decimal("0")
                    self._shift_price_down()

    def _match_own_orders(self, side: Side, price: Decimal, qty: Decimal) -> Decimal:
        """Fill resting client orders at ``price`` on ``side``.  Returns remaining qty."""
        candidates = [o for o in self.own_orders if o.side == side and o.status in (OrderStatus.OPEN, OrderStatus.PARTIAL)]
        # Simple FIFO based on creation time.
        candidates.sort(key=lambda o: o.created_at)
        for order in candidates:
            if qty <= 0:
                break
            if order.price != price:
                continue
            fill = min(order.remaining, qty)
            if fill <= 0:
                continue
            order.filled += fill
            qty -= fill
            if order.remaining <= 0:
                order.status = OrderStatus.FILLED
            else:
                order.status = OrderStatus.PARTIAL
            order.updated_at = self.time
            fee = self.cfg.maker_fee_pct / Decimal("100") * price * fill
            for cb in self.fill_callbacks:
                cb(order, price, fill, fee)
        return qty

    def _shift_price_up(self) -> None:
        self.best_bid += self.cfg.price_tick_size
        self.best_ask += self.cfg.price_tick_size
        self.bid_depth = self.ask_depth = self.cfg.default_book_depth

    def _shift_price_down(self) -> None:
        self.best_bid -= self.cfg.price_tick_size
        self.best_ask -= self.cfg.price_tick_size
        self.bid_depth = self.ask_depth = self.cfg.default_book_depth
