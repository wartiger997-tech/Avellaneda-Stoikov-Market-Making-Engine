//! Hot-path micro-engine for Project A3.
//!
//! All structures are pre-allocated and fixed-size.  No heap allocation, no
//! locks, no blocking I/O on the tick path.

pub const MAX_OPEN_ORDERS: usize = 8;
pub const MAX_FILLS: usize = 16;

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Side {
    Buy = 0,
    Sell = 1,
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum OrderStatus {
    Open = 0,
    Partial = 1,
    Filled = 2,
    Cancelled = 3,
}

#[derive(Clone, Copy, Debug)]
pub struct Order {
    pub id: u64,
    pub side: Side,
    pub price_ticks: i64,
    pub qty_units: i64,
    pub filled_units: i64,
    pub status: OrderStatus,
    pub created_ms: i64,
}

impl Order {
    #[inline]
    pub fn remaining(&self) -> i64 {
        self.qty_units - self.filled_units
    }

    #[inline]
    pub fn is_active(&self) -> bool {
        matches!(self.status, OrderStatus::Open | OrderStatus::Partial)
    }
}

#[derive(Clone, Copy, Debug)]
pub struct Fill {
    pub order_id: u64,
    pub side: Side,
    pub price_ticks: i64,
    pub qty_units: i64,
    pub fee_units: i64,
    pub ts_ms: i64,
}

#[derive(Clone, Copy, Debug)]
pub struct QuoteResult {
    pub reservation_price_ticks: i64,
    pub spread_ticks: i64,
    pub bid_price_ticks: i64,
    pub ask_price_ticks: i64,
    pub q_scaled: i64,
}

/// Pre-allocated ring of open orders.  No allocations.
pub struct OrderBook {
    pub best_bid_ticks: i64,
    pub best_ask_ticks: i64,
    pub bid_depth: i64,
    pub ask_depth: i64,
    pub next_order_id: u64,
    pub orders: [Order; MAX_OPEN_ORDERS],
    pub order_count: usize,
    pub fills: [Fill; MAX_FILLS],
    pub fill_count: usize,
    pub fill_cursor: usize,
}

impl OrderBook {
    pub const fn new(best_bid_ticks: i64, best_ask_ticks: i64, depth: i64) -> Self {
        Self {
            best_bid_ticks,
            best_ask_ticks,
            bid_depth: depth,
            ask_depth: depth,
            next_order_id: 1,
            orders: [Order {
                id: 0,
                side: Side::Buy,
                price_ticks: 0,
                qty_units: 0,
                filled_units: 0,
                status: OrderStatus::Cancelled,
                created_ms: 0,
            }; MAX_OPEN_ORDERS],
            order_count: 0,
            fills: [Fill {
                order_id: 0,
                side: Side::Buy,
                price_ticks: 0,
                qty_units: 0,
                fee_units: 0,
                ts_ms: 0,
            }; MAX_FILLS],
            fill_count: 0,
            fill_cursor: 0,
        }
    }

    #[inline]
    pub fn mid_ticks(&self) -> i64 {
        (self.best_bid_ticks + self.best_ask_ticks) / 2
    }

    #[inline]
    pub fn place_order(
        &mut self,
        side: Side,
        price_ticks: i64,
        qty_units: i64,
        ts_ms: i64,
        fee_bps: i64,
    ) -> Option<u64> {
        if self.order_count >= MAX_OPEN_ORDERS || qty_units <= 0 {
            return None;
        }
        let _ = fee_bps;
        let id = self.next_order_id;
        self.next_order_id += 1;
        let idx = self.find_free_slot();
        self.orders[idx] = Order {
            id,
            side,
            price_ticks,
            qty_units,
            filled_units: 0,
            status: OrderStatus::Open,
            created_ms: ts_ms,
        };
        self.order_count += 1;
        Some(id)
    }

    #[inline]
    fn find_free_slot(&self) -> usize {
        for (i, o) in self.orders.iter().enumerate() {
            if !o.is_active() && o.id == 0 {
                return i;
            }
        }
        // Reuse the first inactive slot.
        for (i, o) in self.orders.iter().enumerate() {
            if !o.is_active() {
                return i;
            }
        }
        0
    }

    #[inline]
    pub fn cancel_order(&mut self, id: u64, ts_ms: i64) -> bool {
        for o in self.orders.iter_mut() {
            if o.id == id && o.is_active() {
                o.status = OrderStatus::Cancelled;
                let _ = ts_ms;
                self.order_count = self.order_count.saturating_sub(1);
                return true;
            }
        }
        false
    }

    #[inline]
    pub fn cancel_all(&mut self) {
        for o in self.orders.iter_mut() {
            if o.is_active() {
                o.status = OrderStatus::Cancelled;
            }
        }
        self.order_count = 0;
    }

    /// Match an incoming market order against resting limit orders.
    /// Returns number of fills produced.
    #[inline]
    pub fn match_market_order(
        &mut self,
        side: Side,
        qty_units: i64,
        ts_ms: i64,
        fee_bps: i64,
    ) -> usize {
        let mut remaining = qty_units;
        let mut fills = 0usize;
        if remaining <= 0 {
            return 0;
        }
        for i in 0..MAX_OPEN_ORDERS {
            if remaining <= 0 {
                break;
            }
            let (o_side, o_price, active, id) = {
                let o = &self.orders[i];
                (o.side, o.price_ticks, o.is_active(), o.id)
            };
            if !active {
                continue;
            }
            let crosses = match side {
                Side::Buy => o_side == Side::Sell && o_price <= self.best_ask_ticks,
                Side::Sell => o_side == Side::Buy && o_price >= self.best_bid_ticks,
            };
            if !crosses {
                continue;
            }
            let avail = self.orders[i].remaining();
            let fill = remaining.min(avail);
            if fill <= 0 {
                continue;
            }
            self.orders[i].filled_units += fill;
            remaining -= fill;
            if self.orders[i].remaining() <= 0 {
                self.orders[i].status = OrderStatus::Filled;
            } else {
                self.orders[i].status = OrderStatus::Partial;
            }
            self.order_count = self.order_count.saturating_sub(
                if self.orders[i].status == OrderStatus::Filled {
                    1
                } else {
                    0
                },
            );

            let fee = (self.orders[i].price_ticks * fill * fee_bps) / 10_000;
            let idx = self.fill_cursor % MAX_FILLS;
            self.fills[idx] = Fill {
                order_id: id,
                side,
                price_ticks: o_price,
                qty_units: fill,
                fee_units: fee,
                ts_ms,
            };
            self.fill_cursor += 1;
            if self.fill_count < MAX_FILLS {
                self.fill_count += 1;
            }
            fills += 1;
        }
        fills
    }

    /// Drain fills produced since the last call into the caller-provided slice.
    /// Returns the number of fills written.
    #[inline]
    pub fn drain_fills(&mut self, out: &mut [Fill; MAX_FILLS]) -> usize {
        let n = self.fill_count.min(MAX_FILLS);
        for i in 0..n {
            out[i] = self.fills[i];
        }
        self.fill_count = 0;
        self.fill_cursor = 0;
        n
    }

    /// Shift the book up by one tick and reset depth.
    #[inline]
    pub fn shift_up(&mut self, tick: i64, depth: i64) {
        self.best_bid_ticks += tick;
        self.best_ask_ticks += tick;
        self.bid_depth = depth;
        self.ask_depth = depth;
    }

    /// Shift the book down by one tick and reset depth.
    #[inline]
    pub fn shift_down(&mut self, tick: i64, depth: i64) {
        self.best_bid_ticks -= tick;
        self.best_ask_ticks -= tick;
        self.bid_depth = depth;
        self.ask_depth = depth;
    }
}

/// Pure arithmetic core for the Avellaneda-Stoikov quote.
/// All prices are in integer ticks; inventory is in integer units.
#[derive(Clone, Copy, Debug)]
pub struct QuoteInput {
    pub mid_ticks: i64,
    pub base_balance_units: i64,
    pub quote_balance_units: i64,
    pub gamma_scaled: i64,  // gamma * 1e6
    pub vol_ticks_scaled: i64, // vol in ticks * 1e6
    pub tlf_scaled: i64,    // time-left fraction * 1e6
    pub kappa_scaled: i64,  // kappa * 1e6
    pub min_spread_ticks: i64,
    pub price_tick: i64,
}

/// Fixed-point natural log approximation via lookup table.
/// ln(1 + gamma/kappa) is small in practice; we use a polynomial.
#[inline]
fn ln_1p(x_scaled: i64) -> i64 {
    // x = x_scaled / 1e6, result scaled by 1e6.
    // For |x| < 1: ln(1+x) ≈ x - x^2/2 + x^3/3
    let x = x_scaled;
    if x <= 0 {
        return 0;
    }
    let x2 = (x * x) / 1_000_000;
    let x3 = (x2 * x) / 1_000_000;
    x.saturating_sub(x2 / 2).saturating_add(x3 / 3)
}

#[inline]
pub fn compute_quote(input: QuoteInput) -> QuoteResult {
    let mid = input.mid_ticks;
    let inv = input.base_balance_units + input.quote_balance_units; // rough proxy
    let q = if inv != 0 {
        // q scaled by 1e6: (base - target) / inv, target = inv/2
        let target = inv / 2;
        ((input.base_balance_units - target) * 1_000_000) / inv
    } else {
        0
    };

    let gamma = input.gamma_scaled;
    let vol = input.vol_ticks_scaled;
    let tlf = input.tlf_scaled;
    let kappa = input.kappa_scaled.max(1);

    // reservation = mid - q * gamma * vol * tlf (all scaled)
    let skew = ((q as i128 * gamma as i128 * vol as i128 * tlf as i128)
        / 1_000_000_000_000) as i64;
    let reservation = mid.saturating_sub(skew);

    // spread = gamma * vol * tlf + 2/gamma * ln(1+gamma/kappa)
    let vol_term_ticks = ((gamma as i128 * vol as i128 * tlf as i128)
        / 1_000_000_000_000) as i64;

    let ratio = ((gamma as i128 * 1_000_000) / kappa as i128) as i64;
    let ln_term = ln_1p(ratio); // scaled 1e6
    let log_term_ticks = if gamma != 0 {
        ((2_i128 * ln_term as i128 * 1_000_000) / (gamma as i128 * 1_000_000)) as i64
    } else {
        0
    };
    let spread_ticks = vol_term_ticks + log_term_ticks;

    let half = spread_ticks / 2;
    let mut bid = (reservation - half).min(mid - input.min_spread_ticks / 2);
    let mut ask = (reservation + half).max(mid + input.min_spread_ticks / 2);
    if bid <= 0 {
        bid = 1;
    }
    if ask <= bid {
        ask = bid + input.price_tick.max(1);
    }

    QuoteResult {
        reservation_price_ticks: reservation,
        spread_ticks: spread_ticks,
        bid_price_ticks: bid,
        ask_price_ticks: ask,
        q_scaled: q,
    }
}

#[inline]
pub fn match_market_order_bench(ob: &mut OrderBook, side: Side, qty: i64, ts_ms: i64) -> usize {
    ob.match_market_order(side, qty, ts_ms, 2)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn order_book_lifecycle() {
        let mut ob = OrderBook::new(10000, 10001, 500);
        let id = ob.place_order(Side::Sell, 10001, 10, 0, 2).unwrap();
        assert!(ob.cancel_order(id, 1));
        assert_eq!(ob.order_count, 0);
    }

    #[test]
    fn market_order_matches_resting_limit() {
        let mut ob = OrderBook::new(10000, 10001, 500);
        ob.place_order(Side::Sell, 10001, 10, 0, 2).unwrap();
        let fills = ob.match_market_order(Side::Buy, 4, 1, 2);
        assert!(fills >= 1);
    }

    #[test]
    fn quote_arithmetic_runs() {
        let q = compute_quote(QuoteInput {
            mid_ticks: 100_000,
            base_balance_units: 2,
            quote_balance_units: 10_000,
            gamma_scaled: 500_000,
            vol_ticks_scaled: 1_000,
            tlf_scaled: 1_000_000,
            kappa_scaled: 50_000_000,
            min_spread_ticks: 2,
            price_tick: 1,
        });
        assert!(q.ask_price_ticks > q.bid_price_ticks);
    }
}