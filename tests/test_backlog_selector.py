"""``lib/backlog_selector`` — the one owner of "which backlog backend is live".

Two halves. The decision itself, through both front doors (a loaded
``ProjectState`` and the file read directly). And the ownership guard: no other
shipped module reads ``backlog_service_repo`` or ``backlog_backend`` by name,
because a reader that decides for itself is how a new backend gets missed.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from conftest import plugin_python_sources  # noqa: E402
from lib import backlog_selector as sel
from lib.advisory_store import ProjectState

REPO_ROOT = Path(__file__).resolve().parents[1]
PLUGIN_ROOT = REPO_ROOT / "plugin"
KEYS = (sel.SERVICE_REPO_KEY, sel.BACKEND_KEY)


# --- the decision -------------------------------------------------------------

CASES = [
    # (state, backend, issues_repo, markdown_declared_permanent)
    ({}, sel.MARKDOWN, None, False),
    ({"backlog_service_repo": "acme/backlog"}, sel.ISSUES, "acme/backlog", False),
    ({"backlog_backend": "markdown"}, sel.MARKDOWN, None, True),
    # #197's precedence: a cutover after the declaration wins.
    ({"backlog_backend": "markdown", "backlog_service_repo": "acme/backlog"}, sel.ISSUES, "acme/backlog", True),
    ({"backlog_service_repo": ""}, sel.MARKDOWN, None, False),
]


@pytest.mark.parametrize("data,backend,repo,permanent", CASES)
def test_state_front_door(data, backend, repo, permanent):
    state = ProjectState(data)
    assert sel.backend(state) == backend
    assert sel.markdown_is_live(state) == (backend == sel.MARKDOWN)
    assert sel.issues_repo(state) == repo
    assert sel.markdown_declared_permanent(state) == permanent


def _state_file(tmp_path: Path, data: dict) -> Path:
    path = tmp_path / "project-state.yaml"
    path.write_text("".join(f"{k}: {v}\n" for k, v in data.items()), encoding="utf-8")
    return path


@pytest.mark.parametrize("data,backend,repo,_permanent", CASES[:4])
def test_file_front_door_agrees(tmp_path, data, backend, repo, _permanent):
    path = _state_file(tmp_path, data)
    assert sel.backend_at(path) == backend
    assert sel.issues_repo_at(path) == repo


def test_file_front_door_reads_yaml_null_as_unset(tmp_path):
    path = _state_file(tmp_path, {"backlog_service_repo": "null"})
    assert sel.backend_at(path) == sel.MARKDOWN
    assert sel.issues_repo_at(path) is None


def test_missing_file_is_markdown(tmp_path):
    assert sel.backend_at(tmp_path / "absent.yaml") == sel.MARKDOWN


def test_configured_repo_is_returned_whatever_the_backend(tmp_path):
    path = _state_file(tmp_path, {"backlog_service_repo": "acme/backlog"})
    assert sel.configured_repo_at(path) == "acme/backlog"
    assert sel.configured_repo_at(tmp_path / "absent.yaml") is None


# --- the ownership guard ------------------------------------------------------

# The onboarding writer reports what it recorded under the key's own name. Those
# are fields of its result, not reads of project state, so they are pinned by
# count: a new occurrence in that file fails here and gets looked at.
REPORT_FIELD_OCCURRENCES = {"lib/init_product.py": 4}


def _key_literals(source: str) -> int:
    """How many string constants in ``source`` are exactly one of the keys."""
    tree = ast.parse(source)
    return sum(
        1
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in KEYS
    )


def _scan() -> dict[str, int]:
    found = {}
    for path in plugin_python_sources():
        count = _key_literals(path.read_text(encoding="utf-8"))
        if count:
            found[path.relative_to(PLUGIN_ROOT).as_posix()] = count
    return found


def test_no_module_but_the_selector_names_the_keys():
    found = _scan()
    owner = found.pop("lib/backlog_selector.py", 0)
    # The scan must reach the owner, or a green here means it read nothing.
    assert owner == len(KEYS), f"the scan did not find the selector's own keys: {owner}"
    assert found == REPORT_FIELD_OCCURRENCES, (
        "these modules read a backlog backend key by name instead of asking "
        f"lib/backlog_selector: {found}"
    )


def test_the_scan_covers_the_hook():
    scanned = {p.relative_to(PLUGIN_ROOT).as_posix() for p in plugin_python_sources()}
    assert "bin/prawduct-hook" in scanned


@pytest.mark.parametrize(
    "planted",
    [
        'state.get("backlog_service_repo")',
        "read_str_yaml_key(path, 'backlog_backend')",
        'KEY = "backlog_service_repo"',
    ],
)
def test_the_guard_catches_a_direct_read(planted):
    assert _key_literals(planted) == 1


def test_the_guard_ignores_prose_naming_the_key():
    assert _key_literals('"""Routes on ``backlog_service_repo``."""\nx = f"`backlog_backend` unset"') == 0
