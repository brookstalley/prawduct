"""`test-status` tells a run in progress from one that died, and can wait (#1178).

Since #679 the recorder voids the standing record before the suite runs, so
while a run is in flight every reader sees stale — the same answer an abandoned
or failed run gives — and an agent that sees stale starts a second suite on top
of the first. The void now carries `in_progress` (the recorder's pid, host,
start time and command), and `test-status` reports three states:

* **running** — the recorder is alive on this host: wait, do not re-run;
* **stale (interrupted)** — the recorder is gone and no record landed;
* stale / current, as before.

`test-status --wait [--timeout N]` blocks until the run lands or its recorder
dies, then prints the final verdict; a timeout exits 75 (EX_TEMPFAIL: the run is
still going, ask again). Pinned at the CLI with a REAL recorder process: a
declared command that blocks until the test releases it.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "plugin"))

from test_plugin_runtime import HOOK, ROOT, _git, _run_in  # noqa: E402

from lib import clock, gates, record_progress  # noqa: E402
from _hook_inproc import EXITED_PID, process_table, stub_children
from conftest import TEST_NOW_EPOCH, scrubbed_env

_GREEN = (
    '<testsuites><testsuite name="s" time="{time}">'
    '<testcase classname="c" name="ok"/></testsuite></testsuites>'
)

#: A declared test command that announces its pid, then blocks until the test
#: creates `release` (or two minutes pass), then writes a green report.
_BLOCKING_RUNNER = '''\
import os, sys, time
from pathlib import Path
Path("runner.pid").write_text(str(os.getpid()))
deadline = time.time() + 120
while not Path("release").exists() and time.time() < deadline:
    time.sleep(0.05)
Path(sys.argv[1]).write_text(%r)
''' % _GREEN.format(time="1.0")


def _env(repo: Path) -> dict:
    home = repo.parent / "_home"
    home.mkdir(exist_ok=True)
    return scrubbed_env(
        home,
        CLAUDE_PROJECT_DIR=str(repo),
        CLAUDE_PLUGIN_ROOT=str(ROOT),
        PATH=os.environ.get("PATH", "/usr/bin:/bin"),
    )


def _popen(repo: Path, *args: str) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, str(HOOK), *args], env=_env(repo),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )


def _evidence(repo: Path) -> dict:
    return json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())


def _repo(tmp_path: Path, prior_time: str = "42.0") -> Path:
    """A repo with a green record whose run took `prior_time` seconds, and a
    declared command that blocks until released."""
    repo = tmp_path / "repo"
    (repo / ".prawduct").mkdir(parents=True)
    (repo / "runner.py").write_text(_BLOCKING_RUNNER)
    (repo / ".prawduct" / "project-state.yaml").write_text(
        f"test_command: {sys.executable} runner.py {{junit_xml}}\n"
    )
    _git(repo, "init", "-b", "main")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "c1")
    (repo / ".prawduct" / ".session-start").write_text("2000-01-01T00:00:00Z")
    seed = repo / "seed.xml"
    seed.write_text(_GREEN.format(time=prior_time))
    res = _run_in(repo, "test-evidence", "record", "--from-junit", str(seed))
    assert res.returncode == 0, res.stderr
    assert _run_in(repo, "test-status").returncode == 0, "control: the seed reads current"
    return repo


def _until(predicate, timeout: float = 30.0, what: str = "condition") -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.05)
    raise AssertionError(f"timed out waiting for {what}")


def _start_run(repo: Path) -> subprocess.Popen:
    recorder = _popen(repo, "test-evidence", "record")
    _until(lambda: (repo / "runner.pid").exists(), what="the runner to start")
    assert "in_progress" in _evidence(repo), "the void must carry in_progress before the run"
    return recorder


def _stop_runner(repo: Path) -> None:
    try:
        os.kill(int((repo / "runner.pid").read_text()), signal.SIGKILL)
    except (OSError, ValueError):
        pass


#: What a test that starts a real recorder declares: a child that no in-process stand-in models,
#: whose pid the gates probe through the process table.
_REAL_RECORDER = pytest.mark.uncacheable(
    "its subject is a real test-evidence recorder, run as a child and probed through the process table"
)


@pytest.fixture
def running(tmp_path):
    repo = _repo(tmp_path)
    recorder = _start_run(repo)
    yield repo, recorder
    if recorder.poll() is None:
        (repo / "release").touch()
        try:
            recorder.wait(timeout=60)
        except subprocess.TimeoutExpired:
            recorder.kill()
            recorder.wait()
    _stop_runner(repo)


class TestThreeStates:
    @_REAL_RECORDER
    def test_a_live_run_reads_as_running_not_stale(self, running):
        repo, recorder = running
        res = _run_in(repo, "test-status")
        first = res.stdout.splitlines()[0]
        assert res.returncode == 1, res.stdout
        assert first.startswith("running:"), first
        assert "wait" in first and "test-status --wait" in first
        assert f"pid {recorder.pid}" in first

        (repo / "release").touch()
        assert recorder.wait(timeout=60) == 0, recorder.stderr.read()
        landed = _evidence(repo)
        assert "in_progress" not in landed and "void" not in landed
        assert _run_in(repo, "test-status").returncode == 0

    @_REAL_RECORDER
    def test_a_killed_recorder_reads_as_interrupted(self, running):
        repo, recorder = running
        recorder.send_signal(signal.SIGKILL)
        recorder.wait(timeout=30)
        _stop_runner(repo)
        res = _run_in(repo, "test-status")
        first = res.stdout.splitlines()[0]
        assert res.returncode == 1, res.stdout
        assert first.startswith("stale (interrupted):"), first
        assert "no longer running" in first

    @_REAL_RECORDER
    def test_the_void_and_its_recorder_are_dated_on_the_plugins_clock(self, running):
        """The void's `timestamp` is sorted against the store's test-run facts and
        `.session-start`, which the plugin's clock stamps, so it reads that clock. The
        in-progress stamp reads it too: `record_progress` ages it as an elapsed time against the
        OS's process age, so no wall-clock instant of its own is needed (it was the one stamp
        minted on the real clock, which made every in-process recorder test uncacheable)."""
        from conftest import suite_stamp

        repo, _ = running
        void = _evidence(repo)
        assert void["timestamp"] == suite_stamp()
        assert void["void"].startswith(f"record attempt at {suite_stamp()} ")
        assert void["in_progress"]["started_at"] == suite_stamp(), void["in_progress"]

    @_REAL_RECORDER
    def test_elapsed_and_the_estimate_are_shown(self, running):
        repo, _ = running
        first = _run_in(repo, "test-status").stdout.splitlines()[0]
        assert "elapsed" in first
        assert "42s" in first and "estimate" in first, first
        assert "%" not in first


@_REAL_RECORDER
def test_no_estimate_without_a_previous_duration(tmp_path):
    repo = _repo(tmp_path, prior_time="0")
    recorder = _start_run(repo)
    try:
        first = _run_in(repo, "test-status").stdout.splitlines()[0]
        assert first.startswith("running:") and "elapsed" in first
        assert "estimate" not in first, first
    finally:
        (repo / "release").touch()
        recorder.wait(timeout=60)


class TestTheGatesSayWait:
    """The verdict readers state the FINDING; the remedy — wait — comes once,
    from ``suite_remedy``, at whichever surface prints it.

    These used to assert "wait" inside the reason itself. That contract is
    renegotiated, not relaxed: every caller already appended the owner's remedy
    after the reason, so a reason that also carried it printed the remedy twice
    (`test-status --wait` … `test-status --wait`). The finding still names the
    run in progress, and never tells the reader to run the suite.
    """

    @_REAL_RECORDER
    def test_run_refusal_names_the_run_and_carries_no_remedy(self, running):
        repo, _ = running
        why = gates.run_refusal(_evidence(repo))
        assert "in progress" in why
        assert "test-status --wait" not in why and "wait for it" not in why.lower()
        assert "Run the suite" not in why and "run the suite" not in why

    @_REAL_RECORDER
    def test_tests_are_current_names_the_run_and_carries_no_remedy(self, running):
        repo, _ = running
        current, reason, _clause = gates.tests_are_current(repo)
        assert current is False
        assert "in progress" in reason and "test-status --wait" not in reason

    @_REAL_RECORDER
    def test_suite_vouches_names_the_run_and_the_owner_says_wait(self, running):
        repo, _ = running
        vouches, reason = gates.suite_vouches_for_tree(repo)
        assert vouches is False and "in progress" in reason
        assert "test-status --wait" not in reason
        assert "test-status --wait" in gates.suite_remedy(repo).remedy

    @_REAL_RECORDER
    def test_the_composed_transfer_note_says_wait_once(self, running):
        """The transfer note as the gates compose it — the vouching reason
        plus the owner's step — names the wait exactly once."""
        repo, _ = running
        _vouches, reason = gates.suite_vouches_for_tree(repo)
        transfer = {"prior_fact_id": "rev-x", "files": ["a.py"], "reason": ""}
        note = gates.transfer_remedy(transfer, reason, suite_step=gates.suite_remedy(repo))
        assert note.count("test-status --wait") == 1, note
        assert "in progress" in note and "Run the suite" not in note, note

    @_REAL_RECORDER
    def test_test_status_says_wait_once(self, running):
        repo, _ = running
        first = _run_in(repo, "test-status").stdout.splitlines()[0]
        assert first.startswith("running:"), first
        assert first.count("test-status --wait") == 1, first

    def test_the_transfer_remedy_says_wait_not_rerun(self):
        transfer = {"prior_fact_id": "rev-x", "files": ["a.py"], "reason": ""}
        running = gates.SuiteStep(gates.SUITE_RUNNING, gates.WAIT_FOR_RUN)
        waiting = gates.transfer_remedy(transfer, "a suite run is in progress", suite_step=running)
        assert "wait" in waiting and "Run the suite" not in waiting
        control = gates.transfer_remedy(transfer, "stale")
        assert "Run the suite" in control
        interrupted = gates.SuiteStep(gates.SUITE_INTERRUPTED, gates.RUN_AND_RECORD)
        assert "Run the suite" in gates.transfer_remedy(transfer, "x", suite_step=interrupted)


