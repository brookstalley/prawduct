"""Tests for lib/norm_probes.py: the ``## Direction`` reader, the ratification check,
and the ``revisit-due`` advisory (docs/norms.md).

``revisit-due`` is driven on both backends: the markdown backlog, and a real SQLite
cache built from the transport fake, because a probe tested against a mocked-out store
would prove only that the mock returns what the test told it to. Registry isolation
mirrors the sibling probe tests (autouse ``clear_registry``).
"""

from __future__ import annotations

import shlex
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

_TESTS_DIR = Path(__file__).resolve().parent
if str(_TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(_TESTS_DIR))

import pytest

from lib.advisory_store import (
    Codebase,
    CouldNotLook,
    ProjectState,
    clear_registry,
    compute_id,
    make_codebase,
    run_probes,
)
from lib import norm_probes as np
from lib.backlog import core as backlog_core, encode, sync as backlog_sync
from fakes.fake_github import FakeGitHub
from conftest import suite_now  # noqa: E402


@pytest.fixture(autouse=True)
def _clean_registry():
    clear_registry()
    yield
    clear_registry()


# --- fixtures / helpers -------------------------------------------------------


def _cb(tmp_path) -> Codebase:
    return Codebase(root=tmp_path)


def _write_backlog(tmp_path, body: str) -> None:
    d = tmp_path / ".prawduct"
    d.mkdir(parents=True, exist_ok=True)
    (d / "backlog.md").write_text(body, encoding="utf-8")


def _write_artifact(tmp_path, name: str, body: str) -> None:
    d = tmp_path / ".prawduct" / "artifacts"
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(body, encoding="utf-8")


def _days_ago(n: int) -> str:
    return (suite_now().date() - timedelta(days=n)).isoformat()


def _days_ahead(n: int) -> str:
    return (suite_now().date() + timedelta(days=n)).isoformat()


def _item(item_id: str, *, section: str = "Open", status: str = "open", extra: str = "") -> str:
    """A single structured backlog item under its section heading."""
    bar = f"effort: M · impact: M · area: x · source: user · added: {_days_ago(120)} · status: {status}"
    if extra:
        bar += f" · {extra}"
    return f"## {section}\n- **[{item_id}]** a norm-relevant item\n  `{bar}`\n"


def _direction_artifact(*entries: str) -> str:
    """A strategy-class-shaped artifact with a `## Direction` section."""
    body = "# Observability Strategy\n\nSome descriptive prose.\n\n## Direction\n\n"
    body += "\n".join(entries)
    return body + "\n"


# Preferences files for the unratified probe's second arm: an Enforcement index
# table without / with the norm columns (Audit home, Why). Both carry the
# mechanism-descriptions table too, so the header scan must pick the right one.
_PREFS_WITHOUT_NORM_COLUMNS = (
    "# Project Preferences\n\n## Enforcement\n\n"
    "| Mechanism | Where it lives | What it catches | Trade-off |\n|---|---|---|---|\n"
    "| **Test** | `tests/` | structural rules | re-validation cost |\n\n"
    "| Preference | Mechanism | Enforcement artifact |\n|---|---|---|\n"
    "| naming | Critic | reviewer reads the diff |\n"
)
_PREFS_WITH_NORM_COLUMNS = (
    "# Project Preferences\n\n## Enforcement\n\n"
    "| Mechanism | Where it lives | What it catches | Trade-off |\n|---|---|---|---|\n"
    "| **Test** | `tests/` | structural rules | re-validation cost |\n\n"
    "| Preference / norm | Mechanism | Enforcement artifact | Audit home | Why |\n"
    "|---|---|---|---|---|\n"
    "| naming | Critic | reviewer reads the diff | janitor | consistency |\n"
)


def _roadmap_direction_artifact() -> str:
    """A `## Direction` section holding a ROADMAP — bold bullets, no `Why:`.

    The exact shape the field report hit: a prioritized list of undone work
    under the heading the norm machinery keys on. `docs/norms.md` § Anatomy
    makes `Why` required, so none of these bullets is a norm entry.
    """
    return (
        "# Architecture\n\nDescriptive prose.\n\n## Direction\n\n"
        "- **Ship the importer.** Targeted for Q3.\n"
        "- **Then the exporter.** Q4, depends on the importer.\n"
    )


# =============================================================================
# is the norm registry ratified?
# =============================================================================


