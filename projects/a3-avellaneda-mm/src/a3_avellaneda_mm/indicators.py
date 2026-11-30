"""Trailing indicators reverse-engineered from Hummingbot."""
from __future__ import annotations

import math
from collections import deque
from decimal import Decimal
from typing import Deque, List, Tuple


class InstantVolatilityIndicator:
    """Tick-to-tick volatility.

    vol = sqrt( sum( (p[i] - p[i-1])^2 ) / N )
    """

    def __init__(self, sampling_length: int = 60):
        self._buffer: Deque[float] = deque(maxlen=sampling_length)

    def add_sample(self, price: Decimal | float | str) -> None:
        self._buffer.append(float(price))

    @property
    def current_value(self) -> float:
        arr = list(self._buffer)
        n = len(arr)
        if n < 2:
            return 0.0
        diffs_sq = ((arr[i] - arr[i - 1]) ** 2 for i in range(1, n))
        return math.sqrt(sum(diffs_sq) / n)

    @property
    def is_full(self) -> bool:
        return len(self._buffer) == self._buffer.maxlen


class TradingIntensityIndicator:
    """Exponential trading-intensity fit: lambda(d) = alpha * exp(-kappa * d).

    Hummingbot fits the raw arrival-rate curve with non-linear least squares.
    This clean-room version uses a log-linear least-squares fit so it has no
    external dependencies.
    """

    def __init__(self, sampling_length: int = 60):
        self.sampling_length = sampling_length
        self._quotes: List[dict] = []
        self._samples: List[Tuple[float, float]] = []  # (distance, amount)
        self._pending_trades: List[dict] = []

    def add_quote(self, timestamp: float, price: Decimal | float) -> None:
        self._quotes.append({"timestamp": timestamp, "price": float(price)})
        # Keep only the most recent quotes needed for trade pairing.
        if len(self._quotes) > self.sampling_length * 2:
            self._quotes = self._quotes[-self.sampling_length:]

    def register_trade(self, timestamp: float, price: Decimal | float, amount: Decimal | float) -> None:
        self._pending_trades.append(
            {"timestamp": timestamp, "price": float(price), "amount": float(amount)}
        )

    def calculate(self, timestamp: float, mid_price: Decimal | float) -> Tuple[Decimal, Decimal]:
        """Process pending trades, prune samples, and return (alpha, kappa)."""
        self.add_quote(timestamp, mid_price)

        for trade in self._pending_trades:
            # Match the trade to the most recent quote that happened *before* the trade.
            quote_price = None
            for q in reversed(self._quotes):
                if q["timestamp"] < trade["timestamp"]:
                    quote_price = q["price"]
                    break
            if quote_price is not None:
                distance = abs(trade["price"] - quote_price)
                self._samples.append((distance, trade["amount"]))

        self._pending_trades = []

        if len(self._samples) > self.sampling_length:
            self._samples = self._samples[-self.sampling_length:]

        return self.current_value

    @property
    def current_value(self) -> Tuple[Decimal, Decimal]:
        """Return (alpha, kappa).  Falls back to zeroes if not enough samples."""
        if len(self._samples) < 2:
            return (Decimal("0"), Decimal("0"))

        buckets: dict[float, float] = {}
        for distance, amount in self._samples:
            buckets[distance] = buckets.get(distance, 0.0) + amount

        if len(buckets) < 2:
            return (Decimal("0"), Decimal("0"))

        xs = sorted(buckets.keys())
        ys = [math.log(max(buckets[x], 1e-12)) for x in xs]

        n = len(xs)
        x_mean = sum(xs) / n
        y_mean = sum(ys) / n
        numerator = sum((xs[i] - x_mean) * (ys[i] - y_mean) for i in range(n))
        denominator = sum((xs[i] - x_mean) ** 2 for i in range(n))

        if denominator == 0:
            return (Decimal("0"), Decimal("0"))

        kappa = -numerator / denominator
        if kappa <= 0 or not math.isfinite(kappa):
            return (Decimal("0"), Decimal("0"))

        ln_alpha = y_mean + kappa * x_mean
        if not math.isfinite(ln_alpha):
            return (Decimal("0"), Decimal("0"))
        # Guard against overflow in exp().
        ln_alpha = max(min(ln_alpha, 700.0), -700.0)
        try:
            alpha = math.exp(ln_alpha)
        except OverflowError:
            return (Decimal("0"), Decimal("0"))
        return (Decimal(str(alpha)), Decimal(str(kappa)))