class TestWait:
    @_REAL_RECORDER
    def test_wait_returns_when_the_record_lands(self, running):
        repo, _ = running
        waiter = _popen(repo, "test-status", "--wait", "--timeout", "120")
        time.sleep(1.0)
        assert waiter.poll() is None, "--wait returned while the run was still going"
        (repo / "release").touch()
        out, err = waiter.communicate(timeout=60)
        assert waiter.returncode == 0, out + err
        assert out.splitlines()[0].startswith("current"), out

    @_REAL_RECORDER
    def test_wait_returns_when_the_recorder_dies(self, running):
        repo, recorder = running
        waiter = _popen(repo, "test-status", "--wait", "--timeout", "120")
        time.sleep(1.0)
        started = time.monotonic()
        recorder.send_signal(signal.SIGKILL)
        recorder.wait(timeout=30)
        _stop_runner(repo)
        out, err = waiter.communicate(timeout=60)
        assert time.monotonic() - started < 30, "--wait did not notice the recorder died"
        assert waiter.returncode == 1, out + err
        assert out.splitlines()[0].startswith("stale (interrupted):"), out

    @_REAL_RECORDER
    def test_wait_honours_its_timeout(self, running):
        repo, _ = running
        started = time.monotonic()
        res = _run_in(repo, "test-status", "--wait", "--timeout", "2")
        assert res.returncode == 75, res.stdout + res.stderr
        assert 1.5 <= time.monotonic() - started < 30
        assert res.stdout.splitlines()[0].startswith("running:")
        assert "timed out" in res.stdout

    def test_wait_with_nothing_in_progress_answers_at_once(self, tmp_path):
        repo = _repo(tmp_path)
        res = _run_in(repo, "test-status", "--wait")
        assert res.returncode == 0, res.stdout + res.stderr

    @pytest.mark.parametrize("args", [
        ["--timeout", "5"],
        ["--wait", "--timeout"],
        ["--wait", "--timeout", "abc"],
        ["--wait", "--timeout", "0"],
        ["--wait", "--timeout", str(record_progress.WAIT_MAX_SECONDS + 1)],
        ["--bogus"],
    ])
    def test_a_bad_invocation_is_a_usage_error(self, tmp_path, args):
        repo = _repo(tmp_path)
        res = _run_in(repo, "test-status", *args)
        assert res.returncode == 2, (args, res.stdout, res.stderr)