class TestRegistryUnratified:
    def test_fires_when_strategy_artifact_but_no_direction(self, tmp_path):
        _write_artifact(tmp_path, "security-model.md", "# Security Model\n\nDescriptive prose only.\n")
        out = np.registry_unratified(ProjectState({}), _cb(tmp_path))
        assert out == ["no artifact has a `## Direction` section"]

    def test_silent_when_direction_present(self, tmp_path):
        _write_artifact(tmp_path, "security-model.md", _direction_artifact("- **X.**\n  Why: because.\n"))
        assert np.registry_unratified(ProjectState({}), _cb(tmp_path)) == []

    def test_silent_when_ratified_fact_recorded(self, tmp_path):
        # "no norms to ratify" is a valid recorded answer that clears it for everyone.
        _write_artifact(tmp_path, "security-model.md", "# Security Model\n\nProse.\n")
        state = ProjectState({np.RATIFIED_FACT: "none — no norms to ratify"})
        assert np.registry_unratified(state, _cb(tmp_path)) == []

    def test_silent_when_no_strategy_artifact(self, tmp_path):
        # A non-strategy artifact with no Direction section must not trip it.
        _write_artifact(tmp_path, "build-plan-foo.md", "# Build Plan\n\nChunks.\n")
        assert np.registry_unratified(ProjectState({}), _cb(tmp_path)) == []

    # --- second arm: the Enforcement index table lacks the norm columns -------

    def test_fires_when_direction_present_but_table_lacks_norm_columns(self, tmp_path):
        # Ratification began (Direction exists) but the index can't carry it.
        _write_artifact(tmp_path, "security-model.md", _direction_artifact("- **X.**\n  Why: because.\n"))
        _write_artifact(tmp_path, "project-preferences.md", _PREFS_WITHOUT_NORM_COLUMNS)
        out = np.registry_unratified(ProjectState({}), _cb(tmp_path))
        assert len(out) == 1
        assert "Enforcement table lacks the norm columns" in out[0]

    def test_silent_when_direction_present_and_table_has_norm_columns(self, tmp_path):
        _write_artifact(tmp_path, "security-model.md", _direction_artifact("- **X.**\n  Why: because.\n"))
        _write_artifact(tmp_path, "project-preferences.md", _PREFS_WITH_NORM_COLUMNS)
        assert np.registry_unratified(ProjectState({}), _cb(tmp_path)) == []

    def test_silent_when_table_lacks_columns_but_no_strategy_artifact(self, tmp_path):
        # The strategy-artifact gate scopes BOTH arms (docs/norms.md § Adoption):
        # a product with no architectural-direction artifacts — this repo's own
        # shape — has nothing to ratify, so a pre-norm table alone never fires.
        _write_artifact(tmp_path, "build-plan-foo.md", "# Build Plan\n\nChunks.\n")
        _write_artifact(tmp_path, "project-preferences.md", _PREFS_WITHOUT_NORM_COLUMNS)
        assert np.registry_unratified(ProjectState({}), _cb(tmp_path)) == []

    def test_silent_when_prefs_has_no_index_table(self, tmp_path):
        # Only the mechanism-descriptions table (no `Preference…` header): nothing
        # to extend → fail toward silence; structural absence is arm 1's job.
        _write_artifact(tmp_path, "security-model.md", _direction_artifact("- **X.**\n  Why: because.\n"))
        prefs = (
            "# Project Preferences\n\n## Enforcement\n\n"
            "| Mechanism | Where it lives | What it catches | Trade-off |\n|---|---|---|---|\n"
            "| **Test** | `tests/` | structural rules | re-validation cost |\n"
        )
        _write_artifact(tmp_path, "project-preferences.md", prefs)
        assert np.registry_unratified(ProjectState({}), _cb(tmp_path)) == []

    def test_ratified_fact_suppresses_second_arm_too(self, tmp_path):
        _write_artifact(tmp_path, "security-model.md", _direction_artifact("- **X.**\n  Why: because.\n"))
        _write_artifact(tmp_path, "project-preferences.md", _PREFS_WITHOUT_NORM_COLUMNS)
        state = ProjectState({np.RATIFIED_FACT: "2026-07-16"})
        assert np.registry_unratified(state, _cb(tmp_path)) == []

    # --- first arm keys on an ENTRY, not on the heading ----------------------

    def test_fires_when_direction_heading_carries_no_entries(self, tmp_path):
        """A heading with nothing normative under it is not a ratified registry.

        Presence of the heading was the whole test, so a section empty of the
        thing being checked did not fail the check — it passed it silently. The
        field case: the repo's only `## Direction` section was a prioritized
        list of undone work, which satisfied the arm completely and would have
        left doctor check #10 reporting findings against a roadmap
        indefinitely.

        The wording changed with #1011: it used to say "no `## Direction`
        section is ratified", which is false here — the section exists, its
        bullets just carry no field — and sent an owner looking for a missing
        ratification instead of at the entries.
        """
        _write_artifact(tmp_path, "architecture.md", _roadmap_direction_artifact())
        out = np.registry_unratified(ProjectState({}), _cb(tmp_path))
        assert len(out) == 1
        assert "`## Direction` sections exist, but no entry" in out[0]

    def test_emphasised_why_markers_are_recognised_as_entries(self, tmp_path):
        """Owner decision 2026-08-03: emphasis is tolerated.

        This test previously asserted the OPPOSITE and was rewritten, not
        deleted — the boundary it pinned still needs a pin, it just moved. The
        reason it moved: since Chunk 02 the `Why:` marker decides whether a norm
        registry EXISTS, not merely whether an entry has decayed, so a product
        writing `**Why:**` silently lost four signals for a formatting choice
        `docs/norms.md` never forbade.

        `_FIELD_OR_ITEM_RE` had to widen alongside `_FIELD_MARKER_RE`: without it the
        emphasised marker is not a line start, soft-wraps onto the bullet above,
        and the `^`-anchored marker can never see it however tolerant it is.
        """
        for marker in ("**Why:**", "__Why:__", "*Why:*", "_Why:_"):
            _write_artifact(
                tmp_path,
                "architecture.md",
                _direction_artifact(f"- **X.**\n  {marker} because of the reason.\n"),
            )
            assert np.registry_unratified(ProjectState({}), _cb(tmp_path)) == [], (
                f"{marker} must count as a norm entry"
            )

    def test_a_word_that_merely_starts_with_why_is_not_a_marker(self, tmp_path):
        """The widened match must not swallow prose. `Why not:` is not `Why:`."""
        _write_artifact(
            tmp_path,
            "architecture.md",
            _direction_artifact("- **X.**\n  Why not: this is a different field.\n"),
        )
        out = np.registry_unratified(ProjectState({}), _cb(tmp_path))
        assert len(out) == 1, "`Why not:` is not the `Why:` marker"

    def test_silent_when_one_artifact_has_a_real_entry_among_roadmaps(self, tmp_path):
        # The arm asks whether ANY artifact carries a norm — one real entry
        # elsewhere answers it, so a roadmap section is not itself disqualifying.
        _write_artifact(tmp_path, "architecture.md", _roadmap_direction_artifact())
        _write_artifact(
            tmp_path, "security-model.md", _direction_artifact("- **X.**\n  Why: because.\n")
        )
        assert np.registry_unratified(ProjectState({}), _cb(tmp_path)) == []


