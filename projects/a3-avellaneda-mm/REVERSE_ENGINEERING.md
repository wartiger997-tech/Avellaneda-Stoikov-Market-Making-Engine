# Reverse-Engineering Report — Avellaneda-Stoikov Market-Making (Project A3)

Upstream references (shallow-cloned to `./.upstream_cache/`):

- `hummingbot/hummingbot` — `hummingbot/strategy/avellaneda_market_making/`
- `Engineervinay/HFT-Algorithm-Simulator` — C++ client/server order-book simulator

---

## 1. Core Pricing Equations (Hummingbot Implementation)

The implementation lives in `avellaneda_market_making.pyx`.  The code deviates from the original Avellaneda-Stoikov paper in two deliberate ways:

1. It uses **tick-to-tick standard deviation** (`vol`) rather than variance (`σ²`).  The maintainers argue the paper’s units are inconsistent otherwise.
2. For an infinite trading horizon it re-uses the finite-horizon formula with a fixed `time_left_fraction = 1`.

### 1.1 Normalised inventory deviation `q`

```text
inventory_value_in_base = base_balance + quote_balance / mid_price
target_inventory_base    = inventory_value_in_base * inventory_target_base_pct / 100
q                        = (base_balance - target_inventory_base) / inventory_value_in_base
```

- `q > 0` ⇒ the strategy is long relative to its target.
- `q < 0` ⇒ the strategy is short relative to its target.

`q` is **dimensionless**, so changing portfolio size does not change the reservation price.

### 1.2 Time-left fraction

```text
if finite horizon:
    time_left_fraction = time_left / closing_time
else:
    time_left_fraction = 1
```

### 1.3 Reservation price

```text
reservation_price = mid_price - q * gamma * vol * time_left_fraction
```

where `gamma` is the user-configured risk aversion (`risk_factor`).  The sign of the correction matches the paper’s inventory-skew term: long inventory pushes the quote stack lower to encourage selling.

### 1.4 Optimal half-spread and constrained prices

```text
optimal_spread = gamma * vol * time_left_fraction
               + (2 / gamma) * ln(1 + gamma / kappa)

min_spread_abs = mid_price * min_spread_pct / 100

max_limit_bid  = mid_price - min_spread_abs / 2
min_limit_ask  = mid_price + min_spread_abs / 2

optimal_bid = min(reservation_price - optimal_spread / 2, max_limit_bid)
optimal_ask = max(reservation_price + optimal_spread / 2, min_limit_ask)
```

`kappa` (order-book depth factor) and `alpha` (order-book intensity factor) come from an exponential fit of market-trade intensity (see §2.4).  The `min_spread` config guarantees a floor on the quote width.

### 1.5 Order-amount eta transform

After the raw `order_amount` is computed, sizes are tapered when orders would move inventory *away* from target:

```text
if q > 0:   # already long → buy less
    buy_size  = order_amount * exp(-eta * q)
if q < 0:   # already short → sell less
    sell_size = order_amount * exp(eta * q)
```

`eta` is the `order_amount_shape_factor` in `[0, 1]`.

---

## 2. Estimation of Market Parameters

### 2.1 Volatility — `InstantVolatilityIndicator`

File: `hummingbot/strategy/__utils__/trailing_indicators/instant_volatility.py`

```text
samples = ring buffer of last N mid-prices
vol     = sqrt( sum( (samples[i] - samples[i-1])^2 ) / N )
```

Key points:

- Differences are taken **between consecutive ticks**, not vs. the sample mean.  This makes the estimate robust to trends.
- `N` is `volatility_buffer_size` (default 200).
- The indicator also has a secondary processing buffer (default length 15), but for this showcase the last computed volatility is sufficient.

### 2.2 Trading intensity — `TradingIntensityIndicator`

File: `hummingbot/strategy/__utils__/trailing_indicators/trading_intensity.pyx`

On every trade the engine records the absolute distance `d = |trade_price - mid_price_at_quote_time|` and the traded amount.  It aggregates amounts per distance bucket to obtain an arrival-rate vector `λ(d)`, then fits:

```text
λ(d) = alpha * exp(-kappa * d)
```

using non-linear least squares (`scipy.optimize.curve_fit`).  The clean-room implementation replaces the SciPy dependency with a log-linear least-squares fit:

```text
ln(λ(d)) = ln(alpha) - kappa * d
```

which is numerically stable for `λ(d) > 0`.  If the buffer has fewer than two distinct distance levels the estimator falls back to configured default values.

---

## 3. Order Lifecycle State Machine

The lifecycle is the same in both upstreams: quote → match → fill → inventory update.

### 3.1 States

```
PENDING ──acceptance──> OPEN ──full fill──> FILLED
   │                       │
   │                       └──partial fill──> PARTIAL ──full fill──> FILLED
   │                       │
   └──reject/error────────> REJECTED         └──cancel──> CANCELLED
                           │
                           └──max age / tolerance / risk──> CANCELLED
```

