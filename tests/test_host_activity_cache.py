"""The transcript-activity cache evicts by a write sequence, not by the clock.

An entry's ``read_at`` only orders eviction, and compares with no stamp, so it is a counter one
past the largest already stored: a read does not depend on what time it is, and an entry written
by an older build, which stored an epoch, still orders correctly against the newer ones.
"""

from __future__ import annotations

import json
from pathlib import Path

from lib import host


def _entry(read_at):
    return {"dev": 1, "inode": 1, "offset": 0, "check": "", "read_at": read_at, "scan": {}}


def test_the_next_entry_is_one_past_the_largest_stored():
    assert host._next_read_at({}) == 1
    assert host._next_read_at({"a": _entry(5), "b": _entry(9), "c": _entry(2)}) == 10
    assert host._next_read_at({"a": {"offset": 0}, "b": "junk", "c": _entry("x")}) == 1


def test_an_entry_from_an_older_build_that_stored_an_epoch_is_ordered_below_the_new_ones(tmp_path):
    cache = str(tmp_path / "cache.json")
    epoch = 1_767_268_800.5
    Path(cache).write_text(json.dumps({
        "schema": host._CACHE_SCHEMA, "transcripts": {"old": _entry(epoch)},
    }))
    stat = (tmp_path / "t.jsonl")
    stat.write_text("")
    scan = host._TranscriptScan()
    host._store_scan(cache, "new", stat.stat(), 0, "", scan)
    stored = json.loads(Path(cache).read_text())["transcripts"]
    assert stored["new"]["read_at"] > stored["old"]["read_at"]


def test_the_oldest_read_is_the_one_evicted(tmp_path, monkeypatch):
    monkeypatch.setattr(host, "ACTIVITY_CACHE_TRANSCRIPTS", 2)
    cache = str(tmp_path / "cache.json")
    stat = tmp_path / "t.jsonl"
    stat.write_text("")
    for name in ("first", "second", "third"):
        host._store_scan(cache, name, stat.stat(), 0, "", host._TranscriptScan())
    assert set(json.loads(Path(cache).read_text())["transcripts"]) == {"second", "third"}
