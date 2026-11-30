"""Configuration object with validation."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Optional


@dataclass
class AvellanedaConfig:
    """Runtime configuration for the Avellaneda-Stoikov engine.

    Defaults are chosen for a safe backtest / paper demonstration.  The engine
    refuses to run in ``live`` mode unless ``EXECUTION_MODE=live`` and
    ``ALLOW_LIVE_TRADING=true`` are explicitly present in the environment.
    """

    trading_pair: str = "ETH-USDC"
    base_asset: str = "ETH"
    quote_asset: str = "USDC"

    order_amount: Decimal = field(default_factory=lambda: Decimal("0.1"))
    risk_factor_gamma: Decimal = field(default_factory=lambda: Decimal("0.5"))
    order_amount_shape_factor_eta: Decimal = field(default_factory=lambda: Decimal("0"))
    min_spread_pct: Decimal = field(default_factory=lambda: Decimal("0.02"))  # 0.02 %

    order_refresh_time: float = 10.0  # seconds
    max_order_age: float = 300.0  # seconds
    order_refresh_tolerance_pct: Decimal = field(default_factory=lambda: Decimal("0.5"))  # 0.5 %
    filled_order_delay: float = 30.0  # seconds

    inventory_target_base_pct: Decimal = field(default_factory=lambda: Decimal("50"))
    volatility_buffer_size: int = 60
    trading_intensity_buffer_size: int = 60

    # Finite trading horizon.  None ⇒ infinite horizon (time_left_fraction = 1).
    time_horizon_seconds: Optional[float] = None

    # Book / matching defaults
    price_tick_size: Decimal = field(default_factory=lambda: Decimal("0.01"))
    qty_tick_size: Decimal = field(default_factory=lambda: Decimal("0.001"))
    default_book_depth: Decimal = field(default_factory=lambda: Decimal("500"))
    market_order_size_min: Decimal = field(default_factory=lambda: Decimal("10"))
    market_order_size_max: Decimal = field(default_factory=lambda: Decimal("100"))

    # Fees in percent.  Negative values model maker rebates.
    maker_fee_pct: Decimal = field(default_factory=lambda: Decimal("0.02"))  # taker pays
    taker_fee_pct: Decimal = field(default_factory=lambda: Decimal("0.04"))

    # Risk guardrails
    max_position_base: Decimal = field(default_factory=lambda: Decimal("5"))
    daily_drawdown_pct: Decimal = field(default_factory=lambda: Decimal("5"))

    # Pre-trade risk (fat-finger / price-band / idempotency)
    max_order_size: Decimal = field(default_factory=lambda: Decimal("1"))
    max_price_deviation_pct: Decimal = field(default_factory=lambda: Decimal("5"))  # 5 %

    # Latency
    latency_window: int = 100_000
    # Inject synthetic one-way exchange latency (ms) into the local exchange.
    latency_injection_ms: float = 0.0

    # Initial paper balances
    initial_base_balance: Decimal = field(default_factory=lambda: Decimal("2"))
    initial_quote_balance: Decimal = field(default_factory=lambda: Decimal("10000"))

    # Default liquidity parameters used until the trading-intensity estimator
    # has enough samples.
    default_alpha: Decimal = field(default_factory=lambda: Decimal("1"))
    default_kappa: Decimal = field(default_factory=lambda: Decimal("50"))

    # backtest | paper | dry_run
    execution_mode: str = "backtest"

    # Deterministic seed for the local matching simulator.
    seed: Optional[int] = 42

    # SQLite persistence path.
    db_path: str = "a3_state.db"

    def validate(self) -> None:
        if self.execution_mode == "live":
            if os.environ.get("EXECUTION_MODE") != "live":
                raise RuntimeError(
                    "Live execution blocked: set EXECUTION_MODE=live in the environment."
                )
            if os.environ.get("ALLOW_LIVE_TRADING") != "true":
                raise RuntimeError(
                    "Live execution blocked: set ALLOW_LIVE_TRADING=true in the environment."
                )
        if self.order_amount <= 0:
            raise ValueError("order_amount must be positive")
        if self.risk_factor_gamma <= 0:
            raise ValueError("risk_factor_gamma must be positive")
        if self.maker_fee_pct < -100 or self.maker_fee_pct > 100:
            raise ValueError("maker_fee_pct must be between -100 and 100")
        if self.daily_drawdown_pct < 0 or self.daily_drawdown_pct > 100:
            raise ValueError("daily_drawdown_pct must be between 0 and 100")
        if self.max_position_base < 0:
            raise ValueError("max_position_base must be non-negative")
        if self.max_order_size <= 0:
            raise ValueError("max_order_size must be positive")
        if self.max_price_deviation_pct < 0:
            raise ValueError("max_price_deviation_pct must be non-negative")
        if self.latency_window < 1:
            raise ValueError("latency_window must be >= 1")
        if self.latency_injection_ms < 0:
            raise ValueError("latency_injection_ms must be non-negative")

    def load_env(self, path: str = ".env") -> None:
        """Overlay ``KEY=VALUE`` pairs from a .env file (no external deps)."""
        try:
            with open(path, "r", encoding="utf-8") as fh:
                for raw in fh:
                    line = raw.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    key, _, value = line.partition("=")
                    key = key.strip()
                    value = value.strip().strip('"').strip("'")
                    if key == "EXECUTION_MODE":
                        os.environ.setdefault("EXECUTION_MODE", value)
                    elif key == "ALLOW_LIVE_TRADING":
                        os.environ.setdefault("ALLOW_LIVE_TRADING", value)
        except FileNotFoundError:
            pass