#: What a test declares whose answer is the OS's own about a real child (alive, reused, zombie,
#: dead): no stand-in has that subject, and the stand-in's rows are checked against it here.
_REAL_PROCESS = pytest.mark.uncacheable(
    "its subject is the process table's answer about a real child: alive, reused, zombie or dead"
)


class TestTheRecorderProbe:
    def _stamp(self, pid: int, started_at: str, host: str | None = None) -> dict:
        return {"pid": pid, "started_at": started_at, "command": "x",
                "host": host or record_progress.this_host()}

    @staticmethod
    def _now() -> str:
        """The stamp a recorder starting now writes: on the plugin's clock, like the recorder's."""
        return clock.now_iso()

    @_REAL_PROCESS
    def test_a_live_process_is_running(self):
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        try:
            time.sleep(0.2)
            state, _ = record_progress.recorder_state(self._stamp(child.pid, self._now()))
            assert state == record_progress.RUNNING
        finally:
            child.kill()
            child.wait()

    @_REAL_PROCESS
    def test_a_reused_pid_is_not_the_recorder(self):
        """A live process that started AFTER the stamp cannot be the recorder
        that wrote it: the pid was reused."""
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        try:
            time.sleep(0.2)
            state, why = record_progress.recorder_state(
                self._stamp(child.pid, "2000-01-01T00:00:00Z")
            )
            assert state == record_progress.GONE, why
            assert "reused" in why
        finally:
            child.kill()
            child.wait()

    @_REAL_PROCESS
    def test_an_unreaped_zombie_is_gone(self):
        child = subprocess.Popen([sys.executable, "-c", "pass"])
        stamp = self._stamp(child.pid, self._now())
        _until(lambda: subprocess.run(
            ["ps", "-o", "stat=", "-p", str(child.pid)], capture_output=True, text=True
        ).stdout.strip().startswith("Z"), what="the child to exit")
        try:
            state, _ = record_progress.recorder_state(stamp)
            assert state == record_progress.GONE
        finally:
            child.wait()

    @_REAL_PROCESS
    def test_a_dead_pid_is_gone(self):
        child = subprocess.Popen([sys.executable, "-c", "pass"])
        child.wait()
        state, _ = record_progress.recorder_state(self._stamp(child.pid, self._now()))
        assert state == record_progress.GONE

    def test_another_host_cannot_be_checked(self):
        state, why = record_progress.recorder_state(
            self._stamp(os.getpid(), self._now(), host="some-other-host")
        )
        assert state == record_progress.ELSEWHERE and "some-other-host" in why


