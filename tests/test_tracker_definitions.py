"""A product on an external tracker writes its own tracker definitions (#1328).

prawduct does not know the tracker: it checks only whether the product's
definitions file exists, nudges until it does, and points every agent-facing
surface (the adapter's refusal, the session briefing) at it. Each test pairs the
state it pins with a control that must differ, so a green cannot come from a
fixture that never reached the branch.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

from conftest import plugin_python_sources  # noqa: E402
from fakes.fake_github import FakeGitHub  # noqa: E402
from lib import backlog_probes as bp
from lib import backlog_selector as sel
from lib import briefing
from lib.advisory_store import Codebase, ProjectState, _REGISTRY, run_all_probes
from lib.backlog import cli

PLUGIN_ROOT = Path(__file__).resolve().parents[1] / "plugin"
EXTERNAL = {"backlog_backend": "external", "backlog_external_tracker": "Jira"}
EXTERNAL_TEXT = "backlog_backend: external\nbacklog_external_tracker: Jira\n"


def _product(root: Path, state_text: str, *, defined: bool) -> Path:
    prawduct = root / ".prawduct"
    prawduct.mkdir(parents=True, exist_ok=True)
    (prawduct / "project-state.yaml").write_text(state_text, encoding="utf-8")
    if defined:
        (root / sel.DEFINITIONS_PATH).write_text("# How we work Jira\n", encoding="utf-8")
    return prawduct


@pytest.fixture(autouse=True)
def _clean_registry():
    saved = dict(_REGISTRY)
    _REGISTRY.clear()
    yield
    _REGISTRY.clear()
    _REGISTRY.update(saved)


# --- the selector -------------------------------------------------------------

def test_the_pointer_says_follow_the_definitions_or_write_them(tmp_path):
    bare, defined = tmp_path / "bare", tmp_path / "defined"
    _product(bare, EXTERNAL_TEXT, defined=False)
    _product(defined, EXTERNAL_TEXT, defined=True)
    assert not sel.definitions_exist(bare) and sel.definitions_exist(defined)
    assert sel.definitions_pointer(defined) == f"work it as {sel.DEFINITIONS_PATH} defines"
    missing = sel.definitions_pointer(bare)
    assert missing.startswith("it has no definitions yet")
    assert "/prawduct:backlog define" in missing


def test_a_directory_at_the_path_is_not_definitions(tmp_path):
    (tmp_path / sel.DEFINITIONS_PATH).mkdir(parents=True)
    assert not sel.definitions_exist(tmp_path)


_BASENAME = Path(sel.DEFINITIONS_PATH).name


def _path_spellings(source: str) -> int:
    """String constants that spell the definitions path: the whole path, or its
    file name alone (the pathlib form ``root / ".prawduct" / "backlog-tracker.md"``)."""
    return sum(
        1
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
        and (sel.DEFINITIONS_PATH in node.value or node.value == _BASENAME)
    )


def test_only_the_selector_spells_the_definitions_path():
    found = {}
    for path in plugin_python_sources():
        count = _path_spellings(path.read_text(encoding="utf-8"))
        if count:
            found[path.relative_to(PLUGIN_ROOT).as_posix()] = count
    # The scan must reach the owner, or a green here means it read nothing.
    assert found.pop("lib/backlog_selector.py", 0) > 0, "the scan never reached the selector"
    assert found == {}, f"these modules spell the definitions path instead of asking the selector: {found}"


@pytest.mark.parametrize(
    "planted",
    ['p = root / ".prawduct/backlog-tracker.md"\n', 'p = root / ".prawduct" / "backlog-tracker.md"\n'],
    ids=["whole", "pathlib"],
)
def test_the_path_guard_catches_a_planted_spelling(planted):
    assert _path_spellings(planted) == 1
    assert _path_spellings("p = root / sel.DEFINITIONS_PATH\n") == 0


#: The prose that names the definitions path for agents and owners, which a test
#: ties to the selector's constant: each must name it, so renaming the constant
#: alone turns this red instead of sending agents to the old file.
PROSE_CARRIERS = (
    "plugin/docs/backlog-tracker-definitions.md",
    "plugin/docs/project-state-keys.md",
    "plugin/skills/backlog/SKILL.md",
    "plugin/skills/pr/SKILL.md",
    "documentation/post-sync-advisory-spec.md",
)
_REPO = PLUGIN_ROOT.parent
_PROSE_PATH = re.compile(r"\.prawduct/backlog-[\w-]+\.md")


def test_the_prose_names_the_path_the_code_checks():
    for rel in PROSE_CARRIERS:
        assert sel.DEFINITIONS_PATH in (_REPO / rel).read_text(encoding="utf-8"), rel


def _prose_paths() -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for root in (_REPO / "plugin", _REPO / "documentation"):
        for path in root.rglob("*.md"):
            names = set(_PROSE_PATH.findall(path.read_text(encoding="utf-8")))
            if names:
                found[path.relative_to(_REPO).as_posix()] = names
    return found


def test_no_prose_names_another_definitions_path():
    found = _prose_paths()
    # The scan must reach the carriers, or a green here means it read nothing.
    assert set(PROSE_CARRIERS) <= set(found), set(PROSE_CARRIERS) - set(found)
    stale = {rel: names for rel, names in found.items() if names != {sel.DEFINITIONS_PATH}}
    assert stale == {}, f"prose naming a definitions path the code does not check: {stale}"


def test_the_prose_scan_catches_a_stale_name():
    assert _PROSE_PATH.findall("write `.prawduct/backlog-defs.md` first") == [".prawduct/backlog-defs.md"]
    assert _PROSE_PATH.findall("the frozen `.prawduct/backlog.md`") == []


# --- the advisory -------------------------------------------------------------

def _definitions_advisories(root: Path, state: dict) -> list:
    bp.register()
    return [c for c in run_all_probes(ProjectState(state), Codebase(root=root))
            if c.type == "backlog-tracker-definitions"]


def test_the_advisory_fires_until_the_definitions_exist(tmp_path):
    _product(tmp_path, EXTERNAL_TEXT, defined=False)
    fired = _definitions_advisories(tmp_path, EXTERNAL)
    assert len(fired) == 1
    assert fired[0].priority == "info"
    assert fired[0].recommended_action == "/prawduct:backlog define"
    assert "Jira" in fired[0].owner_action
    # Writing the file is the resolution.
    (tmp_path / sel.DEFINITIONS_PATH).write_text("# defined\n", encoding="utf-8")
    assert _definitions_advisories(tmp_path, EXTERNAL) == []


@pytest.mark.parametrize(
    "state",
    [{}, {"backlog_service_repo": "acme/widgets"}, {"backlog_backend": "markdown"}],
    ids=["markdown", "issues", "markdown-declared"],
)
def test_the_advisory_never_fires_off_an_external_tracker(tmp_path, state):
    assert _definitions_advisories(tmp_path, state) == []


def test_an_unknown_backend_value_is_external_and_is_nudged_too(tmp_path):
    # The selector reads a value it does not know as external, so the nudge follows it.
    assert len(_definitions_advisories(tmp_path, {"backlog_backend": "jira"})) == 1


# --- the adapter's refusal ----------------------------------------------------

@pytest.mark.parametrize("defined", [False, True])
def test_the_refusal_points_at_the_definitions_or_says_they_are_missing(tmp_path, capsys, defined):
    _product(tmp_path, EXTERNAL_TEXT, defined=defined)
    fake = FakeGitHub(user={"login": "agent-a", "id": 1})
    code = cli.run(tmp_path, ["list", "--json"], transport=fake)
    env = json.loads(capsys.readouterr().out)
    assert code == 2 and env["error"]["code"] == "external-backend"
    assert env["error"]["message"].endswith(sel.definitions_pointer(tmp_path))
    assert env["error"]["details"]["definitions"] == (sel.DEFINITIONS_PATH if defined else None)
    assert fake.calls == []


# --- the session briefing -----------------------------------------------------

def _never_popen(*_args, **_kwargs):
    raise AssertionError("an external backlog starts no cache warm")


@pytest.mark.parametrize("defined", [False, True])
def test_the_briefing_line_ends_on_where_to_look_next(tmp_path, defined):
    prawduct = _product(tmp_path, EXTERNAL_TEXT, defined=defined)
    line = briefing._backlog_pending_line(prawduct, tmp_path, popen=_never_popen)
    assert line == (
        "Backlog: lives in Jira; prawduct shows no counts for it; "
        + sel.definitions_pointer(tmp_path)
    )


# --- the stray-file advisory --------------------------------------------------

@pytest.mark.parametrize("defined", [False, True])
def test_the_stray_file_offer_says_how_the_items_will_be_filed(tmp_path, defined):
    _product(tmp_path, EXTERNAL_TEXT, defined=defined)
    (tmp_path / "TODO.md").write_text("- a stray item\n", encoding="utf-8")
    bp.register()
    offers = [c for c in run_all_probes(ProjectState(EXTERNAL), Codebase(root=tmp_path))
              if c.type == "external-backlog-detected"]
    assert len(offers) == 1
    action = offers[0].owner_action
    assert ("the way this product's tracker definitions say" in action) is defined
    assert ("has not written its tracker definitions yet" in action) is not defined
