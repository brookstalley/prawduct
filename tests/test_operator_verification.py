"""Tests for F10 — operator-verification queue."""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1] / "plugin"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from lib import operator_verification as ov  # noqa: E402


# =============================================================================
# Parser + round-trip
# =============================================================================


class TestParseOperatorVerification:
    def test_empty_content(self):
        preamble, entries = ov.parse_operator_verification("")
        assert preamble == ""
        assert entries == []

    def test_preamble_only(self):
        preamble, entries = ov.parse_operator_verification(
            "# Header\n\nSome intro prose.\n"
        )
        assert "# Header" in preamble
        assert entries == []

    def test_single_entry(self):
        content = (
            "# Header\n"
            "\n"
            "## VRF-001 — Chunk 14 — sample\n"
            "\n"
            "**Status:** pending\n"
            "**Added:** 2026-05-19\n"
        )
        preamble, entries = ov.parse_operator_verification(content)
        assert "# Header" in preamble
        assert len(entries) == 1
        assert entries[0].vrf_id == "VRF-001"
        assert entries[0].status == "pending"

    def test_multiple_entries_in_order(self):
        content = (
            "## VRF-001 — Chunk 1 — first\n"
            "**Status:** verified\n"
            "\n"
            "## VRF-002 — Chunk 2 — second\n"
            "**Status:** pending\n"
            "\n"
            "## VRF-003 — Chunk 3 — third\n"
            "**Status:** accepted\n"
        )
        _, entries = ov.parse_operator_verification(content)
        assert [e.vrf_id for e in entries] == ["VRF-001", "VRF-002", "VRF-003"]
        assert [e.status for e in entries] == ["verified", "pending", "accepted"]

    def test_unrelated_heading_treated_as_preamble(self):
        # Headings that don't match ``## VRF-`` shouldn't accidentally be
        # parsed as queue entries (e.g. ``## Notes``).
        content = (
            "# Title\n"
            "## Notes\n"
            "Just a notes section, not a VRF entry.\n"
            "## VRF-001 — Chunk N — real entry\n"
            "**Status:** pending\n"
        )
        preamble, entries = ov.parse_operator_verification(content)
        assert "## Notes" in preamble
        assert "Just a notes section" in preamble
        assert len(entries) == 1
        assert entries[0].vrf_id == "VRF-001"

    def test_missing_status_line_defaults_to_pending(self):
        # Missing/malformed status falls back to pending so the gate
        # surfaces the problem rather than silently passing.
        content = (
            "## VRF-001 — sample\n"
            "Body without a Status line at all.\n"
        )
        _, entries = ov.parse_operator_verification(content)
        assert entries[0].status == "pending"

    def test_unknown_status_value_defaults_to_pending(self):
        content = (
            "## VRF-001 — sample\n"
            "**Status:** wibble\n"
        )
        _, entries = ov.parse_operator_verification(content)
        assert entries[0].status == "pending"

    def test_round_trip_preserves_body(self):
        content = (
            "# Header\n"
            "<!-- comment -->\n"
            "\n"
            "## VRF-001 — Chunk 14 — sample\n"
            "\n"
            "**Status:** pending\n"
            "**Added:** 2026-05-19\n"
            "**Where to verify:** somewhere\n"
            "\n"
            "**Verify:**\n"
            "- thing 1\n"
            "- thing 2\n"
        )
        preamble, entries = ov.parse_operator_verification(content)
        out = ov.format_operator_verification(preamble, entries)
        # Round-trip is byte-exact up to trailing newline normalization.
        re_preamble, re_entries = ov.parse_operator_verification(out)
        assert re_preamble == preamble
        assert len(re_entries) == 1
        assert re_entries[0].vrf_id == "VRF-001"
        assert "- thing 1" in "\n".join(re_entries[0].body_lines)
        assert "- thing 2" in "\n".join(re_entries[0].body_lines)


# =============================================================================
# Mutators (mark_verified / mark_accepted)
# =============================================================================


class TestMarkVerified:
    def _entry(self, status: str = "pending") -> ov.VerificationEntry:
        return ov.VerificationEntry(
            vrf_id="VRF-001",
            heading="## VRF-001 — sample",
            body_lines=[f"**Status:** {status}", "**Added:** 2026-05-19"],
        )

    def test_pending_to_verified(self):
        entry = self._entry("pending")
        ov.mark_verified(entry, today=date(2026, 5, 19))
        assert entry.status == "verified"
        joined = "\n".join(entry.body_lines)
        assert "**Verified:** 2026-05-19" in joined

    def test_already_verified_is_noop(self):
        entry = self._entry("verified")
        original_lines = list(entry.body_lines)
        ov.mark_verified(entry, today=date(2026, 5, 19))
        assert entry.body_lines == original_lines  # no Verified line appended

    def test_accepted_refuses_verify(self):
        entry = self._entry("accepted")
        before = list(entry.body_lines)
        result = ov.mark_verified(entry, today=date(2026, 5, 19))
        assert result["status"] == "refused"
        assert "accepted" in result["reason"]
        assert entry.body_lines == before


class TestMarkAccepted:
    def _entry(self, status: str = "pending") -> ov.VerificationEntry:
        return ov.VerificationEntry(
            vrf_id="VRF-001",
            heading="## VRF-001 — sample",
            body_lines=[f"**Status:** {status}", "**Added:** 2026-05-19"],
        )

    def test_pending_to_accepted_with_rationale(self):
        entry = self._entry("pending")
        ov.mark_accepted(
            entry, rationale="shipping for demo", today=date(2026, 5, 19)
        )
        assert entry.status == "accepted"
        joined = "\n".join(entry.body_lines)
        assert "**Accepted:** 2026-05-19 — rationale: shipping for demo" in joined

    def test_empty_rationale_rejected(self):
        entry = self._entry("pending")
        before = list(entry.body_lines)
        result = ov.mark_accepted(entry, rationale="", today=date(2026, 5, 19))
        assert result["status"] == "refused"
        assert "rationale" in result["reason"]
        assert entry.body_lines == before

    def test_whitespace_only_rationale_rejected(self):
        entry = self._entry("pending")
        before = list(entry.body_lines)
        result = ov.mark_accepted(entry, rationale="   ", today=date(2026, 5, 19))
        assert result["status"] == "refused"
        assert "rationale" in result["reason"]
        assert entry.body_lines == before

    def test_already_accepted_is_noop(self):
        entry = self._entry("accepted")
        original_lines = list(entry.body_lines)
        ov.mark_accepted(
            entry, rationale="new reason", today=date(2026, 5, 19)
        )
        assert entry.body_lines == original_lines

    def test_already_verified_is_noop(self):
        # Verified is a drained state — no need to also accept.
        entry = self._entry("verified")
        original_lines = list(entry.body_lines)
        ov.mark_accepted(
            entry, rationale="overriding", today=date(2026, 5, 19)
        )
        assert entry.body_lines == original_lines


# =============================================================================
# Counting helpers
# =============================================================================


class TestPendingHelpers:
    def test_count_pending(self):
        entries = [
            ov.VerificationEntry("VRF-001", "## h", ["**Status:** pending"]),
            ov.VerificationEntry("VRF-002", "## h", ["**Status:** verified"]),
            ov.VerificationEntry("VRF-003", "## h", ["**Status:** pending"]),
            ov.VerificationEntry("VRF-004", "## h", ["**Status:** accepted"]),
        ]
        assert ov.count_pending(entries) == 2
        pending = ov.pending_entries(entries)
        assert [e.vrf_id for e in pending] == ["VRF-001", "VRF-003"]


# =============================================================================
# operator_verification_required read through core.read_bool_flag (column-0 scanner)
# =============================================================================


def _required(state_path: Path) -> bool:
    """The flag's value as the check reads it (the function this class once
    called directly was folded into ``core.read_bool_flag``, #777)."""
    from lib import core

    return core.read_bool_flag(state_path, "operator_verification_required")["value"]


