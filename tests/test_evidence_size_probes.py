"""The oversized-evidence-store advisory (#953).

The clone-shared ``evidence.jsonl`` is append-only and parsed whole on every gate
call. The probe reads one ``stat`` against a byte threshold, keeps a size-free
evidence so a dismissal survives appends, stays silent where there is no store,
and answers "could not look" (``None``) where a store will not stat. ``evidence status`` gains the per-kind byte split that says where the
growth is.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from lib import evidence, probe_families
from lib import evidence_size_probes as esp
from lib.advisory_store import ProjectState, clear_registry, compute_id, make_codebase, run_all_probes


@pytest.fixture(autouse=True)
def _isolated_registry():
    clear_registry()
    yield
    clear_registry()


def _repo(tmp_path: Path, threshold: str | None = "1") -> Path:
    repo = tmp_path / "repo"
    (repo / ".prawduct").mkdir(parents=True)
    state = "project: demo\n"
    if threshold is not None:
        state += f"evidence_store_threshold_mb: {threshold}\n"
    (repo / ".prawduct" / "project-state.yaml").write_text(state, encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(repo)], cwd=str(tmp_path), check=True)
    return repo


def _store(repo: Path, size: int) -> Path:
    path = evidence.store_path(repo)
    assert path is not None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    return path


def _probe(root: Path):
    return esp.probe_oversized_evidence_store(ProjectState({}), make_codebase(root))


class TestThreshold:
    def test_one_byte_over_fires_once_and_at_the_threshold_does_not(self, tmp_path):
        repo = _repo(tmp_path, "1")
        _store(repo, 1_000_000)
        assert _probe(repo) == []
        _store(repo, 1_000_001)
        found = _probe(repo)
        assert [c.type for c in found] == ["oversized-evidence-store"]
        assert found[0].recommended_action == "prawduct-hook evidence status"

    @pytest.mark.parametrize("raw", [None, "0", "-5", "abc"])
    def test_a_bad_or_absent_key_falls_back_to_fifty(self, tmp_path, raw):
        repo = _repo(tmp_path, raw)
        assert esp.evidence_store_threshold(repo / ".prawduct") == 50_000_000

    def test_a_positive_key_is_honoured(self, tmp_path):
        repo = _repo(tmp_path, "1")
        assert esp.evidence_store_threshold(repo / ".prawduct") == 1_000_000


class TestStableIdentity:
    def test_appending_keeps_the_advisory_id(self, tmp_path):
        repo = _repo(tmp_path, "1")
        path = _store(repo, 1_500_000)
        before = _probe(repo)[0]
        with path.open("ab") as handle:
            handle.write(b"y" * 700_000)
        after = _probe(repo)[0]
        assert before.trigger_summary != after.trigger_summary, "the size did move"
        ident = lambda c: compute_id(esp.FEATURE, c.type, esp.PROBE_VERSION, c.evidence)  # noqa: E731
        assert ident(before) == ident(after)


class TestSilentWhereItCannotMeasure:
    def test_missing_store(self, tmp_path):
        assert _probe(_repo(tmp_path, "1")) == []

    def test_outside_git(self, tmp_path):
        plain = tmp_path / "plain"
        plain.mkdir()
        assert _probe(plain) == []

    def test_an_unstatable_store_could_not_look(self, tmp_path, monkeypatch, capsys):
        """R-13: a store that exists but will not stat is not an absent store.
        ``[]`` would resolve an open advisory over a size nobody measured; the
        #917 contract is ``None`` and a NOTE (the missing-store test above is
        the control that still answers ``[]``)."""
        repo = _repo(tmp_path, "1")
        _store(repo, 2_000_000)
        real_stat = os.stat

        def _stat(path, *args, **kwargs):
            if str(path).endswith("evidence.jsonl"):
                raise PermissionError("denied")
            return real_stat(path, *args, **kwargs)

        monkeypatch.setattr(esp.os, "stat", _stat)
        assert _probe(repo) is None
        err = capsys.readouterr().err
        assert "NOTE:" in err and "could not be measured" in err

    def test_never_parses_the_store(self, tmp_path, monkeypatch):
        repo = _repo(tmp_path, "1")
        _store(repo, 2_000_000)

        def _boom(*_a, **_k):
            raise AssertionError("read_facts must not run")

        monkeypatch.setattr(evidence, "read_facts", _boom)
        assert len(_probe(repo)) == 1


def test_registered_in_the_production_roster(tmp_path):
    repo = _repo(tmp_path, "1")
    _store(repo, 2_000_000)
    probe_families.register_all()
    found = [c for c in run_all_probes(ProjectState({}), make_codebase(repo)) if c.type == esp.PROBE_TYPE]
    assert len(found) == 1


class TestStatusSizeLine:
    def test_per_kind_bytes_sum_to_the_file_within_excluded_lines(self, tmp_path, capsys):
        repo = _repo(tmp_path, None)
        evidence.append_fact(repo, "review", "r-1", {"head_tree": "a" * 40, "pad": "p" * 3000})
        evidence.append_fact(repo, "resolution", "s-1", {"at_tree": "b" * 40})
        path = evidence.store_path(repo)
        junk = b"not json\n"
        with path.open("ab") as handle:
            handle.write(junk)
        line = evidence._store_size_line(path)
        assert line is not None
        total = path.stat().st_size
        assert line.startswith(f"size: {total / 1_000_000:.2f} MB, 3 lines; largest kinds: review ")
        # The split itself, measured at byte precision from the same rule.
        raw = path.read_bytes().splitlines(keepends=True)
        assert sum(len(r) for r in raw if r != junk) == total - len(junk)
        assert line.index("review") < line.index("resolution"), "largest first"

        assert evidence._cmd_status(repo) == 0
        assert "size: " in capsys.readouterr().out


class TestThePerTestFilesBesideTheStore:
    """The per-test result files sit beside the store and are no part of the parse threshold;
    their size is reported beside it, by the probe when it fires and by `evidence status`."""

    def test_reported_beside_the_store_and_silent_without_them(self, tmp_path, capsys):
        from lib import suite_ledger

        repo = _repo(tmp_path, "1")
        _store(repo, 2_000_000)
        assert "per-test" not in _probe(repo)[0].trigger_summary  # control: no files yet

        suite_ledger.write_sidecars(repo, {"t::a": ("p", 0.1, None)}, {})
        summary = _probe(repo)[0].trigger_summary

        assert (
            "; the per-test result files beside it hold 0.0 MB in 2 file(s), which the recorder "
            "deletes once 30 days old unless they are a live branch's newest run"
        ) in summary
        assert evidence._cmd_status(repo) == 0
        assert "per-test result files: 0.00 MB in 2 file(s)" in capsys.readouterr().out

    def test_they_do_not_count_toward_the_threshold(self, tmp_path):
        from lib import suite_ledger

        repo = _repo(tmp_path, "1")
        _store(repo, 900_000)
        directory = suite_ledger.sidecar_dir(repo)
        directory.mkdir(parents=True)
        (directory / "big").write_bytes(b"x" * 2_000_000)
        assert _probe(repo) == []
