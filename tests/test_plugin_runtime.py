"""Tests for the v2.0.0 plugin runtime: bin/prawduct-hook, lib/, hooks (Chunk 5).

The architectural keystone. These enforce the load-bearing invariants of the
ported runtime:

  * **Structure** — bin/prawduct-hook is an executable, parseable Python script
    with the sync cluster excised; hooks.json wires the briefing (clear) +
    Critic/reflection gate (stop) via ${CLAUDE_PLUGIN_ROOT}/bin/, and keeps the
    Chunk-1 banner.
  * **Behavioral** — invoked with CLAUDE_PLUGIN_ROOT + CLAUDE_PROJECT_DIR, in-process
    through `tests/_hook_inproc.py` (with the mock git answered in-process, and a
    few entry-point tests as a real child with the mock git on PATH), the briefing renders, the Stop-hook Critic gate BLOCKS
    (exit 2) when code changed against an active plan with no findings, the
    lib-backed subcommands resolve, and NOTHING is written outside .prawduct/
    (the design §2 invariant).
  * **Gitflow base resolution** — the 2.0.0 ship-blocker fix: a configured
    base_branch (develop) drives resolve-base AND the PR gates' diff range, so a
    feature branch is reviewed against develop..HEAD, not the develop..main
    range; a repo with no base_branch is unchanged (main fallback).
"""
from __future__ import annotations

import ast
import importlib.machinery
import importlib.util
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from _hook_inproc import run_hook
from conftest import SHAPED_REFLECTION, TEST_NOW_EPOCH, scrubbed_env, suite_now, suite_stamp

ROOT = Path(__file__).resolve().parent.parent / "plugin"
HOOK = ROOT / "bin" / "prawduct-hook"
HOOKS_JSON = ROOT / "hooks" / "hooks.json"


def as_just_run(report: Path, tree: "Path | None" = None) -> Path:
    """Date a hand-written JUnit report as a run that STARTED a second after the
    suite's current instant, after every file the fixture wrote, and ended its
    stated duration later.

    The ingest bounds the tree by the run's start, read as the report's mtime
    less its duration (#848, native finding at `report_predates_tree`), in two
    ways: no file the suite reads may be newer than the start, and HEAD must not
    have moved since it (`HEAD@{<start>}`, which git answers from the reflog's
    dates, on the suite's clock). So the start is on the suite's clock: a commit
    made on a clock moved past it (:func:`conftest.set_suite_clock`) is a HEAD
    move the ingest can see, and one made before it is history the run read.
    The fixture's files were written on the real clock, far later than that, so
    each file and directory under ``tree`` (default: the report's own directory)
    newer than the start is dated to the suite's instant, as written before the
    run. The duration is read here independently of the reader: the
    `<testsuites>` `time`, else the sum of the `<testsuite>` times."""
    import xml.etree.ElementTree as ET  # noqa: PLC0415

    from lib import clock  # noqa: PLC0415

    root = ET.parse(report).getroot()
    suites = [root] if root.tag == "testsuite" else root.findall("testsuite")
    total = root.get("time") if root.tag == "testsuites" else None
    duration = float(total) if total else sum(float(s.get("time") or 0) for s in suites)
    written = clock.now().timestamp()
    start = written + 1
    for folder, dirs, files in os.walk(tree or report.parent):
        dirs[:] = [d for d in dirs if d != ".git"]
        for path in [Path(folder), *(Path(folder) / name for name in files)]:
            if path != report and path.lstat().st_mtime > written:
                os.utime(path, (written, written), follow_symlinks=False)
    end = start + duration + 0.05
    os.utime(report, (end, end))
    return report


def _assert_only_the_attempts_stub(repo: Path) -> None:
    """A refused record attempt persisted no evidence: only the void stub it
    wrote ahead of its run (#1178 R-8), carrying no counts and refused by every
    reader. Renegotiated from "no `.test-evidence.json` at all": the stub is
    what lets `test-status` show a first run in progress, and it can never
    vouch — the invariant those tests protected."""
    record = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
    assert record.get("void") and record.get("degraded"), record
    assert (record["passed"], record["failed"], record["skipped"]) == (0, 0, 0), record
    assert "evidence_tree" not in record and "failed_tests" not in record, record
    status = _run_in(repo, "test-status")
    assert status.returncode == 1, status.stdout
    assert status.stdout.startswith("stale (interrupted):"), status.stdout


class TestPluginHookStructure:
    def test_hook_exists_and_executable(self):
        assert HOOK.is_file(), "bin/prawduct-hook must exist"
        assert os.access(HOOK, os.X_OK), (
            "bin/prawduct-hook must be executable — bin/ is on the Bash PATH and "
            "skills invoke it as bare `prawduct-hook`"
        )

    def test_hook_has_python_shebang(self):
        first = HOOK.read_text().splitlines()[0]
        assert first == "#!/usr/bin/env python3", first

    def test_hook_parses(self):
        ast.parse(HOOK.read_text())  # raises on syntax error

    def test_sync_cluster_excised(self):
        src = HOOK.read_text()
        for sym in ("def try_sync(", "def _check_framework_version(", "def _compute_framework_freshness("):
            assert sym not in src, (
                f"{sym!r} is sync-only machinery and must be excised from the "
                "plugin runtime (Chunk 5)"
            )
        assert "try_sync(" not in src, "cmd_clear must not call try_sync in the plugin runtime"
        # The sync entry-point script is never spawned by the plugin runtime.
        assert "prawduct-setup.py" not in src and "prawduct-sync.py" not in src

    def test_resolve_base_subcommand_wired(self):
        src = HOOK.read_text()
        assert 'command == "resolve-base"' in src
        assert "def cmd_resolve_base(" in src
        # _resolve_base_branch moved to lib/coverage (STH-9V4K ch.5); the hook's
        # cmd_resolve_base wrapper reaches it lazily via the _coverage() accessor.
        assert "_coverage()._resolve_base_branch(" in src
        assert "resolve-base" in src.split("_USAGE = (", 1)[1].split(")", 1)[0]

    def test_usage_banner_admits_every_flag_the_parsers_accept(self):
        """#786: the banner is an instruction surface, so a flag a parser accepts
        and the banner omits reads as a flag that does not exist. The flag sets
        are DERIVED from each parser's own membership test, not listed here, so
        a flag added to a parser without the banner turns this red."""
        import re

        src = HOOK.read_text()
        block = src.split("_USAGE = (", 1)[1].split(")", 1)[0]
        usage = "".join(re.findall(r'"((?:[^"\\]|\\.)*)"', block))
        body = usage.split("Usage: prawduct-hook ", 1)[1][1:-1]
        # Split on top-level `|` only — a `{a|b}` or `<a|b>` group belongs to its entry.
        entries, depth, cur = [], 0, ""
        for ch in body:
            depth += ch in "{[<" and 1 or 0
            depth -= ch in "}]>" and 1 or 0
            if ch == "|" and depth == 0:
                entries.append(cur)
                cur = ""
            else:
                cur += ch
        entries.append(cur)

        def banner(sub: str) -> str:
            hits = [e for e in entries if e.split(" ", 1)[0] == sub]
            assert hits, f"{sub} has no usage-banner entry"
            return " ".join(hits)

        lib = HOOK.parent.parent / "lib"
        begin_body = src.split("def cmd_critic_begin(", 1)[1].split("\ndef ", 1)[0]
        begin_flags = set(re.findall(r'"(--[a-z-]+)":', begin_body))
        begin_flags |= set(re.findall(r'arg == "(--[a-z-]+)"', begin_body))
        ledger_src = (lib / "ledger.py").read_text()
        ledger_flags = set(
            re.findall(
                r'"(--[a-z-]+)"',
                re.search(r'if arg in \(("--event"[^)]*)\)', ledger_src).group(1),
            )
        )
        disp_src = (lib / "dispositions.py").read_text()
        disp_body = disp_src.split("def disposition_cmd(", 1)[1].split("\ndef ", 1)[0]
        disp_flags = set(
            re.findall(
                r'"(--[a-z-]+)"',
                re.search(r'if arg in \(("--accept"[^)]*)\)', disp_body).group(1),
            )
        )
        cases = {
            "critic-begin": begin_flags,
            "ledger-append": ledger_flags,
            "disposition": disp_flags,
        }
        for sub, flags in cases.items():
            # The derivation must have found the parser — an empty set would
            # pass vacuously.
            assert len(flags) >= 3, (sub, flags)
            missing = sorted(f for f in flags if f not in banner(sub))
            assert not missing, f"usage banner for {sub} omits {missing}"

    def test_lib_imported_via_plugin_root(self):
        src = HOOK.read_text()
        assert "def _plugin_root(" in src
        assert "CLAUDE_PLUGIN_ROOT" in src
        # The legacy tools/-relative lib path must be gone from the import sites.
        assert "tools_dir = str(Path(__file__).resolve().parent)" not in src

    def test_hooks_json_wires_briefing_and_gate(self):
        data = json.loads(HOOKS_JSON.read_text())
        ss = data["hooks"]["SessionStart"]
        stop = data["hooks"]["Stop"]
        ss_cmds = [h["command"] for e in ss for h in e["hooks"]]
        stop_cmds = [h["command"] for e in stop for h in e["hooks"]]
        # Briefing (clear) wired via the bundled hook, by plugin root. The clear
        # command carries `--session-start` so the genuine SessionStart invocation
        # bypasses the critic-active session-mutation guard and sweeps any stale
        # marker (CRT-3X9D) — a bare reviewer-issued `clear` is the guarded path.
        assert any(
            "${CLAUDE_PLUGIN_ROOT}" in c and "bin/prawduct-hook" in c and c.rstrip().endswith("clear --session-start")
            for c in ss_cmds
        ), "SessionStart must run the bundled prawduct-hook clear --session-start briefing"
        # Stop gate wired.
        assert any(
            "${CLAUDE_PLUGIN_ROOT}" in c and "bin/prawduct-hook" in c and c.rstrip().endswith("stop")
            for c in stop_cmds
        ), "Stop must run the bundled prawduct-hook stop gate"
        # Chunk-1 banner is preserved.
        assert any("banner.py" in c for c in ss_cmds), "the version banner must stay wired"

    def test_state_reset_matcher_excludes_every_continuation(self):
        # Successor to test_clear_matcher_excludes_compact (SCN-5B8Q). The
        # invariant is unchanged — the state-reset hook must not fire on a
        # compaction — but `clear` now runs on TWO entries, and the continuation
        # one carries `--brief-only` (orientation, no reset). So identifying the
        # reset entry by the `clear` token alone no longer distinguishes them.
        #
        # The assertion is STRENGTHENED rather than relaxed: `resume` and `fork`
        # are continuations by the same test as `compact` (all three restore the
        # transcript), and the original checked only `compact`. `fork` is the one
        # that matters most — its parent session is often still running, so a
        # reset there destroys a LIVE session's evidence.
        #
        # The exhaustive partition over all five documented sources is asserted
        # in test_session_boundary_events.py::TestMatcherPartition; this keeps a
        # local guard in the file that owns hooks.json wiring.
        data = json.loads(HOOKS_JSON.read_text())
        reset_entries = [
            e for e in data["hooks"]["SessionStart"]
            if any(
                "bin/prawduct-hook" in c and "clear" in c.split()
                and "--brief-only" not in c
                for c in (h["command"] for h in e["hooks"])
            )
        ]
        assert len(reset_entries) == 1, (
            f"expected exactly one state-reset clear entry, got {len(reset_entries)}"
        )
        sources = set(reset_entries[0]["matcher"].split("|"))
        for continuation in ("compact", "resume", "fork"):
            assert continuation not in sources, (
                f"the clear (state-reset) hook must not fire on {continuation}"
            )


# =============================================================================
# Behavioral — the hook against a mock git (in-process; a few as a real child)
# =============================================================================

_MOCK_HEAD = "deadbeef" * 5


def _write_mock_git(mock_bin: Path, *, status: str = "", branch: str = "main", head: str = _MOCK_HEAD):
    mock_bin.mkdir(parents=True, exist_ok=True)
    status_file = mock_bin / "_status"
    status_file.write_text(status)
    git = mock_bin / "git"
    git.write_text(
        "#!/bin/bash\n"
        'if [[ "$1" == "rev-parse" && "$2" == "HEAD" ]]; then echo "%s"; exit 0; fi\n'
        'if [[ "$1" == "rev-parse" ]]; then echo ".git"; exit 0; fi\n'
        'if [[ "$1" == "status" ]]; then cat "%s"; exit 0; fi\n'
        'if [[ "$1" == "branch" && "$2" == "--show-current" ]]; then echo "%s"; exit 0; fi\n'
        # The branch probe `work_unit.resolve` reads: without it the checkout is
        # a detached HEAD, which is unbound and arms no Critic gate.
        'if [[ "$1" == "symbolic-ref" && "${@: -1}" == "HEAD" ]]; then echo "%s"; exit 0; fi\n'
        'if [[ "$1" == "worktree" ]]; then exit 0; fi\n'
        'if [[ "$1" == "ls-files" ]]; then exit 1; fi\n'
        "exit 0\n" % (head, status_file, branch, branch)
    )
    git.chmod(0o755)
    gh = mock_bin / "gh"
    gh.write_text("#!/bin/bash\necho '[]'\nexit 0\n")
    gh.chmod(0o755)


def _mock_stubs(mock_bin: Path, *, branch: str = "main", head: str = _MOCK_HEAD) -> dict:
    """The stubs `_write_mock_git` writes, as the in-process runner's ``stubs``: the same answer
    for every argv, line for line (`TestMockGitParity` holds the two equal). The status is read
    from the stub's own `_status` file at each call, as the script's `cat` read it."""
    status_file = mock_bin / "_status"

    def git(argv: list[str], _input):
        args = argv[1:]
        first = args[0] if args else ""
        second = args[1] if len(args) > 1 else ""
        if first == "rev-parse" and second == "HEAD":
            return 0, f"{head}\n", ""
        if first == "rev-parse":
            return 0, ".git\n", ""
        if first == "status":
            return 0, status_file.read_text(), ""
        if first == "branch" and second == "--show-current":
            return 0, f"{branch}\n", ""
        if first == "symbolic-ref" and args[-1] == "HEAD":
            return 0, f"{branch}\n", ""
        if first == "worktree":
            return 0, "", ""
        if first == "ls-files":
            return 1, "", ""
        return 0, "", ""

    def gh(_argv: list[str], _input):
        return 0, "[]\n", ""

    return {"git": git, "gh": gh}


def _mock_env(project_dir: Path, mock_bin: Path) -> dict[str, str]:
    # HOME outside project_dir so per-user caches don't land under the project
    # (would confound the §2 write-isolation snapshot). PYTHONDONTWRITEBYTECODE
    # keeps the plugin-lib import from writing .pyc into this repo during tests.
    home = mock_bin.parent / "_home"
    home.mkdir(exist_ok=True)
    return scrubbed_env(
        home,
        CLAUDE_PROJECT_DIR=str(project_dir),
        CLAUDE_PLUGIN_ROOT=str(ROOT),
        PATH=f"{mock_bin}:/usr/bin:/bin:/usr/sbin:/sbin",
    )


def run_plugin_hook(
    command: str,
    project_dir: Path,
    *args: str,
    git_status: str = "",
    branch: str = "main",
    mock_bin: Path | None = None,
    stdin: str = "",
) -> subprocess.CompletedProcess:
    """Invoke bin/prawduct-hook as Claude Code would: CLAUDE_PLUGIN_ROOT points
    at the plugin (this repo), CLAUDE_PROJECT_DIR at the consuming repo, and a
    mock git on PATH. mock_bin defaults OUTSIDE project_dir so the §2
    write-isolation assertion can snapshot the project dir cleanly. Extra
    positional ``*args`` are passed through as subcommand argv (e.g.
    ``run_plugin_hook("clear", proj, "--session-start")``).

    ``stdin`` is what the hook reads — Claude Code writes a JSON payload to a
    Stop hook's stdin (``background_tasks`` etc.); the default ``""`` is a
    clean closed pipe (EOF), which the hook reads as "no signal" so existing
    callers keep their pre-STH-3W7F behavior.

    In-process (`tests/_hook_inproc.py`), with the mock git and gh answered by
    :func:`_mock_stubs` rather than started, so the test's result is reusable;
    the cwd is the project's parent, a temp directory, rather than this
    checkout. A test whose subject is the entry point itself (the exit status
    the OS reports, stdin and stdout through real pipes) uses
    :func:`run_plugin_hook_child`.
    """
    if mock_bin is None:
        mock_bin = project_dir.parent / "_mock_bin"
    _write_mock_git(mock_bin, status=git_status, branch=branch)
    return run_hook(
        command, *args,
        cwd=project_dir.parent,
        env=_mock_env(project_dir, mock_bin),
        input=stdin,
        stubs=_mock_stubs(mock_bin, branch=branch),
    )


def run_plugin_hook_child(
    command: str,
    project_dir: Path,
    *args: str,
    git_status: str = "",
    branch: str = "main",
    mock_bin: Path | None = None,
    stdin: str = "",
) -> subprocess.CompletedProcess:
    """:func:`run_plugin_hook` as a real `python3` child with the shell-script mock git first on
    PATH: for a test whose subject is the entry point itself. Such a test is uncacheable and is
    marked so."""
    if mock_bin is None:
        mock_bin = project_dir.parent / "_mock_bin"
    _write_mock_git(mock_bin, status=git_status, branch=branch)
    return subprocess.run(
        [sys.executable, str(HOOK), command, *args],
        capture_output=True, text=True, env=_mock_env(project_dir, mock_bin), timeout=90,
        input=stdin,
    )


@pytest.mark.uncacheable("its subject is the shell-script mock git, run as the child it is")
class TestMockGitParity:
    """`_mock_stubs` answers every git call the in-process runner stubs; `_write_mock_git`'s
    script answers the real-child tests. Two copies of one fake: these hold them equal over
    every branch of the script and over every argv the hook actually sends on the paths the
    suite drives, recorded from a clear, a blocking stop and a deferred stop."""

    _BRANCHES = [
        ["rev-parse", "HEAD"], ["rev-parse", "--show-toplevel"], ["rev-parse", "--git-common-dir"],
        ["status", "--porcelain"], ["branch", "--show-current"], ["branch", "-a"],
        ["symbolic-ref", "--short", "HEAD"], ["symbolic-ref", "-q", "HEAD"],
        ["symbolic-ref", "HEAD", "x"], ["worktree", "list"], ["ls-files"], ["log", "-1"],
        ["-C", "somewhere", "status"], [],
    ]

    def _script(self, mock_bin: Path, args: list[str]) -> tuple[int, str, str]:
        proc = subprocess.run(
            [str(mock_bin / "git"), *args], capture_output=True, text=True, timeout=30,
            cwd=mock_bin,
        )
        return proc.returncode, proc.stdout, proc.stderr

    def _sent_by_the_hook(self, project: Path, mock_bin: Path) -> list[list[str]]:
        sent: list[list[str]] = []
        stubs = _mock_stubs(mock_bin, branch="feature/x")
        recorded = {
            name: (lambda argv, stdin, _stub=stub: (sent.append(argv[1:]), _stub(argv, stdin))[1])
            for name, stub in stubs.items()
        }
        prawduct = project / ".prawduct"
        (prawduct / "artifacts").mkdir(parents=True)
        (prawduct / "artifacts" / "build-plan.md").write_text("# Build Plan\n\n## Status\n- [ ] Chunk 1\n")
        env = _mock_env(project, mock_bin)
        for command, stdin in (
            ("clear", ""),
            ("stop", ""),
            ("stop", json.dumps({"background_tasks": [{"id": "w", "type": "workflow", "name": "n"}]})),
        ):
            _make_session_start(prawduct)
            run_hook(command, cwd=project.parent, env=env, input=stdin, stubs=recorded)
        return sent

    def test_the_two_fakes_answer_every_argv_alike(self, tmp_path):
        # Both under this test's own tmp_path: the default `<project>.parent / "_mock_bin"` is
        # shared by every test whose project is its tmp_path.
        project = tmp_path / "project"
        project.mkdir()
        mock_bin = tmp_path / "_mock_bin"
        _write_mock_git(mock_bin, status=" M src/app.py\n?? new.txt\n", branch="feature/x")
        sent = self._sent_by_the_hook(project, mock_bin)
        assert any(args[:1] == ["status"] for args in sent), "the hook's calls were not recorded"
        stub = _mock_stubs(mock_bin, branch="feature/x")["git"]
        cases = {tuple(args) for args in self._BRANCHES + sent}
        mismatched = {
            args: (stub(["git", *args], None), self._script(mock_bin, list(args)))
            for args in sorted(cases)
            if stub(["git", *args], None) != self._script(mock_bin, list(args))
        }
        assert mismatched == {}

    def test_the_gh_fakes_answer_alike(self, tmp_path):
        mock_bin = tmp_path / "_mock_bin"
        _write_mock_git(mock_bin)
        proc = subprocess.run([str(mock_bin / "gh"), "pr", "list"], capture_output=True, text=True,
                              timeout=30, cwd=mock_bin)
        assert _mock_stubs(mock_bin)["gh"](["gh", "pr", "list"], None) == (
            proc.returncode, proc.stdout, proc.stderr)


def _make_session_start(prawduct: Path, offset_seconds: int = -60) -> None:
    # On the suite's one clock, text and mtime both: the hook reads the session start from the
    # marker's mtime, and a real-clock stamp would sit months after every frozen git date.
    marker = prawduct / ".session-start"
    marker.write_text(suite_stamp(offset_seconds))
    at = suite_now(offset_seconds).timestamp()
    os.utime(marker, (at, at))


class TestPluginClearBriefing:
    @pytest.mark.uncacheable("the entry point as a real python3 child: exit 0 and stdout through a pipe")
    def test_clear_renders_briefing_and_writes_session_markers(self, tmp_path):
        prawduct = tmp_path / ".prawduct"
        prawduct.mkdir()
        (prawduct / "project-state.yaml").write_text("backlog_format_version: 2\n")
        result = run_plugin_hook_child("clear", tmp_path, git_status=" M src/app.py")
        assert result.returncode == 0, result.stderr
        # Session markers written under .prawduct/
        assert (prawduct / ".session-start").is_file()
        assert (prawduct / ".session-git-baseline").is_file()
        assert (prawduct / ".session-git-baseline").read_text() == " M src/app.py"

    def test_clear_does_not_sync_even_with_manifest(self, tmp_path):
        # A sync-manifest would trigger file-sync in the legacy hook. The plugin
        # runtime must never sync (design §2/§7) — no "PRAWDUCT SYNC" output.
        prawduct = tmp_path / ".prawduct"
        prawduct.mkdir()
        (prawduct / "sync-manifest.json").write_text(
            json.dumps({"framework_version": "1.8.1", "framework_source": "/nonexistent"})
        )
        result = run_plugin_hook("clear", tmp_path)
        assert result.returncode == 0, result.stderr
        assert "PRAWDUCT SYNC" not in result.stdout
        assert "framework file(s) updated" not in result.stdout

    def test_clear_briefing_namespaces_status_hints(self, tmp_path):
        # ADV-3K7Q (whole-briefing coherence): the plugin clear briefing's status
        # lines must name plugin-namespaced skills, not the bare file-sync forms
        # that do not resolve in a plugin repo's command namespace. (The file-sync
        # engine that kept the bare forms was retired in M4.) The learnings line
        # no longer advertises a lookup skill at all: a legacy `.prawduct/
        # learnings.md` is reported UNMIGRATED with the migrate directive
        # (learnings-v2 R4), and the bare `/learnings` form must still not leak.
        prawduct = tmp_path / ".prawduct"
        prawduct.mkdir()
        # A structured backlog (two items) so the count line fires and we isolate
        # the status-line hints.
        (prawduct / "project-state.yaml").write_text("backlog_format_version: 2\n")
        (prawduct / "backlog.md").write_text(
            "# Backlog\n\n## Open\n- [ABC-0001] a pending item\n- [ABC-0002] another\n"
        )
        (prawduct / "learnings.md").write_text("# Learnings\n\n- a standing rule\n")
        result = run_plugin_hook("clear", tmp_path)
        assert result.returncode == 0, result.stderr
        # The backlog hint names the plugin-namespaced skill, and the legacy
        # learnings file yields the migrate directive rather than a lookup hint...
        assert "/prawduct:backlog to triage" in result.stdout
        assert "Learnings: UNMIGRATED" in result.stdout
        assert "prawduct-hook learnings-migrate" in result.stdout
        # ...and the bare file-sync forms do not leak into a plugin briefing.
        assert "(/backlog to triage)" not in result.stdout
        assert "/learnings <topic>" not in result.stdout


class TestPluginClearNonPrawductRepo:
    """The clear/briefing SessionStart hook fires in every repo (the plugin is
    user-scoped). In a repo with no .prawduct/ it must emit nothing and write
    nothing — no session briefing, no project-preferences CRITICAL, no session
    markers — mirroring cmd_stop, which already early-returns. Skills like
    /prawduct:onboard stay available; only the always-on briefing is silenced.
    This is the fix for the user-scoped plugin leaking governance into unrelated
    repos.
    """

    def test_clear_silent_and_inert_without_prawduct_dir(self, tmp_path):
        # A real codebase (has source) that never onboarded: no .prawduct/. Before
        # the fix this printed the project-preferences CRITICAL (gated on code).
        (tmp_path / "app.py").write_text("print('hi')\n")
        result = run_plugin_hook("clear", tmp_path, git_status=" M app.py")
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == "", (
            f"clear hook leaked into a non-Prawduct repo: {result.stdout!r}"
        )
        # The loud pre-fix leak specifically: the code-gated prefs CRITICAL.
        assert "project-preferences.md" not in result.stdout
        # Wrote nothing — no .prawduct/ scaffolded, no session markers.
        assert not (tmp_path / ".prawduct").exists()


class TestPluginStopGate:
    def _active_plan_repo(self, tmp_path) -> Path:
        prawduct = tmp_path / ".prawduct"
        artifacts = prawduct / "artifacts"
        artifacts.mkdir(parents=True)
        (artifacts / "build-plan.md").write_text("# Build Plan\n\n## Status\n- [ ] Chunk 1\n")
        (prawduct / ".session-reflected").write_text(SHAPED_REFLECTION)
        (prawduct / ".session-git-baseline").write_text("")
        _make_session_start(prawduct)
        return prawduct

    @pytest.mark.uncacheable("the entry point as a real python3 child: the exit 2 the OS reports to the harness")
    def test_stop_blocks_when_critic_findings_absent(self, tmp_path):
        """Keystone acceptance: code changed vs active plan + no findings -> exit 2."""
        self._active_plan_repo(tmp_path)
        result = run_plugin_hook_child("stop", tmp_path, git_status=" M src/app.py")
        assert result.returncode == 2, (result.stdout, result.stderr)
        assert "CRITIC" in result.stderr
        # The gate names the plugin-namespaced command — a bare `/critic` does not
        # resolve in a plugin repo's command namespace, so the message must surface
        # `/prawduct:critic` and never a bare `/critic`. Both assertions pin the
        # backtick command form so they match the command the message tells users to
        # run, not an incidental `/critic` substring elsewhere in the output.
        assert "`/prawduct:critic`" in result.stderr
        assert "`/critic`" not in result.stderr

    def test_findings_cache_alone_no_longer_clears_the_gate(self, tmp_path):
        # Kernel-v3 chunk 04 still-blocks regression: a fresh, schema-valid,
        # blocking-free .critic-findings.json is a derived CACHE (D7) — no
        # gate reads it. Only a review FACT whose trees compose over the
        # session's changes clears the gate, so this v2-satisfying state now
        # blocks (real coverage lives in test_session_critic_gate.py and the
        # gate-cutover scenarios).
        prawduct = self._active_plan_repo(tmp_path)
        (prawduct / ".critic-findings.json").write_text(json.dumps({
            "findings": [], "files_reviewed": ["src/app.py"], "summary": "No issues found.",
        }))
        result = run_plugin_hook("stop", tmp_path, git_status=" M src/app.py")
        assert result.returncode == 2, (result.stdout, result.stderr)
        assert "no composed review coverage" in result.stderr

    def test_the_committed_work_remedy_names_no_mode(self, tmp_path):
        """The remedy for work committed before its review must not name
        `cumulative`: an explicit token bypasses mid-plan routing, so it would buy
        the whole-branch, boundary-rigor round the router no longer infers
        mid-plan. It sends the builder to the no-mode invocation, which picks the
        review whose interval reaches the committed work."""
        self._active_plan_repo(tmp_path)
        result = run_plugin_hook("stop", tmp_path, git_status=" M src/app.py")
        assert result.returncode == 2, (result.stdout, result.stderr)
        assert "committed mid-session" in result.stderr
        assert "cumulative reviews the whole branch span" not in result.stderr
        assert "run /prawduct:critic with no mode" in result.stderr

    def test_stop_passes_with_no_build_plan(self, tmp_path):
        """No active plan means no CRITIC gate — that is what this pins.

        It used to mean no gate at all, and the reflection is now written into
        the fixture rather than omitted, because the reflection gate stopped
        keying on a build plan (#685) and fires on the code diff below whether
        or not one exists. Isolating this test's subject is what the write buys;
        the partner beneath it pins the behaviour that changed.
        """
        prawduct = tmp_path / ".prawduct"
        prawduct.mkdir()
        (prawduct / ".session-git-baseline").write_text("")
        (prawduct / ".session-reflected").write_text(SHAPED_REFLECTION)
        _make_session_start(prawduct)
        result = run_plugin_hook("stop", tmp_path, git_status=" M src/app.py")
        assert result.returncode == 0, (result.stdout, result.stderr)

    def test_stop_blocks_on_reflection_with_no_build_plan(self, tmp_path):
        """The contrast partner, and the behaviour change stated as a test.

        Same repo, same diff, reflection omitted: this used to exit 0 with an
        advisory note on stderr. It now blocks, and on REFLECTION rather than
        CRITIC — the plan-less session is the one whose lesson was never getting
        written down, which is the whole of #685.
        """
        prawduct = tmp_path / ".prawduct"
        prawduct.mkdir()
        (prawduct / ".session-git-baseline").write_text("")
        _make_session_start(prawduct)
        result = run_plugin_hook("stop", tmp_path, git_status=" M src/app.py")
        assert result.returncode == 2, (result.stdout, result.stderr)
        assert "REFLECTION:" in result.stderr
        assert "CRITIC" not in result.stderr

    def test_stop_blocks_when_findings_mtime_exactly_ties_session_start(self, tmp_path):
        """STH-6B4R tie rule: findings_mtime == session_start is NOT fresh.

        The Critic gate clears only on a strict `findings_mtime > session_start`
        at identical (whole-second) precision. A findings file whose mtime lands
        in the exact same whole second as session-start must NOT clear the gate
        — so this otherwise-valid, blocking-free findings file still blocks
        (exit 2). Pins the tie semantics against a future `>=` regression.
        """
        prawduct = self._active_plan_repo(tmp_path)
        findings = prawduct / ".critic-findings.json"
        findings.write_text(json.dumps({
            "findings": [], "files_reviewed": ["src/app.py"], "summary": "No issues found.",
        }))
        # Force the findings mtime to a fixed whole second, then write
        # session-start to that SAME whole-second string -> an exact tie.
        tie = datetime(2026, 6, 4, 12, 0, 0, tzinfo=timezone.utc)
        epoch = tie.timestamp()
        os.utime(findings, (epoch, epoch))
        (prawduct / ".session-start").write_text(tie.strftime("%Y-%m-%dT%H:%M:%SZ"))
        result = run_plugin_hook("stop", tmp_path, git_status=" M src/app.py")
        assert result.returncode == 2, (result.stdout, result.stderr)
        assert "CRITIC" in result.stderr


