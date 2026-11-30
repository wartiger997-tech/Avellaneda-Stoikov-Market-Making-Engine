"""Tests for trailing indicators."""
import math
import unittest
from decimal import Decimal

from a3_avellaneda_mm.indicators import InstantVolatilityIndicator, TradingIntensityIndicator


class TestInstantVolatility(unittest.TestCase):
    def test_increases_with_larger_jumps(self):
        ind = InstantVolatilityIndicator(sampling_length=4)
        for p in [100, 101, 100, 102]:
            ind.add_sample(p)
        vol1 = ind.current_value

        ind2 = InstantVolatilityIndicator(sampling_length=4)
        for p in [100, 110, 100, 110]:
            ind2.add_sample(p)
        vol2 = ind2.current_value

        self.assertGreater(vol2, vol1)

    def test_formula_matches_expected(self):
        ind = InstantVolatilityIndicator(sampling_length=4)
        samples = [100, 101, 100, 102]
        for p in samples:
            ind.add_sample(p)
        # diffs: 1, -1, 2 -> squares 1,1,4 sum=6; /4 -> sqrt(1.5)
        self.assertAlmostEqual(ind.current_value, math.sqrt(1.5), places=10)

    def test_not_ready_with_few_samples(self):
        ind = InstantVolatilityIndicator(sampling_length=10)
        self.assertFalse(ind.is_full)
        self.assertEqual(ind.current_value, 0.0)


class TestTradingIntensity(unittest.TestCase):
    def test_exponential_fit(self):
        ind = TradingIntensityIndicator(sampling_length=100)
        # Synthetic trades: lambda(d) = 10 * exp(-2*d)
        alpha_true, kappa_true = 10.0, 2.0
        for i in range(30):
            d = 0.05 * i
            amount = alpha_true * math.exp(-kappa_true * d)
            ts = float(i) + 0.1
            ind.add_quote(ts, Decimal("100"))
            ind.register_trade(ts, Decimal(str(100 + d)), amount)
            ind.calculate(ts, Decimal("100"))

        alpha, kappa = ind.current_value
        self.assertAlmostEqual(float(alpha), alpha_true, delta=1.0)
        self.assertAlmostEqual(float(kappa), kappa_true, delta=0.5)

    def test_fallback_when_no_data(self):
        ind = TradingIntensityIndicator(sampling_length=10)
        alpha, kappa = ind.current_value
        self.assertEqual(alpha, Decimal("0"))
        self.assertEqual(kappa, Decimal("0"))


if __name__ == "__main__":
    unittest.main()