# =============================================================================
# registration + roster integration
# =============================================================================


class TestRegistration:
    def test_only_the_dated_clock_is_an_advisory(self):
        """Dead whys, stalled transitions, the overdue sweep and the unratified registry
        are asked for, of the janitor and the doctor (owner ruling 2026-12-24)."""
        from lib import advisory_store

        np.register()
        np.register()  # idempotent — register_probe overwrites
        assert set(advisory_store._REGISTRY) == {"norm-lifecycle:revisit-due"}


def _id(candidate) -> str:
    return compute_id(np.FEATURE, candidate.type, np.PROBE_VERSION, candidate.evidence)


class TestRevisitDueProbe:
    """The markdown-backend arm; the Issues arm is in
    `TestPostCutoverReadsTheCache`.

    For every pre-cutover product this arm is live, and `docs/norms.md`
    § Exceptions expire states the two-path split normatively: dated clocks fire
    here, event-bound ones in the janitor's Norm Health sweep, which declines
    dated ones *because* this fires them. Retiring it outright would have taken a
    working control from a whole class of products on a rationale that held for
    exactly one repo.
    """

    def test_fires_on_past_dated_revisit_open_item(self, tmp_path):
        _write_backlog(tmp_path, _item("EXC-1A2B", extra=f"revisit: {_days_ago(3)}"))
        out = np.probe_revisit_due(ProjectState({}), _cb(tmp_path))
        assert len(out) == 1
        assert out[0].type == "revisit-due"
        assert "EXC-1A2B" in out[0].trigger_summary

    def test_owner_action_names_both_intents_of_a_revisit_date(self, tmp_path):
        """A `revisit:` date is an exception's expiry OR a dated re-check (a measurement
        booked for a date); the probe cannot tell which, so its summary and owner line
        must name both."""
        _write_backlog(tmp_path, _item("EXC-1A2B", extra=f"revisit: {_days_ago(3)}"))
        cand = np.probe_revisit_due(ProjectState({}), _cb(tmp_path))[0]
        assert "scheduled work for that date" in cand.owner_action
        assert "If it is an exception" in cand.owner_action
        assert "Do what the item scheduled" in cand.trigger_summary
        assert not cand.trigger_summary.startswith("Exception clock expired")

    def test_silent_when_no_revisit(self, tmp_path):
        _write_backlog(tmp_path, _item("EXC-1A2B"))
        assert np.probe_revisit_due(ProjectState({}), _cb(tmp_path)) == []

    def test_silent_on_future_date(self, tmp_path):
        _write_backlog(tmp_path, _item("EXC-1A2B", extra=f"revisit: {_days_ahead(10)}"))
        assert np.probe_revisit_due(ProjectState({}), _cb(tmp_path)) == []

    def test_silent_on_non_date_trigger_value(self, tmp_path):
        # Event-bound trigger — janitor's job, never probe-fired.
        _write_backlog(tmp_path, _item("EXC-1A2B", extra="revisit: when the collector export ships"))
        assert np.probe_revisit_due(ProjectState({}), _cb(tmp_path)) == []

    def test_silent_when_item_closed(self, tmp_path):
        # A shipped item's clock is moot even if past-due.
        _write_backlog(
            tmp_path,
            _item("EXC-1A2B", section="Archive", status="shipped", extra=f"revisit: {_days_ago(30)}"),
        )
        assert np.probe_revisit_due(ProjectState({}), _cb(tmp_path)) == []

    def test_an_item_with_no_status_is_open(self, tmp_path):
        # A hand-written backlog line may carry no `status:` at all, and its clock still runs.
        item = _item("EXC-1A2B", extra=f"revisit: {_days_ago(3)}").replace(" · status: open", "")
        assert "status:" not in item
        _write_backlog(tmp_path, item)
        (due,) = np.probe_revisit_due(ProjectState({}), _cb(tmp_path))
        assert "EXC-1A2B" in due.trigger_summary

    def test_no_backlog_file(self, tmp_path):
        assert np.probe_revisit_due(ProjectState({}), _cb(tmp_path)) == []

    def test_advisory_id_stable_across_different_due_items(self, tmp_path):
        # Run 1: EXC-1A2B due. Run 2: a different item ABC-9Z8Y due. Same id.
        _write_backlog(tmp_path, _item("EXC-1A2B", extra=f"revisit: {_days_ago(3)}"))
        a = np.probe_revisit_due(ProjectState({}), _cb(tmp_path))[0]
        _write_backlog(tmp_path, _item("ABC-9Z8Y", extra=f"revisit: {_days_ago(9)}"))
        b = np.probe_revisit_due(ProjectState({}), _cb(tmp_path))[0]
        assert _id(a) == _id(b)
        assert a.trigger_summary != b.trigger_summary  # the message lists the (different) items

    def test_cutover_reads_the_cache_not_the_frozen_file(self, tmp_path):
        """Post-cutover the markdown file is frozen history: a past clock left in
        it must not fire, and with no cache the probe says it could not look
        rather than "nothing due". The Issues arm proper is tested with a real
        store in `TestPostCutoverReadsTheCache`."""
        _write_backlog(tmp_path, _item("EXC-1A2B", extra=f"revisit: {_days_ago(3)}"))
        cutover = ProjectState({"backlog_service_repo": "octo/backlog"})

        out = np.probe_revisit_due(cutover, _cb(tmp_path))

        assert isinstance(out, CouldNotLook)
        assert [c.type for c in out] == ["backlog-cache-unreadable"]
        # Pre-cutover the same fixture fires — otherwise this would pass just as
        # well against a probe that had stopped working.
        assert np.probe_revisit_due(ProjectState({}), _cb(tmp_path))


