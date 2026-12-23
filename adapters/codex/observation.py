"""Observed hook receipts for the experimental Codex adapter.

Receipts are diagnostic evidence, not proof that Codex currently trusts hooks.
Each session's receipt holds the latest event of each kind, and a session start
removes receipts too old for doctor to read, so the store stays small.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

#: The oldest receipt doctor reads, and the age at which one is removed.
MAX_RECEIPT_AGE = timedelta(days=1)


def _checkout(project: Path) -> tuple[Path, str] | None:
    """The governed checkout's root and its identity (its canonical Git common
    directory, hashed), or ``None`` when ``project`` is not in one."""
    try:
        root = Path(subprocess.check_output(
            ["git", "rev-parse", "--show-toplevel"], cwd=project,
            stderr=subprocess.DEVNULL, text=True,
        ).strip()).resolve(strict=True)
        common = subprocess.check_output(
            ["git", "rev-parse", "--git-common-dir"], cwd=root,
            stderr=subprocess.DEVNULL, text=True,
        ).strip()
        git_dir = (root / common).resolve(strict=True)
        if not (root / ".prawduct").is_dir():
            return None
        return root, hashlib.sha256(str(git_dir).encode()).hexdigest()
    except (OSError, subprocess.CalledProcessError, ValueError):
        return None


def _locate(project: Path, session_id: str | None) -> tuple[Path | None, str, str]:
    """``(receipt path, repo identity, "")``, or ``(None, "", why not)``."""
    configured = os.environ.get("PLUGIN_DATA")
    if not configured:
        return None, "", "PLUGIN_DATA is not set"
    if not Path(configured).is_absolute():
        return None, "", "PLUGIN_DATA is not an absolute path"
    if not session_id:
        return None, "", "no session ID"
    checkout = _checkout(project)
    if checkout is None:
        return None, "", "not a governed Git checkout"
    root, identity = checkout
    directory = Path(configured).resolve()
    if directory == root or root in directory.parents:
        return None, "", "PLUGIN_DATA is inside the governed checkout"
    key = hashlib.sha256(f"{identity}\0{session_id}".encode()).hexdigest()
    return directory / "prawduct-observed-hooks" / f"{key}.json", identity, ""


def unavailable_reason(project: Path, session_id: str | None) -> str:
    """Why no receipt can be kept or read here, or ``""`` when one can."""
    return _locate(project, session_id)[2]


def marker_path(project: Path, session_id: str | None) -> Path | None:
    return _locate(project, session_id)[0]


def read_marker(project: Path, session_id: str | None) -> dict | None:
    path, identity, _ = _locate(project, session_id)
    if path is None:
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if (not isinstance(data, dict) or data.get("repo_identity") != identity
            or data.get("session_id") != session_id or not isinstance(data.get("events"), list)):
        return None
    return data


def _remove_expired(directory: Path, now: datetime) -> None:
    oldest = (now - MAX_RECEIPT_AGE).timestamp()
    for path in (*directory.glob("*.json"), *directory.glob(".receipt-*")):
        try:
            if path.stat().st_mtime < oldest:
                path.unlink()
        except OSError:
            continue  # Another session removed it, or it stays until the next start.


def record(project: Path, event, *, source: str | None = None,
           overflow: bool | None = None) -> str:
    """Record one fired hook; a valid boundary replaces only its own marker.

    Returns ``""``, or why nothing was written."""
    if event.event == "session_start" and event.session_boundary is None:
        return "the session source is not one the adapter records"
    path, identity, why = _locate(project, event.session_id)
    if path is None:
        return why
    previous = None if event.session_boundary is True else read_marker(project, event.session_id)
    from lib import clock  # the entry point has put the canonical plugin on sys.path

    now = clock.now()
    item = {
        "event": event.event,
        "fields_present": sorted(event.fields_present),
        "observed_at": now.isoformat(),
    }
    if event.event == "session_start":
        item.update(source=source, boundary=event.session_boundary, overflow=overflow)
    kept = [e for e in (previous or {}).get("events", [])
            if isinstance(e, dict) and e.get("event") != event.event]
    data = {"repo_identity": identity, "session_id": event.session_id, "events": [*kept, item]}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent,
                                         prefix=".receipt-", delete=False) as temp:
            json.dump(data, temp, sort_keys=True)
            temp_path = Path(temp.name)
        try:
            os.replace(temp_path, path)
        finally:
            temp_path.unlink(missing_ok=True)
    except OSError as exc:
        return f"{type(exc).__name__}: {exc}"
    if event.event == "session_start":
        _remove_expired(path.parent, now)
    return ""