class TestPluginStopGateBackgroundDefer:
    """STH-3W7F: while harness-tracked background work is in flight, the Stop
    hook DEFERS the session-end blockers (exit 0 + a note) instead of blocking,
    because the diff isn't final and the session can't end anyway. The deferral
    is stateless — it re-arms the instant `background_tasks` empties — so the
    Critic still fires when the work lands. Fixture mirrors TestPluginStopGate:
    active plan + code diff + NO findings is the state that blocks today (exit 2);
    these tests pin that a non-empty `background_tasks` stdin converts it to 0.
    """

    _CODE_DIFF = " M src/app.py"

    def _active_plan_repo(self, tmp_path) -> Path:
        prawduct = tmp_path / ".prawduct"
        artifacts = prawduct / "artifacts"
        artifacts.mkdir(parents=True)
        (artifacts / "build-plan.md").write_text("# Build Plan\n\n## Status\n- [ ] Chunk 1\n")
        (prawduct / ".session-reflected").write_text(SHAPED_REFLECTION)
        (prawduct / ".session-git-baseline").write_text("")
        _make_session_start(prawduct)
        return prawduct

    @staticmethod
    def _stdin(tasks) -> str:
        return json.dumps({"background_tasks": tasks, "session_crons": []})

    @pytest.mark.uncacheable("the entry point as a real python3 child: the Stop payload through a real stdin pipe")
    def test_defers_while_background_work_in_flight(self, tmp_path):
        """Non-empty background_tasks -> exit 0 with a deferral note, NOT a block."""
        self._active_plan_repo(tmp_path)
        stdin = self._stdin([{"id": "wf-1", "type": "workflow", "name": "build-pipeline"}])
        result = run_plugin_hook_child("stop", tmp_path, git_status=self._CODE_DIFF, stdin=stdin)
        assert result.returncode == 0, (result.stdout, result.stderr)
        assert "GATES DEFERRED" in result.stderr
        # The note names the in-flight task and the deferred gate, and is explicit
        # that the gate is deferred, not skipped.
        assert "workflow:build-pipeline" in result.stderr
        assert "deferred:" in result.stderr
        assert "NOT skipped" in result.stderr

    def test_blocks_when_background_tasks_empty(self, tmp_path):
        """Present-but-empty array = genuinely idle -> block exactly as today."""
        self._active_plan_repo(tmp_path)
        result = run_plugin_hook(
            "stop", tmp_path, git_status=self._CODE_DIFF, stdin=self._stdin([])
        )
        assert result.returncode == 2, (result.stdout, result.stderr)
        assert "CRITIC" in result.stderr
        assert "GATES DEFERRED" not in result.stderr

    def test_blocks_when_stdin_absent(self, tmp_path):
        """No stdin (older client / no signal) -> block as today (no regression)."""
        self._active_plan_repo(tmp_path)
        result = run_plugin_hook("stop", tmp_path, git_status=self._CODE_DIFF, stdin="")
        assert result.returncode == 2, (result.stdout, result.stderr)
        assert "CRITIC" in result.stderr

    def test_blocks_on_malformed_stdin(self, tmp_path):
        """Garbage stdin must fail-soft to the blocking default, never defer."""
        self._active_plan_repo(tmp_path)
        result = run_plugin_hook(
            "stop", tmp_path, git_status=self._CODE_DIFF, stdin="not json {{{"
        )
        assert result.returncode == 2, (result.stdout, result.stderr)
        assert "CRITIC" in result.stderr
        assert "GATES DEFERRED" not in result.stderr

    def test_deferral_rearms_when_work_lands(self, tmp_path):
        """Deferral is stateless: a deferred Stop (work in flight -> 0) followed by
        an idle Stop on the same fixture (empty array -> 2) proves the gate
        re-arms. Not a one-shot waiver, not a persisted skip."""
        self._active_plan_repo(tmp_path)
        in_flight = run_plugin_hook(
            "stop", tmp_path, git_status=self._CODE_DIFF,
            stdin=self._stdin([{"id": "t-1", "type": "subagent", "agent_type": "Explore"}]),
        )
        assert in_flight.returncode == 0, (in_flight.stdout, in_flight.stderr)
        landed = run_plugin_hook(
            "stop", tmp_path, git_status=self._CODE_DIFF, stdin=self._stdin([])
        )
        assert landed.returncode == 2, (landed.stdout, landed.stderr)
        assert "CRITIC" in landed.stderr

    def test_satisfied_gate_emits_no_deferral_note(self, tmp_path):
        """When no gate is in play (here: a doc-only diff — the kernel-v3
        judgeability carveout), an in-flight array changes nothing — still a
        clean exit 0 and NO deferral note (there was no blocker to defer)."""
        self._active_plan_repo(tmp_path)
        result = run_plugin_hook(
            "stop", tmp_path, git_status=" M docs/notes.md",
            stdin=self._stdin([{"id": "wf-1", "type": "workflow", "name": "x"}]),
        )
        assert result.returncode == 0, (result.stdout, result.stderr)
        assert "GATES DEFERRED" not in result.stderr


class TestPluginStopGateRegressions:
    """TST-7Q3D: regression coverage for three previously-untested stop-gate
    branches — verify-resolutions out-of-scope blocking, a Type:trivial chunk
    (no trivial gate since #301), and the unknown-gate-waiver-key diagnostic. Mirrors
    TestPluginStopGate's fixtures (active plan + session markers + fresh findings).
    """

    # The verbose persisted form of the verify-resolutions mode (the bare
    # `verify-resolutions` token is the caller-side input, rejected on disk).
    _VERIFY_RESOLUTIONS_MODE = "verify-resolutions (delta review, prior findings only)"

    def _active_plan_repo(self, tmp_path) -> Path:
        prawduct = tmp_path / ".prawduct"
        artifacts = prawduct / "artifacts"
        artifacts.mkdir(parents=True)
        (artifacts / "build-plan.md").write_text("# Build Plan\n\n## Status\n- [ ] Chunk 1\n")
        (prawduct / ".session-reflected").write_text(SHAPED_REFLECTION)
        (prawduct / ".session-git-baseline").write_text("")
        _make_session_start(prawduct)
        return prawduct

    def test_verify_resolutions_cache_with_out_of_scope_diff_still_blocks(self, tmp_path):
        # (a) Kernel-v3 chunk 04: the v-r scope-subset mechanism is deleted —
        # a verify-resolutions findings CACHE clears nothing (no gate reads
        # it), and a diff beyond what any review saw is simply an uncovered
        # tree. The v2-blocking state must STILL block (learnings: every
        # deleted check keeps a still-blocks regression).
        prawduct = self._active_plan_repo(tmp_path)
        (prawduct / ".critic-findings.json").write_text(json.dumps({
            "findings": [],
            "files_reviewed": ["a.py"],
            "summary": "Resolutions verified.",
            "mode": self._VERIFY_RESOLUTIONS_MODE,
        }))
        result = run_plugin_hook(
            "stop", tmp_path, git_status=" M a.py\n M b.py",
        )
        assert result.returncode == 2, (result.stdout, result.stderr)
        assert "no composed review coverage" in result.stderr
        # The remedy names the verify-resolutions flow (the fact-recording
        # successor of the deleted scope check).
        assert "verify-resolutions" in result.stderr

    def test_trivial_chunk_editing_a_skill_meets_the_critic_gate_not_a_trivial_gate(
        self, tmp_path
    ):
        # (b) Renegotiated by #301 (owner ruling: retire the trivial gate). A
        # chunk declaring Type: trivial that edits skills/ used to block with a
        # TYPE: TRIVIAL file-set reason. That gate is gone; the chunk runs as code
        # for gate purposes, so the unreviewed skill edit still blocks — on the
        # Critic gate, which is what must keep holding after the deletion.
        prawduct = tmp_path / ".prawduct"
        artifacts = prawduct / "artifacts"
        artifacts.mkdir(parents=True)
        (artifacts / "build-plan.md").write_text(
            "# Build Plan\n\n## Status\n- [ ] Chunk 01: tweak a skill\n\n"
            "## Build Chunks\n\n"
            "### Chunk 01: tweak a skill\n"
            "**Type:** trivial\n"
            "**Trivial because:** a one-word typo fix in a skill doc.\n"
        )
        (prawduct / ".session-reflected").write_text(SHAPED_REFLECTION)
        (prawduct / ".session-git-baseline").write_text("")
        _make_session_start(prawduct)
        result = run_plugin_hook(
            "stop", tmp_path, git_status=" M skills/critic/SKILL.md",
        )
        assert result.returncode == 2, (result.stdout, result.stderr)
        assert "no composed review coverage" in result.stderr
        assert "TYPE: TRIVIAL" not in result.stderr
        assert "gate: trivial" not in result.stderr

    def test_unknown_gate_waiver_key_warns_without_blocking(self, tmp_path):
        # (c) An unknown key in .gates-waived emits a stderr diagnostic but never
        # blocks — unknown keys simply have no effect. Nothing else may block, so
        # the repo has no build plan (no Critic gate) AND a shaped reflection:
        # since #685 the reflection gate fires on the code diff below with or
        # without a plan, so omitting it would make this test pass on the wrong
        # gate's exit code. Expected: exit 0, with the diagnostic present.
        prawduct = tmp_path / ".prawduct"
        prawduct.mkdir()
        (prawduct / ".session-git-baseline").write_text("")
        (prawduct / ".session-reflected").write_text(SHAPED_REFLECTION)
        _make_session_start(prawduct)
        (prawduct / ".gates-waived").write_text(json.dumps({"bogus": "not a real gate"}))
        result = run_plugin_hook("stop", tmp_path, git_status=" M src/app.py")
        assert result.returncode == 0, (result.stdout, result.stderr)
        assert "unknown keys" in result.stderr
        assert "bogus" in result.stderr


class TestStopGateAttribution:
    """Design §5a: a blocking message names the version + gate that caused it,
    so a surprise block is always traceable to the update, never mysterious."""

    PLUGIN_VERSION = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())["version"]

    def test_critic_block_names_version_and_gate(self, tmp_path):
        prawduct = tmp_path / ".prawduct"
        (prawduct / "artifacts").mkdir(parents=True)
        (prawduct / "artifacts" / "build-plan.md").write_text(
            "# Build Plan\n\n## Status\n- [ ] Chunk 1\n"
        )
        (prawduct / ".session-reflected").write_text(SHAPED_REFLECTION)
        (prawduct / ".session-git-baseline").write_text("")
        _make_session_start(prawduct)
        result = run_plugin_hook("stop", tmp_path, git_status=" M src/app.py")
        assert result.returncode == 2, (result.stdout, result.stderr)
        assert "gate: critic-review" in result.stderr
        assert f"prawduct v{self.PLUGIN_VERSION}" in result.stderr

    def test_reflection_block_names_gate(self, tmp_path):
        # Critic satisfied (fresh blocking-free findings) but reflection missing
        # -> only the reflection gate blocks, and it carries its own attribution.
        prawduct = tmp_path / ".prawduct"
        (prawduct / "artifacts").mkdir(parents=True)
        (prawduct / "artifacts" / "build-plan.md").write_text(
            "# Build Plan\n\n## Status\n- [ ] Chunk 1\n"
        )
        (prawduct / ".session-git-baseline").write_text("")
        _make_session_start(prawduct)
        (prawduct / ".critic-findings.json").write_text(json.dumps({
            "findings": [], "files_reviewed": ["src/app.py"], "summary": "No issues found.",
        }))
        result = run_plugin_hook("stop", tmp_path, git_status=" M src/app.py")
        assert result.returncode == 2, (result.stdout, result.stderr)
        assert "REFLECTION" in result.stderr
        assert "gate: reflection" in result.stderr


class TestPluginRuntimeNamespacing:
    """Full-coherence namespace sweep: the plugin runtime names the
    /prawduct:-namespaced skills in ALL agent-facing gate output AND its own
    docstrings/comments. A bare `/critic` or `/pr` does not resolve in a plugin
    repo's command namespace. (The frozen file-sync runtime that kept the bare
    forms was retired in M4.) Source-scan, matching this module's other
    structural-invariant tests (test_sync_cluster_excised): assert the BAD form
    is ABSENT, because a presence-only check lets sibling leaks survive (the
    prior namespace sweep's recurring failure mode — see learnings.md)."""

    # Bare command phrases that must never appear in the plugin hook. Each is
    # collision-free with file paths and prose: the command+arg phrases contain a
    # space (no path does), and the backtick forms only ever wrap a command
    # invocation. (Legit survivors are file paths like `.prawduct/critic-review.md`
    # and the prose `critic/pr skills` — none match these needles.)
    FORBIDDEN_BARE = (
        "/critic chunk",
        "/critic final",
        "/critic cumulative",
        "/critic verify-resolutions",
        "`/critic`",
        "/pr create",
        "`/pr`",
        "Run /pr ",
        # The hyphenated `/prawduct-advisory` is the FROZEN file-sync skill name;
        # the plugin skill is `/prawduct:advisory`. (Collision-free with the binary
        # path `bin/prawduct-hook`, which contains `/prawduct-hook`, not `-advisory`.)
        "/prawduct-advisory",
    )

    def test_hook_emits_no_bare_command_forms(self):
        # The runtime command surface is the hook PLUS the lib modules that now
        # hold extracted command bodies + their agent-facing gate messages
        # (STH-9V4K hook decomposition — e.g. check_cumulative_critic moved to
        # lib/gates ch.6, the PR fast-path commands to lib/coverage ch.5, and the
        # session-briefing assembly — the most command-hint-dense surface, with the
        # backlog/learnings/advisory hints — to lib/briefing ch.7). Scan all of them
        # so a bare form can't hide in a relocated command body or briefing hint.
        runtime_sources = [HOOK]
        for libmod in ("gates.py", "coverage.py", "briefing.py"):
            p = ROOT / "lib" / libmod
            if p.is_file():
                runtime_sources.append(p)
        src = "\n".join(p.read_text() for p in runtime_sources)
        leaked = [needle for needle in self.FORBIDDEN_BARE if needle in src]
        assert not leaked, (
            f"plugin runtime leaks bare command form(s) {leaked} — the runtime "
            "(bin/prawduct-hook + its command-body lib modules) must name the "
            "/prawduct:-namespaced skills in agent-facing output and docstrings "
            "alike (a bare form does not resolve in a plugin repo). The frozen "
            "file-sync copies keep the bare forms; the plugin diverges."
        )
        # ...and the namespaced forms ARE present (the sweep replaced, not deleted).
        assert "`/prawduct:critic`" in src, "stop-hook Critic gate must name /prawduct:critic"
        assert "/prawduct:critic cumulative" in src, "pr-create gate must name /prawduct:critic cumulative"
        # The Stop hook's PR gate named `/prawduct:pr` until it was retired with
        # the PR reviewer (#1129); the refusal for the retired commands is the
        # runtime message that names the skill now.
        assert "Run /prawduct:pr to invoke" not in src, "the retired Stop-hook PR gate is back"
        assert "/prawduct:pr no longer dispatches one" in src, (
            "the retired-command refusal must name /prawduct:pr"
        )


class TestPluginDocsNamespacing:
    """The plugin-bundled TEACHING PROSE names /prawduct:-namespaced commands, not
    bare /critic / /pr forms. These files are read by an agent ONLY when the plugin
    governs (the skills point at them via ${CLAUDE_SKILL_DIR}/../../methodology/…),
    so a bare `/critic chunk` would not resolve in the repo's command namespace —
    the same leak class as the runtime sweep (TestPluginRuntimeNamespacing), one
    surface over. Source-scan, assert the bad form is ABSENT.

    The needle is the FULL skill-command vocabulary (not just the tokens that
    happened to leak), encoding the learnings.md rule: a partial sweep that pins
    only the spellings present today silently passes over a sibling added later.
    (The file-sync copies under tools/ + templates/ that once kept the bare forms
    were deleted with the engine in M4 — only these plugin-bundled files remain.)"""

    # The Critic's files are globbed, not listed: a hand list missed the two
    # files the review-cycle split created (opus-55 W3b).
    DOCS = (
        "methodology/building.md",
        "methodology/planning.md",
        "methodology/reflection.md",
        *sorted(f"skills/critic/{p.name}" for p in (ROOT / "skills" / "critic").glob("*.md")),
    )
    # A genuine command-invocation token: a `/` that starts a command (NOT preceded
    # by a word/path char — so paths like `skills/critic/…`, `.prawduct/backlog.md`,
    # and the already-namespaced `/prawduct:critic` are excluded) followed by a
    # skill name on a word boundary (so `/pr` does not match inside `/prawduct`).
    # `/clear` is a Claude Code built-in, not a prawduct skill — deliberately absent.
    BARE_INVOCATION = re.compile(
        r"(?<![\w/:.\-])/(critic|pr|backlog|learnings|janitor|discovery|planning"
        r"|building|reflection|methodology|doctor|onboard|advisory)\b"
    )

    @pytest.mark.parametrize("rel", DOCS)
    def test_no_bare_command_invocations(self, rel):
        src = (ROOT / rel).read_text(encoding="utf-8")
        leaks = sorted({m.group(0) for m in self.BARE_INVOCATION.finditer(src)})
        assert not leaks, (
            f"{rel} carries bare command invocation(s) {leaks} — plugin-bundled "
            "teaching prose must name the /prawduct:-namespaced skill (a bare form "
            "does not resolve in a plugin repo's command namespace). The file-sync "
            "tools/ + templates/ copies that once kept the bare forms were deleted "
            "with the engine in M4."
        )

    def test_namespaced_forms_present(self):
        # The sweep REPLACED bare forms; it didn't delete the references.
        cycle = (ROOT / "skills/critic/review-cycle.md").read_text(encoding="utf-8")
        assert "/prawduct:critic" in cycle and "/prawduct:pr create" in cycle
        planning = (ROOT / "methodology/planning.md").read_text(encoding="utf-8")
        # Named the deleted learnings lookup skill. What this pins is the
        # NAMESPACED form, not any one skill, so it retargets to another skill
        # planning.md names rather than being dropped — dropping it would leave
        # planning.md the one guide here with no namespaced form asserted.
        assert "/prawduct:backlog" in planning
        building = (ROOT / "methodology/building.md").read_text(encoding="utf-8")
        assert "/prawduct:critic" in building and "/prawduct:pr" in building

    @pytest.mark.parametrize("rel", DOCS)
    def test_no_legacy_binary_name(self, rel):
        """The runtime binary is `prawduct-hook`; the file-sync binary was
        `product-hook`. The Chunk-1 sweep namespaced the slash-commands on these
        lines but missed the bare BINARY name (caught by the M4 cumulative Critic),
        because the slash-command scan above never matches a binary name. Pin it:
        plugin teaching prose must never name `product-hook` (note `prawduct-hook`
        does NOT contain the substring, so this is false-positive-free)."""
        src = (ROOT / rel).read_text(encoding="utf-8")
        assert "product-hook" not in src, (
            f"{rel} names the retired file-sync binary `product-hook` — the plugin "
            "runtime is `prawduct-hook`. (Legitimate consumer-side `tools/product-hook` "
            "detection lives in lib/migrate_plugin + the MANAGED_FILES registry, not here.)"
        )


class TestJanitorSkillPluginEra:
    """`skills/janitor/SKILL.md`'s Template Currency theme must teach the plugin
    model, not the retired file-sync workflow. Replaces the deleted
    `test_v5_templates.py::TestJanitorSkillTemplateCurrency` mirror (it pinned the
    file-sync language via the now-removed `templates/skill-janitor.md`) — closing
    [JAN-4F7M]. A regression here means the skill drifted back to teaching
    `sync-manifest.json`/`framework_source`, neither of which exists in a plugin
    repo (init never creates them; `/prawduct:migrate` removes them)."""

    SKILL = "skills/janitor/SKILL.md"

    @pytest.mark.parametrize("needle", ["sync-manifest", "framework_source", "place_once"])
    def test_no_filesync_residue(self, needle):
        src = (ROOT / self.SKILL).read_text(encoding="utf-8")
        assert needle not in src, (
            f"{self.SKILL} still teaches the retired file-sync term `{needle}` — "
            "post-M4 a plugin repo carries no sync-manifest and no framework_source; "
            "Template Currency compares against the read-only plugin templates."
        )

    def test_template_currency_targets_plugin_root(self):
        """Template Currency compares against the templates the PLUGIN ships, and it
        must name them by a path the agent can actually open.

        The proposition is unchanged since this test was written; the spelling that
        satisfies it is not. `${CLAUDE_PLUGIN_ROOT}` substitutes into hook commands
        from `hooks.json`, and *only* there — it does not expand in skill prose and is
        absent from the Bash tool environment, so a prose read through it hands the
        agent an unresolvable path and the check silently degrades to whatever the
        skill's own inline prose implies. `${CLAUDE_SKILL_DIR}` does expand at skill
        load, and the plugin root is one directory pair above it, which is why that is
        the form a skill reads the plugin through."""
        src = (ROOT / self.SKILL).read_text(encoding="utf-8")
        assert "${CLAUDE_SKILL_DIR}/../../templates/" in src, (
            f"{self.SKILL} must resolve framework templates out of the plugin, by the "
            "skill-dir-relative form that expands in prose "
            "(`${CLAUDE_SKILL_DIR}/../../templates/`; the plugin ships them read-only)."
        )
        assert "${CLAUDE_PLUGIN_ROOT}" not in src, (
            f"{self.SKILL} reads through `${{CLAUDE_PLUGIN_ROOT}}`, which does not "
            "expand in skill prose — the read resolves to a literal path that does "
            "not exist. Use `${CLAUDE_SKILL_DIR}/../../…`."
        )


class TestPluginSubcommandsResolveViaLib:
    def _repo(self, tmp_path) -> Path:
        prawduct = tmp_path / ".prawduct"
        prawduct.mkdir()
        (prawduct / "project-state.yaml").write_text("backlog_format_version: 2\n")
        return prawduct

    def test_infer_critic_mode(self, tmp_path):
        self._repo(tmp_path)
        result = run_plugin_hook("infer-critic-mode", tmp_path)
        # Resolves through the bundled lib/ (exit 0, a real `<mode>|<rationale>`).
        # The pre-2.0 `final|fallback-no-tools-lib` degradation was removed in M4 —
        # a failed import now exits non-zero, so a clean run proves lib resolved.
        assert result.returncode == 0, result.stderr
        mode, sep, _rationale = result.stdout.strip().partition("|")
        assert sep == "|", result.stdout
        assert mode in {"chunk", "final", "cumulative", "verify-resolutions"}, result.stdout

    def test_advisory_list(self, tmp_path):
        # `advisory` takes a subcommand; invoke `advisory list` via argv. Proves
        # the advisory CLI resolves through the bundled lib (not the missing-lib
        # fallback message).
        self._repo(tmp_path)
        result = run_hook(
            "advisory", "list",
            cwd=tmp_path.parent,
            env={"HOME": str(tmp_path / "_home"), "CLAUDE_PROJECT_DIR": str(tmp_path),
                 "CLAUDE_PLUGIN_ROOT": str(ROOT), "PATH": "/usr/bin:/bin",
                 "PYTHONDONTWRITEBYTECODE": "1"},
        )
        assert result.returncode == 0, result.stderr
        assert "advisory CLI unavailable" not in (result.stdout + result.stderr)


class TestValidateEvidenceSchema:
    """`prawduct-hook validate-evidence` requires the full F4a coverage schema.

    The pre-v1.4 compat path that accepted ``verifier``-less "legacy" evidence
    was removed in M4 (file-sync retirement): the plugin runtime always emits
    the F4a fields (directly, or via ``test-reference-verify --merge-into``), so
    no remaining writer produces the legacy shape.
    """

    _COMPLETE = {
        "timestamp": "2026-06-03T12:00:00Z",
        "passed": 10, "failed": 0, "skipped": 0,
        "duration_seconds": 1, "command": "pytest",
        "verifier": "test-reference-verify (floor: symbol-grep)",
        "tests_executed": ["tests/test_x.py"],
        "changes_referenced": ["lib/x.py"],
        "coverage_level": "referenced",
    }

    def _write_evidence(self, tmp_path: Path, evidence: dict) -> Path:
        prawduct = tmp_path / ".prawduct"
        prawduct.mkdir(exist_ok=True)
        (prawduct / ".test-evidence.json").write_text(json.dumps(evidence))
        return tmp_path

    def test_complete_f4a_evidence_accepted(self, tmp_path):
        repo = self._write_evidence(tmp_path, self._COMPLETE)
        result = _run_in(repo, "validate-evidence")
        assert result.returncode == 0, result.stderr
        assert "valid" in result.stdout

    def test_legacy_no_verifier_evidence_rejected(self, tmp_path):
        # The pre-v1.4 "legacy" shape: the 6 base fields, no F4a coverage fields.
        legacy = {k: self._COMPLETE[k] for k in (
            "timestamp", "passed", "failed", "skipped", "duration_seconds", "command",
        )}
        repo = self._write_evidence(tmp_path, legacy)
        result = _run_in(repo, "validate-evidence")
        assert result.returncode == 1, result.stdout
        # Names the now-required F4a fields so the writer bug is obvious.
        assert "verifier" in result.stderr
        assert "coverage_level" in result.stderr

    def test_bool_rejected_for_int_field(self, tmp_path):
        # TST-1D5W: bool is a subclass of int, so `{"passed": true}` would slip
        # through a bare isinstance(v, int) check and be read as the integer 1.
        # The schema must reject a JSON boolean in an int-typed count field —
        # it is always writer drift, never a real test count.
        evidence = dict(self._COMPLETE)
        evidence["passed"] = True  # JSON bool where an int count is required
        repo = self._write_evidence(tmp_path, evidence)
        result = _run_in(repo, "validate-evidence")
        assert result.returncode == 1, result.stdout
        # The violation names the offending field and the bool type it got.
        assert "passed" in result.stderr
        assert "bool" in result.stderr

    def test_a_degraded_record_is_schema_valid_and_the_output_says_so(self, tmp_path):
        """Schema-valid is not gate-passing, and `degraded` is where the two
        part company hardest: a well-formed record of a run that did not cover
        what its counts imply. It must validate — this command is a schema
        check, and a CI hook that rejected it would be answering a question it
        was not asked — while its output must not let a caller read the record
        as healthy.
        """
        evidence = dict(self._COMPLETE, degraded="a shard never reported")
        repo = self._write_evidence(tmp_path, evidence)
        result = _run_in(repo, "validate-evidence")
        assert result.returncode == 0, result.stderr
        assert "DEGRADED" in result.stdout
        assert "a shard never reported" in result.stdout

    def test_degraded_with_a_blank_reason_is_rejected(self, tmp_path):
        """Presence is the flag, so the reason cannot be optional in practice:
        a blank one is a record asserting its run was degraded and unable to say
        how. Rejected rather than ignored — a reader that skipped a blank flag
        would read the run as clean, the exact outcome the field prevents.
        """
        evidence = dict(self._COMPLETE, degraded="   ")
        repo = self._write_evidence(tmp_path, evidence)
        result = _run_in(repo, "validate-evidence")
        assert result.returncode == 1, result.stdout
        assert "degraded" in result.stderr and "non-empty reason" in result.stderr

    def test_degraded_as_a_bool_is_rejected(self, tmp_path):
        """The shape a writer reaches for by habit — `"degraded": true` — is
        exactly the shape that cannot carry a reason, so it is writer drift
        rather than a flag. Refused with the type named.
        """
        evidence = dict(self._COMPLETE, degraded=True)
        repo = self._write_evidence(tmp_path, evidence)
        result = _run_in(repo, "validate-evidence")
        assert result.returncode == 1, result.stdout
        assert "degraded" in result.stderr and "bool" in result.stderr


