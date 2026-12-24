"""Git hygiene: which branches and worktrees can go, and the proof that says so.

One rule governs everything here: a ref or worktree is removed only when what it
holds is provably carried by something that stays. Age, inactivity and "looks
abandoned" are never proof. The proof for a branch is that its tip is reachable
from a LONG-LIVED branch (the remote's default branch, the resolved base,
``main``/``master``/``develop``/``trunk``, ``release/*``, and whatever the
product lists in its ``Long-lived branches`` preference row), or — where a
squash or rebase merge rewrote the commits — a merged pull request whose head was
exactly this commit. Being pushed is not proof: a pushed, unmerged branch has
nothing integrated anywhere. A remote deletion is proven only by a REMOTE
long-lived branch, because a local one may hold merges nobody has pushed.

This module classifies and, on approval, removes; it does not decide policy.
Its readers:

* ``prawduct-hook git-tidy`` — the dry run every removal starts from: each
  action, the commit it is about, its proof, and the exact git command, ending in
  a fingerprint of the set. ``--apply <fingerprint>`` removes exactly that set.
* ``git-tidy --after-merge <branch>`` — ``/prawduct:pr`` merge's cleanup step —
  and ``git-tidy --reap <worktree>``, delegate reaping. The caller names the
  object, so the week-idle wait is waived; every proof still applies, except
  that finishing a removal that stopped partway rests on the proof its marker
  recorded (:func:`_finish_removal`).
* The ``tidy-available`` advisory, which proposes that dry run at session start,
  offline.
* The stranded-branch scan shares ``gitstate.held_branches``, so "checked out"
  has one definition across both.

What is never a candidate, whatever its state: a long-lived branch; a branch
checked out in a worktree somebody could be working in; the main worktree and
the current one; a locked worktree (the harness locks an agent's worktree while
the agent runs); a worktree with tracked changes or untracked files, or with a
submodule that has either or holds a commit none of its remotes has; a detached
or long-lived-branch worktree, which is a checkout kept for its own sake (an
install a plugin runs from looks exactly like one); a remote branch an open pull
request uses as its head or base (deleting a base closes the request stacked on
it); and a branch on someone else's fork. A sibling worktree is proposed only
when it holds a finished feature branch and has shown no sign of life for a week.

**Removal re-proves, then compares and deletes.** Approval binds to a
fingerprint of the exact set, and ``--apply`` refuses when the set has changed.
Each removal then re-checks its own proof immediately before it runs, and the
delete itself is conditional on the ref still naming the proven commit:
``git update-ref -d <ref> <sha>`` locally, and a fresh ``ls-remote`` before a
remote delete. ``git branch -d`` is not used, because it asks whether the branch
is merged into HEAD or its upstream — not into the long-lived branch that is the
proof — and so refuses a branch merged into ``main`` while ``develop`` is checked
out. Nothing here passes ``-D``. ``--force`` is passed in two cases only. One is
removing a worktree that holds submodules, which git refuses unforced whatever its
state, and only after proving each submodule clean and every commit it reaches
published (:func:`_submodule_hold`), because a forced removal deletes their
repositories. The other is finishing a removal of this module's own that stopped
partway (:func:`_finish_removal`), whose tracked files are missing and nothing else.

**A removal is never killed partway, and one that stops is finished.** The removal
runs with no time limit, since a kill mid-delete leaves a half-deleted tree still
registered. It first writes a marker into the worktree's administrative directory,
which git deletes last. ``--reap`` finishes a tree that marker vouches for, and only
such a tree: missing files without it are somebody's uncommitted deletions.

**Network.** The online dry run and ``--apply`` run ``git fetch --prune`` first
(a proof against stale refs is not a proof), one ``gh pr list`` of open pull
requests, at most :data:`MAX_PR_PROOFS` merged-PR lookups, and an ``ls-remote``
and ``git push --delete`` per remote removal; ``offline`` skips every leg and
marks what it would have decided as unchecked. ``--after-merge`` has no offline
form: it reads the merged request (``gh pr view`` or ``gh pr list``), retargets
requests stacked on the branch (``gh pr edit --base``), deletes the remote
branch and fetches the base. ``--reap`` makes no network call. Two lookups
here serve other surfaces, each behind an explicit flag: :func:`merged_pr_for`
(``plan status --probe-pr``) and :func:`any_pr_for` (``worktrees --prs``). All of it goes to
the product's own remote and repo and carries none of its content; the egress
inventory in ``project-state.yaml`` is pinned to these calls by a test.

Reads run with ``GIT_OPTIONAL_LOCKS=0`` so observing a sibling never rewrites its
index. A read that fails is a named problem, and the dry run says "nothing to
tidy" only when every part of it was checked.
"""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import clock, evidence, gitstate, stranded_work

SCHEMA_VERSION = 1

#: Branch names that are long-lived wherever they exist.
LONG_LIVED_NAMES = frozenset({"main", "master", "develop", "trunk"})
#: Prefixes whose branches are long-lived. ``hotfix/*`` is deliberately absent:
#: a hotfix branch merges and is done, like a feature branch.
LONG_LIVED_PREFIXES = ("release/",)

#: ``project-preferences.md`` rows this module reads.
CLEANUP_LABEL = "Branch cleanup"
LONG_LIVED_LABEL = "Long-lived branches"
MERGE_STRATEGY_LABEL = "PR merge strategy"
CLEANUP_OFF = "off"

#: Merged-pull-request lookups per run, oldest branch first. Each is one network
#: call; the rest are reported as unchecked rather than silently dropped.
MAX_PR_PROOFS = 8
#: Open pull requests listed in one call. A full page means the list may be
#: incomplete, and then no remote deletion is proven by it.
OPEN_PR_LIMIT = 500


# Action kinds, in the order they run: removing a worktree frees its branch, so
# worktrees go before branches, and local deletes go before remote ones.
REMOVE_WORKTREE = "remove-worktree"
PRUNE_WORKTREE = "prune-worktree"
DELETE_BRANCH = "delete-branch"
DELETE_REMOTE_BRANCH = "delete-remote-branch"
KIND_ORDER = (REMOVE_WORKTREE, PRUNE_WORKTREE, DELETE_BRANCH, DELETE_REMOTE_BRANCH)

#: ``proven_by`` prefix for a merged-pull-request proof, followed by its number.
PR_PROOF = "pull-request:"

#: Why a remote deletion cannot be proven without the network: an open pull
#: request may use the branch as its base, and deleting a base closes the PR
#: stacked on it.
OPEN_PR_UNCHECKED = "not checked offline: an open pull request may still use it"


@dataclass(frozen=True)
class Action:
    kind: str
    target: str  # branch name, "<remote>/<branch>", or worktree path
    sha: str  # the commit the proof is about; "" when there is none (a prune)
    proof: str  # why removing it loses nothing, in words
    command: tuple[str, ...]
    #: Set when the action cannot run until a network check confirms it; says why.
    unchecked: str | None = None
    #: The full ref whose reach is the proof, or ``pull-request:<n>``; "" for a prune.
    proven_by: str = ""


@dataclass
class Plan:
    remote: str = "origin"
    online: bool = False
    long_lived: list[str] = field(default_factory=list)
    actions: list[Action] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    @property
    def fingerprint(self) -> str:
        return fingerprint(self.actions)

    @property
    def fully_checked(self) -> bool:
        return not self.problems and not any(a.unchecked for a in self.actions)


def fingerprint(actions: list[Action]) -> str:
    """12 hex chars naming exactly this set of removals, independent of order.
    What an approval binds to: a branch whose tip moves changes it."""
    lines = sorted(f"{a.kind}\0{a.target}\0{a.sha}" for a in actions)
    return hashlib.sha256("\n".join(lines).encode("utf-8", "surrogateescape")).hexdigest()[:12]


# --- reading git and gh -------------------------------------------------------


def _git(cwd: Path, *args: str) -> str | None:
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0"}
    rc, out, _err = evidence.run_git(cwd, *args, env=env)
    return out if rc == 0 else None