class TestIsOperatorVerificationRequired:
    def test_missing_file_is_false(self, tmp_path: Path):
        assert (
            _required(tmp_path / "nope.yaml")
            is False
        )

    def test_missing_key_is_false(self, tmp_path: Path):
        state = tmp_path / "state.yaml"
        state.write_text("other_key: true\n")
        assert _required(state) is False

    def test_true_value_recognized(self, tmp_path: Path):
        state = tmp_path / "state.yaml"
        state.write_text("operator_verification_required: true\n")
        assert _required(state) is True

    def test_false_value_recognized(self, tmp_path: Path):
        state = tmp_path / "state.yaml"
        state.write_text("operator_verification_required: false\n")
        assert _required(state) is False

    def test_indented_occurrence_ignored(self, tmp_path: Path):
        # Nested mention inside a YAML block must not count as the top-level
        # declaration.
        state = tmp_path / "state.yaml"
        state.write_text(
            "nested:\n  operator_verification_required: true\n"
        )
        assert _required(state) is False

    def test_inline_comment_tolerated(self, tmp_path: Path):
        # Mirrors the Chunk 10 detector/mutator inline-comment lesson.
        state = tmp_path / "state.yaml"
        state.write_text(
            "operator_verification_required: true  # F10 opt-in\n"
        )
        assert _required(state) is True


# =============================================================================
# run_check_operator_verification
# =============================================================================


def _make_product(tmp_path: Path, *, required: bool, queue_body: str = "") -> Path:
    product = tmp_path / "product"
    prawduct = product / ".prawduct"
    prawduct.mkdir(parents=True)
    state = (
        "operator_verification_required: "
        + ("true" if required else "false")
        + "\n"
    )
    (prawduct / "project-state.yaml").write_text(state)
    if queue_body:
        (prawduct / "operator-verification.md").write_text(queue_body)
    return product


class TestRunCheckOperatorVerification:
    def test_gate_off_returns_satisfied(self, tmp_path: Path):
        product = _make_product(tmp_path, required=False)
        result = ov.run_check_operator_verification(product)
        assert result["required"] is False
        assert result["pending"] == 0
        assert result["first_pending"] is None

    def test_gate_on_no_queue_file(self, tmp_path: Path):
        product = _make_product(tmp_path, required=True)
        result = ov.run_check_operator_verification(product)
        assert result["required"] is True
        assert result["pending"] == 0
        assert "no queue file" in result["message"]

    def test_gate_on_empty_queue(self, tmp_path: Path):
        product = _make_product(
            tmp_path, required=True, queue_body="# Empty queue\n"
        )
        result = ov.run_check_operator_verification(product)
        assert result["pending"] == 0

    def test_gate_on_pending_entry(self, tmp_path: Path):
        product = _make_product(
            tmp_path,
            required=True,
            queue_body=(
                "# Queue\n\n"
                "## VRF-001 — sample\n**Status:** pending\n"
            ),
        )
        result = ov.run_check_operator_verification(product)
        assert result["pending"] == 1
        assert result["first_pending"] == "VRF-001"
        assert "blocking" in result["message"]
        # Plural / singular phrasing — single pending uses singular.
        assert "entry" in result["message"]

    def test_gate_on_multiple_pending_pluralized(self, tmp_path: Path):
        product = _make_product(
            tmp_path,
            required=True,
            queue_body=(
                "## VRF-001 — a\n**Status:** pending\n\n"
                "## VRF-002 — b\n**Status:** pending\n"
            ),
        )
        result = ov.run_check_operator_verification(product)
        assert result["pending"] == 2
        assert "entries" in result["message"]

    def test_drained_entries_dont_block(self, tmp_path: Path):
        product = _make_product(
            tmp_path,
            required=True,
            queue_body=(
                "## VRF-001 — a\n**Status:** verified\n\n"
                "## VRF-002 — b\n**Status:** accepted\n"
            ),
        )
        result = ov.run_check_operator_verification(product)
        assert result["pending"] == 0


# =============================================================================
# run_verify_entry
# =============================================================================


class TestRunVerifyEntry:
    def test_no_prawduct_dir_errors(self, tmp_path: Path):
        result = ov.run_verify_entry(tmp_path / "nope", "VRF-001")
        assert "error" in result
        assert "Not a prawduct product" in result["error"]

    def test_no_queue_file_errors(self, tmp_path: Path):
        product = _make_product(tmp_path, required=True)
        result = ov.run_verify_entry(product, "VRF-001")
        assert "error" in result
        assert "No operator-verification queue" in result["error"]

    def test_unknown_id_errors(self, tmp_path: Path):
        product = _make_product(
            tmp_path,
            required=True,
            queue_body="## VRF-001 — a\n**Status:** pending\n",
        )
        result = ov.run_verify_entry(product, "VRF-999")
        assert "error" in result
        assert "VRF-999" in result["error"]

    def test_pending_to_verified(self, tmp_path: Path):
        product = _make_product(
            tmp_path,
            required=True,
            queue_body="## VRF-001 — a\n**Status:** pending\n",
        )
        result = ov.run_verify_entry(
            product, "VRF-001", today=date(2026, 5, 19)
        )
        assert "error" not in result
        assert result["previous_status"] == "pending"
        assert result["status"] == "verified"
        assert result["actions"]
        # File was written back.
        queue = (product / ".prawduct" / "operator-verification.md").read_text()
        assert "**Status:** verified" in queue
        assert "**Verified:** 2026-05-19" in queue

    def test_already_verified_is_noop(self, tmp_path: Path):
        product = _make_product(
            tmp_path,
            required=True,
            queue_body="## VRF-001 — a\n**Status:** verified\n",
        )
        result = ov.run_verify_entry(product, "VRF-001")
        assert result["previous_status"] == "verified"
        assert result["status"] == "verified"
        assert not result["actions"]
        assert result["notes"]

    def test_accepted_entry_refuses_verify(self, tmp_path: Path):
        product = _make_product(
            tmp_path,
            required=True,
            queue_body="## VRF-001 — a\n**Status:** accepted\n",
        )
        result = ov.run_verify_entry(product, "VRF-001")
        assert "error" in result
        assert "accepted" in result["error"]


# =============================================================================
# run_accept_pending
# =============================================================================


class TestRunAcceptPending:
    def test_empty_rationale_rejected(self, tmp_path: Path):
        product = _make_product(tmp_path, required=True)
        result = ov.run_accept_pending(product, "   ")
        assert "error" in result

    def test_no_pending_returns_clean(self, tmp_path: Path):
        product = _make_product(
            tmp_path,
            required=True,
            queue_body="## VRF-001 — a\n**Status:** verified\n",
        )
        result = ov.run_accept_pending(product, "rationale")
        assert "error" not in result
        assert result["accepted_ids"] == []
        assert result["notes"]

    def test_pending_to_accepted_with_rationale(self, tmp_path: Path):
        product = _make_product(
            tmp_path,
            required=True,
            queue_body=(
                "## VRF-001 — a\n**Status:** pending\n\n"
                "## VRF-002 — b\n**Status:** verified\n\n"
                "## VRF-003 — c\n**Status:** pending\n"
            ),
        )
        result = ov.run_accept_pending(
            product, "shipping for demo", today=date(2026, 5, 19)
        )
        assert result["accepted_ids"] == ["VRF-001", "VRF-003"]
        queue = (product / ".prawduct" / "operator-verification.md").read_text()
        # VRF-002 (verified) untouched, others now accepted with rationale.
        assert queue.count("**Status:** accepted") == 2
        assert queue.count("**Status:** verified") == 1
        assert (
            "**Accepted:** 2026-05-19 — rationale: shipping for demo"
            in queue
        )


# =============================================================================
# prawduct-hook check-operator-verification / accept-operator-verification
# (through the hook's `main`, so the plugin-runtime dispatch wiring is exercised)
# =============================================================================


def _run_hook(project_dir: Path, *args: str) -> subprocess.CompletedProcess:
    """Invoke the plugin runtime the way a governed repo does.

    Module-level rather than a method so a second dispatch class can reach it
    without subclassing the first — inheriting a pytest class re-collects its
    tests, so the tidy-looking reuse silently runs three dispatch tests twice. In-process
    (`tests/_hook_inproc.py`): the dispatch is what these test, not the process boundary.
    """
    from _hook_inproc import run_hook  # noqa: PLC0415

    home = Path(project_dir).parent / "_home"
    home.mkdir(exist_ok=True)
    return run_hook(
        *args,
        cwd=project_dir,
        env={"HOME": str(home), "CLAUDE_PROJECT_DIR": str(project_dir),
             "CLAUDE_PLUGIN_ROOT": str(REPO_ROOT)},
    )