# =============================================================================
# Round 2 (Critic R-2/R-7, R-4, R-8; native review): every in-progress state has
# an end, every remedy comes from one owner, and a first run is announced too.
# =============================================================================


def _ts(seconds_ago: float = 0.0) -> str:
    return datetime.fromtimestamp(TEST_NOW_EPOCH - seconds_ago, timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


class TestAStampIsAgedOnThePluginsClock:
    """A recorder's stamp is dated by the plugin's clock, so its elapsed time and its bound read
    from the same clock. A stamp the hook wrote during the run is dated by the wall clock, after
    the pinned instant: its age is below zero and it reads as just begun."""

    def test_elapsed_is_measured_from_the_suite_clock(self):
        assert record_progress.progress({"started_at": _ts(300)}, None) == "elapsed 5m00s"

    def test_a_stamp_dated_after_the_pinned_instant_has_elapsed_nothing(self):
        assert record_progress.progress({"started_at": _AFTER_ANY_PROCESS_STARTED}, None) == "elapsed 0s"

    def test_the_bound_is_measured_from_the_suite_clock(self):
        bound = record_progress.unverified_bound(None)
        past, _ = record_progress._past_bound({"started_at": _ts(bound + 60)}, None)
        inside, _ = record_progress._past_bound({"started_at": _ts(60)}, None)
        after, _ = record_progress._past_bound({"started_at": _AFTER_ANY_PROCESS_STARTED}, None)
        assert (past, inside, after) == (True, False, False)


def _stamp_record(repo: Path, stamp: dict, *, duration: float = 42.0) -> dict:
    """A void record carrying `stamp`, in the shape `_void_test_evidence`
    writes, so every reader meets exactly what a recorder leaves."""
    record = {
        "timestamp": _ts(), "passed": 3, "failed": 0, "skipped": 0,
        "duration_seconds": duration, "command": "x", "verifier": "v",
        "tests_executed": [], "changes_referenced": [], "coverage_level": "referenced",
        "void": "record attempt at now (x) did not complete",
        "degraded": "record attempt did not complete",
        "in_progress": stamp,
    }
    path = repo / ".prawduct" / ".test-evidence.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record))
    return record


def _foreign(seconds_ago: float) -> dict:
    """A stamp written on another machine, whose processes this one cannot see."""
    return {"pid": os.getpid(), "host": "other-box", "machine": "machine-of-other-box",
            "started_at": _ts(seconds_ago), "command": "x"}


#: A stamp no live process started after. The OS dates a process's start by the real clock, which
#: the suite's clock is not, so a stamp for a process that is running now must not be dated from
#: the suite clock (the pid would read as reused by a later process); this one reads as just begun.
_AFTER_ANY_PROCESS_STARTED = "2999-01-01T00:00:00Z"


def _local(pid: "int | None" = None) -> dict:
    return {"pid": pid or os.getpid(), "host": record_progress.this_host(),
            "machine": record_progress.this_machine(), "started_at": _AFTER_ANY_PROCESS_STARTED,
            "command": "x"}


def _live_in_the_process_table(monkeypatch) -> dict:
    """This test process as the process table lists it, through the `ps` stand-in, so a stamp that
    names it is probed without a `ps` child. The returned dict is the table: drop the pid from it
    and the process reads as gone."""
    table = {os.getpid(): ("S", "01:00")}
    stub_children(monkeypatch, {"ps": process_table(table)})
    return table


@pytest.fixture(autouse=True)
def _fresh_probe_memo():
    record_progress.forget()
    yield
    record_progress.forget()


class TestAForeignStampHasAnEnd:
    """R-2/R-7: a stamp from another machine used to read as running forever,
    and every remedy said not to start another run."""

    def test_within_its_bound_it_reads_as_running_elsewhere(self):
        state, why = record_progress.recorder_state(_foreign(60), 42.0)
        assert state == record_progress.ELSEWHERE, why
        assert "other-box" in why

    def test_past_its_bound_it_reads_as_interrupted(self):
        bound = record_progress.unverified_bound(42.0)
        state, why = record_progress.recorder_state(_foreign(bound + 60), 42.0)
        assert state == record_progress.GONE, why
        assert "other-box" in why

    def test_the_bound_scales_with_the_last_run_and_has_a_floor(self):
        floor = record_progress.UNVERIFIED_FLOOR_SECONDS
        assert record_progress.unverified_bound(None) == floor
        assert record_progress.unverified_bound(0) == floor
        assert record_progress.unverified_bound(1.0) == floor
        long_run = floor  # a run as long as the floor gets several times it
        assert record_progress.unverified_bound(long_run) == (
            record_progress.UNVERIFIED_FACTOR * long_run
        )
        # The same age reads differently against a long and a short last run.
        age = floor + 120
        assert record_progress.recorder_state(_foreign(age), long_run)[0] == record_progress.ELSEWHERE
        assert record_progress.recorder_state(_foreign(age), 10.0)[0] == record_progress.GONE

    def test_an_undatable_foreign_stamp_is_interrupted(self):
        stamp = _foreign(0)
        stamp["started_at"] = "not a time"
        assert record_progress.recorder_state(stamp, 42.0)[0] == record_progress.GONE

    def test_the_refusal_names_when_waiting_ends_and_the_way_out(self, tmp_path):
        """The finding says when waiting stops; the way out is the remedy's,
        which ``suite_remedy`` owns and ``test-status`` prints after it."""
        record = _stamp_record(tmp_path, _foreign(60))
        why = gates.run_refusal(record)
        assert "other-box" in why
        assert "interrupted" in why, "the refusal must say when waiting stops"
        assert "if no run is going on other-box" in gates.suite_remedy(tmp_path).remedy
        line = _run_in(tmp_path, "test-status").stdout.splitlines()[0]
        assert line.count("if no run is going on other-box") == 1, line

    def test_past_the_bound_the_remedy_says_run_the_suite(self, tmp_path):
        record = _stamp_record(tmp_path, _foreign(10 * 3600))
        why = gates.run_refusal(record)
        assert "did not land" in why and "Run the suite" not in why, why
        step = gates.suite_remedy(tmp_path)
        assert step.state == gates.SUITE_INTERRUPTED
        assert "run the suite" in step.remedy and "do not start another" not in step.remedy

    def test_test_status_and_wait_end_on_an_old_foreign_stamp(self, tmp_path):
        repo = _repo(tmp_path)
        _stamp_record(repo, _foreign(10 * 3600))
        started = time.monotonic()
        res = _run_in(repo, "test-status", "--wait", "--timeout", "20")
        assert time.monotonic() - started < 15, "--wait waited on a stamp past its bound"
        assert res.returncode == 1, res.stdout + res.stderr
        assert res.stdout.splitlines()[0].startswith("stale (interrupted):"), res.stdout


class TestTheMachineNotTheHostnameDecidesWhereARunIs:
    def test_the_stamp_carries_a_machine_identity(self):
        assert record_progress.this_machine(), (
            "precondition: this platform yields a machine identity, or the "
            "hostname fallback is all that is tested here"
        )
        assert record_progress.stamp("x", _ts())["machine"] == record_progress.this_machine()

    def test_a_renamed_host_on_the_same_machine_is_checked_locally(self, monkeypatch):
        """macOS renames the host with the network; the machine is the same,
        so the pid is checked here rather than read as another host's run."""
        _live_in_the_process_table(monkeypatch)
        stamp = _local()
        stamp["host"] = "the-name-this-laptop-had-on-another-network"
        state, why = record_progress.recorder_state(stamp, 42.0)
        assert state == record_progress.RUNNING, why

    def test_a_dead_recorder_under_a_renamed_host_is_interrupted(self):
        stamp = _local(EXITED_PID)  # no process holds this pid
        stamp["host"] = "renamed"
        assert record_progress.recorder_state(stamp, 42.0)[0] == record_progress.GONE

    def test_a_stamp_without_a_machine_falls_back_to_the_hostname(self):
        stamp = _local()
        del stamp["machine"]
        stamp["host"] = "some-other-host"
        assert record_progress.recorder_state(stamp, 42.0)[0] == record_progress.ELSEWHERE


class TestOneProbePerVerdict:
    """Native finding: every verdict reader re-ran `ps` for the same stamp."""

    def test_the_readers_of_one_record_probe_the_recorder_once(self, tmp_path, monkeypatch):
        repo = _repo(tmp_path)
        _stamp_record(repo, _local())
        calls = []
        answer = process_table({os.getpid(): ("S", "01:00")})

        def counting(argv, stdin):
            calls.append(argv)
            return answer(argv, stdin)

        stub_children(monkeypatch, {"ps": counting})
        assert gates.tests_are_current(repo)[0] is False
        assert gates.suite_vouches_for_tree(repo)[0] is False
        assert gates.suite_remedy(repo).state == gates.SUITE_RUNNING
        assert len(calls) == 1, f"ps ran {len(calls)} times for one stamp"

    def test_forgetting_reprobes_so_a_wait_sees_the_recorder_die(self, monkeypatch):
        table = _live_in_the_process_table(monkeypatch)
        stamp = _local()
        assert record_progress.recorder_state(stamp)[0] == record_progress.RUNNING
        del table[os.getpid()]  # the recorder exits: the table no longer lists it
        assert record_progress.recorder_state(stamp)[0] == record_progress.RUNNING, (
            "control: within one verdict the memo answers"
        )
        record_progress.forget()
        assert record_progress.recorder_state(stamp)[0] == record_progress.GONE

    def test_wait_reprobes_each_poll(self, tmp_path, monkeypatch):
        repo = _repo(tmp_path)
        table = _live_in_the_process_table(monkeypatch)
        _stamp_record(repo, _local())
        # The recorder exits 1.5 s into the wait. The memo would keep answering "running" for as
        # long as the wait lasts, so only a probe asked again each poll sees the table change.
        exits = threading.Timer(1.5, table.pop, args=(os.getpid(),))
        exits.start()
        started = time.monotonic()
        try:
            rc = gates.test_status(repo, wait=True, timeout=20)
        finally:
            exits.cancel()
        assert rc == 1
        assert time.monotonic() - started < 15, "--wait never re-probed the recorder"


class TestAFirstRunIsAnnounced:
    """R-8: with no standing record the void wrote nothing, so a fresh
    worktree's first run was invisible and `--wait` returned at once."""

    def _fresh(self, tmp_path) -> Path:
        repo = tmp_path / "repo"
        (repo / ".prawduct").mkdir(parents=True)
        (repo / "runner.py").write_text(_BLOCKING_RUNNER)
        (repo / ".prawduct" / "project-state.yaml").write_text(
            f"test_command: {sys.executable} runner.py {{junit_xml}}\n"
        )
        _git(repo, "init", "-b", "main")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "c1")
        (repo / ".prawduct" / ".session-start").write_text("2000-01-01T00:00:00Z")
        assert not (repo / ".prawduct" / ".test-evidence.json").exists()
        return repo

    @_REAL_RECORDER
    def test_a_first_run_reads_as_running_and_never_vouches(self, tmp_path):
        repo = self._fresh(tmp_path)
        recorder = _start_run(repo)
        try:
            stub = _evidence(repo)
            assert gates.run_refusal(stub), "the stub must not vouch"
            ok, why = gates._validate_evidence_schema(stub)
            assert ok, why
            res = _run_in(repo, "test-status")
            assert res.returncode == 1
            assert res.stdout.splitlines()[0].startswith("running:"), res.stdout
            waiter = _popen(repo, "test-status", "--wait", "--timeout", "120")
            time.sleep(1.0)
            assert waiter.poll() is None, "--wait returned while the first run was going"
            (repo / "release").touch()
            out, err = waiter.communicate(timeout=60)
            assert waiter.returncode == 0, out + err
        finally:
            (repo / "release").touch()
            recorder.wait(timeout=60)
            _stop_runner(repo)
        landed = _evidence(repo)
        assert "in_progress" not in landed and "void" not in landed and landed["passed"] == 1

    @_REAL_RECORDER
    def test_a_killed_first_run_reads_as_interrupted(self, tmp_path):
        repo = self._fresh(tmp_path)
        recorder = _start_run(repo)
        recorder.send_signal(signal.SIGKILL)
        recorder.wait(timeout=30)
        _stop_runner(repo)
        first = _run_in(repo, "test-status").stdout.splitlines()[0]
        assert first.startswith("stale (interrupted):"), first

    @pytest.mark.parametrize("prior", ["{not json", "[1, 2]", '{"timestamp": "x"}'])
    @_REAL_RECORDER
    def test_an_unusable_prior_record_is_replaced_by_the_stub(self, tmp_path, prior):
        """Unreadable, not an object, or failing the schema: a void copied from
        any of them is refused before `in_progress` is read, so the run would be
        invisible exactly as with no record at all."""
        repo = self._fresh(tmp_path)
        (repo / ".prawduct" / ".test-evidence.json").write_text(prior)
        recorder = _start_run(repo)
        try:
            res = _run_in(repo, "test-status")
            assert res.stdout.splitlines()[0].startswith("running:"), res.stdout
        finally:
            (repo / "release").touch()
            recorder.wait(timeout=60)
            _stop_runner(repo)


