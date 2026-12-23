"""Pitch a pot: the row a Claude session adds to the Notion table Pot proposals.

``render_pitch`` builds the properties and page text for ONE new row. It never sets Decision: that
field is the person's, and the trading program trades a pot only after they set it to Approved.
A pitch with an account number in it is refused, and so is one that tries to set Decision.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

POT_KEY = re.compile(r"^[A-Za-z]+-\d{3}$")
ACCOUNT = re.compile(r"\b[A-Z]{1,2}\d{6,}\b")


class PitchError(ValueError):
    pass


@dataclass(frozen=True)
class Pitch:
    properties: dict[str, str | int]
    content: str


def render_pitch(  # noqa: PLR0913 - one row has these parts
    *,
    pot_key: str,
    name: str,
    what: str,
    why: str,
    evidence: dict[str, str],
    limits: str,
    today: date,
) -> Pitch:
    if not POT_KEY.match(pot_key):
        raise PitchError("pot key must look like Base-001")
    if not (what.strip() and why.strip() and evidence and limits.strip()):
        raise PitchError("a pitch needs what, why, evidence and limits")
    body = "\n".join(
        [
            "## What it is",
            what.strip(),
            "",
            "## Why",
            why.strip(),
            "",
            "## Evidence (after costs)",
            *[f"- {key}: {value}" for key, value in evidence.items()],
            "",
            "## Limits",
            limits.strip(),
            "",
            "## What approving does",
            "The pot trades on paper every market day within its limits, with no request per trade, "
            "until you set Retired or Rejected.",
        ]
    )
    if ACCOUNT.search(body) or ACCOUNT.search(name):
        raise PitchError("an account number must not go into Notion")
    return Pitch(
        properties={
            "Name": name,
            "Pot key": pot_key,
            "date:Pitched:start": today.isoformat(),
            "date:Pitched:is_datetime": 0,
        },
        content=body,
    )
