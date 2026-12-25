"""Pins the guards `tests/conftest.py` carries.

* #750: pytest outside the repo `.venv` warns, naming the expected path and the interpreter in use.
  Warn rather than fail (decided): CI installs into its own interpreter and must keep passing.
* #860: `@pytest.mark.non_root` skips a test whose fixture removes its own access under root,
  one shared mechanism instead of a decorator copied into each module.
* A test whose code writes to a fact `evidence.read_facts` gave it fails: the dicts are shared.
"""

from __future__ import annotations

import json
import os
import re
import stat
from pathlib import Path

import pytest

import conftest

REPO = Path(__file__).resolve().parent.parent


class TestVenvWarning:
    def test_out_of_venv_interpreter_warns_naming_both_paths(self, tmp_path: Path):
        msg = conftest.venv_warning("/usr/local/pyenv", "/usr/local/pyenv/bin/python", tmp_path, {})
        assert msg is not None
        assert str((tmp_path / ".venv").resolve()) in msg
        assert "/usr/local/pyenv/bin/python" in msg

    def test_interpreter_inside_the_venv_is_silent(self, tmp_path: Path):
        (tmp_path / ".venv").mkdir()
        assert conftest.venv_warning(str(tmp_path / ".venv"), "x", tmp_path, {}) is None

    def test_ci_and_explicit_opt_out_are_silent(self, tmp_path: Path):
        assert conftest.venv_warning("/elsewhere", "x", tmp_path, {"CI": "true"}) is None
        assert conftest.venv_warning("/elsewhere", "x", tmp_path, {"PRAWDUCT_ALLOW_ANY_PYTHON": "1"}) is None


@pytest.fixture
def drops():
    """The observer's record for this test, emptied afterwards: the drops a
    test below makes on purpose are its subject, not a claim about itself."""
    conftest._ACCESS_DROPS.clear()
    yield conftest._ACCESS_DROPS
    conftest._ACCESS_DROPS.clear()


class TestNonRootMarker:
    """Which tests need `non_root` is observed as they run: every `chmod` test
    code makes is judged by the mode against the path it is applied to."""

    @pytest.mark.parametrize(
        "kind, mode, dropped",
        [
            ("dir", 0o500, True),   # read-only directory
            ("dir", 0o600, True),   # cannot be entered
            ("dir", 0o000, True),
            ("dir", 0o755, False),
            ("file", 0o400, True),  # read-only file
            ("file", 0o000, True),
            ("file", 0o600, False),  # a file needs no search bit
            ("file", 0o644, False),
        ],
    )
    def test_a_mode_is_judged_against_what_it_is_applied_to(self, tmp_path, drops, kind, mode, dropped):
        target = tmp_path / "target"
        target.mkdir() if kind == "dir" else target.write_text("x")
        try:
            target.chmod(mode)
            assert bool(drops) is dropped, drops
        finally:
            target.chmod(0o700)

    def test_every_route_test_code_takes_is_seen(self, tmp_path, drops):
        """`Path.chmod`, `os.chmod` with the mode in a variable or as a keyword,
        and a helper calling a helper: one observer at the call sees them all."""
        target = tmp_path / "d"
        target.mkdir()
        mode = stat.S_IRUSR | stat.S_IXUSR

        def inner(p):
            os.chmod(p, mode=mode)

        def outer(p):
            inner(p)

        try:
            os.chmod(target, mode)
            outer(target)
            target.chmod(0)
            assert len(drops) == 3, drops
        finally:
            target.chmod(0o700)

    def test_a_drop_made_by_code_outside_the_tests_is_not_the_tests_claim(self, tmp_path, drops):
        """A product function a test exercises may lock a file down on purpose;
        only a test's own fixture makes the test depend on the refusal."""
        target = tmp_path / "f"
        target.write_text("x")
        code = compile("import os\ndef lock(p):\n    os.chmod(p, 0o400)\n", "/elsewhere/product.py", "exec")
        scope: dict = {}
        exec(code, scope)
        try:
            scope["lock"](target)
            assert drops == []
        finally:
            target.chmod(0o600)

    @pytest.mark.parametrize("marked, fails", [(False, True), (True, False)])
    def test_an_unmarked_drop_fails_the_test_and_names_the_mark(self, marked, fails):
        class Item:
            nodeid = "tests/test_x.py::test_x"

            def get_closest_marker(self, name):
                return object() if name == "non_root" and marked else None

        failure = conftest.access_drop_failure(Item(), ["/tmp/x -> 0o500"])
        assert (failure is not None) is fails
        if fails:
            assert "@pytest.mark.non_root" in failure and "/tmp/x -> 0o500" in failure
        assert conftest.access_drop_failure(Item(), []) is None

    @pytest.mark.parametrize("marked", [False, True])
    def test_teardown_is_where_an_unmarked_drop_fails(self, drops, marked):
        """The wiring, not only the message: the teardown hook turns a recorded
        drop into a failure for an unmarked test, passes a marked one, and
        leaves no record behind for the next test."""

        class Item:
            nodeid = "tests/test_x.py::test_x"

            def get_closest_marker(self, name):
                return object() if name == "non_root" and marked else None

        hook = conftest.pytest_runtest_teardown(Item(), None)
        next(hook)
        drops.append("/tmp/x -> 0o500")
        if marked:
            with pytest.raises(StopIteration):
                hook.send(None)
        else:
            with pytest.raises(pytest.fail.Exception, match="non_root"):
                hook.send(None)
        assert drops == []

    def test_the_marker_is_the_only_root_skip(self):
        """One mechanism: a hand-written uid check is a second copy of the rule,
        and nothing ties it to the tests that need it."""
        copies = [
            str(path.relative_to(REPO)) for path in sorted((REPO / "tests").rglob("test_*.py"))
            if path != Path(__file__) and re.search(r"\bget(e)?uid\(", path.read_text())
        ]
        assert copies == []

    @pytest.mark.parametrize("euid, skipped", [(0, True), (1000, False)])
    def test_non_root_test_is_skipped_only_under_root(self, monkeypatch, euid: int, skipped: bool):
        class Item:
            path = REPO / "tests" / "test_x.py"

            def __init__(self, marked: bool):
                self.marked, self.added = marked, []

            def get_closest_marker(self, name):
                return object() if name == "non_root" and self.marked else None

            def add_marker(self, mark):
                self.added.append(mark.name)

        class Config:
            rootpath = REPO

        monkeypatch.setattr(os, "geteuid", lambda: euid)
        marked, plain = Item(True), Item(False)
        conftest.pytest_collection_modifyitems(Config(), [marked, plain])
        assert ("skip" in marked.added) is skipped
        assert "skip" not in plain.added


