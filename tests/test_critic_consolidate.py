"""Tests for the deterministic Critic data plane (kernel v3, GOV-4C7X ch.03).

Both ends of the ``.prawduct/.critic-partials/`` contract: ``prawduct-hook
critic-begin --mode <m>`` derives + writes the dispatch manifest (code, never
a model — the CRT-W2NV defect class dies at its author), and
``critic-consolidate`` merges the reviewer partials against it, appends the
review fact (and any resolution facts) to the evidence store, regenerates
``.critic-findings.json`` as a derived cache carrying its source ``fact_id``,
and anchors the ledger — but ONLY when every roster role reported a
schema-valid partial at the manifest's dispatch commit. Everything else is a
no-op naming the missing roles (incomplete) or a fail-closed error
(malformed, inconsistent, off-protocol). The pair is the load-bearing piece
of the review data plane, so the truth table is pinned exhaustively.

Posture change pinned here (design D8, chunk-03 refinements): consolidation
no longer refuses when HEAD moved after dispatch — the fact is a true
statement about the tree the reviewers saw; sufficiency is the gate-time
coverage composition's question.

Two layers: pure-function unit tests (validators + merge) and real-git
integration through ``bin/prawduct-hook`` with a real ``ledger-append`` — the
sterile-env pattern from ``test_governance_ledger.py`` (HOME outside the repo
so pyc-cache doesn't leak, GIT_CONFIG neutralized).
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from conftest import TEST_NOW_EPOCH, plugin_python_sources  # noqa: E402

import pytest

ROOT = Path(__file__).resolve().parent.parent / "plugin"
HOOK = ROOT / "bin" / "prawduct-hook"
sys.path.insert(0, str(ROOT))
from _hook_inproc import run_hook  # noqa: E402
from lib import critic_consolidate as cc  # noqa: E402
from lib import dispositions as _dispositions_mod  # noqa: E402
from lib import coverage_algebra as ca_mod  # noqa: E402
from lib import clock as _clock  # noqa: E402
from lib import coverage  # noqa: E402
# The anchor predicates the dispatch guard is built on. Imported rather than
# re-implemented so a test asserting "the OLD guard would have passed" is
# asserting it about the real one.
from lib.critic_mode import _commit_is_ancestor, _commit_resolves  # noqa: E402
from lib import evidence  # noqa: E402
from lib import gates  # noqa: E402
from lib import record_lint  # noqa: E402
from lib import telemetry  # noqa: E402

PARTIALS_REL = ".prawduct/.critic-partials"
FINDINGS_REL = ".prawduct/.critic-findings.json"
MARKER_REL = ".prawduct/.critic-active"
LEDGER_REL = ".prawduct/.governance-ledger.jsonl"
FINAL_MODE = "final (full review, ready for push)"
VERIFY_MODE = "verify-resolutions (delta review, prior findings only)"
CUMULATIVE_MODE = "cumulative (bundle review, ready for merge)"


# ---------------------------------------------------------------------------
# Real-git helpers (sterile env — mirrors test_governance_ledger.py)
# ---------------------------------------------------------------------------


def _git_env(repo: Path) -> dict[str, str]:
    home = repo.parent / "_home"
    home.mkdir(exist_ok=True)
    return scrubbed_env(home)


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args], cwd=str(repo), capture_output=True, text=True,
        env=_git_env(repo), check=True, timeout=10,
    )


def _init_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "--quiet", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "commit.gpgsign", "false")


def _commit_file(repo: Path, rel: str, content: str, msg: str) -> str:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    _git(repo, "add", rel)
    _git(repo, "commit", "-m", msg, "--quiet")
    return _git(repo, "rev-parse", "HEAD").stdout.strip()


def _hook_in(repo: Path, *args: str) -> subprocess.CompletedProcess:
    """`prawduct-hook <args>` from ``repo``, in-process (`tests/_hook_inproc.py`)."""
    return run_hook(
        *args, cwd=repo, env={**_git_env(repo), "CLAUDE_PLUGIN_ROOT": str(ROOT)}
    )


def _run_consolidate(repo: Path) -> subprocess.CompletedProcess:
    return _hook_in(repo, "critic-consolidate")


def _partials_dir(repo: Path) -> Path:
    d = repo / PARTIALS_REL
    d.mkdir(parents=True, exist_ok=True)
    return d


def _manifest_dict(head: str = "abc123", *, roster=None, **overrides) -> dict:
    """A schema-valid v3 manifest. Tree SHAs are opaque strings to the
    consolidator (it never resolves them via git), so fakes suffice for
    consolidate-side tests; begin-side tests use real captures."""
    manifest = {
        "id": FAKE_REVIEW_ID,
        "mode": FINAL_MODE,
        "mode_chosen_by": "rule-3 final",
        "roster": roster if roster is not None else ["correctness", "design", "sustainability"],
        "roster_chosen_by": "mode=final, 1 files changed < 5 — single-pass",
        "commit_reviewed": head,
        "base_commit": head,
        "base_tree": "basetree000000000000",
        "head_tree": "headtree000000000000",
        "head_commit": None,
        "files_changed": ["src/app.py"],
        "files_reviewed": ["src/app.py"],
        "tier": None,
        "scope": "demo-scope",
        "chunk": "01",
        "base_reviewed": None,
    }
    manifest.update(overrides)
    # Derived last so an overridden roster or id still gets a consistent
    # rendezvous — the real `begin_review` resolves these the same way, and a
    # manifest whose rendezvous disagrees with its roster is invalid by design.
    manifest.setdefault("rendezvous", {
        role: {
            "partial": f"{PARTIALS_REL}/{role}.{manifest['id']}.json",
            "started": f"{PARTIALS_REL}/{role}.{manifest['id']}.started",
        }
        for role in manifest["roster"]
    })
    return manifest


def _write_manifest(repo: Path, head: str, *, roster=None, **overrides) -> None:
    (_partials_dir(repo) / "manifest.json").write_text(
        json.dumps(_manifest_dict(head, roster=roster, **overrides))
    )


def _run_begin(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return _hook_in(repo, "critic-begin", *args)


def _abandon(repo: Path) -> subprocess.CompletedProcess:
    """Abandon the dispatched review — the real lifecycle step between two
    dispatches, now that `critic-begin` refuses to displace a live one.

    A test that dispatches twice is testing something about the SECOND dispatch
    (roster derivation, superseded re-stamping); it is not asserting that an
    unguarded concurrent dispatch is allowed. Going through `critic-end` is what
    a caller genuinely does, so the setup models the lifecycle instead of a path
    the guard now refuses."""
    return run_hook(
        "critic-end",
        cwd=str(repo),
        env={**_git_env(repo), "CLAUDE_PLUGIN_ROOT": str(ROOT)},
    )


def _store_facts(repo: Path, kind: str | None = None) -> list[dict]:
    """Facts currently in the repo's evidence store (deduped, schema-checked
    read — the same read gates will use)."""
    result = evidence.read_facts(repo)
    facts = result["facts"]
    if kind is not None:
        facts = [f for f in facts if f.get("kind") == kind]
    return facts


def _store_lines(repo: Path) -> list[str]:
    """Raw store lines — for asserting exactly-one-append (dedup would hide a
    double write)."""
    path = evidence.store_path(repo)
    if path is None or not path.is_file():
        return []
    return [ln for ln in path.read_text().splitlines() if ln.strip()]


FAKE_REVIEW_ID = "rev-test-0001"

#: A store holding no facts, for rendering a review fact that nothing resolved:
#: `fact_to_cache_record` reads its waivers from the store, so it takes one.
_NO_FACTS = {"facts": []}

from conftest import V2_MANIFEST as _V2_MANIFEST, scrubbed_env  # noqa: E402 — one home for the shape


def _review_id(repo: Path) -> str:
    """The id of the review currently on disk.

    A partial is keyed by the review that dispatched it, so a test that wrote a
    real manifest (via `critic-begin`) must write its partial under that
    review's id or the consolidator will not look at it. Falls back to the id
    `_manifest_dict` mints for the many tests that hand-write a manifest."""
    try:
        return json.loads((_partials_dir(repo) / "manifest.json").read_text())["id"]
    except (OSError, json.JSONDecodeError, KeyError, TypeError):
        return FAKE_REVIEW_ID


def _partial(role: str, head: str, findings=None, *,
             dispatch_id: str = FAKE_REVIEW_ID, **overrides) -> dict:
    data = {
        "role": role,
        "goals": "1-3",
        "dispatch_id": dispatch_id,
        "commit_reviewed": head,
        "model": "opus",
        "duration_seconds": 90,
        "findings": findings if findings is not None else [],
        "summary": f"{role} review complete.",
    }
    data.update(overrides)
    return data


def _write_partial(repo: Path, role: str, head: str, **kwargs) -> None:
    """Write `role`'s partial where the review on disk expects it."""
    rid = kwargs.pop("dispatch_id", None) or _review_id(repo)
    (_partials_dir(repo) / f"{role}.{rid}.json").write_text(
        json.dumps(_partial(role, head, dispatch_id=rid, **kwargs))
    )


def _set_marker(repo: Path) -> None:
    (repo / ".prawduct").mkdir(parents=True, exist_ok=True)
    (repo / MARKER_REL).write_text(json.dumps({"started_at": "2026-07-09T00:00:00Z"}))


def _full_roster_partials(repo: Path, head: str, findings_by_role=None) -> None:
    findings_by_role = findings_by_role or {}
    for role in ("correctness", "design", "sustainability"):
        _write_partial(repo, role, head, findings=findings_by_role.get(role, []))


# ---------------------------------------------------------------------------
# Unit: validators
# ---------------------------------------------------------------------------


class TestValidatePartial:
    def test_minimal_clean_partial_valid(self):
        ok, reason = cc.validate_partial(_partial("correctness", "abc123"))
        assert ok, reason

    def test_partial_with_finding_valid(self):
        p = _partial("correctness", "abc", findings=[
            {"name": "Missing test", "goal": "Nothing Is Missing",
             "severity": "warning", "recommendation": "Add one", "files": ["a.py"]}
        ])
        ok, reason = cc.validate_partial(p)
        assert ok, reason

    def test_finding_with_empty_files_accepted(self):
        # A process/evidence finding with ``files: []`` (semantically identical
        # to omitting the key) must NOT fail-close the consolidation.
        p = _partial("correctness", "abc", findings=[
            {"name": "Stale test-status", "goal": "Nothing Is Broken",
             "severity": "warning", "recommendation": "Re-run", "files": []}
        ])
        ok, reason = cc.validate_partial(p)
        assert ok, reason

    def test_finding_files_with_blank_element_normalized_not_rejected(self):
        # A blank/non-string element in ``files`` is optional attribution — it
        # must be normalized away downstream, NOT fail-close the whole
        # consolidation. (This previously rejected; that rejection WAS the
        # defect — one reviewer's ``files:[""]`` on a file-less META-finding
        # bricked every review.)
        p = _partial("correctness", "abc", findings=[
            {"name": "x", "goal": "g", "severity": "warning",
             "recommendation": "y", "files": ["a.py", ""]}
        ])
        ok, reason = cc.validate_partial(p)
        assert ok, reason

    def test_finding_files_all_blank_accepted(self):
        # ``files: [""]`` — the exact live trigger — must consolidate, not abort.
        p = _partial("correctness", "abc", findings=[
            {"name": "File-less finding", "goal": "g", "severity": "warning",
             "recommendation": "y", "files": [""]}
        ])
        ok, reason = cc.validate_partial(p)
        assert ok, reason

    def test_finding_files_nonstring_element_accepted(self):
        # A list holding a non-string element is tolerated at validation (it is
        # dropped in merge_findings), consistent with the blank-element rule —
        # only a non-*list* ``files`` value is a hard schema error.
        p = _partial("correctness", "abc", findings=[
            {"name": "x", "goal": "g", "severity": "warning",
             "recommendation": "y", "files": [5, "a.py"]}
        ])
        ok, reason = cc.validate_partial(p)
        assert ok, reason

    def test_finding_files_not_a_list_rejected(self):
        # A non-list ``files`` is still a hard schema error (a bare string is a
        # common mis-emission) — only malformed *elements* are tolerated.
        for bad in ("a.py", 5, {"a.py": 1}):
            p = _partial("correctness", "abc", findings=[
                {"name": "x", "goal": "g", "severity": "warning",
                 "recommendation": "y", "files": bad}
            ])
            ok, reason = cc.validate_partial(p)
            assert not ok, f"{bad!r} should be rejected"
            assert "files" in reason

    @pytest.mark.parametrize("mutate,frag", [
        (lambda p: p.pop("role"), "role"),
        (lambda p: p.pop("commit_reviewed"), "commit_reviewed"),
        (lambda p: p.pop("summary"), "summary"),
        (lambda p: p.update(goals=""), "goals"),
        (lambda p: p.update(findings="nope"), "findings"),
        (lambda p: p.update(model=42), "model"),
        (lambda p: p.update(duration_seconds="slow"), "duration_seconds"),
    ])
    def test_malformed_partial_rejected(self, mutate, frag):
        p = _partial("correctness", "abc")
        mutate(p)
        ok, reason = cc.validate_partial(p)
        assert not ok
        assert frag in reason

    def test_unknown_severity_rejected(self):
        p = _partial("correctness", "abc", findings=[
            {"name": "x", "goal": "g", "severity": "critical", "recommendation": "y"}
        ])
        ok, reason = cc.validate_partial(p)
        assert not ok
        assert "severity" in reason

    def test_finding_missing_recommendation_rejected(self):
        p = _partial("correctness", "abc", findings=[
            {"name": "x", "goal": "g", "severity": "warning"}
        ])
        ok, reason = cc.validate_partial(p)
        assert not ok
        assert "recommendation" in reason

    def test_resolutions_fixed_valid(self):
        p = _partial("reviewer", "abc", resolutions=[
            {"review_id": "rev-1", "fid": "R-1", "disposition": "fixed"}
        ])
        ok, reason = cc.validate_partial(p)
        assert ok, reason

    def test_resolutions_empty_list_valid(self):
        # []/omitted collapse (tolerant-encoding rule) — an empty list is the
        # shape a model naturally emits for "nothing resolved".
        ok, reason = cc.validate_partial(_partial("reviewer", "abc", resolutions=[]))
        assert ok, reason

    def test_resolution_waived_requires_rationale(self):
        # R7 — a waiver carries its justification; a bare "waived" would let a
        # blocking finding vanish with no recorded why.
        p = _partial("reviewer", "abc", resolutions=[
            {"review_id": "rev-1", "fid": "R-1", "disposition": "waived"}
        ])
        ok, reason = cc.validate_partial(p)
        assert not ok
        assert "rationale" in reason
        p["resolutions"][0]["rationale"] = "accepted risk, documented in plan"
        ok, reason = cc.validate_partial(p)
        assert ok, reason

    @pytest.mark.parametrize("mutate,frag", [
        (lambda r: r.pop("review_id"), "review_id"),
        (lambda r: r.pop("fid"), "fid"),
        (lambda r: r.update(disposition="resolved"), "disposition"),
    ])
    def test_malformed_resolution_rejected(self, mutate, frag):
        res = {"review_id": "rev-1", "fid": "R-1", "disposition": "fixed"}
        mutate(res)
        ok, reason = cc.validate_partial(_partial("reviewer", "abc", resolutions=[res]))
        assert not ok
        assert frag in reason


class TestValidateManifest:
    def test_clean_manifest_valid(self):
        ok, reason = cc.validate_manifest(_manifest_dict())
        assert ok, reason

    def test_files_oracle_rejected_when_not_a_string_list(self):
        """The optional-but-typed branch. It is optional so a manifest restored
        from before the subject/oracle split still consolidates; it is typed
        because the value reaches the review fact, where a reader walking it
        must not meet a non-string."""
        ok, reason = cc.validate_manifest(_manifest_dict(files_oracle=[1, 2]))
        assert not ok
        assert "files_oracle" in reason

    def test_files_oracle_absent_is_valid(self):
        assert "files_oracle" not in _manifest_dict()
        ok, reason = cc.validate_manifest(_manifest_dict())
        assert ok, reason

    def test_bare_mode_token_rejected(self):
        ok, reason = cc.validate_manifest(_manifest_dict(mode="final"))
        assert not ok
        assert "mode" in reason

    def test_worktree_branch_nullable_accepted(self):
        # PDT-WT9K visibility fields: both null (detached HEAD → branch None) and
        # populated are valid; an absent key (older manifest) is fine too.
        assert cc.validate_manifest(_manifest_dict(worktree=None, branch=None))[0]
        assert cc.validate_manifest(_manifest_dict(worktree="/r", branch="main"))[0]

    def test_non_string_worktree_rejected(self):
        ok, reason = cc.validate_manifest(_manifest_dict(worktree=5))
        assert not ok
        assert "worktree" in reason

    @pytest.mark.parametrize("field", [
        "id", "mode_chosen_by", "roster", "roster_chosen_by",
        "commit_reviewed", "base_tree", "head_tree",
        "files_reviewed", "files_changed",
    ])
    def test_missing_required_field_rejected(self, field):
        manifest = _manifest_dict()
        manifest.pop(field)
        ok, reason = cc.validate_manifest(manifest)
        assert not ok
        assert field in reason

    def test_v2_model_written_shape_rejected(self):
        """CRT-W2NV regression pin: the v2 manifest shape — the one a model
        hand-authored (and omitted keys from) — carries none of the v3
        interval fields, so nothing a stale cached skill writes by hand can
        pass validation. The omitted-key defect class has no author left."""
        ok, reason = cc.validate_manifest({**_V2_MANIFEST, "mode": FINAL_MODE})
        assert not ok
        assert "id" in reason

    def test_empty_files_changed_accepted(self):
        # A same-tree verify-resolutions pass legitimately changes nothing.
        ok, reason = cc.validate_manifest(_manifest_dict(files_changed=[]))
        assert ok, reason

    def test_nullable_commits_accepted(self):
        # A prior review of a dirty tree has no head_commit; verify-resolutions
        # anchored to it has no base_commit.
        ok, reason = cc.validate_manifest(
            _manifest_dict(base_commit=None, head_commit=None)
        )
        assert ok, reason

    def test_mode_map_matches_gates_vocabulary(self):
        # The dispatch-side token map must write exactly the verbose strings
        # the persisted-record validator accepts — drift = unconsolidatable
        # reviews.
        assert set(cc.MODE_TOKEN_TO_VERBOSE.values()) == set(gates._CRITIC_MODE_VALUES)


# ---------------------------------------------------------------------------
# Unit: merge / dedup / severity
# ---------------------------------------------------------------------------


class TestObservationsInThePartial:
    """`verify-resolutions` demotes anything below BLOCKING to an observation.
    Before they had a structured destination they lived only in the reviewer's
    prose report, so a builder could FIX one (moving the tree, buying a round)
    or say nothing (losing the reasoning) — and nothing else."""

    def test_a_partial_with_observations_is_valid(self):
        p = _partial("reviewer", "abc", observations=[
            {"name": "A name I'd have picked differently",
             "goal": "Nothing Is Unintended", "recommendation": "Rename it"}
        ])
        ok, reason = cc.validate_partial(p)
        assert ok, reason

    def test_observations_are_optional(self):
        ok, reason = cc.validate_partial(_partial("reviewer", "abc"))
        assert ok, reason

    def test_an_observation_rated_blocking_is_refused(self):
        """The safety property of putting observations outside `findings`:
        nothing downstream gates on the array, so an item the reviewer ITSELF
        rates BLOCKING cannot be allowed to sit in it — it would read as handled
        and block nothing. The record contradicts itself, and the fail-closed
        answer is to refuse rather than to pick a half to believe."""
        p = _partial("reviewer", "abc", observations=[
            {"name": "Test deleted to make the fix pass",
             "goal": "Nothing Is Broken", "severity": "blocking",
             "recommendation": "Restore it"}
        ])
        ok, reason = cc.validate_partial(p)
        assert not ok
        assert "blocking" in reason and "finding" in reason

    def test_a_lesser_severity_is_tolerated_and_not_carried(self):
        """Every observation is below-blocking by construction, so a rating adds
        nothing but an axis for the census to re-sort on — which is the gradient
        the demotion exists to flatten."""
        p = _partial("reviewer", "abc", observations=[
            {"name": "Prose could be tighter", "goal": "Nothing Is Unintended",
             "severity": "note", "recommendation": "Tighten it"}
        ])
        ok, reason = cc.validate_partial(p)
        assert ok, reason
        assert "severity" not in cc.merge_observations([p])[0]

    def test_a_missing_required_field_is_refused(self):
        for field in ("name", "goal", "recommendation"):
            entry = {"name": "n", "goal": "g", "recommendation": "r"}
            del entry[field]
            ok, reason = cc.validate_partial(
                _partial("reviewer", "abc", observations=[entry])
            )
            assert not ok, field
            assert field in reason

    def test_observations_must_be_a_list(self):
        ok, reason = cc.validate_partial(
            _partial("reviewer", "abc", observations={"name": "n"})
        )
        assert not ok
        assert "list" in reason


class TestMergeObservations:
    def test_maps_name_to_title_assigns_oid_in_its_own_namespace(self):
        """`O-1`, never `R-1`. The disjoint namespace is what lets `disposition`
        take either kind of id without a second flag, and what keeps a
        `(review_id, id)` pair unambiguous across both arrays."""
        merged = cc.merge_observations([_partial("reviewer", "a", observations=[
            {"name": "Prose could be tighter", "goal": "Nothing Is Unintended",
             "recommendation": "Tighten it", "files": ["a.md"]}
        ])])
        assert merged == [{
            "goal": "Nothing Is Unintended", "title": "Prose could be tighter",
            "recommendation": "Tighten it", "files": ["a.md"], "oid": "O-1",
        }]

    def test_duplicates_collapse_and_ids_stay_sequential(self):
        entry = {"name": "Same point", "goal": "Nothing Is Unintended",
                 "recommendation": "Do it"}
        other = dict(entry, name="Another point")
        merged = cc.merge_observations([
            _partial("a", "x", observations=[entry, other]),
            _partial("b", "x", observations=[entry]),
        ])
        assert [o["oid"] for o in merged] == ["O-1", "O-2"]

    def test_blank_file_attribution_normalizes_away(self):
        merged = cc.merge_observations([_partial("reviewer", "a", observations=[
            {"name": "n", "goal": "g", "recommendation": "r", "files": ["", None]}
        ])])
        assert "files" not in merged[0]

    def test_no_observations_is_an_empty_list(self):
        assert cc.merge_observations([_partial("reviewer", "a")]) == []


class TestObservationsReachTheFactBody:
    def test_the_fact_carries_observations_beside_findings(self):
        body = cc.build_fact_body(_manifest_dict(), [_partial(
            "reviewer", "abc123",
            findings=[{"name": "Broken", "goal": "Nothing Is Broken",
                       "severity": "blocking", "recommendation": "Fix"}],
            observations=[{"name": "Tighter prose", "goal": "Nothing Is Unintended",
                           "recommendation": "Tighten"}],
        )])
        assert [f["fid"] for f in body["findings"]] == ["R-1"]
        assert [o["oid"] for o in body["observations"]] == ["O-1"]

    def test_observations_never_reach_counts(self):
        """Carried on `record_lint`'s terms: data ABOUT the review, not a
        finding IN it. `counts` is what a verdict and every census tally read,
        so staying out of it is what makes "no gate's verdict changes" true by
        construction rather than by audit."""
        body = cc.build_fact_body(_manifest_dict(), [_partial(
            "reviewer", "abc123",
            observations=[
                {"name": "One", "goal": "g", "recommendation": "r"},
                {"name": "Two", "goal": "g", "recommendation": "r"},
            ],
        )])
        assert body["counts"] == {"blocking": 0, "warning": 0, "note": 0}
        assert body["findings"] == []
        assert len(body["observations"]) == 2


class TestObservationsReachTheBuilder:
    """The ids are assigned at CONSOLIDATION — the reviewer wrote prose and
    never saw an `O-n`. So the derived cache is the builder's only surface for
    them, and without it the builder is told it may ACCEPT an observation and
    given no way to name one."""

    def test_the_cache_record_carries_observations_with_their_ids(self):
        fact = {
            "ts": "2026-09-16T00:00:00Z",
            "body": {
                "findings": [],
                "counts": {"blocking": 0, "warning": 0, "note": 0},
                "observations": [
                    {"oid": "O-1", "goal": "Nothing Is Unintended",
                     "title": "the helper reads as a verb but returns a value",
                     "recommendation": "rename it", "files": ["a.py"]}
                ],
            },
        }
        record = cc.fact_to_cache_record(fact, store=_NO_FACTS)
        assert record["observations"] == [{
            "oid": "O-1", "goal": "Nothing Is Unintended",
            "summary": "the helper reads as a verb but returns a value",
            "recommendation": "rename it", "files": ["a.py"],
        }]

    def test_observations_do_not_move_the_cache_verdict(self):
        fact = {
            "ts": "2026-09-16T00:00:00Z",
            "body": {
                "findings": [],
                "counts": {"blocking": 0, "warning": 0, "note": 0},
                "observations": [
                    {"oid": "O-1", "goal": "g", "title": "t", "recommendation": "r"}
                ],
            },
        }
        record = cc.fact_to_cache_record(fact, store=_NO_FACTS)
        assert record["summary"].startswith("0 blocking, 0 warning, 0 note")
        assert "Changes ready to proceed." in record["summary"]

    def test_an_old_fact_with_note_findings_still_renders_and_counts(self):
        """Facts are immutable: a review recorded before `note` stopped being a
        finding severity keeps its notes, and the cache still renders them —
        counted, listed, and named in the next action."""
        record = cc.fact_to_cache_record({
            "id": "rev-old",
            "ts": "2026-09-16T00:00:00Z",
            "body": {
                "findings": [{"fid": "R-1", "goal": "g", "severity": "note",
                              "title": "old note", "recommendation": "r"}],
                "counts": {"blocking": 0, "warning": 0, "note": 1},
            },
        }, store=_NO_FACTS)
        assert record["summary"].startswith("0 blocking, 0 warning, 1 note")
        assert [f["severity"] for f in record["findings"]] == ["note"]
        assert "1 note(s) gate nothing" in record["next_action"]

    def test_a_fact_with_no_observations_renders_an_empty_list(self):
        record = cc.fact_to_cache_record({
            "ts": "2026-09-16T00:00:00Z",
            "body": {"findings": [], "counts": {"blocking": 0, "warning": 0, "note": 0}},
        }, store=_NO_FACTS)
        assert record["observations"] == []


class TestMergeFindings:
    def test_maps_name_to_title_assigns_fid(self):
        # The reviewer's ``name`` becomes the fact ``title`` (rendered as the
        # cache ``summary``), and every finding gets a fid — the join key a
        # resolution fact needs (a blocking finding without one could never
        # be resolved).
        partials = [_partial("correctness", "a", findings=[
            {"name": "Broken thing", "goal": "Nothing Is Broken",
             "severity": "blocking", "recommendation": "Fix it", "files": ["a.py"]}
        ])]
        merged = cc.merge_findings(partials)
        assert merged == [{
            "goal": "Nothing Is Broken", "severity": "blocking",
            "title": "Broken thing", "recommendation": "Fix it",
            "files": ["a.py"], "fid": "R-1",
        }]

    def test_empty_files_normalized_out_of_record(self):
        # ``files: []`` must be dropped from the canonical entry — the same shape
        # an omitted key produces — so the record stays schema-clean.
        merged = cc.merge_findings([_partial("correctness", "a", findings=[
            {"name": "Stale evidence", "goal": "Nothing Is Broken",
             "severity": "warning", "recommendation": "Re-run", "files": []}
        ])])
        assert merged == [{
            "goal": "Nothing Is Broken", "severity": "warning",
            "title": "Stale evidence", "recommendation": "Re-run", "fid": "R-1",
        }]
        assert "files" not in merged[0]

    def test_blank_and_nonstring_files_elements_dropped(self):
        # Both blank strings AND genuinely non-string elements normalize out,
        # mirroring ``[]`` — only real path strings survive.
        merged = cc.merge_findings([_partial("correctness", "a", findings=[
            {"name": "Meta note", "goal": "Nothing Is Missing",
             "severity": "note", "recommendation": "n",
             "files": ["", 5, None, "  ", "a.py"]}
        ])])
        assert merged[0]["files"] == ["a.py"]

    def test_all_blank_files_normalized_out_of_record(self):
        # ``files: [""]`` collapses to no ``files`` key, like ``[]``.
        merged = cc.merge_findings([_partial("correctness", "a", findings=[
            {"name": "Meta note", "goal": "Nothing Is Missing",
             "severity": "note", "recommendation": "n", "files": [""]}
        ])])
        assert "files" not in merged[0]

    def test_dedup_keeps_highest_severity(self):
        # Same (goal, name, files) reported by two reviewers at differing severity.
        f_warn = {"name": "Dup", "goal": "G", "severity": "warning", "recommendation": "r"}
        f_block = {"name": "Dup", "goal": "G", "severity": "blocking", "recommendation": "r"}
        merged = cc.merge_findings([
            _partial("correctness", "a", findings=[f_warn]),
            _partial("design", "a", findings=[f_block]),
        ])
        assert len(merged) == 1
        assert merged[0]["severity"] == "blocking"

    def test_distinct_findings_get_sequential_fids(self):
        merged = cc.merge_findings([
            _partial("correctness", "a", findings=[
                {"name": "A", "goal": "G1", "severity": "warning", "recommendation": "r"}]),
            _partial("design", "a", findings=[
                {"name": "B", "goal": "G2", "severity": "note", "recommendation": "r"}]),
        ])
        assert [f["fid"] for f in merged] == ["R-1", "R-2"]

    def test_fact_body_renders_to_schema_valid_cache(self, tmp_path):
        # The cache is a derived view of the fact (D7): body → record must
        # satisfy the schema the record's readers trust, name → title →
        # summary end-to-end, and the record must point back at its fact.
        manifest = _manifest_dict(roster=["correctness"])
        body = cc.build_fact_body(manifest, [_partial(
            "correctness", "abc123", findings=[
                {"name": "Broken thing", "goal": "Nothing Is Broken",
                 "severity": "blocking", "recommendation": "Fix it"}])])
        fact = {"schema": 1, "kind": "review", "id": manifest["id"],
                "ts": "2026-07-13T00:00:00Z", "body": body}
        record = cc.fact_to_cache_record(fact, store=_NO_FACTS)
        p = tmp_path / "f.json"
        p.write_text(json.dumps(record))
        assert gates.validate_critic_findings(p)
        assert record["fact_id"] == manifest["id"]
        assert record["findings"][0]["summary"] == "Broken thing"
        assert record["findings"][0]["fid"] == "R-1"
        assert record["commit_reviewed"] == manifest["commit_reviewed"]
        assert record["model"] == "opus"  # from the partial, not the manifest
        assert body["counts"] == {"blocking": 1, "warning": 0, "note": 0}
        assert body["roster"] == [{"role": "correctness", "model": "opus"}]
        # The builder's copy of the termination rule rides in the same record.
        assert "next_action" in record


class TestCostLeadAnswersTheMechanicalQuestion:
    """#831: the fix/accept call was EVALUATIVE ("is this worth fixing?"), which
    is unanswerable with a complete remedy in hand — it always feels yes. The
    mechanical question that replaces it is "am I already making a judgeable
    commit?", and until now the message told the builder to go run
    `cost-of-commit` and answer it himself. Measured 2026-09-19: that decision
    was made ~30 times across two branches with neither number in front of it.

    What turns these red: dropping the lead from an arm that carries a fix
    decision, inverting either verdict, rendering a degraded state as a
    reassuring default, or leading an arm where no fix decision exists.
    """

    def test_already_judgeable_says_the_fix_is_free(self):
        lead = cc.cost_lead({"paths": ["a.py"], "judgeable": ["a.py"], "free": []})
        assert "At review time you were already making a judgeable commit" in lead
        assert "bought no extra round" in lead
        # R-7 renegotiated this contract: the clause is FROZEN into
        # `.critic-findings.json` and replayed by the briefing after the tree
        # has moved, so it states when it was true and how to re-ask.
        assert "Re-derive with `prawduct-hook cost-of-commit`" in lead
        assert "You are ALREADY" not in lead, "present tense returned to a persisted clause"
        # The recommendation is the half that makes it a decision aid rather
        # than a reading. Asserted positively, because a NEGATIVE assertion
        # here would pass for any sentence that merely omits the word.
        assert "Recommended while that holds: fix what is worth fixing" in lead

    def test_clean_tree_says_the_first_fix_buys_a_round(self):
        lead = cc.cost_lead({"paths": [], "judgeable": [], "free": []})
        assert "At review time you were not making a judgeable commit" in lead
        assert "your tree was clean" in lead
        assert "bought a whole review round" in lead
        assert "Recommended while that holds: accept these" in lead
        assert "Re-derive with `prawduct-hook cost-of-commit`" in lead

    def test_free_paths_only_is_still_not_a_judgeable_commit(self):
        """The dirty-but-free tree is the case the binary question hides: there
        ARE uncommitted paths, so "your tree is clean" would be false, and the
        verdict is nonetheless the same. Both halves are asserted because they
        come apart — an implementation keying on `paths` rather than
        `judgeable` inverts this one and passes the clean-tree test above."""
        lead = cc.cost_lead({"paths": ["x.md"], "judgeable": [], "free": ["x.md"]})
        assert "At review time you were not making a judgeable commit" in lead
        assert "nothing judgeable was uncommitted" in lead
        assert "your tree was clean" not in lead

    def test_a_degraded_git_read_renders_its_reason_never_a_default(self):
        """`architecture.md` § Direction makes this advice, so it fails soft;
        `core.md` makes "advice fails soft" not "advice fails silent". An
        unpriceable tree that rendered the free verdict would send the builder
        into exactly the commit this exists to price."""
        lead = cc.cost_lead({
            "paths": [], "judgeable": [], "free": [],
            "reason": "git status could not be read",
        })
        assert "could not be priced" in lead
        assert "git status could not be read" in lead
        assert "that is a missing number, not a small one" in lead
        # The conservative read, not the cheap one.
        assert "as if a fix buys a round" in lead
        assert "buys no extra round" not in lead

    def test_absent_cost_renders_exactly_the_prior_message(self):
        """A caller that did not compute the verdict gets the message it got
        before this existed — the parameter is additive, not a new required
        input."""
        assert cc.cost_lead(None) == ""
        assert cc.cost_lead({}) == ""
        assert cc.next_action_line("rev-1", 0, 1, 1) == cc.next_action_line(
            "rev-1", 0, 1, 1, cost=None
        )

    def test_the_lead_leads_the_arms_that_carry_a_fix_decision(self):
        """Position is the deliverable. #831 asks the block to LEAD with the
        computed answer — a cost verdict buried after three sentences of
        disposition guidance is the state this item already describes."""
        lead = cc.cost_lead({"paths": [], "judgeable": [], "free": []})
        warn = cc.next_action_line("rev-1", 0, 1, 1, cost=lead)
        assert warn.startswith(lead), "the warning/note arm must lead with the cost verdict"
        obs = cc.next_action_line("rev-1", 0, 0, 0, observations=2, cost=lead)
        assert obs.startswith(lead), "the observations arm must lead with the cost verdict"

    def test_no_lead_where_there_is_no_fix_decision(self):
        """The blocking arm's next move is to fix regardless of price, and the
        truly-empty close has nothing to fix. A cost verdict on either is a
        number with no decision attached — and on the blocking arm it would
        read as a reason to weigh not fixing a blocker."""
        lead = cc.cost_lead({"paths": [], "judgeable": [], "free": []})
        blocking = cc.next_action_line("rev-1", 2, 0, 0, cost=lead)
        assert lead not in blocking
        empty = cc.next_action_line("rev-1", 0, 0, 0, cost=lead)
        assert lead not in empty

    def test_an_anchored_tree_inverts_the_advice(self):
        """#851, reproduced live while building this scope's predecessor.

        `commit_cost` asks only whether paths are judgeable. It cannot know a
        review just anchored on this tree — and once one has, the commit this
        lead would call free is already covered, so the NEXT edit opens a new
        delta needing its own pass whatever its paths are. The close told me a
        batch of fixes was free; it bought a full round.
        """
        dirty = {"paths": ["a.py"], "judgeable": ["a.py"], "free": []}
        assert "bought no extra round" in cc.cost_lead(dirty, False)
        anchored = cc.cost_lead(dirty, True)
        assert "covers your working tree" in anchored
        assert "opens a new delta" in anchored
        assert "judgeable or not" in anchored, (
            "the whole point is that judgeability stops being the question "
            "once a review has anchored here"
        )
        assert "bought no extra round" not in anchored

    def test_the_anchored_arm_precedes_both_ordinary_arms(self):
        """It has to win over BOTH, not just the dirty one: a clean tree that a
        review just covered is the modal shape at a verify close, and the
        clean-tree arm's advice ("the first judgeable fix buys a round") is
        true but understates it — the first fix of ANY kind does."""
        for cost in ({"paths": [], "judgeable": [], "free": []},
                     {"paths": ["x.md"], "judgeable": [], "free": ["x.md"]},
                     {"paths": ["a.py"], "judgeable": ["a.py"], "free": []}):
            assert "covers your working tree" in cc.cost_lead(cost, True)

    def test_the_anchored_arm_does_not_tell_a_clean_tree_to_commit(self):
        """Same conclusion, reachable advice. The operative half — the next
        edit opens a new delta — is identical either way; what must not survive
        is "commit this tree verbatim" addressed to a builder with nothing to
        commit, because a step the reader cannot take teaches them to discount
        the sentence carrying it."""
        clean = cc.cost_lead({"paths": [], "judgeable": [], "free": []}, True)
        dirty = cc.cost_lead({"paths": ["a.py"], "judgeable": ["a.py"], "free": []}, True)

        assert "commit this tree verbatim" in dirty
        assert "commit this tree verbatim" not in clean, (
            "a clean tree was told to commit something"
        )
        # The positive half, so the negative above cannot be satisfied by the
        # arm disappearing altogether.
        assert "nothing left to pay for" in clean
        for rendered in (clean, dirty):
            assert "opens a new delta" in rendered, (
                "the operative conclusion must survive in BOTH arms — it is "
                "the whole point of the message"
            )

    def test_a_degraded_capture_falls_back_rather_than_asserting_coverage(self):
        """Fail soft in the safe direction. If the capture failed, the caller
        passes False and the lead renders its ordinary advice — never a
        coverage claim it could not verify."""
        assert "covers your working tree" not in cc.cost_lead(
            {"paths": [], "judgeable": [], "free": []}, False
        )

    def test_the_coverage_comparison_discriminates(self):
        """The wiring's own logic, driven directly. Inlined in `consolidate` it
        had three mutation survivors — always-covered, covered-on-a-degraded-
        capture, and a regression to an unbound name — none of which the pure
        renderer's tests or a structural check could see."""
        assert cc.tree_is_covered_by({"status": "ok", "tree": "t1"}, "t1") is True
        assert cc.tree_is_covered_by({"status": "ok", "tree": "t2"}, "t1") is False, (
            "a DIFFERENT tree is not covered — without this, the comparison can "
            "be deleted and every close claims coverage"
        )
        assert cc.tree_is_covered_by({"status": "error"}, "t1") is False, (
            "a degraded capture must fail SOFT: an unverifiable coverage claim "
            "is the one answer that sends a builder to commit unreviewed work"
        )
        assert cc.tree_is_covered_by({"status": "ok", "tree": "t1"}, None) is False
        assert cc.tree_is_covered_by(None, "t1") is False
        # The case that DISCRIMINATES the missing-anchor guard. With a real tree
        # string on the left, deleting that guard changes no answer ("t1" is not
        # None either way) — so the fixture above passes under both. Two absent
        # values compare EQUAL, and the guard is the only thing standing between
        # that and a false "you are covered".
        assert cc.tree_is_covered_by({"status": "ok", "tree": None}, None) is False, (
            "two missing trees must not read as a match — that is a fail-open "
            "claiming coverage for a tree nothing reviewed"
        )

    def test_consolidate_reads_no_name_before_it_is_bound(self):
        """The first cut of the #851 wiring read `fact_body`, which
        `consolidate` does not bind until ~140 lines LATER — an
        UnboundLocalError on every consolidation, invisible to every unit test
        because they all call the pure renderer.

        Asserted over ALL local reads rather than a hand-listed few: the
        narrow version passed the very regression it was written for, because
        the offending name was not on its list.
        """
        import ast  # noqa: PLC0415

        src = (ROOT / "lib" / "critic_consolidate.py").read_text()
        # `_consolidate` holds the body; `consolidate` wraps it to report a
        # moved HEAD on every exit.
        fn = next(n for n in ast.walk(ast.parse(src))
                  if isinstance(n, ast.FunctionDef) and n.name == "_consolidate")
        args = {a.arg for a in fn.args.args} | {a.arg for a in fn.args.kwonlyargs}
        bound_at: dict[str, int] = {}
        for node in ast.walk(fn):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                bound_at[node.id] = min(bound_at.get(node.id, node.lineno), node.lineno)
        assert "tree_now_covered" in bound_at, "the #851 wiring is gone"
        late = []
        for node in ast.walk(fn):
            if (isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
                    and node.id in bound_at and node.id not in args
                    and node.lineno < bound_at[node.id]):
                late.append((node.id, node.lineno, bound_at[node.id]))
        assert not late, (
            "these locals are read before they are bound — an UnboundLocalError "
            f"on the path that reaches them: {late}"
        )

    def test_the_price_sentence_keeps_its_single_home(self):
        """`telemetry.format_round_price` owns what a round costs. The lead
        states the VERDICT and never the number, so the close cannot quote two
        prices — the failure `format_minutes` was consolidated to prevent, one
        level up."""
        lead = cc.cost_lead({"paths": [], "judgeable": [], "free": []})
        assert "min" not in lead and "median" not in lead
        line = cc.next_action_line("rev-1", 0, 1, 1, "One more round costs about 5 min here.", cost=lead)
        assert line.count("One more round costs") == 1


class TestNextActionLine:
    """``.critic-findings.json`` is the one carrier of the loop-termination
    rule that has a reader in the BUILDER role.

    ``methodology/building.md`` states the rule but is reached only by entering
    a build plan; ``review-cycle.md`` is read by nobody building; and
    ``_BATCH_FIX_DIRECTIVE`` prints wherever ``critic-consolidate`` runs, which
    on the always-single-pass modes is a reviewer's context — the reviewing
    FORK, or the SubagentStop hook for a review it handed off. Measured on the
    consumer branch that ran ten rounds: zero reads of either prose file, zero
    occurrences of the directive in the builder's context against seven inside
    reviewer forks — and the builder did read the findings. So the field must
    say what gates, in the record the builder already opens."""

    def test_the_free_write_question_is_delegated_not_restated(self):
        """The zero-blocking line tells a builder which batches need no verify
        pass. It used to answer that by ENUMERATING the free paths — a prose
        copy of a rule owned by `coverage_algebra.is_judgeable_path`, which the
        builder then had to match against their own batch by hand, and which
        went stale the moment `METADATA_PREFIXES` moved.

        It now cites `cost-of-commit`, which asks that classifier about the
        exact paths in hand. So the pin changes shape with the message: the
        message must NAME the command, and it must not have grown a second
        authoritative copy of the carve-out. Nothing here can drift from the
        classifier, because nothing here restates it.

        The command being named must also exist — a message citing a command
        the hook does not dispatch is worse than the list it replaced.
        """
        # The command moved carriers on 2026-09-19 (finding R-10): the close
        # used to STATE the verdict and then send the reader to compute it, so
        # `_IF_YOU_FIX_SOME` shed its copy and `cost_lead` — which makes the
        # claim — carries the one re-derivation pointer. The property this test
        # exists for is unchanged and is asserted at its new home: the free-path
        # rule is DELEGATED to the classifier, never restated here.
        line = cc.next_action_line(
            "rev-1", 0, 1, 1,
            cost=cc.cost_lead({"paths": [], "judgeable": [], "free": []}),
        )
        assert "prawduct-hook cost-of-commit" in line
        assert "when the fixes touch nothing judgeable" in line
        # The enumeration is what was deleted; its return would reintroduce the
        # drift this delegation removes.
        for carve_out in ("`.prawduct/` prose", "`.claude/settings.json`", "`templates/`"):
            assert carve_out not in line, (
                f"{carve_out!r} is back in next_action_line — the free-path rule has "
                "one home (`coverage_algebra.is_judgeable_path`) and this message "
                "asks it via `cost-of-commit` rather than copying it"
            )
        # The pointer has exactly ONE carrier. R-10 removed `_IF_YOU_FIX_SOME`'s
        # copy because the close stated the verdict and then sent the reader to
        # compute it — #831's own defect, surviving its own fix. A count, not an
        # absence assertion: `core.md` says a negative assertion forbids
        # everything its wording matches, so "the string is gone" would go green
        # under any rewording AND outlaw any other output containing it.
        # Reintroducing the second copy turns this red; rewording either copy
        # does not.
        assert line.count("prawduct-hook cost-of-commit") == 1, (
            "the re-derivation pointer has two carriers again — it belongs with "
            "the clause making the claim that needs re-deriving, and nowhere else"
        )
        hook = (ROOT / "bin" / "prawduct-hook").read_text()
        assert '"cost-of-commit"' in hook, (
            "next_action_line cites `prawduct-hook cost-of-commit`, which the hook "
            "no longer dispatches"
        )

    def test_the_closes_that_ask_for_a_fix_carry_the_blast_radius_check(self):
        """#731: three rounds in a row each opened on a defect the previous
        round's fix made — a fix whose dependents it never visited. The check
        rides the two closes that tell the builder to fix, and only those."""
        blocking = cc.next_action_line("rev-1", 1, 0, 0)
        warnings = cc.next_action_line("rev-1", 0, 2, 1)
        clean = cc.next_action_line("rev-1", 0, 0, 0)
        assert gates.BLAST_RADIUS_CHECK in blocking, blocking
        assert gates.BLAST_RADIUS_CHECK in warnings, warnings
        assert gates.BLAST_RADIUS_CHECK not in clean, clean
        # No fix is made now when a later review carries it.
        from lib import critic_mode

        rides = cc.next_action_line(
            "rev-1", 0, 2, 0, rides_next_review=critic_mode.OWED_LATER_CHUNK
        )
        assert gates.BLAST_RADIUS_CHECK not in rides, rides
        # Nor does the reviewer-context directive carry it.
        assert gates.BLAST_RADIUS_CHECK not in cc._BATCH_FIX_DIRECTIVE

    def test_the_blast_radius_check_names_an_act_per_shape(self):
        text = gates.BLAST_RADIUS_CHECK
        for act in ("grep every caller", "check the contract that governs it",
                    "name what it no longer reaches"):
            assert act in text, act

    def test_the_blast_radius_check_has_one_home(self):
        homes = [
            p.name for p in plugin_python_sources()
            if "check each fix's dependents" in p.read_text(encoding="utf-8")
        ]
        assert homes == ["gates.py"], homes

    def test_blocking_names_one_commit_and_one_verify_pass(self):
        line = cc.next_action_line("rev-1", 2, 5, 3)
        assert "2 BLOCKING" in line
        assert "one commit" in line
        assert "one `/prawduct:critic verify-resolutions`" in line
        # Verify the uncommitted fixes, THEN commit — the order `building.md`
        # states. Commit-first leaves a clean tree mid-plan, where inference has
        # no uncommitted fix to anchor a verify pass on.
        assert line.index("verify-resolutions` over the uncommitted fixes") < line.index(
            "in one commit"
        )
        # The non-blocking findings are decided in the SAME pass — deferring
        # them to a later round is the pump this field exists to stop.
        assert "same pass" in line

    def test_the_blocking_arm_reaches_parity_with_the_zero_blocking_arm(self):
        """Reporter failure 1, read against the two arms: *"it stated a rule,
        not a price. I never saw a number."*

        The blocking arm ordered the builder to decide the WARNING/NOTE
        findings in the same pass, but the command for the cheapest of those
        decisions — and any statement of what a round costs — lived only in the
        arm a builder with a blocking finding never reaches. Both are now on
        both arms.
        """
        priced = "One more round costs about 5 min here (median of 9 rounds)."
        line = cc.next_action_line("rev-9", 3, 2, 1, priced)
        assert 'prawduct-hook disposition rev-9 <fid> --accept "<reason>"' in line
        assert "moves no tree" in line
        assert priced in line

    def test_both_arms_quote_the_same_price_sentence(self):
        priced = "One more round costs about 5 min here (median of 9 rounds)."
        for counts in ((2, 1, 1), (0, 1, 1)):
            assert priced in cc.next_action_line("rev-9", *counts, priced), counts

    def test_an_unavailable_price_is_relayed_rather_than_dropped(self):
        """The helper's unavailable sentence is a first-class answer — a
        message that goes quiet when the ledger cannot be read lets the builder
        assume a round is cheap, which is the assumption the whole change
        exists to correct."""
        unavailable = telemetry.format_round_price({"status": "unavailable", "reason": "no history"})
        line = cc.next_action_line("rev-9", 1, 0, 0, unavailable)
        assert "unavailable" in line and "not a small one" in line

    def test_no_price_at_all_still_produces_a_whole_sentence(self):
        """The default path (tests, and any caller without a prawduct dir) must
        not leave a dangling clause or a trailing double space."""
        for counts in ((2, 1, 1), (0, 1, 1), (0, 0, 0)):
            line = cc.next_action_line("rev-9", *counts)
            assert line == line.strip() and "  " not in line, counts
            # "." or the coverage caveat's closing paren — never a dangling
            # connector left behind by the omitted clause.
            assert line.endswith((".", ")")), counts
        for span in (None, " The BRANCH is covered too."):
            line = cc.next_action_line("rev-9", 0, 0, 0, span=span, observations=2)
            assert line == line.strip() and "  " not in line, span
            assert line.endswith((".", ")")), span

    def test_both_arms_offer_the_ride_along_route_with_its_condition(self):
        """The fix/accept/file trio was missing the option that costs nothing
        extra: when the branch has more judgeable work coming, a small fix
        carried into the next chunk's commit rides a round that was going to be
        bought anyway.

        Both arms carry it — a builder with a blocking finding still has
        WARNING/NOTE companions to decide, and deferring one IS a decision made
        in that same pass. It ships with its condition ("if more judgeable work
        is coming on this branch") because it is not universally right, and with
        where to write it, because an unwritten deferral is a drop.
        """
        for counts in ((2, 1, 1), (0, 1, 1)):
            line = cc.next_action_line("rev-9", *counts)
            assert cc._RIDE_ALONG_ROUTE in line, counts
            assert "ride the next chunk's commit" in line, counts
            assert "if more judgeable work is coming on this branch" in line.lower(), counts
            assert "`.prawduct/.handoff-notes.md`" in line, counts

    def test_the_clean_arm_names_the_observations_and_asks_no_answer(self):
        """Renegotiated contract (#1128): this arm used to ask the builder to
        answer each observation on the record with `disposition <oid>
        --accept`. An observation needs no disposition, so the arm names them
        and where they are, and asks nothing. The control is the warnings arm,
        which still names the disposition command for findings."""
        line = cc.next_action_line("rev-9", 0, 0, 0, observations=3)
        assert "Its 3 observation(s) gate nothing and need no answer" in line
        assert "`observations` in `.critic-findings.json`" in line
        assert "prawduct-hook disposition" not in line
        assert "prawduct-hook disposition rev-9 <fid>" in cc.next_action_line(
            "rev-9", 0, 1, 0, observations=3
        )

    def test_the_observations_close_prices_fixing_like_the_warnings_close(self):
        """The observations-only close is the one clean close that still
        carries items a builder might fix, and fixing is the route that buys a
        round. It used to end at the coverage clause, so the single close where
        fixing was likeliest was the one that never said what fixing costs, how
        to price a batch first, or that a fix can ride the next chunk's commit.
        The warnings close carries all three; this one must match it."""
        priced = "One more round costs about 5 min here (median of 9 rounds)."
        obs = cc.next_action_line("rev-9", 0, 0, 0, priced, observations=3)
        warn = cc.next_action_line("rev-9", 0, 1, 0, priced, observations=3)
        for clause in (cc._IF_YOU_FIX_SOME, cc._RIDE_ALONG_ROUTE, priced):
            assert clause in obs, clause[:60]
            assert clause in warn, clause[:60]
        # The span verdict still leads the close rather than trailing the
        # advice — a clean delta is never allowed to read as branch clearance.
        span = " The BRANCH is covered too."
        line = cc.next_action_line("rev-9", 0, 0, 0, priced, span=span, observations=3)
        assert line.index(span) < line.index(cc._IF_YOU_FIX_SOME)

    def test_a_close_with_nothing_to_fix_offers_no_fix_route(self):
        # 0/0/0 with no observations has nothing a builder could fix, so the
        # cost-of-fixing advice would be noise there.
        line = cc.next_action_line("rev-9", 0, 0, 0, "One more round costs a lot.")
        assert cc._IF_YOU_FIX_SOME not in line
        assert cc._RIDE_ALONG_ROUTE not in line

    def test_the_warnings_arm_names_them_too(self):
        # Findings and observations arrive together on a verify close; an arm
        # that itemizes one and not the other teaches that the other is not
        # answerable.
        # Renegotiated (#1128): the clause names them and asks no answer.
        line = cc.next_action_line("rev-9", 0, 2, 1, observations=4)
        assert "nor do its 4 observation(s), which need no answer" in line
        assert "O-n" not in line and "<fid|oid>" not in line

    def test_no_observations_reads_exactly_as_it_did(self):
        # Every non-verify mode passes 0, and demotion is a verify-mode rule —
        # so the default path must be byte-identical to what shipped.
        for counts in ((0, 0, 0), (0, 2, 1), (3, 1, 0)):
            assert cc.next_action_line("rev-9", *counts) == cc.next_action_line(
                "rev-9", *counts, observations=0
            ), counts

    def test_the_relayed_line_asks_for_finding_dispositions_only(self):
        """Renegotiated contract (#1128): the relayed line used to name the
        widened `<fid|oid>` domain so a builder knew an observation could be
        answered. An observation now needs no answer, so the line — the ONLY
        text that reaches the builder on the single-pass path — names `<fid>`.
        `prawduct-hook disposition` still accepts an `O-n` id; that capability
        is the usage string's to state, not this line's to ask for."""
        seen = 0
        for counts in ((0, 0, 0), (0, 4, 7), (2, 1, 1)):
            line = cc.next_action_line("rev-9", *counts, observations=2)
            if "disposition rev-9" in line:
                seen += 1
                assert "disposition rev-9 <fid> " in line, counts
                assert "<fid|oid>" not in line and "<oid>" not in line, counts
        assert seen == 2

    def test_the_clean_pass_is_not_offered_a_route_for_findings_it_lacks(self):
        # 0/0/0 has nothing to carry anywhere; a deferral route on a review with
        # no findings reads as work the builder does not have.
        line = cc.next_action_line("rev-9", 0, 0, 0)
        assert "next chunk's commit" not in line

    def test_zero_blocking_says_the_review_is_over_and_names_disposition(self):
        line = cc.next_action_line("rev-abc", 0, 4, 7)
        assert "the review is over" in line
        assert "gate nothing" in line
        # The command arrives with this review's own id already substituted —
        # an operator who has to go find the id is one who will not run it.
        # `<fid>`: an observation needs no answer (#1128). The note count is
        # an OLD fact's — a note was a finding severity before — and still reads.
        assert "prawduct-hook disposition rev-abc <fid> --accept" in line
        assert "4 warning(s) and 7 note(s)" in line
        # And the stale-gate-output trap is named where the decision is made.
        assert "Judge by the gate after the commit" in line

    def test_clean_pass_has_nothing_to_disposition(self):
        line = cc.next_action_line("rev-1", 0, 0, 0)
        assert "the review is over" in line
        assert "nothing" in line
        assert "disposition" not in line.split("nothing to disposition")[-1]

    def test_every_zero_blocking_variant_carries_the_coverage_caveat(self):
        # "The review is over" and "you may merge" are different claims. A
        # clean `chunk` mid-plan still owes a final/cumulative at end of cycle
        # — `_critic_session_satisfies_gate` fires an advisory saying exactly
        # that — so a variant asserting the first without disclaiming the
        # second puts two code-owned surfaces in contradiction, with the newer
        # one saying "stop". The caveat is a shared constant precisely so a
        # branch cannot forget it.
        for counts in ((0, 0, 0), (0, 4, 7), (0, 0, 2), (0, 1, 0)):
            line = cc.next_action_line("rev-1", *counts)
            assert cc._COVERAGE_IS_A_SEPARATE_QUESTION in line, counts

    def test_the_verify_pass_is_conditioned_on_judgeable_files(self):
        # `_BATCH_FIX_DIRECTIVE` prints immediately above this line and
        # conditions the pass on "if the fixes touch judgeable files". On
        # framework work the non-blocking findings concentrate in `.prawduct/`
        # prose — all non-judgeable — so the most common fix batch is exactly
        # the one needing no pass, and an unconditional order buys the round
        # this whole change exists to prevent.
        line = cc.next_action_line("rev-1", 0, 3, 0)
        # Renegotiated 2026-09-25 (review-friction): the condition used to be
        # phrased on the commit ("if that commit touched"), because this arm
        # prescribed commit-then-verify. The order is now one constant
        # (`gates.FIX_ORDER`: verify the uncommitted fixes, then commit), so the same
        # condition is phrased on the fixes. The property pinned is unchanged:
        # the pass is conditional, never an unconditional round.
        assert "when the fixes touch nothing judgeable" in line

    def test_missing_fact_id_degrades_to_a_placeholder(self):
        # A record with no id must still produce a runnable-shaped instruction
        # rather than the string "None".
        line = cc.next_action_line(None, 0, 1, 0)
        assert "None" not in line
        assert "<review-id>" in line


class TestSpanClause:
    """A clean verify close states the delta verdict AND the span verdict, in
    one breath.

    The defect these pin is a true sentence read as a claim it does not make.
    `verify-resolutions` covers its own delta; on a clean close it says the
    review is over, and on one measured consumer branch that was relayed
    upward as "the branch is clean" after round 3. Round 4's cumulative found a
    BLOCKING defect present since chunk 1 — invisible to every verify round
    because it never sat inside one of their diffs. Both facts were true and
    nothing said the second, because the only carrier for it told the reader to
    go ASK the gate about a value the framework had already computed.
    """

    UNCOVERED = {
        "status": "uncovered",
        "resolved": {"base_branch": "develop", "merge_base": "abc123"},
        "verdict": {"status": "uncovered", "reason": "no path"},
    }
    COVERED = {
        "status": "covered",
        "resolved": {"base_branch": "develop", "merge_base": "abc123"},
        "verdict": {"status": "covered", "path": [{"kind": "review"}]},
    }
    BLOCKED = {
        "status": "blocked",
        "resolved": {"base_branch": "develop", "merge_base": "abc123"},
        "verdict": {
            "status": "blocked",
            "unresolved": [{"review_id": "rev-1", "fid": "R-3"}],
        },
    }

    def test_an_uncovered_branch_is_stated_not_left_to_be_asked_about(self):
        clause = cc.span_clause(self.UNCOVERED, 12)
        assert "not covered" in clause
        assert "12 commit(s) since develop" in clause
        # The point of the change: the answer replaces the invitation to ask.
        assert cc._COVERAGE_IS_A_SEPARATE_QUESTION not in clause

    def test_the_two_verdicts_are_joined_rather_than_one_replacing_the_other(self):
        # Stating only the span would be the same defect pointing the other way:
        # the delta IS clean, and a builder told only that the branch is not
        # covered learns nothing about the round it just spent.
        clause = cc.span_clause(self.UNCOVERED, 12)
        assert "this delta only" in clause
        assert "Both facts are true at once" in clause

    def test_an_uncovered_branch_is_not_ordered_to_buy_a_round(self):
        # This whole plan exists because rounds are bought that the evidence
        # does not require. A clause that ends in "run a cumulative" would spend
        # one on every clean verify close, which is a worse pump than the one it
        # closes.
        clause = cc.span_clause(self.UNCOVERED, 12)
        assert "check-cumulative-critic" in clause
        assert "do not assume that route is another full review" in clause
        assert "/prawduct:critic cumulative" not in clause

    def test_a_covered_branch_says_so_and_manufactures_no_warning(self):
        clause = cc.span_clause(self.COVERED, 12)
        assert "branch was covered" in clause
        assert "not covered" not in clause
        # A caveat on the branch that IS covered trains the reader to discount
        # the clause on the branch where it is load-bearing.
        for alarm in ("CAUTION", "WARNING", "may not", "cannot be sure"):
            assert alarm not in clause, alarm
        # What survives is the half nothing here computed: a finished review is
        # not a finished work cycle.
        assert cc._WORK_CYCLE_STILL_OWES in clause

    def test_an_empty_span_is_not_evidence_of_anything(self):
        # merge-base == HEAD is the permanent state of a trunk-based governed
        # product, and composition calls it covered because there is nothing to
        # compose. "Review evidence spans 0 commit(s)" is a claim about evidence
        # nobody consulted, made in the headline rather than behind a gate call
        # the builder chose to make.
        clause = cc.span_clause(
            {**self.COVERED, "verdict": {"status": "covered", "path": []}}, 0
        )
        assert "nothing on this branch for a review to span" in clause
        assert "none was consulted" in clause
        assert "composed review evidence spans" not in clause

    def test_a_covered_branch_names_what_the_span_ends_at(self):
        # The span ends at the last COMMIT, and a verify pass routinely reviews
        # a dirty tree — so the fix about to be committed is not in the span
        # this sentence just called covered. Without the anchor, this arm
        # re-creates the false clearance the clause exists to stop, one minute
        # later by the other door.
        clause = cc.span_clause(self.COVERED, 12)
        assert "at the HEAD this review saw" in clause
        assert "had not committed yet is not in that span" in clause

    def test_a_transfer_says_how_the_branch_came_to_be_covered(self):
        # Covered by a computed grant rather than by a review anyone ran. Same
        # verdict, and a reader deciding what to report upward needs the
        # difference.
        clause = cc.span_clause({**self.COVERED, "status": "transferred"}, 3)
        assert "branch was covered" in clause
        assert "base advance" in clause

    def test_a_blocked_span_names_the_count_and_not_the_ids(self):
        clause = cc.span_clause(self.BLOCKED, 12)
        assert "not clear" in clause
        assert "1 unresolved BLOCKING" in clause
        assert "R-3" not in clause and "rev-1" not in clause

    def test_an_unreadable_span_degrades_to_the_text_that_shipped_before(self):
        # "Advice fails soft" is not "advice fails silent" — and the pre-existing
        # sentence IS the honest answer for a span nobody could read: go ask the
        # gate. Every non-verdict status lands here, including a missing dict.
        for answer in (None, {}, {"status": "no-base"}, {"status": "store-precheck"}):
            assert cc.span_clause(answer) == cc._COVERAGE_IS_A_SEPARATE_QUESTION, answer

    def test_an_unreadable_width_drops_the_number_rather_than_inventing_one(self):
        clause = cc.span_clause(self.UNCOVERED)
        assert "None" not in clause
        assert "develop" in clause

    def test_it_names_no_prawduct_internal_identifier(self):
        # `observability-strategy.md`: text emitted into a governed product
        # names no prawduct-internal identifier. A branch name and a commit
        # count are the PRODUCT's own facts; tree hashes, review ids and fids
        # are ours.
        for answer in (self.UNCOVERED, self.COVERED, self.BLOCKED):
            clause = cc.span_clause(answer, 12)
            assert "abc123" not in clause, answer["status"]
            assert not re.search(r"\brev-\w+", clause), answer["status"]
            assert not re.search(r"\b[RO]-\d+\b", clause), answer["status"]

    def test_it_invents_no_severity_prefix(self):
        # The vocabulary is CRITICAL:/WARNING:/NOTE:/PRAWDUCT:/BLOCKED — and the
        # clause is a sentence inside the NEXT-ACTION line, not a second signal
        # competing with it.
        for answer in (self.UNCOVERED, self.COVERED, self.BLOCKED):
            clause = cc.span_clause(answer, 12)
            for prefix in ("CRITICAL:", "WARNING:", "NOTE:", "PRAWDUCT:", "BLOCKED —"):
                assert prefix not in clause, (answer["status"], prefix)

    def test_both_zero_blocking_arms_carry_it(self):
        # The clean pass and the warnings-and-notes pass are the two closes that
        # say the review is over, so both are read as clearance and both need
        # the correction. A constant each arm remembers to repeat is how the
        # caveat got dropped from one of them once already.
        clause = cc.span_clause(self.UNCOVERED, 12)
        for counts in ((0, 0, 0), (0, 4, 7)):
            line = cc.next_action_line("rev-1", *counts, span=clause)
            assert clause in line, counts
            assert cc._COVERAGE_IS_A_SEPARATE_QUESTION not in line, counts

    def test_omitting_it_leaves_every_other_mode_exactly_as_it_was(self):
        for counts in ((0, 0, 0), (0, 4, 7), (0, 0, 2)):
            line = cc.next_action_line("rev-1", *counts)
            assert cc._COVERAGE_IS_A_SEPARATE_QUESTION in line, counts

    def test_the_blocking_arm_is_left_alone(self):
        # With blocking findings the next move is to fix them; the branch
        # question is moot and a span clause there is payload nobody acts on.
        line = cc.next_action_line("rev-1", 2, 1, 0, span=cc.span_clause(self.UNCOVERED, 12))
        assert "branch is not covered" not in line

    def test_the_findings_cache_and_the_relayed_line_say_the_same_thing(self):
        # Two carriers of one sentence: the builder reads `.critic-findings.json`
        # on the coordinator path and the relayed NEXT-ACTION line on the
        # single-pass one. Saying different things about the branch on the two
        # would leave no way to tell which was computed.
        clause = cc.span_clause(self.UNCOVERED, 12)
        fact = {"id": "rev-1", "body": {"counts": {"blocking": 0, "warning": 1, "note": 0}}}
        record = cc.fact_to_cache_record(fact, None, None, clause, store=_NO_FACTS)
        assert record["next_action"] == cc.next_action_line(
            "rev-1", 0, 1, 0, None, carried=None, span=clause
        )
        assert clause in record["next_action"]


class TestFindingFixCost:
    """The disposition menu is priced backwards from the intuition, and until
    now nothing said so at the point of decision.

    ACCEPT is always free. FIX is free on a non-judgeable surface and costs a
    whole review round on a judgeable one, because coverage is keyed on the tree
    and any judgeable edit re-opens the gate the round was run to close. A
    builder told to "fix anything cheap" reads cheap as *small*, and the
    smallest fixes are exactly the ones whose surface decides the price.

    The predicate is the gate's own (``coverage_algebra.is_judgeable_path``), so
    what is quoted here and what is charged there cannot drift.
    """

    def test_records_only_finding_is_free(self):
        # 36% of findings in this repo's evidence store cite only files like
        # these — the class the builder was paying full price to fix.
        assert cc.finding_fix_cost([".prawduct/change-log.md"]) == cc.FIX_COST_FREE
        assert cc.finding_fix_cost(
            [".prawduct/backlog.md", ".prawduct/learnings.md"]
        ) == cc.FIX_COST_FREE

    def test_code_finding_buys_a_round(self):
        assert cc.finding_fix_cost(["lib/gates.py"]) == cc.FIX_COST_CHARGED

    def test_governance_prose_buys_a_round(self):
        # Fork-skill prose is behavioural logic here, so it is judgeable even
        # though it is Markdown. Pricing it free would be the unsafe direction.
        assert cc.finding_fix_cost(
            ["skills/critic/review-cycle.md"]
        ) == cc.FIX_COST_CHARGED

    def test_mixed_finding_buys_a_round(self):
        # One judgeable path in the set is enough: the fix moves the tree.
        assert cc.finding_fix_cost(
            [".prawduct/change-log.md", "lib/gates.py"]
        ) == cc.FIX_COST_CHARGED

    def test_no_files_is_unknown_never_free(self):
        # Fails closed. 93 findings in the store cite no file at all, and a
        # wrong "free" is the reading that spends an unbudgeted round, while a
        # wrong "charged" only declines a saving.
        for empty in (None, [], [""], ["", None]):
            assert cc.finding_fix_cost(empty) == cc.FIX_COST_UNKNOWN

    def test_non_list_is_unknown_never_free(self):
        assert cc.finding_fix_cost("lib/gates.py") == cc.FIX_COST_UNKNOWN

    def test_every_finding_in_the_record_carries_a_cost(self, tmp_path):
        # The view is where the builder meets the finding, so the price has to
        # ride on every entry — not on a summary line they may not read.
        manifest = _manifest_dict(roster=["correctness"])
        body = cc.build_fact_body(manifest, [_partial(
            "correctness", "abc123", findings=[
                {"name": "Stale count", "goal": "Nothing Is Missing",
                 "severity": "note", "recommendation": "r",
                 "files": [".prawduct/change-log.md"]},
                {"name": "Broken guard", "goal": "Nothing Is Broken",
                 "severity": "blocking", "recommendation": "r",
                 "files": ["lib/gates.py"]},
                {"name": "Unsited", "goal": "Nothing Unintended",
                 "severity": "note", "recommendation": "r"},
            ])])
        fact = {"schema": 1, "kind": "review", "id": manifest["id"],
                "ts": "2026-07-13T00:00:00Z", "body": body}
        record = cc.fact_to_cache_record(fact, store=_NO_FACTS)
        costs = [f["fix_cost"] for f in record["findings"]]
        assert costs == [cc.FIX_COST_FREE, cc.FIX_COST_CHARGED, cc.FIX_COST_UNKNOWN]
        # Additive only: the record must still satisfy the schema its readers
        # trust (api-contract § Direction — `--json` readers tolerate unknown
        # keys, so a new one may never break an old reader).
        path = tmp_path / "f.json"
        path.write_text(json.dumps(record))
        assert gates.validate_critic_findings(path)

    def test_cost_does_not_restate_what_a_round_costs(self):
        # `telemetry.round_price` owns the minutes and the record's
        # `next_action` already carries them. Restating a number per finding is
        # how a figure drifts from the mechanism that derives it.
        for phrase in (cc.FIX_COST_FREE, cc.FIX_COST_CHARGED, cc.FIX_COST_UNKNOWN):
            assert "minute" not in phrase and "median" not in phrase

    def test_the_free_phrase_prices_what_it_measured_and_no_more(self):
        """`files` is ATTRIBUTION — where the reviewer saw it — not the set the
        remedy lands in. A finding about a record whose real correction is in
        code cites only the record, and the function can see nothing else. So
        the phrase must scope its claim to the cited files and route the real
        batch to `cost-of-commit`; asserting the FIX itself is free would emit
        the wrong-`free` this function's own fail-closed rule forbids, from the
        one input that cannot detect it."""
        assert "WHERE THIS FINDING POINTS" in cc.FIX_COST_FREE
        assert "cost-of-commit" in cc.FIX_COST_FREE
        assert "FIX is free —" not in cc.FIX_COST_FREE

    def test_predicate_is_the_gates_own(self):
        # If these ever diverge, the price quoted to the builder stops matching
        # the price the gate charges, which is worse than quoting nothing.
        from lib import coverage_algebra

        for path in (".prawduct/change-log.md", "lib/gates.py", "README.md",
                     "skills/critic/SKILL.md", "docs/waivers.md"):
            expected = (
                cc.FIX_COST_CHARGED if coverage_algebra.is_judgeable_path(path)
                else cc.FIX_COST_FREE
            )
            assert cc.finding_fix_cost([path]) == expected, path


class TestNextLineRelayContract:
    """`NEXT-ACTION:` is code-owned and relay-only — the design that made this
    affordable inside two files at their token ceilings.

    The alternative was quoting both gate-line variants in each protocol: ~160
    tokens per file, duplicated, and paraphrasable. Owning the wording in
    :func:`next_action_line` costs ~35 and cannot drift, so the same sentence
    reaches the builder whether they read the fork's report (single-pass) or
    `next_action` in the findings cache (coordinator).

    Both protocols must carry the relay order, because mode decides which one a
    reviewer reads — `goals-1-3.md` for chunk/verify-resolutions,
    `review-protocol.md` for final/cumulative. The measured ten-round loop ran
    on the verify-resolutions path, so pinning only the full protocol would
    leave exactly the observed case uncovered."""

    PROTOCOLS = ("goals-1-3.md", "review-protocol.md")

    def _text(self, name):
        """Wrap- and emphasis-insensitive. These two files are line-wrapped to
        different widths and one bolds inside the clause, so a literal
        substring pin would fail on a re-wrap that changed nothing — the kind
        of false failure that gets a pin deleted rather than fixed."""
        raw = (ROOT / "skills" / "critic" / name).read_text()
        return re.sub(r"\s+", " ", raw.replace("*", "").replace("`", ""))

    def test_both_protocols_order_the_relay(self):
        for name in self.PROTOCOLS:
            text = self._text(name)
            assert "NEXT-ACTION:" in text, name
            assert "verbatim" in text, name

    def test_goals_1_3_relay_survives_the_clean_pass_shorthand(self):
        """The relay order must not sit where the no-findings shorthand can
        swallow it — and `goals-1-3.md` serves the two always-single-pass
        modes, where the measured data put most reviews at zero blocking. So
        the clean pass is the relay's highest-value case, and the one a reader
        is likeliest to shortcut. Modelling the READER, not just the artifact:
        the words being present in the file is what the other pins assert, and
        it is not the same as the instruction having effect."""
        text = self._text("goals-1-3.md")
        shorthand = text.index("No issues found")
        # Pin the STRUCTURE, not the sentence. This pin used to name the
        # clause verbatim ("your last line is consolidate's" / "Either way"),
        # and #166's rewrite of the surrounding paragraph broke it while
        # strengthening the very thing it guards -- the false failure this
        # class's own `_text` docstring warns gets a pin deleted rather than
        # fixed. What must hold is that the carrier is re-asserted AFTER the
        # shorthand, in whatever words; a reader who stops at "No issues
        # found." must still meet the NEXT-ACTION obligation below it.
        relay = text.find("NEXT-ACTION:", shorthand)
        assert relay > shorthand, (
            "goals-1-3.md states the no-findings shorthand (\"No issues found\") "
            "with no NEXT-ACTION re-assertion after it, so the shorthand reads "
            "as a total replacement for the report and drops the relay carrier"
        )

    def test_both_protocols_say_why_the_relay_is_not_optional(self):
        # Without the reason, a token-diet pass reads the order as redundant
        # with "report to the user" and trims it. The reason is structural:
        # on the single-pass path the reviewer runs consolidate, so its output
        # lands in the reviewer's context and reaches the builder only if
        # relayed.
        for name in self.PROTOCOLS:
            text = self._text(name)
            assert "dies in your context" in text, name
            assert "terminates the review loop" in text, name

    def test_the_prefix_does_not_collide_with_the_standing_block(self):
        # `NEXT` reads as framework vocabulary: the turn-closing standing
        # block (session digest, reflection.md) opens a disposition line with a
        # short backticked label, so a bare `NEXT` near the end of a turn is
        # exactly the shape an agent expects to be a disposition. This line is a paragraph that must be relayed verbatim,
        # so an agent holding both contracts would have a standing instruction
        # to compress the very text it was told to copy.
        for name in self.PROTOCOLS:
            text = self._text(name)
            assert "NEXT-ACTION:" in text, name
            assert re.search(r"(?<!-)\bNEXT:", text) is None, name


# ---------------------------------------------------------------------------
# Unit: dispatch age + the incomplete no-op's liveness verdict
# ---------------------------------------------------------------------------


class TestIncompleteNoopLiveness:
    """The incomplete no-op must carry a liveness verdict, not just a partial
    count: a parent session that consolidates during the reviewers' background
    run window sees 0/N partials, and bare silence reads as "the reviewers
    died with the fork" — triggering a duplicate dispatch while the first
    roster is still alive (the observed double-review-cost failure)."""

    def _fresh_id(self, minutes_ago: float) -> str:
        ts = _clock.now() - timedelta(minutes=minutes_ago)
        return f"rev-{ts.strftime('%Y%m%dT%H%M%SZ')}-deadbeef"

    def test_age_parses_synthetic_begin_shaped_id(self):
        age = cc.dispatch_age_minutes(self._fresh_id(3))
        assert age is not None
        assert 2.5 < age < 4.0

    def test_age_none_for_non_timestamp_id(self):
        assert cc.dispatch_age_minutes("rev-test-0001") is None

    def test_age_none_for_invalid_calendar_stamp(self):
        # Matches the shape regex but is not a real date — parse must not raise.
        assert cc.dispatch_age_minutes("rev-20261399T996161Z-deadbeef") is None

    def test_future_stamp_clamps_to_zero(self):
        assert cc.dispatch_age_minutes(self._fresh_id(-30)) == 0.0

    def test_young_dispatch_says_wait_not_dead(self):
        msg = cc._incomplete_noop_message(
            ["correctness", "design"], 1, 3, self._fresh_id(2))
        assert "no-op" in msg
        assert "correctness, design" in msg
        assert "1/3 partials present" in msg
        assert "dispatched 2.0 min ago" in msg
        assert "NOT evidence the reviewers died" in msg
        assert "Do not" in msg and "re-dispatch" in msg
        assert "critic-end" in msg  # the sanctioned escape hatch is named
        assert "may have died" not in msg

    def test_stale_dispatch_advises_critic_end(self):
        msg = cc._incomplete_noop_message(
            ["sustainability"], 2, 3, self._fresh_id(45))
        assert "no-op" in msg
        assert "sustainability" in msg
        assert "may have died" in msg
        assert "critic-end" in msg
        assert "NOT evidence" not in msg

    def test_single_pass_young_says_fork_consolidates_itself(self):
        # Roster ["reviewer"] reviewed inline: the reviewer IS the dispatching
        # fork — no SubagentStop trigger will ever land it, so the message must
        # not tell the background story. (A handed-off single-pass review takes
        # that story: `tests/test_reviewer_handoff.py`.)
        msg = cc._incomplete_noop_message(["reviewer"], 0, 1, self._fresh_id(2))
        assert "0/1 partials present" in msg
        assert "consolidates when it finishes" in msg
        assert "SubagentStop" not in msg
        assert "NOT evidence the reviewer died" in msg
        assert "critic-end" in msg

    def test_unparseable_id_still_carries_wait_guidance(self):
        # Hand-written manifests (no timestamp in the id) get the wait-side
        # guidance with no age claim — never a crash, never bare silence.
        msg = cc._incomplete_noop_message(["design"], 0, 3, "rev-test-0001")
        assert "0/3 partials present" in msg
        assert "dispatched" not in msg
        assert "NOT evidence the reviewers died" in msg
        # No age claim, but it is still a wait — the readout directive applies.
        assert cc._CACHE_WARM_DIRECTIVE in msg

    def test_wait_side_directs_a_periodic_readout(self):
        # An idle waiting session issues no requests, so its prompt cache
        # expires and the next turn replays the whole prefix. Both wait-side
        # variants must carry the readout directive, and it must name a cadence
        # strictly under the 5-minute cache it is sized against.
        assert cc._CACHE_WARM_INTERVAL_MINUTES < 5
        for missing, present, total in (
            (["correctness", "design"], 1, 3),  # coordinator roster
            (["reviewer"], 0, 1),               # single-pass roster
        ):
            msg = cc._incomplete_noop_message(
                missing, present, total, self._fresh_id(2))
            assert cc._CACHE_WARM_DIRECTIVE in msg
            assert f"every {cc._CACHE_WARM_INTERVAL_MINUTES} minutes" in msg
            assert "idling silently" in msg

    def test_begin_review_routes_through_the_single_minter(self):
        # The round-trip below proves the MINTER agrees with the parser. It does
        # not prove begin_review still uses the minter — a future edit could
        # inline a format string again and reopen the drift hole with the
        # round-trip test still green. Asserted structurally instead.
        #
        # Scope, stated exactly: this catches a second site copied in the SAME
        # literal shape. An f-string minting site would pass both assertions —
        # the guard narrows the hole, it does not close it.
        src = (ROOT / "lib" / "critic_consolidate.py").read_text()
        assert src.count('"rev-{}-{}"') == 1, "more than one site formats a review id"
        assert "review_id = mint_review_id()" in src

    def test_minted_review_id_round_trips_through_dispatch_age(self):
        # The producer/consumer contract, exercised end-to-end rather than
        # against a hand-built id: begin_review mints the id, dispatch_age_minutes
        # parses it. If the format drifts, parsing returns None, the
        # past-grace branch becomes UNREACHABLE, and the no-op tells a session to
        # wait forever on dead reviewers — the exact failure this message exists
        # to prevent, and one no hand-written fixture can catch.
        rid = cc.mint_review_id()
        assert cc._REVIEW_ID_TS.match(rid), f"minted id {rid!r} is unparseable"
        age = cc.dispatch_age_minutes(rid)
        assert age is not None and age < 1.0

    def test_review_cycle_prose_states_no_cadence_of_its_own(self):
        # The cadence has one home: the constant the CLI message interpolates.
        # The skill prose once restated it as a bare literal, which then had to
        # be bound to the constant so a bump could not leave the guide
        # contradicting the tool. The prose now says to tell the user what the
        # session is waiting on and names no interval, so there is nothing to
        # drift; this pins that, because a restated number reopens the hole.
        prose = (ROOT / "skills" / "critic" / "review-cycle.md").read_text()
        assert not re.search(r"every \d+ minutes", prose), (
            "review-cycle.md restates a wait cadence; the one home is "
            "_CACHE_WARM_INTERVAL_MINUTES, which the wait message interpolates"
        )

    def test_stale_dispatch_omits_the_readout_directive(self):
        # Past the grace window the advice is to STOP waiting (critic-end +
        # re-dispatch). Telling the caller to keep narrating there would warm
        # the cache for a state it should be leaving.
        msg = cc._incomplete_noop_message(
            ["sustainability"], 2, 3, self._fresh_id(45))
        assert "may have died" in msg
        assert cc._CACHE_WARM_DIRECTIVE not in msg

    def test_wait_side_never_carries_the_fix_strategy(self):
        # The batch directive answers "how do I fix these?"; a caller with no
        # findings in hand yet has not asked it. Emitting it on the wait side
        # would have the reader planning fixes for findings they cannot read.
        for missing, present, total, age in (
            (["correctness"], 1, 3, 2),
            (["reviewer"], 0, 1, 2),
            (["sustainability"], 2, 3, 45),
        ):
            msg = cc._incomplete_noop_message(
                missing, present, total, self._fresh_id(age))
            assert cc._BATCH_FIX_DIRECTIVE not in msg

    # -- per-role started markers (the reviewer-written liveness signal) ------

    def _prawduct_with_started(self, tmp_path, roles_minutes: dict,
                               review_id: str = FAKE_REVIEW_ID) -> Path:
        """A .prawduct dir whose partials dir holds one started marker per
        entry, backdated by the given minutes via mtime. Markers are keyed by
        review id, so they belong to `review_id`'s review and to no other."""
        import os
        prawduct = tmp_path / ".prawduct"
        cc.partials_dir(prawduct).mkdir(parents=True)
        now = TEST_NOW_EPOCH
        for role, minutes in roles_minutes.items():
            marker = cc.started_path(prawduct, role, review_id)
            marker.write_text(role)
            os.utime(marker, (now - minutes * 60, now - minutes * 60))
        return prawduct

    def test_a_started_markers_age_is_read_from_the_plugins_clock(self, tmp_path):
        """A marker dated on the suite's clock reads its own age; one written during the run has
        an mtime after the pinned instant and reads zero minutes, never unknown or old."""
        prawduct = self._prawduct_with_started(tmp_path, {"design": 7.0})
        assert cc.started_age_minutes(prawduct, "design", FAKE_REVIEW_ID) == pytest.approx(7.0)
        cc.started_path(prawduct, "ux", FAKE_REVIEW_ID).write_text("ux")
        assert cc.started_age_minutes(prawduct, "ux", FAKE_REVIEW_ID) == 0.0

    def test_started_marker_annotates_the_missing_role(self, tmp_path):
        rid = self._fresh_id(4)
        prawduct = self._prawduct_with_started(tmp_path, {"design": 3.0}, rid)
        msg = cc._incomplete_noop_message(
            ["design", "sustainability"], 1, 3, rid, prawduct)
        assert re.search(r"design \(started 3\.\d min ago\)", msg)
        # No marker → bare role name, no started claim.
        assert "sustainability (started" not in msg

    def test_a_prior_reviews_started_marker_is_not_this_reviews_liveness(self, tmp_path):
        # The reason markers are keyed by review id. An abandoned review's
        # marker under a shared name would age into the NEXT review's verdict
        # and report a reviewer that never started as one at work — the exact
        # false-liveness signal the keying exists to prevent.
        rid = self._fresh_id(4)
        prawduct = self._prawduct_with_started(
            tmp_path, {"design": 3.0}, "rev-20260101T000000Z-0ldrev00")
        msg = cc._incomplete_noop_message(
            ["design", "sustainability"], 1, 3, rid, prawduct)
        assert "design (started" not in msg

    def test_fresh_started_marker_holds_wait_past_dispatch_grace(self, tmp_path):
        # The observed field failure: reviewers (re)started late, so dispatch
        # age blew past the grace window while every reviewer was demonstrably
        # at work. A fresh started marker must keep the verdict on the wait
        # side — dispatch age alone no longer declares death.
        rid = self._fresh_id(45)
        prawduct = self._prawduct_with_started(
            tmp_path, {"correctness": 2.0, "design": 2.0}, rid)
        msg = cc._incomplete_noop_message(
            ["correctness", "design"], 1, 3, rid, prawduct)
        assert "may have died" not in msg
        assert "NOT evidence the reviewers died" in msg

    def test_stale_started_markers_advise_critic_end(self, tmp_path):
        # A reviewer that started long ago and never wrote its partial is the
        # genuine-death case — the marker's own age carries the verdict.
        rid = self._fresh_id(45)
        prawduct = self._prawduct_with_started(tmp_path, {"design": 40.0}, rid)
        msg = cc._incomplete_noop_message(["design"], 2, 3, rid, prawduct)
        assert "may have died" in msg
        assert "critic-end" in msg

    def test_one_fresh_role_holds_the_whole_verdict_on_wait(self, tmp_path):
        # Mixed state: one missing role has a fresh marker, the other none at a
        # stale dispatch. Death advice requires EVERY missing role past grace
        # on its own effective age — a live reviewer will report and shrink
        # `missing`, after which the dead one's age decides alone.
        rid = self._fresh_id(45)
        prawduct = self._prawduct_with_started(tmp_path, {"correctness": 1.0}, rid)
        msg = cc._incomplete_noop_message(
            ["correctness", "design"], 1, 3, rid, prawduct)
        assert "may have died" not in msg

    def test_single_pass_roster_ignores_started_markers(self, tmp_path):
        # The single-pass reviewer IS the dispatching fork — there is no
        # waiting caller mid-review, so the coordinator liveness story (and its
        # markers) must not leak into that message.
        rid = self._fresh_id(2)
        prawduct = self._prawduct_with_started(tmp_path, {"reviewer": 2.0}, rid)
        msg = cc._incomplete_noop_message(["reviewer"], 0, 1, rid, prawduct)
        assert "(started" not in msg
        assert "consolidates when it finishes" in msg

    def test_dispatch_surfaces_route_the_started_marker_through_the_manifest(self):
        # The marker is written by the model, so the instruction lives in prose.
        # It used to name the filename directly, which made the prose a second
        # home for a shape only `started_path` owns. The CONTRACT — not the
        # literal — is what binds: both dispatch surfaces must send the reviewer
        # to the manifest's rendezvous entry, and the manifest must actually
        # carry the path `started_path` reads. Asserting the old literal would
        # now pass on prose that names a path nothing writes.
        agent_doc = (ROOT / "agents" / "critic-reviewer.md").read_text()
        # The coordinator's dispatch template moved to coordinator.md (opus-55 W3b, C-20).
        protocol = (ROOT / "skills" / "critic" / "coordinator.md").read_text()
        for surface, text in (("agent definition", agent_doc), ("coordinator", protocol)):
            assert "rendezvous" in text, f"{surface} does not route through the manifest"
            assert "liveness marker" in text, f"{surface} no longer instructs the marker"
        assert "FIRST" in agent_doc
        # The coordinator SUBSTITUTES; it needs a slot per value it substitutes.
        # Trading these for a bare `"rendezvous" in text` was too loose — the
        # template could lose the started-marker slot entirely and still pass on
        # the word appearing in the surrounding sentence.
        for slot in ("<STARTED>", "<PARTIAL>", "<ID>"):
            assert slot in protocol, (
                f"the coordinator prompt template no longer carries {slot} — a "
                "reviewer cannot be told where to write, or which review it is for"
            )
        # The other half of the contract: what begin_review records IS what
        # started_path reads. A rendezvous entry that drifted from the reader
        # would leave the prose correct and the marker unread.
        prawduct = Path("/repo/.prawduct")
        rz = cc._rendezvous(Path("/repo"), prawduct, ["design"], "rev-x-1")
        assert rz["design"]["started"] == str(
            cc.started_path(prawduct, "design", "rev-x-1").relative_to(Path("/repo")))
        assert rz["design"]["partial"] == str(
            cc.partial_path(prawduct, "design", "rev-x-1").relative_to(Path("/repo")))


# ---------------------------------------------------------------------------
# Unit: the batch-fix directive
# ---------------------------------------------------------------------------


#: Every path class the directive can name, mapped to (representative path,
#: expected JUDGEABILITY) — True means "costs a review round", i.e. the directive
#: must place it in the costly clause. Adding a class to the directive without
#: adding it here fails ``test_directive_names_no_unpinned_path_class``, which is
#: the half that makes the drift guard bidirectional.
_DIRECTIVE_PATH_CLASSES = {
    ".prawduct/": (".prawduct/change-log.md", False),
    "`.claude/settings.json`": (".claude/settings.json", False),
    # The suffix class: `.md` OUTSIDE the protected dirs below is free. Product
    # docs and READMEs are the common case, and the whole point of the four
    # protected entries is that they are the exception to this line.
    "`.md`": ("docs/architecture.md", False),
    "`skills/`": ("plugin/skills/critic/review-cycle.md", True),
    "`methodology/`": ("plugin/methodology/building.md", True),
    "`templates/`": ("plugin/templates/runbook.md", True),
    "`agents/`": ("plugin/agents/critic-reviewer.md", True),
    "`CLAUDE.md`": ("CLAUDE.md", True),
    "`AGENTS.md`": ("AGENTS.md", True),
}


class TestBatchFixDirective:
    """The directive states which writes cost no new review between rounds. That is a prose
    restatement of ``coverage_algebra.is_judgeable_path``, so these tests parse
    the directive's own text and drive the assertions from it — drift in either
    direction fails, not just a predicate change.

    Why bidirectional matters: asserting hardcoded paths against the predicate
    catches a predicate that narrows, but leaves the cheaper mistake unguarded —
    editing the free-list alone (adding `docs/`, dropping `.claude/settings.json`)
    would keep the suite green while shipping a runtime message that tells a
    builder to commit between rounds and lose their coverage."""

    def test_the_directive_makes_no_positional_cross_reference(self):
        """It has TWO emission sites and they print different things after it:
        `consolidate` follows with the `NEXT-ACTION:` line, while
        `_already_consolidated_note` follows with nothing — the coordinator
        path's normal case, where the reviewing fork has already returned.

        So a clause pointing at "the line below" is true on one path and a
        dangling pointer on the other. That shipped briefly while replacing a
        hardcoded "5-10 minute rounds", trading a wrong number for a broken
        reference on the path that most needed the number. Whatever this text
        needs the reader to have must be inside it.
        """
        d = cc._BATCH_FIX_DIRECTIVE
        for pointer in ("line below", "below prices", "above", "following line"):
            assert pointer not in d, (
                f"{pointer!r} points outside the directive, which is emitted from "
                "two sites printing different things after it — see "
                "`_already_consolidated_note`, which prints nothing below"
            )

    def test_directive_dispositions_rather_than_mandating_fixes(self):
        # Only unresolved BLOCKING gates anything. "Fix them ALL" contradicted
        # building.md's "warnings and notes gate nothing — disposition each
        # rather than reflexively fixing", on the surface with the most
        # authority at the moment the builder decides.
        d = cc._BATCH_FIX_DIRECTIVE
        assert "Decide every finding in one pass" in d
        assert "accept or file what you won't fix" in d
        assert "Fix them ALL" not in d
        assert "one commit" in d
        assert "one `/prawduct:critic verify-resolutions`" in d
        # The verify pass is a coverage consequence, not an obligation.
        assert "if the fixes touch judgeable files" in d
        # The chunk-close order: fix, verify the UNCOMMITTED fixes, then commit.
        # Commit-first is stated only as the post-`cumulative` case rule 1b
        # recognizes — mid-plan it leaves inference nothing to anchor a verify on.
        assert d.index("verify-resolutions` over the uncommitted fixes") < d.index(
            "land them in one commit"
        )
        assert "after a `cumulative`" in d

    #: Where the directive stops claiming things are free. NOT "Everything else"
    #: — that marks the costly *sentence*, but the free sentence already turns
    #: negative before it: "`.md` files outside `skills/`, `methodology/`,
    #: `templates/` and a root `CLAUDE.md`". Those four are named inside the free
    #: clause as EXCLUSIONS, so a naive split reads them as free claims. Every
    #: token from `outside` onward is a costly claim.
    _FREE_CLAUSE_ENDS_AT = "outside"
    _COSTLY_SENTENCE_MARKER = "Everything else"

    def _clause_says_free(self, token: str) -> bool:
        """True if the directive names ``token`` while still claiming free."""
        directive = cc._BATCH_FIX_DIRECTIVE
        return directive.index(token) < directive.index(self._FREE_CLAUSE_ENDS_AT)

    def test_directive_free_and_costly_claims_match_the_predicate(self):
        """Each path class is classified as the directive's own PROSE claims.

        Derived from clause placement, not from a flag in the table beside it.
        With a hardcoded flag, *moving* a token between clauses — dropping
        `templates/` into the free list — left the suite green while shipping a
        message that tells a builder to edit a governance-protected file
        between rounds and lose their coverage: the higher-cost direction.
        """
        from lib import coverage_algebra

        directive = cc._BATCH_FIX_DIRECTIVE
        for marker in (self._FREE_CLAUSE_ENDS_AT, self._COSTLY_SENTENCE_MARKER):
            assert marker in directive, (
                "the directive no longer carries the clause boundary the tests "
                f"split on ({marker!r}) — every placement check below would read "
                "the wrong region. Restore it or update the marker."
            )
        for token, (path, expected_judgeable) in _DIRECTIVE_PATH_CLASSES.items():
            assert token in directive, (
                f"_DIRECTIVE_PATH_CLASSES pins {token!r}, but the directive no "
                "longer names it — drop the entry or restore the text"
            )
            claimed_free = self._clause_says_free(token)
            assert claimed_free is not expected_judgeable, (
                f"the directive now places {token} in the "
                f"{'free' if claimed_free else 'costly'} clause, but the table "
                f"expects {'costly' if expected_judgeable else 'free'} — a token "
                "moved between clauses. Confirm against is_judgeable_path before "
                "updating either."
            )
            assert coverage_algebra.is_judgeable_path(path) is expected_judgeable, (
                f"the directive classifies {token} as "
                f"{'costly' if expected_judgeable else 'free'} to write "
                f"between rounds, but is_judgeable_path({path!r}) now disagrees. "
                "Amend both together: a wrong 'free' claim costs a reader their "
                "coverage, and a wrong 'costly' claim sends them to a round they "
                "did not owe."
            )

    def test_directive_names_no_unpinned_path_class(self):
        """A path token in the directive that no entry above pins fails here.

        This is the half that catches an edit to the prose ALONE — the drift
        direction the first version of these tests missed entirely.
        """
        # Backticked tokens that look like paths (contain `/` or end in `.md`
        # /`.json`), minus the ones that are commands or files-to-read.
        tokens = set(re.findall(r"`([^`]+)`", cc._BATCH_FIX_DIRECTIVE))
        pathish = {
            t for t in tokens
            if ("/" in t or t.endswith((".md", ".json", ".yaml")))
            and not t.startswith("/prawduct:")
        }
        pinned = set(_DIRECTIVE_PATH_CLASSES)
        # `.prawduct/` is pinned unbackticked in the map key; normalize.
        pinned_bare = {p.strip("`") for p in pinned}
        unpinned = {t for t in pathish if t not in pinned_bare}
        assert not unpinned, (
            f"_BATCH_FIX_DIRECTIVE names path class(es) {sorted(unpinned)} that "
            "no _DIRECTIVE_PATH_CLASSES entry pins against is_judgeable_path. "
            "Add each with a representative path and its expected judgeability."
        )

    def test_directive_names_every_protected_path_class(self):
        """The other direction, and the one hand-maintenance missed: every bound
        in the protected set (`buildplan_refs._GOVERNANCE_PROTECTED_PATHS`, the one
        home) must be named, or the directive calls a protected `.md` free to
        write between rounds — which moves the tree the next review judges. Derived
        from the set, so a new member is covered the day it lands."""
        from lib import buildplan_refs

        for path, _exact, _label in buildplan_refs._GOVERNANCE_PROTECTED_PATHS:
            assert f"`{path}`" in cc._BATCH_FIX_DIRECTIVE, (
                f"the directive does not name protected path `{path}`"
            )

    def test_both_carriers_say_a_live_review_frees_what_review_frees(self):
        """What costs no new review after a review is free while it runs too:
        consolidation records non-judgeable drift and refuses only judgeable drift
        until the builder attests it. The directive and `review-cycle.md` both
        carry that, naming the flag the refusal asks for."""
        flag = cc.TREE_CHANGED_FLAG
        d = cc._BATCH_FIX_DIRECTIVE
        assert f"`{flag}`" in d
        assert d.index("While a review runs") < d.index("Free of new review")
        cycle = (ROOT / "skills" / "critic" / "review-cycle.md").read_text(encoding="utf-8")
        start = cycle.index("**Which writes cost no new review**")
        paragraph = cycle[start: cycle.index("\n\n", start)]
        assert "While a review runs, `critic_consolidate.drift_needing_attestation`" in paragraph
        assert f"`{flag}`" in paragraph

    def test_the_session_files_a_builder_writes_are_exempt_from_the_tree_check(self):
        """The two files the guidance sends a builder to while a review runs
        must be ones consolidation exempts, or the advice buys the refusal."""
        for path in (".prawduct/.session-reflected", ".prawduct/.handoff-notes.md"):
            assert cc._is_session_file(path, ""), path
        assert not cc._is_session_file(".prawduct/backlog.md", ""), "control"

    def test_directive_names_the_comment_only_trap(self):
        # The single most expensive misread of "free": a `.py` comment edit
        # looks like prose and is judgeable. coverage_algebra's docstring
        # records the ruling; the runtime message has to carry it too.
        assert "comment-only edit to" in cc._BATCH_FIX_DIRECTIVE

    def test_unbackticked_free_surfaces_still_match_the_predicate(self):
        # The directive also names free surfaces in prose rather than backticks
        # ("everything under `.prawduct/` — change-log, backlog, project-state
        # and build plans"). Pin the concrete files those words denote; the token
        # scan above cannot see them. `release-notes.md` stays in this list after
        # the directive stopped naming it: the file is still there, now a frozen
        # archive, and "everything under `.prawduct/`" still covers it.
        from lib import coverage_algebra

        for path in (
            ".prawduct/backlog.md",
            ".prawduct/project-state.yaml",
            ".prawduct/artifacts/build-plan-demo.md",
            ".prawduct/release-notes.md",   # frozen archive of the retired views
        ):
            assert not coverage_algebra.is_judgeable_path(path)


# ---------------------------------------------------------------------------
# Unit: the resolution-is-a-claim directive
# ---------------------------------------------------------------------------


#: Shell binaries a reviewer-facing directive could plausibly name. Any
#: backticked token in the directive whose first word is one of these is a
#: COMMAND claim and gets checked against the Critic skill's own `allowed-tools`
#: grant. Deliberately over-broad: an entry the directive never names costs
#: nothing, while a missing entry silently exempts the command it would catch.
_COMMAND_HEADS = (
    "git", "grep", "rg", "pytest", "python", "python3", "prawduct-hook",
    "wc", "find", "ls", "cat", "sed", "awk", "make", "npm", "node", "bash",
)

#: Sentence openers that mark a DESCRIPTIVE closing rather than an instruction.
#: Closed around the failure mode (a directive that trails off explaining
#: itself) rather than enumerating acceptable verbs — a whitelist of verbs goes
#: red on any correct rewording, which is how the previous version of this check
#: ended up documenting four spellings while testing one.
_DESCRIPTIVE_OPENERS = frozenset(
    """a an and but everything anything nothing five four three two one the this
    that these those there here it its they their his her your our so because
    which what when where while since although however""".split()
)

_CRITIC_SKILL = ROOT / "skills" / "critic" / "SKILL.md"


def _critic_bash_grants() -> list[str]:
    """Literal command prefixes the Critic skill's `allowed-tools` grants.

    `!Bash(...)` deny entries are excluded — skill-frontmatter deny is not
    reliably enforced (see `tests/test_critic_skill_metadata.py`), so treating
    one as a grant would be the wrong direction, and treating it as a *denial*
    would let the allow-list look narrower than it is. Neither: only the
    pure-allow entries define what the reviewer can actually run.
    """
    content = _CRITIC_SKILL.read_text(encoding="utf-8")
    m = re.search(r"^allowed-tools:\s*(.+)$", content, re.MULTILINE)
    assert m is not None, f"{_CRITIC_SKILL} has no `allowed-tools:` frontmatter"
    grants = re.findall(r"(?<!!)Bash\(([^)]+)\)", m.group(1))
    assert grants, "parsed no Bash grants — the frontmatter shape changed"
    return [g.split("*")[0].strip() for g in grants]


def _reviewer_can_run(command: str) -> bool:
    """True when `command` falls under some Critic Bash grant.

    Prefix match in both directions: the grant `git show ` covers the bare
    token `git show`, and it also covers `git show HEAD`.
    """
    return any(
        command.startswith(prefix) or prefix.startswith(command)
        for prefix in _critic_bash_grants()
    )


class TestResolutionIsAClaimDirective:
    """The directive delivered at `verify-resolutions` DISPATCH.

    Three properties, none of them "the right words are present":

    1. Its claims about the gate are TRUE — asserted against
       `coverage_algebra`, not against the sentence that makes them. A runtime
       message stating a false property of the gate is worse than silence.
    2. Every command it names is one the reviewer can actually run. Its reader
       is tool-restricted; advice it cannot follow is discovered mid-review,
       holding a claim it now has no way to check.
    3. It descends. An upleveled rule is durable because it is general and
       inert for the same reason — the reader agrees with it and writes the
       same unchecked disposition. The act, the instances, and the spend-it-here
       instruction are what convert agreement into a changed decision, so they
       are pinned as deliverables rather than as style.
    """

    def test_the_gate_claims_it_makes_are_true(self):
        """`fixed` and `waived` BOTH resolve; omission is the only fail-closed
        answer. Driven from the algebra so a third disposition, or a change to
        which ones resolve, fails here instead of shipping a message that sends
        reviewers to an escape hatch that does not exist."""
        from lib import coverage_algebra

        fact = {
            "id": "rev-x",
            "body": {"findings": [
                {"fid": "R-1", "severity": "blocking", "title": "t"}
            ]},
        }
        # The directive's core promise: no resolution fact → still blocking.
        assert [
            f["fid"] for f in coverage_algebra.unresolved_blocking(fact, set())
        ] == ["R-1"], (
            "the directive tells reviewers that leaving a finding out of "
            "`resolutions` keeps it blocking. It no longer does."
        )
        # And why omission is the ONLY fail-closed answer: every recognized
        # disposition clears it, so "waive it when unsure" would weaken the
        # very gate this text warns about.
        for disposition in sorted(coverage_algebra._RESOLVING_DISPOSITIONS):
            resolved = coverage_algebra.resolution_index([{
                "kind": "resolution",
                "body": {
                    "finding": {"review_id": "rev-x", "fid": "R-1"},
                    "disposition": disposition,
                },
            }])
            assert coverage_algebra.unresolved_blocking(fact, resolved) == [], (
                f"{disposition!r} no longer resolves — the directive names it "
                "as one of the two that lift a blocker"
            )
            assert f"`{disposition}`" in cc.RESOLUTION_IS_A_CLAIM_DIRECTIVE, (
                f"{disposition!r} resolves a blocking finding but the directive "
                "does not name it. A reviewer told only about `fixed` reads the "
                "unnamed one as the safe answer for a finding it could not check."
            )

    def test_names_no_command_the_reviewer_cannot_run(self):
        """The Critic's `allowed-tools` is pure-allow and grants no test runner
        (CRT-3X9D). "Run the suite" is therefore not advice — it is an
        instruction the reader must discover it cannot follow, mid-review.
        """
        tokens = set(re.findall(r"`([^`]+)`", cc.RESOLUTION_IS_A_CLAIM_DIRECTIVE))
        commands = {t for t in tokens if t.split()[0] in _COMMAND_HEADS}
        for command in sorted(commands):
            assert _reviewer_can_run(command), (
                f"the directive tells the reviewer to run {command!r}, which no "
                "Bash grant in skills/critic/SKILL.md covers. Name evidence the "
                "reader can actually produce, or widen the grant deliberately."
            )

    def test_the_command_check_would_catch_an_ungranted_command(self):
        """Negative control for the check above.

        Without this, `test_names_no_command_the_reviewer_cannot_run` passes
        just as happily when the token scan matches nothing at all — which is
        what a typo in `_COMMAND_HEADS`, or a directive rewritten to drop its
        backticks, would produce. Pin that the matcher discriminates.
        """
        assert not _reviewer_can_run("pytest -q")
        assert not _reviewer_can_run("grep -rn foo")  # the TOOL is granted; bash grep is not
        assert _reviewer_can_run("git show")
        assert _reviewer_can_run("git diff --stat")

    def test_the_directive_descends_rather_than_only_stating_a_rule(self):
        """Structure, not wording.

        An upleveled rule is agreed with and not applied unless it also carries
        the descent: the act to perform, and instances concrete enough to
        pattern-match against. That is a property of the text's SHAPE, and it
        is what this asserts.

        An earlier cut asserted four exact phrases — "surest about", "actually
        in front of you", "name the evidence you read". Those had no mechanism
        behind them; they froze wording chosen an hour earlier and would fail
        for every improvement to the sentence while passing for any defect that
        kept the words. `learnings.md` already carries the rule ("assert the
        PROPERTY, not one spelling of it"), and it did not fire — in the
        changeset whose thesis is that stored rules do not fire. Deleted rather
        than elaborated.
        """
        d = cc.RESOLUTION_IS_A_CLAIM_DIRECTIVE
        # An imperative: the reader is told to produce something, not to feel
        # something. Any of these verbs satisfies it; the point is that one is
        # present, not which.
        assert any(verb in d for verb in ("name ", "say ", "state ", "run ")), (
            "the directive states a rule but never tells the reader what to DO "
            "with a specific finding — agreement is not application"
        )
        # NOT asserting "it carries concrete instances." The draft of this test
        # tried `d.count(", and ") >= 2`, which is a conjunction count, not an
        # instance count — it passes for any prose with two `and`s and fails for
        # a rewrite that uses semicolons. Substituting a fragile proxy for a
        # property you cannot express is the same defect as pinning a spelling,
        # so the claim is left to review rather than faked in CI.
        #
        # It must point at the case in hand rather than the rule in
        # general. Detected as a second-person present-tense reference to the
        # reader's own situation, which is what distinguishes descent from
        # exhortation.
        assert "you" in d and ("this " in d or " in front of " in d), (
            "the directive no longer aims at the decision the reader is making "
            "right now, which is the whole difference between a rule that "
            "fires and one that is agreed with"
        )

    def test_a_class_finding_is_not_resolved_by_the_sites_it_named(self):
        """The clause that makes this directive the grading half of
        instance-vs-class, and the three parts that make it act.

        It replaced an instance-shaped version of itself — "a finding whose
        second site is in a file this delta does not touch" — which named a
        list of two where the property was meant, in a directive whose subject
        is dispositions made from memory. A reviewer holding a finding with
        five surviving members reads "second site", finds no second site, and
        writes `fixed`.

        Why the rule lands HERE rather than in a protocol file: this reviewer
        reads `goals-1-3.md` and these two directives, and nothing else.
        `review-cycle.md` — where fix-by-fudging's siblings are defined — is a
        file this mode's reviewer is forbidden to open, which that file itself
        records about its own workaround clause.
        """
        d = cc.RESOLUTION_IS_A_CLAIM_DIRECTIVE
        assert "CLASS" in d, (
            "the directive no longer names the class case, so the only "
            "resolution defect it warns about is a misread diff"
        )
        # The act: re-run the reason as a search. Without it the reviewer is
        # told a class exists and given no way to find its members.
        assert "search" in d, (
            "the directive names the class case but not the act that settles "
            "it — a reviewer cannot check membership by reading the delta"
        )
        # The withholding, which is the only part with teeth: an enumeration
        # offered as the whole fix is not a resolution.
        assert "not a resolution" in d, (
            "the directive no longer says an enumeration fails to resolve, so "
            "a list of names still reads as a fix and clears the blocker"
        )

    def test_the_directive_has_a_size_ceiling(self):
        """Pinned for the same reason its sibling is, and pinned now because
        this is the edit that spent it.

        Its sibling's ceiling docstring records that this directive is "the
        overflow route by default" — capped homes on either side, none here —
        and the instance-vs-class grading clause took that route on 2026-08-18
        (`goals-1-3.md` sat 2 tokens under its ceiling, `review-cycle.md` 1, and
        neither is read by this mode's reviewer anyway). Leaving the route
        unguarded after using it is how the next editor uses it silently.

        235 -> 280 on 2026-08-18: the class clause, replacing a two-item list
        with the property plus the act and the withholding. Measured with the
        estimator every budgeted file in this repo uses. Two numbers, two jobs:
        the pin fails on any drift and carries the new figure; the ceiling says
        how much drift is allowed before a clause has to move out.

        280 -> 243 on 2026-09-28: the closing "spend this on the finding you feel
        surest about" sentence was removed as coaching the reviewer does not need;
        the ceiling came down by the same amount.
        """
        tokens = int(len(cc.RESOLUTION_IS_A_CLAIM_DIRECTIVE.split()) * 1.3)

        assert tokens == 243, (
            f"RESOLUTION_IS_A_CLAIM_DIRECTIVE is ~{tokens} tokens; this pin "
            f"says 243. Update it to {tokens} and say in the docstring what paid "
            f"for the change — the ceiling below is not a budget to spend."
        )
        assert tokens < 365, (
            f"the directive is ~{tokens} tokens. It is delivered on every "
            f"verify dispatch, immediately before the reviewer writes the one "
            f"output that weakens a gate, and it competes with the review for "
            f"attention. Trim, or move a clause to the file that owns it."
        )

    def test_delivery_is_upstream_of_the_claim(self):
        """WHERE this prints is the chunk's substance, so it is pinned here.

        The reviewer writes its `resolutions` into the partial and only THEN
        is consolidation run — by the reviewing fork, or by the SubagentStop
        hook for a reviewer the fork handed the review to. Emitting there —
        beside `_BATCH_FIX_DIRECTIVE`, the obvious slot — would reach an agent
        that has already made the claim, or nobody, and would never reach the
        builder at all (the Critic skill is `context: fork`, and
        `goals-1-3.md`'s report-back enumerates findings and a summary, not
        consolidate's stdout).

        Asserted against the modules rather than the docstring: the dispatch
        renderer must carry it and `critic-begin` must print what it renders;
        `consolidate` must not.
        """
        _assert_rendered_at_dispatch("RESOLUTION_IS_A_CLAIM_DIRECTIVE")
        consolidate_src = (
            ROOT / "lib" / "critic_consolidate.py"
        ).read_text(encoding="utf-8")
        body = consolidate_src.split("def consolidate(", 1)
        assert len(body) == 2, "consolidate() not found — update this guard"
        assert "RESOLUTION_IS_A_CLAIM_DIRECTIVE" not in body[1], (
            "the directive is now also emitted from consolidate(), which runs "
            "AFTER the reviewer has written its resolutions. A directive there "
            "cannot change the claim it is about. Delete it, or move the "
            "delivery deliberately and rewrite this test's rationale."
        )


def _assert_rendered_at_dispatch(name: str) -> None:
    """The directive is rendered by `dispatch_directives`, which `begin_review`
    calls, and `critic-begin` prints every directive it was handed — dispatch
    is the only moment before the reviewer writes what the directive governs."""
    src = (ROOT / "lib" / "critic_consolidate.py").read_text(encoding="utf-8")
    renderer = src.split("def dispatch_directives(", 1)[1].split("\ndef ", 1)[0]
    assert name in renderer, f"the dispatch renderer no longer carries {name}"
    begin = src.split("def begin_review(", 1)[1].split("\ndef ", 1)[0]
    assert "dispatch_directives(" in begin, "begin_review no longer renders the directives"
    hook_src = HOOK.read_text(encoding="utf-8")
    begin_cmd = hook_src.split("def cmd_critic_begin(", 1)[1].split("\ndef ", 1)[0]
    assert 'result.get("directives")' in begin_cmd, (
        "critic-begin no longer prints the directives it was handed"
    )


class TestVerifyRatesBlockingOnlyDirective:
    """The severity narrowing delivered at `verify-resolutions` dispatch.

    Same three properties its sibling is held to — its claims about the gate
    are true, it names nothing the reader cannot do, and it descends — plus the
    one specific to a rule that REMOVES review output: the classes it exempts
    from the narrowing must actually still be blocking-rated in the protocol
    the reviewer reads. A narrowing whose carve-out has drifted out of
    `goals-1-3.md` silently demotes the thing it promised to keep.
    """

    def test_it_is_true_that_only_blocking_gates(self):
        """The narrowing's whole justification is that nothing which gated
        stops gating. Driven from the algebra: a warning and a note left in a
        fact must not appear in `unresolved_blocking`. If that ever changes,
        this directive is telling reviewers to drop findings a gate reads.
        """
        from lib import coverage_algebra

        fact = {
            "id": "rev-x",
            "body": {"findings": [
                {"fid": "R-1", "severity": "warning", "title": "w"},
                {"fid": "R-2", "severity": "note", "title": "n"},
                {"fid": "R-3", "severity": "blocking", "title": "b"},
            ]},
        }
        unresolved = [f["fid"] for f in coverage_algebra.unresolved_blocking(fact, set())]
        assert unresolved == ["R-3"], (
            "the directive tells reviewers that demoting a WARNING/NOTE to an "
            f"observation costs no gate. unresolved_blocking now returns "
            f"{unresolved} — a demoted finding would be a dropped gate input."
        )

    def test_the_carve_out_classes_the_protocol_rates_are_still_blocking(self):
        """Half the carve-out is a CITATION — these classes are BLOCKING in
        `goals-1-3.md` already, and the directive relies on that. If one is
        downgraded there, the directive's promise silently becomes false.

        Judged per CLAUSE, not per line. The first version asked only that some
        line containing `**BLOCKING**` also contained the anchor — and
        goals-1-3.md's security bullet carries five verdicts on one line (three
        BLOCKING, two WARNING), so downgrading `injection` to WARNING left the
        line matching and this test green. A drift detector with slack in it is
        indistinguishable from the drift it watches for.
        """
        goals = (ROOT / "skills" / "critic" / "goals-1-3.md").read_text(encoding="utf-8")
        # Split into severity-bearing clauses so a multi-verdict line cannot
        # lend its BLOCKING to a neighbour that was downgraded.
        clauses = [c for ln in goals.split("\n") for c in ln.split(";")]
        for promise, anchor in (
            ("weakened or deleted test", "assertions weakened"),
            ("dropped requirement", "explicitly descoped"),
            ("changed behavior with no test", "Changed/added behavior"),
            ("injection vectors", "injection"),
        ):
            carrying = [c for c in clauses if anchor in c]
            assert carrying, f"goals-1-3.md no longer mentions {anchor!r} at all"
            assert any("**BLOCKING**" in c for c in carrying), (
                f"goals-1-3.md no longer rates {anchor!r} BLOCKING in its own "
                f"clause, but VERIFY_RATES_BLOCKING_ONLY_DIRECTIVE relies on "
                f"{promise!r} already being blocking there. One of the two is "
                "now lying to a reviewer told to demote everything else."
            )

    def test_the_escalated_carve_out_classes_are_named_as_escalations(self):
        """The other half of the carve-out is an ESCALATION, and the reason this
        test exists is that the directive once claimed it was not.

        `goals-1-3.md` rates *auth/authz on new endpoints* and *known critical
        vulnerabilities* **WARNING**, and does not rate fix-by-fudging at all —
        its workaround leg was rated only in `review-cycle.md`, which a
        `verify-resolutions` reviewer is forbidden to open. The directive
        claiming these were "already BLOCKING-rated" handed the same reviewer
        two contradictory answers. So: the protocol's rating is pinned as
        WARNING (if it ever becomes BLOCKING, the escalation wording is stale
        and should be re-read), and the directive must carry the classes
        explicitly, since it is now their only rating in this mode.
        """
        goals = (ROOT / "skills" / "critic" / "goals-1-3.md").read_text(encoding="utf-8")
        d = cc.VERIFY_RATES_BLOCKING_ONLY_DIRECTIVE
        # Judged per CLAUSE, exactly like the sibling above — and for the same
        # reason, which this test reintroduced one method over while fixing it
        # there. `auth/authz` shares its line with four other verdicts, so a
        # line-level `"**WARNING**" in authz` is satisfied by the vulnerable-
        # dependency clause beside it: promote auth/authz to BLOCKING and this
        # stays green while the escalation wording it guards goes stale.
        authz = next(
            (c for ln in goals.split("\n") for c in ln.split(";") if "auth/authz" in c),
            None,
        )
        assert authz is not None and "**WARNING**" in authz, (
            "goals-1-3.md's auth/authz rating moved. The directive escalates it "
            "to BLOCKING for verify-resolutions and says so explicitly — re-read "
            "that wording against the new rating rather than updating this pin."
        )
        assert "fudging" not in goals, (
            "goals-1-3.md now rates fix-by-fudging. The directive carries that "
            "rating solely because the protocol did not — fold it in and drop "
            "the escalation clause."
        )
        for named in ("auth/authz", "fudging", "workaround"):
            assert named in d, (
                f"the directive no longer names {named!r}. It is the ONLY "
                "carrier rating that class for this mode; dropping it demotes "
                "the class to an observation by silence."
            )
        assert "whatever they are rated elsewhere" in d or "escalat" in d.lower(), (
            "the directive no longer marks the carve-out as an escalation, "
            "which is the claim that made it honest"
        )

    def test_names_no_command_the_reviewer_cannot_run(self):
        """Same grant check its sibling gets — the reader is tool-restricted,
        and advice it cannot follow is discovered mid-review.

        **Vacuous today, and deliberately kept.** This directive names no
        commands, so the loop body does not execute — which is worth stating
        rather than leaving for a reader to discover, because a silently vacuous
        test reads as coverage. It is a forward guard: the moment an edit adds a
        backticked command, the grant check starts biting. The assertion below
        is what keeps the test from being vacuous in BOTH directions — the
        backtick scan must still find the identifiers the rule depends on, so a
        rewrite that dropped its formatting could not slip past as "no commands
        named".
        """
        tokens = set(re.findall(r"`([^`]+)`", cc.VERIFY_RATES_BLOCKING_ONLY_DIRECTIVE))
        assert "findings" in tokens and "resolutions" in tokens, (
            "the backtick scan no longer finds the arrays this rule routes "
            "between — either the directive lost its formatting (making the "
            "command check below vacuous for the wrong reason) or it stopped "
            "naming where a demoted finding does and does not go"
        )
        commands = {t for t in tokens if t.split()[0] in _COMMAND_HEADS}
        for command in sorted(commands):
            assert _reviewer_can_run(command), (
                f"the directive tells the reviewer to run {command!r}, which no "
                "Bash grant in skills/critic/SKILL.md covers."
            )

    def test_blocking_is_defined_as_a_claim_about_the_tree(self):
        """BLOCKING must be stated as a SCHEDULING claim, not only a risk rating.

        Measured on `feat/gate-as-dispatcher` (2026-08-06): the same finding
        class was a WARNING in the cumulative (a stale registry row — dispositioned,
        no round) and BLOCKING in a verify pass (a registry row — a full round),
        decided by which mode noticed it rather than by its cost. The verify
        reviewer wrote both halves of the contradiction in one report — "it rides
        the commit already owed ... it does not need one of its own", then rated
        it BLOCKING, which by the gates' own semantics guarantees it gets one.
        It knew the schedule and had no severity to say it in.

        Pinned as STRUCTURE, like every sibling here: the directive must (a)
        define BLOCKING against whether the TREE may move rather than whether
        the fix is owed, and (b) distinguish the two on record-class gaps. The
        wording is free. This clause lives ONLY in this constant — not in
        `goals-1-3.md`, not in `review-cycle.md`, both of which sit against
        their token ceilings — so without a pin a prose-diet pass deletes the
        whole distinction with the suite green.
        """
        d = cc.VERIFY_RATES_BLOCKING_ONLY_DIRECTIVE

        assert "tree" in d.lower(), (
            "the directive no longer defines BLOCKING against the TREE. Without "
            "that anchor 'blocking' collapses back to 'important', which is what "
            "made a one-row doc gap cost a full review round"
        )
        # The distinction itself: something is owed AND the tree is still fine.
        assert "owed" in d.lower(), (
            "the directive no longer separates 'the tree must not move' from "
            "'this fix is owed' — the two coming apart is the entire point"
        )
        # The class the distinction exists for, and its escape. `"record"` alone
        # would be worthless here: the constant already says "record-lint",
        # "recorded here" and "the record demands" elsewhere, so a bare
        # substring passes on pre-existing text and guards nothing while its
        # failure message claims otherwise. Pin the compound.
        assert "record gap" in d.lower(), (
            "the directive no longer names RECORD GAPS as the class the "
            "distinction exists for, so a reviewer holding a registry row is "
            "back to choosing between forcing a round and saying nothing"
        )
        assert "ride" in d.lower(), (
            "the directive no longer offers the ride-along route for a demoted "
            "record gap"
        )
        # A demotion with no destination is a drop. The route only works if the
        # reviewer is told WHERE the builder must write it — deleting just this
        # parenthetical would leave the clause reading fine and silently turn
        # every demoted record gap into lost work.
        assert ".handoff-notes.md" in d, (
            "the ride-along route no longer names where the builder must write "
            "the demoted gap. Without a destination the demotion is a drop, "
            "which is the one way this rule could lose something real"
        )
        # The exemption must survive too, or the distinction silently weakens
        # the five classes that mean the tree is ALREADY wrong.
        assert "exempt" in d.lower() or "already wrong" in d.lower(), (
            "the record-gap carve-out no longer states that the five BLOCKING "
            "classes are exempt — as written it could be read as licensing a "
            "demotion of a weakened test or an untested behavior change"
        )
        # And the close case, or the escape becomes a permanent deferral: a
        # chunk with no further commit has nothing for the gap to ride.
        assert "clos" in d.lower(), (
            "the directive no longer says a record gap blocks a chunk CLOSE. "
            "Without it the ride-along route has no terminator and a registry "
            "row can be deferred forever by a chunk that never commits again"
        )

    def test_the_directive_has_a_size_ceiling(self):
        """Its two alternative homes are capped and it is not, which makes it
        the overflow route by default — the clause added on 2026-08-06 went here
        precisely because `goals-1-3.md` and `review-cycle.md` sat 2 and 4 tokens
        under their ceilings.

        A dispatch directive is read by a model on every verify pass, so it
        competes with the review itself for attention; unbounded growth here is
        the same defect as unbounded growth there, minus the test that catches
        it.

        Measured in TOKENS with the same estimator every budgeted file in this
        repo uses, and with the current reading pinned — a ceiling alone lets
        growth accrete silently inside the headroom, which is the failure the
        `LAST_MEASURED_TOKENS` convention exists to prevent. Two numbers, two
        jobs: the pin fails on any drift and carries the new figure; the ceiling
        says how much drift is allowed before a clause has to move out.

        The raise from 707 was DECLARED rather than paid for by a trim, per the
        rule that a ceiling forces a decision and trimming spends whichever
        clause is least defended. It bought the second destination: observations
        now go into the partial's `observations` array as well as the report, so
        the builder can ACCEPT one on the record instead of fixing it to leave a
        trace. The text has to name the array, its entry shape, and the refusal
        of a `blocking` entry — a shape a reviewer must transcribe cannot be
        left to inference.

        770 -> 843 on 2026-09-17 (review-stages Chunk 02): the directive is
        re-keyed on the inner BLOCKING set the stage norm states (it used to
        say "everything the protocol rates BLOCKING stays BLOCKING, no list to
        check" — a second bar against the norm's exact set, caught by this
        chunk's own review). PAID FOR by the two "no list" clauses it replaced;
        the set sentence itself is the norm's, stated once here so the four
        carriers can be pinned identical (`TestInnerBlockingSetIsOneSentence`).

        843 -> 809 on 2026-09-28: the closing "apply all of this to the one you
        are surest deserves a WARNING" sentence was removed as coaching, and the
        record-gap sentence it followed became the imperative close. The
        ceiling came down by the same amount.

        809 -> 811 on 2026-10-13 (empty-verify-rounds), DECLARED: an
        observation now judges a NAMED fix and carries `about`, and the list
        inviting naming/prose/test-shape notes is gone. Those notes were the
        treadmill: fixing one bought the next verify round. Paid by cutting
        "the builder still reads your observations", which the scoping made
        false.

        811 -> 807: "record-lint entries included" went, because no reviewer
        rates a record-lint result any more — consolidation records each. The
        ceiling came down by the same amount.

        807 -> 806 on 2026-12-15 (review-gates-repeat-rounds, #1355): "the
        boundary review re-reads this delta at full severity" became false when
        a boundary repeat started asking only BLOCKING of a file it had read,
        and its replacement says the boundary reads unread files in full. The
        set now renders from `cc.INNER_BLOCKING_SET`, word for word.
        """
        tokens = int(len(cc.VERIFY_RATES_BLOCKING_ONLY_DIRECTIVE.split()) * 1.3)

        assert tokens == 806, (
            f"VERIFY_RATES_BLOCKING_ONLY_DIRECTIVE is ~{tokens} tokens; this pin "
            f"says 806. Update it to {tokens} and say in the docstring what paid "
            f"for the change — the ceiling below is not a budget to spend."
        )
        assert tokens < 861, (
            f"the directive is ~{tokens} tokens. It is delivered on every verify "
            f"dispatch and competes with the review for attention. Trim, or move "
            f"a clause to the protocol file that owns it."
        )

    def test_it_descends_rather_than_only_stating_a_rule(self):
        """Structure, not wording — the same property its sibling is held to,
        and for the same measured reason: a reviewer agrees that re-reviews
        should not manufacture work and then records the WARNING in front of
        it, because nothing made it recognize THIS finding as the instance.

        This check was once itself the defect it screens for. Its
        verb tuple was `("goes ", "report", "rate ", "spend ", "Spend ")`:
        `"report"` matched the NOUN in "in your report", `"rate "` never matched
        the capitalized "Rate these", and `"spend "`/`"Spend "` were leftovers
        from a draft wording — so a test claiming to detect an imperative was
        satisfied by descriptive text. Imperatives are capitalized sentence
        openers here, which is what makes them matchable without pinning a
        spelling.

        The second cut replaced that tuple with `("Rate ", "Apply ", "Report ",
        "Say ")` and only `"Apply "` ever matched — a whitelist that documents
        four spellings while checking one, and that goes spuriously red the
        first time someone rewords to a correct imperative outside it. So the
        check is derived from the directive's LAST sentence instead: the closing
        move is where the rule is handed to the reader, and the failure mode is
        an opener that describes ("The demotion is not politeness…") rather than
        instructs. The exclusion list is closed around that failure mode; the
        set of acceptable verbs stays open.
        """
        d = cc.VERIFY_RATES_BLOCKING_ONLY_DIRECTIVE
        last = [s for s in re.split(r"(?<=[.!?])\s+", d.strip()) if s][-1]
        opener = last.split()[0].strip("*_`,:").lower()
        assert opener not in _DESCRIPTIVE_OPENERS and last[0].isupper(), (
            f"the directive's closing sentence opens with {opener!r} — it "
            "describes the rule instead of telling the reader what to DO with "
            "the finding in front of it, and agreement is not application"
        )
        assert "you" in last, (
            "the closing sentence no longer addresses the reader, so nothing "
            "connects the rule to the finding being rated right now"
        )
        assert "you" in d and ("this " in d or "the one you" in d), (
            "the directive no longer aims at the decision the reader is making "
            "right now"
        )
        # The demotion has a destination, and it is STRUCTURAL. "In prose" was
        # not enough: goals-1-3.md's report contract enumerates findings and a
        # summary with no slot for anything else, so a pass that demoted three
        # observations was instructed to report "No issues found" — the exact
        # silence the cost analysis assumes will not happen.
        assert "### Observations" in d, (
            "the directive no longer names a structural destination for demoted "
            "findings. The report contract has no slot for them otherwise, so "
            "they vanish — and the whole cost-bound rests on the builder "
            "reading them."
        )
        # The count reaches the BUILDER, in the report it is already reading.
        # It is no longer the only signal that the narrowing fired — the
        # `observations` array below makes that a query over the store — but
        # the two serve different readers at different moments, so the report
        # count is not redundant with the record.
        assert "how many" in d, (
            "the directive no longer asks for a demotion count in the report. "
            "The array records it, but the builder decides what to do while "
            "reading the report, not while reading the store."
        )
        # The RECORD destination: without the array an observation has no id,
        # and the only ways to discharge one are to fix it (buying a round) or
        # to say nothing (losing the reasoning).
        assert "`observations` array" in d, (
            "the directive no longer names the partial's `observations` array. "
            "Nothing else tells the reviewer to emit them structurally, so no "
            "observation ever reaches the fact body and none can be accepted."
        )

    def test_delivery_is_upstream_of_the_rating(self):
        """WHERE this prints is its substance: the reviewer must meet it before
        it assigns a severity, not after. Consolidation runs AFTER the reviewer
        writes its findings — emitting there would reach an agent that has
        already rated everything, or nobody.
        """
        _assert_rendered_at_dispatch("VERIFY_RATES_BLOCKING_ONLY_DIRECTIVE")
        consolidate_src = (
            ROOT / "lib" / "critic_consolidate.py"
        ).read_text(encoding="utf-8")
        body = consolidate_src.split("def consolidate(", 1)
        assert len(body) == 2, "consolidate() not found — update this guard"
        assert "VERIFY_RATES_BLOCKING_ONLY_DIRECTIVE" not in body[1], (
            "the narrowing is now also emitted from consolidate(), which runs "
            "AFTER the reviewer has written its findings."
        )

    def test_the_protocol_carries_it_before_any_severity_is_assigned(self):
        """The reader-modeling guardrail, and the reason the rule is NOT in
        `goals-1-3.md`'s `## Severity` section.

        Severity sits below all three goal sections, so a reviewer walking Goal
        1 → Goal 2 → Goal 3 has already assigned every WARNING by the time it
        arrives — presence would be real and effect zero. This repo has shipped
        that exact defect once already: `SKILL.md`'s header said to read
        `review-protocol.md` "first" 26 lines above the routing that said
        otherwise, and six guardrails measuring the artifact all stayed green.
        Ordering beats presence, so ordering is what this asserts.
        """
        goals = (ROOT / "skills" / "critic" / "goals-1-3.md").read_text(encoding="utf-8")
        assert "verify-resolutions" in goals
        rule_at = goals.find("only **BLOCKING** is a finding")
        assert rule_at != -1, (
            "goals-1-3.md no longer states the narrowing. The dispatch "
            "directive is a transient channel; this file is the reviewer's "
            "durable protocol and must carry the rule too."
        )
        first_goal_at = goals.index("## 1. Nothing Is Broken")
        assert rule_at < first_goal_at, (
            "the narrowing moved below the first goal section. A reviewer "
            "assigns severities as it reads the goals, so a rule stated after "
            "them is read after the decisions it governs — present, and inert."
        )


# ---------------------------------------------------------------------------
# Unit: pending_state
# ---------------------------------------------------------------------------


class TestPendingState:
    def test_no_manifest_is_none(self, tmp_path):
        (tmp_path / ".prawduct").mkdir()
        assert cc.pending_state(tmp_path / ".prawduct") == ("none", [])

    def test_incomplete_names_missing_roles(self, tmp_path):
        repo = tmp_path
        (repo / ".prawduct").mkdir()
        _write_manifest(repo, "abc")
        _write_partial(repo, "correctness", "abc")
        state, missing = cc.pending_state(repo / ".prawduct")
        assert state == "incomplete"
        assert set(missing) == {"design", "sustainability"}

    def test_complete_when_all_partial_files_present(self, tmp_path):
        repo = tmp_path
        (repo / ".prawduct").mkdir()
        _write_manifest(repo, "abc")
        _full_roster_partials(repo, "abc")
        assert cc.pending_state(repo / ".prawduct") == ("complete", [])

    def test_corrupt_manifest_is_unreadable(self, tmp_path):
        repo = tmp_path
        (repo / ".prawduct").mkdir()
        _partials_dir(repo)
        (repo / PARTIALS_REL / "manifest.json").write_text("{not json")
        assert cc.pending_state(repo / ".prawduct") == ("unreadable", [])

    def test_stale_schema_dispatch_is_not_wedged(self, tmp_path):
        """#676's premise, tested rather than believed.

        The source report said a pre-3.3.4 manifest "wedged all dispatch". It
        does not, and the fix shipped here is a message fix precisely BECAUSE
        this holds: `begin_review`'s in-flight guard fires on `active` or
        `"complete"`, and a stale-schema manifest is neither. If this ever goes
        red, the defect is a real wedge and the message work is the wrong
        repair."""
        repo = tmp_path
        (repo / ".prawduct").mkdir()
        _partials_dir(repo)
        (repo / PARTIALS_REL / "manifest.json").write_text(json.dumps(_V2_MANIFEST))
        state, _missing = cc.pending_state(repo / ".prawduct")
        assert state == "unreadable"
        assert state != "complete", "would trip begin_review's in-flight guard"

    def test_stale_schema_manifest_is_also_unreadable(self, tmp_path):
        """The COLLAPSE is deliberate and must not regress (#676).

        Corrupt and stale-schema are one answer to "can this be consolidated",
        and four callers branch on that answer. Splitting this vocabulary to fix
        a message would have made them all handle a case that changes none of
        their decisions — the distinction belongs to `manifest_condition`, which
        the message surfaces read, and this pins that `pending_state` stays out
        of it."""
        repo = tmp_path
        (repo / ".prawduct").mkdir()
        _partials_dir(repo)
        (repo / PARTIALS_REL / "manifest.json").write_text(json.dumps(_V2_MANIFEST))
        assert cc.pending_state(repo / ".prawduct") == ("unreadable", [])


# ---------------------------------------------------------------------------
# Unit: manifest_condition + what each condition is TOLD to an operator (#676)
#
# The defect these pin is not a crash and not a wrong decision — every decision
# was already right. It is that two surfaces described one disk differently and
# the more dangerous one described it falsely, telling an operator to discard
# reviewer output that the mechanism beside it deliberately archives. So these
# assert SENTENCES, and each names the false clause it exists to keep out.
# ---------------------------------------------------------------------------


def _plant(prawduct: Path, text: str) -> Path:
    (prawduct / ".critic-partials").mkdir(parents=True, exist_ok=True)
    (prawduct / ".critic-partials" / "manifest.json").write_text(text)
    return prawduct


class TestManifestCondition:
    def test_absent(self, tmp_path):
        (tmp_path / ".prawduct").mkdir()
        condition, detail, manifest = cc.manifest_condition(tmp_path / ".prawduct")
        assert condition == cc.MANIFEST_ABSENT
        assert (detail, manifest) == ("", None)

    def test_corrupt_carries_the_parse_reason(self, tmp_path):
        (tmp_path / ".prawduct").mkdir()
        condition, detail, manifest = cc.manifest_condition(_plant(tmp_path / ".prawduct", "{not json"))
        assert condition == cc.MANIFEST_CORRUPT
        assert detail, "the parse error is the whole diagnostic — dropping it re-hides the cause"
        assert manifest is None

    def test_stale_schema_carries_the_reason_and_the_record(self, tmp_path):
        (tmp_path / ".prawduct").mkdir()
        condition, detail, manifest = cc.manifest_condition(
            _plant(tmp_path / ".prawduct", json.dumps(_V2_MANIFEST))
        )
        assert condition == cc.MANIFEST_STALE_SCHEMA
        assert detail
        # The parsed record comes back so a caller can say what the stale
        # manifest still knows — which is the fact that decides whether the
        # partials beside it are worth restoring.
        assert manifest["commit_reviewed"] == "abc"

    def test_valid(self, tmp_path):
        repo = tmp_path
        (repo / ".prawduct").mkdir()
        _write_manifest(repo, "abc")
        condition, detail, manifest = cc.manifest_condition(repo / ".prawduct")
        assert (condition, detail) == (cc.MANIFEST_VALID, "")
        assert manifest["id"] == FAKE_REVIEW_ID


class TestPendingRosterReadingNamesTheRealCondition:
    def _reading(self, tmp_path, text=None):
        (tmp_path / ".prawduct").mkdir(parents=True)
        if text is not None:
            _plant(tmp_path / ".prawduct", text)
        return cc.pending_roster_reading(tmp_path / ".prawduct")

    def test_stale_schema_does_not_claim_the_manifest_is_unreadable(self, tmp_path):
        """The three false clauses, pinned out one at a time.

        A v2 manifest IS readable and DID record what it was reviewing."""
        state, reading = self._reading(tmp_path, json.dumps(_V2_MANIFEST))
        assert state == "unreadable"  # the DECISION is unchanged
        assert "no readable dispatch manifest" not in reading
        assert "never recorded what it was reviewing" not in reading
        assert "Nothing here is worth keeping" not in reading
        # ...and says the true thing instead, including what it still knows.
        assert "OLDER PRAWDUCT" in reading
        assert "abc" in reading, "what it recorded is what the reading exists to surface"
        # The keep/discard verdict is deliberately NOT here: it is computed from
        # the partials on disk, which this reading cannot see. See
        # TestNoSurfacePairsPreservationWithDiscard.
        assert "worth keeping" not in reading

    def test_corrupt_says_corrupt_not_stale(self, tmp_path):
        state, reading = self._reading(tmp_path, "{not json")
        assert state == "unreadable"
        assert "not valid JSON" in reading
        assert "OLDER PRAWDUCT" not in reading, "an interrupted write is not a version skew"

    def test_absent_says_absent(self, tmp_path):
        """The harsh verdict moved to `anything_worth_keeping`, which computes
        it from the disk rather than inferring it from the manifest — an absent
        manifest beside ORPHANED partials is a real state, and a reading that
        pre-judged it would contradict the verdict composed beneath it."""
        state, reading = self._reading(tmp_path)
        assert state == "none"
        assert "no dispatch manifest at all" in reading
        assert "worth keeping" not in reading

    def test_the_three_readings_are_mutually_distinguishable(self, tmp_path):
        """The point of the change is that an operator can tell which disk they
        have. Identical-looking readings would satisfy every assertion above
        while restoring the defect."""
        readings = {
            name: self._reading(tmp_path / name, text)[1]
            for name, text in (
                ("absent", None),
                ("corrupt", "{not json"),
                ("stale", json.dumps(_V2_MANIFEST)),
            )
        }
        assert len(set(readings.values())) == 3, readings

    def test_every_reading_is_indented_two_spaces(self, tmp_path):
        """The shared formatting contract the docstring states — every caller
        composes these into an already-indented block."""
        for idx, text in enumerate((None, "{not json", json.dumps(_V2_MANIFEST))):
            _, reading = self._reading(tmp_path / f"case{idx}", text)
            assert reading.endswith("\n")
            for line in reading.splitlines():
                assert line.startswith("  "), f"{line!r} in {reading!r}"


class TestActiveDispatchRefusalDescribesTheDisk:
    def test_refusal_carries_the_stale_schema_reading(self, tmp_path):
        """`critic-begin`'s refusal is the surface #676 was filed against —
        the reading has to reach it, not just exist."""
        (tmp_path / ".prawduct").mkdir()
        _plant(tmp_path / ".prawduct", json.dumps(_V2_MANIFEST))
        message = cc.active_dispatch_refusal(tmp_path / ".prawduct", 120.0, True)
        assert "OLDER PRAWDUCT" in message
        assert "no readable dispatch manifest" not in message
        # The recovery was already named and stays named — #676's third
        # acceptance criterion is about the DIAGNOSIS, not the remedy.
        assert "prawduct-hook critic-end" in message


class TestAnythingWorthKeeping:
    """The keep-or-discard VERDICT has one home (#676 follow-up).

    Routing the *reading* through one place did not route this: two of five
    surfaces kept a locally-authored tail, so a stale-schema manifest printed
    "any partials beside it are real reviewer output" and then, four lines
    later, "Nothing here is worth keeping" — one message, both verdicts,
    discard last.
    """

    def _verdict(self, tmp_path, text=None, partials=0):
        pd = tmp_path / ".prawduct"
        (pd / ".critic-partials").mkdir(parents=True)
        if text is not None:
            _plant(pd, text)
        for i in range(partials):
            (pd / ".critic-partials" / f"role{i}.rev-x.json").write_text("{}")
        return cc.anything_worth_keeping(pd)

    def test_a_lone_stale_manifest_has_nothing_to_keep(self, tmp_path):
        """The disk an unconditional preservation clause gets wrong: a
        stale-schema manifest sitting alone promises a `critic-restore` handle
        with nothing behind it, and the operator goes looking for an empty
        archive."""
        keep, clause = self._verdict(tmp_path, json.dumps(_V2_MANIFEST), partials=0)
        assert keep is False
        assert "nothing here is worth keeping" in clause.lower()
        assert "critic-restore" not in clause

    def test_a_stale_manifest_with_partials_is_worth_keeping(self, tmp_path):
        keep, clause = self._verdict(tmp_path, json.dumps(_V2_MANIFEST), partials=2)
        assert keep is True
        assert "2 reviewer partial(s)" in clause
        assert "critic-restore" in clause

    def test_absent_manifest_with_partials_is_still_worth_keeping(self, tmp_path):
        """The verdict keys on reviewer output, not on the manifest: orphaned
        partials are real output whether or not anything describes them."""
        keep, clause = self._verdict(tmp_path, None, partials=1)
        assert keep is True

    def test_a_valid_manifest_is_worth_keeping_before_any_reviewer_reports(self, tmp_path):
        """"Is there reviewer output" and "is there a review here" are different
        questions, and only the second licenses a discard.

        An earlier cut counted partials alone, so a live review with an
        incomplete roster answered "nothing is worth keeping" — and
        `_forced_live_sweep_notice` dropped its `critic-restore` instruction
        entirely, which `test_forcing_a_sweep_names_a_recovery_that_can_actually
        _be_run` caught. Reviewers may still be writing; the manifest records
        what is under review; `critic-restore` restores the directory including
        it."""
        pd = tmp_path / ".prawduct"
        (pd / ".critic-partials").mkdir(parents=True)
        _write_manifest(tmp_path, "abc")
        keep, clause = cc.anything_worth_keeping(pd)
        assert keep is True
        assert "dispatched review is here" in clause
        assert "not reported yet" in clause

    def test_a_valid_manifest_with_partials_names_the_count(self, tmp_path):
        """The fourth branch, and the only one no assertion reached — a
        mutation putting a discard tail on this disk shipped green. It is the
        ORDINARY `--force` case: `critic-begin` dispatched, some reviewers have
        reported, and the operator sweeps the marker anyway."""
        pd = tmp_path / ".prawduct"
        (pd / ".critic-partials").mkdir(parents=True)
        _write_manifest(tmp_path, "abc")
        (pd / ".critic-partials" / "correctness.rev-x.json").write_text("{}")
        keep, clause = cc.anything_worth_keeping(pd)
        assert keep is True
        assert "1 reviewer partial(s)" in clause
        assert "nothing here is worth keeping" not in clause.lower()

    def test_orphaned_partials_with_no_manifest_are_named_as_orphaned(self, tmp_path):
        keep, clause = self._verdict(tmp_path, None, partials=1)
        assert keep is True
        assert "orphaned" in clause

    def test_the_manifest_itself_is_not_counted_as_reviewer_output(self, tmp_path):
        keep, _clause = self._verdict(tmp_path, json.dumps(_V2_MANIFEST), partials=0)
        assert keep is False, "manifest.json is not a partial"


def _load_hook():
    """The hook script, in-process. Same idiom as
    `test_critic_session_guard.py` — the boundary notices are plain functions
    and composing them is the only way to assert what an operator actually
    reads; a subprocess would give the CLI's output, not these."""
    import importlib.machinery  # noqa: PLC0415 — the extensionless hook script
    import importlib.util  # noqa: PLC0415

    loader = importlib.machinery.SourceFileLoader(
        "prawduct_hook_for_notice_composition",
        str(Path(__file__).resolve().parent.parent / "plugin" / "bin" / "prawduct-hook"),
    )
    spec = importlib.util.spec_from_loader(loader.name, loader)
    hook = importlib.util.module_from_spec(spec)
    loader.exec_module(hook)
    return hook


def _payload_for(text):
    """The `text` parametrisation's disks. "VALID" is the fourth verdict branch —
    a dispatched review whose manifest is current — and it was missing while the
    other three (absent, corrupt, stale-schema) were covered, so no composed
    message was ever graded on the ordinary `--force` disk."""
    if text == "V2":
        return json.dumps(_V2_MANIFEST)
    if text == "VALID":
        return json.dumps(_manifest_dict())
    return text


class TestNoSurfacePairsPreservationWithDiscard:
    """The shared verdict as a property rather than string assertions: compose
    the operator-facing messages under every manifest condition and assert none
    says both things at once.

    **Three of the four production verdict-bearing notices**, named rather than
    rounded up to "every surface"; `reading+verdict` below is this test's own
    direct call, not a fourth. All four now reach the verdict through
    `prawduct-hook`'s `_keep_verdict` rather than each guarding the call
    itself — deliberately no line numbers here, since they renumber and the
    function name does not. The remaining production site is `cmd_stop`'s,
    reachable only through the CLI, and it is pinned in
    `test_stop_abandoned_critic.py::test_the_stop_blocker_carries_the_shared_keep_verdict`.
    An earlier docstring here did say "every surface" while composing a set
    disjoint from the one the finding named, which is how a pin comes to read as
    coverage it does not have.

    **It must compose the surfaces the defect was actually about.** This class
    once composed three LIB surfaces and neither of the two hook boundary
    notices that carried the contradiction — while its own docstring claimed
    "every surface". A pin that names a class and covers a disjoint set is
    worse than none: it reads
    as coverage. The hook notices are loaded in-process below so the assertion
    runs over the bytes an operator reads.
    """

    _DISCARD = (
        "nothing here is worth keeping",
        "nothing recoverable was attached",
        "no reviewer output is on disk",
    )
    _PRESERVE = (
        "critic-restore",
        "are real output",
        "archives them rather than",
        "reviewer partial(s) are on disk",
    )

    #: The surfaces that report a keep/discard verdict about the CURRENT disk.
    #: The two refusals are composed above for the contradiction check but are
    #: not verdict-bearing — they describe what a dispatch WOULD do.
    _VERDICT_BEARING = (
        "reading+verdict", "boundary_retained", "boundary_swept", "forced_live_sweep",
    )

    #: On a VALID manifest the two boundary notices answer with a state-specific
    #: remedy — consolidate it, or wait for the missing reviewers — and return
    #: before any verdict clause. That is the design, not a gap: the verdict
    #: answers "is there output worth keeping", which is not the question a
    #: reader of "this review needs consolidating" is asking. So the valid disk
    #: grades the two surfaces that DO reach the tail, rather than asserting a
    #: universal that would have to be weakened to hold.
    _VERDICT_BEARING_ON_A_VALID_MANIFEST = ("reading+verdict", "forced_live_sweep")

    def _compose(self, tmp_path, text, partials):
        pd = tmp_path / ".prawduct"
        (pd / ".critic-partials").mkdir(parents=True)
        if text is not None:
            _plant(pd, text)
        for i in range(partials):
            (pd / ".critic-partials" / f"role{i}.rev-x.json").write_text("{}")
        _state, reading = cc.pending_roster_reading(pd)
        _keep, verdict = cc.anything_worth_keeping(pd)
        hook = _load_hook()
        from lib import critic_marker as marker  # noqa: PLC0415 — the sweep outcome vocabulary
        return {
            "reading+verdict": reading + verdict,
            "dispatch_refusal": cc.active_dispatch_refusal(pd, 60.0, True),
            "restore_refusal": cc.restore_refusal(pd, ["correctness.x.json"], False),
            # The two hook notices that carried the contradiction.
            "boundary_retained": hook._boundary_retained_marker_notice(
                pd, marker.SWEEP_RETAINED_LIVE
            ),
            "boundary_swept": hook._boundary_swept_marker_notice(pd),
            "forced_live_sweep": hook._forced_live_sweep_notice(pd, 60.0),
        }

    @pytest.mark.parametrize("partials", [0, 2])
    @pytest.mark.parametrize("text", [None, "{not json", "V2", "VALID"])
    def test_no_composed_message_contradicts_itself(self, tmp_path, text, partials):
        payload = _payload_for(text)
        root = tmp_path / f"contra-{text}-{partials}"
        for name, message in self._compose(root, payload, partials).items():
            low = message.lower()
            says_discard = any(d in low for d in self._DISCARD)
            says_preserve = any(p in low for p in self._PRESERVE)
            assert not (says_discard and says_preserve), (
                f"{name} says BOTH under text={text!r} partials={partials}:\n{message}"
            )

    @pytest.mark.parametrize("partials", [0, 2])
    @pytest.mark.parametrize("text", [None, "{not json", "V2", "VALID"])
    def test_every_verdict_matches_the_disk(self, tmp_path, text, partials):
        """The property that actually has teeth, and the reason the sibling
        above does not carry this alone.

        Once the readings stopped making keep/discard claims, "says both" became
        unreachable at the two hook notices — so a mutation putting the
        hardcoded "Nothing recoverable was attached" back into
        `_boundary_swept_marker_notice` passed the contradiction test cleanly.
        A pin that cannot fail is decoration. The real requirement was never
        internal consistency: it is that the verdict match the DISK. Reviewer
        output present => no message may tell the operator to discard; none
        present => no message may promise a `critic-restore` handle for an
        archive that will be empty.
        """
        payload = _payload_for(text)
        root = tmp_path / f"disk-{text}-{partials}"
        pd = root / ".prawduct"
        composed = self._compose(root, payload, partials)

        # Exact clause, not a keyword sweep. A keyword list flagged
        # `active_dispatch_refusal` for naming `critic-restore` inside a
        # HYPOTHETICAL ("dispatching now would … until someone ran
        # `critic-restore` on it by name"), which is not a claim about this
        # disk at all — the crude version was finding its own noise.
        _keep, right = cc.anything_worth_keeping(pd)
        for i in range(partials):
            (pd / ".critic-partials" / f"role{i}.rev-x.json").unlink()
        if not partials:
            (pd / ".critic-partials" / "spare.rev-x.json").write_text("{}")
        _other, wrong = cc.anything_worth_keeping(pd)
        assert right != wrong, "fixture guard: the two disks must differ"

        bearing = (self._VERDICT_BEARING_ON_A_VALID_MANIFEST if text == "VALID"
                   else self._VERDICT_BEARING)
        for name in bearing:
            message = composed[name]
            assert right in message, (
                f"{name} does not carry the verdict for its disk "
                f"(text={text!r} partials={partials}). Expected:\n{right}\nGot:\n{message}"
            )
            assert wrong not in message, (
                f"{name} carries the verdict for the OPPOSITE disk "
                f"(text={text!r} partials={partials}):\n{message}"
            )


class TestTheReviewIdReadIsSharedToo:
    """The id read, built as a class rather than closed at the site that
    happened to hurt. Three notices hand-read the manifest for its `id`:
    one tracebacked on an undecodable manifest; the other two swallowed it, and
    one of those ran the read first inside the same `except` — a latent ordering
    hazard no disk could actually show (mutation-checked; `state` there only
    selects a branch a valid manifest is a precondition for), which is why
    nothing below pretends to pin it."""

    def test_a_stale_schema_record_still_lends_its_id(self, tmp_path):
        pd = tmp_path / ".prawduct"
        (pd / ".critic-partials").mkdir(parents=True)
        stale = _manifest_dict()
        stale.pop("rendezvous")
        _plant(pd, json.dumps(stale))
        assert cc.manifest_condition(pd)[0] == cc.MANIFEST_STALE_SCHEMA
        assert cc.manifest_review_id(pd) == stale["id"]

    @pytest.mark.parametrize("disk", ["absent", "corrupt", "undecodable", "no-id"])
    def test_no_disk_makes_the_read_raise(self, tmp_path, disk):
        """The property the three `except` clauses were standing in for — and
        `undecodable` is the member that used to escape as a traceback."""
        pd = tmp_path / f"d-{disk}" / ".prawduct"
        (pd / ".critic-partials").mkdir(parents=True)
        mpath = pd / ".critic-partials" / "manifest.json"
        if disk == "corrupt":
            mpath.write_text("{not json")
        elif disk == "undecodable":
            mpath.write_bytes(b"\xff\xfe\x00binary")
        elif disk == "no-id":
            without_id = _manifest_dict()
            without_id.pop("id")
            mpath.write_text(json.dumps(without_id))
        assert cc.manifest_review_id(pd) == cc.MANIFEST_ID_UNAVAILABLE

    def test_the_hook_sides_excuse_names_no_channel_it_cannot_verify(self, monkeypatch, tmp_path):
        """Two excuses, deliberately: "no usable manifest" is the lib's answer
        about a disk, and the hook's is for having failed to ask at all. But the
        hook's `except` spans the lazy import AND the classify call, so a
        sentence blaming the plugin install would be a guess wearing a fact's
        clothes on the disk where the classifier itself raised. It says what it
        knows — the id could not be read here — and nothing about why."""
        hook = _load_hook()

        def _boom():
            raise RuntimeError("plugin root moved")

        monkeypatch.setattr(hook, "_critic_consolidate", _boom)
        excuse = hook._review_id_for_notice(tmp_path / ".prawduct")
        assert excuse != cc.MANIFEST_ID_UNAVAILABLE
        assert "could not be read" in excuse
        for channel in ("lib", "plugin", "import", "load"):
            assert channel not in excuse.lower(), (
                f"names {channel!r}, which this `except` cannot isolate: {excuse}"
            )
        assert hook._is_usable_review_id(excuse) is False

    def test_the_hooks_unknown_default_is_the_modules_word(self):
        """`cmd_stop` falls back to the literal `"unknown"` where the module it
        would ask is what failed. Inert while they agree — this is what keeps
        them agreeing."""
        hook_src = (
            Path(__file__).resolve().parent.parent / "plugin" / "bin" / "prawduct-hook"
        ).read_text()
        assert f'getattr(_cc, "MANIFEST_UNKNOWN", "{cc.MANIFEST_UNKNOWN}")' in hook_src


class TestTheDegradedVerdictIsSharedToo:
    """The verdict clause has one home; so does what it says when the lib that
    owns it cannot be reached. Each of the four notices used to carry its own
    copy of the guard AND of the degraded wording, in the change whose thesis is
    that a verdict has one home — and the copy said only "could not tell",
    naming neither a cause nor anything to run, while the sibling degradations
    in that file all point at `evidence status`."""

    def _degraded(self, monkeypatch, tmp_path):
        hook = _load_hook()

        def _boom():
            raise RuntimeError("plugin root moved")

        monkeypatch.setattr(hook, "_critic_consolidate", _boom)
        pd = tmp_path / ".prawduct"
        (pd / ".critic-partials").mkdir(parents=True)
        return hook, pd

    def test_the_degraded_clause_names_its_cause_and_a_command(self, monkeypatch, tmp_path):
        hook, pd = self._degraded(monkeypatch, tmp_path)
        keep, verdict = hook._keep_verdict(pd)
        assert keep is True, "err toward preserve: the alternative discards real output"
        assert "RuntimeError" in verdict and "plugin root moved" in verdict
        assert "prawduct-hook evidence status" in verdict

    def test_a_multi_line_exception_cannot_break_the_notice_shape(self, monkeypatch, tmp_path):
        """The clause is spliced into a 2-space-indented block, and an
        exception message is not obliged to be one line — an ImportError
        carrying a traceback-ish body would have laid its own lines into the
        middle of an operator notice."""
        hook = _load_hook()

        def _boom():
            raise RuntimeError("could not import lib\nbecause the root moved\n  badly")

        monkeypatch.setattr(hook, "_critic_consolidate", _boom)
        _keep, verdict = hook._keep_verdict(tmp_path / ".prawduct")
        body = [line for line in verdict.split("\n") if line]
        assert all(line.startswith("  ") for line in body), verdict
        assert "because the root moved badly" in verdict, "flattened, not truncated"

    def test_every_notice_takes_its_verdict_from_the_one_helper(self, monkeypatch, tmp_path):
        """Substituting the helper — not the lib — must move all three boundary
        surfaces, which is only true while none of them still calls
        `anything_worth_keeping` itself. The disk is a marker with no manifest
        (`pending_state` "none"), the one state that reaches the verdict tail:
        complete, incomplete and unknown each return earlier with a remedy of
        their own."""
        hook = _load_hook()
        pd = tmp_path / ".prawduct"
        (pd / ".critic-partials").mkdir(parents=True)
        from lib import critic_marker as marker  # noqa: PLC0415 — the sweep outcome vocabulary

        monkeypatch.setattr(hook, "_keep_verdict", lambda _pd: (True, "  SENTINEL-CLAUSE\n"))
        composed = [
            hook._boundary_retained_marker_notice(pd, marker.SWEEP_RETAINED_LIVE),
            hook._boundary_swept_marker_notice(pd),
            hook._forced_live_sweep_notice(pd, 60.0),
        ]
        for message in composed:
            assert "SENTINEL-CLAUSE" in message, message


class TestShortDetail:
    """A validation reason can be a seven-sentence paragraph carrying its own
    recovery sequence. Embedded in a message that then gives a different
    remedy, that is one disk with two recovery stories."""

    def test_the_rendezvous_reason_is_not_smuggled_whole_into_a_message(self, tmp_path):
        """The manifest shape #676 actually describes — a v3-ish record missing
        only `rendezvous`. No earlier fixture reached it: `_V2_MANIFEST`'s
        invalid `mode` short-circuits validation first, so the composed output
        for the MOTIVATING disk had never been read."""
        manifest = _manifest_dict()
        manifest.pop("rendezvous")
        ok, reason = cc.validate_manifest(manifest)
        assert not ok and "rendezvous" in reason
        assert len(reason) > 200, "fixture guard: this is the long remedy-bearing reason"

        pd = tmp_path / ".prawduct"
        (pd / ".critic-partials").mkdir(parents=True)
        _plant(pd, json.dumps(manifest))
        _state, reading = cc.pending_roster_reading(pd)
        assert "OLDER PRAWDUCT" in reading
        # The borrowed reason must not bring its own competing remedy along.
        assert "critic-end" not in reading
        assert "/reload-plugins" not in reading
        assert len(reading) < len(reason)

    def test_short_detail_keeps_a_short_reason_intact(self):
        assert cc.short_detail("missing/empty 'id'") == "missing/empty 'id'"

    def test_short_detail_is_empty_for_no_detail(self):
        assert cc.short_detail("") == ""

    def test_the_hard_cap_is_the_backstop_when_there_is_no_sentence_to_cut_at(self):
        """The clause split handles reasons that HAVE sentence ends; the cap is
        what stands between a message and a 700-character reason that has none.
        Every other test here exercises it incidentally and asserts nothing
        about it, so deleting the branch shipped green — the standard this
        bundle set for itself is that a pin which cannot fail is decoration."""
        run_on = "rendezvous covers " + ", ".join(f"role{i}" for i in range(60))
        assert len(run_on) > 400 and ". " not in run_on and "; " not in run_on
        short = cc.short_detail(run_on)
        assert len(short) <= cc._DETAIL_MAX_CHARS
        assert short.endswith("\u2026")
        assert short[:40] == run_on[:40]


class TestManifestConditionIsTotal:
    """The vocabulary is only a vocabulary if every disk maps into it."""

    def test_undecodable_manifest_is_corrupt_not_a_traceback(self, tmp_path):
        """`read_text()` raises UnicodeDecodeError — a ValueError, not a
        JSONDecodeError — so the narrower clause let it out of a refusal at the
        one moment the caller was trying to explain a broken file."""
        pd = tmp_path / ".prawduct"
        (pd / ".critic-partials").mkdir(parents=True)
        (pd / ".critic-partials" / "manifest.json").write_bytes(b"\xff\xfe\x00binary")
        condition, detail, manifest = cc.manifest_condition(pd)
        assert condition == cc.MANIFEST_CORRUPT
        assert detail and manifest is None
        # ...and every surface that composes it survives the same disk.
        assert cc.pending_roster_reading(pd)[0] == "unreadable"
        assert cc.restore_refusal(pd, ["x.json"], False)
        assert cc.anything_worth_keeping(pd)[0] is False
        # The surface #676 was filed against, and the one an earlier version of
        # this test left out: `active_dispatch_refusal` hand-read the manifest
        # under the narrow `except`, so the widening landed everywhere EXCEPT
        # the refusal that motivated it and this disk tracebacked out of
        # `critic-begin` instead of refusing.
        refusal = cc.active_dispatch_refusal(pd, 60.0, True)
        assert "id unavailable" in refusal
        # The two members the FIRST enumeration of this class missed, both
        # reachable and both worse than the refusal: `_archive_leftovers` runs
        # inside `begin_review` on exactly this disk (an unusable manifest is
        # why the sweep is reached at all), and `consolidate` is driven by the
        # SubagentStop hook. Composed here rather than trusted to the site list,
        # because a class closed at the sites someone remembered is how this one
        # survived two rounds.
        (pd / ".critic-partials" / "correctness.rev-x.json").write_text("{}")
        archived = cc._archive_leftovers(pd)
        assert archived is not None and archived.name.startswith("unmanifested-")
        assert (archived / "correctness.rev-x.json").is_file()

    def test_two_unmanifested_sets_archived_in_one_second_stay_apart(self, tmp_path):
        """The clock the name is stamped from is pinned in this suite, as two archives in one
        real second would share a stamp; each set still gets its own directory."""
        pd = tmp_path / ".prawduct"
        made = []
        for role in ("correctness", "design"):
            (pd / ".critic-partials").mkdir(parents=True, exist_ok=True)
            (pd / ".critic-partials" / f"{role}.rev-x.json").write_text("{}")
            made.append(cc._archive_leftovers(pd))
        assert made[0] is not None and made[1] is not None and made[0] != made[1]
        assert [sorted(p.name for p in d.iterdir()) for d in made] == [
            ["correctness.rev-x.json"], ["design.rev-x.json"]]

    def test_a_stale_schema_record_still_lends_the_refusal_its_id(self, tmp_path):
        """The reason the refusal reads the classifier's RECORD and not just a
        `valid` verdict: a manifest can fail validation on some other field and
        still carry the id the operator needs to name the review."""
        pd = tmp_path / ".prawduct"
        (pd / ".critic-partials").mkdir(parents=True)
        stale = _manifest_dict()
        stale.pop("rendezvous")
        _plant(pd, json.dumps(stale))
        assert cc.manifest_condition(pd)[0] == cc.MANIFEST_STALE_SCHEMA
        assert stale["id"] in cc.active_dispatch_refusal(pd, 60.0, True)

    def test_non_object_json_is_corrupt_rather_than_an_older_prawduct(self):
        """STALE-SCHEMA is a claim about provenance — the readings spell it "an
        OLDER PRAWDUCT wrote this" — so a file holding `null`, a number or a
        string must not land there. It parses and fails validation exactly as a
        v2 record does, but no prawduct ever wrote it, and the version-skew
        story sends an operator looking for an upgrade that does not exist."""
        import tempfile  # noqa: PLC0415 — one-off disk, no fixture needed
        for payload in ("null", "3", '"a string"', "[1, 2]"):
            pd = Path(tempfile.mkdtemp()) / ".prawduct"
            (pd / ".critic-partials").mkdir(parents=True)
            _plant(pd, payload)
            condition, detail, manifest = cc.manifest_condition(pd)
            assert condition == cc.MANIFEST_CORRUPT, payload
            assert manifest is None and detail
            assert "OLDER PRAWDUCT" not in cc.pending_roster_reading(pd)[1], payload

    def test_the_unknown_word_belongs_to_the_module(self):
        """A caller that catches an exception needs a word for "could not
        tell"; inventing one at the call site re-opens in miniature the split
        this module exists to close."""
        assert cc.MANIFEST_UNKNOWN == "unknown"
        assert cc.MANIFEST_UNKNOWN not in {
            cc.MANIFEST_ABSENT, cc.MANIFEST_CORRUPT,
            cc.MANIFEST_STALE_SCHEMA, cc.MANIFEST_VALID,
        }


class TestRestoreRefusalDescribesTheDisk:
    """`restore_refusal` carried the same defect in miniature and had no test
    of its own — it printed "no readable dispatch manifest" for an ABSENT
    manifest and for a stale-schema one alike."""

    def _refuse(self, tmp_path, text=None):
        (tmp_path / ".prawduct").mkdir(parents=True)
        if text is not None:
            _plant(tmp_path / ".prawduct", text)
        return cc.restore_refusal(tmp_path / ".prawduct", ["correctness.x.json"], False)

    def test_absent(self, tmp_path):
        message = self._refuse(tmp_path / "a")
        assert "no dispatch manifest" in message
        assert "older prawduct" not in message

    def test_corrupt(self, tmp_path):
        message = self._refuse(tmp_path / "c", "{not json")
        assert "not valid JSON" in message

    def test_stale_schema(self, tmp_path):
        message = self._refuse(tmp_path / "s", json.dumps(_V2_MANIFEST))
        assert "older prawduct" in message

    def test_all_three_stay_distinguishable(self, tmp_path):
        messages = [
            self._refuse(tmp_path / f"d{i}", text)
            for i, text in enumerate((None, "{not json", json.dumps(_V2_MANIFEST)))
        ]
        assert len(set(messages)) == 3, messages

    def test_every_condition_still_names_critic_discard(self, tmp_path):
        """The remedy is what this surface exists for, and it must survive the
        message split — `critic-end` would send the caller back to an identical
        refusal, which is the failure the function's docstring names."""
        for i, text in enumerate((None, "{not json", json.dumps(_V2_MANIFEST))):
            message = self._refuse(tmp_path / f"r{i}", text)
            assert "prawduct-hook critic-discard" in message
            assert "archived, never deleted" in message


# ---------------------------------------------------------------------------
# Integration: real git + real ledger-append through the hook
# ---------------------------------------------------------------------------


class TestConsolidateIntegration:
    ANCHORED = "covers your working tree"

    def _anchored_scenario(self, tmp_path, *, mode=VERIFY_MODE, dirty=False):
        """The #851 arm end to end, from REAL artifacts only.

        Every value the arm compares is produced by the system under test: the
        tree by `evidence.capture_tree`, the anchor by the review fact
        `consolidate` itself appends. The unit tests beside this one all pair
        two hand-written dicts, which can only ever confirm what I believed
        `capture_tree` returns.

        **The `.gitignore` is load-bearing, not fixture decoration.**
        `consolidate` appends the fact and regenerates the cache BEFORE it
        captures the tree, so if `.prawduct/` state were visible to git the
        capture could never equal the dispatch-time anchor and this arm could
        not fire at all. It is excluded because it is gitignored, which is a
        property of consumer repos this test now pins — the first cut of this
        fixture omitted it and the arm silently never rendered.
        """
        repo = tmp_path / "r"
        _init_repo(repo)
        (repo / ".gitignore").write_text(".prawduct/.*\n")
        _commit_file(repo, ".gitignore", ".prawduct/.*\n", "ignore prawduct state")
        base = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _git(repo, "checkout", "-q", "-b", "feature/x")
        head = _commit_file(repo, "src/app.py", "x = 2\n", "work")
        _set_marker(repo)
        # The anchor, captured as `begin_review` would record it at dispatch.
        dispatch_tree = evidence.capture_tree(repo)["tree"]
        _write_manifest(repo, head, head_tree=dispatch_tree,
                        base_commit=base, mode=mode)
        if dirty:
            # An edit AFTER dispatch: the tree the reviewer saw is no longer
            # the tree on disk, so the anchor must stop matching.
            (repo / "src" / "app.py").write_text("x = 3\n")
        # A finding has to exist for the close to carry a cost lead at all.
        _full_roster_partials(repo, head, findings_by_role={
            "correctness": [{"name": "Nit", "goal": "Nothing Is Broken",
                             "severity": "warning", "recommendation": "tweak",
                             "files": ["src/app.py"]}],
        })
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        return repo, result

    def test_a_real_capture_matches_the_real_fact_it_anchors_on(self, tmp_path):
        """The contract between three real components, which no hand-built
        dict can check: `capture_tree`'s output keys, the `head_tree` the
        appended fact actually carries, and the comparison that reads both."""
        repo, result = self._anchored_scenario(tmp_path)
        fact = _store_facts(repo, "review")[0]
        capture = evidence.capture_tree(repo)
        assert capture["status"] == "ok"
        assert capture["tree"] == fact["body"]["head_tree"], (
            "a real post-consolidate capture no longer equals the anchor the "
            "review fact carries — #851's arm cannot fire for any consumer. "
            "Most likely something `consolidate` writes became visible to git."
        )
        assert cc.tree_is_covered_by(capture, fact["body"]["head_tree"]) is True
        assert self.ANCHORED in result.stdout, (
            "the arm did not reach the builder even though the trees match — "
            "the wiring between the comparison and the rendered close is gone"
        )

    def test_an_edit_after_dispatch_is_not_covered(self, tmp_path):
        """The control. Without it the test above passes for an arm that
        renders unconditionally, which is the mutation the unit tests found
        three times in the inlined version."""
        _, result = self._anchored_scenario(tmp_path, dirty=True)
        assert self.ANCHORED not in result.stdout, (
            "a tree edited after dispatch was reported as covered — that "
            "sends a builder to commit work no review saw"
        )

    def test_only_a_verify_anchor_claims_coverage(self, tmp_path):
        """#851's evidence is about a `verify-resolutions` anchor and the arm
        names that pass as the closer for the next delta. Other modes keep the
        ordinary arms; this pins that narrowing so it is not widened without
        establishing which pass a cumulative anchor should name."""
        _, result = self._anchored_scenario(tmp_path, mode=FINAL_MODE)
        assert self.ANCHORED not in result.stdout, (
            "a non-verify anchor rendered the #851 arm, which names "
            "`verify-resolutions` as the pass closing the next delta — "
            "unestablished for any other mode"
        )

    def test_the_subagent_stop_hook_records_its_own_trigger(self, tmp_path):
        """The hook path names itself. Without this, a working hook and a dead
        one covered by the backstop leave the same ledger line."""
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _set_marker(repo)
        _write_manifest(repo, head)
        _full_roster_partials(repo, head)
        result = run_hook(
            "subagent-stop",
            cwd=str(repo),
            env={**_git_env(repo), "CLAUDE_PLUGIN_ROOT": str(ROOT)},
            input=json.dumps({"cwd": str(repo),
                              "agent_type": "prawduct:critic-reviewer"}),
        )
        assert result.returncode == 0, result.stderr
        events = [json.loads(line) for line in
                  (repo / LEDGER_REL).read_text().strip().splitlines()]
        assert [ev["trigger"] for ev in events] == ["subagent-stop"]

    def test_an_unknown_trigger_raises_before_touching_the_review(self, tmp_path):
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _set_marker(repo)
        _write_manifest(repo, head)
        _full_roster_partials(repo, head)
        with pytest.raises(ValueError, match="trigger"):
            cc.consolidate(repo, trigger="hook")
        assert (repo / MARKER_REL).is_file()
        assert not (repo / LEDGER_REL).exists()
        assert _store_facts(repo, "review") == []

    def test_complete_partials_at_head_consolidates(self, tmp_path):
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _set_marker(repo)
        _write_manifest(repo, head)
        _full_roster_partials(repo, head, findings_by_role={
            "correctness": [{"name": "Missing edge test", "goal": "Nothing Is Missing",
                             "severity": "warning", "recommendation": "Add it", "files": ["src/app.py"]}],
        })
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert "consolidated:" in result.stdout

        # The review fact is in the store, keyed by the manifest's fixed id.
        facts = _store_facts(repo, "review")
        assert len(facts) == 1
        fact = facts[0]
        assert fact["id"] == "rev-test-0001"
        assert fact["body"]["findings"][0]["title"] == "Missing edge test"
        assert fact["body"]["findings"][0]["fid"] == "R-1"
        assert fact["body"]["base_tree"] and fact["body"]["head_tree"]

        # The derived cache: schema-valid and pointing at its source fact.
        findings_path = repo / FINDINGS_REL
        assert findings_path.is_file()
        assert gates.validate_critic_findings(findings_path)
        record = json.loads(findings_path.read_text())
        assert record["fact_id"] == fact["id"]
        assert record["commit_reviewed"] == head
        assert record["mode"] == FINAL_MODE
        assert len(record["findings"]) == 1
        assert record["findings"][0]["summary"] == "Missing edge test"

        # Ledger anchor present.
        ledger_lines = (repo / LEDGER_REL).read_text().strip().splitlines()
        assert len(ledger_lines) == 1
        event = json.loads(ledger_lines[0])
        assert event["event"] == "review.critic"
        assert event["scope"] == "demo-scope"
        # The CLI is the explicit path, and says so.
        assert event["trigger"] == "explicit"

        # Marker cleared + partials removed.
        assert not (repo / MARKER_REL).is_file()
        assert not (repo / PARTIALS_REL).exists()

    def test_consolidated_with_findings_carries_the_fix_strategy(self, tmp_path):
        """A review that lands findings states the fix strategy in the same
        breath. This is the inline single-pass path's delivery: the reviewing
        fork runs consolidate itself, so this stdout IS what the builder reads."""
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _set_marker(repo)
        _write_manifest(repo, head)
        _full_roster_partials(repo, head, findings_by_role={
            "correctness": [{"name": "A", "goal": "Nothing Is Broken",
                             "severity": "blocking", "recommendation": "Fix"}],
            "design": [{"name": "B", "goal": "The Design Is Sound",
                        "severity": "warning", "recommendation": "Reconsider"}],
        })
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert "consolidated:" in result.stdout
        assert cc._BATCH_FIX_DIRECTIVE in result.stdout

    def test_an_undecodable_manifest_exits_one_rather_than_tracebacking(self, tmp_path):
        """The CLI leg of the same class. This path is driven by the
        SubagentStop hook, so a traceback here surfaces as a hook crash rather
        than as the "manifest unreadable" refusal the code already had — the
        narrow `except` simply never covered the byte sequence that produces
        it."""
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _set_marker(repo)
        _write_manifest(repo, head)
        (repo / PARTIALS_REL / "manifest.json").write_bytes(b"\xff\xfe\x00binary")

        result = _run_consolidate(repo)
        assert result.returncode == 1, f"stdout={result.stdout!r} stderr={result.stderr!r}"
        assert "manifest unreadable" in result.stderr
        assert "Traceback" not in result.stderr

    def test_clean_pass_does_not_carry_the_fix_strategy(self, tmp_path):
        """Zero findings, zero fix advice — a clean review that ended with
        batching instructions reads as work the builder does not have."""
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _set_marker(repo)
        _write_manifest(repo, head)
        _full_roster_partials(repo, head)
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert "consolidated: 0 blocking" in result.stdout
        assert cc._BATCH_FIX_DIRECTIVE not in result.stdout
        # ...but the relay line is UNCONDITIONAL, and the clean pass is the
        # case it matters most in — "the review is over" is the whole message.
        # The batch directive two lines above is deliberately `if all_findings`;
        # an editor mirroring that condition onto this print would kill the
        # clean-pass variant while every prose pin stayed green, so the producer
        # is asserted against real stdout rather than against source text.
        assert "NEXT-ACTION: " in result.stdout
        assert "the review is over" in result.stdout

    def test_already_consolidated_noop_reports_the_recorded_findings(self, tmp_path):
        """The COORDINATOR path's normal case. The SubagentStop trigger
        consolidated while the main agent was elsewhere; that agent then runs
        consolidate before reading the cache (CLAUDE.md's staleness guard) and
        lands here. A bare "nothing to consolidate" answers the wrong question
        and drops the fix strategy on the one path that has no other channel
        for it — the reviewing fork returns after dispatch without a summary."""
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _set_marker(repo)
        _write_manifest(repo, head)
        _full_roster_partials(repo, head, findings_by_role={
            "correctness": [{"name": "A", "goal": "Nothing Is Broken",
                             "severity": "blocking", "recommendation": "Fix"}],
        })
        assert _run_consolidate(repo).returncode == 0   # the trigger's run
        second = _run_consolidate(repo)                 # the main agent's run
        assert second.returncode == 0, f"stderr={second.stderr!r}"
        assert "no-op: no pending review manifest" in second.stdout
        assert "holds 1 finding(s)" in second.stdout
        assert "rev-test-0001" in second.stdout
        # The path must be readable as-is: the caller's next action is to open
        # it, and a bare basename is not a path from the project root.
        assert f"`{FINDINGS_REL}`" in second.stdout
        assert cc._BATCH_FIX_DIRECTIVE in second.stdout

    def test_noop_stays_bare_when_the_recorded_review_was_clean(self, tmp_path):
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _set_marker(repo)
        _write_manifest(repo, head)
        _full_roster_partials(repo, head)
        assert _run_consolidate(repo).returncode == 0
        second = _run_consolidate(repo)
        assert second.returncode == 0
        assert "no-op: no pending review manifest" in second.stdout
        assert "finding(s)" not in second.stdout
        assert cc._BATCH_FIX_DIRECTIVE not in second.stdout

    def test_noop_survives_an_unreadable_findings_cache(self, tmp_path):
        """A corrupt cache must not crash an informational no-op — AND must not
        pass silently, because absence of the note is the "clean review" signal.

        Returning "" here would report a corrupt cache as a clean review to the
        exact caller CLAUDE.md routes through this branch. The diagnostic is what
        makes absence mean only "clean"; without this assertion a revert to
        ``return ""`` passes green and reinstates the swallow-into-empty-string
        defect.
        """
        repo = tmp_path / "r"
        _init_repo(repo)
        (repo / ".prawduct").mkdir(parents=True, exist_ok=True)
        (repo / FINDINGS_REL).write_text("{not json")
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert "no-op: no pending review manifest" in result.stdout
        assert "unreadable" in result.stdout
        assert "not a clean-review signal" in result.stdout
        assert cc._BATCH_FIX_DIRECTIVE not in result.stdout

    def test_noop_reports_a_byte_corrupted_cache_rather_than_crashing(self, tmp_path):
        # read_text() raises UnicodeDecodeError — a ValueError, NOT an OSError
        # and not a JSONDecodeError. The original narrower catch would traceback
        # on the branch the SubagentStop hook reaches.
        repo = tmp_path / "r"
        _init_repo(repo)
        (repo / ".prawduct").mkdir(parents=True, exist_ok=True)
        (repo / FINDINGS_REL).write_bytes(b"\xff\xfe not utf-8")
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert "unreadable" in result.stdout
        assert "not a clean-review signal" in result.stdout

    def test_noop_reports_a_wrong_shaped_cache_rather_than_reading_it_as_clean(
        self, tmp_path
    ):
        # Valid JSON, wrong shape: parses fine, has no findings list. Silence
        # here would be indistinguishable from a genuinely clean review.
        repo = tmp_path / "r"
        _init_repo(repo)
        (repo / ".prawduct").mkdir(parents=True, exist_ok=True)
        (repo / FINDINGS_REL).write_text('["not", "a", "record"]')
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert "not a findings record" in result.stdout
        assert "not a clean-review signal" in result.stdout

    def test_noop_stays_silent_when_no_cache_exists_at_all(self, tmp_path):
        # A repo that has never been reviewed is not a corrupt one — no
        # diagnostic, or every first-ever consolidate cries wolf.
        repo = tmp_path / "r"
        _init_repo(repo)
        (repo / ".prawduct").mkdir(parents=True, exist_ok=True)
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert result.stdout.strip() == (
            "no-op: no pending review manifest — nothing to consolidate."
        )

    def test_noop_note_states_the_age_and_qualifies_dispositioned_findings(
        self, tmp_path
    ):
        """The note names a review it cannot prove is the caller's, so it says
        how old it is and that already-dispositioned findings are history.

        Uses a REAL minted id: the neighbouring fixtures use ``rev-test-0001``,
        which ``_REVIEW_ID_TS`` never matches, so the age branch is unreachable
        with them — the gap that let this ship untested.
        """
        repo = tmp_path / "r"
        _init_repo(repo)
        (repo / ".prawduct").mkdir(parents=True, exist_ok=True)
        (repo / FINDINGS_REL).write_text(json.dumps({
            "fact_id": cc.mint_review_id(),
            "findings": [{"fid": "R-1", "severity": "warning", "summary": "x"}],
        }))
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert "holds 1 finding(s)" in result.stdout
        assert "dispatched 0 min ago" in result.stdout
        assert "already dispositioned, this is history, not work" in result.stdout
        assert cc._BATCH_FIX_DIRECTIVE in result.stdout

    def test_noop_note_omits_the_age_when_the_id_carries_no_timestamp(self, tmp_path):
        # Hand-written ids have no parseable stamp; the note must degrade to no
        # age claim rather than invent or crash on one.
        repo = tmp_path / "r"
        _init_repo(repo)
        (repo / ".prawduct").mkdir(parents=True, exist_ok=True)
        (repo / FINDINGS_REL).write_text(json.dumps({
            "fact_id": "rev-test-0001",
            "findings": [{"fid": "R-1", "severity": "note", "summary": "x"}],
        }))
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert "holds 1 finding(s)" in result.stdout
        assert "min ago" not in result.stdout

    def test_missing_role_is_noop_names_role(self, tmp_path):
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _set_marker(repo)
        _write_manifest(repo, head)
        _write_partial(repo, "correctness", head)
        _write_partial(repo, "design", head)
        # sustainability absent.
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert "no-op" in result.stdout
        assert "sustainability" in result.stdout
        # Nothing persisted; marker + partials intact for the straggler to complete.
        assert not (repo / FINDINGS_REL).is_file()
        assert (repo / MARKER_REL).is_file()
        assert (repo / PARTIALS_REL / "manifest.json").is_file()

    def test_early_check_noop_carries_liveness_guidance(self, tmp_path):
        """An early consolidate (0/3 partials, seconds after dispatch) must
        say the silence is normal — the bare count was being misread as
        reviewer death, triggering duplicate dispatch."""
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _set_marker(repo)
        fresh_id = "rev-{}-cafe0001".format(
            _clock.now().strftime("%Y%m%dT%H%M%SZ"))
        _write_manifest(repo, head, id=fresh_id)
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert "no-op" in result.stdout
        assert "0/3 partials present" in result.stdout
        assert "dispatched 0." in result.stdout  # 0.x min — subprocess slop
        assert "NOT evidence the reviewers died" in result.stdout
        # Marker + manifest untouched — the review is still in flight.
        assert (repo / MARKER_REL).is_file()
        assert (repo / PARTIALS_REL / "manifest.json").is_file()

    def test_head_moved_since_dispatch_still_consolidates(self, tmp_path):
        """v3 posture change (design D8): a commit after dispatch does NOT
        block consolidation. The fact is a true statement about the tree the
        reviewers saw — whether it still covers the new state is the
        gate-time coverage composition's question, not the writer's. (The v2
        consolidate refused here, killing the evidence — the
        'evidence dies on staleness' defect class.)"""
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _set_marker(repo)
        _write_manifest(repo, head)
        _full_roster_partials(repo, head)
        # A code commit lands after dispatch.
        _commit_file(repo, "src/app.py", "x = 2\n", "later")
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert "consolidated:" in result.stdout
        # The fact records the DISPATCHED interval, not the moved HEAD.
        fact = _store_facts(repo, "review")[0]
        assert fact["body"]["dispatch_commit"] == head

    def test_malformed_partial_fails_closed(self, tmp_path):
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _set_marker(repo)
        _write_manifest(repo, head)
        _write_partial(repo, "correctness", head)
        _write_partial(repo, "design", head)
        # sustainability present but malformed (bad severity).
        (repo / PARTIALS_REL / f"sustainability.{FAKE_REVIEW_ID}.json").write_text(json.dumps({
            "role": "sustainability", "goals": "5-6", "commit_reviewed": head,
            "dispatch_id": FAKE_REVIEW_ID,
            "summary": "s", "findings": [
                {"name": "x", "goal": "g", "severity": "showstopper", "recommendation": "y"}],
        }))
        result = _run_consolidate(repo)
        assert result.returncode == 1
        assert "sustainability" in result.stderr
        assert not (repo / FINDINGS_REL).is_file()

    def test_partial_reviewed_wrong_commit_fails_closed(self, tmp_path):
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _set_marker(repo)
        _write_manifest(repo, head)
        _write_partial(repo, "correctness", head)
        _write_partial(repo, "design", head)
        _write_partial(repo, "sustainability", "deadbeefdeadbeef")  # different commit
        result = _run_consolidate(repo)
        assert result.returncode == 1
        assert "inconsistent" in result.stderr or "reviewed" in result.stderr
        assert not (repo / FINDINGS_REL).is_file()

    def test_no_manifest_is_clean_noop(self, tmp_path):
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        result = _run_consolidate(repo)
        assert result.returncode == 0
        assert "no-op" in result.stdout

    def test_idempotent_second_call_is_clean_noop(self, tmp_path):
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _set_marker(repo)
        _write_manifest(repo, head)
        _full_roster_partials(repo, head)
        first = _run_consolidate(repo)
        assert first.returncode == 0 and "consolidated:" in first.stdout
        second = _run_consolidate(repo)
        assert second.returncode == 0
        assert "no-op" in second.stdout
        # Exactly one fact line and one ledger anchor — the second call added
        # nothing (raw line count, so reader-side dedup can't mask a double
        # append).
        assert len(_store_lines(repo)) == 1
        ledger_lines = (repo / LEDGER_REL).read_text().strip().splitlines()
        assert len(ledger_lines) == 1

    def test_retry_after_success_appends_no_second_fact(self, tmp_path):
        """The CRT-4B7X race, simulated: the same manifest+partials land
        again after a successful consolidation (a straggler SubagentStop
        firing against a re-created dispatch dir, or a crash between fact
        append and partials removal). The id-idempotency probe must skip the
        append — one review, one fact, ever."""
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _set_marker(repo)
        _write_manifest(repo, head)
        _full_roster_partials(repo, head)
        assert _run_consolidate(repo).returncode == 0
        # Same review id re-materializes on disk (crash-window replay).
        _write_manifest(repo, head)
        _full_roster_partials(repo, head)
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert len(_store_lines(repo)) == 1, "the same review id must never append twice"
        # ...and the ledger anchor is idempotent too. Without this assertion the
        # probe in `consolidate` could be deleted and the suite would still pass
        # green: the fact append is protected by (kind, id) dedupe, the ledger
        # by nothing. `review-stats` counts these lines, so a second event
        # double-counts the review in the instrument review proportionality is
        # measured with.
        ledger_lines = (repo / LEDGER_REL).read_text().strip().splitlines()
        assert len(ledger_lines) == 1, "one review must anchor exactly one ledger event"
        # Cache still present, still pointing at the one fact.
        record = json.loads((repo / FINDINGS_REL).read_text())
        assert record["fact_id"] == "rev-test-0001"

    def test_clean_review_no_findings_still_valid(self, tmp_path):
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _set_marker(repo)
        _write_manifest(repo, head)
        _full_roster_partials(repo, head)  # all clean, zero findings
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        record = json.loads((repo / FINDINGS_REL).read_text())
        assert record["findings"] == []
        assert "0 blocking" in record["summary"]
        # files_reviewed non-empty (from manifest) so schema holds even clean.
        assert gates.validate_critic_findings(repo / FINDINGS_REL)


# ---------------------------------------------------------------------------
# Integration: resolution facts (D5) — the verify-resolutions write path
# ---------------------------------------------------------------------------


def _run_validate_partial(repo: Path, path) -> subprocess.CompletedProcess:
    return run_hook(
        "validate-partial",
        str(path),
        cwd=str(repo),
        env={**_git_env(repo), "CLAUDE_PLUGIN_ROOT": str(ROOT)},
    )


def _partial_file(repo: Path, role: str) -> Path:
    return _partials_dir(repo) / f"{role}.{FAKE_REVIEW_ID}.json"


def _write_unescaped_quote_partial(repo: Path, role: str, head: str) -> Path:
    """A partial a reviewer wrote with a `"` inside a JSON string, unescaped —
    the observed field failure."""
    text = json.dumps(_partial(role, head, summary="PLACEHOLDER"))
    path = _partial_file(repo, role)
    path.write_text(text.replace("PLACEHOLDER", 'it said "hello" and stopped'))
    return path


class TestOneUnreadablePartialCostsOneReviewer:
    """A partial that fails its check fails consolidation closed, and the
    message says which role to send back and that the rest are kept."""

    def _three_roles_one_bad(self, tmp_path):
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _set_marker(repo)
        _write_manifest(repo, head)
        _write_partial(repo, "correctness", head)
        _write_partial(repo, "design", head)
        bad = _write_unescaped_quote_partial(repo, "sustainability", head)
        return repo, head, bad

    def test_the_fixture_really_is_unparseable(self, tmp_path):
        repo, head, bad = self._three_roles_one_bad(tmp_path)
        with pytest.raises(json.JSONDecodeError):
            json.loads(bad.read_text())

    def test_stderr_names_the_role_the_kept_partials_and_the_cheap_remedy(self, tmp_path):
        repo, head, bad = self._three_roles_one_bad(tmp_path)
        kept = {r: _partial_file(repo, r).read_bytes() for r in ("correctness", "design")}
        result = _run_consolidate(repo)
        assert result.returncode == 1
        err = result.stderr
        assert "partial 'sustainability' unreadable" in err
        assert re.search(r"line \d+ column \d+", err), err
        assert "The other 2 partial(s) passed and are kept" in err
        assert "re-dispatch the `sustainability` `critic-reviewer` alone" in err
        assert "same manifest and the same dispatch prompt" in err
        assert str(bad) in err
        assert "SubagentStop re-runs consolidation" in err
        assert "Do not run `critic-begin` or `critic-discard`" in err
        # Nothing was persisted, and the valid partials are untouched.
        assert not (repo / FINDINGS_REL).is_file()
        for role, before in kept.items():
            assert _partial_file(repo, role).read_bytes() == before

    def test_rewriting_only_the_bad_partial_consolidates_without_a_new_begin(self, tmp_path):
        repo, head, bad = self._three_roles_one_bad(tmp_path)
        assert _run_consolidate(repo).returncode == 1
        manifest_before = (_partials_dir(repo) / "manifest.json").read_bytes()
        _write_partial(repo, "sustainability", head)
        result = _run_consolidate(repo)
        assert result.returncode == 0, result.stderr
        assert "consolidated:" in result.stdout
        assert len(_store_facts(repo, "review")) == 1
        # The manifest this review was dispatched under is the one consolidated;
        # no `critic-begin` replaced it in between.
        assert json.loads(manifest_before)["id"] == FAKE_REVIEW_ID

    def test_the_message_is_derived_from_the_disk(self, tmp_path):
        """A role still in flight is not 'passed', and a second bad partial is named."""
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _set_marker(repo)
        _write_manifest(repo, head)
        _write_partial(repo, "correctness", head)
        _write_unescaped_quote_partial(repo, "design", head)
        # sustainability: not written yet.
        err = _run_consolidate(repo).stderr
        assert "The other 1 partial(s) passed and are kept on disk (correctness)" in err
        assert "Not yet written: sustainability" in err
        _write_partial(repo, "sustainability", "deadbeefdeadbeef")  # wrong commit
        err = _run_consolidate(repo).stderr
        assert "Also failing: reviewer 'sustainability' reviewed deadbeefdead" in err
        assert "re-dispatch the `design` and `sustainability` `critic-reviewer`" in err
        assert "Not yet written" not in err

    def test_an_inline_single_pass_review_is_told_to_rewrite_not_re_dispatch(self, tmp_path):
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _set_marker(repo)
        _write_manifest(repo, head, roster=["reviewer"])
        _partial_file(repo, "reviewer").write_text('{"role": "reviewer", "summary": "a "b""}')
        err = _run_consolidate(repo).stderr
        assert "rewrite" in err and "re-run `prawduct-hook critic-consolidate`" in err
        assert "re-dispatch" not in err
        assert "Do not run `critic-begin` or `critic-discard`" in err

    def test_a_handed_off_single_pass_reviewer_is_re_dispatched(self, tmp_path):
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _set_marker(repo)
        _write_manifest(repo, head, roster=["reviewer"], reviewer_model="sonnet")
        _partial_file(repo, "reviewer").write_text("{not json")
        err = _run_consolidate(repo).stderr
        assert "re-dispatch the `reviewer` `critic-reviewer` alone" in err


class TestValidatePartialVerb:
    """`prawduct-hook validate-partial <path>` and `consolidate` share ONE verdict."""

    def _case(self, tmp_path, kind):
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _set_marker(repo)
        _write_manifest(repo, head, roster=["reviewer"])
        path = _partial_file(repo, "reviewer")
        good = _partial("reviewer", head)
        if kind == "malformed":
            path.write_text(json.dumps(good).replace("reviewer review complete.", 'a "b" c'))
            return repo, path
        if kind == "schema":
            good["findings"] = [{"name": "x", "goal": "g", "severity": "showstopper",
                                 "recommendation": "y"}]
        elif kind == "wrong-role":
            good["role"] = "design"
        elif kind == "wrong-dispatch":
            good["dispatch_id"] = "rev-other"
        elif kind == "wrong-commit":
            good["commit_reviewed"] = "deadbeefdeadbeef"
        else:
            assert kind == "valid", kind
        path.write_text(json.dumps(good))
        return repo, path

    @pytest.mark.parametrize(
        "kind", ["valid", "malformed", "schema", "wrong-role", "wrong-dispatch", "wrong-commit"]
    )
    def test_verb_and_consolidate_reach_the_same_verdict(self, tmp_path, kind):
        repo, path = self._case(tmp_path, kind)
        verb = _run_validate_partial(repo, path)
        cons = _run_consolidate(repo)
        assert (verb.returncode == 0) == (cons.returncode == 0), (verb, cons)
        if kind == "valid":
            assert verb.returncode == 0 and verb.stdout.strip() == "ok"
        else:
            assert verb.returncode == 1
            reason = verb.stderr.strip().removeprefix("validate-partial: ")
            assert reason and reason in cons.stderr, (reason, cons.stderr)

    def test_a_parse_error_reports_line_and_column(self, tmp_path):
        repo, path = self._case(tmp_path, "malformed")
        verb = _run_validate_partial(repo, path)
        assert verb.returncode == 1
        assert re.search(r"line \d+ column \d+", verb.stderr), verb.stderr

    def test_a_schema_violation_names_the_field(self, tmp_path):
        repo, path = self._case(tmp_path, "schema")
        assert "severity" in _run_validate_partial(repo, path).stderr

    def test_a_relative_path_resolves_against_the_project_not_the_cwd(self, tmp_path):
        repo, path = self._case(tmp_path, "valid")
        result = _run_validate_partial(repo, path.relative_to(repo))
        assert result.returncode == 0, result.stderr

    def test_a_wrong_name_in_the_review_is_the_callers_to_fix(self, tmp_path):
        repo, path = self._case(tmp_path, "valid")
        stray = _partials_dir(repo) / "reviewer.json"
        stray.write_text(path.read_text())
        result = _run_validate_partial(repo, stray)
        assert result.returncode == 1
        assert "not a partial of review" in result.stderr

    def test_a_partial_keyed_to_another_review_cannot_be_checked(self, tmp_path):
        """A straggler, or a review this one replaced: no edit makes it this
        review's, so the answer is stop (3), never fix-and-rerun (1)."""
        repo, path = self._case(tmp_path, "valid")
        stray = _partials_dir(repo) / "reviewer.rev-other.json"
        stray.write_text(path.read_text())
        result = _run_validate_partial(repo, stray)
        assert result.returncode == cc.VALIDATE_PARTIAL_CANNOT_CHECK == 3
        assert "not keyed to the pending review" in result.stderr

    def test_no_pending_review_cannot_be_checked(self, tmp_path):
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        result = _run_validate_partial(repo, repo / ".prawduct" / "x.json")
        assert result.returncode == 3
        assert "no readable review manifest" in result.stderr

    def test_a_review_that_consolidated_meanwhile_is_stop_not_fix(self, tmp_path):
        """A sibling reviewer's SubagentStop can consolidate the roster between
        this reviewer's Write and its check, removing the manifest. The file
        was fine; the reviewer must stop, not rewrite it into a gone review."""
        repo, path = self._case(tmp_path, "valid")
        (_partials_dir(repo) / "manifest.json").unlink()
        result = _run_validate_partial(repo, path)
        assert result.returncode == 3, result.stderr
        assert "stop" in result.stderr

    def test_the_review_comes_from_the_partials_own_checkout(self, tmp_path):
        """A reviewer whose process resolves another checkout still checks its
        own file: the absolute path names the review, not the cwd."""
        repo, path = self._case(tmp_path, "valid")
        elsewhere = tmp_path / "other"
        _init_repo(elsewhere)
        _commit_file(elsewhere, "README.md", "x\n", "init")
        result = run_hook(
            "validate-partial",
            str(path),
            cwd=str(elsewhere),
            env={**_git_env(elsewhere), "CLAUDE_PLUGIN_ROOT": str(ROOT)},
        )
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == "ok"

    def test_it_is_read_only(self, tmp_path):
        repo, path = self._case(tmp_path, "valid")
        before = sorted((p.name, p.read_bytes()) for p in _partials_dir(repo).iterdir())
        _run_validate_partial(repo, path)
        after = sorted((p.name, p.read_bytes()) for p in _partials_dir(repo).iterdir())
        assert before == after
        assert not (repo / FINDINGS_REL).is_file()

    def test_a_missing_path_is_a_usage_error(self, tmp_path):
        repo, _ = self._case(tmp_path, "valid")
        result = run_hook(
            "validate-partial",
            cwd=str(repo),
            env={**_git_env(repo), "CLAUDE_PLUGIN_ROOT": str(ROOT)},
        )
        assert result.returncode == 2


class TestTheReviewerIsToldToCheckItsPartial:
    """The grant and the instruction travel together: an instruction to run a
    verb the reviewer may not run is a prompt nobody can answer."""

    @staticmethod
    def _agent_tools() -> str:
        agent = (ROOT / "agents" / "critic-reviewer.md").read_text(encoding="utf-8")
        return re.search(r"^tools:(.*)$", agent, re.M).group(1)

    def test_the_agent_and_the_critic_skill_grant_both_spellings(self):
        skill = re.search(
            r"^allowed-tools:(.*)$", _CRITIC_SKILL.read_text(encoding="utf-8"), re.M
        ).group(1)
        for grants in (self._agent_tools(), skill):
            assert "Bash(prawduct-hook validate-partial*)" in grants
            assert "Bash(python3 plugin/bin/prawduct-hook validate-partial*)" in grants

    def test_the_grant_covers_the_instructed_call_and_reaches_no_data_plane_write(self):
        patterns = [
            p[:-1] for p in re.findall(r"Bash\(([^)]*)\)", self._agent_tools()) if p.endswith("*")
        ]
        call = "prawduct-hook validate-partial /x/.prawduct/.critic-partials/design.rev.json"
        assert any(call.startswith(p) for p in patterns)
        for op in sorted(_load_hook()._DATA_PLANE_COMMANDS):
            assert not any(
                f"prawduct-hook {op}".startswith(p) for p in patterns
                if p.startswith("prawduct-hook validate")
            ), op

    def test_the_write_step_carries_the_check_and_the_exit_rule(self):
        agent = (ROOT / "agents" / "critic-reviewer.md").read_text(encoding="utf-8")
        assert (
            "Then run `prawduct-hook validate-partial <your partial path>`: exit 0, you are "
            "done; exit 1, fix the file and run it again; exit 3, nothing can check it (the "
            "review consolidated, or is not yours): stop."
        ) in " ".join(agent.split())

    def test_each_surface_that_meets_a_refusal_follows_its_own_remedy(self):
        """Renegotiated by the review-round-cost Critic (R-8): the remedy goes
        where the refusal is MET. The coordinator stops before consolidation and
        never sees one, so it carries none; the fork meets only its own inline
        consolidate's refusal, whose remedy is to rewrite its partial; the main
        session meets the rest (building.md, the Stop backstop's blocker), and
        each defers to the refusal's printed remedy rather than offering a fresh
        review — which `critic-begin` refuses over a complete roster anyway.
        The remedy's wording has one home, `_partial_failure_message`."""
        def flat(path):
            return " ".join(path.read_text(encoding="utf-8").split())

        coordinator = flat(ROOT / "skills" / "critic" / "coordinator.md")
        assert "consolidation refuses" not in coordinator
        assert "rewrite that partial and re-run consolidate" in flat(_CRITIC_SKILL)
        building = flat(ROOT / "methodology" / "building.md")
        assert "follow the remedy the refusal prints" in building
        assert "re-invoke" not in building
        hook = (ROOT / "bin" / "prawduct-hook").read_text(encoding="utf-8")
        start = hook.index("CRITIC REVIEW (consolidation failed)") - 1  # its opening quote
        literals = re.findall(r'"((?:[^"\\]|\\.)*)"', hook[start:hook.index("))", start)])
        blocker = " ".join("".join(literals).replace("\\n", " ").split())
        assert "Follow the remedy it names" in blocker, blocker
        assert "re-run the review" not in blocker, blocker
        assert "is refused while this complete roster is on disk" in blocker, blocker


def _seed_prior_review_with_blocker(repo: Path, head: str, **overrides) -> str:
    """Run a full consolidation that leaves one blocking finding in the store
    and the cache pointing at its fact. Returns the prior review's fact id.
    Pass real tree SHAs via ``overrides`` when a later begin-side dispatch
    will resolve them through git (the defaults are fakes)."""
    _set_marker(repo)
    _write_manifest(repo, head, id="rev-prior-0001", **overrides)
    _full_roster_partials(repo, head, findings_by_role={
        "correctness": [{"name": "Broken invariant", "goal": "Nothing Is Broken",
                         "severity": "blocking", "recommendation": "Fix it",
                         "files": ["src/app.py"]}],
    })
    result = _run_consolidate(repo)
    assert result.returncode == 0, f"seed failed: {result.stderr!r}"
    return "rev-prior-0001"


class TestResolutionFacts:
    def test_verify_resolutions_appends_resolution_fact(self, tmp_path):
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        prior_id = _seed_prior_review_with_blocker(repo, head)

        _set_marker(repo)
        _write_manifest(
            repo, head, id="rev-verify-0002", mode=VERIFY_MODE,
            roster=["reviewer"],
        )
        _write_partial(repo, "reviewer", head, resolutions=[
            {"review_id": prior_id, "fid": "R-1", "disposition": "fixed"}
        ])
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert "1 resolution fact(s)" in result.stdout

        resolutions = _store_facts(repo, "resolution")
        assert len(resolutions) == 1
        body = resolutions[0]["body"]
        assert body["finding"] == {"review_id": prior_id, "fid": "R-1"}
        assert body["disposition"] == "fixed"
        assert body["verified_by"] == "rev-verify-0002"
        assert body["at_tree"] == "headtree000000000000"

    def test_resolution_fact_append_is_idempotent(self, tmp_path):
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        prior_id = _seed_prior_review_with_blocker(repo, head)
        for _ in range(2):  # replay the whole verify dispatch (crash window)
            _set_marker(repo)
            _write_manifest(repo, head, id="rev-verify-0002", mode=VERIFY_MODE,
                            roster=["reviewer"])
            _write_partial(repo, "reviewer", head, resolutions=[
                {"review_id": prior_id, "fid": "R-1", "disposition": "fixed"}
            ])
            assert _run_consolidate(repo).returncode == 0
        # 1 prior review + 1 verify review + 1 resolution — no dupes.
        assert len(_store_lines(repo)) == 3
        assert len(_store_facts(repo, "resolution")) == 1

    def test_resolutions_outside_verify_mode_fail_closed(self, tmp_path):
        """Resolution facts WEAKEN gates (they unblock findings), so only the
        flow designed to produce them may. A final-mode partial carrying
        resolutions is off-protocol → loud error, nothing persisted."""
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        prior_id = _seed_prior_review_with_blocker(repo, head)

        _set_marker(repo)
        _write_manifest(repo, head, id="rev-final-0002")  # final mode
        _full_roster_partials(repo, head)
        _write_partial(repo, "correctness", head, resolutions=[
            {"review_id": prior_id, "fid": "R-1", "disposition": "fixed"}
        ])
        result = _run_consolidate(repo)
        assert result.returncode == 1
        assert "verify-resolutions" in result.stderr
        assert len(_store_facts(repo, "resolution")) == 0

    def test_observations_at_the_boundary_persist(self, tmp_path):
        """Renegotiated contract (#1128): this pin used to REFUSE an
        `observations` array from a boundary dispatch, because the boundary
        rated every item it found as a finding — NOTE included — and an array
        outside `findings` there read as severity laundering. NOTE is no longer
        a finding severity at any stage, so what a boundary reviewer would have
        rated NOTE has exactly one home: `observations`. BLOCKING and WARNING
        still cannot go there — a WARNING is a finding at the boundary, and
        `_validate_observations` refuses a `blocking` one outright."""
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")

        _set_marker(repo)
        _write_manifest(repo, head, id="rev-cumul-0002", mode=CUMULATIVE_MODE,
                        stage="boundary")
        _full_roster_partials(repo, head)
        _write_partial(repo, "correctness", head, observations=[
            {"name": "Prose could be tighter", "goal": "Nothing Is Unintended",
             "recommendation": "Tighten it"}
        ])
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        fact = _store_facts(repo, "review")[0]
        assert [o["title"] for o in fact["body"]["observations"]] == [
            "Prose could be tighter"
        ]
        assert fact["body"]["counts"] == {"blocking": 0, "warning": 0, "note": 0}

    @pytest.mark.parametrize("mode,stage,promoted", [
        (CUMULATIVE_MODE, "boundary", True), (FINAL_MODE, "inner", False),
    ])
    def test_a_warning_rated_observation_keeps_its_rating_at_the_boundary(
        self, tmp_path, mode, stage, promoted
    ):
        """At the boundary a WARNING is a finding, so an observation its
        reviewer rated `warning` is promoted into `findings` at that severity —
        the stricter reading — rather than having the rating silently dropped
        and the review closing 0/0. At the inner stage a WARNING is an
        observation by the stage rule, so it stays one."""
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _set_marker(repo)
        _write_manifest(repo, head, id="rev-rated-obs-1", mode=mode, stage=stage)
        _full_roster_partials(repo, head)
        _write_partial(repo, "design", head, observations=[
            {"name": "Coupling", "goal": "The Design Is Sound", "severity": "warning",
             "recommendation": "Split the module", "files": ["src/app.py"]},
        ])
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        body = _store_facts(repo, "review")[0]["body"]
        if promoted:
            assert [(f["title"], f["severity"]) for f in body["findings"]] == [
                ("Coupling", "warning")]
            assert body["observations"] == []
            assert "promoted" in result.stderr
        else:
            assert body["findings"] == []
            assert [o["title"] for o in body["observations"]] == ["Coupling"]

    def test_a_blocking_observation_at_the_boundary_still_fails_closed(self, tmp_path):
        """What stays refused once the boundary accepts observations: an item
        its reviewer rated BLOCKING. Nothing gates on an observation, so one
        recorded there would read as handled while blocking nothing."""
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")

        _set_marker(repo)
        _write_manifest(repo, head, id="rev-cumul-0003", mode=CUMULATIVE_MODE,
                        stage="boundary")
        _full_roster_partials(repo, head)
        _write_partial(repo, "correctness", head, observations=[
            {"name": "Auth bypass", "goal": "Nothing Is Broken",
             "severity": "blocking", "recommendation": "Fix it"}
        ])
        result = _run_consolidate(repo)
        assert result.returncode == 1
        assert "finding, never an observation" in result.stderr
        assert len(_store_facts(repo, "review")) == 0

    @pytest.mark.parametrize("mode,stage", [
        (CUMULATIVE_MODE, "boundary"), (FINAL_MODE, "inner"),
    ])
    def test_a_note_finding_is_recorded_as_an_observation(self, tmp_path, mode, stage):
        """NOTE is not a finding severity at any stage (#1128), and a partial
        carrying one is not refused: a reviewer on an older protocol still
        writes one, and a refusal would cost a whole round to move an item that
        gates nothing. The item is recorded as an observation, minus its
        rating, and the run says so. The control: a WARNING in the same partial
        stays a finding, so this is not a blanket demotion."""
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        item = {"name": "Wording", "goal": "Everything Is Coherent",
                "recommendation": "Tighten it"}
        kept = {"name": "Stale artifact", "goal": "Everything Is Coherent",
                "recommendation": "Update it", "severity": "warning"}

        _set_marker(repo)
        _write_manifest(repo, head, id="rev-note-0001", mode=mode, stage=stage)
        _full_roster_partials(repo, head)
        _write_partial(repo, "design", head, findings=[{**item, "severity": "note"}, kept])
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert "rated `note` as observations" in result.stderr
        [fact] = _store_facts(repo, "review")
        severities = [f["severity"] for f in fact["body"]["findings"]]
        assert "note" not in severities
        if stage == "boundary":
            assert severities == ["warning"]
        observed = [o.get("title") or o.get("name") for o in fact["body"]["observations"]]
        assert "Wording" in observed
        assert all("severity" not in o for o in fact["body"]["observations"])

    def test_observations_from_an_inner_stage_final_persist(self, tmp_path):
        """The half the old pin forbade: an inner-stage `final` demotes what it
        would have rated below the inner BLOCKING set, and the fact carries it
        beside an honest 0/0/0 — the items are recorded, answerable, and
        counted by nothing."""
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")

        _set_marker(repo)
        _write_manifest(repo, head, id="rev-final-0002", stage="inner")  # final mode
        _full_roster_partials(repo, head)
        _write_partial(repo, "correctness", head, observations=[
            {"name": "Error path untested", "goal": "Nothing Is Missing",
             "recommendation": "Add the error case"},
            {"name": "Substring assertion", "goal": "Nothing Is Broken",
             "recommendation": "Assert the exact output"},
        ])
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        fact = _store_facts(repo, "review")[0]
        assert fact["body"]["stage"] == "inner"
        assert fact["body"]["counts"] == {"blocking": 0, "warning": 0, "note": 0}
        assert [o["title"] for o in fact["body"]["observations"]] == [
            "Error path untested", "Substring assertion",
        ]

    def test_a_manifest_without_a_stage_consolidates_observations(self, tmp_path):
        """Renegotiated contract: a manifest written before the `stage` field
        existed (a restored archive, a leftover the backstop consolidates) used
        to be gated by its mode — an old `cumulative` refused the array. The
        array is accepted from every stage now that `note` is no longer a
        finding severity, so both old manifests consolidate, and the fact
        records the absent stage as absent rather than inventing one."""
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        obs = [{"name": "Tighter prose", "goal": "Nothing Is Unintended",
                "recommendation": "Tighten"}]

        _set_marker(repo)
        _write_manifest(repo, head, id="rev-old-cumul", mode=CUMULATIVE_MODE)
        manifest = json.loads((_partials_dir(repo) / "manifest.json").read_text())
        assert "stage" not in manifest
        _full_roster_partials(repo, head)
        _write_partial(repo, "design", head, observations=obs)
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert len(_store_facts(repo, "review")[0]["body"]["observations"]) == 1

        cc.remove_partials(repo / ".prawduct")
        _set_marker(repo)
        _write_manifest(repo, head, id="rev-old-final")  # final, no stage key
        _full_roster_partials(repo, head)
        _write_partial(repo, "design", head, observations=obs)
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        fact = next(f for f in _store_facts(repo, "review") if f["id"] == "rev-old-final")
        assert fact["body"]["stage"] is None  # recorded as absent, never invented
        assert len(fact["body"]["observations"]) == 1

    def test_observations_that_judge_a_named_fix_persist_from_a_verify_dispatch(self, tmp_path):
        """The path that must work: a verify pass's demoted items reach the
        review fact with ids a builder can answer against — when they judge a
        NAMED fix. Renegotiated 2026-10-13 (empty-verify-rounds): a verify
        observation about anything else (here, a helper's name) was what the
        builder fixed next, buying the following verify round, so in this mode
        one must carry `about: {review_id, fid}` and one without it is dropped.
        Kept invariant: what survives is recorded with an answerable `O-n` id."""
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _seed_prior_review_with_blocker(repo, head)

        _set_marker(repo)
        _write_manifest(repo, head, id="rev-verify-0002", mode=VERIFY_MODE,
                        roster=["reviewer"])
        _write_partial(repo, "reviewer", head, observations=[
            {"name": "The helper reads as a verb", "goal": "Nothing Is Unintended",
             "recommendation": "Rename it"},
            {"name": "The fix guards one caller of two", "goal": "Nothing Is Broken",
             "recommendation": "Guard the second caller too",
             "about": {"review_id": "rev-prior-0001", "fid": "R-1"}},
        ])
        result = _run_consolidate(repo)
        assert result.returncode == 0, result.stderr
        fact = [f for f in _store_facts(repo, "review")
                if f["id"] == "rev-verify-0002"][0]
        assert [(o["oid"], o["title"]) for o in fact["body"]["observations"]] == [
            ("O-1", "The fix guards one caller of two")
        ]
        assert "dropped 1 observation(s)" in result.stderr
        assert fact["body"]["counts"] == {"blocking": 0, "warning": 0, "note": 0}

    def test_resolution_of_unknown_finding_fails_closed(self, tmp_path):
        """A resolution must reference a finding the store actually holds —
        a hallucinated (review_id, fid) would otherwise persist as a silent
        no-op the operator reads as 'resolved'."""
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _seed_prior_review_with_blocker(repo, head)

        _set_marker(repo)
        _write_manifest(repo, head, id="rev-verify-0002", mode=VERIFY_MODE,
                        roster=["reviewer"])
        _write_partial(repo, "reviewer", head, resolutions=[
            {"review_id": "rev-prior-0001", "fid": "R-99", "disposition": "fixed"}
        ])
        result = _run_consolidate(repo)
        assert result.returncode == 1
        assert "does not hold" in result.stderr
        assert len(_store_facts(repo, "resolution")) == 0
        # Manifest left in place for the corrected retry.
        assert (repo / PARTIALS_REL / "manifest.json").is_file()


# ---------------------------------------------------------------------------
# Integration: an inherited red baseline is waived by consolidate (#900)
# ---------------------------------------------------------------------------


class TestFailedTestsOnAFinding:
    def _with(self, value) -> dict:
        return _partial("reviewer", "abc", findings=[
            {"name": "Suite red", "goal": "Nothing Is Broken", "severity": "blocking",
             "recommendation": "Fix", "failed_tests": value}
        ])

    @pytest.mark.parametrize("value", [["t1"], ["t1", "t2"], [], None])
    def test_a_list_of_ids_or_nothing_is_valid(self, value):
        ok, reason = cc.validate_partial(self._with(value))
        assert ok, reason

    @pytest.mark.parametrize("value", ["t1", [""], ["t1", "  "], ["t1", 5], {"t1": 1}, 5])
    def test_anything_else_fails_validation(self, value):
        ok, reason = cc.validate_partial(self._with(value))
        assert not ok
        assert "failed_tests" in reason

    def test_the_ids_reach_the_review_fact(self):
        partial = self._with(["t1"])
        (finding,) = cc.merge_findings([partial])
        assert finding["failed_tests"] == ["t1"]
        (bare,) = cc.merge_findings([self._with(None)])
        assert "failed_tests" not in bare


class TestAnInheritedFailureIsWaivedByConsolidate:
    """A branch whose base is already red is not charged a verify round for it.

    The finding stays BLOCKING on the review fact. Consolidate writes a
    `waived` resolution fact with `origin: inherited-baseline` only when the
    newest test-run on the merge-base TREE lists every id the finding names —
    and in every other case writes nothing, so the finding blocks as before.
    """

    def _blocker(self, tests=("t1",)) -> dict:
        finding = {"name": "Suite red", "goal": "Nothing Is Broken",
                   "severity": "blocking", "recommendation": "Fix the failing test",
                   "files": ["src/app.py"]}
        if tests is not None:
            finding["failed_tests"] = list(tests)
        return finding

    def _branch(self, tmp_path) -> tuple[Path, str]:
        """`main` is the base; `feat/work` is cut from it. Returns the repo and
        the merge-base's tree."""
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _commit_file(repo, ".prawduct/project-state.yaml", "project_name: t\n", "seed")
        base_tree = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        _git(repo, "checkout", "-b", "feat/work", "--quiet")
        return repo, base_tree

    def _run_on(self, repo, tree, failed_tests=None, **extra) -> str:
        body = {"tree": tree, "passed": 3, "failed": len(failed_tests or []),
                "skipped": 0, "duration_seconds": 1.0, "source": "run", **extra}
        if failed_tests:
            body["failed_tests"] = list(failed_tests)
        out = evidence.append_test_run(repo, body)
        assert out["status"] == "appended", out
        return out["id"]

    _AUTO = object()

    def _review(self, repo, findings, *, head_failed=_AUTO, content="x = 2\n",
                head_extra=None) -> tuple[subprocess.CompletedProcess, dict]:
        """Dispatch a chunk review of ``content``, record the reviewed tree's
        own suite run, and consolidate ``findings``.

        ``head_failed`` is that run's failing ids — by default exactly the ids
        the BLOCKING findings name, the honest run the reviewer copied them
        from — or ``None`` for no run on the reviewed tree at all."""
        (repo / "src/app.py").write_text(content)
        begin = _run_begin(repo, "--mode", "chunk")
        assert begin.returncode == 0, f"stderr={begin.stderr!r}"
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        assert manifest["roster"] == ["reviewer"]
        if head_failed is self._AUTO:
            head_failed = sorted({t for f in findings if f.get("severity") == "blocking"
                                  for t in f.get("failed_tests") or []})
        if head_failed is not None:
            self._run_on(repo, manifest["head_tree"], head_failed, **(head_extra or {}))
        _write_partial(repo, "reviewer", manifest["commit_reviewed"], findings=findings)
        done = _run_consolidate(repo)
        assert done.returncode == 0, f"stderr={done.stderr!r}"
        return done, manifest

    def _waivers(self, repo) -> list[dict]:
        return [f for f in _store_facts(repo, "resolution")
                if (f.get("body") or {}).get("origin") == cc.INHERITED_BASELINE_ORIGIN]

    def _commit(self, repo) -> None:
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "the reviewed work", "--quiet")

    def test_a_failure_the_base_run_lists_is_waived_and_the_gate_passes(self, tmp_path):
        repo, base_tree = self._branch(tmp_path)
        run_id = self._run_on(repo, base_tree, ["t1"])
        done, manifest = self._review(repo, [self._blocker()])

        review = _store_facts(repo, "review")[-1]
        (finding,) = review["body"]["findings"]
        assert finding["severity"] == "blocking"  # the rating stays
        assert finding["failed_tests"] == ["t1"]
        assert review["body"]["counts"]["blocking"] == 1

        (waiver,) = self._waivers(repo)
        rid = manifest["id"]
        assert waiver["id"] == f"{rid}:{rid}:{finding['fid']}"
        body = waiver["body"]
        assert body["finding"] == {"review_id": rid, "fid": finding["fid"]}
        assert body["disposition"] == "waived"
        assert body["verified_by"] == rid
        assert body["at_tree"] == manifest["head_tree"]
        assert body["base_run"] == run_id
        assert run_id in body["rationale"] and "t1" in body["rationale"]
        assert f"waived {finding['fid']}" in done.stderr

        # The builder's carriers do not send it to fix what it did not cause.
        cache = json.loads((repo / FINDINGS_REL).read_text())
        assert "waived as inherited" in cache["next_action"]
        assert "0 blocking" in cache["next_action"]
        assert "must be resolved" not in cache["summary"]
        assert "waived as inherited" in done.stdout

        self._commit(repo)
        assert gates.branch_coverage_verdict(repo)["status"] == "covered"
        assert gates.session_review_verdict(repo)["status"] == "covered"
        gate = run_hook(
            "check-cumulative-critic",
            cwd=str(repo),
            env={**_git_env(repo), "CLAUDE_PLUGIN_ROOT": str(ROOT)},
        )
        assert gate.returncode == 0, f"stdout={gate.stdout!r} stderr={gate.stderr!r}"

    def _assert_no_waiver_and_still_blocks(self, repo, done, why=None,
                                           gate="blocked") -> None:
        """No waiver is written and the finding blocks as before. ``why`` is a
        fragment of the one stderr line that says why the waiver did not fire
        (``None`` for a finding that never asked for one: it names no test).
        ``gate`` is the branch verdict expected after committing — ``blocked``,
        or a stricter refusal the fixture itself causes; ``None`` on ``main``,
        where the branch span is empty and the verdict says nothing."""
        assert self._waivers(repo) == []
        assert _store_facts(repo, "resolution") == []
        assert "critic-consolidate: waived " not in done.stderr
        refusals = [ln for ln in done.stderr.splitlines() if "not waived as inherited" in ln]
        cache = json.loads((repo / FINDINGS_REL).read_text())
        not_waived = [f["not_waived"] for f in cache["findings"] if "not_waived" in f]
        if why is None:
            assert refusals == [], done.stderr
            assert not_waived == [], cache
        else:
            (line,) = refusals
            assert why in line, line
            # The reason rides the cache entry too: on a roster, consolidation
            # runs inside SubagentStop and its stderr reaches nobody.
            (reason,) = not_waived
            assert why in reason, reason
        assert cache["next_action"].startswith("1 BLOCKING")
        if gate is not None:
            self._commit(repo)
            assert gates.branch_coverage_verdict(repo)["status"] == gate

    def test_an_id_the_base_run_lacks_is_not_waived(self, tmp_path):
        repo, base_tree = self._branch(tmp_path)
        self._run_on(repo, base_tree, ["t1"])
        done, _ = self._review(repo, [self._blocker(("t1", "t2"))])
        self._assert_no_waiver_and_still_blocks(repo, done, why="t2")

    def test_no_run_on_the_merge_base_tree_waives_nothing(self, tmp_path):
        repo, base_tree = self._branch(tmp_path)
        other = _git(repo, "rev-parse", "HEAD~1^{tree}").stdout.strip()
        self._run_on(repo, other, ["t1"])  # the control: a red run, on another tree
        done, _ = self._review(repo, [self._blocker()])
        self._assert_no_waiver_and_still_blocks(repo, done, why=base_tree[:12])
        # Recording the base run now cannot reach back to this finding, so the
        # reason names the round that clears it rather than inviting a re-record.
        (entry,) = json.loads((repo / FINDINGS_REL).read_text())["findings"]
        assert "clears through verify-resolutions" in entry["not_waived"], entry

    def test_the_reason_reaches_the_cache_when_subagent_stop_consolidates(self, tmp_path):
        """On a roster, `critic-consolidate` runs inside SubagentStop, which
        exits 0 and whose stderr nobody reads. The reason must still reach the
        builder, on the finding's cache entry."""
        repo, base_tree = self._branch(tmp_path)
        self._run_on(repo, base_tree, ["t1"])
        (repo / "src/app.py").write_text("x = 2\n")
        begin = _run_begin(repo, "--mode", "chunk")
        assert begin.returncode == 0, f"stderr={begin.stderr!r}"
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        self._run_on(repo, manifest["head_tree"], ["t1", "t2"])
        _write_partial(repo, "reviewer", manifest["commit_reviewed"],
                       findings=[self._blocker(("t1", "t2"))])
        hook = run_hook(
            "subagent-stop",
            cwd=str(repo),
            env={**_git_env(repo), "CLAUDE_PLUGIN_ROOT": str(ROOT)},
            input=json.dumps({"cwd": str(repo), "agent_type": "prawduct:critic-reviewer"}),
        )
        assert hook.returncode == 0, hook.stderr
        assert self._waivers(repo) == []
        (entry,) = json.loads((repo / FINDINGS_REL).read_text())["findings"]
        assert "t2" in entry.get("not_waived", ""), entry

    def test_a_newer_green_run_on_the_base_tree_supersedes_an_older_red_one(self, tmp_path):
        repo, base_tree = self._branch(tmp_path)
        self._run_on(repo, base_tree, ["t1"])
        green = self._run_on(repo, base_tree)  # green, and newer
        done, _ = self._review(repo, [self._blocker()])
        self._assert_no_waiver_and_still_blocks(repo, done, why=green)

    def test_a_finding_naming_no_tests_is_not_waived(self, tmp_path):
        repo, base_tree = self._branch(tmp_path)
        self._run_on(repo, base_tree, ["t1"])
        done, _ = self._review(repo, [self._blocker(tests=None)])
        self._assert_no_waiver_and_still_blocks(repo, done)

    def test_a_run_on_the_base_head_with_a_different_tree_proves_nothing(self, tmp_path):
        repo, base_tree = self._branch(tmp_path)
        head = _git(repo, "rev-parse", "HEAD").stdout.strip()
        dirty = _git(repo, "rev-parse", "HEAD~1^{tree}").stdout.strip()
        self._run_on(repo, dirty, ["t1"], head=head)
        done, _ = self._review(repo, [self._blocker()])
        self._assert_no_waiver_and_still_blocks(repo, done, why=base_tree[:12])

    # -- R-1: the "base" must be before the reviewed work ----------------------

    def test_work_committed_on_the_base_branch_is_not_its_own_baseline(self, tmp_path):
        """HEAD on `main`, base `main`, and the reviewed interval holds a commit
        made straight onto `main` (an interval that starts at an earlier
        reviewed state — the shape a frontier or verify-resolutions interval
        takes): the merge-base IS HEAD, so the builder's own red record of
        HEAD's tree would read as the base's run of the work that broke t1.

        The manifest is written by hand because `critic-begin` on `main` never
        starts a chunk interval behind the merge-base today; the guard is on
        the property, not on which begin path can produce it."""
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        start = _commit_file(repo, ".prawduct/project-state.yaml", "project_name: t\n", "seed")
        head = _commit_file(repo, "src/other.py", "y = 1\n", "the work that broke t1, on main")
        head_tree = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        self._run_on(repo, head_tree, ["t1"])  # the builder's own red record
        (repo / "src/app.py").write_text("x = 3\n")
        reviewed = evidence.capture_tree(repo)["tree"]
        assert reviewed != head_tree  # isolates this guard from the tree-equality one
        self._run_on(repo, reviewed, ["t1"])
        _set_marker(repo)
        _write_manifest(
            repo, head, roster=["reviewer"], base_commit=start,
            base_tree=_git(repo, "rev-parse", f"{start}^{{tree}}").stdout.strip(),
            head_tree=reviewed,
        )
        _write_partial(repo, "reviewer", head, findings=[self._blocker()])
        done = _run_consolidate(repo)
        assert done.returncode == 0, done.stderr
        self._assert_no_waiver_and_still_blocks(repo, done, why="merge-base is HEAD", gate=None)

    def test_uncommitted_work_on_the_base_branch_keeps_its_waiver(self, tmp_path):
        """The control, and the ordinary case: on `main` the merge-base is HEAD
        too, but a chunk review of uncommitted work starts its interval AT
        HEAD, so HEAD's tree genuinely is the tree before the reviewed work."""
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        head = _commit_file(repo, ".prawduct/project-state.yaml", "project_name: t\n", "seed")
        self._run_on(repo, _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip(), ["t1"])
        _, manifest = self._review(repo, [self._blocker()])
        assert manifest["base_commit"] == head
        assert len(self._waivers(repo)) == 1

    def test_a_reviewed_tree_equal_to_the_base_tree_is_not_its_own_baseline(self, tmp_path):
        """The branch moved (merge-base is not HEAD) but the reviewed tree is the
        base tree byte for byte: the base run is a run of the reviewed work."""
        repo, base_tree = self._branch(tmp_path)
        _commit_file(repo, "src/app.py", "x = 2\n", "the work")
        self._run_on(repo, base_tree, ["t1"])
        done, manifest = self._review(repo, [self._blocker()], content="x = 1\n")
        assert manifest["head_tree"] == base_tree  # the precondition, not a skip
        self._assert_no_waiver_and_still_blocks(repo, done, why="is the reviewed tree")

    def test_the_moving_head_parent_fallback_is_not_a_baseline(self, tmp_path):
        """No `origin/main`, no `main`, no `base_branch:` — the base falls through
        to `HEAD~1`, so the "base" is this branch's own previous commit."""
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _commit_file(repo, ".prawduct/project-state.yaml", "project_name: t\n", "seed")
        _git(repo, "branch", "-m", "master")
        parent_tree = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        _commit_file(repo, "src/other.py", "y = 1\n", "the work that broke t1")
        assert coverage.resolve_merge_base_tree(repo)["moving"] is True
        self._run_on(repo, parent_tree, ["t1"])
        done, _ = self._review(repo, [self._blocker()])
        self._assert_no_waiver_and_still_blocks(repo, done, why="HEAD~1")

    # -- R-2: the reviewed tree's own run must be wholly accounted for --------

    def test_no_suite_run_on_the_reviewed_tree_waives_nothing(self, tmp_path):
        repo, base_tree = self._branch(tmp_path)
        self._run_on(repo, base_tree, ["t1"])
        done, manifest = self._review(repo, [self._blocker()], head_failed=None)
        self._assert_no_waiver_and_still_blocks(repo, done, why=manifest["head_tree"][:12])

    def test_a_capped_failure_list_on_the_reviewed_tree_waives_nothing(self, tmp_path):
        """120 failures, 100 ids recorded: the hidden 20 may be new ones the
        branch caused, so the visible ids matching the base proves nothing."""
        repo, base_tree = self._branch(tmp_path)
        self._run_on(repo, base_tree, ["t1"])
        done, _ = self._review(repo, [self._blocker()], head_failed=["t1"],
                               head_extra={"failed": 120})
        self._assert_no_waiver_and_still_blocks(repo, done, why="120")

    def test_a_new_failure_no_blocker_names_keeps_the_inherited_one_blocking(self, tmp_path):
        """The reviewer named only the inherited subset of a mixed red suite:
        t2 is new, and nothing else on the record answers for it."""
        repo, base_tree = self._branch(tmp_path)
        self._run_on(repo, base_tree, ["t1"])
        done, _ = self._review(repo, [self._blocker()], head_failed=["t1", "t2"])
        self._assert_no_waiver_and_still_blocks(repo, done, why="t2")

    def test_a_new_failure_another_blocker_names_leaves_the_inherited_one_waived(self, tmp_path):
        """The control: the same mixed suite, with t2 on the record as its own
        unwaived BLOCKING finding — t1 is waived, t2 still blocks, and the line
        says why t2's finding was not."""
        repo, base_tree = self._branch(tmp_path)
        self._run_on(repo, base_tree, ["t1"])
        new = {**self._blocker(("t2",)), "name": "A new failure"}
        done, manifest = self._review(repo, [self._blocker(), new])
        (waiver,) = self._waivers(repo)
        rid = manifest["id"]
        assert waiver["body"]["finding"] == {"review_id": rid, "fid": "R-1"}
        (line,) = [ln for ln in done.stderr.splitlines() if "not waived as inherited" in ln]
        assert "R-2" in line and "t2" in line
        cache = json.loads((repo / FINDINGS_REL).read_text())
        assert cache["next_action"].startswith("1 BLOCKING finding(s) (R-1)")
        self._commit(repo)
        assert gates.branch_coverage_verdict(repo)["status"] == "blocked"

    # -- R-4: the fail-closed error paths ---------------------------------------

    def test_a_test_run_from_a_newer_schema_waives_nothing(self, tmp_path):
        """That fact may be the newest run on the base tree — a green one."""
        repo, base_tree = self._branch(tmp_path)
        self._run_on(repo, base_tree, ["t1"])
        with open(evidence.store_path(repo), "a", encoding="utf-8") as handle:
            handle.write(json.dumps({
                "schema": 99, "kind": "test-run", "id": "run-future",
                "ts": "2030-01-01T00:00:00Z", "body": {"tree": base_tree},
            }) + "\n")
        done, _ = self._review(repo, [self._blocker()])
        # The gate refuses a store it cannot fully read, which is stricter still.
        self._assert_no_waiver_and_still_blocks(repo, done, why="newer plugin",
                                                gate="store-precheck")

    def test_a_failed_waiver_append_fails_closed_and_a_retry_heals(
        self, tmp_path, monkeypatch, capsys
    ):
        repo, base_tree = self._branch(tmp_path)
        self._run_on(repo, base_tree, ["t1"])
        (repo / "src/app.py").write_text("x = 2\n")
        assert _run_begin(repo, "--mode", "chunk").returncode == 0
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        self._run_on(repo, manifest["head_tree"], ["t1"])
        _write_partial(repo, "reviewer", manifest["commit_reviewed"],
                       findings=[self._blocker()])
        partial = _partials_dir(repo) / f"reviewer.{manifest['id']}.json"

        real_append = evidence.append_fact

        def refuse_resolutions(project_dir, kind, fact_id, body):
            if kind == "resolution":
                return {"status": "error", "reason": "disk full (injected)"}
            return real_append(project_dir, kind, fact_id, body)

        monkeypatch.setattr(evidence, "append_fact", refuse_resolutions)
        assert cc.consolidate(repo, trigger="explicit") == 1
        assert "could not append the inherited-baseline waiver" in capsys.readouterr().err
        assert self._waivers(repo) == []
        assert partial.is_file()  # kept, so a retry has something to consolidate

        monkeypatch.setattr(evidence, "append_fact", real_append)
        assert cc.consolidate(repo, trigger="explicit") == 0
        (waiver,) = self._waivers(repo)
        assert waiver["body"]["finding"]["review_id"] == manifest["id"]
        assert not partial.exists()

    # -- R-3 / R-5: every renderer reads the waiver from the facts -------------

    def test_an_ingesting_clone_renders_the_waiver_as_consolidation_does(self, tmp_path):
        repo, base_tree = self._branch(tmp_path)
        self._run_on(repo, base_tree, ["t1"])
        self._review(repo, [self._blocker()])
        consolidated = json.loads((repo / FINDINGS_REL).read_text())
        (repo / FINDINGS_REL).unlink()  # the clone has the facts, not the view

        facts = evidence.read_facts(repo)["facts"]
        review = _store_facts(repo, "review")[-1]
        anchor = evidence.review_anchor(review["body"])
        derived = cc.derive_branch_cache(repo / ".prawduct", facts, [anchor])
        assert derived["status"] == "derived", derived
        cache = json.loads((repo / FINDINGS_REL).read_text())
        assert cache["fact_id"] == consolidated["fact_id"]
        assert "must be resolved" not in cache["summary"]
        assert cache["next_action"].startswith("1 BLOCKING finding(s) (R-1)")
        assert "waived as inherited" in cache["next_action"]
        # Each carrier marks the entry, so a verify reviewer reading the prior
        # record can tell a waived blocker from an open one.
        for record in (consolidated, cache):
            (entry,) = record["findings"]
            assert entry["waived"] == cc.INHERITED_BASELINE_ORIGIN

    # -- R-11: the census and review-stats tell an inherited waiver apart ------

    def test_review_stats_counts_an_inherited_waiver_apart_from_a_judged_one(self, tmp_path):
        from lib import stats  # noqa: PLC0415

        repo, base_tree = self._branch(tmp_path)
        self._run_on(repo, base_tree, ["t1"])
        _, manifest = self._review(repo, [self._blocker()])
        rid = manifest["id"]
        store = evidence.read_facts(repo)
        assert _dispositions_mod.resolution_detail_index(store)[(rid, "R-1")] == (
            _dispositions_mod.STATE_WAIVED_INHERITED
        )
        assert stats.finding_outcome(store)((rid, "R-1")) == "waived_inherited"
        # The control: a verify pass's judged waiver of the same finding shape.
        judged = {"facts": [*store["facts"], {
            "kind": "resolution", "id": "judged",
            "body": {"finding": {"review_id": "rev-other", "fid": "R-1"},
                     "disposition": "waived", "verified_by": "rev-v",
                     "rationale": "accepted by the reviewer"},
        }]}
        assert stats.finding_outcome(judged)(("rev-other", "R-1")) == "waived"
        report = run_hook(
            "review-stats",
            "--json",
            cwd=str(repo),
            env={**_git_env(repo), "CLAUDE_PLUGIN_ROOT": str(ROOT)},
        )
        assert report.returncode == 0, report.stderr
        by_outcome = json.loads(report.stdout)["overall"]["dispositions"]["by_outcome"]
        assert by_outcome["waived_inherited"] == 1, by_outcome
        assert by_outcome["waived"] == 0, by_outcome

    def test_a_base_run_recorded_by_test_evidence_record_is_the_one_matched(self, tmp_path):
        """No injected fact: the run `building.md` asks for — `test-evidence
        record` in a clean checkout of the merge-base, here a detached worktree
        — is the one the waiver finds, because the store is clone-shared."""
        repo, base_tree = self._branch(tmp_path)
        base_wt = tmp_path / "base-wt"
        _git(repo, "worktree", "add", "--detach", "--quiet", str(base_wt), "main")
        # The record ignored, as a product repo's managed .gitignore has it: the
        # attempt's in-progress stub (#1178 R-8) is written before the tree is
        # captured, so an unignored one would make the run's tree not the base's.
        (repo / ".git" / "info" / "exclude").write_text(".prawduct/.test-evidence.json\n")
        report = tmp_path / "report.xml"  # outside both checkouts, so not in the tree
        report.write_text(
            '<?xml version="1.0" encoding="utf-8"?><testsuites><testsuite name="s" time="1">'
            '<testcase classname="c" name="t1"><failure/></testcase>'
            '<testcase classname="c" name="ok"/></testsuite></testsuites>'
        )
        from test_plugin_runtime import as_just_run  # noqa: PLC0415

        as_just_run(report)  # the run starts after the worktree it reads
        recorded = run_hook(
            "test-evidence",
            "record",
            "--from-junit",
            str(report),
            cwd=str(base_wt),
            env={**_git_env(repo), "CLAUDE_PLUGIN_ROOT": str(ROOT)},
        )
        (run,) = evidence.facts_of_kind(evidence.read_facts(repo), "test-run")
        assert run["body"]["tree"] == base_tree, recorded.stderr
        (failing,) = run["body"]["failed_tests"]

        self._review(repo, [self._blocker((failing,))])
        (waiver,) = self._waivers(repo)
        assert waiver["body"]["base_run"] == run["id"]

    def test_a_newer_narrowed_run_does_not_supersede_the_suite_run(self, tmp_path):
        """A scratch worktree's run of a few files is not the suite: it must
        not overrule the base's real run, as the freshness reader ignores it."""
        repo, base_tree = self._branch(tmp_path)
        run_id = self._run_on(repo, base_tree, ["t1"])
        self._run_on(repo, base_tree, narrowed=True, ceiling="pytest tests/x.py")
        self._review(repo, [self._blocker()])
        (waiver,) = self._waivers(repo)
        assert waiver["body"]["base_run"] == run_id

    def test_a_warning_naming_a_base_failure_gets_no_waiver(self, tmp_path):
        repo, base_tree = self._branch(tmp_path)
        self._run_on(repo, base_tree, ["t1"])
        self._review(repo, [{**self._blocker(), "severity": "warning"}])
        assert self._waivers(repo) == []

    def test_re_running_consolidate_appends_no_second_waiver(self, tmp_path):
        repo, base_tree = self._branch(tmp_path)
        self._run_on(repo, base_tree, ["t1"])
        _, manifest = self._review(repo, [self._blocker()])
        assert len(self._waivers(repo)) == 1
        lines_before = len(_store_lines(repo))
        # Replay the whole consolidation (the crash window): same manifest,
        # same partial, so the same deterministic ids.
        _set_marker(repo)
        (_partials_dir(repo) / "manifest.json").write_text(json.dumps(manifest))
        _write_partial(repo, "reviewer", manifest["commit_reviewed"],
                       findings=[self._blocker()])
        again = _run_consolidate(repo)
        assert again.returncode == 0, f"stderr={again.stderr!r}"
        assert len(self._waivers(repo)) == 1
        assert len(_store_lines(repo)) == lines_before
        # The replay still tells the builder the finding is waived.
        assert "waived as inherited" in again.stdout


# ---------------------------------------------------------------------------
# Integration: each appended fact goes onto the notes transport (#1052)
# ---------------------------------------------------------------------------


_NOTES_REF = "refs/notes/prawduct"


def _note_lines(repo: Path, commit: str) -> list[str]:
    proc = subprocess.run(
        ["git", "notes", "--ref", _NOTES_REF, "show", commit],
        cwd=str(repo), capture_output=True, text=True, env=_git_env(repo), timeout=10,
    )
    return [ln for ln in proc.stdout.splitlines() if ln.strip()] if proc.returncode == 0 else []


def _sent(lines: list[str]) -> list[str]:
    """Store lines as a note carries them (O-16): identical except the actor's
    locator fields — ``actor.worktree`` cut to its basename (these fixtures
    are no harness scratch tree, which would keep ``.claude/worktrees/<name>``),
    ``actor.session`` dropped. Derived by hand so the test states the contract."""
    out = []
    for line in lines:
        record = json.loads(line)
        actor = {k: v for k, v in record["actor"].items() if k != "session"}
        actor["worktree"] = Path(actor["worktree"]).name
        out.append(evidence.envelope_line({**record, "actor": actor}).rstrip("\n"))
    return out


class TestFactsAttachAsNotes:
    def test_a_review_and_its_resolution_are_attached_as_appended(self, tmp_path):
        """The two write sites: the review fact, then the resolution fact,
        each carried as its store line — less the actor's locator fields —
        onto the verifying round's anchor (`dispatch_commit` here — the
        manifests record `head_commit: null`)."""
        repo = tmp_path / "r"
        _init_repo(repo)
        c1 = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        prior_id = _seed_prior_review_with_blocker(repo, c1)
        assert _note_lines(repo, c1) == _sent(_store_lines(repo)), "the prior review's note"

        c2 = _commit_file(repo, "src/app.py", "x = 2\n", "fix")
        _set_marker(repo)
        _write_manifest(repo, c2, id="rev-verify-0002", mode=VERIFY_MODE, roster=["reviewer"])
        _write_partial(repo, "reviewer", c2, resolutions=[
            {"review_id": prior_id, "fid": "R-1", "disposition": "fixed"}
        ])
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        lines = _store_lines(repo)
        assert len(lines) == 3
        assert _note_lines(repo, c2) == _sent(lines[1:]), "the verify review, then its resolution"
        assert _note_lines(repo, c1) == _sent(lines[:1])
        assert "NOTE" not in result.stderr

    def test_a_note_that_cannot_be_written_never_fails_consolidation(self, tmp_path):
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        # A ref UNDER the notes ref's name makes git refuse to create it.
        _git(repo, "update-ref", f"{_NOTES_REF}/blocker", "HEAD")
        _set_marker(repo)
        _write_manifest(repo, head)
        _full_roster_partials(repo, head)
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert [f["id"] for f in _store_facts(repo, "review")] == [FAKE_REVIEW_ID]
        assert (repo / FINDINGS_REL).is_file()
        assert "git note was not written" in result.stderr
        assert _note_lines(repo, head) == []

    def test_a_retry_attaches_the_notes_a_failed_first_attempt_could_not_write(self, tmp_path):
        """Both write sites, on the already-appended path: the first attempt
        stores the verify review and its resolution but cannot write either
        note; the replayed dispatch finds both facts present and must still put
        them on the note — otherwise nothing in this clone ever re-sends them."""
        repo = tmp_path / "r"
        _init_repo(repo)
        c1 = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _git(repo, "update-ref", f"{_NOTES_REF}/blocker", "HEAD")
        prior_id = _seed_prior_review_with_blocker(repo, c1)
        c2 = _commit_file(repo, "src/app.py", "x = 2\n", "fix")

        def verify() -> subprocess.CompletedProcess:
            _set_marker(repo)
            _write_manifest(repo, c2, id="rev-verify-0002", mode=VERIFY_MODE, roster=["reviewer"])
            _write_partial(repo, "reviewer", c2, resolutions=[
                {"review_id": prior_id, "fid": "R-1", "disposition": "fixed"}
            ])
            return _run_consolidate(repo)

        first = verify()
        assert first.returncode == 0, f"stderr={first.stderr!r}"
        assert "git note was not written" in first.stderr
        assert _note_lines(repo, c2) == []

        _git(repo, "update-ref", "-d", f"{_NOTES_REF}/blocker")
        retry = verify()
        assert retry.returncode == 0, f"stderr={retry.stderr!r}"
        lines = _store_lines(repo)
        assert len(lines) == 3, "the retry appends nothing"
        assert _note_lines(repo, c2) == _sent(lines[1:]), "the verify review, then its resolution"
        assert "NOTE" not in retry.stderr
        # A third replay finds both lines on the note and writes nothing more.
        assert verify().returncode == 0
        assert _note_lines(repo, c2) == _sent(lines[1:])


# ---------------------------------------------------------------------------
# Integration: the span verdict rides the clean verify close
# ---------------------------------------------------------------------------


def _clean_verify(repo: Path, head: str) -> subprocess.CompletedProcess:
    """One clean `verify-resolutions` consolidation: no findings, no
    resolutions, nothing blocking. The close that says the review is over."""
    _set_marker(repo)
    _write_manifest(repo, head, id="rev-verify-0002", mode=VERIFY_MODE,
                    roster=["reviewer"])
    _write_partial(repo, "reviewer", head)
    result = _run_consolidate(repo)
    assert result.returncode == 0, f"stderr={result.stderr!r}"
    return result


class TestTheSpanVerdictRidesTheCleanVerifyClose:
    """End to end: the joined line reaches BOTH carriers, and only on the close
    it was scoped to.

    The unit tests pin what `span_clause` renders. These pin that consolidation
    asks the question at all — the wiring is where this defect lived for three
    weeks as a value the framework computed and nothing said.
    """

    def test_an_uncovered_branch_is_named_in_the_relayed_line_and_the_cache(
        self, tmp_path
    ):
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _git(repo, "checkout", "--quiet", "-b", "feature")
        head = _commit_file(repo, "src/feature.py", "y = 2\n", "f1")

        result = _clean_verify(repo, head)
        assert "branch is not covered" in result.stdout
        assert "1 commit(s) since main" in result.stdout
        # Both carriers, because the builder meets one or the other depending on
        # which path the review took.
        cache = json.loads((repo / ".prawduct" / ".critic-findings.json").read_text())
        assert "branch is not covered" in cache["next_action"]

    def test_a_covered_branch_says_so_instead(self, tmp_path):
        # A REAL span, with a review fact across it. The empty-span shape is a
        # different sentence and has its own case below — reaching the covered
        # arm through it would have pinned the wrong claim.
        from lib import evidence  # noqa: PLC0415 — lazy, matching the module's posture

        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        base_tree = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        _git(repo, "checkout", "--quiet", "-b", "feature")
        head = _commit_file(repo, "src/feature.py", "y = 2\n", "f1")
        head_tree = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        assert evidence.append_fact(
            repo, "review", "rev-spanning-0001",
            {"base_tree": base_tree, "head_tree": head_tree,
             "files_changed": ["src/feature.py"],
             "files_reviewed": ["src/feature.py"], "findings": []},
        )["status"] == "appended"

        result = _clean_verify(repo, head)
        assert "branch was covered" in result.stdout
        assert "1 commit(s) since main" in result.stdout
        assert "not covered" not in result.stdout

    def test_an_empty_span_gets_the_empty_span_sentence(self, tmp_path):
        # HEAD on the base branch itself. Composition says covered because
        # there is nothing to compose, and the headline must not turn that into
        # a claim about review evidence.
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")

        result = _clean_verify(repo, head)
        assert "nothing on this branch for a review to span" in result.stdout
        assert "branch was covered" not in result.stdout

    def test_every_other_mode_still_ships_the_text_it_shipped_before(self, tmp_path):
        # Scope: a `final` close is read as clearance too, but this chunk
        # deliberately changes one surface. A silent widening here would be a
        # requirement nobody wrote.
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _git(repo, "checkout", "--quiet", "-b", "feature")
        head = _commit_file(repo, "src/feature.py", "y = 2\n", "f1")

        _set_marker(repo)
        _write_manifest(repo, head, id="rev-final-0002")
        _full_roster_partials(repo, head)
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert "separate questions about coverage" in result.stdout
        # Derived from the renderer rather than typed: a `not in` on a phrase
        # nothing prints any more passes forever, so a typed literal goes
        # vacuous the moment the clause is reworded. Each arm's opening
        # sentence is what a widening would print.
        answer = {
            "resolved": {"base_branch": "main"},
            "verdict": {"path": ["t"], "unresolved": [{"fid": "R-1"}]},
        }
        for status in ("covered", "transferred", "blocked", "uncovered"):
            clause = cc.span_clause({**answer, "status": status}, 1)
            opening = clause.strip().split(":")[0]
            assert opening and opening in clause, status
            assert opening not in result.stdout, status


# ---------------------------------------------------------------------------
# Integration: critic-begin — the code-written manifest (D8)
# ---------------------------------------------------------------------------


class TestCriticBeginCLI:
    def test_bare_invocation_fails_with_skew_remedy(self, tmp_path):
        """No --mode = a stale cached skill driving a newer hook. Refuse AT
        DISPATCH with the reload remedy — not 4-10 minutes later when the
        consolidator rejects a hand-written manifest (C9 tier 3)."""
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        (repo / ".prawduct").mkdir()
        result = _run_begin(repo)
        assert result.returncode == 1
        assert "--mode is required" in result.stderr
        assert "reload" in result.stderr
        assert not (repo / PARTIALS_REL).exists()
        assert not (repo / MARKER_REL).is_file()

    def test_chunk_mode_dirty_tree(self, tmp_path):
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        (repo / ".prawduct").mkdir()
        (repo / "src/app.py").write_text("x = 2\n")  # the chunk's dirty diff
        status_before = _git(repo, "status", "--porcelain").stdout
        result = _run_begin(repo, "--mode", "chunk", "--chosen-by", "rule-4 chunk",
                            "--chunks", "03", "--scope", "demo")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        ok, reason = cc.validate_manifest(manifest)
        assert ok, reason  # round-trip: begin's manifest passes consolidate's validator
        assert manifest["mode"] == "chunk (lighter pass, not ready for push)"
        assert manifest["roster"] == ["reviewer"]  # chunk is always single-pass
        assert manifest["commit_reviewed"] == head
        assert manifest["base_commit"] == head
        assert manifest["head_commit"] is None  # dirty tree — not a commit
        assert manifest["base_tree"] != manifest["head_tree"]
        assert manifest["files_changed"] == ["src/app.py"]
        assert manifest["files_reviewed"] == ["src/app.py"]
        # Renegotiated in the open (#1051, ST8): a chunk id is now validated
        # against the plan it names a chunk OF, and `--scope demo` resolves to
        # no plan file here — so there is nothing `03` could be a chunk of, and
        # the review records `chunks: []` and says why in a note, rather than
        # carrying an id no reader can place. The scope still rides through.
        assert manifest["scope"] == "demo"
        assert manifest["chunks"] == []
        assert "no build plan resolves for this review, so the declared chunk(s) 03" in result.stderr
        # The marker is set (the session-mutation guard rides the dispatch).
        assert (repo / MARKER_REL).is_file()
        # And the working tree/index were not touched by the capture (R1) —
        # the only status delta is .prawduct/ turning visible (the manifest
        # landed in the previously-empty untracked dir).
        status_after = _git(repo, "status", "--porcelain").stdout
        delta = set(status_after.splitlines()) - set(status_before.splitlines())
        assert delta <= {"?? .prawduct/"}, f"capture mutated the session: {delta}"

    def test_final_small_single_pass_large_coordinator(self, tmp_path):
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        (repo / ".prawduct").mkdir()
        (repo / "src/app.py").write_text("x = 2\n")
        result = _run_begin(repo, "--mode", "final")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        assert manifest["roster"] == ["reviewer"], "1 file < threshold → single-pass"

        # Widen past the judgeable threshold — same mode now goes coordinator
        # on volume alone, with no risk surface anywhere in the diff.
        _abandon(repo)  # the first dispatch is live; abandon before re-dispatching
        for i in range(cc.COORDINATOR_JUDGEABLE_THRESHOLD):
            p = repo / f"src/mod_{i}.py"
            p.write_text(f"y = {i}\n")
        result = _run_begin(repo, "--mode", "final", "--tier", "escalate")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        assert manifest["roster"] == ["correctness", "design", "sustainability"]
        assert str(cc.COORDINATOR_JUDGEABLE_THRESHOLD) in manifest["roster_chosen_by"]
        assert manifest["tier"] == "escalate"


class TestStageReachesEveryReader:
    """`stage` is derived ONCE at dispatch and READ everywhere else — the
    manifest, the reviewer's signals line, the fact, the findings cache, the
    ledger event and `review-stats` (`nonfunctional-requirements.md`
    § Direction, *Review rigor is stage-keyed*; `architecture.md`: every fact
    has one home).

    The mode → stage table is the one home (`STAGE_OF_MODE`), and it IS the
    interval classification: `begin_review` picks the interval by mode, so
    `cumulative` (merge-base → HEAD) is the only boundary-stage dispatch and
    the three uncommitted/delta intervals are inner.
    """

    def test_the_one_home_maps_every_mode_token(self):
        assert cc.stage_of("chunk") == "inner"
        assert cc.stage_of("final") == "inner"
        assert cc.stage_of("verify-resolutions") == "inner"
        assert cc.stage_of("cumulative") == "boundary"
        # Every token the dispatcher accepts has a stage — a token added to one
        # table and not the other would dispatch a review no stage rule covers.
        assert set(cc.STAGE_OF_MODE) == set(cc.MODE_TOKEN_TO_VERBOSE)
        with pytest.raises(ValueError):
            cc.stage_of("thorough")

    def test_stage_of_manifest_reads_before_it_derives(self):
        recorded = _manifest_dict(mode=FINAL_MODE, stage="boundary")  # lies, deliberately
        assert cc.stage_of_manifest(recorded) == "boundary", (
            "a recorded stage is read as written — the reader never overrides "
            "the dispatch's answer with its own derivation"
        )
        absent = _manifest_dict(mode=CUMULATIVE_MODE)
        assert "stage" not in absent
        assert cc.stage_of_manifest(absent) == "boundary"
        assert cc.stage_of_manifest(_manifest_dict(mode=VERIFY_MODE)) == "inner"

    @pytest.mark.parametrize("field,bad,ok", [
        ("stage", "middle", "inner"),
        ("stage", 3, "boundary"),
        ("judgeable_files", -1, 0),
        ("judgeable_files", True, 4),
        ("judgeable_files", "3", 3),
        ("chunk_type", "", "doc-only"),
        ("signals", 7, "Stage: inner · Judgeable files: 1 · Type: code (default)"),
    ])
    def test_the_validator_types_the_new_keys_and_admits_their_absence(self, field, bad, ok):
        assert cc.validate_manifest(_manifest_dict(**{field: ok}))[0]
        assert cc.validate_manifest(_manifest_dict(**{field: None}))[0]
        base = _manifest_dict()
        assert field not in base and cc.validate_manifest(base)[0], (
            "a manifest written before the field existed must still validate"
        )
        valid, reason = cc.validate_manifest(_manifest_dict(**{field: bad}))
        assert not valid and field in reason

    def _dirty(self, tmp_path):
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        (repo / ".prawduct").mkdir()
        (repo / "src/app.py").write_text("x = 2\n")
        return repo

    def _manifest(self, repo):
        return json.loads((repo / PARTIALS_REL / "manifest.json").read_text())

    @pytest.mark.parametrize("mode", ["chunk", "final"])
    def test_an_uncommitted_diff_review_is_inner(self, tmp_path, mode):
        repo = self._dirty(tmp_path)
        result = _run_begin(repo, "--mode", mode)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        manifest = self._manifest(repo)
        assert manifest["stage"] == "inner"
        assert manifest["stage"] != "boundary"
        assert manifest["judgeable_files"] == 1
        assert manifest["signals"] == cc.signals_line(manifest)
        assert f"PRAWDUCT: signals — {manifest['signals']}" in result.stdout, (
            "the dispatch must print the line the coordinator copies"
        )

    def test_the_committed_bundle_review_is_boundary(self, tmp_path):
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _git(repo, "checkout", "-q", "-b", "feature/demo")
        _commit_file(repo, "src/feat.py", "z = 1\n", "feature work")
        (repo / ".prawduct").mkdir()
        result = _run_begin(repo, "--mode", "cumulative")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        manifest = self._manifest(repo)
        assert manifest["stage"] == "boundary"
        assert manifest["stage"] != "inner"
        assert manifest["signals"].startswith("Stage: boundary · ")

    def test_a_verify_pass_is_inner_whichever_head_it_anchors(self, tmp_path):
        """Both anchors — the working tree, and committed HEAD after a fix
        landed — are delta reviews against the prior fact's tree, never the
        merge-base, so both are inner. The committed-head arm is the one a
        reader might mistake for the boundary."""
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        head_tree = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        (repo / ".prawduct").mkdir()
        _seed_prior_review_with_blocker(repo, head, head_tree=head_tree, head_commit=head)
        _commit_file(repo, "src/app.py", "x = 2  # fixed\n", "fix blocker")
        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        manifest = self._manifest(repo)
        assert manifest["head_commit"] is not None  # the committed-head anchor
        assert manifest["stage"] == "inner"
        assert manifest["stage"] != "boundary"

    def test_the_signals_line_is_rendered_from_the_manifest(self):
        manifest = _manifest_dict(stage="inner", judgeable_files=3, chunk_type="doc-only")
        assert cc.signals_line(manifest) == "Stage: inner · Judgeable files: 3 · Type: doc-only"
        # Mutate the manifest, watch the line change — the line is a view of
        # these three fields and of nothing a coordinator could invent.
        manifest["stage"] = "boundary"
        assert cc.signals_line(manifest).startswith("Stage: boundary · ")
        manifest["judgeable_files"] = 12
        assert "Judgeable files: 12" in cc.signals_line(manifest)
        manifest["chunk_type"] = None
        assert cc.signals_line(manifest).endswith(f"Type: {cc.CHUNK_TYPE_DEFAULT_LABEL}")

    def test_the_chunk_type_is_read_from_the_plan_record_lint_graded(self, tmp_path):
        """The same plan and chunk `record_lint` resolved — never a second
        resolution. A plan declaring the scope with a `Type: doc-only` chunk
        renders that type; an undeclared one renders the protocol's default."""
        repo = self._dirty(tmp_path)
        (repo / ".prawduct" / "artifacts").mkdir(parents=True)
        (repo / ".prawduct" / "artifacts" / "build-plan-demo.md").write_text(
            "---\nartifact: build-plan\nscope: demo\n---\n\n# Plan\n\n## Status\n\n"
            "- [ ] Chunk 01: The chunk\n\n## Chunk 01: The chunk\n\n"
            "- **Type:** doc-only\n- **Description:** words.\n- **Deliverables:** `src/app.py`\n"
        )
        result = _run_begin(repo, "--mode", "chunk", "--scope", "demo", "--chunks", "01")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        manifest = self._manifest(repo)
        assert manifest["record_lint"]["plan_graded"].endswith("build-plan-demo.md")
        assert manifest["chunk_type"] == "doc-only"
        assert manifest["signals"].endswith("Type: doc-only")

    def test_stage_reaches_the_fact_the_cache_and_the_ledger(self, tmp_path):
        """One dispatch, end to end: the fact body, the derived cache and the
        `review.critic` ledger event all carry the stage the manifest recorded,
        and `review-stats --json` groups on it. Each hop is a different writer,
        so each is asserted; a stage that reached the fact and not the event
        would leave `by_stage` reading "(unrecorded)" forever."""
        repo = self._dirty(tmp_path)
        begin = _run_begin(repo, "--mode", "chunk", "--scope", "demo")
        assert begin.returncode == 0, f"stderr={begin.stderr!r}"
        manifest = self._manifest(repo)
        _write_partial(repo, "reviewer", manifest["commit_reviewed"], observations=[
            {"name": "Error path untested", "goal": "Nothing Is Missing",
             "recommendation": "Add the error case"},
        ])
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"

        fact = _store_facts(repo, "review")[0]
        assert fact["body"]["stage"] == "inner"
        record = json.loads((repo / FINDINGS_REL).read_text())
        assert record["stage"] == "inner"
        events = [json.loads(ln) for ln in (repo / LEDGER_REL).read_text().splitlines()
                  if '"review.critic"' in ln]
        assert len(events) == 1 and events[0]["review"]["stage"] == "inner"

        stats = run_hook(
            "review-stats",
            "--json",
            cwd=str(repo),
            env={**_git_env(repo), "CLAUDE_PLUGIN_ROOT": str(ROOT)},
        )
        assert stats.returncode == 0, stats.stderr
        by_stage = {e["stage"]: e for e in json.loads(stats.stdout)["by_stage"]}
        assert by_stage["inner"]["reviews"] == 1
        assert by_stage["inner"]["observations"] == 1
        assert "boundary" not in by_stage

    def test_the_ledger_event_joins_its_fact_so_review_stats_reads_the_disposition(self, tmp_path):
        """The join key, end to end through the real writers. `review-stats`
        matches a ledger event to its stored review by `review.fact_id` and a
        finding by `fid`; every unit test hand-writes both, so a hop that
        stopped carrying either would turn every review unjoined, silently."""
        repo = self._dirty(tmp_path)
        begin = _run_begin(repo, "--mode", "chunk", "--scope", "demo")
        assert begin.returncode == 0, f"stderr={begin.stderr!r}"
        manifest = self._manifest(repo)
        _write_partial(repo, "reviewer", manifest["commit_reviewed"], findings=[
            {"name": "Missing test", "goal": "Nothing Is Missing", "severity": "warning",
             "recommendation": "Add one", "files": ["a.py"]},
        ])
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"

        fact = _store_facts(repo, "review")[0]
        # `--scope demo` names no plan, so record-lint's cannot-run entry rides
        # in beside the reviewer's finding; the join is about the reviewer's.
        (finding,) = [f for f in fact["body"]["findings"] if f["title"] == "Missing test"]
        events = [json.loads(ln) for ln in (repo / LEDGER_REL).read_text().splitlines()
                  if '"review.critic"' in ln]
        assert len(events) == 1
        assert events[0]["review"]["fact_id"] == fact["id"]
        assert [f.get("fid") for f in events[0]["review"]["findings"]] == [
            f["fid"] for f in fact["body"]["findings"]
        ]

        env = {**_git_env(repo), "CLAUDE_PLUGIN_ROOT": str(ROOT)}
        filed = run_hook(
            "disposition",
            fact["id"],
            finding["fid"],
            "--file",
            "#1",
            cwd=str(repo),
            env=env,
        )
        assert filed.returncode == 0, filed.stderr
        stats = run_hook(
            "review-stats",
            "--json",
            cwd=str(repo),
            env=env,
        )
        assert stats.returncode == 0, stats.stderr
        block = json.loads(stats.stdout)["overall"]["dispositions"]
        assert (block["status"], block["joined_reviews"], block["unjoined_reviews"]) == (
            "available", 1, 0)
        assert block["by_outcome"]["filed"] == 1

    def test_the_fact_body_and_cache_carry_a_null_stage_for_an_old_manifest(self):
        body = cc.build_fact_body(_manifest_dict(), [_partial("reviewer", "abc123")])
        assert "stage" in body and body["stage"] is None
        record = cc.fact_to_cache_record({"ts": "2026-09-17T00:00:00Z", "body": body}, store=_NO_FACTS)
        assert "stage" in record and record["stage"] is None


class TestRosterKeyedToRiskSurface:
    """Roster derivation asks a RISK question, not a size question.

    Established by replaying all 82 final/cumulative review facts in the
    evidence store: keying to judgeable file count at any threshold would have
    sent 54% of historical blocking findings to a single reviewer, because the
    record-heavy diffs it demotes are governance diffs — 20 such reviews carried
    17 blocking findings, 13 pointing at code. See the roster config block in
    lib/critic_consolidate.py for the full table.
    """

    def _roster(self, tmp_path, files, mode="final", declare=True):
        """Roster for ``files``.

        ``declare=True`` writes a `risk_surfaces:` list that the test diffs do
        NOT match, so the repo has opted into the risk-keyed rule and the
        risk predicate is genuinely "on but not matched" — the state that
        exercises the judgeable-volume branch. ``declare=False`` leaves the
        repo undeclared, the as-scaffolded product case.
        """
        prawduct_dir = tmp_path / ".prawduct"
        prawduct_dir.mkdir(exist_ok=True)
        state = prawduct_dir / "project-state.yaml"
        if declare:
            state.write_text("risk_surfaces:\n  - untouched/by/these/tests/\n")
        elif state.exists():
            state.unlink()
        return cc._derive_roster(mode, list(files), prawduct_dir)

    def test_risk_surface_forces_coordinator_at_any_size(self, tmp_path):
        """A one-file gate-kernel change outranks every size rule.

        The live counter-example this rule exists for: the AST free-edge
        relaxation changed 3 judgeable files (5 total) and the coordinator
        returned 10 blocking findings, including "the gate can now relax itself
        with no way to detect it". Every judgeable-count rule reviews it
        single-pass.
        """
        roster, why = self._roster(tmp_path, ["plugin/lib/gates.py"], declare=False)
        assert roster == ["correctness", "design", "sustainability"], why
        assert "risk surface" in why

    def test_record_heavy_diff_is_not_demoted_when_it_touches_the_kernel(self, tmp_path):
        """The exact shape the rejected spec would have demoted: few judgeable
        files, many records — which is what a governance change looks like."""
        files = [
            "plugin/lib/gates.py",
            "plugin/lib/coverage_algebra.py",
            ".prawduct/backlog.md",
            ".prawduct/change-log.md",
            ".prawduct/artifacts/build-plan-x.md",
        ]
        roster, why = self._roster(tmp_path, files, declare=False)
        assert roster == ["correctness", "design", "sustainability"], why

    def test_no_risk_surface_below_threshold_is_single_pass(self, tmp_path):
        """The one band the replay clears: 5-11 judgeable files touching no
        risk surface is 13 historical coordinator reviews with ZERO blocking
        findings."""
        files = [f"src/mod_{i}.py" for i in range(8)]
        roster, why = self._roster(tmp_path, files)
        assert roster == ["reviewer"], why
        assert "judgeable" in why

    def test_volume_alone_escalates_at_the_threshold(self, tmp_path):
        n = cc.COORDINATOR_JUDGEABLE_THRESHOLD
        below, why_below = self._roster(tmp_path, [f"src/m{i}.py" for i in range(n - 1)])
        at, why_at = self._roster(tmp_path, [f"src/m{i}.py" for i in range(n)])
        assert below == ["reviewer"], why_below
        assert at == ["correctness", "design", "sustainability"], why_at

    def test_records_do_not_count_toward_the_volume_escalator(self, tmp_path):
        """Judgeability is the right question for the SIZE half — a diff of 30
        records with no code is not 30 files of review work. It is the wrong
        question for the RISK half, which is why risk is asked first."""
        files = [f".prawduct/artifacts/doc-{i}.md" for i in range(30)]
        roster, why = self._roster(tmp_path, files)
        assert roster == ["reviewer"], why

    def test_undeclared_repo_is_single_pass_below_the_volume_threshold(self, tmp_path):
        """The product case. An as-scaffolded product declares no
        `risk_surfaces:` and its boundary-patterns template yields no parseable
        paths, so nothing in its tree matches a surface — and below 12 judgeable
        files that is a single reviewer, the same as a declared repo whose diff
        matches nothing.

        It used to be three: a file-count fallback (coordinator at 5+ changed
        files) was retained for undeclared repos on the argument that "no
        surface matched" and "no signal to give" are indistinguishable at the
        match site. The stage-keyed rigor norm retired that argument — redundant
        review is a cost, not a margin — and the fallback was measured before
        it went (`tests/spikes/fallback_roster_yield.py`): the reviews it
        escalated found blockers at a lower per-review rate than the
        single-pass reviews beside them. Five files is the exact count the
        retired rule keyed on; a coordinator here is the fallback coming back.
        """
        for n in (2, 5, 6):
            files = [f"src/mod_{i}.py" for i in range(n)]
            roster, why = self._roster(tmp_path, files, declare=False)
            assert roster == ["reviewer"], (n, why)
            assert "judgeable" in why and "prior rule" not in why, why

    def test_undeclared_repo_still_escalates_on_volume(self, tmp_path):
        """Retiring the fallback removed one escalator, not both: volume alone
        still buys the coordinator at the threshold, declaration or not."""
        n = cc.COORDINATOR_JUDGEABLE_THRESHOLD
        roster, why = self._roster(
            tmp_path, [f"src/m{i}.py" for i in range(n)], declare=False
        )
        assert roster == ["correctness", "design", "sustainability"], why
        assert "judgeable" in why

    def test_a_declared_surface_touched_escalates_at_one_file(self, tmp_path):
        """The other surviving escalator, on a product's OWN declaration: one
        file under a declared surface outranks every size rule."""
        prawduct_dir = tmp_path / ".prawduct"
        prawduct_dir.mkdir(exist_ok=True)
        (prawduct_dir / "project-state.yaml").write_text(
            "risk_surfaces:\n  - src/payments/\n"
        )
        roster, why = cc._derive_roster(
            "final", ["src/payments/ledger.py"], prawduct_dir
        )
        assert roster == ["correctness", "design", "sustainability"], why
        assert "risk surface" in why

    def test_declared_empty_is_an_opt_out_for_matching_only(self, tmp_path):
        """Pins what `risk_surfaces: []` still means once the roster stops
        reading the declaration predicate.

        ``resolve_surfaces`` tests ``declared is not None``: an empty list is an
        exclusive opt-out, so the derived defaults and `boundary-patterns.md`
        paths stop matching — a one-file change to a gate-kernel path that
        escalates in an UNDECLARED repo reviews single-pass here. The volume
        escalator is not a surface and survives the opt-out.
        """
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "plugin"))
        from lib import risk as risk_mod

        prawduct_dir = tmp_path / ".prawduct"
        prawduct_dir.mkdir(exist_ok=True)
        (prawduct_dir / "project-state.yaml").write_text("risk_surfaces: []\n")

        surfaces, source = risk_mod.resolve_surfaces(prawduct_dir)
        assert surfaces == [] and source == risk_mod.SOURCE_DECLARED

        # The derived-default path escalates only while the key is absent.
        kernel = ["plugin/lib/gates.py"]
        opted_out, why_out = cc._derive_roster("final", kernel, prawduct_dir)
        assert opted_out == ["reviewer"], why_out
        (prawduct_dir / "project-state.yaml").unlink()
        absent, why_absent = cc._derive_roster("final", kernel, prawduct_dir)
        assert absent == ["correctness", "design", "sustainability"], why_absent

        # Volume is not a surface, so the opt-out cannot switch it off.
        (prawduct_dir / "project-state.yaml").write_text("risk_surfaces: []\n")
        n = cc.COORDINATOR_JUDGEABLE_THRESHOLD
        big, why_big = cc._derive_roster(
            "final", [f"src/m{i}.py" for i in range(n)], prawduct_dir
        )
        assert big == ["correctness", "design", "sustainability"], why_big

    def test_a_documented_contract_surface_escalates_at_any_size(self, tmp_path):
        """`boundary-patterns.md` paths feed ``resolve_surfaces`` while the key
        is absent, so a one-file change to a documented contract draws the
        coordinator — and a six-file diff touching none of them reviews
        single-pass, because documenting a contract is not a file-count rule."""
        prawduct_dir = tmp_path / ".prawduct"
        (prawduct_dir / "artifacts").mkdir(parents=True, exist_ok=True)
        (prawduct_dir / "artifacts" / "boundary-patterns.md").write_text(
            "The shared shape is `src/api/contract.py`.\n"
        )
        hot, why_hot = cc._derive_roster(
            "final", ["src/api/contract.py"], prawduct_dir
        )
        assert hot == ["correctness", "design", "sustainability"], why_hot
        cold, why_cold = cc._derive_roster(
            "final", [f"src/m{i}.py" for i in range(6)], prawduct_dir
        )
        assert cold == ["reviewer"], why_cold

    def test_declaring_buys_the_named_paths_not_a_different_size_rule(self, tmp_path):
        """The same six-file diff touching no declared path reviews single-pass
        whether the repo has declared or not: a declaration is size-independence
        on the paths it names, and nothing else about the roster changes."""
        files = [f"src/mod_{i}.py" for i in range(6)]
        undeclared, why_u = self._roster(tmp_path, files, declare=False)
        declared, why_d = self._roster(tmp_path, files, declare=True)
        assert undeclared == declared == ["reviewer"], (why_u, why_d)

    def test_this_repo_declares_its_surfaces(self):
        """The framework repo must opt in, or its own replay describes a rule it
        does not run. Fails if the declaration is dropped from project-state."""
        import sys
        repo_root = Path(__file__).resolve().parent.parent
        sys.path.insert(0, str(repo_root / "plugin"))
        from lib import risk as risk_mod
        surfaces, source = risk_mod.resolve_surfaces(repo_root / ".prawduct")
        assert source == risk_mod.SOURCE_DECLARED
        assert surfaces, "declared, and non-empty — `[]` would be the opt-out"
        # Declared list must still cover the framework's own machinery, or the
        # opt-in would silently change which reviews escalate.
        for real in ("plugin/lib/gates.py", "plugin/bin/prawduct-hook",
                     "plugin/skills/critic/SKILL.md"):
            assert risk_mod.surface_matches([real], surfaces), real

    def test_declared_risk_surfaces_override_the_defaults(self, tmp_path):
        """A product repo's own hot spots decide, per the resolution order."""
        prawduct_dir = tmp_path / ".prawduct"
        prawduct_dir.mkdir(exist_ok=True)
        (prawduct_dir / "project-state.yaml").write_text(
            "risk_surfaces:\n  - src/payments/\n"
        )
        hot, why_hot = cc._derive_roster("final", ["src/payments/charge.py"], prawduct_dir)
        assert hot == ["correctness", "design", "sustainability"], why_hot
        # …and the framework defaults stop applying entirely when declared.
        cold, why_cold = cc._derive_roster("final", ["plugin/lib/gates.py"], prawduct_dir)
        assert cold == ["reviewer"], why_cold

    def test_single_pass_modes_are_unchanged(self, tmp_path):
        """Regression: chunk and verify-resolutions never go coordinator, no
        matter what the diff touches."""
        for mode in ("chunk", "verify-resolutions"):
            roster, why = self._roster(
                tmp_path, ["plugin/lib/gates.py"] + [f"src/m{i}.py" for i in range(40)],
                mode=mode,
            )
            assert roster == ["reviewer"], f"{mode}: {why}"
            assert "always single-pass" in why

    def test_cumulative_mode_uses_merge_base(self, tmp_path):
        repo = tmp_path / "r"
        _init_repo(repo)
        base_head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _git(repo, "checkout", "-q", "-b", "feature/demo")
        feat_head = _commit_file(repo, "src/feat.py", "z = 1\n", "feature work")
        (repo / ".prawduct").mkdir()
        result = _run_begin(repo, "--mode", "cumulative")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        assert manifest["base_commit"] == base_head
        assert manifest["base_reviewed"] == base_head
        assert manifest["head_commit"] == feat_head  # committed bundle IS the scope
        assert manifest["files_changed"] == ["src/feat.py"]
        expected_tree = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        assert manifest["head_tree"] == expected_tree

    def test_empty_diff_refused_for_non_verify_modes(self, tmp_path):
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        (repo / ".prawduct").mkdir()
        result = _run_begin(repo, "--mode", "chunk")  # clean tree, nothing to review
        assert result.returncode == 1
        assert "empty diff" in result.stderr
        assert not (repo / PARTIALS_REL).exists()

    def test_unknown_mode_token_rejected(self, tmp_path):
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        (repo / ".prawduct").mkdir()
        result = _run_begin(repo, "--mode", "thorough")
        assert result.returncode == 1
        assert "unknown mode token" in result.stderr

    def test_begin_clears_leftover_partials(self, tmp_path):
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        (repo / ".prawduct").mkdir()
        stale = repo / PARTIALS_REL
        stale.mkdir(parents=True)
        (stale / "correctness.json").write_text("{}")
        (repo / "src/app.py").write_text("x = 2\n")
        result = _run_begin(repo, "--mode", "chunk")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert "leftover" in result.stdout
        assert not (stale / "correctness.json").exists()
        assert (stale / "manifest.json").is_file()


class TestDeclaredStaticContentDoesNotBuyTheCoordinator:
    """#1239: a static-heavy boundary review takes one reviewer. Declared static
    content is still reviewed but does not count toward the judgeable-volume
    escalator; the risk check still runs first over every file. The owner ruled
    the lighter review on 2026-11-24."""

    STATIC = [f"design/page-{i:02d}.html" for i in range(40)] + ["design/site.css", "design/tokens.json"]
    PROSE = [f"design/guide-{i}.md" for i in range(5)]

    def _repo(self, tmp_path: Path, state: str) -> "tuple[Path, str]":
        repo = tmp_path / "repo"
        (repo / ".prawduct").mkdir(parents=True)
        (repo / ".prawduct" / "project-state.yaml").write_text(
            "risk_surfaces:\n  - untouched/by/these/tests/\n" + state
        )
        _init_repo(repo)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "state")
        head = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        return repo, head

    def _roster(self, tmp_path, files, state="static_content_prefixes:\n  - design/\n", tree=True):
        repo, head = self._repo(tmp_path, state)
        return cc._derive_roster(
            "cumulative", list(files), repo / ".prawduct",
            project_dir=repo, head_tree=head if tree else None,
        )

    def test_the_reported_shape_takes_one_reviewer(self, tmp_path):
        roster, why = self._roster(tmp_path, self.STATIC + self.PROSE)
        assert roster == list(cc.SINGLE_PASS_ROSTER), why
        assert f"0 judgeable file(s) ({len(self.STATIC)} declared static, not counted)" in why

    def test_undeclared_the_same_shape_takes_the_coordinator(self, tmp_path):
        roster, why = self._roster(tmp_path, self.STATIC + self.PROSE, state="")
        assert roster == list(cc.COORDINATOR_ROSTER), why
        assert "declared static" not in why

    def test_without_the_reviewed_tree_nothing_is_discounted(self, tmp_path):
        """The declaration is read from the tree under review; with none named,
        the working tree's is never consulted."""
        roster, why = self._roster(tmp_path, self.STATIC, tree=False)
        assert roster == list(cc.COORDINATOR_ROSTER), why

    def test_a_declaration_only_this_branch_carries_discounts_nothing(self, tmp_path):
        """A governance change cannot supply its own authority: the branch that
        adds the declaration takes the full roster for its own review."""
        repo, _head = self._repo(tmp_path, "")
        _git(repo, "checkout", "-q", "-b", "feat")
        (repo / ".prawduct" / "project-state.yaml").write_text(
            "risk_surfaces:\n  - untouched/by/these/tests/\nstatic_content_prefixes:\n  - design/\n"
        )
        _git(repo, "commit", "-q", "-am", "declare on the branch")
        head = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        roster, why = cc._derive_roster(
            "cumulative", self.STATIC, repo / ".prawduct", project_dir=repo, head_tree=head
        )
        assert roster == list(cc.COORDINATOR_ROSTER), why
        assert "not yet on the integration branch" in why

    def test_an_uncommitted_declaration_discounts_nothing(self, tmp_path):
        """The reviewed tree declares nothing; only the working tree does."""
        repo, head = self._repo(tmp_path, "")
        (repo / ".prawduct" / "project-state.yaml").write_text(
            "risk_surfaces:\n  - untouched/by/these/tests/\nstatic_content_prefixes:\n  - design/\n"
        )
        roster, why = cc._derive_roster(
            "cumulative", self.STATIC, repo / ".prawduct", project_dir=repo, head_tree=head
        )
        assert roster == list(cc.COORDINATOR_ROSTER), why

    def test_a_static_file_on_a_risk_surface_still_takes_the_coordinator(self, tmp_path):
        roster, why = self._roster(
            tmp_path, ["design/site.css"],
            state="static_content_prefixes:\n  - design/\n",
        )
        assert roster == list(cc.SINGLE_PASS_ROSTER), "control: off the surface it is light"
        repo, head = self._repo(tmp_path / "risk", "static_content_prefixes:\n  - design/\n")
        (repo / ".prawduct" / "project-state.yaml").write_text(
            "risk_surfaces:\n  - design/\nstatic_content_prefixes:\n  - design/\n"
        )
        roster, why = cc._derive_roster(
            "cumulative", ["design/site.css"], repo / ".prawduct", project_dir=repo, head_tree=head
        )
        assert roster == list(cc.COORDINATOR_ROSTER), why
        assert "risk surface touched" in why

    def test_twelve_counted_files_beside_static_ones_still_take_the_coordinator(self, tmp_path):
        code = [f"src/m{i}.py" for i in range(cc.COORDINATOR_JUDGEABLE_THRESHOLD)]
        roster, why = self._roster(tmp_path, code + self.STATIC)
        assert roster == list(cc.COORDINATOR_ROSTER), why
        assert f"{cc.COORDINATOR_JUDGEABLE_THRESHOLD} judgeable file(s)" in why

    def test_a_coupled_prefix_under_the_declaration_is_counted(self, tmp_path):
        roster, why = self._roster(
            tmp_path, self.STATIC,
            state="static_content_prefixes:\n  - design/\nsuite_coupled_prefixes:\n  - design/\n",
        )
        assert roster == list(cc.COORDINATOR_ROSTER), why


class TestEveryStatementOfTheVolumeThresholdNamesTheStaticException:
    """The coordinator's volume threshold is restated wherever the roster rule
    is explained. Each restatement must say declared static content is not
    counted, or it tells its reader a static-heavy branch buys three reviewers.
    Found by pattern, never by a list, so a new restatement is held to it too.
    The replay table in `critic_consolidate.py` is a dated measurement taken
    before static content existed, so code comments are not scanned."""

    REPO = ROOT.parent
    # The concept, not a wording: "12" or "twelve" within forty characters of
    # "judgeable", in either order and across a line break. A wording-shaped
    # pattern missed "12 or more judgeable files" the first time.
    PATTERN = re.compile(
        r"(?:\b12\b|twelve)[\s\S]{0,40}?judgeable|judgeable[\s\S]{0,40}?(?:\b12\b|twelve)",
        re.IGNORECASE,
    )

    def _surfaces(self) -> list[Path]:
        return [
            *sorted(ROOT.rglob("*.md")),
            self.REPO / ".prawduct" / "artifacts" / "architecture.md",
            self.REPO / ".prawduct" / "cross-cutting-concerns.md",
        ]

    def test_each_statement_names_the_exception(self):
        # Each statement is judged on its own, with the words just after it,
        # across line breaks: one line can hold two statements (a table row's
        # cells), and one statement can wrap onto the next line.
        found = []
        for path in self._surfaces():
            if "CHANGELOG" in path.name:
                continue
            text = path.read_text(encoding="utf-8")
            for m in self.PATTERN.finditer(text):
                line = text.count("\n", 0, m.start()) + 1
                window = text[m.start(): m.end() + 60]
                found.append((str(path.relative_to(self.REPO)), line, "static" in window))
        assert len(found) >= 7, f"the scan reached too few statements to mean anything: {found}"
        assert [f for f in found if not f[2]] == [], found

    def test_the_constant_names_it_too(self):
        text = (ROOT / "lib" / "critic_consolidate.py").read_text(encoding="utf-8")
        comment = text[: text.index("COORDINATOR_JUDGEABLE_THRESHOLD = ")].rsplit("\n\n", 1)[1]
        assert "static" in comment, comment


class TestBeginArchivesLeftovers:
    """A leftover manifest at critic-begin belongs to a review that never
    consolidated (consolidate removes everything on success). Deleting it
    erased the only evidence that review ran — observed 2026-08-02 when a
    premature death verdict led to a re-dispatch and the first review became
    unreconstructable from disk. begin_review archives instead."""

    ARCHIVE_REL = ".prawduct/.critic-partials-archive"

    def _repo_with_leftovers(self, tmp_path, manifest_id: str | None):
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        (repo / ".prawduct").mkdir()
        stale = repo / PARTIALS_REL
        stale.mkdir(parents=True)
        if manifest_id is not None:
            (stale / "manifest.json").write_text(json.dumps({"id": manifest_id}))
        (stale / "correctness.json").write_text('{"role": "correctness"}')
        (repo / "src/app.py").write_text("x = 2\n")  # dirty tree → reviewable
        return repo

    def test_prior_manifest_archived_under_its_review_id(self, tmp_path):
        repo = self._repo_with_leftovers(tmp_path, "rev-20260802T190415Z-0e2cd074")
        result = _run_begin(repo, "--mode", "chunk")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        archived = repo / self.ARCHIVE_REL / "rev-20260802T190415Z-0e2cd074"
        assert json.loads((archived / "manifest.json").read_text())["id"] == (
            "rev-20260802T190415Z-0e2cd074"
        )
        assert (archived / "correctness.json").is_file()
        # The new dispatch proceeded normally on a clean partials dir.
        new_manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        assert new_manifest["id"] != "rev-20260802T190415Z-0e2cd074"
        assert not (repo / PARTIALS_REL / "correctness.json").exists()
        assert "archived" in result.stdout

    def test_partials_without_a_manifest_archive_under_a_fallback_name(self, tmp_path):
        # Partials can outlive their manifest (a late reviewer re-creates the
        # dir after consolidation) — they still archive rather than vanish.
        repo = self._repo_with_leftovers(tmp_path, manifest_id=None)
        result = _run_begin(repo, "--mode", "chunk")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        adir = repo / self.ARCHIVE_REL
        entries = [d for d in adir.iterdir() if d.is_dir()]
        assert len(entries) == 1
        assert entries[0].name.startswith("unmanifested-")
        assert (entries[0] / "correctness.json").is_file()

    def test_a_traversal_shaped_manifest_id_archives_under_the_fallback_name(self, tmp_path):
        # The hostile twin of the fallback test above. `_archive_leftovers`
        # takes the id from a record that may be STALE-SCHEMA — it must work
        # when the manifest is unusable, which is the case that reaches it — so
        # the validator's verdict is discarded here and the id becomes a
        # directory name on the strength of the local component gate alone.
        # `rev-../../escape` walked up out of the archive dir; and the failure
        # is silent by construction, because a successful traversal prints
        # nothing and an OSError degrades to DELETE.
        repo = self._repo_with_leftovers(tmp_path, "rev-../../escape")
        result = _run_begin(repo, "--mode", "chunk")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        entries = [d for d in (repo / self.ARCHIVE_REL).iterdir() if d.is_dir()]
        assert len(entries) == 1
        assert entries[0].name.startswith("unmanifested-"), (
            f"a traversal-shaped id was used as a directory name: {entries[0].name}"
        )
        assert (entries[0] / "correctness.json").is_file(), "the partial still archived"
        # Nothing landed outside the repo — the assertion the name check exists for.
        assert not (tmp_path / "escape").exists()
        assert not (repo / ".prawduct" / "escape").exists()

    def test_archive_prunes_to_the_newest_three(self, tmp_path):
        import os
        repo = self._repo_with_leftovers(tmp_path, "rev-20260802T190415Z-0e2cd074")
        adir = repo / self.ARCHIVE_REL
        now = TEST_NOW_EPOCH
        for i in range(3):
            old = adir / f"rev-old-{i}"
            old.mkdir(parents=True)
            (old / "manifest.json").write_text("{}")
            os.utime(old, (now - (i + 1) * 3600, now - (i + 1) * 3600))
        result = _run_begin(repo, "--mode", "chunk")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        kept = sorted(d.name for d in adir.iterdir() if d.is_dir())
        assert len(kept) == cc._ARCHIVE_KEEP == 3
        assert "rev-20260802T190415Z-0e2cd074" in kept  # newest survives
        assert "rev-old-2" not in kept  # oldest pruned

    def test_archive_dir_is_gitignored_for_products(self):
        from lib import core
        assert ".prawduct/.critic-partials-archive/" in core.GITIGNORE_ENTRIES

    def test_failed_archive_degrades_to_delete_never_blocks_dispatch(self, tmp_path):
        # The archive is forensics, not a gate: when it cannot be written the
        # dispatch must proceed exactly as the old delete behavior did. Forced
        # here by pre-creating the archive path as a FILE, so dest.mkdir()
        # raises OSError. The failure is named on stderr, not swallowed.
        repo = self._repo_with_leftovers(tmp_path, "rev-20260802T190415Z-0e2cd074")
        (repo / self.ARCHIVE_REL).write_text("not a directory")
        result = _run_begin(repo, "--mode", "chunk")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert "archive failed" in result.stderr
        assert "falling back to delete" in result.stderr
        assert "archived" not in result.stdout  # no false preservation claim
        # Old delete behavior held: leftovers gone, fresh dispatch on disk.
        assert not (repo / PARTIALS_REL / "correctness.json").exists()
        assert (repo / PARTIALS_REL / "manifest.json").is_file()

    def test_remove_partials_clears_started_markers(self, tmp_path):
        # remove_partials unlinks ALL children, .started markers included —
        # pinned because a future narrowing to *.json would leave stale
        # markers feeding the NEXT review's death verdict (the exact
        # false-signal class this fix targets) with the suite still green.
        prawduct = tmp_path / ".prawduct"
        pdir = cc.partials_dir(prawduct)
        pdir.mkdir(parents=True)
        (pdir / "manifest.json").write_text("{}")
        (pdir / "correctness.json").write_text("{}")
        cc.started_path(prawduct, "correctness", FAKE_REVIEW_ID).write_text("correctness")
        cc.remove_partials(prawduct)
        assert not pdir.exists()


class TestBeginMarksFindingsSuperseded:
    """The derived view's half of the problem the class above solves for
    partials (#595).

    Leftover partials are archived at dispatch, so nothing from the previous
    review is left where the current one's belongs. `.critic-findings.json`
    got no such treatment: it survived every dispatch carrying nothing that
    marked it stale, so between `critic-begin` and the consolidation that
    regenerates it a reader met the PREVIOUS review's findings in a file that
    looked exactly like the current one's — on the one surface the builder is
    guaranteed to meet.

    It MARKS rather than deletes, and the distinction is load-bearing:
    `_prior_review_fact` reads this file's `fact_id` to anchor a
    verify-resolutions delta, so deleting at dispatch would strand the next
    verify after any review waived or abandoned before consolidating —
    trading a cosmetic ambiguity for a lost anchor.
    `test_verify_still_anchors_after_an_abandoned_review` is the pin that goes
    red if a later edit "simplifies" the mark into a delete.
    """

    def _repo_with_a_completed_review(self, tmp_path) -> tuple[Path, str, str]:
        """A repo holding one consolidated review (blocking finding, cache
        pointing at its fact) and a dirty tree, so the next dispatch has both
        something to mark and something to review. Returns (repo, head, id)."""
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        head_tree = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        (repo / ".prawduct").mkdir(exist_ok=True)
        prior_id = _seed_prior_review_with_blocker(
            repo, head, head_tree=head_tree, head_commit=head
        )
        (repo / "src/app.py").write_text("x = 2\n")
        return repo, head, prior_id

    def test_dispatch_marks_the_prior_record_naming_both_reviews(self, tmp_path):
        repo, _head, prior_id = self._repo_with_a_completed_review(tmp_path)
        result = _run_begin(repo, "--mode", "chunk")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        new_id = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())["id"]

        raw = (repo / FINDINGS_REL).read_text()
        record = json.loads(raw)
        assert record["superseded_by"] == new_id
        assert record["superseded_at"]
        # Both ids: which review superseded this record, and which review this
        # record IS. A reader holding neither can place the file from the text
        # alone — no timestamp arithmetic against an id it may not have.
        notice = record["superseded_notice"]
        assert new_id in notice and prior_id in notice

        # FIRST in the file, so the marker is met before the findings and the
        # `next_action` it qualifies — a reader that stops early stops on the
        # warning, not on the previous review's directive.
        assert list(record)[:3] == list(cc._SUPERSEDED_KEYS)
        assert raw.index("superseded_by") < raw.index('"next_action"')

        # And said at the dispatching context too: that is the one reader
        # certain to be present at the moment the stale window opens.
        assert "superseded_by" in result.stdout and new_id in result.stdout

    def test_marking_preserves_every_other_field(self, tmp_path):
        repo, _head, prior_id = self._repo_with_a_completed_review(tmp_path)
        before = json.loads((repo / FINDINGS_REL).read_text())
        assert before.get("findings"), "fixture must seed a finding to preserve"
        assert _run_begin(repo, "--mode", "chunk").returncode == 0
        after = json.loads((repo / FINDINGS_REL).read_text())
        # Marked AND preserved. Without the first assertion this reduces to
        # "the file did not change", which holds identically when the marker
        # is not written at all — the variable under test erased by the check.
        assert after.get("superseded_by")
        assert {k: v for k, v in after.items() if k not in cc._SUPERSEDED_KEYS} == before
        # The anchor pointer specifically — everything below rests on it.
        assert after["fact_id"] == prior_id

    def test_verify_still_anchors_after_an_abandoned_review(self, tmp_path):
        """The reason this marks instead of deleting.

        Review A consolidates; review B is dispatched and never consolidates
        (waived, crashed, or abandoned via `critic-end`); the next
        verify-resolutions must still anchor to A — which is the correct
        anchor, since B produced no fact. Deleting the cache at B's dispatch
        would leave this pass with no anchor at all, failing it closed.
        """
        repo, _head, prior_id = self._repo_with_a_completed_review(tmp_path)
        assert _run_begin(repo, "--mode", "chunk").returncode == 0  # B dispatched…
        run_hook(
            "critic-end",
            cwd=str(repo),
            env={**_git_env(repo), "CLAUDE_PLUGIN_ROOT": str(ROOT)},
        )
        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        prior_fact = next(f for f in _store_facts(repo, "review") if f["id"] == prior_id)
        assert manifest["base_tree"] == prior_fact["body"]["head_tree"]

    def test_consolidation_clears_the_marker(self, tmp_path):
        repo, _head, prior_id = self._repo_with_a_completed_review(tmp_path)
        assert _run_begin(repo, "--mode", "chunk").returncode == 0
        assert "superseded_by" in json.loads((repo / FINDINGS_REL).read_text())

        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        for role in manifest["roster"]:
            _write_partial(repo, role, manifest["commit_reviewed"])
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"

        after = json.loads((repo / FINDINGS_REL).read_text())
        assert [k for k in cc._SUPERSEDED_KEYS if k in after] == []
        # Cleared because the whole record was rewritten from the NEW fact —
        # not because anything went looking for the keys.
        assert after["fact_id"] == manifest["id"] != prior_id

    def test_a_second_dispatch_restamps_rather_than_stacks(self, tmp_path):
        repo, _head, prior_id = self._repo_with_a_completed_review(tmp_path)
        assert _run_begin(repo, "--mode", "chunk").returncode == 0
        first_marker = json.loads((repo / FINDINGS_REL).read_text())["superseded_by"]
        _abandon(repo)  # the first dispatch is live; abandon before re-dispatching
        assert _run_begin(repo, "--mode", "chunk").returncode == 0

        raw = (repo / FINDINGS_REL).read_text()
        record = json.loads(raw)
        second = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())["id"]
        assert second != first_marker
        assert record["superseded_by"] == second
        assert first_marker not in raw  # re-stamped, not layered
        for key in cc._SUPERSEDED_KEYS:
            assert raw.count(f'"{key}"') == 1
        assert record["fact_id"] == prior_id  # still the last COMPLETED review

    def test_a_marked_record_still_passes_the_findings_validator(self, tmp_path):
        # `ledger.py` validates this record through
        # `gates.validate_critic_findings` before anchoring a `review.critic`
        # event. Extra keys must not turn a legitimate record into a rejected
        # one — the marker is additive or it is a regression.
        repo, _head, _prior = self._repo_with_a_completed_review(tmp_path)
        assert gates.validate_critic_findings(repo / FINDINGS_REL)
        assert _run_begin(repo, "--mode", "chunk").returncode == 0
        # Assert the marker landed FIRST: without it this validates an
        # unmarked record and passes whether or not the marker exists.
        assert json.loads((repo / FINDINGS_REL).read_text()).get("superseded_by")
        assert gates.validate_critic_findings(repo / FINDINGS_REL)

    def _repo_without_a_review(self, tmp_path) -> Path:
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        (repo / ".prawduct").mkdir()
        (repo / "src/app.py").write_text("x = 2\n")
        return repo

    def test_no_cache_is_not_an_error_and_invents_nothing(self, tmp_path):
        repo = self._repo_without_a_review(tmp_path)
        result = _run_begin(repo, "--mode", "chunk")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert not (repo / FINDINGS_REL).exists()
        assert "superseded" not in result.stdout

    def test_an_unreadable_cache_is_left_alone_and_never_blocks_dispatch(self, tmp_path):
        # The view is advisory; a dispatch must never fail over it. A truncated
        # cache is the shape `critic_findings_note` already reads this file
        # behind (UnicodeDecodeError, not just JSONDecodeError).
        repo = self._repo_without_a_review(tmp_path)
        raw = '{"summary": "truncated mid-w'
        (repo / FINDINGS_REL).write_text(raw)
        result = _run_begin(repo, "--mode", "chunk")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert (repo / FINDINGS_REL).read_text() == raw  # untouched, not half-rewritten
        assert (repo / PARTIALS_REL / "manifest.json").is_file()  # dispatch proceeded
        assert "superseded" not in result.stdout


class TestVerifyResolutionsDispatch:
    def _seed_and_fix(self, repo: Path) -> tuple[str, str]:
        """Prior review fact (with a blocker) at the initial commit's REAL
        tree, then a fix lands in the working tree. Returns (initial head,
        prior id)."""
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        head_tree = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        (repo / ".prawduct").mkdir(exist_ok=True)
        prior_id = _seed_prior_review_with_blocker(
            repo, head, head_tree=head_tree, head_commit=head
        )
        (repo / "src/app.py").write_text("x = 2  # fixed\n")
        return head, prior_id

    def test_verify_anchors_to_prior_fact_tree(self, tmp_path):
        repo = tmp_path / "r"
        _init_repo(repo)
        head, prior_id = self._seed_and_fix(repo)
        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        prior_fact = next(f for f in _store_facts(repo, "review") if f["id"] == prior_id)
        # The delta edge chains from the tree the prior review actually saw —
        # dirty-tree verify is sound under tree keying (no "commit first" rule).
        assert manifest["base_tree"] == prior_fact["body"]["head_tree"]
        assert manifest["roster"] == ["reviewer"]
        assert "src/app.py" in manifest["files_reviewed"]

    def test_verify_without_prior_fact_fails_for_demotion(self, tmp_path):
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        (repo / ".prawduct").mkdir()
        (repo / "src/app.py").write_text("x = 2\n")
        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 1
        assert "no prior review" in result.stderr

    def _seed_commit_then_fix_with_dirty_wip(self, repo: Path) -> tuple[str, str]:
        """Prior review at the initial commit; the fix is COMMITTED (a real
        committed delta since the prior review), then a judgeable uncommitted
        file dirties the tree. Returns (fix commit sha, prior id)."""
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        head_tree = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        (repo / ".prawduct").mkdir(exist_ok=True)
        prior_id = _seed_prior_review_with_blocker(
            repo, head, head_tree=head_tree, head_commit=head
        )
        fix = _commit_file(repo, "src/app.py", "x = 2  # fixed\n", "fix blocker")
        (repo / "src/extra.py").write_text("y = 3\n")  # judgeable uncommitted WIP
        return fix, prior_id

    def test_committed_fix_with_dirty_wip_anchors_committed_head(self, tmp_path):
        # CRT-7H2W: with a committed delta since the prior review, the head
        # anchors COMMITTED HEAD (the PR-gate target), not the dirty working
        # tree — so a stray judgeable uncommitted file no longer leaves the PR
        # gate uncovered after a successful verify-resolutions.
        repo = tmp_path / "r"
        _init_repo(repo)
        fix, prior_id = self._seed_commit_then_fix_with_dirty_wip(repo)
        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        committed_tree = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        assert manifest["head_commit"] == fix          # committed HEAD, not None
        assert manifest["head_tree"] == committed_tree  # committed tree, not working
        prior_fact = next(f for f in _store_facts(repo, "review") if f["id"] == prior_id)
        assert manifest["base_tree"] == prior_fact["body"]["head_tree"]
        # The dirty-but-anchored-to-committed-HEAD diagnostic note fires.
        assert "anchored to committed HEAD" in result.stderr

    def test_uncommitted_fix_keeps_working_tree_anchor(self, tmp_path):
        # Case (b): no committed delta — the fix is still in the working tree.
        # The anchor stays the working tree (head_commit None) so the Stop-hook
        # gate composes and the PR gate legitimately stays pending (CRT-4J8W
        # dirty-tree verify preserved).
        repo = tmp_path / "r"
        _init_repo(repo)
        head, _prior_id = self._seed_and_fix(repo)  # fix left UNCOMMITTED
        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        assert manifest["head_commit"] is None  # dirty tree, no committed delta
        # The judgeable-WIP "uncovered until you commit" WARNING fires so the
        # working-tree-vs-committed-HEAD mismatch is surfaced, not silent.
        assert "vouches for the WORKING tree" in result.stderr
        # And it must prescribe the verbatim commit rather than another pass.
        # The half above survived an edit that replaced "commit (or stash) the
        # fix and re-run verify-resolutions" — a superfluous round, and wrong on
        # the merits, since the commit carries the very tree this pass vouched
        # for. An unpinned rule is what the next trim deletes first. Since #723
        # the note carries the rule's one home, `gates.POST_FIX_COVERAGE`, so
        # the rule is pinned through it: the constant itself, and the verbatim
        # clause it must still say.
        assert gates.POST_FIX_COVERAGE in result.stderr
        assert "commit that tree verbatim and no further pass is owed" in result.stderr

    def _seed_dirty_tree_review_with_blocker(
        self, repo: Path
    ) -> tuple[str, str, str]:
        """A review of a DIRTY tree that left a blocker — then a fix, uncommitted.

        This is the ordinary shape of a `chunk`-mode review: the fact records the
        working tree's hash as ``head_tree`` and **no** ``head_commit``, so the
        anchor it leaves is AHEAD of committed HEAD. Returns
        ``(head commit, reviewed tree, prior id)``.

        `.prawduct/` is gitignored for the same reason as the clean-review
        fixture: consolidating writes the ledger and the findings cache, which
        would otherwise dirty the tree by the act of recording that it reviewed
        it.
        """
        _commit_file(repo, ".gitignore", ".prawduct/\n", "ignore review bookkeeping")
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        (repo / ".prawduct").mkdir(exist_ok=True)
        (repo / "src/app.py").write_text("x = 2  # reviewed while dirty\n")
        reviewed_tree = evidence.capture_tree(repo)["tree"]
        prior_id = _seed_prior_review_with_blocker(
            repo, head, head_tree=reviewed_tree, head_commit=None
        )
        # The builder fixes the blocker WITHOUT committing — the case the issue
        # describes, and the case `review-cycle.md` explicitly permits.
        (repo / "src/app.py").write_text("x = 2  # reviewed while dirty, then fixed\n")
        return head, reviewed_tree, prior_id

    def test_uncommitted_fix_after_dirty_tree_review_runs_the_interval_forward(
        self, tmp_path
    ):
        """A prior anchor that is AHEAD of HEAD is not a committed delta.

        `committed_differs` asked only whether the captured committed tree
        differs from the prior fact's ``head_tree``. That is true in two
        opposite situations: a commit landed after the prior review (anchor
        BEHIND — the case the code was written for), and the prior review
        vouched for a dirty tree and nothing has been committed since (anchor
        AHEAD — this case, and the normal shape of a `chunk`-mode review).

        Taking the committed-HEAD branch here inverts the edge: base becomes the
        dirty snapshot that is ahead, head becomes the committed tree that is
        behind, and the recorded delta describes the fix being *deleted*. The
        load-bearing consequence is that the resolution facts this pass writes
        are anchored to a tree in which the fixes do not exist — and a
        resolution lifts a BLOCKING finding.
        """
        repo = tmp_path / "r"
        _init_repo(repo)
        head, reviewed_tree, prior_id = self._seed_dirty_tree_review_with_blocker(repo)

        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())

        committed_tree = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        working_tree = evidence.capture_tree(repo)["tree"]
        assert committed_tree != reviewed_tree, (
            "fixture precondition: the prior anchor must be AHEAD of committed "
            "HEAD, which is what makes the two situations indistinguishable"
        )

        # Nothing was committed, so this pass vouches for the WORKING tree.
        assert manifest["head_commit"] is None
        assert manifest["head_tree"] == working_tree
        assert manifest["head_tree"] != committed_tree
        assert manifest["base_tree"] == reviewed_tree

        # The edge runs forward: base is the tree the prior review saw, head is
        # the tree carrying the fix. Diffing it must show the fix, not its
        # removal.
        diff = _git(
            repo, "diff", manifest["base_tree"], manifest["head_tree"]
        ).stdout
        assert "then fixed" in diff, (
            "the interval must show the fix ARRIVING; a swapped edge shows it "
            "being deleted"
        )
        assert manifest["commit_reviewed"] == head
        assert prior_id  # the fact this pass chains from

    def test_dirty_prior_with_a_landed_commit_still_anchors_committed_head(
        self, tmp_path
    ):
        """A commit that CHANGES content moves the anchor — dirty prior or not.

        `anchor_is_ahead` has two conjuncts, and the second — HEAD still
        standing where the prior review dispatched — is what stops the first
        from over-reaching. Against a dirty prior fact (`head_commit: null`) the
        first conjunct is already true on its own, so dropping the second would
        force the working-tree anchor even after a real fix landed. A stray
        judgeable uncommitted file would then leave the PR gate `uncovered`:
        CRT-7H2W re-opened one prior-fact-shape over, where
        `test_committed_fix_with_dirty_wip_anchors_committed_head` cannot see it
        because its prior fact is clean.

        This is the (dirty prior × content-changing landed commit) cell of the
        four-way matrix; the other three are covered above.
        """
        repo = tmp_path / "r"
        _init_repo(repo)
        head, reviewed_tree, _prior_id = self._seed_dirty_tree_review_with_blocker(repo)

        # The fix LANDS as a commit, carrying content the prior review never saw.
        fix = _commit_file(
            repo,
            "src/app.py",
            "x = 2  # reviewed while dirty, then fixed\n",
            "fix blocker",
        )
        committed_tree = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        assert fix != head, "fixture precondition: HEAD must have moved"
        assert committed_tree != reviewed_tree, (
            "fixture precondition: the landed commit must CHANGE content — a "
            "verbatim vouching commit is the other case, covered separately"
        )
        (repo / "src/extra.py").write_text("y = 3\n")  # judgeable uncommitted WIP

        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())

        # A commit landed, so this pass anchors the PR-gate target, and the WIP
        # is noted-and-excluded rather than silently swept in.
        assert manifest["head_commit"] == fix
        assert manifest["head_tree"] == committed_tree
        assert manifest["base_tree"] == reviewed_tree
        assert "anchored to committed HEAD" in result.stderr

    def _seed_clean_dirty_tree_review(self, repo: Path) -> str:
        """A CLEAN review of a DIRTY working tree — the state
        `review-cycle.md` says vouches for the commit that materializes it.

        The fact records the working tree's hash as `head_tree` and no
        `head_commit`, which is exactly what a dirty-tree dispatch writes.
        Returns that tree hash.

        The review's own bookkeeping is gitignored — the findings cache, the
        partials and the ledger all land under `.prawduct/`, and consolidating
        would otherwise dirty the tree by the act of recording that it reviewed
        it, so no fixture could reach the state under test. Ignoring the whole
        directory is broader than a real repo does; what it buys here is a tree
        whose only content is the code under review.
        """
        _commit_file(repo, ".gitignore", ".prawduct/\n", "ignore review bookkeeping")
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        (repo / ".prawduct").mkdir(exist_ok=True)
        (repo / "src/app.py").write_text("x = 2  # reviewed while dirty\n")
        capture = evidence.capture_tree(repo)
        reviewed_tree = capture["tree"]
        _set_marker(repo)
        _write_manifest(
            repo, head, id="rev-prior-0001", head_tree=reviewed_tree,
            head_commit=None,
        )
        _full_roster_partials(repo, head)  # clean: no findings at all
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"seed failed: {result.stderr!r}"
        return reviewed_tree

    def test_the_vouching_commit_does_not_move_the_anchor(self, tmp_path):
        """Committing the reviewed tree verbatim, then working on: the pass runs.

        The anchor branch used to read a COMMIT-set diff while the refusal guard
        read a TREE delta, and the two disagree here and nowhere else. The
        vouching commit — the one `review-cycle.md` says the dirty-tree review
        vouches FOR — made the commit set non-empty, moved the anchor to
        committed HEAD, and left the tree delta empty. `critic-begin` then exited
        1 saying "nothing changed since" while unreviewed work sat in the tree:
        a refusal that reads as "everything is reviewed" and means "everything I
        chose to look at is reviewed".
        """
        repo = tmp_path / "r"
        _init_repo(repo)
        reviewed_tree = self._seed_clean_dirty_tree_review(repo)

        # The vouching commit: the reviewed content, committed verbatim.
        vouching = _commit_file(repo, "src/app.py", "x = 2  # reviewed while dirty\n",
                                "commit the reviewed tree")
        assert _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip() == reviewed_tree, (
            "the fixture must commit the reviewed tree VERBATIM — that is the "
            "whole mechanism"
        )
        # …then real, unreviewed work lands in the working tree.
        (repo / "src/app.py").write_text("x = 3  # NOT reviewed by anyone\n")

        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        # Anchored at the WORKING tree: the commit changed no content, so it is
        # not a change of intent.
        assert manifest["base_tree"] == reviewed_tree
        assert manifest["head_tree"] != reviewed_tree
        assert manifest["head_commit"] is None
        assert "src/app.py" in manifest["files_changed"], (
            "the unreviewed work is IN the reviewed scope, which is the point"
        )
        assert vouching  # the commit exists; it simply does not move the anchor

    def test_nothing_to_verify_is_no_review_needed_not_a_failure(self, tmp_path):
        """The genuine no-op takes exit 3 — with a message that says what it read.

        Under the tree-inequality anchor an empty delta means the tree really is
        unchanged, so this refusal is honest. It names the anchor and both tree
        hashes anyway: the previous wording was true of the anchor and false of
        the repo, and nothing in it let a builder tell which.

        **Exit 3, and the code is the point of the test.** As a bare exit 1 this
        outcome hit the skill's exit table at "1 on verify-resolutions →
        re-dispatch per the demotion property", which spends a full `cumulative`
        on a bundle the gate already reports satisfied — a review round
        manufactured by the routing rather than by the work.
        """
        repo = tmp_path / "r"
        _init_repo(repo)
        reviewed_tree = self._seed_clean_dirty_tree_review(repo)
        _commit_file(repo, "src/app.py", "x = 2  # reviewed while dirty\n",
                     "commit the reviewed tree")

        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 3
        assert "nothing to verify" in result.stdout
        assert "the working tree" in result.stdout
        assert reviewed_tree[:12] in result.stdout
        # And it reaches the yield query, like every other guard in its class.
        # Its exit-3 sibling has recorded since the class got a sink; this site
        # was added later and could have copied the append without it.
        assert any(
            (f.get("body") or {}).get("guard") == "critic-dispatch-nothing-to-verify"
            for f in _store_facts(repo, "guard-refusal")
        ), "the refusal fired but left no trace in the guard-refusal store"

    def test_a_non_ancestor_prior_anchor_refuses_for_demotion(self, tmp_path):
        """A sibling branch's review fact must not anchor this branch's pass.

        The findings cache is single-slot and survives a branch switch, and
        worktrees of one clone share an object store — so the anchor still
        RESOLVES, which is all the old guard asked. The delta from it would span
        the divergence and fill the review with changes this branch never made.
        The `_commit_resolves` assertion below is the load-bearing half: without
        it this test would stay green against a build that dropped the ancestor
        check, because it would be proving nothing about which guard refused.
        """
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        (repo / ".prawduct").mkdir()

        _git(repo, "checkout", "--quiet", "-b", "sibling")
        sibling_tip = _commit_file(repo, "src/app.py", "x = 99  # sibling\n", "sibling")
        sibling_tree = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        _git(repo, "checkout", "--quiet", "main")

        # The prior fact belongs to the sibling: its anchor is that branch's tip.
        prior_id = _seed_prior_review_with_blocker(
            repo, sibling_tip, head_tree=sibling_tree, head_commit=sibling_tip
        )
        (repo / "src/app.py").write_text("x = 2  # my fix\n")

        assert _commit_resolves(repo, sibling_tip), (
            "the old guard passes this anchor — that is the defect"
        )
        assert not _commit_is_ancestor(repo, sibling_tip)

        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 1
        assert "another lineage" in result.stderr, result.stderr
        assert prior_id in result.stderr

    def test_an_unreadable_store_is_not_reported_as_a_missing_anchor(self, tmp_path):
        """"The store could not be read" and "the fact is not there" are
        different facts, and only the second means re-run the review.

        An unreadable store yields no facts, so a lookup that never grades the
        read reports "not found in the evidence store" — a confident claim about
        a file nothing parsed, pointing its reader at the wrong repair.
        """
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        head_tree = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        # Real SHAs, so the dispatch resolves the anchor through git rather than
        # tripping the fake-tree guard — the fixture has to REACH the store read
        # for its corruption to be what refuses.
        _seed_prior_review_with_blocker(
            repo, head, head_tree=head_tree, head_commit=head
        )
        (repo / "src/app.py").write_text("x = 2  # my fix\n")

        # Baseline: the dispatch succeeds while the store is readable, so the
        # refusal below is the corruption and not some other guard. Abandoned
        # through the real lifecycle step, or the in-flight guard refuses the
        # second dispatch before it reaches the store read.
        assert _run_begin(repo, "--mode", "verify-resolutions").returncode == 0
        _abandon(repo)

        evidence.store_path(repo).write_bytes(b"\xff\xfe not utf-8\n")
        result = _run_begin(repo, "--mode", "verify-resolutions")

        # 6, not 1: the skill's exit-1 row demotes and re-dispatches, which
        # cannot repair a store and would append to one nothing can parse.
        assert result.returncode == 6, result.stderr
        assert "could not be read" in result.stderr, result.stderr
        assert "not found in the evidence store" not in result.stderr

    def test_a_schema_ahead_store_refuses_rather_than_anchoring_on_a_partial_view(
        self, tmp_path
    ):
        """A newer plugin's records are filtered out of `facts` while the store
        still reads `ok`, so the anchor lookup would succeed on a partial view.
        Failing closed is right — this pass records the resolution facts that
        lift BLOCKING findings, and it must not do that over records it cannot
        see.

        The appended record is a `disposition`, deliberately: the anchor itself
        stays a normal-schema review fact the lookup WOULD find, so this pins
        the guard rather than the absence of a resolvable anchor.
        """
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        head_tree = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        _seed_prior_review_with_blocker(
            repo, head, head_tree=head_tree, head_commit=head
        )
        (repo / "src/app.py").write_text("x = 2  # my fix\n")

        assert _run_begin(repo, "--mode", "verify-resolutions").returncode == 0
        _abandon(repo)

        with open(evidence.store_path(repo), "a", encoding="utf-8") as handle:
            handle.write(
                json.dumps({
                    "schema": 99,
                    "kind": "disposition",
                    "id": "rev-future",
                    "ts": "2030-01-01T00:00:00Z",
                    "body": {},
                })
                + "\n"
            )
        result = _run_begin(repo, "--mode", "verify-resolutions")

        assert result.returncode == 6, result.stderr
        assert "newer schema" in result.stderr, result.stderr
        assert "not found in the evidence store" not in result.stderr

    def test_a_missing_anchor_on_a_healthy_store_stays_exit_one(self, tmp_path):
        """The control for exit 6: a genuinely absent anchor is the demotable
        case, so it keeps exit 1 and the skill's re-dispatch route.

        Renegotiated: a pointer naming a fact the store lacks now defers to
        this branch's own review (`test_verify_resolutions_lineage.py`
        `TestAMissingPointerIsAStaleViewToo`), so "genuinely absent" means
        the branch has no review either — the only one in the store is a
        sibling's, off this lineage."""
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _git(repo, "checkout", "--quiet", "-b", "sibling")
        sibling_tip = _commit_file(repo, "src/app.py", "x = 99  # sibling\n", "sibling")
        sibling_tree = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        _seed_prior_review_with_blocker(
            repo, sibling_tip, head_tree=sibling_tree, head_commit=sibling_tip
        )
        _git(repo, "checkout", "--quiet", "main")
        (repo / "src/app.py").write_text("x = 2  # my fix\n")
        cache = repo / ".prawduct" / ".critic-findings.json"
        data = json.loads(cache.read_text())
        data["fact_id"] = "rev-does-not-exist"
        cache.write_text(json.dumps(data))

        result = _run_begin(repo, "--mode", "verify-resolutions")

        assert result.returncode == 1, result.stderr
        assert "not found in the evidence store" in result.stderr

    def test_the_anchor_lookup_and_the_dispositions_block_share_one_read(
        self, tmp_path, monkeypatch
    ):
        """The store is shared by every worktree of the clone, so two separate
        reads are two MOMENTS: a sibling's consolidate landing between them lets
        the pass anchor to a fact the prior-dispositions block was not built
        from. One read makes the pairing structural."""
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        head_tree = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        _seed_prior_review_with_blocker(
            repo, head, head_tree=head_tree, head_commit=head
        )
        (repo / "src/app.py").write_text("x = 2  # my fix\n")

        # The objects themselves, not their `id()`s: a first read freed before
        # the second could hand its address to the second, and equal ids would
        # then pass on the very bug this pins.
        seen: "list[dict]" = []
        real_prior = _dispositions_mod.prior_dispositions

        def spy_prior(store, *args, **kwargs):
            seen.append(store)
            return real_prior(store, *args, **kwargs)

        real_lookup = cc._prior_review_fact

        def spy_lookup(project_dir, prawduct_dir, store):
            seen.append(store)
            return real_lookup(project_dir, prawduct_dir, store)

        monkeypatch.setattr(_dispositions_mod, "prior_dispositions", spy_prior)
        monkeypatch.setattr(cc, "_prior_review_fact", spy_lookup)
        result = cc.begin_review(repo, mode_token="verify-resolutions")

        assert result.get("status") != "error", result
        assert len(seen) == 2 and seen[0] is seen[1]

    def test_a_dirty_tree_fact_falling_back_to_dispatch_commit_is_not_refused(
        self, tmp_path
    ):
        """Fail-closed must not tighten into stranding the builder.

        A review of a dirty tree records **no `head_commit`**, so the anchor
        falls back to `dispatch_commit`. That fallback is the branch the guard
        could most easily break, so the fixture must actually reach it: an
        earlier version of this test seeded `head_commit=head` and never left the
        first branch, pinning a case its own name did not describe. On a branch
        that landed a commit for tests which "proved" a fix while passing against
        the defect, a test misdescribing its own fixture is that hazard one layer
        up.
        """
        repo = tmp_path / "r"
        _init_repo(repo)
        reviewed_tree = self._seed_clean_dirty_tree_review(repo)
        prior = next(
            f for f in _store_facts(repo, "review") if f["id"] == "rev-prior-0001"
        )
        assert prior["body"]["head_commit"] is None, (
            "the fixture must reach the dispatch_commit fallback, not the "
            "head_commit branch — that is the whole point of this test"
        )
        anchor = prior["body"]["dispatch_commit"]
        assert _commit_is_ancestor(repo, anchor)

        # Real unreviewed work, so the pass has something to verify.
        (repo / "src/app.py").write_text("x = 3  # further fix\n")
        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        assert manifest["base_tree"] == reviewed_tree

    def test_verify_scope_widened_exits_2(self, tmp_path):
        repo = tmp_path / "r"
        _init_repo(repo)
        head, _prior_id = self._seed_and_fix(repo)
        # Blow the scope past 2 * len(prior) + 5.
        for i in range(2 * 1 + 6):
            (repo / f"src/new_{i}.py").write_text(f"n = {i}\n")
        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 2
        assert "scope-widened" in result.stderr

    def _chunk_one_reviewed_then_fixed(self, repo: Path) -> None:
        """#1305's shape: a review of chunk 01 with a blocker, on a plan-bound
        feature branch, then the fix committed under chunk 01's name — the
        ordinary fix round, which must still dispatch."""
        _init_repo(repo)
        _commit_file(repo, "seed.txt", "seed\n", "seed")
        _git(repo, "checkout", "-q", "-b", "feature/demo")
        (repo / ".prawduct" / "artifacts").mkdir(parents=True)
        (repo / ".prawduct" / "artifacts" / "build-plan-demo.md").write_text(
            "---\nartifact: build-plan\nscope: demo\nbranch: feature/demo\nbase: main\n---\n\n"
            "# Plan\n\n## Build Chunks\n\n"
            "### Chunk 01: one\n\n- **Deliverables:** `src/app.py`\n\n"
            "### Chunk 02: two\n\n- **Deliverables:** `src/two.py`\n"
        )
        head = _commit_file(repo, "src/app.py", "x = 1\n", "feat(demo): one (Chunk 01)")
        head_tree = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        _seed_prior_review_with_blocker(
            repo, head, head_tree=head_tree, head_commit=head, scope="demo", chunks=["01"],
        )
        _commit_file(repo, "src/app.py", "x = 2  # fixed\n", "fix(demo): the blocker (Chunk 01)")

    def test_a_fix_round_naming_its_reviewed_chunk_dispatches(self, tmp_path):
        repo = tmp_path / "r"
        self._chunk_one_reviewed_then_fixed(repo)
        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 0, f"stderr={result.stderr!r}"

    def test_a_new_chunk_inside_the_interval_demotes_with_exit_2(self, tmp_path):
        """#1305: chunk 02 committed after the review of chunk 01 rode the verify
        pass at BLOCKING-only depth and composed as covered at the PR gate. The
        refusal names the chunk and a mode whose interval sees the commit."""
        repo = tmp_path / "r"
        self._chunk_one_reviewed_then_fixed(repo)
        _commit_file(repo, "src/two.py", "y = 1\n", "feat(demo): two (Chunk 02)")
        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 2, f"stderr={result.stderr!r}"
        line = next(ln for ln in result.stderr.splitlines() if ln.startswith("critic-begin:"))
        assert "critic-begin: new-chunk:" in line and "chunk(s) 02" in line, line
        assert "--chunks 02" in line, line
        # The named mode must see committed chunk 02: nothing judgeable is
        # uncommitted, so `final` reaches back to the last clean review's tree.
        result_dict = cc.begin_review(repo, "verify-resolutions")
        assert result_dict["kind"] == "new-chunk" and result_dict["chunks"] == ["02"], result_dict
        assert f"Re-dispatch as `{result_dict['fallback_mode']}`" in line, line
        assert result_dict["fallback_mode"] == "final", result_dict
        assert "starts at the merge-base" in line, line
        assert not (repo / PARTIALS_REL / "manifest.json").exists(), "refused before writing anything"

    def test_uncommitted_new_chunk_work_demotes_with_exit_2(self, tmp_path):
        """The same escape without a commit: chunk 02 written and verified
        dirty, then committed verbatim, would compose as covered. The pass
        grades the working tree, so it reads chunk 02's Deliverable there."""
        repo = tmp_path / "r"
        self._chunk_one_reviewed_then_fixed(repo)
        # Nothing committed since the review: the fix and chunk 02 are both
        # working-tree edits, so the pass grades (and vouches for) that tree.
        _git(repo, "reset", "-q", "--soft", "HEAD~1")
        (repo / "src" / "two.py").write_text("y = 1\n")
        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 2, f"stderr={result.stderr!r}"
        line = next(ln for ln in result.stderr.splitlines() if ln.startswith("critic-begin:"))
        assert "critic-begin: new-chunk:" in line and "chunk(s) 02" in line, line

    def _reviewed_with_two_read(self, repo: Path, *, read_two: bool) -> None:
        """Chunk 01's review, with chunk 02's file already on the branch, then
        nothing committed since: the next pass grades the working tree.
        ``read_two`` says whether that review read chunk 02's file."""
        _init_repo(repo)
        _commit_file(repo, "seed.txt", "seed\n", "seed")
        _git(repo, "checkout", "-q", "-b", "feature/demo")
        (repo / ".prawduct" / "artifacts").mkdir(parents=True)
        (repo / ".prawduct" / "artifacts" / "build-plan-demo.md").write_text(
            "---\nartifact: build-plan\nscope: demo\nbranch: feature/demo\nbase: main\n---\n\n"
            "# Plan\n\n## Build Chunks\n\n"
            "### Chunk 01: one\n\n- **Deliverables:** `src/app.py`\n\n"
            "### Chunk 02: two\n\n- **Deliverables:** `src/two.py`\n"
        )
        (repo / "src").mkdir(exist_ok=True)
        (repo / "src" / "two.py").write_text("y = 0\n")
        head = _commit_file(repo, "src/app.py", "x = 1\n", "feat(demo): one (Chunk 01)")
        read = ["src/app.py", "src/two.py"] if read_two else ["src/app.py"]
        _seed_prior_review_with_blocker(
            repo, head, head_tree=_git(repo, "rev-parse", "HEAD^{tree}").stdout.strip(),
            head_commit=head, scope="demo", chunks=["01"],
            files_changed=read, files_reviewed=read,
        )
        (repo / "src" / "app.py").write_text("x = 2  # fixed\n")
        (repo / "src" / "two.py").write_text("y = 1  # touched by the fix\n")

    def test_a_fix_to_a_file_the_prior_review_read_dispatches(self, tmp_path):
        """A verify pass is trusted to carry only fixes, and a change to a file
        the verified review READ is a fix to what it saw — whichever chunk's
        Deliverables list the file."""
        repo = tmp_path / "r"
        self._reviewed_with_two_read(repo, read_two=True)
        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 0, f"stderr={result.stderr!r}"

    def test_the_same_change_to_a_file_it_did_not_read_refuses(self, tmp_path):
        """The control: the prior review never read chunk 02's file, so the
        same edit is chunk 02's first unreviewed work."""
        repo = tmp_path / "r"
        self._reviewed_with_two_read(repo, read_two=False)
        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 2, f"stderr={result.stderr!r}"
        line = next(ln for ln in result.stderr.splitlines() if ln.startswith("critic-begin:"))
        assert "new-chunk:" in line and "chunk(s) 02" in line, line

    def test_a_review_whose_mode_does_not_read_has_not_seen_a_chunk(self, tmp_path):
        """Only a full round sees a chunk; a review of unknown depth naming 02
        must not let 02's first commit ride a verify pass."""
        repo = tmp_path / "r"
        self._chunk_one_reviewed_then_fixed(repo)
        tree = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        evidence.append_fact(repo, "review", "rev-unknown-mode", {
            "base_tree": tree, "head_tree": tree, "files_changed": [], "files_reviewed": [],
            "findings": [], "mode": None, "scope": "demo", "chunks": ["02"],
            "head_commit": _git(repo, "rev-parse", "HEAD").stdout.strip(),
        })
        _commit_file(repo, "src/two.py", "y = 1\n", "feat(demo): two (Chunk 02)")
        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 2, f"stderr={result.stderr!r}"

    def test_a_plan_whose_base_resolves_to_no_ref_dispatches_with_the_trust_named(self, tmp_path):
        """When the check cannot run, the pass dispatches as before it existed,
        and says the trust went unchecked — refusing would block every fix
        round on a misconfigured base."""
        repo = tmp_path / "r"
        self._chunk_one_reviewed_then_fixed(repo)
        plan = repo / ".prawduct" / "artifacts" / "build-plan-demo.md"
        plan.write_text(plan.read_text().replace("base: main", "base: no-such-branch"))
        _commit_file(repo, "src/two.py", "y = 1\n", "feat(demo): two (Chunk 02)")
        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert "could not check whether this pass carries new chunk work" in (
            result.stdout + result.stderr
        )

    def test_an_uncommitted_widening_names_final(self, tmp_path):
        """`_seed_and_fix` leaves everything uncommitted, so HEAD-tree →
        working-tree is exactly the widened delta. `final` covers it.
        """
        repo = tmp_path / "r"
        _init_repo(repo)
        self._seed_and_fix(repo)
        for i in range(2 * 1 + 6):
            (repo / f"src/new_{i}.py").write_text(f"n = {i}\n")
        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 2
        assert "Re-dispatch as `final`" in result.stderr, result.stderr
        # The reason, not just the mode. This fixture sits on `main`, where
        # merge-base == HEAD, so a wrongly-True `committed_differs` would reach
        # `final` through the empty-span guard instead and the mode assertion
        # alone would still pass — leaving the branch this test names untested.
        assert "every change since the prior review is uncommitted" in result.stderr

    def _committed_widening(self, repo):
        _init_repo(repo)
        self._seed_and_fix(repo)
        # A feature branch, so a merge-base exists to span. The fix and the
        # widening both LAND — this is the post-commit shape of the incident.
        _git(repo, "checkout", "-q", "-b", "feature/demo")
        _commit_file(repo, "src/app.py", "x = 2  # fixed\n", "fix")
        for i in range(2 * 1 + 6):
            _commit_file(repo, f"src/new_{i}.py", f"n = {i}\n", f"more {i}")

    def test_a_committed_widening_with_code_in_flight_names_cumulative(self, tmp_path):
        """The defect this pins: a widening made of COMMITTED work demoted to a
        `final` whose interval cannot see a commit. The replacement was narrower
        than the interval refused for being too wide, so the re-dispatch reviewed
        whatever the working tree held — untracked strays, in the observed case —
        and reported it as the chunk's review. With judgeable work uncommitted
        and no blocker-free reviewed state behind HEAD, `final` starts at HEAD,
        so `cumulative`, which spans merge-base…HEAD, is the mode that covers it.
        """
        repo = tmp_path / "r"
        self._committed_widening(repo)
        (repo / "src" / "wip.py").write_text("w = 1\n")
        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 2
        assert "Re-dispatch as `cumulative`" in result.stderr, result.stderr
        assert "Re-dispatch as `final`" not in result.stderr

    def test_a_committed_widening_with_nothing_judgeable_uncommitted_names_final(
        self, tmp_path
    ):
        """The same committed widening with nothing judgeable in flight: `final`'s
        interval starts at the merge-base (the interval owner's answer), so it
        reaches the commits at inner-stage rigor, and sending the builder to the
        boundary `cumulative` would price the same span at boundary rigor. Red
        if the fallback re-derives the start instead of asking the owner."""
        repo = tmp_path / "r"
        self._committed_widening(repo)
        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 2
        assert "Re-dispatch as `final`" in result.stderr, result.stderr
        assert "starts at the merge-base" in result.stderr

    def test_a_committed_widening_with_no_span_falls_back_to_final(self, tmp_path):
        """Recommending a mode that would itself refuse at dispatch is the same
        class of defect. On the base branch `cumulative`'s merge-base IS HEAD,
        so its interval is empty; `final` is then the remaining full review and
        the message says it sees only the uncommitted part rather than claiming
        coverage it does not have.
        """
        repo = tmp_path / "r"
        _init_repo(repo)
        self._seed_and_fix(repo)
        _commit_file(repo, "src/app.py", "x = 2  # fixed\n", "fix")
        for i in range(2 * 1 + 6):
            _commit_file(repo, f"src/new_{i}.py", f"n = {i}\n", f"more {i}")
        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 2
        assert "Re-dispatch as `final`" in result.stderr, result.stderr
        # The reason, not just the mode: `final` is reached by three different
        # routes and only this one means "the span is empty".
        assert "HEAD's tree matches the merge-base's" in result.stderr
        assert "sees only the uncommitted part" in result.stderr

    def test_the_structured_fallback_mode_carries_both_answers(self, tmp_path):
        """`fallback_mode` is the structured half of the recommendation, and a
        key that is always the same string is indistinguishable from a constant
        — so both routes are asserted here, on the return value rather than on
        the English. That keeps the prose free to be reworded without the
        contract riding on it.
        """
        uncommitted = tmp_path / "u"
        _init_repo(uncommitted)
        self._seed_and_fix(uncommitted)
        for i in range(2 * 1 + 6):
            (uncommitted / f"src/new_{i}.py").write_text(f"n = {i}\n")
        result = cc.begin_review(uncommitted, "verify-resolutions")
        assert result["kind"] == "scope-widened"
        assert result["fallback_mode"] == "final"

        committed = tmp_path / "c"
        _init_repo(committed)
        self._seed_and_fix(committed)
        _git(committed, "checkout", "-q", "-b", "feature/demo")
        _commit_file(committed, "src/app.py", "x = 2  # fixed\n", "fix")
        for i in range(2 * 1 + 6):
            _commit_file(committed, f"src/new_{i}.py", f"n = {i}\n", f"more {i}")
        # Code in flight: with nothing judgeable uncommitted, `final` would start
        # at the merge-base and reach the commits (the test above pins that).
        (committed / "src" / "wip.py").write_text("w = 1\n")
        result = cc.begin_review(committed, "verify-resolutions")
        assert result["kind"] == "scope-widened"
        assert result["fallback_mode"] == "cumulative"
        # The prose and the structured field must not drift apart — the reader
        # acts on the message, the caller could act on the key.
        assert "`cumulative`" in result["reason"]

    def test_a_committed_widening_with_an_unresolvable_base_falls_back_to_final(
        self, tmp_path
    ):
        """Third route to `final`, and the one that rots quietly: a configured
        `base_branch:` that does not resolve fails closed upstream, so
        `cumulative` could not dispatch either. Same posture — recommend the
        mode that can run, and do not claim it covers the committed part.
        """
        repo = tmp_path / "r"
        _init_repo(repo)
        self._seed_and_fix(repo)
        _git(repo, "checkout", "-q", "-b", "feature/demo")
        (repo / ".prawduct" / "project-state.yaml").write_text(
            "base_branch: no-such-branch\n"
        )
        _commit_file(repo, "src/app.py", "x = 2  # fixed\n", "fix")
        for i in range(2 * 1 + 6):
            _commit_file(repo, f"src/new_{i}.py", f"n = {i}\n", f"more {i}")
        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 2
        assert "Re-dispatch as `final`" in result.stderr, result.stderr
        assert "no merge-base resolves" in result.stderr
        assert "sees only the uncommitted part" in result.stderr


class TestResolutionDirectiveDelivery:
    """End-to-end: the directive reaches the reviewer at dispatch, on that one
    mode, and changes no exit code.

    The trigger is narrow on purpose. A directive that prints on every dispatch
    is one the reader learns to skip, and `verify-resolutions` is the only mode
    whose output can weaken a gate — the other three cannot carry `resolutions`
    at all (consolidate fails closed on a resolutions payload in any other
    mode).
    """

    def _seed_and_fix(self, repo: Path) -> str:
        """Prior review fact with a blocker at the initial commit's real tree,
        then an uncommitted fix — the state a verify-resolutions dispatch needs.
        """
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        head_tree = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        (repo / ".prawduct").mkdir(exist_ok=True)
        _seed_prior_review_with_blocker(
            repo, head, head_tree=head_tree, head_commit=head
        )
        (repo / "src/app.py").write_text("x = 2  # fixed\n")
        return head

    def test_verify_resolutions_dispatch_delivers_it(self, tmp_path):
        repo = tmp_path / "r"
        _init_repo(repo)
        self._seed_and_fix(repo)
        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert cc.RESOLUTION_IS_A_CLAIM_DIRECTIVE in result.stdout

    def test_it_is_the_last_thing_in_the_dispatch_output(self, tmp_path):
        """Position is a deliverable, not a detail. This is a long tool result —
        manifest line, worktree line, record-lint block, marker line — and the
        reader acts on what it read last. Anything appended after this would
        push the one instruction in the message off the bottom.
        """
        repo = tmp_path / "r"
        _init_repo(repo)
        self._seed_and_fix(repo)
        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert result.stdout.rstrip().endswith(
            cc.RESOLUTION_IS_A_CLAIM_DIRECTIVE.rstrip()
        ), (
            "something now prints after the directive. Move it above, or move "
            "the directive back to last — the reader acts on the tail."
        )

    def test_the_severity_narrowing_rides_the_same_dispatch(self, tmp_path):
        """Both halves of the termination contract reach the same reader in the
        same tool result: what to rate, and what a resolution claims."""
        repo = tmp_path / "r"
        _init_repo(repo)
        self._seed_and_fix(repo)
        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert cc.VERIFY_RATES_BLOCKING_ONLY_DIRECTIVE in result.stdout

    def test_the_narrowing_precedes_the_resolution_directive(self, tmp_path):
        """Order tracks the reviewer's own sequence: it rates the delta, then
        judges the prior findings. The resolution warning stays last because it
        is the only one of the two whose subject can WEAKEN a gate, and the
        reader acts on the tail.
        """
        repo = tmp_path / "r"
        _init_repo(repo)
        self._seed_and_fix(repo)
        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert result.stdout.index(cc.VERIFY_RATES_BLOCKING_ONLY_DIRECTIVE) < result.stdout.index(
            cc.RESOLUTION_IS_A_CLAIM_DIRECTIVE
        ), (
            "the narrowing now prints after the resolution directive, which "
            "displaces the gate-weakening warning from the tail and states the "
            "severity rule after the severities were assigned."
        )

    @pytest.mark.parametrize("mode", ["chunk", "final", "cumulative"])
    def test_no_other_mode_delivers_the_narrowing(self, tmp_path, mode):
        """The narrowing is false in every other mode — those review work the
        builder CHOSE to do, and demoting their warnings would lose real
        review output rather than stop a self-inflicted round.
        """
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        (repo / ".prawduct").mkdir()
        if mode == "cumulative":
            _git(repo, "checkout", "-q", "-b", "feature/demo")
            _commit_file(repo, "src/feat.py", "z = 1\n", "feature work")
        else:
            (repo / "src/app.py").write_text("x = 2\n")
        result = _run_begin(repo, "--mode", mode)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert cc.VERIFY_RATES_BLOCKING_ONLY_DIRECTIVE not in result.stdout

    def test_a_demoted_dispatch_delivers_no_narrowing(self, tmp_path):
        """Exit 2 demotes to a full review (`final` on this fixture, whose
        widening is uncommitted), which rates every severity. Shipping the
        narrowing to that reviewer would silence warnings on a delta wide
        enough that the scope threshold just refused a partial review of it.
        """
        repo = tmp_path / "r"
        _init_repo(repo)
        self._seed_and_fix(repo)
        for i in range(2 * 1 + 6):
            (repo / f"src/new_{i}.py").write_text(f"n = {i}\n")
        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 2
        assert cc.VERIFY_RATES_BLOCKING_ONLY_DIRECTIVE not in result.stdout

    @pytest.mark.parametrize("mode", ["chunk", "final", "cumulative"])
    def test_no_other_mode_delivers_it(self, tmp_path, mode):
        """These modes cannot record resolutions, so the advice is noise — and
        noise is what teaches a reader to skip the line that matters.
        """
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        (repo / ".prawduct").mkdir()
        if mode == "cumulative":
            # cumulative scopes a COMMITTED bundle against the merge base, so a
            # dirty tree on the base branch is an empty diff and it refuses to
            # dispatch at all — which would pass this assertion for the wrong
            # reason (no dispatch rather than no directive).
            _git(repo, "checkout", "-q", "-b", "feature/demo")
            _commit_file(repo, "src/feat.py", "z = 1\n", "feature work")
        else:
            (repo / "src/app.py").write_text("x = 2\n")
        result = _run_begin(repo, "--mode", mode)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert cc.RESOLUTION_IS_A_CLAIM_DIRECTIVE not in result.stdout

    def test_a_refused_dispatch_delivers_nothing(self, tmp_path):
        """No prior review → exit 1 and the skill re-dispatches as chunk/final.
        Advice for a review that is not happening would be read as if it were.
        """
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        (repo / ".prawduct").mkdir()
        (repo / "src/app.py").write_text("x = 2\n")
        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 1
        assert cc.RESOLUTION_IS_A_CLAIM_DIRECTIVE not in result.stdout

    def test_a_widened_dispatch_delivers_nothing(self, tmp_path):
        """Exit 2 — the dispatch is demoted to `final`, which records no
        resolutions. Keyed off the manifest's mode rather than the `--mode`
        argument, so a demoted dispatch never reaches the print at all.
        """
        repo = tmp_path / "r"
        _init_repo(repo)
        self._seed_and_fix(repo)
        for i in range(2 * 1 + 6):
            (repo / f"src/new_{i}.py").write_text(f"n = {i}\n")
        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 2
        assert cc.RESOLUTION_IS_A_CLAIM_DIRECTIVE not in result.stdout

    def test_the_dispatch_it_annotates_is_otherwise_unchanged(self, tmp_path):
        """Advice fails soft: it rides an existing report and alters nothing
        about it. Same exit code, same manifest, same marker as the dispatch
        tests above assert without it.
        """
        repo = tmp_path / "r"
        _init_repo(repo)
        self._seed_and_fix(repo)
        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        assert manifest["mode"] == VERIFY_MODE
        assert manifest["roster"] == ["reviewer"]
        ok, reason = cc.validate_manifest(manifest)
        assert ok, reason
        assert (repo / MARKER_REL).is_file()


class TestWorktreeVisibility:
    """PDT-WT9K — the review makes its resolved target VISIBLE, and refuses when
    the shell's repo differs from the resolved tree (never a silent wrong tree)."""

    def test_manifest_carries_worktree_and_branch(self, tmp_path):
        repo = tmp_path / "r"
        _init_repo(repo)  # -b main
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        (repo / ".prawduct").mkdir()
        (repo / "src/app.py").write_text("x = 2\n")  # a chunk diff
        result = _run_begin(repo, "--mode", "chunk")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        assert Path(manifest["worktree"]).name == "r"
        assert manifest["branch"] == "main"
        # The dispatch print names the tree so a wrong one is obvious.
        assert "reviewing worktree" in result.stdout
        assert "branch main" in result.stdout

    def test_refuses_when_cwd_repo_differs_from_resolved(self, tmp_path):
        # Shell in repo A, but CLAUDE_PROJECT_DIR pinned to a DIFFERENT repo B —
        # the review would target B while you work in A. Refuse loudly.
        repo_a = tmp_path / "a"
        _init_repo(repo_a)
        _commit_file(repo_a, "a.py", "x = 1\n", "a")
        repo_b = tmp_path / "b"
        _init_repo(repo_b)
        _commit_file(repo_b, "b.py", "y = 1\n", "b")
        (repo_b / ".prawduct").mkdir()  # onboarded, so we reach the refuse
        (repo_b / "b.py").write_text("y = 2\n")
        result = run_hook(
            "critic-begin",
            "--mode",
            "chunk",
            cwd=str(repo_a),
            env={**_git_env(repo_a), "CLAUDE_PLUGIN_ROOT": str(ROOT),
        "CLAUDE_PROJECT_DIR": str(repo_b)},
        )
        assert result.returncode == 1
        assert "refusing" in result.stderr
        # And no manifest was written for the wrong tree.
        assert not (repo_b / PARTIALS_REL / "manifest.json").exists()

    def test_same_worktree_does_not_refuse(self, tmp_path):
        # The common case: cwd IS the resolved tree — no refuse.
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        (repo / ".prawduct").mkdir()
        (repo / "src/app.py").write_text("x = 2\n")
        result = _run_begin(repo, "--mode", "chunk")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert "refusing" not in result.stderr
        assert (repo / PARTIALS_REL / "manifest.json").exists()

    def test_detached_head_records_null_branch(self, tmp_path):
        # gitstate.current_branch returns None on a detached HEAD (an honest
        # null, not a misleading guess), so the manifest carries branch: null
        # and validate_manifest accepts it — the case current_branch exists for.
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        (repo / ".prawduct").mkdir()
        _git(repo, "checkout", "--quiet", head)  # detach HEAD
        (repo / "src/app.py").write_text("x = 2\n")
        result = _run_begin(repo, "--mode", "chunk")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        assert manifest["branch"] is None
        assert "(detached)" in result.stdout


class TestRecordLintInManifest:
    """Record checks are answered at DISPATCH and carried in the manifest, so a
    reviewer reads the result instead of re-deriving it — and the control's own
    yield rides into the review fact, where it can be queried rather than
    argued about (`nonfunctional-requirements.md` § Direction)."""

    def _dispatch(self, tmp_path, plan: str | None = None):
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        (repo / ".prawduct" / "artifacts").mkdir(parents=True)
        (repo / ".prawduct" / "project-state.yaml").write_text("project_name: t\n")
        if plan is not None:
            (repo / ".prawduct" / "artifacts" / "build-plan.md").write_text(plan)
        _commit_file(repo, ".prawduct/keep", "", "seed prawduct")
        (repo / "src/app.py").write_text("x = 2\n")
        result = _run_begin(repo, "--mode", "chunk")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        return repo, manifest, result

    def test_manifest_carries_a_record_lint_block(self, tmp_path):
        _repo, manifest, _res = self._dispatch(tmp_path)
        lint = manifest["record_lint"]
        # `chunks_graded` added in the open (#1051): record-lint grades every
        # chunk the review fact names, and lists them; `chunk_graded` stays.
        # `not_run_because` added in the open: why a null count has no unchecked
        # line (test files in a language without rules), for the dispatch line.
        assert set(lint) == {
            "records", "chunk_graded", "chunks_graded", "plan_graded", "findings",
            "unchecked", "counts", "not_run_because",
        }
        # Every check is present with an explicit tally, so a zero is visibly a
        # zero rather than a key a consumer has to interpret — and a check that
        # produced no answer is None, which a zero cannot be told apart from.
        assert set(lint["counts"]) == set(record_lint.CHECKS)


    def test_manifest_carries_a_prior_dispositions_block(self, tmp_path):
        """The wiring, not the pure function. Every other test of this feature
        exercises `dispositions.prior_dispositions` directly; this is the only
        path a REVIEWER ever sees, and the protocol text teaches them to read
        these exact keys."""
        _repo, manifest, _res = self._dispatch(tmp_path)
        priors = manifest["prior_dispositions"]
        assert set(priors) >= {"entries", "matched", "shown", "truncated"}
        # A repo with no dispositions yields an EMPTY block, not a missing key —
        # the protocol tells reviewers `unavailable` means the join failed, so
        # absence has to be distinguishable from failure.
        assert priors["entries"] == []
        assert priors["matched"] == 0
        assert "unavailable" not in priors

    def test_a_dispositioned_finding_in_scope_reaches_the_manifest(self, tmp_path):
        """End to end: a recorded ACCEPT on a finding citing a file this
        dispatch changes comes back on the manifest, through the real
        `begin_review` path."""
        from lib import dispositions as _d

        repo, manifest, _res = self._dispatch(tmp_path)
        changed = manifest["files_changed"][0]
        scope = "tactical-scope"
        evidence.append_fact(
            repo, "review", "rev-prior-1",
            {
                "base_tree": "a" * 40, "head_tree": "b" * 40, "mode": "final",
                "scope": scope,
                "findings": [{
                    "fid": "R-9", "severity": "warning", "goal": "Nothing Is Broken",
                    "title": "an answered question", "files": [changed],
                }],
            },
        )
        _d.record(repo, "rev-prior-1", "R-9", _d.ACCEPT, reason="by design")
        _abandon(repo)
        result = _run_begin(repo, "--mode", "chunk", "--scope", scope)
        assert result.returncode == 0, result.stderr
        priors = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())[
            "prior_dispositions"
        ]
        assert [e["fid"] for e in priors["entries"]] == ["R-9"]
        assert priors["entries"][0]["reason"] == "by design"

    def test_a_disposition_from_another_scope_does_not_reach_the_manifest(self, tmp_path):
        """The filter that keeps the block from becoming 91% of the manifest.
        Measured on a live dispatch before it existed: 92 entries, ~5,700
        tokens, 2.7x the protocol file the block exists to shorten — because a
        repo's hottest files are cited by nearly every finding it has ever
        recorded."""
        from lib import dispositions as _d

        repo, manifest, _res = self._dispatch(tmp_path)
        changed = manifest["files_changed"][0]
        evidence.append_fact(
            repo, "review", "rev-other-1",
            {
                "base_tree": "a" * 40, "head_tree": "b" * 40, "mode": "final",
                "scope": "some-unrelated-scope",
                "findings": [{
                    "fid": "R-9", "severity": "warning", "goal": "Nothing Is Broken",
                    "title": "answered for other work", "files": [changed],
                }],
            },
        )
        _d.record(repo, "rev-other-1", "R-9", _d.ACCEPT, reason="different work")
        _abandon(repo)
        result = _run_begin(repo, "--mode", "chunk", "--scope", "tactical-scope")
        assert result.returncode == 0, result.stderr
        priors = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())[
            "prior_dispositions"
        ]
        assert priors["entries"] == []

    def test_a_review_recorded_without_a_scope_matches_nothing(self, tmp_path):
        """The docstring makes this normative — "reviews recorded without a
        scope match nothing rather than everything" — because an unscoped fact
        cannot claim to be about this work, and an advisory block whose failure
        mode is drowning the review should fail toward carrying less."""
        from lib import dispositions as _d

        repo, manifest, _res = self._dispatch(tmp_path)
        changed = manifest["files_changed"][0]
        evidence.append_fact(
            repo, "review", "rev-unscoped-1",
            {
                "base_tree": "a" * 40, "head_tree": "b" * 40, "mode": "final",
                "scope": None,
                "findings": [{
                    "fid": "R-9", "severity": "warning", "goal": "Nothing Is Broken",
                    "title": "answered, but for unknown work", "files": [changed],
                }],
            },
        )
        _d.record(repo, "rev-unscoped-1", "R-9", _d.ACCEPT, reason="no scope recorded")
        store = evidence.read_facts(repo)
        assert _d.prior_dispositions(store, [changed], scope="tactical-scope")["entries"] == []
        # ...and the same fact IS carried when the caller asks unscoped, so this
        # is the scope axis filtering, not the file axis silently dropping it.
        assert _d.prior_dispositions(store, [changed], scope=None)["matched"] == 1

    def test_a_missing_declared_deliverable_lands_in_the_manifest(self, tmp_path):
        plan = (
            "# Plan\n\n## Status\n\n- [ ] Chunk 01: do it\n\n"
            "### Chunk 01: do it\n\n"
            "- **Deliverables:** `src/never_built.py`\n"
        )
        _repo, manifest, result = self._dispatch(tmp_path, plan)
        findings = manifest["record_lint"]["findings"]
        assert [f["check"] for f in findings] == ["chunk-ref-missing"]
        assert "src/never_built.py" in findings[0]["detail"]
        # The dispatching agent sees it without opening the manifest.
        assert "record-lint" in result.stdout
        assert "src/never_built.py" in result.stdout

    def test_a_lint_finding_never_blocks_dispatch_and_consolidation_rates_it(self, tmp_path):
        """Renegotiated contract: this pin used to say a lint finding never
        reaches the fact's counts, because a REVIEWER relayed it as a finding
        and that relay was where its blocking force came from. Consolidation
        now delivers it at the severity record-lint assigns, so the missing
        deliverable blocks from the fact with no partial mentioning it.
        Dispatch still never refuses on it."""
        plan = (
            "# Plan\n\n## Status\n\n- [ ] Chunk 01: do it\n\n"
            "### Chunk 01: do it\n\n"
            "- **Deliverables:** `src/never_built.py`\n"
        )
        _repo, manifest, result = self._dispatch(tmp_path, plan)
        assert result.returncode == 0
        assert manifest["record_lint"]["findings"], "the finding exists…"
        body = cc.build_fact_body(manifest, [])
        assert body["counts"] == {"blocking": 1, "warning": 0, "note": 0}
        assert "src/never_built.py" in body["findings"][0]["recommendation"]

    def test_the_fact_carries_the_yield(self, tmp_path):
        """The observable-yield obligation: a control born after 2026-07-29
        must leave something queryable behind, not printed output."""
        _repo, manifest, _res = self._dispatch(tmp_path)
        body = cc.build_fact_body(manifest, [])
        assert body["record_lint"] == manifest["record_lint"]

    def test_an_absent_lint_block_does_not_break_the_fact(self, tmp_path):
        """A manifest written by an older dispatch carries no `record_lint`;
        the fact records None rather than failing to build."""
        _repo, manifest, _res = self._dispatch(tmp_path)
        manifest.pop("record_lint")
        assert cc.build_fact_body(manifest, [])["record_lint"] is None


def _lint(findings=(), unchecked=()) -> dict:
    """A `record_lint` manifest block with the given results."""
    return {
        "records": [], "chunk_graded": "01", "chunks_graded": ["01"],
        "plan_graded": "p.md", "findings": list(findings),
        "unchecked": list(unchecked), "counts": {},
    }


def _lint_finding(check: str, path: str = ".prawduct/artifacts/p.md", line=None,
                  detail: str = "the detail") -> dict:
    return {"check": check, "path": path, "line": line, "detail": detail}


class TestTestScopeReachesTheReview:
    """The test-scope detector's ruling, at the layer it was made about: a change
    that newly imports the product in a root conftest is BLOCKING at the merge
    boundary and an observation inside it (owner ruling 2026-11-24). Dispatch
    computes the result for real; consolidation rates it from the manifest."""

    def _dispatch(self, tmp_path, conftest: str):
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "myapp/__init__.py", "", "app")
        _commit_file(repo, "tests/conftest.py", "import pytest\n", "tests")
        (repo / ".prawduct" / "artifacts").mkdir(parents=True)
        (repo / ".prawduct" / "project-state.yaml").write_text("project_name: t\n")
        _commit_file(repo, ".prawduct/keep", "", "seed prawduct")
        (repo / "tests/conftest.py").write_text(conftest)
        result = _run_begin(repo, "--mode", "chunk")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        return repo, json.loads((repo / PARTIALS_REL / "manifest.json").read_text())

    def test_an_introduced_root_conftest_import_blocks_at_the_boundary_only(self, tmp_path):
        repo, manifest = self._dispatch(tmp_path, "import pytest\nimport myapp\n")
        [found] = [f for f in manifest["record_lint"]["findings"]
                   if f["check"] == "test-scope-conftest"]
        assert (found["path"], found["line"]) == ("tests/conftest.py", 2)

        inner = cc.build_fact_body(manifest, [])
        assert inner["counts"]["blocking"] == 0
        assert any("test-scope-conftest" in o["title"] for o in inner["observations"])

        head = _git(repo, "rev-parse", "HEAD").stdout.strip()
        _set_marker(repo)
        _write_manifest(repo, head, mode=CUMULATIVE_MODE, stage="boundary",
                        roster=["reviewer"], record_lint=manifest["record_lint"])
        _write_partial(repo, "reviewer", head, findings=[])
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        fact = _store_facts(repo, "review")[-1]
        [finding] = [f for f in fact["body"]["findings"] if "test-scope-conftest" in f["title"]]
        assert finding["severity"] == "blocking"
        assert "prawduct:allow prawduct/test-scope" in finding["recommendation"]
        assert finding in ca_mod.unresolved_blocking(fact, set())

    def test_a_waived_import_reaches_the_review_as_nothing(self, tmp_path):
        """The control: the same change, waived with a reason, carries no result."""
        _repo, manifest = self._dispatch(
            tmp_path,
            "import pytest\nimport myapp  # prawduct:allow prawduct/test-scope -- plugin registration\n",
        )
        assert [f for f in manifest["record_lint"]["findings"]
                if f["check"].startswith("test-")] == []
        assert manifest["record_lint"]["counts"]["test-scope-conftest"] == 0


class TestRecordLintReachesTheReview:
    """Record-lint results reach the review from the code that computed them.

    A reviewer used to relay each one as a finding, and that relay was the only
    route by which a blocking record result reached `unresolved_blocking`: the
    manifest's `record_lint` rides into the fact as data and no gate reads it.
    Consolidation now converts each result itself, at the severity record-lint
    assigns for the review's stage, so no partial has to mention it."""

    def _consolidate(self, tmp_path, lint, *, mode=CUMULATIVE_MODE, stage="boundary",
                     roster=None):
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _set_marker(repo)
        roster = roster or ["correctness", "design", "sustainability"]
        _write_manifest(repo, head, mode=mode, stage=stage, roster=roster,
                        record_lint=lint)
        for role in roster:
            _write_partial(repo, role, head, findings=[])
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        return repo, _store_facts(repo, "review")[-1], result

    def test_a_blocking_record_result_blocks_with_no_partial_mentioning_it(self, tmp_path):
        repo, fact, result = self._consolidate(tmp_path, _lint(findings=[
            _lint_finding("chunk-ref-missing", path="chunk 01", line=12,
                          detail="declared deliverable `src/x.py` does not exist"),
        ]))
        [finding] = fact["body"]["findings"]
        assert finding["severity"] == "blocking"
        assert finding["goal"] == "Nothing Is Missing"
        assert "chunk-ref-missing" in finding["title"]
        assert "`src/x.py`" in finding["recommendation"]
        # The gate's own predicate, not a proxy: the fact blocks.
        assert ca_mod.unresolved_blocking(fact, set()) == [finding]
        assert "NEXT-ACTION: 1 BLOCKING finding(s)" in result.stdout

    def test_a_clean_lint_and_clean_partials_consolidate_clean(self, tmp_path):
        """No backlog walk and no learnings cross-check: a review whose
        reviewers raise nothing and whose lint found nothing records nothing."""
        _repo, fact, _result = self._consolidate(tmp_path, _lint())
        assert fact["body"]["findings"] == []
        assert fact["body"]["observations"] == []
        assert fact["body"]["counts"] == {"blocking": 0, "warning": 0, "note": 0}

    def test_an_old_manifest_without_record_lint_adds_nothing(self, tmp_path):
        _repo, fact, _result = self._consolidate(tmp_path, None)
        assert fact["body"]["findings"] == []

    def test_the_boundary_rates_every_check_at_its_table_severity(self, tmp_path):
        _repo, fact, _result = self._consolidate(tmp_path, _lint(findings=[
            _lint_finding("learnings-over-budget", path=".claude/rules/learnings/core.md"),
            _lint_finding("governed-by-gap"),
            _lint_finding("suite-total-claim", path="README.md", line=3),
        ]))
        severities = {f["title"].split(":")[0]: f["severity"] for f in fact["body"]["findings"]}
        assert severities == {
            "record-lint learnings-over-budget": "blocking",
            "record-lint governed-by-gap": "warning",
        }
        [obs] = fact["body"]["observations"]
        assert "suite-total-claim" in obs["title"]
        assert obs["files"] == ["README.md"]

    def test_the_inner_stage_keeps_only_the_inner_blocking_set(self, tmp_path):
        """At `inner` only a missing declared deliverable (a dropped
        requirement) stays a finding; the learnings budget rows that block at
        the boundary, and every WARNING row, are observations."""
        _repo, fact, _result = self._consolidate(tmp_path, _lint(findings=[
            _lint_finding("chunk-ref-missing", path="chunk 01"),
            _lint_finding("learnings-over-budget", path=".claude/rules/learnings/core.md"),
            _lint_finding("governed-by-gap"),
        ]), mode=FINAL_MODE, stage="inner")
        assert [f["severity"] for f in fact["body"]["findings"]] == ["blocking"]
        assert "chunk-ref-missing" in fact["body"]["findings"][0]["title"]
        assert len(fact["body"]["observations"]) == 2

    def test_a_verify_pass_carries_only_the_blocking_results(self, tmp_path):
        """A verify pass keeps only observations that judge a named fix; a lint
        result judges none, so below the inner BLOCKING set it is dropped —
        the boundary review re-reads it."""
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _set_marker(repo)
        _write_manifest(repo, head, id="rev-verify-lint", mode=VERIFY_MODE,
                        stage="inner", roster=["reviewer"], record_lint=_lint(findings=[
                            _lint_finding("chunk-ref-missing", path="chunk 01"),
                            _lint_finding("governed-by-gap"),
                        ]))
        _write_partial(repo, "reviewer", head, findings=[])
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        fact = _store_facts(repo, "review")[-1]
        assert [f["severity"] for f in fact["body"]["findings"]] == ["blocking"]
        assert fact["body"]["observations"] == []

    def test_two_results_of_one_check_at_one_place_keep_both_details(self, tmp_path):
        """Several missing deliverables on one `**Deliverables:**` line report
        against the same chunk; titled by check and place alone they merged into
        one finding and every detail but the first was lost, so the builder met
        one item per round. One finding per (check, place) now lists them all."""
        _repo, fact, _result = self._consolidate(tmp_path, _lint(findings=[
            _lint_finding("chunk-ref-missing", path="chunk 01", line=7,
                          detail="declared deliverable `a.py` does not exist"),
            _lint_finding("chunk-ref-missing", path="chunk 01", line=7,
                          detail="declared deliverable `b.py` does not exist"),
        ]))
        [finding] = fact["body"]["findings"]
        assert "`a.py`" in finding["recommendation"]
        assert "`b.py`" in finding["recommendation"]

    def test_two_chunks_whose_check_could_not_run_keep_both_reasons(self, tmp_path):
        _repo, fact, _result = self._consolidate(tmp_path, _lint(unchecked=[
            "chunk-ref-missing unchecked — chunk 01's deliverable check did not run",
            "chunk-ref-missing unchecked — chunk 02's deliverable check did not run",
        ]))
        [finding] = fact["body"]["findings"]
        assert finding["severity"] == "blocking"
        assert "chunk 01's" in finding["recommendation"]
        assert "chunk 02's" in finding["recommendation"]

    @pytest.mark.parametrize("entry,expected", [
        ("chunk-ref-missing unchecked — the plan is unreadable", "blocking"),
        ("chunk-ref-missing no-subject — no plan; the change-log declares it", None),
        ("chunk-ref-missing graded chunk 01 of p.md: chunk 01 was inferred", None),
        ("learnings-over-budget unchecked — git could not resolve the base", "warning"),
        ("learnings-over-budget, learnings-budget-unreasoned unchecked — unparseable", "warning"),
        ("governed-by-gap unchecked on p.md — unreadable", None),
        ("unknown-reopen-target unchecked on f.md — the change log is unreadable", None),
    ])
    def test_an_unchecked_entry_takes_its_shape_severity(self, tmp_path, entry, expected):
        """`unchecked` is not a pass: an entry inherits one step below its
        check's severity, except the three `chunk-ref-missing` shapes — a check
        that could not run blocks, while a plan-less scope and an inferred
        subject are assumptions, never failures."""
        _repo, fact, _result = self._consolidate(tmp_path, _lint(unchecked=[entry]))
        findings, observations = fact["body"]["findings"], fact["body"]["observations"]
        if expected is None:
            assert findings == [] and len(observations) == 1
            assert entry in observations[0]["recommendation"]
        else:
            assert [f["severity"] for f in findings] == [expected]
            assert entry in findings[0]["recommendation"]
            assert observations == []


class TestAnAnsweredRecordLintResultIsNotReRaised:
    """A reviewer told `prior_dispositions` would decline to re-raise an
    accepted finding; consolidation records record-lint results itself, so it
    has to honour the same answers or every round re-asks them.

    Identity is the result itself — check, place and every detail — so a
    materially changed result is a new one. A WARNING is answered by an
    accept or a file. A BLOCKING result is answered only by what the gate
    already accepts as clearing a blocker: a `waived` resolution fact. An
    owner-ruled accept does not clear a blocker at the gate, so it does not
    stop a re-raise either; a second, weaker route would be worse."""

    def _repo(self, tmp_path):
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        return repo, head

    def _review(self, repo, head, review_id, lint, *, mode=CUMULATIVE_MODE, stage="boundary"):
        _set_marker(repo)
        _write_manifest(repo, head, id=review_id, mode=mode, stage=stage,
                        record_lint=lint)
        for role in ("correctness", "design", "sustainability"):
            _write_partial(repo, role, head, findings=[])
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        return next(f for f in _store_facts(repo, "review") if f["id"] == review_id)

    GAP = _lint_finding("governed-by-gap", detail="data-model carries 8 norms, plan disposes 7")
    MISSING = _lint_finding("chunk-ref-missing", path="chunk 01",
                            detail="declared deliverable `x.py` does not exist")

    def test_an_accepted_warning_is_not_re_raised(self, tmp_path):
        repo, head = self._repo(tmp_path)
        first = self._review(repo, head, "rev-lint-0001", _lint(findings=[self.GAP]))
        [finding] = first["body"]["findings"]
        assert _dispositions_mod.record(
            repo, "rev-lint-0001", finding["fid"], _dispositions_mod.ACCEPT,
            reason="the eighth norm is out of scope",
        )["status"] == "recorded"

        second = self._review(repo, head, "rev-lint-0002", _lint(findings=[self.GAP]))
        assert second["body"]["findings"] == []
        [obs] = second["body"]["observations"]
        assert f"rev-lint-0001/{finding['fid']}" in obs["recommendation"]
        assert "the eighth norm is out of scope" in obs["recommendation"]

    def test_a_filed_warning_is_not_re_raised(self, tmp_path):
        repo, head = self._repo(tmp_path)
        first = self._review(repo, head, "rev-lint-0001", _lint(findings=[self.GAP]))
        fid = first["body"]["findings"][0]["fid"]
        assert _dispositions_mod.record(
            repo, "rev-lint-0001", fid, _dispositions_mod.FILE, backlog_id="#42",
        )["status"] == "recorded"
        second = self._review(repo, head, "rev-lint-0002", _lint(findings=[self.GAP]))
        assert second["body"]["findings"] == []

    def test_an_accepted_warning_whose_line_moved_is_not_re_raised(self, tmp_path):
        """Plans and fragments are edited all through a build, so the line a
        result sits on moves while the result stays the same. The control is the
        changed-detail case below: the file and details decide, the line does
        not."""
        repo, head = self._repo(tmp_path)
        at_10 = {**self.GAP, "line": 10}
        first = self._review(repo, head, "rev-lint-0001", _lint(findings=[at_10]))
        _dispositions_mod.record(
            repo, "rev-lint-0001", first["body"]["findings"][0]["fid"],
            _dispositions_mod.ACCEPT, reason="out of scope",
        )
        at_14 = {**self.GAP, "line": 14}
        second = self._review(repo, head, "rev-lint-0002", _lint(findings=[at_14]))
        assert second["body"]["findings"] == []
        other_file = {**self.GAP, "line": 10, "path": ".prawduct/artifacts/q.md"}
        third = self._review(repo, head, "rev-lint-0003", _lint(findings=[other_file]))
        assert [f["severity"] for f in third["body"]["findings"]] == ["warning"]

    def test_a_fixed_disposition_does_not_answer_a_result_still_reported(self, tmp_path):
        """`--fixed` says the builder fixed it; the lint reporting the identical
        result again is the evidence it was not, so it is raised."""
        repo, head = self._repo(tmp_path)
        first = self._review(repo, head, "rev-lint-0001", _lint(findings=[self.GAP]))
        assert _dispositions_mod.record(
            repo, "rev-lint-0001", first["body"]["findings"][0]["fid"],
            _dispositions_mod.FIXED, paths=[".prawduct/artifacts/p.md"],
        )["status"] == "recorded"
        second = self._review(repo, head, "rev-lint-0002", _lint(findings=[self.GAP]))
        assert [f["severity"] for f in second["body"]["findings"]] == ["warning"]

    def test_an_answer_under_another_scope_suppresses_nothing(self, tmp_path):
        """The evidence store is shared by every branch of a clone. An accept
        recorded for one unit of work must not silence the same result in
        another; the control is the same accept under the same scope."""
        repo, head = self._repo(tmp_path)

        def review(review_id, scope):
            _set_marker(repo)
            _write_manifest(repo, head, id=review_id, mode=CUMULATIVE_MODE,
                            stage="boundary", record_lint=_lint(findings=[self.GAP]),
                            scope=scope)
            for role in ("correctness", "design", "sustainability"):
                _write_partial(repo, role, head, findings=[])
            result = _run_consolidate(repo)
            assert result.returncode == 0, f"stderr={result.stderr!r}"
            return next(f for f in _store_facts(repo, "review") if f["id"] == review_id)

        first = review("rev-lint-0001", "unit-a")
        _dispositions_mod.record(
            repo, "rev-lint-0001", first["body"]["findings"][0]["fid"],
            _dispositions_mod.ACCEPT, reason="out of scope for unit-a",
        )
        other = review("rev-lint-0002", "unit-b")
        assert [f["severity"] for f in other["body"]["findings"]] == ["warning"]
        same = review("rev-lint-0003", "unit-a")
        assert same["body"]["findings"] == []

    def test_a_changed_detail_is_a_new_result(self, tmp_path):
        repo, head = self._repo(tmp_path)
        first = self._review(repo, head, "rev-lint-0001", _lint(findings=[self.GAP]))
        _dispositions_mod.record(
            repo, "rev-lint-0001", first["body"]["findings"][0]["fid"],
            _dispositions_mod.ACCEPT, reason="out of scope",
        )
        changed = {**self.GAP, "detail": "data-model carries 9 norms, plan disposes 7"}
        second = self._review(repo, head, "rev-lint-0002", _lint(findings=[changed]))
        assert [f["severity"] for f in second["body"]["findings"]] == ["warning"]

    def test_a_blocker_accepted_under_an_owner_ruling_still_blocks(self, tmp_path):
        """An owner-ruled accept is a disposition, and no disposition clears a
        blocker at the gate (`coverage_algebra` reads resolution facts), so the
        next review re-raises the result rather than inventing a weaker way."""
        repo, head = self._repo(tmp_path)
        first = self._review(repo, head, "rev-lint-0001", _lint(findings=[self.MISSING]))
        fid = first["body"]["findings"][0]["fid"]
        assert _dispositions_mod.record(
            repo, "rev-lint-0001", fid, _dispositions_mod.ACCEPT,
            reason="built elsewhere", owner_ruling="owner, 2026-11-10",
        )["status"] == "recorded"
        second = self._review(repo, head, "rev-lint-0002", _lint(findings=[self.MISSING]))
        assert [f["severity"] for f in second["body"]["findings"]] == ["blocking"]
        assert ca_mod.unresolved_blocking(second, set())

    def test_a_blocker_waived_by_a_resolution_does_not_re_block(self, tmp_path):
        """A `waived` resolution is what the gate accepts as clearing a blocker,
        so an identical result after one is carried as an observation naming it."""
        repo, head = self._repo(tmp_path)
        first = self._review(repo, head, "rev-lint-0001", _lint(findings=[self.MISSING]))
        fid = first["body"]["findings"][0]["fid"]
        evidence.append_fact(repo, "resolution", f"rev-verify-0001:rev-lint-0001:{fid}", {
            "finding": {"review_id": "rev-lint-0001", "fid": fid},
            "disposition": "waived", "verified_by": "rev-verify-0001",
            "at_tree": "headtree000000000000", "rationale": "owner ruled it out",
        })
        second = self._review(repo, head, "rev-lint-0002", _lint(findings=[self.MISSING]))
        assert second["body"]["findings"] == []
        [obs] = second["body"]["observations"]
        assert f"rev-lint-0001/{fid}" in obs["recommendation"]

    def test_a_reviewer_finding_with_the_same_title_answers_nothing(self, tmp_path):
        """Only a result consolidation itself recorded can answer a later one —
        a reviewer naming a finding like a lint result must not suppress it."""
        repo, head = self._repo(tmp_path)
        _set_marker(repo)
        _write_manifest(repo, head, id="rev-lint-0001", mode=CUMULATIVE_MODE,
                        stage="boundary", record_lint=_lint())
        _write_partial(repo, "correctness", head, findings=[{
            "name": f"record-lint governed-by-gap: {self.GAP['path']}",
            "goal": cc.RECORD_LINT_GOAL, "severity": "warning",
            "recommendation": self.GAP["detail"], "files": [self.GAP["path"]],
        }])
        _write_partial(repo, "design", head, findings=[])
        _write_partial(repo, "sustainability", head, findings=[])
        assert _run_consolidate(repo).returncode == 0
        _dispositions_mod.record(repo, "rev-lint-0001", "R-1", _dispositions_mod.ACCEPT,
                                 reason="spoof")
        second = self._review(repo, head, "rev-lint-0002", _lint(findings=[self.GAP]))
        assert [f["severity"] for f in second["body"]["findings"]] == ["warning"]


#: Every value a new manifest may write as ``scope_chosen_by``: the dispatch's
#: override, else the work-unit binding's route. ``branch-name`` and
#: ``not-resolved`` are history — readers accept them in old facts, and nothing
#: writes them (additive-first: a retired value is never repurposed).
SCOPE_CHOSEN_BY_WRITTEN = {"binding", "legacy-pointer", "legacy-default", "explicit-args", "none"}
SCOPE_CHOSEN_BY_RETIRED = {"branch-name", "not-resolved"}


class TestScopeAttribution:
    """Which unit the RECORD says the review was of: the checkout's work-unit
    binding (``lib.work_unit``), or the dispatch's explicit override.

    An unbounded `active_build_plan` attributed the manifest, the review fact
    and the ledger event to an unrelated plan — with the pointer correct every
    time, which is why nothing here repoints it.
    """

    def _repo_with_scoped_plan(self, tmp_path, branch: str) -> Path:
        """`mine` claims `fix/mine`; `other` is the pointer's plan and claims
        nothing. A claim existing anywhere closes the legacy window, so on any
        other branch the pointer answers nothing."""
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        artifacts = repo / ".prawduct" / "artifacts"
        artifacts.mkdir(parents=True)
        (repo / ".prawduct" / "project-state.yaml").write_text(
            "project_name: t\nactive_build_plan: artifacts/build-plan-other.md\n"
        )
        (artifacts / "build-plan-other.md").write_text(
            "---\nartifact: build-plan\nscope: other\n---\n\n# Plan\n\n"
            "## Status\n\n- [ ] Chunk 01: other\n\n"
            "### Chunk 01: other\n\n- **Deliverables:** `src/app.py`\n"
        )
        (artifacts / "build-plan-mine.md").write_text(
            "---\nartifact: build-plan\nscope: mine\nbranch: fix/mine\n---\n\n# Plan\n\n"
            "## Status\n\n- [ ] Chunk 01: mine\n\n"
            "### Chunk 01: mine\n\n- **Deliverables:** `src/app.py`\n"
        )
        _commit_file(repo, ".prawduct/keep", "", "seed prawduct")
        _git(repo, "checkout", "-b", branch, "--quiet")
        (repo / "src/app.py").write_text("x = 2\n")
        return repo

    def _manifest(self, repo) -> dict:
        return json.loads((repo / PARTIALS_REL / "manifest.json").read_text())

    def test_scope_is_the_binding_when_the_dispatch_omits_it(self, tmp_path):
        """No `--scope`, and the record still names the plan claiming this branch.

        Derived in code rather than left to the dispatching agent to read off
        the pointer — that read is where the misattribution enters.
        """
        repo = self._repo_with_scoped_plan(tmp_path, "fix/mine")
        result = _run_begin(repo, "--mode", "chunk", "--chunks", "01")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        manifest = self._manifest(repo)
        assert manifest["scope"] == "mine"
        assert manifest["scope_chosen_by"] == "binding"
        assert manifest["scope_unresolved_cause"] is None
        assert manifest["scope_reason"] is None
        assert manifest["record_lint"]["plan_graded"].endswith("build-plan-mine.md")

    def test_an_explicit_scope_still_wins(self, tmp_path):
        repo = self._repo_with_scoped_plan(tmp_path, "fix/mine")
        result = _run_begin(repo, "--mode", "chunk", "--chunks", "01", "--scope", "other")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        manifest = self._manifest(repo)
        assert manifest["scope"] == "other"
        assert manifest["scope_chosen_by"] == "explicit-args"
        assert manifest["record_lint"]["plan_graded"].endswith("build-plan-other.md")

    def test_the_dispatch_line_names_the_subject_and_what_did_not_run(
        self, tmp_path
    ):
        """The dispatch output is what the reviewing agent reads before assessing
        anything, so it is where a null must not pass for a zero.

        `record-lint clean … checks run: <every check>` was the old line, printed
        whether or not each check ran — the report that vouched for work nobody
        did, which is the thing record-lint exists to refuse.
        """
        repo = self._repo_with_scoped_plan(tmp_path, "fix/mine")
        result = _run_begin(repo, "--mode", "chunk", "--chunks", "01")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert "record-lint graded chunk 01 of" in result.stdout
        assert "build-plan-mine.md" in result.stdout
        assert "scope mine, binding" in result.stdout

    def test_a_dispatch_with_no_gradable_chunk_says_what_did_not_run(self, tmp_path):
        """A check with no subject is reported as not-run, not as a clean pass."""
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        (repo / ".prawduct" / "artifacts").mkdir(parents=True)
        (repo / ".prawduct" / "project-state.yaml").write_text("project_name: t\n")
        _commit_file(repo, ".prawduct/keep", "", "seed prawduct")
        (repo / ".prawduct" / "artifacts" / "notes.md").write_text("# Notes\n\nplain\n")
        # A judgeable file in the diff, or there is no dispatch to attribute:
        # an interval of `.prawduct/` prose alone is a free edge, and
        # `critic-begin` now declines it (exit 3) rather than spending a
        # reviewer the coverage gate never asked for. This test is about what
        # record-lint REPORTS on a real dispatch, so it needs one.
        (repo / "src" / "app.py").write_text("x = 2\n")

        result = _run_begin(repo, "--mode", "chunk")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert "NOT run: chunk-ref-missing" in result.stdout, result.stdout
        manifest = self._manifest(repo)
        assert manifest["record_lint"]["counts"]["chunk-ref-missing"] is None

    def test_a_dispatch_says_why_determinism_checks_did_not_run_on_a_language_without_rules(self, tmp_path):
        """A test file in a language without rules answers no count, and adds no
        unchecked line. The dispatch line is where a reviewer would otherwise meet
        five unexplained not-run checks on every change, so it carries the reason."""
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "web/cart.test.ts", "test('x', () => {})\n", "init")
        (repo / ".prawduct" / "artifacts").mkdir(parents=True)
        (repo / ".prawduct" / "project-state.yaml").write_text("project_name: t\n")
        _commit_file(repo, ".prawduct/keep", "", "seed prawduct")
        (repo / ".prawduct" / "artifacts" / "notes.md").write_text("# Notes\n\nplain\n")
        (repo / "web" / "cart.test.ts").write_text("test('y', () => {})\n")

        result = _run_begin(repo, "--mode", "chunk")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        manifest = self._manifest(repo)
        assert manifest["record_lint"]["counts"]["test-scope-conftest"] is None
        assert not any("test-scope" in u for u in manifest["record_lint"]["unchecked"])
        line = next(l for l in result.stdout.splitlines() if "record-lint" in l and "test-scope-conftest" in l)
        assert "test-scope-conftest" in line and "(a test file in a language without rules was not read; not a finding)" in line, line

    def test_a_branch_no_plan_claims_records_none_through_to_the_ledger(self, tmp_path):
        """The #1049 event shape. A review of a branch no plan claims recorded no
        scope in its manifest, and then the ledger event — written without a
        `--scope` — filled one in from the pointer's plan, so the two records of
        one review named different work. Unbound records `none` everywhere.

        The control is the claimed branch, whose scope reaches every record.
        """
        repo = self._repo_with_scoped_plan(tmp_path, "fix/unrelated-name")
        result = _run_begin(repo, "--mode", "chunk", "--chunks", "01")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        manifest = self._manifest(repo)
        assert manifest["scope"] is None
        assert manifest["scope_chosen_by"] == "none"
        # A short code, and the binding's sentence in its own field: the cause
        # field stays the countable code it always was (api-contract.md:
        # additive-first, no field repurposed). `no-claim`: the fixture's plan
        # is uncommitted, so it reads as written on this branch.
        assert manifest["scope_unresolved_cause"] == "no-claim"
        # The pointer names a branchless plan, so the binding's sentence goes on
        # to name it and the bind command; the field is that sentence verbatim.
        assert manifest["scope_reason"].startswith(
            "no live plan claims `fix/unrelated-name` — `active_build_plan` names build-plan-other.md"
        )

        assert manifest["roster"] == ["reviewer"]
        _write_partial(repo, "reviewer", manifest["commit_reviewed"])
        consolidated = _run_consolidate(repo)
        assert consolidated.returncode == 0, f"stderr={consolidated.stderr!r}"
        fact = _store_facts(repo, "review")[-1]
        assert fact["body"]["scope"] is None
        assert fact["body"]["scope_chosen_by"] == "none"
        events = [json.loads(ln) for ln in (repo / LEDGER_REL).read_text().splitlines() if ln.strip()]
        assert [e["event"] for e in events] == ["review.critic"]
        assert events[0]["scope"] is None

    def test_the_claimed_branch_carries_its_scope_to_the_ledger(self, tmp_path):
        """The control for the #1049 shape: the same fixture on the branch
        `mine` claims puts `mine` on the manifest, the fact and the event."""
        repo = self._repo_with_scoped_plan(tmp_path, "fix/mine")
        result = _run_begin(repo, "--mode", "chunk", "--chunks", "01")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        manifest = self._manifest(repo)
        _write_partial(repo, "reviewer", manifest["commit_reviewed"])
        consolidated = _run_consolidate(repo)
        assert consolidated.returncode == 0, f"stderr={consolidated.stderr!r}"
        assert _store_facts(repo, "review")[-1]["body"]["scope"] == "mine"
        events = [json.loads(ln) for ln in (repo / LEDGER_REL).read_text().splitlines() if ln.strip()]
        assert events[-1]["scope"] == "mine"


class TestScopeChosenByVocabulary:
    """What a new manifest may write as ``scope_chosen_by``, across every
    binding route — and what it may never write again."""

    def _repo(self, tmp_path, plans: dict, branch: str, state: str = "") -> Path:
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        artifacts = repo / ".prawduct" / "artifacts"
        artifacts.mkdir(parents=True)
        (repo / ".prawduct" / "project-state.yaml").write_text(f"project_name: t\n{state}")
        for name, body in plans.items():
            (artifacts / name).write_text(body)
        _commit_file(repo, ".prawduct/keep", "", "seed prawduct")
        _git(repo, "checkout", "-b", branch, "--quiet")
        (repo / "src/app.py").write_text("x = 2\n")
        return repo

    PLAN = "---\nartifact: build-plan\n{fm}---\n\n# Plan\n\n## Status\n\n- [ ] Chunk 01: a\n"

    @pytest.mark.parametrize(
        "plans, state, extra, expected",
        [
            pytest.param(
                {"build-plan-a.md": PLAN.format(fm="scope: a\nbranch: feat/work\n")},
                "", (), "binding", id="claimed",
            ),
            pytest.param(
                {"build-plan-a.md": PLAN.format(fm="scope: a\n")},
                "active_build_plan: artifacts/build-plan-a.md\n", (), "legacy-pointer",
                id="legacy-pointer",
            ),
            pytest.param(
                {"build-plan.md": PLAN.format(fm="scope: a\n")},
                "", (), "legacy-default", id="legacy-default",
            ),
            pytest.param(
                {"build-plan-a.md": PLAN.format(fm="scope: a\nbranch: feat/other\n")},
                "", (), "none", id="unbound",
            ),
            pytest.param(
                {
                    "build-plan-a.md": PLAN.format(fm="scope: a\nbranch: feat/work\n"),
                    "build-plan-b.md": PLAN.format(fm="scope: b\nbranch: feat/work\n"),
                },
                "", (), "none", id="broken",
            ),
            pytest.param(
                {"build-plan-a.md": PLAN.format(fm="scope: a\nbranch: feat/other\n")},
                "", ("--scope", "a"), "explicit-args", id="explicit",
            ),
        ],
    )
    def test_every_route_writes_a_current_value(self, tmp_path, plans, state, extra, expected):
        repo = self._repo(tmp_path, plans, "feat/work", state)
        result = _run_begin(repo, "--mode", "chunk", *extra)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        assert manifest["scope_chosen_by"] == expected
        assert manifest["scope_chosen_by"] in SCOPE_CHOSEN_BY_WRITTEN
        assert manifest["scope_chosen_by"] not in SCOPE_CHOSEN_BY_RETIRED

    def test_a_broken_binding_records_no_scope_and_says_why(self, tmp_path):
        """Two claimants are reported, never resolved by precedence: neither
        plan's scope is recorded, and the note names both."""
        plan = self.PLAN
        repo = self._repo(
            tmp_path,
            {
                "build-plan-a.md": plan.format(fm="scope: a\nbranch: feat/work\n"),
                "build-plan-b.md": plan.format(fm="scope: b\nbranch: feat/work\n"),
            },
            "feat/work",
        )
        result = _run_begin(repo, "--mode", "chunk")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        assert manifest["scope"] is None
        assert manifest["scope_unresolved_cause"] == "broken"
        assert "2 live plans claim `feat/work`" in manifest["scope_reason"]
        assert "this review resolved no build-plan scope" in result.stderr
        assert "build-plan-a.md, build-plan-b.md" in result.stderr

    def test_a_historical_fact_with_a_retired_value_still_builds(self):
        """Additive-first: a manifest written before the binding carries a
        retired value, and consolidating it must not refuse or rewrite it."""
        manifest = _manifest_dict(scope=None, scope_chosen_by="not-resolved",
                                  scope_unresolved_cause="no-claim")
        ok, why = cc.validate_manifest(manifest)
        assert ok, why
        body = cc.build_fact_body(manifest, [])
        assert body["scope_chosen_by"] == "not-resolved"
        assert body["scope_unresolved_cause"] == "no-claim"


class TestUnresolvedScopeCause:
    """When a dispatch records no scope, the manifest records the binding's
    reason, and `critic-begin` says what edit fixes it where there is one.

    Before this the only trace was a parenthetical on the record-lint line, and
    a third of reviews across the fleet resolved no scope unnoticed — each one
    invisible to the round budget.
    """

    def _repo(self, tmp_path, plans: dict, branch: str, state: str = "", edit: str = "") -> Path:
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        artifacts = repo / ".prawduct" / "artifacts"
        artifacts.mkdir(parents=True)
        (repo / ".prawduct" / "project-state.yaml").write_text(f"project_name: t\n{state}")
        for name, body in plans.items():
            (artifacts / name).write_text(body)
        # Commit the plans with the seed: they exist before the branch, so only
        # an edit made ON the branch reads as this branch's work.
        (repo / ".prawduct" / "keep").write_text("")
        _git(repo, "add", ".prawduct")
        _git(repo, "commit", "-m", "seed prawduct", "--quiet")
        if branch != "main":
            _git(repo, "checkout", "-b", branch, "--quiet")
        (repo / "src/app.py").write_text("x = 2\n")
        if edit:  # this branch works on that plan — the evidence it has one
            with (artifacts / edit).open("a") as fh:
                fh.write("\nprogress note\n")
        return repo

    def _dispatch(self, repo, *extra):
        result = _run_begin(repo, "--mode", "chunk", *extra)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        return result, manifest

    def test_a_claim_with_no_scope_binds_and_is_named(self, tmp_path):
        """A claimant without `scope:` governs its branch — so the record says
        `binding` — but records no unit, and the reason says to add one."""
        repo = self._repo(
            tmp_path,
            {"build-plan-a.md": "---\nartifact: build-plan\nbranch: feat/work\n---\n\n# Plan\n"},
            "feat/work",
        )
        result, manifest = self._dispatch(repo)
        assert manifest["scope"] is None
        assert manifest["scope_chosen_by"] == "binding"
        assert manifest["scope_unresolved_cause"] == "claim-no-scope"
        assert "build-plan-a.md claims `feat/work` but declares no `scope:`" in (
            manifest["scope_reason"]
        )
        assert "build-plan-a.md claims `feat/work` but declares no `scope:`" in result.stderr

    def test_a_claimant_whose_scope_another_plan_shares_still_binds(self, tmp_path):
        # The claim answers, not the scope map: a plan sharing the claimant's
        # scope does not shadow the claimant.
        repo = self._repo(
            tmp_path,
            {
                "build-plan-a.md": "---\nartifact: build-plan\nscope: dup\n---\n\n# Plan\n",
                "build-plan-b.md": (
                    "---\nartifact: build-plan\nscope: dup\nbranch: feat/work\n---\n\n# Plan\n"
                ),
            },
            "feat/work",
        )
        result, manifest = self._dispatch(repo)
        assert manifest["scope"] == "dup"
        assert manifest["scope_chosen_by"] == "binding"
        assert (manifest["scope_unresolved_cause"], manifest["scope_reason"]) == (None, None)
        assert "this review resolved no build-plan scope" not in result.stderr

    def test_a_branch_line_below_the_frontmatter_is_named(self, tmp_path):
        repo = self._repo(
            tmp_path,
            {
                "build-plan-a.md": (
                    "---\nartifact: build-plan\nscope: a\n---\n\n# Plan\n\n"
                    "**Branch:** `feat/work` (off `develop`)\n"
                )
            },
            "feat/work",
        )
        result, manifest = self._dispatch(repo)
        assert manifest["scope_chosen_by"] == "none"
        assert manifest["scope_unresolved_cause"] == "body-branch"
        assert manifest["scope_reason"] == "no live plan claims `feat/work`"
        assert "build-plan-a.md names branch 'feat/work' below its frontmatter" in result.stderr
        assert "move `branch: feat/work` into the `---` block" in result.stderr
        # It has a scope, so the fix is the one line — no second edit is asked for.
        assert "together with a `scope:`" not in result.stderr

    def test_a_body_branch_plan_without_a_scope_is_told_to_add_both(self, tmp_path):
        repo = self._repo(
            tmp_path, {"build-plan-a.md": "# Plan\n\nbranch: feat/work\n"}, "feat/work"
        )
        result, manifest = self._dispatch(repo)
        assert manifest["scope_chosen_by"] == "none"
        assert "together with a `scope:`" in result.stderr

    def test_an_active_plan_claiming_another_branch_is_named(self, tmp_path):
        repo = self._repo(
            tmp_path,
            {
                "build-plan-p.md": (
                    "---\nartifact: build-plan\nscope: p\nbranch: develop\n---\n\n"
                    "# Plan\n\n## Status\n\n- [ ] Chunk 01: p\n"
                )
            },
            "feat/work",
            state="active_build_plan: artifacts/build-plan-p.md\n",
        )
        result, manifest = self._dispatch(repo)
        assert manifest["scope"] is None
        assert manifest["scope_chosen_by"] == "none"
        assert manifest["scope_unresolved_cause"] == "pointer-claims-other"
        assert "build-plan-p.md claims branch 'develop', not 'feat/work'" in result.stderr

    def test_a_plan_edited_here_that_does_not_claim_the_branch_is_named(self, tmp_path):
        repo = self._repo(
            tmp_path,
            {"build-plan-a.md": "---\nartifact: build-plan\nscope: a\n---\n\n# Plan\n"},
            "feat/work",
            edit="build-plan-a.md",
        )
        result, manifest = self._dispatch(repo)
        assert manifest["scope_chosen_by"] == "none"
        assert manifest["scope_unresolved_cause"] == "no-claim"
        assert (
            "build-plan-a.md was edited on this branch but no live plan declares "
            "`branch: feat/work`"
        ) in result.stderr
        assert "PRAWDUCT NOTE: this review resolved no build-plan scope" in result.stderr

    def test_a_plan_written_on_this_branch_and_never_committed_is_named(self, tmp_path):
        repo = self._repo(tmp_path, {}, "feat/work")
        (repo / ".prawduct" / "artifacts" / "build-plan-new.md").write_text(
            "---\nartifact: build-plan\nscope: new\n---\n\n# Plan\n"
        )
        result, manifest = self._dispatch(repo)
        assert manifest["scope_chosen_by"] == "none"
        assert "build-plan-new.md was edited on this branch" in result.stderr

    def test_a_branch_that_touched_no_plan_says_nothing(self, tmp_path):
        """Plan-less work — a chore, a small fix — is normal, and the plans that
        exist belong to other work. A note telling it to add `branch:` to "the
        plan this work belongs to" would fire on every such review with nothing
        to act on, so the reason is recorded and not printed. The sibling test
        above, identical but for the edit, is the control."""
        repo = self._repo(
            tmp_path,
            {"build-plan-a.md": "---\nartifact: build-plan\nscope: a\n---\n\n# Plan\n"},
            "chore/bump",
        )
        result, manifest = self._dispatch(repo)
        assert manifest["scope_chosen_by"] == "none"
        assert manifest["scope_unresolved_cause"] == "unbound"
        assert manifest["scope_reason"] == "no live plan claims `chore/bump`"
        assert "this review resolved no build-plan scope" not in result.stderr

    def test_the_integration_branch_says_nothing(self, tmp_path):
        # No plan should claim the branch everything merges into, so a note
        # there would fire on every review with nothing to act on.
        repo = self._repo(
            tmp_path,
            {"build-plan-a.md": "---\nartifact: build-plan\nscope: a\n---\n\n# Plan\n"},
            "main",
        )
        result, manifest = self._dispatch(repo)
        assert manifest["scope_chosen_by"] == "none"
        assert manifest["scope_unresolved_cause"] == "unbound"
        assert manifest["scope_reason"] == "no live plan claims `main`"
        assert "this review resolved no build-plan scope" not in result.stderr

    def test_a_resolved_or_explicit_scope_says_nothing(self, tmp_path):
        plans = {
            "build-plan-a.md": (
                "---\nartifact: build-plan\nscope: a\nbranch: feat/work\n---\n\n# Plan\n"
            )
        }
        repo = self._repo(tmp_path, plans, "feat/work")
        result, manifest = self._dispatch(repo)
        assert manifest["scope"] == "a"
        assert (manifest["scope_unresolved_cause"], manifest["scope_reason"]) == (None, None)
        assert "this review resolved no build-plan scope" not in result.stderr

        repo = self._repo(tmp_path / "explicit", {}, "feat/other")
        result, manifest = self._dispatch(repo, "--scope", "anything")
        assert manifest["scope_chosen_by"] == "explicit-args"
        assert (manifest["scope_unresolved_cause"], manifest["scope_reason"]) == (None, None)
        assert "this review resolved no build-plan scope" not in result.stderr

    def test_the_cause_reaches_the_review_fact(self, tmp_path):
        """The reason must be queryable from the store, not only printed."""
        repo = self._repo(
            tmp_path,
            {"build-plan-a.md": "---\nartifact: build-plan\nscope: a\n---\n\n# Plan\n"},
            "feat/work",
            edit="build-plan-a.md",
        )
        self._dispatch(repo)
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        assert manifest["roster"] == ["reviewer"]
        _write_partial(repo, "reviewer", manifest["commit_reviewed"])
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        fact = _store_facts(repo, "review")[-1]
        assert fact["body"]["scope_unresolved_cause"] == "no-claim"
        assert fact["body"]["scope_reason"] == "no live plan claims `feat/work`"
        assert fact["body"]["scope_chosen_by"] == "none"

    def test_the_unbound_cases_about_no_plan_get_their_own_codes(self, tmp_path):
        """`scratch-worktree`, `detached-head` and `no-work-tree` are mapped from
        the binding's case (`critic_consolidate.SCOPE_CAUSE_BY_CASE`), and each is
        resolved FOR REAL here, so the resolver emitting a case and the map
        reading it are pinned together. A legacy binding with no scope is the
        bound control."""
        from lib import work_unit

        def code(project):
            binding = work_unit.resolve(project)
            return cc._unresolved_scope_cause(project, project / ".prawduct", binding)

        repo = self._repo(tmp_path / "repo", {}, "feat/work")
        head = _git(repo, "rev-parse", "HEAD").stdout.strip()
        _git(repo, "checkout", "--detach", head, "--quiet")
        assert code(repo) == ("detached-head", None)

        plain = tmp_path / "plain"
        (plain / ".prawduct" / "artifacts").mkdir(parents=True)
        assert code(plain) == ("no-work-tree", None)

        primary = self._repo(tmp_path / "primary", {}, "feat/work")
        wid = "a287823214767feaa"
        scratch = primary / ".claude" / "worktrees" / f"agent-{wid}"
        scratch.parent.mkdir(parents=True)
        _git(primary, "worktree", "add", "-q", "-b", f"worktree-agent-{wid}", str(scratch), "HEAD")
        assert code(scratch) == ("scratch-worktree", None)

        legacy = self._repo(
            tmp_path / "legacy", {"build-plan.md": "---\nartifact: build-plan\n---\n\n# Plan\n"},
            "feat/work",
        )
        got, advice = code(legacy)
        assert got == "legacy"
        assert advice.startswith(f"{work_unit.LEGACY_ADVISORY_KEY}:")


    def test_every_binding_case_has_a_cause_code(self):
        """The map is keyed on `work_unit.Case`, enumerated from the module, not
        typed here: a case added to the resolver with no entry would fall
        through to the `no-claim` diagnosis and record a cause that is not its
        own. Unknown keys are refused too — a map entry for a case the resolver
        no longer emits is a stale second spelling."""
        import typing

        from lib import work_unit

        cases = set(typing.get_args(work_unit.Case))
        assert len(cases) >= 10, cases
        assert set(cc.SCOPE_CAUSE_BY_CASE) == cases


# ---------------------------------------------------------------------------
# The D8 acceptance invariant: nothing in the write path parses model-authored
# JSON except the partials — a full cycle driven ONLY by code + partials.
# ---------------------------------------------------------------------------


class TestDeterministicCycleEndToEnd:
    def test_begin_partials_consolidate_full_cycle(self, tmp_path):
        """The chunk's acceptance scenario: begin → partials → consolidate
        produces exactly one fact and one cache, whether consolidate fires
        once or twice; no model-written manifest exists anywhere in the
        flow (the only hand-written JSON is the reviewer partial)."""
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        (repo / ".prawduct").mkdir()
        (repo / "src/app.py").write_text("x = 2\n")

        begin = _run_begin(repo, "--mode", "chunk", "--chosen-by", "rule-4",
                           "--scope", "demo")
        assert begin.returncode == 0, f"stderr={begin.stderr!r}"
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        review_id = manifest["id"]

        # The single-pass reviewer writes its one partial (the judgment payload).
        _write_partial(repo, "reviewer", manifest["commit_reviewed"])

        first = _run_consolidate(repo)
        assert first.returncode == 0, f"stderr={first.stderr!r}"
        second = _run_consolidate(repo)  # straggler/backstop double-fire
        assert second.returncode == 0

        assert len(_store_lines(repo)) == 1
        fact = _store_facts(repo, "review")[0]
        assert fact["id"] == review_id
        record = json.loads((repo / FINDINGS_REL).read_text())
        assert record["fact_id"] == review_id
        assert gates.validate_critic_findings(repo / FINDINGS_REL)
        assert not (repo / PARTIALS_REL).exists()
        assert not (repo / MARKER_REL).is_file()

        # The derived view always carries the advisory grouping key, empty when
        # nothing looks duplicated — a reader can distinguish "no duplicates"
        # from "this plugin predates the check" without guessing.
        assert record["likely_duplicate_groups"] == []
        assert all("same_defect_as" not in f for f in record["findings"])
        assert "filed by more than one reviewer" not in record["next_action"]
        # With no groups the summary carries no duplicate note and no stray
        # spacing where the clause would have gone.
        assert "distinct" not in first.stdout
        assert "note from" in first.stdout

    def test_consolidate_reports_a_likely_duplicate_group(self, tmp_path):
        """The user-facing half of the double-counting fix: two reviewers
        describing ONE defect under different goals both survive the merge (the
        key cannot collide across disjoint goal sets), so consolidation says so
        rather than letting the raw count read as two defects."""
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _set_marker(repo)
        _write_manifest(repo, head)

        same_defect = [
            {
                "name": "A clean review's census renders a truncated sentence",
                "goal": "Nothing Is Broken",
                "severity": "warning",
                "recommendation": "guard the summary clause",
                "files": ["src/app.py"],
            }
        ]
        _write_partial(repo, "correctness", head, findings=same_defect)
        _write_partial(
            repo,
            "design",
            head,
            findings=[
                {
                    "name": "A clean review renders a malformed census summary line",
                    "goal": "The Design Is Sound",
                    "severity": "warning",
                    "recommendation": "guard the summary clause",
                    "files": ["src/app.py"],
                }
            ],
        )
        _write_partial(repo, "sustainability", head, findings=[])

        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        # Both findings are kept — advisory detection never drops one.
        fact = _store_facts(repo, "review")[0]
        assert len(fact["body"]["findings"]) == 2
        assert fact["body"]["counts"]["warning"] == 2
        # ...and the count is reported alongside an honest distinct count.
        assert "~1 distinct" in result.stdout
        assert "likely-duplicate group(s): R-1+R-2" in result.stdout
        record = json.loads((repo / FINDINGS_REL).read_text())
        assert record["likely_duplicate_groups"] == [["R-1", "R-2"]]
        # The carriers that reach the builder when consolidation ran under the
        # SubagentStop hook and nobody read the stdout above: `next_action`,
        # and each grouped entry naming the others.
        clause = cc.duplicate_groups_clause([["R-1", "R-2"]])
        assert clause.startswith("R-1+R-2 looks like one defect")
        assert record["next_action"].count(clause) == 1
        assert f"NEXT-ACTION: {record['next_action']}" in result.stdout
        assert {f["fid"]: f.get("same_defect_as") for f in record["findings"]} == {
            "R-1": ["R-2"], "R-2": ["R-1"],
        }
        # Advisory and render-time only: the persisted fact is untouched.
        assert all("same_defect_as" not in f for f in fact["body"]["findings"])
        assert "likely_duplicate_groups" not in fact["body"]


class TestLikelyDuplicateGroups:
    """A finding count is not a defect count.

    `merge_findings` keys on `(goal, name, files)`, and the coordinator's goal
    sets are disjoint by construction — each reviewer is told to review ONLY
    its goals — so two reviewers meeting one defect always produce two findings
    that no exact key can collapse. Detection is therefore advisory: it reports
    groups and never drops a finding, because a fuzzily-dropped real finding is
    invisible in the output and strictly worse than over-counting.
    """

    @staticmethod
    def _f(fid, goal, title, files=None):
        entry = {"fid": fid, "goal": goal, "severity": "note", "title": title}
        if files:
            entry["files"] = files
        return entry

    def test_the_real_cross_goal_duplicate_is_grouped(self):
        """The pair that prompted this, verbatim from review
        rev-20260729T230420Z-71b7f129 (similarity 0.44)."""
        findings = [
            self._f(
                "R-7",
                "Nothing Is Broken",
                "A clean review's census renders a truncated sentence",
                ["plugin/lib/dispositions.py"],
            ),
            self._f(
                "R-13",
                "The Design Is Sound",
                "A clean review renders a malformed census summary line",
                ["plugin/lib/dispositions.py", "tests/test_dispositions.py"],
            ),
        ]
        groups = cc.likely_duplicate_groups(findings)
        assert groups == [["R-7", "R-13"]]
        assert cc.distinct_finding_count(findings, groups) == 1

    def test_same_goal_is_never_grouped(self):
        """Same goal means one reviewer, which means deliberately distinct
        findings — not a merge failure."""
        findings = [
            self._f("R-1", "Nothing Is Broken", "The census renders a truncated sentence"),
            self._f("R-2", "Nothing Is Broken", "The census renders a truncated sentence"),
        ]
        assert cc.likely_duplicate_groups(findings) == []

    def test_disjoint_files_group_only_at_the_stricter_title_bar(self):
        """Renegotiated (#1170): disjoint attributions used to skip the pair
        outright, which missed one reviewer citing the code file and another
        its test. They now group, but only at DUPLICATE_DISJOINT_SIMILARITY,
        stricter than the bar for shared files: a loosely similar title on
        different files is usually two findings about one subsystem."""
        same_title = [
            self._f("R-1", "Nothing Is Broken", "The census renders a truncated line",
                    ["plugin/lib/census.py"]),
            self._f("R-2", "The Design Is Sound", "The census renders a truncated line",
                    ["tests/test_census.py"]),
        ]
        assert cc.likely_duplicate_groups(same_title) == [["R-1", "R-2"]]
        # Title Jaccard exactly 0.4 (census, renders shared of five words):
        # groups on shared files, not on disjoint ones.
        loose = [
            self._f("R-1", "Nothing Is Broken", "The census renders truncated", ["a.py"]),
            self._f("R-2", "The Design Is Sound", "The census renders malformed summary", ["a.py"]),
        ]
        assert cc.likely_duplicate_groups(loose) == [["R-1", "R-2"]]
        loose[1]["files"] = ["b.py"]
        assert cc.likely_duplicate_groups(loose) == []

    def test_disjoint_route_needs_the_word_floor(self):
        """Without it a one-word title would group with its twin on any file."""
        findings = [
            self._f("R-1", "Nothing Is Broken", "Ordering", ["a.py"]),
            self._f("R-2", "The Design Is Sound", "Ordering", ["b.py"]),
        ]
        assert cc.likely_duplicate_groups(findings) == []

    _REC = (
        "Derive the declared command list through the recorder's own reader "
        "instead of re-reading project-state with a second parser, and pin "
        "the multi-entry case with a test"
    )

    def test_recommendation_route_groups_unrelated_titles_on_shared_files(self):
        """One fix prescribed for the same files is one defect, whatever each
        goal titled it. Titles here share no significant word."""
        findings = [
            dict(self._f("R-1", "Nothing Is Broken", "Partial evidence recorded as whole",
                         ["a.py", "t.py"]), recommendation=self._REC),
            dict(self._f("R-2", "The Design Is Sound", "Second home for declared commands",
                         ["a.py"]), recommendation=self._REC),
        ]
        # Overlapping, not identical: the owner's ruling admits both.
        assert cc.likely_duplicate_groups(findings) == [["R-1", "R-2"]]
        findings[1]["files"] = ["a.py", "t.py"]
        assert cc.likely_duplicate_groups(findings) == [["R-1", "R-2"]]
        # Control: the same recommendation on disjoint files is not evidence.
        findings[1]["files"] = ["b.py"]
        assert cc.likely_duplicate_groups(findings) == []

    def test_recommendation_route_needs_the_word_floor(self):
        findings = [
            dict(self._f("R-1", "Nothing Is Broken", "Partial evidence recorded as whole",
                         ["a.py"]), recommendation="Fix it."),
            dict(self._f("R-2", "The Design Is Sound", "Second home for declared commands",
                         ["a.py"]), recommendation="Fix it."),
        ]
        assert cc.likely_duplicate_groups(findings) == []

    def test_recommendation_route_is_bounded_by_its_bar(self):
        """Just under the calibrated bar does not group; the bar itself is what
        the calibration tool found, pinned absolutely."""
        assert cc.DUPLICATE_RECOMMENDATION_SIMILARITY == 0.285
        assert cc.DUPLICATE_DISJOINT_SIMILARITY == 0.45
        words = [f"word{i:02d}" for i in range(40)]
        # 2 shared of 7 distinct (Jaccard 0.286) vs 2 shared of 8 (0.25).
        near = " ".join(words[0:2] + words[2:4]), " ".join(words[0:2] + words[4:7])
        far = " ".join(words[0:2] + words[2:5]), " ".join(words[0:2] + words[5:8])
        def pair(a, b):
            return [
                dict(self._f("R-1", "Nothing Is Broken", "alpha beta gamma", ["a.py"]),
                     recommendation=a),
                dict(self._f("R-2", "The Design Is Sound", "delta epsilon zeta", ["a.py"]),
                     recommendation=b),
            ]
        assert cc.likely_duplicate_groups(pair(*near)) == [["R-1", "R-2"]]
        assert cc.likely_duplicate_groups(pair(*far)) == []

    def test_the_observed_boundary_review_groups_as_two_defects(self):
        """#1170's regression anchor, the findings verbatim from this repo's
        evidence store. The old matcher returned [] here: R-1/R-5 sat at title
        Jaccard 0.38, R-2/R-4 at containment 0.57, and R-5 cites only the code
        file where R-1 and R-6 cite it and its test. R-3 is a different defect
        on the same files and stays out."""
        fixture = json.loads(
            (Path(__file__).parent / "fixtures" / "duplicate_groups"
             / "rev-20261113T212159Z-5fd8df43.json").read_text()
        )
        groups = cc.likely_duplicate_groups(fixture["findings"])
        assert groups == [["R-1", "R-5", "R-6"], ["R-2", "R-4"]]
        assert cc.distinct_finding_count(fixture["findings"], groups) == 3

    def test_unrelated_titles_are_never_grouped(self):
        findings = [
            self._f("R-1", "Nothing Is Broken", "Store readers raise on a malformed body"),
            self._f("R-2", "The Design Is Sound", "Exit codes absent from the contract table"),
        ]
        assert cc.likely_duplicate_groups(findings) == []

    def test_grouping_is_transitive_across_three_reviewers(self):
        """One defect found by all three reviewers is ONE group, not three
        pairs — otherwise the distinct count over-corrects."""
        title = "The digest topic roster still omits the norms topic entirely"
        findings = [
            self._f("R-1", "Nothing Is Broken", title),
            self._f("R-2", "The Design Is Sound", title),
            self._f("R-3", "Everything Is Coherent", title),
        ]
        groups = cc.likely_duplicate_groups(findings)
        assert groups == [["R-1", "R-2", "R-3"]]
        assert cc.distinct_finding_count(findings, groups) == 1

    def test_the_observed_triplicate_now_groups(self):
        """The case the Jaccard bar missed. Three reviewers met ONE defect on
        one file and described it at three levels of detail; `[]` came back,
        and the builder dispositioned it three times.

        Jaccard divides by the union, so a terse title inside a verbose one
        scores low while sharing every word it has. Same files + overlap
        coefficient is the length-insensitive form of the same question.
        """
        files = ["plugin/lib/gates.py"]
        findings = [
            self._f("R-1", "Nothing Is Broken", "Gate remedy omits the batch instruction", files),
            self._f(
                "R-5",
                "The Design Is Sound",
                "The gate remedy omits the batch instruction that consolidate "
                "prints, so an agent reading stderr fixes one finding at a time",
                files,
            ),
            self._f(
                "R-11",
                "Everything Is Coherent",
                "Gate remedy text omits the batch instruction stated in "
                "building.md and in consolidate output",
                files,
            ),
        ]
        groups = cc.likely_duplicate_groups(findings)
        assert groups == [["R-1", "R-5", "R-11"]]
        assert cc.distinct_finding_count(findings, groups) == 1

    def test_containment_needs_identical_files_not_merely_overlapping(self):
        """The containment path is gated on the file sets MATCHING — the same
        two titles that group above must not group when the attributions
        differ. Two findings about one subsystem in different files are two
        findings, and a contained title is not evidence otherwise.

        These titles sit at Jaccard ~0.38, below the similarity bar, so only
        the containment path could group them: this isolates that path rather
        than re-testing the one that already existed.
        """
        findings = [
            self._f(
                "R-1", "Nothing Is Broken", "Gate remedy omits the batch instruction", ["a.py"]
            ),
            self._f(
                "R-2",
                "The Design Is Sound",
                "The gate remedy omits the batch instruction that consolidate "
                "prints, so an agent reading stderr fixes one finding at a time",
                ["a.py", "b.py"],
            ),
        ]
        assert cc.likely_duplicate_groups(findings) == []

    def test_a_short_title_is_not_trivially_contained(self):
        """The degenerate case the containment rule invites: a one-word title
        is contained in ANY title sharing that word, at a coefficient of 1.0.
        Without a floor on the shorter title, every terse finding would join
        whichever neighbour happened to use the same noun — caught by this test
        before it shipped."""
        findings = [
            self._f("R-1", "Nothing Is Broken", "Ordering", ["x.py"]),
            self._f(
                "R-2",
                "The Design Is Sound",
                "Ordering between the precheck and the cache read is unpinned",
                ["x.py"],
            ),
        ]
        assert cc.likely_duplicate_groups(findings) == []

    def test_a_group_renders_as_one_defect_with_every_fid_named(self):
        """The count told the builder there were 2; the LIST is what gets
        worked, and three separately-worded lines read as three jobs. Every fid
        stays visible — this is presentation, never a merge, which is why a
        wrong group can cost clarity but never hide a finding."""
        files = ["plugin/lib/gates.py"]
        findings = [
            self._f("R-1", "Nothing Is Broken", "Gate remedy omits the batch instruction", files),
            self._f(
                "R-5",
                "The Design Is Sound",
                "The gate remedy omits the batch instruction that consolidate prints",
                files,
            ),
        ]
        # The SHORTEST title carries the LOWEST severity — the shape that made
        # a group containing a BLOCKING print as [NOTE], above an instruction to
        # dispose of the group once. Lead is chosen for wording; severity is the
        # group's maximum, and wording has nothing to do with severity.
        findings[0]["severity"] = "note"
        findings[1]["severity"] = "blocking"
        rendered = cc._render_duplicate_groups(findings, cc.likely_duplicate_groups(findings))
        assert "R-1+R-5" in rendered
        # The shortest title leads: it is the claim the reviewers agree on.
        assert "Gate remedy omits the batch instruction" in rendered
        assert "[BLOCKING]" in rendered and "[NOTE]" not in rendered
        assert "Nothing Is Broken" in rendered and "The Design Is Sound" in rendered

    def test_no_groups_renders_nothing(self):
        assert cc._render_duplicate_groups([], []) == ""
        assert cc.duplicate_groups_clause([]) == ""
        assert cc.same_defect_as([]) == {}

    def test_the_clause_names_every_group(self):
        clause = cc.duplicate_groups_clause([["R-1", "R-5", "R-6"], ["R-2", "R-4"]])
        assert clause.startswith("R-1+R-5+R-6 and R-2+R-4 each look like one defect")
        assert cc.DUPLICATE_GROUP_INSTRUCTION in clause
        three = cc.duplicate_groups_clause([["R-1", "R-2"], ["R-3", "R-4"], ["R-5", "R-6"]])
        assert three.startswith("R-1+R-2, R-3+R-4 and R-5+R-6 each look")

    def test_next_action_carries_the_clause_on_every_arm(self):
        """Blocking, clean and carried arms all end on it when groups exist."""
        groups = [["R-1", "R-2"]]
        clause = cc.duplicate_groups_clause(groups)
        blocking = cc.next_action_line("rev-x", 2, 0, 0, groups=groups)
        clean = cc.next_action_line("rev-x", 0, 0, 1, groups=groups)
        carried = cc.next_action_line(
            "rev-x", 0, 0, 0, carried=[{"review_id": "rev-a", "fid": "R-9"}], groups=groups
        )
        for line in (blocking, clean, carried):
            assert line.endswith(clause)
        assert clause not in cc.next_action_line("rev-x", 2, 0, 0)

    def test_building_md_carries_the_same_instruction(self):
        """One rule, two carriers: the clause a builder meets in NEXT-ACTION and
        the "Resolve findings" step of the build cycle."""
        text = (Path(__file__).resolve().parent.parent / "plugin" / "methodology"
                / "building.md").read_text()
        resolve = text.split("**Resolve findings.**", 1)[1].split("\n\n", 1)[0]
        assert "`same_defect_as`" in resolve
        assert cc.DUPLICATE_GROUP_INSTRUCTION in resolve

    def test_nothing_is_dropped_or_reordered(self):
        """The advisory contract: detection must not mutate the finding list."""
        findings = [
            self._f("R-1", "Nothing Is Broken", "A clean review renders a truncated census line"),
            self._f("R-2", "The Design Is Sound", "A clean review renders a malformed census line"),
        ]
        before = [dict(f) for f in findings]
        cc.likely_duplicate_groups(findings)
        assert findings == before

    def test_malformed_findings_do_not_raise(self):
        findings = [
            "not a dict",
            {"goal": "g", "title": "t"},          # no fid
            {"fid": "  ", "goal": "g", "title": "t"},
            {"fid": "R-1", "goal": "g"},          # no title
        ]
        assert cc.likely_duplicate_groups(findings) == []

    def test_distinct_count_with_no_groups_is_the_raw_count(self):
        findings = [self._f("R-1", "g", "alpha beta gamma"), self._f("R-2", "h", "delta epsilon zeta")]
        assert cc.distinct_finding_count(findings, []) == 2


# ---------------------------------------------------------------------------
# A partial belongs to the review that dispatched it
# ---------------------------------------------------------------------------


class TestPartialBelongsToItsReview:
    """Part 1 of this defect stopped a dispatch DISPLACING a live review. It did
    not stop the displaced review's stragglers being consolidated as the new
    one: a partial was bound to the commit it reviewed and to nothing else, so
    at an unchanged HEAD it was schema-valid and commit-valid against any
    manifest. These pin both halves of the binding — the keyed filename, which
    makes contention unrepresentable, and the declared `dispatch_id`, which
    catches a reviewer handed the wrong id at a name that happens to be right.
    """

    _ABANDONED = "rev-20260101T000000Z-abandoned"

    def _pending_three_roster(self, repo: Path) -> str:
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _set_marker(repo)
        _write_manifest(repo, head)
        return head

    def test_a_straggler_from_another_review_does_not_complete_this_roster(self, tmp_path):
        # The live incident, inverted: an abandoned review's third reviewer
        # finally writes, at the same HEAD, into the current review's directory.
        # Before the binding it satisfied that roster and consolidated as a fact
        # attributed to a review that never read the files.
        repo = tmp_path / "r"
        head = self._pending_three_roster(repo)
        _write_partial(repo, "correctness", head)
        _write_partial(repo, "design", head)
        (repo / PARTIALS_REL / f"sustainability.{self._ABANDONED}.json").write_text(
            json.dumps(_partial("sustainability", head, dispatch_id=self._ABANDONED))
        )

        result = _run_consolidate(repo)

        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert "no-op" in result.stdout
        assert "waiting on sustainability" in result.stdout
        assert _store_lines(repo) == [], "a straggler must not become a review fact"

    def test_the_straggler_is_named_as_another_reviews_and_not_as_silence(self, tmp_path):
        # Correctly ignoring it is only half the job. Bare silence about a file
        # sitting right there is what a caller reads as "the reviewer never
        # wrote anything" — the death verdict that produced the double dispatch.
        repo = tmp_path / "r"
        head = self._pending_three_roster(repo)
        _write_partial(repo, "correctness", head)
        _write_partial(repo, "design", head)
        (repo / PARTIALS_REL / f"sustainability.{self._ABANDONED}.json").write_text(
            json.dumps(_partial("sustainability", head, dispatch_id=self._ABANDONED))
        )

        out = _run_consolidate(repo).stdout

        assert f"sustainability.{self._ABANDONED}.json" in out
        assert "belongs to an earlier review" in out
        assert "not evidence" in out.lower()
        # And the two REAL partials were counted. Without this the test passes
        # on a build where nothing keyed is found at all, which is the opposite
        # of what it claims to show.
        assert "2/3 partials present" in out

    def test_a_straggler_cannot_overwrite_this_reviews_partial(self, tmp_path):
        # The 2026-07-30 collision: two reviews contended for one filename and
        # the loser's only signal was a failed write, with nothing in the
        # protocol saying what that meant. A BLOCKING finding was discarded that
        # way. Keyed names make the two writes disjoint.
        repo = tmp_path / "r"
        head = self._pending_three_roster(repo)
        _write_partial(repo, "sustainability", head, findings=[{
            "name": "real", "goal": "Nothing Is Broken", "severity": "blocking",
            "recommendation": "fix it"}])
        (repo / PARTIALS_REL / f"sustainability.{self._ABANDONED}.json").write_text(
            json.dumps(_partial("sustainability", head, dispatch_id=self._ABANDONED))
        )

        # Read back through `partial_path` — the subject. Composing the name
        # here would assert only that the fixture wrote what the fixture wrote,
        # and would stay green with the keying removed.
        mine = json.loads(
            cc.partial_path(repo / ".prawduct", "sustainability",
                            FAKE_REVIEW_ID).read_text())
        assert mine["findings"][0]["name"] == "real"
        assert mine["dispatch_id"] == FAKE_REVIEW_ID

    def test_a_wrong_dispatch_id_at_the_right_name_fails_closed(self, tmp_path):
        # The case the filename cannot catch: a reviewer handed the wrong review
        # id in its prompt writes to the path this review reads. Genuine
        # ambiguity about whose judgment this is — so it blocks, and names both.
        repo = tmp_path / "r"
        head = self._pending_three_roster(repo)
        _write_partial(repo, "correctness", head)
        _write_partial(repo, "design", head)
        (repo / PARTIALS_REL / f"sustainability.{FAKE_REVIEW_ID}.json").write_text(
            json.dumps(_partial("sustainability", head, dispatch_id=self._ABANDONED))
        )

        result = _run_consolidate(repo)

        assert result.returncode == 1
        assert self._ABANDONED in result.stderr
        assert FAKE_REVIEW_ID in result.stderr
        assert _store_lines(repo) == []

    def test_a_whitespace_padded_dispatch_id_still_consolidates(self, tmp_path):
        # The other side of the same check, and the reason it strips first: a
        # fail-closed validator over a model-written field rejects genuine
        # ambiguity and tolerates the variant that normalizes identically.
        # `files: []` aborting a whole consolidation is the precedent, in this
        # same module — and its strictness was never pinned by a test, so both
        # sides of this one are.
        repo = tmp_path / "r"
        head = self._pending_three_roster(repo)
        for role in ("correctness", "design"):
            _write_partial(repo, role, head)
        (repo / PARTIALS_REL / f"sustainability.{FAKE_REVIEW_ID}.json").write_text(
            json.dumps(_partial("sustainability", head,
                                dispatch_id=f"  {FAKE_REVIEW_ID}\n"))
        )

        result = _run_consolidate(repo)

        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert len(_store_lines(repo)) == 1

    def test_a_missing_dispatch_id_fails_closed(self, tmp_path):
        repo = tmp_path / "r"
        head = self._pending_three_roster(repo)
        for role in ("correctness", "design"):
            _write_partial(repo, role, head)
        body = _partial("sustainability", head)
        del body["dispatch_id"]
        (repo / PARTIALS_REL / f"sustainability.{FAKE_REVIEW_ID}.json").write_text(
            json.dumps(body))

        result = _run_consolidate(repo)

        assert result.returncode == 1
        assert "dispatch_id" in result.stderr

    def test_a_partial_at_the_pre_keyed_path_is_named_with_its_remedy(self, tmp_path):
        # Version skew, and the one behaviour change an operator will hit: a
        # skill older than this hook writes `<role>.json`, does its whole run,
        # and is never read. Accepting it as a fallback would reopen the hole,
        # so the answer is to say so — a refusal that names no remedy is the
        # failure this subsystem has already paid for once.
        repo = tmp_path / "r"
        head = self._pending_three_roster(repo)
        _write_partial(repo, "correctness", head)
        _write_partial(repo, "design", head)
        (repo / PARTIALS_REL / "sustainability.json").write_text(
            json.dumps(_partial("sustainability", head)))

        out = _run_consolidate(repo).stdout

        assert "sustainability.json" in out
        assert "older than this hook" in out
        assert "/reload-plugins" in out
        # The remedy must REACH the state, which is the whole criterion. This
        # note is appended to a message whose roster branch has just said "do
        # not re-dispatch", and a bare re-dispatch is refused while the marker
        # is live — so the abandon step and the override are both load-bearing,
        # and pinning only the reload leaves the half that makes it work
        # unasserted.
        assert "critic-end" in out
        assert "overrides the wait advice" in out
        assert _store_lines(repo) == []

    def test_a_manifest_without_a_rendezvous_is_refused_loudly(self, tmp_path):
        # The forward-incompatibility posture the data-model norm requires: a
        # manifest from an older hook is a loud block, never a silent skip.
        repo = tmp_path / "r"
        head = self._pending_three_roster(repo)
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        del manifest["rendezvous"]
        (repo / PARTIALS_REL / "manifest.json").write_text(json.dumps(manifest))
        _full_roster_partials(repo, head)

        result = _run_consolidate(repo)

        assert result.returncode == 1
        assert "rendezvous" in result.stderr

    def test_a_review_id_that_is_not_a_filename_component_is_refused(self, tmp_path):
        # The id becomes a path segment. Refused by the validator rather than by
        # the path builder, so a malformed record yields a verdict the caller can
        # name instead of an exception on the session-end backstop's read.
        ok, reason = cc.validate_manifest(
            _manifest_dict("abc123", id="rev-../../escape"))
        assert not ok
        assert "filename component" in reason

    def test_the_partial_filename_shape_has_exactly_one_home(self, tmp_path):
        # The norm this design serves: if changing a fact requires editing N
        # places, N-1 are already wrong. The shape lives in `partial_path`; the
        # manifest carries the RESOLVED paths; no instruction surface spells a
        # partial filename. `manifest.json` is excluded — that one IS a fixed
        # path an agent must be able to find without being told.
        source = (ROOT / "lib" / "critic_consolidate.py").read_text()
        assert source.count('f"{role}.{review_id}.json"') == 1
        assert source.count('f"{role}.{review_id}.started"') == 1

        # Both suffixes `partial_path`/`started_path` own, not just `.json`:
        # `started_path` owns its shape on exactly the same terms, so a surface
        # reintroducing `.critic-partials/<role>.started` would pass a
        # json-only guard while breaking the identical invariant. No live
        # offender — this closes the axis rather than fixing a defect.
        pattern = re.compile(r'\.critic-partials/[A-Za-z<][^/ `")]*\.(?:json|started)')
        offenders = []
        for path in sorted((ROOT / "skills").rglob("*.md")) + \
                sorted((ROOT / "agents").rglob("*.md")) + \
                sorted((ROOT / "methodology").rglob("*.md")):
            for hit in pattern.findall(path.read_text()):
                if not hit.endswith("/manifest.json"):
                    offenders.append(f"{path.name}: {hit}")
        assert offenders == [], (
            "an instruction surface spells a partial filename — the shape must "
            f"come from the manifest's `rendezvous` entry: {offenders}"
        )


# ---------------------------------------------------------------------------
# Judgeability governs review SCOPE — subject set vs oracle set
# ---------------------------------------------------------------------------


class TestSubjectAndOracleSets:
    """Records about the work stop being SUBJECTS of a per-round review; they
    do not stop being what the code is judged AGAINST.

    What narrows is decided by `coverage_algebra.is_review_subject`, not by
    negating the coverage price — a deliverable and behaviour-governing prose
    stay subjects however the gate charges for them.

    Both halves need pinning, and only one of them is visible in the metric the
    narrowing was built to move. Withholding the specs and narrowing the
    findings-eligible set produce the same reading — fewer findings, less
    reader load — so the guard below is what tells them apart. A falling
    finding count is not evidence this worked.
    """

    def test_the_subject_set_drops_records_about_the_work(self):
        """What narrows is the RECORD set, not the non-judgeable set.

        This asserted `docs/guide.md` as an oracle while eligibility was
        derived by negating the coverage predicate. It is a deliverable — a
        finding may be about it — and the negation was dropping it, along with
        behaviour-governing prose and the whole output of any product that
        ships markdown. The correction moves it INTO the subject set: strictly
        more review, which is the direction over-inclusion is allowed to err.
        """
        subject, oracle = cc.split_subject_oracle(
            ["lib/gates.py", ".prawduct/change-log.md", "docs/guide.md"]
        )
        assert subject == ["lib/gates.py", "docs/guide.md"]
        assert oracle == [".prawduct/change-log.md"]

    def test_a_governance_protected_md_stays_a_subject(self):
        """The predicate is the gate's, not a private notion of "docs": skill
        and methodology prose is behavioural logic here, so it is findings-
        eligible like any other code."""
        subject, oracle = cc.split_subject_oracle(
            ["skills/critic/SKILL.md", ".prawduct/artifacts/architecture.md"]
        )
        assert subject == ["skills/critic/SKILL.md"]
        assert oracle == [".prawduct/artifacts/architecture.md"]

    def test_an_all_prose_interval_keeps_its_whole_subject_set(self):
        """THE FLOOR. `validate_manifest` requires a non-empty `files_reviewed`,
        and a `--force` run or a verify pass clearing prose findings is exactly
        the dispatch that must not be refused — that pass is the only thing
        that can clear them."""
        subject, oracle = cc.split_subject_oracle(
            [".prawduct/change-log.md", ".prawduct/backlog.md"]
        )
        assert subject == [".prawduct/change-log.md", ".prawduct/backlog.md"]
        assert oracle == []

    def test_dispatch_narrows_the_subject_and_delivers_the_oracle(self, tmp_path):
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        (repo / ".prawduct").mkdir(exist_ok=True)
        (repo / "src/app.py").write_text("x = 2\n")
        (repo / ".prawduct/change-log.md").write_text("## entry\n")
        result = _run_begin(repo, "--mode", "chunk", "--chosen-by", "test")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        ok, reason = cc.validate_manifest(manifest)
        assert ok, reason
        assert manifest["files_reviewed"] == ["src/app.py"]
        assert manifest["files_oracle"] == [".prawduct/change-log.md"]
        # The interval itself is untouched — it is what the coverage edge is
        # validated against, and narrowing it would move coverage.
        assert set(manifest["files_changed"]) == {"src/app.py", ".prawduct/change-log.md"}

    def test_the_oracle_set_still_carries_the_build_plan(self, tmp_path):
        """THE GUARD. Every spec this repo has is non-judgeable, and the
        reviewer is sent to exactly those for the requirement-coverage and
        norm-departure checks — both BLOCKING. If the narrowing ever starts
        subtracting the plan instead of handing it over, this fails; the
        finding count would not."""
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        (repo / ".prawduct").mkdir(exist_ok=True)
        (repo / "src/app.py").write_text("x = 2\n")
        plan = repo / ".prawduct/artifacts/build-plan-demo.md"
        plan.parent.mkdir(parents=True, exist_ok=True)
        plan.write_text("# Plan\n\n## Status\n\n- [ ] Chunk 01: demo\n")
        result = _run_begin(repo, "--mode", "final")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        assert ".prawduct/artifacts/build-plan-demo.md" in manifest["files_oracle"], (
            "the build plan was dropped, not delivered — the reviewer has no "
            "oracle for Goal 2 or Goal 3"
        )
        assert manifest["files_reviewed"] == ["src/app.py"]

    def test_the_fact_records_the_set_the_round_did_not_rate(self, tmp_path):
        """The exclusion is auditable. A narrowing that leaves no trace of what
        it dropped is indistinguishable from a reviewer that found less."""
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        (repo / ".prawduct").mkdir(exist_ok=True)
        (repo / "src/app.py").write_text("x = 2\n")
        (repo / ".prawduct/change-log.md").write_text("## entry\n")
        assert _run_begin(repo, "--mode", "chunk", "--chosen-by", "t").returncode == 0
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        _write_partial(
            repo, "reviewer", manifest["commit_reviewed"],
            dispatch_id=manifest["id"], findings=[],
        )
        assert _run_consolidate(repo).returncode == 0
        fact = _store_facts(repo, "review")[-1]
        assert fact["body"]["files_oracle"] == [".prawduct/change-log.md"]
        assert fact["body"]["files_reviewed"] == ["src/app.py"]

    def test_an_all_prose_delta_does_not_widen_through_the_floor(self):
        """R-3: `split_subject_oracle`'s floor exists only so a manifest stays
        valid; counting the widening threshold through it would hand back every
        prose file and refuse exactly the interval the threshold means to
        discount. The two call sites of this one bound must agree here."""
        prose = [f".prawduct/notes_{i}.md" for i in range(20)]
        floored, _ = cc.split_subject_oracle(prose)
        assert floored == prose, "the floor still guards manifest validity"
        from lib import coverage_algebra
        assert coverage_algebra.judgeable_files(prose) == [], (
            "the counting path must see zero, not the floor's whole list"
        )

    def test_the_verify_arm_carries_the_prior_oracle_forward(self, tmp_path):
        """R-5: a verify pass anchored to a review that read the plan must be
        handed the plan. Rebuilding the oracle from the prior SUBJECT set alone
        yields `[]` whenever the fix touched no record — the reviewer told in the
        same breath that the manifest is authoritative and that `files_oracle` is
        what the code is judged against."""
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        head_tree = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        (repo / ".prawduct").mkdir(exist_ok=True)
        prior_id = _seed_prior_review_with_blocker(
            repo, head, head_tree=head_tree, head_commit=head
        )
        # Teach the prior fact an oracle, as a post-narrowing fact carries one.
        path = evidence.store_path(repo)
        lines = [ln for ln in path.read_text().splitlines() if ln.strip()]
        out = []
        for ln in lines:
            fact = json.loads(ln)
            if fact.get("id") == prior_id:
                fact["body"]["files_oracle"] = [
                    ".prawduct/artifacts/build-plan-demo.md"
                ]
            out.append(json.dumps(fact))
        path.write_text("\n".join(out) + "\n")

        (repo / "src/app.py").write_text("x = 2  # fixed\n")  # code-only fix
        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        assert ".prawduct/artifacts/build-plan-demo.md" in manifest["files_oracle"], (
            "the verify pass lost the plan the review it anchors to was reading"
        )

    def test_scope_widening_is_measured_on_the_subject_sets(self, tmp_path):
        """Prose riding along on a fix must not demote the re-review. Both
        counts are subject-set counts, so growth in files no finding can be
        about cannot trip the threshold."""
        repo = tmp_path / "r"
        _init_repo(repo)
        TestVerifyResolutionsDispatch()._seed_and_fix(repo)
        for i in range(2 * 1 + 6):
            p = repo / f".prawduct/notes_{i}.md"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(f"note {i}\n")
        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 0, (
            f"prose growth demoted the verify pass: {result.stderr!r}"
        )


class TestCarriedBlockersReachTheirReaders:
    """End-to-end: both new sentences must ARRIVE, not merely be constructible.

    The chunk's acceptance criterion is met entirely by two sentences reaching a
    reader, so unit tests on the formatters prove nothing about delivery. Three
    one-line regressions passed the whole suite green before these existed:
    deleting the `print(roll_call)` at the dispatch site, dropping `carried` at
    the `fact_to_cache_record` call, and hoisting the `carried` computation
    above the resolution-append loop — the last of which invents blockers on a
    clean pass, which is worse than the bug being fixed.

    The prior round asked for a wiring test and got a unit test one level up;
    the roll-call then shipped with the same gap. These reach the real call
    sites through `_run_begin` / `_run_consolidate`.
    """

    def _seed_two_blockers(self, repo: Path) -> tuple[str, str]:
        """Prior review carrying TWO blocking findings at the real tree, then a
        fix in the working tree. Returns (head, prior review id)."""
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        head_tree = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        (repo / ".prawduct").mkdir(exist_ok=True)
        _set_marker(repo)
        _write_manifest(
            repo, head, id="rev-prior-0001",
            head_tree=head_tree, head_commit=head,
        )
        _full_roster_partials(repo, head, findings_by_role={
            "correctness": [
                {"name": "First half", "goal": "Nothing Is Broken",
                 "severity": "blocking", "recommendation": "fix",
                 "files": ["src/app.py"]},
                {"name": "Second half", "goal": "Nothing Is Broken",
                 "severity": "blocking", "recommendation": "fix",
                 "files": ["src/app.py"]},
            ],
        })
        assert _run_consolidate(repo).returncode == 0
        (repo / "src/app.py").write_text("x = 2  # fixed\n")
        return head, "rev-prior-0001"

    def test_dispatch_prints_the_roll_call_naming_every_inherited_blocker(
        self, tmp_path
    ):
        """R-2's whole point: the reviewer must hold these ids BEFORE it writes
        `resolutions`. Deleting the print at the dispatch site fails here."""
        repo = tmp_path / "r"
        _init_repo(repo)
        _, prior_id = self._seed_two_blockers(repo)

        result = _run_begin(repo, "--mode", "verify-resolutions")

        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert "must come back with a verdict" in result.stdout
        assert f"{prior_id}/R-1" in result.stdout
        assert f"{prior_id}/R-2" in result.stdout

    def test_the_roll_call_precedes_the_claim_directive(self, tmp_path):
        """Order is a deliverable. The claim directive governs the only output
        that can WEAKEN a gate and must keep the last word; a roll-call read
        last pushes toward naming every id on it."""
        repo = tmp_path / "r"
        _init_repo(repo)
        self._seed_two_blockers(repo)

        out = _run_begin(repo, "--mode", "verify-resolutions").stdout

        assert out.index("must come back with a verdict") < out.index(
            cc.RESOLUTION_IS_A_CLAIM_DIRECTIVE.strip()[:60]
        )

    def test_a_pass_naming_only_one_of_two_cannot_report_the_review_over(
        self, tmp_path
    ):
        """#711 exactly: two blockers, one fix, one resolution named.

        Dropping `carried` at the `fact_to_cache_record` call fails here.
        """
        repo = tmp_path / "r"
        _init_repo(repo)
        head, prior_id = self._seed_two_blockers(repo)

        _set_marker(repo)
        _write_manifest(
            repo, head, id="rev-verify-0002", mode=VERIFY_MODE,
            roster=["reviewer"],
            base_tree=_store_facts(repo, "review")[0]["body"]["head_tree"],
        )
        _write_partial(repo, "reviewer", head, resolutions=[
            {"review_id": prior_id, "fid": "R-1", "disposition": "fixed"}
        ])
        result = _run_consolidate(repo)

        assert result.returncode == 0, f"stderr={result.stderr!r}"
        record = json.loads(
            (repo / ".prawduct" / ".critic-findings.json").read_text()
        )
        assert "the review is over" not in record["next_action"]
        assert f"{prior_id}/R-2" in record["next_action"]
        # The one it DID name must not be reported as outstanding.
        assert f"{prior_id}/R-1" not in record["next_action"]
        assert "NOT DONE" in result.stdout

    def test_a_pass_naming_both_reports_the_review_over(self, tmp_path):
        """The negative that keeps the check honest.

        Hoisting the `carried` computation above the resolution-append loop
        fails HERE — it would count findings this very pass just resolved and
        report blockers on a clean pass.
        """
        repo = tmp_path / "r"
        _init_repo(repo)
        head, prior_id = self._seed_two_blockers(repo)

        _set_marker(repo)
        _write_manifest(
            repo, head, id="rev-verify-0002", mode=VERIFY_MODE,
            roster=["reviewer"],
            base_tree=_store_facts(repo, "review")[0]["body"]["head_tree"],
        )
        _write_partial(repo, "reviewer", head, resolutions=[
            {"review_id": prior_id, "fid": "R-1", "disposition": "fixed"},
            {"review_id": prior_id, "fid": "R-2", "disposition": "fixed"},
        ])
        result = _run_consolidate(repo)

        assert result.returncode == 0, f"stderr={result.stderr!r}"
        record = json.loads(
            (repo / ".prawduct" / ".critic-findings.json").read_text()
        )
        assert "the review is over" in record["next_action"]
        assert "NOT DONE" not in result.stdout

    def test_a_non_verify_consolidation_carries_nothing(self, tmp_path):
        """The `is_verify` guard. A chunk review must not inherit blockers."""
        repo = tmp_path / "r"
        _init_repo(repo)
        head, _ = self._seed_two_blockers(repo)

        _set_marker(repo)
        _write_manifest(repo, head, id="rev-chunk-0003")
        _full_roster_partials(repo, head, findings_by_role={})
        result = _run_consolidate(repo)

        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert "NOT DONE" not in result.stdout


class TestAnEarlierRoundsBlockerIsNamedAgain:
    """#334, the write side. A blocker left on round 1 of a branch, with a
    clean round 2 after it: the verify pass anchors to round 2, so the roll-call
    and the `NOT DONE` line named only round 2's blockers — none — and the gate
    routed round 1's to a whole spanning `cumulative`. The roll-call now names
    every blocker the gate still counts at the anchor's tree, so a `fixed`
    resolution for round 1's finding clears it with no further round.

    A real feature branch — the ordinary PR shape — and real trees, so the
    roll-call and the gate compose over the same facts.
    """

    FIRST = "rev-first-0001"
    SECOND = "rev-second-0002"

    def _two_rounds(self, repo: Path) -> "tuple[str, str]":
        """Round 1 at the branch's first commit with one blocker; round 2,
        clean, at its second. Returns (second commit, its tree)."""
        _init_repo(repo)
        _commit_file(repo, ".gitignore", ".prawduct/\n", "ignore review bookkeeping")
        merge_base_tree = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        _git(repo, "checkout", "--quiet", "-b", "feature")
        rounds = (
            (self.FIRST, "src/app.py", {"correctness": [
                {"name": "One round back", "goal": "Nothing Is Broken",
                 "severity": "blocking", "recommendation": "fix",
                 "files": ["src/app.py"]},
            ]}),
            (self.SECOND, "src/more.py", {}),
        )
        base_tree = merge_base_tree
        for rid, path, findings in rounds:
            head = _commit_file(repo, path, "v = 1\n", f"feat: {path}")
            tree = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
            _set_marker(repo)
            _write_manifest(
                repo, head, id=rid, base_tree=base_tree, head_tree=tree,
                head_commit=head, files_changed=[path], files_reviewed=[path],
            )
            _full_roster_partials(repo, head, findings_by_role=findings)
            assert _run_consolidate(repo).returncode == 0, rid
            base_tree = tree
        return head, base_tree

    def test_the_gate_routes_it_to_verify_resolutions(self, tmp_path, capsys):
        """Acceptance: no "no verify-resolutions pass will name again" for a
        blocker inside the branch set — that is no longer true of it."""
        repo = tmp_path / "r"
        self._two_rounds(repo)

        rc = gates.check_cumulative_critic(repo)
        err = capsys.readouterr().err

        assert rc == 1, "a superseded blocker still blocks"
        assert f"{self.FIRST}/R-1" in err
        assert "name again" not in err, err
        assert "its roll-call names these" in err, err
        assert "/prawduct:critic cumulative" not in err, err

    def test_the_verify_roll_call_names_it(self, tmp_path):
        repo = tmp_path / "r"
        self._two_rounds(repo)
        (repo / "src/more.py").write_text("v = 2  # a fix in flight\n")

        result = _run_begin(repo, "--mode", "verify-resolutions")

        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert "must come back with a verdict" in result.stdout
        assert f"{self.FIRST}/R-1" in result.stdout

    def test_with_nothing_changed_the_pass_is_still_dispatched(self, tmp_path):
        """The anchor is clean and the tree has not moved, which read as
        "nothing to verify" (exit 3) — refusing the one pass that can clear the
        blocker the gate now routes to it."""
        repo = tmp_path / "r"
        self._two_rounds(repo)

        result = _run_begin(repo, "--mode", "verify-resolutions")

        assert result.returncode == 0, f"stdout={result.stdout!r} stderr={result.stderr!r}"
        assert f"{self.FIRST}/R-1" in result.stdout

    def _verify(self, repo: Path, head: str, tree: str, resolutions: list) -> subprocess.CompletedProcess:
        _set_marker(repo)
        _write_manifest(
            repo, head, id="rev-verify-0003", mode=VERIFY_MODE, roster=["reviewer"],
            base_tree=tree, head_tree=tree, head_commit=head,
        )
        _write_partial(repo, "reviewer", head, resolutions=resolutions)
        return _run_consolidate(repo)

    def test_a_fixed_resolution_clears_it_with_no_cumulative(self, tmp_path, capsys):
        repo = tmp_path / "r"
        head, tree = self._two_rounds(repo)

        result = self._verify(repo, head, tree, [
            {"review_id": self.FIRST, "fid": "R-1", "disposition": "fixed"},
        ])

        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert "NOT DONE" not in result.stdout
        facts = _store_facts(repo)
        first = next(f for f in facts if f.get("id") == self.FIRST)
        assert ca_mod.unresolved_blocking(first, ca_mod.resolution_index(facts)) == []
        rc = gates.check_cumulative_critic(repo)
        out = capsys.readouterr()
        assert rc == 0, out.err
        assert "satisfied" in out.out

    def test_a_pass_that_skips_it_is_not_done(self, tmp_path):
        """The control: the consolidation side of the same set. Naming nothing
        must not read as the review being over."""
        repo = tmp_path / "r"
        head, tree = self._two_rounds(repo)

        result = self._verify(repo, head, tree, [])

        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert "NOT DONE" in result.stdout
        record = json.loads((repo / FINDINGS_REL).read_text())
        assert f"{self.FIRST}/R-1" in record["next_action"]


class TestABlockerTheGateRoutedAroundIsNotOpen:
    """The Chunk 04 fix round (R-3/R-6): ONE predicate for "open blocker".

    Round 1 left a blocker with no resolution fact; round 2 is clean; then a
    clean `cumulative` spans the whole branch (merge base → round 2's tree).
    The gate composes over that spanning edge, never stands at round 1's tree,
    and passes. Every surface that reports open blockers must agree with it —
    the set-based reading ("no resolution fact = open") put round 1's blocker
    in the verify roll-call, counted it actionable so `no-review-needed` was
    suppressed and a round manufactured, wrote a NOT DONE the gate contradicts,
    and reported it open in the session briefing and the bare census.

    Each test carries its control: the same surface with the cumulative absent
    still names round 1's blocker (`TestAnEarlierRoundsBlockerIsNamedAgain`
    pins the rest of that side), so a surface that went quiet for an unrelated
    reason cannot pass here.
    """

    FIRST = TestAnEarlierRoundsBlockerIsNamedAgain.FIRST
    SECOND = TestAnEarlierRoundsBlockerIsNamedAgain.SECOND
    SPANNING = "rev-spanning-0003"

    def _two_rounds(self, repo: Path) -> "tuple[str, str]":
        return TestAnEarlierRoundsBlockerIsNamedAgain._two_rounds(self, repo)

    def _spanned(self, repo: Path) -> "tuple[str, str]":
        """The two rounds, then a clean `cumulative` over the whole branch.
        Returns (head commit, its tree)."""
        head, tree = self._two_rounds(repo)
        resolved = coverage.resolve_merge_base_tree(repo)
        assert resolved["status"] == "ok", resolved
        _set_marker(repo)
        _write_manifest(
            repo, head, id=self.SPANNING, mode=CUMULATIVE_VERBOSE,
            base_commit=resolved["merge_base"], base_tree=resolved["tree"],
            head_tree=tree, head_commit=head,
            files_changed=["src/app.py", "src/more.py"],
            files_reviewed=["src/app.py", "src/more.py"],
        )
        _full_roster_partials(repo, head, findings_by_role={})
        assert _run_consolidate(repo).returncode == 0
        return head, tree

    def test_the_premise_round_ones_blocker_has_no_resolution_and_the_gate_passes(
        self, tmp_path, capsys
    ):
        repo = tmp_path / "r"
        self._spanned(repo)
        facts = _store_facts(repo)
        first = next(f for f in facts if f.get("id") == self.FIRST)
        assert ca_mod.unresolved_blocking(first, ca_mod.resolution_index(facts)), (
            "premise: no resolution fact lifted round 1's blocker"
        )
        assert gates.check_cumulative_critic(repo) == 0, capsys.readouterr().err

    def test_no_verify_round_is_manufactured(self, tmp_path):
        """`begin_review`'s actionable count: nothing changed, nothing the gate
        counts → no-review-needed (exit 3), not a dispatched round."""
        repo = tmp_path / "r"
        self._spanned(repo)

        result = _run_begin(repo, "--mode", "verify-resolutions")

        assert result.returncode == 3, f"stdout={result.stdout!r} stderr={result.stderr!r}"
        assert self.FIRST not in result.stdout

    def test_a_verify_pass_carries_nothing_and_is_not_told_not_done(self, tmp_path):
        repo = tmp_path / "r"
        head, tree = self._spanned(repo)
        _set_marker(repo)
        _write_manifest(
            repo, head, id="rev-verify-0004", mode=VERIFY_MODE, roster=["reviewer"],
            base_tree=tree, head_tree=tree, head_commit=head,
        )
        _write_partial(repo, "reviewer", head, resolutions=[])

        result = _run_consolidate(repo)

        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert "NOT DONE" not in result.stdout
        record = json.loads((repo / FINDINGS_REL).read_text())
        assert f"{self.FIRST}/R-1" not in record["next_action"]
        # The dispatch roll-call and the derived record ask the same adapter.
        facts = _store_facts(repo)
        assert cc.gate_counted_blockers(repo, facts, tree) == []
        verify = next(f for f in facts if f.get("id") == "rev-verify-0004")
        assert f"{self.FIRST}/R-1" not in cc.branch_review_record(
            repo / ".prawduct", verify, facts
        )["next_action"]

    def test_the_control_without_the_spanning_review_still_carries_it(self, tmp_path):
        repo = tmp_path / "r"
        _, tree = self._two_rounds(repo)

        counted = cc.gate_counted_blockers(repo, _store_facts(repo), tree)

        assert [(c["review_id"], c["fid"]) for c in counted] == [(self.FIRST, "R-1")]

    def _briefing_line(self, repo: Path) -> str:
        from lib import briefing  # noqa: PLC0415

        return briefing._branch_findings_line(repo, lambda: evidence.read_facts(repo))

    def test_the_briefing_labels_its_fact_count_and_names_the_gate(self, tmp_path):
        """Renegotiated at integration: the briefing does NOT compose the gate's
        answer (a cold verdict memo measured ~75s at SessionStart), so a blocker
        a spanning review routed around still counts there. What it owes is to
        say what it counted and where the gate's answer is, so the line never
        reads as the gate's verdict. The census and the roll-call keep the
        gate's answer (the tests above)."""
        spanned, control = tmp_path / "s", tmp_path / "c"
        self._spanned(spanned)
        self._two_rounds(control)

        for repo in (spanned, control):
            line = self._briefing_line(repo)
            assert ": 1 open blocking with no resolution fact" in line, line
            assert "`prawduct-hook check-cumulative-critic` gives the gate's count" in line, line

    def _census(self, repo: Path) -> dict:
        result = run_hook(
            "render-dispositions",
            "--json",
            cwd=str(repo),
            env={**_git_env(repo), "CLAUDE_PLUGIN_ROOT": str(ROOT)},
        )
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)["summary"]

    def test_the_bare_census_reports_zero_open_blocking(self, tmp_path):
        spanned, control = tmp_path / "s", tmp_path / "c"
        self._spanned(spanned)
        self._two_rounds(control)

        summary = self._census(spanned)
        assert summary["open_blocking"] == 0, summary
        assert summary["open_blocking_basis"] == "gate"
        assert self._census(control)["open_blocking"] == 1


class TestTheEmptySpanFallbackIsBounded:
    """R-2: with no commits in `merge_base..HEAD` (trunk after a push, a branch
    cut and not yet committed to), the branch set fell back to EVERY review
    this worktree ever recorded — all scopes, all branches, all time. An old
    blocker from earlier, integrated work then reached the census, the
    handoff and (through them) the builder as open debt. The owner now bounds
    the fallback: by the scope when one is asked (the budget), else by the
    chain of reviews linked to HEAD's tree."""

    def _trunk_with_history(self, tmp_path: Path) -> "tuple[Path, str]":
        repo, head = _trunk_repo(tmp_path)
        head_tree = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        # Earlier work, recorded from THIS worktree under another scope, at
        # trees HEAD's tree never links to — with a blocker nobody resolved.
        evidence.append_fact(
            repo, "review", "rev-old-blocked",
            {"base_tree": "a" * 40, "head_tree": "b" * 40, "mode": CUMULATIVE_VERBOSE,
             "head_commit": head, "scope": "old-scope",
             "findings": [{"fid": "R-1", "severity": "blocking", "title": "old",
                           "goal": "Nothing Is Broken", "files": ["src/app.py"]}]},
        )
        # The work in flight: a dirty-tree review started from HEAD's tree.
        (repo / "src" / "app.py").write_text("x = 2\n")
        dirty = evidence.capture_tree(repo)["tree"]
        evidence.append_fact(
            repo, "review", "rev-now",
            {"base_tree": head_tree, "head_tree": dirty, "mode": cc.MODE_TOKEN_TO_VERBOSE["chunk"],
             "head_commit": None, "dispatch_commit": head, "scope": "now-scope",
             "files_changed": ["src/app.py"], "files_reviewed": ["src/app.py"],
             "findings": []},
        )
        return repo, head

    def test_the_branch_set_excludes_unlinked_history(self, tmp_path):
        repo, _ = self._trunk_with_history(tmp_path)
        facts = evidence.read_facts(repo)["facts"]

        assert coverage.branch_review_ids(repo, facts) == {
            "status": "ok", "review_ids": ["rev-now"], "bound": cc.BOUND_WORKTREE,
        }

    def test_no_consumer_sees_the_old_blocker(self, tmp_path):
        repo, _ = self._trunk_with_history(tmp_path)
        from lib import briefing  # noqa: PLC0415

        line = briefing._branch_findings_line(repo, lambda: evidence.read_facts(repo))
        assert line is not None and "1 review round(s)" in line, line
        assert ": 0 open blocking," in line, line

        result = run_hook(
            "render-dispositions",
            "--json",
            cwd=str(repo),
            env={**_git_env(repo), "CLAUDE_PLUGIN_ROOT": str(ROOT)},
        )
        assert result.returncode == 0, result.stderr
        report = json.loads(result.stdout)
        assert [r["review_id"] for r in report["reviews"]] == ["rev-now"]
        assert report["summary"]["open_blocking"] == 0

    def test_the_budget_still_counts_its_scope_in_this_worktree(self, tmp_path):
        """The scope bound is the budget's: its rounds count whatever tree they
        stood at (the trunk-shape pins depend on it)."""
        repo, _ = self._trunk_with_history(tmp_path)
        facts = evidence.read_facts(repo)["facts"]

        assert coverage.branch_review_ids(repo, facts, scope="old-scope")["review_ids"] == [
            "rev-old-blocked"
        ]


class TestWideningBoundCountsTheCostSubset:
    """The scope-widening threshold counts the COST subset on both sides, and
    the prior side must be re-narrowed even though it is already a subject set.

    Since the eligibility classifier, a fact's `files_reviewed` admits
    deliverables and behaviour-governing prose — files that are subjects but
    are not judgeable. This threshold asks the cost question, so it filters
    both sides again. The re-narrowing therefore LOOKS redundant at the call
    site and is not: dropping it inflates the prior count and loosens the
    bound, so a delta that should force a full review slips through as a
    partial. That failure is open, silent, and untested until this class.
    """

    def test_a_prior_subject_set_is_not_already_the_cost_subset(self):
        """The premise. If these ever coincide the test below proves nothing."""
        prior = ["plugin/lib/core.py", "plugin/docs/norms.md"]
        assert ca_mod.review_subjects(prior) == prior
        assert ca_mod.judgeable_files(prior) == ["plugin/lib/core.py"]

    def test_dropping_the_prior_re_narrowing_would_loosen_the_bound(self):
        """Same delta, two prior counts: the cost subset refuses, the raw
        subject set admits. The gap is exactly what the second call closes."""
        prior_subject_set = [
            "plugin/lib/core.py",
            "plugin/docs/norms.md",
            "docs/a.md",
            "docs/b.md",
            "README.md",
        ]
        delta = [f"plugin/lib/m{i}.py" for i in range(8)]

        narrowed = len(ca_mod.judgeable_files(prior_subject_set))
        assert cc._scope_widened(len(delta), narrowed), (
            "with the prior re-narrowed to the cost subset the bound refuses"
        )
        assert not cc._scope_widened(len(delta), len(prior_subject_set)), (
            "counting the raw subject set admits the same delta — dropping the "
            "re-narrowing fails OPEN, which is why the call is not redundant"
        )


# ---------------------------------------------------------------------------
# The round budget — the terminating rule
# ---------------------------------------------------------------------------


CUMULATIVE_VERBOSE = cc.MODE_TOKEN_TO_VERBOSE["cumulative"]
CHUNK_VERBOSE = cc.MODE_TOKEN_TO_VERBOSE["chunk"]

#: A full round that the cadence allowance cannot claim. A `chunk` review naming
#: no chunk buys no plan step, so every one is charged, where a `cumulative`
#: is charged only after the scope's first. The policy tests below seed this so
#: "N rounds seeded" still means "N rounds spent"; `TestRoundBudgetCadence`
#: pins the allowance itself.
LOOP_ROUND_VERBOSE = CHUNK_VERBOSE


def _budget_repo(tmp_path: Path, rounds: int, *, mode: str = LOOP_ROUND_VERBOSE,
                 budget: "str | None" = None, findings=None,
                 branch_commit=("src/app.py", "x = 2\n", "work"),
                 boundary_spent: bool = False,
                 scope: "str | None" = "budgeted") -> "tuple[Path, str]":
    """A feature branch off `main` carrying ``rounds`` recorded review facts.

    The facts are seeded rather than produced by real dispatches because what
    is under test is the POLICY over a count, not the counting — which
    `count_branch_rounds` owns and `test_cumulative_gate` already pins.
    """
    repo = tmp_path / "r"
    _init_repo(repo)
    _commit_file(repo, "src/app.py", "x = 1\n", "init")
    _git(repo, "checkout", "--quiet", "-b", "feature")
    head = _commit_file(repo, *branch_commit)
    prawduct = repo / ".prawduct"
    prawduct.mkdir(exist_ok=True)
    if budget is not None:
        (prawduct / "project-state.yaml").write_text(f"review_round_budget: {budget}\n")
    if boundary_spent:
        # The scope's boundary review already ran (and is cadence, so it is not
        # charged). Without it, a `cumulative` dispatched at the ceiling IS the
        # first boundary review and is let through, which a refusal test must
        # not stand on.
        evidence.append_fact(
            repo, "review", "rev-boundary",
            {"base_tree": "a" * 40, "head_tree": "b" * 40, "mode": CUMULATIVE_VERBOSE,
             "head_commit": head, "scope": scope, "findings": []},
        )
    for i in range(rounds):
        evidence.append_fact(
            repo, "review", f"rev-round-{i}",
            {
                "base_tree": "a" * 40, "head_tree": "b" * 40, "mode": mode,
                "head_commit": head, "scope": scope,
                "findings": list(findings or []),
            },
        )
    return repo, head


class TestRoundBudgetCounting:
    """The ceiling is a policy over full rounds — which is not every review."""

    def test_it_does_not_fire_below_the_ceiling(self, tmp_path):
        repo, _ = _budget_repo(tmp_path, 5)
        verdict = cc._round_budget_verdict(repo, repo / ".prawduct", "budgeted")
        assert verdict == {
            "status": "within", "spent": 5, "budget": 6,
            "cadence_ids": [],
            # No dispatch was asked about, so none is a cadence step.
            "incoming_is_cadence": False,
            "review_ids": [f"rev-round-{i}" for i in range(5)],
            # WHICH bound counted. Two bounds returning indistinguishable
            # verdicts left the control's own retirement query unable to tell a
            # fallback firing from a lineage one.
            "bound": cc.BOUND_LINEAGE,
        }

    def test_it_fires_at_the_ceiling(self, tmp_path):
        repo, _ = _budget_repo(tmp_path, 6)
        assert cc._round_budget_verdict(repo, repo / ".prawduct", "budgeted")["status"] == "exhausted"

    def test_the_default_is_six_with_no_declaration(self, tmp_path):
        repo, _ = _budget_repo(tmp_path, 0)
        assert cc._round_budget_verdict(repo, repo / ".prawduct", "budgeted")["budget"] == 6

    def test_a_repo_override_wins_over_the_default(self, tmp_path):
        repo, _ = _budget_repo(tmp_path, 2, budget="2")
        verdict = cc._round_budget_verdict(repo, repo / ".prawduct", "budgeted")
        assert verdict["budget"] == 2 and verdict["status"] == "exhausted"

    def test_null_disables_it_entirely(self, tmp_path):
        repo, _ = _budget_repo(tmp_path, 50, budget="null")
        assert cc._round_budget_verdict(repo, repo / ".prawduct", "budgeted") == {"status": "disabled"}

    def test_verify_passes_are_not_counted(self, tmp_path):
        """The deadlock guard, stated as a count.

        A `verify-resolutions` pass is how a BLOCKING finding clears. If those
        spent budget, a branch could exhaust itself on the very passes that
        resolve its blockers and be left with a blocked gate and no command
        that opens it.
        """
        repo, _ = _budget_repo(tmp_path, 20, mode=cc.MODE_TOKEN_TO_VERBOSE[
            "verify-resolutions"])
        verdict = cc._round_budget_verdict(repo, repo / ".prawduct", "budgeted")
        assert verdict["status"] == "within" and verdict["spent"] == 0
        # ...and they are still ANSWERED at exhaustion: their findings are as
        # open as any other, so the sweep must see them.
        assert len(verdict["review_ids"]) == 20

    def test_an_underivable_count_never_refuses(self, tmp_path):
        """Fail-soft, and in the opposite direction from the coverage gate.

        A round that need not have run costs minutes; refusing one that WAS
        needed leaves unreviewed work with no command that clears it.
        """
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        (repo / ".prawduct").mkdir()
        verdict = cc._round_budget_verdict(repo, repo / ".prawduct", "budgeted")
        assert verdict["status"] in ("unavailable", "within")
        assert verdict["status"] != "exhausted"

    def test_another_scope_on_the_same_branch_is_not_charged(self, tmp_path):
        """The declared unit is one BODY OF WORK, and a branch is only sometimes
        that. Counting lineage let a branch carrying two scopes charge one to the
        other, which sizes the ceiling against a number nobody declared."""
        repo, head = _budget_repo(tmp_path, 6, budget="3")
        for i in range(6):
            evidence.append_fact(
                repo, "review", f"rev-other-{i}",
                {
                    "base_tree": "a" * 40, "head_tree": "b" * 40,
                    "mode": LOOP_ROUND_VERBOSE, "head_commit": head,
                    "scope": "some-other-plan", "findings": [],
                },
            )
        verdict = cc._round_budget_verdict(repo, repo / ".prawduct", "some-other-plan")
        assert verdict["spent"] == 6
        assert [i for i in verdict["review_ids"] if i.startswith("rev-round-")] == []

    def test_a_branch_no_plan_claims_is_refused_at_the_ceiling(self, tmp_path):
        """Through the dispatch: no scope resolves, and the branch's own rounds
        are the count. Uncounted, such a branch had no stopping rule at all."""
        repo, _ = _budget_repo(tmp_path, 2, budget="2", boundary_spent=True, scope=None)
        refused = _run_begin(repo, "--mode", "cumulative")
        assert refused.returncode == 4, (refused.stdout, refused.stderr)
        assert "resolved no build-plan scope" in refused.stdout

    def test_an_unplanned_branch_is_not_charged_for_anyone_elses_rounds(self, tmp_path, monkeypatch):
        """A plan's scope owns its rounds, and so does another branch: an
        integration branch holds every merged-in branch's reviews on its lineage."""
        repo, head = _budget_repo(tmp_path, 3, budget="3")  # a plan's scope, on this branch
        monkeypatch.setattr(evidence.gitstate, "current_branch", lambda *_a, **_k: "delegate")
        for i in range(3):
            _seed_round(repo, f"rev-theirs-{i}", head, None)
        monkeypatch.undo()
        _seed_round(repo, "rev-mine", head, None)
        verdict = cc._round_budget_verdict(repo, repo / ".prawduct", None)
        assert (verdict["status"], verdict["review_ids"]) == ("within", ["rev-mine"])
        assert len(coverage.branch_review_ids(repo, evidence.read_facts(repo)["facts"])["review_ids"]) == 7

    def test_an_unplanned_detached_head_is_unavailable(self, tmp_path):
        """It names no branch whose rounds could be counted, and an underivable
        count never refuses."""
        repo, _ = _budget_repo(tmp_path, 50, budget="1", scope=None)
        _git(repo, "checkout", "--quiet", "--detach")
        verdict = cc._round_budget_verdict(repo, repo / ".prawduct", None)
        assert verdict["status"] == "unavailable" and "no branch" in verdict["reason"]


def _trunk_repo(tmp_path: Path, *, budget: "str | None" = None) -> "tuple[Path, str]":
    """A trunk-based repo: one branch, no feature branch, so the base ref and
    HEAD are the same commit and `merge_base..HEAD` holds nothing.

    This is not a degenerate fixture — it is the permanent shape of a repo that
    integrates on one branch, which `base_branch:` supports and the briefing
    treats as ordinary. Every push restores it.
    """
    repo = tmp_path / "trunk"
    _init_repo(repo)
    head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
    prawduct = repo / ".prawduct"
    prawduct.mkdir(exist_ok=True)
    if budget is not None:
        (prawduct / "project-state.yaml").write_text(f"review_round_budget: {budget}\n")
    return repo, head


def _seed_round(project_dir: Path, fact_id: str, head_commit: str, scope: str,
                mode: str = LOOP_ROUND_VERBOSE) -> None:
    """One full review round, appended AS `project_dir` — which is what puts
    that path in `actor.worktree`, the discriminator under test."""
    evidence.append_fact(
        project_dir, "review", fact_id,
        {
            "base_tree": "a" * 40, "head_tree": "b" * 40, "mode": mode,
            "head_commit": head_commit, "scope": scope, "findings": [],
        },
    )


class TestRoundBudgetOnTheTrunkShape:
    """The ceiling is the review loop's only declared stopping rule, and on a
    trunk-based repo it could never fire: the count intersected this scope's
    facts with `merge_base..HEAD`, which every push empties. A control that is
    declared, documented, on by default and inert is the worst way for one to
    be absent, and nothing said so — `spent` was 0 on round twenty.
    """

    def test_the_span_really_is_empty_here(self, tmp_path):
        """The premise. If this fixture ever grew a span, every test below it
        that claims to exercise the trunk fallback would be exercising the
        lineage path instead, and would pass identically either way."""
        repo, _ = _trunk_repo(tmp_path)
        resolved = coverage.resolve_merge_base_tree(repo)
        assert resolved["status"] == "ok"
        tally = coverage.count_branch_rounds(repo, [], resolved["merge_base"])
        assert tally["span_commits"] == 0

    def test_the_budget_fires_on_the_trunk_shape(self, tmp_path):
        repo, head = _trunk_repo(tmp_path, budget="3")
        for i in range(3):
            _seed_round(repo, f"rev-trunk-{i}", head, "budgeted")
        verdict = cc._round_budget_verdict(repo, repo / ".prawduct", "budgeted")
        assert verdict["status"] == "exhausted"
        assert verdict["spent"] == 3
        assert verdict["review_ids"] == [f"rev-trunk-{i}" for i in range(3)]

    def test_a_sibling_worktrees_rounds_are_not_charged_to_this_one(self, tmp_path):
        """The design constraint, pinned by the implementation it FORBIDS.

        Counting by scope alone passes the test above and fails this one, and
        that is the whole reason this one exists: the store lives in the clone's
        git common dir, so a second worktree on the same plan writes into it.
        Lineage was what separated them; with the span empty it separates
        nothing, so the fallback bounds by `actor.worktree` instead. Overcount
        and the refusal says something false about work this worktree never
        bought.
        """
        repo, head = _trunk_repo(tmp_path, budget="3")
        sibling = tmp_path / "sibling"
        _git(repo, "worktree", "add", "--quiet", "-b", "other", str(sibling))
        _seed_round(repo, "rev-here-0", head, "budgeted")
        for i in range(5):
            _seed_round(sibling, f"rev-there-{i}", head, "budgeted")

        assert evidence.store_path(sibling) == evidence.store_path(repo), (
            "the fixture must share ONE store, or it cannot see the overcount"
        )
        verdict = cc._round_budget_verdict(repo, repo / ".prawduct", "budgeted")
        assert verdict["status"] == "within"
        assert verdict["spent"] == 1
        assert verdict["review_ids"] == ["rev-here-0"]

    def test_a_branch_with_commits_still_answers_by_lineage(self, tmp_path):
        """The fallback must not have REPLACED the primary path.

        Two halves, and the second is the one scope+worktree alone would fail: a
        non-empty span keeps counting by lineage, and a round recorded from
        ANOTHER worktree that sits on this branch's lineage still counts, exactly
        as it did before. The fallback is keyed on the span rather than on a zero
        count, so this branch's first round is not charged the scope's history.
        """
        repo, head = _budget_repo(tmp_path, 0, budget="2")
        sibling = tmp_path / "sibling"
        _git(repo, "worktree", "add", "--quiet", "--detach", str(sibling), head)
        _seed_round(sibling, "rev-elsewhere-on-this-branch", head, "budgeted")

        resolved = coverage.resolve_merge_base_tree(repo)
        assert coverage.count_branch_rounds(
            repo, [], resolved["merge_base"]
        )["span_commits"] > 0, "the premise: this branch HAS a span"

        verdict = cc._round_budget_verdict(repo, repo / ".prawduct", "budgeted")
        assert verdict["spent"] == 1
        assert verdict["review_ids"] == ["rev-elsewhere-on-this-branch"]

    def test_a_fresh_branch_with_no_commits_falls_back_the_same_way(self, tmp_path):
        """The plan's recorded ASSUMPTION, pinned so it can be vetoed.

        A branch cut and not yet committed to has `merge_base == HEAD` exactly
        as a trunk repo does, and nothing in the span can tell them apart. They
        are therefore treated alike: a branch resuming an existing scope
        inherits that scope's rounds from this worktree. That is arguable —
        the budget's declared unit IS the scope, so charging them is defensible
        — but it is a behaviour change on branch-based repos too, not only trunk
        ones, and it is the one part of this fix the owner may want otherwise.
        """
        # Cut from the BASE and not committed to — which is the only way to get
        # an empty span on a branch. A branch with a commit on it has a span and
        # answers by lineage, so building this fixture from one would pass
        # identically with the fallback deleted.
        repo, head = _trunk_repo(tmp_path, budget="2")
        _git(repo, "checkout", "--quiet", "-b", "resumes-the-same-scope")
        for i in range(2):
            _seed_round(repo, f"rev-earlier-{i}", head, "budgeted")

        resolved = coverage.resolve_merge_base_tree(repo)
        assert coverage.count_branch_rounds(
            repo, [], resolved["merge_base"]
        )["span_commits"] == 0, "the premise: a branch with no commits has no span"

        verdict = cc._round_budget_verdict(repo, repo / ".prawduct", "budgeted")
        assert verdict["status"] == "exhausted"
        assert verdict["spent"] == 2

    def test_the_verdict_says_which_bound_produced_the_count(self, tmp_path):
        """Two bounds answering to one shape is a control nobody can audit.

        The refusal is recorded as a `guard-refusal` fact so that one query can
        later ask whether the budget ever refused a round that turned out to be
        needed — the question its own docstring names as the only thing that
        could retire it. That question is answerable only if the record says
        which bound counted, because the two count different sets.
        """
        trunk, head = _trunk_repo(tmp_path, budget="9")
        _seed_round(trunk, "rev-t", head, "budgeted")
        assert cc._round_budget_verdict(
            trunk, trunk / ".prawduct", "budgeted"
        )["bound"] == cc.BOUND_WORKTREE

        branch, bhead = _budget_repo(tmp_path / "b", 1, budget="9")
        assert cc._round_budget_verdict(
            branch, branch / ".prawduct", "budgeted"
        )["bound"] == cc.BOUND_LINEAGE

    def test_the_budget_narrows_the_branch_set_by_scope_on_both_bounds(self, tmp_path):
        """The extraction's refactor guard (#334). `coverage.branch_review_ids`
        is the set; the budget's `review_ids` are exactly its answer for the
        budget's scope, in order, under each bound — so the census and this
        refusal cannot disagree about which reviews are this branch's.

        Renegotiated in the Chunk 04 fix round (R-2). The scope is now passed
        INTO the owner, because on the worktree bound it is the bound: without
        one, the fallback is the chain linked to HEAD's tree, and these
        fixtures' fake trees link to nothing — so the unscoped worktree set is
        empty here, where it used to be every review this worktree recorded.
        The lineage bound's unscoped set is unchanged."""
        trunk, head = _trunk_repo(tmp_path, budget="9")
        sibling = tmp_path / "sibling"
        _git(trunk, "worktree", "add", "--quiet", "-b", "other", str(sibling))
        _seed_round(trunk, "rev-t-in", head, "budgeted")
        _seed_round(trunk, "rev-t-other-scope", head, "elsewhere")
        _seed_round(sibling, "rev-t-sibling", head, "budgeted")
        _seed_round(trunk, "rev-t-in-2", head, "budgeted")

        branch, bhead = _budget_repo(tmp_path / "b", 0, budget="9")
        _seed_round(branch, "rev-b-in", bhead, "budgeted")
        _seed_round(branch, "rev-b-other-scope", bhead, "elsewhere")
        _seed_round(branch, "rev-b-off-lineage", "f" * 40, "budgeted")
        _seed_round(branch, "rev-b-in-2", bhead, "budgeted")

        for repo, bound, branch_set, in_scope in (
            (trunk, cc.BOUND_WORKTREE, [], ["rev-t-in", "rev-t-in-2"]),
            (branch, cc.BOUND_LINEAGE,
             ["rev-b-in", "rev-b-other-scope", "rev-b-in-2"], ["rev-b-in", "rev-b-in-2"]),
        ):
            facts = evidence.read_facts(repo)["facts"]
            assert coverage.branch_review_ids(repo, facts) == {
                "status": "ok", "review_ids": branch_set, "bound": bound,
            }
            assert coverage.branch_review_ids(repo, facts, scope="budgeted") == {
                "status": "ok", "review_ids": in_scope, "bound": bound,
            }
            verdict = cc._round_budget_verdict(repo, repo / ".prawduct", "budgeted")
            assert verdict["review_ids"] == in_scope, verdict
            assert verdict["bound"] == bound and verdict["spent"] == 2, verdict

    def test_critic_begin_actually_refuses_on_a_trunk_repo(self, tmp_path):
        """The gate, not the count.

        Every assertion above grades an input to the verdict. This one asks the
        question the fix exists for: does `critic-begin` now answer differently
        on the repo shape where it never could? The control is the same repo one
        budget higher — without it, a 4 for some unrelated reason would read as
        the fix working.

        `chunk`, not `cumulative`, and the reason bounds what this fix buys: a
        `cumulative` interval is a COMMIT RANGE, and on trunk that range is the
        one every push empties, so `critic-begin` refuses it as an empty diff
        before the budget is ever consulted. `chunk` reads HEAD-tree → working
        tree, which is where a trunk builder's review loop actually runs, and it
        is the only door the ceiling can reach them through.
        """
        findings = [
            {"fid": "R-1", "severity": "warning", "goal": "Nothing Is Broken",
             "title": "a warning", "files": ["src/app.py"]},
        ]
        repo, head = _trunk_repo(tmp_path, budget="2")
        for i in range(2):
            evidence.append_fact(
                repo, "review", f"rev-trunk-{i}",
                {
                    "base_tree": "a" * 40, "head_tree": "b" * 40,
                    "mode": LOOP_ROUND_VERBOSE, "head_commit": head,
                    "scope": "budgeted", "findings": list(findings),
                },
            )
        # Uncommitted, because that is what a trunk builder's tree looks like
        # when they dispatch: the span is empty and the WORK is not. A clean
        # trunk tree never reaches the budget at all — `critic-begin` refuses
        # the empty diff first, which is a different answer to a different
        # question and would make a 4 here evidence about nothing.
        (repo / "src" / "app.py").write_text("x = 2\n")

        refused = _run_begin(repo, "--mode", "chunk", "--scope", "budgeted")
        assert refused.returncode == 4, (refused.stdout, refused.stderr)
        assert "round budget exhausted" in refused.stdout
        # The sweep is the only reason to seed those findings, and it is what
        # makes the refusal an ANSWER rather than an abandonment. It also proves
        # `review_ids` — the fallback's output, not just its count — reaches the
        # consumer that acts on it: an id the fallback failed to collect is a
        # finding nobody dispositioned.
        assert "2 outstanding non-blocking finding(s) were ACCEPTED" in refused.stdout
        # And the refusal names WHICH set it counted. "This work" denotes the
        # branch on one bound and the worktree on the other, and a builder who
        # cannot tell them apart cannot tell what they are being refused for.
        assert "in this worktree" in refused.stdout, refused.stdout
        # No cadence was subtracted here, so the reason claims none: "not
        # counting the 0 its plan's cadence bought" read as if a plan had been
        # credited, and it became every swept finding's accept reason.
        reason = next(ln for ln in refused.stdout.splitlines() if "round budget exhausted" in ln)
        assert "cadence" not in reason, reason

        (repo / ".prawduct" / "project-state.yaml").write_text(
            "review_round_budget: 3\n"
        )
        allowed = _run_begin(repo, "--mode", "chunk", "--scope", "budgeted")
        assert allowed.returncode == 0, (
            "the control: this fixture must be able to dispatch, or the 4 "
            "above is evidence about something else",
            allowed.stdout, allowed.stderr,
        )

    def test_a_branchs_first_round_is_not_charged_the_scopes_history(self, tmp_path):
        """The other forbidden implementation: keying the fallback on a zero
        COUNT rather than on an empty SPAN.

        The two agree everywhere except here — a branch that has commits and has
        bought no round on them, while this worktree holds an older fact for the
        same scope that is not on this lineage (a previous branch for the same
        plan, which is what resuming a scope looks like). Zero-keying falls back
        and charges that history to a branch on its first round; span-keying
        answers by lineage and spends nothing. This plan fixes the repo shape
        where the control cannot work at all and leaves the working one alone,
        and this assertion is what "alone" means.
        """
        repo, head = _budget_repo(tmp_path, 0, budget="1")
        off_lineage = _git(repo, "rev-parse", "main").stdout.strip()
        assert off_lineage != head
        _seed_round(repo, "rev-previous-branch", off_lineage, "budgeted")

        verdict = cc._round_budget_verdict(repo, repo / ".prawduct", "budgeted")
        assert verdict["status"] == "within"
        assert verdict["spent"] == 0
        assert verdict["review_ids"] == []


def _seed_chunk_review(repo: Path, fact_id: str, head: str, chunks, *,
                       mode: str = CHUNK_VERBOSE) -> None:
    evidence.append_fact(
        repo, "review", fact_id,
        {
            "base_tree": "a" * 40, "head_tree": "b" * 40, "mode": mode,
            "head_commit": head, "scope": "budgeted", "findings": [],
            "chunks": list(chunks),
        },
    )


class TestRoundBudgetCadence:
    """A plan's cadence is not a review loop (owner ruling 2026-11-23, R-9(a)).

    Each chunk's first review, in any mode, and the scope's first boundary
    review are the plan's own steps. Charged, a 7-chunk plan with one clean review per
    chunk spent a budget of 6 on Chunks 01 to 06, and `critic-begin` refused
    the boundary review the methodology says is never skipped. That is the
    shape `chunk-plan-order` hit, pinned first.
    """

    def test_a_long_plans_cadence_reaches_its_boundary_review(self, tmp_path):
        repo, head = _budget_repo(tmp_path, 0)
        for n in range(1, 7):
            _seed_chunk_review(repo, f"rev-c{n:02d}", head, [f"{n:02d}"])
        verdict = cc._round_budget_verdict(repo, repo / ".prawduct", "budgeted")
        assert verdict["status"] == "within", verdict
        assert verdict["spent"] == 0
        assert verdict["cadence_ids"] == [f"rev-c{n:02d}" for n in range(1, 7)]
        # The same six reviews, counted as before this ruling, are exactly the
        # ceiling: the premise that this fixture is the refused shape.
        assert len(verdict["review_ids"]) == verdict["budget"]

    def test_the_boundary_review_is_actually_dispatched(self, tmp_path):
        """The gate, not the count, with a control one ruling away: the same
        repo with the six reviews re-reviewing ONE chunk is a loop, and it
        is refused."""
        repo, head = _budget_repo(tmp_path, 0)
        for n in range(1, 7):
            _seed_chunk_review(repo, f"rev-c{n:02d}", head, [f"{n:02d}"])
        allowed = _run_begin(repo, "--mode", "cumulative", "--scope", "budgeted")
        # Dispatched, not merely "not refused": a crash or an exit 3 would also
        # be "not 4" (native review of this branch).
        assert allowed.returncode == 0, (allowed.stdout, allowed.stderr)
        assert (repo / PARTIALS_REL / "manifest.json").is_file()

        looped, lhead = _budget_repo(tmp_path / "loop", 0, boundary_spent=True)
        for n in range(6):
            _seed_chunk_review(looped, f"rev-again-{n}", lhead, ["01"])
        _seed_chunk_review(looped, "rev-again-6", lhead, ["01"])
        refused = _run_begin(looped, "--mode", "cumulative", "--scope", "budgeted")
        assert refused.returncode == 4, (refused.stdout, refused.stderr)
        assert "not counting the 2 owed whatever the loops spent" in refused.stdout, refused.stdout

    def test_a_cumulative_declared_to_complete_nothing_is_not_dispatched_free(self, tmp_path):
        """With the boundary slot still open and the budget spent, the plan's own
        boundary review goes out (above) and a mid-build one is refused: the
        dispatch has to carry what `--chunks` declared into the count."""
        repo, head = _budget_repo(tmp_path, 0)
        for n in range(7):
            _seed_chunk_review(repo, f"rev-again-{n}", head, ["01"])
        refused = _run_begin(
            repo, "--mode", "cumulative", "--scope", "budgeted", "--chunks", "none")
        assert refused.returncode == 4, (refused.stdout, refused.stderr)
        allowed = _run_begin(repo, "--mode", "cumulative", "--scope", "budgeted")
        assert allowed.returncode == 0, (allowed.stdout, allowed.stderr)

    def test_a_chunks_second_review_is_charged(self, tmp_path):
        repo, head = _budget_repo(tmp_path, 0)
        _seed_chunk_review(repo, "rev-first", head, ["01"])
        _seed_chunk_review(repo, "rev-again", head, ["01"])
        verdict = cc._round_budget_verdict(repo, repo / ".prawduct", "budgeted")
        assert verdict["cadence_ids"] == ["rev-first"]
        assert verdict["spent"] == 1

    def test_chunk_ids_are_compared_normalized(self, tmp_path):
        """`1` and `01` are one chunk. Compared raw, a builder re-reviewing
        Chunk 01 as `--chunks 1` would be handed a second free round."""
        repo, head = _budget_repo(tmp_path, 0)
        _seed_chunk_review(repo, "rev-first", head, ["01"])
        _seed_chunk_review(repo, "rev-again", head, ["1"])
        verdict = cc._round_budget_verdict(repo, repo / ".prawduct", "budgeted")
        assert verdict["spent"] == 1, verdict

    def test_a_review_adding_one_new_chunk_is_cadence(self, tmp_path):
        repo, head = _budget_repo(tmp_path, 0)
        _seed_chunk_review(repo, "rev-01", head, ["01"])
        _seed_chunk_review(repo, "rev-01-02", head, ["01", "02"])
        _seed_chunk_review(repo, "rev-02-again", head, ["02"])
        verdict = cc._round_budget_verdict(repo, repo / ".prawduct", "budgeted")
        assert verdict["cadence_ids"] == ["rev-01", "rev-01-02"]
        assert verdict["spent"] == 1

    def test_a_chunk_review_naming_no_chunk_is_charged(self, tmp_path):
        """No plan step can be shown to have bought it, so it is a loop round.
        This is also what keeps `LOOP_ROUND_VERBOSE` honest for the fixtures."""
        repo, head = _budget_repo(tmp_path, 0)
        _seed_chunk_review(repo, "rev-unnamed", head, [])
        verdict = cc._round_budget_verdict(repo, repo / ".prawduct", "budgeted")
        assert verdict["cadence_ids"] == [] and verdict["spent"] == 1

    def test_the_first_cumulative_is_the_boundary_review(self, tmp_path):
        """Renegotiated in round 4 (R-1, R-3, native): the boundary review is
        the first review in the boundary stage (`STAGE_OF_MODE`), not the first
        whole-plan review that names nothing new. A second `cumulative` is a
        re-review and charged."""
        repo, head = _budget_repo(tmp_path, 0)
        _seed_chunk_review(repo, "rev-cum", head, [], mode=CUMULATIVE_VERBOSE)
        _seed_chunk_review(repo, "rev-cum-again", head, [], mode=CUMULATIVE_VERBOSE)
        verdict = cc._round_budget_verdict(repo, repo / ".prawduct", "budgeted")
        assert verdict["cadence_ids"] == ["rev-cum"]
        assert verdict["spent"] == 1

    def test_a_final_is_never_the_boundary_review(self, tmp_path):
        """A `final` naming nothing new took the boundary slot, and the real
        boundary `cumulative` after it was charged, which is the refusal this
        branch exists to end."""
        repo, head = _budget_repo(tmp_path, 0)
        _seed_chunk_review(repo, "rev-final-01", head, ["01"], mode=cc.MODE_TOKEN_TO_VERBOSE["final"])
        _seed_chunk_review(repo, "rev-final-01-again", head, ["01"], mode=cc.MODE_TOKEN_TO_VERBOSE["final"])
        _seed_chunk_review(repo, "rev-cum", head, ["01"], mode=CUMULATIVE_VERBOSE)
        verdict = cc._round_budget_verdict(repo, repo / ".prawduct", "budgeted")
        assert verdict["cadence_ids"] == ["rev-final-01", "rev-cum"]
        assert verdict["spent"] == 1

    def test_a_boundary_cumulative_naming_an_open_chunk_still_takes_the_slot(self, tmp_path):
        """A `cumulative-final` plan's last chunk is reviewed by the boundary
        `cumulative` itself, which names that chunk for the first time. Keyed on
        "names nothing new", it never took the boundary slot, and the next
        `cumulative` (a loop) was free."""
        repo, head = _budget_repo(tmp_path, 0)
        _seed_chunk_review(repo, "rev-c01", head, ["01"])
        _seed_chunk_review(repo, "rev-cum", head, ["01", "02"], mode=CUMULATIVE_VERBOSE)
        _seed_chunk_review(repo, "rev-cum-again", head, ["01", "02"], mode=CUMULATIVE_VERBOSE)
        verdict = cc._round_budget_verdict(repo, repo / ".prawduct", "budgeted")
        assert verdict["cadence_ids"] == ["rev-c01", "rev-cum"]
        assert verdict["spent"] == 1

    def test_a_chunks_first_review_is_its_step_whatever_its_mode(self, tmp_path):
        """Renegotiated in the branch's boundary review (R-2). The allowance was
        keyed on `chunk` mode, so a chunk whose plan declares `Critic mode:
        final` spent the scope's one boundary allowance, and the real boundary
        review was charged. The first review naming a chunk is that chunk's
        step in any mode, and the boundary allowance goes to the first
        whole-plan review that names nothing new."""
        repo, head = _budget_repo(tmp_path, 0)
        _seed_chunk_review(repo, "rev-c01", head, ["01"])
        _seed_chunk_review(repo, "rev-final-02", head, ["02"],
                           mode=cc.MODE_TOKEN_TO_VERBOSE["final"])
        _seed_chunk_review(repo, "rev-boundary", head, ["01", "02"], mode=CUMULATIVE_VERBOSE)
        _seed_chunk_review(repo, "rev-boundary-again", head, ["01", "02"], mode=CUMULATIVE_VERBOSE)
        verdict = cc._round_budget_verdict(repo, repo / ".prawduct", "budgeted")
        assert verdict["cadence_ids"] == ["rev-c01", "rev-final-02", "rev-boundary"]
        assert verdict["spent"] == 1

    def test_a_chunk_review_after_its_whole_plan_review_is_a_re_review(self, tmp_path):
        """The other direction: a `cumulative` that first names 01 is 01's step,
        so a `chunk` review of 01 after it is a second look, and charged."""
        repo, head = _budget_repo(tmp_path, 0)
        _seed_chunk_review(repo, "rev-cum", head, ["01"], mode=CUMULATIVE_VERBOSE)
        _seed_chunk_review(repo, "rev-c01", head, ["01"])
        verdict = cc._round_budget_verdict(repo, repo / ".prawduct", "budgeted")
        assert verdict["cadence_ids"] == ["rev-cum"]
        assert verdict["spent"] == 1

    @pytest.mark.parametrize(("incoming", "refused"), [
        ({"mode": CHUNK_VERBOSE, "chunks": ["02"]}, False),      # a new chunk's first review
        ({"mode": CUMULATIVE_VERBOSE, "chunks": []}, False),     # the first boundary review
        ({"mode": CHUNK_VERBOSE, "chunks": ["01"]}, True),       # the looping chunk again
        ({"mode": CHUNK_VERBOSE, "chunks": []}, True),           # names nothing: unseen
        ({"mode": cc.MODE_TOKEN_TO_VERBOSE["final"], "chunks": []}, True),  # not the boundary stage
    ])
    def test_at_the_ceiling_a_cadence_dispatch_still_runs(self, tmp_path, incoming, refused):
        """Native review of this branch: the ceiling caps rounds PAST the
        cadence, so loops that spent it on chunk 01 do not refuse chunk 02's
        first review or the boundary review."""
        repo, head = _budget_repo(tmp_path, 0)
        for n in range(7):  # 01's first review, then six loop rounds on it
            _seed_chunk_review(repo, f"rev-01-{n}", head, ["01"])
        verdict = cc._round_budget_verdict(repo, repo / ".prawduct", "budgeted", incoming=incoming)
        assert verdict["spent"] == 6
        assert (verdict["status"] == "exhausted") is refused, verdict
        assert verdict["incoming_is_cadence"] is (not refused)

    def test_critic_begin_lets_a_new_chunks_first_review_through_the_ceiling(self, tmp_path):
        """The gate, with a control in the same repo: `--chunks 01` (the
        looping chunk) is refused, and chunk 02's first review dispatches with
        `--chunks` omitted, the skill's default. Round 4 (R-2): the check ran
        before the proposal, saw no chunk, and refused it."""
        repo, _ = _budget_repo(tmp_path, 0)
        # `--chunks` is read against the bound plan, so there has to be one.
        head = _commit_file(
            repo, ".prawduct/artifacts/build-plan-budgeted.md",
            "---\nartifact: build-plan\nscope: budgeted\nbranch: feature\nbase: main\n---\n\n# Plan\n\n"
            "### Chunk 01: one\n\n- **Deliverables:** `src/app.py`\n\n"
            "### Chunk 02: two\n\n- **Deliverables:** `src/two.py`\n",
            "plan",
        )
        (repo / "src" / "app.py").write_text("x = 3\n")
        for n in range(7):
            _seed_chunk_review(repo, f"rev-01-{n}", head, ["01"])
        looping = _run_begin(repo, "--mode", "chunk", "--scope", "budgeted", "--chunks", "01")
        assert looping.returncode == 4, (looping.stdout, looping.stderr)
        (repo / "src" / "app.py").write_text("x = 2\n")  # back to HEAD: no 01 work
        (repo / "src" / "two.py").write_text("two = 1\n")
        fresh = _run_begin(repo, "--mode", "chunk", "--scope", "budgeted")
        assert fresh.returncode == 0, (fresh.stdout, fresh.stderr)
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        assert manifest["chunks"] == ["02"] and manifest["chunks_declared"] is False, manifest


    def test_verify_passes_neither_claim_nor_spend_an_allowance(self, tmp_path):
        repo, head = _budget_repo(tmp_path, 0)
        _seed_chunk_review(repo, "rev-verify", head, ["01"],
                           mode=cc.MODE_TOKEN_TO_VERBOSE["verify-resolutions"])
        _seed_chunk_review(repo, "rev-c01", head, ["01"])
        verdict = cc._round_budget_verdict(repo, repo / ".prawduct", "budgeted")
        assert verdict["cadence_ids"] == ["rev-c01"]
        assert verdict["spent"] == 0


class TestRoundBudgetConfigFallsSoft:
    """`review_round_budget`'s fail-soft direction is load-bearing: a typo in a
    stopping rule must not silently REMOVE the rule. Only `null` disables."""

    def _budget(self, tmp_path, declared):
        d = tmp_path / ".prawduct"
        d.mkdir(parents=True, exist_ok=True)
        (d / "project-state.yaml").write_text(
            "" if declared is None else f"review_round_budget: {declared}\n"
        )
        from lib import core as _core
        return _core.review_round_budget(d)

    def test_absent_is_the_default_and_null_is_off(self, tmp_path):
        assert self._budget(tmp_path / "a", None) == 6
        assert self._budget(tmp_path / "b", "null") is None
        assert self._budget(tmp_path / "c", "~") is None

    def test_an_unparseable_value_keeps_the_rule(self, tmp_path):
        assert self._budget(tmp_path / "a", "six") == 6
        assert self._budget(tmp_path / "b", "6.5") == 6

    def test_zero_and_negative_keep_the_rule(self, tmp_path):
        """Both would otherwise refuse a scope's very first round, which no repo
        means by typing them."""
        assert self._budget(tmp_path / "a", "0") == 6
        assert self._budget(tmp_path / "b", "-1") == 6

    def test_the_three_scalar_states_are_distinguishable(self, tmp_path):
        """The whole `null disables, absent does not` contract rests on this
        distinction, which `read_str_yaml_key` collapses."""
        from lib import core as _core
        d = tmp_path / "s"; d.mkdir()
        state = d / "project-state.yaml"
        state.write_text("other: 1\n")
        assert _core.read_scalar_yaml_key(state, "k") == (_core.YAML_SCALAR_ABSENT, None)
        state.write_text("k: null\n")
        assert _core.read_scalar_yaml_key(state, "k") == (_core.YAML_SCALAR_NULL, None)
        state.write_text("k:\n")
        assert _core.read_scalar_yaml_key(state, "k") == (_core.YAML_SCALAR_NULL, None)
        state.write_text("k: 4  # inline\n")
        assert _core.read_scalar_yaml_key(state, "k") == (_core.YAML_SCALAR_VALUE, "4")
        assert _core.read_str_yaml_key(state, "k") == "4"

    def test_the_template_ships_the_code_default(self):
        """Three declarations with nothing comparing them is the root cause
        `core.OPT_IN_FLAGS` was created for, and its parity test is boolean-only
        by construction, so a scalar knob escapes it silently."""
        from lib import core as _core
        template = (ROOT / "templates" / "project-state.yaml").read_text()
        declared = next(
            line.split(":", 1)[1].strip()
            for line in template.splitlines()
            if line.startswith("review_round_budget:")
        )
        assert int(declared) == _core.REVIEW_ROUND_BUDGET_DEFAULT


class TestRoundBudgetRefusal:
    """What exhaustion DOES — the half that makes the refusal an answer."""

    _FINDINGS = [
        {"fid": "R-1", "severity": "warning", "goal": "Nothing Is Broken",
         "title": "a warning", "files": ["src/app.py"]},
        {"fid": "R-2", "severity": "note", "goal": "The Design Is Sound",
         "title": "a note", "files": ["src/app.py"]},
        {"fid": "R-3", "severity": "blocking", "goal": "Nothing Is Broken",
         "title": "a blocker", "files": ["src/app.py"]},
    ]

    def test_exhaustion_exits_4_sweeps_non_blocking_and_spares_blocking(self, tmp_path):
        from lib import dispositions as _d

        repo, _ = _budget_repo(tmp_path, 6, budget="1", findings=self._FINDINGS, boundary_spent=True)
        result = _run_begin(repo, "--mode", "cumulative", "--scope", "budgeted")

        assert result.returncode == 4, (result.stdout, result.stderr)
        assert "round budget exhausted" in result.stdout
        # The LINEAGE arm of the bound selector. `round budget exhausted` is a
        # substring both arms satisfy, so without this the ternary could be
        # inverted or its lineage branch deleted with the whole suite green,
        # telling every branch-based builder their rounds were counted from the
        # worktree — the exact misattribution the bound exists to prevent. Its
        # sibling arm is pinned in `TestRoundBudgetOnTheTrunkShape`.
        assert "on this branch's lineage" in result.stdout, result.stdout
        assert not (repo / PARTIALS_REL / "manifest.json").exists(), (
            "a budget refusal writes no session state, like a no-review-needed"
        )

        store = evidence.read_facts(repo)
        rows = {
            row["fid"]: row["state"]
            for review in _d.census(store, review_id="rev-round-0")["reviews"]
            for row in review["rows"]
        }
        assert rows["R-1"] == _d.STATE_ACCEPTED
        assert rows["R-2"] == _d.STATE_ACCEPTED
        assert rows["R-3"] == _d.STATE_OPEN, (
            "a BLOCKING finding was swept — the budget may end a review loop "
            "and may NEVER open a gate"
        )
        assert "verify-resolutions" in result.stdout

    def test_force_buys_the_round_anyway(self, tmp_path):
        repo, _ = _budget_repo(tmp_path, 6, budget="1", findings=self._FINDINGS, boundary_spent=True)
        result = _run_begin(repo, "--mode", "cumulative", "--scope", "budgeted",
                            "--force")
        assert result.returncode != 4, (result.stdout, result.stderr)

    def test_verify_resolutions_is_never_refused(self, tmp_path):
        """The route that clears a blocker stays open at exhaustion. Whatever
        this dispatch does next, it must not be the budget that stops it."""
        repo, _ = _budget_repo(tmp_path, 6, budget="1", findings=self._FINDINGS, boundary_spent=True)
        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode != 4, (result.stdout, result.stderr)

    def test_the_firing_is_recorded_as_a_countable_fact(self, tmp_path):
        """A control ships under `name the yield you expect and emit it
        observably`. The yield argument for six rests on a measurement taken
        before the budget existed; only a record of real firings can falsify it
        or retire the control."""
        repo, _ = _budget_repo(tmp_path, 6, budget="1", findings=self._FINDINGS, boundary_spent=True)
        _run_begin(repo, "--mode", "cumulative", "--scope", "budgeted")
        refusals = [
            f for f in evidence.read_facts(repo)["facts"]
            if f.get("kind") == "guard-refusal"
            and (f.get("body") or {}).get("guard") == "critic-dispatch-round-budget"
        ]
        assert len(refusals) == 1, refusals
        body = refusals[0]["body"]
        assert body["spent"] == 6 and body["budget"] == 1
        assert body["auto_accepted"] == 12 and body["blocking_left"] == 6
        # WHICH bound counted, read back off the durable fact rather than the
        # in-memory verdict. The retirement question — did this ever refuse a
        # round that was needed — cannot be answered from a record that does not
        # say which set it counted, and a field no test reads back is one a
        # regression drops silently.
        assert body["bound"] == cc.BOUND_LINEAGE


class TestWideningBoundReachesTheDispatch:
    """The bound is computed at TWO doors and pinned at one.

    `TestWideningBoundCountsTheCostSubset` calls `_scope_widened` and the two
    predicates on hand-built lists, so it stays green against a `begin_review`
    that stopped narrowing — and the one existing dispatch-level test uses
    `.prawduct/**` paths, which BOTH predicates exclude, so it passes either
    way. This enters at the real door with a prior subject set the two
    predicates answer DIFFERENTLY, which is the only shape that can tell them
    apart.
    """

    #: 5 subjects, 1 of them coverage-priced. The gap between 5 and 1 is the
    #: whole test: at 1 the bound refuses this delta, at 5 it admits it.
    PRIOR_SUBJECTS = [
        "plugin/lib/core.py",
        "plugin/docs/norms.md",
        "docs/a.md",
        "docs/b.md",
        "README.md",
    ]

    def _seed(self, repo: Path) -> None:
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        head_tree = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        (repo / ".prawduct").mkdir(exist_ok=True)
        _seed_prior_review_with_blocker(
            repo, head, head_tree=head_tree, head_commit=head,
            files_changed=list(self.PRIOR_SUBJECTS),
            files_reviewed=list(self.PRIOR_SUBJECTS),
        )

    def test_the_dispatch_refuses_on_the_priced_count(self, tmp_path):
        repo = tmp_path / "r"
        _init_repo(repo)
        self._seed(repo)
        _git(repo, "checkout", "--quiet", "-b", "feature/widen")
        # 8 priced files: past 2*1+5, inside 2*5+5. Only the narrowed prior
        # refuses, so this assertion fails the moment the call site stops
        # narrowing — the fail-OPEN direction, where a re-review that owed a
        # full pass proceeds as a partial.
        for i in range(8):
            _commit_file(repo, f"src/new_{i}.py", f"n = {i}\n", f"more {i}")
        result = cc.begin_review(repo, "verify-resolutions")
        assert result.get("kind") == "scope-widened", result
        assert "8 coverage-priced" in result["reason"], result["reason"]
        assert "prior review of 1" in result["reason"], result["reason"]

    def test_the_premise_the_two_predicates_disagree_here(self):
        """If these ever coincide the test above proves nothing."""
        assert ca_mod.review_subjects(self.PRIOR_SUBJECTS) == self.PRIOR_SUBJECTS
        assert ca_mod.judgeable_files(self.PRIOR_SUBJECTS) == ["plugin/lib/core.py"]


class TestBudgetDoesNotPreemptTheFreeExit:
    """"The loop is over" and "there was nothing to review" are different
    answers — which is why exit 4 is a separate code from exit 3."""

    def test_a_free_interval_still_takes_exit_3_on_an_exhausted_scope(self, tmp_path):
        # The whole branch delta is records-only: the gate composes it as a free
        # edge, and asking whether it needs a review is advertised as free.
        # Checked before the free exit, the budget charged that question an
        # auto-ACCEPT of every outstanding finding on the scope.
        repo, _ = _budget_repo(
            tmp_path, 6, budget="1",
            branch_commit=(".prawduct/notes.md", "just a record\n", "records only"),
            findings=[
                {"fid": "R-1", "severity": "warning", "goal": "Nothing Is Broken",
                 "title": "a warning", "files": ["src/app.py"]},
            ],
        )
        result = _run_begin(repo, "--mode", "cumulative", "--scope", "budgeted")
        assert result.returncode == 3, (result.stdout, result.stderr)
        rows = {
            row["fid"]: row["state"]
            for review in _dispositions_mod.census(
                evidence.read_facts(repo), review_id="rev-round-0"
            )["reviews"]
            for row in review["rows"]
        }
        assert rows["R-1"] == _dispositions_mod.STATE_OPEN, (
            "asking a question the gate answers for free cost the builder every "
            "outstanding finding"
        )


class TestGuardRefusalsReachTheirOwnQuery:
    """`evidence list --kind guard-refusal` IS the yield query — the plan and the
    change-log discharge the observable-yield obligation by naming it. A firing
    it renders as a bare timestamped row cannot answer the retirement question,
    so recording a field the lister drops only looks like emission."""

    def _list(self, repo: Path) -> str:
        proc = run_hook(
            "evidence",
            "list",
            "--kind",
            "guard-refusal",
            cwd=str(repo),
            env={**_git_env(repo), "CLAUDE_PLUGIN_ROOT": str(ROOT)},
        )
        assert proc.returncode == 0, proc.stderr
        return proc.stdout

    def test_the_budget_refusal_lists_its_own_numbers(self, tmp_path):
        repo, _ = _budget_repo(tmp_path, 6, budget="1", boundary_spent=True, findings=[
            {"fid": "R-1", "severity": "warning", "goal": "Nothing Is Broken",
             "title": "a warning", "files": ["src/app.py"]},
            {"fid": "R-2", "severity": "blocking", "goal": "Nothing Is Broken",
             "title": "a blocker", "files": ["src/app.py"]},
        ])
        assert _run_begin(repo, "--mode", "cumulative", "--scope", "budgeted").returncode == 4
        out = self._list(repo)
        assert "guard=critic-dispatch-round-budget" in out
        assert "rounds=6/1" in out, out
        # The rounds the plan's cadence bought, beside the ones it charged: a
        # `rounds=` read against a long plan is otherwise a loop that never ran.
        assert "cadence=1" in out, out
        assert "accepted=6" in out, out
        assert "blocking-left=6" in out, out
        # The bound reaches the QUERY, not just the record. `evidence list`
        # renders guard-refusal rows from an explicit column list and offers no
        # raw dump, so a field with no column is readable only by hand-parsing
        # the JSONL — which makes it a channel produced and never consumed.
        # "six rounds" means one thing about a branch and another about a
        # worktree, so the retirement question needs this column to be answered
        # at all.
        assert "bound=lineage" in out, out


class TestTheCostLeadReachesBothCarriers:
    """`cost_lead` had seven unit tests and no test that it was WIRED.

    Found by the cumulative review as R-2, BLOCKING. Deleting either the
    `fact_to_cache_record(..., cost=...)` argument or the `cost=cost_sentence`
    on the printed `next_action_line` left the whole suite green — and the two
    are carriers of one sentence, so a single deletion makes them disagree
    while a double deletion silently falsifies Chunk 01's acceptance criterion.
    `core.md`: green is evidence only about what could have made it red, and
    nothing could have.

    The two are asserted separately because they fail separately: the printed
    line is what the single-pass reviewer relays in-session, and the cache
    record is what the builder reads on the coordinator path and what the
    briefing replays later.
    """

    def test_the_cache_record_carries_the_lead(self):
        fact = {"id": "rev-x", "ts": "2026-09-19T00:00:00Z",
                "body": {"counts": {"blocking": 0, "warning": 2, "note": 1},
                         "findings": [], "roster": [{"model": "m"}]}}
        lead = cc.cost_lead({"paths": [], "judgeable": [], "free": []})
        record = cc.fact_to_cache_record(fact, None, None, None, lead, store=_NO_FACTS)
        assert record["next_action"].startswith(lead), (
            "`.critic-findings.json` is the carrier that HAS a reader in the "
            "builder role — dropping the lead here guts Chunk 01 on the "
            "coordinator path with nothing red"
        )

    def test_the_persisted_lead_survives_being_replayed_later(self):
        """R-16: the field's designated LATER reader is
        `briefing._summarize_critic_findings`, which renders `NEXT-ACTION:` in
        every subsequent session until another review runs — the reader its own
        comment calls definitionally the one who lost the reviewer's report.

        So the persisted string must not assert anything about a tree that has
        since moved. Asserted as a property of the record, not of `cost_lead`,
        because the record is what that consumer reads.
        """
        fact = {"id": "rev-x", "ts": "2026-09-19T00:00:00Z",
                "body": {"counts": {"blocking": 0, "warning": 1, "note": 0},
                         "findings": [], "roster": [{"model": "m"}]}}
        lead = cc.cost_lead({"paths": ["a.py"], "judgeable": ["a.py"], "free": []})
        persisted = cc.fact_to_cache_record(fact, None, None, None, lead, store=_NO_FACTS)["next_action"]
        assert "At review time" in persisted
        assert "Re-derive with `prawduct-hook cost-of-commit`" in persisted
        for present_tense in ("You are ALREADY", "You are NOT currently",
                              "is clean", "buys no extra round"):
            assert present_tense not in persisted, (
                f"{present_tense!r} is a present-tense claim about the working "
                "tree, frozen into a record the briefing replays after the tree "
                "has moved — the advice then inverts"
            )

    def test_consolidate_wires_the_lead_into_both_carriers(self):
        """The acquisition path, which injection makes untested by construction.

        Every other assertion passes a lead IN. Nothing asserted that
        `consolidate` BUILDS one, so the `coverage.commit_cost` call and either
        hand-off could be deleted with the suite green. Asserted over the AST of
        `consolidate` itself rather than by substring, so reformatting cannot
        fool it and a deletion cannot hide behind a comment.
        """
        import ast  # noqa: PLC0415

        src = (ROOT / "lib" / "critic_consolidate.py").read_text()
        # `_consolidate` holds the body; `consolidate` wraps it to report a
        # moved HEAD on every exit.
        fn = next(n for n in ast.walk(ast.parse(src))
                  if isinstance(n, ast.FunctionDef) and n.name == "_consolidate")
        calls = [c for c in ast.walk(fn) if isinstance(c, ast.Call)]

        def _name(call):
            f = call.func
            return f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")

        assert any(_name(c) == "commit_cost" for c in calls), (
            "consolidate no longer prices the working tree — the lead has no source"
        )
        priced = [c for c in calls if _name(c) == "commit_cost"]
        assert all(len(c.args) == 1 for c in priced), (
            "commit_cost must be asked about the WORKING TREE (one arg); passing "
            "paths answers what fixing THOSE would cost, a different question"
        )
        hits = [c for c in calls if _name(c) == "fact_to_cache_record"]
        assert hits, "consolidate no longer calls fact_to_cache_record"
        assert any(
            any(isinstance(a, ast.Name) and a.id == "cost_sentence" for a in c.args)
            or any(k.arg == "cost" for k in c.keywords)
            for c in hits
        ), "fact_to_cache_record no longer receives the cost lead"
        # The printed carrier is the record's own sentence, so the two cannot
        # disagree by construction (the review-round-cost Critic, R-3/R-5: a
        # second render that took its inputs separately is how the waivers went
        # missing from one carrier). Contract renegotiated from "both calls
        # receive the lead" to "there is one render, and the print relays it".
        assert not [c for c in calls if _name(c) == "next_action_line"], (
            "consolidate renders the NEXT-ACTION sentence a second time — the "
            "printed line and the cache record can then disagree"
        )
        relayed = [
            c for c in calls if _name(c) == "print"
            and any(
                isinstance(s, ast.Subscript)
                and isinstance(s.value, ast.Name) and s.value.id == "record"
                and isinstance(s.slice, ast.Constant) and s.slice.value == "next_action"
                for a in c.args for s in ast.walk(a)
            )
        ]
        assert relayed, "the printed NEXT-ACTION line is not the record's `next_action`"


_ROUND_BLOCKER = {"name": "Broken invariant", "goal": "Nothing Is Broken",
                  "severity": "blocking", "recommendation": "Fix it"}


class TestRoundTallyReachesTheBuilder:
    """#815: the branch's round count rides `next_action`, where the builder
    decides whether to buy the next round — not only the coverage gate, which
    the builder meets after the round is bought.

    The count is `count_branch_rounds` over the store consolidation re-reads
    after appending this review, so it INCLUDES the review just consolidated:
    after a branch's second round the clause says "recorded 2 review rounds"
    and asks what round 3 will do differently. That is the issue's Decided
    threshold ("the note first appears as round 3 is being decided"), and it
    is the number the coverage gate prints for the same branch a moment later
    — a count that excluded the current review would say "round 3" about a
    round already spent, and disagree with the gate by one.
    """

    def _consolidate(self, repo, head, findings, capsys, **manifest):
        _set_marker(repo)
        _write_manifest(repo, head, id="rev-tally-0001", roster=["reviewer"], **manifest)
        _write_partial(repo, "reviewer", head, findings=findings)
        assert cc.consolidate(repo, trigger="explicit") == 0
        record = json.loads((repo / FINDINGS_REL).read_text())
        relayed = [ln for ln in capsys.readouterr().out.splitlines()
                   if ln.startswith("NEXT-ACTION: ")]
        return record, relayed

    @pytest.mark.parametrize("prior", [1, 2])
    def test_a_branch_past_its_first_round_names_the_next_one(self, tmp_path, capsys, prior):
        repo, head = _budget_repo(tmp_path, prior)
        record, relayed = self._consolidate(repo, head, [_ROUND_BLOCKER], capsys)
        recorded = prior + 1
        line = record["next_action"]
        assert line.startswith("1 BLOCKING finding(s) gate this work."), line
        assert f"recorded {recorded} review rounds since the merge-base" in line, line
        assert f"name what round {recorded + 1} will do differently before you spend it" in line
        # The two carriers of one sentence are byte-identical.
        assert relayed == ["NEXT-ACTION: " + line]

    def test_a_branchs_first_round_carries_no_tally(self, tmp_path, capsys):
        """Round 1 → 2 is the ordinary verify of a first review; a note on
        every consolidation trains the reader to skip it."""
        repo, head = _budget_repo(tmp_path, 0)
        record, _ = self._consolidate(repo, head, [_ROUND_BLOCKER], capsys)
        assert record["next_action"].startswith("1 BLOCKING finding(s)")
        assert "review rounds since the merge-base" not in record["next_action"]
        assert "Round count unavailable" not in record["next_action"]

    def test_the_trunk_shape_carries_no_tally(self, tmp_path, capsys):
        """An empty span attributes no round to anything — absent by property,
        however many reviews the store holds at HEAD."""
        repo, head = _trunk_repo(tmp_path)
        for i in range(3):
            _seed_round(repo, f"rev-trunk-{i}", head, "budgeted")
        resolved = coverage.resolve_merge_base_tree(repo)
        assert coverage.count_branch_rounds(
            repo, [], resolved["merge_base"])["span_commits"] == 0, "premise: empty span"
        record, _ = self._consolidate(repo, head, [_ROUND_BLOCKER], capsys)
        assert record["next_action"].startswith("1 BLOCKING finding(s)")
        assert "review round" not in record["next_action"]
        assert "Round count unavailable" not in record["next_action"]

    def test_an_underivable_count_says_so(self, tmp_path, capsys, monkeypatch):
        """Advice fails soft, not silent: a vanished tally reads as round one."""
        repo, head = _budget_repo(tmp_path, 3)
        monkeypatch.setattr(
            coverage, "resolve_merge_base_tree",
            lambda _p: {"status": "error", "step": "resolve-base",
                        "reason": "no base branch (injected)"},
        )
        record, relayed = self._consolidate(repo, head, [_ROUND_BLOCKER], capsys)
        assert record["next_action"].endswith(
            " Round count unavailable (no base branch (injected))."
        ), record["next_action"]
        assert relayed == ["NEXT-ACTION: " + record["next_action"]]

    def test_a_verify_resolutions_close_carries_the_tally(self, tmp_path, capsys):
        """The path #716 observed: verify rounds were never shown a count."""
        repo, head = _budget_repo(tmp_path, 0)
        prior_id = _seed_prior_review_with_blocker(repo, head)  # round 1, on the branch
        _set_marker(repo)
        _write_manifest(repo, head, id="rev-verify-0002", mode=VERIFY_MODE,
                        roster=["reviewer"])
        _write_partial(repo, "reviewer", head, findings=[_ROUND_BLOCKER], resolutions=[
            {"review_id": prior_id, "fid": "R-1", "disposition": "fixed"}
        ])
        assert cc.consolidate(repo, trigger="explicit") == 0
        line = json.loads((repo / FINDINGS_REL).read_text())["next_action"]
        assert line.startswith("1 BLOCKING finding(s) gate this work."), line
        assert "recorded 2 review rounds since the merge-base" in line
        assert "name what round 3 will do differently before you spend it" in line
        # The note sits after the remedy that names the verify pass, so it
        # never reads as making that pass optional.
        assert line.index("verify-resolutions") < line.index("recorded 2 review rounds")

    def test_the_lineage_walk_is_paid_once_per_consolidation(
        self, tmp_path, capsys, monkeypatch
    ):
        repo, head = _budget_repo(tmp_path, 2)
        real = coverage.count_branch_rounds
        calls = []

        def counted(*args, **kwargs):
            calls.append(args)
            return real(*args, **kwargs)

        monkeypatch.setattr(coverage, "count_branch_rounds", counted)
        record, _ = self._consolidate(repo, head, [_ROUND_BLOCKER], capsys)
        assert "recorded 3 review rounds" in record["next_action"]
        assert len(calls) == 1

    def test_a_verify_consolidation_walks_the_lineage_once_too(
        self, tmp_path, capsys, monkeypatch
    ):
        """The whole consolidation, on the close that also composes the carried
        blockers (the native review's finding (b)): the carried blockers'
        composition and the rounds clause share ONE merge-base resolution and
        ONE lineage walk. A carried blocker is in play (the prior's R-1 is left
        unresolved), so the composition really runs."""
        repo, head = _budget_repo(tmp_path, 0)
        base_tree = coverage.resolve_merge_base_tree(repo)["tree"]
        head_tree = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        # Real trees, so the carried blockers' composition has a path to walk.
        _seed_prior_review_with_blocker(
            repo, head, base_tree=base_tree, head_tree=head_tree, head_commit=head,
        )
        walks, resolutions = [], []
        real_count, real_resolve = coverage.count_branch_rounds, coverage.resolve_merge_base_tree
        monkeypatch.setattr(
            coverage, "count_branch_rounds",
            lambda *a, **k: walks.append(a) or real_count(*a, **k),
        )
        monkeypatch.setattr(
            coverage, "resolve_merge_base_tree",
            lambda *a, **k: resolutions.append(a) or real_resolve(*a, **k),
        )
        _set_marker(repo)
        _write_manifest(repo, head, id="rev-verify-0002", mode=VERIFY_MODE,
                        roster=["reviewer"], base_tree=head_tree, head_tree=head_tree,
                        head_commit=head)
        _write_partial(repo, "reviewer", head, findings=[], resolutions=[])
        assert cc.consolidate(repo, trigger="explicit") == 0
        line = json.loads((repo / FINDINGS_REL).read_text())["next_action"]
        assert "NOT DONE" in line, "premise: the composition carried the prior's blocker"
        assert len(walks) == 1, walks
        assert len(resolutions) == 1, resolutions


class TestBranchRoundsClause:
    """`coverage.branch_rounds_clause` — the renderer, and the arms of
    `next_action_line` that carry it."""

    @staticmethod
    def _tally(rounds, span=3, measured=None):
        return {
            "status": "counted", "rounds": rounds, "span_commits": span,
            "measured": {"rounds": 1 if measured else 0, "seconds": measured},
            "estimated": {"rounds": 0, "seconds": None}, "reviews": [],
        }

    def test_below_two_rounds_it_is_empty(self):
        assert coverage.branch_rounds_clause(self._tally(0)) == ""
        assert coverage.branch_rounds_clause(self._tally(1)) == ""

    def test_an_empty_span_is_empty(self):
        assert coverage.branch_rounds_clause(self._tally(0, span=0)) == ""
        # Keyed on the span, not only the count: no round can be attributed.
        assert coverage.branch_rounds_clause(self._tally(4, span=0)) == ""

    def test_two_rounds_render_the_challenge(self):
        assert coverage.branch_rounds_clause(self._tally(2)) == (
            " This branch has recorded 2 review rounds since the merge-base; name "
            "what round 3 will do differently before you spend it."
        )

    def test_the_spend_is_the_gates_own_clause(self):
        tally = self._tally(2, measured=600.0)
        clause = coverage.branch_rounds_clause(tally)
        assert coverage._format_branch_spend(tally, 2) in clause
        assert "dispatch clock" in clause

    def test_unavailable_says_so(self):
        assert coverage.branch_rounds_clause(
            {"status": "unavailable", "reason": "no merge-base to count from"}
        ) == " Round count unavailable (no merge-base to count from)."
        assert coverage.branch_rounds_clause(None) == " Round count unavailable (unknown)."

    CLAUSE = " This branch has recorded 2 review rounds — CLAUSE."

    def test_the_blocking_arm_ends_on_it(self):
        line = cc.next_action_line("rev-x", 1, 0, 0, "PRICE.", rounds_clause=self.CLAUSE)
        assert line.endswith("PRICE." + self.CLAUSE)

    def test_the_fix_tail_carries_it(self):
        line = cc.next_action_line("rev-x", 0, 2, 0, "PRICE.", rounds_clause=self.CLAUSE)
        assert line.endswith("PRICE." + self.CLAUSE)
        obs = cc.next_action_line("rev-x", 0, 0, 0, None, observations=2,
                                  rounds_clause=self.CLAUSE)
        assert obs.endswith(self.CLAUSE)

    def test_a_clean_close_does_not(self):
        line = cc.next_action_line("rev-x", 0, 0, 0, "PRICE.", rounds_clause=self.CLAUSE)
        assert line.startswith("0 blocking, 0 other findings")
        assert self.CLAUSE not in line

    def test_a_fix_that_rides_the_next_review_does_not(self):
        line = cc.next_action_line("rev-x", 0, 2, 0, "PRICE.", rides_next_review="x",
                                   rounds_clause=self.CLAUSE)
        assert line.startswith(cc._RIDES_NEXT_REVIEW_LEAD.strip()[:30])
        assert self.CLAUSE not in line

    def test_the_carried_arm_does_not(self):
        line = cc.next_action_line(
            "rev-x", 1, 0, 0, "PRICE.",
            carried=[{"review_id": "rev-p", "fid": "R-1"}], rounds_clause=self.CLAUSE,
        )
        assert line.startswith("NOT DONE.")
        assert self.CLAUSE not in line


class TestControlCheckIsPersisted:
    """#548: a control's firing persists a structured `check`, derived at
    consolidation from the title token (`lib/control_checks`), on the review
    fact, the findings cache and the `review.critic` ledger row that copies it.
    """

    TITLES = {
        "Scope-Trace: x": "scope-trace",
        "foo.py: cross-component-contract — y": "cross-component-contract",
        "rule-unenforced x": "rule-unenforced",
        "Off-by-one in the span walk": None,
    }

    def _consolidate(self, tmp_path):
        repo = tmp_path / "r"
        _init_repo(repo)
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _set_marker(repo)
        _write_manifest(repo, head, roster=["reviewer"])
        _write_partial(
            repo, "reviewer", head,
            findings=[
                {"name": t, "goal": "Nothing Is Broken", "severity": "warning",
                 "recommendation": "r"}
                for t in self.TITLES
            ],
            observations=[
                {"name": "read-cost: walks the store", "goal": "The Design Is Sound",
                 "recommendation": "r"},
                {"name": "an untokened observation", "goal": "The Design Is Sound",
                 "recommendation": "r"},
            ],
        )
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        return repo

    @staticmethod
    def _by_title(items, key):
        return {i[key]: i for i in items}

    def test_the_fact_carries_check_and_an_untokened_finding_has_no_key(self, tmp_path):
        repo = self._consolidate(tmp_path)
        [fact] = _store_facts(repo, "review")
        findings = self._by_title(fact["body"]["findings"], "title")
        assert set(findings) == set(self.TITLES)
        for title, slug in self.TITLES.items():
            if slug is None:
                assert "check" not in findings[title], "absent, never null"
            else:
                assert findings[title]["check"] == slug
        observations = self._by_title(fact["body"]["observations"], "title")
        assert observations["read-cost: walks the store"]["check"] == "read-cost"
        assert "check" not in observations["an untokened observation"]

    def test_the_cache_and_the_ledger_row_carry_it(self, tmp_path):
        repo = self._consolidate(tmp_path)
        record = json.loads((repo / FINDINGS_REL).read_text())
        rows = [json.loads(ln) for ln in (repo / LEDGER_REL).read_text().splitlines()
                if ln.strip()]
        [row] = [r for r in rows if r.get("event") == "review.critic"]
        for findings in (record["findings"], row["review"]["findings"]):
            by = self._by_title(findings, "summary")
            for title, slug in self.TITLES.items():
                if slug is None:
                    assert "check" not in by[title]
                else:
                    assert by[title]["check"] == slug
        for observations in (record["observations"], row["review"]["observations"]):
            by = self._by_title(observations, "summary")
            assert by["read-cost: walks the store"]["check"] == "read-cost"
            assert "check" not in by["an untokened observation"]


class TestIntervalExtension:
    """A chunk/final review starts at the covered frontier (#167).

    A non-blocking fix committed after a review used to leave a gap only a
    `verify-resolutions` round could close. Now the next chunk review's interval
    starts at the last reviewed tree, so one review covers the fix and the new
    work, and the edge it records composes for every gate.
    """

    WARNING = {"name": "Tighten the loop", "goal": "Nothing Is Unintended",
               "severity": "warning", "recommendation": "Tighten", "files": ["src/app.py"]}
    BLOCKING = {"name": "Broken", "goal": "Nothing Is Broken",
                "severity": "blocking", "recommendation": "Fix", "files": ["src/app.py"]}

    def _branch(self, tmp_path) -> Path:
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _commit_file(repo, ".prawduct/project-state.yaml", "project_name: t\n", "seed")
        _git(repo, "checkout", "-b", "feat/work", "--quiet")
        return repo

    def _review(self, repo, findings=None, mode="chunk") -> dict:
        begin = _run_begin(repo, "--mode", mode)
        assert begin.returncode == 0, f"stderr={begin.stderr!r}"
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        assert manifest["roster"] == ["reviewer"]
        _write_partial(repo, "reviewer", manifest["commit_reviewed"], findings=findings or [])
        done = _run_consolidate(repo)
        assert done.returncode == 0, f"stderr={done.stderr!r}"
        return {"manifest": manifest, "begin": begin}

    def _commit_all(self, repo, msg):
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", msg, "--quiet")
        return _git(repo, "rev-parse", "HEAD").stdout.strip()

    def _reviewed_fix_then_new_work(self, tmp_path, first_findings):
        repo = self._branch(tmp_path)
        (repo / "src/app.py").write_text("x = 2\n")
        self._review(repo, first_findings)
        reviewed = self._commit_all(repo, "chunk 1, reviewed")
        (repo / "src/app.py").write_text("x = 3  # the warning, fixed\n")
        fix = self._commit_all(repo, "fix the warning, unreviewed")
        (repo / "src/other.py").write_text("y = 1\n")  # the next chunk's work
        return repo, reviewed, fix

    def test_the_next_chunk_review_spans_the_unreviewed_fix(self, tmp_path):
        repo, reviewed, fix = self._reviewed_fix_then_new_work(tmp_path, [self.WARNING])
        second = self._review(repo)
        manifest = second["manifest"]
        reviewed_tree = _git(repo, "rev-parse", f"{reviewed}^{{tree}}").stdout.strip()
        assert manifest["base_tree"] == reviewed_tree
        assert manifest["base_commit"] == reviewed
        assert manifest["base_extended_from"] == reviewed_tree
        assert manifest["commit_reviewed"] == fix  # partials still bind to the dispatch commit
        assert sorted(manifest["files_changed"]) == ["src/app.py", "src/other.py"]
        assert "starts at" in second["begin"].stderr and "last reviewed state" in second["begin"].stderr
        assert _store_facts(repo, "review")[-1]["body"]["base_extended_from"] == reviewed_tree

        # Every gate sees the span as covered, with no verify-resolutions round.
        self._commit_all(repo, "chunk 2, reviewed with the fix")
        assert gates.branch_coverage_verdict(repo)["status"] == "covered"
        assert gates.session_review_verdict(repo)["status"] == "covered"

    def test_an_unresolved_blocker_keeps_the_head_anchored_interval(self, tmp_path):
        # Blockers clear through verify-resolutions, which alone records
        # resolution facts; extending over them would review past a blocker.
        repo, _reviewed, fix = self._reviewed_fix_then_new_work(tmp_path, [self.BLOCKING])
        begin = _run_begin(repo, "--mode", "chunk")
        assert begin.returncode == 0, f"stderr={begin.stderr!r}"
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        assert manifest["base_tree"] == _git(repo, "rev-parse", f"{fix}^{{tree}}").stdout.strip()
        assert manifest["base_extended_from"] is None
        assert "last reviewed state" not in begin.stderr

    def test_no_unreviewed_commit_keeps_the_head_anchored_interval(self, tmp_path):
        repo = self._branch(tmp_path)
        (repo / "src/app.py").write_text("x = 2\n")
        self._review(repo)
        head = self._commit_all(repo, "chunk 1, reviewed")
        (repo / "src/other.py").write_text("y = 1\n")
        manifest = self._review(repo)["manifest"]
        assert manifest["base_tree"] == _git(repo, "rev-parse", f"{head}^{{tree}}").stdout.strip()
        assert manifest["base_extended_from"] is None

    def test_final_extends_as_chunk_does(self, tmp_path):
        repo, reviewed, _fix = self._reviewed_fix_then_new_work(tmp_path, [self.WARNING])
        manifest = self._review(repo, mode="final")["manifest"]
        assert manifest["base_commit"] == reviewed

    def test_commit_pricing_sees_the_extended_review(self, tmp_path):
        """`cost-of-commit` composes from HEAD, which the extended edge skips;
        the merge-base span is what the PR gate will ask after the commit."""
        repo, _reviewed, _fix = self._reviewed_fix_then_new_work(tmp_path, [self.WARNING])
        self._review(repo)
        assert gates.commit_coverage(repo)["status"] == "covered"

    @pytest.mark.parametrize("marker", ["session-started-after-the-fix", "no-marker"])
    def test_the_session_gate_sees_the_extended_review(self, tmp_path, marker):
        """The session gate composes from the session's base tree — here the
        unreviewed fix, committed in an earlier session — or, with no marker,
        from HEAD's tree, which is the same tree. The extended edge passes
        through neither, so only the merge-base span can see it."""
        repo, _reviewed, fix = self._reviewed_fix_then_new_work(tmp_path, [self.WARNING])
        self._review(repo)
        marker_path = repo / ".prawduct" / ".session-base-tree"
        if marker == "no-marker":
            marker_path.unlink(missing_ok=True)
        else:
            marker_path.write_text(_git(repo, "rev-parse", f"{fix}^{{tree}}").stdout.strip())
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "covered", verdict

    def test_no_review_yet_keeps_the_head_anchored_interval(self, tmp_path):
        """With nothing reviewed on the branch, only free edges reach any tree,
        and extending there would make the first inner-stage review a review of
        everything the branch committed — the boundary `cumulative`'s span."""
        repo = self._branch(tmp_path)
        (repo / "src/app.py").write_text("x = 2\n")
        head = self._commit_all(repo, "committed before any review")
        (repo / "src/other.py").write_text("y = 1\n")
        manifest = self._review(repo)["manifest"]
        assert manifest["base_commit"] == head
        assert manifest["base_extended_from"] is None

    def test_a_tree_reached_only_by_free_edges_is_not_a_frontier(self, tmp_path):
        """A committed plan composes from the merge-base by a free edge, with no
        review on the path. Treating it as reviewed would extend the first review
        over the unreviewed code committed after it."""
        repo = self._branch(tmp_path)
        (repo / ".prawduct" / "artifacts").mkdir(parents=True)
        (repo / ".prawduct" / "artifacts" / "build-plan-x.md").write_text("# Plan\n")
        self._commit_all(repo, "the plan")
        (repo / "src/app.py").write_text("x = 2\n")
        head = self._commit_all(repo, "code committed before any review")
        (repo / "src/other.py").write_text("y = 1\n")
        manifest = self._review(repo)["manifest"]
        assert manifest["base_commit"] == head
        assert manifest["base_extended_from"] is None

    def test_a_base_sync_does_not_extend_to_the_whole_branch(self, tmp_path):
        """After merging a judgeable base advance, the merge-base is the new base
        tip and no pre-sync review composes from it, so nothing is a frontier and
        the interval stays at HEAD — never a whole-branch review."""
        repo, _reviewed, _fix = self._reviewed_fix_then_new_work(tmp_path, [self.WARNING])
        # The next chunk's work is an untracked file, which checkout and merge carry.
        _git(repo, "checkout", "main", "--quiet")
        _commit_file(repo, "src/base.py", "b = 1\n", "base advances")
        _git(repo, "checkout", "feat/work", "--quiet")
        _git(repo, "merge", "--no-ff", "--quiet", "-m", "sync base", "main")
        sync = _git(repo, "rev-parse", "HEAD").stdout.strip()
        manifest = self._review(repo)["manifest"]
        assert manifest["base_commit"] == sync
        assert manifest["base_extended_from"] is None

    def test_the_walk_limit_is_exact(self, tmp_path, monkeypatch):
        repo, reviewed, _fix = self._reviewed_fix_then_new_work(tmp_path, [self.WARNING])
        # HEAD..merge-base holds exactly two commits: the reviewed one and the fix.
        monkeypatch.setattr(gates, "FRONTIER_WALK_LIMIT", 2)
        assert gates.covered_frontier(repo)["commit"] == reviewed
        monkeypatch.setattr(gates, "FRONTIER_WALK_LIMIT", 1)
        assert gates.covered_frontier(repo) is None

    def test_an_unreadable_base_or_store_means_no_extension_and_says_so(self, tmp_path, monkeypatch):
        repo, reviewed, _fix = self._reviewed_fix_then_new_work(tmp_path, [self.WARNING])
        why: list[str] = []
        assert gates.covered_frontier(repo, why)["commit"] == reviewed  # the control
        assert why == []
        with monkeypatch.context() as m:
            m.setattr(coverage, "resolve_merge_base_tree",
                      lambda _p: {"status": "error", "step": "merge-base", "reason": "x"})
            assert gates.covered_frontier(repo, why) is None
        assert why and "merge-base could not be resolved" in why[-1]
        with monkeypatch.context() as m:
            m.setattr(evidence, "read_facts", lambda _p: {"status": "error", "reason": "x", "facts": []})
            assert gates.covered_frontier(repo, why) is None
        assert "evidence store could not be read" in why[-1]

    def test_a_frontier_that_could_not_be_looked_for_is_named_at_dispatch(self, tmp_path, monkeypatch):
        repo, _reviewed, _fix = self._reviewed_fix_then_new_work(tmp_path, [self.WARNING])
        monkeypatch.setattr(gates, "FRONTIER_WALK_LIMIT", 1)
        # critic-begin runs in a subprocess, so drive begin_review in-process.
        result = cc.begin_review(repo, "chunk")
        assert result["status"] == "ok", result
        assert any("the review interval was not extended" in n and "walk's bound" in n
                   for n in result["notes"]), result["notes"]

    def test_a_non_judgeable_commit_does_not_extend(self, tmp_path):
        # A plan committed on the branch is a free edge, so HEAD is already
        # covered and the interval stays at HEAD — the ordinary first review.
        repo = self._branch(tmp_path)
        (repo / ".prawduct" / "artifacts").mkdir(parents=True)
        (repo / ".prawduct" / "artifacts" / "build-plan-x.md").write_text("# Plan\n")
        head = self._commit_all(repo, "the plan")
        (repo / "src/other.py").write_text("y = 1\n")
        manifest = self._review(repo)["manifest"]
        assert manifest["base_commit"] == head
        assert manifest["base_extended_from"] is None

    def test_the_no_marker_gate_reports_a_merge_base_blocker(self, tmp_path):
        """With no marker the gate starts from HEAD's tree. When that span is
        uncovered but the merge-base span composes through a review that still
        carries a blocker, the gate reports the blocker (the finding to fix),
        not a bare `uncovered` (a review to run)."""
        repo = self._branch(tmp_path)
        mb_tree = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        (repo / "src/app.py").write_text("x = 2\n")
        self._commit_all(repo, "an unreviewed commit")
        (repo / "src/app.py").write_text("x = 3\n")
        capture = evidence.capture_tree(repo)
        assert evidence.append_fact(repo, "review", "rev-test-mb-blocked", {
            "base_tree": mb_tree, "head_tree": capture["tree"],
            "files_changed": ["src/app.py"], "files_reviewed": ["src/app.py"],
            "findings": [{"fid": "R-1", "severity": "blocking", "title": "boom",
                          "files": ["src/app.py"]}],
            "counts": {"blocking": 1, "warning": 0, "note": 0},
            "mode": "chunk (lighter pass, not ready for push)",
        })["status"] == "appended"
        (repo / ".prawduct" / ".session-base-tree").unlink(missing_ok=True)
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "blocked", verdict
        assert verdict["base_source"] == "merge-base-fallback"


class TestOneFixOrderEverywhere:
    """Every carrier of the fix order states ONE order: verify the uncommitted
    fixes, then commit. The exception after a `cumulative` is stated only in
    `gates.FIX_ORDER_AFTER_CUMULATIVE`. Built by composition from `gates.FIX_ORDER`, and
    pinned here on the OUTPUT, because a carrier paraphrasing the order (the way
    `_IF_YOU_FIX_SOME` once said "ONE commit — and re-cover") is invisible to a
    grep for the constant."""

    @staticmethod
    def _order_violations(text: str) -> list[str]:
        text = text.replace(gates.FIX_ORDER_AFTER_CUMULATIVE, "")
        bad = []
        for sentence in re.split(r"(?<=[.!?])\s+", text):
            if "one commit" in sentence and "verify-resolutions" in sentence:
                if sentence.index("verify-resolutions") > sentence.index("one commit"):
                    bad.append(sentence.strip())
            for forbidden in ("AFTER committing", "commit, then re-run", "ONE commit — and re-cover"):
                if forbidden in sentence:
                    bad.append(sentence.strip())
            # "land" means commit in `gates.FIX_ORDER`, so a sentence using it for "be
            # in the tree before the pass" states the second, opposite order.
            if re.search(r"\bland\b[^.]*\bbefore\b[^.]*\bverify", sentence, re.IGNORECASE):
                bad.append(sentence.strip())
        return bad

    @pytest.mark.parametrize("blocking,warning,note", [(2, 5, 3), (0, 3, 0), (0, 0, 2), (0, 1, 1)])
    def test_every_rendered_next_action_states_one_order(self, blocking, warning, note):
        line = cc.next_action_line("rev-1", blocking, warning, note)
        combined = cc._BATCH_FIX_DIRECTIVE + " " + line
        assert self._order_violations(combined) == [], combined

    def test_every_carrier_composes_the_one_order(self):
        for carrier in (cc._BATCH_FIX_DIRECTIVE, cc._IF_YOU_FIX_SOME,
                        cc.next_action_line("rev-1", 2, 1, 0)):
            assert gates.FIX_ORDER in carrier, carrier

    def test_the_check_can_fail(self):
        # Positive control: the old zero-blocking wording must be caught.
        old = (" If you do choose to fix some, batch them into ONE commit — and"
               " re-cover with ONE `/prawduct:critic verify-resolutions` ONLY if that"
               " commit touched judgeable files. AFTER committing, dispatch asks.")
        assert self._order_violations(old)

    def test_the_check_catches_land_before_the_verify_pass(self):
        # Positive control for the second order stated inside one directive:
        # the tail that said code "must land BEFORE the verify pass".
        old = (" Everything else moves the tree and must land BEFORE the verify pass:"
               " code, config, data, tests.")
        assert self._order_violations(old)


# ---------------------------------------------------------------------------
# The tree a review was dispatched over must be the tree it consolidates over
# ---------------------------------------------------------------------------


def _run_consolidate_args(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return _hook_in(repo, "critic-consolidate", *args)


class TestTreeUnchangedDuringReview:
    """A reviewer's `Bash(...)` grants and Write paths are a contract, not a
    fence (`agents/critic-reviewer.md`), so consolidation is where "the review
    changed no product file" gets checked. A tree diff cannot say WHO changed a
    path — the builder may legitimately prep while a review runs — so a judgeable
    change refuses without destroying the review, and the builder's explicit
    `--tree-changed-by-builder` consolidates it with the paths on the record.
    Drift confined to non-judgeable paths consolidates unattested, recorded on
    the fact, because that prep costs no review after the review either."""

    def _dispatch(self, tmp_path) -> tuple[Path, dict]:
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _commit_file(repo, "src/other.py", "y = 1\n", "other")
        (repo / ".prawduct").mkdir()
        (repo / "src/app.py").write_text("x = 2\n")
        begin = _run_begin(repo, "--mode", "chunk", "--chosen-by", "rule-4",
                           "--scope", "demo")
        assert begin.returncode == 0, f"stderr={begin.stderr!r}"
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        return repo, manifest

    def _review(self, repo: Path, manifest: dict) -> None:
        rid = manifest["id"]
        (repo / PARTIALS_REL / f"reviewer.{rid}.started").write_text("")
        _write_partial(repo, "reviewer", manifest["commit_reviewed"])

    def test_begin_records_the_working_tree_it_dispatched_over(self, tmp_path):
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        (repo / ".prawduct").mkdir()
        (repo / "src/app.py").write_text("x = 2\n")
        before = evidence.capture_tree(repo)["tree"]
        assert _run_begin(repo, "--mode", "chunk", "--chosen-by", "rule-4").returncode == 0
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        # The working tree, not the interval's head: a cumulative review's
        # head_tree is committed HEAD, and its dirty tree must be watched too.
        assert manifest["dispatch_tree"] == before

    @pytest.mark.parametrize("path, exempt", [
        (".prawduct/.critic-active", True),
        (".prawduct/.critic-partials/reviewer.x.json", True),
        (".prawduct/.critic-review-dispatch.json", True),
        ("pkg/__pycache__/m.cpython-312.pyc", True),
        (".prawduct/project-state.yaml", False),
        ("src/.critic-active", False),
        ("src/app.py", False),
    ])
    def test_session_files_follow_gitignore_anchoring(self, path, exempt):
        assert cc._is_session_file(path, "") is exempt

    def test_a_product_file_changed_during_the_review_refuses(self, tmp_path):
        repo, manifest = self._dispatch(tmp_path)
        self._review(repo, manifest)
        (repo / "src/other.py").write_text("y = 'edited by a reviewer'\n")
        (repo / "src/new.py").write_text("z = 1\n")  # untracked counts too

        result = _run_consolidate(repo)

        assert result.returncode == 1, result.stdout
        assert "src/other.py" in result.stderr
        assert "src/new.py" in result.stderr
        assert "--tree-changed-by-builder" in result.stderr
        # Refused, not destroyed: the review is still on disk to decide about.
        assert (repo / PARTIALS_REL / "manifest.json").is_file()
        assert (repo / PARTIALS_REL / f"reviewer.{manifest['id']}.json").is_file()
        assert (repo / MARKER_REL).is_file()
        assert _store_facts(repo, "review") == []

    def test_only_the_reviewers_own_files_consolidates(self, tmp_path):
        repo, manifest = self._dispatch(tmp_path)
        self._review(repo, manifest)

        result = _run_consolidate(repo)

        assert result.returncode == 0, f"stderr={result.stderr!r}"
        fact = _store_facts(repo, "review")[0]
        assert "tree_changed_during_review" not in fact["body"]

    def test_the_data_plane_files_are_exempt_even_when_not_gitignored(self, tmp_path):
        """Product repos gitignore the partials dir, but the exemption must not
        rest on that: a repo missing the entry would otherwise refuse every
        review over the reviewer's own partial."""
        repo, manifest = self._dispatch(tmp_path)
        assert not (repo / ".gitignore").exists()
        self._review(repo, manifest)
        (repo / ".prawduct" / ".critic-partials-archive").mkdir()
        (repo / ".prawduct" / ".critic-partials-archive" / "x").write_text("")

        result = _run_consolidate(repo)

        assert result.returncode == 0, f"stderr={result.stderr!r}"

    def test_the_builder_override_consolidates_with_the_paths_on_record(self, tmp_path):
        repo, manifest = self._dispatch(tmp_path)
        self._review(repo, manifest)
        (repo / "src/other.py").write_text("y = 2\n")

        result = _run_consolidate_args(
            repo, "--tree-changed-by-builder", "drafted the change-log entry")

        assert result.returncode == 0, f"stderr={result.stderr!r}"
        fact = _store_facts(repo, "review")[0]
        assert fact["body"]["tree_changed_during_review"] == {
            "paths": ["src/other.py"],
            "reason": "drafted the change-log entry",
            "attested": True,
        }
        record = json.loads((repo / FINDINGS_REL).read_text())
        assert record["tree_changed_during_review"]["paths"] == ["src/other.py"]
        assert "src/other.py" in result.stdout

    def test_records_only_drift_consolidates_unattested_with_the_paths_on_record(self, tmp_path):
        repo, manifest = self._dispatch(tmp_path)
        self._review(repo, manifest)
        (repo / ".prawduct" / "changes").mkdir()
        (repo / ".prawduct" / "changes" / "demo.md").write_text("notes\n")
        (repo / ".prawduct" / "artifacts").mkdir()
        (repo / ".prawduct" / "artifacts" / "build-plan.md").write_text("plan\n")
        (repo / "docs").mkdir()
        (repo / "docs" / "release-notes.md").write_text("notes\n")

        result = _run_consolidate(repo)

        assert result.returncode == 0, f"stderr={result.stderr!r}"
        changed = _store_facts(repo, "review")[0]["body"]["tree_changed_during_review"]
        assert sorted(changed["paths"]) == [
            ".prawduct/artifacts/build-plan.md", ".prawduct/changes/demo.md",
            "docs/release-notes.md",
        ]
        assert changed["attested"] is False
        assert changed["reason"] == cc.RECORDS_ONLY_REASON
        assert "(recorded)" in result.stdout

    def test_mixed_drift_refuses_naming_only_the_judgeable_path_as_owed(self, tmp_path):
        repo, manifest = self._dispatch(tmp_path)
        self._review(repo, manifest)
        (repo / "src/other.py").write_text("y = 2\n")
        (repo / ".prawduct" / "changes").mkdir()
        (repo / ".prawduct" / "changes" / "demo.md").write_text("notes\n")

        result = _run_consolidate(repo)

        assert result.returncode == 1, result.stdout
        assert "consolidation: src/other.py (and, needing no attestation," in result.stderr
        assert ".prawduct/changes/demo.md)" in result.stderr
        assert _store_facts(repo, "review") == []

    def test_a_judgeable_file_renamed_into_a_free_path_needs_attestation(self, tmp_path):
        """With git's rename detection on, a move lists only its new path, so a
        reviewed code file moved under `.prawduct/` would read as records-only."""
        repo, manifest = self._dispatch(tmp_path)
        self._review(repo, manifest)
        (repo / ".prawduct" / "artifacts").mkdir()
        (repo / "src/other.py").rename(repo / ".prawduct" / "artifacts" / "other.py")

        result = _run_consolidate(repo)

        assert result.returncode == 1, result.stdout
        assert "consolidation: src/other.py" in result.stderr
        assert _store_facts(repo, "review") == []

    @pytest.mark.parametrize("path", [".claude/settings.json", ".prawduct/project-state.yaml"])
    def test_configuration_needs_attestation_though_no_review_is_owed(self, tmp_path, path):
        """Permissions, hooks and gate switches are not housekeeping: a reviewer
        re-arming its harness must not pass as records-only drift."""
        repo, manifest = self._dispatch(tmp_path)
        self._review(repo, manifest)
        (repo / path).parent.mkdir(exist_ok=True)
        (repo / path).write_text("{}\n")

        result = _run_consolidate(repo)

        assert result.returncode == 1, result.stdout
        assert path in result.stderr
        assert _store_facts(repo, "review") == []

    def test_an_unplaceable_project_needs_attestation_for_every_path(self, tmp_path, monkeypatch):
        monkeypatch.setattr(evidence, "run_git", lambda *_a, **_k: (128, "", "not a repo"))
        paths = [".prawduct/changes/a.md", "docs/x.md"]
        assert cc.drift_needing_attestation(tmp_path, paths) == paths

    def test_governance_protected_prose_still_needs_attestation(self, tmp_path):
        """A `.md` is free only outside the protected set: fork-skill prose is
        behaviour, so the classifier, not the extension, decides."""
        repo, manifest = self._dispatch(tmp_path)
        self._review(repo, manifest)
        (repo / "skills" / "demo").mkdir(parents=True)
        (repo / "skills" / "demo" / "SKILL.md").write_text("do this\n")

        result = _run_consolidate(repo)

        assert result.returncode == 1, result.stdout
        assert "skills/demo/SKILL.md" in result.stderr

    def test_a_path_outside_a_nested_project_needs_attestation(self, tmp_path):
        """Paths arrive repo-root relative; only this project's own records are
        free, and one outside it fails closed toward attestation."""
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "proj/src/app.py", "x = 1\n", "init")
        proj = repo / "proj"
        needs = cc.drift_needing_attestation(proj, [
            ".prawduct/changes/a.md", "proj/.prawduct/changes/a.md", "proj/src/app.py",
        ])
        assert needs == [".prawduct/changes/a.md", "proj/src/app.py"]

    def test_the_override_on_an_unchanged_tree_records_nothing(self, tmp_path):
        repo, manifest = self._dispatch(tmp_path)
        self._review(repo, manifest)

        result = _run_consolidate_args(repo, "--tree-changed-by-builder", "prep")

        assert result.returncode == 0, f"stderr={result.stderr!r}"
        fact = _store_facts(repo, "review")[0]
        assert "tree_changed_during_review" not in fact["body"]

    @pytest.mark.parametrize("args", [
        ("--tree-changed-by-builder",),
        ("--tree-changed-by-builder", "   "),
        ("--bogus",),
    ])
    def test_a_malformed_argument_is_refused(self, tmp_path, args):
        repo, manifest = self._dispatch(tmp_path)
        self._review(repo, manifest)

        result = _run_consolidate_args(repo, *args)

        assert result.returncode != 0
        assert _store_facts(repo, "review") == []

    def test_a_manifest_from_before_the_field_still_consolidates(self, tmp_path):
        repo, manifest = self._dispatch(tmp_path)
        del manifest["dispatch_tree"]
        (repo / PARTIALS_REL / "manifest.json").write_text(json.dumps(manifest))
        self._review(repo, manifest)
        (repo / "src/other.py").write_text("y = 2\n")

        result = _run_consolidate(repo)

        assert result.returncode == 0, f"stderr={result.stderr!r}"

    def test_an_uncapturable_tree_refuses_rather_than_passing(self, tmp_path, monkeypatch):
        repo, manifest = self._dispatch(tmp_path)
        monkeypatch.setattr(evidence, "capture_tree",
                            lambda _d: {"status": "error", "reason": "index locked"})
        state, detail = cc.tree_changed_since_dispatch(repo, manifest)
        assert state == "unverifiable" and "index locked" in detail

    def test_an_undiffable_dispatch_tree_refuses_rather_than_passing(self, tmp_path):
        repo, manifest = self._dispatch(tmp_path)
        manifest["dispatch_tree"] = "0" * 40  # an object the store does not hold
        state, detail = cc.tree_changed_since_dispatch(repo, manifest)
        assert state == "unverifiable"

    def test_a_project_in_a_repo_subdirectory_exempts_its_own_session_files(self, tmp_path):
        """`tree_diff` paths are repo-root relative and the session-file entries
        project relative, so a nested project must anchor them at its prefix."""
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "proj/src/app.py", "x = 1\n", "init")
        proj = repo / "proj"
        (proj / ".prawduct").mkdir()
        before = evidence.capture_tree(proj)["tree"]
        (proj / ".prawduct" / ".critic-active").write_text("{}")
        (repo / ".prawduct").mkdir()
        (repo / ".prawduct" / ".critic-active").write_text("{}")  # NOT this project's
        state, detail = cc.tree_changed_since_dispatch(proj, {"dispatch_tree": before})
        assert (state, detail) == ("changed", [".prawduct/.critic-active"])

    def test_the_evidence_recorders_temp_file_is_a_session_file(self, tmp_path):
        """`test-evidence record` writes `.test-evidence.json` through a temp
        sibling (`core.TEMP_SUFFIX`) and renames it (#1202). A capture landing between the write and
        the rename must read as unchanged, or the recorder's own write refuses a
        review — which `building.md` says it never does."""
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        (repo / ".prawduct").mkdir()
        before = evidence.capture_tree(repo)["tree"]
        from lib import core

        temp = core.temp_sibling(Path(".prawduct/.test-evidence.json"))
        (repo / temp).write_text("{}\n")
        # The subject was reached: the temp file is in the captured tree, so an
        # `unchanged` below comes from the exemption, not from an untracked file
        # the capture never saw.
        assert evidence.capture_tree(repo)["tree"] != before

        state, detail = cc.tree_changed_since_dispatch(repo, {"dispatch_tree": before})

        assert (state, detail) == ("unchanged", [])


# ---------------------------------------------------------------------------
# Untracked files in a reviewed working tree (#1003)
# ---------------------------------------------------------------------------


class TestUntrackedFilesInTheReviewedTree:
    """A review that anchors on the working tree vouches for a tree built with
    `git add -A`, so it includes untracked files. Committing only the tracked
    files records a tree without them: the interval from the reviewed tree to
    that commit deletes a judgeable path, and the gate reads `uncovered`. The
    builder must hear about it while excluding the file is still free, and the
    "commit verbatim" advice has to say what verbatim includes.
    """

    NOTE = "the reviewed tree includes untracked file(s)"

    @staticmethod
    def _seed_and_fix(repo: Path) -> str:
        _init_repo(repo)
        # Session state is ignored in a real repo; without this the dispatch's
        # own manifest and marker are untracked files that move the tree.
        (repo / ".git" / "info" / "exclude").write_text(".prawduct/\n")
        head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _git(repo, "checkout", "-q", "-b", "feature/demo")
        head_tree = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        (repo / ".prawduct").mkdir(exist_ok=True)
        _seed_prior_review_with_blocker(repo, head, head_tree=head_tree, head_commit=head)
        (repo / "src/app.py").write_text("x = 2  # fixed\n")
        return head

    @staticmethod
    def _notes(stderr: str) -> "list[str]":
        return [line for line in stderr.splitlines() if "untracked file(s)" in line]

    def test_dispatch_names_an_untracked_stray_file(self, tmp_path):
        repo = tmp_path / "r"
        self._seed_and_fix(repo)
        (repo / "stray.txt").write_text("os metadata\n")
        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        notes = self._notes(result.stderr)
        assert len(notes) == 1, result.stderr
        assert "untracked file(s) stray.txt," in notes[0]
        assert "`git add -A`" in notes[0]
        assert ".git/info/exclude" in notes[0]
        assert "critic-end" in notes[0], "the re-dispatch remedy must be reachable"
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        names = _git(repo, "ls-tree", "-r", "--name-only", manifest["head_tree"]).stdout
        assert "stray.txt" in names.splitlines(), "the note must describe the reviewed tree"

    def test_no_untracked_file_means_no_note(self, tmp_path):
        repo = tmp_path / "r"
        self._seed_and_fix(repo)
        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert self._notes(result.stderr) == []

    def test_an_excluded_file_is_neither_captured_nor_named(self, tmp_path):
        repo = tmp_path / "r"
        self._seed_and_fix(repo)
        (repo / "stray.txt").write_text("os metadata\n")
        with (repo / ".git" / "info" / "exclude").open("a") as fh:
            fh.write("stray.txt\n")
        result = _run_begin(repo, "--mode", "verify-resolutions")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert self._notes(result.stderr) == []
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        names = _git(repo, "ls-tree", "-r", "--name-only", manifest["head_tree"]).stdout
        assert "stray.txt" not in names.splitlines()
        assert "src/app.py" in names.splitlines()

    def test_an_unlistable_set_says_so_rather_than_reading_as_none(
        self, tmp_path, monkeypatch
    ):
        repo = tmp_path / "r"
        self._seed_and_fix(repo)
        real = evidence.capture_tree

        def unlisted(project_dir):
            return {**real(project_dir), "untracked": None}

        monkeypatch.setattr(evidence, "capture_tree", unlisted)
        result = cc.begin_review(repo, "verify-resolutions")
        assert result["status"] == "ok", result
        assert any(
            "untracked files in the reviewed tree could not be listed" in n
            for n in result["notes"]
        ), result["notes"]

    def test_a_committed_head_anchor_names_nothing(self, tmp_path):
        """`cumulative` reviews committed HEAD, which never held the untracked
        file — a note there would describe a tree this review did not see."""
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/app.py", "x = 1\n", "init")
        _git(repo, "checkout", "-q", "-b", "feature/demo")
        (repo / ".prawduct").mkdir()
        _commit_file(repo, "src/app.py", "x = 2\n", "work")
        (repo / "stray.txt").write_text("os metadata\n")
        result = _run_begin(repo, "--mode", "cumulative")
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert self._notes(result.stderr) == []

    def test_the_close_names_the_files_verbatim_includes(self, tmp_path):
        repo = tmp_path / "r"
        head = self._seed_and_fix(repo)
        (repo / "stray.txt").write_text("os metadata\n")
        begun = _run_begin(repo, "--mode", "verify-resolutions")
        assert begun.returncode == 0, f"stderr={begun.stderr!r}"
        # A warning, so the close still carries a fix decision — the cost lead
        # leads only that arm; a zero-finding close has nothing to price.
        _write_partial(repo, "reviewer", head, resolutions=[
            {"review_id": "rev-prior-0001", "fid": "R-1", "disposition": "fixed"}
        ], findings=[{"name": "Naming", "goal": "Nothing Is Broken",
                      "severity": "warning", "recommendation": "Rename",
                      "files": ["src/app.py"]}])
        result = _run_consolidate(repo)
        assert result.returncode == 0, f"stderr={result.stderr!r}"
        assert (
            "commit this tree verbatim, including the untracked stray.txt"
            " (`git add -A`)"
        ) in result.stdout, result.stdout


class TestCostLeadNamesUntracked:
    DIRTY = {"paths": ["a.py"], "judgeable": ["a.py"], "free": []}

    def test_the_covered_arm_names_untracked_files(self):
        lead = cc.cost_lead(self.DIRTY, True, ["stray.txt"])
        assert "including the untracked stray.txt (`git add -A`)" in lead

    def test_an_empty_or_unknown_list_leaves_the_advice_unchanged(self):
        plain = cc.cost_lead(self.DIRTY, True)
        assert "commit this tree verbatim and stop" in plain
        assert cc.cost_lead(self.DIRTY, True, []) == plain
        assert cc.cost_lead(self.DIRTY, True, None) == plain

    def test_only_the_covered_arm_reads_the_list(self):
        assert cc.cost_lead(self.DIRTY, False, ["stray.txt"]) == cc.cost_lead(self.DIRTY, False)
        clean = {"paths": [], "judgeable": [], "free": []}
        assert "stray.txt" not in cc.cost_lead(clean, True, ["stray.txt"])

    def test_a_long_list_is_capped(self):
        # The module's shared path-list spelling, not a second one.
        paths = [f"f{i:02d}.bin" for i in range(13)]
        lead = cc.cost_lead(self.DIRTY, True, paths)
        assert cc.name_paths(paths) in lead
        assert "f12.bin" not in lead


class TestJudgeableUntracked:
    def test_metadata_and_prose_are_dropped(self):
        capture = {"status": "ok", "untracked": [".prawduct/x.json", "notes.md", ".DS_Store"]}
        assert cc.judgeable_untracked(capture) == [".DS_Store"]

    def test_unknown_stays_unknown(self):
        assert cc.judgeable_untracked({"status": "ok", "untracked": None}) is None
        assert cc.judgeable_untracked({"status": "error"}) is None


# ---------------------------------------------------------------------------
# ST8 (#1051): the review names its chunks — `chunks`, `chunks_proposed`, `chunk`
# ---------------------------------------------------------------------------


_ST8_PLAN = (
    "---\nartifact: build-plan\nscope: cs\nbranch: feat/cs\nbase: main\n---\n\n# Plan\n\n"
    "### Chunk 01: one\n\n- **Deliverables:** `src/one.py`\n\n"
    "### Chunk 02: two\n\n- **Deliverables:** `src/two.py`\n\n"
    "### Chunk 03: three\n\n- **Deliverables:** `src/three.py`\n"
)


def _st8_repo(tmp_path: Path, *, plan: "str | None" = _ST8_PLAN) -> Path:
    """A branch claimed by a three-chunk plan (no `## Status` block), with
    uncommitted work touching chunks 01's and 02's Deliverables — so a `chunk`
    dispatch proposes exactly 01 and 02. They are adjacent: work on 01 and 03
    with 02 open would withhold 03 (the plan-order rule,
    `test_plan_status.py::TestPlanOrder`).
    ``plan=None`` leaves the checkout unbound (no plan at all)."""
    repo = tmp_path / "r"
    _init_repo(repo)
    for name in ("one", "two", "three"):
        _commit_file(repo, f"src/{name}.py", f"{name} = 0\n", f"init {name}")
    _commit_file(repo, ".prawduct/project-state.yaml", "project_name: t\n", "state")
    if plan is not None:
        _commit_file(repo, ".prawduct/artifacts/build-plan-cs.md", plan, "plan")
    _git(repo, "checkout", "-b", "feat/cs", "--quiet")
    (repo / "src/one.py").write_text("one = 1\n")
    (repo / "src/two.py").write_text("two = 1\n")
    return repo


#: The plan with 03 dropped: 01 and 02 are every open chunk, so a whole-plan
#: dispatch proposing both leaves nothing unnamed to ask about (exit 8).
_ST8_PLAN_TWO = _ST8_PLAN.replace("\n---\n", "\ndropped:\n  - 03: cut\n---\n", 1)


def _st8_manifest(repo: Path) -> dict:
    return json.loads((repo / PARTIALS_REL / "manifest.json").read_text())


class TestTheReviewNamesItsChunks:
    """`begin_review(chunks=…)` (the `--chunks` flag's library half) — the
    manifest and the review fact carry `chunks` and `chunks_proposed`, so
    `plan_status.chunk_states` can certify every chunk one review covered.
    Neither carries the singular `chunk` any more: its one-release shim is
    retired, and its last reader, the ledger event, reads `chunks[0]`."""

    def test_a_fact_names_two_chunks_and_the_ledger_event_the_first(self, tmp_path):
        repo = _st8_repo(tmp_path)
        result = cc.begin_review(repo, "chunk", chunks=["01", "02"])
        assert result["status"] == "ok", result
        manifest = _st8_manifest(repo)
        assert manifest["chunks"] == ["01", "02"]
        assert manifest["chunks_proposed"] == ["01", "02"]
        assert "chunk" not in manifest
        _write_partial(repo, "reviewer", manifest["commit_reviewed"])
        done = _run_consolidate(repo)
        assert done.returncode == 0, done.stderr
        (fact,) = _store_facts(repo, "review")
        body = fact["body"]
        assert (body["chunks"], body["chunks_proposed"]) == (["01", "02"], ["01", "02"])
        assert "chunk" not in body
        # The ledger event keeps its `chunk` field (its own schema, read by
        # `review-stats`), now taken from the manifest's `chunks`.
        events = [json.loads(line) for line in (repo / LEDGER_REL).read_text().splitlines()]
        (event,) = [e for e in events if e.get("event") == "review.critic"]
        assert event["chunk"] == "01", event
        # And the one reader certifies both, and only both.
        from lib import plan_status

        states = plan_status.chunk_states(
            repo / ".prawduct/artifacts/build-plan-cs.md", evidence.read_facts(repo),
            repo_dir=repo,
        )
        assert {k: s.state for k, s in states.items()} == {
            "01": "done", "02": "done", "03": "open"
        }

    def test_omitted_flags_declare_the_proposal(self, tmp_path):
        """A `final` here: a `chunk` dispatch whose proposal names two chunks is
        refused (TestAChunkDispatchProposingTwoChunksIsRefused), and this test
        pins the default naming, which every whole-plan mode shares."""
        repo = _st8_repo(tmp_path, plan=_ST8_PLAN_TWO)
        result = _run_begin(repo, "--mode", "final")
        assert result.returncode == 0, result.stderr
        manifest = _st8_manifest(repo)
        assert manifest["chunks"] == manifest["chunks_proposed"] == ["01", "02"]
        assert manifest["chunks_declared"] is False
        assert "chunk" not in manifest
        assert "WARNING: declared chunk" not in result.stderr

    def test_final_proposes_the_chunks_its_interval_built_not_every_open_one(self, tmp_path):
        """#1072: a `final` once proposed every open chunk, so a mid-plan keystone
        review certified a chunk nothing in the interval touches and no commit
        names (here 03). A mode sets depth, not reach: the proposal, and so the
        fact, is what the interval built — here the uncommitted work on 01 and 02."""
        repo = _st8_repo(tmp_path)
        asked = cc.begin_review(repo, "final")  # 03 is left out, so the dispatch asks
        assert asked["kind"] == cc.CHUNKS_UNNAMED_KIND and "chunk(s) 03 unnamed" in asked["reason"]
        assert cc.begin_review(repo, "final", chunks=["01", "02"])["status"] == "ok"
        manifest = _st8_manifest(repo)
        assert manifest["chunks"] == manifest["chunks_proposed"] == ["01", "02"]

    def test_a_declared_id_is_normalized_to_the_plan(self, tmp_path):
        """`--chunks 1` against a plan printing `01`: recorded as the plan prints it."""
        repo = _st8_repo(tmp_path)
        result = _run_begin(repo, "--mode", "chunk", "--chunks", "1")
        assert result.returncode == 0, result.stderr
        manifest = _st8_manifest(repo)
        assert manifest["chunks"] == ["01"]

    def test_a_declared_chunk_outside_the_proposal_warns_and_is_recorded(self, tmp_path):
        repo = _st8_repo(tmp_path)
        result = _run_begin(repo, "--mode", "chunk", "--chunks", "03")
        assert result.returncode == 0, result.stderr
        assert "WARNING: declared chunk(s) 03 are not in the proposal" in result.stderr
        manifest = _st8_manifest(repo)
        assert manifest["chunks"] == ["03"]
        assert manifest["chunks_proposed"] == ["01", "02"]
        # Control: declaring inside the proposal says nothing.
        _abandon(repo)
        inside = _run_begin(repo, "--mode", "chunk", "--chunks", "02")
        assert inside.returncode == 0, inside.stderr
        assert "WARNING: declared chunk" not in inside.stderr

    def test_an_id_the_plan_does_not_declare_is_refused(self, tmp_path):
        repo = _st8_repo(tmp_path)
        lib = cc.begin_review(repo, "chunk", chunks=["01", "09"])
        assert lib["status"] == "error" and lib["kind"] == cc.UNKNOWN_CHUNK_KIND, lib
        assert "09" in lib["reason"] and "declares 01, 02, 03" in lib["reason"]
        cli = _run_begin(repo, "--mode", "chunk", "--chunks", "09")
        assert cli.returncode == 1, cli.stderr
        assert "chunk id(s) 09 are not chunks of" in cli.stderr
        assert not (repo / PARTIALS_REL / "manifest.json").exists()
        # Control: the same dispatch naming a real chunk is accepted.
        assert _run_begin(repo, "--mode", "chunk", "--chunks", "01").returncode == 0

    def test_a_rejected_heading_key_is_not_a_chunk_id(self, tmp_path):
        repo = _st8_repo(tmp_path, plan=_ST8_PLAN + "\n#### Chunk 4x: oops\n")
        from lib import plan_status

        states = plan_status.chunk_states(
            repo / ".prawduct/artifacts/build-plan-cs.md", {"facts": []}, repo_dir=repo
        )
        (synthetic,) = [k for k, s in states.items() if s.synthetic]
        result = cc.begin_review(repo, "chunk", chunks=[synthetic])
        assert result["status"] == "error" and result["kind"] == cc.UNKNOWN_CHUNK_KIND, result

    def test_an_unbound_checkout_names_no_chunks(self, tmp_path):
        repo = _st8_repo(tmp_path, plan=None)
        result = cc.begin_review(repo, "chunk")
        assert result["status"] == "ok", result
        manifest = _st8_manifest(repo)
        assert (manifest["chunks"], manifest["chunks_proposed"]) == ([], [])

    def test_an_unbound_checkout_drops_a_declared_chunk_and_says_so(self, tmp_path):
        repo = _st8_repo(tmp_path, plan=None)
        result = cc.begin_review(repo, "chunk", chunks=["01"])
        assert result["status"] == "ok", result
        manifest = _st8_manifest(repo)
        assert manifest["chunks"] == []
        assert any("no build plan resolves for this review" in n for n in result["notes"]), result["notes"]

    def test_the_one_element_chunk_alias_is_gone_from_the_library(self, tmp_path):
        """The library half of the retired `--chunk` flag: `begin_review` takes
        `chunks` only, so a caller still passing `chunk=` fails loudly rather
        than having its declaration silently dropped."""
        repo = _st8_repo(tmp_path)
        with pytest.raises(TypeError, match="chunk"):
            cc.begin_review(repo, "chunk", chunk="01")
        assert not (repo / PARTIALS_REL / "manifest.json").exists()


class TestTheDispatchProposalLeavesOutTheStubAndSaysWhyItNamedFewer:
    """#1075 at the dispatch: `critic-begin` hands the proposal the tree its
    diff ends at, and prints the proposal's notes."""

    _STUB = (
        "---\nschema: 1\ntype: fix\nscope: cs\ndate: 2026-10-26\ntitle: t\n---\n\n"
        "## Consumer note\n"
    )

    def _repo(self, tmp_path: Path) -> Path:
        """`plan new`'s commit on the branch — the plan and the fragment stub,
        which Chunk 04 lists — then Chunk 01's commit. A clean tree with no
        review behind it starts a `chunk` interval at the merge-base, so the
        stub is in it (#733's Chunk 01 review)."""
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, "src/one.py", "one = 0\n", "init")
        _commit_file(repo, ".prawduct/project-state.yaml", "project_name: t\n", "state")
        _git(repo, "checkout", "-b", "feat/cs", "--quiet")
        (repo / ".prawduct/changes").mkdir(parents=True)
        (repo / ".prawduct/changes/cs.md").write_text(self._STUB)
        _git(repo, "add", ".prawduct/changes/cs.md")
        _commit_file(repo, ".prawduct/artifacts/build-plan-cs.md", _ST8_PLAN + (
            "\n### Chunk 04: record\n\n- **Deliverables:** `.prawduct/changes/cs.md`\n"
        ), "docs(cs): build plan")
        _commit_file(repo, "src/one.py", "one = 1\n", "feat(cs): Chunk 01 — one")
        assert not _git(repo, "status", "--porcelain").stdout.strip()
        return repo

    def test_a_chunk_01_review_over_the_plan_commit_does_not_propose_the_change_record(self, tmp_path):
        repo = self._repo(tmp_path)
        result = _run_begin(repo, "--mode", "chunk")
        assert result.returncode == 0, result.stderr
        manifest = _st8_manifest(repo)
        assert ".prawduct/changes/cs.md" in manifest["files_changed"]  # the stub IS in the interval
        assert manifest["chunks"] == manifest["chunks_proposed"] == ["01"]

    def test_the_fragment_is_read_at_the_tree_the_diff_ends_at(self, tmp_path):
        """The dispatch's snapshot, never whatever the working tree holds by the
        time the proposal reads it."""
        repo = self._repo(tmp_path)
        stub_tree = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        (repo / ".prawduct/changes/cs.md").write_text(
            self._STUB.replace("---\n\n", "---\nWhat changed.\n", 1)
        )
        plan = repo / ".prawduct/artifacts/build-plan-cs.md"
        files = [".prawduct/changes/cs.md"]
        read = lambda: evidence.read_facts(repo)  # noqa: E731
        at_tree = cc._proposed_chunks(repo, plan, read, files, "chunk", None, None, stub_tree)
        assert at_tree == ([], ())
        # Control: with no tree, the working tree's written fragment is read.
        # 01 to 03 are open, so the plan-order rule withholds 04 rather than
        # proposing it (`test_plan_status.py::TestPlanOrder`); the withheld
        # note is what shows the fragment was read as work, since an unread one
        # touches nothing and says nothing.
        chunks, notes = cc._proposed_chunks(repo, plan, read, files, "chunk")
        assert chunks == []
        (note,) = notes
        assert note.startswith("chunk 04 not proposed") and "`.prawduct/changes/cs.md`" in note

    def test_a_whole_plan_proposal_git_cannot_walk_says_so_in_the_dispatch_notes(
        self, tmp_path, monkeypatch
    ):
        """When the subject walk cannot run, a chunk named only by its subject is
        not proposed, and the dispatch's notes (which `critic-begin` prints) say
        why. Control: the walk running names 02 from its subject, silently."""
        from lib import plan_status

        repo = self._repo(tmp_path)
        _commit_file(repo, "notes.txt", "x\n", "docs(cs): the docs (Chunk 02)")
        named = cc.begin_review(repo, "cumulative", force=True, chunks=["01", "02"])
        assert named["manifest"]["chunks_proposed"] == ["01", "02"]
        _abandon(repo)
        monkeypatch.setattr(plan_status, "_walk_branch", lambda *a, **k: "`git log` failed (boom)")
        result = cc.begin_review(repo, "cumulative", force=True, chunks=["01"])
        assert result["status"] == "ok", result
        assert result["manifest"]["chunks_proposed"] == ["01"]  # the diff's answer alone
        assert (
            "no chunk named only by a commit subject is proposed: `git log` failed (boom)"
            in result["notes"]
        ), result["notes"]


class TestRecordLintGradesTheChunksTheFactNames:
    """Record-lint runs AFTER the chunk set is resolved, so the deliverables it
    grades are the chunks the review fact will certify — every one of them, not
    the plan's first open chunk."""

    def _repo_touching_one_and_two(self, tmp_path: Path) -> Path:
        # Two adjacent open chunks, so neither is withheld by plan order.
        return _st8_repo(tmp_path, plan=_ST8_PLAN_TWO)

    def test_no_declared_chunks_grades_the_whole_proposal(self, tmp_path):
        repo = self._repo_touching_one_and_two(tmp_path)
        # `final`: a `chunk` dispatch proposing two chunks is refused (exit 8).
        result = _run_begin(repo, "--mode", "final")
        assert result.returncode == 0, result.stderr
        manifest = _st8_manifest(repo)
        assert manifest["chunks"] == ["01", "02"]
        lint = manifest["record_lint"]
        assert lint["chunks_graded"] == ["01", "02"], lint
        assert lint["chunk_graded"] == "01"
        assert "record-lint graded chunk 01, 02 of" in result.stdout

    def test_an_explicit_chunk_grades_that_chunk(self, tmp_path):
        repo = self._repo_touching_one_and_two(tmp_path)
        result = _run_begin(repo, "--mode", "chunk", "--chunks", "02")
        assert result.returncode == 0, result.stderr
        lint = _st8_manifest(repo)["record_lint"]
        assert (lint["chunks_graded"], lint["chunk_graded"]) == (["02"], "02"), lint


class TestAVerifyPassProposesTheChunksItVerifies:
    """`verify-resolutions` resolves findings of the review it is anchored to,
    so its proposal is that review's chunks, inherited along its chain — a
    verify naming the same set is silent; one naming a new chunk still warns."""

    _WARN = {"name": "Tighten", "goal": "Nothing Is Unintended", "severity": "warning",
             "recommendation": "Tighten", "files": ["src/one.py"]}

    def _reviewed(self, tmp_path: Path) -> Path:
        repo = _st8_repo(tmp_path)
        assert cc.begin_review(repo, "chunk", chunks=["01", "03"])["status"] == "ok"
        manifest = _st8_manifest(repo)
        _write_partial(repo, "reviewer", manifest["commit_reviewed"], findings=[self._WARN])
        done = _run_consolidate(repo)
        assert done.returncode == 0, done.stderr
        (repo / "src/one.py").write_text("one = 2  # the warning, fixed\n")
        return repo

    def test_omitted_flags_inherit_the_verified_reviews_chunks(self, tmp_path):
        repo = self._reviewed(tmp_path)
        result = cc.begin_review(repo, "verify-resolutions")
        assert result["status"] == "ok", result
        manifest = _st8_manifest(repo)
        assert manifest["chunks"] == manifest["chunks_proposed"] == ["01", "03"]
        assert not any(n.startswith("WARNING: declared chunk") for n in result["notes"])

    def test_naming_the_same_set_is_silent(self, tmp_path):
        repo = self._reviewed(tmp_path)
        result = cc.begin_review(repo, "verify-resolutions", chunks=["03", "1"])
        assert result["status"] == "ok", result
        assert _st8_manifest(repo)["chunks"] == ["01", "03"]
        assert not any(n.startswith("WARNING: declared chunk") for n in result["notes"]), result["notes"]

    def test_naming_a_new_chunk_still_warns(self, tmp_path):
        repo = self._reviewed(tmp_path)
        result = cc.begin_review(repo, "verify-resolutions", chunks=["02"])
        assert result["status"] == "ok", result
        assert any(
            n.startswith("WARNING: declared chunk(s) 02 are not in the proposal") and "(01, 03)" in n
            for n in result["notes"]
        ), result["notes"]


class TestAChunkDispatchProposingTwoChunksIsRefused:
    """#1141-R1, design D3. A `chunk` review is one chunk's review, and the
    plan-order rule cannot tell adjacent chunks apart: building 01, a diff that
    also touches 02's path proposes both. With `--chunks` omitted the dispatch
    refuses with exit 8, before the manifest, the marker or the archive of
    leftovers is written, and names both re-runs. Whole-plan modes name several
    chunks by design and do not refuse for that; what they ask about is an open
    chunk left unnamed (`test_chunks_named_at_boundary.py`)."""

    def test_the_adjacency_shape_exits_8_and_writes_nothing_but_the_refusal_fact(self, tmp_path):
        repo = _st8_repo(tmp_path)
        # A leftover partial a dispatch would archive: it must still be in
        # place after the refusal, which shows the refusal precedes the sweep.
        leftover = repo / PARTIALS_REL / "reviewer-old.json"
        leftover.parent.mkdir(parents=True, exist_ok=True)
        leftover.write_text("{}\n")
        result = _run_begin(repo, "--mode", "chunk")
        assert result.returncode == 8, (result.stdout, result.stderr)
        assert "chunk review refused" in result.stdout
        assert "chunk 01: `src/one.py`" in result.stdout
        assert "chunk 02: `src/two.py`" in result.stdout
        # One re-run line per proposed chunk, not the earliest labelled "the
        # chunk you built" (R-3 of the Chunk 07 review): the refusal exists for
        # the builder who built the later one and touched the earlier one's
        # path in passing, and the earliest is the unbuilt chunk then.
        lines = result.stdout.splitlines()
        assert "    `--chunks 01`" in lines and "    `--chunks 02`" in lines, result.stdout
        assert "for the chunk you built" not in result.stdout
        assert "`--chunks 01,02`" in result.stdout
        assert not (repo / PARTIALS_REL / "manifest.json").exists()
        assert not (repo / MARKER_REL).exists()
        assert leftover.read_text() == "{}\n"
        assert not (repo / ".prawduct/.critic-partials-archive").exists()
        (refusal,) = _store_facts(repo, "guard-refusal")
        body = refusal["body"]
        assert body["guard"] == "critic-dispatch-chunks-ambiguous"
        assert (body["reason"], body["chunks_proposed"]) == ("chunks-ambiguous", ["01", "02"])

    def test_naming_the_chunk_or_a_whole_plan_mode_dispatches(self, tmp_path):
        repo = _st8_repo(tmp_path, plan=_ST8_PLAN_TWO)
        leftover = repo / PARTIALS_REL / "reviewer-old.json"
        leftover.parent.mkdir(parents=True, exist_ok=True)
        leftover.write_text("{}\n")
        named = _run_begin(repo, "--mode", "chunk", "--chunks", "01")
        assert named.returncode == 0, named.stderr
        assert _st8_manifest(repo)["chunks"] == ["01"]
        assert not leftover.exists()  # control: a dispatch that goes ahead sweeps it
        _abandon(repo)
        final = _run_begin(repo, "--mode", "final")
        assert final.returncode == 0, final.stderr
        assert _st8_manifest(repo)["chunks"] == ["01", "02"]
        assert _store_facts(repo, "guard-refusal") == []

    def test_a_chunk_withheld_by_plan_order_is_not_counted(self, tmp_path):
        """Work on 01 and on 03 with 02 open proposes 01 alone (03 is
        withheld), so the dispatch is one chunk's and goes ahead. Counting the
        touched chunks before plan order would refuse it."""
        repo = _st8_repo(tmp_path)
        (repo / "src/two.py").write_text("two = 0\n")  # back to committed
        (repo / "src/three.py").write_text("three = 1\n")
        result = _run_begin(repo, "--mode", "chunk")
        assert result.returncode == 0, (result.stdout, result.stderr)
        manifest = _st8_manifest(repo)
        assert (manifest["chunks"], manifest["chunks_proposed"]) == (["01"], ["01"])
        assert "chunk 03 not proposed" in result.stderr


class TestTheFactRecordsHowEachChunkWasNamed:
    """#1141-R4, design D5. Whether `--chunks` was passed, and per proposed
    chunk the paths or commits that named it, so `plan status` can say how a
    `done` row became done. Recorded at dispatch, because the route costs a git
    walk to recompute; never read for state."""

    def test_declared_and_evidence_reach_the_fact(self, tmp_path):
        repo = _st8_repo(tmp_path)
        _git(repo, "commit", "-qam", "feat(cs): one and two")  # path-named: no chunk in the subject
        _commit_file(repo, "notes.txt", "x\n", "docs(cs): three's notes (Chunk 03)")
        sha = _git(repo, "rev-parse", "HEAD").stdout.strip()
        assert cc.begin_review(repo, "cumulative", force=True)["status"] == "ok"
        manifest = _st8_manifest(repo)
        assert manifest["chunks_declared"] is False
        assert manifest["chunks_evidence"]["01"] == {
            "paths": ["src/one.py"], "paths_more": 0, "commits": [],
        }
        assert manifest["chunks_evidence"]["03"] == {"paths": [], "paths_more": 0, "commits": [sha[:12]]}
        _write_partial(repo, "reviewer", manifest["commit_reviewed"])
        assert _run_consolidate(repo).returncode == 0
        (fact,) = _store_facts(repo, "review")
        assert fact["body"]["chunks_declared"] is False
        assert fact["body"]["chunks_evidence"] == manifest["chunks_evidence"]

    def test_a_span_ahead_of_an_open_chunk_is_flagged_as_expected(self, tmp_path):
        """#1198-R5, design D6: a delegate's scoped `(Chunk 03)` commit, which a
        clean cumulative spans while 02 is open, is done by span and flagged
        ahead of 02, worded as expected out of order. The chunk the builder
        named is in order and carries its route."""
        from lib import plan_status

        repo = _st8_repo(tmp_path)
        (repo / "src/two.py").write_text("two = 0\n")  # 02 stays unbuilt
        (repo / "src/three.py").write_text("three = 1\n")
        _git(repo, "commit", "-qam", "feat(cs): one, and three by its delegate (Chunk 03)")
        assert cc.begin_review(repo, "cumulative", chunks=["01"], force=True)["status"] == "ok"
        _write_partial(repo, "reviewer", _st8_manifest(repo)["commit_reviewed"])
        assert _run_consolidate(repo).returncode == 0
        states = plan_status.chunk_states(
            repo / ".prawduct/artifacts/build-plan-cs.md", evidence.read_facts(repo), repo_dir=repo,
        )
        assert (states["01"].state, states["01"].reason, states["01"].ahead_of) == (
            "done", "named by --chunks (in the proposal)", None,
        )
        assert (states["03"].state, states["03"].route, states["03"].ahead_of) == ("done", "span", "02")
        assert plan_status.ahead_of_line("03", states["03"]).startswith(
            "done ahead of open chunk 02 (by span) — expected when chunks are built out of order"
        )

    def test_retract_all_withdraws_every_naming_fact_and_the_span_it_uncovers(self, tmp_path):
        """#1198-R7 and A3, design D7. Two naming facts and a span all certify
        03. `--all` withdraws all three, one pair each, the span last (it
        surfaces only once the naming facts are withdrawn), and 03 ends open.
        Mutant M8 (stop after the naming facts) leaves the span certifying."""
        from lib import plan_status

        repo = _st8_repo(tmp_path)
        (repo / "src/two.py").write_text("two = 0\n")
        (repo / "src/three.py").write_text("three = 1\n")
        _git(repo, "commit", "-qam", "feat(cs): one, and three by its delegate (Chunk 03)")
        assert cc.begin_review(repo, "cumulative", chunks=["01"], force=True)["status"] == "ok"
        _write_partial(repo, "reviewer", _st8_manifest(repo)["commit_reviewed"])
        assert _run_consolidate(repo).returncode == 0
        (span_fact,) = _store_facts(repo, "review")
        head = _git(repo, "rev-parse", "HEAD").stdout.strip()
        for fid in ("rev-name-a", "rev-name-b"):
            body = {"scope": "cs", "mode": "final", "chunks": ["03"], "chunks_proposed": ["03"],
                    "head_commit": head, "dispatch_commit": head, "findings": [],
                    "counts": {"blocking": 0, "warning": 0, "note": 0}}
            assert evidence.append_fact(repo, "review", fid, body)["status"] == "appended"
        plan = repo / ".prawduct/artifacts/build-plan-cs.md"
        assert plan_status.chunk_states(plan, evidence.read_facts(repo), repo_dir=repo)["03"].state == "done"

        proc = run_hook(
            "plan",
            "retract",
            "03",
            "--all",
            "--reason",
            "never built",
            cwd=str(repo),
            env={**_git_env(repo), "CLAUDE_PLUGIN_ROOT": str(ROOT)},
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        import re

        withdrawn = re.findall(r"retracted (\S+)'s certification of chunk 03", proc.stdout)
        assert withdrawn == ["rev-name-a", "rev-name-b", span_fact["id"]], proc.stdout
        assert "chunk 03 now reads: open" in proc.stdout
        retracted = _store_facts(repo, plan_status.RETRACTED_KIND)
        assert [f["body"]["fact_id"] for f in retracted] == ["rev-name-a", "rev-name-b", span_fact["id"]]
        assert plan_status.chunk_states(plan, evidence.read_facts(repo), repo_dir=repo)["03"].state == "open"

    def test_a_subject_named_chunk_reads_as_the_builders_words(self, tmp_path):
        """R-1 of the Chunk 07 review, at the layer it was reported: a real
        boundary `cumulative` that names 03 by its scoped subject while 02 is
        open. Its route was `proposal`, so the flag used the unexpected
        wording and the Stop-path deferral questioned it."""
        from lib import plan_status

        repo = _st8_repo(tmp_path)
        (repo / "src/two.py").write_text("two = 0\n")  # 02 stays unbuilt
        _git(repo, "commit", "-qam", "feat(cs): one")
        _commit_file(repo, "notes.txt", "x\n", "docs(cs): three, by its delegate (Chunk 03)")
        # 02 is open before 03, so today's dispatch asks. The fact under test is
        # one recorded without an answer, as every store from before the ask
        # holds: the builder's answer is taken off the manifest again.
        assert cc.begin_review(repo, "cumulative", force=True, chunks=["01", "03"])["status"] == "ok"
        undeclared = {**_st8_manifest(repo), "chunks_declared": False}
        (repo / PARTIALS_REL / "manifest.json").write_text(json.dumps(undeclared))
        _write_partial(repo, "reviewer", _st8_manifest(repo)["commit_reviewed"])
        assert _run_consolidate(repo).returncode == 0
        states = plan_status.chunk_states(
            repo / ".prawduct/artifacts/build-plan-cs.md", evidence.read_facts(repo), repo_dir=repo,
        )
        assert (states["03"].state, states["03"].route, states["03"].ahead_of) == (
            "done", "subject", "02",
        )
        assert states["03"].named_by_builder
        assert states["01"].route == "proposal" and not states["01"].named_by_builder
        assert plan_status.ahead_of_line("03", states["03"]).startswith(
            "done ahead of open chunk 02 (by its scoped subject) — expected"
        )

    def test_a_verify_pass_carries_how_its_review_named_the_chunk(self, tmp_path):
        """Native review, Chunk 07 round. A verify pass names a chunk because
        the review it verifies did, so it carries that review's
        `chunks_declared` and evidence. Without them, a chunk declared with
        `--chunks 03` read as a proposal once the pass certified it."""
        from lib import plan_status

        repo = _st8_repo(tmp_path)
        assert cc.begin_review(repo, "chunk", chunks=["03"])["status"] == "ok"
        assert _st8_manifest(repo)["chunks_declared"] is True
        warn = {"name": "Tighten", "goal": "Nothing Is Unintended", "severity": "warning",
                "recommendation": "Tighten", "files": ["src/one.py"]}
        _write_partial(repo, "reviewer", _st8_manifest(repo)["commit_reviewed"], findings=[warn])
        assert _run_consolidate(repo).returncode == 0

        (repo / "src/one.py").write_text("one = 2  # the warning, fixed\n")
        assert cc.begin_review(repo, "verify-resolutions")["status"] == "ok"
        manifest = _st8_manifest(repo)
        assert manifest["chunks"] == ["03"] and manifest["chunks_declared"] is True, manifest
        _write_partial(repo, "reviewer", manifest["commit_reviewed"])
        assert _run_consolidate(repo).returncode == 0
        verify_fact = _store_facts(repo, "review")[-1]
        assert verify_fact["body"]["chunks_declared"] is True
        kind, _text = plan_status._route(verify_fact["body"], "03", {})
        assert kind == "declared"

    def test_a_verify_pass_over_a_path_proposal_stays_a_proposal(self, tmp_path):
        """The control: inherited, not invented. A verified review the code
        named passes on `False` and its path evidence."""
        repo = _st8_repo(tmp_path, plan=_ST8_PLAN_TWO)
        _git(repo, "commit", "-qam", "feat(cs): one and two")
        assert cc.begin_review(repo, "cumulative", force=True)["status"] == "ok"
        warn = {"name": "Tighten", "goal": "Nothing Is Unintended", "severity": "warning",
                "recommendation": "Tighten", "files": ["src/one.py"]}
        _write_partial(repo, "reviewer", _st8_manifest(repo)["commit_reviewed"], findings=[warn])
        assert _run_consolidate(repo).returncode == 0
        (repo / "src/one.py").write_text("one = 2  # the warning, fixed\n")
        assert cc.begin_review(repo, "verify-resolutions")["status"] == "ok"
        manifest = _st8_manifest(repo)
        assert manifest["chunks_declared"] is False
        assert manifest["chunks_evidence"]["01"]["paths"] == ["src/one.py"]

    def test_a_declared_set_is_recorded_as_declared(self, tmp_path):
        repo = _st8_repo(tmp_path)
        assert cc.begin_review(repo, "chunk", chunks=["01"])["status"] == "ok"
        assert _st8_manifest(repo)["chunks_declared"] is True

    def test_the_validator_types_both_fields(self):
        ok_entry = {"paths": ["a.py"], "paths_more": 0, "commits": []}
        assert cc.validate_manifest(
            _manifest_dict(chunks_declared=True, chunks_evidence={"01": ok_entry})
        )[0]
        bad, why = cc.validate_manifest(_manifest_dict(chunks_declared="yes"))
        assert not bad and "'chunks_declared'" in why
        bad, why = cc.validate_manifest(_manifest_dict(chunks_evidence=["01"]))
        assert not bad and "'chunks_evidence'" in why
        bad, why = cc.validate_manifest(
            _manifest_dict(chunks_evidence={"01": {**ok_entry, "paths_more": -1}})
        )
        assert not bad and "'chunks_evidence'" in why

    def test_a_manifest_without_the_fields_writes_neither(self):
        """A fact from an older manifest renders "route not recorded"; copying
        a default would claim a route nobody observed."""
        body = cc.build_fact_body(_manifest_dict(chunks=["01"]), [_partial("reviewer", "abc123")])
        assert "chunks_declared" not in body and "chunks_evidence" not in body


class TestPartOneOfAPlanLeavesItsLaterChunksOpen:
    """#1198 (A2, R3). A six-chunk plan ships 01 to 04 as part one; part one
    also writes `docs/guide.md`, which only the cumulative-final 06 lists. Its
    boundary `cumulative` names 01 to 04 and withholds 06 while 05 is open, and
    a `verify-resolutions` over that review inherits the narrowed set rather
    than naming 06 again. 05 and 06 stay open for part two."""

    _PLAN = (
        "---\nartifact: build-plan\nscope: cs\nbranch: feat/cs\nbase: main\n---\n\n# Plan\n\n"
        + "".join(
            f"### Chunk 0{n}: c{n}\n\n- **Deliverables:** `src/c{n}.py`\n\n" for n in range(1, 6)
        )
        + "### Chunk 06: the docs\n\n- **Type:** cumulative-final\n- **Deliverables:** `docs/guide.md`\n"
    )
    _WARN = {"name": "Tighten", "goal": "Nothing Is Unintended", "severity": "warning",
             "recommendation": "Tighten", "files": ["src/c1.py"]}

    def test_the_boundary_review_and_its_verify_pass_leave_05_and_06_open(self, tmp_path):
        from lib import plan_status

        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, ".prawduct/project-state.yaml", "project_name: t\n", "state")
        _commit_file(repo, ".prawduct/artifacts/build-plan-cs.md", self._PLAN, "plan")
        _git(repo, "checkout", "-b", "feat/cs", "--quiet")
        for n in range(1, 5):
            _commit_file(repo, f"src/c{n}.py", "x = 1\n", f"feat(cs): c{n} (Chunk 0{n})")
        _commit_file(repo, "docs/guide.md", "draft\n", "docs(cs): the guide, drafted early")

        asked = cc.begin_review(repo, "cumulative", force=True)
        assert asked["kind"] == cc.CHUNKS_UNNAMED_KIND and "chunk(s) 05, 06 unnamed" in asked["reason"]
        result = cc.begin_review(repo, "cumulative", force=True, chunks=["01", "02", "03", "04"])
        assert result["status"] == "ok", result
        manifest = _st8_manifest(repo)
        assert manifest["chunks"] == manifest["chunks_proposed"] == ["01", "02", "03", "04"]
        assert any(
            n.startswith("chunk 06 not proposed") and "chunk 05" in n for n in result["notes"]
        ), result["notes"]
        _write_partial(repo, "reviewer", manifest["commit_reviewed"], findings=[self._WARN])
        assert _run_consolidate(repo).returncode == 0

        (repo / "src/c1.py").write_text("x = 2  # the warning, fixed\n")
        verify = cc.begin_review(repo, "verify-resolutions")
        assert verify["status"] == "ok", verify
        assert _st8_manifest(repo)["chunks"] == ["01", "02", "03", "04"]
        _write_partial(repo, "reviewer", _st8_manifest(repo)["commit_reviewed"])
        assert _run_consolidate(repo).returncode == 0

        states = plan_status.chunk_states(
            repo / ".prawduct/artifacts/build-plan-cs.md", evidence.read_facts(repo), repo_dir=repo,
        )
        assert {k: s.state for k, s in states.items()} == {
            "01": "done", "02": "done", "03": "done", "04": "done", "05": "open", "06": "open",
        }


class TestAPlanShippedInTwoParts:
    """#1198-A4 and owner ruling 2026-11-22 ("shipping one plan in two PRs is
    a supported shape"), the sentence `planning.md` Plan Shape carries: each
    part's boundary `cumulative` certifies what that part built; merged with a
    merge commit, part one's certifications stand, and part two's boundary
    review finishes the plan. A squash merge takes part one's reviewed commits
    out of history, and its chunks reopen."""

    _PLAN = TestPartOneOfAPlanLeavesItsLaterChunksOpen._PLAN

    def _part_one(self, tmp_path: Path) -> Path:
        repo = tmp_path / "r"
        _init_repo(repo)
        _commit_file(repo, ".prawduct/project-state.yaml", "project_name: t\n", "state")
        _commit_file(repo, ".prawduct/artifacts/build-plan-cs.md", self._PLAN, "plan")
        _git(repo, "checkout", "-b", "feat/cs", "--quiet")
        for n in range(1, 5):
            _commit_file(repo, f"src/c{n}.py", "x = 1\n", f"feat(cs): c{n} (Chunk 0{n})")
        # 05 and 06 are part two's: the dispatch asks, and the builder says so.
        assert cc.begin_review(repo, "cumulative", force=True, chunks=["01", "02", "03", "04"])["status"] == "ok"
        _write_partial(repo, "reviewer", _st8_manifest(repo)["commit_reviewed"])
        assert _run_consolidate(repo).returncode == 0
        return repo

    def _states(self, repo: Path) -> dict:
        from lib import plan_status

        plan = repo / ".prawduct/artifacts/build-plan-cs.md"
        return {k: s.state for k, s in plan_status.chunk_states(
            plan, evidence.read_facts(repo), repo_dir=repo).items()}

    def _part_two(self, repo: Path) -> None:
        _commit_file(repo, "src/c5.py", "x = 1\n", "feat(cs): c5 (Chunk 05)")
        _commit_file(repo, "docs/guide.md", "done\n", "docs(cs): the docs (Chunk 06)")
        assert cc.begin_review(repo, "cumulative", force=True)["status"] == "ok"
        _write_partial(repo, "reviewer", _st8_manifest(repo)["commit_reviewed"])
        assert _run_consolidate(repo).returncode == 0

    def test_merged_with_a_merge_commit_part_two_finishes_the_plan(self, tmp_path):
        from lib import plan_status

        repo = self._part_one(tmp_path)
        assert [self._states(repo)[c] for c in ("01", "04", "05", "06")] == ["done", "done", "open", "open"]
        _git(repo, "checkout", "main", "--quiet")
        _git(repo, "merge", "--no-ff", "-m", "Merge part one", "feat/cs", "--quiet")
        _git(repo, "checkout", "feat/cs", "--quiet")
        _git(repo, "merge", "--ff-only", "main", "--quiet")
        self._part_two(repo)
        assert set(self._states(repo).values()) == {"done"}
        plan = repo / ".prawduct/artifacts/build-plan-cs.md"
        assert plan_status.is_finished(plan, evidence.read_facts(repo), repo_dir=repo)

    def test_a_squash_merge_reopens_part_ones_chunks(self, tmp_path):
        repo = self._part_one(tmp_path)
        _git(repo, "checkout", "main", "--quiet")
        _git(repo, "merge", "--squash", "feat/cs", "--quiet")
        _git(repo, "commit", "-qm", "Squash part one")
        _git(repo, "branch", "-D", "feat/cs")
        _git(repo, "checkout", "-b", "feat/cs", "--quiet")
        states = self._states(repo)
        assert [states[c] for c in ("01", "02", "03", "04")] == ["open"] * 4


class TestManifestChunkFields:
    def test_chunks_and_proposal_are_typed_lists(self):
        ok, _ = cc.validate_manifest(_manifest_dict(chunks=["01", "03"], chunks_proposed=["01"]))
        assert ok
        bad, why = cc.validate_manifest(_manifest_dict(chunks="01"))
        assert not bad and "'chunks'" in why
        bad, why = cc.validate_manifest(_manifest_dict(chunks_proposed=[""]))
        assert not bad and "'chunks_proposed'" in why

    def test_a_manifest_with_chunks_carries_no_chunk_and_none_is_cross_checked(self):
        """Renegotiated from "`chunk` must be the first of `chunks`": the
        manifest no longer writes `chunk`, and where `chunks` is present
        nothing reads `chunk` (`plan_status.fact_chunks` prefers the list), so
        a cross-check would guard a field with no reader. A legacy `chunk`
        beside `chunks` is ignored, not refused."""
        manifest = _manifest_dict(chunks=["03", "01"])
        del manifest["chunk"]
        assert cc.validate_manifest(manifest) == (True, "")
        assert cc.validate_manifest(_manifest_dict(chunks=["03", "01"], chunk="01"))[0]
        body = cc.build_fact_body(
            _manifest_dict(chunks=["03", "01"], chunk="01"), [_partial("reviewer", "abc123")]
        )
        assert body["chunks"] == ["03", "01"] and "chunk" not in body
        # Still typed when present: a legacy manifest's bare `chunk` is read.
        assert not cc.validate_manifest(_manifest_dict(chunk=3))[0]

    def test_a_manifest_without_chunks_keeps_the_bare_chunk(self):
        """A manifest from before `chunks` existed still validates, and its fact
        carries `chunk` alone — inventing `chunks` would claim a declaration
        nobody made; `plan_status.fact_chunks` reads the bare field."""
        manifest = _manifest_dict()
        assert "chunks" not in manifest and cc.validate_manifest(manifest)[0]
        body = cc.build_fact_body(manifest, [_partial("reviewer", "abc123")])
        assert body["chunk"] == "01" and "chunks" not in body and "chunks_proposed" not in body

    def test_the_fact_body_writes_chunks_not_the_singular_chunk(self):
        manifest = _manifest_dict(chunks=["02", "03"], chunks_proposed=["03"], chunk="02")
        body = cc.build_fact_body(manifest, [_partial("reviewer", "abc123")])
        assert (body["chunks"], body["chunks_proposed"]) == (["02", "03"], ["03"])
        assert "chunk" not in body
        empty = cc.build_fact_body(
            _manifest_dict(chunks=[], chunks_proposed=[], chunk=None), [_partial("reviewer", "abc123")]
        )
        assert empty["chunks"] == [] and "chunk" not in empty
        # absence is tolerated by the one reader, and a legacy bare-`chunk` fact still reads
        from lib import plan_status
        assert plan_status.fact_chunks(body) == ["02", "03"]
        assert plan_status.fact_chunks(empty) == []
        assert plan_status.fact_chunks({"chunk": "04"}) == ["04"]


class TestBranchReviewRecordComposesThroughTheMemo:
    """The paired review of the #334 fix round: `branch_review_record` asked the
    gate's composition with no `read`, so it skipped the verdict memo and paid
    the walk cold (a minute and more on a large store) wherever it was reached:
    the SessionStart briefing, mode inference, and the cache writer. A caller
    holding the read passes it, and the composition is handed that read over
    that read's own list, the shape `coverage.open_blockers` memoizes."""

    def _verify_fact(self):
        return {
            "id": "rev-v", "kind": "review", "schema": evidence.SCHEMA_VERSION,
            "body": {"mode": cc._VERBOSE_VERIFY_RESOLUTIONS, "base_tree": "t1", "head_tree": "t2",
                     "findings": [], "counts": {}},
        }

    def _capture(self, monkeypatch):
        seen = []

        def _open_blockers(project_dir, facts, target_tree, *, resolved=None, read=None):
            seen.append((facts, read))
            return {"status": "ok", "blockers": []}

        monkeypatch.setattr(coverage, "open_blockers", _open_blockers)
        monkeypatch.setattr(cc, "fact_to_cache_record", lambda fact, **kw: {"fact_id": fact["id"]})
        return seen

    def test_a_caller_holding_the_read_composes_through_it(self, tmp_path, monkeypatch):
        seen = self._capture(monkeypatch)
        facts = [self._verify_fact()]
        read = {"status": "ok", "facts": facts}
        cc.branch_review_record(tmp_path / ".prawduct", facts[0], facts, read=read)
        assert len(seen) == 1
        got_facts, got_read = seen[0]
        assert got_read is read and got_facts is read["facts"]

    def test_without_a_read_it_composes_cold_on_this_readers_facts(self, tmp_path, monkeypatch):
        seen = self._capture(monkeypatch)
        facts = [self._verify_fact()]
        cc.branch_review_record(tmp_path / ".prawduct", facts[0], facts)
        assert len(seen) == 1 and seen[0][1] is None

    def test_a_non_verify_fact_composes_nothing(self, tmp_path, monkeypatch):
        seen = self._capture(monkeypatch)
        fact = self._verify_fact()
        fact["body"]["mode"] = "chunk"
        facts = [fact]
        cc.branch_review_record(tmp_path / ".prawduct", fact, facts, read={"facts": facts})
        assert seen == []