class TestOneOwnerOfTheSuiteRemedy:
    """R-4: callers wrapped the verdict in their own 'run the suite', so a run
    in progress was told to start a second one."""

    def test_the_states(self, tmp_path, monkeypatch):
        _live_in_the_process_table(monkeypatch)
        repo = _repo(tmp_path)
        assert gates.suite_remedy(repo).state == gates.SUITE_NOT_CURRENT
        _stamp_record(repo, _local())
        step = gates.suite_remedy(repo)
        assert step.state == gates.SUITE_RUNNING
        assert "test-status --wait" in step.remedy and "test-evidence record" not in step.remedy
        _stamp_record(repo, _local(EXITED_PID))  # no process holds this pid
        step = gates.suite_remedy(repo)
        assert step.state == gates.SUITE_INTERRUPTED
        assert "test-evidence record" in step.remedy
        _stamp_record(repo, _foreign(60))
        step = gates.suite_remedy(repo)
        assert step.state == gates.SUITE_RUNNING and "other-box" in step.remedy

    def test_the_transfer_note_takes_its_wait_from_the_owner(self, tmp_path):
        repo = _repo(tmp_path)
        _stamp_record(repo, _foreign(60))
        step = gates.suite_remedy(repo)
        transfer = {"prior_fact_id": "rev-x", "files": ["a.py"], "reason": ""}
        note = gates.transfer_remedy(transfer, "r", suite_step=step)
        assert step.remedy in note and "if no run is going on other-box" in note

    @pytest.mark.parametrize("over, finding, remedy", [
        ({"degraded": "a worker died"}, "a worker died", "uncontended"),
        ({"failed": 2, "passed": 1}, "2 test(s) failing", "Fix the failing test(s)"),
        ({}, "predates session", "Run the suite and record it"),
    ])
    def test_test_status_joins_each_stale_finding_to_its_remedy_once(
        self, tmp_path, over, finding, remedy
    ):
        """``test-status`` is the one surface that prints the verdict whole, so
        it joins the finding to ``suite_remedy``'s clause — once. The readers
        return the finding alone; a reason that carried its own remedy printed
        it twice wherever a caller appended the owner's."""
        record = {
            "timestamp": "2001-01-01T00:00:00Z", "passed": 3, "failed": 0, "skipped": 0,
            "duration_seconds": 1.0, "command": "x", "verifier": "v",
            "tests_executed": [], "changes_referenced": [], "coverage_level": "referenced",
        } | over
        prawduct = tmp_path / ".prawduct"
        prawduct.mkdir()
        (prawduct / ".test-evidence.json").write_text(json.dumps(record))
        (prawduct / ".session-start").write_text("2002-01-01T00:00:00Z")
        res = _run_in(tmp_path, "test-status")
        assert res.returncode == 1, res.stdout + res.stderr
        line = res.stdout.splitlines()[0]
        assert line.startswith("stale:") and finding in line, line
        assert line.lower().count(remedy.lower()) == 1, line
        reason = gates.tests_are_current(tmp_path)[1]
        assert remedy.lower() not in reason.lower(), reason

    def test_a_degraded_transfer_note_says_uncontended_once(self, tmp_path):
        """The degraded finding no longer carries "run again, uncontended", so
        the transfer note takes that clause from the owner — once."""
        record = {
            "timestamp": _ts(), "passed": 3, "failed": 0, "skipped": 0,
            "duration_seconds": 1.0, "command": "x", "verifier": "v",
            "tests_executed": [], "changes_referenced": [], "coverage_level": "referenced",
            "degraded": "a worker died",
        }
        (tmp_path / ".prawduct").mkdir()
        (tmp_path / ".prawduct" / ".test-evidence.json").write_text(json.dumps(record))
        _vouches, reason = gates.suite_vouches_for_tree(tmp_path)
        step = gates.suite_remedy(tmp_path)
        assert step.state == gates.SUITE_DEGRADED
        transfer = {"prior_fact_id": "rev-x", "files": ["a.py"], "reason": ""}
        note = gates.transfer_remedy(transfer, reason, suite_step=step)
        assert "a worker died" in note and note.lower().count("uncontended") == 1, note
        control = gates.transfer_remedy(transfer, reason)
        assert "uncontended" not in control.lower(), control

    def test_the_stash_route_carries_the_owners_clause_too(self, tmp_path):
        """With suite-coupled paths uncommitted, the transfer note takes its
        stash-run-pop route — which returned before the failing/degraded clause
        was consulted, so a red or contended saved run was told only "run the
        suite" and looped on a refusing gate."""
        transfer = {"prior_fact_id": "rev-x", "files": ["a.py"], "reason": ""}
        for state, remedy, must in (
            (gates.SUITE_DEGRADED, f"{gates.RUN_AND_RECORD}, uncontended", "uncontended"),
            (gates.SUITE_FAILING, f"fix the failing test(s), then {gates.RUN_AND_RECORD}",
             "fix the failing test"),
        ):
            step = gates.SuiteStep(state, remedy)
            note = gates.transfer_remedy(transfer, "r", ["a.py"], suite_step=step)
            assert "git stash push" in note and note.lower().count(must) == 1, note
        control = gates.transfer_remedy(transfer, "r", ["a.py"])
        assert "git stash push" in control and "uncontended" not in control.lower(), control
        assert "run the suite" in control, control

    def test_the_skill_and_review_cycle_rows_defer_to_the_printed_remedy(self):
        for rel in ("skills/critic/SKILL.md", "skills/critic/review-cycle.md"):
            text = " ".join((ROOT / rel).read_text(encoding="utf-8").split())
            assert "the suite runs, then this mode again" not in text, rel
            assert "run the suite, then this mode again" not in text, rel
            at = text.index("**exit 7**") if "**exit 7**" in text else text.index("| **7** |")
            row = text[at:at + 260]
            assert "printed" in row, (rel, row)


