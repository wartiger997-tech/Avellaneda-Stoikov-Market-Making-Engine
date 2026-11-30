"""Tests for the deterministic local matching engine."""
import unittest
from decimal import Decimal

from a3_avellaneda_mm.config import AvellanedaConfig
from a3_avellaneda_mm.simulator import LocalMatchingEngine
from a3_avellaneda_mm.types import Order, Side


class TestLocalMatchingEngine(unittest.TestCase):
    def setUp(self):
        self.cfg = AvellanedaConfig(
            trading_pair="ETH-USDC",
            base_asset="ETH",
            quote_asset="USDC",
            default_book_depth=Decimal("100"),
            market_order_size_min=Decimal("10"),
            market_order_size_max=Decimal("20"),
            price_tick_size=Decimal("0.01"),
            qty_tick_size=Decimal("0.001"),
            seed=123,
        )
        self.engine = LocalMatchingEngine(self.cfg)

    def test_deterministic_price_evolution(self):
        prices = [self.engine.step() for _ in range(20)]
        self.assertTrue(all(p > 0 for p in prices))
        # Reset with same seed should reproduce identical prices.
        engine2 = LocalMatchingEngine(self.cfg)
        prices2 = [engine2.step() for _ in range(20)]
        self.assertEqual(prices, prices2)

    def test_client_order_fill_updates_status(self):
        order = Order(
            id="t1",
            client_order_id="t1",
            side=Side.SELL,
            price=self.engine.best_ask,
            size=Decimal("1"),
        )
        fills = []
        self.engine.add_fill_callback(lambda o, p, s, f: fills.append((o.id, s)))
        self.engine.add_order(order)

        # Step until a market order hits the ask side.
        for _ in range(300):
            self.engine.step()
            if order.status.name == "FILLED":
                break

        self.assertEqual(order.status.name, "FILLED")
        self.assertTrue(len(fills) > 0)

    def test_order_lifecycle(self):
        order = Order(
            id="t2",
            client_order_id="t2",
            side=Side.BUY,
            price=self.engine.best_bid,
            size=Decimal("0.5"),
        )
        self.engine.add_order(order)
        self.assertEqual(order.status.name, "OPEN")
        self.engine.cancel_order(order.id)
        self.assertEqual(order.status.name, "CANCELLED")


if __name__ == "__main__":
    unittest.main()