class TestPrawductHookOperatorVerification:
    """Entry-point coverage of the plugin runtime's dispatch wiring.

    Kept intentionally minimal — three dispatch tests verify the
    commands are reachable and exit-code semantics are correct. Branch
    coverage of the underlying logic lives in the in-process
    Test* classes above.
    """

    def _hook(self, project_dir: Path, *args: str) -> subprocess.CompletedProcess:
        return _run_hook(project_dir, *args)

    def test_check_dispatch_returns_0_when_gate_off(self, tmp_path: Path):
        product = _make_product(tmp_path, required=False)
        cp = self._hook(product, "check-operator-verification")
        assert cp.returncode == 0

    def test_check_dispatch_returns_1_with_pending(self, tmp_path: Path):
        product = _make_product(
            tmp_path,
            required=True,
            queue_body="## VRF-001 — a\n**Status:** pending\n",
        )
        cp = self._hook(product, "check-operator-verification")
        assert cp.returncode == 1

    def test_accept_dispatch_requires_rationale_arg(self, tmp_path: Path):
        product = _make_product(
            tmp_path,
            required=True,
            queue_body="## VRF-001 — a\n**Status:** pending\n",
        )
        cp = self._hook(product, "accept-operator-verification")
        assert cp.returncode == 1
        assert "rationale" in cp.stderr.lower()




# =============================================================================
# encoding round trip — the writer and the reader must agree
# =============================================================================


class TestQueueEncodingRoundTrip:
    """`_write_queue` and `_load_queue` must use the same encoding.

    They were self-inverse by accident: both used the locale encoding, so a
    mangled write was mangled back on read and nothing was observably wrong.
    When the shared writer's default became utf-8, a bare `read_text()` here
    would have made the pair asymmetric — and this queue is a **committed
    product file**, so the next status mutation would rewrite it transcoded.

    Runs under a forced non-UTF-8 locale in a subprocess: on a UTF-8 host both
    halves agree whatever they ask for, so an in-process assertion passes
    identically against the broken code. The reader guard is invisible without
    this, which is how it shipped untested in the first place.
    """

    _ENV_KEYS = {
        "LC_ALL": "C",
        "LANG": "C",
        "PYTHONUTF8": "0",
        "PYTHONCOERCECLOCALE": "0",
    }

    @pytest.mark.uncacheable("its subject is a fresh interpreter under a C locale")
    def test_non_ascii_survives_write_then_read_under_c_locale(self, tmp_path):
        import os

        queue = tmp_path / "operator-verification.md"
        # An em-dash and an accent: exactly what this queue's prose carries.
        preamble = "# Operator verification\n\nEntries below — verify each.\n\n"
        script = (
            "from pathlib import Path\n"
            "from lib import operator_verification as ov\n"
            f"q = Path({str(queue)!r})\n"
            f"ov._write_queue(q, {preamble!r}, [])\n"
            "pre, entries = ov._load_queue(q)\n"
            "assert '\\u2014' in pre, 'em-dash did not survive the round trip'\n"
            "print('ok')\n"
        )
        # The script goes to a FILE, not to `-c`. Under `LC_ALL=C` on Linux,
        # Python decodes argv with the C locale's ASCII codec, so the em-dash in
        # this source arrives as surrogates and the interpreter dies with
        # "Unable to decode the command from the command line" before reaching
        # the assertion — the test failing for its own delivery mechanism rather
        # than for the encoding behaviour it exists to check. macOS hides this
        # by always decoding argv as UTF-8, which is why it took a Linux CI
        # runner to surface. Source *files* are UTF-8 by language definition
        # (PEP 3120) regardless of locale, so the intent survives intact and
        # only ASCII crosses the command line.
        runner = tmp_path / "roundtrip.py"
        runner.write_text(script, encoding="utf-8")
        env = {**os.environ, **self._ENV_KEYS, "PYTHONPATH": str(REPO_ROOT)}
        result = subprocess.run(
            [sys.executable, str(runner)], capture_output=True, text=True, env=env
        )
        assert result.returncode == 0, (
            "the queue write/read pair disagrees about encoding under a "
            f"non-UTF-8 locale. stderr={result.stderr!r}"
        )
        assert queue.read_bytes().decode("utf-8").startswith("# Operator verification")

    def test_readers_ask_for_utf8_in_source(self):
        """Source pin, mirroring the writer's pin in test_atomic_state_writes.

        A behavioural test cannot see a reader that is never reached on this
        host; the source pin can, and it is what makes a reverted guard fail
        somewhere rather than nowhere.
        """
        src = (REPO_ROOT / "lib" / "operator_verification.py").read_text(encoding="utf-8")
        assert 'queue_path.read_text(encoding="utf-8")' in src, (
            "_load_queue must decode utf-8 — it reads back what _write_queue "
            "wrote through the shared utf-8 writer"
        )
        # #777: the flag read moved out of this module into the one owner,
        # `core.read_bool_flag`, so the utf-8 pin follows it there and this
        # module is pinned to NOT read the state file itself again (a second
        # reader is how the fail-open copy came back).
        core_src = (REPO_ROOT / "lib" / "core.py").read_text(encoding="utf-8")
        flag_reader = core_src[core_src.index("def read_bool_flag"):core_src.index("\ndef ", core_src.index("def read_bool_flag") + 1)]
        assert 'path.read_text(encoding="utf-8")' in flag_reader, (
            "the operator_verification_required read must decode utf-8"
        )
        assert "state_path.read_text" not in src
        # Receiver-qualified so the assertion cannot be satisfied or broken by
        # prose: the docstring above the fix names ``read_text()`` on purpose.
        assert "queue_path.read_text()" not in src, (
            "a bare read_text() reintroduces the locale-encoding asymmetry"
        )
        assert "state_path.read_text()" not in src


# ---------------------------------------------------------------------------
# A queue that could not be READ is not a queue that is EMPTY.
#
# The reported failure was a repo holding 32 entries as bullets under one
# `## Pending` heading: `parse_operator_verification` recognised none of them,
# `run_check_operator_verification` reported `pending: 0`, and the gate blocked
# on nothing while every entry sat unseen. The parser's leniency is deliberate
# and unchanged — it is what lets a trailing `## Notes` section coexist with
# real entries — so the fix is downstream, at the frame that discards the
# preamble those unrecognised lines land in.
#
# The two silence tests are the load-bearing ones. A gate that fires on a
# healthy repo is worse than the bug, and this one BLOCKS `/pr create`, so both
# real corpora prawduct ships or maintains are asserted quiet.
# ---------------------------------------------------------------------------

import sys as _sys  # noqa: E402
from pathlib import Path as _Path  # noqa: E402

_PLUGIN = str(_Path(__file__).resolve().parent.parent / "plugin")
if _PLUGIN not in _sys.path:
    _sys.path.insert(0, _PLUGIN)

from lib import core as _core  # noqa: E402
from lib import operator_verification as _ov  # noqa: E402


def _repo(tmp_path, queue_text, *, required=True):
    prawduct = tmp_path / ".prawduct"
    prawduct.mkdir(parents=True, exist_ok=True)
    (prawduct / "project-state.yaml").write_text(
        f"operator_verification_required: {'true' if required else 'false'}\n",
        encoding="utf-8",
    )
    if queue_text is not None:
        (prawduct / "operator-verification.md").write_text(queue_text, encoding="utf-8")
    return tmp_path


_FIELD_SHAPE = """# Operator Verification Queue

## Pending

- VRF-001 check the dashboard renders
- VRF-002 confirm the webhook fires
- VRF-003 verify the export
"""


import subprocess as _subprocess  # noqa: E402

_HOOK_PATH = _Path(__file__).resolve().parent.parent / "plugin" / "bin" / "prawduct-hook"


def _run_check(repo):
    """Invoke the gate against `repo` with the project PINNED to it.

    `cwd` alone does not aim it: `gitstate.resolve_project_dir` returns the
    `CLAUDE_PROJECT_DIR` pin whenever cwd is not a git work tree, and a pytest
    `tmp_path` never is, so an ambient pin (a developer's session sets one)
    would grade the real repo instead of the fixture. `run_hook` sheds the
    ambient one and this call sets its own. These calls are read-only, so the
    failure would be a spurious result rather than a mutation. The destructive
    form of the same mistake is a `--apply`-capable command graded against the
    real repo: `tests/test_norm_index_scaffold.py::_run` pins the project for
    one that writes.
    """
    return _run_hook_env(repo, "check-operator-verification")


