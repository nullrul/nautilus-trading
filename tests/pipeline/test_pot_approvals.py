"""A pot trades only while its Notion decision says Approved (spec: pot-risk-layer)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from nautilus_trading.pipeline.pot_approvals import (
    NotionApprovals,
    decisions,
    set_pot_source,
)

from .test_approvals import BuyThenClose, _reasons, _run, _sides

pytestmark = pytest.mark.filterwarnings("ignore")


def row(key: str, decision: str | None) -> dict[str, Any]:
    return {
        "properties": {
            "Pot key": {"rich_text": [{"plain_text": key}]},
            "Decision": {"select": {"name": decision} if decision else None},
        }
    }


class Table:
    """A fake Notion query endpoint, in two pages."""

    def __init__(self, rows: list[dict[str, Any]], fail: bool = False) -> None:
        self.rows, self.fail, self.calls = rows, fail, 0

    def __call__(self, url: str, token: str, body: dict[str, Any]) -> dict[str, Any]:
        self.calls += 1
        assert token == "t" and "databases/db1/query" in url  # noqa: S105
        if self.fail:
            raise OSError("down")
        start = int(body.get("start_cursor", 0))
        page = self.rows[start : start + 1]
        more = start + 1 < len(self.rows)
        return {"results": page, "has_more": more, "next_cursor": str(start + 1)}


class Clock:
    t = 0.0

    def __call__(self) -> float:
        return self.t


def make(table: Table, clock: Clock | None = None) -> NotionApprovals:
    return NotionApprovals("t", "db1", post=table, clock=clock or Clock(), ttl_s=300)


def test_only_an_approved_row_approves() -> None:
    table = Table([row("A", "Approved"), row("B", "Rejected"), row("C", None), row("D", "Retired")])
    src = make(table)
    assert src.refresh()
    assert [src.approved(k) for k in "ABCDE"] == [True, False, False, False, False]
    assert table.calls == 4  # one call per page


def test_empty_decisions_are_pending() -> None:
    assert decisions([row("A", None), row("", "Approved")]) == {}


def test_nothing_is_approved_before_the_first_read() -> None:
    assert not make(Table([row("A", "Approved")])).approved("A")


def test_a_failed_read_approves_nothing_new() -> None:
    src = make(Table([], fail=True))
    assert not src.refresh()
    assert not src.approved("A")


def test_a_stale_read_fails_closed() -> None:
    clock = Clock()
    src = make(Table([row("A", "Approved")]), clock)
    src.refresh()
    assert src.approved("A")
    clock.t = 301
    assert not src.approved("A")


def test_a_retired_decision_stops_new_entries_at_the_next_read() -> None:
    table = Table([row("A", "Approved")])
    src = make(table)
    src.refresh()
    table.rows = [row("A", "Retired")]
    src.refresh()
    assert not src.approved("A")


class Decisions:
    def __init__(self, *keys: str) -> None:
        self.keys = set(keys)

    def approved(self, pot_id: str) -> bool:
        return pot_id in self.keys


@pytest.fixture(autouse=True)
def _reset():
    set_pot_source(None)
    BuyThenClose.n = 0
    yield
    set_pot_source(None)


def test_an_approved_pot_enters_without_any_ask(tmp_path: Path) -> None:
    set_pot_source(Decisions("PotA-001"))
    engine = _run(tmp_path, BuyThenClose, "pot")
    assert _sides(engine)[:1] == ["BUY"]
    assert "approval_requested" not in _reasons(tmp_path)
    engine.dispose()


def test_a_pot_without_approval_does_not_enter(tmp_path: Path) -> None:
    set_pot_source(Decisions("Other-001"))
    engine = _run(tmp_path, BuyThenClose, "pot")
    assert _sides(engine) == []
    assert "pot_not_approved" in _reasons(tmp_path)
    engine.dispose()


def test_no_source_means_no_entry(tmp_path: Path) -> None:
    engine = _run(tmp_path, BuyThenClose, "pot")
    assert _sides(engine) == []
    assert "pot_not_approved" in _reasons(tmp_path)
    engine.dispose()


def test_every_shipped_pot_is_gated_by_its_proposal(tmp_path: Path) -> None:
    from nautilus_trading.pipeline import pots_run  # noqa: PLC0415

    manifests = pots_run.pot_manifests(tmp_path)
    assert {m.pot_id for m in manifests} == {"Base-001", "Trend-001"}
    assert all(m.config["approval"] == "pot" for m in manifests)
