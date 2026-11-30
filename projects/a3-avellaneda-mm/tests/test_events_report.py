"""Tests for events, report, and pre-trade risk."""
import json
import os
import tempfile
import unittest
from decimal import Decimal

from a3_avellaneda_mm.config import AvellanedaConfig
from a3_avellaneda_mm.events import JsonlEventLogger
from a3_avellaneda_mm.report import render_markdown
from a3_avellaneda_mm.risk import RiskGuard


class TestEventLogger(unittest.TestCase):
    def test_jsonl_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "events.jsonl")
            log = JsonlEventLogger(path)
            log.emit("NEW", order_id="1", price="100")
            log.emit("FILL", order_id="1", size="0.1")
            log.close()
            with open(path) as fh:
                lines = [json.loads(x) for x in fh if x.strip()]
            self.assertEqual(lines[0]["event"], "NEW")
            self.assertEqual(lines[1]["event"], "FILL")

    def test_null_logger_does_not_raise(self):
        log = JsonlEventLogger(None)
        log.emit("X", a=1)
        log.close()


class TestReport(unittest.TestCase):
    def test_render_contains_sections(self):
        md = render_markdown(
            {
                "inventory": "1",
                "latency": {"count": 3, "p50_ns": 10, "p99_ns": 20, "p999_ns": 30,
                            "p90_ns": 15, "min_ns": 1, "max_ns": 30, "mean_ns": 12},
                "analytics": {"final_equity": "100", "max_drawdown_pct": "1", "final_inventory": "0"},
            },
            {"mode": "backtest", "ticks": 10, "seed": 42, "trading_pair": "ETH-USDC"},
        )
        self.assertIn("# Project A3", md)
        self.assertIn("## Portfolio", md)
        self.assertIn("## Tick Latency", md)


class TestPreTradeRisk(unittest.TestCase):
    def setUp(self):
        self.cfg = AvellanedaConfig(max_order_size=Decimal("1"), max_price_deviation_pct=Decimal("5"))
        self.risk = RiskGuard(self.cfg)

    def test_fat_finger(self):
        self.assertTrue(self.risk.fat_finger_reject(Decimal("2")))
        self.assertFalse(self.risk.fat_finger_reject(Decimal("0.5")))

    def test_price_band(self):
        mid = Decimal("100")
        self.assertFalse(self.risk.price_band_reject(Decimal("101"), mid))
        self.assertTrue(self.risk.price_band_reject(Decimal("200"), mid))

    def test_idempotency(self):
        self.assertFalse(self.risk.is_duplicate_client_id("abc"))
        self.risk.register_client_id("abc")
        self.assertTrue(self.risk.is_duplicate_client_id("abc"))


if __name__ == "__main__":
    unittest.main()