def test_unparsed_queue_blocks_instead_of_reporting_empty(tmp_path):
    """The field case: entries in a shape the parser does not recognise."""
    result = _ov.run_check_operator_verification(_repo(tmp_path, _FIELD_SHAPE))

    assert result["queue_status"] == _ov.QUEUE_UNREADABLE
    assert result["unparsed_lines"] == 4
    assert "NOT a clear queue" in result["message"]


def test_unparsed_queue_refusal_forbids_rewriting_the_queue(tmp_path):
    """An agent meeting this refusal will reach for the file.

    Reformatting an operator-authored record to satisfy a gate is a silent
    edit nobody reviewed — a worse outcome than the silent no-op being fixed,
    so the refusal has to say so in the imperative.
    """
    result = _ov.run_check_operator_verification(_repo(tmp_path, _FIELD_SHAPE))

    assert "DO NOT rewrite the queue" in result["message"]


def test_the_shipped_template_is_not_flagged(tmp_path):
    """Pinned against the real artifact, not a fixture copy.

    `init_product` copies this file verbatim, so a discriminator that fires on
    it fires on every freshly onboarded repo.
    """
    template = (_Path(_core.TEMPLATES_DIR) / "operator-verification.md").read_text(
        encoding="utf-8"
    )

    result = _ov.run_check_operator_verification(_repo(tmp_path, template))

    assert result["queue_status"] == _ov.QUEUE_OK


def test_this_repos_own_live_queue_is_not_flagged():
    """The other real corpus. A false positive here blocks this repo's own PRs."""
    live = _Path(__file__).resolve().parent.parent / ".prawduct" / "operator-verification.md"
    if not live.is_file():
        import pytest as _pytest
        _pytest.skip("no live queue in this checkout")

    preamble, entries = _ov.parse_operator_verification(live.read_text(encoding="utf-8"))

    assert entries, "the live queue should parse"
    assert _ov.unparsed_content_lines(preamble) == []


def test_a_genuinely_empty_queue_still_reports_empty(tmp_path):
    result = _ov.run_check_operator_verification(
        _repo(tmp_path, "# Operator Verification Queue\n\n<!-- notes -->\n")
    )

    assert result["queue_status"] == _ov.QUEUE_OK
    assert result["pending"] == 0
    assert "empty" in result["message"]


def test_a_missing_queue_file_still_reports_empty(tmp_path):
    result = _ov.run_check_operator_verification(_repo(tmp_path, None))

    assert result["queue_status"] == _ov.QUEUE_OK
    assert result["pending"] == 0


def test_a_notes_section_beside_real_entries_is_not_flagged(tmp_path):
    """The leniency this fix deliberately preserves."""
    text = (
        "# Operator Verification Queue\n\n"
        "## VRF-001 — Chunk 01 — a thing\n\n**Status:** pending\n\n"
        "## Notes\n\nsome free prose the parser ignores\n"
    )
    result = _ov.run_check_operator_verification(_repo(tmp_path, text))

    assert result["queue_status"] == _ov.QUEUE_OK
    assert result["pending"] == 1


def test_not_required_short_circuits_before_the_new_check(tmp_path):
    """Only a repo that opted into this gate can be blocked by it."""
    result = _ov.run_check_operator_verification(
        _repo(tmp_path, _FIELD_SHAPE, required=False)
    )

    assert result["required"] is False
    assert result["queue_status"] == _ov.QUEUE_OK


def test_every_check_result_carries_the_same_keys(tmp_path):
    """A caller must not have to know which branch produced its result."""
    keys = None
    for text, required in [
        (_FIELD_SHAPE, True),
        (None, True),
        ("# Operator Verification Queue\n", True),
        (_FIELD_SHAPE, False),
        ("## VRF-1 — c — t\n\n**Status:** pending\n", True),
    ]:
        result = _ov.run_check_operator_verification(_repo(tmp_path, text, required=required))
        if keys is None:
            keys = set(result)
        assert set(result) == keys
        for f in (tmp_path / ".prawduct").glob("operator-verification.md"):
            f.unlink()


def test_accept_pending_refuses_an_unparsed_queue(tmp_path):
    """The override reaches the same queue by a different door.

    Without this it reports "gate already satisfied" and records
    `accepted_ids: []` — a recorded bypass covering entries nobody read, which
    is worse than the check's version of the same bug because the operator has
    deliberately chosen to override and is entitled to know what they overrode.
    """
    result = _ov.run_accept_pending(_repo(tmp_path, _FIELD_SHAPE), "shipping anyway")

    assert "error" in result
    assert "parsed 0 entries" in result["error"]
    assert "accepted_ids" not in result


def test_accept_pending_still_reports_satisfied_on_a_genuinely_empty_queue(tmp_path):
    """The negative: refusing here would break every clean override."""
    result = _ov.run_accept_pending(
        _repo(tmp_path, "# Operator Verification Queue\n"), "shipping anyway"
    )

    assert "error" not in result
    assert result["accepted_ids"] == []


def test_accept_pending_does_not_rewrite_the_unparsed_queue(tmp_path):
    """It must refuse WITHOUT touching the file it refused over."""
    repo = _repo(tmp_path, _FIELD_SHAPE)
    queue = repo / ".prawduct" / "operator-verification.md"
    before = queue.read_text(encoding="utf-8")

    _ov.run_accept_pending(repo, "shipping anyway")

    assert queue.read_text(encoding="utf-8") == before


def test_cli_exits_3_on_an_unparsed_queue_not_1(tmp_path):
    """Exit 1 already means "pending entries, drain or override the first".

    Both of those remedies are inapplicable to a queue that yielded no entries,
    so reusing 1 would send the caller to a fix that cannot work — ending at the
    queue file, which is the move the refusal exists to prevent. 3 still blocks.
    """
    proc = _run_check(_repo(tmp_path, _FIELD_SHAPE))

    assert proc.returncode == 3, (proc.returncode, proc.stderr)
    assert proc.returncode != 1
    assert "NOT a clear queue" in proc.stderr


def test_cli_still_exits_1_on_genuinely_pending_entries(tmp_path):
    """The neighbour that must keep its meaning."""
    proc = _run_check(
        _repo(tmp_path, "## VRF-001 — Chunk 01 — a thing\n\n**Status:** pending\n")
    )

    assert proc.returncode == 1
    assert "VRF-001" in proc.stderr


# =============================================================================
# The write-only failure (#183)
# =============================================================================

TEMPLATE = REPO_ROOT / "templates" / "operator-verification.md"
LIVE_QUEUE = Path(__file__).resolve().parents[1] / ".prawduct" / "operator-verification.md"


def test_the_template_teaches_splitting_the_deferral():
    """The rule belongs where deferrals are MADE, not where they are drained.

    One entry in this repo's own queue deferred three integration facts together
    because "matcher semantics vary by Claude Code version". True of two of them.
    False of the third, which was a pure static question, was decidable that day,
    was broken, and sat unexamined for seventeen days while the entry that named
    it waited on a live session it never got. Deferring a statically-decidable
    claim alongside a genuinely-live one launders an untested assertion into a
    queue nobody reads.
    """
    text = TEMPLATE.read_text(encoding="utf-8")
    assert "SPLIT THE DEFERRAL" in text, (
        f"{TEMPLATE} must teach the split — 'can this be true in principle' "
        f"(static, testable now) vs 'does the harness actually do it' (live) — "
        f"at the moment of deferral, which is the only moment it can help"
    )
    assert "ONLY THE SECOND HALF BELONGS IN THIS QUEUE" in text, (
        "the split is useless without the consequence: the static half is a test "
        "you write now, not a queue entry"
    )
    assert "Drain before you flip" in text, (
        f"{TEMPLATE} must warn that turning the flag on makes the queue a "
        f"blocking gate — a queue full of un-dispositioned entries stops work "
        f"rather than starting it"
    )


