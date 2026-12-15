"""Whether the prawduct plugin is actually LOADED for a given repo.

A repo can carry a byte-perfect install reference — ``.claude/settings.json``
with ``extraKnownMarketplaces.prawduct`` and
``enabledPlugins["prawduct@prawduct"] = true`` — a fully scaffolded
``.prawduct/``, and a governance anchor (in ``AGENTS.md``, imported by
``CLAUDE.md``) describing a Stop hook that blocks, and still have **no
governance whatsoever**: no
session banner, no ``/prawduct:*`` skills, no hooks. Project-scope *enablement*
is not *installation*. The harness additionally requires a record in
``~/.claude/plugins/installed_plugins.json`` whose ``projectPath`` is that repo.
And installation is not loading: a settings file whose ``enabledPlugins`` sets
the plugin to ``false`` for the repo switches it off there (:func:`disabled_by`).

**Why this cannot be a session probe.** Every other "is this repo healthy"
check prawduct owns runs *inside* the repo's own session — an advisory probe, or
a ``/prawduct:doctor`` step. Neither can reach this failure, because both are
delivered BY the plugin: when the plugin does not load, the probe does not run
and the skill cannot be invoked. So this rule runs in two places that the plugin
does not deliver. Here, from *outside* the repo — the onboarding session, which
lives elsewhere and can see the target, which is why this module takes an
explicit ``project_dir`` and its caller is ``/prawduct:onboard`` rather than a
probe registry. And inside the repo's own sessions, as the project-level
SessionStart hook ``lib/unloaded_tripwire.py`` writes into the repo's committed
settings: a self-contained copy of this rule, because the plugin it would import
is the thing that is absent. ``tests/test_unloaded_tripwire.py`` holds the two to
the same verdicts.

**Fail-soft, and never in the direction of a false accusation.**
``installed_plugins.json`` is a Claude Code *internal* file — not a documented
contract prawduct is entitled to rely on. Every read or shape problem therefore
yields ``unknown`` ("could not verify"), never ``inactive`` ("not installed").
The two are different answers and the distinction is load-bearing: telling an
operator their plugin is not installed, when in truth a file could not be parsed,
sends them to reinstall something that was never broken. Only a file that read
cleanly and demonstrably lacks a matching record returns ``inactive``.

**Structural parsing, not version-gating.** The file carries a top-level
``version`` (2 at time of writing). This module does not branch on it. It looks
for the shape it needs — ``plugins`` as a mapping, the plugin's entry as a list
of records — and reports ``unknown`` when that shape is absent. A harness release
that bumps the version while keeping the shape keeps working; one that changes
the shape says "could not verify" instead of guessing. Version-gating would have
inverted both cases. The observed ``version`` rides along in the result for
diagnostics, and nothing reads it to reach a verdict.

Return-value based per ``project-preferences.md``: this returns a status dict and
raises nothing. The CLI wrapper in ``bin/prawduct-hook`` maps it to an exit code.
"""

from __future__ import annotations

import json
import shlex
import os
import sys
from pathlib import Path

from . import host

#: The plugin as the harness names it: ``<plugin>@<marketplace>``.
PLUGIN_ID = "prawduct@prawduct"

#: Where, under the host's config home, the harness records what is installed
#: where.
PLUGINS_FILE_IN_CONFIG = ("plugins", "installed_plugins.json")

#: ``scope`` values that make a record apply to every project rather than one.
#: A user-scope install governs the target repo without naming it, so a record
#: carrying one satisfies the check with no path comparison.
_GLOBAL_SCOPES = frozenset({"user", "global"})

ACTIVE = "active"
INACTIVE = "inactive"
UNKNOWN = "unknown"
#: Installed for this repo, but a settings file's ``enabledPlugins`` switches
#: it off here. Installation is not loading: a ``false`` loads nothing, the same
#: outcome as ``inactive`` with a different fix.
DISABLED = "disabled"

