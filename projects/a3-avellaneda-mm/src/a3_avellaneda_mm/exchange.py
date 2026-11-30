"""Exchange abstraction and local paper exchange."""
from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from decimal import Decimal
from typing import Callable, List, Optional

logger = logging.getLogger(__name__)

from .feed import TestnetPriceFeed
from .simulator import LocalMatchingEngine
from .types import FillCallback, Order, OrderStatus, Side
from .utils import generate_client_order_id, quantize_price, quantize_size


class ExchangeProtocol(ABC):
    """Minimal interface needed by the market-making engine."""

    @abstractmethod
    def poll(self, timestamp: float) -> Decimal:
        """Advance to ``timestamp`` and return the current mid price."""
        ...

    @abstractmethod
    def get_mid_price(self) -> Decimal:
        ...

    @abstractmethod
    def get_balance(self, asset: str) -> Decimal:
        ...

    @abstractmethod
    def get_available_balance(self, asset: str) -> Decimal:
        ...

    @abstractmethod
    def place_limit_order(self, side: Side, price: Decimal, size: Decimal) -> Order:
        ...

    @abstractmethod
    def cancel_order(self, order_id: str) -> bool:
        ...

    @abstractmethod
    def get_open_orders(self) -> List[Order]:
        ...

    @abstractmethod
    def get_recent_trades(self, n: Optional[int] = None) -> List[dict]:
        ...

    @abstractmethod
    def get_fee(self, side: Side, size: Decimal, price: Decimal) -> Decimal:
        """Return absolute fee amount (negative for rebates)."""
        ...

    @abstractmethod
    def set_fill_callback(self, callback: FillCallback) -> None:
        ...


class LocalExchange(ExchangeProtocol):
    """Paper exchange backed by the deterministic local matching engine."""

    def __init__(self, config):
        self.cfg = config
        self.engine = LocalMatchingEngine(config)
        self._balances = {
            config.base_asset: config.initial_base_balance,
            config.quote_asset: config.initial_quote_balance,
        }
        self._fill_callback: Optional[FillCallback] = None
        self._mid_history: list = []
        self.engine.add_fill_callback(self._on_engine_fill)

    def _on_engine_fill(self, order: Order, price: Decimal, size: Decimal, fee: Decimal) -> None:
        if order.side == Side.BUY:
            self._balances[self.cfg.base_asset] += size
            self._balances[self.cfg.quote_asset] -= price * size + fee
        else:
            self._balances[self.cfg.base_asset] -= size
            self._balances[self.cfg.quote_asset] += price * size - fee

        if self._fill_callback is not None:
            self._fill_callback(order, price, size, fee)

    def poll(self, timestamp: float) -> Decimal:
        # Local engine advances one discrete step per poll.
        mid = self.engine.step()
        self._mid_history.append(mid)
        if self.cfg.latency_injection_ms > 0:
            self._sleep_ms(self.cfg.latency_injection_ms)
        return mid

    @staticmethod
    def _sleep_ms(ms: float) -> None:
        import time as _time

        _time.sleep(ms / 1000.0)

    def get_mid_price(self) -> Decimal:
        return self.engine.mid_price

    def get_balance(self, asset: str) -> Decimal:
        return self._balances.get(asset, Decimal("0"))

    def get_available_balance(self, asset: str) -> Decimal:
        balance = self.get_balance(asset)
        locked = Decimal("0")
        for order in self.get_open_orders():
            if order.side == Side.BUY and asset == self.cfg.quote_asset:
                locked += order.remaining * order.price
            elif order.side == Side.SELL and asset == self.cfg.base_asset:
                locked += order.remaining
        return balance - locked

    def place_limit_order(self, side: Side, price: Decimal, size: Decimal) -> Order:
        price = quantize_price(price, self.cfg.price_tick_size)
        size = quantize_size(size, self.cfg.qty_tick_size)
        order = Order(
            id=generate_client_order_id(),
            client_order_id=generate_client_order_id(),
            side=side,
            price=price,
            size=size,
        )
        self.engine.add_order(order)
        return order

    def cancel_order(self, order_id: str) -> bool:
        return self.engine.cancel_order(order_id)

    def get_open_orders(self) -> List[Order]:
        return self.engine.get_open_orders()

    def get_recent_trades(self, n: Optional[int] = None) -> List[dict]:
        return self.engine.get_recent_trades(n)

    def get_fee(self, side: Side, size: Decimal, price: Decimal) -> Decimal:
        return self.cfg.maker_fee_pct / Decimal("100") * price * size

    def set_fill_callback(self, callback: FillCallback) -> None:
        self._fill_callback = callback


class DryRunExchange(LocalExchange):
    """Paper exchange that logs every order and can pull a testnet mid-price.

    No order is ever routed to a real exchange.  Fills are produced by the same
    deterministic local matching engine used in backtests, so the strategy can
    be exercised against live market data without capital at risk.
    """

    def __init__(self, config):
        super().__init__(config)
        self._order_log: list = []
        self._use_testnet_feed = config.execution_mode == "dry_run"
        self._feed = TestnetPriceFeed(
            symbol=config.trading_pair.replace("-", ""),
            testnet=True,
        )

    def poll(self, timestamp: float) -> Decimal:
        if self._use_testnet_feed:
            live_mid = self._feed.fetch()
            if live_mid is not None:
                self.engine.best_bid = quantize_price(
                    live_mid - self.cfg.price_tick_size / Decimal("2"),
                    self.cfg.price_tick_size,
                )
                self.engine.best_ask = quantize_price(
                    live_mid + self.cfg.price_tick_size / Decimal("2"),
                    self.cfg.price_tick_size,
                )
        mid = self.engine.step()
        self._mid_history.append(mid)
        return mid

    def place_limit_order(self, side: Side, price: Decimal, size: Decimal) -> Order:
        order = super().place_limit_order(side, price, size)
        self._order_log.append(
            {
                "timestamp": self.engine.time,
                "side": side.value,
                "price": str(price),
                "size": str(size),
                "client_order_id": order.client_order_id,
            }
        )
        logger.info(
            "[DRY-RUN] %s %s %s @ %s",
            order.client_order_id,
            side.value,
            size,
            price,
        )
        return order

    @property
    def order_log(self) -> list:
        return list(self._order_log)