def test_the_status_line_grammar_is_documented_where_it_bites():
    """Six live entries read as drained and parsed as pending (#183).

    `_STATUS_LINE_RE` takes one token and fails closed on anything else, so
    `**Status:** verified (2026-07-17, throwaway repo foo)` counts as PENDING.
    The parser is right to fail closed; what was missing was anyone saying so
    where an author writes the line.
    """
    for path in (TEMPLATE, LIVE_QUEUE):
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8").lower()
        assert "bare token and nothing else" in text, (
            f"{path} must state that `**Status:**` takes the bare token and "
            f"nothing else — trailing prose parses as malformed and fails "
            f"closed to `pending`, so the gate blocks on finished work"
        )


def test_every_pending_entry_in_the_live_queue_carries_a_disposition():
    """The acceptance criterion of #183, kept rather than done once.

    A queue is write-only when entries go in and nothing ever says what would
    take them out. Each pending entry must name what it turns on and whose
    harness can answer it — the four in this repo that genuinely need a live
    harness say so, which is a different and honest state from silence.
    """
    if not LIVE_QUEUE.is_file():
        pytest.skip("no live queue in this checkout")
    _preamble, entries = ov.parse_operator_verification(
        LIVE_QUEUE.read_text(encoding="utf-8")
    )
    undispositioned = [
        e.vrf_id
        for e in ov.pending_entries(entries)
        if "DRAIN DISPOSITION" not in "\n".join(e.body_lines)
    ]
    assert not undispositioned, (
        f"pending entries with no disposition: {undispositioned}. Every deferral "
        f"needs a dated `> === <date> — DRAIN DISPOSITION ===` block saying what "
        f"it turns on and whose harness answers it — written when you defer, not "
        f"when someone finally asks. Splitting it first (see the template) often "
        f"turns half of it into a test you can write today."
    )


# =============================================================================
# Unreadable status lines — refuse, never half-write
#
# The defect these pin: `_set_status_line` correctly reported "no status line
# to rewrite" and both mutators discarded that answer, appending a drain footer
# anyway. The status never moved, the footer said it had, the command exited 0
# saying so, and every re-run appended one more footer. Reported twice from two
# products a day apart (one root-caused by direct call, one inferred from the
# artifact), which is what identified the malformed shape as convergent rather
# than a typo: it is what an agent writes composing a compact entry header.
# =============================================================================


_COMBINED_METADATA_LINE = (
    "**Chunk:** a chunk · **Raised:** 2026-01-01 · **Status:** pending"
)


class TestStatusDefectClassification:
    """`status` is unchanged on every input; the defect is purely additive."""

    def test_well_formed_entry_has_no_defect(self):
        _, entries = ov.parse_operator_verification(
            "## VRF-001 — a\n**Status:** pending\n"
        )
        assert entries[0].status == "pending"
        assert entries[0].status_defect is None

    def test_status_inside_a_combined_metadata_line(self):
        _, entries = ov.parse_operator_verification(
            f"## VRF-001 — a\n{_COMBINED_METADATA_LINE}\n"
        )
        entry = entries[0]
        assert entry.status == "pending"  # strictness preserved: fails closed
        assert entry.status_defect.kind == ov.STATUS_DEFECT_UNPARSED_LINE
        assert entry.status_defect.line == _COMBINED_METADATA_LINE

    def test_first_body_line_is_prose_rather_than_a_status_line(self):
        _, entries = ov.parse_operator_verification(
            "## VRF-001 — a\nBody without a Status line at all.\n"
        )
        assert entries[0].status == "pending"
        assert entries[0].status_defect.kind == ov.STATUS_DEFECT_UNPARSED_LINE

    def test_entry_with_empty_body(self):
        _, entries = ov.parse_operator_verification("## VRF-001 — a\n\n")
        assert entries[0].status == "pending"
        assert entries[0].status_defect.kind == ov.STATUS_DEFECT_NO_STATUS_LINE
        assert entries[0].status_defect.line is None

    def test_unknown_status_token(self):
        _, entries = ov.parse_operator_verification(
            "## VRF-001 — a\n**Status:** wibble\n"
        )
        assert entries[0].status == "pending"
        assert entries[0].status_defect.kind == ov.STATUS_DEFECT_UNKNOWN_TOKEN

    def test_reader_and_writer_agree_on_which_line_is_the_status_line(self):
        """A later bare status line does not rescue a malformed first line.

        The two used to disagree: the reader required the status on the first
        non-blank body line, while the writer rewrote the first line matching
        the pattern *anywhere* in the body. On this entry that gap let the
        writer silently edit a line the reader never consults — changing the
        file while the entry went on reading `pending` forever.
        """
        _, entries = ov.parse_operator_verification(
            f"## VRF-001 — a\n{_COMBINED_METADATA_LINE}\n"
            "\n"
            "**Status:** pending\n"
        )
        entry = entries[0]
        assert entry.status_defect is not None
        before = list(entry.body_lines)
        assert ov.mark_verified(entry, today=date(2026, 5, 19))["status"] == "refused"
        assert entry.body_lines == before


class TestMutatorsRefuseRatherThanHalfWrite:
    def _malformed(self) -> ov.VerificationEntry:
        _, entries = ov.parse_operator_verification(
            f"## VRF-001 — a\n{_COMBINED_METADATA_LINE}\n"
        )
        return entries[0]

    def test_mark_verified_refuses_and_touches_nothing(self):
        entry = self._malformed()
        before = list(entry.body_lines)
        assert ov.mark_verified(entry, today=date(2026, 5, 19))["status"] == "refused"
        assert entry.body_lines == before
        assert not any("Verified" in line for line in entry.body_lines)

    def test_mark_accepted_refuses_and_touches_nothing(self):
        entry = self._malformed()
        before = list(entry.body_lines)
        result = ov.mark_accepted(entry, rationale="r", today=date(2026, 5, 19))
        assert result["status"] == "refused"
        assert result["reason"]
        assert entry.body_lines == before
        assert not any("Accepted" in line for line in entry.body_lines)

    def test_well_formed_entries_still_report_success(self):
        _, entries = ov.parse_operator_verification(
            "## VRF-001 — a\n**Status:** pending\n"
        )
        assert ov.mark_verified(entries[0], today=date(2026, 5, 19))["status"] == "ok"

    def test_already_verified_reports_no_work_outstanding(self):
        _, entries = ov.parse_operator_verification(
            "## VRF-001 — a\n**Status:** verified\n"
        )
        assert ov.mark_verified(entries[0], today=date(2026, 5, 19))["status"] == "ok"


class TestDescribeStatusDefect:
    """The refusal has to name the edit that WORKS, not merely say 'malformed'.

    Correcting the status word inside the combined line changes nothing — the
    reader never looks at that line's interior — so a message that stops at
    "malformed" sends an operator to make an edit that cannot help, twice.
    """

    def _describe(self, content: str) -> str:
        _, entries = ov.parse_operator_verification(content)
        return ov.describe_status_defect(
            entries[0].vrf_id, entries[0].status_defect
        )

    def test_quotes_the_offending_line_back(self):
        msg = self._describe(f"## VRF-001 — a\n{_COMBINED_METADATA_LINE}\n")
        assert _COMBINED_METADATA_LINE in msg

    def test_says_editing_in_place_will_not_help(self):
        msg = self._describe(f"## VRF-001 — a\n{_COMBINED_METADATA_LINE}\n")
        assert "NOT help" in msg
        assert "own line" in msg

    def test_unknown_token_lists_the_valid_ones(self):
        msg = self._describe("## VRF-001 — a\n**Status:** wibble\n")
        for token in ("pending", "verified", "accepted"):
            assert token in msg

    def test_claims_nothing_about_mutation(self):
        """The gate check shares this string and mutates nothing."""
        msg = self._describe(f"## VRF-001 — a\n{_COMBINED_METADATA_LINE}\n")
        assert "nothing was changed" not in msg.lower()


