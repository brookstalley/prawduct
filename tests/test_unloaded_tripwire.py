"""The unloaded-plugin tripwire: a project SessionStart hook that says when
prawduct is not loaded (``plugin/lib/unloaded_tripwire.py``).

Three layers, each pinned where it can break:

- **The command itself**, run through a real shell against fixture
  ``installed_plugins.json`` files — loud only on a clean read that lacks a
  record for this repo, silent when the plugin is installed, and a
  could-not-verify line (never "not active") for every other case, a missing
  ``python3`` included. Its verdict is checked against
  ``plugin_activation.plugin_activation_status`` on the same fixtures, because
  the hook is an inlined copy of that rule and a copy is what drifts.
- **The writers**: ``ensure_tripwire`` merges idempotently, and every path that
  writes a product's settings (``transform_settings`` → ``init-product`` and
  ``/prawduct:migrate``, and ``prawduct-hook install-tripwire``) puts it there.
- **The nudge**: the ``tripwire-missing`` probe fires on an onboarded repo that
  lacks it, and through the composition root.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pytest

_PLUGIN_ROOT = Path(__file__).resolve().parent.parent / "plugin"
if str(_PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(_PLUGIN_ROOT))

from lib import plugin_activation as pa  # noqa: E402
from lib import unloaded_tripwire as tw  # noqa: E402
from lib import install_reference_probes as irp  # noqa: E402
from lib.advisory_store import (  # noqa: E402
    Codebase,
    ProjectState,
    clear_registry,
    make_codebase,
    run_all_probes,
)
from lib.migrate_plugin import INSTALL_REFERENCE, transform_settings  # noqa: E402
from conftest import scrubbed_env  # noqa: E402

_HOOK = _PLUGIN_ROOT / "bin" / "prawduct-hook"
_LOUD = "PRAWDUCT GOVERNANCE IS NOT ACTIVE"
_SOFT = "PRAWDUCT: could not verify"


# --- running the command -----------------------------------------------------


@pytest.fixture
def world(tmp_path):
    """A repo, another repo, a config dir, a home outside the repo, and a bin
    directory whose only ``python3`` is the interpreter running these tests."""
    repo = tmp_path / "repo"
    other = tmp_path / "other"
    config = tmp_path / "config"
    home = tmp_path / "home"
    bindir = tmp_path / "bin"
    for d in (repo, other, config / "plugins", home, bindir):
        d.mkdir(parents=True)
    (bindir / "python3").symlink_to(sys.executable)
    return {"repo": repo, "other": other, "config": config, "home": home, "bin": bindir}


def _manifest(world, content) -> Path:
    path = world["config"] / "plugins" / "installed_plugins.json"
    path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
    return path


def _run_hook(world, *, shell="/bin/sh", path=None, config=True, project=None):
    env = scrubbed_env(
        world["home"],
        PATH=path if path is not None else f"{world['bin']}:/usr/bin:/bin",
        CLAUDE_PROJECT_DIR=str(project or world["repo"]),
    )
    if config:
        env["CLAUDE_CONFIG_DIR"] = str(world["config"])
    proc = subprocess.run(
        [shell, "-c", tw.TRIPWIRE_COMMAND], capture_output=True, text=True, env=env
    )
    assert proc.returncode == 0, proc.stderr
    return proc.stdout


def _record(path) -> dict:
    return {"scope": "project", "projectPath": str(path), "version": "3.7.2"}


def test_empty_plugins_is_the_loud_line(world):
    """The field case (#1078): a fresh profile whose manifest is `{"plugins": {}}`."""
    _manifest(world, {"version": 2, "plugins": {}})
    out = _run_hook(world)
    assert out.startswith(_LOUD)
    assert "claude plugin install prawduct@prawduct" in out
    assert "--plugin-dir" in out
    assert str(world["config"]) in out


def test_user_scope_record_is_silent(world):
    _manifest(world, {"version": 2, "plugins": {pa.PLUGIN_ID: [{"scope": "user"}]}})
    assert _run_hook(world) == ""


def test_project_record_for_this_repo_is_silent(world):
    _manifest(world, {"version": 2, "plugins": {pa.PLUGIN_ID: [_record(world["repo"])]}})
    assert _run_hook(world) == ""


def test_project_record_through_a_symlink_is_silent(world, tmp_path):
    """The record and CLAUDE_PROJECT_DIR spell the same repo differently."""
    link = tmp_path / "link"
    link.symlink_to(world["repo"])
    _manifest(world, {"version": 2, "plugins": {pa.PLUGIN_ID: [_record(link)]}})
    assert _run_hook(world) == ""


def test_project_dir_through_a_symlink_is_silent(world, tmp_path):
    """The other direction: the session started through a symlink to the repo."""
    link = tmp_path / "link"
    link.symlink_to(world["repo"])
    _manifest(world, {"version": 2, "plugins": {pa.PLUGIN_ID: [_record(world["repo"].resolve())]}})
    assert _run_hook(world, project=link) == ""


def _linked_worktree(main: Path, wt: Path, *, relative: bool = False) -> Path:
    """The on-disk shape `git worktree add` leaves: a `.git` FILE in the
    worktree naming `<main>/.git/worktrees/<name>`, whose `commondir` is `../..`."""
    gitdir = main / ".git" / "worktrees" / wt.name
    gitdir.mkdir(parents=True)
    (gitdir / "commondir").write_text("../..\n")
    wt.mkdir(parents=True)
    pointer = gitdir.relative_to(wt, walk_up=True) if relative else gitdir
    (wt / ".git").write_text(f"gitdir: {pointer}\n")
    return wt


@pytest.mark.parametrize("relative", [False, True])
def test_a_worktree_of_the_recorded_checkout_is_silent(world, tmp_path, relative):
    """A project-scope record names the main checkout; `claude --worktree` starts
    the session in a linked worktree of it, where the plugin loads too."""
    if relative and sys.version_info < (3, 12):
        pytest.skip("Path.relative_to(walk_up=True) needs 3.12")
    (world["repo"] / ".git").mkdir()
    wt = _linked_worktree(world["repo"], tmp_path / "wt" / "feature", relative=relative)
    _manifest(world, {"version": 2, "plugins": {pa.PLUGIN_ID: [_record(world["repo"])]}})
    assert _run_hook(world, project=wt) == ""
    assert pa.plugin_activation_status(wt, plugins_file=world["config"] / "plugins" / "installed_plugins.json")["status"] == "active"


def test_a_worktree_of_an_unrecorded_checkout_is_still_the_loud_line(world, tmp_path):
    (world["other"] / ".git").mkdir()
    wt = _linked_worktree(world["other"], tmp_path / "wt" / "feature")
    _manifest(world, {"version": 2, "plugins": {pa.PLUGIN_ID: [_record(world["repo"])]}})
    assert _run_hook(world, project=wt).startswith(_LOUD)


def test_a_submodule_does_not_borrow_its_superprojects_record(world, tmp_path):
    """A submodule's `.git` file names a gitdir with no `commondir`."""
    (world["repo"] / ".git" / "modules" / "sub").mkdir(parents=True)
    sub = world["repo"] / "sub"
    sub.mkdir()
    (sub / ".git").write_text(f"gitdir: {world['repo'] / '.git' / 'modules' / 'sub'}\n")
    _manifest(world, {"version": 2, "plugins": {pa.PLUGIN_ID: [_record(world["repo"])]}})
    assert _run_hook(world, project=sub).startswith(_LOUD)
    assert pa.checkout_paths(sub.resolve()) == [sub.resolve()]


def test_record_for_a_different_repo_only_is_the_loud_line(world):
    _manifest(world, {"version": 2, "plugins": {pa.PLUGIN_ID: [_record(world["other"])]}})
    assert _run_hook(world).startswith(_LOUD)


@pytest.mark.parametrize(
    "content, reason",
    [
        ("{not json", "unreadable"),
        ({"version": 2, "plugins": []}, "unreadable"),
        ({"version": 2, "plugins": {pa.PLUGIN_ID: {"scope": "user"}}}, "unreadable"),
        # One record this check cannot read might have been the matching one.
        ({"version": 2, "plugins": {pa.PLUGIN_ID: ["x", _record("/elsewhere")]}}, "unreadable"),
    ],
)
def test_an_unreadable_manifest_never_claims_not_installed(world, content, reason):
    _manifest(world, content)
    out = _run_hook(world)
    assert out.startswith(_SOFT)
    assert f"({reason}:" in out
    assert _LOUD not in out


def test_a_missing_manifest_is_could_not_verify(world):
    """The module's rule: a missing file is ``unknown``, not ``inactive``."""
    out = _run_hook(world)
    assert out.startswith(_SOFT)
    assert "(missing:" in out


def test_a_missing_python3_is_still_visible(world):
    """No interpreter must not mean no output — the hook's sh half speaks."""
    _manifest(world, {"version": 2, "plugins": {}})
    empty = world["home"] / "nobin"
    empty.mkdir()
    out = _run_hook(world, path=str(empty))
    assert out.startswith(_SOFT)
    assert "(python3 not found:" in out


def test_a_python3_that_fails_to_run_is_still_visible(world):
    """The macOS `/usr/bin/python3` shim exists and exits non-zero."""
    _manifest(world, {"version": 2, "plugins": {pa.PLUGIN_ID: [{"scope": "user"}]}})
    shim = world["home"] / "shimbin"
    shim.mkdir()
    (shim / "python3").write_text("#!/bin/sh\necho 'xcrun: error' >&2\nexit 1\n")
    (shim / "python3").chmod(0o755)
    out = _run_hook(world, path=f"{shim}:/usr/bin:/bin")
    assert out.startswith(_SOFT)
    assert "(python3 exited 1, so the check did not finish:" in out
    assert "not found" not in out


def test_default_config_dir_is_home_dot_claude(world):
    (world["home"] / ".claude" / "plugins").mkdir(parents=True)
    (world["home"] / ".claude" / "plugins" / "installed_plugins.json").write_text(
        json.dumps({"version": 2, "plugins": {}})
    )
    assert _run_hook(world, config=False).startswith(_LOUD)


@pytest.mark.parametrize("shell", ["/bin/sh", "/bin/bash"])
def test_runs_the_same_under_sh_and_bash(world, shell):
    """Claude Code runs a command hook through `sh -c` or bash by default."""
    if not Path(shell).exists():
        pytest.skip(f"{shell} not present")
    _manifest(world, {"version": 2, "plugins": {}})
    assert _run_hook(world, shell=shell).startswith(_LOUD)
    _manifest(world, {"version": 2, "plugins": {pa.PLUGIN_ID: [{"scope": "user"}]}})
    assert _run_hook(world, shell=shell) == ""


@pytest.mark.parametrize(
    "content",
    [
        {"version": 2, "plugins": {}},
        {"version": 2, "plugins": {pa.PLUGIN_ID: [{"scope": "user"}]}},
        {"version": 2, "plugins": {pa.PLUGIN_ID: [{"scope": "global"}]}},
        {"version": 2, "plugins": {pa.PLUGIN_ID: [{"scope": "local", "projectPath": "REPO"}]}},
        {"version": 2, "plugins": {pa.PLUGIN_ID: [{"scope": "local", "projectPath": "OTHER"}]}},
        {"version": 2, "plugins": {pa.PLUGIN_ID: [{"scope": "project"}]}},
        {"version": 2, "plugins": {pa.PLUGIN_ID: "nope"}},
        {"version": 2},
        [],
        "{broken",
    ],
)
def test_verdict_agrees_with_plugin_activation(world, content):
    """The hook inlines ``plugin_activation``'s rule; the two must agree."""
    if isinstance(content, dict):
        content = json.loads(
            json.dumps(content).replace('"REPO"', json.dumps(str(world["repo"])))
            .replace('"OTHER"', json.dumps(str(world["other"])))
        )
    path = _manifest(world, content)
    (world["repo"] / ".git").mkdir()
    wt = _linked_worktree(world["repo"], world["home"] / "wt")
    for project in (world["repo"], wt):
        expected = pa.plugin_activation_status(project, plugins_file=path)["status"]
        out = _run_hook(world, project=project)
        got = "active" if out == "" else "inactive" if out.startswith(_LOUD) else "unknown"
        assert got == expected, (project, out)


# --- enabledPlugins: installed is not loaded (#1246) ---------------------------

_DISABLED = "PRAWDUCT GOVERNANCE IS SWITCHED OFF"
_USER_INSTALL = {"version": 2, "plugins": {pa.PLUGIN_ID: [{"scope": "user"}]}}


def _settings(path: Path, value) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"enabledPlugins": {pa.PLUGIN_ID: value}}), encoding="utf-8")
    return path


