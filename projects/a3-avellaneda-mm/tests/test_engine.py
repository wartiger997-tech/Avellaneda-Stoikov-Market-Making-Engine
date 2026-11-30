"""Tests for the Avellaneda-Stoikov engine."""
import unittest
from decimal import Decimal

from a3_avellaneda_mm.config import AvellanedaConfig
from a3_avellaneda_mm.engine import AvellanedaMarketMaker
from a3_avellaneda_mm.exchange import DryRunExchange, LocalExchange


class TestEngine(unittest.TestCase):
    def _config(self) -> AvellanedaConfig:
        return AvellanedaConfig(
            trading_pair="ETH-USDC",
            base_asset="ETH",
            quote_asset="USDC",
            order_amount=Decimal("0.05"),
            risk_factor_gamma=Decimal("0.5"),
            order_amount_shape_factor_eta=Decimal("0.25"),
            min_spread_pct=Decimal("0.01"),
            order_refresh_time=1.0,
            max_order_age=10.0,
            order_refresh_tolerance_pct=Decimal("1"),
            filled_order_delay=2.0,
            inventory_target_base_pct=Decimal("50"),
            volatility_buffer_size=20,
            trading_intensity_buffer_size=20,
            initial_base_balance=Decimal("1"),
            initial_quote_balance=Decimal("5000"),
            max_position_base=Decimal("2"),
            daily_drawdown_pct=Decimal("50"),
            seed=42,
            execution_mode="backtest",
        )

    def test_engine_places_orders_after_warmup(self):
        cfg = self._config()
        ex = LocalExchange(cfg)
        engine = AvellanedaMarketMaker(cfg, exchange=ex)

        for t in range(25):
            engine.tick(float(t))

        open_orders = ex.get_open_orders()
        self.assertTrue(len(open_orders) > 0, "engine should place orders after warmup")

    def test_inventory_changes_over_time(self):
        cfg = self._config()
        cfg.max_position_base = Decimal("10")
        ex = LocalExchange(cfg)
        engine = AvellanedaMarketMaker(cfg, exchange=ex)

        for t in range(200):
            engine.tick(float(t))

        # After many fills inventory should differ from the starting point.
        self.assertNotEqual(ex.get_balance(cfg.base_asset), cfg.initial_base_balance)
        self.assertGreater(len(engine.fills), 0)

    def test_filled_order_delay_defers_replacement(self):
        cfg = self._config()
        cfg.filled_order_delay = 5.0
        ex = LocalExchange(cfg)
        engine = AvellanedaMarketMaker(cfg, exchange=ex)

        # Warm up and place an order.
        for t in range(25):
            engine.tick(float(t))

        # Simulate a fill at the current time.
        fill_time = engine._current_time
        dummy_order = ex.get_open_orders()[0]
        engine._on_fill(dummy_order, dummy_order.price, Decimal("0.01"), Decimal("0"))
        self.assertGreaterEqual(
            engine._create_ts,
            fill_time + cfg.filled_order_delay - 0.001,
        )

    def test_drawdown_kill_switch(self):
        cfg = self._config()
        cfg.daily_drawdown_pct = Decimal("1")
        ex = LocalExchange(cfg)
        engine = AvellanedaMarketMaker(cfg, exchange=ex)

        # Artificially drive portfolio value down by marking a losing fill callback?  Easier:
        # update risk directly with a very low value.
        engine.risk.update(Decimal("1"))  # high water mark = initial portfolio ~5000
        engine.risk.update(Decimal("0"))
        self.assertTrue(engine.risk.halted)

    def test_dry_run_connector_logs_orders(self):
        cfg = self._config()
        cfg.execution_mode = "dry_run"
        ex = DryRunExchange(cfg)
        engine = AvellanedaMarketMaker(cfg, exchange=ex)

        for t in range(25):
            engine.tick(float(t))

        self.assertTrue(len(ex.order_log) > 0)

    def test_replay_fingerprint_deterministic(self):
        cfg = self._config()
        cfg.max_position_base = Decimal("10")
        ex1 = LocalExchange(cfg)
        e1 = AvellanedaMarketMaker(cfg, exchange=ex1)
        for t in range(150):
            e1.tick(float(t))

        ex2 = LocalExchange(cfg)
        e2 = AvellanedaMarketMaker(cfg, exchange=ex2)
        for t in range(150):
            e2.tick(float(t))

        self.assertEqual(e1.replay_fingerprint(), e2.replay_fingerprint())

    def test_latency_recorded(self):
        cfg = self._config()
        ex = LocalExchange(cfg)
        engine = AvellanedaMarketMaker(cfg, exchange=ex)
        for t in range(30):
            engine.tick(float(t))
        self.assertEqual(engine.latency.count, 30)
        self.assertGreaterEqual(engine.latency.stats().max_ns, 0.0)

    def test_metrics_populated(self):
        cfg = self._config()
        cfg.max_position_base = Decimal("10")
        ex = LocalExchange(cfg)
        engine = AvellanedaMarketMaker(cfg, exchange=ex)
        for t in range(200):
            engine.tick(float(t))
        self.assertGreater(engine.metrics.get_counter("orders_placed_total"), 0)
        self.assertIn("a3_mm_orders_placed_total", engine.metrics.render())



if __name__ == "__main__":
    unittest.main()