class TestRunnersRefuseAndWriteNothing:
    QUEUE = (
        "# Operator Verification Queue\n"
        "\n"
        "## VRF-101 — well formed\n"
        "\n"
        "**Status:** pending\n"
        "\n"
        "## VRF-102 — status inside a metadata line\n"
        "\n"
        f"{_COMBINED_METADATA_LINE}\n"
    )

    def test_verify_leaves_the_file_byte_identical(self, tmp_path: Path):
        product = _make_product(tmp_path, required=True, queue_body=self.QUEUE)
        queue = product / ".prawduct" / "operator-verification.md"
        before = queue.read_bytes()
        result = ov.run_verify_entry(product, "VRF-102", today=date(2026, 5, 19))
        assert "error" in result
        assert "Nothing was changed" in result["error"]
        assert queue.read_bytes() == before

    def test_verify_is_idempotent_when_refusing(self, tmp_path: Path):
        """Each re-run used to append one more `**Verified:**` footer."""
        product = _make_product(tmp_path, required=True, queue_body=self.QUEUE)
        queue = product / ".prawduct" / "operator-verification.md"
        before = queue.read_bytes()
        for _ in range(3):
            assert "error" in ov.run_verify_entry(
                product, "VRF-102", today=date(2026, 5, 19)
            )
        assert queue.read_bytes() == before

    def test_verify_still_drains_the_well_formed_sibling(self, tmp_path: Path):
        product = _make_product(tmp_path, required=True, queue_body=self.QUEUE)
        result = ov.run_verify_entry(product, "VRF-101", today=date(2026, 5, 19))
        assert "error" not in result
        assert result["status"] == "verified"

    def test_accept_is_all_or_nothing(self, tmp_path: Path):
        """One unreadable entry aborts the whole override, writing nothing.

        A bypass that covered every pending entry but one, silently, would
        record a decision about work nobody read — and the gate would go on
        blocking on the entry it skipped.
        """
        product = _make_product(tmp_path, required=True, queue_body=self.QUEUE)
        queue = product / ".prawduct" / "operator-verification.md"
        before = queue.read_bytes()
        result = ov.run_accept_pending(product, "shipping anyway", today=date(2026, 5, 19))
        assert "error" in result
        assert "no entries were accepted" in result["error"].lower()
        assert queue.read_bytes() == before

    def test_check_names_the_unreadable_entries_separately(self, tmp_path: Path):
        product = _make_product(tmp_path, required=True, queue_body=self.QUEUE)
        result = ov.run_check_operator_verification(product)
        assert result["pending"] == 2
        assert result["unparsed_status_entries"] == ["VRF-102"]
        assert "VRF-102" in result["message"]
        assert "cannot be drained or overridden" in result["message"]

    def test_check_does_not_offer_the_override_it_would_refuse(self, tmp_path: Path):
        """The override is all-or-nothing, so one unreadable entry stops it.

        Naming it as an available remedy here would repeat, one level up, the
        defect this whole change closes: advice that provably cannot work on
        the entry it is given about.
        """
        product = _make_product(tmp_path, required=True, queue_body=self.QUEUE)
        result = ov.run_check_operator_verification(product)
        assert "--accept-pending-verification \"rationale\"" not in result["message"]
        assert "override is unavailable" in result["message"]
        # The readable sibling is still reported as drainable.
        assert "1 can be drained" in result["message"]

    def test_check_on_a_queue_whose_only_pending_entry_is_unreadable(
        self, tmp_path: Path
    ):
        """The shape both upstream reports actually filed.

        Every other check test here pairs a readable entry with an unreadable
        one, so the `drainable == []` branch — no remedy is offered at all —
        was never taken. A regression that re-offered the override, or leaked a
        "0 can be drained" sentence, would have shipped green.
        """
        product = _make_product(
            tmp_path,
            required=True,
            queue_body=f"## VRF-001 — a\n{_COMBINED_METADATA_LINE}\n",
        )
        result = ov.run_check_operator_verification(product)
        assert result["pending"] == 1
        assert result["unparsed_status_entries"] == ["VRF-001"]
        assert "can be drained" not in result["message"]
        assert "--accept-pending-verification" not in result["message"]
        assert "1 entry cannot be drained or overridden" in result["message"]

    def test_check_pluralises_when_several_entries_are_unreadable(
        self, tmp_path: Path
    ):
        product = _make_product(
            tmp_path,
            required=True,
            queue_body=(
                f"## VRF-001 — a\n{_COMBINED_METADATA_LINE}\n\n"
                f"## VRF-002 — b\n{_COMBINED_METADATA_LINE}\n"
            ),
        )
        result = ov.run_check_operator_verification(product)
        assert result["unparsed_status_entries"] == ["VRF-001", "VRF-002"]
        assert "2 entries cannot be drained or overridden" in result["message"]
        assert "Their status counts as pending" in result["message"]

    def test_check_stays_silent_on_a_healthy_queue(self, tmp_path: Path):
        """The fix must add nothing to the output for a well-formed queue."""
        product = _make_product(
            tmp_path,
            required=True,
            queue_body="## VRF-001 — a\n**Status:** pending\n",
        )
        result = ov.run_check_operator_verification(product)
        assert result["unparsed_status_entries"] == []
        assert "cannot be drained" not in result["message"]

    def test_every_check_branch_carries_the_same_keys(self, tmp_path: Path):
        """The runner's docstring promises identical keys on every branch."""
        cases = [
            _make_product(tmp_path / "off", required=False),
            _make_product(tmp_path / "empty", required=True),
            _make_product(
                tmp_path / "ok",
                required=True,
                queue_body="## VRF-001 — a\n**Status:** pending\n",
            ),
            _make_product(
                tmp_path / "unreadable",
                required=True,
                queue_body="## Pending\n- an item in some other format\n",
            ),
        ]
        shapes = {
            frozenset(ov.run_check_operator_verification(p)) for p in cases
        }
        assert len(shapes) == 1, shapes
        assert "unparsed_status_entries" in next(iter(shapes))


# =============================================================================
# The write path must not damage the file it was handed
#
# The queue is an operator-authored record. Every defect below hits WELL-FORMED
# entries — they are not consequences of the malformed shape above, and each
# one edited a part of the file nobody asked this command to touch.
# =============================================================================