class TestPostCutoverReadsTheCache:
    """Once `backlog_service_repo` is set, `.prawduct/backlog.md` is frozen
    history — so the probe reads the backlog cache instead, driven here against a
    real store built from the transport fake.
    """

    OWNER, REPO = "octo", "backlog"
    SCOPE = f"{OWNER}/{REPO}"
    _CUTOVER = {"backlog_service_repo": SCOPE}

    def _state(self):
        return ProjectState(dict(self._CUTOVER))


    def _issue_with_revisit(self, fake, revisit: str, *, status: str | None = None) -> str:
        issue = fake.create_issue(
            self.OWNER,
            self.REPO,
            title="governance: an item with a clock",
            body=encode.compose_body("b", {"v": "1", "revisit": revisit}),
            labels=[],
        )
        canonical = f"{self.SCOPE}#{issue['number']}"
        if status:
            assert backlog_core.set_status(fake, id_raw=canonical, target=status)["status"] == "ok"
        return canonical

    def test_revisit_due_fires_on_an_open_issue_past_its_clock(self, tmp_path):
        """The arm #564's write path made reachable: a dated `revisit:` in an open
        issue's block fires; a future one, an event trigger, and a closed item's
        past clock do not."""
        subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
        fake = FakeGitHub(user={"login": "agent-a", "id": 1})
        due = self._issue_with_revisit(fake, _days_ago(1))
        future = self._issue_with_revisit(fake, _days_ahead(5))
        event = self._issue_with_revisit(fake, "when the collector export ships")
        closed = self._issue_with_revisit(fake, _days_ago(9), status="shipped")
        assert backlog_sync.full_rebuild(
            fake, project_dir=tmp_path, owner=self.OWNER, repo=self.REPO
        )["status"] == "ok"

        out = np.probe_revisit_due(self._state(), _cb(tmp_path))

        assert [c.type for c in out] == ["revisit-due"]
        summary = out[0].trigger_summary
        assert due in summary
        for quiet in (future, event, closed):
            assert quiet not in summary, quiet  # four issues, #1..#4: no id prefixes another

    def test_revisit_due_is_quiet_when_no_open_issue_is_past_due(self, tmp_path):
        subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
        fake = FakeGitHub(user={"login": "agent-a", "id": 1})
        self._issue_with_revisit(fake, _days_ahead(5))
        assert backlog_sync.full_rebuild(
            fake, project_dir=tmp_path, owner=self.OWNER, repo=self.REPO
        )["status"] == "ok"

        out = np.probe_revisit_due(self._state(), _cb(tmp_path))

        assert out == [] and not isinstance(out, CouldNotLook)

    def test_an_unreadable_store_is_reported_and_holds_the_open_advisory(self, tmp_path):
        """A probe that returned `[]` because it could not look reads exactly like one
        that found nothing. So it reports the outage, names the sync, and the sync holds
        an open `revisit-due` rather than resolving it (R-2)."""
        subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)  # no cache in it
        np.register()

        candidates, unanswered = run_probes(self._state(), make_codebase(tmp_path))

        (outage,) = [c for c in candidates if c.type == "backlog-cache-unreadable"]
        assert outage.recommended_action == f"prawduct-hook backlog sync --repo {self.SCOPE}"
        assert outage.owner_action.startswith("Nothing to decide")
        assert (np.FEATURE, "revisit-due") in unanswered

    def test_the_sync_command_is_inert_whatever_the_committed_scope_holds(self):
        """The scope comes verbatim from committed project state, and an agent runs this line."""
        (outage,) = np._cache_advisory(np._CacheUnanswerable("no cache"), "a/b; echo INERT | cat")
        assert shlex.split(outage.recommended_action) == [
            "prawduct-hook", "backlog", "sync", "--repo", "a/b; echo INERT | cat"]