#: Where Claude Code reads file-based managed (organisation) settings: one
#: directory per OS, keyed by ``sys.platform``, with Linux and WSL the default.
#: A ``false`` there blocks the plugin, and no other source overrides it.
#: (code.claude.com managed-settings, read 2026-11-25.)
MANAGED_SETTINGS_DIR_BY_PLATFORM = {
    "darwin": "/Library/Application Support/ClaudeCode",
    "win32": "C:\\Program Files\\ClaudeCode",
}
MANAGED_SETTINGS_DIR_DEFAULT = "/etc/claude-code"


#: A test suite's stand-in for this machine's managed-settings directory, read
#: only when no platform is named. The real one belongs to whoever administers
#: the machine, so a test that read it would answer differently on each. The
#: name is unmistakably a fixture; nothing a consumer sets carries it.
PINNED_MANAGED_DIR_ENV = "PRAWDUCT_TEST_ONLY_MANAGED_SETTINGS_DIR"


def managed_settings_dirs(platform: str | None = None) -> tuple[str, ...]:
    """The managed-settings directory Claude Code reads on this OS, as a
    one-element tuple: it reads that OS's directory and no other."""
    if platform is None and os.environ.get(PINNED_MANAGED_DIR_ENV):
        return (os.environ[PINNED_MANAGED_DIR_ENV],)
    key = sys.platform if platform is None else platform
    return (MANAGED_SETTINGS_DIR_BY_PLATFORM.get(key, MANAGED_SETTINGS_DIR_DEFAULT),)

#: How a read of the manifest went. ``missing`` is kept apart from
#: ``unreadable`` because a profile that never installed a plugin is ordinary,
#: while a file that exists and cannot be read is a question left unanswered.
MANIFEST_OK = "ok"
MANIFEST_MISSING = "missing"
MANIFEST_UNREADABLE = "unreadable"


def read_installed_plugins(path: Path) -> dict:
    """The manifest's ``plugins`` mapping, read and shape-checked once for
    every reader of the file.

    Returns ``{"status", "reason", "plugins", "version"}``: ``status`` is one of
    the ``MANIFEST_*`` values, ``reason`` names the problem (``None`` when
    ``ok``), ``plugins`` is the mapping (empty unless ``ok``) and ``version`` is
    the top-level ``version`` for diagnostics. Only the file and its top-level
    shape are checked here; what a record must carry depends on the question
    asked of it, so each caller validates the records it reads and must treat a
    record it cannot read as an unanswered question, never as an absent one.
    """
    def failed(status: str, reason: str, version=None) -> dict:
        return {"status": status, "reason": reason, "plugins": {}, "version": version}

    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return failed(
            MANIFEST_MISSING,
            "the harness's installed-plugins manifest does not exist at this "
            "path, so what is installed cannot be read",
        )
    except (OSError, UnicodeDecodeError) as exc:
        return failed(
            MANIFEST_UNREADABLE,
            f"the installed-plugins manifest could not be read "
            f"({exc.__class__.__name__})",
        )
    try:
        manifest = json.loads(raw)
    except json.JSONDecodeError as exc:
        return failed(
            MANIFEST_UNREADABLE,
            f"the installed-plugins manifest is not valid JSON (line {exc.lineno})",
        )
    if not isinstance(manifest, dict):
        return failed(MANIFEST_UNREADABLE, "the installed-plugins manifest is not a JSON object")
    version = manifest.get("version")
    plugins = manifest.get("plugins")
    if not isinstance(plugins, dict):
        return failed(
            MANIFEST_UNREADABLE,
            "the installed-plugins manifest has no `plugins` object — its shape "
            "is not the one this check knows how to read",
            version,
        )
    return {"status": MANIFEST_OK, "reason": None, "plugins": plugins, "version": version}


def default_plugins_file() -> Path:
    """The harness's installed-plugins manifest, under ``host.config_home``.

    Resolved at call time rather than import time so a test or a caller that
    sets the environment variable is not defeated by import ordering.
    """
    return host.config_home().joinpath(*PLUGINS_FILE_IN_CONFIG)


