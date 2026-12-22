"""The known-answer futures test: costs counted tick by tick (spec: validation, task 5.1).

A synthetic dated contract with multiplier 10 and tick 0.25. The reference strategy buys at 100
and sells at 101 with a fee of 1 on each side. Gross is (101 - 100) x 10 = 10.
"""

import pytest

from nautilus_trading.cli._strategy_specs import get_strategy_specs
from nautilus_trading.pipeline.known_answer import run_round_trip

pytestmark = pytest.mark.filterwarnings("ignore")


def test_no_slippage_nets_gross_minus_fees() -> None:
    result = run_round_trip(slippage_ticks=0)
    assert result.fill_prices == (100.0, 101.0)
    assert result.net_pnl == 8.0  # 10 gross - 2 fees


def test_one_tick_of_slippage_each_side_nets_three() -> None:
    result = run_round_trip(slippage_ticks=1)
    assert result.fill_prices == (100.25, 100.75)  # each fill one tick worse
    assert result.net_pnl == 3.0  # 10 gross - 2 fees - 5 slippage


def test_two_ticks_of_slippage_each_side_nets_minus_two() -> None:
    result = run_round_trip(slippage_ticks=2)
    assert result.fill_prices == (100.5, 100.5)
    assert result.net_pnl == -2.0  # 10 gross - 2 fees - 10 slippage


def test_the_account_balance_agrees_with_the_position() -> None:
    result = run_round_trip(slippage_ticks=1)
    assert result.final_balance == 100_000.0 + result.net_pnl


def test_the_contract_is_dated_and_its_terms_are_explicit() -> None:
    result = run_round_trip(slippage_ticks=0)
    assert result.multiplier == 10
    assert result.tick == 0.25
    assert result.expiry.startswith("2027-03-19")


def test_the_reference_strategy_is_registered_as_an_entry_point() -> None:
    assert "reference_roundtrip" in get_strategy_specs()