class TestStoreFactsAreReadOnly:
    """`evidence.read_facts` shares its fact dicts between callers, so a test whose code writes
    to one fails when it ends."""

    class Item:
        nodeid = "tests/test_x.py::test_x"

        def get_closest_marker(self, name):
            return None

    @pytest.fixture
    def read(self, tmp_path, monkeypatch):
        """Reads a store of its own by name. The process's kept parse is put back afterwards, so
        a write made here on purpose is judged by the hook under test and not by the real one."""
        from lib import evidence

        monkeypatch.setattr(evidence, "_kept_parse", None)
        monkeypatch.setattr(evidence, "store_path", lambda name: tmp_path / name)
        conftest.watch_store_parses()  # a test alone in its process loads the module just now
        for name in ("one", "two"):
            fact = {"schema": 1, "kind": "review", "id": f"r-{name}", "body": {"findings": [{}]}}
            (tmp_path / name).write_text(json.dumps(fact) + "\n")
        yield lambda name: evidence.read_facts(name)["facts"]
        conftest._STORE_PARSES.clear()

    @pytest.mark.parametrize("read_after", [None, "one", "two"])
    def test_a_write_to_a_shared_fact_fails_the_test_that_made_it(self, read, read_after):
        hook = conftest.pytest_runtest_teardown(self.Item(), None)
        next(hook)
        read("one")[0]["body"]["findings"][0]["severity"] = "NOTE"
        if read_after:
            read(read_after)  # the same store again, or another that takes the kept parse's place
        with pytest.raises(pytest.fail.Exception, match="review r-one"):
            hook.send(None)
        assert conftest._STORE_PARSES == []

    def test_reading_and_rebuilding_pass(self, read):
        hook = conftest.pytest_runtest_teardown(self.Item(), None)
        next(hook)
        facts = read("one")
        facts.append({**facts[0], "id": "a copy"})
        with pytest.raises(StopIteration):
            hook.send(None)


class TestLiveCollectorGuard:
    """The suite-wide refusal of the deployed collector, which reads the host from the
    endpoint's own import-free module rather than importing the client (the client's reach
    would be in every test's closure)."""

    def test_the_guard_and_the_client_read_one_endpoint(self):
        import ast
        from urllib.parse import urlsplit

        from lib import collector_endpoint, contribution

        assert contribution.COLLECTOR_ENDPOINT is collector_endpoint.COLLECTOR_ENDPOINT
        host = urlsplit(collector_endpoint.COLLECTOR_ENDPOINT).hostname
        assert host, "no collector is pinned; the guard has nothing to refuse"
        assert conftest.LIVE_COLLECTOR_HOST == host
        # The reason the address has its own module: the guard's import must stay a leaf.
        tree = ast.parse(Path(collector_endpoint.__file__).read_text(encoding="utf-8"))
        assert not [node for node in ast.walk(tree)
                    if isinstance(node, (ast.Import, ast.ImportFrom))
                    and getattr(node, "module", None) != "__future__"]

    def test_every_urllib_route_to_the_host_is_refused_and_others_pass(self, monkeypatch):
        """Over a stand-in for the real `open`, so a broken guard reaches no network: the
        live host is refused before the stand-in is called, by string URL and by Request,
        through `urlopen` and through a built opener; another host reaches it."""
        import urllib.request

        reached = []
        monkeypatch.setattr(
            urllib.request.OpenerDirector, "open",
            lambda self, fullurl, *a, **k: reached.append(
                fullurl if isinstance(fullurl, str) else fullurl.full_url
            ),
        )
        conftest.refuse_live_collector(monkeypatch)
        live = f"https://{conftest.LIVE_COLLECTOR_HOST}/v1/report"
        for call in (
            lambda: urllib.request.urlopen(live),
            lambda: urllib.request.build_opener().open(urllib.request.Request(live, data=b"{}")),
        ):
            with pytest.raises(AssertionError, match="live collector"):
                call()
        assert reached == []
        urllib.request.build_opener().open("http://127.0.0.1:9/v1/report")
        assert reached == ["http://127.0.0.1:9/v1/report"]