class TestWriteIsolationInvariant:
    """Design §2: the runtime reads/writes ONLY .prawduct/ — never elsewhere."""

    @pytest.mark.uncacheable(
        "the invariant is about everything the hook PROCESS writes, the interpreter's own writes"
        " included, which an in-process call cannot show"
    )
    def test_clear_and_stop_write_only_under_prawduct(self, tmp_path):
        project = tmp_path / "repo"
        project.mkdir()
        prawduct = project / ".prawduct"
        artifacts = prawduct / "artifacts"
        artifacts.mkdir(parents=True)
        (artifacts / "build-plan.md").write_text("# Build Plan\n\n## Status\n- [ ] Chunk 1\n")
        # Product files OUTSIDE .prawduct that must be untouched.
        (project / "app.py").write_text("print('hi')\n")
        (project / "README.md").write_text("# Repo\n")
        src = project / "src"
        src.mkdir()
        (src / "lib.py").write_text("x = 1\n")

        # The shared evidence store is the one write outside `.prawduct/` the
        # architecture norm admits (it lives in the clone's git common dir so
        # every worktree shares it); a session boundary records a fact there.
        evidence_store = Path(".git") / "prawduct" / "evidence.jsonl"

        def snapshot() -> dict[str, bytes]:
            out: dict[str, bytes] = {}
            for p in project.rglob("*"):
                rel = p.relative_to(project)
                if p.is_file() and ".prawduct" not in rel.parts and rel != evidence_store:
                    out[str(rel)] = p.read_bytes()
            return out

        before = snapshot()
        r1 = run_plugin_hook_child("clear", project, git_status=" M src/lib.py", mock_bin=tmp_path / "_mock_bin")
        _make_session_start(prawduct)
        r2 = run_plugin_hook_child("stop", project, git_status=" M src/lib.py", mock_bin=tmp_path / "_mock_bin")
        after = snapshot()
        assert before == after, (
            "the plugin runtime modified files outside .prawduct/ — violates the "
            f"§2 write-isolation invariant. clear={r1.returncode} stop={r2.returncode}"
        )


# =============================================================================
# Gitflow base resolution — the 2.0.0 ship-blocker fix (real git repo)
# =============================================================================


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    # Started FROM the fixture repo, not only aimed at it: testament vouches for a git child
    # only when it starts in temp, so one started in this checkout is uncacheable, `-C` or not.
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        cwd=str(repo), capture_output=True, text=True, timeout=30, check=True,
        env={**os.environ,
             "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@e",
             "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@e"},
    )


def _run_in(repo: Path, *args: str) -> subprocess.CompletedProcess:
    """`prawduct-hook <args>` against ``repo``, in-process (`tests/_hook_inproc.py`), with the
    project pinned by `CLAUDE_PROJECT_DIR`.

    The cwd is ``repo``'s parent, a temp directory in no repository, so the project resolves
    from the pin alone. Any cwd outside ``repo``'s repository does that; this one also keeps the
    hook's own git calls off this checkout, whose live state a test must not read."""
    home = repo.parent / "_home"
    home.mkdir(exist_ok=True)
    return run_hook(
        *args,
        cwd=repo.parent,
        env={"HOME": str(home), "CLAUDE_PROJECT_DIR": str(repo),
             "CLAUDE_PLUGIN_ROOT": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1"},
    )


#: What a test declares whose subject is the recorder's own run: the default fallback or a declared
#: `python -m pytest` command, a real pytest child. The in-process twin runs a script, not `-m`, and
#: a pytest that ran in this process would read the clock; a stand-in runner would test the stand-in.
#: Where the run only seeds a record some other behaviour is judged against, `_record_green` does.
_REAL_PYTEST_RUN = pytest.mark.uncacheable(
    "its subject is the recorder's own run of `python -m pytest`, a real pytest child"
)


#: A green one-test report for a repo whose suite is `test_app.py::test_ok`.
_GREEN_SEED_REPORT = (
    '<testsuites><testsuite name="pytest" tests="1" failures="0" errors="0" skipped="0" '
    'time="0.01"><testcase classname="test_app" name="test_ok"/></testsuite></testsuites>'
)

#: 3000-01-01 UTC, the mtime a seed report carries. A report's run is judged to have started at
#: its mtime less its duration, and an edit written after that is an edit during the run; the
#: repo's files carry the real clock's ctimes, so only a date past any real one keeps the seed
#: from reading as a run that overlapped its own setup.
_AFTER_EVERY_WRITE = 32503680000


def _record_green(repo: Path, *extra: str) -> subprocess.CompletedProcess:
    """Seed a green record for ``repo`` by ingesting a report, where the test's subject is what
    the record is later judged against and not the run that produced it. The recorder's own run
    (`python -m pytest`, a real pytest child) is exercised where it is the subject."""
    report = repo.parent / f"{repo.name}.seed-report.xml"
    report.write_text(_GREEN_SEED_REPORT)
    os.utime(report, (_AFTER_EVERY_WRITE, _AFTER_EVERY_WRITE))
    return _run_in(repo, "test-evidence", "record", "--from-junit", str(report), *extra)


@pytest.fixture
def gitflow_repo(tmp_path):
    """A gitflow topology where develop..main diverges from the feature branch:

        main:    M1 ──────────── M2        (M2 = a .py change on main after branch)
                  \\
        develop:   └─ D1                    (D1 = a .py change on develop)
                       \\
        feature:        └─ F1 ─ F2          (F1, F2 = .md-only changes)

    With base_branch=develop the PR diff is develop..feature = {F1,F2 .md only}
    (doc-only). With the main fallback the diff main..feature includes D1's .py
    -> NOT doc-only. That difference proves the base knob drives the range.
    """
    repo = tmp_path / "gitflow"
    repo.mkdir()
    prawduct = repo / ".prawduct"
    prawduct.mkdir()
    _git(repo, "init", "-b", "main")
    (repo / "README.md").write_text("# r\n")
    (repo / "code.py").write_text("x = 0\n")
    (prawduct / "project-state.yaml").write_text("backlog_format_version: 2\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "M1")
    # Branch develop, make a .py change (the develop..main pollution).
    _git(repo, "checkout", "-b", "develop")
    (repo / "code.py").write_text("x = 1\n")
    _git(repo, "commit", "-am", "D1 py change on develop")
    # Feature off develop: two .md-only commits.
    _git(repo, "checkout", "-b", "feature/x")
    (repo / "README.md").write_text("# r\n\nfeature line 1\n")
    _git(repo, "commit", "-am", "F1 doc")
    (repo / "README.md").write_text("# r\n\nfeature line 1\nfeature line 2\n")
    _git(repo, "commit", "-am", "F2 doc")
    # Advance main past the branch point (M2, a .py change) so develop..main is non-trivial.
    _git(repo, "checkout", "main")
    (repo / "code.py").write_text("x = 99\n")
    _git(repo, "commit", "-am", "M2 py change on main")
    _git(repo, "checkout", "feature/x")
    return repo


class TestGitflowBaseResolution:
    def test_resolve_base_honors_configured_develop(self, gitflow_repo):
        (gitflow_repo / ".prawduct" / "project-state.yaml").write_text(
            "backlog_format_version: 2\nbase_branch: develop\n"
        )
        r = _run_in(gitflow_repo, "resolve-base")
        assert r.returncode == 0, r.stderr
        assert r.stdout.strip() == "develop"

    def test_resolve_base_falls_back_to_main_without_knob(self, gitflow_repo):
        # No base_branch set -> historical candidate list (trunk repos unchanged).
        r = _run_in(gitflow_repo, "resolve-base")
        assert r.returncode == 0, r.stderr
        assert r.stdout.strip() == "main"

    def test_doc_only_gate_uses_develop_range(self, gitflow_repo):
        # base_branch=develop: feature diff is develop..HEAD = README.md only -> doc-only.
        (gitflow_repo / ".prawduct" / "project-state.yaml").write_text(
            "backlog_format_version: 2\nbase_branch: develop\n"
        )
        r = _run_in(gitflow_repo, "check-pr-doc-only")
        assert r.returncode == 0, (r.stdout, r.stderr)
        assert "develop" in (r.stdout + r.stderr)

    def test_doc_only_gate_pollutes_with_main_base(self, gitflow_repo):
        # No knob -> base resolves to main; main..HEAD includes develop's .py change
        # (D1) -> NOT doc-only. This is the bug the knob fixes.
        r = _run_in(gitflow_repo, "check-pr-doc-only")
        assert r.returncode == 1, (r.stdout, r.stderr)
        assert "code.py" in (r.stdout + r.stderr) or "not-doc-only" in (r.stdout + r.stderr)

    def test_configured_base_unresolvable_fails_closed(self, gitflow_repo):
        (gitflow_repo / ".prawduct" / "project-state.yaml").write_text(
            "backlog_format_version: 2\nbase_branch: nonexistent-branch\n"
        )
        r = _run_in(gitflow_repo, "resolve-base")
        assert r.returncode == 1
        assert "nonexistent-branch" in r.stderr


class TestOriginHeadBaseResolution:
    """#254 — an unset knob asks the remote before it guesses.

    `_DEFAULT_BASE_CANDIDATES` is main-first, so a gitflow repo that never ran
    `/prawduct:doctor` had every gate anchored to `merge-base(main, HEAD)` —
    the whole `develop..main` promotion delta — with nothing saying so.
    `refs/remotes/origin/HEAD` is the one place a clone records what the REMOTE
    integrates onto, so it is consulted first.
    """

    def _repo(self, tmp_path, *, origin_head: "str | None", knob: str = "") -> Path:
        """main + develop, with remote-tracking refs for both.

        The remote refs are written with `update-ref` rather than by cloning: the
        point under test is which ref base resolution PREFERS, and a real clone
        would add a network-shaped fixture without changing that question.
        """
        repo = tmp_path / "oh"
        repo.mkdir()
        (repo / ".prawduct").mkdir()
        if knob:
            (repo / ".prawduct" / "project-state.yaml").write_text(knob)
        _git(repo, "init", "-b", "main")
        (repo / "code.py").write_text("x = 0\n")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "M1")
        _git(repo, "checkout", "-b", "develop")
        (repo / "code.py").write_text("x = 1\n")
        _git(repo, "commit", "-am", "D1")
        _git(repo, "checkout", "-b", "feature/x")
        (repo / "code.py").write_text("x = 2\n")
        _git(repo, "commit", "-am", "F1")
        for branch in ("main", "develop"):
            sha = _git(repo, "rev-parse", branch).stdout.strip()
            _git(repo, "update-ref", f"refs/remotes/origin/{branch}", sha)
        if origin_head:
            _git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", origin_head)
        return repo

    def test_origin_head_naming_develop_beats_the_main_first_guess(self, tmp_path):
        repo = self._repo(tmp_path, origin_head="refs/remotes/origin/develop")
        r = _run_in(repo, "resolve-base")
        assert r.returncode == 0, r.stderr
        assert r.stdout.strip() == "origin/develop", (
            "the remote says it integrates onto develop; guessing main here is "
            "the silent wrong range this fixes"
        )

    def test_a_trunk_origin_head_resolves_exactly_what_it_always_did(self, tmp_path):
        """The consultation is additive. Where origin/HEAD says main the
        historical list already answers the same ref, so it must not be
        preferred — a trunk repo's base is byte-for-byte unchanged."""
        repo = self._repo(tmp_path, origin_head="refs/remotes/origin/main")
        r = _run_in(repo, "resolve-base")
        assert r.returncode == 0, r.stderr
        assert r.stdout.strip() == "origin/main"

    def test_an_absent_origin_head_falls_through_to_the_candidate_list(self, tmp_path):
        """Frequently absent — an `init` + `remote add` repo, an older clone, a
        fetch-only mirror. Every failure degrades to the previous behaviour."""
        repo = self._repo(tmp_path, origin_head=None)
        r = _run_in(repo, "resolve-base")
        assert r.returncode == 0, r.stderr
        assert r.stdout.strip() == "origin/main"

    def test_a_dangling_origin_head_falls_through(self, tmp_path):
        """`symbolic-ref` reports a pointer without resolving it, so a stale
        origin/HEAD left behind by a deleted branch reads as a name that names
        nothing. Preferring it would fail every gate closed on a repo whose
        candidate list still works."""
        repo = self._repo(tmp_path, origin_head=None)
        _git(repo, "symbolic-ref", "refs/remotes/origin/HEAD",
             "refs/remotes/origin/deleted-branch")
        r = _run_in(repo, "resolve-base")
        assert r.returncode == 0, r.stderr
        assert r.stdout.strip() == "origin/main"

    def test_the_configured_knob_still_outranks_the_remote(self, tmp_path):
        """origin/HEAD is a fallback for a MISSING knob, never an override of a
        present one: the remote's default and the product's integration branch
        are allowed to differ, and the knob is the one the owner wrote down."""
        repo = self._repo(
            tmp_path,
            origin_head="refs/remotes/origin/develop",
            knob="backlog_format_version: 2\nbase_branch: main\n",
        )
        r = _run_in(repo, "resolve-base")
        assert r.returncode == 0, r.stderr
        assert r.stdout.strip() == "origin/main"


class TestTheRemoteBaseStaysTheBaseWhenLocalIsAhead:
    """#311, decided NO — base resolution keeps `origin/<b>` even when local
    `<b>` is ahead of it AND an ancestor of HEAD.

    The case is real: anchoring to the stale remote makes a feature built on
    unpushed integration commits read as spanning the whole unshipped range, so
    `check_cumulative_critic` can report `uncovered` over work whose every
    commit carries a clean review fact (COV-7K4N). Returning local `<b>` would
    remove that at the root. It is refused on two counts, and the tests below
    pin the decision so a future reader sees a choice rather than an omission:

    - **Fail-open.** The commits in `origin/<b>..<b>` are inside the span today
      and out of it under the change. A commit made straight onto local develop
      -- no branch, no review fact -- would stop being audited by every gate
      that resolves a base. A gate may not narrow what it audits on the strength
      of where an operator's unpushed work happens to sit.
    - **Stability.** `origin/<b>` is the same value in every clone and every
      worktree of the clone; local `<b>` is not. Two agents on one branch would
      resolve different bases and get different verdicts, and the verdict cache
      keys on the base tree, so a per-worktree base also un-shares the cache.

    What pays for the case instead is already shipped and is the cheaper half:
    `diagnose_stale_remote_base` names the condition and `stale_base_probes`
    nudges before the gate is hit, both prescribing `push origin <b>` -- a
    required release step anyway, which fast-forwards the remote and re-anchors
    the merge-base without any gate learning a second rule.
    """

    def _repo(self, tmp_path) -> Path:
        repo = tmp_path / "ahead"
        repo.mkdir()
        (repo / ".prawduct").mkdir()
        (repo / ".prawduct" / "project-state.yaml").write_text(
            "backlog_format_version: 2\nbase_branch: develop\n"
        )
        _git(repo, "init", "-b", "main")
        (repo / "code.py").write_text("x = 0\n")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "M1")
        _git(repo, "checkout", "-b", "develop")
        (repo / "code.py").write_text("x = 1\n")
        _git(repo, "commit", "-am", "D1")
        # The remote is pinned HERE; develop then advances locally.
        sha = _git(repo, "rev-parse", "develop").stdout.strip()
        _git(repo, "update-ref", "refs/remotes/origin/develop", sha)
        (repo / "code.py").write_text("x = 2\n")
        _git(repo, "commit", "-am", "release-prep(v9.9.9): unpushed integration commit")
        _git(repo, "checkout", "-b", "feature/x")
        (repo / "code.py").write_text("x = 3\n")
        _git(repo, "commit", "-am", "F1")
        return repo

    def _coverage(self):
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from lib import coverage  # noqa: PLC0415 — in-process import, mirrors other lib unit tests
        return coverage

    def test_the_base_stays_on_the_remote(self, tmp_path):
        repo = self._repo(tmp_path)
        r = _run_in(repo, "resolve-base")
        assert r.returncode == 0, r.stderr
        assert r.stdout.strip() == "origin/develop", (
            "#311 decided NO — a nearer local base would narrow what every gate "
            "audits based on where unpushed work happens to sit"
        )

    def test_the_condition_the_decision_declines_is_really_present(self, tmp_path):
        """Without this the case above proves nothing: it would pass just as
        well on a repo where local develop was not ahead at all."""
        coverage = self._coverage()
        repo = self._repo(tmp_path)
        diagnosis = coverage.diagnose_stale_remote_base(repo, "origin/develop")
        assert diagnosis is not None
        assert diagnosis["local"] == "develop"
        assert diagnosis["commits_ahead"] == 1
        assert diagnosis["ancestor_of_head"] is True, (
            "ancestor-of-HEAD is the exact condition #311 proposed to switch on"
        )

    def test_the_declined_case_is_answered_by_a_remedy_instead(self, tmp_path):
        """The decision is only defensible because the operator is told what to
        do. The diagnosis names the unpushed release-prep the advisory keys on."""
        coverage = self._coverage()
        repo = self._repo(tmp_path)
        diagnosis = coverage.diagnose_stale_remote_base(repo, "origin/develop")
        assert diagnosis["release_prep_subject"].startswith("release-prep(")

    def test_pushing_is_what_moves_the_base(self, tmp_path):
        """The remedy's EFFECT, with the un-pushed state as the control: once
        the remote is fast-forwarded, the merge-base is the nearer tree the
        rejected change would have chosen — so nothing is lost, only deferred
        to an action the release flow already requires."""
        coverage = self._coverage()
        repo = self._repo(tmp_path)
        assert coverage.diagnose_stale_remote_base(repo, "origin/develop") is not None
        sha = _git(repo, "rev-parse", "develop").stdout.strip()
        _git(repo, "update-ref", "refs/remotes/origin/develop", sha)  # the push
        assert coverage.diagnose_stale_remote_base(repo, "origin/develop") is None
        merge_base = _git(repo, "merge-base", "origin/develop", "HEAD").stdout.strip()
        assert merge_base == sha


class TestDocOnlyAndSuiteCoupledState:
    """COV-4H7N — the doc-only fast path skips the Critic, the PR review AND
    the suite in one move, so it has to clear the suite's question too.

    The live case: PR #125 changed only `.prawduct/*.md` plus
    `project-state.yaml`, rode this path, and broke
    `tests/test_norm_probes.py::TestSilentAgainstThisRepo` on develop, where it
    sat until an unrelated branch happened to run the suite.
    """

    @staticmethod
    def _use_develop_base(repo):
        # Uncommitted, so the knob itself never enters the develop...HEAD diff
        # under test — same posture as TestDocOnlyProtectedPaths.
        (repo / ".prawduct" / "project-state.yaml").write_text(
            "backlog_format_version: 2\nbase_branch: develop\n"
        )

    def test_a_state_only_pr_is_refused_and_the_reason_names_the_coupling(
        self, gitflow_repo
    ):
        self._use_develop_base(gitflow_repo)
        _git(gitflow_repo, "add", ".prawduct/project-state.yaml")
        _git(gitflow_repo, "commit", "-m", "F3 ratify the registry")

        r = _run_in(gitflow_repo, "check-pr-doc-only")
        assert r.returncode == 1, (r.stdout, r.stderr)
        out = r.stdout + r.stderr
        assert "not-doc-only" in out
        assert "non-hermetic" in out, (
            "the refusal must say WHY — the remedy for a suite coupling is a "
            "suite run, not a review, and 'review-needing' sends the reader to "
            "the wrong one"
        )
        assert ".prawduct/project-state.yaml" in out

    def test_an_ordinary_bookkeeping_pr_still_takes_the_fast_path(
        self, gitflow_repo
    ):
        """The inventory is named, not a `.prawduct/**` rule. A backlog- or
        change-log-only branch keeps its fast path — widening to the prefix is
        what this fix deliberately did not do."""
        (gitflow_repo / ".prawduct" / "backlog.md").write_text("# Backlog\n\n## Open\n")
        _git(gitflow_repo, "add", ".prawduct/backlog.md")
        _git(gitflow_repo, "commit", "-m", "F3 file an item")
        self._use_develop_base(gitflow_repo)

        r = _run_in(gitflow_repo, "check-pr-doc-only")
        assert r.returncode == 0, (r.stdout, r.stderr)


class TestDocOnlyProtectedPaths:
    """PR-5K8D: governance-protected paths are never doc-only, even as .md.

    Fork-skill prose is behavioral logic in this framework, so a PR touching
    `skills/*.md` (or methodology/, templates/, root CLAUDE.md) must not take
    the doc-only fast path past the cumulative-Critic gate.
    Bound list: `buildplan_refs._GOVERNANCE_PROTECTED_PATHS`.
    """

    @staticmethod
    def _use_develop_base(repo):
        (repo / ".prawduct" / "project-state.yaml").write_text(
            "backlog_format_version: 2\nbase_branch: develop\n"
        )

    @pytest.mark.parametrize(
        "relpath",
        [
            "skills/critic/SKILL.md",
            "methodology/building.md",
            "templates/spec.md",
            "CLAUDE.md",
            "AGENTS.md",
        ],
    )
    def test_protected_md_in_pr_is_not_doc_only(self, gitflow_repo, relpath):
        # Kernel-v3 chunk 04: the judgeability predicate answers this (a
        # protected .md is judgeable), so the message names the file rather
        # than the retired per-bound violation label.
        self._use_develop_base(gitflow_repo)
        target = gitflow_repo / relpath
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("# governance prose\n")
        _git(gitflow_repo, "add", relpath)
        _git(gitflow_repo, "commit", "-m", f"F3 governance edit: {relpath}")

        r = _run_in(gitflow_repo, "check-pr-doc-only")
        assert r.returncode == 1, (r.stdout, r.stderr)
        out = r.stdout + r.stderr
        assert "not-doc-only" in out and relpath in out

    def test_nested_claude_md_is_still_doc_only(self, gitflow_repo):
        # The CLAUDE.md bound is exact-match: a nested foo/CLAUDE.md is
        # ordinary product doc.
        self._use_develop_base(gitflow_repo)
        nested = gitflow_repo / "subpkg" / "CLAUDE.md"
        nested.parent.mkdir(parents=True)
        nested.write_text("# nested instructions\n")
        _git(gitflow_repo, "add", "subpkg/CLAUDE.md")
        _git(gitflow_repo, "commit", "-m", "F3 nested claude md")

        r = _run_in(gitflow_repo, "check-pr-doc-only")
        assert r.returncode == 0, (r.stdout, r.stderr)


class TestVerifyOperatorVerificationSubcommand:
    """`prawduct-hook verify-operator-verification <VRF-id>` (Chunk 11) is the
    plugin-native replacement for the legacy `prawduct-setup.py verify` path,
    which no longer exists in a migrated consumer. It flips one pending entry
    to verified, operating only on the consumer's own
    .prawduct/operator-verification.md — the /prawduct:pr and /prawduct:doctor
    skills invoke it.
    """

    def _seed(self, tmp_path: Path, body: str) -> Path:
        repo = tmp_path / "consumer"
        prawduct = repo / ".prawduct"
        prawduct.mkdir(parents=True)
        (prawduct / "operator-verification.md").write_text(body)
        return repo

    def test_flips_pending_to_verified(self, tmp_path):
        repo = self._seed(tmp_path, "## VRF-001 — a\n**Status:** pending\n")
        result = _run_in(repo, "verify-operator-verification", "VRF-001")
        assert result.returncode == 0, result.stderr
        assert "VRF-001" in result.stdout
        assert "pending" in result.stdout and "verified" in result.stdout
        queue = (repo / ".prawduct" / "operator-verification.md").read_text()
        assert "**Status:** verified" in queue

    def test_missing_id_errors_and_leaves_queue_untouched(self, tmp_path):
        repo = self._seed(tmp_path, "## VRF-001 — a\n**Status:** pending\n")
        result = _run_in(repo, "verify-operator-verification")
        assert result.returncode == 1
        assert "requires a VRF id" in result.stderr
        queue = (repo / ".prawduct" / "operator-verification.md").read_text()
        assert "**Status:** pending" in queue

    def test_unknown_id_errors(self, tmp_path):
        repo = self._seed(tmp_path, "## VRF-001 — a\n**Status:** pending\n")
        result = _run_in(repo, "verify-operator-verification", "VRF-999")
        assert result.returncode == 1
        assert "VRF-999" in result.stderr

    def test_accepted_entry_refuses_verify(self, tmp_path):
        repo = self._seed(tmp_path, "## VRF-001 — a\n**Status:** accepted\n")
        result = _run_in(repo, "verify-operator-verification", "VRF-001")
        assert result.returncode == 1
        assert "accepted" in result.stderr.lower()

    def test_subcommand_listed_in_usage(self, tmp_path):
        repo = tmp_path / "r"
        repo.mkdir()
        result = _run_in(repo, "bogus-subcommand")
        assert result.returncode == 1
        assert "verify-operator-verification" in result.stderr


class TestFlagOnlyArgRejection:
    """STH-5R2Q: flag-only subcommands (no positionals; options detected via
    `"--flag" in argv`) historically swallowed any unrecognized token, so a
    directory passed positionally — meaning "operate on this one" — was ignored
    and the command operated on the inherited CLAUDE_PROJECT_DIR repo instead.
    Each flag-only command now rejects unknown args with exit 2 (the hook's
    usage-error convention), matching the fail-closed arg handling in
    lib.ledger / lib.telemetry / lib.risk.

    The subject must be a command with a live body: a deprecated-inert one
    accepts every token by design, so it would pass the shape of these tests
    while asserting their opposite (`tests/test_deprecated_inert_commands.py`
    holds that contract).
    """

    def test_flag_only_command_rejects_unknown_positional(self, tmp_path):
        repo = tmp_path / "r"
        (repo / ".prawduct").mkdir(parents=True)
        result = _run_in(repo, "norm-index-scaffold", str(repo), "--json")
        assert result.returncode == 2
        assert "unknown argument" in result.stderr

    def test_flag_only_command_rejects_unknown_flag(self, tmp_path):
        repo = tmp_path / "r"
        (repo / ".prawduct").mkdir(parents=True)
        result = _run_in(repo, "norm-index-scaffold", "--bogus")
        assert result.returncode == 2
        assert "unknown argument" in result.stderr

    def test_flag_only_command_recognized_flags_still_pass(self, tmp_path):
        repo = tmp_path / "r"
        (repo / ".prawduct" / "artifacts").mkdir(parents=True)
        # `norm-index-scaffold` reads the preferences file — an absent one is a
        # finding and exits 1, so a bare `.prawduct/` would fail this for a
        # reason that has nothing to do with the flags being recognised.
        (repo / ".prawduct" / "artifacts" / "project-preferences.md").write_text(
            "# Preferences\n"
        )
        result = _run_in(repo, "norm-index-scaffold", "--apply", "--json")
        assert result.returncode == 0, result.stderr

    def test_repo_disable_rejects_unknown_arg(self, tmp_path):
        repo = tmp_path / "r"
        (repo / ".prawduct").mkdir(parents=True)
        result = _run_in(repo, "repo-disable", "--bogus")
        assert result.returncode == 2
        assert "unknown argument" in result.stderr

    def test_clear_rejects_unknown_arg(self, tmp_path):
        """The hot-path SessionStart command also rejects unknowns — the guard
        fires before any git/state work, so it needs no repo scaffolding."""
        repo = tmp_path / "r"
        repo.mkdir()
        result = _run_in(repo, "clear", "--bogus")
        assert result.returncode == 2
        assert "unknown argument" in result.stderr

    def test_clear_recognized_flags_still_pass(self, tmp_path):
        """A bare `clear` and `clear --session-start` must still proceed — a
        non-onboarded repo (no .prawduct/) exits 0 cleanly (no briefing)."""
        repo = tmp_path / "r"
        repo.mkdir()
        result = _run_in(repo, "clear", "--session-start")
        assert result.returncode == 0, result.stderr

    def test_verify_records_rejects_unknown_flag(self, tmp_path):
        repo = tmp_path / "r"
        (repo / ".prawduct").mkdir(parents=True)
        result = _run_in(repo, "verify-records", "--bogus")
        assert result.returncode == 2
        assert "unknown argument" in result.stderr

    def test_verify_records_rejects_a_flag_missing_its_value(self, tmp_path):
        repo = tmp_path / "r"
        (repo / ".prawduct").mkdir(parents=True)
        result = _run_in(repo, "verify-records", "--base")
        assert result.returncode == 2
        assert "requires a value" in result.stderr


class TestNoBareSkillShadowing:
    """A bare `.claude/skills/<name>/` in this framework repo would double-load as
    a `/<name>` skill and shadow the plugin's `/prawduct:<name>`. Chunk 14 first
    relocated the six file-sync skill *sources* out of `.claude/skills/` into
    `templates/skill-<name>.md`; M4 Chunk 4 deleted those templates outright when
    the file-sync engine retired (governance ships from the plugin's `skills/`).
    This guards the structure so a future edit can't silently re-introduce a bare
    shadowing skill dir.
    """

    SHADOWABLE = ("pr", "janitor", "learnings", "backlog", "prawduct-advisory", "prawduct-doctor")

    @pytest.mark.parametrize("name", SHADOWABLE)
    def test_no_shadowing_bare_skill_dir(self, name):
        assert not (ROOT / ".claude" / "skills" / name).exists(), (
            f".claude/skills/{name}/ re-introduced — a bare /{name} skill would "
            f"shadow the plugin's /prawduct:{name} with a stale file-sync copy "
            "(Chunk 14 relocation / M4 Chunk 4 deletion)"
        )


