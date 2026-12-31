"""A scan session must stay findable no matter how many chats outrank it.

The Signal Scan page reads the newest `scheduled-research:` session. It used
to fetch a generic newest-50 and filter client-side, so once 50 ordinary chats
were newer than the last scan the page showed "No scan has run yet" while the
scans were in fact running fine. The fix only works if the store filters
BEFORE applying the limit -- that is what these tests pin down.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.session.models import Session
from src.session.store import SessionStore


def _seed(store: SessionStore, sid: str, title: str, minutes_old: int) -> None:
    stamp = (datetime.now(timezone.utc) - timedelta(minutes=minutes_old)).isoformat()
    store.create_session(
        Session(session_id=sid, title=title, created_at=stamp, updated_at=stamp)
    )


def test_prefix_match_survives_being_outranked_by_the_limit(tmp_path: Path) -> None:
    store = SessionStore(tmp_path / "sessions")
    # The scan is the OLDEST row here -- exactly the crowd-out case.
    _seed(store, "scan0000000001", "scheduled-research:job-a", minutes_old=9_999)
    for i in range(60):
        _seed(store, f"chat{i:010d}", f"some chat {i}", minutes_old=i + 1)

    unfiltered = store.list_sessions(limit=50)
    assert not any((s.title or "").startswith("scheduled-research:") for s in unfiltered)

    found = store.list_sessions(limit=50, title_prefix="scheduled-research:")
    assert [s.session_id for s in found] == ["scan0000000001"]


def test_prefix_results_are_newest_first_and_capped(tmp_path: Path) -> None:
    store = SessionStore(tmp_path / "sessions")
    for i in range(5):
        _seed(store, f"scan{i:010d}", f"scheduled-research:job-{i}", minutes_old=i)
    _seed(store, "chat0000000001", "unrelated chat", minutes_old=0)

    found = store.list_sessions(limit=3, title_prefix="scheduled-research:")
    assert [s.session_id for s in found] == [
        "scan0000000000",
        "scan0000000001",
        "scan0000000002",
    ]


def test_no_prefix_is_unchanged(tmp_path: Path) -> None:
    store = SessionStore(tmp_path / "sessions")
    _seed(store, "scan0000000001", "scheduled-research:job-a", minutes_old=1)
    _seed(store, "chat0000000001", "chat", minutes_old=0)

    assert len(store.list_sessions(limit=50)) == 2
