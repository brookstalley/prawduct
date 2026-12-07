"""Regression pins for subcommands retired from `bin/prawduct-hook` while a
shipped `hooks.json` still registers them.

v3.3.2 deleted ``build-index`` and ``user-prompt-submit`` from both the binary
and ``hooks/hooks.json`` in one commit. Self-consistent within that version —
and still broken in the field, because the harness pins a plugin version **per
project** and updates those pins lazily, so a repo runs an old registration
against a new binary for one update cycle. During that window every product repo
printed usage text and exited 1 on session start (``SessionStart:clear hook
error``) and on every prompt.

The rule these tests pin: **a subcommand any shipped `hooks.json` registers stays
dispatchable when it is retired** — inert, exit 0, per the deprecation norm in
``.prawduct/artifacts/api-contract.md`` § Direction (additive-first evolution),
which also records why its v3.3.2 warrant was falsified. Removal defers to a
major, by which point no supported install still registers it.

Silence is load-bearing and is the second thing pinned here. Both hook events
inject a hook's **stdout** into the model's context on exit 0 — SessionStart
prepends it to the session, UserPromptSubmit prepends it to the turn — so a
deprecation notice printed the ordinary way would be read as instruction on every
turn. That is why these two are silent where ``bug-inbox`` and the retired
learnings verbs warn: those are called by people who can act on the warning,
these by a stale registration that the next plugin update replaces on its own.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

_TESTS_DIR = str(Path(__file__).resolve().parent)
if _TESTS_DIR not in sys.path:
    sys.path.insert(0, _TESTS_DIR)

from _hook_inproc import run_hook  # noqa: E402
from fixtures.hook_env import isolated_hook_run  # noqa: E402

_ROOT = Path(__file__).resolve().parent.parent / "plugin"
_HOOK = _ROOT / "bin" / "prawduct-hook"
_HOOKS_JSON = _ROOT / "hooks" / "hooks.json"

# Every command any SHIPPED hooks.json has ever registered. Append-only, and
# that property is the whole guard: v3.3.2's mistake was dropping a registration
# and its dispatcher branch in ONE commit, after which a set derived from the
# current hooks.json no longer mentions the name and asserts nothing. Deriving
# the retired set by SUBTRACTION from this constant means un-registering cannot
# shrink what is checked — the name simply moves from "registered" to "retired"
# and stays covered either way.
#
# Entries never leave before a major. Adding a NEW hook command without listing
# it here fails `test_no_registered_command_is_unrecorded` rather than silently
# widening the unguarded surface.
EVER_REGISTERED_HOOK_COMMANDS = frozenset(
    {
        # Currently registered (plugin/hooks/hooks.json).
        "clear",
        "stop",
        "subagent-stop",
        # Registered up to 3.3.1; retired at v3.3.2, inert since v3.3.3.
        "build-index",
        "user-prompt-submit",
    }
)


def _registered_commands() -> set[str]:
    """The commands the CURRENT hooks.json registers."""
    config = json.loads(_HOOKS_JSON.read_text())
    found: set[str] = set()
    for groups in config["hooks"].values():
        for group in groups:
            for hook in group.get("hooks", []):
                match = re.search(r'prawduct-hook"?\s+([a-z][a-z-]*)', hook["command"])
                if match:
                    found.add(match.group(1))
    return found


# Derived, not hand-maintained: whatever this checkout ships minus what it still
# registers. Sorted so parametrised test ids are stable.
RETIRED_HOOK_SUBCOMMANDS = tuple(
    sorted(EVER_REGISTERED_HOOK_COMMANDS - _registered_commands())
)


@pytest.fixture(autouse=True)
def _outside_any_checkout(tmp_path, monkeypatch):
    """A run with no `project_dir` has no project of its own: resolving one from the
    process's cwd would run git in this checkout, so the cwd is an empty scratch directory."""
    monkeypatch.chdir(tmp_path)


def _run(
    command: str,
    *args: str,
    stdin: str = "",
    project_dir: Path | None = None,
    plugin_root: Path | None = None,
) -> subprocess.CompletedProcess:
    """Run the hook with the plugin root pinned to this checkout.

    Pinning it matters for the silence assertions. `_check_binary_skew` runs
    before dispatch and, in a *framework checkout* whose `$CLAUDE_PLUGIN_ROOT`
    points elsewhere, prints a NOTE to stderr for any non-data-plane command —
    correct behavior belonging to a different subsystem, but it would make
    "this command prints nothing" pass or fail on the ambient environment
    instead of on the command. A test run from inside a Claude Code session
    inherits a `$CLAUDE_PLUGIN_ROOT` aimed at the installed plugin, which is
    exactly that skewed pairing; CI inherits none. Set it, and both agree.

    The plugin root is not the only ambient input. Run from an agent worktree,
    the hook also prints a linked-worktree NOTE, so a test asserting that stderr
    is EMPTY passes ``project_dir`` and runs isolated there
    (``fixtures.hook_env``).
    """
    if project_dir is not None:
        kwargs = isolated_hook_run(project_dir, plugin_root=plugin_root)
    else:
        kwargs = {"env": {"CLAUDE_PLUGIN_ROOT": str(plugin_root or _ROOT)}}
    return run_hook(command, *args, input=stdin, **kwargs)