class TestTheFirstIndexTableDecides:
    """A file may hold two `Preference`-headed tables; the first one is the index."""

    _TWO_TABLES = (
        "# Project Preferences\n\n## Enforcement\n\n"
        "| Preference | Mechanism | Enforcement artifact |\n|---|---|---|\n"
        "| naming | Critic | reviewer reads the diff |\n\n"
        "| Preference / norm | Mechanism | Enforcement artifact | Audit home | Why |\n"
        "|---|---|---|---|---|\n"
        "| imports | Test | `tests/preferences/test_imports.py` | janitor | uniformity |\n"
    )

    def test_the_first_table_answers(self, tmp_path):
        _write_artifact(tmp_path, "project-preferences.md", self._TWO_TABLES)
        assert np._norm_index_lacks_columns(_cb(tmp_path)) is True

    def test_without_a_preferences_file_there_is_nothing_to_extend(self, tmp_path):
        assert np._norm_index_lacks_columns(_cb(tmp_path)) is False


class TestOneDefinitionOfANormEntry:
    """#568 — `record_lint` and `norm_probes` must agree what a norm entry is.

    They disagreed exactly in the roadmap case: `direction_norm_count` counted
    every top-level bullet, `_has_direction_entry` required a field, so a
    `## Direction` section holding a prioritised list of undone work made the
    `governed_by` under-disposition lint demand dispositions for items the
    probes correctly ignored. One fact, one home.
    """

    # Blank lines and trailing prose are deliberate. An earlier cut had two
    # ADJACENT bullets then EOF, so no line ever followed a pending bullet and
    # a mutation that counts every bullet still returned 0 — a fixture that
    # could not reach the code path it was written to discriminate. Real
    # roadmaps are spaced; so is this one now.
    _ROADMAP = (
        "# Architecture\n\n## Direction\n\n"
        "- **Ship the importer.** Targeted for Q3.\n"
        "  Blocked on the schema freeze.\n"
        "\n"
        "- **Then the exporter.** Q4.\n"
        "\n"
        "Not a bullet at all.\n"
    )
    _NORMS = (
        "# Architecture\n\n## Direction\n\n"
        "- **Bare marker.**\n  Why: canonical form.\n"
        "- **Emphasised marker.**\n  **Why:** authors write this too.\n"
        "- **Whyless but ratified-shaped.**\n  Status: steady-state.\n"
    )

    def test_roadmap_counts_zero_in_both(self, tmp_path):
        from lib import record_lint

        assert record_lint.direction_norm_count(self._ROADMAP) == 0
        assert np._has_direction_entry(self._ROADMAP) is False

    def test_field_bearing_entries_count_in_both(self, tmp_path):
        from lib import record_lint

        assert record_lint.direction_norm_count(self._NORMS) == 3, (
            "emphasised markers and a whyless-but-Status-bearing entry all count"
        )
        assert np._has_direction_entry(self._NORMS) is True

    def test_a_whyless_entry_is_still_an_entry(self, tmp_path):
        """Load-bearing for doctor Health Check #10.

        That check reports "every Direction entry carries a **Why**". A
        Why-only definition would make it vacuous — the whyless entries it
        exists to flag would stop being entries at all — which is why the
        shared definition is field-bearing rather than Why-bearing.
        """
        from lib import record_lint

        whyless = "## Direction\n\n- **X.**\n  Status: steady-state.\n"
        assert record_lint.direction_norm_count(whyless) == 1
        assert np._has_direction_entry(whyless) is True


class TestWhatBoundsAnEntry:
    """`_group_entries` feeds the count record-lint grades a plan's dispositions against, and
    `_NORM_FIELDS` is what makes a bullet an entry at all."""

    def test_a_nested_bullet_does_not_split_an_entry(self):
        # Entries group on bullet INDENT, not on "any bullet": a sub-list between two of a
        # norm's fields would otherwise count as a second norm.
        body = _direction_artifact(
            "- **X.**\n"
            "  Status: in-transition — export tracked in OBS-4C1K\n"
            "  - sub-point about the interim rule\n"
            "    Why: a field under the nested bullet.\n"
        )
        assert np._direction_norm_count(body) == 1
        sibling = body.replace("  - sub-point", "- sub-point")
        assert np._direction_norm_count(sibling) == 2

    def test_stopgap_is_not_itself_a_norm_entry(self):
        # A stopgap qualifies an entry a Status:/Why: line already established; admitting it
        # would let a roadmap bullet with a stopgap certify as a ratified registry.
        assert not np._has_direction_entry(
            _direction_artifact("- **X.**\n  Stopgap: recorded 2026-01-01, expires 2026-06-01.\n")
        )

    def test_a_paragraph_after_a_blank_line_does_not_join_the_field_above_it(self):
        # `retired_claims` searches for the whole text of a `Retires:` field, so a detached
        # paragraph folded into one makes its check look for prose that exists nowhere.
        body = "- **X.**\n  Why: because reasons.\n{gap}  current-state note.\n"
        detached = np._direction_lines(_direction_artifact(body.format(gap="\n")))
        assert "  Why: because reasons." in detached
        assert "  current-state note." in detached
        wrapped = np._direction_lines(_direction_artifact(body.format(gap="")))
        assert "  Why: because reasons. current-state note." in wrapped


