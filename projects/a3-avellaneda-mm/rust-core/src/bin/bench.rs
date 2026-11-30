use std::hint::black_box;
use std::time::Instant;

use a3_mm_core::{compute_quote, match_market_order_bench, OrderBook, QuoteInput, Side};

fn percentile(sorted: &[u128], pct: f64) -> f64 {
    if sorted.is_empty() {
        return 0.0;
    }
    if sorted.len() == 1 {
        return sorted[0] as f64;
    }
    let rank = (pct / 100.0 * sorted.len() as f64).ceil() as usize;
    let rank = rank.max(1).min(sorted.len());
    sorted[rank - 1] as f64
}

fn stats(name: &str, samples: &[u128]) {
    let mut sorted = samples.to_vec();
    sorted.sort_unstable();
    let n = samples.len() as f64;
    let mean = samples.iter().sum::<u128>() as f64 / n;
    println!(
        "{:<14} n={:<9} mean={:>8.2}ns  p50={:>8.2}ns  p90={:>8.2}ns  p99={:>8.2}ns  p99.9={:>8.2}ns  max={:>8.2}ns",
        name,
        samples.len(),
        mean,
        percentile(&sorted, 50.0),
        percentile(&sorted, 90.0),
        percentile(&sorted, 99.0),
        percentile(&sorted, 99.9),
        sorted.last().copied().unwrap_or(0) as f64,
    );
}

fn main() {
    let mut ob = OrderBook::new(100_000, 100_001, 500);
    let input = QuoteInput {
        mid_ticks: 100_000,
        base_balance_units: 2,
        quote_balance_units: 10_000,
        gamma_scaled: 500_000,
        vol_ticks_scaled: 1_000,
        tlf_scaled: 1_000_000,
        kappa_scaled: 50_000_000,
        min_spread_ticks: 2,
        price_tick: 1,
    };

    // Warm up.
    for _ in 0..10_000 {
        black_box(compute_quote(input));
        black_box(ob.place_order(Side::Sell, 100_001, 10, 0, 2));
        black_box(ob.match_market_order(Side::Buy, 5, 1, 2));
    }

    let iters = 2_000_000u64;
    let mut quote_samples: Vec<u128> = Vec::with_capacity(iters as usize);
    let mut match_samples: Vec<u128> = Vec::with_capacity(iters as usize);
    let mut e2e_samples: Vec<u128> = Vec::with_capacity(iters as usize);

    let start = Instant::now();
    for i in 0..iters {
        let t0 = Instant::now();
        black_box(compute_quote(input));
        let t1 = Instant::now();
        if i % 2 == 0 {
            black_box(ob.place_order(Side::Sell, 100_001, 10, i as i64, 2));
        }
        black_box(ob.match_market_order(Side::Buy, 5, i as i64, 2));
        let t2 = Instant::now();
        quote_samples.push(t1.duration_since(t0).as_nanos());
        match_samples.push(t2.duration_since(t1).as_nanos());
        e2e_samples.push(t2.duration_since(t0).as_nanos());
    }
    let elapsed = start.elapsed();
    let total = iters as f64;
    let throughput = total / elapsed.as_secs_f64();

    println!("=== Project A3 hot-path benchmark ({} iters) ===", iters);
    stats("quote", &quote_samples);
    stats("match", &match_samples);
    stats("end-to-end", &e2e_samples);
    println!("throughput: {:.0} ticks/sec ({:.3} ns/iter avg)", throughput, elapsed.as_nanos() as f64 / total);

    // Sustained throughput over a fixed wall-clock window.
    let window = std::time::Duration::from_millis(500);
    let wstart = Instant::now();
    let mut count = 0u64;
    while wstart.elapsed() < window {
        black_box(compute_quote(input));
        black_box(match_market_order_bench(&mut ob, Side::Buy, 5, count as i64));
        count += 1;
    }
    println!(
        "sustained: {:.0} ticks/sec over {:?}",
        count as f64 / wstart.elapsed().as_secs_f64(),
        window
    );
}