def _local(world) -> Path:
    return world["repo"] / ".claude" / "settings.local.json"


def _project(world) -> Path:
    return world["repo"] / ".claude" / "settings.json"


def _user(world) -> Path:
    return world["config"] / "settings.json"


def _verdict(world, managed: Path) -> str:
    """The inline verdict run directly, so a test can name the managed-settings
    directory the shell half hard-codes to the machine's real one.

    Run in this process: the script is a string of Python reading its three arguments and `HOME`,
    so a fresh interpreter adds nothing but a child no runner can replay. It ends in
    `sys.exit(0)` after printing its verdict, which is read as the interpreter reads it."""
    argv = [
        "-c", str(world["config"] / "plugins" / "installed_plugins.json"), str(world["repo"]), str(managed),
    ]
    out = io.StringIO()
    code = 0
    with mock.patch.dict(os.environ, {"HOME": str(world["home"])}), \
            mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(out):
        try:
            exec(compile(tw._VERDICT_PY, "<verdict>", "exec"), {"__name__": "__main__"})
        except SystemExit as exc:
            code = exc.code or 0
    assert code == 0, f"the verdict script exited {code}"
    return out.getvalue().strip()


def test_a_project_setting_of_false_is_the_disabled_line_naming_the_file(world):
    """The report's repro: installed at user scope, switched off for the repo."""
    _manifest(world, _USER_INSTALL)
    path = _settings(_project(world), False)
    out = _run_hook(world)
    assert out.startswith(_DISABLED)
    assert str(path.resolve()) in out
    assert "/prawduct:repo-disable" in out, "a deliberate opt-out must be named, not accused"
    assert not out.startswith(_LOUD)
    # Control: the same file saying true is silent.
    _settings(_project(world), True)
    assert _run_hook(world) == ""