class TestTestEvidenceRecord:
    """TST-6V2N: `test-evidence record` RUNS the suite and WRITES the evidence
    the freshness gate (`test-status`) reads — closing the reader-without-a-writer
    gap that forced every product repo to hand-maintain a sha-stamp shim.
    """

    def _repo_with_test(self, tmp_path, body: str) -> Path:
        repo = tmp_path / "ev"
        repo.mkdir()
        (repo / ".prawduct").mkdir()
        (repo / "test_sample.py").write_text(body)
        _git(repo, "init", "-b", "main")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "c1")
        return repo

    @_REAL_PYTEST_RUN
    def test_passing_suite_writes_schema_valid_evidence(self, tmp_path):
        repo = self._repo_with_test(tmp_path, "def test_ok():\n    assert True\n")
        res = _run_in(repo, "test-evidence", "record")
        assert res.returncode == 0, res.stderr
        ev_path = repo / ".prawduct" / ".test-evidence.json"
        assert ev_path.is_file()
        ev = json.loads(ev_path.read_text())
        assert (ev["passed"], ev["failed"], ev["skipped"]) == (1, 0, 0)
        # git_sha retired (TST-4K2P): it was dead-read by every runtime consumer
        # and misleading when stamped before commit (review agents eyeballed the
        # lagging sha and wrongly flagged "stale"). Freshness is the timestamp vs
        # session-start (test-status), never a commit field — so the record must
        # NOT carry a git_sha.
        assert "git_sha" not in ev
        assert ev["timestamp"] and ev["duration_seconds"] >= 0
        # the plugin's own validator accepts what the plugin produced
        assert _run_in(repo, "validate-evidence").returncode == 0

    @_REAL_PYTEST_RUN
    def test_failing_suite_exits_nonzero_but_still_writes(self, tmp_path):
        # A mixed run (some pass, some fail): at least one pass proves the
        # suite launched in a working environment, so the failure is real
        # evidence and must be recorded, not dropped. The 0-passed-only-errors
        # fallback signature is the ONE deliberate carve-out — refused as a
        # launch-environment error (TestDeclaredCommandEnvironments covers it).
        repo = self._repo_with_test(
            tmp_path,
            "def test_ok():\n    assert True\n"
            "def test_bad():\n    assert False\n",
        )
        res = _run_in(repo, "test-evidence", "record")
        assert res.returncode == 1, res.stderr
        ev = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert ev["failed"] >= 1 and ev["passed"] == 1
        # evidence is still schema-valid (a failing run is recorded, not dropped)
        assert _run_in(repo, "validate-evidence").returncode == 0

    @_REAL_PYTEST_RUN
    def test_skipped_tests_are_counted(self, tmp_path):
        body = (
            "import pytest\n"
            "@pytest.mark.skip(reason='x')\n"
            "def test_s():\n    pass\n"
            "def test_ok():\n    assert True\n"
        )
        repo = self._repo_with_test(tmp_path, body)
        res = _run_in(repo, "test-evidence", "record")
        assert res.returncode == 0, res.stderr
        ev = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert ev["passed"] == 1 and ev["skipped"] == 1

    @_REAL_PYTEST_RUN
    def test_record_makes_test_status_current(self, tmp_path):
        repo = self._repo_with_test(tmp_path, "def test_ok():\n    assert True\n")
        _make_session_start(repo / ".prawduct", offset_seconds=-120)
        assert _run_in(repo, "test-evidence", "record").returncode == 0
        assert _run_in(repo, "test-status").returncode == 0

    def test_unknown_subcommand_is_a_usage_error(self, tmp_path):
        repo = self._repo_with_test(tmp_path, "def test_ok():\n    assert True\n")
        res = _run_in(repo, "test-evidence", "bogus")
        assert res.returncode == 2
        assert "usage" in res.stderr.lower()


class TestFromJunitIngest:
    """TST-7M3K: `record --from-junit <report>` ingests a JUnit XML the builder
    already produced instead of re-running the suite — the gate stops paying for
    the suite twice per stamp point.
    """

    def _repo(self, tmp_path, body: str = "def test_ok():\n    assert True\n") -> Path:
        repo = tmp_path / "fj"
        repo.mkdir()
        (repo / ".prawduct").mkdir()
        (repo / "test_sample.py").write_text(body)
        _git(repo, "init", "-b", "main")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "c1")
        return repo

    def _junit(self, repo: Path, *, tests: int = 2, failures: int = 0,
               errors: int = 0, skipped: int = 0, time: str = "1.5",
               name: str = "report.xml") -> Path:
        path = repo / name
        path.write_text(
            '<?xml version="1.0" encoding="utf-8"?>\n'
            "<testsuites>\n"
            f'  <testsuite name="pytest" tests="{tests}" failures="{failures}" '
            f'errors="{errors}" skipped="{skipped}" time="{time}"></testsuite>\n'
            "</testsuites>\n"
        )
        return path

    def test_ingests_report_without_running_the_suite(self, tmp_path):
        # The repo's OWN test would FAIL if run; the report claims 2 passed, 0
        # failed. An ingested record reflecting the report (exit 0, 2 passed)
        # proves the suite was never executed — the double-run is gone.
        repo = self._repo(tmp_path, "def test_bad():\n    assert False\n")
        junit = self._junit(repo, tests=2, failures=0)
        res = _run_in(repo, "test-evidence", "record", "--from-junit", str(junit))
        assert res.returncode == 0, res.stderr
        ev = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert (ev["passed"], ev["failed"], ev["skipped"]) == (2, 0, 0)
        assert "git_sha" not in ev
        assert ev["command"] == f"--from-junit {junit}"
        # the plugin's own validator accepts what the plugin produced
        assert _run_in(repo, "validate-evidence").returncode == 0
        # the caller's report is read, not consumed — it must survive
        assert junit.is_file()

    def test_failing_report_exits_nonzero(self, tmp_path):
        repo = self._repo(tmp_path)
        junit = self._junit(repo, tests=3, failures=1)
        res = _run_in(repo, "test-evidence", "record", "--from-junit", str(junit))
        assert res.returncode == 1, res.stderr
        ev = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert ev["failed"] == 1 and ev["passed"] == 2

    def test_missing_report_is_a_clean_error(self, tmp_path):
        repo = self._repo(tmp_path)
        res = _run_in(repo, "test-evidence", "record", "--from-junit",
                      str(repo / "nope.xml"))
        assert res.returncode == 2
        assert "not found" in res.stderr.lower()

    def test_malformed_report_is_a_clean_error(self, tmp_path):
        repo = self._repo(tmp_path)
        bad = repo / "bad.xml"
        bad.write_text("<not-valid-xml")
        res = _run_in(repo, "test-evidence", "record", "--from-junit", str(bad))
        assert res.returncode == 2
        assert "parse" in res.stderr.lower()

    def test_missing_path_argument_is_a_usage_error(self, tmp_path):
        repo = self._repo(tmp_path)
        res = _run_in(repo, "test-evidence", "record", "--from-junit")
        assert res.returncode == 2
        assert "--from-junit" in res.stderr

    def test_rejects_extra_pytest_args(self, tmp_path):
        repo = self._repo(tmp_path)
        junit = self._junit(repo)
        res = _run_in(repo, "test-evidence", "record", "--from-junit",
                      str(junit), "--", "-k", "foo")
        assert res.returncode == 2
        assert "from-junit" in res.stderr.lower()

    def test_ingests_with_declared_test_command(self, tmp_path):
        # A declared test_command emits JUnit; the single-run path is to run it
        # once and ingest its report — NOT re-run inside `record`. The repo's own
        # test would FAIL if run; ingesting a passing report proves the declared
        # command was not re-executed. (Was a rejection; the exclusion forced the
        # exact double-run the on-ramp exists to remove — see change-log.)
        repo = self._repo(tmp_path, "def test_bad():\n    assert False\n")
        (repo / ".prawduct" / "project-state.yaml").write_text(
            "test_command: python3 -m pytest --junit-xml={junit_xml} -q\n"
        )
        junit = self._junit(repo, tests=2, failures=0)
        res = _run_in(repo, "test-evidence", "record", "--from-junit", str(junit))
        assert res.returncode == 0, res.stderr
        ev = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert (ev["passed"], ev["failed"]) == (2, 0)
        assert ev["command"] == f"--from-junit {junit}"
        assert junit.is_file()  # report read, not consumed


class TestJunitLeafCounting:
    """#128: counts come from leaf `<testcase>` elements, not the `tests=` attribute.

    The attribute's meaning is reporter-specific, and the two live conventions
    cannot both be served by summing it:

    | reporter   | `tests=` counts   | summing top-level | summing every suite |
    |------------|-------------------|-------------------|---------------------|
    | Ant-style  | all descendants   | correct           | double-counts       |
    | node:test  | direct children   | **undercounts**   | correct             |

    A leaf `<testcase>` appears exactly once however the suites nest, so counting
    leaves is correct under both with no reporter detection. Each convention is a
    first-class test here, since a fix for either one alone silently reintroduces
    the other.
    """

    def _repo(self, tmp_path) -> Path:
        repo = tmp_path / "leaf"
        repo.mkdir()
        (repo / ".prawduct").mkdir()
        (repo / "test_sample.py").write_text("def test_ok():\n    assert True\n")
        _git(repo, "init", "-b", "main")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "c1")
        return repo

    def _write(self, repo: Path, xml: str) -> Path:
        path = repo / "report.xml"
        path.write_text('<?xml version="1.0" encoding="utf-8"?>\n' + xml)
        return path

    def _record(self, repo: Path, xml: str) -> dict:
        junit = self._write(repo, xml)
        _run_in(repo, "test-evidence", "record", "--from-junit", str(junit))
        return json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())

    # Two child describes holding 3 leaves each; the outer suite declares 2.
    NODE_STYLE = """
<testsuites>
  <testsuite name="outer" tests="2" failures="0" errors="0" skipped="0" time="1.0">
    <testsuite name="a" tests="3" failures="0" errors="0" skipped="0" time="0.5">
      <testcase name="a1"/><testcase name="a2"/><testcase name="a3"/>
    </testsuite>
    <testsuite name="b" tests="3" failures="0" errors="0" skipped="0" time="0.5">
      <testcase name="b1"/><testcase name="b2"/><testcase name="b3"/>
    </testsuite>
  </testsuite>
</testsuites>
"""

    def test_nested_describes_are_not_undercounted(self, tmp_path):
        # The reported bug: 6 real tests recorded as 2, scaling with nest depth.
        ev = self._record(self._repo(tmp_path), self.NODE_STYLE)
        assert (ev["passed"], ev["failed"], ev["skipped"]) == (6, 0, 0)

    def test_ant_style_descendant_counts_are_not_double_counted(self, tmp_path):
        # Same tree, Ant semantics: outer declares 6 (its descendants). Summing
        # every suite's attribute would report 12; leaves report 6.
        ev = self._record(
            self._repo(tmp_path), self.NODE_STYLE.replace('name="outer" tests="2"',
                                                          'name="outer" tests="6"')
        )
        assert (ev["passed"], ev["failed"], ev["skipped"]) == (6, 0, 0)

    def test_flat_suite_is_unchanged(self, tmp_path):
        # pytest's shape — one suite, leaves directly beneath. The common case
        # must not move.
        ev = self._record(self._repo(tmp_path), """
<testsuites><testsuite name="pytest" tests="4" failures="1" errors="0" skipped="1" time="2.5">
  <testcase name="t1"/><testcase name="t2"/>
  <testcase name="t3"><failure message="boom"/></testcase>
  <testcase name="t4"><skipped/></testcase>
</testsuite></testsuites>
""")
        assert (ev["passed"], ev["failed"], ev["skipped"]) == (2, 1, 1)

    def test_status_is_classified_per_leaf_with_error_precedence(self, tmp_path):
        # A case carrying BOTH <error> and <failure> counts once, as an error —
        # otherwise `failed` exceeds the number of tests that actually ran.
        ev = self._record(self._repo(tmp_path), """
<testsuites><testsuite name="m" tests="4" failures="9" errors="9" skipped="9" time="1.0">
  <testcase name="p"/>
  <testcase name="both"><error message="e"/><failure message="f"/></testcase>
  <testcase name="f"><failure message="f"/></testcase>
  <testcase name="s"><skipped/></testcase>
</testsuite></testsuites>
""")
        # 1 passed, 1 error + 1 failure = 2 failed, 1 skipped — and the wrong
        # suite-level attributes (9/9/9) are ignored entirely.
        assert (ev["passed"], ev["failed"], ev["skipped"]) == (1, 2, 1)

    def test_summary_only_report_falls_back_to_attributes(self, tmp_path):
        # Some CI aggregators emit suite attributes with no <testcase> children.
        # Recording a confident 0 would be worse than the bug being fixed, so the
        # attribute sum remains the fallback when there are no leaves anywhere.
        ev = self._record(self._repo(tmp_path), """
<testsuites><testsuite name="agg" tests="10" failures="2" errors="1" skipped="3" time="9.0"/></testsuites>
""")
        assert (ev["passed"], ev["failed"], ev["skipped"]) == (4, 3, 3)

    def test_multiple_roots_still_aggregate(self, tmp_path):
        # The multi-root behaviour that top-level summing was introduced for must
        # survive leaf counting: two sibling suites, three leaves each.
        ev = self._record(self._repo(tmp_path), """
<testsuites>
  <testsuite name="one" tests="3" failures="0" errors="0" skipped="0" time="1.0">
    <testcase name="x1"/><testcase name="x2"/><testcase name="x3"/>
  </testsuite>
  <testsuite name="two" tests="3" failures="1" errors="0" skipped="0" time="1.0">
    <testcase name="y1"/><testcase name="y2"/>
    <testcase name="y3"><failure message="b"/></testcase>
  </testsuite>
</testsuites>
""")
        assert (ev["passed"], ev["failed"], ev["skipped"]) == (5, 1, 0)

    def _record_many(self, repo: Path, *xmls: str) -> dict:
        args = []
        for i, xml in enumerate(xmls):
            path = repo / f"report{i}.xml"
            path.write_text('<?xml version="1.0" encoding="utf-8"?>\n' + xml)
            args += ["--from-junit", str(path)]
        _run_in(repo, "test-evidence", "record", *args)
        return json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())

    def test_summary_only_suite_survives_alongside_a_populated_one(self, tmp_path):
        # One report can mix shapes: a populated suite plus one that died before
        # emitting any <testcase> and carries only attributes. Choosing
        # leaf-vs-attribute once for the whole ingest drops the second entirely —
        # and with it a real error.
        ev = self._record(self._repo(tmp_path), """
<testsuites>
  <testsuite name="ok" tests="2" failures="0" errors="0" skipped="0" time="1.0">
    <testcase name="a"/><testcase name="b"/>
  </testsuite>
  <testsuite name="died" tests="1" failures="0" errors="1" skipped="0" time="0.0"/>
</testsuites>
""")
        # 2 leaves plus the summary-only suite's 1 error. A global switch reports
        # (2, 0, 0) here — a broken run recorded as green.
        assert (ev["passed"], ev["failed"], ev["skipped"]) == (2, 1, 0)

    def test_mixed_multi_report_ingest_keeps_every_failure(self, tmp_path):
        # `--from-junit` is repeatable — the documented multi-environment on-ramp.
        # One runner emitting leaves and another emitting a summary-only report is
        # the shape that turns a global leaf/attribute switch into a FALSE GREEN:
        # `failed` drives this command's exit status AND `tests_are_current`, so a
        # dropped failing environment would let the stop gate pass.
        ev = self._record_many(
            self._repo(tmp_path),
            """
<testsuites><testsuite name="leafy" tests="2" failures="0" errors="0" skipped="0" time="1.0">
  <testcase name="a"/><testcase name="b"/>
</testsuite></testsuites>
""",
            """
<testsuites><testsuite name="summary" tests="5" failures="2" errors="0" skipped="0" time="3.0"/></testsuites>
""",
        )
        assert (ev["passed"], ev["failed"], ev["skipped"]) == (5, 2, 0)

    def test_skipped_loses_to_failure_in_the_precedence_chain(self, tmp_path):
        # The precedence rule claims `skipped` loses to BOTH <error> and <failure>.
        # The error half is pinned above; this pins the failure half, so reordering
        # the chain to test `skipped` first cannot pass silently.
        ev = self._record(self._repo(tmp_path), """
<testsuites><testsuite name="p" tests="2" failures="0" errors="0" skipped="0" time="1.0">
  <testcase name="ok"/>
  <testcase name="both"><skipped/><failure message="f"/></testcase>
</testsuite></testsuites>
""")
        # The dual case is a failure, never a skip: (1, 1, 0), not (1, 0, 1).
        assert (ev["passed"], ev["failed"], ev["skipped"]) == (1, 1, 0)

    def test_malformed_count_attribute_exits_two_not_traceback(self, tmp_path):
        # Every other bad-report path here exits 2 with a named cause. A
        # non-numeric `tests=` must not be the one that tracebacks instead.
        repo = self._repo(tmp_path)
        junit = self._write(repo, """
<testsuites><testsuite name="bad" tests="oops" failures="0" errors="0" skipped="0" time="1.0"/></testsuites>
""")
        res = _run_in(repo, "test-evidence", "record", "--from-junit", str(junit))
        assert res.returncode == 2, res.stderr
        assert "malformed count attribute" in res.stderr
        assert "Traceback" not in res.stderr

    def test_empty_count_attribute_reads_zero(self, tmp_path):
        # `tests=""` is absent-with-extra-steps, not malformed: it must read 0 and
        # let the run record, rather than taking the exit-2 path a non-numeric
        # value earns. Without that distinction this report fails to record at all.
        ev = self._record(self._repo(tmp_path), """
<testsuites>
  <testsuite name="leafy" tests="1" failures="0" errors="0" skipped="0" time="1.0">
    <testcase name="a"/>
  </testsuite>
  <testsuite name="blank" tests="" failures="" errors="" skipped="" time="0.0"/>
</testsuites>
""")
        assert (ev["passed"], ev["failed"], ev["skipped"]) == (1, 0, 0)

    # node:test's JUnit reporter writes a `describe` as a <testsuite> and a
    # top-level `test()` as a <testcase> directly under the <testsuites> root.
    # The failing root-level case comes FIRST, so the order of `failed_tests`
    # shows whether the report is read in document order.
    NODE_ROOT_LEVEL = """
<testsuites>
  <testcase name="fails first"><failure message="7 !== 8"/></testcase>
  <testsuite name="group" tests="2" failures="1" errors="0" skipped="0" time="0.5">
    <testcase name="passes"/>
    <testcase name="fails in group"><failure message="boom"/></testcase>
  </testsuite>
  <testcase name="passes at root"/>
</testsuites>
"""

    def test_root_level_testcases_are_counted_beside_suites(self, tmp_path):
        # #912/#913: the root-level cases were never visited, so this report
        # recorded 1 passed, 1 failed and a failing top-level test vanished.
        repo = self._repo(tmp_path)
        junit = self._write(repo, self.NODE_ROOT_LEVEL)
        res = _run_in(repo, "test-evidence", "record", "--from-junit", str(junit))
        ev = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert (ev["passed"], ev["failed"], ev["skipped"]) == (2, 2, 0)
        assert ev["failed_tests"] == ["fails first", "fails in group"]
        # Ingest has no process exit to mirror; the status derives from the
        # count, so an uncounted failure exited 0 here.
        assert res.returncode == 1, res.stderr

    def test_report_with_only_root_level_testcases_records(self, tmp_path):
        # Every test top-level: no <testsuite> at all. That is a complete
        # report, not an empty run, so it records rather than being refused.
        repo = self._repo(tmp_path)
        junit = self._write(repo, """
<testsuites>
  <testcase name="a"/>
  <testcase name="b"><failure message="boom"/></testcase>
  <testcase name="c"><skipped/></testcase>
</testsuites>
""")
        res = _run_in(repo, "test-evidence", "record", "--from-junit", str(junit))
        assert res.returncode == 1, res.stderr
        ev = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert (ev["passed"], ev["failed"], ev["skipped"]) == (1, 1, 1)
        assert ev["failed_tests"] == ["b"]

    def test_report_with_no_tests_at_all_is_still_refused(self, tmp_path):
        # The refusal the fix narrowed must still fire when there is nothing
        # to count, or an empty report would record as a clean zero.
        repo = self._repo(tmp_path)
        junit = self._write(repo, "<testsuites></testsuites>\n")
        res = _run_in(repo, "test-evidence", "record", "--from-junit", str(junit))
        assert res.returncode == 2, res.stderr
        _assert_only_the_attempts_stub(repo)


    # #963: a failing case two <testsuite> levels deep — the shape the report
    # described. Leaves are read at any depth below a top-level suite, so it is
    # counted and named; this pins it.
    def test_a_failure_two_suites_deep_is_counted(self, tmp_path):
        repo = self._repo(tmp_path)
        junit = self._write(repo, """
<testsuites>
  <testsuite name="outer" tests="2" failures="1" errors="0" skipped="0" time="1.0">
    <testsuite name="mid">
      <testsuite name="inner">
        <testcase name="passes"/>
        <testcase name="deep failure"><failure message="boom"/></testcase>
      </testsuite>
    </testsuite>
  </testsuite>
</testsuites>
""")
        res = _run_in(repo, "test-evidence", "record", "--from-junit", str(junit))
        assert res.returncode == 1, res.stderr
        ev = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert (ev["passed"], ev["failed"], ev["skipped"]) == (1, 1, 0)
        assert ev["failed_tests"] == ["deep failure"]

    # A merged CI report nests a <testsuites> inside the root. Before #963 the
    # walk read only the root's direct children, so the failing case under the
    # inner wrapper was never classified and this recorded 1 passed, 0 failed,
    # exit 0.
    MERGED_WRAPPER = """
<testsuites>
  <testsuite name="direct" tests="1" failures="0" errors="0" skipped="0" time="1.0">
    <testcase name="passes"/>
  </testsuite>
  <testsuites name="merged">
    <testsuite name="wrapped" tests="1" failures="1" errors="0" skipped="0" time="1.0">
      <testcase name="hidden failure"><failure message="boom"/></testcase>
    </testsuite>
  </testsuites>
</testsuites>
"""

    def test_a_case_under_a_nested_wrapper_is_counted(self, tmp_path):
        repo = self._repo(tmp_path)
        junit = self._write(repo, self.MERGED_WRAPPER)
        res = _run_in(repo, "test-evidence", "record", "--from-junit", str(junit))
        assert res.returncode == 1, res.stderr
        ev = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert (ev["passed"], ev["failed"], ev["skipped"]) == (1, 1, 0)
        assert ev["failed_tests"] == ["hidden failure"]

    def test_a_summary_only_suite_under_a_nested_wrapper_is_counted(self, tmp_path):
        # The shape a <testcase>-only completeness check misses: the wrapped
        # suite has no cases, so its attributes are the only record of its
        # failure. Unread, the run records green.
        repo = self._repo(tmp_path)
        junit = self._write(repo, """
<testsuites>
  <testsuite name="direct" tests="1" failures="0" errors="0" skipped="0" time="1.0">
    <testcase name="passes"/>
  </testsuite>
  <testsuites name="merged">
    <testsuite name="summary" tests="3" failures="1" errors="0" skipped="0" time="1.0"/>
  </testsuites>
</testsuites>
""")
        res = _run_in(repo, "test-evidence", "record", "--from-junit", str(junit))
        assert res.returncode == 1, res.stderr
        ev = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert (ev["passed"], ev["failed"], ev["skipped"]) == (3, 1, 0)

    def test_a_dead_suite_inside_a_populated_one_is_counted(self, tmp_path):
        # A suite that died before emitting any <testcase>, nested inside one
        # that has cases: reading the outer suite's leaves alone never sees the
        # inner one's `errors=`, so the run records green. Ant-style, the outer
        # `tests=` would count it too, but leaves win for a populated suite.
        repo = self._repo(tmp_path)
        junit = self._write(repo, """
<testsuites>
  <testsuite name="outer" tests="3" failures="0" errors="1" skipped="0" time="1.0">
    <testcase name="a"/><testcase name="b"/>
    <testsuite name="died" tests="1" failures="0" errors="1" skipped="0" time="0.0">
      <testsuite name="inner-also-empty" tests="1" failures="0" errors="1" skipped="0"/>
    </testsuite>
  </testsuite>
</testsuites>
""")
        res = _run_in(repo, "test-evidence", "record", "--from-junit", str(junit))
        assert res.returncode == 1, res.stderr
        ev = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        # 2 leaves plus the outermost dead suite's 1 error; its Ant-style inner
        # suite is already counted in its attributes, so it adds nothing.
        assert (ev["passed"], ev["failed"], ev["skipped"]) == (2, 1, 0)

    def test_a_report_whose_only_cases_are_wrapped_records(self, tmp_path):
        # With only the root's direct children read, this report held no unit
        # at all and was refused as "no tests collected?" — it holds two.
        repo = self._repo(tmp_path)
        junit = self._write(repo, """
<testsuites><testsuites name="merged">
  <testsuite name="wrapped"><testcase name="only"/><testcase name="other"/></testsuite>
</testsuites></testsuites>
""")
        res = _run_in(repo, "test-evidence", "record", "--from-junit", str(junit))
        assert res.returncode == 0, res.stderr
        ev = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert (ev["passed"], ev["failed"], ev["skipped"]) == (2, 0, 0)

class TestFromCountsIngest:
    """`record --from-counts passed=N failed=M skipped=K [duration=S]` records
    counts supplied directly — the language-/runner-agnostic on-ramp for a
    toolchain that cannot emit JUnit XML (embedded HIL, a bespoke harness). Like
    `--from-junit` it runs nothing.
    """

    def _repo(self, tmp_path, body: str = "def test_ok():\n    assert True\n") -> Path:
        repo = tmp_path / "fc"
        repo.mkdir()
        (repo / ".prawduct").mkdir()
        (repo / "test_sample.py").write_text(body)
        _git(repo, "init", "-b", "main")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "c1")
        return repo

    def test_records_counts_without_running_the_suite(self, tmp_path):
        # The repo's OWN test would FAIL if run; the counts claim 5 passed, 0
        # failed. A record reflecting the counts (exit 0, 5 passed) proves the
        # suite was never executed — a non-JUnit toolchain recorded evidence.
        repo = self._repo(tmp_path, "def test_bad():\n    assert False\n")
        res = _run_in(repo, "test-evidence", "record", "--from-counts",
                      "passed=5", "failed=0", "skipped=1", "duration=3.2")
        assert res.returncode == 0, res.stderr
        ev = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert (ev["passed"], ev["failed"], ev["skipped"]) == (5, 0, 1)
        assert ev["duration_seconds"] == 3.2
        assert "git_sha" not in ev
        assert "--from-counts" in ev["command"]
        # the plugin's own validator accepts what the plugin produced
        assert _run_in(repo, "validate-evidence").returncode == 0

    def test_skipped_and_duration_default_to_zero(self, tmp_path):
        repo = self._repo(tmp_path)
        res = _run_in(repo, "test-evidence", "record", "--from-counts",
                      "passed=3", "failed=0")
        assert res.returncode == 0, res.stderr
        ev = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert (ev["passed"], ev["failed"], ev["skipped"]) == (3, 0, 0)
        assert ev["duration_seconds"] == 0

    def test_makes_test_status_current(self, tmp_path):
        repo = self._repo(tmp_path)
        _make_session_start(repo / ".prawduct", offset_seconds=-120)
        assert _run_in(repo, "test-evidence", "record", "--from-counts",
                       "passed=2", "failed=0").returncode == 0
        assert _run_in(repo, "test-status").returncode == 0

    def test_failing_counts_exit_nonzero(self, tmp_path):
        repo = self._repo(tmp_path)
        res = _run_in(repo, "test-evidence", "record", "--from-counts",
                      "passed=2", "failed=1")
        assert res.returncode == 1, res.stderr
        ev = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert ev["failed"] == 1 and ev["passed"] == 2

    def test_missing_required_key_is_usage_error(self, tmp_path):
        repo = self._repo(tmp_path)
        res = _run_in(repo, "test-evidence", "record", "--from-counts", "passed=2")
        assert res.returncode == 2
        assert "failed" in res.stderr.lower()

    def test_unknown_key_is_usage_error(self, tmp_path):
        repo = self._repo(tmp_path)
        res = _run_in(repo, "test-evidence", "record", "--from-counts",
                      "passed=2", "failed=0", "bogus=1")
        assert res.returncode == 2
        assert "unknown key" in res.stderr.lower()

    def test_non_integer_count_is_usage_error(self, tmp_path):
        repo = self._repo(tmp_path)
        res = _run_in(repo, "test-evidence", "record", "--from-counts",
                      "passed=lots", "failed=0")
        assert res.returncode == 2
        assert "integer" in res.stderr.lower()

    def test_negative_count_is_usage_error(self, tmp_path):
        repo = self._repo(tmp_path)
        res = _run_in(repo, "test-evidence", "record", "--from-counts",
                      "passed=-1", "failed=0")
        assert res.returncode == 2
        assert ">= 0" in res.stderr

    def test_duplicate_key_is_usage_error(self, tmp_path):
        repo = self._repo(tmp_path)
        res = _run_in(repo, "test-evidence", "record", "--from-counts",
                      "passed=1", "passed=2", "failed=0")
        assert res.returncode == 2
        assert "duplicate" in res.stderr.lower()

    def test_tolerates_double_dash_separator(self, tmp_path):
        repo = self._repo(tmp_path)
        res = _run_in(repo, "test-evidence", "record", "--from-counts", "--",
                      "passed=4", "failed=0")
        assert res.returncode == 0, res.stderr
        ev = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert ev["passed"] == 4

    def test_rejects_combination_with_from_junit(self, tmp_path):
        repo = self._repo(tmp_path)
        res = _run_in(repo, "test-evidence", "record", "--from-junit", "r.xml",
                      "--from-counts", "passed=1", "failed=0")
        assert res.returncode == 2
        assert "mutually exclusive" in res.stderr.lower()

    def test_rejects_extra_args(self, tmp_path):
        repo = self._repo(tmp_path)
        # tokens before --from-counts are stray args; an ingest mode runs nothing.
        res = _run_in(repo, "test-evidence", "record", "-k", "foo",
                      "--from-counts", "passed=1", "failed=0")
        assert res.returncode == 2
        assert "from-counts" in res.stderr.lower()

    def test_rejects_combination_with_test_command(self, tmp_path):
        # A declared test_command emits JUnit, so hand-typed counts (no artifact)
        # stay rejected. This test owns the refusal and the --from-junit route;
        # whether the message also serves a caller who has NOT run yet is the
        # sibling's subject.
        repo = self._repo(tmp_path)
        (repo / ".prawduct" / "project-state.yaml").write_text(
            "test_command: python3 -m pytest --junit-xml={junit_xml} -q\n"
        )
        res = _run_in(repo, "test-evidence", "record", "--from-counts",
                      "passed=1", "failed=0")
        assert res.returncode == 2
        assert "test_command" in res.stderr
        assert "from-junit" in res.stderr.lower()

    def test_refusal_names_the_path_for_a_caller_who_has_not_run_yet(self, tmp_path):
        """The refusal serves two callers and must name both ways out.

        `--from-junit` answers someone already holding a report. It is useless
        to someone who has not run the suite — and naming only it sent such a
        caller off to run the declared suite BY HAND, which emits no report to
        ingest (the `{junit_xml}` path is the hook's to substitute), leaving a
        second full suite run as the only way to record. A bare `record` runs
        the declared command and records in one step; the message says so.
        """
        repo = self._repo(tmp_path)
        (repo / ".prawduct" / "project-state.yaml").write_text(
            "test_command: python3 -m pytest --junit-xml={junit_xml} -q\n"
        )
        res = _run_in(repo, "test-evidence", "record", "--from-counts",
                      "passed=1", "failed=0")
        assert res.returncode == 2
        err = res.stderr.lower()
        # The command is the load-bearing token: without it the message can be
        # read sympathetically and still leave the caller with nowhere to go.
        assert "test-evidence record" in err, res.stderr
        # These two are literal fragments, not a property — they pin THIS
        # phrasing of "you have not run yet / this does it in one step", and a
        # reworded message must update them rather than silently pass.
        assert "have not run" in err and "one step" in err, res.stderr
        # ...without displacing the answer for the caller who HAS a report.
        assert "from-junit" in err, res.stderr

    def test_head_tilde1_base_emits_advisory(self, tmp_path):
        # A repo NOT on main with no origin → the recorder's overlay base falls
        # back to the moving HEAD~1; record warns (naming base_branch:) even via
        # an ingest mode that runs nothing.
        repo = tmp_path / "fc_h1"
        repo.mkdir()
        (repo / ".prawduct").mkdir()
        (repo / "a.py").write_text("def a():\n    return 1\n")
        _git(repo, "init", "-b", "work")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "c0")
        (repo / "b.py").write_text("def b():\n    return 2\n")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "c1")
        res = _run_in(repo, "test-evidence", "record", "--from-counts",
                      "passed=1", "failed=0")
        assert res.returncode == 0, res.stderr
        assert "head~1" in res.stderr.lower()
        assert "base_branch" in res.stderr


