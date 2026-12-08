"""``backlog_backend: external`` — the hook side reads and writes no GitHub backlog.

The product that prompted this (#1327) had cut over to Issues and then moved its
backlog to Jira, so every fixture here keeps ``backlog_service_repo`` set beside
the external declaration: that is the case where a reader that still trusted the
repo would answer from a tracker that is no longer live. Each test pairs the
external case with a control without it, so a green here cannot be a fixture
that never reached the reader.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from fakes.fake_github import FakeGitHub  # noqa: E402
from lib import backlog_probes as bp
from lib import backlog_selector
from lib import briefing, flaky_test_probes, norm_probes, probe_families, release_readiness
from lib.advisory_store import Codebase, ProjectState, _REGISTRY, run_all_probes
from lib.backlog import cache, cli, upstream

REPO = "acme/widgets"
ISSUES_STATE = f"backlog_service_repo: {REPO}\nbacklog_archive_scope: open\n"
EXTERNAL_STATE = ISSUES_STATE + "backlog_backend: external\nbacklog_external_tracker: Jira\n"


def _product(tmp_path: Path, state: str) -> Path:
    prawduct = tmp_path / ".prawduct"
    prawduct.mkdir(parents=True, exist_ok=True)
    (prawduct / "project-state.yaml").write_text(state, encoding="utf-8")
    (prawduct / "backlog.md").write_text(
        "# Backlog\n\n## Open\n\n- **[X-0001]** One thing\n", encoding="utf-8"
    )
    return prawduct


def _state(text: str) -> ProjectState:
    data = {}
    for line in text.splitlines():
        key, _, value = line.partition(": ")
        data[key] = value
    return ProjectState(data)


@pytest.fixture(autouse=True)
def _clean_registry():
    saved = dict(_REGISTRY)
    _REGISTRY.clear()
    yield
    _REGISTRY.clear()
    _REGISTRY.update(saved)


# --- advisories ---------------------------------------------------------------

def _roster(root: Path, state_text: str, monkeypatch, *, backlog_md: bool = True) -> tuple[set, int]:
    """Every session-start advisory the whole production registry raises for a
    product, and how many times the Issues cache was opened while it ran.

    The whole registry, not the backlog family: a reader of the backlog in any
    family (norm lifecycle, upstream intake, flaky tests) must meet the fixture,
    and a hand list of which families read the backlog is how one gets missed.

    Every product here has written its tracker definitions (#1328), so the one
    advisory an external product legitimately raises — that they are missing —
    stays out of the comparison with a product that has no backlog;
    ``test_tracker_definitions.py`` pins that advisory. The file is written on
    every backend, which also shows it changes nothing off an external one."""
    prawduct = root / ".prawduct"
    prawduct.mkdir(parents=True, exist_ok=True)
    (prawduct / "project-state.yaml").write_text(state_text, encoding="utf-8")
    (root / backlog_selector.DEFINITIONS_PATH).write_text("# tracker definitions\n", encoding="utf-8")
    if backlog_md:
        # One open item whose `revisit:` clock has run out: revisit-due fires on it
        # wherever the file is the live backlog, and must not read it anywhere else.
        (prawduct / "backlog.md").write_text(
            "# Backlog\n## Open\n- **[EXC-1A2B]** a dated item\n"
            "  `effort: M · impact: M · area: x · source: user · added: 2020-01-01 · "
            "status: open · revisit: 2020-06-01`\n",
            encoding="utf-8",
        )
    (root / "TODO.md").write_text("- a stray item\n", encoding="utf-8")
    opens: list[Path] = []
    real_open = cache.open_store

    def recording_open(project_dir, *args, **kwargs):
        opens.append(Path(project_dir))
        return real_open(project_dir, *args, **kwargs)

    monkeypatch.setattr(cache, "open_store", recording_open)
    probe_families.register_all()
    found = {(c.feature, c.type) for c in run_all_probes(_state(state_text), Codebase(root=root))}
    monkeypatch.setattr(cache, "open_store", real_open)
    return found, len(opens)


# Two leftover repos: an ordinary product's, and prawduct's own upstream target,
# where the upstream-intake reader is live on Issues and must go quiet too.
@pytest.mark.parametrize("repo", [REPO, upstream.PINNED_TARGET])
def test_an_external_product_reads_neither_store_across_the_whole_registry(tmp_path, monkeypatch, repo):
    issues_state = f"backlog_service_repo: {repo}\nbacklog_archive_scope: open\n"
    external_state = issues_state + "backlog_backend: external\nbacklog_external_tracker: Jira\n"
    external, opened = _roster(tmp_path / "ext", external_state, monkeypatch)
    # Baseline: the same product with no backlog anywhere. External must look exactly like it.
    nothing, _ = _roster(tmp_path / "none", "", monkeypatch, backlog_md=False)
    assert external == nothing
    assert opened == 0
    # Controls: the same files reach a reader on each of the other backends.
    issues, issues_opened = _roster(tmp_path / "issues", issues_state, monkeypatch)
    markdown, _ = _roster(tmp_path / "md", "", monkeypatch)
    assert issues != nothing and issues_opened > 0
    assert ("norm-lifecycle", "revisit-due") in markdown
    if repo == upstream.PINNED_TARGET:
        assert ("report-bug", "untriaged-upstream-reports") in issues


def test_a_stray_todo_file_is_offered_to_the_tracker_not_imported(tmp_path, monkeypatch):
    _roster(tmp_path, EXTERNAL_STATE, monkeypatch)
    cands = [c for c in run_all_probes(_state(EXTERNAL_STATE), Codebase(root=tmp_path))
             if c.type == "external-backlog-detected"]
    assert len(cands) == 1
    assert cands[0].recommended_action == ""
    assert "Jira" in cands[0].owner_action
    # Control: on markdown the same file is offered for import.
    md = [c for c in run_all_probes(ProjectState({}), Codebase(root=tmp_path))
          if c.type == "external-backlog-detected"]
    assert md[0].recommended_action.startswith("/prawduct:backlog import")


def test_an_external_declaration_with_no_tracker_is_reported(tmp_path, monkeypatch):
    found, _ = _roster(tmp_path / "bare", "backlog_backend: external\n", monkeypatch)
    nothing, _ = _roster(tmp_path / "none", "", monkeypatch, backlog_md=False)
    assert found - nothing == {("backlog", "backlog-backend-declaration")}


# --- the session briefing -----------------------------------------------------

class _Popen:
    """Records each process the briefing starts (its cache warm is a `backlog sync`,
    a network call), and starts none."""

    started: list = []

    def __init__(self, *args, **kwargs):
        _Popen.started.append(args[0] if args else kwargs.get("args"))


def test_the_briefing_names_the_tracker_and_no_count(tmp_path, monkeypatch):
    monkeypatch.setattr(_Popen, "started", [])
    prawduct = _product(tmp_path, EXTERNAL_STATE)
    line = briefing._backlog_pending_line(prawduct, tmp_path, popen=_Popen)
    assert line is not None and line.startswith("Backlog: lives in Jira;")
    assert "pending" not in line and REPO not in line
    # The point of the branch: no GitHub sync starts for a backlog that is elsewhere.
    assert _Popen.started == []


def test_the_briefing_control_reads_the_issues_snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr(_Popen, "started", [])
    prawduct = _product(tmp_path, ISSUES_STATE)
    line = briefing._backlog_pending_line(prawduct, tmp_path, popen=_Popen)
    assert line is not None and REPO in line
    assert _Popen.started, "the control must start the cache warm the external case must not"


# --- the adapter CLI ----------------------------------------------------------

def _run(tmp_path: Path, argv: list[str], fake: FakeGitHub, capsys) -> tuple[int, dict]:
    code = cli.run(tmp_path, [*argv, "--json"], transport=fake)
    return code, json.loads(capsys.readouterr().out)


def test_every_backlog_op_is_refused_without_touching_github(tmp_path, capsys):
    _product(tmp_path, EXTERNAL_STATE)
    fake = FakeGitHub(user={"login": "agent-a", "id": 1})
    for argv in (["list", "--repo", REPO], ["file", "--repo", REPO, "--title", "x"], ["counts", "--repo", REPO]):
        code, env = _run(tmp_path, argv, fake, capsys)
        assert code == 2, argv
        assert env["error"]["code"] == "external-backend"
        assert "Jira" in env["error"]["message"]
    assert fake.calls == []


def test_a_mistyped_op_is_answered_as_unknown_not_external(tmp_path, capsys):
    _product(tmp_path, EXTERNAL_STATE)
    fake = FakeGitHub(user={"login": "agent-a", "id": 1})
    code, env = _run(tmp_path, ["lsit", "--repo", REPO], fake, capsys)
    assert env["error"]["code"] != "external-backend"
    assert "lsit" in env["error"]["message"]
    assert fake.calls == []


def test_the_cli_control_reaches_github(tmp_path, capsys):
    _product(tmp_path, ISSUES_STATE)
    fake = FakeGitHub(user={"login": "agent-a", "id": 1})
    code, _env = _run(tmp_path, ["list", "--repo", REPO], fake, capsys)
    assert code == 0
    assert fake.calls != []


def test_filing_upstream_is_not_the_products_backlog_and_still_runs(tmp_path, capsys):
    _product(tmp_path, EXTERNAL_STATE)
    fake = FakeGitHub(user={"login": "agent-a", "id": 1})
    _code, env = _run(tmp_path, ["file-upstream"], fake, capsys)
    assert env.get("error", {}).get("code") != "external-backend"


# --- the other readers --------------------------------------------------------

def test_release_blockers_are_unverifiable_never_closed(tmp_path):
    _product(tmp_path, EXTERNAL_STATE)
    (tmp_path / ".prawduct" / "backlog.md").unlink()  # nothing may read it
    closed, unverifiable = release_readiness._blocker_liveness(tmp_path, {"ABC-1", f"{REPO}#3"})
    assert closed == set()
    assert set(unverifiable) == {"ABC-1", f"{REPO}#3"}
    assert all("Jira" in reason for reason in unverifiable.values())


def test_whether_a_flake_is_filed_is_unknown(tmp_path):
    _product(tmp_path, EXTERNAL_STATE)
    with pytest.raises(flaky_test_probes._BacklogUnreadable, match="external tracker"):
        flaky_test_probes._item_texts(_state(EXTERNAL_STATE), Codebase(root=tmp_path))


def test_norm_citations_read_neither_store(tmp_path, monkeypatch):
    _product(tmp_path, EXTERNAL_STATE)
    reads = []
    monkeypatch.setattr(norm_probes, "_backlog_index", lambda codebase: reads.append(1) or {})
    for probe in (norm_probes.probe_dead_why, norm_probes.probe_stalled_transition):
        assert probe(_state(EXTERNAL_STATE), Codebase(root=tmp_path)) == []
    assert reads == []
    # Control: with the markdown file live, the citation scan reads it.
    norm_probes.probe_dead_why(ProjectState({}), Codebase(root=tmp_path))
    assert reads != []


# --- the instructions route on the selector's rule ------------------------------

_PLUGIN = Path(__file__).resolve().parents[1] / "plugin"
_LITERAL_EXTERNAL = re.compile(r"(?<!normally )`external`")


def _literal_external_routes(text: str) -> int:
    return len(_LITERAL_EXTERNAL.findall(text))


def test_no_instruction_routes_on_the_literal_value():
    """An unknown `backlog_backend` (`jira`, a typo) reads as external, so an
    instruction that tests for the word `external` sends it the other way — the
    decline-migration step did, and would have overwritten `jira` with `markdown`.
    Sentences name the rule ("anything but `markdown` or `issues`"), or the value
    only as "normally `external`"."""
    files = [*(_PLUGIN / "skills").rglob("*.md"), *(_PLUGIN / "methodology").rglob("*.md")]
    assert len(files) > 20, "the sweep must reach the skills and methodology"
    found = {p.relative_to(_PLUGIN).as_posix(): n for p in files if (n := _literal_external_routes(p.read_text(encoding="utf-8")))}
    assert found == {}


def test_the_route_check_catches_a_literal():
    assert _literal_external_routes("if the backend is `external`, stop") == 1
    assert _literal_external_routes("set to anything else (normally `external`)") == 0