def _git_write(cwd: Path, *args: str, bounded: bool = True) -> tuple[bool, str]:
    """``(ok, detail)``. The detail is git's own message, scrubbed: a remote URL
    can carry a token, and the detail reaches stdout and the ``--json`` payload.
    ``bounded=False`` is :func:`evidence.run_git`'s, for a write never killed
    partway."""
    from .backlog.transport import scrub_secrets  # noqa: PLC0415 — the one credential denylist

    rc, out, err = evidence.run_git(cwd, *args, bounded=bounded)
    return rc == 0, scrub_secrets((err or out).strip())


def _refs(project_dir: Path, *patterns: str, merged: str | None = None) -> dict[str, str] | None:
    """``{full refname: sha}`` for ``patterns``, optionally only those reachable
    from ``merged``. Symbolic refs (``refs/remotes/<r>/HEAD``) are skipped."""
    args = ["for-each-ref", "--format=%(refname)%09%(objectname)%09%(symref)"]
    if merged:
        args.append(f"--merged={merged}")
    out = _git(project_dir, *args, *patterns)
    if out is None:
        return None
    refs: dict[str, str] = {}
    for line in out.splitlines():
        name, _t, rest = line.partition("\t")
        sha, _t, symref = rest.partition("\t")
        if name and sha and not symref:
            refs[name] = sha
    return refs


def _upstream_gone_and_age(project_dir: Path) -> dict[str, tuple[bool, float]] | None:
    """``{refs/heads/x: (upstream gone, last commit time)}``, or None on failure."""
    out = _git(
        project_dir, "for-each-ref",
        "--format=%(refname)%09%(upstream:track)%09%(committerdate:unix)", "refs/heads/",
    )
    if out is None:
        return None
    result: dict[str, tuple[bool, float]] = {}
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) == 3:
            try:
                result[parts[0]] = (parts[1] == "[gone]", float(parts[2] or 0))
            except ValueError:
                continue
    return result


def _short(refname: str, remote: str) -> str:
    """The branch name a ref carries: ``refs/heads/x`` and ``refs/remotes/<remote>/x`` → ``x``."""
    for prefix in ("refs/heads/", f"refs/remotes/{remote}/"):
        if refname.startswith(prefix):
            return refname[len(prefix):]
    return refname


def _shown(ref: str) -> str:
    """How a proof ref reads to a person: ``refs/remotes/origin/main`` → ``origin/main``."""
    return ref.removeprefix("refs/").removeprefix("heads/").removeprefix("remotes/")


def _gh_timeout() -> int:
    """Seconds one ``gh`` call may take before it counts as unavailable: the
    network budget git's remote legs take, so one knob raises both. A malformed
    override falls back to the floor here rather than refusing, because every
    git call of the same run refuses it and announces it (``evidence``), and a
    ``gh`` call cannot run unbounded."""
    timeout, _unusable = evidence.network_timeout()
    return timeout or evidence.NETWORK_TIMEOUT_FLOOR