class TestNoRerunRestamp:
    """`record --no-rerun` (alias --restamp) reuses the existing record's counts
    and refreshes the timestamp + F4a half against the current tree — no suite
    run. The sanctioned cheap refresh after a rename/force-add shifted
    changes_referenced; trust posture matches --from-junit.
    """

    def _repo(self, tmp_path, body: str = "def test_ok():\n    assert True\n") -> Path:
        repo = tmp_path / "nr"
        repo.mkdir()
        (repo / ".prawduct").mkdir()
        (repo / "test_sample.py").write_text(body)
        _git(repo, "init", "-b", "main")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "c1")
        return repo

    def test_reuses_counts_and_refreshes_without_running(self, tmp_path):
        # Seed a record via --from-counts (no run) in a repo whose own test would
        # FAIL if run. A restamp reflecting the seeded counts (7 passed) proves no
        # suite ran.
        repo = self._repo(tmp_path, "def test_bad():\n    assert False\n")
        assert _run_in(repo, "test-evidence", "record", "--from-counts",
                       "passed=7", "failed=0", "skipped=0").returncode == 0
        res = _run_in(repo, "test-evidence", "record", "--no-rerun")
        assert res.returncode == 0, res.stderr
        after = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert (after["passed"], after["failed"], after["skipped"]) == (7, 0, 0)
        assert _run_in(repo, "validate-evidence").returncode == 0

    def test_refreshes_changes_referenced_on_an_uncheckable_record(self, tmp_path):
        """Renamed 2026-08-19: this seeds via `--from-counts`, which records no
        `evidence_tree` by design, so the restamp guard cannot check the
        operator's assertion and warns rather than refusing. That is the branch
        this exercises.

        The old name — "against current tree" — claimed the feature's stated
        purpose, and after the guard landed it no longer covers that purpose for
        a record from a REAL run: there, a judgeable change refuses (see
        `test_restamp_refuses_when_judgeable_content_moved_since_the_run`). The
        coverage-refresh case is withdrawn for real-run records, deliberately
        and on the record; leaving this name would have let the suite read as
        though it were still guarded.
        """
        # Restamp re-derives the F4a coverage half against the CURRENT tree.
        # Seed on a clean tree (nothing changed vs main), then modify a
        # referenced source file and restamp — the changed file must now appear
        # in changes_referenced, with no suite run. Reachable here only because
        # `--from-counts` leaves the record uncheckable; see the docstring.
        repo = tmp_path / "nr2"
        repo.mkdir()
        (repo / ".prawduct").mkdir()
        (repo / "mod.py").write_text("def feature():\n    return 1\n")
        (repo / "tests").mkdir()
        (repo / "tests" / "test_mod.py").write_text(
            "from mod import feature\n\ndef test_feature():\n    assert feature() == 1\n"
        )
        _git(repo, "init", "-b", "main")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "c1")
        assert _run_in(repo, "test-evidence", "record", "--from-counts",
                       "passed=1", "failed=0").returncode == 0
        seeded = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert "mod.py" not in seeded["changes_referenced"]
        (repo / "mod.py").write_text("def feature():\n    return 2\n")
        assert _run_in(repo, "test-evidence", "record", "--no-rerun").returncode == 0
        after = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert "mod.py" in after["changes_referenced"]

    def test_restamp_refuses_when_judgeable_content_moved_since_the_run(self, tmp_path):
        """The reproduction. A restamp asserts test-relevant content is unchanged;
        nothing checked it, so one taken after tests were added reused the older
        run's counts and printed them as `recorded: N passed`.

        **Why refuse rather than warn.** A restamp also rewrites `evidence_tree`
        to the CURRENT tree, so a permitted one makes stale counts vouch for a
        tree they never ran against — the laundering, not just a misleading
        line. The downstream freshness gate cannot catch it afterwards, because
        the restamp is what made it look fresh.

        Seeded with `--from-junit` deliberately: `--from-counts` records no
        `evidence_tree` by design (hand-typed counts carry no machine tie to the
        tree), so it exercises the uncheckable branch instead of this one.
        """
        repo = self._repo(tmp_path)
        junit = repo / "r.xml"
        # Suite `time="0.0"`: written right after the repo, so a run claiming a
        # second's duration would have started before its files existed, and
        # the ingest (bounded by the run's start, #848) would withhold the tree.
        junit.write_text(
            '<?xml version="1.0"?><testsuites><testsuite name="s" tests="1" '
            'failures="0" errors="0" skipped="0" time="0.0">'
            '<testcase classname="t" name="test_a" time="0.0"/>'
            "</testsuite></testsuites>"
        )
        assert _run_in(repo, "test-evidence", "record", "--from-junit", str(junit)).returncode == 0
        seeded = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert "evidence_tree" in seeded, (
            "fixture must seed a record WITH an evidence_tree or this grades the "
            "uncheckable branch and proves nothing about the guard"
        )

        tests_dir = repo / "tests"
        tests_dir.mkdir(exist_ok=True)
        (tests_dir / "test_new.py").write_text("def test_new():\n    assert True\n")
        res = _run_in(repo, "test-evidence", "record", "--no-rerun")
        assert res.returncode == 2, (
            f"restamp was allowed after a test file was added; stderr={res.stderr}"
        )
        assert "test_new.py" in res.stderr, (
            "the refusal does not name what moved, so the operator cannot tell "
            "whether their assertion was wrong or the check is over-eager"
        )
        # And it did NOT rewrite the record — a refusal that still wrote would
        # be the defect with an error message attached.
        after = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert after["timestamp"] == seeded["timestamp"], (
            "the refused restamp still updated the record"
        )

    def test_restamp_announces_that_nothing_was_run(self, tmp_path):
        """The output line was the defect surface: `recorded: N passed` for a
        reused count is indistinguishable from a fresh measurement, which is how
        a stale figure passed as one for a whole session.
        """
        repo = self._repo(tmp_path)
        assert _run_in(repo, "test-evidence", "record", "--from-counts",
                       "passed=7", "failed=0").returncode == 0
        res = _run_in(repo, "test-evidence", "record", "--no-rerun")
        assert res.returncode == 0, res.stderr
        out = res.stdout + res.stderr
        assert "restamped:" in out, (
            "a restamp still prints `recorded:`, which reads as a measurement"
        )
        assert "REUSED" in out and "nothing was run" in out, (
            "the line does not say the counts were reused rather than measured"
        )

    def test_restamp_warns_when_it_cannot_check_the_assertion(self, tmp_path):
        """`--from-counts` records no `evidence_tree` by design, so the guard has
        nothing to compare. It must say so rather than pass silently — an
        unchecked assertion presented as a checked one is the same defect one
        level down.
        """
        repo = self._repo(tmp_path)
        assert _run_in(repo, "test-evidence", "record", "--from-counts",
                       "passed=4", "failed=0").returncode == 0
        seeded = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert "evidence_tree" not in seeded, "fixture assumption broke"
        res = _run_in(repo, "test-evidence", "record", "--no-rerun")
        assert res.returncode == 0, res.stderr
        assert "asserted, not measured" in res.stderr, (
            "the uncheckable case passes without saying the assertion could "
            "not be checked"
        )

    def test_restamp_flips_stale_record_to_current(self, tmp_path):
        # The freshness-refresh reason to restamp: a record from before this
        # session reads stale; --no-rerun re-stamps the timestamp (reusing counts,
        # no run) so test-status reads current again.
        repo = self._repo(tmp_path)
        _make_session_start(repo / ".prawduct", offset_seconds=-60)
        assert _run_in(repo, "test-evidence", "record", "--from-counts",
                       "passed=2", "failed=0").returncode == 0
        ev_path = repo / ".prawduct" / ".test-evidence.json"
        ev = json.loads(ev_path.read_text())
        ev["timestamp"] = "2000-01-01T00:00:00Z"  # backdate → stale
        ev_path.write_text(json.dumps(ev))
        assert _run_in(repo, "test-status").returncode == 1, "expected stale"
        assert _run_in(repo, "test-evidence", "record", "--no-rerun").returncode == 0
        assert _run_in(repo, "test-status").returncode == 0, "expected current after restamp"

    def test_restamp_alias_works(self, tmp_path):
        repo = self._repo(tmp_path)
        assert _run_in(repo, "test-evidence", "record", "--from-counts",
                       "passed=3", "failed=0").returncode == 0
        assert _run_in(repo, "test-evidence", "record", "--restamp").returncode == 0
        ev = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert ev["passed"] == 3

    def test_failing_prior_record_stays_failing(self, tmp_path):
        repo = self._repo(tmp_path)
        assert _run_in(repo, "test-evidence", "record", "--from-counts",
                       "passed=1", "failed=2").returncode == 1
        res = _run_in(repo, "test-evidence", "record", "--no-rerun")
        assert res.returncode == 1, res.stderr
        ev = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert ev["failed"] == 2

    def test_preserves_prior_command(self, tmp_path):
        repo = self._repo(tmp_path)
        assert _run_in(repo, "test-evidence", "record", "--from-counts",
                       "passed=1", "failed=0").returncode == 0
        before = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert _run_in(repo, "test-evidence", "record", "--no-rerun").returncode == 0
        after = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert after["command"] == before["command"]

    def test_missing_evidence_is_clean_error(self, tmp_path):
        repo = self._repo(tmp_path)
        res = _run_in(repo, "test-evidence", "record", "--no-rerun")
        assert res.returncode == 2
        assert "existing" in res.stderr.lower()

    def test_malformed_evidence_is_clean_error(self, tmp_path):
        repo = self._repo(tmp_path)
        (repo / ".prawduct" / ".test-evidence.json").write_text("{not json")
        res = _run_in(repo, "test-evidence", "record", "--no-rerun")
        assert res.returncode == 2
        assert "unreadable" in res.stderr.lower()

    def test_evidence_missing_counts_is_clean_error(self, tmp_path):
        repo = self._repo(tmp_path)
        (repo / ".prawduct" / ".test-evidence.json").write_text(
            json.dumps({"timestamp": "2026-01-01T00:00:00Z"})
        )
        res = _run_in(repo, "test-evidence", "record", "--no-rerun")
        assert res.returncode == 2
        assert "counts" in res.stderr.lower()

    def test_rejects_combination_with_from_junit(self, tmp_path):
        repo = self._repo(tmp_path)
        res = _run_in(repo, "test-evidence", "record", "--no-rerun",
                      "--from-junit", "r.xml")
        assert res.returncode == 2
        assert "mutually exclusive" in res.stderr.lower()

    def test_rejects_combination_with_from_counts(self, tmp_path):
        repo = self._repo(tmp_path)
        res = _run_in(repo, "test-evidence", "record", "--no-rerun",
                      "--from-counts", "passed=1", "failed=0")
        assert res.returncode == 2
        assert "mutually exclusive" in res.stderr.lower()

    def test_rejects_extra_args(self, tmp_path):
        repo = self._repo(tmp_path)
        res = _run_in(repo, "test-evidence", "record", "--no-rerun", "--", "-k", "foo")
        assert res.returncode == 2
        assert "no-rerun" in res.stderr.lower() or "restamp" in res.stderr.lower()

    def test_allows_restamp_with_declared_test_command(self, tmp_path):
        # Restamp reuses the existing record's counts and re-derives only the
        # coverage half — no suite run — so a declared test_command is fine.
        # Seed via --from-junit (the declared-command ingest path), then restamp.
        repo = self._repo(tmp_path)
        (repo / ".prawduct" / "project-state.yaml").write_text(
            "test_command: python3 -m pytest --junit-xml={junit_xml} -q\n"
        )
        junit = repo / "r.xml"
        junit.write_text(
            '<testsuites><testsuite name="pytest" tests="4" failures="0" '
            'errors="0" skipped="0" time="1.0"></testsuite></testsuites>\n'
        )
        assert _run_in(repo, "test-evidence", "record",
                       "--from-junit", str(junit)).returncode == 0
        assert _run_in(repo, "test-evidence", "record", "--no-rerun").returncode == 0
        ev = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert ev["passed"] == 4


class TestDegradedEvidence:
    """A record can say the run did NOT cover what its counts imply.

    The hole: a suite whose workers die under contention typically neither
    re-queues their tests nor fails the run. The process exits 0 and reports a
    plausible total, so `.test-evidence.json` records a green for a run that
    silently dropped part of the suite, and every gate downstream believes it.

    The framework cannot derive this — a JUnit report carries a *reported*
    count and has no notion of what was *collected*, and reading a runner's
    summary text would need per-runner knowledge prawduct deliberately does not
    hold. So the record carries the observation (`--degraded "<reason>"`) and
    the coordinator, which can see the box, supplies it; the gates then read a
    degraded record as stale rather than as a pass.
    """

    REASON = "two workers died under three concurrent suites; ~40% never reported"

    def _repo(self, tmp_path, body: str = "def test_ok():\n    assert True\n") -> Path:
        repo = tmp_path / "dg"
        repo.mkdir()
        (repo / ".prawduct").mkdir()
        (repo / "test_sample.py").write_text(body)
        _git(repo, "init", "-b", "main")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "c1")
        _make_session_start(repo / ".prawduct", offset_seconds=-120)
        return repo

    def _record(self, repo: Path) -> dict:
        return json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())

    def test_an_ordinary_record_is_untouched_and_stays_current(self, tmp_path):
        """The regression that matters. This field sits on the path every
        governed repo's Stop hook runs, and the overwhelming majority of records
        will never carry it — so the ordinary shape must be byte-for-byte what
        it was.

        `not in` rather than a falsy check, deliberately: a record writing
        `"degraded": false` would pass a truthiness assertion while changing the
        shape every pre-existing reader sees.
        """
        repo = self._repo(tmp_path)
        assert _record_green(repo).returncode == 0
        assert "degraded" not in self._record(repo)
        assert _run_in(repo, "test-status").returncode == 0

    def test_a_degraded_record_does_not_satisfy_the_freshness_gate(self, tmp_path):
        """The whole point. This record is session-fresh, has zero failures and
        a real `evidence_tree` — every existing reason to call it current holds.
        Only the flag makes it stale, so the assertion cannot be satisfied by
        any of the other clauses.
        """
        repo = self._repo(tmp_path)
        res = _record_green(repo, "--degraded", self.REASON)
        assert res.returncode == 0, res.stderr
        record = self._record(repo)
        assert record["degraded"] == self.REASON
        assert record["failed"] == 0 and record["passed"] == 1
        status = _run_in(repo, "test-status")
        assert status.returncode == 1, status.stdout
        # The reason reaches the builder — a bare "stale" would send them
        # looking for a timestamp problem that isn't there.
        assert "degraded" in status.stdout and self.REASON in status.stdout

    def test_the_summary_line_announces_the_degradation(self, tmp_path):
        """The counts print identically whether or not the run covered the
        suite, which is the surface the flag exists to correct. A record whose
        output is typographically indistinguishable from a clean one is how a
        stale figure passed as a measurement once already (the `--no-rerun`
        provenance marker exists for the same reason).
        """
        repo = self._repo(tmp_path)
        res = _record_green(repo, "--degraded", self.REASON)
        assert "DEGRADED" in res.stdout and self.REASON in res.stdout
        # And the remedy, because a builder who reads this needs to know the
        # gates will now refuse the record.
        assert "stale" in res.stdout

    @pytest.mark.parametrize(
        "argv, case",
        [
            (["--degraded"], "no reason at all"),
            (["--degraded", ""], "an empty reason"),
            (["--degraded", "   "], "a whitespace-only reason"),
            (["--degraded", "--from-junit", "r.xml"],
             "the next flag swallowed as the reason"),
        ],
    )
    def test_degraded_without_a_reason_is_refused(self, tmp_path, argv, case):
        """The reason IS the flag: presence means degraded, so a blank one
        would be a record that says the run did not cover what it claims and
        cannot say how — no more honest than the green it replaces.

        The last case is why the check is not merely `if not reason`, and it
        has to name a flag parsed AFTER this one to test anything: `--no-rerun`
        is stripped from the argv before the reason is read, so it lands in the
        empty-reason branch and proves nothing about the flag-shaped guard.
        `--from-junit` is still there — without the guard it becomes the stated
        cause of the degradation while its own report path falls through to the
        runner as a stray argument.
        """
        repo = self._repo(tmp_path)
        assert _record_green(repo).returncode == 0
        before = self._record(repo)
        res = _run_in(repo, "test-evidence", "record", *argv)
        assert res.returncode == 2, f"{case} was accepted: {res.stdout}"
        assert "--degraded requires a reason" in res.stderr
        # Refused means nothing was written — a partial record here would be
        # worse than either outcome it sits between.
        assert self._record(repo) == before

    def test_a_repeated_flag_is_refused_rather_than_reaching_the_runner(self, tmp_path):
        """Only the first `--degraded` is parsed, so a second would survive into
        the extra-args slot and be handed to the test runner — where it dies as
        an unrecognized option, and the operator reads a runner usage error for
        a prawduct flag they typed twice. Refused here, in prawduct's own words.
        """
        repo = self._repo(tmp_path)
        res = _run_in(
            repo, "test-evidence", "record",
            "--degraded", "a worker died", "--degraded", "and a shard timed out",
        )
        assert res.returncode == 2, res.stdout
        assert "--degraded may be given once" in res.stderr

    def test_a_restamp_cannot_launder_a_degraded_record(self, tmp_path):
        """`--no-rerun` reuses the prior run's COUNTS, so it inherits whatever
        those counts failed to cover. If the flag dropped here, one command
        that runs nothing would turn a degraded record into a clean-looking
        one — a laundry, and the cheapest possible way around the gate.
        """
        repo = self._repo(tmp_path)
        assert _record_green(repo, "--degraded", self.REASON).returncode == 0
        res = _run_in(repo, "test-evidence", "record", "--no-rerun")
        assert res.returncode == 0, res.stderr
        assert self._record(repo)["degraded"] == self.REASON
        assert _run_in(repo, "test-status").returncode == 1

    def test_a_real_run_clears_the_flag(self, tmp_path):
        """The escape has to exist, or the field is a trap: a repo that once
        recorded a degraded run would be permanently stale, and the only way
        out would be hand-editing the record the gates trust.
        """
        repo = self._repo(tmp_path)
        assert _record_green(repo, "--degraded", self.REASON).returncode == 0
        assert _record_green(repo).returncode == 0
        assert "degraded" not in self._record(repo)
        assert _run_in(repo, "test-status").returncode == 0

    def test_the_flag_annotates_a_source_rather_than_being_one(self, tmp_path):
        """Contention is observed on whatever on-ramp the run used, so the flag
        composes with each rather than joining the mutually-exclusive count
        sources. `--from-counts` is the sharpest case: it consumes every
        remaining token after its own flag, so a `--degraded` parsed after it
        would be swallowed into the counts and rejected as a malformed pair.
        """
        repo = self._repo(tmp_path)
        res = _run_in(
            repo, "test-evidence", "record", "--degraded", self.REASON,
            "--from-counts", "passed=5", "failed=0",
        )
        assert res.returncode == 0, res.stderr
        record = self._record(repo)
        assert record["passed"] == 5 and record["degraded"] == self.REASON



class TestTreeValidatedFreshness:
    """spike-tree-validated-test-evidence.md §9 — the build gate for the
    additive tree-validity clause. Each case seeds a real `record` (which
    captures `evidence_tree`), backdates the record's timestamp so it PREDATES
    the session (timestamp alone now reads stale), then asserts the tree clause
    decides correctly: an unchanged judgeable tree reads `current` across the
    session boundary; ANY judgeable change reads `stale`. Proves the disjunction
    only ever relaxes stale->current — structurally incapable of the false-stale
    that retired the fingerprint and git_sha mechanisms.
    """

    def _seed(self, tmp_path, name: str) -> Path:
        repo = tmp_path / name
        repo.mkdir()
        (repo / ".prawduct").mkdir()
        (repo / "src").mkdir()
        # A judgeable src file to mutate in the "stale" cases; the suite itself
        # is trivial and self-contained so the seed `record` never depends on
        # import paths.
        (repo / "src" / "app.py").write_text("def add(a, b):\n    return a + b\n")
        (repo / "test_app.py").write_text("def test_ok():\n    assert True\n")
        _git(repo, "init", "-b", "main")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "c1")
        _make_session_start(repo / ".prawduct", offset_seconds=-60)
        assert _record_green(repo).returncode == 0, "seed record"
        ev_path = repo / ".prawduct" / ".test-evidence.json"
        ev = json.loads(ev_path.read_text())
        # End-to-end: a real run captures evidence_tree AND the F4a overlay's
        # existing.update() preserves it.
        assert isinstance(ev.get("evidence_tree"), str) and ev["evidence_tree"], \
            "a real run must persist evidence_tree through the F4a overlay"
        ev["timestamp"] = "2000-01-01T00:00:00Z"  # predate the session
        ev_path.write_text(json.dumps(ev))
        return repo

    # --- relax-only: an unchanged judgeable tree stays current across sessions ---

    def test_restart_no_change_is_current(self, tmp_path):
        repo = self._seed(tmp_path, "restart")
        assert _run_in(repo, "test-status").returncode == 0, \
            "unchanged tree must read current despite predating the session"

    def test_metadata_edit_is_current(self, tmp_path):
        """Bookkeeping churn is still free.

        This used to write `.prawduct/project-state.yaml`, which COV-4H7N moved
        into `TEST_COUPLED_STATE` — a non-hermetic test reads that one, so it
        now correctly re-stales (pinned in `test_suite_coupled_state_edit_is_stale`
        below). The property this case is named for is unchanged and is now
        asserted on a file that really is inert to the suite.
        """
        repo = self._seed(tmp_path, "meta")
        (repo / ".prawduct" / "backlog.md").write_text("# Backlog\n\n## Open\n")
        assert _run_in(repo, "test-status").returncode == 0, \
            "ordinary .prawduct/ bookkeeping is not judgeable — must stay current"

    def test_suite_coupled_state_edit_is_stale(self, tmp_path):
        """COV-4H7N — the tree clause asks the SUITE's question, not the
        reviewer's. `tests/test_norm_probes.py::TestSilentAgainstThisRepo` reads
        the live `project-state.yaml`, so a run recorded before an edit to it
        does not vouch for the tree after it. PR #125 is the live case: that
        edit read `current` and broke develop."""
        repo = self._seed(tmp_path, "coupled")
        (repo / ".prawduct" / "project-state.yaml").write_text("coverage_required: false\n")
        assert _run_in(repo, "test-status").returncode == 1, \
            "a non-hermetic test reads project-state.yaml — editing it must re-stale"

    def test_non_protected_md_edit_is_current(self, tmp_path):
        repo = self._seed(tmp_path, "doc")
        (repo / "README.md").write_text("# notes\nchanged\n")
        assert _run_in(repo, "test-status").returncode == 0, \
            "a non-protected .md is not judgeable — must stay current"

    def test_untracked_scratch_note_is_current(self, tmp_path):
        repo = self._seed(tmp_path, "bug")
        (repo / "scratch").mkdir()
        (repo / "scratch" / "note.md").write_text("# scratch note\n")
        assert _run_in(repo, "test-status").returncode == 0, \
            "an untracked .md note is not judgeable — must stay current"

    def test_verbatim_commit_is_current(self, tmp_path):
        # Committing the already-recorded state must not invalidate: the tree's
        # judgeable content is unchanged (only the record's own metadata moved).
        repo = self._seed(tmp_path, "commit")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "commit recorded state verbatim")
        assert _run_in(repo, "test-status").returncode == 0, \
            "a verbatim commit preserves the judgeable tree — must stay current"

    # --- correctly stale: any judgeable change re-stales ---

    def test_src_edit_is_stale(self, tmp_path):
        repo = self._seed(tmp_path, "src")
        (repo / "src" / "app.py").write_text("def add(a, b):\n    return a + b + 1\n")
        assert _run_in(repo, "test-status").returncode == 1, \
            "a src edit is judgeable — must read stale"

    def test_test_edit_is_stale(self, tmp_path):
        repo = self._seed(tmp_path, "tst")
        (repo / "test_app.py").write_text("def test_ok():\n    assert 1 == 1\n")
        assert _run_in(repo, "test-status").returncode == 1, \
            "a test edit is judgeable — must read stale"

    def test_untracked_test_file_is_stale(self, tmp_path):
        repo = self._seed(tmp_path, "newtest")
        (repo / "test_extra.py").write_text("def test_x():\n    assert True\n")
        assert _run_in(repo, "test-status").returncode == 1, \
            "an untracked test file is judgeable — must read stale"

    def test_lockfile_edit_is_stale(self, tmp_path):
        repo = self._seed(tmp_path, "lock")
        (repo / "uv.lock").write_text("# dependency footprint changed\n")
        assert _run_in(repo, "test-status").returncode == 1, \
            "a lockfile is judgeable — a recorded dep change must read stale"

    def test_hook_edit_is_stale(self, tmp_path):
        # The vetted judgeability predicate makes bin/prawduct-hook judgeable, so
        # editing it invalidates — closing the inverse false-fresh the old
        # metadata-filter patch introduced by skipping the hook itself.
        repo = self._seed(tmp_path, "hook")
        (repo / "bin").mkdir()
        (repo / "bin" / "prawduct-hook").write_text("#!/usr/bin/env python3\n")
        assert _run_in(repo, "test-status").returncode == 1, \
            "the hook is judgeable — editing it must read stale"

    # --- from-counts stays timestamp-only (captures no tree) ---

    def test_from_counts_captures_no_tree_and_stays_stale_when_backdated(self, tmp_path):
        # --from-counts is the untied on-ramp: it captures no evidence_tree, so a
        # backdated count record reads stale (timestamp-only), preserving the
        # pre-clause contract even though the working tree is unchanged.
        repo = tmp_path / "counts"
        repo.mkdir()
        (repo / ".prawduct").mkdir()
        (repo / "test_ok.py").write_text("def test_ok():\n    assert True\n")
        _git(repo, "init", "-b", "main")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "c1")
        _make_session_start(repo / ".prawduct", offset_seconds=-60)
        assert _run_in(repo, "test-evidence", "record", "--from-counts",
                       "passed=1", "failed=0").returncode == 0
        ev_path = repo / ".prawduct" / ".test-evidence.json"
        ev = json.loads(ev_path.read_text())
        assert "evidence_tree" not in ev, "--from-counts must not capture a tree"
        ev["timestamp"] = "2000-01-01T00:00:00Z"
        ev_path.write_text(json.dumps(ev))
        assert _run_in(repo, "test-status").returncode == 1, \
            "backdated --from-counts is stale (timestamp-only; no tree clause)"


