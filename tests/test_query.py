from datetime import datetime, timezone

import pytest
from onenote_test_data import FakeClient, HIERARCHY

from onenote_desktop.hierarchy import parse_hierarchy
from onenote_desktop.query import find_todos, parse_since, recent_pages

NOW = datetime(2024, 1, 10, 12, 0, tzinfo=timezone.utc)


def test_parse_since():
    assert parse_since("7d", NOW) == datetime(2024, 1, 3, 12, 0, tzinfo=timezone.utc)
    assert parse_since("12h", NOW) == datetime(2024, 1, 10, 0, 0, tzinfo=timezone.utc)
    assert parse_since("2w", NOW).day == 27
    assert parse_since("2024-01-02T03:04:05Z") == datetime(2024, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
    assert parse_since("2024-01-02").tzinfo is not None  # local midnight, made aware
    assert parse_since("today", NOW) <= NOW
    with pytest.raises(ValueError, match="7d"):
        parse_since("last tuesday")


def test_recent_pages_newest_first_and_selectors():
    h = parse_hierarchy(HIERARCHY)
    since = datetime(2024, 1, 2, tzinfo=timezone.utc)
    assert [p.id for p in recent_pages(h, since)] == ["{P3}", "{P1}", "{P2}"]
    assert [p.id for p in recent_pages(h, since, ["*/Alpha"])] == ["{P3}"]
    assert recent_pages(h, datetime(2030, 1, 1, tzinfo=timezone.utc)) == []


def test_find_todos():
    client = FakeClient()
    pages = list(client.hierarchy().iter_pages())
    open_items = list(find_todos(client, pages))
    assert [(t.text, t.page_path) for t in open_items] == [("Open task", "Demo/Inbox/Welcome")]
    everything = [t.text for t in find_todos(client, pages, include_completed=True)]
    assert everything == ["Done task", "Open task"]
