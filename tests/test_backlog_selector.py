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
KEYS = (sel.SERVICE_REPO_KEY, sel.BACKEND_KEY, sel.TRACKER_KEY, sel.ITEM_URL_KEY)


# --- the decision -------------------------------------------------------------

CASES = [
    # (state, backend, issues_repo, markdown_declared_permanent)
    ({}, sel.MARKDOWN, None, False),
    ({"backlog_service_repo": "acme/backlog"}, sel.ISSUES, "acme/backlog", False),
    ({"backlog_backend": "markdown"}, sel.MARKDOWN, None, True),
    # #197's precedence: a cutover after the declaration wins.
    ({"backlog_backend": "markdown", "backlog_service_repo": "acme/backlog"}, sel.ISSUES, "acme/backlog", True),
    ({"backlog_service_repo": ""}, sel.MARKDOWN, None, False),
    # The selector picks: external wins over a repo left from an earlier cutover.
    ({"backlog_backend": "external", "backlog_service_repo": "acme/backlog"}, sel.EXTERNAL, None, False),
    ({"backlog_backend": "issues", "backlog_service_repo": "acme/backlog"}, sel.ISSUES, "acme/backlog", False),
    # Undeliverable declarations fall back to the inference (problems() names them).
    ({"backlog_backend": "issues"}, sel.MARKDOWN, None, False),
    ({"backlog_backend": "jira", "backlog_service_repo": "acme/backlog"}, sel.ISSUES, "acme/backlog", False),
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


@pytest.mark.parametrize("data,backend,repo,_permanent", [c for c in CASES if all(c[0].values())])
def test_file_front_door_agrees(tmp_path, data, backend, repo, _permanent):
    path = _state_file(tmp_path, data)
    assert sel.backend_at(path) == backend
    assert sel.issues_repo_at(path) == repo


def test_external_tracker_and_item_link():
    state = ProjectState({"backlog_backend": "external", "backlog_external_tracker": "Jira",
                          "backlog_external_item_url": "https://x.atlassian.net/browse/{key}"})
    assert sel.external_tracker(state) == "Jira"
    assert sel.external_item_url(state, "ABC-1") == "https://x.atlassian.net/browse/ABC-1"
    # Neither is answered for a backend that is not external.
    issues = ProjectState({"backlog_service_repo": "acme/b", "backlog_external_tracker": "Jira"})
    assert sel.external_tracker(issues) is None
    assert sel.external_item_url(issues, "ABC-1") is None


def test_external_tracker_at(tmp_path):
    path = _state_file(tmp_path, {"backlog_backend": "external", "backlog_external_tracker": "Jira"})
    assert sel.external_tracker_at(path) == "Jira"


@pytest.mark.parametrize(
    "data,needle",
    [
        ({"backlog_backend": "external"}, "backlog_external_tracker"),
        ({"backlog_backend": "issues"}, "backlog_service_repo"),
        ({"backlog_backend": "jira"}, "not a backend"),
    ],
)
def test_problems_name_what_is_missing(data, needle):
    found = sel.problems(ProjectState(data))
    assert len(found) == 1 and needle in found[0]


@pytest.mark.parametrize(
    "data",
    [{}, {"backlog_backend": "markdown"}, {"backlog_backend": "external", "backlog_external_tracker": "Jira"},
     {"backlog_backend": "issues", "backlog_service_repo": "a/b"}],
)
def test_no_problems_for_a_complete_declaration(data):
    assert sel.problems(ProjectState(data)) == []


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


#: The selector's exported names for the keys. Using one outside the selector
#: is the same direct read as spelling the key, one step removed.
KEY_NAMES = ("SERVICE_REPO_KEY", "BACKEND_KEY", "TRACKER_KEY", "ITEM_URL_KEY")


def _key_reads(source: str) -> int:
    """How many places in ``source`` name a key: a string constant that is
    exactly one of the keys, or a use of the selector's constant for one."""
    count = 0
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in KEYS:
            count += 1
        elif isinstance(node, ast.Attribute) and node.attr in KEY_NAMES:
            count += 1
        elif isinstance(node, ast.Name) and node.id in KEY_NAMES:
            count += 1
        elif isinstance(node, ast.alias) and node.name in KEY_NAMES:
            count += 1
    return count


def _scan(paths: list[Path]) -> dict[str, int]:
    found = {}
    for path in paths:
        count = _key_reads(path.read_text(encoding="utf-8"))
        if count:
            rel = path.relative_to(PLUGIN_ROOT) if path.is_relative_to(PLUGIN_ROOT) else path
            found[Path(rel).as_posix()] = count
    return found


def test_no_module_but_the_selector_names_the_keys():
    found = _scan(plugin_python_sources())
    # The scan must reach the owner, or a green here means it read nothing.
    assert found.pop("lib/backlog_selector.py", 0) > 0, "the scan never reached the selector"
    assert found == REPORT_FIELD_OCCURRENCES, (
        "these modules read a backlog backend key by name instead of asking "
        f"lib/backlog_selector: {found}"
    )


def test_a_read_planted_in_a_scanned_file_is_found(tmp_path):
    planted = tmp_path / "planted.py"
    planted.write_text('def f(state):\n    return state.get("backlog_service_repo")\n', encoding="utf-8")
    clean = tmp_path / "clean.py"
    clean.write_text("def f(state):\n    return backlog_selector.backend(state)\n", encoding="utf-8")
    found = _scan([*plugin_python_sources(), planted, clean])
    assert found.get(planted.as_posix()) == 1
    assert clean.as_posix() not in found


def test_the_scan_covers_the_hook():
    scanned = {p.relative_to(PLUGIN_ROOT).as_posix() for p in plugin_python_sources()}
    assert "bin/prawduct-hook" in scanned


@pytest.mark.parametrize(
    "planted",
    [
        'state.get("backlog_service_repo")',
        "read_str_yaml_key(path, 'backlog_backend')",
        'KEY = "backlog_service_repo"',
        "state.get(backlog_selector.SERVICE_REPO_KEY)",
        "from lib.backlog_selector import BACKEND_KEY",
    ],
)
def test_the_guard_catches_a_direct_read(planted):
    assert _key_reads(planted) >= 1


def test_the_guard_ignores_prose_naming_the_key():
    assert _key_reads('"""Routes on ``backlog_service_repo``."""\nx = f"`backlog_backend` unset"') == 0
