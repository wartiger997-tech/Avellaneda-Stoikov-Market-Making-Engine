# Project A3 — Avellaneda-Stoikov Market-Making Engine

A clean-room, production-grade HFT market-making showcase: a standalone
Avellaneda-Stoikov quoting engine with a deterministic local matching simulator,
a testnet dry-run connector, a zero-allocation Rust hot path, and a full
observability / risk stack. No upstream code has been copied.

## HFT Showcase Highlights

- **Rust hot-path core** (`rust-core/`) — zero-allocation, fixed-size order book
  and fixed-point pricing. No heap, locks, or blocking I/O on the tick path.
- **Tail-latency benchmarks** — p50 / p90 / p99 / p99.9 latency histograms and
  sustained throughput (see below).
- **Portfolio analytics** — equity-curve reconstruction, max drawdown, spread
  capture, and maker-fee accounting.
- **Production observability** — Prometheus metrics, structured JSONL audit log,
  and Markdown/JSON backtest reports.
- **Layered risk** — inventory cap, latched daily-drawdown kill-switch,
  fat-finger max-order-size, price-band sanity, and idempotent `client_order_id`.
- **Deterministic replay** — seeded matching engine + SHA-256 fill fingerprint
  to verify reproducibility.
- **Graceful shutdown** — SIGINT/SIGTERM handling with state persistence.

## Benchmarks

Rust hot path (`cargo run --release --bin bench`, 2,000,000 iterations):

```
=== Project A3 hot-path benchmark (2000000 iters) ===
quote          n=2000000   mean=   34.00ns  p50=   30.00ns  p90=   40.00ns  p99=   41.00ns  p99.9=   50.00ns
match          n=2000000   mean=   44.79ns  p50=   40.00ns  p90=   50.00ns  p99=   61.00ns  p99.9=   80.00ns
end-to-end     n=2000000   mean=   78.79ns  p50=   70.00ns  p90=   90.00ns  p99=  100.00ns  p99.9=  120.00ns
throughput: ~5.7M ticks/sec (with per-iter timing)
sustained:  ~23.7M ticks/sec over 500ms
```

Python engine tick latency (300-tick backtest, includes SQLite persistence):

```
p50 ≈ 0.42 ms   p90 ≈ 1.49 ms   p99 ≈ 3.19 ms   p99.9 ≈ 4.05 ms
```

The Python number is dominated by per-tick SQLite `fsync`; the Rust core is the
latency-critical path at **~70 ns end-to-end p50**.

## Quick start

```bash
cd projects/a3-avellaneda-mm

# Backtest with full report/metrics/event outputs
PYTHONPATH=src python -m a3_avellaneda_mm.main \
  --ticks 500 --equity-curve \
  --report output/report.json \
  --markdown output/report.md \
  --metrics output/metrics.prom \
  --event-log output/events.jsonl

# Dry-run connector (public testnet price, local fills, no real orders)
PYTHONPATH=src python -m a3_avellaneda_mm.main --mode dry_run --ticks 200

# Inject 5ms synthetic exchange latency to study tail behavior
PYTHONPATH=src python -m a3_avellaneda_mm.main --ticks 200 --latency-ms 5
```

Rust hot-path core and benchmark:

```bash
cd rust-core
source $HOME/.cargo/env
cargo test
cargo run --release --bin bench
```

## Project layout

```
src/a3_avellaneda_mm/
  engine.py      — Avellaneda-Stoikov quote engine + orchestration
  exchange.py    — ExchangeProtocol, LocalExchange, DryRunExchange
  simulator.py   — Deterministic Level-1 matching engine
  indicators.py  — Volatility & trading-intensity estimators
  risk.py        — Position cap, drawdown kill-switch, pre-trade checks
  latency.py     — Latency tracker with percentile histogram
  metrics.py     — Prometheus-style metrics registry
  events.py      — Structured JSONL audit event log
  report.py      — Markdown backtest report generator
  analytics.py   — Equity-curve / drawdown analytics
  state.py       — SQLite persistence
  feed.py        — Optional testnet price feed
  config.py      — Validated configuration + .env loading
  main.py        — CLI runner with graceful shutdown
tests/           — 31 unit tests
rust-core/       — Zero-allocation Rust hot path + percentile benchmark
REVERSE_ENGINEERING.md — Upstream algorithm blueprint
```

## Testing

```bash
# Python (31 tests)
PYTHONPATH=src python -m unittest discover -s tests -v

# Rust (3 tests + benchmark)
cd rust-core && source $HOME/.cargo/env && cargo test && cargo run --release --bin bench
```

## CLI flags

| Flag | Description |
| --- | --- |
| `--mode {backtest,paper,dry_run}` | Execution mode (live is blocked). |
| `--ticks N` | Number of ticks to run. |
| `--gamma`, `--order-amount`, `--seed` | Strategy parameters. |
| `--equity-curve` | Compute equity/drawdown analytics. |
| `--report PATH` | Write JSON summary. |
| `--markdown PATH` | Write Markdown report. |
| `--metrics PATH` | Write Prometheus metrics snapshot. |
| `--event-log PATH` | Write JSONL audit log. |
| `--latency-ms MS` | Inject synthetic one-way exchange latency. |

## Safety defaults

- `execution_mode` defaults to `backtest`.
- `live` mode is rejected unless both `EXECUTION_MODE=live` and
  `ALLOW_LIVE_TRADING=true` are exported (loaded from `.env`).
- Layered risk: inventory cap, latched drawdown kill-switch, fat-finger
  max-order-size, price-band deviation, and duplicate-`client_order_id` guard.
- API keys are loaded only from `.env` (see `.env.example`).

## Notes

- The implementation mirrors the equations in `REVERSE_ENGINEERING.md`,
  including Hummingbot's tick-to-tick standard deviation (not variance).
- The upstream reference clones in `../../.upstream_cache/` are disposable; run
  `rm -rf .upstream_cache` to reclaim space.