class TestTheCriticKnowsARunInFlight:
    """A suite in flight is not a defect, and the Critic protocol said it was.

    ``test-status`` exits 1 on ``running:`` as on ``stale:``, and
    ``verify-coverage`` exits 1 on a record attempt's void, so every Critic
    surface that read "exit 1 = stale" or "other exit-1 → BLOCKING" graded a
    run that had not landed yet as a WARNING or a BLOCKING finding. Each of the
    three carriers is pinned at the bullet (or step) that rates the command, so
    a row reworded in one of them reds here; the remedy it names (``--wait``)
    must be one the reader's grants admit.
    """

    _CARRIERS = (
        "skills/critic/goals-1-3.md",
        "skills/critic/review-protocol.md",
        "skills/critic/SKILL.md",
    )

    @staticmethod
    def _line(rel: str, needle: str) -> str:
        lines = [ln for ln in (ROOT / rel).read_text(encoding="utf-8").splitlines()
                 if needle in ln]
        assert len(lines) == 1, (rel, needle, lines)
        return lines[0]

    @pytest.mark.parametrize("rel", _CARRIERS)
    def test_the_test_status_row_says_a_running_suite_is_not_a_finding(self, rel):
        row = self._line(rel, "run `prawduct-hook test-status`" if rel.endswith("SKILL.md")
                         else "prawduct-hook test-status`:")
        assert "`running:`" in row, (rel, row)
        assert "never a finding" in row, (rel, row)
        assert "--wait" in row, (rel, row)
        assert "exit code is the *only* freshness signal" not in row, (rel, row)

    @pytest.mark.parametrize("rel", _CARRIERS[:2])
    def test_the_verify_coverage_row_excepts_a_running_void(self, rel):
        row = self._line(rel, "run `prawduct-hook verify-coverage`")
        assert "(running)" in row and "not a finding" in row, (rel, row)
        assert "→ **BLOCKING** with the diagnostic" in row, "the control: other exit-1 still blocks"

    @staticmethod
    def _bash_patterns(text: str, field: str) -> list:
        import re  # noqa: PLC0415
        line = re.search(rf"^{field}:(.*)$", text, re.M).group(1)
        return [t.strip()[len("Bash("):-1] for t in line.split(",")
                if t.strip().startswith("Bash(") and t.strip().endswith(")")]

    @pytest.mark.parametrize("rel, field", [
        ("skills/critic/SKILL.md", "allowed-tools"),
        ("agents/critic-reviewer.md", "tools"),
    ])
    def test_the_grants_admit_the_wait(self, rel, field):
        import fnmatch  # noqa: PLC0415
        patterns = self._bash_patterns((ROOT / rel).read_text(encoding="utf-8"), field)
        assert patterns, rel
        for cmd in ("prawduct-hook test-status", "prawduct-hook test-status --wait",
                    "prawduct-hook test-status --wait --timeout 300"):
            assert any(fnmatch.fnmatchcase(cmd, p) for p in patterns), (rel, cmd)
        assert not any(fnmatch.fnmatchcase("prawduct-hook test-evidence record", p)
                       for p in patterns), "the control: recording stays ungranted"
