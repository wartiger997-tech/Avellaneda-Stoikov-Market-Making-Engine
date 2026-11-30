"""Tests for analytics helpers."""
import unittest
from decimal import Decimal

from a3_avellaneda_mm.analytics import compute_equity_curve, summarize
from a3_avellaneda_mm.types import Fill, Side


class TestAnalytics(unittest.TestCase):
    def test_equity_curve_and_summary(self):
        fills = [
            Fill(order_id="1", side=Side.BUY, price=Decimal("100"), size=Decimal("1"), fee=Decimal("0"), timestamp=1),
            Fill(order_id="2", side=Side.SELL, price=Decimal("101"), size=Decimal("1"), fee=Decimal("0"), timestamp=2),
        ]
        mids = [Decimal("100"), Decimal("101"), Decimal("102")]
        pts = compute_equity_curve(fills, Decimal("0"), Decimal("10000"), mids, Decimal("0"))
        s = summarize(pts)
        self.assertEqual(s["final_inventory"], "0")
        self.assertGreater(Decimal(s["final_equity"]), Decimal("10000"))


if __name__ == "__main__":
    unittest.main()