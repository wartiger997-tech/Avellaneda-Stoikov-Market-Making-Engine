"""Avellaneda-Stoikov market-making engine."""
from __future__ import annotations

import hashlib
import logging
import math
import time
from decimal import Decimal
from typing import List, Optional

from .config import AvellanedaConfig
from .events import JsonlEventLogger
from .exchange import ExchangeProtocol, LocalExchange
from .indicators import InstantVolatilityIndicator, TradingIntensityIndicator
from .latency import LatencyTracker
from .metrics import MetricsRegistry
from .risk import RiskGuard
from .state import NullStateStore, StateStore
from .types import Fill, Order, OrderStatus, PriceSize, Proposal, Side
from .utils import generate_client_order_id, quantize_price, quantize_size

logger = logging.getLogger(__name__)


class AvellanedaMarketMaker:
    """Clean-room implementation of the Hummingbot Avellaneda-Stoikov strategy."""

    def __init__(
        self,
        config: AvellanedaConfig,
        exchange: ExchangeProtocol | None = None,
        state_store: StateStore | None = None,
        event_log_path: str | None = None,
    ):
        self.cfg = config
        self.cfg.validate()

        self.ex = exchange or LocalExchange(config)
        self.state = state_store or NullStateStore()
        self.events = JsonlEventLogger(event_log_path)
        self.metrics = MetricsRegistry()
        self.latency = LatencyTracker(config.latency_window)

        self.vol = InstantVolatilityIndicator(config.volatility_buffer_size)
        self.intensity = TradingIntensityIndicator(config.trading_intensity_buffer_size)
        self.risk = RiskGuard(config)

        self._current_time: float = 0.0
        self._create_ts: float = 0.0
        self._cancel_ts: float = 0.0
        self._closing_time: Optional[float] = config.time_horizon_seconds
        self._time_left: Optional[float] = config.time_horizon_seconds

        self._filled_buys: int = 0
        self._filled_sells: int = 0
        self._last_trade_price: Optional[Decimal] = None

        self._fills: List[Fill] = []
        self._maker_fees: Decimal = Decimal("0")
        self._buy_qty: Decimal = Decimal("0")
        self._sell_qty: Decimal = Decimal("0")
        self._avg_buy_price: Decimal = Decimal("0")
        self._avg_sell_price: Decimal = Decimal("0")

        self.ex.set_fill_callback(self._on_fill)
        self._load_state()
        self.events.emit(
            "START",
            mode=config.execution_mode,
            trading_pair=config.trading_pair,
            seed=config.seed,
        )

    # ------------------------------------------------------------------ state
    def _load_state(self) -> None:
        balances = self.state.load_balances()
        if balances is not None:
            if isinstance(self.ex, LocalExchange):
                self.ex._balances = balances
        self.risk.high_water_mark = self.state.load("high_water_mark")
        self.risk.halted = bool(self.state.load("halted", False))

    def _save_state(self) -> None:
        if isinstance(self.ex, LocalExchange):
            self.state.save_balances(self.ex._balances)
        self.state.save("high_water_mark", str(self.risk.high_water_mark) if self.risk.high_water_mark else None)
        self.state.save("halted", self.risk.halted)

    # ------------------------------------------------------------------ fills
    def _on_fill(self, order: Order, price: Decimal, size: Decimal, fee: Decimal) -> None:
        self._fills.append(
            Fill(
                order_id=order.id,
                side=order.side,
                price=price,
                size=size,
                fee=fee,
                timestamp=self._current_time,
            )
        )
        self._maker_fees += fee
        if order.side == Side.BUY:
            self._filled_buys += 1
            self._buy_qty += size
            self._avg_buy_price = (
                (self._avg_buy_price * (self._buy_qty - size)) + (price * size)
            ) / self._buy_qty
        else:
            self._filled_sells += 1
            self._sell_qty += size
            self._avg_sell_price = (
                (self._avg_sell_price * (self._sell_qty - size)) + (price * size)
            ) / self._sell_qty
        self._last_trade_price = price

        self.metrics.inc("fills_total")
        self.metrics.inc(f"fills_{order.side.value.lower()}_total")
        self.metrics.set_gauge_decimal("maker_fees_total", self._maker_fees)
        self.events.emit(
            "FILL",
            order_id=order.id,
            client_order_id=order.client_order_id,
            side=order.side.value,
            price=str(price),
            size=str(size),
            fee=str(fee),
            ts=self._current_time,
        )

        # Wait before replacing the filled side.
        self._create_ts = max(self._create_ts, self._current_time + self.cfg.filled_order_delay)

    # ------------------------------------------------------------------ public tick
    def tick(self, timestamp: float) -> None:
        """Run one engine cycle.  ``timestamp`` is monotonic seconds."""
        t0 = time.perf_counter_ns()
        self._current_time = timestamp
        mid = self.ex.poll(timestamp)

        # Feed indicators.
        self.vol.add_sample(mid)
        for trade in self.ex.get_recent_trades():
            self.intensity.register_trade(trade["timestamp"], trade["price"], trade["amount"])
        alpha, kappa = self.intensity.calculate(timestamp, mid)

        # Update finite-horizon clock.
        if self._closing_time is not None and self._time_left is not None:
            self._time_left = max(0.0, self._closing_time - timestamp)

        # Run strategy only once buffers are full.
        if self.vol.is_full:
            self._process_cycle(mid, alpha, kappa)

        self._save_state()

        elapsed_ns = time.perf_counter_ns() - t0
        self.latency.record(elapsed_ns)
        self.metrics.set_gauge("tick_latency_ns", elapsed_ns)
        self.metrics.set_gauge("inventory_base", float(self.inventory))
        self.metrics.set_gauge("portfolio_value", float(self.portfolio_value))
        self.metrics.set_gauge("open_orders", float(len(self.ex.get_open_orders())))

    # ------------------------------------------------------------------ cycle
    def _process_cycle(self, mid: Decimal, alpha: Decimal, kappa: Decimal) -> None:
        if self.risk.halted:
            self._cancel_all("halted")
            return

        # 1. Portfolio & inventory skew.
        base_bal = self.ex.get_balance(self.cfg.base_asset)
        quote_bal = self.ex.get_balance(self.cfg.quote_asset)
        portfolio_value = base_bal * mid + quote_bal
        self.risk.update(portfolio_value)
        if self.risk.halted:
            self._cancel_all(self.risk.halt_reason or "drawdown")
            return

        q = self._calculate_q(base_bal, quote_bal, mid)

        # 2. Reservation price & optimal spread.
        reservation, spread = self._calculate_reservation_and_spread(mid, q, alpha, kappa)
        if reservation is None or spread is None:
            return

        bid, ask = self._constrained_prices(mid, reservation, spread)

        # 3. Create proposal.
        proposal = Proposal(
            buys=[PriceSize(bid, self.cfg.order_amount)],
            sells=[PriceSize(ask, self.cfg.order_amount)],
        )

        # 4. Eta amount transform.
        self._apply_eta_transform(proposal, q)

        # 5. Risk side blocks (inventory cap kill-switch).
        self._apply_inventory_cap(proposal, base_bal)

        # 5b. Pre-trade risk (fat-finger / price-band).
        self._apply_pre_trade_risk(proposal, mid)

        # 6. Budget constraint.
        self._apply_budget_constraint(proposal)

        # 7. Cancel stale / out-of-tolerance orders.
        self._cancel_active_orders(proposal)

        # 8. Place new quotes.
        if self._should_create_orders(proposal):
            self._execute_proposal(proposal)

    # ------------------------------------------------------------------ pricing helpers
    def _calculate_q(self, base_bal: Decimal, quote_bal: Decimal, mid: Decimal) -> Decimal:
        if mid == 0:
            return Decimal("0")
        inventory_base = base_bal + quote_bal / mid
        if inventory_base == 0:
            return Decimal("0")
        target_base = inventory_base * self.cfg.inventory_target_base_pct / Decimal("100")
        return (base_bal - target_base) / inventory_base

    def _calculate_reservation_and_spread(
        self, mid: Decimal, q: Decimal, alpha: Decimal, kappa: Decimal
    ):
        vol = Decimal(str(self.vol.current_value))
        if vol == 0 or kappa == 0 or alpha == 0:
            alpha = self.cfg.default_alpha
            kappa = self.cfg.default_kappa

        if self._closing_time is not None and self._time_left is not None:
            tlf = Decimal(str(self._time_left / self._closing_time))
        else:
            tlf = Decimal("1")

        gamma = self.cfg.risk_factor_gamma
        reservation = mid - q * gamma * vol * tlf
        spread = gamma * vol * tlf
        try:
            spread += Decimal(str(2 * math.log(float(Decimal("1") + gamma / kappa)) / float(gamma)))
        except (ValueError, ZeroDivisionError):
            return None, None

        return reservation, spread

    def _constrained_prices(self, mid: Decimal, reservation: Decimal, spread: Decimal):
        min_spread_abs = mid * self.cfg.min_spread_pct / Decimal("100")
        max_bid = mid - min_spread_abs / Decimal("2")
        min_ask = mid + min_spread_abs / Decimal("2")

        raw_bid = reservation - spread / Decimal("2")
        raw_ask = reservation + spread / Decimal("2")

        bid = quantize_price(min(raw_bid, max_bid), self.cfg.price_tick_size)
        ask = quantize_price(max(raw_ask, min_ask), self.cfg.price_tick_size)
        return bid, ask

    # ------------------------------------------------------------------ proposal modifiers
    def _apply_eta_transform(self, proposal: Proposal, q: Decimal) -> None:
        eta = self.cfg.order_amount_shape_factor_eta
        if eta == 0:
            return
        if q > 0:
            for p in proposal.buys:
                p.size = quantize_size(p.size * Decimal(str(math.exp(-float(eta * q)))), self.cfg.qty_tick_size)
        elif q < 0:
            for p in proposal.sells:
                p.size = quantize_size(p.size * Decimal(str(math.exp(float(eta * q)))), self.cfg.qty_tick_size)

    def _apply_inventory_cap(self, proposal: Proposal, base_bal: Decimal) -> None:
        if not self.risk.side_allowed(base_bal, "BUY"):
            proposal.buys = []
        if not self.risk.side_allowed(base_bal, "SELL"):
            proposal.sells = []
        if self.risk.position_cap_breached(base_bal):
            logger.warning("Inventory cap reached: %s %s", base_bal, self.cfg.base_asset)

    def _apply_pre_trade_risk(self, proposal: Proposal, mid: Decimal) -> None:
        """Fat-finger (max order size) and price-band sanity checks."""
        kept_buys = []
        for buy in proposal.buys:
            if self.risk.fat_finger_reject(buy.size):
                self.metrics.inc("risk_fat_finger_rejects")
                self.events.emit("REJECT", reason="fat_finger", size=str(buy.size))
                continue
            if self.risk.price_band_reject(buy.price, mid):
                self.metrics.inc("risk_price_band_rejects")
                self.events.emit("REJECT", reason="price_band", price=str(buy.price))
                continue
            kept_buys.append(buy)
        proposal.buys = kept_buys

        kept_sells = []
        for sell in proposal.sells:
            if self.risk.fat_finger_reject(sell.size):
                self.metrics.inc("risk_fat_finger_rejects")
                self.events.emit("REJECT", reason="fat_finger", size=str(sell.size))
                continue
            if self.risk.price_band_reject(sell.price, mid):
                self.metrics.inc("risk_price_band_rejects")
                self.events.emit("REJECT", reason="price_band", price=str(sell.price))
                continue
            kept_sells.append(sell)
        proposal.sells = kept_sells

    def _apply_budget_constraint(self, proposal: Proposal) -> None:
        avail_quote = self.ex.get_available_balance(self.cfg.quote_asset)
        avail_base = self.ex.get_available_balance(self.cfg.base_asset)

        kept_buys: List[PriceSize] = []
        for buy in proposal.buys:
            if buy.size <= 0:
                continue
            fee_rate = Decimal("1") + self.cfg.maker_fee_pct / Decimal("100")
            cost = buy.size * buy.price * fee_rate
            if avail_quote < cost:
                new_size = quantize_size(avail_quote / (buy.price * fee_rate), self.cfg.qty_tick_size)
                buy = PriceSize(buy.price, new_size)
            if buy.size > 0:
                avail_quote -= buy.size * buy.price * fee_rate
                kept_buys.append(buy)
        proposal.buys = kept_buys

        kept_sells: List[PriceSize] = []
        for sell in proposal.sells:
            if sell.size <= 0:
                continue
            if avail_base < sell.size:
                sell = PriceSize(sell.price, avail_base)
            if sell.size > 0:
                avail_base -= sell.size
                kept_sells.append(sell)
        proposal.sells = kept_sells

    # ------------------------------------------------------------------ cancel / create
    def _cancel_active_orders(self, proposal: Proposal) -> None:
        if self._cancel_ts > self._current_time:
            return

        active = self.ex.get_open_orders()
        if not active:
            return

        proposal_bid = proposal.buys[0].price if proposal.buys else None
        proposal_ask = proposal.sells[0].price if proposal.sells else None

        cancelled_any = False
        for order in active:
            age = self._current_time - order.created_at
            if age > self.cfg.max_order_age:
                self.ex.cancel_order(order.id)
                cancelled_any = True
                continue

            current = order.price
            if order.side == Side.BUY and proposal_bid is not None:
                if abs(proposal_bid - current) / current > self.cfg.order_refresh_tolerance_pct / Decimal("100"):
                    self.ex.cancel_order(order.id)
                    cancelled_any = True
            elif order.side == Side.SELL and proposal_ask is not None:
                if abs(proposal_ask - current) / current > self.cfg.order_refresh_tolerance_pct / Decimal("100"):
                    self.ex.cancel_order(order.id)
                    cancelled_any = True

        if cancelled_any:
            self._cancel_ts = self._current_time

    def _should_create_orders(self, proposal: Proposal) -> bool:
        if self._create_ts > self._current_time:
            return False
        if not proposal.buys and not proposal.sells:
            return False
        return len(self.ex.get_open_orders()) == 0

    def _execute_proposal(self, proposal: Proposal) -> None:
        for buy in proposal.buys:
            order = self.ex.place_limit_order(Side.BUY, buy.price, buy.size)
            self._emit_order(order)
        for sell in proposal.sells:
            order = self.ex.place_limit_order(Side.SELL, sell.price, sell.size)
            self._emit_order(order)
        self.metrics.inc("orders_placed_total", float(len(proposal.buys) + len(proposal.sells)))
        self._create_ts = self._current_time + self.cfg.order_refresh_time
        self._cancel_ts = self._create_ts

    def _emit_order(self, order: Order) -> None:
        if self.risk.is_duplicate_client_id(order.client_order_id):
            self.metrics.inc("duplicate_client_id_rejects")
            self.events.emit("REJECT", reason="duplicate_client_id", cid=order.client_order_id)
            return
        self.risk.register_client_id(order.client_order_id)
        self.events.emit(
            "NEW",
            order_id=order.id,
            client_order_id=order.client_order_id,
            side=order.side.value,
            price=str(order.price),
            size=str(order.size),
            ts=self._current_time,
        )

    def _cancel_all(self, reason: str) -> None:
        for order in self.ex.get_open_orders():
            self.ex.cancel_order(order.id)
            self.events.emit("CANCEL", order_id=order.id, reason=reason, ts=self._current_time)
        self.metrics.inc("cancel_all_events")
        logger.warning("Cancelled all orders: %s", reason)

    # ------------------------------------------------------------------ metrics
    @property
    def inventory(self) -> Decimal:
        return self.ex.get_balance(self.cfg.base_asset)

    @property
    def cash(self) -> Decimal:
        return self.ex.get_balance(self.cfg.quote_asset)

    @property
    def portfolio_value(self) -> Decimal:
        return self.inventory * self.ex.get_mid_price() + self.cash

    @property
    def spread_capture(self) -> Decimal:
        if self._buy_qty > 0 and self._sell_qty > 0:
            return self._avg_sell_price - self._avg_buy_price
        return Decimal("0")

    @property
    def maker_fees(self) -> Decimal:
        return self._maker_fees

    @property
    def fills(self) -> List[Fill]:
        return list(self._fills)

    def summary(self) -> dict:
        return {
            "inventory": str(self.inventory),
            "cash": str(self.cash),
            "mid": str(self.ex.get_mid_price()),
            "portfolio_value": str(self.portfolio_value),
            "filled_buys": self._filled_buys,
            "filled_sells": self._filled_sells,
            "avg_buy_price": str(self._avg_buy_price),
            "avg_sell_price": str(self._avg_sell_price),
            "spread_capture": str(self.spread_capture),
            "maker_fees": str(self._maker_fees),
            "halted": self.risk.halted,
            "halt_reason": self.risk.halt_reason,
            "latency": self.latency.stats().as_dict(),
            "replay_fingerprint": self.replay_fingerprint(),
        }

    def replay_fingerprint(self) -> str:
        """Deterministic hash of the fill sequence for replay verification."""
        h = hashlib.sha256()
        for fill in self._fills:
            h.update(
                f"{fill.timestamp}|{fill.side.value}|{fill.price}|{fill.size}|{fill.fee}".encode()
            )
        return h.hexdigest()[:16]