@pytest.mark.parametrize("where,value,expect", [
    # The highest-precedence file naming the plugin decides, key by key.
    ({"local": True, "project": False}, None, ""),
    ({"local": False, "project": True}, "local", _DISABLED),
    ({"user": False}, "user", _DISABLED),
    ({"project": True, "user": False}, None, ""),
    ({"project": "yes"}, None, ""),  # not a boolean: never claim it is off
])
def test_precedence_local_then_project_then_user(world, where, value, expect):
    _manifest(world, _USER_INSTALL)
    files = {"local": _local(world), "project": _project(world), "user": _user(world)}
    for name, setting in where.items():
        _settings(files[name], setting)
    out = _run_hook(world)
    if expect:
        assert out.startswith(expect)
        assert str(files[value].resolve() if value != "user" else files[value]) in out
    else:
        assert out == ""


def test_an_unreadable_settings_file_is_passed_over(world):
    _manifest(world, _USER_INSTALL)
    _local(world).parent.mkdir(parents=True)
    _local(world).write_text("{broken", encoding="utf-8")
    _settings(_project(world), False)
    assert _run_hook(world).startswith(_DISABLED)


def test_not_installed_is_still_the_loud_line_even_when_disabled(world):
    """Installing is the first fix; the disabled line would send them to the wrong one."""
    _manifest(world, {"version": 2, "plugins": {}})
    _settings(_project(world), False)
    assert _run_hook(world).startswith(_LOUD)


