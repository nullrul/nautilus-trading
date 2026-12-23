"""The research job's bookkeeping: an explicit candidate list and a record of every try.

Candidates come from a file, not from a search that grows by itself. Every candidate that is run
gets a trial record, winner or loser, so a pitch can say how many were tried (spec:
``research-job``). Nothing here touches IB Gateway, Notion or orders.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import msgspec
import msgspec.yaml

from nautilus_trading.pipeline.validation import ValidationError

OUTCOMES = ("rejected", "frozen", "pitched", "no_data")


class Candidate(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    """A registered strategy and one fixed parameter set. ``source`` says where the idea came from."""

    name: str
    strategy: str
    params: dict[str, Any] = {}
    source: str = "list"


def candidate_id(candidate: Candidate) -> str:
    """Stable id of exactly this strategy and parameter set (the name does not count)."""
    canonical = json.dumps(
        {"strategy": candidate.strategy, "params": candidate.params},
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()[:16]


def load_candidates(path: Path) -> list[Candidate]:
    """Read the candidate list. A repeated strategy and parameter set is refused."""
    try:
        found = msgspec.yaml.decode(path.read_bytes(), type=dict[str, list[Candidate]])
    except (OSError, msgspec.DecodeError, msgspec.ValidationError) as err:
        raise ValidationError(f"candidate list unreadable: {err}") from err
    candidates = found.get("candidates", [])
    seen: set[str] = set()
    for cand in candidates:
        ident = candidate_id(cand)
        if ident in seen:
            raise ValidationError(f"candidate {cand.name} repeats an earlier strategy and params")
        seen.add(ident)
    return candidates


@dataclass(frozen=True)
class Trial:
    candidate_id: str
    name: str
    source: str
    window: tuple[str, str]
    outcome: str
    reason: str
    net_pnl: float | None = None


def record_trial(state_dir: Path, run: str, trial: Trial) -> None:
    """Append one line to the run's trial file. The file only grows."""
    if trial.outcome not in OUTCOMES:
        raise ValidationError(f"unknown outcome {trial.outcome!r}")
    path = state_dir / "trials" / f"{run}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    line = {
        "candidate_id": trial.candidate_id,
        "name": trial.name,
        "source": trial.source,
        "window": list(trial.window),
        "outcome": trial.outcome,
        "reason": trial.reason,
        "net_pnl": trial.net_pnl,
    }
    with path.open("a") as handle:
        handle.write(json.dumps(line) + "\n")


def read_trials(state_dir: Path, run: str) -> list[dict[str, Any]]:
    path = state_dir / "trials" / f"{run}.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def tries_in_run(state_dir: Path, run: str) -> int:
    """How many different candidates were tried in this run (what a pitch must state)."""
    return len({t["candidate_id"] for t in read_trials(state_dir, run)})


def run_name(today: date, label: str = "") -> str:
    return f"{today.isoformat()}{('-' + label) if label else ''}"
