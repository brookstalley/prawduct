"""Fixtures for the Codex adapter's entry-point tests, imported by the test modules by name.

(Not a `conftest.py`: that name is `tests/conftest.py`'s, which tests import `suite_now` from.)

The entry points run through :func:`_hook_inproc.run_python`, so the adapter and the canonical
plugin scripts it starts run in this process and the only children are the vouched git ones. They
run from a copy of the source layout made outside any repository: the canonical banner reads
`git status` of the plugin's own checkout for its provenance segment, a read of the live
checkout that no test here is about.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from _hook_inproc import run_python, stub_children

REPO = Path(__file__).resolve().parents[2]

_FRESH_CHILD = Path(__file__).with_name("_as_fresh_child.py")


@pytest.fixture(scope="session")
def source_copy(tmp_path_factory) -> Path:
    """A copy of this checkout's `adapters/codex/` and `plugin/` laid out as in a source
    checkout (`<root>/adapters/codex`, `<root>/plugin`), outside any repository."""
    root = tmp_path_factory.mktemp("codex-source-layout")
    skip = shutil.ignore_patterns("__pycache__", ".pytest_cache")
    shutil.copytree(REPO / "adapters" / "codex", root / "adapters" / "codex", ignore=skip)
    shutil.copytree(REPO / "plugin", root / "plugin", ignore=skip)
    return root


@pytest.fixture
def adapter(source_copy) -> Path:
    return source_copy / "adapters" / "codex"


@pytest.fixture
def plugin(source_copy) -> Path:
    return source_copy / "plugin"


@pytest.fixture
def run_adapter():
    """`run_python` for an adapter script, run as a fresh interpreter would run it
    (`_as_fresh_child.py`): the script finds only the plugin it resolves."""
    def run(script, *args, **kwargs):
        return run_python(_FRESH_CHILD, str(script), *args, **kwargs)

    return run


@pytest.fixture
def codex_is_pinned(monkeypatch):
    """`codex --version` answers the pinned version: no test here is about the real binary."""
    stub_children(monkeypatch, {"codex": lambda argv, stdin: (0, "codex-cli 0.156.1\n", "")})