def checkout_paths(target: Path) -> list[Path]:
    """The resolved directories an install record may name to cover ``target``.

    ``target`` itself, and — when ``target`` is a linked git worktree — the main
    checkout it belongs to: a project- or local-scope record names the checkout
    it was installed from, and a worktree of that checkout loads the plugin
    too. A linked worktree's ``.git`` is a file reading ``gitdir: <path>``, and
    that gitdir's ``commondir`` file leads to the main checkout's ``.git``. A
    submodule's ``.git`` file names a gitdir with no ``commondir``, so it adds
    nothing. Read from files, never by running git, because the tripwire hook
    holds the same rule in a self-contained copy.
    """
    paths = [target]
    try:
        pointer = (target / ".git").read_text(encoding="utf-8").strip()
        if not pointer.startswith("gitdir:"):
            return paths
        gitdir = target / pointer[len("gitdir:"):].strip()
        common = (gitdir / "commondir").read_text(encoding="utf-8").strip()
        common_dir = (gitdir / common).resolve()
    except (OSError, ValueError, RuntimeError):
        return paths
    if common and common_dir.name == ".git":
        paths.append(common_dir.parent)
    return paths


def _same_path(a: str, b: Path) -> bool:
    """Whether ``a`` names the same directory as ``b``.

    Compares resolved paths so a symlinked or trailing-slash spelling of the
    same repo still matches. A path that cannot be resolved (it no longer
    exists, or is not a valid path) is simply not a match — this is a
    comparison, not a validation, and the caller has already decided what an
    absent match means.
    """
    try:
        return Path(a).expanduser().resolve() == b
    except (OSError, ValueError, RuntimeError):
        return False


def settings_sources(
    project_dir: Path, config_home: Path, managed_dirs=None
) -> list[Path]:
    """The settings files that can carry ``enabledPlugins``, highest precedence
    first: managed, then the project's local and shared files, then the user's.

    Within managed, Claude Code merges ``managed-settings.json`` first and then
    each ``managed-settings.d/*.json`` in alphabetical order, later files
    winning, and ignores hidden files. Highest first, that is the drop-ins in
    reverse name order, then the base file.

    Not listed, because a file read cannot see them: a ``--settings`` file
    given on the command line (between managed and local), and managed policy
    delivered by MDM or a remote source rather than a file.
    """
    sources: list[Path] = []
    for managed in managed_settings_dirs() if managed_dirs is None else managed_dirs:
        managed = Path(managed)
        try:
            drop_ins = sorted(
                name for name in (p.name for p in (managed / "managed-settings.d").iterdir())
                if name.endswith(".json") and not name.startswith(".")
            )
        except OSError:
            drop_ins = []
        sources.extend(managed / "managed-settings.d" / name for name in reversed(drop_ins))
        sources.append(managed / "managed-settings.json")
    claude = Path(project_dir) / ".claude"
    sources += [claude / "settings.local.json", claude / "settings.json", Path(config_home) / "settings.json"]
    return sources


def disabled_by(
    project_dir: Path,
    config_home: Path,
    *,
    plugin_id: str = PLUGIN_ID,
    managed_dirs=None,
) -> Path | None:
    """The settings file whose ``enabledPlugins`` switches ``plugin_id`` off for
    this project, or ``None``.

    Claude Code resolves ``enabledPlugins`` key by key: for each plugin id, the
    value that applies is the one from the highest-precedence source that
    mentions the id. So the first source naming the plugin decides, and only a
    literal ``false`` there disables it. A file that cannot be read or parsed is
    passed over, and a value that is not a boolean reads as not disabling,
    because this check never claims governance is off on a guess.
    ``unloaded_tripwire`` carries an inline copy of this rule, held to it by
    ``tests/test_unloaded_tripwire.py``.
    """
    for source in settings_sources(project_dir, config_home, managed_dirs):
        try:
            data = json.loads(source.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError):
            continue
        enabled = data.get("enabledPlugins") if isinstance(data, dict) else None
        if not isinstance(enabled, dict) or plugin_id not in enabled:
            continue
        return source if enabled[plugin_id] is False else None
    return None


