"""Tests for risk guardrails."""
import unittest
from decimal import Decimal

from a3_avellaneda_mm.config import AvellanedaConfig
from a3_avellaneda_mm.risk import RiskGuard


class TestRiskGuard(unittest.TestCase):
    def setUp(self):
        cfg = AvellanedaConfig(
            max_position_base=Decimal("10"),
            daily_drawdown_pct=Decimal("10"),
        )
        self.risk = RiskGuard(cfg)

    def test_drawdown_kill_switch(self):
        self.risk.update(Decimal("1000"))
        self.risk.update(Decimal("950"))
        self.assertFalse(self.risk.halted)
        self.risk.update(Decimal("899"))  # 10.1% drawdown
        self.assertTrue(self.risk.halted)

    def test_position_cap_blocks_buy_when_long(self):
        self.assertFalse(self.risk.side_allowed(Decimal("10"), "BUY"))
        self.assertTrue(self.risk.side_allowed(Decimal("10"), "SELL"))

    def test_position_cap_blocks_sell_when_short(self):
        self.assertFalse(self.risk.side_allowed(Decimal("-10"), "SELL"))
        self.assertTrue(self.risk.side_allowed(Decimal("-10"), "BUY"))


if __name__ == "__main__":
    unittest.main()