class TestWritePathPreservesTheFile:
    def test_round_trip_is_identity_including_the_preamble_blank_line(self):
        """Parse → format with no mutation must return the input unchanged.

        The preamble was joined with separators and re-terminated with a single
        newline, which cannot tell "the last preamble line was blank" from "no
        trailing newline" — so each drain deleted the blank line between the
        file's header comment and its first entry.
        """
        content = (
            "# Operator Verification Queue\n"
            "\n"
            "<!-- a header comment -->\n"
            "\n"
            "## VRF-001 — a\n"
            "\n"
            "**Status:** pending\n"
        )
        preamble, entries = ov.parse_operator_verification(content)
        assert ov.format_operator_verification(preamble, entries) == content

    def test_drained_entry_does_not_weld_itself_to_the_next_heading(self):
        content = (
            "## VRF-001 — a\n"
            "\n"
            "**Status:** pending\n"
            "\n"
            "## VRF-002 — b\n"
            "\n"
            "**Status:** pending\n"
        )
        preamble, entries = ov.parse_operator_verification(content)
        assert ov.mark_verified(entries[0], today=date(2026, 5, 19))["status"] == "ok"
        out = ov.format_operator_verification(preamble, entries)
        assert "**Verified:** 2026-05-19\n\n## VRF-002" in out

    def test_drain_adds_exactly_one_blank_line_above_the_footer(self):
        content = "## VRF-001 — a\n\n**Status:** pending\n\n"
        preamble, entries = ov.parse_operator_verification(content)
        assert ov.mark_verified(entries[0], today=date(2026, 5, 19))["status"] == "ok"
        out = ov.format_operator_verification(preamble, entries)
        assert "**Status:** verified\n\n**Verified:**" in out

    def test_repeated_drains_do_not_accumulate_blank_lines(self):
        """Idempotence on the file, not just on the status token."""
        content = "## VRF-001 — a\n\n**Status:** pending\n"
        preamble, entries = ov.parse_operator_verification(content)
        ov.mark_verified(entries[0], today=date(2026, 5, 19))
        once = ov.format_operator_verification(preamble, entries)
        preamble2, entries2 = ov.parse_operator_verification(once)
        ov.mark_verified(entries2[0], today=date(2026, 5, 19))
        assert ov.format_operator_verification(preamble2, entries2) == once

    def test_draining_the_last_entry_invents_no_trailing_blank_line(self):
        """A drain must not author an end-of-file line nobody asked for.

        Asserted on the exact bytes: the substring checks above pass whether or
        not a trailing blank is appended, which is how this went unnoticed.
        """
        content = "## VRF-001 — a\n\n**Status:** pending\n"
        preamble, entries = ov.parse_operator_verification(content)
        assert ov.mark_verified(entries[0], today=date(2026, 5, 19))["status"] == "ok"
        out = ov.format_operator_verification(preamble, entries)
        assert out == (
            "## VRF-001 — a\n"
            "\n"
            "**Status:** verified\n"
            "\n"
            "**Verified:** 2026-05-19\n"
        )

    def test_draining_a_middle_entry_keeps_its_separator_exactly(self):
        content = (
            "## VRF-001 — a\n\n**Status:** pending\n\n"
            "## VRF-002 — b\n\n**Status:** pending\n"
        )
        preamble, entries = ov.parse_operator_verification(content)
        assert ov.mark_verified(entries[0], today=date(2026, 5, 19))["status"] == "ok"
        out = ov.format_operator_verification(preamble, entries)
        assert out == (
            "## VRF-001 — a\n"
            "\n"
            "**Status:** verified\n"
            "\n"
            "**Verified:** 2026-05-19\n"
            "\n"
            "## VRF-002 — b\n"
            "\n"
            "**Status:** pending\n"
        )

    def test_a_mixed_whitespace_tail_comes_back_in_its_original_order(self):
        """The one shape that can tell "verbatim" from "the same lines, reversed".

        Every other tail in this class is all-empty, so it round-trips
        identically under either implementation and none of them would go red
        if the tail were restored backwards. Here the trailing run is
        ``["", "   "]``: reversing it moves the indented line above the blank,
        which changes bytes the drain never named. Turns red if the tail is
        rebuilt by popping onto a list and extending it back.
        """
        content = (
            "## VRF-001 \u2014 a\n\n**Status:** pending\n\n   \n"
            "## VRF-002 \u2014 b\n\n**Status:** pending\n"
        )
        preamble, entries = ov.parse_operator_verification(content)
        assert ov.mark_verified(entries[0], today=date(2026, 5, 19))["status"] == "ok"
        out = ov.format_operator_verification(preamble, entries)
        assert out == (
            "## VRF-001 \u2014 a\n"
            "\n"
            "**Status:** verified\n"
            "\n"
            "**Verified:** 2026-05-19\n"
            "\n"
            "   \n"
            "## VRF-002 \u2014 b\n"
            "\n"
            "**Status:** pending\n"
        )

    def test_operator_double_spacing_survives_a_drain(self):
        """Spacing the operation did not name is not the drain's to normalize."""
        content = (
            "## VRF-001 — a\n\n**Status:** pending\n\n\n"
            "## VRF-002 — b\n\n**Status:** pending\n"
        )
        preamble, entries = ov.parse_operator_verification(content)
        ov.mark_verified(entries[0], today=date(2026, 5, 19))
        out = ov.format_operator_verification(preamble, entries)
        assert "**Verified:** 2026-05-19\n\n\n## VRF-002" in out

    def test_crlf_queue_keeps_crlf_across_a_drain(self, tmp_path: Path):
        """A two-word status edit must not hand back a whole-file reformat."""
        product = _make_product(tmp_path, required=True)
        queue = product / ".prawduct" / "operator-verification.md"
        queue.write_bytes(
            b"# Queue\r\n\r\n## VRF-001 - a\r\n\r\n**Status:** pending\r\n"
        )
        result = ov.run_verify_entry(product, "VRF-001", today=date(2026, 5, 19))
        assert "error" not in result
        raw = queue.read_bytes()
        assert b"\r\n" in raw
        assert b"\n" not in raw.replace(b"\r\n", b"")

    def test_line_ending_detection(self, tmp_path: Path):
        """The terminator is read from the bytes on disk, not guessed.

        Stated as its own contract because the two callers only ever exercise
        the two happy shapes: a queue is written back only when it already
        existed, so the missing-file and no-newline defaults are otherwise
        unreachable and would sit unexamined.
        """
        cases = {
            b"a\nb\n": "\n",
            b"a\r\nb\r\n": "\r\n",
            b"no newline at all": "\n",
            b"": "\n",
            b"\nleading blank": "\n",
        }
        for raw, expected in cases.items():
            target = tmp_path / "q.md"
            target.write_bytes(raw)
            assert ov._existing_line_ending(target) == expected, raw
        assert ov._existing_line_ending(tmp_path / "absent.md") == "\n"

    def test_lf_queue_stays_lf(self, tmp_path: Path):
        product = _make_product(
            tmp_path,
            required=True,
            queue_body="## VRF-001 — a\n**Status:** pending\n",
        )
        queue = product / ".prawduct" / "operator-verification.md"
        ov.run_verify_entry(product, "VRF-001", today=date(2026, 5, 19))
        assert b"\r" not in queue.read_bytes()


class TestDispatchRefusesUnreadableStatus:
    """Exit-code semantics at the CLI boundary.

    Exit 1, not a new code: these are state-mutating writers, whose documented
    refusal value is 1 (validation failed, nothing written). The third-outcome
    rule that gives `check-operator-verification` its exit 3 is scoped to a GATE
    whose subject could not be read, where 1 already carries a remedy that
    cannot apply — a different channel with a different table row.
    """

    def test_verify_dispatch_refuses_unreadable_status(self, tmp_path: Path):
        product = _make_product(
            tmp_path,
            required=True,
            queue_body=f"## VRF-001 — a\n{_COMBINED_METADATA_LINE}\n",
        )
        queue = product / ".prawduct" / "operator-verification.md"
        before = queue.read_bytes()
        cp = _run_hook(product, "verify-operator-verification", "VRF-001")
        assert cp.returncode == 1
        assert "own line" in cp.stderr
        assert queue.read_bytes() == before

    def test_verify_dispatch_still_drains_a_well_formed_entry(self, tmp_path: Path):
        product = _make_product(
            tmp_path,
            required=True,
            queue_body="## VRF-001 — a\n**Status:** pending\n",
        )
        cp = _run_hook(product, "verify-operator-verification", "VRF-001")
        assert cp.returncode == 0
        assert "pending → verified" in cp.stdout


# =============================================================================
# Bracketed headings and the one unreadable-queue refusal (#811)
# =============================================================================

_BRACKETED = """# Operator Verification Queue

## [VRF-001] check the dashboard renders

**Status:** pending
**Added:** 2026-11-01

## [VRF-002] confirm the webhook fires

**Status:** verified
"""

_UNKNOWN_STYLE = """# Operator Verification Queue

### VRF-1 check the dashboard

**Status:** pending
"""


def _run_hook_env(repo, *args):
    from _hook_inproc import run_hook  # noqa: PLC0415

    home = _Path(repo).parent / "_home"
    home.mkdir(exist_ok=True)
    return run_hook(
        *args, cwd=_Path(repo).parent,
        env={"HOME": str(home), "CLAUDE_PROJECT_DIR": str(repo)},
    )


def test_bracketed_vrf_headings_parse_as_entries_and_round_trip():
    preamble, entries = _ov.parse_operator_verification(_BRACKETED)

    assert [e.vrf_id for e in entries] == ["VRF-001", "VRF-002"]
    assert entries[0].heading == "## [VRF-001] check the dashboard renders"
    assert [e.status for e in entries] == ["pending", "verified"]
    assert _ov.format_operator_verification(preamble, entries) == _BRACKETED


def test_dashed_headings_still_parse_with_the_widened_pattern():
    _, entries = _ov.parse_operator_verification(
        "## VRF-012 \u2014 c \u2014 title\n**Status:** pending\n## VRF-3\n**Status:** pending\n"
    )
    assert [e.vrf_id for e in entries] == ["VRF-012", "VRF-3"]


def test_bracketed_queue_is_gated_when_required(tmp_path):
    result = _ov.run_check_operator_verification(_repo(tmp_path, _BRACKETED))

    assert result["queue_status"] == _ov.QUEUE_OK
    assert result["pending"] == 1
    assert result["first_pending"] == "VRF-001"


def test_verify_drains_a_bracketed_entry_keeping_the_operators_heading(tmp_path):
    repo = _repo(tmp_path, _BRACKETED)
    result = _ov.run_verify_entry(repo, "VRF-001", today=date(2026, 11, 15))

    assert "error" not in result
    text = (repo / ".prawduct" / "operator-verification.md").read_text(encoding="utf-8")
    assert "## [VRF-001] check the dashboard renders" in text
    assert "**Verified:** 2026-11-15" in text