@pytest.mark.parametrize("command", RETIRED_HOOK_SUBCOMMANDS)
class TestRetiredHookSubcommandsStayCallable:
    def test_exits_zero(self, command: str) -> None:
        """The regression itself: a pre-3.3.2 hooks.json invokes this, and a
        non-zero exit surfaces to the user as a hook error every session."""
        proc = _run(command)
        assert proc.returncode == 0, (
            f"{command} exited {proc.returncode}; a retired hook subcommand must "
            f"stay inert-callable. stderr: {proc.stderr[:400]}"
        )

    def test_prints_nothing_to_stdout(self, command: str) -> None:
        """Hook stdout is injected into the model's context on exit 0."""
        assert _run(command).stdout == ""

    def test_prints_nothing_to_stderr(self, command: str, tmp_path: Path) -> None:
        """No audience: the caller is a stale registration, not a person. A
        notice here would be the session-start noise this fix removed, one
        severity quieter. Run isolated in ``tmp_path`` so the assertion is about
        the command, not about the checkout running the suite."""
        assert _run(command, project_dir=tmp_path).stderr == ""

    def test_never_prints_usage(self, command: str) -> None:
        """The exact field symptom — a usage dump from the unknown-command
        branch of the dispatcher — on either stream."""
        proc = _run(command)
        assert "Usage: prawduct-hook" not in (proc.stdout + proc.stderr)

    def test_tolerates_unknown_flags(self, command: str) -> None:
        """An older registration may pass flags this binary never had. A command
        that does nothing cannot be misused by them."""
        proc = _run(command, "--force", "--some-flag-that-never-existed")
        assert proc.returncode == 0
        assert proc.stdout == ""

    def test_tolerates_a_hook_payload_on_stdin(self, command: str) -> None:
        """Both events write JSON to stdin; user-prompt-submit's carries the
        prompt. Neither reads it, and neither may choke on it."""
        payload = json.dumps(
            {"session_id": "s1", "prompt": "hello", "transcript_path": "/tmp/t.jsonl"}
        )
        proc = _run(command, stdin=payload)
        assert proc.returncode == 0
        assert proc.stdout == ""


@pytest.mark.parametrize("command", RETIRED_HOOK_SUBCOMMANDS)
class TestTheFieldScenarioIsSilent:
    """The exact shape that produced the bug: a product repo whose pinned plugin
    version is older than the binary the harness resolves.

    Distinct from the class above, which pins the command in isolation. Here the
    pre-dispatch guards run against a genuinely skewed `$CLAUDE_PLUGIN_ROOT`, and
    the assertion is that they stay out of the way: `_check_binary_skew` only
    speaks in a *framework checkout* (one carrying `plugin/.claude-plugin/`), so
    a product repo — every consumer of this fix — gets silence rather than a NOTE
    it can do nothing about.
    """

    @staticmethod
    def _product_repo(tmp_path: Path) -> Path:
        repo = tmp_path / "product"
        (repo / ".prawduct").mkdir(parents=True)
        subprocess.run(["git", "init", "-q"], cwd=str(repo), timeout=15, check=True)
        return repo

    def test_silent_and_zero_under_a_skewed_plugin_root(
        self, command: str, tmp_path: Path
    ) -> None:
        repo = self._product_repo(tmp_path)
        # A plugin root that is not this checkout — the field pairing.
        proc = _run(
            command,
            project_dir=repo,
            plugin_root=tmp_path / "some-other-installed-version",
        )
        assert proc.returncode == 0
        assert proc.stdout == ""
        assert proc.stderr == ""

    def test_the_skew_guard_is_reachable_and_still_exits_zero(
        self, command: str, tmp_path: Path
    ) -> None:
        """Paired with the test above, which would pass even if the guard could
        never fire — a product repo is exactly the shape `_check_binary_skew`
        stays quiet in, so on its own it proves silence without proving the
        fixture reaches anything.

        Here the same skew is put in a *framework checkout*, where the guard does
        speak. Two things follow, and both matter: the guard is genuinely
        reachable on this path (so the silence above is a property of the repo
        shape, not of a dead code path), and a retired command still exits 0 when
        it fires — a NOTE is advisory, and turning it into the exit 1 this whole
        fix removes would reintroduce the bug in the framework repo alone.
        """
        checkout = tmp_path / "framework"
        (checkout / "plugin" / ".claude-plugin").mkdir(parents=True)
        (checkout / "plugin" / ".claude-plugin" / "plugin.json").write_text(
            json.dumps({"name": "prawduct", "version": "9.9.9"}), encoding="utf-8"
        )
        (checkout / ".prawduct").mkdir()
        proc = _run(
            command,
            project_dir=checkout,
            plugin_root=tmp_path / "some-other-installed-version",
        )
        assert proc.returncode == 0
        assert proc.stdout == ""
        assert "plugin-binary-skew" in proc.stderr, (
            "the guard did not fire, so this fixture proves nothing about it"
        )
        assert "Usage: prawduct-hook" not in proc.stderr