class TestEditDuringTheRun:
    """A record vouches only for a tree its run held still on.

    The tree used to be captured after the suite finished, so a judgeable file
    edited while the suite ran landed in `evidence_tree` and matched the working
    tree exactly — later sessions, and other worktrees through the shared run
    index, would reuse the run for an edit it may never have loaded. Now a run
    whose judgeable tree moved before it ended records no tree: it stays current
    for this session (the timestamp clause, unchanged) and vouches for nothing
    after it. It is never marked `degraded` — that field is a coordinator's
    assertion and is never derived. The suites below make their writes
    themselves, mid-run, which is the only way to make the timing deterministic."""

    def _repo(self, tmp_path, test_body: str, *, git: bool = True) -> Path:
        repo = tmp_path / "r"
        repo.mkdir()
        (repo / ".prawduct").mkdir()
        (repo / "src").mkdir()
        (repo / "src" / "app.py").write_text("def add(a, b):\n    return a + b\n")
        (repo / "test_app.py").write_text(test_body)
        if git:
            _git(repo, "init", "-b", "main")
            _git(repo, "add", "-A")
            _git(repo, "commit", "-m", "c1")
        _make_session_start(repo / ".prawduct", offset_seconds=-60)
        return repo

    @staticmethod
    def _suite_writing(relpath: str, text: str) -> str:
        return (
            "from pathlib import Path\n\n"
            "def test_writes_mid_run():\n"
            f"    target = Path(__file__).parent / {relpath!r}\n"
            f"    target.write_text((target.read_text() if target.exists() else '') + {text!r})\n"
        )

    @staticmethod
    def _evidence(repo) -> dict:
        return json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())

    @staticmethod
    def _as_if_a_later_session(repo) -> None:
        path = repo / ".prawduct" / ".test-evidence.json"
        ev = json.loads(path.read_text())
        ev["timestamp"] = "2000-01-01T00:00:00Z"
        path.write_text(json.dumps(ev))

    @_REAL_PYTEST_RUN
    def test_an_edit_made_during_the_run_is_vouched_for_by_no_tree(self, tmp_path):
        repo = self._repo(tmp_path, self._suite_writing("src/app.py", "\n# edited mid-run\n"))

        res = _run_in(repo, "test-evidence", "record")

        ev = self._evidence(repo)
        assert res.returncode == 0 and ev["passed"] == 1, "precondition: the run passed"
        assert "evidence_tree" not in ev
        assert "degraded" not in ev, "degraded is asserted by a coordinator, never derived"
        assert "held still" in res.stderr, "the operator is told why the stamp is missing"
        assert "Run it again once edits stop" in res.stderr, (
            "the tree moved, so a re-run is the remedy that works"
        )
        assert _run_in(repo, "test-status").returncode == 0, "still current this session"
        self._as_if_a_later_session(repo)
        assert _run_in(repo, "test-status").returncode == 1, (
            "a later session must not reuse the run for an edit it may never have loaded"
        )

    @_REAL_PYTEST_RUN
    def test_a_quiet_run_keeps_its_tree(self, tmp_path):
        """The control, and the relax-only direction held: nothing about a run
        that changed nothing judgeable reads differently than before."""
        repo = self._repo(tmp_path, "def test_ok():\n    assert True\n")

        res = _run_in(repo, "test-evidence", "record")

        assert res.returncode == 0, res.stderr
        assert self._evidence(repo).get("evidence_tree")
        self._as_if_a_later_session(repo)
        assert _run_in(repo, "test-status").returncode == 0

    @_REAL_PYTEST_RUN
    def test_a_suite_writing_a_non_judgeable_file_keeps_its_tree(self, tmp_path):
        """The run's own untracked output reaches the comparison here (neither the
        fixture's environment nor a .gitignore hides it) and, being a path no
        review judges, does not cost the stamp."""
        repo = self._repo(tmp_path, self._suite_writing("run-notes.md", "a report\n"))

        _run_in(repo, "test-evidence", "record")

        assert (repo / "run-notes.md").exists(), "precondition: the write reached the tree"
        assert self._evidence(repo).get("evidence_tree")

    @_REAL_PYTEST_RUN
    def test_a_suite_writing_a_judgeable_file_withholds_the_tree(self, tmp_path):
        """A new judgeable file mid-run (a first snapshot, say) is a tree the run
        did not start on. The cost is one run that vouches only for its session;
        the next run starts with the file present and stamps normally."""
        repo = self._repo(
            tmp_path,
            "from pathlib import Path\n\n"
            "def test_writes_a_snapshot():\n"
            "    (Path(__file__).parent / 'snapshot.json').write_text('{}')\n",
        )

        _run_in(repo, "test-evidence", "record")
        assert "evidence_tree" not in self._evidence(repo)

        _run_in(repo, "test-evidence", "record")
        assert self._evidence(repo).get("evidence_tree"), "same bytes rewritten: the tree held"

    @_REAL_PYTEST_RUN
    def test_no_tree_when_the_tree_cannot_be_captured(self, tmp_path):
        """A failed capture before the run must not fall back to stamping whatever
        the end of the run looked like — that is the original defect by another
        door. The suite makes the repo itself, so only the pre-run capture fails
        and an end-of-run capture WOULD succeed: the one input where the two
        behaviours differ."""
        repo = self._repo(
            tmp_path,
            "import subprocess\nfrom pathlib import Path\n\n"
            "def test_makes_the_repo_mid_run():\n"
            "    here = str(Path(__file__).parent)\n"
            "    for argv in (['init', '-q', '-b', 'main'], ['add', '-A'],\n"
            "                 ['-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'c']):\n"
            "        subprocess.run(['git', *argv], cwd=here, check=True)\n",
            git=False,
        )

        res = _run_in(repo, "test-evidence", "record")

        assert self._evidence(repo)["passed"] == 1, res.stderr
        assert (repo / ".git").is_dir(), "precondition: an end-of-run capture could succeed"
        assert "evidence_tree" not in self._evidence(repo)
        # The capture's own reason is carried, and no re-run is advised: a
        # capture that failed fails the same way next time.
        assert "could not be captured before the run: " in res.stderr
        assert "unknown reason" not in res.stderr
        assert "Run it again" not in res.stderr


class TestTestStatusNamesWhichClauseAnswered:
    """`test-status` says which disjunct bought the exit 0, and they differ.

    Session-freshness asks WHEN the recorded run happened and never consults
    the tree, so it is satisfied by evidence from a tree the run could not have
    met. Tree-validity asks WHICH TREE the run covered. Both are sufficient to
    skip the re-run, so the exit code is the same for each — which is exactly
    why a bare `current:` was a problem: three governing skill files told their
    readers exit 0 meant the evidence covered the current tree, and on the
    session-fresh path it never did.

    These pin the disclosure, not a new gate. Every case asserts the exit code
    is UNCHANGED alongside the label, because a regression that started
    refusing session-fresh evidence would satisfy a label-only assertion while
    reversing the trade this command exists to make.
    """

    def _seed(self, tmp_path, name: str, *, backdate: bool) -> Path:
        """Recorded green evidence, with the timestamp on either side of the marker.

        `backdate=False` leaves the record session-fresh, so clause 1 answers.
        `backdate=True` predates it, so only clause 2 can.
        """
        repo = tmp_path / name
        repo.mkdir()
        (repo / ".prawduct").mkdir()
        (repo / "src").mkdir()
        (repo / "src" / "app.py").write_text("def add(a, b):\n    return a + b\n")
        (repo / "test_app.py").write_text("def test_ok():\n    assert True\n")
        _git(repo, "init", "-b", "main")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "c1")
        _make_session_start(repo / ".prawduct", offset_seconds=-60)
        assert _record_green(repo).returncode == 0, "seed record"
        if backdate:
            ev_path = repo / ".prawduct" / ".test-evidence.json"
            ev = json.loads(ev_path.read_text())
            ev["timestamp"] = "2000-01-01T00:00:00Z"
            ev_path.write_text(json.dumps(ev))
        return repo

    def test_session_fresh_evidence_on_a_moved_tree_says_it_is_not_tree_vouched(self, tmp_path):
        """The reported defect's own repro: record, advance the tree, ask.

        The judgeable edit means the recorded run demonstrably did not cover
        this tree. Exit 0 is correct and deliberate (trust-the-cycle), and the
        line must not let a reader conclude the tree was checked and agreed.
        """
        from lib import gates  # noqa: PLC0415 — in-process import, mirrors other lib unit tests

        repo = self._seed(tmp_path, "sessionfresh", backdate=False)
        (repo / "src" / "app.py").write_text("def add(a, b):\n    return a + b + 1\n")
        result = _run_in(repo, "test-status")
        assert result.returncode == 0, \
            "session-fresh evidence still skips the re-run — the trade is unchanged"
        assert gates.CURRENT_SESSION_LABEL in result.stdout, \
            "a session-fresh answer must not read as tree coverage"

    def test_tree_valid_evidence_is_labelled_as_such(self, tmp_path):
        from lib import gates  # noqa: PLC0415 — in-process import, mirrors other lib unit tests

        repo = self._seed(tmp_path, "treevalid", backdate=True)
        result = _run_in(repo, "test-status")
        assert result.returncode == 0, "an unchanged judgeable tree is current"
        assert gates.CURRENT_TREE_LABEL in result.stdout
        assert gates.CURRENT_SESSION_LABEL not in result.stdout, \
            "the stronger guarantee must not carry the weaker one's caveat"

    def test_evidence_that_is_both_fresh_and_tree_identical_takes_the_tree_label(self, tmp_path):
        """The under-claim guard, and the reason the tree clause is asked FIRST.

        Session-freshness alone would answer this case, and answering it that
        way is what the earlier shape did: it returned before `evidence_tree`
        was read, so a record that DID meet this exact tree still printed the
        weaker label. A caller reading that under-claim re-runs the suite the
        disjunction exists to avoid — which is the expensive direction, so the
        cheap tree check is paid unconditionally to buy the stronger answer.

        Goes red if the tree clause is moved back behind the session return.
        """
        from lib import gates  # noqa: PLC0415 — in-process import, mirrors other lib unit tests

        repo = self._seed(tmp_path, "bothclauses", backdate=False)
        result = _run_in(repo, "test-status")
        assert result.returncode == 0
        assert gates.CURRENT_TREE_LABEL in result.stdout, \
            "fresh AND tree-identical is tree-valid; saying only session-fresh under-claims"

    def test_a_session_fresh_record_with_no_tree_still_reads_current(self, tmp_path):
        """--from-counts records no tree, so the clause cannot be asked at all.

        The tree check now runs on the session path, which must not turn an
        un-askable question into a refusal: this record is session-fresh and
        has no `evidence_tree`, and it stays current on clause 1 alone. Goes
        red if the unconditional tree check is made a REQUIREMENT rather than
        an opportunity.
        """
        from lib import gates  # noqa: PLC0415 — in-process import, mirrors other lib unit tests

        repo = tmp_path / "notree"
        repo.mkdir()
        (repo / ".prawduct").mkdir()
        (repo / "test_ok.py").write_text("def test_ok():\n    assert True\n")
        _git(repo, "init", "-b", "main")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "c1")
        _make_session_start(repo / ".prawduct", offset_seconds=-60)
        assert _run_in(repo, "test-evidence", "record", "--from-counts",
                       "passed=1", "failed=0").returncode == 0
        result = _run_in(repo, "test-status")
        assert result.returncode == 0, "session-freshness alone still vouches"
        assert gates.CURRENT_SESSION_LABEL in result.stdout

    def test_the_stale_line_is_untouched(self, tmp_path):
        """The label rides only the exit-0 paths.

        A `stale:` line that grew a parenthetical would break every reader
        matching the prefix, and there is no clause to name — nothing answered.
        """
        repo = self._seed(tmp_path, "stale", backdate=True)
        (repo / "src" / "app.py").write_text("def add(a, b):\n    return a + b + 1\n")
        result = _run_in(repo, "test-status")
        assert result.returncode == 1
        assert result.stdout.startswith("stale: "), \
            "the stale verdict keeps its bare prefix"
        assert "evidence predates session" in result.stdout, \
            "and its reason text is unchanged"

    def test_tests_are_current_returns_the_clause_for_each_disjunct(self, tmp_path):
        """The field itself, one case per value.

        Asserted structurally rather than by matching `reason`, which is prose
        a wording pass may rewrite. `none` is pinned on the same footing as the
        two positive answers: a caller that labels on `clause == "tree"` is
        deciding what a False verdict prints too.
        """
        from lib import gates  # noqa: PLC0415 — in-process import, mirrors other lib unit tests

        # "session" needs BOTH a fresh timestamp and a tree the run did not
        # meet — on an unchanged tree the stronger clause answers first, which
        # is the under-claim guard two tests above.
        fresh = self._seed(tmp_path, "clause_session", backdate=False)
        (fresh / "src" / "app.py").write_text("def add(a, b):\n    return a + b + 1\n")
        assert gates.tests_are_current(fresh)[2] == "session"

        tree = self._seed(tmp_path, "clause_tree", backdate=True)
        assert gates.tests_are_current(tree)[2] == "tree"

        (tree / "src" / "app.py").write_text("def add(a, b):\n    return a + b + 1\n")
        is_current, _reason, clause = gates.tests_are_current(tree)
        assert (is_current, clause) == (False, "none")


class TestUnanchoredFreshnessFailsClosed:
    """STH-6D4Q — with no `.session-start`, the tree clause is the ONLY clause.

    The no-marker path used to return `current` unconditionally: a schema
    check, `failed == 0`, and the presence of a timestamp bought arbitrarily
    old evidence a pass, with no tree check anywhere on that branch. It was
    survivable only while the old boundary reset accidentally re-anchored an
    unanchored worktree through `resume`; that repair is gone by design, so
    the path is reachable indefinitely. An absent anchor now degrades the way
    the plan committed to — closed — and the tree clause supplies the answer
    a missing clock cannot.
    """

    def _seed(self, tmp_path, name: str, *, from_counts: bool = False) -> Path:
        """A repo with recorded, backdated, passing evidence and NO marker."""
        repo = tmp_path / name
        repo.mkdir()
        (repo / ".prawduct").mkdir()
        (repo / "src").mkdir()
        (repo / "src" / "app.py").write_text("def add(a, b):\n    return a + b\n")
        (repo / "test_app.py").write_text("def test_ok():\n    assert True\n")
        _git(repo, "init", "-b", "main")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "c1")
        # The marker has to exist for `record` to run in a governed shape; it
        # is removed below so the assertions run on the unanchored path.
        _make_session_start(repo / ".prawduct", offset_seconds=-60)
        if from_counts:
            assert _run_in(repo, "test-evidence", "record", "--from-counts",
                           "passed=1", "failed=0").returncode == 0
        else:
            assert _record_green(repo).returncode == 0
        ev_path = repo / ".prawduct" / ".test-evidence.json"
        ev = json.loads(ev_path.read_text())
        ev["timestamp"] = "2000-01-01T00:00:00Z"
        ev_path.write_text(json.dumps(ev))
        (repo / ".prawduct" / ".session-start").unlink()
        return repo

    def test_untied_evidence_with_no_marker_reads_stale(self, tmp_path):
        """The regression: `--from-counts` carries no `evidence_tree`, so with
        no marker there is nothing left that can vouch for it. Old code said
        `current` on a record timestamped in the year 2000."""
        repo = self._seed(tmp_path, "untied", from_counts=True)
        assert "evidence_tree" not in json.loads(
            (repo / ".prawduct" / ".test-evidence.json").read_text()
        )
        result = _run_in(repo, "test-status")
        assert result.returncode == 1, \
            "no marker and no tree — nothing can vouch, must read stale"
        assert "no session marker" in (result.stdout + result.stderr)

    def test_unchanged_tree_with_no_marker_still_reads_current(self, tmp_path):
        """The clause is hoisted, not tightened into a blanket refusal: an
        unanchored worktree whose judgeable tree is byte-identical to the
        recorded run's is still current. This is what keeps the change from
        forcing a re-run on every ungoverned checkout."""
        repo = self._seed(tmp_path, "unchanged")
        assert _run_in(repo, "test-status").returncode == 0, \
            "no marker but an unchanged judgeable tree — the tree vouches"

    def test_judgeable_change_with_no_marker_reads_stale(self, tmp_path):
        repo = self._seed(tmp_path, "changed")
        (repo / "src" / "app.py").write_text("def add(a, b):\n    return a + b + 1\n")
        assert _run_in(repo, "test-status").returncode == 1, \
            "no marker and a judgeable edit — must read stale"

    def test_non_judgeable_change_with_no_marker_stays_current(self, tmp_path):
        """The unanchored path uses the SAME judgeability predicate as the
        anchored one — a doc edit is not a reason to re-run either way."""
        repo = self._seed(tmp_path, "docedit")
        (repo / "README.md").write_text("# notes\nchanged\n")
        assert _run_in(repo, "test-status").returncode == 0, \
            "a non-protected .md is not judgeable on the unanchored path either"

    def test_a_marker_still_makes_session_freshness_sufficient(self, tmp_path):
        """Clause 1 is untouched: with a marker, session-fresh evidence passes
        without the tree ever being consulted."""
        repo = self._seed(tmp_path, "anchored")
        _make_session_start(repo / ".prawduct", offset_seconds=-60)
        ev_path = repo / ".prawduct" / ".test-evidence.json"
        ev = json.loads(ev_path.read_text())
        ev["timestamp"] = suite_stamp()
        ev["evidence_tree"] = "0" * 40  # a tree that cannot possibly validate
        ev_path.write_text(json.dumps(ev))
        assert _run_in(repo, "test-status").returncode == 0, \
            "session-fresh evidence passes on clause 1 alone"


class TestTreeValidHelperFailsToStale:
    """The tree-validity clause must FAIL TOWARD STALE on any git error: a
    capture or diff failure can only leave evidence stale, never flip it fresh
    (the false-fresh a gate must never produce). Unit-level with monkeypatch —
    these fail-safe branches are impractical to trigger through a real repo.
    """

    def _gates(self):
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from lib import gates  # noqa: PLC0415 — in-process import, mirrors other lib unit tests
        return gates

    def test_capture_failure_reads_not_valid(self, monkeypatch):
        gates = self._gates()
        monkeypatch.setattr(
            gates.evidence, "capture_tree",
            lambda project_dir: {"status": "error", "reason": "git exploded"},
        )
        ok, reason = gates._test_evidence_tree_valid(ROOT, "deadbeefdeadbeef")
        assert ok is False and "capture" in reason.lower()

    def test_tree_diff_unavailable_reads_not_valid(self, monkeypatch):
        gates = self._gates()
        # capture succeeds but returns a DIFFERENT tree, so the diff path is
        # reached; tree_diff then returns None (missing object / git failure).
        monkeypatch.setattr(
            gates.evidence, "capture_tree",
            lambda project_dir: {"status": "ok", "tree": "1111111111111111"},
        )
        monkeypatch.setattr(
            gates.evidence, "tree_diff",
            lambda project_dir, a, b: None,
        )
        ok, reason = gates._test_evidence_tree_valid(ROOT, "2222222222222222")
        assert ok is False and "diff" in reason.lower()


class TestSuiteCoupledPrefixesDeclaration:
    """The repo declaration the freshness gate reads, and the wiring that reads it.

    Both halves are pinned because neither was, and their absence reopened the
    class this work exists to close: with the roots moved out of the predicate's
    default and into `project-state.yaml`, deleting the declaration — or reverting
    the gate to the bare `suite_coupled_files(changed)` — left the whole suite
    green while `test-status` reported `current` over a red tree. Literal-argument
    tests could not see it, because production had stopped taking the literal.
    """

    def _core(self):
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from lib import core  # noqa: PLC0415 — mirrors the other lib unit tests
        return core

    def _state(self, tmp_path: Path, body: str) -> Path:
        prawduct = tmp_path / ".prawduct"
        prawduct.mkdir(parents=True, exist_ok=True)
        (prawduct / "project-state.yaml").write_text(body, encoding="utf-8")
        return prawduct

    def test_a_declared_block_is_read(self, tmp_path):
        core = self._core()
        prawduct = self._state(tmp_path, "suite_coupled_prefixes:\n  - documentation/\n  - plugin/\n")
        assert core.suite_coupled_prefixes(prawduct) == ("documentation/", "plugin/")

    def test_quotes_are_stripped(self, tmp_path):
        core = self._core()
        prawduct = self._state(tmp_path, "suite_coupled_prefixes:\n  - 'documentation/'\n")
        assert core.suite_coupled_prefixes(prawduct) == ("documentation/",)

    def test_absent_key_missing_file_and_empty_list_all_read_as_none(self, tmp_path):
        """Three different ways to say nothing, one answer — and it must be the
        pre-declaration behaviour, so a typo can only fail toward running the
        freshness check as it always did, never toward a false-fresh verdict."""
        core = self._core()
        assert core.suite_coupled_prefixes(self._state(tmp_path / "a", "other_key: 1\n")) == ()
        assert core.suite_coupled_prefixes(tmp_path / "nonexistent") == ()
        assert core.suite_coupled_prefixes(
            self._state(tmp_path / "c", "suite_coupled_prefixes: []\n")
        ) == ()

    @pytest.mark.parametrize(
        "body",
        [
            "suite_coupled_prefixes:\n  - documentation/\n    plugin/\n",  # wrapped continuation
            "suite_coupled_prefixes:\n  - documentation/\n  plugin/\n",  # mis-indented root
            "suite_coupled_prefixes: [documentation/, plugin/]\n",  # flow style
            "suite_coupled_prefixes:\n  - documentation/\n  -\n",  # bare dash
        ],
    )
    def test_a_declaration_it_cannot_read_whole_couples_everything(self, tmp_path, body):
        """#780: a partial list dropped a root, so a change under it read as not
        suite-coupled and day-old evidence read `current` over a red tree. A
        declaration the reader cannot read whole must fail toward a suite run."""
        core = self._core()
        from lib import coverage_algebra as ca  # noqa: PLC0415

        declared = core.suite_coupled_prefixes(self._state(tmp_path, body))
        assert declared == ("",)
        assert ca.affects_test_outcome("plugin/anything.md", declared) is True
        # control: the same root, declared readably, couples only itself
        readable = core.suite_coupled_prefixes(
            self._state(tmp_path / "ok", "suite_coupled_prefixes:\n  - documentation/\n")
        )
        assert ca.affects_test_outcome("plugin/anything.md", readable) is False

    def test_this_repo_declares_the_roots_its_guards_sweep(self):
        """The declaration is live state, not an example. Deleting it is what
        the blocking finding described, and this is what notices."""
        core = self._core()
        # ROOT is the plugin directory; the declaration lives in the repo's own
        # `.prawduct/`, one level up.
        repo_root = Path(__file__).resolve().parents[1]
        declared = core.suite_coupled_prefixes(repo_root / ".prawduct")
        assert "documentation/" in declared, declared
        assert "plugin/" in declared, declared

    def test_the_freshness_gate_actually_reads_the_declaration(self, tmp_path, monkeypatch):
        """The wiring, end to end through `_test_evidence_tree_valid`.

        The same doc diff must read NOT-valid for a repo that declares the root
        and valid for one that does not — which is the assertion that fails if
        `gates.py` ever goes back to calling `suite_coupled_files(changed)` bare.
        """
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from lib import gates  # noqa: PLC0415

        monkeypatch.setattr(
            gates.evidence, "capture_tree",
            lambda project_dir: {"status": "ok", "tree": "1111111111111111"},
        )
        monkeypatch.setattr(
            gates.evidence, "tree_diff",
            lambda project_dir, a, b: ["documentation/issues/712-design.md"],
        )

        declaring = tmp_path / "declaring"
        self._state(declaring, "suite_coupled_prefixes:\n  - documentation/\n")
        ok, reason = gates._test_evidence_tree_valid(declaring, "2222222222222222")
        assert ok is False, reason
        assert "suite-coupled" in reason

        silent = tmp_path / "silent"
        self._state(silent, "other_key: 1\n")
        ok, reason = gates._test_evidence_tree_valid(silent, "2222222222222222")
        assert ok is True, reason


class TestStaticContentPrefixesDeclaration:
    """`static_content_prefixes:` is read the opposite way on failure from
    `suite_coupled_prefixes:`. Being static only lightens what a change costs,
    so a declaration the reader cannot read whole must declare nothing, and say
    it was refused."""

    def _core(self):
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from lib import core  # noqa: PLC0415 — mirrors the other lib unit tests
        return core

    def test_a_declared_block_is_read(self):
        core = self._core()
        status, items = core.static_content_declaration(
            "static_content_prefixes:\n  - design/\n  - 'site/'\n"
        )
        assert (status, items) == (core.YAML_DECLARED, ("design/", "site/"))

    def test_absent_key_missing_file_and_empty_list_declare_nothing(self):
        core = self._core()
        assert core.static_content_declaration("other_key: 1\n")[1] == ()
        assert core.static_content_declaration(None) == (core.YAML_ABSENT, ())
        assert core.static_content_declaration("static_content_prefixes: []\n")[1] == ()

    @pytest.mark.parametrize(
        "body",
        [
            "static_content_prefixes:\n  - design/\n    site/\n",  # wrapped continuation
            "static_content_prefixes:\n  - design/\n  site/\n",  # mis-indented root
            "static_content_prefixes: [design/, site/]\n",  # flow style
            "static_content_prefixes:\n  - design/\n  -\n",  # bare dash
            "static_content_prefixes:\n  - ''\n  - design/\n",  # empty entry
            'static_content_prefixes:\n  - ""\n  - design/\n',  # empty entry
        ],
    )
    def test_a_declaration_it_cannot_read_whole_declares_nothing_and_says_so(self, body):
        """An empty entry is a prefix of every path; it is refused with the rest."""
        core = self._core()
        status, items = core.static_content_declaration(body)
        assert (status, items) == (core.YAML_UNPARSEABLE, ())

    def test_the_coupling_text_reader_matches_the_file_reader(self, tmp_path):
        core = self._core()
        for body in ("suite_coupled_prefixes:\n  - documentation/\n", "suite_coupled_prefixes: [x]\n", "k: 1\n"):
            prawduct = TestSuiteCoupledPrefixesDeclaration._state(self, tmp_path / str(abs(hash(body))), body)
            assert core.suite_coupled_prefixes_from_text(body) == core.suite_coupled_prefixes(prawduct)

    def test_this_repo_declares_no_static_content(self):
        """This repo's suite reads `plugin/` and `documentation/` as data, so
        nothing here may be static. A declaration added later must be argued
        against those couplings, which win any overlap anyway."""
        core = self._core()
        repo_root = Path(__file__).resolve().parents[1]
        text = (repo_root / ".prawduct" / "project-state.yaml").read_text(encoding="utf-8")
        assert core.static_content_declaration(text)[1] == ()

    def _trees(
        self, tmp_path: Path, *, committed: str, working: "str | None" = None,
        on_main: "str | None" = None,
    ):
        """A run's tree T0 and a later committed tree T1 on a feature branch that
        changes only `design/site.css`. ``committed`` is the state file both
        trees carry; ``on_main`` the integration branch's (default: the same);
        ``working``, when given, replaces it in the working tree, uncommitted."""
        repo = tmp_path / "repo"
        (repo / ".prawduct").mkdir(parents=True)
        (repo / ".prawduct" / "project-state.yaml").write_text(on_main if on_main is not None else committed)
        (repo / "design").mkdir()
        (repo / "design" / "site.css").write_text("body { margin: 0 }\n")
        _git(repo, "init", "-b", "main")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "c0 on the integration branch")
        _git(repo, "checkout", "-b", "feat")
        (repo / ".prawduct" / "project-state.yaml").write_text(committed)
        _git(repo, "commit", "-am", "c1", "--allow-empty")
        t0 = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        (repo / "design" / "site.css").write_text("body { margin: 1rem }\n")
        _git(repo, "commit", "-am", "c2")
        t1 = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        if working is not None:
            (repo / ".prawduct" / "project-state.yaml").write_text(working)
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from lib import gates  # noqa: PLC0415
        return gates, repo, t0, t1

    DECLARES = "static_content_prefixes:\n  - design/\n"

    def test_a_declaration_the_run_tree_carries_relaxes_the_comparison(self, tmp_path):
        gates, repo, t0, t1 = self._trees(tmp_path, committed=self.DECLARES)
        met, reason = gates._tree_met(repo, t0, t1)
        assert met is True, reason
        assert "1 declared-static" in reason

    def test_an_uncommitted_declaration_relaxes_nothing(self, tmp_path):
        """Neither compared tree declares `design/`; only the working tree does.
        Read from the working tree, it would vouch a run on T0 for T1 although
        nothing either tree holds says the file cannot change the suite."""
        gates, repo, t0, t1 = self._trees(
            tmp_path, committed="other_key: 1\n", working=self.DECLARES
        )
        met, reason = gates._tree_met(repo, t0, t1)
        assert met is False, reason
        assert "design/site.css" in reason

    def test_a_tree_that_cannot_be_read_declares_nothing(self, tmp_path):
        gates, repo, _t0, _t1 = self._trees(tmp_path, committed=self.DECLARES)
        assert gates.coverage.suite_declarations(repo, "0" * 40).static == ()
        assert gates.coverage.suite_declarations(repo, "HEAD").static == ("design/",), "control"

    def test_a_declaration_only_this_branch_carries_relaxes_nothing(self, tmp_path):
        """A governance change cannot supply its own authority: the branch that
        adds the declaration pays the full path, and says why."""
        gates, repo, t0, t1 = self._trees(
            tmp_path, committed=self.DECLARES, on_main="other_key: 1\n"
        )
        met, reason = gates._tree_met(repo, t0, t1)
        assert met is False, reason
        assert "not yet on the integration branch" in reason

    def test_a_refused_declaration_says_so(self, tmp_path):
        refused = "static_content_prefixes: [design/]\n"
        gates, repo, t0, t1 = self._trees(tmp_path, committed=refused)
        met, reason = gates._tree_met(repo, t0, t1)
        assert met is False, reason
        assert "cannot read" in reason

    def test_an_uncommitted_coupling_removal_relaxes_nothing(self, tmp_path):
        """Both trees couple `design/`; only the working tree has dropped it."""
        coupled = self.DECLARES + "suite_coupled_prefixes:\n  - design/\n"
        gates, repo, t0, t1 = self._trees(tmp_path, committed=coupled, working=self.DECLARES)
        met, reason = gates._tree_met(repo, t0, t1)
        assert met is False, reason

    def test_a_metadata_only_diff_does_not_claim_static_files(self, tmp_path):
        """The success line counts static files only when one changed."""
        gates, repo, t0, _t1 = self._trees(tmp_path, committed=self.DECLARES)
        (repo / ".prawduct" / "backlog.md").write_text("# b\n")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "c3")
        t2 = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        t1 = _git(repo, "rev-parse", "HEAD~1^{tree}").stdout.strip()
        met, reason = gates._tree_met(repo, t1, t2)
        assert met is True, reason
        assert "declared-static" not in reason, reason


