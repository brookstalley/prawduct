"""Guards for `tools/measure-self-citing-clear.py`.

The script re-derives the `clear-reason` detector's tuning figures from
transcripts. What could make it report a number it does not have: counting a
close that is not `SAFE TO CLEAR`, counting the same close twice (a transcript
repeats a turn across resumes), or reading a user turn as an assistant one.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
_TOOL = REPO_ROOT / "tools" / "measure-self-citing-clear.py"


def _load_tool():
    """The script as a module: its `main` runs here, with the test's HOME and streams."""
    spec = importlib.util.spec_from_file_location("measure_self_citing_clear", _TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _turn(kind: str, text: str) -> str:
    return json.dumps({"type": kind, "message": {"content": [{"type": "text", "text": text}]}})


def _close(verdict: str, reason: str) -> str:
    return f"Done.\n\n---\n\n`STATE` — x.\n\n`YOUR TURN` — y.\n\n`{verdict}` — {reason}"


def test_counts_distinct_safe_closes_and_names_self_citations(tmp_path, monkeypatch, capsys):
    project = tmp_path / ".claude" / "projects" / "-repo"
    project.mkdir(parents=True)
    self_citing = _close("SAFE TO CLEAR", "the questions are in this message.")
    lines = [
        _turn("assistant", self_citing),
        _turn("assistant", self_citing),  # the same turn again, as after a resume
        _turn("assistant", _close("SAFE TO CLEAR", "the findings are in the handoff notes.")),
        _turn("assistant", _close("DO NOT CLEAR", "the questions are in this message.")),
        _turn("user", self_citing),
    ]
    (project / "s.jsonl").write_text("\n".join(lines) + "\n")
    monkeypatch.setenv("HOME", str(tmp_path))
    code = _load_tool().main([])
    out = capsys.readouterr().out
    assert code == 0
    assert out.splitlines()[0] == "SAFE TO CLEAR closes: 2; self-citing: 1"
    assert "'are in this message'" in out