class TestEmphasisAcrossEveryNormField:
    """#569 widened `Why:`; the other fields had to move with it."""

    MARKERS = ("Why:", "**Why:**", "__Why:__", "*Why:*", "_Why:_")
    STATUS = ("Status:", "**Status:**", "__Status:__", "*Status:*", "_Status:_")

    def test_every_emphasis_form_of_why_is_an_entry(self, tmp_path):
        for m in self.MARKERS:
            body = _direction_artifact(f"- **X.**\n  {m} because.\n")
            assert np._has_direction_entry(body) is True, f"{m} must be an entry"

    def test_every_emphasis_form_of_status_is_an_entry(self, tmp_path):
        for m in self.STATUS:
            body = _direction_artifact(f"- **X.**\n  {m} steady-state.\n")
            assert np._has_direction_entry(body) is True, f"{m} must be an entry"


    def test_both_consumers_agree_across_the_marker_matrix(self, tmp_path):
        """The plan's 'marker matrix x BOTH consumers' — the second consumer.

        The first cut delivered the matrix against `norm_probes` only, which is
        exactly the asymmetry #568 is about.
        """
        from lib import record_lint

        for m in self.MARKERS + self.STATUS:
            body = f"## Direction\n\n- **X.**\n  {m} value.\n\n- **Y.**\n  {m} value.\n\nTail.\n"
            assert record_lint.direction_norm_count(body) == 2, f"record_lint: {m}"
            assert np._has_direction_entry(body) is True, f"norm_probes: {m}"


class TestBlockquotedNormFields:
    """A `Why:` inside a markdown blockquote is still a `Why:`.

    Found in the wild 2026-08-11: a product wrote every norm's rationale as
    `> **Why:** ...` and the norm-registry advisory told it, for a week and
    across several syncs, that "no `## Direction` section is ratified in any
    artifact" — while five ratified sections sat in its artifacts directory. An
    advisory that makes a claim the reader disproves by opening a file is a
    defect in the advisory.

    The blind spot was `^\\s*` in every field matcher: `>` is not whitespace.
    The fix strips blockquote markers in `_direction_lines`, the single point
    all four matchers read through, so entry detection and the soft-wrap joiner
    are fixed by one change rather than four regexes drifting apart later.

    The direct sibling of #569 (emphasis tolerance): same shape, same reason —
    `docs/norms.md` § Anatomy shows the canonical form; these read what authors
    actually write.
    """

    # The real shape from the affected repo: a BOLD STATEMENT PARAGRAPH (no
    # bullet) with a blockquoted Why. Both halves depart from the documented
    # anatomy, and it is the blockquote — not the missing bullet — that
    # `_has_direction_entry` trips on, since that function has never required a
    # bullet. Reproduced from the file rather than imagined, so a future edit
    # that "simplifies" this fixture into a bulleted one stops testing the bug.
    _WILD = (
        "# Architecture\n\n## Direction\n\n"
        "<!-- Ratified by the owner 2026-07-20. -->\n\n"
        "**The theme manifest file is the only channel from curation to display.** The\n"
        "display plane reads the manifest and the image tree.\n\n"
        "> **Why:** The availability norm says the display plane never requires the\n"
        "> curation plane to be reachable. A single file-shaped channel makes that\n"
        "> structurally true rather than carefully maintained.\n"
    )

    def test_the_wild_shape_is_an_entry(self):
        assert np._has_direction_entry(self._WILD) is True, (
            "a bold statement plus a blockquoted Why is a ratified norm entry"
        )

    def test_every_emphasis_form_survives_blockquoting(self):
        for marker in TestEmphasisAcrossEveryNormField.MARKERS:
            body = _direction_artifact(f"- **X.**\n\n> {marker} because.\n")
            assert np._has_direction_entry(body) is True, f"> {marker} must be an entry"

    def test_every_status_emphasis_form_survives_blockquoting(self):
        for marker in TestEmphasisAcrossEveryNormField.STATUS:
            body = _direction_artifact(f"- **X.**\n\n> {marker} steady-state.\n")
            assert np._has_direction_entry(body) is True, f"> {marker} must be an entry"

    def test_nested_blockquotes_are_stripped_too(self):
        body = _direction_artifact("- **X.**\n\n>> **Why:** quoted inside a quote.\n")
        assert np._has_direction_entry(body) is True

    def test_a_blockquote_marker_never_folds_into_the_prose(self):
        """The soft-wrap joiner's half of the same defect.

        A wrapped blockquoted field used to join as `"... says the > display
        plane ..."` — the marker landing mid-sentence in the text the citation
        scans read. Asserted on the joined line's CONTENT rather than on
        `_direction_lines`' length, because the bug was corruption, not count.
        """
        lines = np._direction_lines(self._WILD)
        why = [line for line in lines if "Why:" in line]
        assert why, "the blockquoted Why must survive as a logical line"
        assert ">" not in why[0], f"blockquote marker folded into prose: {why[0]!r}"
        assert "never requires the curation plane" in why[0], (
            "the wrapped continuation must still join onto the Why line"
        )


    def test_a_blockquoted_roadmap_is_still_not_a_registry(self):
        """Loosening must not reopen the false-pass this detector exists for.

        #567: a `## Direction` section holding a prioritised list of undone work
        certified as a ratified registry. Blockquoting the roadmap must not buy
        it what plain formatting could not — the discriminator is the FIELD, and
        stripping `>` does not mint one.
        """
        body = (
            "# Architecture\n\n## Direction\n\n"
            "> - **Ship the importer.** Targeted for Q3.\n"
            "> - **Then the exporter.** Q4.\n"
        )
        assert np._has_direction_entry(body) is False

    def test_a_heading_only_direction_section_is_still_not_a_registry(self):
        body = "# Architecture\n\n## Direction\n\n> Nothing normative here.\n"
        assert np._has_direction_entry(body) is False