def test_accept_refusal_quotes_the_heading_and_names_the_hand_off(tmp_path):
    result = _ov.run_accept_pending(_repo(tmp_path, _UNKNOWN_STYLE), "shipping anyway")

    err = result["error"]
    assert "### VRF-1 check the dashboard" in err
    assert "operator" in err and "operator_verification_required" in err
    assert not ("Fix the queue's format" in err and "Do NOT reformat" in err)


def test_verify_on_an_unreadable_queue_gives_the_same_refusal_not_empty_queue(tmp_path):
    repo = _repo(tmp_path, _UNKNOWN_STYLE)
    verify = _ov.run_verify_entry(repo, "VRF-1")
    accept = _ov.run_accept_pending(repo, "shipping anyway")

    assert "(empty queue)" not in verify["error"]
    assert "### VRF-1 check the dashboard" in verify["error"]
    queue = repo / ".prawduct" / "operator-verification.md"
    owned = _ov._unreadable_queue(queue, _ov._load_queue(queue)[0])
    assert owned and owned in verify["error"] and owned in accept["error"]


def test_not_required_check_notes_an_unreadable_queue_and_exits_0(tmp_path):
    repo = _repo(tmp_path, _UNKNOWN_STYLE, required=False)
    result = _ov.run_check_operator_verification(repo)
    assert result["queue_status"] == _ov.QUEUE_OK
    assert "### VRF-1 check the dashboard" in result["note"]

    proc = _run_hook_env(repo, "check-operator-verification")
    assert proc.returncode == 0
    assert "### VRF-1 check the dashboard" in proc.stderr


def test_not_required_check_has_no_note_for_a_readable_or_missing_queue(tmp_path):
    for text in (_BRACKETED, None, _BRACKETED + "\n## Notes\n\nhi\n", "# Operator Verification Queue\n"):
        result = _ov.run_check_operator_verification(
            _repo(tmp_path, text, required=False)
        )
        assert not result.get("note")
        for f in (tmp_path / ".prawduct").glob("operator-verification.md"):
            f.unlink()


def test_required_unreadable_queue_still_exits_3(tmp_path):
    proc = _run_hook_env(_repo(tmp_path, _UNKNOWN_STYLE), "check-operator-verification")
    assert proc.returncode == 3
    assert "### VRF-1 check the dashboard" in proc.stderr


def test_the_unreadable_refusal_text_has_one_owner():
    src = (_Path(_ov.__file__)).read_text(encoding="utf-8")
    assert src.count("parsed 0 entries") == 1



# =============================================================================
# An off gate does not speak in blocking voice; a gate that cannot load fails
# closed (coherence pass over #1185)
# =============================================================================

#: Phrases that tell the reader something was stopped. Every one is true of the
#: required gate's refusal and false of a gate that is off, where nothing blocks.
_BLOCKING_VOICE = (
    "You can stop here",
    "NOT a clear queue",
    "clear `operator_verification_required`",
    "re-run",
)


def test_off_gate_unreadable_queue_note_carries_no_blocking_voice(tmp_path):
    repo = _repo(tmp_path, _UNKNOWN_STYLE, required=False)
    proc = _run_hook_env(repo, "check-operator-verification")
    assert proc.returncode == 0, proc.stderr
    assert "### VRF-1 check the dashboard" in proc.stderr, proc.stderr
    for phrase in _BLOCKING_VOICE:
        assert phrase not in proc.stderr, (phrase, proc.stderr)
    assert "nothing is blocked" in proc.stderr.lower(), proc.stderr


def test_required_gate_unreadable_queue_keeps_its_blocking_voice(tmp_path):
    """The control: the same queue with the gate on is a refusal, and says so."""
    proc = _run_hook_env(_repo(tmp_path, _UNKNOWN_STYLE), "check-operator-verification")
    assert proc.returncode == 3
    assert "You can stop here" in proc.stderr and "NOT a clear queue" in proc.stderr
    assert "nothing is blocked" not in proc.stderr.lower()


def test_off_gate_undecodable_queue_note_carries_no_blocking_voice(tmp_path):
    repo = _repo(tmp_path, None, required=False)
    (repo / ".prawduct" / "operator-verification.md").write_bytes(b"## VRF-1 \xff\xfe\n")
    proc = _run_hook_env(repo, "check-operator-verification")
    assert proc.returncode == 0, proc.stderr
    assert "UnicodeDecodeError" in proc.stderr, proc.stderr
    for phrase in _BLOCKING_VOICE:
        assert phrase not in proc.stderr, (phrase, proc.stderr)
    on = _repo(tmp_path / "on", None)
    (on / ".prawduct" / "operator-verification.md").write_bytes(b"## VRF-1 \xff\xfe\n")
    control = _run_hook_env(on, "check-operator-verification")
    assert control.returncode == 3 and "NOT a clear queue" in control.stderr


@pytest.mark.uncacheable("its subject is a fresh interpreter importing a copied plugin tree missing a module")
def test_a_gate_that_cannot_load_its_lib_fails_open_by_contract(tmp_path):
    """Renegotiated: a coherence pass moved this arm to exit 3, and the Critic held
    it against the recorded contract — api-contract § Error Model, "Unevaluable
    advisory gate": the plugin's OWN lib failing to import fails open, exit 0,
    because prawduct is what is broken and blocking every caller's PR (most of
    which never enabled the gate) helps nobody. What must hold is that the skip
    is SAID: the NOTE names the gate as not run and the repair, and the old
    "gate skipped" one-liner that read as a verdict is gone."""
    import shutil  # noqa: PLC0415

    from conftest import scrubbed_env  # noqa: PLC0415

    plugin = tmp_path / "plugin"
    src = _HOOK_PATH.parent.parent
    for sub in ("bin", "lib"):
        shutil.copytree(src / sub, plugin / sub,
                        ignore=shutil.ignore_patterns("__pycache__"))
    (plugin / "lib" / "operator_verification.py").unlink()
    repo = _repo(tmp_path / "repo", None)
    # A real child: its subject is a copied plugin tree missing a module, which the
    # in-process runner (this checkout's hook and lib, already imported) cannot stand for.
    proc = _subprocess.run(  # noqa: S603
        [_sys.executable, str(plugin / "bin" / "prawduct-hook"), "check-operator-verification"],
        capture_output=True, text=True,
        env=scrubbed_env(tmp_path / "_home", CLAUDE_PROJECT_DIR=str(repo),
                         CLAUDE_PLUGIN_ROOT=str(plugin)),
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert proc.stderr.startswith("NOTE:"), proc.stderr
    assert "did not run" in proc.stderr and "reinstall" in proc.stderr, proc.stderr
    # The control: the intact tree evaluates the same repo (empty queue → 0, no NOTE).
    control = _run_hook_env(repo, "check-operator-verification")
    assert control.returncode == 0 and "did not run" not in control.stderr


def test_the_handler_docstring_lists_every_exit():
    import ast  # noqa: PLC0415

    tree = ast.parse(_HOOK_PATH.read_text(encoding="utf-8"))
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef)
              and n.name == "cmd_check_operator_verification")
    doc = ast.get_docstring(fn)
    returned = {n.value.value for n in ast.walk(fn)
                if isinstance(n, ast.Return) and isinstance(n.value, ast.Constant)}
    assert returned == {0, 1, 3}, returned
    for code in sorted(returned):
        assert f"  {code} " in doc or f"  {code}  " in doc, (code, doc)


def test_the_pr_skill_exit_3_row_names_every_exit_3_state():
    """Exit 3 is the three inputs the gate could not read: the row must name each,
    or a reader meeting the state file's refusal goes looking for a queue heading
    to blame. A plugin that cannot load its lib/ is NOT one of them — it fails open
    by contract (exit 0), so the row must not claim it."""
    text = (_HOOK_PATH.parent.parent / "skills" / "pr" / "SKILL.md").read_text(encoding="utf-8")
    row = next(ln for ln in text.splitlines() if ln.startswith("- **Exit 3**"))
    for state in ("parsed as zero entries", "cannot be read or decoded",
                  "project-state.yaml"):
        assert state in row, (state, row)
    assert "lib/" not in row, row
