"""The paper service: wait for the market, run the two-order test once, then run the two pots.

Turned on once by the person (``scripts/paper_service.sh on``) and turned off with one command
(``off``). It trades the IBKR PAPER account only: every step is a separate program that refuses
unless the port and account are paper. Nothing here is started by a Claude session.

Each cycle, while the market is open and no ``KILL`` file exists:

1. If the two-order milestone has not passed, run it. Pass: remember it. Not paper (exit 2): halt.
   Anything else counts as a failed try; after three failed tries the service halts.
2. Once the milestone has passed, run the pots until shortly before the close.

A halt writes ``HALT`` with the reason in the state folder and stops the loop; the person deletes
the file after looking at it. The kill switch is the ``KILL`` file in the same folder.
"""

from __future__ import annotations

import subprocess
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import msgspec.yaml

from nautilus_trading.pipeline.milestone_run import us_stock_open

STATE_DIR = Path(__file__).resolve().parents[3] / ".service-state"
MAX_FAILED_TRIES = 3
POLL_SECONDS = 60
EXIT_NOT_PAPER = 2
EXIT_MARKET_CLOSED = 3

Runner = Callable[[str], int]


def run_module(module: str) -> int:
    """Run one pipeline program as its own process, so each node gets a clean interpreter."""
    return subprocess.run(  # noqa: S603 - fixed argv, no shell
        [sys.executable, "-m", f"nautilus_trading.pipeline.{module}"], check=False
    ).returncode


class ServiceState(msgspec.Struct):
    milestone_passed: bool = False
    failed_tries: int = 0


def _state_path(state_dir: Path) -> Path:
    return state_dir / "service.yaml"


def load_state(state_dir: Path) -> ServiceState:
    path = _state_path(state_dir)
    return (
        msgspec.yaml.decode(path.read_bytes(), type=ServiceState)
        if path.exists()
        else ServiceState()
    )


def save_state(state_dir: Path, state: ServiceState) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    _state_path(state_dir).write_bytes(msgspec.yaml.encode(state))


def halt(state_dir: Path, reason: str) -> str:
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / "HALT").write_text(reason + "\n")
    return f"halted: {reason}"


def tick(state_dir: Path, *, run: Runner = run_module, now: datetime | None = None) -> str:
    """One pass of the loop. Returns what happened, in words (also used by the tests)."""
    when = now or datetime.now(UTC)
    if (state_dir / "KILL").exists():
        return "killed: the KILL file is present"
    if (state_dir / "HALT").exists():
        return "halted: " + (state_dir / "HALT").read_text().strip()
    if not us_stock_open(when):
        return "waiting for the market"
    state = load_state(state_dir)
    if not state.milestone_passed:
        code = run("milestone_run")
        if code == 0:
            state.milestone_passed = True
            save_state(state_dir, state)
            return "milestone passed"
        if code == EXIT_NOT_PAPER:
            return halt(state_dir, "the milestone refused: not a paper account")
        if code == EXIT_MARKET_CLOSED:
            return "waiting for the market"
        state.failed_tries += 1
        save_state(state_dir, state)
        if state.failed_tries >= MAX_FAILED_TRIES:
            return halt(state_dir, f"the milestone failed {state.failed_tries} times")
        return f"milestone failed, try {state.failed_tries} of {MAX_FAILED_TRIES}"
    code = run("pots_run")
    if code == EXIT_NOT_PAPER:
        return halt(state_dir, "the pots run refused: not a paper account")
    return "pots ran" if code == 0 else f"pots run ended with code {code}"


def main() -> None:
    while True:
        result = tick(STATE_DIR)
        print(f"{datetime.now(UTC).isoformat(timespec='seconds')} {result}", flush=True)  # noqa: T201
        if result.startswith(("halted", "killed")):
            sys.exit(0 if result.startswith("killed") else 1)
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main()