def test_managed_settings_outrank_the_project_and_drop_ins_outrank_the_base(world, tmp_path):
    """Claude Code merges managed-settings.json first, then each drop-in in name
    order with later files winning, and ignores hidden files."""
    managed = tmp_path / "managed"
    drop_ins = managed / "managed-settings.d"
    _manifest(world, _USER_INSTALL)
    _settings(_local(world), True)
    assert _verdict(world, managed) == "active"
    _settings(managed / "managed-settings.json", False)
    assert _verdict(world, managed) == "disabled:" + str(managed / "managed-settings.json")
    # A drop-in naming the plugin overrides the base file, in either direction.
    _settings(drop_ins / "10-allow.json", True)
    assert _verdict(world, managed) == "active"
    _settings(drop_ins / "50-block.json", False)
    assert _verdict(world, managed) == "disabled:" + str(drop_ins / "50-block.json")
    # Hidden and non-.json files are not read. Alone beside the base file, so a
    # real drop-in cannot decide first and hide whether they were read.
    for f in drop_ins.iterdir():
        f.unlink()
    _settings(drop_ins / ".90-hidden.json", True)
    _settings(drop_ins / "90-notes.txt", True)
    assert _verdict(world, managed) == "disabled:" + str(managed / "managed-settings.json")


@pytest.mark.uncacheable("its subject is a fresh interpreter started under the C locale")
def test_settings_are_read_as_utf8_whatever_the_locale(world, tmp_path):
    """The lib reads settings as UTF-8; under an ASCII locale the inline copy
    must too, or a non-ASCII file is skipped and the two disagree."""
    _manifest(world, _USER_INSTALL)
    _local(world).parent.mkdir(parents=True)
    _local(world).write_text(
        json.dumps({"note": "caf\u00e9", "enabledPlugins": {pa.PLUGIN_ID: False}}, ensure_ascii=False),
        encoding="utf-8",
    )
    _settings(_project(world), True)
    proc = subprocess.run(
        [sys.executable, "-c", tw._VERDICT_PY,
         str(world["config"] / "plugins" / "installed_plugins.json"), str(world["repo"]),
         str(tmp_path / "managed")],
        capture_output=True, text=True,
        env=scrubbed_env(world["home"], LC_ALL="C", LANG="C", PYTHONUTF8="0", PYTHONCOERCECLOCALE="0"),
    )
    assert proc.stdout.strip() == "disabled:" + str(_local(world).resolve())


