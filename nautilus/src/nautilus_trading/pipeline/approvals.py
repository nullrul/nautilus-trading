"""Approvals: a person says yes before an entry order goes out, or it does not go out.

``ApprovalSource.ask`` shows one request to the person and returns their verdict. A missing
answer is ``EXPIRED``; only ``APPROVED`` lets an order through. The source is swappable: the Mac
dialog below, a phone push later, or a fake in tests. No Claude session may answer a request: the
Mac source needs the person's Touch ID or password, which no session has.
"""

from __future__ import annotations

import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from typing import Protocol


class Verdict(Enum):
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"


@dataclass(frozen=True)
class ApprovalRequest:
    pot_id: str
    instrument: str
    side: str
    quantity: float

    def text(self) -> str:
        return (
            f"{self.pot_id}: {self.side} {self.quantity:g} {self.instrument} on the PAPER account"
        )


class ApprovalSource(Protocol):
    def ask(self, request: ApprovalRequest, timeout_s: float) -> Verdict: ...


_source: ApprovalSource | None = None


def set_source(source: ApprovalSource | None) -> None:
    """Install the approval source for this process (the service's program does this at start)."""
    global _source  # noqa: PLW0603
    _source = source


def get_source() -> ApprovalSource | None:
    return _source


Runner = Callable[[list[str]], "subprocess.CompletedProcess[str]"]


def _osascript(args: list[str]) -> subprocess.CompletedProcess[str]:  # pragma: no cover - macOS
    return subprocess.run(  # noqa: S603 - fixed argv, no shell
        ["/usr/bin/osascript", *args],
        capture_output=True,
        text=True,
        check=False,
    )


_SAFE = re.compile(r"[^A-Za-z0-9 :.,_/-]")


class MacApproval:
    """A macOS dialog with the order, then the system's own Touch ID or password prompt.

    The dialog names the order and has Approve and Reject; it gives up after ``timeout_s``. After
    Approve, ``do shell script ... with administrator privileges`` shows the standard
    authentication prompt, so a yes needs the person's fingerprint or password.
    """

    def __init__(self, run: Runner = _osascript) -> None:
        self._run = run

    def ask(self, request: ApprovalRequest, timeout_s: float) -> Verdict:
        text = _SAFE.sub("", request.text())
        dialog = (
            f'display dialog "{text}" with title "Paper trade approval" '
            f'buttons {{"Reject", "Approve"}} default button "Reject" '
            f"giving up after {int(timeout_s)}"
        )
        shown = self._run(["-e", dialog])
        if shown.returncode != 0:
            return Verdict.REJECTED  # the person closed the dialog
        if "gave up:true" in shown.stdout:
            return Verdict.EXPIRED
        if "button returned:Approve" not in shown.stdout:
            return Verdict.REJECTED
        auth = self._run(["-e", 'do shell script "/usr/bin/true" with administrator privileges'])
        return Verdict.APPROVED if auth.returncode == 0 else Verdict.REJECTED