class TestBlockquotedEntriesCountTheSameInBothModules:
    """#568's invariant, re-asserted for the blockquote case.

    `record_lint.direction_norm_count` and `norm_probes._has_direction_entry`
    are one definition of a norm entry. When blockquote tolerance first landed
    it went into `_direction_lines` only — so the probes saw a blockquoted
    registry and record_lint saw an empty one, and `governed_by`'s
    `if not norms: continue` silently skipped exactly the products the
    tolerance was added for. Sharing the field regex was not enough; the
    blockquote prefix is part of the definition too.
    """

    _QUOTED = (
        "# Architecture\n\n## Direction\n\n"
        "- **The manifest is the only channel.**\n\n"
        "> **Why:** a single file-shaped channel makes the availability norm\n"
        "> structurally true rather than carefully maintained.\n"
    )
    _PLAIN = (
        "# Architecture\n\n## Direction\n\n"
        "- **The manifest is the only channel.**\n"
        "  Why: a single file-shaped channel makes it structurally true.\n"
    )

    def test_a_blockquoted_entry_counts_in_both(self):
        from lib import record_lint

        assert np._has_direction_entry(self._QUOTED) is True
        assert record_lint.direction_norm_count(self._QUOTED) == 1

    def test_quoting_an_entry_does_not_change_either_answer(self):
        """The two formats are the same registry, so both readers must agree
        across both of them — not merely agree with each other on one."""
        from lib import record_lint

        assert record_lint.direction_norm_count(self._QUOTED) == record_lint.direction_norm_count(
            self._PLAIN
        )
        assert np._has_direction_entry(self._QUOTED) == np._has_direction_entry(self._PLAIN)

    def test_a_blockquoted_roadmap_still_counts_zero_in_both(self):
        """The widening must not mint entries: the discriminator is the FIELD."""
        from lib import record_lint

        roadmap = (
            "# Architecture\n\n## Direction\n\n"
            "> - **Ship the importer.** Targeted for Q3.\n"
            "> - **Then the exporter.** Q4.\n"
        )
        assert record_lint.direction_norm_count(roadmap) == 0
        assert np._has_direction_entry(roadmap) is False


class TestBlockquotedHeadingsOpenASection:
    """The strip lands before heading detection, so `> ## Direction` opens a
    section. That is a widening beyond the field lines the fix was aimed at, and
    it is pinned here rather than left as an undocumented side effect.

    It is the correct reading — a heading inside a blockquote is still a heading
    of the quoted document, and the alternative (strip for fields but not for
    headings) would mean a wholly-quoted artifact had field lines belonging to
    no section, which is the inconsistency that produces a silent zero.
    """

    def test_a_quoted_direction_heading_opens_the_section(self):
        body = (
            "# Architecture\n\n> ## Direction\n\n"
            "> - **The manifest is the only channel.**\n"
            ">   Why: structurally true rather than carefully maintained.\n"
        )
        assert np._has_direction_entry(body) is True

    def test_a_quoted_heading_still_CLOSES_the_section(self):
        """The closing half must widen with the opening half. If `>` were
        stripped when opening but not when closing, a quoted sibling heading
        would leave the section open and swallow the rest of the document.
        """
        body = (
            "# Architecture\n\n> ## Direction\n\n"
            "> - **X.**\n>   Why: because.\n\n"
            "> ## Glossary\n\n"
            "> - **Y.**\n>   Why: this one is NOT in Direction.\n"
        )
        lines = np._direction_lines(body)
        joined = "\n".join(lines)
        assert "because" in joined
        assert "NOT in Direction" not in joined, "a quoted sibling heading must close the section"


