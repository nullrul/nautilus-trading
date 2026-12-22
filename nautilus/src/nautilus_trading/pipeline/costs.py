"""Costs for backtests: a fixed fee per fill and slippage counted in whole ticks.

Nautilus's own ``FillModel`` can slip one tick with some probability. Validation needs a number of
ticks it can choose, so :class:`TickSlippageFillModel` makes every fill exactly that many ticks
worse than the market, and the cost stress can raise it (spec: ``validation``).
"""

from __future__ import annotations

from typing import Any

from nautilus_trader.backtest.models import FillModel
from nautilus_trader.model.book import OrderBook
from nautilus_trader.model.data import BookOrder
from nautilus_trader.model.enums import BookType, OrderSide
from nautilus_trader.model.objects import Price, Quantity

_DEEP = Quantity.from_int(1_000_000)  # deep enough that one order never walks the book


class TickSlippageFillModel(FillModel):
    """Every market fill is ``ticks`` ticks worse than the best price."""

    def __init__(self, ticks: int) -> None:
        super().__init__()
        self.ticks = ticks

    def get_orderbook_for_fill_simulation(
        self,
        instrument: Any,  # noqa: ANN401
        order: Any,  # noqa: ANN401, ARG002
        best_bid: Price,
        best_ask: Price,
    ) -> OrderBook:
        shift = float(instrument.price_increment) * self.ticks
        digits = instrument.price_precision
        book = OrderBook(instrument.id, BookType.L2_MBP)
        book.add(BookOrder(OrderSide.BUY, Price(float(best_bid) - shift, digits), _DEEP, 1), 0, 0)
        book.add(BookOrder(OrderSide.SELL, Price(float(best_ask) + shift, digits), _DEEP, 2), 0, 0)
        return book
