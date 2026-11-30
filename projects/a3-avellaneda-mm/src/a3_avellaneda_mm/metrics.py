"""Lightweight Prometheus-style metrics registry.

Counters and gauges are stored in a thread-safe-enough dict (single-threaded
engine) and exported in the Prometheus text exposition format for scraping.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Dict


@dataclass
class MetricsRegistry:
    prefix: str = "a3_mm"
    _counters: Dict[str, float] = field(default_factory=dict)
    _gauges: Dict[str, float] = field(default_factory=dict)

    def inc(self, name: str, value: float = 1.0) -> None:
        self._counters[name] = self._counters.get(name, 0.0) + value

    def set_gauge(self, name: str, value: float) -> None:
        self._gauges[name] = float(value)

    def set_gauge_decimal(self, name: str, value: Decimal) -> None:
        self._gauges[name] = float(value)

    def get_counter(self, name: str) -> float:
        return self._counters.get(name, 0.0)

    def get_gauge(self, name: str) -> float:
        return self._gauges.get(name, 0.0)

    def render(self) -> str:
        """Render in Prometheus text exposition format."""
        lines = []
        for name, value in sorted(self._counters.items()):
            full = f"{self.prefix}_{name}"
            lines.append(f"# TYPE {full} counter")
            lines.append(f"{full} {value}")
        for name, value in sorted(self._gauges.items()):
            full = f"{self.prefix}_{name}"
            lines.append(f"# TYPE {full} gauge")
            lines.append(f"{full} {value}")
        return "\n".join(lines) + "\n"

    def snapshot(self) -> dict:
        out = {}
        for k, v in self._counters.items():
            out[f"{self.prefix}_{k}"] = v
        for k, v in self._gauges.items():
            out[f"{self.prefix}_{k}"] = v
        return out