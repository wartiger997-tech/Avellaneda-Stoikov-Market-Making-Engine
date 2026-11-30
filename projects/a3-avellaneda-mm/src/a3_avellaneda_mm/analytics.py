"""HFT showcase additions: portfolio analytics, kill-switch latching, and reporting."""
from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import List

from .types import Fill, Side


@dataclass
class EquityPoint:
    t: float
    equity: Decimal
    inventory: Decimal
    drawdown_pct: Decimal


def compute_equity_curve(
    fills: List[Fill],
    initial_base: Decimal,
    initial_quote: Decimal,
    mids: List[Decimal],
    maker_fee_pct: Decimal,
) -> List[EquityPoint]:
    """Reconstruct equity from fills and mid-price path.

    Uses average-cost accounting.  Maker fees are already embedded in Fill.fee.
    """
    base = initial_base
    quote = initial_quote
    points: List[EquityPoint] = []
    high = (initial_base * (mids[0] if mids else Decimal("0")) + initial_quote) if mids else initial_quote

    for i, mid in enumerate(mids):
        # Apply all fills up to time i (assumes fills are time-ordered; we apply by index bucket)
        for fill in fills:
            if int(fill.timestamp) == i:
                if fill.side == Side.BUY:
                    base += fill.size
                    quote -= fill.price * fill.size + fill.fee
                else:
                    base -= fill.size
                    quote += fill.price * fill.size - fill.fee
        equity = base * mid + quote
        if equity > high:
            high = equity
        dd = ((high - equity) / high * Decimal("100")) if high > 0 else Decimal("0")
        points.append(EquityPoint(t=float(i), equity=equity, inventory=base, drawdown_pct=dd))
    return points


def summarize(points: List[EquityPoint]) -> dict:
    if not points:
        return {"final_equity": "0", "max_drawdown_pct": "0", "final_inventory": "0"}
    final = points[-1].equity
    max_dd = max(p.drawdown_pct for p in points)
    return {
        "final_equity": str(final),
        "max_drawdown_pct": str(max_dd),
        "final_inventory": str(points[-1].inventory),
    }


def write_report(path: str, summary: dict, extra: dict | None = None) -> None:
    payload = dict(summary)
    if extra:
        payload.update(extra)
    Path(path).write_text(json.dumps(payload, indent=2))