@pytest.mark.parametrize("platform,uname", [
    ("darwin", "Darwin"), ("linux", "Linux"), ("win32", "MINGW64_NT-10.0"),
])
def test_the_shell_picks_the_managed_directory_the_lib_names(tmp_path, platform, uname):
    """One directory per OS, chosen by uname in the shell and sys.platform in the
    lib; a fake uname on PATH lets every branch run here."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    fake = bindir / "uname"
    fake.write_text(f"#!/bin/sh\necho {uname}\n")
    fake.chmod(0o755)
    case = next(line for line in tw.TRIPWIRE_COMMAND.splitlines() if line.startswith("case \"$(uname"))
    proc = subprocess.run(
        ["/bin/sh", "-c", case + '\nprintf %s "$d"'], capture_output=True, text=True,
        env={"PATH": f"{bindir}:/usr/bin:/bin"},
    )
    expected = pa.managed_settings_dirs(platform)[0].replace("\\", "/")
    assert proc.stdout == expected


@pytest.mark.parametrize("settings", [
    {},
    {"project": False},
    {"local": True, "project": False},
    {"local": False},
    {"user": False},
    {"project": True, "user": False},
    {"managed": False, "local": True},
    {"managed": True, "drop_in": False},
    {"managed": False, "drop_in": True},
    {"drop_in": True, "drop_in_later": False},
    {"local": "{broken", "project": False},
    {"project": "yes"},
])
@pytest.mark.parametrize("installed", [True, False])
def test_disabled_verdict_agrees_with_plugin_activation(world, tmp_path, settings, installed):
    """The hook inlines ``plugin_activation.disabled_by``; the two must agree."""
    managed = tmp_path / "managed"
    path = _manifest(world, _USER_INSTALL if installed else {"version": 2, "plugins": {}})
    files = {
        "local": _local(world), "project": _project(world), "user": _user(world),
        "managed": managed / "managed-settings.json",
        "drop_in": managed / "managed-settings.d" / "10-a.json",
        "drop_in_later": managed / "managed-settings.d" / "20-b.json",
    }
    for name, value in settings.items():
        if value == "{broken":
            files[name].parent.mkdir(parents=True, exist_ok=True)
            files[name].write_text(value, encoding="utf-8")
        else:
            _settings(files[name], value)
    result = pa.plugin_activation_status(world["repo"], plugins_file=path, managed_dirs=(managed,))
    got = _verdict(world, managed)
    word = got.split(":", 1)[0]
    assert word == result["status"], (settings, got, result)
    if word == pa.DISABLED:
        assert got.split(":", 1)[1] == result["disabled_by"]


def test_the_matcher_is_the_banner_hooks_own():
    """'No banner appeared' and 'the tripwire would have spoken' must cover the
    same session starts — read from the plugin's hooks.json, not restated."""
    hooks = json.loads((_PLUGIN_ROOT / "hooks" / "hooks.json").read_text())["hooks"]
    banner = [
        g["matcher"] for g in hooks["SessionStart"]
        if any("hooks/banner.py" in h["command"] for h in g["hooks"])
    ]
    assert banner == [tw.TRIPWIRE_MATCHER]


def test_the_plugin_id_is_the_install_contracts():
    from lib.migrate_plugin import PLUGIN_ID

    assert tw.PLUGIN_ID is PLUGIN_ID
    assert next(iter(INSTALL_REFERENCE["enabledPlugins"])) in tw.TRIPWIRE_COMMAND


def test_the_python_half_survives_sh_single_quoting():
    """The verdict is wrapped in sh single quotes, which nothing can escape."""
    assert "'" not in tw._VERDICT_PY
    assert tw.TRIPWIRE_COMMAND.startswith(tw.TRIPWIRE_TAG + "\n")


# --- the merge ---------------------------------------------------------------


def test_ensure_adds_to_fresh_settings():
    data: dict = {}
    assert tw.ensure_tripwire(data) is True
    assert data["hooks"]["SessionStart"] == [tw.TRIPWIRE_GROUP]
    assert tw.tripwire_state(data) == tw.PRESENT