def _gh_json(project_dir: Path, *args: str) -> list | None:
    """Parsed JSON from one ``gh`` call against the product's own repo, or None
    when gh is missing, unauthenticated, slow or answers with something else."""
    try:
        proc = subprocess.run(
            ["gh", *args], cwd=str(project_dir), capture_output=True, timeout=_gh_timeout(),
            encoding="utf-8", errors="surrogateescape",
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    try:
        data = json.loads(proc.stdout or "null")
    except ValueError:
        return None
    return data if isinstance(data, list) else None


def _branches_in_use(project_dir: Path) -> tuple[set[str] | None, dict[str, int]]:
    """``(names, pr number per name)`` an open pull request uses, as its base or
    its head. None when that cannot be told.

    A head counts whatever repository it lives in. ``gh`` answers for the repo it
    resolves, which in a fork setup is often the upstream, and there this clone's
    own branch heads a request as a cross-repository head. Counting only
    same-repo heads would delete the branch under an open request. The cost of
    counting every head is that a stranger's fork branch of the same name keeps
    ours one more run."""
    prs = _gh_json(
        project_dir, "pr", "list", "--state", "open",
        "--json", "number,headRefName,baseRefName,isCrossRepository", "--limit", str(OPEN_PR_LIMIT),
    )
    if prs is None or len(prs) >= OPEN_PR_LIMIT:
        return None, {}
    names: set[str] = set()
    numbers: dict[str, int] = {}
    for pr in prs:
        if not isinstance(pr, dict):
            return None, {}
        for name in (pr.get("baseRefName"), pr.get("headRefName")):
            if isinstance(name, str) and name:
                names.add(name)
                numbers.setdefault(name, pr.get("number"))
    return names, numbers


def merged_pr_for(project_dir: Path, branch: str, sha: str | None = None) -> int | None | bool:
    """The number of a merged pull request from this repo whose head was
    ``branch`` — and, when ``sha`` is given, whose head commit was exactly
    ``sha``; False when there is none; None when gh could not be asked.

    ``sha`` is omitted by a caller whose branch is already gone and so has no
    tip to compare (``plan_lifecycle``'s squash/rebase probe): the merged
    request's head name is then the whole proof. Branch deletion passes it,
    because deleting on a name match alone would delete a reused name's new work.
    Asked through the network — only from a deliberately run surface."""
    prs = _gh_json(
        project_dir, "pr", "list", "--state", "merged", "--head", branch,
        "--json", "number,headRefOid,isCrossRepository", "--limit", "20",
    )
    if prs is None:
        return None
    for pr in prs:
        if (
            isinstance(pr, dict)
            and (sha is None or pr.get("headRefOid") == sha)
            and pr.get("isCrossRepository") is False
        ):
            return pr.get("number")
    return False


def any_pr_for(project_dir: Path, branch: str) -> dict | None | bool:
    """``{"number", "state"}`` of the newest pull request from this repo whose
    head was ``branch``, in ANY state — open, closed or merged; False when there
    has never been one; None when gh could not be asked.

    The question #843's pushed-branch arm asks of a finished branch nobody
    merged: did it ever reach a pull request? A query that could not run is
    None, never False, so "could not ask" never reads as "never opened". A
    request from a fork's branch of the same name is not this branch's.
    Asked through the network — only from a deliberately run surface
    (``prawduct-hook worktrees --prs``), never from a probe or a hook."""
    prs = _gh_json(
        project_dir, "pr", "list", "--state", "all", "--head", branch,
        "--json", "number,state,isCrossRepository", "--limit", "20",
    )
    if prs is None:
        return None
    ours = [
        pr for pr in prs
        if isinstance(pr, dict) and pr.get("isCrossRepository") is False
        and isinstance(pr.get("number"), int)
    ]
    if not ours:
        return False
    newest = max(ours, key=lambda pr: pr["number"])
    return {"number": newest["number"], "state": str(newest.get("state") or "").lower()}


# --- policy -------------------------------------------------------------------


def cleanup_enabled(project_dir: Path) -> bool:
    """False only when ``Branch cleanup`` says ``off``. Absent, unreadable or
    unrecognised all read as the default, ``propose``."""
    from .core import read_preference_row  # noqa: PLC0415 — core is heavy; only policy needs it

    row = read_preference_row(project_dir, CLEANUP_LABEL)
    return row.value != CLEANUP_OFF


def rewrites_history(project_dir: Path) -> bool:
    """True when the product's ``PR merge strategy`` is squash or rebase, which
    leaves a merged branch's own commits on no long-lived branch."""
    from .core import read_preference_row  # noqa: PLC0415

    value = read_preference_row(project_dir, MERGE_STRATEGY_LABEL).value or ""
    return value.startswith(("squash", "rebase"))


def _preferred_long_lived(project_dir: Path) -> set[str]:
    from .core import read_preference_row  # noqa: PLC0415

    row = read_preference_row(project_dir, LONG_LIVED_LABEL, lower=False)
    if not row.value:
        return set()
    return {n.strip().strip("`") for n in row.value.replace(";", ",").split(",") if n.strip()}


def long_lived_names(project_dir: Path, remote: str) -> set[str]:
    """Names that are never deleted and against which integration is proven."""
    from . import coverage  # noqa: PLC0415 — the one base resolver

    names = set(LONG_LIVED_NAMES) | _preferred_long_lived(project_dir)
    for ref in (coverage._origin_head_ref(project_dir), coverage._resolve_base_branch(project_dir)[0]):
        if not ref or "~" in ref or ref == "HEAD":
            continue  # the resolver's HEAD~1 fallback names no branch
        for prefix in (f"{remote}/", "origin/"):
            if ref.startswith(prefix):
                ref = ref[len(prefix):]
                break
        names.add(ref)
    return names


def is_long_lived(name: str, names: set[str]) -> bool:
    return name in names or name.startswith(LONG_LIVED_PREFIXES)


# --- classification -----------------------------------------------------------


def _delete_branch_command(name: str, sha: str) -> tuple[str, ...]:
    return ("git", "update-ref", "-d", f"refs/heads/{name}", sha)


def _delete_local_branch(project_dir: Path, name: str, sha: str) -> tuple[bool, str]:
    """THE local branch delete, for every caller: compare-and-delete of exactly
    ``sha``, then the branch's tracking config, which ``update-ref`` leaves behind
    and a later branch of the same name would inherit (absent config is fine)."""
    ok, detail = _git_write(project_dir, *_delete_branch_command(name, sha)[1:])
    if ok:
        _git_write(project_dir, "config", "--remove-section", f"branch.{name}")
    return ok, detail


def plan(
    project_dir: Path,
    *,
    now: float | None = None,
    roots: list[Path] | None = None,
    offline: bool = True,
) -> Plan:
    """Every removal this clone's state proves safe. Never raises. Offline it
    never writes; online it refreshes remote-tracking refs first and asks the
    product's own remote which branches open pull requests still use."""
    now = clock.now().timestamp() if now is None else now
    result = Plan(remote=gitstate.push_remote(project_dir), online=not offline)
    remote = result.remote

    records = gitstate.worktree_records(project_dir)
    if records is None:
        result.problems.append("could not list worktrees, so nothing was checked")
        return result
    if not records:
        return result  # not a git repository: nothing to tidy and nothing went wrong

    fetched = True
    if not offline:
        fetched, detail = _git_write(project_dir, "fetch", "--prune", "--quiet", remote)
        if not fetched:
            result.problems.append(
                f"could not fetch from {remote} ({detail or 'no detail'}); remote branches were "
                "not checked against the remote's current state"
            )

    local = _refs(project_dir, "refs/heads/")
    remote_refs = _refs(project_dir, f"refs/remotes/{remote}/")
    if local is None or remote_refs is None:
        result.problems.append("could not list branches, so nothing was checked")
        return result

    names = long_lived_names(project_dir, remote)
    proof_refs = [r for r in (*remote_refs, *local) if is_long_lived(_short(r, remote), names)]
    result.long_lived = sorted({_short(r, remote) for r in proof_refs})
    # Which long-lived ref proves each ref integrated: the first that reaches it.
    # A remote deletion is proven only by a remote long-lived branch: a local one
    # may hold merges nobody has pushed, and deleting the remote copy on their
    # strength would leave those commits on this machine alone.
    proven_by: dict[str, str] = {}
    proven_remotely: dict[str, str] = {}
    for ref in proof_refs:
        reached = _refs(project_dir, "refs/heads/", f"refs/remotes/{remote}/", merged=ref)
        if reached is None:
            result.problems.append(f"could not compare branches with {_shown(ref)}")
            continue
        for name in reached:
            proven_by.setdefault(name, ref)
            if ref.startswith("refs/remotes/"):
                proven_remotely.setdefault(name, ref)

    report = stranded_work.scan(project_dir, now=now, roots=roots, branches=False)
    result.problems.extend(report.problems)
    rows = {r.path: r for r in report.worktrees}
    held = gitstate.held_branches(records)
    freed: set[str] = set()

    for index, record in enumerate(records):
        path = record.get("worktree")
        if not path:
            continue
        gone = gitstate.record_is_gone(record)
        if gone is True and "locked" not in record:
            result.actions.append(Action(
                PRUNE_WORKTREE, path, "", "its directory is gone; only git's record of it remains",
                ("git", "worktree", "prune"),
            ))
            continue
        action = _sibling_removal(record, index, rows, local, proven_by, names)
        if action:
            result.actions.append(action)
            freed.add(gitstate.record_branch(record) or "")

    unproven: list[tuple[str, str]] = []
    for ref, sha in sorted(local.items()):
        name = _short(ref, remote)
        if is_long_lived(name, names) or (name in held and name not in freed):
            continue
        if ref not in proven_by:
            unproven.append((name, sha))
            continue
        via = "; checked out only in a worktree removed first" if name in freed else ""
        result.actions.append(Action(
            DELETE_BRANCH, name, sha, f"reachable from {_shown(proven_by[ref])}{via}",
            _delete_branch_command(name, sha), proven_by=proven_by[ref],
        ))

    if not offline:
        _prove_by_merged_pr(project_dir, result, unproven)

    in_use: set[str] | None = None
    pr_numbers: dict[str, int] = {}
    if not offline:
        in_use, pr_numbers = _branches_in_use(project_dir)
    deleted_local = {a.target for a in result.actions if a.kind == DELETE_BRANCH}
    for ref, sha in sorted(remote_refs.items()):
        name = _short(ref, remote)
        if is_long_lived(name, names) or ref not in proven_remotely:
            continue
        if f"refs/heads/{name}" in local and name not in deleted_local:
            continue  # a local branch of that name is still in use
        if in_use is not None and name in in_use:
            result.notes.append(
                f"kept {remote}/{name}: open pull request #{pr_numbers.get(name)} uses it, and "
                "deleting it would close or orphan that request"
            )
            continue
        if offline:
            unchecked = OPEN_PR_UNCHECKED
        elif not fetched:
            unchecked = "not checked: the fetch failed, so the remote's current state is unknown"
        elif in_use is None:
            unchecked = "not checked: could not list open pull requests (is `gh` installed and signed in?)"
        else:
            unchecked = None
        result.actions.append(Action(
            DELETE_REMOTE_BRANCH, f"{remote}/{name}", sha, f"reachable from {_shown(proven_remotely[ref])}",
            ("git", "push", remote, "--delete", f"refs/heads/{name}"),
            unchecked=unchecked, proven_by=proven_remotely[ref],
        ))

    # An environment branch kept level with a long-lived one (`staging` at `main`)
    # reads as merged. Such a branch is always pushed, so a local branch with no
    # remote namesake — a scratch branch cut from main with nothing on it — is
    # not what this warns about.
    tips = {sha: _short(r, remote) for r, sha in (*remote_refs.items(), *local.items()) if r in proof_refs}
    pushed = {_short(r, remote) for r in remote_refs}
    for action in result.actions:
        if action.kind == DELETE_BRANCH and action.target not in pushed:
            continue
        if action.kind in (DELETE_BRANCH, DELETE_REMOTE_BRANCH) and action.sha in tips:
            result.notes.append(
                f"{action.target} points at the same commit as {tips[action.sha]}. If it is a "
                f"long-lived branch, list it in project-preferences `{LONG_LIVED_LABEL}` and it "
                "will never be proposed."
            )
    result.actions.sort(key=lambda a: (KIND_ORDER.index(a.kind), a.target))
    return result


def _prove_by_merged_pr(project_dir: Path, result: Plan, unproven: list[tuple[str, str]]) -> None:
    """Squash and rebase merges leave a merged branch's own commits on no
    long-lived branch, so its proof is a merged pull request whose head was this
    exact commit. Asked only for branches that look merged that way: the upstream
    is gone, or the product merges by squash or rebase. Bounded and reported."""
    track = _upstream_gone_and_age(project_dir)
    if track is None:
        result.problems.append("could not read upstream tracking, so squash-merged branches were not checked")
        track = {}
    squashing = rewrites_history(project_dir)
    candidates = [
        (name, sha) for name, sha in unproven
        if squashing or track.get(f"refs/heads/{name}", (False, 0.0))[0]
    ]
    candidates.sort(key=lambda c: track.get(f"refs/heads/{c[0]}", (False, 0.0))[1])
    for name, sha in candidates[:MAX_PR_PROOFS]:
        number = merged_pr_for(project_dir, name, sha)
        if number is None:
            result.problems.append(
                f"could not ask whether {name}'s pull request merged (is `gh` installed and signed in?)"
            )
            return
        if number is not False:
            result.actions.append(Action(
                DELETE_BRANCH, name, sha,
                f"its pull request #{number} merged with this exact commit as its head",
                _delete_branch_command(name, sha), proven_by=f"{PR_PROOF}{number}",
            ))
    if len(candidates) > MAX_PR_PROOFS:
        result.problems.append(
            f"{len(candidates) - MAX_PR_PROOFS} more branch(es) whose pull request may have merged "
            f"were not checked this run (at most {MAX_PR_PROOFS} per run, oldest first)"
        )


def _module_repos(modules: Path) -> list[Path]:
    """The submodule repositories under a worktree's ``modules`` directory, nested
    ones included (``modules/<a>/modules/<b>``). A deinitialised submodule keeps
    its repository here too, so this finds it where the checkout no longer does."""
    found: list[Path] = []
    if not modules.is_dir():
        return found
    for child in sorted(modules.iterdir()):
        if (child / "HEAD").is_file() and (child / "objects").is_dir():
            found.append(child)
            found.extend(_module_repos(child / "modules"))
        elif child.is_dir():
            # A module name with a slash (`vendor/lib`) nests one directory deeper.
            found.extend(_module_repos(child))
    return found


def _checked_out_submodules(worktree: Path) -> "dict[str, Path] | None":
    """``{display path: git dir}`` for every initialised submodule, nested ones
    included, wherever its repository lives: absorbed under the worktree's
    ``modules`` directory, or an embedded ``.git`` directory in its checkout,
    which a forced removal deletes just the same. ``None`` when git cannot say."""
    out = _git(worktree, "submodule", "foreach", "--quiet", "--recursive",
               'printf "%s\\t%s\\n" "$displaypath" "$(git rev-parse --absolute-git-dir)"')
    if out is None:
        return None
    found: dict[str, Path] = {}
    for line in out.splitlines():
        name, _t, gitdir = line.partition("\t")
        if not name or not gitdir:
            return None  # a line this did not write: do not guess what it lists
        found[name] = Path(gitdir)
    return found


def _nested_hold(cwd: Path, worktree: Path) -> str | None:
    """Why ``worktree`` must be kept for a checkout inside it, or None.

    The host puts an agent's worktree under the ``.claude/worktrees/`` of the
    checkout it was started from and has git ignore that folder, so the outer
    tree reads clean and git removes it with the agent's uncommitted work in it."""
    records = gitstate.worktree_records(cwd)
    if records is None:
        return "could not list worktrees, so whether it holds another is unknown"
    outer = stranded_work._resolve(worktree)
    for record in records:
        inner = stranded_work._resolve(record.get("worktree", ""))
        if outer in inner.parents and inner.is_dir():
            return f"it holds another worktree, {inner}; remove that one first"
    return None


def _removal_hold(worktree: Path) -> tuple[str | None, bool]:
    """``(why a clean, integrated worktree must still be kept, whether it has
    submodules)``: what removing it would delete that its own status cannot show."""
    nested = _nested_hold(worktree, worktree)
    return (nested, False) if nested is not None else _submodule_hold(worktree)


def _submodule_hold(worktree: Path) -> tuple[str | None, bool]:
    """``(why the worktree must be kept, whether it has submodules)``.

    Git refuses to remove a worktree that holds submodules unless forced, and a
    forced removal deletes the submodules' repositories with it: an absorbed one
    lives under this worktree's own git directory, an embedded one in its
    checkout, so anything only they hold exists nowhere else. Proving the
    worktree's own branch merged says nothing about them. So a worktree with
    submodules is removed only when each one is clean and nothing any of its refs
    reaches (branches, tags, its stash, HEAD) is missing from its remotes;
    anything git cannot answer keeps the worktree."""
    gitdir = _git(worktree, "rev-parse", "--absolute-git-dir")
    if gitdir is None:
        return "could not find its git directory, so its submodules could not be checked", False
    root = Path(gitdir.strip()) / "modules"
    # A deinitialised submodule keeps its repository under `modules` with no
    # checkout, so only the walk finds it; an embedded one has no entry there,
    # so only git's own listing does. The union is what a forced removal deletes.
    # Keyed by the repository's resolved path, never by a name: a module name
    # and another submodule's display path can coincide, and a name key would
    # then let one entry hide the other from the check below.
    repos = {repo.resolve(): repo.relative_to(root).as_posix() for repo in _module_repos(root)}
    if not repos and not (worktree / ".gitmodules").is_file():
        # No absorbed repository and nothing declared: no submodule to list, so
        # the common worktree pays no `submodule foreach`.
        return None, False
    listed = _checked_out_submodules(worktree)
    if listed is None:
        return "could not list its submodules", True
    for name, repo in listed.items():
        repos.setdefault(repo.resolve(), name)
    if not repos:
        return None, False
    # `--ignore-submodules=none`: a repo or user `submodule.*.ignore` setting would
    # otherwise hide the very changes a forced removal deletes.
    status = _status(worktree, "--ignore-submodules=none")
    if status is None:
        return "could not read its submodules' status", True
    if status.strip():
        return "a submodule has uncommitted or untracked files; integrate or discard them first", True
    return _unpublished_hold(worktree, repos), True


def _unpublished_hold(worktree: Path, repos: dict[Path, str]) -> str | None:
    """Why the submodule repositories in ``repos`` (resolved path → name) must be
    kept, or None: any commit one of their refs reaches that no remote-tracking
    branch does, or a repository git cannot read."""
    unpublished: list[str] = []
    for repo, name in sorted(repos.items(), key=lambda item: item[1]):
        out = _git(worktree.parent, "--git-dir", str(repo), "rev-list", "--max-count=1", "--all", "--not", "--remotes")
        if out is None:
            return f"could not read submodule {name}'s commits"
        if out.strip():
            unpublished.append(name)
    if unpublished:
        # Every ref counts, a fetched tag included, because offline a tag the
        # remote has cannot be told from one made here; so the remedy names both
        # readings rather than asserting the work is unpublished.
        return (
            f"submodule {', '.join(unpublished)} holds commits none of its remote-tracking "
            "branches reach (on a branch, a tag or its stash), and removing the worktree deletes "
            "them: push or drop them from the submodule, or, if they are already published "
            f"(a release tag), remove it yourself with `git worktree remove --force {shlex.quote(str(worktree))}`"
        )
    return None


def _remove_worktree_command(path: str, force: bool) -> tuple[str, ...]:
    """``--force`` only for submodules, once :func:`_submodule_hold` has cleared
    them, or to finish a removal its marker vouches for (:func:`_finish_removal`): otherwise
    git's own refusal of a dirty worktree is a second guard worth keeping against
    an edit that lands after the checks."""
    return ("git", "worktree", "remove", *(("--force",) if force else ()), path)


def _status(worktree: Path, *extra: str, bounded: bool = True) -> str | None:
    """``git status --porcelain`` verbatim, or None when git cannot answer: the
    one status every check before a removal reads. Untracked files are listed
    whatever the configuration says, because a ``status.showUntrackedFiles=no``
    would hide the very files a forced removal deletes. Unstripped, because an
    entry's status code can open with a space. None as well when the worktree's
    ``.git`` file is gone, since git would then walk up and answer for whatever
    repository encloses the directory."""
    if not (worktree / ".git").exists():
        return None
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0"}
    rc, out, _err = evidence.run_git(
        worktree, "status", "--porcelain", "--untracked-files=normal", *extra,
        env=env, strip=False, bounded=bounded,
    )
    return out if rc == 0 else None


def _missing(status: str) -> int:
    """How many tracked files a worktree's status shows deleted from its tree."""
    return sum(1 for line in status.split("\n") if line.startswith(" D "))


def _deletions_only(status: str) -> bool:
    """Whether tracked files missing from the tree is ALL the status shows, the
    shape a removal that stopped partway leaves. A first column of space means
    the index still matches HEAD, so every missing file's content is in HEAD."""
    lines = [line for line in status.split("\n") if line]
    return bool(lines) and all(line.startswith(" D ") for line in lines)


#: What a removal writes into the worktree's administrative directory before it
#: starts deleting: the commit it removes and what proved that commit
#: integrated. git deletes that directory last, so the marker outlives a removal
#: that stopped partway and goes with one that finished. It is the positive
#: evidence a re-run needs: a tree missing tracked files looks the same whether
#: a removal stopped partway or someone deleted files and never committed, and
#: only the first may be finished by force.
_REMOVAL_MARKER = "prawduct-removal.json"


def _admin_dir(project_dir: Path, path: str) -> Path | None:
    """The administrative directory git keeps for the linked worktree at
    ``path`` (``<common dir>/worktrees/<id>``), found by the ``gitdir`` file
    that points back at the worktree, or None."""
    common = gitstate.git_common_dir(project_dir)
    if common is None:
        return None
    try:
        entries = sorted((common / "worktrees").iterdir())
    except OSError:
        return None
    for entry in entries:
        try:
            gitdir = (entry / "gitdir").read_text(encoding="utf-8", errors="surrogateescape").strip()
        except OSError:
            continue
        if gitdir and str(stranded_work._resolve(Path(gitdir).parent)) == path:
            return entry
    return None


def _read_marker(admin: Path | None) -> dict | None:
    if admin is None:
        return None
    try:
        marker = json.loads((admin / _REMOVAL_MARKER).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return marker if isinstance(marker, dict) and isinstance(marker.get("head"), str) else None


def _remove_worktree(
    project_dir: Path, path: str, *, force: bool, sha: str, proof: str, finishing: bool = False,
) -> tuple[bool, str]:
    """Remove the worktree at ``path``: the one removal ``--apply`` and
    ``--reap`` share, after their proofs. It runs with no time limit, because a
    large tree on a slow mount can outlast any per-call budget and a kill partway
    leaves it half-deleted and still registered. It marks the removal first
    (:data:`_REMOVAL_MARKER`), so whatever stops it partway, a reap can tell the
    tree is an unfinished removal and finish it. A failure says whether the tree
    is partly deleted, from its state afterwards, and names what finishes it."""
    tree = Path(path)
    admin = _admin_dir(project_dir, path)
    marked = False
    if admin is not None:
        try:
            (admin / _REMOVAL_MARKER).write_text(json.dumps({"head": sha, "proof": proof}), encoding="utf-8")
            marked = True
        except OSError:
            pass  # unmarked, the removal is as before; a failure then names the hand removal
    ok, detail = _git_write(project_dir, *_remove_worktree_command(path, force)[1:], bounded=False)
    if ok:
        return True, ""
    if not tree.is_dir():
        return False, detail
    status = _status(tree, bounded=False)
    if status is not None and not _missing(status) and not finishing:
        # git refused before deleting anything, so there is nothing to finish.
        if marked:
            (admin / _REMOVAL_MARKER).unlink(missing_ok=True)
        return False, detail
    state = "it is partly deleted" if status is not None or not (tree / ".git").exists() \
        else "it may be partly deleted (its status could not be read)"
    quoted = shlex.quote(path)
    if finishing:
        remedy = f"`prawduct-hook git-tidy --reap {quoted}` finishes it once the error above is fixed"
    elif marked:
        remedy = f"`prawduct-hook git-tidy --reap {quoted}` finishes it"
    else:
        remedy = f"`git worktree remove --force {quoted}` finishes it"
    return False, f"{detail}; {state}, still registered as a worktree, and {remedy}"


def _sibling_removal(record, index, rows, local, proven_by, names) -> Action | None:
    """A removal for a sibling worktree holding a finished feature branch, idle a
    week, or None. Every condition is a reason to keep it; each is checked."""
    path = record["worktree"]
    row = rows.get(str(stranded_work._resolve(path)))
    branch = gitstate.record_branch(record)
    if index == 0 or row is None or row.is_current or "locked" in record:
        return None
    if not branch or is_long_lived(branch, names):
        return None  # a detached or long-lived checkout is kept for its own sake
    if row.dirty != 0 or row.state != stranded_work.IDLE:
        return None  # unknown dirtiness or liveness is not clean or idle
    ref = f"refs/heads/{branch}"
    if ref not in proven_by or local.get(ref) != record.get("HEAD"):
        return None
    hold, has_submodules = _removal_hold(Path(path))
    if hold is not None:
        return None  # it holds another worktree, or submodules not proven safe to delete
    days = stranded_work.IDLE_AFTER_SECONDS // 86400
    return Action(
        REMOVE_WORKTREE, path, record["HEAD"],
        f"clean, no activity for {days}+ days, and {branch} is reachable from {_shown(proven_by[ref])}",
        _remove_worktree_command(path, has_submodules), proven_by=proven_by[ref],
    )


# --- applying -----------------------------------------------------------------

REMOVED, KEPT, SKIPPED, FAILED = "removed", "kept", "skipped", "failed"


@dataclass(frozen=True)
class Outcome:
    kind: str
    target: str
    result: str  # removed | kept | skipped | failed
    detail: str = ""


def _still_reaches(project_dir: Path, sha: str, proven_by: str) -> bool:
    if proven_by.startswith(PR_PROOF):
        return True  # the merged request was asked moments ago; its head cannot change
    return _git(project_dir, "merge-base", "--is-ancestor", sha, proven_by) is not None


def _record_for(project_dir: Path, path: str) -> dict | None:
    for record in gitstate.worktree_records(project_dir) or []:
        if record.get("worktree") == path:
            return record
    return None


def _reprove(project_dir: Path, action: Action, remote: str) -> str | None:
    """Why ``action`` no longer holds, or None when it still does. Asked of the
    state as it is now, not as the dry run saw it."""
    if action.kind == PRUNE_WORKTREE:
        record = _record_for(project_dir, action.target)
        if record is None:
            return "already gone"
        if "locked" in record or gitstate.record_is_gone(record) is not True:
            return "its directory is back, or it was locked"
        return None
    if action.kind == REMOVE_WORKTREE:
        record = _record_for(project_dir, action.target)
        if record is None or "locked" in record:
            return "it was removed or locked since the dry run"
        if record.get("HEAD") != action.sha:
            return "it moved to another commit since the dry run"
        status = _status(Path(action.target))
        if status is None or status.strip():
            return "it has uncommitted or untracked files now"
        hold, _has_submodules = _removal_hold(Path(action.target))
        if hold is not None:
            return hold
    elif action.kind == DELETE_BRANCH:
        tip = _git(project_dir, "rev-parse", "--verify", "--quiet", f"refs/heads/{action.target}")
        if (tip or "").strip() != action.sha:
            return "it moved since the dry run"
        records = gitstate.worktree_records(project_dir)
        if records is None:
            return "could not check whether it is checked out"
        if action.target in gitstate.held_branches(records):
            return "it is checked out now"
    elif action.kind == DELETE_REMOTE_BRANCH:
        name = action.target.removeprefix(f"{remote}/")
        out = _git(project_dir, "ls-remote", remote, f"refs/heads/{name}")
        if out is None:
            return f"could not ask {remote} for its current tip"
        if not out.strip():
            return f"{remote} no longer has it"
        if out.split()[0] != action.sha:
            return f"it moved on {remote} since the dry run"
    if action.sha and action.proven_by and not _still_reaches(project_dir, action.sha, action.proven_by):
        return f"{_shown(action.proven_by)} no longer reaches it"
    return None


def apply(
    project_dir: Path,
    approved: str,
    *,
    now: float | None = None,
    roots: list[Path] | None = None,
    offline: bool = False,
) -> tuple[Plan, list[Outcome]]:
    """Remove exactly the set whose fingerprint is ``approved``. Returns the plan
    as recomputed and one outcome per action; no outcomes when the set changed."""
    current = plan(project_dir, now=now, roots=roots, offline=offline)
    if current.fingerprint != approved:
        return current, []
    outcomes: list[Outcome] = []
    pruned = False
    for action in current.actions:
        if action.unchecked:
            outcomes.append(Outcome(action.kind, action.target, SKIPPED, action.unchecked))
            continue
        reason = _reprove(project_dir, action, current.remote)
        if reason:
            outcomes.append(Outcome(action.kind, action.target, KEPT, reason))
            continue
        if action.kind == PRUNE_WORKTREE:
            if not pruned:
                ok, detail = _git_write(project_dir, "worktree", "prune")
                pruned = ok
            else:
                ok, detail = True, ""
        elif action.kind == DELETE_BRANCH:
            ok, detail = _delete_local_branch(project_dir, action.target, action.sha)
        elif action.kind == REMOVE_WORKTREE:
            ok, detail = _remove_worktree(project_dir, action.target, force="--force" in action.command,
                                          sha=action.sha, proof=action.proven_by or "")
        else:
            ok, detail = _git_write(project_dir, *action.command[1:])
        outcomes.append(Outcome(action.kind, action.target, REMOVED if ok else FAILED, "" if ok else detail))
    return current, outcomes


# --- the targeted moments: after a merge, and reaping a delegate ---------------
#
# Here the caller names the object, which is what ownership means: the merge
# flow names its own head branch, and reaping names the delegate it just took
# the work from. The week-idle wait does not apply; every proof still does.


@dataclass(frozen=True)
class Step:
    name: str  # what was attempted, in words
    result: str  # removed | kept | skipped | failed | done
    detail: str = ""


DONE = "done"


def _ancestor(project_dir: Path, sha: str, ref: str) -> bool:
    return _git(project_dir, "merge-base", "--is-ancestor", sha, ref) is not None


def _current_worktree_branch(project_dir: Path) -> str | None:
    out = _git(project_dir, "symbolic-ref", "--quiet", "--short", "HEAD")
    return out.strip() if out else None


def _merged_pr(project_dir: Path, branch: str, number: str | None) -> dict | str:
    """The merged pull request this cleanup follows, or why there is none to
    follow, in words: gh could not be asked, or the request is not this branch's."""
    fields = "number,state,headRefName,headRefOid,baseRefName,isCrossRepository"
    if number:
        try:
            proc = subprocess.run(
                ["gh", "pr", "view", number, "--json", fields],
                encoding="utf-8", errors="surrogateescape",
                cwd=str(project_dir), capture_output=True, timeout=_gh_timeout(),
            )
            data = json.loads(proc.stdout) if proc.returncode == 0 else None
        except (OSError, subprocess.SubprocessError, ValueError):
            data = None
        if not isinstance(data, dict):
            return f"could not read pull request #{number} (is `gh` installed and signed in?)"
        if data.get("headRefName") != branch:
            return f"pull request #{number} is from {data.get('headRefName')!r}, not {branch!r}"
        return data
    prs = _gh_json(project_dir, "pr", "list", "--state", "merged", "--head", branch, "--json", fields, "--limit", "5")
    if prs is None:
        return "could not ask for its pull request (is `gh` installed and signed in?)"
    same_repo = [p for p in prs if isinstance(p, dict) and p.get("isCrossRepository") is False]
    return same_repo[0] if same_repo else "no merged pull request from this branch"


def after_merge(project_dir: Path, branch: str, *, pr: str | None = None) -> list[Step]:
    """Clean up after ``branch``'s pull request merged: the merge flow's last step.

    The merge the owner approved is the operation; these are its granular steps.
    Remote first, then this worktree's position, then the local branch, so a
    failure partway leaves the local branch (the one copy git cannot fetch back).
    """
    steps: list[Step] = []
    remote = gitstate.push_remote(project_dir)
    names = long_lived_names(project_dir, remote)
    if is_long_lived(branch, names):
        return [Step(f"keep {branch}", KEPT, "it is a long-lived branch")]
    info = _merged_pr(project_dir, branch, pr)
    if isinstance(info, str):
        return [Step(f"clean up after {branch}", FAILED, info)]
    if info.get("state", "MERGED") != "MERGED":
        return [Step(f"clean up after {branch}", FAILED, f"pull request #{info.get('number')} has not merged")]
    base = info.get("baseRefName") or ""
    merged_head = info.get("headRefOid") or ""
    keep_branches = not cleanup_enabled(project_dir) and not rewrites_history(project_dir)

    stacked_prs = _gh_json(project_dir, "pr", "list", "--state", "open", "--base", branch,
                           "--json", "number", "--limit", str(OPEN_PR_LIMIT))
    if stacked_prs is None or len(stacked_prs) >= OPEN_PR_LIMIT:
        # Deleting a branch an open request targets closes that request, so a list
        # that could not be read, or may be cut short, is never read as empty.
        why = "could not list" if stacked_prs is None else "could not list every one of"
        return [Step(f"delete {remote}/{branch} and {branch}", KEPT,
                     f"{why} the open pull requests based on it, and deleting it would close them")]
    for stacked in stacked_prs:
        number = str(stacked.get("number")) if isinstance(stacked, dict) else ""
        if not number:
            continue
        try:
            proc = subprocess.run(["gh", "pr", "edit", number, "--base", base], cwd=str(project_dir),
                                  encoding="utf-8", errors="surrogateescape",
                                  capture_output=True, timeout=_gh_timeout())
            ok = proc.returncode == 0
        except (OSError, subprocess.SubprocessError):
            ok = False
        steps.append(Step(f"retarget pull request #{number} onto {base}", DONE if ok else FAILED))
        if not ok:
            return steps + [Step(f"delete {remote}/{branch}", KEPT,
                                 f"pull request #{number} still targets it, and deleting it would close that request")]

    if keep_branches:
        steps.append(Step(f"delete {branch} and {remote}/{branch}", KEPT, f"`{CLEANUP_LABEL}` is off"))
    elif info.get("isCrossRepository"):
        steps.append(Step(f"delete {remote}/{branch}", SKIPPED, "the head is on a fork, not this remote"))
    else:
        steps.append(_delete_remote_after_merge(project_dir, remote, branch, merged_head))

    fetched, detail = _git_write(project_dir, "fetch", "--quiet", remote, base)
    if not fetched:
        return steps + [Step(f"update {base}", FAILED, detail)]
    tracking = f"refs/remotes/{remote}/{base}"
    if _current_worktree_branch(project_dir) == branch:
        records = gitstate.worktree_records(project_dir) or []
        here = _git(project_dir, "rev-parse", "--show-toplevel")
        held_elsewhere = any(
            gitstate.record_branch(r) == base and r.get("worktree") != (here or "").strip() for r in records
        )
        if held_elsewhere:
            ok, detail = _git_write(project_dir, "switch", "--quiet", "--detach", tracking)
            steps.append(Step(f"detach this worktree at {remote}/{base} ({base} is checked out elsewhere)",
                              DONE if ok else FAILED, detail if not ok else ""))
        else:
            ok, detail = _git_write(project_dir, "switch", "--quiet", base)
            if not ok:
                steps.append(Step(f"switch to {base}", FAILED, detail))
                return steps + [Step(f"delete {branch}", KEPT, "it is still checked out here")]
            ok, detail = _git_write(project_dir, "merge", "--quiet", "--ff-only", tracking)
            steps.append(Step(f"switch to {base} and fast-forward it", DONE if ok else FAILED, detail if not ok else ""))
            if not ok:
                return steps + [Step(f"delete {branch}", KEPT, f"{base} could not be fast-forwarded, so "
                                     "whether it carries the merge is unproven")]

    if not keep_branches:
        steps.append(_delete_local_after_merge(project_dir, branch, merged_head, tracking))
    return steps


def _delete_remote_after_merge(project_dir: Path, remote: str, branch: str, merged_head: str) -> Step:
    name = f"delete {remote}/{branch}"
    out = _git(project_dir, "ls-remote", remote, f"refs/heads/{branch}")
    if out is None:
        return Step(name, FAILED, f"could not ask {remote} for it")
    if not out.strip():
        return Step(name, SKIPPED, "already gone (the host deletes merged heads)")
    if out.split()[0] != merged_head:
        return Step(name, KEPT, f"it moved on {remote} after the merge; someone pushed to it")
    in_use, numbers = _branches_in_use(project_dir)
    if in_use is None:
        return Step(name, KEPT, "could not list open pull requests, so it may still be in use")
    if branch in in_use:
        return Step(name, KEPT, f"open pull request #{numbers.get(branch)} still uses it")
    ok, detail = _git_write(project_dir, "push", "--quiet", remote, "--delete", f"refs/heads/{branch}")
    return Step(name, REMOVED if ok else FAILED, "" if ok else detail)


def _delete_local_after_merge(project_dir: Path, branch: str, merged_head: str, tracking: str) -> Step:
    """The unpushed-commit check lives here: a local tip that is neither the
    merged head nor carried by the updated base holds work the merge never took."""
    name = f"delete {branch}"
    tip = (_git(project_dir, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}") or "").strip()
    if not tip:
        return Step(name, SKIPPED, "no local branch of that name")
    if tip != merged_head and not _ancestor(project_dir, tip, tracking):
        return Step(name, KEPT, "it has commits the merge did not take; push them and open another pull request")
    records = gitstate.worktree_records(project_dir)
    if records is None:
        return Step(name, FAILED, "could not list worktrees, so whether it is checked out is unknown")
    if branch in gitstate.held_branches(records):
        return Step(name, KEPT, "it is checked out in another worktree")
    ok, detail = _delete_local_branch(project_dir, branch, tip)
    return Step(name, REMOVED if ok else FAILED, "" if ok else detail)


def reap(project_dir: Path, worktree: str) -> list[Step]:
    """Remove a delegate's worktree and its branch once its work is integrated.

    Integrated here also means reachable from this worktree's HEAD: a reaped
    delegate's branch is merged into the coordinator's own branch, which carries
    it from then on, and the coordinator named this worktree explicitly."""
    path = str(stranded_work._resolve(worktree))
    name = f"remove worktree {path}"
    records = gitstate.worktree_records(project_dir)
    if records is None:
        return [Step(name, FAILED, "could not list this repository's worktrees")]
    record = next((r for i, r in enumerate(records) if i and str(stranded_work._resolve(r.get("worktree", ""))) == path), None)
    if record is None:
        return [Step(name, SKIPPED, "not a linked worktree of this repository")]
    if path == str(stranded_work._resolve((_git(project_dir, "rev-parse", "--show-toplevel") or "").strip())):
        return [Step(name, KEPT, "it is the worktree this command runs in")]
    if "locked" in record:
        return [Step(name, KEPT, "it is locked; the harness holds a running agent's worktree that way")]
    marker = _read_marker(_admin_dir(project_dir, path))
    if marker is not None and marker["head"] == record.get("HEAD"):
        return _finish_removal(project_dir, path, record, marker)
    status = _status(Path(path))
    if status is None:
        return [Step(name, FAILED, "could not read its status")]
    if _deletions_only(status):
        # Without a marker, missing files are somebody's uncommitted deletions as
        # far as anything here can tell; forcing would discard them.
        return [Step(name, KEPT, "only tracked files are missing, and no removal by git-tidy stopped "
                                 "partway here: commit the deletions if they are wanted, or restore them "
                                 f"with `git -C {shlex.quote(path)} checkout -- .`; if an older git-tidy's "
                                 f"removal stopped partway, `git worktree remove --force {shlex.quote(path)}` "
                                 "finishes it")]
    if status.strip():
        return [Step(name, KEPT, "it has uncommitted or untracked files; integrate or discard them first")]
    sha = record.get("HEAD", "")
    branch = gitstate.record_branch(record)
    remote = gitstate.push_remote(project_dir)
    names = long_lived_names(project_dir, remote)
    proof, unknown = _integration_proof(project_dir, sha, remote, names)
    if unknown:
        return [Step(name, FAILED, "could not list branches, so whether its work is integrated is unknown")]
    if proof is None:
        return [Step(name, KEPT, "its work is not integrated: merge it into this branch first, or abandon "
                                 "it deliberately with `git worktree remove` and say why")]
    hold, has_submodules = _removal_hold(Path(path))
    if hold is not None:
        return [Step(name, KEPT, hold)]
    ok, detail = _remove_worktree(project_dir, path, force=has_submodules, sha=sha, proof=proof)
    steps = [Step(name, REMOVED if ok else FAILED, detail)]
    if ok and branch and not is_long_lived(branch, names):
        ok, detail = _delete_local_branch(project_dir, branch, sha)
        steps.append(Step(f"delete {branch}", REMOVED if ok else FAILED, "" if ok else detail))
    return steps


def _integration_proof(project_dir: Path, sha: str, remote: str, names) -> tuple[str | None, bool]:
    """``(what carries sha, whether that could not be known)``: this worktree's
    HEAD or a long-lived branch, local or remote-tracking, or None when nothing
    does. Unknown when the branches could not be listed."""
    if _ancestor(project_dir, sha, "HEAD"):
        return "HEAD", False
    refs = _refs(project_dir, "refs/heads/", f"refs/remotes/{remote}/")
    if refs is None:
        return None, True
    return next((_shown(r) for r in refs if is_long_lived(_short(r, remote), names)
                 and _ancestor(project_dir, sha, r)), None), False


def _finish_removal(project_dir: Path, path: str, record: dict, marker: dict) -> list[Step]:
    """Finish a removal that stopped partway, on its marker's evidence.

    The marker was written after every proof held: the tree was clean, its
    commit integrated, its submodules published. What a re-run checks again is
    what could have changed since in a tree nobody works in: no file added or
    edited beside the deletions, and no submodule commit made that no remote
    has. Integration is not proven again, because a proof by a merged pull
    request (which ``--apply`` accepts and this module's ancestry checks do not)
    stays true, and removing the tree loses no commit: the branch still holds
    it. The branch is deleted only when it is proven integrated now."""
    name = f"remove worktree {path}"
    tree = Path(path)
    admin = _admin_dir(project_dir, path)
    if admin is None:
        return [Step(name, FAILED, "could not find its administrative directory")]
    if not tree.is_dir():
        return [Step(name, KEPT, "an earlier removal stopped partway and its directory is gone; "
                                 "`git worktree prune` drops what is left of it")]
    nested = _nested_hold(project_dir, tree)
    if nested is not None:
        return [Step(name, KEPT, nested)]
    if not (tree / ".git").exists():
        # git deletes the tree in directory order, and the `.git` file can go
        # early; without it no git command recognises the worktree. Its content
        # is fixed, a pointer to the administrative directory, so put it back.
        try:
            (tree / ".git").write_text(f"gitdir: {admin}\n", encoding="utf-8", errors="surrogateescape")
        except OSError as exc:
            return [Step(name, FAILED, f"could not restore its .git file: {exc}")]
    # Submodule checkouts an earlier removal emptied partway show as changed;
    # their repositories are checked below instead.
    status = _status(tree, "--ignore-submodules=all")
    if status is None:
        return [Step(name, FAILED, "could not read its status")]
    if status.strip() and not _deletions_only(status):
        return [Step(name, KEPT, "an earlier removal stopped partway, but files were added or edited in it "
                                 "since: integrate or discard them, then reap again")]
    modules = admin / "modules"
    hold = _unpublished_hold(tree, {r.resolve(): r.relative_to(modules).as_posix() for r in _module_repos(modules)})
    if hold is not None:
        return [Step(name, KEPT, hold)]
    sha = record.get("HEAD", "")
    ok, detail = _remove_worktree(project_dir, path, force=True, sha=sha, proof=str(marker.get("proof", "")),
                                  finishing=True)
    if not ok:
        return [Step(name, FAILED, detail)]
    steps = [Step(name, REMOVED, "finished an earlier removal that had stopped partway")]
    branch = gitstate.record_branch(record)
    remote = gitstate.push_remote(project_dir)
    names = long_lived_names(project_dir, remote)
    if branch and not is_long_lived(branch, names):
        if _integration_proof(project_dir, sha, remote, names)[0] is None:
            steps.append(Step(f"delete {branch}", KEPT, "it is not integrated here now; the branch keeps its "
                                                         "commits, and `git-tidy` proposes it once proven"))
        else:
            ok, detail = _delete_local_branch(project_dir, branch, sha)
            steps.append(Step(f"delete {branch}", REMOVED if ok else FAILED, "" if ok else detail))
    return steps


# --- rendering ----------------------------------------------------------------

_HEADINGS = {
    REMOVE_WORKTREE: "Remove worktrees (another session's: clean, merged, idle)",
    PRUNE_WORKTREE: "Prune worktree entries whose directory is gone",
    DELETE_BRANCH: "Delete local branches (merged)",
    DELETE_REMOTE_BRANCH: "Delete remote branches (merged)",
}


def render(result: Plan) -> str:
    changed = "remote-tracking refs were refreshed; nothing else was changed" if result.online else "nothing was changed"
    lines = [f"GIT TIDY — dry run; {changed}."]
    if result.long_lived:
        lines.append(f"Long-lived (never deleted; proof is reaching one): {', '.join(result.long_lived)}")
    for kind in KIND_ORDER:
        group = [a for a in result.actions if a.kind == kind]
        if not group:
            continue
        lines.append(f"{_HEADINGS[kind]}:")
        for a in group:
            sha = f"  {a.sha[:10]}" if a.sha else ""
            lines.append(f"  {a.target}{sha}  — {a.proof}")
            lines.append(f"      {' '.join(a.command)}")
            if a.unchecked:
                lines.append(f"      {a.unchecked}")
    if not result.actions:
        lines.append(
            "Nothing to tidy." if result.fully_checked else "Nothing found, but not everything was checked:"
        )
    for note in result.notes:
        lines.append(f"note: {note}")
    for problem in result.problems:
        lines.append(f"WARNING: {problem}")
    if result.actions:
        remote = any(a.kind == DELETE_REMOTE_BRANCH for a in result.actions)
        lines.append(
            f"{len(result.actions)} removal(s), fingerprint {result.fingerprint}. "
            f"`prawduct-hook git-tidy --apply {result.fingerprint}` removes exactly these, "
            "re-checking each one's proof first."
            + (" A deleted remote branch is restored only by pushing it again." if remote else "")
        )
    return "\n".join(lines)


def render_applied(result: Plan, approved: str, outcomes: list[Outcome]) -> str:
    if result.fingerprint != approved:
        return (
            f"GIT TIDY — nothing was changed: the set is no longer the one approved "
            f"(fingerprint {approved} is now {result.fingerprint}). Here is the current dry run; "
            "approve it again to apply it.\n" + render(result)
        )
    lines = ["GIT TIDY — applied."]
    for o in outcomes:
        lines.append(f"  {o.result:<8} {o.target}" + (f" — {o.detail}" if o.detail else ""))
    for problem in result.problems:
        lines.append(f"WARNING: {problem}")
    return "\n".join(lines)


def to_json(result: Plan) -> str:
    payload = {
        "schema_version": SCHEMA_VERSION,
        "fingerprint": result.fingerprint,
        "fully_checked": result.fully_checked,
        **asdict(result),
    }
    return json.dumps(payload)


def applied_json(result: Plan, approved: str, outcomes: list[Outcome]) -> str:
    return json.dumps({
        "schema_version": SCHEMA_VERSION,
        "approved": approved,
        "fingerprint": result.fingerprint,
        "applied": result.fingerprint == approved,
        "outcomes": [asdict(o) for o in outcomes],
        "problems": result.problems,
    })


USAGE = (
    "usage: prawduct-hook git-tidy [--offline] [--json] [--apply <fingerprint>] | "
    "--after-merge <branch> [--pr <n>] [--json] | --reap <worktree> [--json]"
)

_VALUE_FLAGS = {
    "--apply": "the fingerprint the dry run printed",
    "--after-merge": "the branch whose pull request merged",
    "--pr": "the merged pull request's number",
    "--reap": "the delegate worktree's path",
}


def _parse(argv: list[str]) -> tuple[dict, str | None]:
    opts: dict = {"offline": False, "json": False, "apply": None, "after-merge": None, "pr": None, "reap": None}
    args = iter(argv)
    for arg in args:
        if arg == "--offline":
            opts["offline"] = True
        elif arg == "--json":
            opts["json"] = True
        elif arg in _VALUE_FLAGS:
            value = next(args, None)
            if not value or value.startswith("-"):
                return opts, f"{arg} needs {_VALUE_FLAGS[arg]}"
            opts[arg[2:]] = value
        else:
            return opts, f"unknown argument {arg!r}"
    modes = [m for m in ("apply", "after-merge", "reap") if opts[m]]
    if len(modes) > 1:
        return opts, f"--{modes[0]} and --{modes[1]} cannot be combined"
    if opts["pr"] and not opts["after-merge"]:
        return opts, "--pr goes with --after-merge"
    if opts["offline"] and opts["after-merge"]:
        return opts, "--after-merge needs the network (it deletes the remote branch); it has no --offline form"
    return opts, None


def render_steps(title: str, steps: list[Step]) -> str:
    lines = [f"GIT TIDY — {title}."]
    for step in steps:
        lines.append(f"  {step.result:<8} {step.name}" + (f" — {step.detail}" if step.detail else ""))
    return "\n".join(lines)


def git_tidy_cmd(project_dir: Path, argv: list[str]) -> int:
    """``prawduct-hook git-tidy``. Dry run: exit 0 when a plan was produced (an
    empty one included), 3 when git could not be read at all, which is never
    "nothing to tidy". ``--apply``: exit 0 when every approved removal happened,
    1 when the set changed or any removal was kept, skipped or failed.
    ``--after-merge`` and ``--reap``: exit 1 when a step failed; a kept or skipped
    step is an expected outcome and says why. Exit 2 on bad usage."""
    opts, error = _parse(argv)
    if error:
        print(f"git-tidy: {error}; {USAGE}", file=sys.stderr)
        return 2
    if opts["after-merge"] or opts["reap"]:
        if opts["after-merge"]:
            steps = after_merge(project_dir, opts["after-merge"], pr=opts["pr"])
            title = f"after {opts['after-merge']} merged"
        else:
            steps = reap(project_dir, opts["reap"])
            title = f"reaping {opts['reap']}"
        print(json.dumps({"schema_version": SCHEMA_VERSION, "steps": [asdict(st) for st in steps]})
              if opts["json"] else render_steps(title, steps))
        return 1 if any(st.result == FAILED for st in steps) else 0
    if opts["apply"]:
        result, outcomes = apply(project_dir, opts["apply"], offline=opts["offline"])
        print(applied_json(result, opts["apply"], outcomes) if opts["json"]
              else render_applied(result, opts["apply"], outcomes))
        approved_set = result.fingerprint == opts["apply"]
        return 0 if approved_set and all(o.result == REMOVED for o in outcomes) else 1
    result = plan(project_dir, offline=opts["offline"])
    print(to_json(result) if opts["json"] else render(result))
    nothing_read = result.problems and not result.actions and not result.long_lived
    return 3 if nothing_read else 0