class TestUsageAdvertisesTheRetiredCommands:
    def test_listed_as_deprecated_and_inert(self) -> None:
        """Same shape as the announcing inert verbs, so `prawduct-hook` with no
        args tells a reader these exist and do nothing."""
        usage = run_hook().stderr
        for command in RETIRED_HOOK_SUBCOMMANDS:
            assert f"{command} [deprecated, inert]" in usage


class TestEveryEverRegisteredCommandDispatches:
    """The forward-looking guard, and the reason it keys on `EVER_REGISTERED`
    rather than on the current hooks.json.

    A guard derived from the *current* registrations fires only when a command
    is deleted from the binary while still registered — which is not what
    happened. v3.3.2 removed the registration and the dispatcher branch in one
    commit, so a current-registrations set would no longer contain either name,
    assert nothing, stay green, and let the field break. Subtracting from an
    append-only constant closes that: un-registering moves a name from one
    checked bucket to the other instead of out of the check.
    """

    def test_hooks_json_registers_something(self) -> None:
        """Guards the parse: a regex that silently matched nothing would make
        the tests below vacuously green."""
        assert _registered_commands() >= {"clear", "stop", "subagent-stop"}

    def test_no_registered_command_is_unrecorded(self) -> None:
        """The forcing function. A new hook command must be added to
        `EVER_REGISTERED_HOOK_COMMANDS` when it is registered — otherwise it
        enters the shipped surface unguarded, and the day it is retired this
        file has no record that it was ever callable."""
        unrecorded = _registered_commands() - EVER_REGISTERED_HOOK_COMMANDS
        assert not unrecorded, (
            f"hooks.json registers {sorted(unrecorded)}, which is missing from "
            f"EVER_REGISTERED_HOOK_COMMANDS — add it there so the guard covers "
            f"it now and survives its eventual retirement"
        )

    def test_every_ever_registered_command_is_known_to_the_dispatcher(self) -> None:
        """The assertion that would have caught v3.3.2. Covers registered and
        retired names alike — a shipped registration exists for both."""
        source = _HOOK.read_text()
        for command in sorted(EVER_REGISTERED_HOOK_COMMANDS):
            assert f'command == "{command}"' in source, (
                f"a shipped hooks.json registers `{command}` but the dispatcher "
                f"has no branch for it — the harness prints usage and exits 1"
            )

    def test_the_retired_set_is_non_empty(self) -> None:
        """Pins that subtraction actually yields the retired pair. If it went
        empty — say hooks.json re-registered them — every parametrised class in
        this file would silently run zero cases."""
        assert set(RETIRED_HOOK_SUBCOMMANDS) == {"build-index", "user-prompt-submit"}

    def test_retired_commands_are_no_longer_registered(self) -> None:
        """The other half: keeping them callable must not resurrect the hooks.
        v3.3.2 was right to unregister them; only the deletion was wrong."""
        assert _registered_commands().isdisjoint(RETIRED_HOOK_SUBCOMMANDS)