def plugin_activation_status(
    project_dir: str | Path,
    *,
    plugin_id: str = PLUGIN_ID,
    plugins_file: str | Path | None = None,
    managed_dirs=None,
) -> dict:
    """Whether ``plugin_id`` will load for ``project_dir``: installed for it,
    and not switched off by ``enabledPlugins``.

    Returns a dict carrying:

    ``status``
        ``"active"`` — a record covers this repo (path match, or a global-scope
        install) and no setting disables it. ``"inactive"`` — the manifest read
        cleanly and holds no such record; the repo is genuinely ungoverned.
        ``"disabled"`` — installed, but :func:`disabled_by` names a settings
        file whose ``enabledPlugins`` is ``false`` for it, so it loads nothing
        here either. ``"unknown"`` — the question could not be answered.
        **Never** conflate the last with the others.
    ``disabled_by``
        The settings file that switches it off, or ``None``.
    ``reason``
        One sentence naming what was found, suitable for an operator.
    ``plugin_id``, ``project_path``, ``plugins_file``
        The inputs as resolved, so a report can name them.
    ``matched_scope``
        The ``scope`` of the record that matched, or ``None``.
    ``manifest_version``
        The manifest's top-level ``version``, for diagnostics only. Nothing
        branches on it (see the module docstring).
    ``other_paths``
        Project paths the plugin IS installed for, when this one is not. This is
        what makes an ``inactive`` report actionable rather than merely
        negative — the field case had entries for two unrelated repos, and
        seeing them is what identified the failure.
    """
    path = Path(plugins_file) if plugins_file is not None else default_plugins_file()
    result = _install_status(project_dir, plugin_id, path)
    result["disabled_by"] = None
    if result["status"] != ACTIVE:
        return result
    # The user settings sit beside the manifest's `plugins/` directory, under the
    # same config home, so a caller naming the manifest names both.
    source = disabled_by(
        Path(result["project_path"]), path.parent.parent,
        plugin_id=plugin_id, managed_dirs=managed_dirs,
    )
    if source is not None:
        result.update(
            status=DISABLED,
            reason=(
                f"`{plugin_id}` is installed for this project, but `enabledPlugins` "
                f"sets it to false in {source}"
            ),
            disabled_by=str(source),
        )
    return result


def _install_status(project_dir: str | Path, plugin_id: str, path: Path) -> dict:
    """Whether a manifest record covers ``project_dir``: the install half of
    :func:`plugin_activation_status`, with the same keys but ``disabled_by``."""
    try:
        target = Path(project_dir).expanduser().resolve()
    except (OSError, ValueError, RuntimeError) as exc:
        return _unknown(
            plugin_id, str(project_dir), path,
            f"the target path could not be resolved ({exc.__class__.__name__})",
        )

    covered = checkout_paths(target)

    read = read_installed_plugins(path)
    version = read["version"]
    if read["status"] != MANIFEST_OK:
        return _unknown(plugin_id, str(target), path, read["reason"], manifest_version=version)
    plugins = read["plugins"]

    records = plugins.get(plugin_id)
    if records is None:
        return {
            "status": INACTIVE,
            "reason": (
                f"`{plugin_id}` has no entry in the installed-plugins manifest — "
                "it is not installed for this or any project"
            ),
            "plugin_id": plugin_id,
            "project_path": str(target),
            "plugins_file": str(path),
            "matched_scope": None,
            "manifest_version": version,
            "other_paths": [],
        }

    if not isinstance(records, list):
        return _unknown(
            plugin_id, str(target), path,
            f"`{plugin_id}`'s manifest entry is not a list — its shape is not "
            "the one this check knows how to read",
            manifest_version=version,
        )

    other_paths: list[str] = []
    malformed = 0
    for record in records:
        if not isinstance(record, dict):
            malformed += 1
            continue
        scope = record.get("scope")
        if isinstance(scope, str) and scope in _GLOBAL_SCOPES:
            return {
                "status": ACTIVE,
                "reason": (
                    f"`{plugin_id}` is installed at `{scope}` scope, which covers "
                    "every project including this one"
                ),
                "plugin_id": plugin_id,
                "project_path": str(target),
                "plugins_file": str(path),
                "matched_scope": scope,
                "manifest_version": version,
                "other_paths": [],
            }
        project_path = record.get("projectPath")
        if not isinstance(project_path, str):
            malformed += 1
            continue
        if any(_same_path(project_path, c) for c in covered):
            return {
                "status": ACTIVE,
                "reason": (
                    f"`{plugin_id}` is installed for this project "
                    f"(scope `{scope}`)"
                ),
                "plugin_id": plugin_id,
                "project_path": str(target),
                "plugins_file": str(path),
                "matched_scope": scope if isinstance(scope, str) else None,
                "manifest_version": version,
                "other_paths": [],
            }
        other_paths.append(project_path)

    if malformed:
        # A record this check could not read might have been the matching one,
        # so "no match" is not a finding here — it is an unanswered question.
        return _unknown(
            plugin_id, str(target), path,
            f"{malformed} of {len(records)} manifest record(s) for "
            f"`{plugin_id}` could not be read, and none of the readable ones "
            "matched this project — the answer would be a guess",
            manifest_version=version,
        )

    return {
        "status": INACTIVE,
        "reason": (
            f"`{plugin_id}` has {len(other_paths)} manifest record(s), none "
            "naming this project path"
        ),
        "plugin_id": plugin_id,
        "project_path": str(target),
        "plugins_file": str(path),
        "matched_scope": None,
        "manifest_version": version,
        "other_paths": other_paths,
    }


