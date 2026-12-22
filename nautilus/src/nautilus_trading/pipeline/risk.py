"""Per-pot risk layer: every order a pot submits is checked first, and every decision is logged.

Every pot strategy extends :class:`PotStrategy`, whose ``submit_order`` runs the checks, so a
strategy cannot skip them (spec: ``pot-risk-layer``). A refused order never reaches the broker.
Nothing here relies on Nautilus's own balance or notional checks.

State lives in one directory so it survives a restart: the kill switch is a ``KILL`` file, a paused
pot is a file under ``paused/``, and the audit log is ``audit.sqlite``.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from nautilus_trader.config import StrategyConfig
from nautilus_trader.model.enums import PriceType
from nautilus_trader.trading.strategy import Strategy


class PotStrategyConfig(StrategyConfig, frozen=True):
    """Limits for one pot. A limit left as ``None`` is not checked."""

    pot_id: str  # the pot's own id, the same one the manifest records
    state_dir: str
    start_money: float = 10_000.0
    daily_loss_limit: float | None = None  # money lost in one trading day
    drawdown_stop_pct: float | None = None  # percent of start money lost since the pot began
    max_position_notional: float | None = None  # open notional after the order


def set_kill_switch(state_dir: str | Path, *, on: bool) -> None:
    flag = Path(state_dir) / "KILL"
    if on:
        flag.parent.mkdir(parents=True, exist_ok=True)
        flag.touch()
    else:
        flag.unlink(missing_ok=True)


def kill_switch_on(state_dir: str | Path) -> bool:
    return (Path(state_dir) / "KILL").exists()


def _paused_flag(state_dir: str | Path, pot_id: str) -> Path:
    return Path(state_dir) / "paused" / pot_id


def pause_pot(state_dir: str | Path, pot_id: str) -> None:
    flag = _paused_flag(state_dir, pot_id)
    flag.parent.mkdir(parents=True, exist_ok=True)
    flag.touch()


def resume_pot(state_dir: str | Path, pot_id: str) -> None:
    _paused_flag(state_dir, pot_id).unlink(missing_ok=True)


def pot_paused(state_dir: str | Path, pot_id: str) -> bool:
    return _paused_flag(state_dir, pot_id).exists()


class PotStrategy(Strategy):
    """Base class for pot strategies. Do not override ``submit_order``."""

    def __init__(self, config: PotStrategyConfig) -> None:
        super().__init__(config)
        state = Path(config.state_dir)
        state.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(state / "audit.sqlite")
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS audit"
            "(ts TEXT, pot TEXT, side TEXT, qty INT, accepted INT, reason TEXT)"
        )
        self._day: Any = None
        self._day_start_equity = config.start_money
        self._day_halted = False

    def pot_equity(self) -> float:
        """Start money plus this pot's own realized and unrealized P&L, never the whole account."""
        equity = float(self.config.start_money)
        for position in self.cache.positions(strategy_id=self.id):
            equity += position.realized_pnl.as_double()
            if position.is_open:
                price = self.cache.price(position.instrument_id, PriceType.LAST)
                if price is not None:
                    equity += position.unrealized_pnl(price).as_double()
        return equity

    def open_notional(self) -> float:
        total = 0.0
        for position in self.cache.positions_open(strategy_id=self.id):
            price = self.cache.price(position.instrument_id, PriceType.LAST)
            if price is not None:
                total += float(position.quantity) * price.as_double()
        return total

    def _refusal(self, order: Any) -> str:  # noqa: ANN401
        """The reason this order is refused, or an empty string if it may go."""
        cfg: PotStrategyConfig = self.config
        if kill_switch_on(cfg.state_dir):
            return "kill_switch"
        if order.is_reduce_only:  # closing a position is always allowed
            return ""
        equity = self.pot_equity()
        today = self.clock.utc_now().date()
        if today != self._day:  # a new trading day resets the daily limit
            self._day, self._day_halted, self._day_start_equity = today, False, equity
        if pot_paused(cfg.state_dir, cfg.pot_id):
            return "drawdown_stop"
        if cfg.drawdown_stop_pct is not None:
            lost_pct = (cfg.start_money - equity) / cfg.start_money * 100
            if lost_pct >= cfg.drawdown_stop_pct:
                pause_pot(cfg.state_dir, cfg.pot_id)
                return "drawdown_stop"
        if self._day_halted:
            return "daily_loss"
        if (
            cfg.daily_loss_limit is not None
            and self._day_start_equity - equity >= cfg.daily_loss_limit
        ):
            self._day_halted = True
            return "daily_loss"
        if cfg.max_position_notional is not None:
            price = self.cache.price(order.instrument_id, PriceType.LAST)
            order_notional = float(order.quantity) * price.as_double() if price is not None else 0.0
            if self.open_notional() + order_notional > cfg.max_position_notional:
                return "position_cap"
        return ""

    def _audit(self, order: Any, reason: str) -> None:  # noqa: ANN401
        self._db.execute(
            "INSERT INTO audit VALUES (?,?,?,?,?,?)",
            (
                self.clock.utc_now().isoformat(),
                self.config.pot_id,
                order.side.name,
                int(order.quantity),
                int(reason == ""),
                reason,
            ),
        )
        self._db.commit()

    def submit_order(
        self,
        order: Any,  # noqa: ANN401
        position_id: Any = None,  # noqa: ANN401
        client_id: Any = None,  # noqa: ANN401
        params: Any = None,  # noqa: ANN401
    ) -> None:
        reason = self._refusal(order)
        self._audit(order, reason)
        if reason == "":
            super().submit_order(order, position_id, client_id, params)
