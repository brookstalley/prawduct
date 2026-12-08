"""Pins the two guards `tests/conftest.py` carries for the developer's own environment.

* #750: pytest outside the repo `.venv` warns, naming the expected path and the interpreter in use.
  Warn rather than fail (decided): CI installs into its own interpreter and must keep passing.
* #860: `@pytest.mark.non_root` skips a test whose fixture removes its own access under root,
  one shared mechanism instead of a decorator copied into each module.
"""

from __future__ import annotations

import ast
import os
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


_STAT_NAMES = {name: getattr(stat, name) for name in dir(stat) if name.startswith("S_")}


def _drops_owner_access(node: ast.AST) -> bool:
    """Does ``node`` call ``chmod`` with a mode lacking owner read or write?

    Root walks through such a mode, so a test that needs it to refuse passes
    only for an ordinary user. Judged on modes written as literals or ``stat``
    constants; a computed one (``st_mode | S_IEXEC``, a saved mode put back)
    adds or restores access and is not judged.
    """
    for call in ast.walk(node):
        if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                and call.func.attr == "chmod" and call.args):
            continue
        on_os = isinstance(call.func.value, ast.Name) and call.func.value.id == "os"
        mode_node = call.args[-1] if on_os else call.args[0]
        try:
            mode = eval(compile(ast.Expression(mode_node), "<mode>", "eval"),
                        {"stat": stat, **_STAT_NAMES})
        except Exception:  # prawduct:allow prawduct/broad-except -- a mode the scan cannot evaluate is not judged
            continue
        if isinstance(mode, int) and mode & 0o600 != 0o600:
            return True
    return False


def _non_root(node: ast.AST) -> bool:
    return any("non_root" in ast.unparse(d) for d in getattr(node, "decorator_list", []))


def unmarked_access_tests(source: str) -> "tuple[list[str], list[str]]":
    """``(needing, unmarked)``: the tests in ``source`` whose fixture drops
    owner access — in their own body or through a module-level helper they call
    — and those of them carrying no ``non_root`` mark on the test, its class or
    the module."""
    tree = ast.parse(source)
    module_marked = any(
        isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "pytestmark" for t in n.targets)
        and "non_root" in ast.unparse(n.value)
        for n in tree.body
    )
    helpers = {
        f.name for f in tree.body
        if isinstance(f, ast.FunctionDef) and not f.name.startswith("test_") and _drops_owner_access(f)
    }
    needing: list[str] = []
    unmarked: list[str] = []

    def visit(body, cls=None):
        for node in body:
            if isinstance(node, ast.ClassDef):
                visit(node.body, node)
            elif isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                called = {c.func.id for c in ast.walk(node)
                          if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)}
                if not (_drops_owner_access(node) or called & helpers):
                    continue
                name = f"{cls.name}::{node.name}" if cls else node.name
                needing.append(name)
                if not (_non_root(node) or (cls is not None and _non_root(cls)) or module_marked):
                    unmarked.append(name)

    visit(tree.body)
    return needing, unmarked


class TestNonRootMarker:
    def test_every_test_whose_fixture_drops_its_own_access_carries_the_marker(self):
        """Root walks through a read-only or unreadable mode, so the refusal such a
        test asserts never happens there; the marker skips it under root."""
        needing: dict[str, list[str]] = {}
        unmarked: dict[str, list[str]] = {}
        for path in sorted((REPO / "tests").glob("test_*.py")):
            if path == Path(__file__):
                continue
            found, bare = unmarked_access_tests(path.read_text())
            if found:
                needing[path.name] = found
            if bare:
                unmarked[path.name] = bare
        # The scan must reach the class it polices, by both routes, or green means
        # it read nothing: a mode written as `stat` constants, and a helper.
        assert "TestAtomicWriteText::test_failed_replace_leaves_old_content" in needing.get(
            "test_atomic_state_writes.py", [])
        assert any(
            "permission_denied" in name for name in needing.get("test_gate_flags_fail_closed.py", [])
        )
        assert unmarked == {}

    @pytest.mark.parametrize(
        "source",
        [
            "@pytest.mark.non_root\nclass TestX:\n    def test_x(self, p):\n        p.chmod(0)\n",
            "pytestmark = [pytest.mark.non_root]\n\n\ndef test_x(p):\n    p.chmod(0)\n",
        ],
        ids=["class-mark", "module-mark"],
    )
    def test_a_mark_on_the_class_or_module_covers_its_tests(self, source):
        needing, unmarked = unmarked_access_tests(source)
        assert len(needing) == 1 and unmarked == []

    def test_the_marker_is_the_only_root_skip(self):
        """One mechanism: a hand-written `geteuid` skip is a second copy of the
        rule, and the guard above cannot see whether it covers the right tests."""
        copies = [
            path.name for path in sorted((REPO / "tests").glob("test_*.py"))
            if path != Path(__file__) and "geteuid" in path.read_text()
        ]
        assert copies == []

    @pytest.mark.parametrize(
        "body, needs",
        [
            ("    p.chmod(stat.S_IRUSR | stat.S_IXUSR)\n", True),
            ("    os.chmod(p, 0)\n", True),
            ("    p.chmod(0o555)\n", True),
            ("    p.chmod(0o755)\n", False),
            ("    p.chmod(p.stat().st_mode | stat.S_IEXEC)\n", False),
            ("    _deny(p)\n", True),
        ],
        ids=["stat-constants", "os-chmod-zero", "read-only-dir", "restore", "computed-add", "via-helper"],
    )
    def test_the_scan_judges_the_mode_not_its_spelling(self, body, needs):
        helper = "def _deny(p):\n    p.chmod(0o000)\n\n\n"
        source = f"{helper}def test_x(p):\n{body}"
        needing, unmarked = unmarked_access_tests(source)
        assert needing == (["test_x"] if needs else [])
        assert unmarked == needing
        marked_needing, marked_unmarked = unmarked_access_tests(
            f"{helper}@pytest.mark.non_root\ndef test_x(p):\n{body}"
        )
        assert marked_needing == needing and marked_unmarked == []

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
