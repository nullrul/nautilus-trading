"""A fill ledger that books each fill once, so a restart never duplicates one.

Fills are keyed by ``(order_id, fill_id)``. Recording a key that is already there does nothing and
says so. After a restart, :func:`reconcile` replays the fills the venue reports and books only the
ones the ledger has not seen (spec: ``validation``, "A restart duplicates no fills").
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class FillRecord:
    order_id: str
    fill_id: str
    instrument: str
    side: str  # "BUY" or "SELL"
    quantity: float
    price: float


class FillLedger:
    def __init__(self, path: Path) -> None:
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS orders (order_id TEXT PRIMARY KEY, instrument TEXT, "
            "side TEXT, quantity REAL, limit_price REAL)"
        )
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS fills (order_id TEXT, fill_id TEXT, instrument TEXT, "
            "side TEXT, quantity REAL, price REAL, PRIMARY KEY (order_id, fill_id))"
        )
        self._db.commit()

    def record_order(  # noqa: PLR0913 - one argument per recorded field
        self,
        order_id: str,
        instrument: str,
        side: str,
        quantity: float,
        limit_price: float | None = None,
    ) -> None:
        self._db.execute(
            "INSERT OR IGNORE INTO orders VALUES (?, ?, ?, ?, ?)",
            (order_id, instrument, side, quantity, limit_price),
        )
        self._db.commit()

    def mismatches(self) -> list[str]:
        """Every way the fills disagree with the recorded orders; empty when they match.

        Each order must be filled by exactly its quantity, on its instrument and side, and a fill
        must not be worse than the order's limit price (when it has one).
        """
        problems = [f"fill for unknown order {oid}" for oid in self.unknown_fills()]
        orders = self._db.execute(
            "SELECT order_id, instrument, side, quantity, limit_price FROM orders"
        ).fetchall()
        all_fills = self.fills()
        for order_id, instrument, side, quantity, limit in orders:
            fills = [f for f in all_fills if f.order_id == order_id]
            if not fills:
                problems.append(f"order {order_id} has no fill")
                continue
            if any(f.instrument != instrument or f.side != side for f in fills):
                problems.append(f"order {order_id}: a fill has another instrument or side")
            filled = sum(f.quantity for f in fills)
            if abs(filled - quantity) > 1e-9:
                problems.append(f"order {order_id}: filled {filled} of {quantity}")
            for f in fills:
                if limit is None:
                    continue
                worse = f.price > limit if side == "BUY" else f.price < limit
                if worse:
                    problems.append(f"order {order_id}: fill price {f.price} is beyond {limit}")
        return problems

    def record_fill(self, fill: FillRecord) -> bool:
        """Book a fill. Returns False, and changes nothing, if it was booked before."""
        cur = self._db.execute(
            "INSERT OR IGNORE INTO fills VALUES (?, ?, ?, ?, ?, ?)",
            (fill.order_id, fill.fill_id, fill.instrument, fill.side, fill.quantity, fill.price),
        )
        self._db.commit()
        return cur.rowcount == 1

    def fills(self) -> list[FillRecord]:
        rows = self._db.execute(
            "SELECT order_id, fill_id, instrument, side, quantity, price FROM fills ORDER BY rowid"
        ).fetchall()
        return [FillRecord(*row) for row in rows]

    def unknown_fills(self) -> list[str]:
        """Order ids that have a fill but no recorded order: a reconciliation break."""
        rows = self._db.execute(
            "SELECT DISTINCT f.order_id FROM fills f LEFT JOIN orders o USING (order_id) "
            "WHERE o.order_id IS NULL"
        ).fetchall()
        return [r[0] for r in rows]

    def close(self) -> None:
        self._db.close()


def reconcile(ledger: FillLedger, reported: Iterable[FillRecord]) -> list[FillRecord]:
    """Book the reported fills the ledger lacks. Returns the newly booked ones."""
    return [fill for fill in reported if ledger.record_fill(fill)]


def fills_from_orders(orders: Iterable[object]) -> list[FillRecord]:
    """The fill records of Nautilus orders, read from their events (the venue's own report)."""
    from nautilus_trader.model.events import OrderFilled  # noqa: PLC0415

    return [
        FillRecord(
            order_id=str(event.client_order_id),
            fill_id=str(event.trade_id),
            instrument=str(event.instrument_id),
            side=event.order_side.name,
            quantity=float(event.last_qty),
            price=float(event.last_px),
        )
        for order in orders
        for event in order.events  # type: ignore[attr-defined]
        if isinstance(event, OrderFilled)
    ]