class TestTheInertTierIsEphemeralWorktreeSafe:
    """`main()` runs `_check_ephemeral_worktree` BEFORE dispatch, and that guard
    is fail-closed: any command not positively known to be read-only counts as a
    write and is refused with exit 1 inside a disposable worktree.

    So membership in `_EPHEMERAL_SAFE_COMMANDS` is what makes "exits 0
    everywhere" true. Without it the two hook-invoked members reproduce the exact
    session-start hook error they were restored to remove, in the one environment
    prawduct itself creates. The whole tier is pinned together — one
    classification, not a decision per member. `bug-inbox` joined it
    2026-09-08 when the upstream bug drop-box retired, and inherits the same
    requirement for the same reason.

    The three learnings verbs arrived from `_EPHEMERAL_APPLY_GATED_COMMANDS`,
    which is the trap that makes this pin worth more than its size: an
    apply-gated entry says "this writes under `--apply`", so an emptied
    `audit-learnings --apply` would still have been refused with exit 1 inside a
    disposable worktree — and a Critic reviewer, dispatched into exactly such a
    worktree, is a caller that would meet it.
    """

    INERT_TIER = (
        "build-index",
        "user-prompt-submit",
        "audit-learnings",
        "learnings-obligation",
        "check-learnings-pairing",
        "bug-inbox",
    )

    def _set_block(self, name: str) -> str:
        source = _HOOK.read_text()
        block = source.split(f"{name} = frozenset", 1)[1].split("})", 1)[0]
        assert block.count('"') >= 4, f"{name} parsed as fewer than two entries"
        return block

    def test_every_inert_command_is_ephemeral_safe(self) -> None:
        block = self._set_block("_EPHEMERAL_SAFE_COMMANDS")
        for command in self.INERT_TIER:
            assert f'"{command}"' in block, (
                f"`{command}` is inert but missing from _EPHEMERAL_SAFE_COMMANDS "
                f"— the fail-closed guard would refuse it with exit 1 inside a "
                f"disposable worktree"
            )

    def test_no_inert_command_is_still_apply_gated(self) -> None:
        """Membership in the safe set does not undo membership in the other one.

        `_ephemeral_command_writes` checks the safe set first, so an entry left
        behind in `_EPHEMERAL_APPLY_GATED_COMMANDS` is inert today — and that is
        exactly why it survives review. It is a standing claim that the command
        writes under `--apply`, and the next reader of either set believes it.
        """
        block = self._set_block("_EPHEMERAL_APPLY_GATED_COMMANDS")
        for command in self.INERT_TIER:
            assert f'"{command}"' not in block, (
                f"`{command}` is inert but still listed in "
                f"_EPHEMERAL_APPLY_GATED_COMMANDS, which says it writes under "
                f"`--apply` — it has no `--apply` left to honour"
            )


# ---------------------------------------------------------------------------
# Retired SKILL commands: a refusal, not the inert tier
# ---------------------------------------------------------------------------
#
# The tier above is for a caller that is a stale hook registration. These two
# were called by a stale session's SKILL TEXT (the PR reviewer's dispatch mark
# and its payload, retired with the reviewer, #1129). Inert-and-exit-0 is the
# wrong posture for that caller: an empty payload hands a stale reviewer nothing
# to review and reads as a clean result, and an answer-less dispatch mark reads
# as "do not dispatch" for the wrong reason. So the dispatcher refuses each by
# name, non-zero, and names what replaced it.

_RETIRED_SKILL_COMMANDS = ("pr-review-dispatch", "pr-review-payload")


def _retired_table() -> dict:
    import importlib.machinery  # noqa: PLC0415
    import importlib.util  # noqa: PLC0415

    loader = importlib.machinery.SourceFileLoader("prawduct_hook_retired_table", str(_HOOK))
    spec = importlib.util.spec_from_loader("prawduct_hook_retired_table", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module._RETIRED_COMMANDS


def test_the_retired_command_table_holds_both_names() -> None:
    """Positive control for the class below, and the one place a posture switch
    (refusal to inert) would be made."""
    assert set(_RETIRED_SKILL_COMMANDS) <= set(_retired_table())


@pytest.mark.parametrize("command", _RETIRED_SKILL_COMMANDS)
class TestRetiredSkillCommandsAreRefused:
    def test_exits_non_zero_naming_the_replacement(self, command: str, tmp_path: Path) -> None:
        proc = _run(command, project_dir=tmp_path)
        assert proc.returncode != 0, proc.stderr
        assert proc.stdout == "", "a refusal prints nothing a caller could read as a payload"
        assert f"{command}: the PR reviewer was retired" in proc.stderr
        assert "/prawduct:pr no longer dispatches one" in proc.stderr
        assert "restart the session" in proc.stderr
        assert "Usage: prawduct-hook" not in proc.stderr, "a refusal, not an unknown command"

    def test_runs_nothing_whatever_its_arguments(self, command: str, tmp_path: Path) -> None:
        """The old valid invocations, refused before dispatch: no dispatch mark
        is written and no lib is consulted."""
        (tmp_path / ".prawduct").mkdir()
        args = ["--begin", "--session-model", "claude-opus-5-5"] if command == "pr-review-dispatch" else ["--json", str(tmp_path)]
        proc = _run(command, *args, project_dir=tmp_path)
        assert proc.returncode != 0
        assert not (tmp_path / ".prawduct" / ".pr-review-dispatch.json").exists()
        assert "reviewer model:" not in proc.stdout
