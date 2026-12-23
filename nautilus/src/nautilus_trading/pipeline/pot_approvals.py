"""Pot approvals: a pot trades on paper only while the person's decision on its proposal says Approved.

Research pitches a pot (its evidence and limits) as a row in a Notion table. The person sets the
row's Decision whenever it suits, with no expiry. The trading program only READS the table:
no Decision, or Rejected, or Retired, or a table it cannot read, means the pot does not enter
new trades. Closing orders are always allowed. Real money is a separate step and never follows
from this decision.

Known limit: the Notion connector Claude uses acts as the person, so Notion cannot tell a Claude
edit of Decision from the person's own. The rule is that no Claude session writes that field.
The source is swappable (``set_pot_source``), so a stronger one can replace this later.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import urllib.request
from collections.abc import Callable
from typing import Any, Protocol

log = logging.getLogger(__name__)

NOTION_VERSION = "2022-06-28"
APPROVED = "Approved"


class PotApprovals(Protocol):
    def approved(self, pot_id: str) -> bool: ...


_source: PotApprovals | None = None


def set_pot_source(source: PotApprovals | None) -> None:
    global _source  # noqa: PLW0603
    _source = source


def get_pot_source() -> PotApprovals | None:
    return _source


def _post(url: str, token: str, body: dict[str, Any]) -> dict[str, Any]:  # pragma: no cover - net
    request = urllib.request.Request(  # noqa: S310 - fixed https Notion URL
        url,
        data=json.dumps(body).encode(),
        headers={
            "Authorization": f"Bearer {token}",
            "Notion-Version": NOTION_VERSION,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=15) as response:  # noqa: S310
        result: dict[str, Any] = json.load(response)
    return result


def decisions(rows: list[dict[str, Any]]) -> dict[str, str]:
    """Pot key -> Decision, from Notion rows. An empty Decision is left out (pending)."""
    found: dict[str, str] = {}
    for row in rows:
        props = row.get("properties", {})
        key = "".join(
            p.get("plain_text", "") for p in props.get("Pot key", {}).get("rich_text", [])
        )
        choice = (props.get("Decision", {}).get("select") or {}).get("name")
        if key.strip() and choice:
            found[key.strip()] = choice
    return found


class NotionApprovals:
    """Reads the proposals table. Fails closed: a read older than ``ttl_s`` approves nothing."""

    def __init__(
        self,
        token: str,
        database_id: str,
        *,
        post: Callable[[str, str, dict[str, Any]], dict[str, Any]] = _post,
        clock: Callable[[], float] = time.monotonic,
        ttl_s: float = 300.0,
        refresh_s: float = 60.0,
    ) -> None:
        self._token, self._db, self._post, self._clock = token, database_id, post, clock
        self._ttl, self._every = ttl_s, refresh_s
        self._decisions: dict[str, str] = {}
        self._read_at: float | None = None
        self._stop = threading.Event()

    def refresh(self) -> bool:
        url = f"https://api.notion.com/v1/databases/{self._db}/query"
        try:
            rows: list[dict[str, Any]] = []
            body: dict[str, Any] = {"page_size": 100}
            while True:
                page = self._post(url, self._token, body)
                rows += page.get("results", [])
                if not page.get("has_more"):
                    break
                body = {"page_size": 100, "start_cursor": page["next_cursor"]}
        except Exception as exc:  # noqa: BLE001 - any failure to read means no approvals
            log.warning("could not read the proposals table: %s", type(exc).__name__)
            return False
        self._decisions, self._read_at = decisions(rows), self._clock()
        return True

    def approved(self, pot_id: str) -> bool:
        if self._read_at is None or self._clock() - self._read_at > self._ttl:
            return False
        return self._decisions.get(pot_id) == APPROVED

    def start(self) -> None:  # pragma: no cover - background thread
        self.refresh()

        def loop() -> None:
            while not self._stop.wait(self._every):
                self.refresh()

        threading.Thread(target=loop, name="pot-approvals", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()


TOKEN_FILE = "~/.config/agent-trader/notion-token"  # noqa: S105 - a path, not a secret
PROPOSALS_DB = "43f8e91c-d1b9-8151-8f63-e6a051efbec1"  # the Pot proposals table (Notion)


def load_notion_approvals(env: dict[str, str] | Any) -> NotionApprovals | None:  # noqa: ANN401
    """The Notion source, started, or None when the token or table is not set up (no trade)."""
    from pathlib import Path  # noqa: PLC0415

    token = env.get("NOTION_TOKEN", "").strip()
    if not token:
        path = Path(TOKEN_FILE).expanduser()
        token = path.read_text().strip() if path.is_file() else ""
    database = env.get("NOTION_PROPOSALS_DB", PROPOSALS_DB)
    if not token or not database:
        return None
    source = NotionApprovals(token, database)
    source.start()
    return source