### 3.2 Quote placement loop (Hummingbot)

Each `tick`:

1. **Collect market variables** — sample mid-price into the volatility buffer; update trading-intensity samples.
2. **Measure liquidity** — read `(alpha, kappa)` from the trading-intensity estimator.
3. **Calculate reservation price & optimal spread** (§1).
4. **Create base proposal** — one bid/ask pair, or multiple levels if configured.
5. **Apply eta transform** to order sizes (§1.5).
6. **Apply transaction costs** (optional) — shift price by estimated maker fee.
7. **Apply budget constraint** — cap sizes by available base/quote balance plus capital already locked by existing orders.
8. **Cancel active orders** if:
   - their prices differ from the new proposal by more than `order_refresh_tolerance_pct`; or
   - their age exceeds `max_order_age`; or
   - a risk kill-switch fires.
9. **Create new orders** when:
   - `create_timestamp <= now`;
   - no cancels are pending (`should_wait_order_cancel_confirmation`); and
   - all non-hanging orders on the proposal side have been cancelled.
10. **Set timers** — `create_timestamp = now + order_refresh_time`.

### 3.3 Cancel/replace thresholds

- **Tolerance refresh**: `|proposal_price - current_price| / current_price > order_refresh_tolerance_pct / 100` triggers cancel+replace.
- **Max age**: any order older than `max_order_age` seconds is cancelled regardless of price.
- **Filled-order delay**: after a fill, `create_timestamp` is advanced by `filled_order_delay` seconds to avoid immediate re-entry at the same level.

### 3.4 Hanging orders (Hummingbot extension)

When enabled, the filled side’s opposite quote is kept open (a “hanging order”) until it crosses a configurable spread threshold (`hanging_orders_cancel_pct`).  The clean-room engine implements this as an optional preservation of the resting quote on the unfilled side.

---

## 4. Inventory Cap Kill-Switches

Reverse-engineered from `c_apply_budget_constraint`, `format_status` warnings, and the HFT simulator’s inventory/PnL update.

### 4.1 Position cap

If `|base_inventory| >= max_position_base`, the engine stops placing new orders on the side that would increase the position.  When both sides would be blocked the engine enters a **halted** state.

### 4.2 Daily drawdown kill-switch

```text
portfolio_value      = base_inventory * mid_price + quote_cash
high_water_mark      = max(high_water_mark, portfolio_value)
drawdown_pct         = (high_water_mark - portfolio_value) / high_water_mark
if drawdown_pct >= daily_drawdown_limit:
    HALT: cancel all open orders, stop creating new orders
```

The high-water mark and halted flag are persisted to SQLite and reloaded on startup so the kill-switch survives restarts.

### 4.3 Startup reconciliation

On start the engine loads persisted balances, open orders, and risk state.  It reconciles the local order book against the exchange/simulator before issuing new quotes.

---

## 5. HFT-Algorithm-Simulator Matching Lifecycle

The C++ simulator provides the reference local matching engine:

1. Server maintains a **Level-1 order book**: best bid, best ask, and depth on each side.
2. Each loop generates a random market order that consumes depth on one side.
3. When depth on a side reaches zero the price shifts by one tick and depth is reset.
4. The client receives `BOOK` updates, runs an imbalance strategy, and sends `NEW BUY/SELL price qty`.
5. The server matches the client order immediately if `BUY price >= best_ask` or `SELL price <= best_bid`.
6. A `FILL side price qty` message is sent back; only then does the client update inventory and PnL.

Clean-room implementation:

- A `LocalMatchingEngine` reproduces steps 1-3 with a deterministic RNG seed.
- Client orders are inserted into the same best-bid/best-ask levels and matched against incoming market flow.
- Fills are delivered through an exchange callback to the strategy, which updates balances, inventory, and PnL.
- Maker fees are applied as a configurable percentage (negative for rebates) at fill time.

---

## 6. Clean-Room Design Decisions

| Concern | Upstream choice | Project A3 choice |
|---|---|---|
| Language | Python / Cython / C++ | Pure Python (no Cython/SciPy deps) |
| Volatility | Ring-buffer tick diff | Pure-Python ring buffer, same formula |
| Trading intensity | `curve_fit` exponential | Log-linear least squares, same model |
| Matching | Hummingbot connector + HFT simulator | Local `MatchingEngine` + optional testnet price feed |
| Execution safety | Config flags | `paper` / `backtest` only; `live` rejected unless explicitly enabled in `.env` |
| Persistence | Hummingbot SQLite stores | Lightweight SQLite state store |
| Risk | Budget constraint only | Position cap + daily drawdown kill-switch + idempotent client order IDs |

---

## 7. Cleanup Note

The upstream cache in `./.upstream_cache/` is disposable.  Once this reverse-engineering report and the clean-room implementation are verified, you can remove it to reclaim Codespace storage:

```bash
rm -rf .upstream_cache
```
