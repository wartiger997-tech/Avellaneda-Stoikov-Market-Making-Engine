"""Tick-to-signal latency tracking with percentile histograms.

Production HFT systems are judged on tail latency, not the mean.  This module
records per-tick processing latency (in nanoseconds) into a fixed-size ring and
reports p50 / p90 / p99 / p99.9 plus min/max/mean.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass
from typing import Deque, List


@dataclass
class LatencyStats:
    count: int
    p50_ns: float
    p90_ns: float
    p99_ns: float
    p999_ns: float
    min_ns: float
    max_ns: float
    mean_ns: float

    def as_dict(self) -> dict:
        return {
            "count": self.count,
            "p50_ns": round(self.p50_ns, 3),
            "p90_ns": round(self.p90_ns, 3),
            "p99_ns": round(self.p99_ns, 3),
            "p999_ns": round(self.p999_ns, 3),
            "min_ns": round(self.min_ns, 3),
            "max_ns": round(self.max_ns, 3),
            "mean_ns": round(self.mean_ns, 3),
        }


class LatencyTracker:
    """Fixed-size ring buffer of nanosecond latencies."""

    def __init__(self, window: int = 100_000):
        self.window = window
        self._buf: Deque[float] = deque(maxlen=window)
        self._total = 0
        self._count_all = 0

    def record(self, ns: float) -> None:
        self._buf.append(float(ns))
        self._total += float(ns)
        self._count_all += 1

    @property
    def count(self) -> int:
        return self._count_all

    def _percentile(self, sorted_vals: List[float], pct: float) -> float:
        if not sorted_vals:
            return 0.0
        if len(sorted_vals) == 1:
            return sorted_vals[0]
        # Nearest-rank method.
        rank = math.ceil(pct / 100.0 * len(sorted_vals))
        rank = max(1, min(rank, len(sorted_vals)))
        return sorted_vals[rank - 1]

    def stats(self) -> LatencyStats:
        vals = sorted(self._buf)
        n = len(vals)
        if n == 0:
            return LatencyStats(0, 0, 0, 0, 0, 0, 0, 0)
        mean = (sum(vals) / n) if n else 0.0
        return LatencyStats(
            count=self._count_all,
            p50_ns=self._percentile(vals, 50),
            p90_ns=self._percentile(vals, 90),
            p99_ns=self._percentile(vals, 99),
            p999_ns=self._percentile(vals, 99.9),
            min_ns=vals[0],
            max_ns=vals[-1],
            mean_ns=mean,
        )

    def reset(self) -> None:
        self._buf.clear()
        self._total = 0.0
        self._count_all = 0