class TestInlineNormFields:
    """A field written on the bullet's own line, after the bold statement, is a field.

    Found in the wild (#1011): a product wrote `- **Statement.** Detail. *Why:* reason.`
    for every norm, and the ratification check reported that no Direction section
    was ratified while the janitor's sweep counted those same entries as norms. Every
    field matcher anchors at the start of a logical line, and the soft-wrap joiner
    leaves an inline `*Why:*` mid-line, so the entry detector and record_lint's count
    were both blind to it at once.

    Read what authors write (the emphasis and blockquote precedents) — but bounded,
    because a mid-line `Why:` is far weaker evidence than a line-start one. A marker
    counts inline only inside a bullet that opens with the bold statement the anatomy
    requires, and only where a sentence starts (right after the statement, or after
    `.`/`!`/`?`/`;`). `Status:` never opens a field inline: a roadmap bullet saying
    "Targeted for Q3. Status: blocked." is the exact false positive #567 removed, so it
    splits only after another inline field has already made the bullet an entry.
    """

    # The reporter's shape, verbatim from the issue.
    _REPORTED = "- **Every public command has a JSON form.** Detail here. *Why:* agents parse output."

    def test_the_reported_shape_is_an_entry_in_both_readers(self):
        from lib import record_lint

        body = _direction_artifact(self._REPORTED)
        assert np._has_direction_entry(body) is True
        assert record_lint.direction_norm_count(body) == 1

    def test_moving_the_field_inline_does_not_change_either_answer(self):
        """The control: the same norm with its Why at line start reads identically."""
        from lib import record_lint

        inline = _direction_artifact(self._REPORTED)
        canonical = _direction_artifact(
            "- **Every public command has a JSON form.** Detail here.\n  *Why:* agents parse output."
        )
        assert np._has_direction_entry(canonical) is True
        assert record_lint.direction_norm_count(inline) == record_lint.direction_norm_count(canonical) == 1

    def test_every_emphasis_form_counts_inline(self):
        for marker in TestEmphasisAcrossEveryNormField.MARKERS:
            body = _direction_artifact(f"- **X.** {marker} because.")
            assert np._has_direction_entry(body) is True, f"inline {marker} must be an entry"

    def test_every_sentence_end_opens_an_inline_field(self):
        for end in ".!?;":
            body = _direction_artifact(f"- **X.** Detail{end} Why: because.")
            assert np._has_direction_entry(body) is True, f"Why: after {end!r} must be a field"

    def test_a_field_that_soft_wraps_onto_the_bullet_line_counts(self):
        body = _direction_artifact("- **X.** Detail on line one\n  that wraps. Why: because.")
        assert np._has_direction_entry(body) is True

    def test_rulings_and_retroactivity_open_an_entry_inline(self):
        from lib import record_lint

        for field in ("Rulings:", "Retroactivity:"):
            body = _direction_artifact(f"- **X.** Detail. {field} something.")
            assert np._has_direction_entry(body) is True, field
            assert record_lint.direction_norm_count(body) == 1, field

    # --- the bound: what must NOT become an entry ---------------------------------

    def test_mid_sentence_marker_is_not_a_field(self):
        from lib import record_lint

        body = _direction_artifact("- **Ship the importer.** Users asked Why: nobody knew.")
        assert np._has_direction_entry(body) is False
        assert record_lint.direction_norm_count(body) == 0

    def test_bullet_without_a_bold_statement_is_not_split(self):
        from lib import record_lint

        body = _direction_artifact("- Ship the importer. Why: customers asked.")
        assert np._has_direction_entry(body) is False
        assert record_lint.direction_norm_count(body) == 0

    def test_inline_marker_in_a_prose_paragraph_is_not_a_field(self):
        body = _direction_artifact("This section lists direction. Why: the owner asked.")
        assert np._has_direction_entry(body) is False

    def test_inline_status_alone_does_not_make_a_roadmap_an_entry(self):
        from lib import record_lint

        body = _direction_artifact(
            "- **Ship the importer.** Targeted for Q3. Status: blocked on the schema.",
            "- **Then the exporter.** Q4. **Status:** not started.",
        )
        assert np._has_direction_entry(body) is False
        assert record_lint.direction_norm_count(body) == 0

    def test_lowercase_why_is_prose(self):
        body = _direction_artifact("- **X.** Detail. why: lowercase is prose.")
        assert np._has_direction_entry(body) is False

    # --- the downstream scans see the inline fields too ---------------------------


    def test_the_split_does_not_leak_the_field_into_the_statement(self):
        lines = [line for line in np._direction_lines(_direction_artifact(self._REPORTED)) if line.strip()]
        assert lines == ["- **Every public command has a JSON form.** Detail here.", "*Why:* agents parse output."]


class TestUnratifiedNamesItsCause:
    """#1011 part two: 'no section is ratified' was false when sections existed.

    When `## Direction` headings are present but no entry in them carries a field,
    the answer must say that, so the owner fixes the entries rather than concluding
    ratification never happened.
    """

    def test_headings_without_recognised_entries_say_so(self, tmp_path):
        _write_artifact(tmp_path, "architecture.md", _roadmap_direction_artifact())
        out = np.registry_unratified(ProjectState({}), _cb(tmp_path))
        assert len(out) == 1
        summary = out[0]
        assert "`## Direction` sections exist, but no entry in them carries a field" in summary
        assert "no `## Direction` section" not in summary

    def test_no_headings_at_all_says_there_are_none(self, tmp_path):
        _write_artifact(tmp_path, "security-model.md", "# Security Model\n\nDescriptive prose only.\n")
        out = np.registry_unratified(ProjectState({}), _cb(tmp_path))
        assert len(out) == 1
        summary = out[0]
        assert "no artifact has a `## Direction` section" in summary
        assert "sections exist" not in summary

    def test_this_repos_own_sections_are_readable(self):
        """The real artifacts, with the recorded answer withheld so the reader has to find the entries."""
        root = Path(__file__).resolve().parents[1]
        assert (root / ".prawduct" / "artifacts" / "architecture.md").is_file()
        assert np.registry_unratified(ProjectState({}), _cb(root)) == []
