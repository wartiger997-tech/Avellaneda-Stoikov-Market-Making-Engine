"""CLI runner for backtest / paper / dry-run Avellaneda-Stoikov sessions."""
from __future__ import annotations

import argparse
import json
import logging
import signal
import sys
from decimal import Decimal
from pathlib import Path

from .analytics import compute_equity_curve, summarize
from .config import AvellanedaConfig
from .engine import AvellanedaMarketMaker
from .exchange import DryRunExchange, LocalExchange
from .report import write_markdown

logger = logging.getLogger(__name__)


def _build_exchange(config: AvellanedaConfig):
    if config.execution_mode == "dry_run":
        return DryRunExchange(config)
    return LocalExchange(config)


def _install_signal_handlers(stop_flag: dict) -> None:
    def _handler(signum, frame):  # noqa: ARG001
        logger.warning("Received signal %s — graceful shutdown", signum)
        stop_flag["stop"] = True

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _handler)
        except (ValueError, OSError):  # pragma: no cover - non-main thread
            pass


def main(argv=None):
    parser = argparse.ArgumentParser(description="Project A3 — Avellaneda-Stoikov MM")
    parser.add_argument(
        "--mode",
        choices=["backtest", "paper", "dry_run"],
        default="backtest",
        help="Execution mode (paper/dry_run are safe, live is disabled).",
    )
    parser.add_argument("--ticks", type=int, default=500, help="Number of ticks to run.")
    parser.add_argument("--gamma", type=Decimal, default=Decimal("0.5"))
    parser.add_argument("--order-amount", type=Decimal, default=Decimal("0.05"))
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--report", type=str, default=None, help="Write JSON summary report.")
    parser.add_argument("--markdown", type=str, default=None, help="Write Markdown report.")
    parser.add_argument("--metrics", type=str, default=None, help="Write Prometheus metrics snapshot.")
    parser.add_argument("--event-log", type=str, default=None, help="Write JSONL event audit log.")
    parser.add_argument("--latency-ms", type=float, default=0.0, help="Inject exchange latency (ms).")
    parser.add_argument("--equity-curve", action="store_true", help="Compute equity curve analytics.")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    if args.mode == "live":
        raise SystemExit("Live execution is disabled by default. See config.validate().")

    config = AvellanedaConfig(
        execution_mode=args.mode,
        risk_factor_gamma=args.gamma,
        order_amount=args.order_amount,
        seed=args.seed,
        order_refresh_time=5.0,
        filled_order_delay=10.0,
        max_order_age=60.0,
        volatility_buffer_size=30,
        trading_intensity_buffer_size=30,
        latency_injection_ms=args.latency_ms,
    )
    config.load_env()

    exchange = _build_exchange(config)
    engine = AvellanedaMarketMaker(config, exchange=exchange, event_log_path=args.event_log)

    stop_flag = {"stop": False}
    _install_signal_handlers(stop_flag)

    ticks_run = 0
    for t in range(args.ticks):
        if stop_flag["stop"]:
            break
        engine.tick(float(t))
        ticks_run += 1
        if engine.risk.halted:
            logger.warning("Engine halted: %s", engine.risk.halt_reason)
            break

    summary = engine.summary()
    if args.equity_curve:
        mids = getattr(exchange, "_mid_history", []) or [engine.ex.get_mid_price()]
        pts = compute_equity_curve(
            engine.fills,
            config.initial_base_balance,
            config.initial_quote_balance,
            mids,
            config.maker_fee_pct,
        )
        summary["analytics"] = summarize(pts)

    extra = {
        "mode": args.mode,
        "ticks": ticks_run,
        "seed": args.seed,
        "trading_pair": config.trading_pair,
    }

    if args.report:
        Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report).write_text(json.dumps({**summary, **extra}, indent=2), encoding="utf-8")
    if args.markdown:
        write_markdown(args.markdown, summary, extra)
    if args.metrics:
        Path(args.metrics).parent.mkdir(parents=True, exist_ok=True)
        Path(args.metrics).write_text(engine.metrics.render(), encoding="utf-8")

    engine.events.emit("STOP", ticks=ticks_run, fingerprint=summary["replay_fingerprint"])
    engine.events.close()

    print(json.dumps({**summary, **extra}, indent=2))


if __name__ == "__main__":
    main()