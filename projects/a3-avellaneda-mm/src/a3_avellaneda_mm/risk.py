"""Risk guardrails: position caps, drawdown kill-switch, and pre-trade checks."""
from __future__ import annotations

from decimal import Decimal
from typing import Optional, Set

from .config import AvellanedaConfig


class RiskGuard:
    def __init__(self, config: AvellanedaConfig):
        self.cfg = config
        self.high_water_mark: Optional[Decimal] = None
        self.halted = False
        self.halt_reason: Optional[str] = None
        # Latched kill-switch: once halted, stay halted until reset().
        self._latched = False
        # Idempotency guard: client_order_ids already accepted this session.
        self._seen_client_ids: Set[str] = set()

    def update(self, portfolio_value: Decimal) -> None:
        if self.halted:
            return
        if self.high_water_mark is None or portfolio_value > self.high_water_mark:
            self.high_water_mark = portfolio_value
            return
        if self.high_water_mark > 0:
            drawdown = (self.high_water_mark - portfolio_value) / self.high_water_mark
            if drawdown >= self.cfg.daily_drawdown_pct / Decimal("100"):
                self.halted = True
                self._latched = True
                self.halt_reason = (
                    f"Daily drawdown kill-switch: {drawdown*100:.2f}% >= "
                    f"{self.cfg.daily_drawdown_pct}%"
                )

    def reset(self) -> None:
        self.halted = False
        self.halt_reason = None
        self._latched = False
        self.high_water_mark = None

    def position_cap_breached(self, base_position: Decimal) -> bool:
        return abs(base_position) >= self.cfg.max_position_base

    def side_allowed(self, base_position: Decimal, side: str) -> bool:
        if self.cfg.max_position_base == 0:
            return True
        if side == "BUY" and base_position >= self.cfg.max_position_base:
            return False
        if side == "SELL" and base_position <= -self.cfg.max_position_base:
            return False
        return True

    # ------------------------------------------------------ pre-trade checks
    def is_duplicate_client_id(self, client_order_id: str) -> bool:
        return client_order_id in self._seen_client_ids

    def register_client_id(self, client_order_id: str) -> None:
        self._seen_client_ids.add(client_order_id)

    def fat_finger_reject(self, size: Decimal) -> bool:
        """Reject orders whose size exceeds the hard max-order-size cap."""
        return size > self.cfg.max_order_size

    def price_band_reject(self, price: Decimal, mid: Decimal) -> bool:
        """Reject quotes that deviate from mid by more than the allowed band."""
        if mid <= 0:
            return True
        dev = abs(price - mid) / mid
        return dev > self.cfg.max_price_deviation_pct / Decimal("100")