def test_ensure_keeps_other_hooks_and_a_second_run_changes_nothing():
    mine = {"matcher": "startup", "hooks": [{"type": "command", "command": "echo hi"}]}
    data = {
        "permissions": {"allow": ["Bash(ls)"]},
        "hooks": {"SessionStart": [mine], "Stop": [{"hooks": [{"type": "command", "command": "x"}]}]},
    }
    assert tw.ensure_tripwire(data) is True
    snapshot = json.dumps(data, sort_keys=True)
    assert tw.ensure_tripwire(data) is False
    assert json.dumps(data, sort_keys=True) == snapshot
    assert data["hooks"]["SessionStart"] == [mine, tw.TRIPWIRE_GROUP]
    assert data["hooks"]["Stop"] and data["permissions"] == {"allow": ["Bash(ls)"]}


def test_ensure_replaces_a_stale_copy_rather_than_adding_a_second():
    old = {"type": "command", "command": ": prawduct-unloaded-tripwire v0\necho old"}
    mine = {"type": "command", "command": "echo mine"}
    data = {"hooks": {"SessionStart": [{"matcher": "startup", "hooks": [mine, old]}]}}
    assert tw.tripwire_state(data) == tw.STALE
    assert tw.ensure_tripwire(data) is True
    groups = data["hooks"]["SessionStart"]
    assert groups == [{"matcher": "startup", "hooks": [mine]}, tw.TRIPWIRE_GROUP]


def test_replacing_a_stale_copy_alone_in_its_group_drops_the_empty_group():
    old = {"matcher": "startup", "hooks": [
        {"type": "command", "command": ": prawduct-unloaded-tripwire v0\necho old"}
    ]}
    data = {"hooks": {"SessionStart": [old]}}
    assert tw.ensure_tripwire(data) is True
    assert data["hooks"]["SessionStart"] == [tw.TRIPWIRE_GROUP]


@pytest.mark.parametrize(
    "data", [{"hooks": None}, {"hooks": {"SessionStart": None}}, {"hooks": {"Stop": []}}]
)
def test_a_null_hooks_value_reads_as_absent(data):
    assert tw.tripwire_state(data) == tw.ABSENT
    assert tw.ensure_tripwire(data) is True
    assert data["hooks"]["SessionStart"] == [tw.TRIPWIRE_GROUP]


@pytest.mark.parametrize(
    "hooks, named",
    [
        ([], "`hooks` is a JSON array"),
        ("x", "`hooks` is a JSON string"),
        ({"SessionStart": {"a": 1}}, "`hooks.SessionStart` is a JSON object"),
        ({"SessionStart": 3}, "`hooks.SessionStart` is a JSON number"),
    ],
)
def test_a_malformed_shape_is_named(hooks, named):
    data = {"hooks": hooks}
    assert tw.tripwire_state(data) == tw.MALFORMED
    assert tw.malformed_shape(data).startswith(named)


def test_ensure_leaves_a_malformed_hooks_shape_alone():
    data = {"hooks": {"SessionStart": {"not": "a list"}}}
    assert tw.tripwire_state(data) == tw.MALFORMED
    assert tw.ensure_tripwire(data) is False
    assert data == {"hooks": {"SessionStart": {"not": "a list"}}}


def test_transform_settings_writes_it_once_and_keeps_it(tmp_path):
    """The migrate/init writer strips legacy `product-hook` wiring; the tripwire
    must not look like it, and a re-run must not add a second copy."""
    (tmp_path / ".claude").mkdir()
    settings = tmp_path / ".claude" / "settings.json"
    settings.write_text(json.dumps({
        "hooks": {"SessionStart": [
            {"hooks": [{"type": "command", "command": "python3 tools/product-hook clear"}]},
            {"hooks": [{"type": "command", "command": "echo mine"}]},
        ]}
    }))
    assert transform_settings(tmp_path) is True
    assert transform_settings(tmp_path) is False
    data = json.loads(settings.read_text())
    commands = [h["command"] for g in data["hooks"]["SessionStart"] for h in g["hooks"]]
    assert commands == ["echo mine", tw.TRIPWIRE_COMMAND]
    assert data["enabledPlugins"] == INSTALL_REFERENCE["enabledPlugins"]