class TestTheDeclarationsInForce:
    """`coverage.suite_declarations`, the one owner: which declarations a check
    judges a tree under."""

    def _repo(self, tmp_path: Path, *, branch: str = "master") -> Path:
        repo = tmp_path / "repo"
        (repo / ".prawduct").mkdir(parents=True)
        (repo / "design" / "static").mkdir(parents=True)
        (repo / "documentation").mkdir()
        _git(repo, "init", "-b", branch)
        return repo

    def _commit(self, repo: Path, state: str, msg: str) -> str:
        (repo / ".prawduct" / "project-state.yaml").write_text(state)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", msg, "--allow-empty")
        return _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()

    def _coverage(self):
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from lib import coverage  # noqa: PLC0415
        return coverage

    def test_the_head_tilde_one_fallback_authorises_nothing(self, tmp_path):
        """A `master` trunk with no `main` resolves only the moving fallback, whose
        merge-base is the branch's own previous commit."""
        coverage = self._coverage()
        repo = self._repo(tmp_path)
        self._commit(repo, "static_content_prefixes:\n  - design/\n", "declare")
        self._commit(repo, "static_content_prefixes:\n  - design/\n", "work")
        assert coverage._resolve_base_branch(repo)[0] == coverage.MOVING_FALLBACK_BASE, "fixture"
        declared = coverage.suite_declarations(repo, "HEAD")
        assert declared.static == ()
        assert "no integration branch resolves" in declared.note

    def test_a_branch_may_narrow_an_inherited_prefix(self, tmp_path):
        coverage = self._coverage()
        repo = self._repo(tmp_path, branch="main")
        self._commit(repo, "static_content_prefixes:\n  - design/\n", "base")
        _git(repo, "checkout", "-b", "feat")
        self._commit(repo, "static_content_prefixes:\n  - design/static/\n", "narrow")
        declared = coverage.suite_declarations(repo, "HEAD")
        assert declared.static == ("design/static/",)
        assert declared.note == ""

    def test_a_branch_cannot_widen_one(self, tmp_path):
        coverage = self._coverage()
        repo = self._repo(tmp_path, branch="main")
        self._commit(repo, "static_content_prefixes:\n  - design/static/\n", "base")
        _git(repo, "checkout", "-b", "feat")
        self._commit(repo, "static_content_prefixes:\n  - design/\n", "widen")
        declared = coverage.suite_declarations(repo, "HEAD")
        assert declared.static == ()
        assert declared.pending == ("design/",)

    def test_the_not_in_force_note_bears_only_on_paths_under_a_pending_prefix(self, tmp_path):
        coverage = self._coverage()
        repo = self._repo(tmp_path, branch="main")
        self._commit(repo, "static_content_prefixes:\n  - design/\n", "base")
        _git(repo, "checkout", "-b", "feat")
        self._commit(repo, "static_content_prefixes:\n  - design/\n  - site/\n", "add site")
        declared = coverage.suite_declarations(repo, "HEAD")
        assert declared.static == ("design/",)
        assert declared.note_for(["src/app.py"]) == ""
        assert "site/" in declared.note_for(["site/index.html"])

    def test_an_uncommitted_coupling_removal_keeps_a_prose_change_stale(self, tmp_path):
        """Both trees and the base couple `documentation/`, which holds prose the
        suite reads; only the working tree has dropped it. The changed file is
        not judgeable, so nothing but the coupling union can stale the run."""
        coverage = self._coverage()
        from lib import gates  # noqa: PLC0415

        repo = self._repo(tmp_path, branch="main")
        coupled = "suite_coupled_prefixes:\n  - documentation/\n"
        (repo / "documentation" / "guide.md").write_text("# a\n")
        self._commit(repo, coupled, "base")
        _git(repo, "checkout", "-b", "feat")
        t0 = self._commit(repo, coupled, "run here")
        (repo / "documentation" / "guide.md").write_text("# b\n")
        t1 = self._commit(repo, coupled, "prose change")
        (repo / ".prawduct" / "project-state.yaml").write_text("other_key: 1\n")
        assert coverage.suite_declarations(repo, "HEAD").coupled[:1] == ("documentation/",)
        met, reason = gates._tree_met(repo, t0, t1)
        assert met is False, reason
        assert "documentation/guide.md" in reason


class TestStaticContentDoesNotWithholdAnIngestedRun:
    """The `--from-junit` ingest asks the same freshness question at another
    site: a file the suite reads, newer than the run's start, withholds the tree
    stamp. A declared static file is not one the suite reads."""

    def _repo(self, tmp_path: Path, state: str) -> "tuple[Path, Path]":
        repo = tmp_path / "repo"
        (repo / ".prawduct").mkdir(parents=True)
        (repo / ".prawduct" / "project-state.yaml").write_text(state)
        (repo / "design").mkdir()
        (repo / "design" / "site.css").write_text("body { margin: 0 }\n")
        _git(repo, "init", "-b", "main")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "c1")
        committed = TEST_NOW_EPOCH  # the commit above is dated on the suite clock
        # A run that started well after the commit and every file above.
        report = repo / "junit.xml"
        report.write_text('<testsuite name="s" tests="1" time="10"><testcase name="t"/></testsuite>\n')
        os.utime(report, (committed + 100, committed + 100))
        for path in [repo / ".prawduct" / "project-state.yaml", *(repo / "design").iterdir()]:
            os.utime(path, (committed - 5, committed - 5))
        # An edit after the run's start (report mtime less its duration).
        (repo / "design" / "site.css").write_text("body { margin: 1rem }\n")
        os.utime(repo / "design" / "site.css", (committed + 95, committed + 95))
        return repo, report

    def _ask(self, repo: Path, report: Path):
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from lib import evidence  # noqa: PLC0415

        return evidence.report_predates_tree(repo, [report])

    def test_a_declared_static_edit_does_not_withhold_the_stamp(self, tmp_path):
        repo, report = self._repo(tmp_path, "static_content_prefixes:\n  - design/\n")
        assert self._ask(repo, report) is None

    def test_the_same_edit_undeclared_withholds_it(self, tmp_path):
        repo, report = self._repo(tmp_path, "other_key: 1\n")
        reason = self._ask(repo, report)
        assert reason is not None and "design/site.css" in reason, reason


class TestStaticContentIsNotNamedAsDefeatingTheSuiteMatch:
    """The PR gate's `CAUSE:` line names the uncommitted files that would stop
    a suite run in this tree from meeting HEAD. That is the freshness question,
    so it must agree with the freshness check: an uncommitted static file is not
    one of them, while the Stop gate's review-side list still names it."""

    def _explain(self, tmp_path: Path, state: str, target: str) -> dict:
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from lib import coverage  # noqa: PLC0415

        repo = tmp_path / f"{target}-{abs(hash(state))}"
        (repo / ".prawduct").mkdir(parents=True)
        (repo / ".prawduct" / "project-state.yaml").write_text(state)
        (repo / "design").mkdir()
        (repo / "design" / "site.css").write_text("body { margin: 0 }\n")
        _git(repo, "init", "-b", "main")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "c1")
        (repo / "design" / "site.css").write_text("body { margin: 1rem }\n")
        tree = "a" * 40
        return coverage.explain_uncovered(
            repo, [], tree, tree, tree, lambda a, b: [], target=target,
            tally={"status": "counted", "reviews": []},
        )

    def test_declared_static_is_not_named_for_the_pr_gate(self, tmp_path):
        explained = self._explain(tmp_path, "static_content_prefixes:\n  - design/\n", "head")
        assert explained["status"] == "no-branch-review", explained
        assert explained["uncommitted"] == []

    def test_undeclared_it_is_named(self, tmp_path):
        explained = self._explain(tmp_path, "other_key: 1\n", "head")
        assert explained["uncommitted"] == ["design/site.css"], explained

    def test_the_review_side_list_still_names_it(self, tmp_path):
        """Static content is still judgeable, so the Stop gate, whose span
        holds uncommitted work, still counts it as work to review."""
        explained = self._explain(tmp_path, "static_content_prefixes:\n  - design/\n", "working")
        assert explained["uncommitted"] == ["design/site.css"], explained


class TestStaticContentIsStillReviewed:
    """Owner ruling 2026-11-24 (#1239): declared static documents get a lighter
    review, not the doc-only route that skips it. So the declaration must not
    reach the doc-only fast path."""

    def test_a_static_only_pr_is_not_doc_only(self, gitflow_repo):
        # Uncommitted, as `_use_develop_base` keeps it, so the state file is
        # not itself in the PR diff and cannot be what refuses.
        (gitflow_repo / ".prawduct" / "project-state.yaml").write_text(
            "backlog_format_version: 2\nbase_branch: develop\n"
            "static_content_prefixes:\n  - design/\n"
        )
        (gitflow_repo / "design").mkdir()
        (gitflow_repo / "design" / "site.css").write_text("body { margin: 0 }\n")
        _git(gitflow_repo, "add", "design/site.css")
        _git(gitflow_repo, "commit", "-m", "F3 static page styles")

        r = _run_in(gitflow_repo, "check-pr-doc-only")

        assert r.returncode == 1, (r.stdout, r.stderr)
        assert "review-needing files: design/site.css" in r.stdout + r.stderr


class TestStaticContentKeepsEvidenceCurrent:
    """#1239 end to end through `test-status`: a real recorded run, dated
    before the session, judged against a change confined to declared static
    content. The same change undeclared must read stale."""

    def _seed(self, tmp_path, name: str, state: str) -> Path:
        repo = tmp_path / name
        repo.mkdir()
        (repo / ".prawduct").mkdir()
        (repo / ".prawduct" / "project-state.yaml").write_text(state)
        (repo / "src").mkdir()
        (repo / "src" / "app.py").write_text("def add(a, b):\n    return a + b\n")
        (repo / "design" / "data").mkdir(parents=True)
        (repo / "design" / "site.css").write_text("body { margin: 0 }\n")
        (repo / "test_app.py").write_text("def test_ok():\n    assert True\n")
        _git(repo, "init", "-b", "main")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "c1")
        _make_session_start(repo / ".prawduct", offset_seconds=-60)
        assert _record_green(repo).returncode == 0, "seed record"
        ev_path = repo / ".prawduct" / ".test-evidence.json"
        ev = json.loads(ev_path.read_text())
        assert isinstance(ev.get("evidence_tree"), str) and ev["evidence_tree"], "seed tree"
        ev["timestamp"] = "2000-01-01T00:00:00Z"  # predate the session
        ev_path.write_text(json.dumps(ev))
        assert _run_in(repo, "test-status").returncode == 0, "control: unchanged tree is current"
        return repo

    DECLARED = "static_content_prefixes:\n  - design/\n"

    def _edit_static(self, repo: Path) -> None:
        (repo / "design" / "site.css").write_text("body { margin: 1rem }\n")
        (repo / "design" / "page.html").write_text("<main></main>\n")
        (repo / "design" / "tokens.json").write_text('{"gap": 4}\n')

    def test_a_static_only_change_keeps_the_run_current(self, tmp_path):
        repo = self._seed(tmp_path, "declared", self.DECLARED)
        self._edit_static(repo)
        result = _run_in(repo, "test-status")
        assert result.returncode == 0, result.stdout + result.stderr
        assert "declared-static" in result.stdout

    def test_the_same_change_undeclared_is_stale(self, tmp_path):
        repo = self._seed(tmp_path, "undeclared", "other_key: 1\n")
        self._edit_static(repo)
        assert _run_in(repo, "test-status").returncode == 1

    def test_a_code_change_beside_it_is_still_stale(self, tmp_path):
        repo = self._seed(tmp_path, "mixed", self.DECLARED)
        self._edit_static(repo)
        (repo / "src" / "app.py").write_text("def add(a, b):\n    return b + a\n")
        assert _run_in(repo, "test-status").returncode == 1

    def test_a_coupled_path_under_the_prefix_is_still_stale(self, tmp_path):
        repo = self._seed(
            tmp_path, "coupled",
            self.DECLARED + "suite_coupled_prefixes:\n  - design/data/\n",
        )
        (repo / "design" / "data" / "values.json").write_text('{"x": 1}\n')
        assert _run_in(repo, "test-status").returncode == 1


class TestDocsCanStaleTestEvidence:
    """The 2026-09-08 incident, reconstructed at the gate that missed it.

    Two `documentation/issues/*.md` files were pushed straight to `develop`
    failing `TestClosingKeywordClaims` and
    `test_no_governance_prose_cites_a_flow_step_by_NUMBER` — both of which
    predate them by two weeks. `_test_evidence_tree_valid` classified the pair
    as "only non-judgeable paths changed", `test-status` reported day-old
    evidence as *current*, and the next branch to sync the base inherited a red
    tree with a gate saying it was fine.

    Driven through `suite_coupled_files` rather than the git-backed capture,
    because the defect was never in the diffing — it was in the classification
    of what the diff returned.
    """

    def _algebra(self):
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from lib import coverage_algebra  # noqa: PLC0415 — mirrors the other lib unit tests
        return coverage_algebra

    def test_a_documentation_only_diff_is_not_dismissed_as_free(self):
        """The positive control for the fix: against the pre-change predicate
        this list came back EMPTY, which is precisely the answer that let the
        red tree through."""
        ca = self._algebra()
        changed = ["documentation/issues/712-design.md"]
        assert ca.suite_coupled_files(changed, ("documentation/",)) == changed

    def test_a_mixed_diff_keeps_the_doc_and_drops_the_bookkeeping(self):
        """Both directions in one assertion, because the fix is worthless if it
        widened to everything: the doc is retained, and the priced exclusions
        (`change-log.md`, `learnings.md`) are still dropped."""
        ca = self._algebra()
        changed = [
            ".prawduct/change-log.md",
            "documentation/release-process.md",
            ".prawduct/learnings.md",
        ]
        assert ca.suite_coupled_files(changed, ("documentation/",)) == [
            "documentation/release-process.md"
        ]


class TestTestEvidenceKnobs:
    """Gate-soundness ch.2: `test_command:` / `tests_dirs:` in
    project-state.yaml replace the hardcoded `sys.executable -m pytest`-from-
    repo-root assumption that forced non-default repo shapes (uv venvs,
    monorepo test trees) into wrapper scripts around the recorder.
    """

    def _repo(self, tmp_path, state: str, test_body: str = "def test_ok():\n    assert True\n") -> Path:
        repo = tmp_path / "ev"
        repo.mkdir()
        (repo / ".prawduct").mkdir()
        (repo / ".prawduct" / "project-state.yaml").write_text(state)
        (repo / "test_sample.py").write_text(test_body)
        _git(repo, "init", "-b", "main")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "c1")
        return repo

    @_REAL_PYTEST_RUN
    def test_declared_test_command_is_run(self, tmp_path):
        """The declared command runs (shlex-split list-form — never a shell —
        from the repo root) and its JUnit output feeds the evidence counts,
        proving the hook executed IT, not its own pytest guess."""
        repo = self._repo(
            tmp_path,
            f"test_command: {sys.executable} -m pytest --junit-xml={{junit_xml}} -q test_sample.py\n",
        )
        res = _run_in(repo, "test-evidence", "record")
        assert res.returncode == 0, res.stderr
        ev = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert ev["passed"] == 1 and ev["failed"] == 0
        # The evidence records the DECLARED command, placeholder intact.
        assert "{junit_xml}" in ev["command"]

    def test_test_command_without_placeholder_is_an_error(self, tmp_path):
        repo = self._repo(tmp_path, "test_command: pytest -q\n")
        res = _run_in(repo, "test-evidence", "record")
        assert res.returncode == 2
        assert "{junit_xml}" in res.stderr

    def test_extra_args_rejected_when_test_command_declared(self, tmp_path):
        """The declared command IS the invocation — ad-hoc arg injection would
        recreate the scoped-subset trap the knob exists to close."""
        repo = self._repo(
            tmp_path,
            f"test_command: {sys.executable} -m pytest --junit-xml={{junit_xml}} -q\n",
        )
        res = _run_in(repo, "test-evidence", "record", "--", "-k", "ok")
        assert res.returncode == 2
        assert "test_command" in res.stderr

    def test_multi_suite_junit_report_is_aggregated(self, tmp_path):
        """A declared test_command may be any runner — jest-junit and merged
        CI reports emit MULTIPLE <testsuite> elements under <testsuites>.
        Counts must sum across all of them, not read only the first."""
        writer = (
            "import sys\n"
            "open(sys.argv[1], 'w').write(\n"
            "    '<testsuites>'\n"
            "    '<testsuite tests=\"3\" failures=\"1\" errors=\"0\" skipped=\"0\" time=\"1.0\"/>'\n"
            "    '<testsuite tests=\"4\" failures=\"0\" errors=\"0\" skipped=\"2\" time=\"2.0\"/>'\n"
            "    '</testsuites>')\n"
        )
        repo = self._repo(tmp_path, "placeholder: x\n")
        (repo / "fake_runner.py").write_text(writer)
        (repo / ".prawduct" / "project-state.yaml").write_text(
            f"test_command: {sys.executable} fake_runner.py {{junit_xml}}\n"
        )
        res = _run_in(repo, "test-evidence", "record")
        # Exit mirrors the COMMAND (the fake runner exits 0); the failure
        # lives in the recorded counts, which is what the gates read.
        assert res.returncode == 0, res.stderr
        ev = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert ev["passed"] == 4 and ev["failed"] == 1 and ev["skipped"] == 2
        assert ev["duration_seconds"] == 3.0

    def test_missing_executable_is_a_clean_error(self, tmp_path):
        """A typo'd test_command executable exits 2 with an actionable
        message, not a raw FileNotFoundError traceback."""
        repo = self._repo(
            tmp_path,
            "test_command: no-such-binary-xyz --junit-xml={junit_xml}\n",
        )
        res = _run_in(repo, "test-evidence", "record")
        assert res.returncode == 2
        assert "no-such-binary-xyz" in res.stderr
        assert "Traceback" not in res.stderr

    def test_non_executable_target_is_a_clean_error(self, tmp_path):
        """TST-3E8V: a *non-executable* target (exists but no +x) raises
        PermissionError, not FileNotFoundError — both are OSError, so the
        widened catch routes it to the same clean exit-2 path rather than a
        raw traceback."""
        repo = self._repo(tmp_path, "placeholder: x\n")
        target = repo / "not_executable.sh"
        target.write_text("#!/bin/sh\necho hi\n")
        target.chmod(0o644)  # readable, NOT executable
        (repo / ".prawduct" / "project-state.yaml").write_text(
            "test_command: ./not_executable.sh --junit-xml={junit_xml}\n"
        )
        res = _run_in(repo, "test-evidence", "record")
        assert res.returncode == 2
        assert "not_executable.sh" in res.stderr
        assert "Traceback" not in res.stderr

    @_REAL_PYTEST_RUN
    def test_tests_dirs_forwarded_to_coverage_overlay(self, tmp_path):
        """A monorepo shape: tests live in component trees, not root `tests/`.
        With `tests_dirs:` declared, the F4a overlay discovers them and the
        changed source file is referenced — the exact false "missing-coverage"
        scriob's wrapper existed to fix."""
        repo = self._repo(
            tmp_path,
            "tests_dirs: engine/tests server/tests\n",
        )
        (repo / "engine" / "tests").mkdir(parents=True)
        (repo / "server" / "tests").mkdir(parents=True)
        (repo / "engine" / "core.py").write_text("def engine_fn():\n    return 1\n")
        (repo / "engine" / "tests" / "test_core.py").write_text(
            "def test_engine_fn():\n    assert 'engine_fn'\n"
        )
        (repo / "server" / "tests" / "test_api.py").write_text(
            "def test_api():\n    assert True\n"
        )
        res = _run_in(repo, "test-evidence", "record")
        assert res.returncode == 0, res.stderr
        ev = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert "engine/core.py" in ev["changes_referenced"]
        executed = set(ev["tests_executed"])
        assert "engine/tests/test_core.py" in executed
        assert "server/tests/test_api.py" in executed

    @_REAL_PYTEST_RUN
    def test_absent_knobs_keep_default_behavior(self, tmp_path):
        """No knobs declared: the recorder behaves exactly as before."""
        repo = self._repo(tmp_path, "coverage_required: false\n")
        res = _run_in(repo, "test-evidence", "record")
        assert res.returncode == 0, res.stderr
        ev = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert ev["passed"] == 1
        assert ev["command"].startswith("python3 -m pytest")


