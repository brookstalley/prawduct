"""Tests for the coverage algebra (kernel-evidence-store ch.02).

Pure-function coverage: facts and a diff table in, verdict out — no git, no
I/O. The load-bearing cases are the plan's acceptance bar:

* **CRT-J4PM dissolved** — a composition of chunk reviews + a cumulative +
  a later ``final`` passes the base→HEAD question with NO label consulted
  and no re-run.
* **CRT-5D8Q dissolved** — the metadata/doc-only boundary questions get one
  answer from one predicate (``is_judgeable_path``), pinned pair by pair.
* **Stricter-never-looser** — partial edges, rebase gaps, malformed bodies,
  unknown dispositions, and diff failures all weaken coverage; nothing
  strengthens it except a valid fact, a valid resolution, or a genuinely
  non-judgeable interval.
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "plugin"
sys.path.insert(0, str(ROOT))
from lib import coverage_algebra as ca  # noqa: E402


def _tree(name: str) -> str:
    """A realistic full-length tree id for a symbolic fixture name.

    Production tree ids are 40-hex git object ids and the algebra rejects
    anything else, so a corrupted or hand-edited fact cannot compose. Fixtures
    therefore have to carry the real shape; deriving each id from its readable
    name keeps them stable, distinct, and greppable back to the label.
    """
    return hashlib.sha1(name.encode()).hexdigest()


T0, T1, T2, T3, T11 = (_tree(n) for n in ("t0", "t1", "t2", "t3", "t11"))
T_REVIEWED = _tree("t-reviewed")
T_DEAD = _tree("t-dead")


def _diff(table: dict):
    """A diff_fn backed by a table; unknown pairs -> None (can't compute)."""
    return lambda a, b: table.get((a, b))


def _review(
    rid: str,
    src: str,
    dst: str,
    changed: list[str],
    reviewed: "list[str] | None" = None,
    findings: "list[dict] | None" = None,
    mode: str = "chunk",
) -> dict:
    body = {
        "base_tree": src,
        "head_tree": dst,
        "files_changed": changed,
        "files_reviewed": changed if reviewed is None else reviewed,
        "mode": mode,
        "findings": findings or [],
    }
    return {"schema": 1, "kind": "review", "id": rid, "ts": "t", "body": body}


def _resolution(rid: str, review_id: str, fid: str, disposition: str = "fixed") -> dict:
    return {
        "schema": 1,
        "kind": "resolution",
        "id": rid,
        "ts": "t",
        "body": {
            "finding": {"review_id": review_id, "fid": fid},
            "disposition": disposition,
        },
    }


BLOCKER = {"fid": "F-1", "severity": "BLOCKING", "title": "broken thing"}


# ---------------------------------------------------------------------------
# The one judgeability predicate (CRT-5D8Q)
# ---------------------------------------------------------------------------


class TestJudgeablePath:
    """One answer per path class — the boundary v2.3.3 drew three ways."""

    JUDGEABLE = [
        "lib/gates.py",
        "bin/prawduct-hook",
        "src/app.ts",
        "config.json",
        "skills/critic/SKILL.md",  # governance-protected .md IS behavior
        "methodology/building.md",
        "templates/build-plan.md",
        "CLAUDE.md",
        "AGENTS.md",  # carries the anchor every host reads; CLAUDE.md imports it
    ]
    NON_JUDGEABLE = [
        ".prawduct/backlog.md",  # metadata — the CRT-5D8Q boundary, one way
        "docs/AGENTS.md",  # a nested AGENTS.md is ordinary product doc
        ".prawduct/artifacts/build-plan-x.md",
        ".prawduct/.critic-findings.json",
        ".claude/settings.json",
        "docs/notes.md",  # unprotected prose — the doc-only allowance
        "README.md",
    ]

    def test_judgeable(self):
        for path in self.JUDGEABLE:
            assert ca.is_judgeable_path(path), path

    def test_non_judgeable(self):
        for path in self.NON_JUDGEABLE:
            assert not ca.is_judgeable_path(path), path

    def test_judgeable_files_filter(self):
        mixed = ["lib/a.py", "docs/a.md", ".prawduct/x", "CLAUDE.md"]
        assert ca.judgeable_files(mixed) == ["lib/a.py", "CLAUDE.md"]
        assert ca.judgeable_files(None) == []


class TestSuiteCoupledState:
    """COV-4H7N — "needs review" and "can flip a test red" are two questions.

    PR #125 changed only `.prawduct/*.md` plus `project-state.yaml`.
    `check-pr-doc-only` took the fast path (no Critic, no PR review, no suite)
    AND `test-status` read current, because both asked the review question of
    a change only the suite could judge. A test in `test_norm_probes`
    read the live `project-state.yaml`, so develop broke silently; `test_git_hygiene_merge` still reads it.
    """

    def test_the_repro_path_is_suite_coupled_but_not_judgeable(self):
        """Both halves matter. Judgeable would demand a reviewer for a file the
        batch-fix directive promises costs no new review between rounds; not
        suite-coupled is what let the change skip the suite."""
        path = ".prawduct/project-state.yaml"
        assert ca.is_judgeable_path(path) is False
        assert ca.affects_test_outcome(path) is True

    def test_every_judgeable_path_is_also_suite_coupled(self):
        """A strict superset — code that needs review can obviously flip a
        test, and a predicate that lost that would silence the suite question
        on exactly the paths it matters most for."""
        for path in TestJudgeablePath.JUDGEABLE:
            assert ca.affects_test_outcome(path), path

    def test_ordinary_metadata_is_still_free_of_both(self):
        """The inventory is named, not a `.prawduct/**` rule. Bookkeeping churn
        keeps costing nothing — that is the whole reason this is a list."""
        for path in (".prawduct/.critic-findings.json", ".claude/settings.json",
                     "docs/notes.md", "README.md"):
            assert ca.is_judgeable_path(path) is False, path
            assert ca.affects_test_outcome(path) is False, path

    def test_the_held_out_bookkeeping_files_are_recorded_as_a_residual(self):
        """These ARE read by repo-coupled tests and are deliberately out, on
        cost. Pinned so the exclusion stays a decision someone made rather than
        an oversight nobody noticed — flipping one is a deliberate edit here."""
        for path in (".prawduct/backlog.md", ".prawduct/change-log.md",
                     ".prawduct/learnings.md",
                     ".prawduct/artifacts/build-plan-x.md"):
            assert ca.affects_test_outcome(path) is False, path

    #: What THIS repo declares in `project-state.yaml`; passed explicitly rather
    #: than read, so the test states its own input instead of depending on the
    #: file it is meant to be independent of.
    DECLARED = ("documentation/", "plugin/")

    def test_declared_prefixes_are_suite_coupled_though_not_judgeable(self):
        """A `documentation/**.md` change really can turn this suite red.

        `TestClosingKeywordClaims` sweeps `documentation/` and
        `test_no_governance_prose_cites_a_flow_step_by_NUMBER` sweeps governance
        prose. Both predate 2026-09-08, and on that date a design doc merged
        straight to `develop` failing both — while `test-status` reported
        day-old evidence as *current*, because this predicate called the file
        untestable. The next branch to sync the base inherited the red.

        The two halves are asserted together because they must DISAGREE here:
        such a doc needs no reviewer and can still flip a test.
        """
        for path in ("documentation/issues/712-design.md",
                     "documentation/release-process.md",
                     "plugin/docs/principles.md"):
            assert ca.is_judgeable_path(path) is False, path
            assert ca.affects_test_outcome(path, self.DECLARED) is True, path

    def test_an_undeclaring_repo_is_unchanged(self):
        """The default is `()`, so a product that declares nothing behaves
        exactly as it did before the parameter existed. This is the half that
        makes the knob shippable: the framework carries no repo's layout."""
        for path in ("documentation/issues/712-design.md",
                     "plugin/docs/principles.md"):
            assert ca.affects_test_outcome(path) is False, path

    def test_prefixes_are_not_substring_matches(self):
        """Trailing slashes are significant and the docs say so — `doc/` must
        not reach `documentation/`, or a repo's declaration silently widens."""
        assert ca.affects_test_outcome("documentation/a.md", ("doc/",)) is False
        assert ca.affects_test_outcome("documentation/a.md", ("documentation/",)) is True

    def test_governance_protected_prose_stays_both(self):
        """Unchanged by the instruction-root clause, and worth pinning: these
        were already suite-coupled through judgeability, so a clause that
        somehow replaced rather than widened would show up here."""
        for path in ("plugin/skills/pr/SKILL.md",
                     "plugin/methodology/building.md",
                     "CLAUDE.md"):
            assert ca.is_judgeable_path(path) is True, path
            assert ca.affects_test_outcome(path) is True, path
            assert ca.affects_test_outcome(path, self.DECLARED) is True, path

    def test_the_instruction_root_clause_does_not_reach_the_priced_exclusions(self):
        """The scope is `plugin/` and `documentation/` — the bound
        `instruction_surfaces()` already draws — and NOT every `.md`.

        Blanket `.md` was the first design and it silently overturns two
        recorded cost decisions: the bookkeeping residual above, and the
        `README.md` / `docs/notes.md` line in
        `test_ordinary_metadata_is_still_free_of_both`. Those exclusions were
        priced (`TEST_COUPLED_STATE`'s docstring: held out on cost, not on
        principle, and the sound close is hermetic tests). This asserts the
        clause stops where they begin, so widening it stays a deliberate edit.
        """
        for path in ("README.md", "docs/notes.md",
                     ".prawduct/change-log.md", ".prawduct/learnings.md",
                     ".prawduct/artifacts/build-plan-x.md"):
            assert ca.affects_test_outcome(path, self.DECLARED) is False, path

    def test_the_inventory_names_files_that_exist(self):
        """An entry naming a path this repo does not have is a rule guarding
        nothing, and reads as coverage while providing none."""
        import pathlib

        repo_root = pathlib.Path(__file__).resolve().parents[1]
        missing = [p for p in ca.TEST_COUPLED_STATE if not (repo_root / p).is_file()]
        assert missing == [], (
            f"TEST_COUPLED_STATE names {missing}, which this repo does not "
            "carry — drop the entry or fix the spelling"
        )

    def test_suite_coupled_files_filters_and_preserves_order(self):
        mixed = ["lib/a.py", "docs/a.md", ".prawduct/project-state.yaml",
                 ".prawduct/backlog.md", "CLAUDE.md"]
        assert ca.suite_coupled_files(mixed) == [
            "lib/a.py", ".prawduct/project-state.yaml", "CLAUDE.md"
        ]
        assert ca.suite_coupled_files(None) == []

    def test_suite_coupled_state_never_enters_the_coverage_algebra(self):
        """The review side must not widen. A review that changed the state file
        and never reviewed it still yields a valid edge, and a state-only
        interval is still a free edge — the batch-fix directive's promise."""
        facts = [
            _review(
                "r1", T0, T1, ["lib/a.py", ".prawduct/project-state.yaml"],
                reviewed=["lib/a.py"],
            )
        ]
        table = {(T1, T2): [".prawduct/project-state.yaml"]}
        verdict = ca.coverage_verdict(facts, T0, T2, _diff(table))
        assert verdict["status"] == "covered"


class TestExecutablePath:
    """COV-8R2K — the coverage floor's jurisdiction, the narrowest of the three
    readings of one boundary.

    `is_judgeable_path` asks whether a change needs a reviewer,
    `affects_test_outcome` whether it can change what the suite says, and
    `is_executable_path` whether a test can RUN it — which is what a
    symbol-grep floor is measuring when it demands a reference.
    """

    def test_code_is_executable(self):
        for path in ("lib/gates.py", "bin/prawduct-hook", "src/app.ts",
                     "config.json", "config/app.yaml"):
            assert ca.is_executable_path(path), path

    def test_no_md_is_executable_protected_or_not(self):
        """The one clause on top of judgeability, and the case a second suffix
        table would have had to get right by hand: protection makes fork-skill
        prose review-worthy, not testable."""
        for path in ("skills/critic/SKILL.md", "methodology/building.md",
                     "templates/build-plan.md", "CLAUDE.md",
                     "docs/notes.md", "README.md"):
            assert not ca.is_executable_path(path), path

    def test_framework_state_is_not_executable(self):
        for path in (".prawduct/project-state.yaml",
                     ".prawduct/.critic-findings.json",
                     ".claude/settings.json"):
            assert not ca.is_executable_path(path), path

    def test_executable_is_a_subset_of_judgeable(self):
        """Direction matters: the floor may exempt what review still demands,
        never the reverse — an exemption that outran judgeability would let an
        unreviewed file out of both gates."""
        for path in TestJudgeablePath.JUDGEABLE + TestJudgeablePath.NON_JUDGEABLE:
            if ca.is_executable_path(path):
                assert ca.is_judgeable_path(path), path


# ---------------------------------------------------------------------------
# Composition verdicts
# ---------------------------------------------------------------------------


class TestCoverageVerdict:
    def test_identical_trees_trivially_covered(self):
        verdict = ca.coverage_verdict([], T0, T0, _diff({}))
        assert verdict["status"] == "covered"
        assert verdict["path"] == []

    def test_direct_span(self):
        facts = [_review("r1", T0, T1, ["lib/a.py"])]
        verdict = ca.coverage_verdict(facts, T0, T1, _diff({}))
        assert verdict["status"] == "covered"
        assert [s["id"] for s in verdict["path"]] == ["r1"]

    def test_two_fact_chain(self):
        facts = [
            _review("r1", T0, T1, ["lib/a.py"]),
            _review("r2", T1, T2, ["lib/b.py"]),
        ]
        verdict = ca.coverage_verdict(facts, T0, T2, _diff({}))
        assert verdict["status"] == "covered"
        assert [s["id"] for s in verdict["path"]] == ["r1", "r2"]

    def test_doc_only_free_edge_tail(self):
        facts = [_review("r1", T0, T1, ["lib/a.py"])]
        table = {(T1, T2): ["docs/readme.md"]}
        verdict = ca.coverage_verdict(facts, T0, T2, _diff(table))
        assert verdict["status"] == "covered"
        kinds = [s["kind"] for s in verdict["path"]]
        assert kinds == ["review", "free"]

    def test_whole_span_doc_only_needs_no_facts(self):
        table = {(T0, T1): ["docs/a.md", "README.md"]}
        verdict = ca.coverage_verdict([], T0, T1, _diff(table))
        assert verdict["status"] == "covered"

    def test_partial_edge_does_not_compose(self):
        # The review saw less than its own diff — a judgeable file escaped.
        facts = [
            _review("r1", T0, T1, ["lib/a.py", "lib/b.py"], reviewed=["lib/a.py"])
        ]
        verdict = ca.coverage_verdict(facts, T0, T1, _diff({}))
        assert verdict["status"] == "uncovered"

    def test_unreviewed_non_judgeable_file_does_not_invalidate(self):
        facts = [
            _review(
                "r1", T0, T1, ["lib/a.py", "docs/x.md"], reviewed=["lib/a.py"]
            )
        ]
        verdict = ca.coverage_verdict(facts, T0, T1, _diff({}))
        assert verdict["status"] == "covered"

    def test_rebase_gap_does_not_compose(self):
        # Review covered t1->t2, but a rebase moved the base: nothing spans
        # t0->t1 and the interval carries judgeable changes.
        facts = [_review("r1", T1, T2, ["lib/a.py"])]
        table = {(T0, T1): ["lib/other.py"]}
        verdict = ca.coverage_verdict(facts, T0, T2, _diff(table))
        assert verdict["status"] == "uncovered"
        assert "no evidence path" in verdict["reason"]

    def test_squash_merge_tree_identity_composes(self):
        # A squash commit carries the SAME tree the review saw — coverage
        # holds with no knowledge of the new commit SHA.
        facts = [_review("r1", T0, T_REVIEWED, ["lib/a.py"])]
        verdict = ca.coverage_verdict(facts, T0, T_REVIEWED, _diff({}))
        assert verdict["status"] == "covered"

    def test_diff_failure_is_never_a_free_edge(self):
        verdict = ca.coverage_verdict([], T0, T1, _diff({}))  # all None
        assert verdict["status"] == "uncovered"

    def test_malformed_fact_body_yields_no_edge(self):
        facts = [
            {"schema": 1, "kind": "review", "id": "r-bad", "body": {"head_tree": T1}},
            {"schema": 1, "kind": "review", "id": "r-bad2", "body": None},
        ]
        verdict = ca.coverage_verdict(facts, T0, T1, _diff({}))
        assert verdict["status"] == "uncovered"

    def test_malformed_tree_id_yields_no_edge(self):
        # The store is a plain file every worktree of the clone shares, so a
        # corrupted or hand-edited fact can put any string where a tree id
        # belongs. It must weaken coverage like any other malformedness --
        # never compose, and never reach git argv as an option-shaped token.
        for bad in ("--upload-pack=evil", "t0", "", "Z" * 40, T1[:39], T1 + "\n"):
            facts = [_review("r1", T0, bad, ["lib/a.py"]), _review("r2", bad, T1, [])]
            verdict = ca.coverage_verdict(facts, T0, T1, _diff({}))
            assert verdict["status"] == "uncovered", f"{bad!r} composed an edge"

    def test_uppercase_hex_is_not_a_tree_id(self):
        # git emits lowercase; accepting both would let one tree carry two
        # spellings and silently split its coverage into two nodes.
        facts = [_review("r1", T0, T1.upper(), ["lib/a.py"])]
        assert ca.coverage_verdict(facts, T0, T1.upper(), _diff({}))["status"] == "uncovered"

    def test_sha256_tree_ids_compose(self):
        # 64-hex is the other real width; the repo is SHA-1 today and this is
        # what keeps that from being baked in. A guard against the gate being
        # too STRICT, so it passes pre-fix too — green here is not evidence
        # the shape check works, only that it did not overreach.
        src, dst = hashlib.sha256(b"a").hexdigest(), hashlib.sha256(b"b").hexdigest()
        facts = [_review("r1", src, dst, ["lib/a.py"])]
        assert ca.coverage_verdict(facts, src, dst, _diff({}))["status"] == "covered"

    def test_mode_label_is_never_consulted(self):
        # A 'chunk'-labeled fact satisfies a span a v2 PR gate would have
        # rejected by label — composition only reads trees and files.
        facts = [_review("r1", T0, T1, ["lib/a.py"], mode="chunk")]
        verdict = ca.coverage_verdict(facts, T0, T1, _diff({}))
        assert verdict["status"] == "covered"


def _trees(contents: "dict[str, dict[str, str]]"):
    """A ``(diff_fn, key_fn)`` pair over ONE ``tree -> {path: blob}`` table,
    so both free-edge oracles answer from identical ground truth and any
    disagreement is the implementation's, not the fixture's. A tree absent
    from the table is unreadable: ``diff_fn`` -> None, ``key_fn`` -> None."""

    def diff_fn(a, b):
        ta, tb = contents.get(a), contents.get(b)
        if ta is None or tb is None:
            return None
        return sorted(p for p in set(ta) | set(tb) if ta.get(p) != tb.get(p))

    def key_fn(t):
        tree = contents.get(t)
        if tree is None:
            return None
        return repr(
            sorted((p, b) for p, b in tree.items() if ca.is_judgeable_path(p))
        )

    return diff_fn, key_fn


# Each case: (label, facts, base, target, tree contents, expected status)
_ORACLE_CASES = [
    (
        "whole span doc-only",
        [],
        T0,
        T1,
        {T0: {"lib/a.py": "x", "docs/r.md": "1"},
         T1: {"lib/a.py": "x", "docs/r.md": "2"}},
        "covered",
    ),
    (
        "review then doc-only tail",
        [_review("r1", T0, T1, ["lib/a.py"])],
        T0,
        T2,
        {T0: {"lib/a.py": "x"},
         T1: {"lib/a.py": "y"},
         T2: {"lib/a.py": "y", "docs/r.md": "1"}},
        "covered",
    ),
    (
        "judgeable difference is never free",
        [],
        T0,
        T1,
        {T0: {"lib/a.py": "x"}, T1: {"lib/a.py": "y"}},
        "uncovered",
    ),
    (
        "rebase gap does not compose",
        [_review("r1", T1, T2, ["lib/a.py"])],
        T0,
        T2,
        {T0: {"lib/o.py": "x"},
         T1: {"lib/o.py": "y"},
         T2: {"lib/o.py": "y", "lib/a.py": "z"}},
        "uncovered",
    ),
    (
        "protected skill prose is judgeable, so not free",
        [],
        T0,
        T1,
        {T0: {"plugin/skills/critic/SKILL.md": "1"},
         T1: {"plugin/skills/critic/SKILL.md": "2"}},
        "uncovered",
    ),
]


class TestFreeEdgeOracleEquivalence:
    """The key-derived oracle is the linear form of the pairwise probe: it
    must decide every case identically, or it is a different gate wearing the
    same name. Pairwise stays as the reference implementation."""

    def test_oracles_agree_on_status_and_path(self):
        for label, facts, base, target, contents, expected in _ORACLE_CASES:
            diff_fn, key_fn = _trees(contents)
            pairwise = ca.coverage_verdict(facts, base, target, diff_fn)
            keyed = ca.coverage_verdict(facts, base, target, diff_fn, key_fn)
            assert pairwise["status"] == expected, label
            assert keyed["status"] == pairwise["status"], label
            assert [s["kind"] for s in keyed.get("path", [])] == [
                s["kind"] for s in pairwise.get("path", [])
            ], label

    def test_unreadable_tree_grants_no_free_edge(self):
        # t1 is absent from the table: ls-tree would have failed. The keyed
        # form must refuse the free edge exactly as a failed diff does —
        # speed may never buy a free pass (authority fails closed).
        diff_fn, key_fn = _trees({T0: {"docs/r.md": "1"}})
        verdict = ca.coverage_verdict([], T0, T1, diff_fn, key_fn)
        assert verdict["status"] == "uncovered"

    def test_keyed_free_step_still_carries_files(self):
        # Attribution is deferred, not dropped: a free step on the RETURNED
        # path reports its files even though the key never listed them.
        contents = {
            T0: {"lib/a.py": "x"},
            T1: {"lib/a.py": "x", "docs/r.md": "1"},
        }
        diff_fn, key_fn = _trees(contents)
        verdict = ca.coverage_verdict([], T0, T1, diff_fn, key_fn)
        assert verdict["status"] == "covered"
        free = [s for s in verdict["path"] if s["kind"] == "free"]
        assert free and free[0]["files"] == ["docs/r.md"]

    def test_key_classes_are_transitive(self):
        # Three trees agreeing on judgeable content form one clique, so the
        # span composes without any fact and without probing every pair.
        contents = {
            T0: {"lib/a.py": "x", "docs/r.md": "1"},
            T1: {"lib/a.py": "x", "docs/r.md": "2"},
            T2: {"lib/a.py": "x", "docs/r.md": "3"},
        }
        diff_fn, key_fn = _trees(contents)
        facts = [_review("r1", T1, T2, ["docs/r.md"])]  # puts t1/t2 in nodes
        verdict = ca.coverage_verdict(facts, T0, T2, diff_fn, key_fn)
        assert verdict["status"] == "covered"

    def test_key_form_issues_one_call_per_tree(self):
        # The defect this replaced was the CALL COUNT, so pin it: keys are
        # per tree, never per pair.
        contents = {_tree(f"t{i}"): {"docs/r.md": str(i)} for i in range(12)}
        facts = [
            _review(f"r{i}", _tree(f"t{i}"), _tree(f"t{i + 1}"), ["docs/r.md"])
            for i in range(11)
        ]
        diff_fn, key_fn = _trees(contents)
        calls = []

        def counting_key_fn(t):
            calls.append(t)
            return key_fn(t)

        ca.coverage_verdict(facts, T0, T11, diff_fn, counting_key_fn)
        assert len(calls) == len(set(calls)) <= len(contents)


class TestBlockingAndResolutions:
    def test_unresolved_blocker_blocks_with_attribution(self):
        facts = [_review("r1", T0, T1, ["lib/a.py"], findings=[BLOCKER])]
        verdict = ca.coverage_verdict(facts, T0, T1, _diff({}))
        assert verdict["status"] == "blocked"
        assert verdict["unresolved"] == [
            {
                "review_id": "r1",
                "fid": "F-1",
                "severity": "BLOCKING",
                "title": "broken thing",
                # Reachable: r1 is the only review on the path, so it is exactly
                # what a verify-resolutions pass anchors to.
                "superseded": False,
            }
        ]

    def test_blocker_on_an_earlier_round_is_marked_superseded(self):
        """A verify-resolutions pass anchors to the most recent review on the
        path, so a blocker any earlier fact still carries is one no verify pass
        will name again. Marked so gate messages can offer the spanning review
        instead of a route the operator cannot take."""
        facts = [
            _review("r1", T0, T1, ["lib/a.py"], findings=[BLOCKER]),
            _review("r2", T1, T2, ["lib/b.py"]),  # newer, clean — the verify anchor
        ]
        verdict = ca.coverage_verdict(facts, T0, T2, _diff({}))
        assert verdict["status"] == "blocked"
        assert [(e["review_id"], e["superseded"]) for e in verdict["unresolved"]] == [
            ("r1", True)
        ]

    def test_the_anchor_is_the_newest_fact_not_the_last_path_step(self):
        """Store order decides, because that is what the dispatcher's anchor
        follows — appended last is newest. Here the newest fact covers the
        EARLIER interval, so a path-position reading would mark the wrong one."""
        facts = [
            _review("r-late-interval", T1, T2, ["lib/b.py"], findings=[BLOCKER]),
            _review("r-appended-last", T0, T1, ["lib/a.py"], findings=[BLOCKER]),
        ]
        verdict = ca.coverage_verdict(facts, T0, T2, _diff({}))
        assert verdict["status"] == "blocked"
        marked = {e["review_id"]: e["superseded"] for e in verdict["unresolved"]}
        assert marked == {"r-late-interval": True, "r-appended-last": False}

    def test_resolution_fact_unblocks_without_rerun(self):
        facts = [
            _review("r1", T0, T1, ["lib/a.py"], findings=[BLOCKER]),
            _resolution("s1", "r1", "F-1"),
        ]
        verdict = ca.coverage_verdict(facts, T0, T1, _diff({}))
        assert verdict["status"] == "covered"

    def test_waived_disposition_also_resolves(self):
        facts = [
            _review("r1", T0, T1, ["lib/a.py"], findings=[BLOCKER]),
            _resolution("s1", "r1", "F-1", disposition="waived"),
        ]
        assert ca.coverage_verdict(facts, T0, T1, _diff({}))["status"] == "covered"

    def test_unknown_disposition_resolves_nothing(self):
        facts = [
            _review("r1", T0, T1, ["lib/a.py"], findings=[BLOCKER]),
            _resolution("s1", "r1", "F-1", disposition="ignored"),
        ]
        assert ca.coverage_verdict(facts, T0, T1, _diff({}))["status"] == "blocked"

    def test_resolution_for_other_review_does_not_leak(self):
        facts = [
            _review("r1", T0, T1, ["lib/a.py"], findings=[BLOCKER]),
            _resolution("s1", "r-other", "F-1"),
        ]
        assert ca.coverage_verdict(facts, T0, T1, _diff({}))["status"] == "blocked"

    def test_blocker_off_path_does_not_haunt(self):
        # An abandoned state's blocked review is not on the composing path.
        facts = [
            _review("r-dead", T0, T_DEAD, ["lib/x.py"], findings=[BLOCKER]),
            _review("r1", T0, T1, ["lib/a.py"]),
        ]
        verdict = ca.coverage_verdict(facts, T0, T1, _diff({}))
        assert verdict["status"] == "covered"

    def test_warning_and_note_severities_never_block(self):
        findings = [
            {"fid": "F-2", "severity": "WARNING", "title": "w"},
            {"fid": "F-3", "severity": "note", "title": "n"},
        ]
        facts = [_review("r1", T0, T1, ["lib/a.py"], findings=findings)]
        assert ca.coverage_verdict(facts, T0, T1, _diff({}))["status"] == "covered"

    def test_malformed_findings_entries_do_not_wedge_the_gate(self):
        facts = [
            _review(
                "r1", T0, T1, ["lib/a.py"], findings=["garbage", {"severity": 3}]
            )
        ]
        assert ca.coverage_verdict(facts, T0, T1, _diff({}))["status"] == "covered"


class TestBlockersAreAPropertyOfNodes:
    """CRT-5H2D — the findings question is asked of the trees the path stands
    on, not of the edges it traversed.

    Two independent doors let a BLOCKING finding gate nothing before this:
    ``review_edges`` drops a self-loop (``base_tree == head_tree``) before
    either search phase runs, and ``coverage_verdict`` short-circuited an
    equal-trees span to ``covered`` before the edges were built at all. Both
    are pinned here, plus the widening they imply and the limits on it.
    """

    def test_the_live_case_a_self_loop_blocker_blocks_a_span_through_its_tree(self):
        """The exact observed failure: a verify-resolutions re-dispatch against
        an unchanged tree recorded a BLOCKING finding at ``T1 -> T1``, and
        ``check-cumulative-critic`` answered ``satisfied ... 0 unresolved``.
        A span composed through T1 must now read ``blocked``."""
        facts = [
            _review("r1", T0, T1, ["lib/a.py"]),
            _review("r-self", T1, T1, [], findings=[BLOCKER]),
            _review("r2", T1, T2, ["lib/b.py"]),
        ]
        verdict = ca.coverage_verdict(facts, T0, T2, _diff({}))
        assert verdict["status"] == "blocked"
        assert [e["review_id"] for e in verdict["unresolved"]] == ["r-self"]
        assert verdict["unresolved"][0]["fid"] == "F-1"

    def test_a_degenerate_gate_span_is_not_free_coverage(self):
        """Door two: the gate's own span is zero-length. There is still a node,
        and the node still carries the finding."""
        facts = [_review("r-self", T1, T1, [], findings=[BLOCKER])]
        verdict = ca.coverage_verdict(facts, T1, T1, _diff({}))
        assert verdict["status"] == "blocked"
        assert verdict["path"] == []
        assert [e["review_id"] for e in verdict["unresolved"]] == ["r-self"]

    def test_a_degenerate_span_names_the_verify_route(self):
        """The self-loop fact IS what a verify-resolutions pass anchors to, so
        the finding must not be reported as superseded — that would advise a
        spanning review when the cheap route is available."""
        facts = [_review("r-self", T1, T1, [], findings=[BLOCKER])]
        verdict = ca.coverage_verdict(facts, T1, T1, _diff({}))
        assert verdict["unresolved"][0]["superseded"] is False

    def test_a_resolution_fact_clears_a_self_loop_blocker(self):
        """The blocker becomes reachable, so the ordinary route out works —
        no re-review, and no special case for the degenerate interval."""
        facts = [
            _review("r-self", T1, T1, [], findings=[BLOCKER]),
            _resolution("s1", "r-self", "F-1"),
        ]
        assert ca.coverage_verdict(facts, T1, T1, _diff({}))["status"] == "covered"

    def test_a_self_loop_blocker_at_an_unrelated_tree_still_does_not_haunt(self):
        """The sweep is scoped to the path's nodes. An abandoned state's
        self-loop is no more haunting than an abandoned state's edge."""
        facts = [
            _review("r-dead-self", T_DEAD, T_DEAD, [], findings=[BLOCKER]),
            _review("r1", T0, T1, ["lib/a.py"]),
        ]
        assert ca.coverage_verdict(facts, T0, T1, _diff({}))["status"] == "covered"

    def test_a_blocker_at_a_node_survives_a_free_edge_around_it(self):
        """Routing around the blocked edge does not answer the accusation the
        node carries: the tree is still the one a reviewer refused."""
        facts = [_review("r1", T0, T1, ["lib/a.py"], findings=[BLOCKER])]
        table = {(T0, T1): [".prawduct/backlog.md"]}  # free edge, same endpoints
        verdict = ca.coverage_verdict(facts, T0, T1, _diff(table))
        assert verdict["status"] == "blocked"
        assert [e["review_id"] for e in verdict["unresolved"]] == ["r1"]

    def test_an_under_reviewed_fact_still_accuses_even_though_it_cannot_vouch(self):
        """Edge validity gates what evidence *proves*, never what it accuses.
        A scoped pass that saw less than its diff yields no edge — and its
        BLOCKING finding is still a real one."""
        partial = _review(
            "r-partial", T0, T1, ["lib/a.py", "lib/b.py"],
            reviewed=["lib/a.py"], findings=[BLOCKER],
        )
        facts = [partial, _review("r-full", T0, T1, ["lib/a.py", "lib/b.py"])]
        verdict = ca.coverage_verdict(facts, T0, T1, _diff({}))
        assert verdict["status"] == "blocked"
        assert [e["review_id"] for e in verdict["unresolved"]] == ["r-partial"]

    def test_a_spanning_review_past_the_blocked_tree_still_composes(self):
        """The documented escape stays open: a review whose interval never
        stands at the accused tree supplies a clean path around it."""
        facts = [
            _review("r1", T0, T1, ["lib/a.py"], findings=[BLOCKER]),
            _review("r-span", T0, T2, ["lib/a.py", "lib/b.py"]),
        ]
        verdict = ca.coverage_verdict(facts, T0, T2, _diff({}))
        assert verdict["status"] == "covered"
        assert [s["id"] for s in verdict["path"]] == ["r-span"]

    def test_a_clean_span_with_no_findings_anywhere_is_untouched(self):
        """The sweep costs nothing when there is nothing to sweep — the
        ordinary case keeps its ordinary verdict and its ordinary path."""
        facts = [
            _review("r1", T0, T1, ["lib/a.py"]),
            _review("r2", T1, T2, ["lib/b.py"]),
        ]
        verdict = ca.coverage_verdict(facts, T0, T2, _diff({}))
        assert verdict["status"] == "covered"
        assert [s["id"] for s in verdict["path"]] == ["r1", "r2"]


class TestReproScenarios:
    def test_crt_j4pm_no_rerun_after_label_mismatch(self):
        """The v2.3.3 deadlock: chunk reviews + a cumulative + a post-fix
        'final' — the v2 PR gate rejected the final BY LABEL and demanded a
        fourth identical run. Composition passes it: base→HEAD spans via
        cumulative (t0→t2) + final (t2→t3), labels never read."""
        facts = [
            _review("chunk-a", T0, T1, ["lib/a.py"], mode="chunk"),
            _review("chunk-b", T1, T2, ["lib/b.py"], mode="chunk"),
            _review("cumulative", T0, T2, ["lib/a.py", "lib/b.py"], mode="cumulative"),
            _review("final-after-fix", T2, T3, ["lib/a.py"], mode="final"),
        ]
        verdict = ca.coverage_verdict(facts, T0, T3, _diff({}))
        assert verdict["status"] == "covered"
        ids = [s["id"] for s in verdict["path"]]
        assert ids in (
            ["cumulative", "final-after-fix"],
            ["chunk-a", "chunk-b", "final-after-fix"],
        )

    def test_crt_5d8q_one_boundary_no_deadlock(self):
        """The v2.3.3 deadlock was two helpers disagreeing on whether
        .prawduct/ metadata needed coverage. Here both questions — 'does this
        interval need review?' and 'is this file in scope?' — go through
        is_judgeable_path, so a metadata-only tail is free BY THE SAME RULE
        that excludes metadata from edge validity."""
        facts = [
            _review(
                "r1",
                T0,
                T1,
                ["lib/a.py", ".prawduct/backlog.md"],
                reviewed=["lib/a.py"],  # metadata unreviewed — still valid
            )
        ]
        table = {(T1, T2): [".prawduct/artifacts/build-plan-x.md"]}
        verdict = ca.coverage_verdict(facts, T0, T2, _diff(table))
        assert verdict["status"] == "covered"


# ---------------------------------------------------------------------------
# A subject-set `files_reviewed` still validates an edge
# ---------------------------------------------------------------------------


class TestSubjectSetEdges:
    """`files_reviewed` narrowed to the judgeable subset cannot invalidate an
    edge — the claim the review-scope narrowing rests on.

    `review_edges` quantifies its coverage check only over
    `judgeable_files(files_changed)`, so a reviewed set that drops
    non-judgeable paths drops nothing the check asks about. Pinned here rather
    than trusted: if this ever stops holding, narrowing the reviewed set
    silently un-covers every interval that carried prose, and the reading is a
    gate that reopens long after the change that opened it.
    """

    CHANGED = ["lib/gates.py", ".prawduct/change-log.md", "docs/guide.md"]

    def test_the_judgeable_subset_is_a_valid_edge(self):
        fact = _review("r1", T0, T1, self.CHANGED, reviewed=["lib/gates.py"])
        edges = ca.review_edges([fact])
        assert [(e["src"], e["dst"]) for e in edges] == [(T0, T1)]

    def test_the_whole_set_is_the_same_edge(self):
        """The narrowing is behaviour-preserving at this seam: the wide set and
        the subject set yield the identical edge, so no historical fact written
        before the narrowing composes differently after it."""
        wide = ca.review_edges([_review("r1", T0, T1, self.CHANGED)])
        narrow = ca.review_edges(
            [_review("r1", T0, T1, self.CHANGED, reviewed=["lib/gates.py"])]
        )
        assert [(e["src"], e["dst"]) for e in wide] == [
            (e["src"], e["dst"]) for e in narrow
        ]

    def test_a_missing_judgeable_file_still_yields_no_edge(self):
        """The other direction, and the one that matters: narrowing must not
        become a way to under-review code. A reviewed set missing a judgeable
        changed file is not an edge, exactly as before."""
        fact = _review(
            "r1", T0, T1,
            ["lib/gates.py", "lib/other.py", ".prawduct/change-log.md"],
            reviewed=["lib/gates.py"],
        )
        assert ca.review_edges([fact]) == []


class TestCarriedEdges:
    """A carried repeat rates part of its interval and carries the rest
    (`gates.carry_verdict`): its edge holds when every judgeable changed file is
    rated or carried, and not when one is neither."""

    CHANGED = ["lib/a.py", "lib/b.py", "lib/c.py", "docs/guide.md"]

    def _carried(self, reviewed: "list[str]", carried) -> dict:
        fact = _review("r1", T0, T1, self.CHANGED, reviewed=reviewed)
        fact["body"][ca.FILES_CARRIED_KEY] = carried
        return fact

    def test_a_carried_set_covering_the_rest_is_an_edge(self):
        fact = self._carried(["lib/a.py", "docs/guide.md"], ["lib/b.py", "lib/c.py"])
        assert [(e["src"], e["dst"]) for e in ca.review_edges([fact])] == [(T0, T1)]

    def test_a_judgeable_file_neither_rated_nor_carried_is_no_edge(self):
        assert ca.review_edges([self._carried(["lib/a.py"], ["lib/b.py"])]) == []

    def test_a_malformed_carried_set_carries_nothing(self):
        assert ca.review_edges([self._carried(["lib/a.py"], "lib/b.py lib/c.py")]) == []


class TestReviewEligibilityIsItsOwnQuestion:
    """`is_review_subject` answers *may a finding be about this file?*;
    `is_judgeable_path` answers *does an edit here re-open the gate?*

    They are separate predicates on purpose. Eligibility used to be derived by
    negating the cost predicate, which silently dropped two things: prose that
    governs behaviour but is not governance-protected, and — the case no path
    list reaches — the entire output of a product whose deliverable is
    markdown.
    """

    def test_behaviour_governing_prose_is_a_subject_though_not_judgeable(self):
        # `plugin/agents/**` was the original exemplar here and is deliberately
        # gone: it is now governance-PROTECTED, so it is judgeable too, which is
        # a different (and stronger) answer than this test's premise. The
        # `docs/` tree still carries the case — behaviour-governing prose that
        # no protected bound covers.
        for path in (
            "plugin/docs/norms.md",
            "plugin/docs/principles.md",
            "plugin/docs/waivers.md",
        ):
            assert ca.is_review_subject(path), path
            assert not ca.is_judgeable_path(path), (
                f"{path} became judgeable — this test's premise is that it is "
                "NOT, which is exactly why the negation dropped it"
            )

    def test_a_markdown_deliverable_product_keeps_its_whole_output(self):
        """The general case, and the one no path list closes.

        Every product file here is non-judgeable, so under the negation one
        incidental `.py` in the interval left the product's real output
        read-but-never-rated for all seven goals.
        """
        product = ["site/index.md", "site/guides/install.md", "CHANGELOG.md"]
        assert ca.review_subjects(product + ["tool.py"]) == product + ["tool.py"]

    def test_records_about_the_work_are_not_subjects(self):
        for path in (
            ".prawduct/change-log.md",
            ".prawduct/learnings.md",
            ".prawduct/artifacts/build-plan-x.md",
            ".prawduct/artifacts/archive/old-plan.md",
            ".prawduct/project-state.yaml",
        ):
            assert not ca.is_review_subject(path), path

    def test_the_learnings_corpus_is_a_record_wherever_it_lives(self):
        """The v2 cutover moved the corpus OUT of `.prawduct/` to
        `.claude/rules/`, and a prefix tuple listing only `.prawduct/` followed
        the old address.

        Left alone, that reclassified every rule file from ORACLE to review
        SUBJECT: the Records Pass stops shielding them and they land in
        `files_reviewed`. That is a change in what a review RATES, made by
        MOVING A FILE rather than by deciding anything -- which is why it needs
        an assertion and not just a tuple entry. Removing the entry passes 6958
        other tests.
        """
        for path in (
            ".claude/rules/learnings/core.md",
            ".claude/rules/learnings/tests.md",
        ):
            assert not ca.is_review_subject(path), path
        # ...and the guard is about the corpus, not about `.claude/` at large:
        # a repo's own hand-written rules are still the repo's, and code under
        # `.claude/` is still code.
        assert ca.is_review_subject(".claude/settings.json")

    def test_eligibility_is_not_implemented_as_the_negation_of_cost(self):
        """The pin for the defect itself, not merely for today's answers.

        A future edit that reunites the two predicates would keep every other
        assertion in this class green only by coincidence of the corpus. This
        one fails the moment they agree everywhere, which is the shape of the
        regression.
        """
        # (path, is a review subject, is judgeable). The labels are ASSERTED:
        # as bare comments they went stale unseen — `critic-reviewer.md` was
        # labelled "not judgeable" long after agent prose became protected (#781).
        corpus = [
            ("plugin/docs/principles.md", True, False),
            ("plugin/docs/norms.md", True, False),
            ("README.md", True, False),
            ("docs/guide.md", True, False),
            ("plugin/agents/critic-reviewer.md", True, True),
            ("plugin/lib/core.py", True, True),
            ("plugin/skills/critic/SKILL.md", True, True),
            (".prawduct/change-log.md", False, False),
        ]
        for path, subject, judgeable in corpus:
            assert ca.is_review_subject(path) is subject, path
            assert ca.is_judgeable_path(path) is judgeable, path
        disagree = [
            p for p, _subject, _judgeable in corpus
            if ca.is_review_subject(p) is not (not ca.is_judgeable_path(p))
        ]
        assert disagree, (
            "is_review_subject agrees with `not is_judgeable_path` on every "
            "path here — the two questions have been collapsed back into one, "
            "which is the defect this classifier was built to close"
        )

    def test_an_unplaceable_path_fails_closed_to_subject(self):
        assert ca.is_review_subject("weird-thing-with-no-extension")
        assert ca.is_review_subject(".claude/settings.json")

    def test_review_subjects_is_none_safe_and_order_preserving(self):
        assert ca.review_subjects(None) == []
        assert ca.review_subjects(
            ["b.py", ".prawduct/x.md", "a.py"]
        ) == ["b.py", "a.py"]


# ---------------------------------------------------------------------------
# One excused interval (the session gate's imported-history arm)
# ---------------------------------------------------------------------------


def _not_any(paths: set[str]):
    return lambda files: not any(f in paths for f in files)


class TestExcusedGapVerdict:
    """``excused_gap_verdict`` composes with ONE interval no evidence spans,
    when the caller excuses every judgeable file in it. Each case below is a
    span ``coverage_verdict`` reports uncovered."""

    def test_a_gap_after_the_reviewed_interval_is_excused(self):
        facts = [_review("r1", T0, T1, ["lib/a.py"])]
        table = {(T0, T2): ["lib/a.py", "lib/b.py"], (T1, T2): ["lib/b.py"]}
        assert ca.coverage_verdict(facts, T0, T2, _diff(table))["status"] == "uncovered"
        verdict = ca.excused_gap_verdict(
            facts, T0, T2, _diff(table), None, _not_any({"lib/a.py"})
        )
        assert verdict["status"] == "covered", verdict
        assert verdict["gap"] == {"src": T1, "dst": T2, "files": ["lib/b.py"]}
        assert [s["kind"] for s in verdict["path"]] == ["review", "gap"]

    def test_a_gap_before_the_reviewed_interval_is_excused(self):
        # Sync first, then the session's own reviewed work: the gap sits at
        # the START of the span, reached by walking evidence backward.
        facts = [_review("r1", T1, T2, ["lib/a.py"])]
        table = {(T0, T1): ["lib/b.py"], (T0, T2): ["lib/a.py", "lib/b.py"]}
        verdict = ca.excused_gap_verdict(
            facts, T0, T2, _diff(table), None, _not_any({"lib/a.py"})
        )
        assert verdict["status"] == "covered", verdict
        assert [s["kind"] for s in verdict["path"]] == ["gap", "review"]

    def test_a_gap_holding_a_refused_file_is_not_excused(self):
        """A file both authored and imported is in the gap's diff, so the
        caller sees it and refuses — authorship is per path."""
        facts = [_review("r1", T0, T1, ["lib/a.py"])]
        table = {
            (T0, T2): ["lib/a.py", "lib/b.py"],
            (T1, T2): ["lib/a.py", "lib/b.py"],
        }
        verdict = ca.excused_gap_verdict(
            facts, T0, T2, _diff(table), None, _not_any({"lib/a.py"})
        )
        assert verdict["status"] == "uncovered"
        assert sorted(verdict["gap"]["files"]) == ["lib/a.py", "lib/b.py"]

    def test_an_uncomputable_gap_is_never_excused(self):
        facts = [_review("r1", T0, T1, ["lib/a.py"])]
        verdict = ca.excused_gap_verdict(
            facts, T0, T2, _diff({}), None, lambda files: True
        )
        assert verdict == {"status": "uncovered", "gap": None}

    def test_a_blocker_on_the_path_still_blocks(self):
        facts = [_review("r1", T0, T1, ["lib/a.py"], findings=[BLOCKER])]
        table = {(T0, T2): ["lib/a.py", "lib/b.py"], (T1, T2): ["lib/b.py"]}
        verdict = ca.excused_gap_verdict(
            facts, T0, T2, _diff(table), None, _not_any({"lib/a.py"})
        )
        assert verdict["status"] == "blocked", verdict
        assert [u["fid"] for u in verdict["unresolved"]] == ["F-1"]

    def test_a_resolved_blocker_lets_the_gap_cover(self):
        facts = [
            _review("r1", T0, T1, ["lib/a.py"], findings=[BLOCKER]),
            _resolution("res1", "r1", "F-1"),
        ]
        table = {(T0, T2): ["lib/a.py", "lib/b.py"], (T1, T2): ["lib/b.py"]}
        verdict = ca.excused_gap_verdict(
            facts, T0, T2, _diff(table), None, _not_any({"lib/a.py"})
        )
        assert verdict["status"] == "covered", verdict

    def test_the_pair_cap_can_only_deny(self):
        facts = [_review("r1", T0, T1, ["lib/a.py"])]
        table = {(T0, T2): ["lib/a.py", "lib/b.py"], (T1, T2): ["lib/b.py"]}
        verdict = ca.excused_gap_verdict(
            facts, T0, T2, _diff(table), None, _not_any({"lib/a.py"}), max_pairs=0
        )
        assert verdict["status"] == "uncovered"
        # The cap says it cut the search, so a caller can tell "nothing
        # excusable" from "the search stopped" (Critic R-5); an uncapped
        # search carries no `capped` key at all (test above pins the exact dict).
        assert verdict["capped"] is True
        uncapped = ca.excused_gap_verdict(
            facts, T0, T2, _diff(table), None, lambda files: False
        )
        assert uncapped["status"] == "uncovered" and "capped" not in uncapped

    def test_the_key_form_agrees_with_the_pairwise_form(self):
        """Free edges from per-tree keys (the form every gate uses) reach the
        trees the pairwise probe does: T1 and T11 differ only in docs, and
        only T11 has a diff to the target the table can answer. T11 is a tree
        some unrelated review ended at — free edges join only trees the
        evidence mentions."""
        facts = [_review("r1", T0, T1, ["lib/a.py"]), _review("r9", T3, T11, ["lib/z.py"])]
        table = {
            (T1, T11): ["docs/x.md"],
            (T11, T1): ["docs/x.md"],
            (T11, T2): ["lib/b.py"],
        }
        keys = {T0: "k0", T1: "k1", T11: "k1", T2: "k2"}
        for key_fn in (None, keys.get):
            verdict = ca.excused_gap_verdict(
                facts, T0, T2, _diff(table), key_fn, _not_any({"lib/a.py"})
            )
            assert verdict["status"] == "covered", (key_fn, verdict)
            assert verdict["gap"]["src"] == T11

    def test_free_steps_carry_their_files_in_both_forms(self):
        """#1159: ``coverage_verdict`` documents a free step as
        ``{kind: free, src, dst, files}``. The key form learns an interval is
        free without listing it, so the files are filled in on the found path.
        The excused path is a found path too, covered or blocked, so its free
        steps owe the same shape in both forms."""
        table = {
            (T1, T11): ["docs/x.md"],
            (T11, T1): ["docs/x.md"],
            (T11, T2): ["lib/b.py"],
        }
        keys = {T0: "k0", T1: "k1", T11: "k1", T2: "k2"}
        for findings, status in (([], "covered"), ([BLOCKER], "blocked")):
            facts = [
                _review("r1", T0, T1, ["lib/a.py"], findings=findings),
                _review("r9", T3, T11, ["lib/z.py"]),
            ]
            for key_fn in (None, keys.get):
                verdict = ca.excused_gap_verdict(
                    facts, T0, T2, _diff(table), key_fn, _not_any({"lib/a.py"})
                )
                assert verdict["status"] == status, (key_fn, verdict)
                free = [s for s in verdict["path"] if s["kind"] == "free"]
                assert free, (key_fn, verdict["path"])
                for step in free:
                    assert set(step) == {"kind", "src", "dst", "files"}, (key_fn, step)
                    assert step["files"] == table[(step["src"], step["dst"])], key_fn


class _Stream:
    """The few draws the generator needs, from a SHA-256 stream keyed by the seed: the same
    cases on every run and machine, and no draw from the entropy the runner watches."""

    def __init__(self, seed: int):
        self._seed, self._n = seed, 0

    def random(self) -> float:
        digest = hashlib.sha256(f"{self._seed}:{self._n}".encode()).digest()
        self._n += 1
        return int.from_bytes(digest[:8], "big") / 2**64

    def randint(self, lo: int, hi: int) -> int:
        return lo + int(self.random() * (hi - lo + 1))

    def choice(self, seq):
        return seq[self.randint(0, len(seq) - 1)]

    def sample(self, population, k: int) -> list:
        pool = list(population)
        return [pool.pop(self.randint(0, len(pool) - 1)) for _ in range(k)]


def _random_evidence_case(rng):
    """One generated evidence graph over trees that differ in judgeable and
    doc-only content, so both review edges and free edges occur. Returns
    ``(facts, contents, nodes)`` where ``nodes`` are the trees the valid review
    edges mention — the node set both searches build when their endpoints are
    drawn from it."""
    names = [_tree(f"g{i}") for i in range(rng.randint(3, 7))]
    contents = {
        t: {"lib/a.py": rng.choice("xyz"), "docs/r.md": rng.choice("12")}
        for t in names
    }
    facts = []
    for i in range(rng.randint(2, 9)):
        src, dst = rng.sample(names, 2)
        changed = sorted(
            p for p in contents[src] if contents[src][p] != contents[dst][p]
        )
        reviewed = changed if rng.random() > 0.15 else []  # some under-reviewed
        findings = [BLOCKER] if rng.random() < 0.2 else []
        facts.append(_review(f"g-r{i}", src, dst, changed, reviewed, findings))
    nodes = {n for e in ca.review_edges(facts) for n in (e["src"], e["dst"])}
    return facts, contents, sorted(nodes)


class TestOneEvidenceGraph:
    """The excused-gap search and the coverage search must walk ONE graph.
    ``excused_gap_verdict`` claims every review and free edge it composes is one
    ``coverage_verdict`` would use; that claim fails open in the Stop gate the
    moment the two searches build different graphs. Generated cases, both
    free-edge forms (pairwise reference and per-tree keys)."""

    SEEDS = range(300)

    def test_reach_closure_is_exactly_what_find_path_reaches(self):
        checked = 0
        for seed in self.SEEDS:
            rng = _Stream(seed)
            facts, contents, nodes = _random_evidence_case(rng)
            if len(nodes) < 2:
                continue
            base, target = rng.sample(nodes, 2)
            edges = ca.review_edges(facts)
            diff_fn, key_fn = _trees(contents)
            for kf in (None, key_fn):
                forward = ca._reach(edges, base, target, diff_fn, kf, reverse=False)
                backward = ca._reach(edges, target, base, diff_fn, kf, reverse=True)
                for n in nodes:
                    to_n = ca._find_path(edges, base, n, diff_fn, kf)
                    from_n = ca._find_path(edges, n, target, diff_fn, kf)
                    assert (n in forward) == (to_n is not None), (seed, kf, n)
                    assert (n in backward) == (from_n is not None), (seed, kf, n)
                    checked += 1
        assert checked > 1000  # the generator really produced graphs to compare

    def test_every_non_gap_step_of_an_excused_path_is_an_evidence_edge(self):
        composed = 0
        for seed in self.SEEDS:
            rng = _Stream(seed)
            facts, contents, nodes = _random_evidence_case(rng)
            if len(nodes) < 2:
                continue
            base, target = rng.sample(nodes, 2)
            valid = {
                (e["fact"]["id"], e["src"], e["dst"]) for e in ca.review_edges(facts)
            }
            diff_fn, key_fn = _trees(contents)
            for kf in (None, key_fn):
                verdict = ca.excused_gap_verdict(
                    facts, base, target, diff_fn, kf, lambda files: True
                )
                path = verdict.get("path") or []
                if not path:
                    continue
                composed += 1
                assert path[0]["src"] == base and path[-1]["dst"] == target, seed
                for a, b in zip(path, path[1:]):
                    assert a["dst"] == b["src"], (seed, kf)
                assert [s["kind"] for s in path].count("gap") == 1, (seed, kf)
                for step in path:
                    if step["kind"] == "review":
                        assert (step["id"], step["src"], step["dst"]) in valid, seed
                    elif step["kind"] == "free":
                        assert step["src"] in nodes and step["dst"] in nodes, seed
                        files = diff_fn(step["src"], step["dst"])
                        assert files is not None and not ca.judgeable_files(files), seed
                        assert step["files"] == files, (seed, kf)  # #1159
        assert composed > 100  # excused paths were actually produced and walked


# ---------------------------------------------------------------------------
# The review link and the counted blockers — one owner each (Chunk 04 fix round)
# ---------------------------------------------------------------------------


class TestTheReviewLink:
    """`linked_reviews` / `prior_review` / `reviews_linked_from` are THE link
    rule; `critic_mode.review_chain`, `plan_status._extended_reviews` and
    `critic_consolidate.carried_blocking` follow it rather than restating it
    (three copies had drifted: identity by `id()` vs fact id, every review at a
    tree vs the newest, the pass excluded or not)."""

    def _store(self):
        return [
            _review("a", T0, T1, ["x.py"]),
            _review("b", T0, T1, ["x.py"]),   # a second review of the same tree
            _review("c", T1, T2, ["x.py"]),
            _review("d", T1, T3, ["x.py"]),   # recorded after c, also from T1
        ]

    def test_it_links_to_every_earlier_review_at_its_base_newest_last(self):
        reviews = self._store()
        assert [f["id"] for f in ca.linked_reviews(reviews, reviews[2])] == ["a", "b"]
        assert ca.prior_review(reviews, reviews[2])["id"] == "b"

    def test_strictly_earlier_excludes_the_fact_itself_and_anything_after_it(self):
        reviews = self._store() + [_review("self", T1, T1, ["x.py"])]
        assert ca.prior_review(reviews, reviews[-1])["id"] == "b"
        # Placed by id when the caller holds a different dict for the same fact.
        assert ca.prior_review(reviews, {"id": "a", "body": {"base_tree": T1}}) is None

    def test_a_fact_not_yet_in_the_store_sees_every_review(self):
        reviews = self._store()
        probe = {"id": None, "body": {"base_tree": T1}}
        assert ca.prior_review(reviews, probe)["id"] == "b"

    def test_a_missing_base_links_to_nothing(self):
        reviews = [{"kind": "review", "id": "x", "body": {"head_tree": None}}]
        assert ca.linked_reviews(reviews, {"id": "y", "body": {}}) == []

    def test_read_forward_from_a_root(self):
        reviews = self._store() + [_review("off", T11, T_DEAD, ["x.py"])]
        assert [f["id"] for f in ca.reviews_linked_from(reviews, T0)] == ["a", "b", "c", "d"]
        assert [f["id"] for f in ca.reviews_linked_from(reviews, T1)] == ["a", "b", "c", "d"]
        assert [f["id"] for f in ca.reviews_linked_from(reviews, T2)] == ["c"]
        assert ca.reviews_linked_from(reviews, "") == []


class TestBlockersCounted:
    """The gate's answer to "is this blocker open", read off a verdict: a
    blocker with no resolution fact that a clean spanning review routed around
    is NOT counted."""

    def test_a_routed_around_blocker_is_not_counted(self):
        facts = [
            _review("r1", T0, T1, ["x.py"], findings=[BLOCKER]),
            _review("r2", T1, T2, ["x.py"]),
            _review("span", T0, T2, ["x.py"]),
        ]
        verdict = ca.coverage_verdict(facts, T0, T2, _diff({}))
        assert verdict["status"] == "covered", verdict
        assert ca.unresolved_blocking(facts[0], ca.resolution_index(facts)), "premise"
        assert ca.blockers_counted(verdict) == []

    def test_without_the_spanning_review_it_is_counted(self):
        facts = [
            _review("r1", T0, T1, ["x.py"], findings=[BLOCKER]),
            _review("r2", T1, T2, ["x.py"]),
        ]
        counted = ca.blockers_counted(ca.coverage_verdict(facts, T0, T2, _diff({})))
        assert [(c["review_id"], c["fid"]) for c in counted] == [("r1", "F-1")]

    def test_no_path_is_unknown_not_none_open(self):
        assert ca.blockers_counted({"status": "uncovered", "reason": "x"}) is None
        assert ca.blockers_counted(None) is None


def test_reviews_linked_from_tolerates_an_unhashable_tree():
    """A malformed or newer-schema body can carry a non-string `base_tree`; the
    walk skips it rather than raising out of every gate that reads the set."""
    from lib import coverage_algebra as ca  # noqa: PLC0415

    odd = {"id": "r-odd", "kind": "review", "body": {"base_tree": ["t0"], "head_tree": "t9"}}
    good = {"id": "r-ok", "kind": "review", "body": {"base_tree": "t0", "head_tree": "t1"}}
    assert [f["id"] for f in ca.reviews_linked_from([odd, good], "t0")] == ["r-ok"]


class TestDeclaredStaticContent:
    """#1239: a repo declares the paths that hold static content, files nothing
    executes or parses. They stay judgeable, so review still runs, but they
    cannot change what the suite says and no test can execute them."""

    STATIC = ("design/",)
    BRANCH = (  # the reported branch's shape, abstracted
        "design/site.css",
        "design/examples/page.html",
        "design/tokens.json",
    )

    def test_the_reported_shape_is_static_and_still_judgeable(self):
        for path in self.BRANCH:
            assert ca.is_judgeable_path(path) is True, path
            assert ca.is_static_content(path, self.STATIC, ()) is True, path
            assert ca.affects_test_outcome(path, (), self.STATIC) is False, path
            assert ca.is_executable_path(path, self.STATIC) is False, path

    def test_undeclared_the_same_files_cost_the_full_path(self):
        """The control: every narrowing above is the declaration's doing."""
        for path in self.BRANCH:
            assert ca.is_static_content(path, (), ()) is False, path
            assert ca.affects_test_outcome(path) is True, path
            assert ca.is_executable_path(path) is True, path

    def test_a_file_outside_the_prefix_is_untouched(self):
        assert ca.is_static_content("src/app.py", self.STATIC, ()) is False
        assert ca.affects_test_outcome("src/app.py", (), self.STATIC) is True
        assert ca.is_executable_path("src/app.py", self.STATIC) is True

    def test_prefixes_are_not_substring_matches(self):
        assert ca.is_static_content("designs/site.css", self.STATIC, ()) is False
        assert ca.is_static_content("design/site.css", ("design",), ()) is True, (
            "no slash is the caller's choice, and then it matches as written"
        )

    def test_a_coupled_prefix_wins_an_overlap(self):
        """A test reads `design/data/` as data, so a change there can flip it,
        whatever the static declaration says."""
        coupled = ("design/data/",)
        path = "design/data/values.json"
        assert ca.is_static_content(path, self.STATIC, coupled) is False
        assert ca.affects_test_outcome(path, coupled, self.STATIC) is True
        assert ca.is_executable_path(path, self.STATIC, coupled) is True
        # control: its sibling outside the coupled prefix is still static
        assert ca.affects_test_outcome("design/site.css", coupled, self.STATIC) is False

    def test_test_coupled_state_is_never_static(self):
        for path in ca.TEST_COUPLED_STATE:
            assert ca.is_static_content(path, (".prawduct/",), ()) is False, path
            assert ca.affects_test_outcome(path, (), (".prawduct/",)) is True, path

    def test_governance_protected_prose_is_never_static(self):
        """An agent executes it. The bounds match a path segment, so a declared
        file under any `skills/` or `templates/` directory stays judged in full."""
        for path in ("design/skills/guide/SKILL.md", "design/templates/page.html"):
            assert ca.is_judgeable_path(path) is True, path
            assert ca.is_static_content(path, self.STATIC, ()) is False, path
            assert ca.affects_test_outcome(path, (), self.STATIC) is True, path

    def test_a_non_judgeable_file_is_not_static_because_it_is_already_free(self):
        assert ca.is_static_content("design/notes.md", self.STATIC, ()) is False
        assert ca.affects_test_outcome("design/notes.md", (), self.STATIC) is False

    def test_a_repo_that_declares_nothing_is_unchanged(self):
        """With no declaration the three predicates answer exactly as before,
        over a corpus that covers every branch of each."""
        corpus = (
            "src/app.py", "design/site.css", "README.md", "docs/a.md",
            ".prawduct/project-state.yaml", ".prawduct/backlog.md",
            "plugin/skills/pr/SKILL.md", "config/app.yaml",
        )
        for path in corpus:
            assert ca.affects_test_outcome(path, (), ()) == (
                ca.is_judgeable_path(path) or path in ca.TEST_COUPLED_STATE
            ), path
            assert ca.is_executable_path(path, (), ()) == (
                ca.is_judgeable_path(path) and not path.endswith(".md")
            ), path
        assert ca.suite_coupled_files(list(corpus)) == ca.suite_coupled_files(list(corpus), (), ())