def _unknown(
    plugin_id: str,
    project_path: str,
    plugins_file: Path,
    reason: str,
    *,
    manifest_version=None,
) -> dict:
    """An unanswerable question, shaped like every other answer.

    Kept as one constructor so every degradation path returns the same keys —
    a caller reading ``other_paths`` or ``matched_scope`` must not have to know
    which failure it is looking at.
    """
    return {
        "status": UNKNOWN,
        "reason": reason,
        "plugin_id": plugin_id,
        "project_path": project_path,
        "plugins_file": str(plugins_file),
        "matched_scope": None,
        "manifest_version": manifest_version,
        "other_paths": [],
    }


def remediation_command(project_dir: str | Path) -> str:
    """The exact command an operator runs to fix an ``inactive`` repo.

    Named here rather than written into the onboard skill's prose so the
    instruction and the check that produces it cannot drift apart.

    The path is shell-quoted because this line is produced to be **pasted**: an
    unquoted repo path containing a space yields a command that fails when the
    operator runs it, and the failure lands on someone already dealing with a
    broken install. `tmp_path` in a test never contains a space, so this needs
    its own fixture rather than trusting the incidental one.
    """
    return f"cd {shlex.quote(str(Path(project_dir)))} && claude plugin install {PLUGIN_ID}"


ONBOARD = "onboard"
DOCTOR = "doctor"
MIGRATE = "migrate"