class TestJurisdictionSubcommand:
    """`prawduct-hook jurisdiction [--file <path>|<text...>] [--artifacts-only]`
    (norm-lifecycle Chunk 2) is the on-demand authoring aid that seeds a plan's
    `governed_by:` — the inverse of the orphan tripwire. It reads the same
    governing corpus the work-model index indexes, ranks artifacts by salient-
    term overlap, and — being an aid, never a gate — ALWAYS exits 0 (a bad
    `--file` path yields a stderr NOTE, not a failure).
    """

    def _seed(self, tmp_path: Path) -> Path:
        repo = tmp_path / "consumer"
        artifacts = repo / ".prawduct" / "artifacts"
        artifacts.mkdir(parents=True)
        (artifacts / "telemetry-strategy.md").write_text(
            "# Telemetry Substrate\n"
            "The **telemetry** substrate governs **tracing** and observability.\n"
        )
        return repo

    def test_positional_text_surfaces_the_governing_artifact(self, tmp_path):
        repo = self._seed(tmp_path)
        result = _run_in(
            repo, "jurisdiction", "unify the telemetry substrate for tracing"
        )
        assert result.returncode == 0, result.stderr
        # Path is relative to the project dir; the matched terms are listed.
        assert ".prawduct/artifacts/telemetry-strategy.md" in result.stdout
        assert "telemetry" in result.stdout and "tracing" in result.stdout

    def test_file_input_matches_positional(self, tmp_path):
        repo = self._seed(tmp_path)
        plan = repo / "plan.txt"
        plan.write_text("adopt the telemetry substrate as the tracing layer")
        result = _run_in(repo, "jurisdiction", "--file", str(plan))
        assert result.returncode == 0, result.stderr
        assert ".prawduct/artifacts/telemetry-strategy.md" in result.stdout

    def test_no_overlap_prints_nothing_and_exits_zero(self, tmp_path):
        repo = self._seed(tmp_path)
        result = _run_in(repo, "jurisdiction", "quaternion holography magnetosphere")
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == ""

    def test_missing_file_is_fail_open_note_not_error(self, tmp_path):
        # An unreadable --file is an aid failure, not a gate failure: NOTE + 0.
        repo = self._seed(tmp_path)
        result = _run_in(repo, "jurisdiction", "--file", str(repo / "nope.md"))
        assert result.returncode == 0
        assert result.stdout.strip() == ""
        assert "NOTE" in result.stderr

    def test_artifacts_only_excludes_docs_corpus(self, tmp_path):
        # The full corpus spans artifacts + CLAUDE.md + docs/ + methodology/;
        # --artifacts-only restricts to `.prawduct/artifacts/` (the governed_by:
        # target set). A docs/ file sharing the query's vocabulary must appear
        # without the flag and vanish with it.
        repo = self._seed(tmp_path)
        docs = repo / "docs"
        docs.mkdir()
        (docs / "style-guide.md").write_text(
            "# Style\nAll **tracing** conventions live here.\n"
        )
        full = _run_in(repo, "jurisdiction", "unify telemetry tracing")
        assert "docs/style-guide.md" in full.stdout
        restricted = _run_in(
            repo, "jurisdiction", "--artifacts-only", "unify telemetry tracing"
        )
        assert restricted.returncode == 0, restricted.stderr
        assert "docs/style-guide.md" not in restricted.stdout
        assert ".prawduct/artifacts/telemetry-strategy.md" in restricted.stdout

    def test_stdin_input_when_no_text_or_file(self, tmp_path):
        repo = self._seed(tmp_path)
        home = repo.parent / "_home"
        home.mkdir(exist_ok=True)
        result = run_hook(
            "jurisdiction",
            cwd=repo.parent,
            input="adopt the telemetry substrate for tracing",
            env={"HOME": str(home), "CLAUDE_PROJECT_DIR": str(repo),
                 "CLAUDE_PLUGIN_ROOT": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1"},
        )
        assert result.returncode == 0, result.stderr
        assert ".prawduct/artifacts/telemetry-strategy.md" in result.stdout


# =============================================================================
# Green-is-evidence directive — a rule DELIVERED at its moment, not stored
# =============================================================================


def _load_hook_module():
    """Import bin/prawduct-hook as a module.

    The script guards its entry point with ``if __name__ == "__main__"``, so
    importing runs definitions only. Needed because the trigger under test is a
    pure function whose end-to-end path runs a subprocess overlay — testing it
    only through that path would leave the assertion unable to distinguish "the
    trigger is wrong" from "the overlay populated nothing," which is the exact
    fixture-cannot-reach-the-subject failure this directive warns about.
    """
    # bin/prawduct-hook is deliberately extensionless (it is invoked as a bare
    # command on the Bash PATH), so spec_from_file_location cannot infer a
    # loader and returns None. Supply SourceFileLoader explicitly.
    loader = importlib.machinery.SourceFileLoader(
        "prawduct_hook_under_test", str(HOOK)
    )
    spec = importlib.util.spec_from_file_location(
        "prawduct_hook_under_test", HOOK, loader=loader
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestGreenIsEvidenceDelivery:
    """The PRINT SITE, end to end — not the predicate behind it.

    `TestGreenIsEvidenceTrigger` below covers `_evidence_changed_judged_code`
    and pins phrases in the constant, and every one of those stayed green while
    the wiring in `cmd_test_evidence` was unverified: inverting the condition,
    or deleting the concatenation outright, changed nothing the suite could see.
    A directive nobody proved reaches stdout is a directive that can silently
    stop being delivered — and the constant's own first clause is *"confirm the
    fixture actually REACHES the subject,"* which is the rule that gap violated.
    """

    def _repo(self, tmp_path) -> Path:
        """A committed baseline. Callers then make the change under test.

        Two fixture mistakes are designed out here, both found by these tests
        failing. (1) Files written BEFORE the baseline commit leave an empty
        diff, so `changes_referenced` is empty and the positive case cannot
        fire. (2) The test file must live under `tests/` — the F4a overlay
        discovers test roots there unless `tests_dirs:` says otherwise, and
        without that it reports no coverage rather than a judged change.
        """
        repo = tmp_path / "gie"
        repo.mkdir(parents=True)
        (repo / ".prawduct").mkdir()
        (repo / ".prawduct" / "project-state.yaml").write_text(
            f"test_command: {sys.executable} -m pytest --junit-xml={{junit_xml}} -q\n"
        )
        (repo / "tests").mkdir()
        (repo / "tests" / "test_baseline.py").write_text(
            "def test_ok():\n    assert True\n"
        )
        (repo / "README.md").write_text("seed\n")
        _git(repo, "init", "-b", "main")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "baseline")
        return repo

    def _judged_change(self, repo: Path) -> None:
        """A changed `.py` whose symbol a test references — the one shape the
        overlay puts into `changes_referenced`."""
        (repo / "widget.py").write_text("def widget_fn():\n    return 1\n")
        (repo / "tests" / "test_widget.py").write_text(
            "def test_widget_fn():\n    assert 'widget_fn'\n"
        )

    def _docs_only_change(self, repo: Path) -> None:
        """The cycle the directive claims to stay silent on. NOT 'no source
        file' — an uncommitted `tests/test_*.py` is itself a judged change,
        because it declares symbols that appear in a test file (itself), which
        is how the first cut of this negative case fired the directive it was
        written to prove absent."""
        (repo / "README.md").write_text("seed\nmore prose\n")

    def _non_python_change(self, repo: Path) -> None:
        """A changed source file the symbol-grep overlay cannot judge at all.

        `.swift` stands in for every non-Python product (Go, Rust, C#, TS): the
        overlay classifies it `changes_out_of_remit` and leaves
        `changes_referenced` empty, which is the exact shape that kept this
        directive dark in every such repo.
        """
        (repo / "Widget.swift").write_text("struct Widget { let n = 1 }\n")

    def test_directive_fires_when_the_changed_set_holds_no_python_at_all(
        self, tmp_path
    ):
        """The whole point of the language-agnostic trigger.

        Asserts the fixture's *shape* before its outcome: a Python fixture
        passes this test today and proves nothing, so the empty
        `changes_referenced` is checked first — without it, a green here cannot
        distinguish "the trigger widened" from "the overlay judged the file
        after all".
        """
        repo = self._repo(tmp_path)
        self._non_python_change(repo)
        res = _record_green(repo)
        assert res.returncode == 0, res.stderr
        ev = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert not ev["changes_referenced"], (
            "fixture leaked a judged Python change — this test would then pass "
            "on the OLD trigger and prove nothing about non-Python products"
        )
        assert "Widget.swift" in ev["changes_out_of_remit"]
        hook = _load_hook_module()
        assert hook._GREEN_IS_EVIDENCE_DIRECTIVE in res.stdout

    def test_directive_fires_on_new_code_no_test_mentions(self, tmp_path):
        """#556: a changed Python file declaring symbols no test references is
        the case the directive matters most for. The record now carries it in
        ``changes_unreferenced`` and the directive fires off it. The fixture's
        shape is asserted first: with a referenced or judgeable-unjudged path in
        the record, a green here would prove nothing about the new clause."""
        repo = self._repo(tmp_path)
        (repo / "orphan.py").write_text("def lonely_untested_fn():\n    return 1\n")
        res = _record_green(repo)
        assert res.returncode == 0, res.stderr
        ev = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert not ev["changes_referenced"]
        assert "orphan.py" not in ev["changes_unjudged"]
        assert ev["changes_unreferenced"] == ["orphan.py"]
        hook = _load_hook_module()
        assert hook._GREEN_IS_EVIDENCE_DIRECTIVE in res.stdout

    def test_directive_reaches_stdout_when_judged_code_changed(self, tmp_path):
        repo = self._repo(tmp_path)
        self._judged_change(repo)
        res = _record_green(repo)
        assert res.returncode == 0, res.stderr
        ev = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert ev["changes_referenced"], (
            "fixture did not produce a judged change, so this test cannot "
            "distinguish 'directive missing' from 'trigger never held'"
        )
        hook = _load_hook_module()
        assert hook._GREEN_IS_EVIDENCE_DIRECTIVE in res.stdout

    def test_directive_absent_on_a_docs_only_cycle(self, tmp_path):
        repo = self._repo(tmp_path)
        self._docs_only_change(repo)
        res = _record_green(repo)
        assert res.returncode == 0, res.stderr
        ev = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert not ev["changes_referenced"]
        hook = _load_hook_module()
        assert hook._GREEN_IS_EVIDENCE_DIRECTIVE not in res.stdout
        # And the record still went out — advice fails soft, so its absence
        # must not take the confirmation with it.
        assert "recorded:" in res.stdout

    def test_the_directive_never_changes_the_exit_code(self, tmp_path):
        """Acceptance criterion, asserted rather than assumed: the firing and
        non-firing runs agree on exit status, so the advice rides the record
        instead of grading it."""
        fired = self._repo(tmp_path / "a")
        self._judged_change(fired)
        silent = self._repo(tmp_path / "b")
        self._docs_only_change(silent)
        a = _record_green(fired)
        b = _record_green(silent)
        hook = _load_hook_module()
        assert hook._GREEN_IS_EVIDENCE_DIRECTIVE in a.stdout
        assert hook._GREEN_IS_EVIDENCE_DIRECTIVE not in b.stdout
        assert a.returncode == b.returncode == 0


class TestUntrackedFilesWarning:
    """#1008: a run before `git add` can record an index-only result.

    The record is keyed to the working tree, but a test reading the git index
    misses a file nobody has added yet. `test-evidence record` names untracked,
    non-ignored files that need review coverage — and stays quiet otherwise.
    """

    WARNING = "untracked file(s) that need review coverage"

    def _repo(self, tmp_path) -> Path:
        repo = TestGreenIsEvidenceDelivery()._repo(tmp_path)
        # The run's own byproducts are ignored, as in any real Python repo, so
        # the clean-tree control measures the guard rather than pytest's cache.
        (repo / ".gitignore").write_text("__pycache__/\n.pytest_cache/\n*.log\n")
        _git(repo, "add", ".gitignore")
        _git(repo, "commit", "-m", "ignore", "--quiet")
        return repo

    def test_warns_naming_an_untracked_judgeable_file(self, tmp_path):
        repo = self._repo(tmp_path)
        (repo / "newmod.py").write_text("def fresh():\n    return 1\n")
        res = _record_green(repo)
        assert res.returncode == 0, res.stderr
        line = next(
            (ln for ln in res.stderr.splitlines() if self.WARNING in ln), ""
        )
        assert "newmod.py" in line, res.stderr
        assert "recorded:" in res.stdout  # the record still went out

    def test_ignored_and_tracked_files_stay_quiet(self, tmp_path):
        repo = self._repo(tmp_path)
        (repo / "debug.log").write_text("ignored\n")
        (repo / "tests" / "test_baseline.py").write_text(
            "def test_ok():\n    assert 1\n"
        )  # tracked, modified
        res = _record_green(repo)
        assert res.returncode == 0, res.stderr
        assert "recorded:" in res.stdout
        assert self.WARNING not in res.stderr

    def test_untracked_prose_stays_quiet(self, tmp_path):
        repo = self._repo(tmp_path)
        (repo / "NOTES.md").write_text("prose\n")
        res = _record_green(repo)
        assert res.returncode == 0, res.stderr
        assert self.WARNING not in res.stderr


class TestGreenIsEvidenceTrigger:
    """`_evidence_changed_judged_code` decides whether the directive prints.

    The rule it carries has existed in `learnings.md` in general form for a long
    time (line 292, "anything one command could check is a CLAIM") and does not
    fire from there. Delivering it at `test-evidence record` — the moment green
    stops being an observation and becomes evidence the gates read — is the
    whole point, so the trigger must be exact in BOTH directions: a directive
    that prints on every invocation is one the reader learns to skip.
    """

    def _write(self, tmp_path, payload: str) -> Path:
        path = tmp_path / ".test-evidence.json"
        path.write_text(payload)
        return path

    def test_fires_when_judged_code_changed(self, tmp_path):
        hook = _load_hook_module()
        path = self._write(tmp_path, json.dumps({"changes_referenced": ["lib/a.py"]}))
        assert hook._evidence_changed_judged_code(path) is True

    def test_fires_on_unreferenced_python(self, tmp_path):
        """#556: ``changes_unreferenced`` alone is enough — the other two
        buckets empty."""
        hook = _load_hook_module()
        path = self._write(
            tmp_path,
            json.dumps(
                {
                    "changes_referenced": [],
                    "changes_unreferenced": ["orphan.py"],
                    "changes_unjudged": [],
                }
            ),
        )
        assert hook._evidence_changed_judged_code(path) is True

    def test_silent_when_nothing_judged_changed(self, tmp_path):
        hook = _load_hook_module()
        path = self._write(tmp_path, json.dumps({"changes_referenced": []}))
        assert hook._evidence_changed_judged_code(path) is False

    def test_fires_on_non_python_source_the_overlay_could_not_judge(self, tmp_path):
        """The non-Python product, at the predicate. `changes_referenced` is
        empty there by construction — symbol-grep judges Python only — so the
        trigger has to read the no-signal buckets or it can never fire off
        Python. This record is the pre-split shape, non-Python under
        `changes_unjudged`; the fresh shape is pinned below.
        """
        hook = _load_hook_module()
        path = self._write(
            tmp_path,
            json.dumps(
                {"changes_referenced": [], "changes_unjudged": ["src/main.swift"]}
            ),
        )
        assert hook._evidence_changed_judged_code(path) is True

    def test_fires_on_non_python_source_in_the_out_of_remit_bucket(self, tmp_path):
        """#682: a fresh record files non-Python under `changes_out_of_remit`,
        and `changes_unjudged` no longer holds it. The trigger reads BOTH
        buckets — the unjudged-only version of this predicate would take every
        non-Python product dark the day the producer split them."""
        hook = _load_hook_module()
        path = self._write(
            tmp_path,
            json.dumps(
                {
                    "changes_referenced": [],
                    "changes_unjudged": [],
                    "changes_out_of_remit": ["src/main.swift"],
                }
            ),
        )
        assert hook._evidence_changed_judged_code(path) is True

    @pytest.mark.parametrize(
        "out_of_remit",
        [
            ["README.md", "docs/guide.md"],
            [".prawduct/project-state.yaml", ".claude/settings.json"],
        ],
        ids=["prose", "framework-metadata"],
    )
    def test_silent_when_every_out_of_remit_path_needs_no_review(
        self, tmp_path, out_of_remit
    ):
        """The out-of-remit bucket keeps the silence the unjudged one had."""
        hook = _load_hook_module()
        path = self._write(
            tmp_path,
            json.dumps(
                {
                    "changes_referenced": [],
                    "changes_unjudged": [],
                    "changes_out_of_remit": out_of_remit,
                }
            ),
        )
        assert hook._evidence_changed_judged_code(path) is False

    @pytest.mark.parametrize(
        "unjudged",
        [
            ["README.md", "docs/guide.md"],
            [".prawduct/project-state.yaml", ".claude/settings.json"],
        ],
        ids=["prose", "framework-metadata"],
    )
    def test_silent_when_every_unjudged_path_needs_no_review(self, tmp_path, unjudged):
        """Widening the trigger must not cost it its silence.

        The no-signal buckets are a mixed bag — non-Python source, prose,
        framework metadata, and files deleted in the diff all land in them (and
        in `changes_unjudged` alone, in a record written before the split) — so reading it
        wholesale would fire on every docs-only cycle, and a directive that
        prints every time is one the reader learns to skip. Only the paths that
        need review coverage count.
        """
        hook = _load_hook_module()
        path = self._write(
            tmp_path,
            json.dumps({"changes_referenced": [], "changes_unjudged": unjudged}),
        )
        assert hook._evidence_changed_judged_code(path) is False

    def test_framework_metadata_alone_does_not_fire_it(self, tmp_path):
        """The carve-out that keeps the widened trigger from firing every cycle.

        `changes_unjudged` carries a lot of `.prawduct/` in practice, because the
        methodology *requires* each chunk to update the change-log and the build
        plan — so governed work puts framework metadata in its own changed set by
        construction. Measured on this repo while recording the evidence for this
        chunk: 26 unjudged entries, none judgeable — 16 under `.prawduct/`, the
        other 10 unprotected prose (`documentation/`, `tests/scenarios/*.md`).
        **Two different branches of the predicate hold those two groups out**, and
        the fixture below must exercise the metadata one specifically. Reading
        `changes_unjudged` wholesale would print the directive on cycles that
        changed no product code at all, which is the failure the class docstring
        names.

        Deliberately NOT claimed: that `.prawduct/.test-evidence.json` is itself
        always present. `lib/core.py` scaffolds it into `.gitignore`, and
        `_changed_files` builds its untracked half with `--exclude-standard`, so
        in any onboarded repo it is in neither half. An earlier draft of this
        docstring asserted the opposite from a scratch repo that had no
        `.gitignore` — the fixture was unrepresentative, and the conclusion
        ("prints 100% of the time") over-priced the carve-out for whoever next
        weighs relaxing it.
        """
        hook = _load_hook_module()
        path = self._write(
            tmp_path,
            json.dumps(
                {
                    "changes_referenced": [],
                    "changes_unjudged": [
                        # NON-`.md`, and load-bearing for what this test claims to
                        # pin: only `METADATA_PREFIXES` can hold this one out. The
                        # two records below it are `.md`, so with the metadata
                        # branch deleted they fall through to the unprotected-prose
                        # branch and answer False anyway — an all-`.md` fixture
                        # cannot fail when the carve-out it is named for is removed.
                        ".prawduct/project-state.yaml",
                        ".prawduct/artifacts/build-plan-drift-burndown.md",
                        ".prawduct/change-log.md",
                    ],
                }
            ),
        )
        assert hook._evidence_changed_judged_code(path) is False

    def test_a_deleted_source_file_fires(self, tmp_path):
        """Admitted deliberately, recorded because it is not obvious.

        The overlay files diff-deleted paths under `changes_unjudged` alongside
        prose, and by the time this predicate reads the record there is nothing
        left on disk to tell the two apart — only the path. Classifying by path
        means a deleted `.py` fires, which is the right direction anyway: code
        leaving the tree is a change the suite should still vouch for.
        """
        hook = _load_hook_module()
        path = self._write(
            tmp_path,
            json.dumps({"changes_referenced": [], "changes_unjudged": ["gone.py"]}),
        )
        assert hook._evidence_changed_judged_code(path) is True

    def test_a_referenced_change_fires_even_where_the_path_is_unjudgeable(
        self, tmp_path
    ):
        """The widening is strict: every record that fired before still fires.

        `is_judgeable_path` calls anything under `.prawduct/` framework metadata
        and therefore not review-needing, so a `.prawduct/`-resident Python file
        in `changes_referenced` would go dark if the new predicate REPLACED the
        old one. It is an OR, not a substitution, and this pins that.
        """
        hook = _load_hook_module()
        path = self._write(
            tmp_path,
            json.dumps({"changes_referenced": [".prawduct/tools/gen.py"]}),
        )
        assert hook._evidence_changed_judged_code(path) is True

    def test_silent_when_field_absent(self, tmp_path):
        # A record written before the F4a overlay existed, or one whose overlay
        # was skipped (test-reference-verify missing), carries no field at all.
        # NOT "a restamp": `--no-rerun` re-runs the overlay and repopulates the
        # field against the current tree, so a restamp with judged changes in
        # the diff DOES fire. That claim was wrong in four places at once.
        hook = _load_hook_module()
        path = self._write(tmp_path, json.dumps({"passed": 3}))
        assert hook._evidence_changed_judged_code(path) is False

    @pytest.mark.parametrize(
        "payload",
        [
            "{not json at all",              # malformed
            json.dumps(["a", "list"]),       # valid JSON, wrong shape
            json.dumps({"changes_referenced": "lib/a.py"}),  # str, not list
        ],
        ids=["malformed", "not-a-dict", "field-not-a-list"],
    )
    def test_advice_fails_soft_on_unusable_records(self, tmp_path, payload):
        # Architecture norm: authority fails closed, ADVICE fails soft. The
        # evidence is already written and schema-valid by this point, so an
        # uncomputable trigger omits a hint — it must never raise into a
        # recording run.
        hook = _load_hook_module()
        assert hook._evidence_changed_judged_code(self._write(tmp_path, payload)) is False

    def test_missing_file_is_false_not_an_error(self, tmp_path):
        hook = _load_hook_module()
        assert hook._evidence_changed_judged_code(tmp_path / "absent.json") is False

    def test_directive_names_the_check_not_the_virtue(self):
        """The text must stay actionable prose, not an exhortation.

        Pins the three failure modes it exists to prevent — an unreachable
        fixture, a non-discriminating assertion, and a machine-dependent branch
        — which together ARE the cheap half this directive keeps: for each test,
        name what would turn it red.
        """
        hook = _load_hook_module()
        text = hook._GREEN_IS_EVIDENCE_DIRECTIVE
        assert "name the change that would flip it" in text
        assert "REACHES the subject" in text
        assert "cannot tell the two orderings apart" in text
        assert "happens to exist on this machine" in text

    def test_the_mutation_half_stays_at_the_boundary_not_at_record_time(self):
        """The inner/boundary split, asserted on BOTH sides of the move.

        A mutation costs a run per claim, which is the wall clock the
        stage-keyed rigor norm buys back at the inner stage — so the
        mutation-watch rule is owed once, over the bundle, at PR pre-review.

        The NEGATIVE half matches the exact strings that CARRY the two moved
        behaviours (the watch-it-go-red rule and the one-directional caveat),
        not a loose phrase about mutation: `record`'s remaining text may say
        whatever else it likes about tests. It is paired with the positive half
        above and with the presence assertion at the surface the rule moved to
        — `docs/discipline.md` row 1 names that surface, and
        `tests/test_discipline_table.py` reads the row.
        """
        hook = _load_hook_module()
        text = hook._GREEN_IS_EVIDENCE_DIRECTIVE
        assert "a mutation you did not watch go red applied nothing" not in text, (
            "the mutation-watch rule is back at record time; it is a per-claim "
            "run and belongs at the boundary, where it is paid once"
        )
        assert "blind to what your change broke beside it" not in text, (
            "the one-directional-revert caveat is back at record time — it is "
            "the mutation rule's other half and moves with it"
        )
        skill = (
            Path(__file__).resolve().parent.parent
            / "plugin" / "skills" / "pr" / "SKILL.md"
        ).read_text()
        assert "a mutation you did not watch go red applied nothing" in skill, (
            "the mutation-watch rule left record time and did not arrive at the "
            "boundary — deleted, not moved"
        )


# =============================================================================
# test-evidence record — declared commands, multi-environment, false-red guard
# =============================================================================


class TestDeclaredCommandEnvironments:
    """The record on-ramp for real environments: the interpreter fallback can
    no longer persist a wrong-environment false-red (0 passed + only errors
    refuses, with migration guidance), it nudges toward declaring the canonical
    command on every run, and ``test_commands:`` lets a polyglot product
    (backend + web + mobile) declare one environment-aware invocation per
    suite — each emits its own JUnit, counts aggregate into ONE record, and
    any launch failure fails the whole record rather than persisting partial
    evidence."""

    def _repo(self, tmp_path, name: str, state: str = "") -> Path:
        repo = tmp_path / name
        repo.mkdir()
        (repo / ".prawduct").mkdir()
        (repo / ".prawduct" / "project-state.yaml").write_text(state)
        (repo / "README.md").write_text("t\n")
        _git(repo, "init", "-b", "main")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "c1")
        _make_session_start(repo / ".prawduct", offset_seconds=-60)
        return repo

    @staticmethod
    def _junit_script(repo: Path, name: str, passed: int, failed: int = 0) -> str:
        """A tiny runner writing a JUnit report to argv[1] — stands in for an
        arbitrary toolchain (npm test, gradle, swift test) without depending
        on one being installed."""
        cases = "".join(
            f'<testcase classname="c" name="p{i}" time="0.01"/>'
            for i in range(passed)
        ) + "".join(
            f'<testcase classname="c" name="f{i}" time="0.01">'
            '<failure message="boom"/></testcase>'
            for i in range(failed)
        )
        xml = (
            f'<?xml version="1.0"?><testsuite name="{name}" '
            f'tests="{passed + failed}" failures="{failed}" errors="0" '
            f'skipped="0" time="1.0">{cases}</testsuite>'
        )
        script = repo / f"run_{name}.py"
        script.write_text(
            "import sys, pathlib\n"
            f"pathlib.Path(sys.argv[1]).write_text({xml!r})\n"
            + ("sys.exit(1)\n" if failed else "sys.exit(0)\n")
        )
        return f"python3 {script} {{junit_xml}}"

    @_REAL_PYTEST_RUN
    def test_fallback_false_red_refused_nothing_persisted(self, tmp_path):
        # The upstream discodon signature: every test dies at collection under
        # the hook's interpreter (module not importable) -> 0 passed, errors>0.
        repo = self._repo(tmp_path, "falsered")
        (repo / "tests").mkdir()
        (repo / "tests" / "test_env.py").write_text(
            "import module_that_does_not_exist_xyz_6f2r\n"
        )
        r = _run_in(repo, "test-evidence", "record")
        assert r.returncode == 2, r.stderr
        assert "refusing to record" in r.stderr
        assert "test_command" in r.stderr  # the migration guidance names the knob
        _assert_only_the_attempts_stub(repo)  # a wrong-environment run persists no evidence

    @_REAL_PYTEST_RUN
    def test_fallback_pass_records_and_nudges(self, tmp_path):
        repo = self._repo(tmp_path, "fallbackok")
        (repo / "tests").mkdir()
        (repo / "tests" / "test_ok.py").write_text("def test_ok():\n    assert True\n")
        r = _run_in(repo, "test-evidence", "record")
        assert r.returncode == 0, r.stderr
        assert "falling back to the hook interpreter" in r.stderr  # the nudge
        ev = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert ev["passed"] == 1 and ev["failed"] == 0

    def test_multi_commands_aggregate_one_record(self, tmp_path):
        repo = self._repo(tmp_path, "polyglot")
        a = self._junit_script(repo, "backend", passed=3)
        b = self._junit_script(repo, "web", passed=2)
        (repo / ".prawduct" / "project-state.yaml").write_text(
            f"test_commands:\n  - {a}\n  - {b}\n"
        )
        r = _run_in(repo, "test-evidence", "record")
        assert r.returncode == 0, r.stderr
        ev = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert ev["passed"] == 5 and ev["failed"] == 0
        assert " ; ".join([a, b]) == ev["command"]

    def test_multi_commands_red_records_honestly(self, tmp_path):
        # A DECLARED command's failures are real evidence (unlike the fallback
        # guard): recorded, and the exit mirrors the failing suite.
        repo = self._repo(tmp_path, "polyred")
        a = self._junit_script(repo, "backend", passed=3)
        b = self._junit_script(repo, "web", passed=1, failed=1)
        (repo / ".prawduct" / "project-state.yaml").write_text(
            f"test_commands:\n  - {a}\n  - {b}\n"
        )
        r = _run_in(repo, "test-evidence", "record")
        assert r.returncode == 1, r.stderr
        ev = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert ev["passed"] == 4 and ev["failed"] == 1

    @staticmethod
    def _script_writing(repo: Path, name: str, xml: str, exit_code: int) -> str:
        """A runner that writes ``xml`` verbatim and exits ``exit_code`` — the
        report and the exit status are set independently, so they can disagree."""
        script = repo / f"run_{name}.py"
        script.write_text(
            "import sys, pathlib\n"
            f"pathlib.Path(sys.argv[1]).write_text({xml!r})\n"
            f"sys.exit({exit_code})\n"
        )
        return f"python3 {script} {{junit_xml}}"

    PASSING_REPORT = (
        '<?xml version="1.0"?><testsuite name="s" tests="1" failures="0" '
        'errors="0" skipped="0" time="1.0"><testcase name="ok"/></testsuite>'
    )

    def test_failed_command_whose_report_shows_no_failure_is_refused(self, tmp_path):
        # #912's defense in depth: the command failed, so a report showing no
        # failure has missed why — a case it never wrote, a crash after writing,
        # an interrupted run. Recording it would put a green on a red run.
        repo = self._repo(tmp_path, "rcdisagrees")
        cmd = self._script_writing(repo, "s", self.PASSING_REPORT, exit_code=1)
        (repo / ".prawduct" / "project-state.yaml").write_text(f"test_command: {cmd}\n")
        r = _run_in(repo, "test-evidence", "record")
        assert r.returncode == 2, r.stderr
        assert "refusing to record" in r.stderr
        assert "--from-junit" in r.stderr  # the escape for a report known complete
        _assert_only_the_attempts_stub(repo)

    def test_the_disagreement_is_judged_per_command(self, tmp_path):
        # Another command's real failure must not cover for this one: summed,
        # `failed` is 1 and a whole-run check would see nothing wrong.
        repo = self._repo(tmp_path, "rcpercmd")
        silent = self._script_writing(repo, "silent", self.PASSING_REPORT, exit_code=1)
        honest = self._junit_script(repo, "honest", passed=1, failed=1)
        (repo / ".prawduct" / "project-state.yaml").write_text(
            f"test_commands:\n  - {silent}\n  - {honest}\n"
        )
        r = _run_in(repo, "test-evidence", "record")
        assert r.returncode == 2, r.stderr
        assert "refusing to record" in r.stderr
        _assert_only_the_attempts_stub(repo)

    @_REAL_PYTEST_RUN
    def test_fallback_run_that_collected_nothing_is_refused(self, tmp_path):
        # No declared command, so the hook runs pytest itself, and the repo has
        # no tests: pytest exits 5 with an empty report. That used to record a
        # green 0/0. The refusal covers the fallback too, not only declared
        # commands.
        repo = self._repo(tmp_path, "nothingcollected")
        r = _run_in(repo, "test-evidence", "record")
        assert r.returncode == 2, r.stderr
        assert "the pytest fallback exited 5" in r.stderr
        _assert_only_the_attempts_stub(repo)

    def test_node_root_level_failure_records_from_a_live_run(self, tmp_path):
        # The #912 reproduction end to end: one describe plus a failing
        # top-level test(), exit 1. It records the failure rather than being
        # refused, because the report now accounts for the exit status.
        repo = self._repo(tmp_path, "noderoot")
        xml = (
            '<?xml version="1.0"?><testsuites>'
            '<testsuite name="group"><testcase name="passes"/></testsuite>'
            '<testcase name="fails"><failure message="7 !== 8"/></testcase>'
            "</testsuites>"
        )
        cmd = self._script_writing(repo, "node", xml, exit_code=1)
        (repo / ".prawduct" / "project-state.yaml").write_text(f"test_command: {cmd}\n")
        r = _run_in(repo, "test-evidence", "record")
        assert r.returncode == 1, r.stderr
        ev = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert (ev["passed"], ev["failed"]) == (1, 1)
        assert ev["failed_tests"] == ["fails"]

    def test_both_keys_rejected(self, tmp_path):
        repo = self._repo(
            tmp_path, "bothkeys",
            "test_command: python3 x.py {junit_xml}\n"
            "test_commands:\n  - python3 y.py {junit_xml}\n",
        )
        r = _run_in(repo, "test-evidence", "record")
        assert r.returncode == 2
        assert "BOTH" in r.stderr

    def test_missing_placeholder_names_the_command(self, tmp_path):
        repo = self._repo(
            tmp_path, "noplaceholder",
            "test_commands:\n"
            "  - python3 a.py {junit_xml}\n"
            "  - python3 b.py\n",
        )
        r = _run_in(repo, "test-evidence", "record")
        assert r.returncode == 2
        assert "python3 b.py" in r.stderr and "{junit_xml}" in r.stderr

    def test_launch_failure_persists_nothing(self, tmp_path):
        repo = self._repo(tmp_path, "launchfail")
        a = self._junit_script(repo, "backend", passed=3)
        (repo / ".prawduct" / "project-state.yaml").write_text(
            f"test_commands:\n  - {a}\n  - /nonexistent/runner_6f2r {{junit_xml}}\n"
        )
        r = _run_in(repo, "test-evidence", "record")
        assert r.returncode == 2
        assert "could not launch" in r.stderr
        _assert_only_the_attempts_stub(repo)  # no partial multi-environment evidence

    def test_from_counts_rejected_with_declared_list(self, tmp_path):
        repo = self._repo(
            tmp_path, "countsreject",
            "test_commands:\n  - python3 a.py {junit_xml}\n",
        )
        r = _run_in(repo, "test-evidence", "record",
                    "--from-counts", "passed=1", "failed=0", "skipped=0")
        assert r.returncode == 2
        assert "--from-junit" in r.stderr  # redirected to the machine-backed ramp


    def test_flow_style_list_refused_not_silently_ignored(self, tmp_path):
        # The natural-but-unsupported spelling must refuse loudly — silently
        # degrading to the interpreter fallback could persist GREEN
        # partial-environment evidence for an invocation nobody declared.
        repo = self._repo(
            tmp_path, "flowstyle",
            "test_commands: [python3 a.py {junit_xml}, python3 b.py {junit_xml}]\n",
        )
        r = _run_in(repo, "test-evidence", "record")
        assert r.returncode == 2
        assert "block sequence" in r.stderr
        assert not (repo / ".prawduct" / ".test-evidence.json").exists()

    def test_comment_lines_inside_list_do_not_truncate(self, tmp_path):
        # A full-line comment (even at column 0) between items must not end
        # the list — truncation would silently skip environments while the
        # record claimed full evidence.
        repo = self._repo(tmp_path, "commented")
        a = self._junit_script(repo, "backend", passed=3)
        b = self._junit_script(repo, "web", passed=2)
        (repo / ".prawduct" / "project-state.yaml").write_text(
            f"test_commands:\n  - {a}\n# the web half\n  - {b}\n"
        )
        r = _run_in(repo, "test-evidence", "record")
        assert r.returncode == 0, r.stderr
        ev = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert ev["passed"] == 5

    def test_unparseable_report_persists_nothing(self, tmp_path):
        # The "unparseable report fails the whole record" half of the
        # no-partial-evidence guarantee, pinned.
        repo = self._repo(tmp_path, "garbage")
        a = self._junit_script(repo, "backend", passed=3)
        bad = repo / "run_bad.py"
        bad.write_text(
            "import sys, pathlib\n"
            "pathlib.Path(sys.argv[1]).write_text('this is not xml')\n"
        )
        (repo / ".prawduct" / "project-state.yaml").write_text(
            f"test_commands:\n  - {a}\n  - python3 {bad} {{junit_xml}}\n"
        )
        r = _run_in(repo, "test-evidence", "record")
        assert r.returncode == 2
        assert "could not parse" in r.stderr
        _assert_only_the_attempts_stub(repo)

    def test_repeated_from_junit_aggregates(self, tmp_path):
        # The ingest on-ramp scales with test_commands: run each command
        # yourself, ingest every report in one record.
        repo = self._repo(tmp_path, "multijunit")
        r1 = repo / "a.xml"
        r1.write_text('<testsuite name="a" tests="3" failures="0" errors="0" '
                      'skipped="0" time="1.0"/>')
        r2 = repo / "b.xml"
        r2.write_text('<testsuite name="b" tests="2" failures="1" errors="0" '
                      'skipped="0" time="1.0"/>')
        r = _run_in(repo, "test-evidence", "record",
                    "--from-junit", str(r1), "--from-junit", str(r2))
        assert r.returncode == 1, r.stderr  # a failure in any report
        ev = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert ev["passed"] == 4 and ev["failed"] == 1
        assert str(r1) in ev["command"] and str(r2) in ev["command"]
        # the caller's reports are never deleted
        assert r1.exists() and r2.exists()


    def test_anomalous_block_lines_refuse_whole_declaration(self, tmp_path):
        # A bare dash or a wrapped command's continuation line makes the WHOLE
        # declaration unparseable (loud exit 2) — never a partial list that
        # silently skips environments.
        for name, state in (
            ("baredash", "test_commands:\n  - python3 a.py {junit_xml}\n  -\n  - python3 b.py {junit_xml}\n"),
            ("wrapped", "test_commands:\n  - python3 a.py\n    {junit_xml}\n"),
        ):
            repo = self._repo(tmp_path, name, state)
            r = _run_in(repo, "test-evidence", "record")
            assert r.returncode == 2, f"{name}: {r.stderr}"
            assert "block sequence" in r.stderr, name
            assert not (repo / ".prawduct" / ".test-evidence.json").exists(), name
