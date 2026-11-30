"""Markdown backtest report generator for the HFT showcase."""
from __future__ import annotations

from pathlib import Path
from typing import Optional


def _fmt_table(rows, headers):
    out = ["| " + " | ".join(headers) + " |"]
    out.append("| " + " | ".join(["---"] * len(headers)) + " |")
    for row in rows:
        out.append("| " + " | ".join(str(c) for c in row) + " |")
    return "\n".join(out)


def render_markdown(summary: dict, extra: Optional[dict] = None) -> str:
    lines = ["# Project A3 — Avellaneda-Stoikov Backtest Report", ""]

    lines.append("## Execution")
    exec_rows = [
        ["Mode", (extra or {}).get("mode", "backtest")],
        ["Ticks", (extra or {}).get("ticks", "n/a")],
        ["Seed", (extra or {}).get("seed", "n/a")],
        ["Trading pair", (extra or {}).get("trading_pair", "n/a")],
    ]
    lines.append(_fmt_table(exec_rows, ["Field", "Value"]))
    lines.append("")

    lines.append("## Portfolio")
    port_rows = [
        ["Inventory (base)", summary.get("inventory", "0")],
        ["Cash (quote)", summary.get("cash", "0")],
        ["Mid price", summary.get("mid", "0")],
        ["Portfolio value", summary.get("portfolio_value", "0")],
        ["Filled buys", summary.get("filled_buys", 0)],
        ["Filled sells", summary.get("filled_sells", 0)],
        ["Avg buy price", summary.get("avg_buy_price", "0")],
        ["Avg sell price", summary.get("avg_sell_price", "0")],
        ["Spread capture", summary.get("spread_capture", "0")],
        ["Maker fees", summary.get("maker_fees", "0")],
    ]
    lines.append(_fmt_table(port_rows, ["Metric", "Value"]))
    lines.append("")

    analytics = summary.get("analytics")
    if analytics:
        lines.append("## Analytics")
        a_rows = [
            ["Final equity", analytics.get("final_equity", "0")],
            ["Max drawdown %", analytics.get("max_drawdown_pct", "0")],
            ["Final inventory", analytics.get("final_inventory", "0")],
        ]
        lines.append(_fmt_table(a_rows, ["Metric", "Value"]))
        lines.append("")

    latency = summary.get("latency")
    if latency:
        lines.append("## Tick Latency (ns)")
        l_rows = [
            ["Samples", latency.get("count", 0)],
            ["p50", latency.get("p50_ns", 0)],
            ["p90", latency.get("p90_ns", 0)],
            ["p99", latency.get("p99_ns", 0)],
            ["p99.9", latency.get("p999_ns", 0)],
            ["min", latency.get("min_ns", 0)],
            ["max", latency.get("max_ns", 0)],
            ["mean", latency.get("mean_ns", 0)],
        ]
        lines.append(_fmt_table(l_rows, ["Percentile", "ns"]))
        lines.append("")

    lines.append("## Risk")
    risk_rows = [
        ["Halted", summary.get("halted", False)],
        ["Halt reason", summary.get("halt_reason") or "-"],
        ["Replay fingerprint", summary.get("replay_fingerprint", "-")],
    ]
    lines.append(_fmt_table(risk_rows, ["Field", "Value"]))
    lines.append("")
    return "\n".join(lines)


def write_markdown(path: str, summary: dict, extra: Optional[dict] = None) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(render_markdown(summary, extra), encoding="utf-8")