def report_lines(result: dict, *, context: str = ONBOARD) -> list[str]:
    """The operator-facing report for a status dict.

    One home for the wording, so the CLI and any skill relaying it say the same
    thing. An ``unknown`` result leads with what could NOT be established —
    advice fails soft, but a degraded advisory that does not name its
    consequence manufactures the false success it exists to prevent.

    **``context`` exists because the same status means different things to the
    two callers, and getting this wrong is the module's own failure mode aimed
    at itself.** From ``/prawduct:onboard`` — running outside the target — an
    ``inactive`` means the repo will load nothing at all, which is the disaster
    this module was written for. From ``/prawduct:doctor`` it cannot mean that:
    doctor IS a plugin skill, so the plugin demonstrably loaded, and the only
    thing an ``inactive`` can indicate there is that the manifest's record does
    not name *this* path — a moved or renamed checkout, or a worktree of one (a
    worktree of a recorded checkout is covered: :func:`checkout_paths`).
    Relaying the onboard consequence there would send an operator to reinstall a
    working install, which is the false accusation the rest of this module
    refuses to make.

    ``/prawduct:migrate`` sits between the two. Like doctor it runs inside a
    session the plugin loaded, so ``inactive`` cannot prove the repo ungoverned
    now; unlike doctor it is about to stand the legacy hook down, so if this
    session loaded the plugin with ``--plugin-dir`` the repo IS ungoverned from
    the next session on. The check cannot tell those apart, so the message names
    both and the one command that settles either.
    """
    status = result.get("status")
    if status == ACTIVE:
        return [f"active: {result['reason']}."]

    if status == DISABLED:
        lines = [
            f"disabled: {result['reason']}.",
            "",
            "Installing is not loading: with this setting a session in this repo loads "
            "nothing — no session briefing, no `/prawduct:*` skills, no Stop-hook gates — "
            "while its governance anchor describes gates that are not there. If someone "
            "switched it off here on purpose (`/prawduct:repo-disable` writes exactly this), "
            "that is their call; otherwise set the entry to `true`, or delete it, and "
            "restart the session.",
        ]
        if context in (DOCTOR, MIGRATE):
            # This skill runs inside a session the plugin loaded, so the setting
            # either changed after the session started or the plugin came in by
            # `--plugin-dir`; the next ordinary session here loads nothing.
            lines.extend([
                "",
                "This session has the plugin, so it was loaded another way (`--plugin-dir`) "
                "or the setting changed after the session started. The next session here "
                "will not load it.",
            ])
        return lines

    if status == INACTIVE and context == DOCTOR:
        lines = [
            f"stale install record: {result['reason']}.",
            "",
            "The plugin plainly DID load — you are running one of its skills — so "
            "this is not an ungoverned repo. What it means is that the manifest "
            "holds no record for this exact path: a checkout that was moved or "
            "renamed, or a worktree of one. Session "
            "state still resolves, but the record no longer describes reality.",
            "",
            f"Re-point it if you want the record accurate: "
            f"{remediation_command(result['project_path'])}",
        ]
        others = result.get("other_paths") or []
        if others:
            lines.extend(["", f"Recorded instead for: {', '.join(others)}"])
        return lines

    if status == INACTIVE and context == MIGRATE:
        lines = [
            f"inactive: {result['reason']}.",
            "",
            "This session has the plugin — you are running one of its skills — "
            "but the install record decides what loads NEXT session, and none "
            "names this path. If this session loaded the plugin with "
            "`--plugin-dir`, migrating leaves this repo with NO governance from "
            "the next session on: the legacy hook stands down and nothing "
            "replaces it. If this checkout was moved or renamed, or is a "
            "worktree of one, the plugin is installed and the record is only "
            "stale. Either way, install before applying:",
            "",
            f"Fix: {remediation_command(result['project_path'])}",
        ]
        others = result.get("other_paths") or []
        if others:
            lines.extend(["", f"Installed instead for: {', '.join(others)}"])
        return lines

    if status == INACTIVE:
        lines = [
            f"inactive: {result['reason']}.",
            "",
            "Enabling the plugin in `.claude/settings.json` does not install it "
            "— the harness needs a record naming this path, and there is none. "
            "This repo will start a session with NO governance: no session "
            "briefing, no `/prawduct:*` skills, and no Stop-hook gates — while "
            "its governance anchor describes gates that are not there.",
            "",
            f"Fix: {remediation_command(result['project_path'])}",
        ]
        others = result.get("other_paths") or []
        if others:
            lines.extend([
                "",
                f"Installed instead for: {', '.join(others)}",
            ])
        return lines

    return [
        f"NOTE: could not verify whether `{result.get('plugin_id', PLUGIN_ID)}` "
        f"is installed for this project — {result.get('reason')}.",
        "",
        "This is NOT a clean bill: the check did not run, so the repo may be "
        "governed or may be silently ungoverned. Confirm by opening it in a "
        "Claude Code session and looking for the prawduct session briefing.",
    ]
