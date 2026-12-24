"""Per-pot risk layer: every order a pot submits is checked first, and every decision is logged.

Every pot strategy extends :class:`PotStrategy`, whose ``submit_order`` runs the checks, so a
strategy cannot skip them (spec: ``pot-risk-layer``). A refused order never reaches the broker.
Nothing here relies on Nautilus's own balance or notional checks.

State lives in one directory so it survives a restart: the kill switch is a ``KILL`` file, a paused
pot is a file under ``paused/``, and the audit log is ``audit.sqlite``.
"""

from __future__ import annotations

import sqlite3
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from typing import Any

from nautilus_trader.config import StrategyConfig
from nautilus_trader.model.enums import PriceType
from nautilus_trader.trading.strategy import Strategy

from nautilus_trading.pipeline.approvals import ApprovalRequest, Verdict, get_source
from nautilus_trading.pipeline.pot_approvals import get_pot_source

# one worker: requests reach the person one at a time, in order
_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="approval")
MAX_PENDING_APPROVALS = 3


class PotStrategyConfig(StrategyConfig, frozen=True):
    """Limits for one pot. A limit left as ``None`` is not checked."""

    pot_id: str  # the pot's own id, the same one the manifest records
    state_dir: str
    start_money: float = 10_000.0
    daily_loss_limit: float | None = None  # money lost in one trading day
    drawdown_stop_pct: float | None = None  # percent of start money lost since the pot began
    max_position_notional: float | None = None  # open notional after the order
    approval: str | None = None  # "pot", "per_trade", "per_day" or None (no gate); see approvals.py
    approval_timeout_s: int = 120  # no answer by then means no trade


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
        self._db = sqlite3.connect(state / "audit.sqlite", check_same_thread=False)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS audit"
            "(ts TEXT, pot TEXT, side TEXT, qty INT, accepted INT, reason TEXT)"
        )
        self._day: Any = None
        self._day_start_equity = config.start_money
        self._day_halted = False
        self._pending: list[
            tuple[Any, Future[Verdict], tuple[Any, Any, Any]]
        ] = []  # awaiting a yes
        self._approved_day: Any = None  # per_day: the date a person approved this pot's entries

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
        if cfg.approval == "pot":  # the pot trades only while the person's decision says Approved
            pots = get_pot_source()
            if pots is None or not pots.approved(cfg.pot_id):
                return "pot_not_approved"  # fail closed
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
        if reason == "" and self._needs_approval(order):
            reason = self._request_approval(order, position_id, client_id, params)
            if reason == "":
                return  # the order waits for a person; it is sent only after a yes
        self._audit(order, reason)
        if reason == "":
            super().submit_order(order, position_id, client_id, params)

    # approvals -------------------------------------------------------------------------------

    def _needs_approval(self, order: Any) -> bool:  # noqa: ANN401
        cfg: PotStrategyConfig = self.config
        if (
            cfg.approval not in ("per_trade", "per_day") or order.is_reduce_only
        ):  # closing a position needs no yes
            return False
        return not (cfg.approval == "per_day" and self._approved_day == self.clock.utc_now().date())

    def _request_approval(
        self,
        order: Any,  # noqa: ANN401
        position_id: Any,  # noqa: ANN401
        client_id: Any,  # noqa: ANN401
        params: Any,  # noqa: ANN401
    ) -> str:
        """Start asking a person. Returns "" when the order now waits, else the refusal reason."""
        cfg: PotStrategyConfig = self.config
        source = get_source()
        if source is None:
            return "no_approval_source"  # fail closed: no way to ask means no trade
        if len(self._pending) >= MAX_PENDING_APPROVALS:
            return "approval_pending"
        request = ApprovalRequest(
            cfg.pot_id, str(order.instrument_id), order.side.name, float(order.quantity)
        )
        future: Future[Verdict] = _POOL.submit(source.ask, request, float(cfg.approval_timeout_s))
        self._pending.append((order, future, (position_id, client_id, params)))
        self._audit(order, "approval_requested")
        if len(self._pending) == 1:
            self.clock.set_timer(
                f"approval-{cfg.pot_id}", timedelta(seconds=1), callback=self._poll_approval
            )
        return ""

    def _poll_approval(self, _event: Any) -> None:  # noqa: ANN401
        # answers are taken in the order they were asked
        while self._pending and self._pending[0][1].done():
            order, future, (position_id, client_id, params) = self._pending.pop(0)
            try:
                verdict = future.result()
            except Exception:  # noqa: BLE001 - any failure to ask is a no
                verdict = Verdict.REJECTED
            if verdict is not Verdict.APPROVED:
                self._audit(order, f"approval_{verdict.value}")
                continue
            if self.config.approval == "per_day":
                self._approved_day = self.clock.utc_now().date()
            reason = self._refusal(order)  # the limits are checked again after the wait
            self._audit(order, reason)
            if reason == "":
                super().submit_order(order, position_id, client_id, params)
        name = f"approval-{self.config.pot_id}"
        if not self._pending and name in self.clock.timer_names:
            self.clock.cancel_timer(name)
