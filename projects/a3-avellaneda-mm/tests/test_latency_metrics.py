"""Tests for latency tracking and metrics."""
import unittest

from a3_avellaneda_mm.latency import LatencyTracker
from a3_avellaneda_mm.metrics import MetricsRegistry


class TestLatencyTracker(unittest.TestCase):
    def test_percentiles(self):
        lt = LatencyTracker(window=1000)
        for i in range(1, 101):
            lt.record(float(i))
        s = lt.stats()
        self.assertEqual(s.count, 100)
        self.assertGreaterEqual(s.p99_ns, s.p50_ns)
        self.assertGreaterEqual(s.max_ns, s.p99_ns)
        self.assertEqual(s.min_ns, 1.0)
        self.assertEqual(s.max_ns, 100.0)

    def test_empty(self):
        s = LatencyTracker().stats()
        self.assertEqual(s.count, 0)
        self.assertEqual(s.p50_ns, 0.0)

    def test_window_ring(self):
        lt = LatencyTracker(window=5)
        for i in range(100):
            lt.record(float(i))
        # count_all tracks all, but window only keeps last 5.
        self.assertEqual(lt.count, 100)
        self.assertEqual(lt.stats().max_ns, 99.0)


class TestMetrics(unittest.TestCase):
    def test_counter_and_gauge(self):
        m = MetricsRegistry(prefix="test")
        m.inc("fills_total")
        m.inc("fills_total", 2)
        m.set_gauge("inventory", 1.5)
        self.assertEqual(m.get_counter("fills_total"), 3)
        self.assertEqual(m.get_gauge("inventory"), 1.5)
        text = m.render()
        self.assertIn("test_fills_total 3", text)
        self.assertIn("test_inventory 1.5", text)

    def test_snapshot(self):
        m = MetricsRegistry(prefix="x")
        m.inc("a")
        snap = m.snapshot()
        self.assertEqual(snap["x_a"], 1.0)


if __name__ == "__main__":
    unittest.main()