def test_transform_settings_survives_null_hooks(tmp_path):
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "settings.json").write_text('{"hooks": null}')
    assert transform_settings(tmp_path) is True
    data = json.loads((tmp_path / ".claude" / "settings.json").read_text())
    assert tw.tripwire_state(data) == tw.PRESENT


def test_init_product_says_when_a_malformed_hooks_shape_kept_the_hook_out(tmp_path):
    from lib.init_product import init_product

    repo = tmp_path / "product"
    (repo / ".claude").mkdir(parents=True)
    (repo / ".claude" / "settings.json").write_text('{"hooks": {"SessionStart": {"x": 1}}}')
    for apply in (False, True):
        result = init_product(repo, "Product", apply=apply)
        named = [w for w in result["warnings"] if "tripwire not written" in w]
        assert len(named) == 1, result["warnings"]
        assert "`hooks.SessionStart` is a JSON object" in named[0]


def test_init_product_does_not_warn_on_a_normal_repo(tmp_path):
    from lib.init_product import init_product

    repo = tmp_path / "product"
    repo.mkdir()
    result = init_product(repo, "Product", apply=True)
    assert not [w for w in result["warnings"] if "tripwire" in w]


def test_migrate_says_when_a_malformed_hooks_shape_kept_the_hook_out(tmp_path):
    from lib.migrate_plugin import migrate_to_plugin as migrate

    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "settings.json").write_text('{"hooks": []}')
    for apply in (False, True):
        result = migrate(tmp_path, apply=apply)
        named = [n for n in result["notes"] if "tripwire not written" in n]
        assert len(named) == 1, result["notes"]
        assert "`hooks` is a JSON array" in named[0]


def test_init_product_writes_it(tmp_path):
    from lib.init_product import init_product

    repo = tmp_path / "product"
    repo.mkdir()
    result = init_product(repo, "Product", apply=True)
    assert ".claude/settings.json" in result["created"]
    data = json.loads((repo / ".claude" / "settings.json").read_text())
    assert tw.tripwire_state(data) == tw.PRESENT


def test_init_product_adds_it_to_settings_that_carry_only_the_reference(tmp_path):
    """A repo whose settings already match the install reference still lacks the
    hook, so init-product must not report the file as already done."""
    from lib.init_product import init_product

    repo = tmp_path / "product"
    (repo / ".claude").mkdir(parents=True)
    (repo / ".claude" / "settings.json").write_text(json.dumps(INSTALL_REFERENCE))
    result = init_product(repo, "Product", apply=True)
    assert ".claude/settings.json" in result["edited"]
    data = json.loads((repo / ".claude" / "settings.json").read_text())
    assert tw.tripwire_state(data) == tw.PRESENT


# --- the CLI writer ----------------------------------------------------------


def _cli(root: Path, *args: str) -> subprocess.CompletedProcess:
    from _hook_inproc import run_hook  # noqa: PLC0415

    home = root.parent / "_home"
    home.mkdir(exist_ok=True)
    return run_hook(
        "install-tripwire", *args,
        cwd=root.parent,
        env={"HOME": str(home), "CLAUDE_PLUGIN_ROOT": str(_PLUGIN_ROOT),
             "CLAUDE_PROJECT_DIR": str(root)},
    )


def _onboarded(root: Path, **extra) -> Path:
    (root / ".claude").mkdir(parents=True, exist_ok=True)
    path = root / ".claude" / "settings.json"
    path.write_text(json.dumps({**json.loads(json.dumps(INSTALL_REFERENCE)), **extra}, indent=2))
    return path


