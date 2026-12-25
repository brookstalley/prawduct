"""A development build's boundary review, every inner ``chunk`` review, and the
first ``verify-resolutions`` review of a run of fixes start the host's native
review beside the Critic (#1130, #1166, #1355, #1372), and nothing else does.

``critic-begin`` decides the pairing once, in code: a ``cumulative``, ``chunk``
or ``verify-resolutions`` review, a development build (``-dev`` in the plugin version),
no ``native_review_pairing: false`` opt-out, and, for a ``verify-resolutions`` review, a
verified review that is not itself one. When it pairs, the manifest carries a
``native_review`` block — the exact arguments, the wrapper prompt and the text
path — that the coordinator dispatches verbatim. When it does not, the manifest
has no block and the Critic dispatch is unchanged.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent / "plugin"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lib import contribution, core, critic_marker, evidence, gitstate, ledger, native_review  # noqa: E402
from lib import critic_consolidate as cc  # noqa: E402
from conftest import scrubbed_env  # noqa: E402
from _hook_inproc import run_hook  # noqa: E402

DEV = "3.8.2-dev.1"
RELEASED = "3.8.2"

#: What the paired run must never pass: a flag that writes (to the tree under
#: review or to the PR), or a level the host reserves for an explicit request
#: (`max`, and `ultra`, the cloud review).
FORBIDDEN = ("--fix", "--comment", "--post", "max", "ultra")


def _git(repo: Path, *args: str) -> str:
    home = repo.parent / "_home"
    home.mkdir(exist_ok=True)
    return subprocess.run(
        ["git", *args], cwd=str(repo), capture_output=True, text=True, check=True, timeout=10,
        env=scrubbed_env(home),
    ).stdout.strip()


@pytest.fixture
def branch_repo(tmp_path: Path) -> Path:
    """A feature branch one judgeable commit ahead of ``main``: the committed
    bundle a ``cumulative`` review exists for."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "--quiet", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "commit.gpgsign", "false")
    (repo / "src").mkdir()
    (repo / "src/app.py").write_text("x = 1\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "--quiet", "-m", "init")
    _git(repo, "switch", "--quiet", "-c", "feature/thing")
    (repo / "src/app.py").write_text("x = 2\n")
    _git(repo, "commit", "--quiet", "-am", "feat: change x")
    (repo / ".prawduct").mkdir()
    return repo.resolve()


def _begin(repo: Path, mode: str, monkeypatch, version: str) -> dict:
    monkeypatch.setattr(core, "PRAWDUCT_VERSION", version)
    result = cc.begin_review(repo, mode, force=True, session_model="claude-opus-5-5")
    assert result["status"] == "ok", result
    # As `critic-begin` does: the live-review marker the wrapper's `brief`
    # reads to tell a round still open from an abandoned one.
    assert critic_marker.write_marker(repo / ".prawduct")
    return result


class TestAgentWorktreesAreNotThisTree:
    """The paired review runs in a worktree the host puts inside the checkout.
    Where the host has not excluded that folder for git, it read as a change to
    the reviewed tree and consolidation refused (#1364)."""

    def _add_worktree(self, repo: Path) -> None:
        _git(repo, "worktree", "add", "-q", "--detach", ".claude/worktrees/agent-x")

    def test_one_made_after_dispatch_is_no_change_to_any_reader(self, branch_repo, monkeypatch):
        _begin(branch_repo, "cumulative", monkeypatch, DEV)
        reviewed = evidence.capture_tree(branch_repo)["tree"]
        self._add_worktree(branch_repo)
        assert evidence.capture_tree(branch_repo)["tree"] == reviewed
        assert cc.no_judgeable_wip(branch_repo)
        _git(branch_repo, "add", "-A")  # what a builder commits is what was reviewed
        assert _git(branch_repo, "write-tree") == reviewed

    def test_one_left_from_before_does_not_hide_committed_work(self, branch_repo, monkeypatch):
        self._add_worktree(branch_repo)
        assert not cc.no_judgeable_wip(branch_repo)  # the fixture's clone does not exclude it
        manifest = _begin(branch_repo, "chunk", monkeypatch, RELEASED)["manifest"]
        assert "src/app.py" in manifest["files_changed"]

    def test_the_rule_is_added_once_and_keeps_what_the_file_held(self, branch_repo):
        exclude = branch_repo / ".git" / "info" / "exclude"
        exclude.write_text("local.bin")  # no newline at the end
        for _ in range(2):
            assert gitstate.ignore_agent_worktrees(branch_repo) is None
        assert exclude.read_text() == "local.bin\n**/.claude/worktrees/\n"

    def test_a_clone_that_ignores_it_already_is_left_alone(self, branch_repo):
        (branch_repo / ".gitignore").write_text(".claude/\n")
        exclude = branch_repo / ".git" / "info" / "exclude"
        before = exclude.read_bytes() if exclude.exists() else None
        assert gitstate.ignore_agent_worktrees(branch_repo) is None
        assert (exclude.read_bytes() if exclude.exists() else None) == before

    def test_a_gitignore_that_re_includes_it_is_said_and_adds_one_line(self, branch_repo):
        (branch_repo / ".gitignore").write_text(".claude/*\n!.claude/worktrees/\n")
        for _ in range(2):
            assert "re-includes" in gitstate.ignore_agent_worktrees(branch_repo)
        held = (branch_repo / ".git" / "info" / "exclude").read_bytes().splitlines()
        assert held.count(gitstate.AGENT_WORKTREES_RULE) == 1

    def test_it_is_added_before_the_stale_evidence_check(self, branch_repo, monkeypatch):
        seen = []
        monkeypatch.setattr(cc, "_stale_test_evidence", lambda d: seen.append(
            _git(d, "check-ignore", ".claude/worktrees/agent/")))
        cc.begin_review(branch_repo, "verify-resolutions", session_model="claude-opus-5-5")
        assert len(seen) == 1

    def test_failing_to_add_it_is_said_and_stops_nothing(self, branch_repo, monkeypatch):
        with monkeypatch.context() as m:
            m.setattr(gitstate, "git_common_dir", lambda _cwd: None)
            reason = gitstate.ignore_agent_worktrees(branch_repo)
        assert reason and "git directory" in reason
        monkeypatch.setattr(gitstate, "ignore_agent_worktrees", lambda _dir: reason)
        notes = _begin(branch_repo, "cumulative", monkeypatch, RELEASED)["notes"]
        assert any(".claude/worktrees/ may read as a change" in n for n in notes), notes


class TestDevelopmentBuild:
    def test_the_dev_suffix_is_what_makes_a_development_build(self):
        assert core.is_dev_version(DEV)
        assert core.is_dev_version("3.9.0-dev.12")
        assert not core.is_dev_version(RELEASED)
        # A tree with no VERSION file reads "dev" — not a version string at all,
        # so it is not a development build of one.
        assert not core.is_dev_version("dev")
        assert not core.is_dev_version(None)

    def test_contribution_buckets_ask_the_same_question(self):
        """One home: the contribution bucket and the pairing cannot disagree on
        which builds are development builds."""
        fact = {"actor": {"plugin": DEV}}
        assert contribution.contribution_bucket(fact).endswith("-dev")
        fact = {"actor": {"plugin": RELEASED}}
        assert not contribution.contribution_bucket(fact).endswith("-dev")


class TestPairingDecision:
    def test_final_never_pairs(self, tmp_path):
        """``final`` is an inner review the owner did not ask to pair: rare,
        and not where the Critic's correctness volume is."""
        paired, reason = cc.native_review_pairing(tmp_path, "final", version=DEV)
        assert not paired
        assert "final" in reason

    def test_every_chunk_review_pairs(self, tmp_path):
        assert cc.native_review_pairing(tmp_path, "chunk", version=DEV) == (True, "paired")

    @pytest.mark.parametrize("verified", ["cumulative", "chunk", "final"])
    def test_the_first_verify_round_of_a_run_of_fixes_pairs(self, tmp_path, verified):
        """The round that checks the fixes to a boundary or chunk review's
        findings (owner, 2026-12-25): the fix round the native review is kept on."""
        mode = cc.MODE_TOKEN_TO_VERBOSE[verified]
        assert cc.native_review_pairing(
            tmp_path, "verify-resolutions", version=DEV, verified_mode=mode,
        ) == (True, "paired")

    def test_a_verify_round_that_follows_a_verify_round_does_not_pair(self, tmp_path):
        """The native review raised as many blocking findings on a fifth fix
        round as on a first, so pairing every one left the loop with no end."""
        mode = cc.MODE_TOKEN_TO_VERBOSE["verify-resolutions"]
        paired, reason = cc.native_review_pairing(
            tmp_path, "verify-resolutions", version=DEV, verified_mode=mode,
        )
        assert not paired
        assert reason == cc.NATIVE_REVIEW_LATER_VERIFY
        assert "follows another verify-resolutions round" in reason

    @pytest.mark.parametrize("verified", [None, "", 7, "a mode nobody wrote"])
    def test_a_verified_review_whose_mode_cannot_be_read_still_pairs(self, tmp_path, verified):
        """Only a verified review known to be a verify round ends the pairing:
        an unreadable fact must not end the measurement silently."""
        assert cc.native_review_pairing(
            tmp_path, "verify-resolutions", version=DEV, verified_mode=verified,
        ) == (True, "paired")

    @pytest.mark.parametrize("mode", ["cumulative", "chunk"])
    def test_the_verified_review_matters_to_a_verify_round_only(self, tmp_path, mode):
        verify = cc.MODE_TOKEN_TO_VERBOSE["verify-resolutions"]
        assert cc.native_review_pairing(
            tmp_path, mode, version=DEV, verified_mode=verify,
        ) == (True, "paired")

    @pytest.mark.parametrize("mode", ["chunk", "verify-resolutions"])
    def test_an_inner_review_still_honours_release_and_opt_out(self, tmp_path, mode):
        assert not cc.native_review_pairing(tmp_path, mode, version=RELEASED)[0]
        (tmp_path / "project-state.yaml").write_text("native_review_pairing: false\n")
        assert not cc.native_review_pairing(tmp_path, mode, version=DEV)[0]

    def test_a_dev_cumulative_pairs(self, tmp_path):
        assert cc.native_review_pairing(tmp_path, "cumulative", version=DEV) == (True, "paired")

    def test_a_released_build_never_pairs(self, tmp_path):
        paired, reason = cc.native_review_pairing(tmp_path, "cumulative", version=RELEASED)
        assert not paired and "released" in reason

    @pytest.mark.parametrize(
        "line, paired",
        [
            ("native_review_pairing: false\n", False),
            ("native_review_pairing: False\n", False),
            ("native_review_pairing: true\n", True),
            # Only an explicit false opts out: the experiment is the default on
            # development builds, so a typo keeps it running rather than
            # silently ending the measurement.
            ("native_review_pairing: flase\n", True),
            ("other_key: false\n", True),
        ],
    )
    def test_only_an_explicit_false_opts_out(self, tmp_path, line, paired):
        (tmp_path / "project-state.yaml").write_text(line)
        got, reason = cc.native_review_pairing(tmp_path, "cumulative", version=DEV)
        assert got is paired
        if not paired:
            assert "native_review_pairing" in reason


class TestManifestBlock:
    def test_a_dev_cumulative_manifest_carries_the_native_review(self, branch_repo, monkeypatch):
        result = _begin(branch_repo, "cumulative", monkeypatch, DEV)
        manifest = result["manifest"]
        native = manifest["native_review"]
        base, head = manifest["base_commit"], manifest["head_commit"]
        assert native["skill"] == "code-review"
        assert native["level"] == "high"
        assert native["args"] == f"high {base}...{head}"
        # No `text_path`: the session-side home of the text was written here and
        # read by nothing — `record` derives it (`native_review.text_path`).
        assert "text_path" not in native
        assert native["dispatched_at"]
        # The wrapper runs on the reviewers' model: the native review runs on
        # its caller's model, so a fair comparison pins the two together.
        assert native["model"] == manifest["reviewer_model"]
        # The prompt is rendered once, here, and carries every value it names.
        for value in (native["args"], result["id"], str(branch_repo)):
            assert value in native["prompt"]
        # But never the text's home in the session's checkout: the wrapper runs
        # in a worktree of its own, where the harness refuses a Write to the
        # session's files (the first live run, 2026-11-15). It writes in its own
        # tree and `record` copies the text here (test_native_review_head.py).
        session_text = native_review.text_path(branch_repo / ".prawduct", result["id"])
        assert str(session_text) not in native["prompt"]
        assert cc.validate_manifest(manifest) == (True, "")

    def test_the_arguments_never_carry_a_fix_a_post_or_a_costly_level(self, branch_repo, monkeypatch):
        native = _begin(branch_repo, "cumulative", monkeypatch, DEV)["manifest"]["native_review"]
        tokens = native["args"].split()
        assert tokens[0] == "high"  # the level is always explicit, never remembered
        assert not set(tokens) & set(FORBIDDEN)

    def test_a_released_build_writes_no_block(self, branch_repo, monkeypatch):
        manifest = _begin(branch_repo, "cumulative", monkeypatch, RELEASED)["manifest"]
        assert "native_review" not in manifest

    def test_the_opt_out_writes_no_block(self, branch_repo, monkeypatch):
        (branch_repo / ".prawduct" / "project-state.yaml").write_text("native_review_pairing: false\n")
        manifest = _begin(branch_repo, "cumulative", monkeypatch, DEV)["manifest"]
        assert "native_review" not in manifest

    def test_a_dev_final_writes_no_block_and_says_nothing(self, branch_repo, monkeypatch):
        """``final`` reviews uncommitted work, so it has no head commit and would
        skip the block even if the mode guard were gone — the absent note is what
        tells the two apart: a final that the mode guard let through says it
        could not name a range."""
        (branch_repo / "src/app.py").write_text("x = 3\n")
        result = _begin(branch_repo, "final", monkeypatch, DEV)
        assert "native_review" not in result["manifest"]
        assert not [n for n in result["notes"] if "native review" in n], result["notes"]

    def test_the_dispatch_says_why_it_did_not_pair(self, branch_repo, monkeypatch):
        """A development build's boundary review that skips the pairing says so,
        because a silent skip reads as a native review that never landed."""
        (branch_repo / ".prawduct" / "project-state.yaml").write_text("native_review_pairing: false\n")
        notes = _begin(branch_repo, "cumulative", monkeypatch, DEV)["notes"]
        assert any("native review not paired" in n for n in notes), notes


class TestManifestValidation:
    def _manifest(self, branch_repo, monkeypatch) -> dict:
        return _begin(branch_repo, "cumulative", monkeypatch, DEV)["manifest"]

    @pytest.mark.parametrize("token", FORBIDDEN)
    def test_a_forbidden_argument_is_refused(self, branch_repo, monkeypatch, token):
        manifest = self._manifest(branch_repo, monkeypatch)
        manifest["native_review"]["args"] += f" {token}"
        ok, reason = cc.validate_manifest(manifest)
        assert not ok and "native_review" in reason

    @pytest.mark.parametrize("key", ["skill", "args", "level", "prompt", "dispatched_at"])
    def test_a_missing_field_is_refused(self, branch_repo, monkeypatch, key):
        manifest = self._manifest(branch_repo, monkeypatch)
        del manifest["native_review"][key]
        ok, reason = cc.validate_manifest(manifest)
        assert not ok and key in reason

    def test_a_block_without_text_path_is_accepted(self, branch_repo, monkeypatch):
        """`text_path` was required and read by nothing; a manifest restored
        from before its removal may still carry it, and is accepted too."""
        manifest = self._manifest(branch_repo, monkeypatch)
        manifest["native_review"].pop("text_path", None)
        assert cc.validate_manifest(manifest) == (True, "")
        manifest["native_review"]["text_path"] = "/somewhere/old.md"
        assert cc.validate_manifest(manifest) == (True, "")

    @pytest.mark.parametrize("key, bad", [("mode", "final"), ("mode", "bogus"), ("synthetic_range", "yes")])
    def test_a_mode_that_does_not_pair_or_a_non_boolean_range_kind_is_refused(
        self, branch_repo, monkeypatch, key, bad,
    ):
        manifest = self._manifest(branch_repo, monkeypatch)
        manifest["native_review"][key] = bad
        ok, reason = cc.validate_manifest(manifest)
        assert not ok and f"native_review.{key}" in reason

    @pytest.mark.parametrize("mode", ["cumulative", "chunk", "verify-resolutions"])
    def test_control_every_mode_that_pairs_is_valid(self, branch_repo, monkeypatch, mode):
        manifest = self._manifest(branch_repo, monkeypatch)
        manifest["native_review"].update(mode=mode, synthetic_range=True)
        assert cc.validate_manifest(manifest) == (True, "")

    def test_no_block_is_valid(self, branch_repo, monkeypatch):
        manifest = self._manifest(branch_repo, monkeypatch)
        del manifest["native_review"]
        assert cc.validate_manifest(manifest) == (True, "")


class TestDispatchLine:
    """The fork learns of the pairing from what ``critic-begin`` prints — pinned
    at the CLI, because the line is the wiring and a test of the renderer alone
    stays green with the print deleted."""

    @pytest.fixture
    def hook(self):
        import importlib.machinery
        import importlib.util

        path = ROOT / "bin" / "prawduct-hook"
        loader = importlib.machinery.SourceFileLoader("prawduct_hook_native_pairing", str(path))
        module = importlib.util.module_from_spec(
            importlib.util.spec_from_loader("prawduct_hook_native_pairing", loader)
        )
        loader.exec_module(module)
        return module

    def _dispatch(self, hook, repo, monkeypatch, capsys, version) -> "tuple[str, str]":
        monkeypatch.chdir(repo)
        monkeypatch.setattr(core, "PRAWDUCT_VERSION", version)
        rc = hook.cmd_critic_begin(
            repo, ["--mode", "cumulative", "--force", "--session-model", "claude-opus-5-5"]
        )
        captured = capsys.readouterr()
        assert rc == 0, captured.out + captured.err
        return captured.out, captured.err

    def test_a_paired_dispatch_prints_the_native_line(self, hook, branch_repo, monkeypatch, capsys):
        out, _err = self._dispatch(hook, branch_repo, monkeypatch, capsys, DEV)
        lines = [line for line in out.splitlines() if "native review paired" in line]
        assert len(lines) == 1, out
        assert "native_review.prompt" in lines[0]
        assert "general-purpose" in lines[0]

    def test_a_released_dispatch_prints_no_native_line(self, hook, branch_repo, monkeypatch, capsys):
        out, err = self._dispatch(hook, branch_repo, monkeypatch, capsys, RELEASED)
        assert "dispatched" in out  # the dispatch itself happened
        # Nothing new on either channel: dispatch notes go to stderr.
        assert "native review" not in out
        assert "native review" not in err

    def test_control_a_dev_opt_out_says_why_on_stderr(self, hook, branch_repo, monkeypatch, capsys):
        """Control for the stderr half above: the channel does carry the note
        when a development build's boundary review does not pair."""
        (branch_repo / ".prawduct" / "project-state.yaml").write_text("native_review_pairing: false\n")
        out, err = self._dispatch(hook, branch_repo, monkeypatch, capsys, DEV)
        assert "native review paired" not in out
        assert "native review not paired" in err


class TestNativeTextDoesNotVoidTheReview:
    """The wrapper writes the native text while the Critic's reviewers are still
    running. Consolidation refuses a tree changed since dispatch, exempting only
    prawduct's own session files by path — so the text's home must be one of
    them, or every paired review is refused on the experiment's own output."""

    def test_writing_the_native_text_leaves_the_dispatch_tree_unchanged(self, branch_repo, monkeypatch):
        manifest = _begin(branch_repo, "cumulative", monkeypatch, DEV)["manifest"]
        text = native_review.text_path(branch_repo / ".prawduct", manifest["id"])
        text.parent.mkdir(parents=True, exist_ok=True)
        text.write_text("Result:\n(none)\n")
        assert cc.tree_changed_since_dispatch(branch_repo, manifest) == ("unchanged", [])

    def test_control_a_product_file_written_mid_review_still_changes_it(self, branch_repo, monkeypatch):
        """Control: the exemption is the text's directory, not every new file."""
        manifest = _begin(branch_repo, "cumulative", monkeypatch, DEV)["manifest"]
        (branch_repo / "src" / "new.py").write_text("y = 1\n")
        status, paths = cc.tree_changed_since_dispatch(branch_repo, manifest)
        assert status == "changed" and "src/new.py" in paths

    def test_the_text_home_is_a_session_path(self):
        assert f".prawduct/{native_review.DIRNAME}/" in core.GITIGNORE_ENTRIES


# --- Chunk 02: the record, and the builder sees both lists -------------------

THREE = """Result:
(none)

```json
[
  {"file": "a.py", "line": 3, "summary": "SECRET-SUMMARY-ONE", "failure_scenario": "x"},
  {"file": "b.py", "line": 9, "summary": "SECRET-SUMMARY-TWO", "failure_scenario": "y"},
  {"file": "c.py", "summary": "SECRET-SUMMARY-THREE", "failure_scenario": "z"}
]
```
"""


class TestParseFindings:
    def test_a_json_array_wins_over_the_none_header(self):
        assert native_review.parse_findings(THREE) == [
            {"file": "a.py", "line": 3}, {"file": "b.py", "line": 9}, {"file": "c.py", "line": None},
        ]

    # Renegotiated at the boundary review (R-1): this case once read
    # "Result:\n(none)\n\nThe pass found nothing." and expected an empty run.
    # The wrapper writes what FOLLOWS `Result:`, so the host's header is the
    # text's first line — and the host prints that `(none)` on every result,
    # whatever the review found. A leading `(none)` is therefore no answer.
    def test_a_lone_none_is_an_empty_run(self):
        assert native_review.parse_findings("(none)\n") == []

    def test_the_host_header_alone_before_prose_is_not_countable(self):
        text = "(none)\n\nThe pass found one wrong condition in a.py and an unchecked None in b.py."
        assert native_review.parse_findings(text) is None

    # #1161: a wrapper that keeps the `Result:` line puts the host's header on
    # the SECOND line, where the first-line strip never looked.
    def test_a_kept_result_line_does_not_hide_the_host_header(self):
        text = "Result:\n(none)\n\nThe pass found one wrong condition in a.py."
        assert native_review.parse_findings(text) is None

    def test_a_result_line_and_header_on_one_line_is_still_the_header(self):
        assert native_review.parse_findings("Result: (none)\n\nThe pass found a bug in a.py.") is None

    @pytest.mark.parametrize("text", [
        "Result:\n\n(none)\n\nThe pass found a bug in a.py.",   # a blank line between them
        "Result: (none)\n\nThe pass found a bug in a.py.",       # one line
        "\n\nResult:\n(none)\n\nThe pass found a bug in a.py.",  # leading blank lines
    ])
    def test_every_layout_of_the_header_is_the_header(self, text):
        """The paired native review on #1161: the header's answer must not depend
        on its layout — each of these is header plus prose, so not countable."""
        assert native_review.parse_findings(text) is None

    @pytest.mark.parametrize("text", ["Result:\n(none)\n", "Result: (none)\n", "Result:\n\n(none)"])
    def test_every_layout_of_a_header_alone_is_an_empty_run(self, text):
        assert native_review.parse_findings(text) == []

    def test_a_kept_result_line_with_nothing_after_the_header_is_an_empty_run(self):
        assert native_review.parse_findings("Result:\n(none)\n") == []

    def test_the_reviews_own_none_after_the_header_is_an_empty_run(self):
        assert native_review.parse_findings("(none)\n\nI read the diff once.\n\n(none)\n") == []

    def test_prose_is_not_countable(self):
        """Control for the line above: prose with no ``(none)`` line and no array
        is unknown, never a guessed zero."""
        assert native_review.parse_findings("I looked at the diff and it seemed fine (none found).") is None

    def test_an_array_of_non_objects_is_not_findings(self):
        assert native_review.parse_findings("see [1, 2, 3] in the range") is None


def _paired(repo: Path, monkeypatch) -> dict:
    return _begin(repo, "cumulative", monkeypatch, DEV)


def _ledger_events(repo: Path, kind: str) -> list[dict]:
    path = repo / ".prawduct" / ".governance-ledger.jsonl"
    if not path.is_file():
        return []
    events = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    return [e for e in events if e.get("event") == kind]


class TestRecord:
    def test_dispatch_writes_the_sidecar_record_reads(self, branch_repo, monkeypatch):
        result = _paired(branch_repo, monkeypatch)
        sidecar = json.loads(native_review.sidecar_path(branch_repo / ".prawduct", result["id"]).read_text())
        manifest = result["manifest"]
        assert sidecar["review_id"] == result["id"]
        assert sidecar["args"] == manifest["native_review"]["args"]
        assert sidecar["head_tree"] == manifest["head_tree"]
        assert sidecar["model"]  # the block's, else the session's the wrapper inherits

    def test_record_appends_one_event_with_counts_and_no_text(self, branch_repo, monkeypatch):
        result = _paired(branch_repo, monkeypatch)
        pd = branch_repo / ".prawduct"
        native_review.text_path(pd, result["id"]).write_text(THREE)
        rc, message = native_review.record(branch_repo, pd, result["id"])
        assert rc == 0, message
        assert "3 finding(s)" in message
        [event] = _ledger_events(branch_repo, "native.review")
        # Every ledger reader, older builds included, takes a
        # `review.*` event with a `review` payload as a Critic review — this one
        # must look like neither, so those readers skip it as unknown.
        assert not event["event"].startswith("review.") and "review" not in event
        assert event["actor"]["role"] == "native"
        review = event["native"]
        assert review["critic_review_id"] == result["id"]
        assert review["findings"] == [
            {"file": "a.py", "line": 3}, {"file": "b.py", "line": 9}, {"file": "c.py", "line": None},
        ]
        assert review["findings_parsed"] is True
        assert review["level"] == "high"
        assert review["head_tree"] == result["manifest"]["head_tree"]
        # The clock is code's: the dispatch stamp critic-begin wrote.
        assert event["dispatched_at"] == result["manifest"]["native_review"]["dispatched_at"]
        # No finding text in the ledger — not in the event, not anywhere in the file.
        ledger_text = (pd / ".governance-ledger.jsonl").read_text()
        assert "SECRET-SUMMARY" not in ledger_text
        # No fact_id: the native row must never join the Critic's dispositions.
        assert "fact_id" not in review

    def test_the_recorded_interval_is_measured_on_the_suites_one_clock(self, branch_repo, monkeypatch):
        """The dispatch stamp, the event's `ts` and the recorded duration share one clock, so
        the interval a reader measures from the event is the run's span and agrees with
        `duration_seconds`. With the dispatch stamp on another clock the interval is
        negative, which reads as "not measured"."""
        from conftest import set_suite_clock
        from lib import review_dispatch

        result = _paired(branch_repo, monkeypatch)
        pd = branch_repo / ".prawduct"
        native_review.text_path(pd, result["id"]).write_text(THREE)
        set_suite_clock(monkeypatch, 90)
        assert native_review.record(branch_repo, pd, result["id"])[0] == 0
        [event] = _ledger_events(branch_repo, "native.review")
        assert review_dispatch.event_interval_seconds(event) == 90.0
        assert event["duration_seconds"] == 90.0

    def test_record_is_idempotent(self, branch_repo, monkeypatch):
        result = _paired(branch_repo, monkeypatch)
        pd = branch_repo / ".prawduct"
        native_review.text_path(pd, result["id"]).write_text(THREE)
        assert native_review.record(branch_repo, pd, result["id"])[0] == 0
        rc, message = native_review.record(branch_repo, pd, result["id"])
        assert rc == 0 and "already recorded" in message
        assert len(_ledger_events(branch_repo, "native.review")) == 1

    def test_prose_records_as_not_countable(self, branch_repo, monkeypatch):
        result = _paired(branch_repo, monkeypatch)
        pd = branch_repo / ".prawduct"
        native_review.text_path(pd, result["id"]).write_text("It reads fine to me.")
        rc, message = native_review.record(branch_repo, pd, result["id"])
        assert rc == 0 and "not countable" in message
        [event] = _ledger_events(branch_repo, "native.review")
        assert event["native"]["findings_parsed"] is False

    def test_record_works_after_consolidation_removed_the_manifest(self, branch_repo, monkeypatch):
        """The native run may finish after the Critic consolidates, which deletes
        the manifest — the sidecar is what record reads."""
        result = _paired(branch_repo, monkeypatch)
        pd = branch_repo / ".prawduct"
        cc.remove_partials(pd)
        assert not cc.manifest_path(pd).exists()
        native_review.text_path(pd, result["id"]).write_text(THREE)
        assert native_review.record(branch_repo, pd, result["id"])[0] == 0

    def test_nothing_to_record_is_refused_with_its_reason(self, branch_repo, monkeypatch):
        result = _paired(branch_repo, monkeypatch)
        pd = branch_repo / ".prawduct"
        rc, reason = native_review.record(branch_repo, pd, result["id"])
        assert rc == 1 and "has not been written" in reason
        rc, reason = native_review.record(branch_repo, pd, "rev-20990101T000000Z-deadbeef")
        assert rc == 1 and "no paired native review" in reason
        assert _ledger_events(branch_repo, "native.review") == []

    @pytest.mark.parametrize("bad", ["../manifest", "rev-1/../../x", "", "rev-a.b"])
    def test_an_id_that_could_leave_the_directory_is_refused(self, tmp_path, bad):
        rc, reason = native_review.record(tmp_path, tmp_path, bad)
        assert rc == 1 and "not a review id" in reason
        rc, reason = native_review.show(tmp_path, bad)
        assert rc == 1 and "not a review id" in reason


class TestShow:
    def test_show_prints_the_newest_text_by_default(self, tmp_path):
        d = tmp_path / native_review.DIRNAME
        d.mkdir()
        old, new = d / "rev-1.md", d / "rev-2.md"
        old.write_text("OLD TEXT")
        new.write_text("NEW TEXT")
        import os
        os.utime(old, (1, 1))
        rc, out = native_review.show(tmp_path)
        assert rc == 0 and "NEW TEXT" in out and "OLD TEXT" not in out
        rc, out = native_review.show(tmp_path, "rev-1")
        assert rc == 0 and "OLD TEXT" in out

    def test_a_missing_text_says_it_may_still_be_running(self, tmp_path):
        rc, reason = native_review.show(tmp_path, "rev-9")
        assert rc == 1 and "still be running" in reason


class TestLedgerKind:
    def test_review_native_cannot_be_hand_appended(self, tmp_path, capsys):
        (tmp_path / ".prawduct").mkdir()
        rc = ledger.ledger_append(tmp_path, ["--event", "native.review"])
        assert rc == 1
        assert "native-review record" in capsys.readouterr().err
        assert "native.review" not in ledger._cli_appendable()

    def test_review_stats_reports_native_runs_apart_and_in_no_critic_total(self, branch_repo, monkeypatch):
        """Renegotiated in Chunk 03: Chunk 02 let the native event read as a role
        in the Critic's grouping, and so into `overall`, the stage and span rows
        and every other Critic total — a boundary review's yield inflated by a
        second instrument. The contract now: a native run moves no Critic figure
        and is reported on its own."""
        TestNextAction()._consolidate(branch_repo, monkeypatch)
        assert cc.consolidate(branch_repo, trigger="explicit") == 0

        def stats() -> dict:
            out = run_hook("review-stats", "--json", cwd=branch_repo)
            assert out.returncode == 0, out.stderr
            return json.loads(out.stdout)

        before = stats()
        assert before["events_total"] == 1  # the Critic's review, read
        assert before["native_review"]["runs"] == 0
        pd = branch_repo / ".prawduct"
        review_id = json.loads((pd / ".critic-findings.json").read_text())["fact_id"]
        native_review.text_path(pd, review_id).write_text(THREE)
        assert native_review.record(branch_repo, pd, review_id)[0] == 0
        after = stats()
        for key in ("events_total", "overall", "by_role_model_mode", "by_stage", "by_span", "by_scope"):
            assert after[key] == before[key], key
        assert after["skipped"] == before["skipped"]  # neither dropped nor misread
        assert after["native_review"]["runs"] == 1
        assert after["native_review"]["findings"] == 3
        assert after["native_review"]["countable_runs"] == 1
        human = run_hook("review-stats", cwd=branch_repo).stdout
        # Renegotiated with the inner sample: one line per stage, since pooled
        # inner and boundary runs give a median that describes neither.
        assert "native review, boundary (paired, #1130; in no total here): 1 run(s)" in human, human
        assert after["native_review"]["by_stage"]["boundary"]["runs"] == 1


class TestNextAction:
    """The builder's one travelling sentence names the native list (#1130 step 4)."""

    def _consolidate(self, repo: Path, monkeypatch) -> dict:
        result = _paired(repo, monkeypatch)
        manifest = result["manifest"]
        assert manifest["roster"] == ["reviewer"], manifest["roster"]
        partial = {
            "role": "reviewer", "goals": "1-7", "dispatch_id": result["id"],
            "commit_reviewed": manifest["commit_reviewed"], "model": "opus",
            "duration_seconds": 60, "findings": [], "summary": "clean",
        }
        (repo / manifest["rendezvous"]["reviewer"]["partial"]).write_text(json.dumps(partial))
        return result

    def _next_action(self, repo: Path) -> str:
        return json.loads((repo / ".prawduct" / ".critic-findings.json").read_text())["next_action"]

    def test_an_unlanded_native_review_is_named_without_going_stale(self, branch_repo, monkeypatch):
        """The record outlives the moment it was written (the next session's
        briefing reads it), so it says the run MAY still be running — never that
        it is."""
        result = self._consolidate(branch_repo, monkeypatch)
        assert cc.consolidate(branch_repo, trigger="explicit") == 0
        sentence = self._next_action(branch_repo)
        assert "native review" in sentence and "may still be running" in sentence
        assert "is still running" not in sentence
        assert f"native-review show {result['id']}" in sentence

    def test_a_landed_native_review_is_counted(self, branch_repo, monkeypatch):
        result = self._consolidate(branch_repo, monkeypatch)
        native_review.text_path(branch_repo / ".prawduct", result["id"]).write_text(THREE)
        assert cc.consolidate(branch_repo, trigger="explicit") == 0
        sentence = self._next_action(branch_repo)
        assert "(3 finding(s))" in sentence and "still running" not in sentence

    def test_the_record_rendered_from_the_fact_names_it_too(self, branch_repo, monkeypatch):
        """The clause belongs to the record, so a clone that
        re-renders `.critic-findings.json` from the fact (`derive_branch_cache`)
        tells its builder the same thing consolidation did."""
        result = self._consolidate(branch_repo, monkeypatch)
        pd = branch_repo / ".prawduct"
        native_review.text_path(pd, result["id"]).write_text(THREE)
        assert cc.consolidate(branch_repo, trigger="explicit") == 0
        (pd / ".critic-findings.json").unlink()
        from lib import evidence

        facts = evidence.read_facts(branch_repo)["facts"]
        head = result["manifest"]["commit_reviewed"]
        derived = cc.derive_branch_cache(pd, facts, [head])
        assert derived["status"] == "derived", derived
        assert "(3 finding(s))" in self._next_action(branch_repo)

    def test_a_landed_text_that_is_not_countable_says_so(self, branch_repo, monkeypatch):
        """#1161: "may still be running" is false once the text has landed; a text
        that holds no countable answer says it landed and is not countable."""
        result = self._consolidate(branch_repo, monkeypatch)
        native_review.text_path(branch_repo / ".prawduct", result["id"]).write_text(
            "(none)\n\nI looked at the diff; two things worried me."
        )
        assert cc.consolidate(branch_repo, trigger="explicit") == 0
        sentence = self._next_action(branch_repo)
        assert "(landed, not countable)" in sentence and "may still be running" not in sentence

    def test_a_text_that_cannot_be_read_is_not_called_running(self, branch_repo, monkeypatch):
        result = self._consolidate(branch_repo, monkeypatch)
        native_review.text_path(branch_repo / ".prawduct", result["id"]).mkdir()  # exists, unreadable
        assert cc.consolidate(branch_repo, trigger="explicit") == 0
        sentence = self._next_action(branch_repo)
        assert "(text unreadable)" in sentence and "may still be running" not in sentence

    def test_a_text_with_bad_bytes_neither_breaks_record_nor_consolidate(self, branch_repo, monkeypatch):
        """The text is model output; one undecodable byte
        must not make every retry fail."""
        result = self._consolidate(branch_repo, monkeypatch)
        pd = branch_repo / ".prawduct"
        native_review.text_path(pd, result["id"]).write_bytes(b"(none)\n\n\xff\xfe broken\n\n(none)\n")
        assert cc.consolidate(branch_repo, trigger="explicit") == 0
        assert "(0 finding(s))" in self._next_action(branch_repo)
        assert native_review.record(branch_repo, pd, result["id"])[0] == 0

    def test_control_an_unpaired_review_says_nothing(self, branch_repo, monkeypatch):
        (branch_repo / ".prawduct" / "project-state.yaml").write_text("native_review_pairing: false\n")
        self._consolidate(branch_repo, monkeypatch)
        assert cc.consolidate(branch_repo, trigger="explicit") == 0
        assert "native review" not in self._next_action(branch_repo)


class TestUntrackedFootprint:
    def test_a_paired_review_leaves_nothing_for_git_to_see(self, branch_repo, monkeypatch):
        """In a repo whose ``.gitignore`` knows nothing of the native reviews —
        any repo before ``update-gitignore`` — the sidecar and the text stay out
        of ``git status``, so no ``git add -A`` commits them."""
        assert not (branch_repo / ".gitignore").exists()
        result = _paired(branch_repo, monkeypatch)
        pd = branch_repo / ".prawduct"
        native_review.text_path(pd, result["id"]).write_text(THREE)
        status = _git(branch_repo, "status", "--porcelain", "--untracked-files=all")
        assert ".native-reviews" not in status, status
        # Control: the same status call does see an ordinary untracked file.
        (pd / "note.txt").write_text("x")
        assert ".prawduct/note.txt" in _git(branch_repo, "status", "--porcelain", "--untracked-files=all")


class TestRecordCommandBinary:
    def test_the_wrapper_records_with_the_binary_that_dispatched(self, branch_repo, monkeypatch):
        """The sidecar's writer and reader must be one build: the prompt names the
        dispatching plugin's own hook, never whatever `prawduct-hook` PATH finds
        (a framework checkout and its installed plugin differ)."""
        result = _paired(branch_repo, monkeypatch)
        command = cc.native_review_record_command(result["id"])
        assert str(core.FRAMEWORK_DIR / "bin" / "prawduct-hook") in command
        assert command.endswith(f"native-review record {result['id']}")
        prompt = result["manifest"]["native_review"]["prompt"]
        assert command in prompt
        # Control: the PATH form is not what the prompt carries.
        assert f"`prawduct-hook native-review record {result['id']}`" not in prompt


class TestSidecarFailure:
    def test_an_unwritable_sidecar_costs_a_note_not_the_review(self, branch_repo, monkeypatch):
        def boom(*_a, **_k):
            raise OSError("disk full")

        monkeypatch.setattr(native_review, "write_dispatch", boom)
        result = _paired(branch_repo, monkeypatch)
        assert result["status"] == "ok"
        assert "native_review" in result["manifest"]
        assert any("dispatch record was not written" in n and "disk full" in n for n in result["notes"]), result["notes"]


# --- Inner reviews (#1166, #1355) --------------------------------------------------


def _inner(repo: Path, monkeypatch, mode: str = "chunk") -> dict:
    """An inner review of a dirty working tree: the shape most inner
    reviews have, with no head commit to name."""
    (repo / "src/app.py").write_text("x = 3\n")
    (repo / "src/new.py").write_text("y = 1\n")  # untracked: the Critic's capture takes it in
    return _begin(repo, mode, monkeypatch, DEV)


def _range(args: str) -> "tuple[str, str]":
    level, span = args.split()
    assert level == "high"
    base, head = span.split("...")
    return base, head


class TestInnerRange:
    def test_a_dirty_tree_range_diffs_to_exactly_the_reviewed_interval(self, branch_repo, monkeypatch):
        """The native review takes a commit range and an inner review usually
        reads a working tree; the range must still be the Critic's interval,
        untracked files included."""
        result = _inner(branch_repo, monkeypatch)
        manifest = result["manifest"]
        assert manifest["head_commit"] is None  # the shape that needed naming
        base, head = _range(manifest["native_review"]["args"])
        assert manifest["native_review"]["synthetic_range"] is True
        assert _git(branch_repo, "diff", f"{base}...{head}") == _git(
            branch_repo, "diff", manifest["base_tree"], manifest["head_tree"]
        )
        changed = _git(branch_repo, "diff", "--name-only", f"{base}...{head}").split()
        assert sorted(changed) == ["src/app.py", "src/new.py"]

    def test_naming_the_range_moves_no_ref_index_or_file(self, branch_repo, monkeypatch):
        """An independent reviewer never mutates the session it reviews: the two
        commits are unreachable objects, nothing else."""
        (branch_repo / "src/app.py").write_text("x = 3\n")
        before = (
            _git(branch_repo, "for-each-ref"), _git(branch_repo, "rev-parse", "HEAD"),
            _git(branch_repo, "status", "--porcelain", "--untracked-files=all", "--", "src"),
            _git(branch_repo, "stash", "list"),
        )
        manifest = _inner(branch_repo, monkeypatch)["manifest"]
        # `_inner` wrote src/new.py, so the status after it differs by that file alone.
        after = (
            _git(branch_repo, "for-each-ref"), _git(branch_repo, "rev-parse", "HEAD"),
            _git(branch_repo, "status", "--porcelain", "--untracked-files=all", "--", "src"),
            _git(branch_repo, "stash", "list"),
        )
        assert before[:2] == after[:2] and before[3] == after[3]
        status = lambda out: {line.strip() for line in out.splitlines()}  # noqa: E731
        assert status(after[2]) == status(before[2]) | {"?? src/new.py"}
        _base, head = _range(manifest["native_review"]["args"])
        assert _git(branch_repo, "branch", "--contains", head) == ""

    def test_a_base_with_no_commit_is_named_from_its_tree(self, branch_repo):
        """``verify-resolutions`` after a ``chunk`` review starts from a dirty
        tree the earlier review saw, which no commit holds."""
        (branch_repo / "src/app.py").write_text("x = 5\n")
        base_tree = _git(branch_repo, "write-tree")  # index unchanged: HEAD's tree
        _git(branch_repo, "add", "src/app.py")
        mid_tree = _git(branch_repo, "write-tree")
        (branch_repo / "src/app.py").write_text("x = 6\n")
        _git(branch_repo, "add", "src/app.py")
        head_tree = _git(branch_repo, "write-tree")
        _git(branch_repo, "reset", "--quiet")
        got = cc.native_review_range(branch_repo, None, mid_tree, None, head_tree, "rev-t")
        assert got["status"] == "ok", got
        assert got["synthetic"] is True
        assert _git(branch_repo, "diff", f"{got['base']}...{got['head']}") == _git(
            branch_repo, "diff", mid_tree, head_tree
        )
        assert base_tree != mid_tree  # the fixture's base really is no commit's tree

    def test_real_commits_are_passed_through(self, branch_repo):
        base = _git(branch_repo, "rev-parse", "main")
        head = _git(branch_repo, "rev-parse", "HEAD")
        got = cc.native_review_range(branch_repo, base, "t", head, "t", "rev-t")
        assert got == {"status": "ok", "base": base, "head": head, "synthetic": False}

    def test_a_range_that_cannot_be_named_is_a_note_not_an_error(self, branch_repo, monkeypatch):
        monkeypatch.setattr(
            cc, "native_review_range", lambda *_a: {"status": "error", "reason": "commit-tree failed"}
        )
        result = _inner(branch_repo, monkeypatch)
        assert "native_review" not in result["manifest"]
        assert any("native review not paired" in n and "commit-tree failed" in n for n in result["notes"])

    def test_a_bad_tree_reports_why(self, branch_repo):
        got = cc.native_review_range(branch_repo, None, "0" * 40, None, "0" * 40, "rev-t")
        assert got["status"] == "error" and got["reason"]

    def test_control_an_opted_out_inner_review_writes_and_says_nothing(self, branch_repo, monkeypatch):
        (branch_repo / ".prawduct" / "project-state.yaml").write_text("native_review_pairing: false\n")
        (branch_repo / "src/app.py").write_text("x = 3\n")
        result = _begin(branch_repo, "chunk", monkeypatch, DEV)
        assert "native_review" not in result["manifest"]
        assert not [n for n in result["notes"] if "native review" in n], result["notes"]
        assert not native_review.reviews_dir(branch_repo / ".prawduct").exists()


class TestInnerRecord:
    def test_the_event_says_what_kind_of_review_it_was_paired_with(self, branch_repo, monkeypatch):
        result = _inner(branch_repo, monkeypatch, "chunk")
        pd = branch_repo / ".prawduct"
        native_review.text_path(pd, result["id"]).write_text(THREE)
        assert native_review.record(branch_repo, pd, result["id"])[0] == 0
        [event] = _ledger_events(branch_repo, "native.review")
        assert event["native"]["mode"] == "chunk"
        assert event["native"]["stage"] == "inner"
        assert event["native"]["synthetic_range"] is True
        assert event["native"]["tree_moved"] is False

    def test_a_boundary_event_is_unchanged(self, branch_repo, monkeypatch):
        result = _paired(branch_repo, monkeypatch)
        pd = branch_repo / ".prawduct"
        native_review.text_path(pd, result["id"]).write_text(THREE)
        assert native_review.record(branch_repo, pd, result["id"])[0] == 0
        [event] = _ledger_events(branch_repo, "native.review")
        assert (event["native"]["mode"], event["native"]["stage"]) == ("cumulative", "boundary")
        assert event["native"]["synthetic_range"] is False

    def test_an_edit_to_a_reviewed_file_before_the_record_is_noted(self, branch_repo, monkeypatch):
        """The native review reads source from the working tree, and an inner
        Critic pass finishes well before it: a builder fixing a reviewed file in
        between changes what the native run read."""
        result = _inner(branch_repo, monkeypatch)
        pd = branch_repo / ".prawduct"
        native_review.text_path(pd, result["id"]).write_text(THREE)
        (branch_repo / "src/app.py").write_text("x = 4\n")
        assert native_review.record(branch_repo, pd, result["id"])[0] == 0
        [event] = _ledger_events(branch_repo, "native.review")
        assert event["native"]["tree_moved"] is True

    def test_control_an_edit_outside_the_interval_is_not_a_move(self, branch_repo, monkeypatch):
        result = _inner(branch_repo, monkeypatch)
        pd = branch_repo / ".prawduct"
        native_review.text_path(pd, result["id"]).write_text(THREE)
        (branch_repo / "README.md").write_text("unrelated\n")
        assert native_review.record(branch_repo, pd, result["id"])[0] == 0
        [event] = _ledger_events(branch_repo, "native.review")
        assert event["native"]["tree_moved"] is False

    def test_an_edit_to_a_reviewed_doc_is_a_move(self, branch_repo, monkeypatch):
        """The native review reads docs too: a plain doc in the interval, edited
        before the run lands, is a move even though it is not judgeable."""
        (branch_repo / "docs").mkdir()
        (branch_repo / "docs/guide.md").write_text("one\n")
        result = _inner(branch_repo, monkeypatch)
        pd = branch_repo / ".prawduct"
        native_review.text_path(pd, result["id"]).write_text(THREE)
        (branch_repo / "docs/guide.md").write_text("two\n")
        assert native_review.record(branch_repo, pd, result["id"])[0] == 0
        [event] = _ledger_events(branch_repo, "native.review")
        assert event["native"]["tree_moved"] is True

    def test_control_a_prawduct_record_written_during_the_run_is_not_a_move(self, branch_repo, monkeypatch):
        """Consolidation and the builder write `.prawduct/` during any review;
        this fixture tracks it (no `.gitignore`), so the record is in the
        reviewed interval."""
        (branch_repo / ".prawduct" / "notes.md").write_text("one\n")
        result = _inner(branch_repo, monkeypatch)
        pd = branch_repo / ".prawduct"
        native_review.text_path(pd, result["id"]).write_text(THREE)
        (pd / "notes.md").write_text("two\n")
        assert native_review.record(branch_repo, pd, result["id"])[0] == 0
        [event] = _ledger_events(branch_repo, "native.review")
        assert event["native"]["tree_moved"] is False

    def test_a_sidecar_from_before_the_inner_sample_records_as_boundary(self, branch_repo, monkeypatch):
        """A native run in flight across the upgrade has a sidecar with no mode
        or stage; every such run was a boundary pairing."""
        result = _paired(branch_repo, monkeypatch)
        pd = branch_repo / ".prawduct"
        path = native_review.sidecar_path(pd, result["id"])
        sidecar = json.loads(path.read_text())
        for key in ("mode", "stage", "synthetic_range"):
            sidecar.pop(key)
        path.write_text(json.dumps(sidecar))
        native_review.text_path(pd, result["id"]).write_text(THREE)
        assert native_review.record(branch_repo, pd, result["id"])[0] == 0
        [event] = _ledger_events(branch_repo, "native.review")
        assert (event["native"]["mode"], event["native"]["stage"]) == ("cumulative", "boundary")
        assert event["native"]["synthetic_range"] is False


class TestInnerRunIsNotPutToTheBuilder:
    def test_an_inner_run_adds_no_clause(self, branch_repo, monkeypatch):
        """A second, unrated list beside an inner pass would manufacture rounds;
        the boundary pairing puts the same code's native findings to the builder."""
        result = _inner(branch_repo, monkeypatch)
        pd = branch_repo / ".prawduct"
        native_review.text_path(pd, result["id"]).write_text(THREE)
        assert native_review.next_action_clause(pd, result["id"]) == ""
        # Still readable on request.
        rc, text = native_review.show(pd, result["id"])
        assert rc == 0 and "SECRET-SUMMARY-ONE" in text

    def test_a_sidecar_that_cannot_be_read_still_names_the_list(self, branch_repo, monkeypatch):
        """Only a sidecar that says inner silences the clause: one that exists
        and cannot be read still means a native list was dispatched."""
        result = _paired(branch_repo, monkeypatch)
        pd = branch_repo / ".prawduct"
        native_review.text_path(pd, result["id"]).write_text(THREE)
        native_review.sidecar_path(pd, result["id"]).write_text("{truncated")
        assert "(3 finding(s))" in native_review.next_action_clause(pd, result["id"])

    def test_control_a_boundary_run_adds_its_clause(self, branch_repo, monkeypatch):
        result = _paired(branch_repo, monkeypatch)
        pd = branch_repo / ".prawduct"
        native_review.text_path(pd, result["id"]).write_text(THREE)
        assert "(3 finding(s))" in native_review.next_action_clause(pd, result["id"])


class TestReviewStatsByStage:
    def _event(self, stage, seconds, findings):
        native = {"findings": [{"file": "a.py", "line": 1}] * findings, "findings_parsed": True}
        if stage is not None:
            native["stage"] = stage
        return {"event": "native.review", "native": native, "duration_seconds": seconds}

    def test_inner_and_boundary_runs_are_reported_apart(self, monkeypatch):
        from lib import telemetry

        monkeypatch.setattr(telemetry, "_measured_duration", lambda e: e["duration_seconds"])
        block = telemetry._native_block([
            self._event("inner", 60, 1), self._event("boundary", 300, 4), self._event(None, 280, 2),
        ])
        assert block["runs"] == 3
        # An event from before the stage was recorded is a boundary run.
        assert block["by_stage"]["boundary"]["runs"] == 2
        assert block["by_stage"]["boundary"]["findings"] == 6
        assert block["by_stage"]["inner"]["runs"] == 1
        assert block["by_stage"]["inner"]["duration_measured"]["median_seconds"] == 60
        lines = telemetry._native_line(block)
        assert [line.split(" (")[0] for line in lines] == ["native review, boundary", "native review, inner"]


class TestTreePins:
    """A native run's reviewed trees are pinned, so `git gc` cannot prune them
    before the experiment's blind verification reads the code at them (#1174).

    A dirty working tree's tree is written through a temporary index, so nothing
    else references it; git prunes an unreferenced object after gc.pruneExpire."""

    @staticmethod
    def _kind(repo: Path, sha: str) -> str:
        import subprocess  # noqa: PLC0415 — only this class reads object kinds directly

        return subprocess.run(  # noqa: S603 — list-form argv, no shell (project preference)
            ["git", "-C", str(repo), "cat-file", "-t", sha], capture_output=True, text=True,
        ).stdout.strip()

    def _recorded(self, repo, monkeypatch):
        result = _inner(repo, monkeypatch)
        pd = repo / ".prawduct"
        native_review.text_path(pd, result["id"]).write_text(THREE)
        rc, message = native_review.record(repo, pd, result["id"])
        assert rc == 0, message
        [event] = _ledger_events(repo, "native.review")
        self.message = message
        return result, event["native"]

    def test_record_pins_both_trees(self, branch_repo, monkeypatch):
        result, native = self._recorded(branch_repo, monkeypatch)
        assert "could not be pinned" not in self.message
        # Read from the refs, never stored: a later pin is never contradicted.
        assert "trees_pinned" not in native
        for name in ("base", "head"):
            ref = f"{native_review.PIN_PREFIX}/{result['id']}/{name}"
            assert _git(branch_repo, "rev-parse", ref) == native[f"{name}_tree"]

    @staticmethod
    def _collect(repo: Path) -> None:
        """Keep what is reachable and drop the rest, as `git gc --prune=now` does. `gc` and
        `prune` read the clock for their expiry; `repack -a -d` leaves only reachable objects."""
        _git(repo, "repack", "-a", "-d", "--quiet")

    def test_a_pinned_tree_survives_gc_and_an_unpinned_one_does_not(self, branch_repo, monkeypatch):
        result, native = self._recorded(branch_repo, monkeypatch)
        head = native["head_tree"]
        self._collect(branch_repo)
        assert self._kind(branch_repo, head) == "tree", "the pin must keep the reviewed tree"
        # The control: drop the pins and the same tree goes, which is the risk.
        for name in ("base", "head"):
            _git(branch_repo, "update-ref", "-d", f"{native_review.PIN_PREFIX}/{result['id']}/{name}")
        self._collect(branch_repo)
        assert self._kind(branch_repo, head) != "tree", "without the pin nothing references the tree"

    def test_a_record_already_made_still_pins(self, branch_repo, monkeypatch):
        # Re-running record is how a run recorded before pins existed gets one.
        result, native = self._recorded(branch_repo, monkeypatch)
        ref = f"{native_review.PIN_PREFIX}/{result['id']}/head"
        _git(branch_repo, "update-ref", "-d", ref)
        rc, message = native_review.record(branch_repo, branch_repo / ".prawduct", result["id"])
        assert rc == 0 and "already recorded" in message
        assert _git(branch_repo, "rev-parse", ref) == native["head_tree"]

    def test_a_pin_that_fails_never_blocks_the_record(self, branch_repo, monkeypatch):
        from lib import evidence  # noqa: PLC0415 — native_review imports it lazily, so patch its home

        real = evidence.run_git

        def failing(project_dir, *args, **kw):
            if args and args[0] == "update-ref":
                return 1, "", "locked"
            return real(project_dir, *args, **kw)

        monkeypatch.setattr(evidence, "run_git", failing)
        result, _native = self._recorded(branch_repo, monkeypatch)
        assert "could not be pinned" in self.message, "the one line the wrapper reports must say so"
        # The re-run is the remedy the message names; it says so again while the pin still fails.
        rc, again = native_review.record(branch_repo, branch_repo / ".prawduct", result["id"])
        assert rc == 0 and "already recorded" in again and "could not be pinned" in again

    def test_an_unsafe_review_id_pins_nothing(self, branch_repo):
        # A name git accepts as a ref path but that is no review id: without the
        # check it would write refs/prawduct/native-trees/heads/main/{base,head}.
        tree = _git(branch_repo, "rev-parse", "HEAD^{tree}")
        assert native_review.pin_trees(branch_repo, "heads/main", tree, tree) is False
        listed = _git(branch_repo, "for-each-ref", "--format=%(refname)", native_review.PIN_PREFIX)
        assert listed == "", listed


# --- The wrapper rates its own findings (#1355 decision 2) ------------------------------------


def _critic_partials(repo: Path, manifest: dict) -> None:
    """One finding and one observation per roster role, written where the
    manifest's reviewers write theirs."""
    pd = repo / ".prawduct"
    for role in manifest["roster"]:
        cc.partial_path(pd, role, manifest["id"]).write_text(json.dumps({
            "role": role, "goals": ["Nothing Is Broken"], "dispatch_id": manifest["id"],
            "commit_reviewed": manifest["commit_reviewed"], "summary": "s",
            "findings": [{"name": f"{role}-FINDING", "goal": "Nothing Is Broken", "severity": "warning",
                          "recommendation": "fix it", "files": ["src/app.py"]}],
            "observations": [{"name": f"{role}-OBSERVATION", "goal": "Nothing Is Missing",
                              "recommendation": "consider it"}],
        }))


def _rated(manifest: dict, *, findings=None, observations=None) -> dict:
    return {
        "role": "native", "goals": list(cc.NATIVE_GOALS), "dispatch_id": manifest["id"],
        "commit_reviewed": manifest["commit_reviewed"], "summary": "rated",
        "findings": findings if findings is not None else [
            {"native_index": 1, "name": "one", "goal": "Nothing Is Broken", "severity": "blocking",
             "recommendation": "it crashes on x", "files": ["a.py"]},
        ],
        "observations": observations if observations is not None else [
            {"native_index": 2, "name": "two", "goal": "Nothing Is Missing", "recommendation": "style"},
            {"native_index": 3, "name": "three", "goal": "Nothing Is Unintended", "recommendation": "hypothetical",
             "duplicate_of": f"{manifest['roster'][0]}#O1"},
        ],
    }


@pytest.fixture
def rated_round(branch_repo, monkeypatch):
    """A paired boundary review whose native text has landed and whose Critic
    partials are all on disk: what the wrapper's `brief` is run against."""
    result = _paired(branch_repo, monkeypatch)
    pd = branch_repo / ".prawduct"
    native_review.text_path(pd, result["id"]).write_text(THREE)
    _critic_partials(branch_repo, result["manifest"])
    return branch_repo, result


class TestBrief:
    def test_the_brief_numbers_every_native_finding_and_names_every_critic_item(self, rated_round):
        repo, result = rated_round
        rc, text = native_review.brief(repo / ".prawduct", result["id"], wait_seconds=0)
        assert rc == 0, text
        for n, summary in ((1, "SECRET-SUMMARY-ONE"), (2, "SECRET-SUMMARY-TWO"), (3, "SECRET-SUMMARY-THREE")):
            assert f"native #{n} " in text and summary in text
        assert "native #4 " not in text
        for role in result["manifest"]["roster"]:
            assert f"`{role}#F1`" in text and f"{role}-FINDING" in text
            assert f"`{role}#O1`" in text and f"{role}-OBSERVATION" in text
        # The rule is the inner BLOCKING set's one home, not a paraphrase of it,
        # and a verify round's excepts a finding's own fix.
        assert cc.INNER_BLOCKING_SET in text and cc.VERIFY_BLOCKING_SET not in text
        manifest = repo / ".prawduct" / ".critic-partials" / "manifest.json"
        verify_mode = {"mode": cc.MODE_TOKEN_TO_VERBOSE["verify-resolutions"]}
        manifest.write_text(json.dumps({**json.loads(manifest.read_text()), **verify_mode}))
        rc, verify = native_review.brief(repo / ".prawduct", result["id"], wait_seconds=0)
        assert rc == 0, verify
        assert cc.VERIFY_BLOCKING_SET in verify and cc.INNER_BLOCKING_SET not in verify
        # It says where to write and how to hand it over.
        assert native_review.submit_command(result["id"], str(repo)) in text
        assert result["manifest"]["commit_reviewed"] in text
        # Only a refused file is the wrapper's to fix; a refused round is not (review R-1).
        assert "If it exits 1, fix the file" in text and "any other non-zero exit, stop" in text

    def test_the_brief_waits_for_the_critics_partials_and_then_says_to_run_it_again(self, branch_repo, monkeypatch):
        result = _paired(branch_repo, monkeypatch)
        pd = branch_repo / ".prawduct"
        native_review.text_path(pd, result["id"]).write_text(THREE)
        slept: list[float] = []
        rc, text = native_review.brief(pd, result["id"], wait_seconds=10, sleep=slept.append)
        assert rc == native_review.BRIEF_EXIT_WAITING
        assert slept, "a brief asked to wait must wait before answering"
        for role in result["manifest"]["roster"]:
            assert role in text
        # Once they land, the same call answers.
        _critic_partials(branch_repo, result["manifest"])
        assert native_review.brief(pd, result["id"], wait_seconds=0)[0] == 0

    def test_a_round_that_closed_without_the_list_has_nothing_to_rate(self, rated_round):
        repo, result = rated_round
        pd = repo / ".prawduct"
        cc.remove_partials(pd)
        rc, text = native_review.brief(pd, result["id"], wait_seconds=0)
        assert rc == native_review.BRIEF_EXIT_CLOSED and "stop" in text

    def test_a_round_that_closes_while_the_brief_waits_ends_the_wait(self, branch_repo, monkeypatch):
        result = _paired(branch_repo, monkeypatch)
        pd = branch_repo / ".prawduct"
        native_review.text_path(pd, result["id"]).write_text(THREE)
        rc, text = native_review.brief(
            pd, result["id"], wait_seconds=60, sleep=lambda _s: cc.remove_partials(pd),
        )
        assert rc == native_review.BRIEF_EXIT_CLOSED and "stop" in text

    def test_a_text_not_yet_recorded_is_refused(self, branch_repo, monkeypatch):
        result = _paired(branch_repo, monkeypatch)
        _critic_partials(branch_repo, result["manifest"])
        rc, text = native_review.brief(branch_repo / ".prawduct", result["id"], wait_seconds=0)
        assert rc == 1 and "record" in text

    def test_an_uncountable_text_asks_for_an_empty_partial(self, rated_round):
        repo, result = rated_round
        pd = repo / ".prawduct"
        native_review.text_path(pd, result["id"]).write_text("It reads fine to me.")
        rc, text = native_review.brief(pd, result["id"], wait_seconds=0)
        assert rc == 0 and "native #1 " not in text
        assert "no countable findings" in text


class TestNativePartialValidation:
    REFS = {"correctness#F1", "correctness#O1"}

    def _check(self, data, count=3):
        return cc.validate_native_partial(data, count, self.REFS)

    def _manifest(self):
        return {"id": "rev-x", "commit_reviewed": "abc", "roster": ["correctness"]}

    def test_every_native_finding_answered_once_is_valid(self):
        ok, why = self._check(_rated(self._manifest()))
        assert ok, why

    def test_an_unanswered_native_finding_is_refused(self):
        data = _rated(self._manifest(), observations=[])
        ok, why = self._check(data)
        assert not ok and "#2" in why and "#3" in why

    def test_a_native_finding_answered_twice_is_refused(self):
        data = _rated(self._manifest())
        data["observations"][0]["native_index"] = 1
        ok, why = self._check(data)
        assert not ok and "#1" in why and "twice" in why

    def test_an_index_past_the_texts_findings_is_refused(self):
        ok, why = self._check(_rated(self._manifest()), count=2)
        assert not ok and "#3" in why

    def test_a_duplicate_naming_no_critic_item_is_refused(self):
        data = _rated(self._manifest())
        data["observations"][1]["duplicate_of"] = "correctness#F9"
        ok, why = self._check(data)
        assert not ok and "correctness#F9" in why

    @pytest.mark.parametrize("bad", [["correctness#F1"], {"ref": "correctness#F1"}, 1])
    def test_a_duplicate_that_is_not_one_reference_is_refused_not_raised(self, bad):
        data = _rated(self._manifest())
        data["observations"][1]["duplicate_of"] = bad
        ok, why = self._check(data)
        assert not ok and "duplicate_of" in why

    def test_a_rating_other_than_blocking_or_observation_is_refused(self):
        data = _rated(self._manifest())
        data["findings"][0]["severity"] = "warning"
        ok, why = self._check(data)
        assert not ok and "blocking" in why

    def test_a_goal_outside_the_correctness_goals_is_refused(self):
        data = _rated(self._manifest())
        data["findings"][0]["goal"] = "The Design Is Sound"
        ok, why = self._check(data)
        assert not ok and "The Design Is Sound" in why

    def test_a_reviewer_role_is_not_a_native_partial(self):
        data = _rated(self._manifest())
        data["role"] = "correctness"
        ok, why = self._check(data)
        assert not ok and "native" in why

    def test_a_native_partial_carries_no_resolutions(self):
        data = _rated(self._manifest())
        data["resolutions"] = [{"review_id": "rev-y", "fid": "R-1", "disposition": "fixed"}]
        ok, why = self._check(data)
        assert not ok and "resolutions" in why


class TestSubmit:
    def _own_tree(self, repo: Path, result: dict, tmp_path: Path) -> Path:
        tree = tmp_path / "wrapper-tree"
        tree.mkdir()
        native_review._update_sidecar(repo / ".prawduct", result["id"], {"review_tree": {"path": str(tree)}})
        return tree

    def test_submit_lands_the_rated_list_in_the_round_and_out_of_the_wrapper_tree(
        self, rated_round, tmp_path
    ):
        """With every Critic partial in, the list `submit` lands is the last thing the round
        waits for, so it consolidates: the list is read into the fact, and the partials, its
        own included, go with the round."""
        repo, result = rated_round
        pd = repo / ".prawduct"
        own = native_review.own_partial_path(self._own_tree(repo, result, tmp_path), result["id"])
        own.parent.mkdir(parents=True)
        own.write_text(json.dumps(_rated(result["manifest"])))
        rc, message = native_review.submit(repo, pd, result["id"])
        assert rc == 0, message
        assert _review_fact(repo, result["id"])["body"]["native"]["state"] == "rated"
        assert not cc.partial_path(pd, cc.NATIVE_ROLE, result["id"]).exists()
        assert not own.exists() and not own.parent.exists()
        assert "1 blocking" in message and "2 observation" in message and "1 duplicate" in message

    def test_an_invalid_partial_is_refused_and_nothing_lands(self, rated_round, tmp_path):
        repo, result = rated_round
        pd = repo / ".prawduct"
        own = native_review.own_partial_path(self._own_tree(repo, result, tmp_path), result["id"])
        own.parent.mkdir(parents=True)
        own.write_text(json.dumps(_rated(result["manifest"], observations=[])))
        rc, message = native_review.submit(repo, pd, result["id"])
        assert rc == 1 and "#2" in message
        assert not cc.partial_path(pd, cc.NATIVE_ROLE, result["id"]).exists()
        assert own.exists(), "a refused partial stays where the wrapper can fix it"

    def test_a_partial_given_by_path_is_submitted(self, rated_round, tmp_path):
        repo, result = rated_round
        pd = repo / ".prawduct"
        given = tmp_path / "rated.json"
        given.write_text(json.dumps(_rated(result["manifest"])))
        rc, message = native_review.submit(repo, pd, result["id"], partial_file=given)
        assert rc == 0, message
        assert _review_fact(repo, result["id"])["body"]["native"]["state"] == "rated"
        assert given.exists(), "a list handed over by path is the caller's, and stays"

    def test_submit_from_the_wrappers_own_tree_refuses(self, rated_round, tmp_path):
        """The wrapper's tree holds no sidecar: run there, `submit` has no paired review to
        land a partial in, and writes nothing in either tree."""
        repo, result = rated_round
        tree = tmp_path / "wrapper-tree"
        (tree / ".prawduct").mkdir(parents=True)
        given = tmp_path / "rated.json"
        given.write_text(json.dumps(_rated(result["manifest"])))
        rc, message = native_review.submit(tree, tree / ".prawduct", result["id"], partial_file=given)
        assert rc == 1 and "no paired native review" in message
        assert not cc.partial_path(tree / ".prawduct", cc.NATIVE_ROLE, result["id"]).exists()
        assert not cc.partial_path(repo / ".prawduct", cc.NATIVE_ROLE, result["id"]).exists()

    def test_a_partial_for_another_commit_is_refused(self, rated_round, tmp_path):
        repo, result = rated_round
        rated = _rated(result["manifest"])
        rated["commit_reviewed"] = "0" * 40
        given = tmp_path / "rated.json"
        given.write_text(json.dumps(rated))
        rc, message = native_review.submit(repo, repo / ".prawduct", result["id"], partial_file=given)
        assert rc == 1 and "commit_reviewed" in message
        assert not cc.partial_path(repo / ".prawduct", cc.NATIVE_ROLE, result["id"]).exists()

    def test_submit_after_the_round_closed_records_nothing(self, rated_round, tmp_path):
        repo, result = rated_round
        pd = repo / ".prawduct"
        given = tmp_path / "rated.json"
        given.write_text(json.dumps(_rated(result["manifest"])))
        cc.remove_partials(pd)
        rc, message = native_review.submit(repo, pd, result["id"], partial_file=given)
        assert rc == native_review.BRIEF_EXIT_CLOSED
        assert not cc.partial_path(pd, cc.NATIVE_ROLE, result["id"]).exists()

    def test_the_cli_reaches_both_verbs(self, rated_round, tmp_path):
        repo, result = rated_round
        out = run_hook("native-review", "brief", result["id"], "--wait", "0", cwd=repo)
        assert out.returncode == 0, out.stderr
        assert "native #1 " in out.stdout
        given = tmp_path / "rated.json"
        given.write_text(json.dumps(_rated(result["manifest"])))
        out = run_hook("native-review", "submit", result["id"], "--partial-file", str(given), cwd=repo)
        assert out.returncode == 0, out.stderr

    @pytest.mark.parametrize("wait", ["nan", "inf", "-1", "soon"])
    def test_the_cli_refuses_a_wait_that_is_not_a_finite_count_of_seconds(self, rated_round, wait):
        repo, result = rated_round
        out = run_hook("native-review", "brief", result["id"], "--wait", wait, cwd=repo)
        assert out.returncode == 2 and "--wait" in out.stderr


# --- The round waits for the rated list and records it (#1355 decision 2) -------------------


def _review_fact(repo: Path, review_id: str) -> dict:
    facts = [f for f in evidence.facts_of_kind(evidence.read_facts(repo), "review") if f.get("id") == review_id]
    assert len(facts) == 1, facts
    return facts[0]


def _prepared(repo: Path, review_id: str, tmp_path: Path) -> Path:
    """What `prepare` leaves in the sidecar once the wrapper's tree is detached: the mark
    that a native run started, which is what the round waits for."""
    tree = tmp_path / "wrapper-tree"
    tree.mkdir(exist_ok=True)
    native_review._update_sidecar(repo / ".prawduct", review_id, {"review_tree": {"path": str(tree)}})
    return tree


def _marker_aged(monkeypatch, seconds: float) -> None:
    monkeypatch.setattr(critic_marker, "_marker_age_seconds", lambda _marker: seconds)


def _later(monkeypatch, seconds: float) -> None:
    moved = core_clock_now() + __import__("datetime").timedelta(seconds=seconds)
    monkeypatch.setattr(native_review.clock, "now", lambda: moved)


def core_clock_now():
    return native_review.clock.now()


class TestTheRoundWaitsForTheRatedList:
    def test_inside_the_limit_consolidation_waits_and_says_until_when(self, rated_round, tmp_path, capsys):
        repo, result = rated_round
        _prepared(repo, result["id"], tmp_path)
        assert cc.consolidate(repo, trigger="explicit") == 0
        out = capsys.readouterr().out
        assert out.startswith("no-op:") and "native review's rated list until" in out
        assert cc.manifest_path(repo / ".prawduct").is_file(), "a waiting round is still pending"
        # Every surface that advises on the pending round says the same.
        assert "native review's rated list until" in (cc.native_wait_reading(repo / ".prawduct") or "")

    def test_then_submit_consolidates_it(self, rated_round, tmp_path):
        repo, result = rated_round
        _prepared(repo, result["id"], tmp_path)
        assert cc.consolidate(repo, trigger="explicit") == 0
        given = tmp_path / "rated.json"
        given.write_text(json.dumps(_rated(result["manifest"])))
        rc, message = native_review.submit(repo, repo / ".prawduct", result["id"], partial_file=given)
        assert rc == 0, message
        assert not cc.manifest_path(repo / ".prawduct").is_file()
        native = _review_fact(repo, result["id"])["body"]["native"]
        assert native == {"state": "rated", "closed_by": "list", "rated_blocking": 1, "rated_observation": 2,
                          "duplicates": 1, "waited_seconds": 0}
        events = [e for e in _ledger_events(repo, "review.critic") if e.get("trigger") == "native"]
        assert len(events) == 1

    def test_past_the_limit_it_closes_and_records_the_list_unrated(self, rated_round, tmp_path, monkeypatch):
        repo, result = rated_round
        _prepared(repo, result["id"], tmp_path)
        assert cc.consolidate(repo, trigger="explicit") == 0  # starts the wait
        _later(monkeypatch, native_review.NATIVE_WAIT_SECONDS)
        assert cc.consolidate(repo, trigger="explicit") == 0
        body = _review_fact(repo, result["id"])["body"]
        assert body["native"]["state"] == "unrated"  # its text landed; no rating came
        assert body["native"]["closed_by"] == "timed-out"
        assert body["native"]["waited_seconds"] == native_review.NATIVE_WAIT_SECONDS
        sentence = json.loads((repo / ".prawduct" / ".critic-findings.json").read_text())["next_action"]
        assert "not rated into this round (it did not land within the 5-minute wait), so nothing on it gates" in sentence
        assert f"native-review show {result['id']}" in sentence

    def test_one_second_short_of_the_limit_it_still_waits(self, rated_round, tmp_path, monkeypatch, capsys):
        repo, result = rated_round
        _prepared(repo, result["id"], tmp_path)
        assert cc.consolidate(repo, trigger="explicit") == 0
        _later(monkeypatch, native_review.NATIVE_WAIT_SECONDS - 1)
        capsys.readouterr()
        assert cc.consolidate(repo, trigger="explicit") == 0
        assert capsys.readouterr().out.startswith("no-op:")

    def test_a_list_that_never_landed_is_recorded_unread(self, branch_repo, tmp_path, monkeypatch):
        result = _paired(branch_repo, monkeypatch)
        _critic_partials(branch_repo, result["manifest"])
        _prepared(branch_repo, result["id"], tmp_path)
        assert cc.consolidate(branch_repo, trigger="explicit", wait_for_native=False) == 0
        native = _review_fact(branch_repo, result["id"])["body"]["native"]
        assert (native["state"], native["closed_by"]) == ("unread", "closed-early")

    def test_a_native_run_that_never_started_is_not_waited_for(self, rated_round):
        """No `prepare`, no run on its way: the round does not spend the limit on it."""
        repo, result = rated_round
        assert cc.consolidate(repo, trigger="explicit") == 0
        assert _review_fact(repo, result["id"])["body"]["native"]["state"] == "unrated"

    def test_a_round_with_no_native_run_on_its_way_says_so(self, branch_repo, tmp_path, monkeypatch):
        """A dispatch whose wrapper never ran is recorded apart from a
        timeout, so the trial's checkpoint does not read it as the limit being short."""
        result = _paired(branch_repo, monkeypatch)
        _critic_partials(branch_repo, result["manifest"])
        assert cc.consolidate(branch_repo, trigger="explicit") == 0
        native = _review_fact(branch_repo, result["id"])["body"]["native"]
        assert (native["state"], native["closed_by"], native["waited_seconds"]) == ("unread", "no-run", 0)

    def test_the_cli_closes_a_waiting_round_without_the_list(self, rated_round, tmp_path):
        repo, result = rated_round
        _prepared(repo, result["id"], tmp_path)
        assert run_hook("critic-consolidate", cwd=repo).returncode == 0
        assert cc.manifest_path(repo / ".prawduct").is_file()
        # From another directory, as a fork launched elsewhere runs it (its grant's form).
        out = run_hook("critic-consolidate", cc.WITHOUT_NATIVE_FLAG, "--project-dir", str(repo), cwd=tmp_path)
        assert out.returncode == 0, out.stderr
        assert _review_fact(repo, result["id"])["body"]["native"]["state"] == "unrated"

    def test_an_unpaired_review_consolidates_as_before(self, branch_repo, monkeypatch):
        (branch_repo / ".prawduct" / "project-state.yaml").write_text("native_review_pairing: false\n")
        result = _paired(branch_repo, monkeypatch)
        _critic_partials(branch_repo, result["manifest"])
        assert cc.consolidate(branch_repo, trigger="explicit") == 0
        assert "native" not in _review_fact(branch_repo, result["id"])["body"]


class TestTheRatedListMergesIntoTheFact:
    def _consolidated(self, rated_round, tmp_path, rated: dict) -> dict:
        repo, result = rated_round
        given = tmp_path / "rated.json"
        given.write_text(json.dumps(rated))
        rc, message = native_review.submit(repo, repo / ".prawduct", result["id"], partial_file=given)
        assert rc == 0, message
        return _review_fact(repo, result["id"])["body"]

    def test_a_native_item_rated_blocking_is_a_blocking_finding(self, rated_round, tmp_path):
        """Owner ruling 2026-12-23, after the calibration: it gates like a Critic
        BLOCKING finding, under the round's next ``R-n``. The item rated
        observation stays an observation: the control."""
        repo, result = rated_round
        body = self._consolidated(rated_round, tmp_path, _rated(result["manifest"]))
        [native] = [f for f in body["findings"] if f.get("source") == "native"]
        assert native["severity"] == "blocking" and native["native_index"] == 1 and native["rating"] == "blocking"
        assert native["fid"] == f"R-{len(body['findings'])}"
        assert body["counts"]["blocking"] == 1
        assert [(o["native_index"], o["rating"]) for o in body["observations"] if o.get("source") == "native"] == [
            (2, "observation")]
        cached = json.loads((repo / ".prawduct" / ".critic-findings.json").read_text())
        [entry] = [f for f in cached["findings"] if f.get("source") == "native"]
        assert (entry["fid"], entry["severity"], entry["rating"]) == (native["fid"], "blocking", "blocking")
        assert cached["next_action"].startswith("1 BLOCKING finding(s) gate this work."), cached["next_action"]
        assert f"gate like the Critic's: {native['fid']} (`source: native`)" in cached["next_action"]

    def test_a_blocking_duplicate_of_a_lower_critic_item_gates_beside_it(self, rated_round, tmp_path):
        """The Critic rated the defect WARNING and the native review BLOCKING:
        the native rating gates as its own finding naming the Critic item, and
        the Critic's rating stays as the Critic wrote it."""
        repo, result = rated_round
        role = result["manifest"]["roster"][0]
        rated = _rated(result["manifest"])
        rated["findings"][0]["duplicate_of"] = f"{role}#F1"
        body = self._consolidated(rated_round, tmp_path, rated)
        [critic] = [f for f in body["findings"] if f["title"] == f"{role}-FINDING"]
        assert critic["severity"] == "warning" and "native" not in critic
        [native] = [f for f in body["findings"] if f.get("source") == "native"]
        assert native["severity"] == "blocking" and native["duplicate_of"] == critic["fid"]
        [observation] = [o for o in body["observations"] if o["title"] == f"{role}-OBSERVATION"]
        assert observation["native"] == [{"index": 3, "rating": "observation"}]
        assert not [o for o in body["observations"] if o.get("native_index") == 3]
        assert body["native"]["duplicates"] == 2

    def test_a_blocking_duplicate_of_a_critic_blocker_only_annotates_it(self, rated_round, tmp_path):
        """Nothing more to gate: the one defect is already BLOCKING, so it is
        not counted twice."""
        repo, result = rated_round
        role = result["manifest"]["roster"][0]
        partial = cc.partial_path(repo / ".prawduct", role, result["id"])
        data = json.loads(partial.read_text())
        data["findings"][0]["severity"] = "blocking"
        partial.write_text(json.dumps(data))
        rated = _rated(result["manifest"])
        rated["findings"][0]["duplicate_of"] = f"{role}#F1"
        body = self._consolidated(rated_round, tmp_path, rated)
        [critic] = [f for f in body["findings"] if f["title"] == f"{role}-FINDING"]
        assert critic["native"] == [{"index": 1, "rating": "blocking"}]
        assert not [f for f in body["findings"] if f.get("source") == "native"]
        assert body["counts"]["blocking"] == 1

    def test_the_coverage_gate_holds_a_native_blocker_until_it_is_resolved(self, rated_round, tmp_path):
        """What a verify pass writes for any blocker — a resolution fact naming
        the review and the fid — clears a native one: no path of its own."""
        from lib import coverage_algebra

        repo, result = rated_round
        body = self._consolidated(rated_round, tmp_path, _rated(result["manifest"]))
        [native] = [f for f in body["findings"] if f.get("source") == "native"]
        changed = list(body["files_changed"])

        def verdict():
            facts = evidence.facts_of_kind(evidence.read_facts(repo), "review") + evidence.facts_of_kind(
                evidence.read_facts(repo), "resolution")
            return coverage_algebra.coverage_verdict(facts, body["base_tree"], body["head_tree"],
                                                     lambda _a, _b: changed)

        blocked = verdict()
        assert blocked["status"] == "blocked", blocked
        assert [(u["review_id"], u["fid"]) for u in blocked["unresolved"]] == [(result["id"], native["fid"])]
        appended = evidence.append_fact(repo, "resolution", f"rev-verify:{result['id']}:{native['fid']}", {
            "finding": {"review_id": result["id"], "fid": native["fid"]}, "disposition": "fixed",
            "verified_by": "rev-verify", "at_tree": body["head_tree"], "rationale": "fixed"})
        assert appended["status"] == "appended", appended
        assert verdict()["status"] == "covered"

    def test_a_list_that_no_longer_validates_is_recorded_unrated_not_refused(self, rated_round, tmp_path, capsys):
        repo, result = rated_round
        pd = repo / ".prawduct"
        bad = _rated(result["manifest"], observations=[])
        cc.partial_path(pd, cc.NATIVE_ROLE, result["id"]).write_text(json.dumps(bad))
        assert cc.consolidate(repo, trigger="explicit") == 0
        native = _review_fact(repo, result["id"])["body"]["native"]
        assert (native["state"], native["closed_by"]) == ("unrated", "list-refused")
        assert "not answered" in native["unrated_reason"], native  # on the fact, not only stderr
        assert "native rated list was not merged" in capsys.readouterr().err


class TestTheRatedSentence:
    """Owner rulings 2026-12-23: a native BLOCKING is a blocking finding of the round, and the
    sentence says which of the round's blocking ids are the native review's; an inner round says
    nothing more of the list, a boundary round points to the whole of it."""

    NATIVE = {"state": "rated", "rated_blocking": 1, "rated_observation": 2, "duplicates": 0,
              "waited_seconds": 3}

    def _fact(self, stage: str) -> dict:
        return {"id": "rev-x", "body": {"stage": stage, "native": self.NATIVE, "findings": [
            {"fid": "R-1", "title": "CRITIC-BLOCKER", "severity": "blocking"},
            {"fid": "R-2", "title": "NATIVE-BLOCKER", "severity": "blocking", "source": "native",
             "rating": "blocking"},
        ], "observations": [
            {"oid": "O-1", "title": "CRITIC-NOTE"},
            {"oid": "O-2", "title": "NATIVE-STYLE", "source": "native", "rating": "observation"},
        ]}}

    def test_it_names_the_native_blockers_and_not_the_critics(self, tmp_path):
        sentence = cc._native_clause(tmp_path / ".prawduct", self._fact("inner"))
        assert "gate like the Critic's: R-2 (`source: native`)" in sentence, sentence
        assert "R-1" not in sentence and "gates nothing" not in sentence

    def test_an_inner_round_says_nothing_more_of_the_list(self, tmp_path):
        sentence = cc._native_clause(tmp_path / ".prawduct", self._fact("inner"))
        assert "NATIVE-STYLE" not in sentence and "native-review show" not in sentence

    def test_a_boundary_round_points_to_the_whole_list(self, tmp_path):
        sentence = cc._native_clause(tmp_path / ".prawduct", self._fact("boundary"))
        assert "`source: native`" in sentence and "native-review show rev-x" in sentence
        assert "1 BLOCKING, 2 observation(s)" in sentence

    def test_with_no_native_blocker_it_names_none(self, tmp_path):
        fact = self._fact("inner")
        fact["body"]["findings"] = fact["body"]["findings"][:1]
        sentence = cc._native_clause(tmp_path / ".prawduct", fact)
        assert "1 BLOCKING, 2 observation(s)" in sentence
        assert "gate like" not in sentence


class TestTheWrapperIsToldToRateAndSubmit:
    def test_the_prompt_runs_brief_then_submit_after_record(self, tmp_path):
        prompt = cc.native_review_prompt("rev-x", str(tmp_path), "high a...b")
        record = prompt.index(cc.native_review_record_command("rev-x", str(tmp_path)))
        brief = prompt.index(native_review.brief_command("rev-x", str(tmp_path)))
        submit = prompt.index(native_review.submit_command("rev-x", str(tmp_path)))
        assert record < brief < submit

    def test_the_dispatch_line_says_the_round_waits_and_how_to_stop_waiting(self):
        line = cc.native_review_line({"native_review": {"model": "opus"}})
        assert "never waits" not in line
        assert "waits for its rated list" in line and cc.WITHOUT_NATIVE_FLAG in line



def test_the_wait_limit_is_five_minutes_wherever_it_is_stated():
    """The limit the owner's 2026-12-23 ruling took (a five-minute wait after the last
    Critic reviewer) is stated in the code, the dispatch line and the key's docs: one value."""
    assert native_review.NATIVE_WAIT_SECONDS == 300
    assert "at most 5 minutes" in cc.native_review_line({"native_review": {"model": None}})
    docs = (Path(__file__).resolve().parents[1] / "plugin" / "docs" / "project-state-keys.md").read_text()
    section = docs[docs.index("## native_review_pairing"):]
    assert "waits up to five minutes" in section[: section.index("\n## ", 1)]


class TestTheWaitAndTheListAfterReview:
    """rev-20261223T154728Z-e9d65223: R-1 and its observations."""

    def test_a_round_that_refuses_after_the_list_landed_is_not_the_lists_to_fix(self, rated_round, tmp_path):
        """R-1: the list is in the round; the round refuses (the tree changed during the
        review). `submit` says so with its own exit, never "correct the file", and the session's
        `critic-consolidate` merges the list once the refusal is answered."""
        repo, result = rated_round
        pd = repo / ".prawduct"
        (repo / "src" / "app.py").write_text("x = 3\n")  # the builder edited during the review
        given = tmp_path / "rated.json"
        given.write_text(json.dumps(_rated(result["manifest"])))
        rc, message = native_review.submit(repo, pd, result["id"], partial_file=given)
        assert rc == native_review.SUBMIT_EXIT_ROUND_REFUSED, message
        assert "stop" in message and "correct" not in message
        assert cc.partial_path(pd, cc.NATIVE_ROLE, result["id"]).is_file(), "the list stays in the round"
        out = run_hook("critic-consolidate", cc.TREE_CHANGED_FLAG, "my own edit", cwd=repo)
        assert out.returncode == 0, out.stderr
        assert _review_fact(repo, result["id"])["body"]["native"]["state"] == "rated"

    def test_the_cli_passes_the_refused_round_exit_through(self, rated_round, tmp_path):
        repo, result = rated_round
        (repo / "src" / "app.py").write_text("x = 3\n")
        given = tmp_path / "rated.json"
        given.write_text(json.dumps(_rated(result["manifest"])))
        out = run_hook("native-review", "submit", result["id"], "--partial-file", str(given), cwd=repo)
        assert out.returncode == native_review.SUBMIT_EXIT_ROUND_REFUSED, out.stderr

    def test_the_wrapper_is_told_to_stop_on_a_refused_round(self, tmp_path):
        prompt = cc.native_review_prompt("rev-x", str(tmp_path), "high a...b")
        assert f"exits {native_review.SUBMIT_EXIT_ROUND_REFUSED}, your list is in" in prompt
        assert f"Exit {native_review.BRIEF_EXIT_WAITING} " in prompt and f"Exit {native_review.BRIEF_EXIT_CLOSED} " in prompt

    def test_the_fork_is_told_to_relay_the_round_the_wrapper_closed(self):
        """Observation 2: a round the wrapper's `submit` closed prints its NEXT-ACTION to the
        wrapper; the fork is told where to read it."""
        line = cc.native_review_line({"native_review": {"model": None}})
        assert "`next_action` in `.prawduct/.critic-findings.json`" in line

    def test_a_late_close_records_the_wait_at_most_the_limit(self, rated_round, tmp_path, monkeypatch):
        """Observation 1: past the limit the round waited for whoever closed it, not the list."""
        repo, result = rated_round
        _prepared(repo, result["id"], tmp_path)
        assert cc.consolidate(repo, trigger="explicit") == 0
        _later(monkeypatch, native_review.NATIVE_WAIT_SECONDS + 3600)
        assert cc.consolidate(repo, trigger="explicit") == 0
        assert _review_fact(repo, result["id"])["body"]["native"]["waited_seconds"] == native_review.NATIVE_WAIT_SECONDS

    def test_every_pending_surface_says_the_round_waits(self, rated_round, tmp_path):
        """Observation 3: the roster reading, the restore refusal and the dispatch refusal
        each say the wait, and the dispatch refusal's remedy closes it rather than repeat it."""
        repo, result = rated_round
        pd = repo / ".prawduct"
        _prepared(repo, result["id"], tmp_path)
        assert cc.consolidate(repo, trigger="explicit") == 0
        state, reading = cc.pending_roster_reading(pd)
        assert state == "complete" and "rated list until" in reading and "FINISHED" not in reading
        restore = cc.restore_refusal(pd, ["reviewer"], True)
        assert "rated list until" in restore and "record it first" not in restore
        refusal = cc.active_dispatch_refusal(pd, 1, True)
        assert f"critic-consolidate {cc.WITHOUT_NATIVE_FLAG}" in refusal
        # Control: a finished roster with no native wait keeps its old remedy.
        cc.partial_path(pd, cc.NATIVE_ROLE, result["id"]).write_text("{}")
        assert f"critic-consolidate {cc.WITHOUT_NATIVE_FLAG}" not in cc.active_dispatch_refusal(pd, 1, True)
        assert "FINISHED" in cc.pending_roster_reading(pd)[1]

    def test_duplicates_counts_what_merged_not_what_the_list_claimed(self, rated_round, monkeypatch):
        """Observation 4: an item naming a Critic item consolidation dropped joins the
        observations; the block's count says what the record holds."""
        repo, result = rated_round
        pd = repo / ".prawduct"
        cc.partial_path(pd, cc.NATIVE_ROLE, result["id"]).write_text(json.dumps(_rated(result["manifest"])))
        real = cc.merge_observations
        monkeypatch.setattr(cc, "merge_observations", lambda rated: [
            o for o in real(rated) if not o["title"].endswith("-OBSERVATION")])  # as a verify pass drops one
        assert cc.consolidate(repo, trigger="explicit") == 0
        body = _review_fact(repo, result["id"])["body"]
        assert body["native"]["duplicates"] == 0
        # Item 1 was rated BLOCKING, so it stands alone among the findings.
        assert [f["native_index"] for f in body["findings"] if f.get("source") == "native"] == [1]
        assert [o["native_index"] for o in body["observations"] if o.get("source") == "native"] == [2, 3]


class TestTheRatingHoldsAcrossTheRound:
    """The rating reads what consolidation will read, keeps naming what it named, judges the code as
    reviewed, and a round that cannot take it stops being polled."""

    def test_brief_counts_a_partial_in_only_when_consolidation_would_take_it(self, rated_round):
        repo, result = rated_round
        pd = repo / ".prawduct"
        role = result["manifest"]["roster"][0]
        path = cc.partial_path(pd, role, result["id"])
        good = path.read_text()
        path.write_text(json.dumps({**json.loads(good), "dispatch_id": "rev-someone-else"}))
        rc, text = native_review.brief(pd, result["id"], wait_seconds=0)
        assert rc == native_review.BRIEF_EXIT_WAITING and role in text, text
        path.write_text(good)  # the control: the same file, valid
        assert native_review.brief(pd, result["id"], wait_seconds=0)[0] == 0

    def test_brief_stops_waiting_for_a_reviewer_once_the_review_is_no_longer_live(self, rated_round, monkeypatch):
        """`critic-end` clears the marker and leaves the manifest, and an expired
        marker has no reviewer left behind it; a wrapper told to run `brief` again
        on 75 would otherwise poll forever."""
        repo, result = rated_round
        pd = repo / ".prawduct"
        cc.partial_path(pd, result["manifest"]["roster"][0], result["id"]).unlink()
        assert native_review.brief(pd, result["id"], wait_seconds=0)[0] == native_review.BRIEF_EXIT_WAITING
        _marker_aged(monkeypatch, critic_marker.CRITIC_ACTIVE_TTL_SECONDS + 1)
        assert native_review.brief(pd, result["id"], wait_seconds=0)[0] == native_review.BRIEF_EXIT_CLOSED
        monkeypatch.undo()
        critic_marker.clear_marker(pd)
        assert cc.manifest_path(pd).is_file()
        assert native_review.brief(pd, result["id"], wait_seconds=0)[0] == native_review.BRIEF_EXIT_CLOSED

    def test_a_round_whose_reviewers_all_reported_is_answered_whatever_the_markers_age(self, rated_round, monkeypatch):
        """A round that runs past the marker's age limit still consolidates once its
        roster is in, so its native list is still wanted."""
        repo, result = rated_round
        pd = repo / ".prawduct"
        _marker_aged(monkeypatch, critic_marker.CRITIC_ACTIVE_TTL_SECONDS + 1)
        assert not critic_marker.review_active(pd)[0]
        assert native_review.brief(pd, result["id"], wait_seconds=0)[0] == 0
        critic_marker.clear_marker(pd)
        assert native_review.brief(pd, result["id"], wait_seconds=0)[0] == 0

    def test_a_round_waits_for_a_landed_list_with_no_readable_sidecar(self, rated_round, tmp_path):
        """With the text in and the sidecar unreadable there is no prepared run to
        wait for; the wait answers none rather than raising."""
        repo, result = rated_round
        pd = repo / ".prawduct"
        native_review.sidecar_path(pd, result["id"]).write_text("{not json")
        assert native_review.text_path(pd, result["id"]).is_file()
        assert native_review.native_wait(pd, result["manifest"], start=True) is None

    def test_brief_says_how_to_read_the_code_as_reviewed(self, rated_round, tmp_path):
        repo, result = rated_round
        pd = repo / ".prawduct"
        sidecar = json.loads(native_review.sidecar_path(pd, result["id"]).read_text())
        base, head = sidecar["args"].split()[1].split("...")
        text = native_review.brief(pd, result["id"], wait_seconds=0)[1]
        assert f"`git show {head}:<path>`" in text and f"`git diff {base} {head}`" in text
        assert native_review.own_partial_path(Path(), result["id"]).as_posix() in text

    def test_a_reference_keeps_naming_its_item_after_the_partial_is_rewritten(self, rated_round, tmp_path):
        """A native BLOCKING naming the Critic's WARNING still gates on its own after the
        reviewer rewrites its partial so that position names an unrelated BLOCKING."""
        repo, result = rated_round
        pd = repo / ".prawduct"
        role = result["manifest"]["roster"][0]
        rated = _rated(result["manifest"])
        rated["findings"][0]["duplicate_of"] = f"{role}#F1"
        rated["observations"][1].pop("duplicate_of")
        path = cc.partial_path(pd, role, result["id"])
        data = json.loads(path.read_text())
        # Submit pins the reference while the partial is as rated...
        pinned = cc.pin_native_references(rated, [data])
        assert pinned["findings"][0][cc.DUPLICATE_KEY] == ["Nothing Is Broken", f"{role}-FINDING", ["src/app.py"]]
        # ...then the reviewer rewrites it, an unrelated BLOCKING now first.
        data["findings"].insert(0, {"name": "UNRELATED", "goal": "Nothing Is Broken", "severity": "blocking",
                                    "recommendation": "other", "files": ["src/other.py"]})
        findings = cc.merge_findings([data])
        observations = cc.merge_observations([data])
        keys = {ref: cc._item_key(item) for ref, item in cc.critic_item_refs([data]).items()}
        cc.merge_native(findings, observations, pinned, keys)
        [unrelated] = [f for f in findings if f["title"] == "UNRELATED"]
        assert "native" not in unrelated
        [native] = [f for f in findings if f.get("source") == "native"]
        assert native["duplicate_of"] == next(f["fid"] for f in findings if f["title"] == f"{role}-FINDING")
        # The control: unpinned, the same reference lands on the unrelated blocker.
        f2, o2 = cc.merge_findings([data]), cc.merge_observations([data])
        cc.merge_native(f2, o2, rated, keys)
        assert next(f for f in f2 if f["title"] == "UNRELATED").get("native")

    def test_submit_pins_what_it_writes(self, rated_round, tmp_path, monkeypatch):
        """The list in the round carries each reference's item identity, read before
        consolidation runs (which would delete the partial)."""
        repo, result = rated_round
        role = result["manifest"]["roster"][0]
        rated = _rated(result["manifest"])
        rated["findings"][0]["duplicate_of"] = f"{role}#F1"
        given = tmp_path / "rated.json"
        given.write_text(json.dumps(rated))
        monkeypatch.setattr(cc, "consolidate", lambda *_a, **_k: 0)
        rc, message = native_review.submit(repo, repo / ".prawduct", result["id"], partial_file=given)
        assert rc == 0, message
        written = json.loads(cc.partial_path(repo / ".prawduct", cc.NATIVE_ROLE, result["id"]).read_text())
        assert written["findings"][0][cc.DUPLICATE_KEY] == ["Nothing Is Broken", f"{role}-FINDING", ["src/app.py"]]
        assert cc.DUPLICATE_KEY not in written["observations"][0]  # no reference, no pin

    def test_a_blocking_duplicate_of_a_critic_observation_gates_naming_it(self, rated_round):
        """The observation's id is what `duplicate_of` names."""
        repo, result = rated_round
        role = result["manifest"]["roster"][0]
        partial = {"findings": [{"native_index": 1, "duplicate_of": f"{role}#O1"}], "observations": []}
        data = json.loads(cc.partial_path(repo / ".prawduct", role, result["id"]).read_text())
        findings, observations = cc.merge_findings([data]), cc.merge_observations([data])
        keys = {ref: cc._item_key(item) for ref, item in cc.critic_item_refs([data]).items()}
        partial["findings"][0].update({"name": "n", "goal": "Nothing Is Broken", "recommendation": "r"})
        assert cc.merge_native(findings, observations, partial, keys) == (1, 0)
        [native] = [f for f in findings if f.get("source") == "native"]
        assert native["severity"] == "blocking" and native["duplicate_of"] == observations[0]["oid"]
        assert "native" not in observations[0]

    def test_a_verify_pass_drops_native_observations_and_keeps_native_blockers(self, rated_round):
        """An observation on a verify pass judges a named
        fix, and a native one judges none."""
        repo, result = rated_round
        pd = repo / ".prawduct"
        manifest = {**result["manifest"], "mode": cc.MODE_TOKEN_TO_VERBOSE["verify-resolutions"]}
        partials = [json.loads(cc.partial_path(pd, r, result["id"]).read_text()) for r in manifest["roster"]]
        native = {"partial": _rated(manifest), "keys": {}, "block": {"state": "rated"}}
        body = cc.build_fact_body(manifest, partials, native=native)
        assert [f["native_index"] for f in body["findings"] if f.get("source") == "native"] == [1]
        assert not [o for o in body["observations"] if o.get("source") == "native"]
        assert body["native"]["observations_dropped"] == 2
        # The control: the same list on the round it was rated for keeps them.
        kept = cc.build_fact_body(result["manifest"], partials, native=native)
        assert len([o for o in kept["observations"] if o.get("source") == "native"]) == 2

    def test_an_inner_round_that_closed_without_its_list_says_so(self, tmp_path):
        """The native list is one of the round's two gating instruments, so its absence is said."""
        fact = {"id": "rev-x", "body": {"stage": "inner", "findings": [], "observations": [],
                                        "native": {"state": "unread", "closed_by": "no-run"}}}
        sentence = cc._native_clause(tmp_path / ".prawduct", fact)
        assert "not rated into this round (no native run was on its way), so nothing on it gates" in sentence
        rated = {**fact, "body": {**fact["body"], "native": {"state": "rated", "rated_blocking": 0}}}
        assert "not rated" not in cc._native_clause(tmp_path / ".prawduct", rated)


class TestAVerifyPassClearsANativeBlocker:
    """Chunk 04's acceptance in-process: a paired round's native BLOCKING holds the branch's
    coverage gate, and the next `verify-resolutions` pass — begun, reviewed and consolidated
    as one is — resolves it by its id, so the same gate passes."""

    def test_through_the_gate(self, rated_round, tmp_path, monkeypatch):
        from lib import gates

        repo, result = rated_round
        given = tmp_path / "rated.json"
        given.write_text(json.dumps(_rated(result["manifest"])))
        rc, message = native_review.submit(repo, repo / ".prawduct", result["id"], partial_file=given)
        assert rc == 0, message
        [native] = [f for f in _review_fact(repo, result["id"])["body"]["findings"] if f.get("source") == "native"]
        blocked = gates.branch_coverage_verdict(repo)
        assert blocked["status"] == "blocked", blocked
        assert [u["fid"] for u in blocked["verdict"]["unresolved"]] == [native["fid"]]
        (repo / "src" / "app.py").write_text("x = 2  # the crash on x, fixed\n")
        verify = _begin(repo, "verify-resolutions", monkeypatch, DEV)
        assert verify["manifest"].get("native_review"), "the first verify pass after a boundary review pairs"
        manifest = verify["manifest"]
        for role in manifest["roster"]:
            cc.partial_path(repo / ".prawduct", role, manifest["id"]).write_text(json.dumps({
                "role": role, "goals": "1-3", "dispatch_id": manifest["id"],
                "commit_reviewed": manifest["commit_reviewed"], "summary": "resolved",
                "findings": [], "observations": [],
                "resolutions": [{"review_id": result["id"], "fid": native["fid"], "disposition": "fixed"}],
            }))
        assert cc.consolidate(repo, trigger="explicit") == 0  # its native run never started: no wait
        _git(repo, "commit", "-qam", "fix the crash")
        assert gates.branch_coverage_verdict(repo)["status"] == "covered"

    def test_the_verify_pass_after_that_one_does_not_pair(self, rated_round, monkeypatch):
        """One branch, the real dispatch twice: the round that verifies a
        boundary review pairs, and the round that verifies that round does not
        and says why."""
        repo, result = rated_round
        assert cc.consolidate(repo, trigger="explicit", wait_for_native=False) == 0
        (repo / "src" / "app.py").write_text("x = 2  # a first fix\n")
        first = _begin(repo, "verify-resolutions", monkeypatch, DEV)
        assert first["manifest"]["verifies"] == result["id"]
        assert first["manifest"].get("native_review")
        _critic_partials(repo, first["manifest"])
        assert cc.consolidate(repo, trigger="explicit", wait_for_native=False) == 0
        (repo / "src" / "app.py").write_text("x = 3  # a second fix\n")
        second = _begin(repo, "verify-resolutions", monkeypatch, DEV)
        assert second["manifest"]["verifies"] == first["id"]
        assert "native_review" not in second["manifest"]
        [note] = [n for n in second["notes"] if n.startswith("native review not paired")]
        assert note == f"native review not paired: {cc.NATIVE_REVIEW_LATER_VERIFY}"


class TestTheDataModelNamesTheNativeFactKeys:
    """`.prawduct/artifacts/data-model.md` names every key a paired round writes on its
    fact: the `native` block's keys, each `closed_by` value, and the keys a native
    finding carries. Read from a round consolidated here, so a key added to the writer
    fails until the data model names it."""

    def test_every_written_key_is_named(self, rated_round, tmp_path):
        model = (Path(__file__).resolve().parent.parent / ".prawduct" / "artifacts" / "data-model.md").read_text()
        repo, result = rated_round
        role = result["manifest"]["roster"][0]
        rated = _rated(result["manifest"])
        rated["findings"][0]["duplicate_of"] = f"{role}#F1"
        given = tmp_path / "rated.json"
        given.write_text(json.dumps(rated))
        rc, message = native_review.submit(repo, repo / ".prawduct", result["id"], partial_file=given)
        assert rc == 0, message
        body = _review_fact(repo, result["id"])["body"]
        [native_finding] = [f for f in body["findings"] if f.get("source") == "native"]
        written = set(body["native"]) | {"source", "native_index", "rating", "duplicate_of"} & set(native_finding)
        # The keys a rated round does not write, each from the writer that does.
        optional = {"unrated_reason": native_review, "observations_dropped": cc}
        for key, module in optional.items():
            assert f'"{key}"' in Path(module.__file__).read_text(), key
        names = sorted(written | set(optional) | set(native_review.NATIVE_CLOSED_BY))
        assert len(written) >= 9, written  # the block's seven keys and the finding's
        missing = [k for k in names if f"`{k}`" not in model]
        assert not missing, f"data-model.md does not name {missing}"