def test_cli_dry_run_reports_absent_and_writes_nothing(tmp_path):
    path = _onboarded(tmp_path)
    before = path.read_bytes()
    proc = _cli(tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert "install-tripwire (dry-run): absent" in proc.stdout
    assert "--apply to write it" in proc.stdout
    assert path.read_bytes() == before


def test_cli_apply_writes_and_is_idempotent(tmp_path):
    path = _onboarded(tmp_path, permissions={"allow": ["Bash(ls)"]})
    proc = _cli(tmp_path, "--apply")
    assert proc.returncode == 0, proc.stderr
    assert "Wrote" in proc.stdout
    data = json.loads(path.read_text())
    assert tw.tripwire_state(data) == tw.PRESENT
    assert data["permissions"] == {"allow": ["Bash(ls)"]}
    assert data["enabledPlugins"] == INSTALL_REFERENCE["enabledPlugins"]
    after = path.read_bytes()
    again = _cli(tmp_path, "--apply", "--json")
    assert again.returncode == 0
    assert json.loads(again.stdout) == {
        "status": "present", "applied": False, "path": str(path), "reason": None,
    }
    assert path.read_bytes() == after


def test_cli_refuses_a_malformed_file_and_writes_nothing(tmp_path):
    (tmp_path / ".claude").mkdir()
    path = tmp_path / ".claude" / "settings.json"
    path.write_text("{ not json")
    proc = _cli(tmp_path, "--apply")
    assert proc.returncode == 1
    assert "malformed" in proc.stdout
    assert path.read_text() == "{ not json"


def test_cli_rejects_unknown_flags(tmp_path):
    assert _cli(tmp_path, "--force").returncode == 2


# --- the nudge ---------------------------------------------------------------


@pytest.fixture
def _isolated_registry():
    clear_registry()
    yield
    clear_registry()


def test_probe_fires_on_an_onboarded_repo_without_it(tmp_path):
    _onboarded(tmp_path)
    out = irp.probe_tripwire_missing(ProjectState({}), Codebase(root=tmp_path))
    assert [c.type for c in out] == ["tripwire-missing"]
    assert out[0].recommended_action == "/prawduct:doctor"
    assert "has no unloaded-plugin tripwire hook" in out[0].trigger_summary


def test_probe_fires_on_a_stale_copy(tmp_path):
    _onboarded(tmp_path, hooks={"SessionStart": [{"hooks": [
        {"type": "command", "command": ": prawduct-unloaded-tripwire v0\necho old"}
    ]}]})
    out = irp.probe_tripwire_missing(ProjectState({}), Codebase(root=tmp_path))
    assert "older copy" in out[0].trigger_summary


def test_probe_is_inert_once_the_doctor_repair_ran(tmp_path):
    """Following the advisory's route clears it: the repair is the resolution."""
    _onboarded(tmp_path)
    assert irp.probe_tripwire_missing(ProjectState({}), Codebase(root=tmp_path))
    assert _cli(tmp_path, "--apply").returncode == 0
    assert irp.probe_tripwire_missing(ProjectState({}), Codebase(root=tmp_path)) == []


def test_probe_fires_on_a_malformed_hooks_shape_naming_it(tmp_path):
    _onboarded(tmp_path, hooks={"SessionStart": "oops"})
    out = irp.probe_tripwire_missing(ProjectState({}), Codebase(root=tmp_path))
    assert [c.type for c in out] == ["tripwire-missing"]
    assert "`hooks.SessionStart` is a JSON string" in out[0].evidence[0]
    assert "`hooks.SessionStart` is a JSON string" in out[0].trigger_summary
    assert "by hand" in out[0].owner_action


def test_dismissing_the_advisory_silences_it(tmp_path, _isolated_registry):
    """The consumer note's opt-out: dismiss it, and the next sync keeps it
    dismissed rather than raising it again."""
    from lib import advisory_store as store

    _onboarded(tmp_path)
    (tmp_path / ".prawduct").mkdir()
    irp.register()
    store.run_sync_advisories(tmp_path)
    ids = [a["id"] for a in store.read_store(tmp_path)["advisories"]
           if a.get("type") == "tripwire-missing" and a.get("state") == "active"]
    assert len(ids) == 1
    store.dismiss(tmp_path, ids[0], "we do not want the hook")
    assert store.run_sync_advisories(tmp_path)["active"] == 0
    states = {a["id"]: a["state"] for a in store.read_store(tmp_path)["advisories"]}
    assert states[ids[0]] == "dismissed"


def test_probe_is_inert_on_a_repo_that_never_onboarded(tmp_path):
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "settings.json").write_text("{}")
    assert irp.probe_tripwire_missing(ProjectState({}), Codebase(root=tmp_path)) == []
    assert irp.probe_tripwire_missing(ProjectState({}), Codebase(root=tmp_path / "x")) == []


def test_the_contract_drift_probe_accepts_settings_carrying_the_tripwire(tmp_path):
    path = _onboarded(tmp_path)
    data = json.loads(path.read_text())
    tw.ensure_tripwire(data)
    path.write_text(json.dumps(data))
    assert irp.probe_install_reference_drift(ProjectState({}), Codebase(root=tmp_path)) == []


def test_probe_is_wired_into_the_composition_root(tmp_path, _isolated_registry):
    from lib.probe_families import register_all

    _onboarded(tmp_path)
    register_all()
    fired = [
        c for c in run_all_probes(ProjectState({}), make_codebase(tmp_path))
        if c.feature == irp.FEATURE and c.type == "tripwire-missing"
    ]
    assert len(fired) == 1
