"""Diff-base resolution + coverage / PR fast-path gates for the runtime.

Extracted from ``bin/prawduct-hook`` (STH-9V4K, Chunk 5) — the diff-base
resolution layer (honoring the ``base_branch:`` gitflow knob) and the coverage /
PR fast-path inspection it feeds: which files changed against the base, whether a
PR diff is documentation-only. Pure git inspection + path classification —
no mutation.

Depends on its lib siblings ``core`` (for ``read_str_yaml_key`` — the canonical
twin of the hook's parity-pinned inline mirror, reached directly as
``critic_mode``/``views``/``buildplan_refs`` do) and — lazily, inside
``_pr_diff_is_doc_only`` — ``coverage_algebra`` (for the one judgeability
predicate, kernel-v3 chunk 04), plus the stdlib. The hook calls these lazily
via ``_coverage()``, keeping its top level lib-free (ch.1 isolation
invariant).

The two coverage/critic *gate commands* that consume this layer
(``cmd_verify_coverage`` / ``cmd_check_cumulative_critic``) stay in the hook for
now: their bodies also depend on the evidence-schema / critic-findings validators
slated for Chunk 6 (``gates``), and the plan's DAG runs ``coverage`` ← ``gates``
— so they move with ``gates`` (where ``gates`` → ``coverage`` is legal) rather
than pulling gates logic forward into this module. The *PR fast-path* gate
command (``check_pr_doc_only``) is gates-free and moves here; the hook keeps a
thin ``cmd_*`` wrapper delegating to it. (The parallel ``check_pr_trivial`` /
``_pr_diff_is_trivial`` fast-path was retired — fileset-eligibility was being used
as a *detector* of triviality rather than the *enforcement* of a per-chunk
``Type: trivial`` declaration, so feature clusters that only touch existing files
skipped both review gates.)
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
import io
import json
import subprocess
import sys
from pathlib import Path

from .change_log import CHANGE_LOG_REL_PATH
from .core import read_str_yaml_key, suite_coupled_prefixes

_BASE_BRANCH_KEY = "base_branch"
#: The last-resort candidate: a COMMIT relative to HEAD, not a branch. It moves
#: with every commit, so a merge-base taken against it is not "the tree before
#: this work" — :func:`resolve_merge_base_tree` reports it as ``moving``.
MOVING_FALLBACK_BASE = "HEAD~1"
_DEFAULT_BASE_CANDIDATES = ("origin/main", "main", MOVING_FALLBACK_BASE)

#: Branch names the historical candidate list already answers correctly — and
#: the one roster of "the integration line" other modules read (``plan_mint``,
#: ``migrate_plugin``), so no second list drifts from it.
#: ``origin/HEAD`` is only *preferred* when it points somewhere else, which
#: keeps the consultation strictly additive: a trunk repo resolves exactly the
#: ref it resolved before, by the same first candidate.
MAIN_FAMILY = frozenset({"main", "master"})


def _git_ref_exists(project_dir: Path, ref: str) -> bool:
    """True if ``git rev-parse --verify <ref>`` resolves in ``project_dir``."""
    proc = subprocess.run(
        ["git", "rev-parse", "--verify", ref],
        cwd=str(project_dir),
        capture_output=True,
        encoding="utf-8",
        errors="surrogateescape",
        timeout=30,
    )
    return proc.returncode == 0


def _origin_head_ref(project_dir: Path) -> "str | None":
    """The remote's own default branch as ``origin/<b>``, or ``None``.

    ``refs/remotes/origin/HEAD`` is what ``clone`` writes and what
    ``git remote set-head`` repairs; it is the only place a clone records which
    branch the REMOTE integrates onto. It is frequently absent (a repo created
    by ``init`` + ``remote add``, a clone from an older git, a fetch-only
    mirror), so every failure here is a plain ``None`` and the caller falls
    through to the historical candidate list.
    """
    proc = subprocess.run(
        ["git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD"],
        cwd=str(project_dir),
        capture_output=True,
        encoding="utf-8",
        errors="surrogateescape",
        timeout=30,
    )
    if proc.returncode != 0:
        return None
    ref = proc.stdout.strip()
    if not ref.startswith("origin/") or ref == "origin/":
        return None
    return ref


def _resolve_base_branch(project_dir: Path) -> tuple[str | None, str]:
    """Resolve the git diff/merge base: the bound plan's ``base:``, else the repo's.

    **The unit's own base first (#1050).** git records no parent for a branch,
    so a stacked unit — B cut from A, its plan saying ``base: feature/A`` — is
    knowable only from its plan. When this checkout is bound
    (``work_unit.resolve``) as a unit's integration branch, or through the
    legacy window, and the plan declares ``base:``, that branch is the base,
    ``origin/<b>`` preferred over ``<b>`` as below. A working branch is not
    given its unit's base: it merges into the unit's integration branch, not
    the base, and keeps the repo-level answer it had. A declared base that no
    ref resolves falls through to :func:`repo_base_branch` rather than failing
    closed: the ordinary way to get there is A merging and its branch being
    deleted, after which the repo's integration branch is the right base.

    Every other checkout — unbound, broken, or bound to a plan with no
    ``base:`` — gets exactly :func:`repo_base_branch`'s answer.
    """
    planned = _bound_plan_base(project_dir)
    if planned:
        for ref in (f"origin/{planned}", planned):
            if _git_ref_exists(project_dir, ref):
                return ref, ref
    return repo_base_branch(project_dir)


def _bound_plan_base(project_dir: Path) -> "str | None":
    """The ``base:`` of the plan this checkout is bound to, when it governs the
    base; ``None`` otherwise. ``work_unit.resolve`` never raises."""
    from . import work_unit  # noqa: PLC0415 — lazy; work_unit's readers stay off this module's import

    binding = work_unit.resolve(project_dir)
    if binding.state != "bound" or binding.role == "working":
        return None
    return binding.base


def repo_base_branch(project_dir: Path) -> tuple[str | None, str]:
    """The repo's integration base, honoring a configured ``base_branch:`` —
    what :func:`_resolve_base_branch` answers for any checkout whose plan names
    no base of its own. Public because minting a unit asks THIS question (which
    branch does a new unit merge into), not the checked-out unit's.

    The 2.0.0 gitflow ship-blocker fix (build-plan Chunk 5): on a gitflow repo
    where feature branches cut from ``develop``, the hardcoded ``main``-first
    candidate list resolved the PR/coverage gates **and** the reviewer/cumulative
    base to ``merge-base(main, HEAD)`` — the whole ``develop..main`` range
    (a 2-commit branch reviewed as the entire promotion delta). When
    ``project-state.yaml`` sets ``base_branch: develop`` (top-level scalar), that
    branch becomes the base; ``origin/<b>`` is preferred over the bare ``<b>``
    for a stable remote-tracking merge-base. A configured-but-unresolvable base
    fails closed (returns None) so the misconfiguration surfaces rather than
    silently diffing the wrong range.

    **Unconfigured, the remote is asked before the guess (#254).** The knob is
    the authority when set, but an unset knob used to jump straight to a
    ``main``-first guess — so a gitflow repo that never ran ``/prawduct:doctor``
    got every gate anchored to ``merge-base(main, HEAD)``, the whole
    ``develop..main`` promotion delta, silently. ``refs/remotes/origin/HEAD``
    is the one place a clone records what the REMOTE integrates onto, so it is
    consulted first and preferred when it names something outside the
    ``main`` family. That last condition is what keeps this additive: where
    ``origin/HEAD`` says ``main``, the historical list already resolves the
    same ref, so a trunk repo's answer is byte-for-byte what it was. Everything
    about the consultation degrades to ``None`` — an absent ``origin/HEAD`` (an
    ``init`` + ``remote add`` repo, an older clone) simply falls through.

    It is a fallback, not a fix for the missing knob: it cannot see a repo whose
    remote default is ``main`` while its integration branch is ``develop``.
    Onboarding still owes a written ``base_branch:``; this stops the silent
    wrong answer in the meantime.

    **``origin/<b>`` stays the base even when local ``<b>`` is ahead of it and
    is an ancestor of HEAD — decided NO, #311.** The case for switching is real:
    anchoring to the stale remote makes a feature built on unpushed integration
    commits read as spanning the whole unshipped range, so a composition gate
    can report ``uncovered`` over work whose every commit carries a clean review
    fact (COV-7K4N). Preferring the nearer local ref would remove that at the
    root. It is refused on two counts.

    - *Fail-open.* The commits in ``origin/<b>..<b>`` are inside the audited
      span today and would be outside it after the change. A commit made
      straight onto local ``develop`` — no branch, no review fact — would stop
      being audited by **every** gate that resolves a base. A gate may not
      narrow what it audits on the strength of where an operator's unpushed
      work happens to sit.
    - *Stability.* ``origin/<b>`` is the same value in every clone and every
      worktree of the clone; local ``<b>`` is not. Two agents on one branch
      would resolve different bases and reach different verdicts, and
      ``verdict_cache`` keys on the base tree, so a per-worktree base also
      un-shares the memo the store is expensive enough to need.

    What pays for the case instead is already shipped and is the cheaper half:
    :func:`diagnose_stale_remote_base` names the condition and
    ``stale_base_probes`` nudges before the gate is hit, both prescribing
    ``git push origin <b>`` — a required release step anyway, which
    fast-forwards the remote and re-anchors the merge-base to exactly the tree
    the rejected change would have chosen. Nothing is lost, only deferred to an
    action the release flow already demands.

    Returns ``(base, base)`` on success or ``(None, reason)`` on failure — the
    same contract the gate callers already destructure.
    """
    configured = read_str_yaml_key(
        project_dir / ".prawduct" / "project-state.yaml", _BASE_BRANCH_KEY
    )
    if configured:
        for ref in (f"origin/{configured}", configured):
            if _git_ref_exists(project_dir, ref):
                return ref, ref
        return None, (
            f"configured base_branch {configured!r} not found "
            f"(tried origin/{configured}, {configured})"
        )

    origin_head = _origin_head_ref(project_dir)
    if origin_head and origin_head[len("origin/"):] not in MAIN_FAMILY:
        if _git_ref_exists(project_dir, origin_head):
            return origin_head, origin_head

    for candidate in _DEFAULT_BASE_CANDIDATES:
        if _git_ref_exists(project_dir, candidate):
            return candidate, candidate
    return None, (
        "no base candidate resolved (origin/main, main, HEAD~1 all absent)"
    )


def diagnose_stale_remote_base(project_dir: Path, base_ref: str) -> dict | None:
    """Detect a *stale remote integration base* — the COV-7K4N condition.

    When ``base_ref`` is a remote-tracking ref (``origin/<b>``) and the local
    ``<b>`` is ahead of it (integration commits — a merge or a ``release-prep``
    — committed locally but never pushed), the merge-base anchors to the STALE
    remote. A feature built on those unpushed local commits then reads as
    spanning the whole unshipped range, so ``check_cumulative_critic`` can
    report ``uncovered`` on already-reviewed work whose every commit carries a
    clean review fact. The remedy is ``git push origin <b>`` — a required
    release step anyway — which fast-forwards the remote and re-anchors the
    merge-base to ``<b>``'s tree, where the feature's review chain begins.

    Returns ``None`` unless ``base_ref`` is ``origin/<b>`` with a local ``<b>``
    that exists and is ahead of it; otherwise::

        {"local", "remote", "commits_ahead", "ancestor_of_head",
         "release_prep_subject"}

    ``ancestor_of_head`` distinguishes the false-``uncovered`` case (local
    ``<b>`` is an ancestor of HEAD, so pushing moves the merge-base forward and
    the gate re-composes to a pass) from a diverged local branch (where pushing
    would not help — the gate hint suppresses itself). ``release_prep_subject``
    is the newest unpushed ``release-prep(...)`` subject in ``origin/<b>..<b>``
    or ``None`` — the "phantom release" signal the session-start advisory keys
    on. Never raises; any git failure or shape mismatch returns ``None`` (the
    callers degrade to their generic path).
    """
    from . import evidence  # noqa: PLC0415 -- lazy: mirrors resolve_merge_base_tree's import posture; avoids import-cycle risk at module load

    prefix = "origin/"
    if not base_ref or not base_ref.startswith(prefix):
        return None
    local = base_ref[len(prefix):]
    if not local:
        return None
    # Route every git touch through evidence.run_git (which converts subprocess
    # failures to a nonzero rc) so the "never raises" contract holds — the module
    # helper _git_ref_exists uses a bare subprocess.run that could surface
    # TimeoutExpired/OSError. A missing local branch (rc != 0) is not stale.
    rc, _, _ = evidence.run_git(project_dir, "rev-parse", "--verify", "--quiet", local)
    if rc != 0:
        return None
    rc, ahead_out, _ = evidence.run_git(
        project_dir, "rev-list", "--count", f"{base_ref}..{local}"
    )
    if rc != 0 or not ahead_out.isdigit():
        return None
    commits_ahead = int(ahead_out)
    if commits_ahead <= 0:
        return None
    anc_rc, _, _ = evidence.run_git(
        project_dir, "merge-base", "--is-ancestor", local, "HEAD"
    )
    rc, subjects, _ = evidence.run_git(
        project_dir, "log", "--format=%s", f"{base_ref}..{local}"
    )
    release_prep_subject = None
    if rc == 0:
        for line in subjects.splitlines():
            stripped = line.strip()
            if stripped.startswith("release-prep("):
                release_prep_subject = stripped  # log is newest-first → newest match
                break
    return {
        "local": local,
        "remote": base_ref,
        "commits_ahead": commits_ahead,
        "ancestor_of_head": anc_rc == 0,
        "release_prep_subject": release_prep_subject,
    }


def diagnose_fix_churn(
    project_dir: Path,
    facts: "list[dict]",
    head_tree: str,
    base_tree: str,
    merge_base: str,
    verdict_fn,
    *,
    tip: str = "HEAD",
) -> "dict | None":
    """Detect the gap a builder dug for themselves: **the whole uncovered span**
    is a review of this branch, plus edits confined to files that review's own
    findings named, and that review left nothing blocking.

    This is the ``uncovered`` case that should not have existed. The gate's
    generic remedy names only full reviews, so a builder staring at it runs
    one — and that round reviews the prose the last fix wrote, finds something
    true about it, and buys the next round. Measured on a released version,
    one consumer branch reached ten rounds this way; across two evidence
    stores in the same window, most reviews were zero-blocking re-reviews.
    Naming the condition is what lets the message offer ``disposition``
    instead of a fourth reviewer.

    The discriminator is deliberately **what moved the tree**, never a round
    counter — CRT-3W6P's own counter-example is a round that looked like waste
    and was not, because a merge had brought thousands of unreviewed lines into
    functions the branch already touched.

    **Both ends of the span have to be proved, not just the last leg.** The
    message this feeds characterizes the whole gap, so proving only
    anchor→HEAD would let two shapes through, and both are false positives in
    the direction that sends unreviewed work to merge:

    * *The anchor predates the branch.* ``merge-base --is-ancestor`` alone is
      satisfied by every fact on the base branch, and the store is shared
      across worktrees. A branch with no review of its own would anchor on the
      last review of ``develop`` — and since reviews in one repo name the same
      hot files over and over, a whole unreviewed branch could land inside the
      subset test. So the anchor must also be a **descendant of the
      merge-base**: a review at or before the merge-base by definition never
      saw this branch. This is also what keeps the merge case honest — after
      merging the base in, a base-side fact can become *nearer* by commit
      distance than the branch's own review, which would switch the anchor and
      drop the merged-in lines out of the delta.
    * *The gap is upstream of the anchor.* ``uncovered`` means composition
      failed somewhere in base→HEAD, and it need not have failed on the last
      leg — an earlier dirty-tree review or selective commit leaves a hole
      below an anchor whose own delta is pure churn. Then "one verify pass
      closes this" is false and the builder is back in the loop. So coverage
      must **compose from the base tree up to the anchor's tree**; only the
      anchor→HEAD leg may be the churn.

    **The bound this does NOT prove, stated beside the two it does.** The
    subset test is ``set(judgeable delta) <= {files the anchor's findings
    named}`` — *file* granularity. It rules out work in a file that review
    never looked at; it cannot tell a fix from substantial new work written
    into a file some finding merely named. The consequence is asymmetric and
    lands downstream: the remedy this feeds is ``verify-resolutions``, which
    since CRT-3W6P rates new findings BLOCKING-only, so a false positive here
    routes genuinely unreviewed content to the narrowest review in the
    framework. That is bounded rather than open — the carve-out keeps
    weakened tests, dropped requirements, untested changed behavior, security
    and fix-by-fudging blocking in that mode — but it is a real bound, and the
    caller's message must not assert content-level certainty on file-level
    evidence. Closing it properly needs a content discriminator (hunk overlap
    against the findings' own line ranges), which the findings record does not
    carry today.

    Returns ``None`` when the condition does not hold, and a dict otherwise::

        {"status": "churn", "fact_id", "delta_files", "named_files",
         "warning", "note"}
      | {"status": "unavailable", "reason": str}

    The two negatives are **not** the same answer, and collapsing them is the
    shape the learnings rules name: *"'Advice fails soft' is not 'advice fails
    silent' — a degraded advisory path must still name its consequence, or it
    manufactures the false success it was meant to prevent."* ``None`` means
    the diagnosis ran and this is not churn; ``unavailable`` means it could not
    run, which the caller says out loud so a control that never fires can be
    told apart from one that never ran.

    ``tip`` is the commit the span ends at, ``HEAD`` for a gate. The release's
    boundary-coverage op asks about a branch already merged, whose tip is the
    merge's second parent (``gates.fix_tail_deferral``): the lineage filters
    then place the anchor on THAT branch, between the merge-base and its tip.

    Never raises — *given* its arguments:
    ``verdict_fn`` is required, deliberately, so that omitting it is a
    ``TypeError`` at the call site rather than the silent slow path this
    diagnosis cannot afford (see the comment at its call).
    """
    from . import coverage_algebra, evidence  # noqa: PLC0415 -- lazy: matches diagnose_stale_remote_base's import posture; avoids an import cycle at module load

    if not head_tree or not base_tree or not merge_base or not isinstance(facts, list):
        return {"status": "unavailable", "reason": "missing span endpoints"}

    resolved = coverage_algebra.resolution_index(facts)
    # The lineage, read once: the commits that are ancestors of ``tip`` and
    # strict descendants of the merge-base — exactly the two ancestry tests a
    # candidate must pass (below). Asked per fact, they cost two `git` spawns
    # for every review in the clone-shared store, every worktree and branch
    # included, after the gate had printed its verdict: thousands of spawns on
    # a busy store, which read as the gate hanging (#1287).
    descent, lin_err = evidence.branch_lineage(
        project_dir, merge_base, tip, ancestry_path=True
    )
    if descent is None:
        return {"status": "unavailable",
                "reason": f"ancestry check failed ({lin_err[:80]})"}
    lineage = set(descent)
    candidates = []
    degraded: "str | None" = None
    for fact in facts:
        if fact.get("kind") != "review":
            continue
        body = fact.get("body") or {}
        fact_head_tree = body.get("head_tree")
        head_commit = body.get("head_commit")
        # A dirty-tree review records `head_commit: null` — it vouches for a
        # tree no commit materialized, so "is it behind HEAD?" has no answer
        # and the lineage filters below cannot run. Skip rather than guess;
        # this is a genuine non-candidate, not a degradation.
        if not fact_head_tree or not head_commit or fact_head_tree == head_tree:
            continue
        # Off the lineage: another branch's or worktree's review (the filter
        # that keeps a sibling's review from anchoring a diagnosis about this
        # one), or one at or before the merge-base, which never saw this
        # branch. A commit this clone does not hold cannot be on a lineage it
        # read, so a fact ingested from another clone is a non-candidate too.
        if head_commit not in lineage:
            continue
        rc, distance, err = evidence.run_git(
            project_dir, "rev-list", "--count", f"{head_commit}..{tip}"
        )
        if rc != 0 or not distance.isdigit():
            degraded = degraded or f"distance to HEAD unresolvable ({err.strip()[:80]})"
            continue
        candidates.append((int(distance), fact.get("ts") or "", fact))

    if not candidates:
        return {"status": "unavailable", "reason": degraded} if degraded else None
    # "Nearest" means nearest to HEAD *on the lineage*, not latest by clock.
    # The store is shared across every worktree of a clone, so wall-clock order
    # is not this branch's order — a sibling worktree's review can carry a
    # later timestamp than the one that vouches for the commit below HEAD.
    # Timestamp breaks ties only when two facts sit at the same distance.
    nearest = min(c[0] for c in candidates)
    newest = max((c for c in candidates if c[0] == nearest), key=lambda c: c[1])[2]

    # A round that IS required stays required: an unresolved blocker means the
    # builder owes a verify pass regardless of what moved the tree.
    if coverage_algebra.unresolved_blocking(newest, resolved):
        return None

    body = newest.get("body") or {}
    anchor_tree = body["head_tree"]

    # Everything below the anchor must already compose, or the gap is not the
    # last leg and the remedy this feeds would not close it.
    #
    # `verdict_fn` is threaded in and REQUIRED rather than defaulted. It carries
    # both properties this call cannot do without: the n-key free-edge form (the
    # pairwise fallback measures at ~5.6k `git diff` subprocesses on this repo's
    # store, twice per verdict), and the cross-call memo — this runs on the
    # interactive `/prawduct:pr create` path, inside a diagnosis the gate message
    # calls "the cheap check". A caller that forgets it is a `TypeError` at the
    # call site, which is the failure a maintainer can see; a default made it a
    # silent multi-minute hang instead.
    upstream = verdict_fn(facts, base_tree, anchor_tree)
    # Known gap, accepted: a git failure inside the verdict renders here as
    # "nothing composes", the same shape the status split above exists to
    # separate. Distinguishing them needs the failure surfaced through
    # `coverage_verdict` itself, which every gate shares — a wider change than
    # this diagnosis, and the failure direction is the safe one (silence, not a
    # false claim).
    if upstream.get("status") != "covered":
        return None

    delta = evidence.tree_diff(project_dir, anchor_tree, head_tree)
    if delta is None:
        return {"status": "unavailable", "reason": "anchor→HEAD diff unresolvable"}
    judgeable = coverage_algebra.judgeable_files(delta)
    if not judgeable:
        # Nothing judgeable moved — this composes as a free edge and is not the
        # uncovered case at all. Whatever brought the caller here, it is not
        # this.
        return None

    # Findings only — a review fact's `observations` carry `files` too, and
    # are deliberately not read here. Counting them would widen the set of
    # edits this calls churn, and that set is already only file-level
    # evidence (see the bound above); an item the reviewer did not even rate
    # as a finding is weaker ground still for calling its edits a mere fix.
    named: set[str] = set()
    for finding in body.get("findings") or []:
        for path in finding.get("files") or []:
            if isinstance(path, str) and path:
                named.add(path)
    if not named or not set(judgeable) <= named:
        return None

    counts = body.get("counts") or {}
    return {
        "status": "churn",
        "fact_id": newest.get("id"),
        "delta_files": sorted(judgeable),
        "named_files": sorted(named),
        "warning": counts.get("warning", 0),
        "note": counts.get("note", 0),
    }


#: The one status of :func:`diagnose_base_advance_transfer` that GRANTS.
TRANSFER_MATCH = "match"


def classify_transfer(transfer: "dict | None") -> str:
    """The one reading of a :func:`diagnose_base_advance_transfer` result that
    every gate site branches on: ``"absent"`` (no transfer was attempted),
    ``"match"`` (may grant, once a suite run vouches for the tree),
    ``"unavailable"`` (the check could not run — its remedy is worth naming),
    or ``"unknown"`` (any other status).

    One function rather than a comparison at each call site because the
    decision has several readers — :func:`gates.base_advance_transfer`, the one
    decision function the PR gate, the Stop gate and the release's
    boundary-coverage op call, and the PR gate's rendered remedy — and a new
    status must land on the DENY side at every one of them. ``"unknown"`` is that side: it neither grants nor renders
    a remedy, because :func:`gates.transfer_remedy` reads fields only a
    ``match`` or an ``unavailable`` carries, and an unmeasured status is not a
    near miss a suite run fixes.
    """
    if transfer is None:
        return "absent"
    status = transfer.get("status")
    if status == TRANSFER_MATCH:
        return "match"
    if status == "unavailable":
        return "unavailable"
    return "unknown"


def branch_commits(
    project_dir: Path, merge_base: "str | None", tip: str = "HEAD"
) -> "frozenset[str] | None":
    """This branch's own commits (:func:`evidence.branch_lineage`'s attribution
    list, the one :func:`count_branch_rounds` places reviews by), as a set.
    ``None`` when the merge-base is missing or git cannot list the span, which
    a reader takes as "no lineage known", never as "no commits".
    """
    from . import evidence  # noqa: PLC0415 -- lazy, as this module's other evidence imports are

    if not merge_base:
        return None
    commits, _err = evidence.branch_lineage(project_dir, merge_base, tip)
    return None if commits is None else frozenset(commits)


def diagnose_base_advance_transfer(
    project_dir: Path,
    facts: "list[dict]",
    base_tree: str,
    head_tree: str,
    diff_fn,
    verdict_fn,
    *,
    branch_commits: "frozenset[str] | None" = None,
) -> "dict | None":
    """Can a review taken *before* the base branch advanced still vouch for the
    span the advance created?

    A base sync moves the required span's start node, so no fact begins there
    and composition reports ``uncovered`` — even when the branch's own diff did
    not move a byte. The transfer is the computed answer: a span already covered
    transfers to the required one when the two spans hold *the same branch diff*.

    Conditions 1 and 2 are this function's; condition 3 is the caller's
    (:func:`gates.suite_vouches_for_tree`, which owns the evidence and
    states what it requires)::

        1. the required span's judgeable changed files are a subset of the
           prior span's, and every SURPLUS file s (the prior span's, not the
           required span's) satisfies blob(head', s) == blob(base, s)
        2. for every required file f: blob(HEAD, f) == blob(head', f)
                                 and  blob(base, f) == blob(base', f)

    **The surplus is the base arriving, never branch work.** A covered span
    changes more files than the branch's own diff whenever a base merge sits
    inside one of its intervals (a sync between the boundary review and a
    verify pass, #1304) or a stacked branch was reviewed from below its parent
    (#895). A surplus file is admitted only when the prior span's head already
    holds the CURRENT base's bytes for it — so the prior head and this head
    agree on every file either span changed, which is exactly the agreement an
    equal file set gave (owner ruling 2026-12-09). A surplus file the base
    changed again after the review, or branch work later dropped from the
    span, fails the byte check and denies.

    **Soundness boundary — byte equality ACROSS contexts, never content
    equivalence WITHIN one.** The 2026-07-29 ruling (COV-3M8Q) bans relaxing
    judgeability by normalizing content, because a comment-only edit can change
    behavior in this repo (a ``prawduct:allow`` pragma suppresses a compliance
    check while leaving the AST identical). Nothing here is normalized: every
    comparison is git's own tree-to-tree diff over the exact paths, so **any**
    edit to a branch file — comments included — makes the diff non-empty and
    denies the transfer. What the transfer asserts is narrower than what the
    ruling forbids: not "this changed file need not be reviewed", but "this
    byte-identical change *was* reviewed, and the advance touched none of it".

    The one genuinely new exposure is the reviewed diff interacting with
    advanced context in *disjoint* files, which no re-read of an unchanged diff
    would catch either. Condition 3 is what prices it — the suite, not the
    transferred review, vouches for semantic interaction with the new base. It
    lives with the caller so a near miss can be reported as the cheap remedy it
    is: run the suite, not another review.

    **Candidates are selected by content, not by lineage.** A commit-ancestry
    filter would be the obvious way to mean "this branch's own reviews", and it
    is wrong twice: it excludes the rebase case (rebasing rewrites the very
    commits the branch's facts anchor to, so every one of them leaves HEAD's
    history while the trees they vouch for are untouched), and it is not what
    soundness rests on. Conditions 1–3 are statements about content: a span
    whose judgeable diff is byte-identical on both sides reviewed *this* change,
    whichever branch or worktree it was taken on. Lineage is used only as one
    of the cost prune's admissions (``branch_commits``, below), never as a
    condition.

    **A pruned candidate is skipped, not a failed check.** A store outlives
    its objects: a dirty-tree review's snapshot and a rebased branch's trees
    are garbage-collected while the facts naming them stay. A tree git no
    longer holds cannot be shown byte-identical, so it denies like any other
    mismatch, but the check over the trees git does hold still ran. Reporting
    it as "could not run" would let one old snapshot, which could never have
    granted, take over the explanation of the denial.

    Returns::

        {"status": "match", "prior_fact_id", "prior_reviews", "prior_base",
         "prior_head", "files": [...], "surplus_files": [...],
         "advance_files": [...] | None}
      | {"status": "unavailable", "reason": str, "unresolved_trees": [...]}
      | None                                    # no transferable prior span

    ``unresolved_trees`` (#1002) names the tree objects a diff that could not
    be computed was asked about — the missing input — so the remedy can say
    what would make the check runnable rather than only that it was not. Both
    endpoints of a failed diff are listed, since git's failure does not say
    which side it lacked.

    ``surplus_files`` is condition 1's surplus, ``[]`` when the two spans
    changed the same files; a grant message must not say the advance touched
    "none" of the branch's files when it is not empty.

    ``branch_commits`` is the branch's own commits (``rev-list
    <merge-base>..<tip>``), or ``None`` when the caller could not read them,
    which only narrows the prune.

    ``advance_files`` is ``None`` — not ``[]`` — when the advance's own diff
    could not be read. It is message detail only, so an unreadable one does not
    deny a transfer the three conditions already granted; but a caller rendering
    it as "the advance touched 0 files" would be asserting something nothing
    checked, which is why the two are distinguishable.

    ``unavailable`` is kept distinct from ``None`` for the reason
    :func:`diagnose_fix_churn` states: a degraded check that says nothing is
    indistinguishable from one that found nothing. Never raises; every git or
    object failure denies the transfer rather than granting it (authority fails
    closed).
    """
    from . import coverage_algebra, evidence  # noqa: PLC0415 -- lazy: matches diagnose_fix_churn's import posture; avoids an import cycle at module load

    if not head_tree or not base_tree or not isinstance(facts, list):
        return {"status": "unavailable", "reason": "missing span endpoints"}

    branch_diff = diff_fn(base_tree, head_tree)
    if branch_diff is None:
        return {
            "status": "unavailable",
            "reason": "branch diff unresolvable",
            "unresolved_trees": [base_tree, head_tree],
        }
    required = set(coverage_algebra.judgeable_files(branch_diff))
    if not required:
        # Nothing judgeable differs across the required span — that composes as
        # a free edge, so whatever brought the caller here, it is not this.
        return None
    paths = sorted(required)

    # Endpoints, not whole facts: the span a branch already had covered is
    # routinely composed rather than carried by one fact — a cumulative
    # (merge-base → tip) followed by a verify-resolutions pass (tip → fixed tip)
    # leaves the covered span running from the FIRST fact's base to the LAST
    # one's head, a pair no single fact holds. Newest-appended first, so the
    # branch's most recent state is tried before older ones.
    #
    # The prune is a COST bound, not one of the conditions — it can only deny a
    # transfer the three conditions would have granted, never grant one they
    # would not: every fact it admits still meets all of them below. It is the
    # store, not the branch, that makes it necessary: every worktree of the
    # clone appends to the same file, and each surviving endpoint costs a tree
    # comparison below — one line of a single batched git call since #937, so
    # no subprocess, but git's tree walks still grow with it.
    #
    # A fact is admitted three ways. Its files inside the branch's diff: a
    # narrower step of a composed span. Its files AROUND the branch's diff: one
    # wide review whose surplus condition 1 judges (a stacked branch, whose
    # rebase leaves no lineage to find it by). Or its anchor on the branch's own
    # commits, whatever its files: a base merge inside an interval gives the
    # interval base files AND can leave out branch files a fix did not touch,
    # so neither set test reaches it, and the branch's length bounds that
    # admission where the store's does not.
    #
    # It is close to necessary and deliberately not exactly so. A fact on the
    # path from b' to h' spans a sub-interval, so its ``files_changed`` sits
    # inside the path's CUMULATIVE changed set — which is a superset of the
    # span's NET diff whenever the branch touched a file and then put it back.
    # After such a revert, a fact off this branch's commits that carries an
    # endpoint is pruned and a sound transfer is silently missed. Accepted
    # rather than widened: the failure is a denial (the operator gets today's
    # remedy, not a wrong pass), and dropping the prune would put the git work
    # back in proportion to a store that grows forever.
    prior_bases: list[str] = []
    prior_heads: list[str] = []
    for fact in reversed(facts):
        if fact.get("kind") != "review":
            continue
        body = fact.get("body") or {}
        prior_base, prior_head = body.get("base_tree"), body.get("head_tree")
        changed = body.get("files_changed")
        if not prior_base or not prior_head or not isinstance(changed, list):
            continue
        changed_judgeable = set(coverage_algebra.judgeable_files(changed))
        on_branch = (
            branch_commits is not None
            and evidence.review_anchor(body) in branch_commits
        )
        if not (
            changed_judgeable <= required or required <= changed_judgeable or on_branch
        ):
            continue
        if prior_base not in prior_bases:
            prior_bases.append(prior_base)
        if prior_head not in prior_heads:
            prior_heads.append(prior_head)
    if not prior_bases or not prior_heads:
        return None
    pruned = evidence.missing_objects(project_dir, prior_bases + prior_heads)
    if pruned:
        prior_bases = [tree for tree in prior_bases if tree not in pruned]
        prior_heads = [tree for tree in prior_heads if tree not in pruned]
    # `None` from `missing_objects` means git could not answer the batch; the
    # comparisons below then meet any absent tree and degrade, which
    # is the right reading when nothing could tell absence from failure.

    # Condition 2: a candidate endpoint survives only when it agrees with the
    # required span's endpoint on EVERY file the branch changed. The question
    # is one pathspec-limited diff per (candidate, anchor) pair, and there is
    # nothing to memoize within a call — each candidate list is already
    # distinct and each is asked about ONE anchor (an earlier version cached on
    # (candidate, anchor) and could never hit). What grew was the SUBPROCESS
    # count, one per distinct endpoint in a store every worktree appends to
    # (#937: ~140 diffs, ~2.9 s of a warm Stop). So every pair, heads and bases
    # alike, goes to git in ONE `diff-tree --stdin` (`evidence.tree_diffs`):
    # the comparison stays git's own, modes included, and a pair it cannot
    # answer is re-asked the slow way and degrades exactly as before. Nothing
    # is persisted, so there is no memo key to get wrong.
    # A path set large enough to overflow git's argv makes the diff fail, which
    # reads as "could not be computed" and denies, the same direction as every
    # other failure here.
    degraded: "str | None" = None
    unresolved: list[str] = []

    def _unresolved(*trees: str) -> None:
        unresolved.extend(t for t in trees if t not in unresolved)

    asked = [
        (candidate, anchor)
        for candidates, anchor in ((prior_heads, head_tree), (prior_bases, base_tree))
        for candidate in candidates
        if candidate != anchor
    ]
    answers = evidence.tree_diffs(project_dir, asked, paths) if asked else {}

    def _survivors(candidates: list[str], anchor: str) -> list[str]:
        nonlocal degraded
        kept = []
        for candidate in candidates:
            if candidate == anchor:
                kept.append(candidate)
                continue
            differing = answers[(candidate, anchor)]
            if differing is None:
                degraded = degraded or "a candidate tree could not be diffed"
                _unresolved(candidate, anchor)
            elif not differing:
                kept.append(candidate)
        return kept

    surviving_heads = _survivors(prior_heads, head_tree)
    surviving_bases = _survivors(prior_bases, base_tree)

    for prior_head in surviving_heads:
        for prior_base in surviving_bases:
            if (prior_base, prior_head) == (base_tree, head_tree):
                continue  # the span that just failed to compose
            # Condition 1. The prior span changed at least the branch's files,
            # and anything MORE it changed must be the base's own bytes at its
            # head: a surplus file whose bytes differ from the current base is
            # work no longer in the required span (reverted, or changed again
            # upstream after the review), and a review of that is not a review
            # of this span.
            prior_diff = diff_fn(prior_base, prior_head)
            if prior_diff is None:
                degraded = degraded or "a candidate span could not be diffed"
                _unresolved(prior_base, prior_head)
                continue
            prior_judgeable = set(coverage_algebra.judgeable_files(prior_diff))
            if not required <= prior_judgeable:
                continue
            surplus = sorted(prior_judgeable - required)
            if surplus:
                differing = evidence.tree_diff(
                    project_dir, prior_head, base_tree, paths=surplus
                )
                if differing is None:
                    degraded = degraded or "a candidate's surplus files could not be diffed"
                    _unresolved(prior_head, base_tree)
                    continue
                if differing:
                    continue
            # ...and the prior span must itself be COVERED — which is where
            # "zero unresolved blocking findings on its path" comes from. A
            # blocked prior span transfers nothing: the blocker is still owed.
            prior_verdict = verdict_fn(facts, prior_base, prior_head)
            if prior_verdict.get("status") != "covered":
                continue
            reviews = [
                step for step in prior_verdict.get("path", [])
                if step.get("kind") == "review"
            ]
            advance = evidence.tree_diff(project_dir, prior_base, base_tree)
            return {
                "status": TRANSFER_MATCH,
                "prior_fact_id": reviews[-1].get("id") if reviews else None,
                "prior_reviews": len(reviews),
                # Every review the transferred coverage rests on, so a reader
                # that must inspect them (the PR payload) need not recompose.
                "prior_review_ids": [step.get("id") for step in reviews],
                "prior_base": prior_base,
                "prior_head": prior_head,
                "files": paths,
                "surplus_files": surplus,
                "advance_files": (
                    None
                    if advance is None
                    else sorted(coverage_algebra.judgeable_files(advance))
                ),
            }

    if not degraded:
        return None
    return {"status": "unavailable", "reason": degraded, "unresolved_trees": unresolved}


def count_branch_rounds(
    project_dir: Path, facts: "list[dict]", merge_base: str
) -> dict:
    """How many review rounds this branch has already bought, and what they cost.

    Everything the uncovered gate prints is a pure function of the current
    tree, so round five reads exactly like round one — measured on a consumer
    branch that ran six of them and reported that block #6 was
    indistinguishable from block #1. This is the discriminator that lets a
    repeat round *look* like one.

    It is derived from the branch's own facts, never a stored counter: the
    evidence store is shared by every worktree of the clone, so "how many
    reviews exist" is not "how many this branch bought". A round is this
    branch's when the commit it was taken against lies strictly after the
    merge-base on HEAD's lineage. ``head_commit`` is that commit for a review
    of committed state; a dirty-tree review records ``head_commit: null`` and
    is placed by ``dispatch_commit``, the commit HEAD sat at when the reviewer
    was dispatched — that round was spent on this branch's work just as surely,
    and dropping it would undercount exactly the mid-chunk reviews a long
    branch accumulates most of.

    **The count is a documented lower bound in one case**, and the asymmetry is
    deliberate: a dirty-tree review taken before the branch's first commit sits
    AT the merge-base, and ``merge_base..HEAD`` excludes it. Widening the span
    to include the merge-base commit would sweep in the *base branch's* own
    reviews, which is the error that tells a first-round builder they are on
    round four. Undercounting says "at least this many"; overcounting says
    something false in the direction that discredits the whole message.

    One ``git rev-list`` answers both lineage questions by set membership, so
    this adds a single subprocess however many facts the store holds — it runs
    on the interactive ``/prawduct:pr create`` path against a store holding
    every review the clone has ever recorded.

    Returns ``{"status": "counted", "rounds", "measured", "estimated",
    "reviews", "span_commits"}`` or ``{"status": "unavailable", "reason"}``.
    Never raises: this is advice, and advice fails soft. It is deliberately not
    silent, because a tally that vanishes when it breaks reads as "round one" to
    the builder it exists to warn (``core.md``: "'advice fails soft' is not
    'advice fails silent'").

    ``measured`` and ``estimated`` are the round's duration split by where it
    came from, each ``{"rounds", "seconds"}`` with ``seconds`` ``None`` when the
    population is empty. A round is MEASURED when its fact carries a dispatch
    clock (:func:`lib.review_dispatch.fact_interval_seconds` — the mark's stamp
    on the body, ending at the fact's own ``ts``), and ESTIMATED when it carries
    only ``duration_seconds``, which is the reviewing model's own recollection.
    Each round lands in at most one of the two — the clock where there is one,
    the estimate otherwise, neither when the fact has neither — so the two never
    pool and a round is never counted twice. Facts minted before the clock
    reached the fact body are estimate-only; that is what they are, not a gap.

    ``reviews`` is ``[{"id", "mode"}]`` for the attributed rounds, in store
    order, and it exists so a caller can ask a NARROWER question than "how many
    reviews" without re-walking the lineage: the round budget counts only *full*
    rounds, since a ``verify-resolutions`` pass is what clears a blocking
    finding and a ceiling that ate those would deadlock the gate it protects.
    The mode strings are handed over verbatim rather than parsed here — the
    token vocabulary belongs to ``critic_consolidate``, and a second parse of it
    living in the counter is how one vocabulary becomes two.

    ``span_commits`` is how many commits the span held, and it separates the two
    ways ``rounds`` reaches zero: a branch with commits that has bought no
    review yet, and a span with no commits at all — the permanent state of a
    trunk-based repo, where every push moves the base ref with HEAD. Those are
    the same number and opposite situations, and a caller that must bound by
    something other than lineage can only tell them apart from here, because
    this is where the span is walked. Reported rather than acted on: what to do
    with an empty span is the caller's policy, and attribution is this
    function's whole subject.
    """
    from . import evidence  # noqa: PLC0415 -- lazy: mirrors diagnose_fix_churn's import posture; avoids an import cycle at module load

    if not merge_base:
        return {"status": "unavailable", "reason": "no merge-base to count from"}
    if not isinstance(facts, list):
        return {"status": "unavailable", "reason": "the evidence store did not read"}
    commits, err = evidence.branch_lineage(project_dir, merge_base)
    if commits is None:
        return {
            "status": "unavailable",
            "reason": f"this branch's commits are unresolvable ({err[:80]})",
        }
    on_branch = set(commits)

    from .review_dispatch import fact_interval_seconds  # noqa: PLC0415 -- lazy, as this function's other import is

    rounds = 0
    measured: list[float] = []
    estimated: list[float] = []
    reviews: list[dict] = []
    for fact in facts:
        if fact.get("kind") != "review":
            continue
        body = fact.get("body") or {}
        commit = evidence.review_anchor(body)
        if commit is None or commit not in on_branch:
            continue
        rounds += 1
        reviews.append({"id": fact.get("id"), "mode": body.get("mode")})
        clocked = fact_interval_seconds(fact)
        if clocked is not None:
            measured.append(clocked)
            continue
        seconds = body.get("duration_seconds")
        if isinstance(seconds, (int, float)) and not isinstance(seconds, bool):
            estimated.append(float(seconds))
    return {
        "status": "counted",
        "rounds": rounds,
        "measured": _duration_population(measured),
        "estimated": _duration_population(estimated),
        "reviews": reviews,
        "span_commits": len(on_branch),
    }


def _duration_population(values: "list[float]") -> dict:
    """One population of round durations: how many rounds, and their total.

    ``seconds`` is ``None`` for an empty population — never ``0``, which would
    read as rounds that cost nothing.
    """
    return {
        "rounds": len(values),
        "seconds": round(sum(values), 1) if values else None,
    }


def format_branch_rounds(tally: "dict | None") -> str:
    """The uncovered gate's one sentence about *which* round this is.

    One function owns the whole sentence and decides which of the three
    readings leads, so no call site can assemble a variant of its own
    (``core.md``: advice with an exception stapled on still leads with the
    advice). The figure is computed from the branch's own rounds at call time
    and never written down — a duration copied into prose drifts, and
    correcting it costs the review round this message exists to save.

    **It asks for a reason rather than discouraging the round**, and it names
    what a good reason looks like. A repeat round is sometimes exactly right —
    CRT-3W6P's counter-example is a round that looked like waste and was not,
    because a merge had brought thousands of unreviewed lines into files the
    branch already touched. A bare "you have spent four already" would suppress
    that round, so the sentence descends to the two cases: a merge or genuinely
    new work answers it, one more fix commit does not. A reader agrees with a
    general prompt and spends the round anyway.
    """
    if not tally or tally.get("status") != "counted":
        reason = (tally or {}).get("reason", "unknown")
        return (
            f"NOTE: which round this is could not be derived ({reason}) — read the "
            f"round count as unknown, not as one."
        )
    n = tally["rounds"]
    # Bounded by the PROPERTY that makes the count meaningless, not by the repo
    # shape that usually produces it: a span with no commits cannot attribute a
    # round to anything, so `rounds == 0` here is the absence of a measurement
    # and not a measurement of absence. Told otherwise, a trunk-based builder
    # reads "your first round" on round twenty — every push restores this state,
    # so the sentence is wrong for them permanently rather than occasionally.
    # This is the same defect as the round budget's, at the other consumer of
    # the same signal, which is why it is keyed on `span_commits` in both.
    if not n and not tally.get("span_commits"):
        return (
            "NOTE: this branch's span holds no commits — the base ref IS HEAD, "
            "which is where every push leaves a trunk-based repo — so lineage "
            "cannot attribute a round here at all. Read the round count as "
            "UNAVAILABLE on this shape, never as this being your first."
        )
    if not n:
        return (
            "NOTE: no review round has been recorded against this branch since the "
            "merge-base, so this gap is unreviewed work rather than a repeat — the "
            "next round is this branch's first."
        )
    spent = _format_branch_spend(tally, n)
    plural = "" if n == 1 else "s"
    return (
        f"NOTE: this branch has already recorded {n} review round{plural} since the "
        f"merge-base{spent} — so the next one is round {n + 1}, not its first. The "
        f"gate is still uncovered after {'it' if n == 1 else 'them'}: name what "
        f"round {n + 1} will do differently before you spend it — a merge or "
        f"genuinely new work is a good answer, 'one more fix commit' is not."
    )


def branch_rounds_clause(tally: "dict | None") -> str:
    """The round count as a clause on ``next_action`` — the line the builder
    reads when deciding whether to fix and buy another round, which is before
    the coverage gate's :func:`format_branch_rounds` would reach them.

    Reads the same :func:`count_branch_rounds` answer. ``""`` below two rounds,
    because round 1 → 2 is the ordinary verify of a first review and a note on
    every consolidation trains its reader to skip it; and ``""`` on an empty
    span, where the count is absent by property (see
    :func:`format_branch_rounds`). An unavailable tally says so — advice fails
    soft, not silent. Leading space included: the caller appends it.
    """
    if not tally or tally.get("status") != "counted":
        return f" Round count unavailable ({(tally or {}).get('reason', 'unknown')})."
    n = tally.get("rounds") or 0
    if n < 2 or not tally.get("span_commits"):
        return ""
    return (
        f" This branch has recorded {n} review rounds since the merge-base"
        f"{_format_branch_spend(tally, n)}; name what round {n + 1} will do "
        f"differently before you spend it."
    )


def _format_branch_spend(tally: dict, n: int) -> str:
    """The ``, costing … so far (…)`` clause of :func:`format_branch_rounds`
    and :func:`branch_rounds_clause`, or ``""`` when no attributed round recorded a duration of either kind.

    **Clocked time leads, and an estimate is always named as one.** A round's
    duration is either read from the dispatch clock or recollected by the
    reviewing model, and the recollection runs high, worst on short reviews
    (``documentation/consumer-build-metrics.md`` hazard 2). The repo-wide price
    sentence beside this one already says which it is, so an unlabelled figure
    here would put a clock reading and an estimate side by side in one gate
    message, looking like one number that disagrees with itself. The two are
    never summed: the clause states each with the rounds it covers.
    """
    measured = tally.get("measured") or {}
    estimated = tally.get("estimated") or {}
    clocked_n = measured.get("rounds") or 0
    estimated_n = estimated.get("rounds") or 0
    if not clocked_n and not estimated_n:
        return ""

    from . import telemetry  # noqa: PLC0415 — lazy keeps this module's import DAG light

    # Rendered through the shared formatter, which owns the sub-minute guard:
    # this function had that guard and the price sentence did not, which is how
    # the surface that literally states the price could say "about 0 min".
    clocked = telemetry.format_minutes(measured.get("seconds") or 0.0)
    guessed = telemetry.format_minutes(estimated.get("seconds") or 0.0)
    if clocked_n and estimated_n:
        cost = (
            f"{clocked} so far on the dispatch clock over {clocked_n} round"
            f"{'' if clocked_n == 1 else 's'}, and {guessed} more by the reviewers' "
            f"own estimates over {estimated_n}"
        )
    elif clocked_n:
        cost = f"{clocked} so far on the dispatch clock"
    else:
        cost = (
            f"{guessed} so far by the reviewers' own estimates, not a clock "
            f"reading"
        )
    # Only when some round went untimed: "1 of 1 timed" is noise, and a reader
    # who has to parse it stops reading the sentence that matters.
    timed = clocked_n + estimated_n
    partial = "" if timed >= n else f", {timed} of {n} timed"
    # Named as THIS BRANCH's spend because the other number a builder meets in
    # the same session — `telemetry.format_round_price` — is a repo-wide median.
    return (
        f", costing {cost} "
        f"(this branch's own rounds{partial}, not a repo-wide median)"
    )


#: How many paths each cause names before eliding the rest with a count.
_CAUSE_PATHS_SHOWN = 3


def _uncommitted_paths(
    project_dir: Path,
) -> "tuple[list[str], list[str], list[str]] | str":
    """``(uncommitted, untracked, index_deleted)`` — every path the working
    tree holds against HEAD, tracked edits and untracked files alike; the
    untracked subset on its own; and the paths the index has deleted; or the
    failure reason as a string.

    Untracked files count because both evidence readers capture them: the
    Stop gate's target tree holds them, and a suite run records the tree it
    met with them in it. The two subsets are kept apart because ``git stash
    push -- <path>`` refuses both: a path git does not track without
    ``--include-untracked``, and a path the index has deleted (``git rm``, the
    old name of a ``git mv``) under any flag — so a remedy naming one of those
    has to set the whole tree aside instead.

    ``--no-renames``: porcelain ``diff`` honours ``diff.renames`` (on by
    default), which would list a staged ``git mv a.py b.py`` as ``b.py`` alone,
    and a remedy built from that list would leave the staged deletion of
    ``a.py`` behind, so the tree would still not meet HEAD."""
    from . import evidence  # noqa: PLC0415 -- lazy, as this module's other evidence imports are

    rc, out, err = evidence.run_git(
        project_dir, "diff", "--name-only", "--no-renames", "-z", "HEAD",
        strip=False,
    )
    if rc != 0:
        return f"uncommitted paths unreadable ({err.strip()[:80]})"
    tracked = [p for p in out.split("\0") if p]
    rc, out, err = evidence.run_git(
        project_dir, "ls-files", "--others", "--exclude-standard", "-z",
        strip=False,
    )
    if rc != 0:
        return f"untracked paths unreadable ({err.strip()[:80]})"
    untracked = [p for p in out.split("\0") if p and p not in tracked]
    rc, out, err = evidence.run_git(
        project_dir, "diff", "--cached", "--name-only", "--no-renames",
        "--diff-filter=D", "-z", "HEAD",
        strip=False,
    )
    if rc != 0:
        return f"index deletions unreadable ({err.strip()[:80]})"
    index_deleted = [p for p in out.split("\0") if p]
    return tracked + untracked, untracked, index_deleted


def explain_uncovered(
    project_dir: Path,
    facts: "list[dict] | None",
    base_tree: str,
    head_tree: str,
    merge_base: str,
    diff_fn,
    *,
    target: str = "head",
    tally: "dict | None" = None,
) -> dict:
    """Why the branch's span is uncovered — the explanation both review gates
    render as one ``CAUSE:`` line (:func:`format_uncovered_cause`).

    An ``uncovered`` verdict is one word for several states with different
    remedies: the base advanced since the branch's last review, the branch's
    own committed head changed since it, an uncommitted file defeats the
    suite match the base-advance transfer needs, or the branch was never
    reviewed. This names which hold. It is advice about a verdict already
    reached and never an input to one.

    ``base_tree`` is the merge-base tree, ``head_tree`` is ``HEAD^{tree}`` —
    the committed head for both gates, so committed change and uncommitted
    change are reported apart. ``target`` is the tree the calling gate
    composes to and decides which uncommitted paths matter: ``"working"``
    (the Stop gate, whose span holds them) keeps the judgeable ones;
    ``"head"`` (the PR gate, which never reads them) keeps the suite-coupled
    ones, because those are what make a suite run in this tree fail to meet
    HEAD.

    ``tally`` is :func:`count_branch_rounds`' result when the caller already
    holds it, so the lineage walk is paid once per gate call; it is computed
    here otherwise. The newest attributed round is the branch's last review.

    Returns::

        {"status": "explained" | "no-branch-review" | "unavailable",
         "reason": str,                    # non-empty only when unavailable
         "last_review": fact_id | None,
         "base_moved": bool,
         "head_changed": [judgeable files],
         "uncommitted": [paths], "untracked": [paths],
         "index_deleted": [paths],      # subsets of uncommitted
         "merge_base": str}             # absent when unavailable

    **``base_moved`` asks lineage, not trees.** The review's anchor commit
    either contains today's merge-base or it does not; when it does not, the
    base advanced into the branch after the review. Comparing the review's
    ``base_tree`` to the merge-base tree would call every chunk review — whose
    base is a mid-branch tree — a base advance.

    **``head_changed`` excludes what the advance brought in.** After a base
    merge, HEAD differs from the reviewed head by the advance's own files too;
    those are not the branch's change, so when the base moved the list is
    narrowed to files the current branch diff holds.

    Never raises: advice fails soft, and degrades to ``unavailable`` with a
    reason rather than to silence — a missing line reads as "no cause", which
    is the one thing it must not say.
    """
    try:
        return _explain_uncovered(
            project_dir, facts, base_tree, head_tree, merge_base, diff_fn,
            target=target, tally=tally,
        )
    except Exception as exc:  # prawduct:allow prawduct/broad-except -- advice must never crash the gate that renders it
        return _unexplained(f"explanation crashed: {exc!r}")


def _unexplained(reason: str) -> dict:
    return {
        "status": "unavailable",
        "reason": reason,
        "last_review": None,
        "base_moved": False,
        "head_changed": [],
        "uncommitted": [],
        "untracked": [],
        "index_deleted": [],
    }


def _explain_uncovered(
    project_dir, facts, base_tree, head_tree, merge_base, diff_fn, *, target, tally
) -> dict:
    from . import coverage_algebra, evidence, gitstate  # noqa: PLC0415 -- lazy, as this module's other evidence imports are

    if not isinstance(facts, list):
        return _unexplained("the evidence store did not read")
    if not base_tree or not head_tree:
        return _unexplained("the span's endpoints are unresolved")
    if tally is None:
        tally = count_branch_rounds(project_dir, facts, merge_base)
    if not tally or tally.get("status") != "counted":
        return _unexplained((tally or {}).get("reason", "branch rounds uncounted"))

    dirty = _uncommitted_paths(project_dir)
    if isinstance(dirty, str):
        return _unexplained(dirty)
    changed, untracked, index_deleted = dirty
    if target == "working":
        uncommitted = coverage_algebra.judgeable_files(changed)
    else:
        declared = suite_declarations(project_dir, "HEAD")
        uncommitted = coverage_algebra.suite_coupled_files(
            changed, declared.coupled, declared.static
        )
    explained = {
        "status": "no-branch-review",
        "reason": "",
        "last_review": None,
        "base_moved": False,
        "head_changed": [],
        "uncommitted": uncommitted,
        "untracked": [p for p in untracked if p in uncommitted],
        "index_deleted": [p for p in index_deleted if p in uncommitted],
        "merge_base": merge_base,
    }

    reviews = tally.get("reviews") or []
    if not reviews:
        return explained
    last_id = reviews[-1].get("id")
    fact = next(
        (f for f in reversed(facts) if f.get("kind") == "review" and f.get("id") == last_id),
        None,
    )
    body = (fact or {}).get("body") or {}
    anchor = evidence.review_anchor(body)
    reviewed_head = body.get("head_tree")
    if not gitstate.is_object_id(anchor) or not gitstate.is_object_id(reviewed_head):
        return _unexplained(f"review {last_id} carries no readable anchor")
    if not gitstate.is_object_id(merge_base):
        return _unexplained("no merge-base to compare the review against")

    rc, _out, err = evidence.run_git(
        project_dir, "merge-base", "--is-ancestor", merge_base, anchor
    )
    if rc not in (0, 1):
        return _unexplained(f"review {last_id}'s lineage unreadable ({err.strip()[:80]})")
    base_moved = rc == 1

    head_changed: list[str] = []
    if reviewed_head != head_tree:
        since = diff_fn(reviewed_head, head_tree)
        if since is None:
            return _unexplained(f"diff since review {last_id} unreadable")
        head_changed = coverage_algebra.judgeable_files(since)
        if base_moved and head_changed:
            branch = diff_fn(base_tree, head_tree)
            if branch is None:
                return _unexplained("the branch's own diff is unreadable")
            own = set(branch)
            head_changed = [p for p in head_changed if p in own]

    merged_inside = None
    if not base_moved and len(reviews) > 1:
        merged_inside = _base_merge_inside(project_dir, facts, reviews, merge_base)
        if isinstance(merged_inside, str):
            return _unexplained(merged_inside)

    explained.update(
        {
            "status": "explained",
            "last_review": last_id,
            "base_moved": base_moved,
            "head_changed": sorted(head_changed),
            "base_merged_inside": merged_inside,
        }
    )
    return explained


def _base_merge_inside(
    project_dir: Path, facts: "list[dict]", reviews: "list[dict]", merge_base: str
) -> "dict | str | None":
    """The base merge that sits INSIDE the branch's reviewed intervals: an
    earlier review stands before the merge-base, a later one after it, and no
    review of the branch starts at the merge-base, so nothing composes from it
    and only the base-advance transfer could have carried the coverage across.
    ``None`` when that does not hold (a review dispatched from the new
    merge-base leaves the gap elsewhere); a reason string when git could not
    say.

    ``reviews`` is :func:`count_branch_rounds`'s, in store order. The merge is
    the last of the merge-base's descendants in topo order: the commit that
    brought the merge-base in.
    """
    from . import evidence  # noqa: PLC0415 -- lazy, as this module's other evidence imports are

    descent, err = evidence.branch_lineage(project_dir, merge_base, ancestry_path=True)
    if descent is None:
        return f"the merge-base's descendants unreadable ({err[:80]})"
    rc, mb_tree, err = evidence.run_git(project_dir, "rev-parse", f"{merge_base}^{{tree}}")
    if rc != 0 or not mb_tree:
        return f"the merge-base's tree unreadable ({err.strip()[:80]})"
    bodies = {
        f.get("id"): f.get("body") or {}
        for f in facts
        if f.get("kind") == "review"
    }
    ours = [(r.get("id"), bodies.get(r.get("id")) or {}) for r in reviews]
    if any(body.get("base_tree") == mb_tree for _rid, body in ours):
        return None
    after_base = set(descent)
    before = None
    for rid, body in ours:
        if evidence.review_anchor(body) in after_base:
            if before is not None and descent:
                return {"merge": descent[-1], "before": before, "inside": rid}
        else:
            before = rid
    return None


def _shown(paths: "list[str]") -> str:
    head = ", ".join(paths[:_CAUSE_PATHS_SHOWN])
    if len(paths) > _CAUSE_PATHS_SHOWN:
        head += f" (+{len(paths) - _CAUSE_PATHS_SHOWN} more)"
    return head


def format_uncovered_cause(explained: "dict | None", *, gate: str) -> str:
    """The one ``CAUSE:`` line both review gates print directly after their
    uncovered line. ``gate`` is ``"pr"`` or ``"stop"``; it changes only what
    the uncommitted cause says, because the two gates read those paths
    differently — the PR gate composes to HEAD and ignores them, the Stop
    gate composes to the working tree and judges them.

    Causes in a fixed order, each that holds, up to three paths each: the
    committed head changed since the last review; the base advanced since it,
    or inside the reviewed intervals (a merge between two of the branch's
    reviews); paths are uncommitted; no review on this branch. When none holds — the
    newest review stands at this HEAD, the base unmoved, nothing uncommitted —
    the line says the gap is earlier on the branch rather than saying nothing.
    """
    explained = explained or {}
    status = explained.get("status")
    if status not in ("explained", "no-branch-review"):
        return f"CAUSE: unavailable ({explained.get('reason') or 'no explanation'})."
    review = explained.get("last_review")
    head_changed = explained.get("head_changed") or []
    uncommitted = explained.get("uncommitted") or []
    causes: list[str] = []
    if status == "explained" and head_changed:
        causes.append(f"committed head changed since review {review}: {_shown(head_changed)}")
    if status == "explained" and explained.get("base_moved"):
        moved = f"base advanced since review {review}"
        if head_changed:
            moved += " — the branch's own diff also changed, so the transfer cannot apply"
        causes.append(moved)
    merged_inside = explained.get("base_merged_inside") if status == "explained" else None
    if merged_inside:
        causes.append(
            f"the base advanced inside review {merged_inside['inside']}'s interval: "
            f"merge {merged_inside['merge'][:12]} brought the merge-base in after "
            f"review {merged_inside['before']}, so no review starts at the "
            "merge-base, and the base-advance transfer did not carry the earlier "
            "coverage across the merge"
        )
    if uncommitted:
        if gate == "stop":
            causes.append(f"uncommitted: {_shown(uncommitted)} (in this gate's span)")
        else:
            causes.append(
                f"uncommitted: {_shown(uncommitted)} (not part of the PR candidate, "
                "and the gate ignores them — but a suite run in this tree vouches "
                "for the working tree, not HEAD)"
            )
    if status == "no-branch-review":
        merge_base = explained.get("merge_base") or ""
        causes.append(
            f"no review on this branch since {merge_base[:12] or 'the merge-base'}"
        )
    if not causes:
        return (
            f"CAUSE: review {review} stands at this HEAD with the base unmoved and "
            "nothing uncommitted, so the gap is earlier on the branch — an interval "
            "before that review that no review spans, or a review whose scope missed "
            "a file its interval changed."
        )
    return "CAUSE: " + "; ".join(causes) + "."


def resolve_merge_base_tree(project_dir: Path) -> dict:
    """Resolve base branch → merge-base commit → that commit's tree SHA —
    the shared prelude of every gate/dispatch that anchors an interval at
    the PR span. One implementation (kernel-v3 ch.06 review dedup):
    ``gates.check_cumulative_critic``, ``gates._merge_base_verdict``, and
    ``critic_consolidate.begin_review`` each carried a divergent copy — the
    same drift class the judgeability-predicate consolidation killed.

    Returns ``{"status": "ok", "base_branch", "merge_base", "tree",
    "moving"}`` or ``{"status": "error", "step": "resolve-base" | "merge-base"
    | "rev-parse", "reason"}``. ``reason`` carries the full detail; callers
    map ``step`` onto their own error posture (loud stderr with a per-step
    remedy, silent degradation, or an error dict). ``moving`` is True when the
    base fell through to :data:`MOVING_FALLBACK_BASE`: the merge-base is then
    HEAD's parent, which a caller asking "what did the tree look like before
    this work" must not take as the answer (the inherited-baseline waiver).
    """
    from . import evidence  # noqa: PLC0415 -- lazy: mirrors the gates/consolidate import posture; avoids import-cycle risk at module load

    base_branch, base_reason = _resolve_base_branch(project_dir)
    if base_branch is None:
        return {"status": "error", "step": "resolve-base", "reason": base_reason}
    rc, merge_base, err = evidence.run_git(
        project_dir, "merge-base", base_branch, "HEAD"
    )
    if rc != 0 or not merge_base:
        return {
            "status": "error",
            "step": "merge-base",
            "reason": f"merge-base {base_branch}..HEAD failed ({err})",
        }
    rc, tree, err = evidence.run_git(
        project_dir, "rev-parse", f"{merge_base}^{{tree}}"
    )
    if rc != 0 or not tree:
        return {
            "status": "error",
            "step": "rev-parse",
            "reason": f"cannot resolve {merge_base[:12]}^{{tree}} ({err})",
        }
    return {
        "status": "ok",
        "base_branch": base_branch,
        "merge_base": merge_base,
        "tree": tree,
        "moving": base_branch == MOVING_FALLBACK_BASE,
    }


#: Which bound produced a branch review set (:func:`branch_review_ids`). The
#: store is clone-wide, so the set always needs one; lineage is the primary and
#: the worktree is what answers where an empty span leaves lineage with nothing
#: to say. Named constants because they are written into a durable
#: guard-refusal fact that a retirement query reads back.
BOUND_LINEAGE = "lineage"
BOUND_WORKTREE = "worktree"


def branch_review_ids(
    project_dir: Path,
    facts: "list[dict]",
    *,
    scope: "str | None" = None,
    resolved: "dict | None" = None,
    tally: "dict | None" = None,
) -> dict:
    """THE answer to "which reviews are this branch's" — the set, where
    ``critic_consolidate.select_branch_review`` answers "which ONE is its newest".

    Every reader that composes over a branch's reviews rather than over one of
    them asks this: the round budget (with its ``scope``), the disposition
    census with no selector and the session handoff. One owner, so the census
    and the budget refusal cannot disagree about which reviews are "this
    branch's". Which of those reviews' blockers are still OPEN is a different
    question with a different owner — the gate's composition
    (:func:`open_blockers`) — because a blocker a clean spanning review routed
    around is in this set and gates nothing.

    **Lineage first.** The review facts :func:`count_branch_rounds` attributes
    to ``merge_base..HEAD`` — including its documented lower bound (a dirty-tree
    review taken before the branch's first commit sits AT the merge base and is
    not counted).

    **Where lineage cannot bound it, the WORKTREE does — and the worktree is
    not bound enough on its own.** When the span holds no commits — a
    trunk-based repo after every push, or a branch cut and not yet committed
    to — an intersection with lineage is empty whatever was reviewed, so the
    set is drawn from the review facts recorded from this worktree
    (``actor.worktree == str(project_dir)``): the store sits in the clone's git
    common dir and every worktree writes into it, and lineage was the thing
    separating them. An ingested fact carries the writer's basename only, so it
    never matches an absolute path here. The swap is keyed on the span rather
    than on an empty result, so a branch that HAS commits and has simply bought
    no review yet still answers by lineage.

    But "every review this worktree ever recorded" is every scope, every
    branch it was ever on and all of time — over a thousand facts in a
    long-lived checkout, two dozen of them with blockers nobody owes any more
    — so the worktree's facts are narrowed again, by the one bound that names
    THIS body of work:

    - **``scope`` given** (the round budget): the scope's facts. The budget's
      declared unit is the scope, which may span several pushes on trunk, so
      its rounds are counted whatever tree they stood at.
    - **no scope** (the census, the handoff, and the round budget of a dispatch
      that resolved none, which narrows the answer further): the reviews linked to HEAD's tree
      (``coverage_algebra.reviews_linked_from`` — the review-link rule read
      forward). With an empty span HEAD's tree IS the merge-base tree, the
      tree every review of the work now in flight started from; a review of
      earlier, already-integrated work stands on a chain that never reaches it.

    On the lineage bound ``scope`` narrows the same way, so the budget's
    ``review_ids`` are exactly this function's answer under either bound.

    ``resolved`` (:func:`resolve_merge_base_tree`'s answer) and ``tally``
    (:func:`count_branch_rounds`' over the same ``facts``) are the caller's
    when it already holds them, so one consolidation walks the lineage once.

    Returns ``{"status": "ok", "review_ids", "bound"}`` with ids in store order
    and ``bound`` one of :data:`BOUND_LINEAGE` / :data:`BOUND_WORKTREE`, or
    ``{"status": "unavailable", "reason"}`` — no merge base, an unreadable
    branch span, or a store that did not read. Never raises; each caller picks
    its own degraded posture, and none of them may read "unavailable" as
    "empty".
    """
    if not isinstance(facts, list):
        return {"status": "unavailable", "reason": "the evidence store did not read"}
    if resolved is None:
        resolved = resolve_merge_base_tree(project_dir)
    if resolved.get("status") != "ok":
        return {"status": "unavailable", "reason": resolved.get("reason", "unknown")}
    if tally is None:
        tally = count_branch_rounds(project_dir, facts, resolved["merge_base"])
    if tally.get("status") != "counted":
        return {"status": "unavailable", "reason": tally.get("reason", "unknown")}

    def _in_scope(fact: dict) -> bool:
        return scope is None or (fact.get("body") or {}).get("scope") == scope

    if tally.get("span_commits"):
        on_lineage = {r.get("id") for r in tally.get("reviews") or [] if r.get("id")}
        return {
            "status": "ok",
            "review_ids": [
                f.get("id") for f in facts
                if f.get("kind") == "review" and f.get("id") in on_lineage and _in_scope(f)
            ],
            "bound": BOUND_LINEAGE,
        }
    here = _reviews_recorded_in_this_worktree(facts, project_dir)
    if scope is not None:
        bounded = [f for f in here if _in_scope(f)]
    else:
        from . import coverage_algebra  # noqa: PLC0415 -- lazy, as this module's other algebra imports are

        bounded = coverage_algebra.reviews_linked_from(here, resolved.get("tree"))
    return {
        "status": "ok",
        "review_ids": [f.get("id") for f in bounded],
        "bound": BOUND_WORKTREE,
    }


def _reviews_recorded_in_this_worktree(
    facts: "list[dict]", project_dir: Path
) -> "list[dict]":
    """The review facts recorded from THIS worktree (``actor.worktree ==
    str(project_dir)``), in store order — the pool :func:`branch_review_ids`'
    second bound narrows. ``actor.worktree`` is written by
    ``evidence.append_fact`` on every fact the plugin has ever appended, so no
    fact is invisible to this for want of the field; an ingested fact carries
    the writer's basename only and never matches an absolute path."""
    here = str(project_dir)
    return [
        f
        for f in facts
        if f.get("kind") == "review"
        and f.get("id")
        and (f.get("actor") or {}).get("worktree") == here
    ]


def open_blockers(
    project_dir: Path,
    facts: "list[dict]",
    target_tree: "str | None",
    *,
    resolved: "dict | None" = None,
    read: "dict | None" = None,
) -> dict:
    """THE answer to "which blocking findings are still open on this branch at
    ``target_tree``" — the gate's own: the unresolved blockers
    ``coverage_algebra.coverage_verdict`` counts composing merge-base tree →
    ``target_tree``, read through ``coverage_algebra.blockers_counted``.

    **Why not "no resolution fact".** That is half of the gate's predicate. The
    other half is the path: a blocker recorded at a tree no composed path
    stands on gates nothing, and a clean spanning ``cumulative`` makes exactly
    that true of every earlier round it routed around. A surface counting
    resolution facts alone then disagrees with the gate that just passed — it
    names the blocker in a verify roll-call, counts it as actionable so
    ``no-review-needed`` cannot answer, writes NOT DONE, and reports it open in
    the handoff. Every one of those surfaces asks this instead
    (``critic_consolidate.carried_blocking``'s callers, the disposition
    census's ``open_blocking``, ``gates.blocking_remedy_lines``' reachability).

    ``target_tree`` is the caller's: a verify pass asks at the tree it anchors
    on (its ``base_tree``), a census at the newest review in its set
    (:func:`branch_open_blockers`). The span starts where the gates' does
    (:func:`resolve_merge_base_tree`; pass ``resolved`` when held). Composition
    uses the gates' own diff and tree-key functions, memoized through
    ``verdict_cache`` when ``read`` — the :func:`evidence.read_facts` result
    ``facts`` came from, unfiltered — is given.

    No composition is paid when no review in ``facts`` holds an unresolved
    blocker: the gate's set is a subset of those, so the answer is ``[]``.

    Returns ``{"status": "ok", "blockers": [entry, …]}`` (entries as
    ``coverage_verdict`` lists them: ``review_id``, ``fid``, ``title``,
    ``superseded``, …) or ``{"status": "unavailable", "reason"}`` — no merge
    base, no target, or no path composes to it. Never raises; "unavailable" is
    never "none open".
    """
    from . import coverage_algebra  # noqa: PLC0415 -- lazy, as this module's other algebra imports are

    if not isinstance(facts, list):
        return {"status": "unavailable", "reason": "the evidence store did not read"}
    resolution = coverage_algebra.resolution_index(facts)
    if not any(
        coverage_algebra.unresolved_blocking(f, resolution)
        for f in facts
        if f.get("kind") == "review"
    ):
        return {"status": "ok", "blockers": []}
    if not isinstance(target_tree, str) or not target_tree:
        return {"status": "unavailable", "reason": "no tree to compose to"}
    if resolved is None:
        resolved = resolve_merge_base_tree(project_dir)
    if resolved.get("status") != "ok":
        return {"status": "unavailable", "reason": resolved.get("reason", "unknown")}
    # Lazy and one-way: gates imports this module at load, and these are the
    # very diff/key functions (and memo) the gate composes with, so the two
    # cannot differ on an edge.
    from . import gates, verdict_cache  # noqa: PLC0415

    diff_fn = gates._cached_diff_fn(project_dir)
    key_fn = gates._tree_key_fn(project_dir)
    try:
        if read is not None and read.get("facts") is facts:
            cache = verdict_cache.VerdictCache.for_read(project_dir, read)
            try:
                verdict = cache.verdict(facts, resolved["tree"], target_tree, diff_fn, key_fn)
            finally:
                cache.flush()
        else:
            verdict = coverage_algebra.coverage_verdict(
                facts, resolved["tree"], target_tree, diff_fn, key_fn
            )
    except Exception as exc:  # prawduct:allow prawduct/broad-except -- advisory surfaces degrade on a failed composition; "unavailable" is never read as "none open"
        return {"status": "unavailable", "reason": f"{type(exc).__name__}: {str(exc)[:80]}"}
    counted = coverage_algebra.blockers_counted(verdict)
    if counted is None:
        return {
            "status": "unavailable",
            "reason": verdict.get("reason") or f"composition {verdict.get('status')}",
        }
    return {"status": "ok", "blockers": counted}


def newest_review_tree(facts: "list[dict]", review_ids: "list[str]") -> "str | None":
    """The ``head_tree`` of the newest of ``review_ids`` in store order — a set
    of the branch's reviews' latest reviewed position, and the tree a verify
    pass would anchor on (``critic_consolidate.select_branch_review`` picks the
    branch's newest). ``None`` for an empty set."""
    wanted = set(review_ids or ())
    newest = None
    for f in facts if isinstance(facts, list) else []:
        if f.get("kind") == "review" and f.get("id") in wanted:
            newest = f
    return None if newest is None else (newest.get("body") or {}).get("head_tree")


def branch_open_blockers(
    project_dir: Path,
    facts: "list[dict]",
    review_ids: "list[str]",
    *,
    resolved: "dict | None" = None,
    read: "dict | None" = None,
) -> dict:
    """Which of THESE reviews' blockers the gate still counts — for a census
    over the branch's set: :func:`open_blockers` composed to
    :func:`newest_review_tree`, narrowed to the set's reviews.

    Composition is skipped when no review in the set holds a blocker without a
    resolution fact: the gate's set is a subset of those, so the answer is
    ``[]`` — which keeps a clean branch's session briefing from paying a
    composition for blockers elsewhere in a clone-wide store. Same return shape
    as :func:`open_blockers`."""
    from . import coverage_algebra  # noqa: PLC0415 -- lazy, as this module's other algebra imports are

    if not isinstance(facts, list):
        return {"status": "unavailable", "reason": "the evidence store did not read"}
    wanted = set(review_ids or ())
    members = [f for f in facts if f.get("kind") == "review" and f.get("id") in wanted]
    resolution = coverage_algebra.resolution_index(facts)
    if not any(coverage_algebra.unresolved_blocking(f, resolution) for f in members):
        return {"status": "ok", "blockers": []}
    answer = open_blockers(
        project_dir, facts, newest_review_tree(facts, review_ids),
        resolved=resolved, read=read,
    )
    if answer.get("status") != "ok":
        return answer
    return {
        "status": "ok",
        "blockers": [b for b in answer["blockers"] if b.get("review_id") in wanted],
    }


@dataclass(frozen=True)
class SuiteDeclarations:
    """The repo's suite declarations in force for one judged tree.

    ``coupled`` widens what can change the suite's outcome and ``static``
    narrows it (``coverage_algebra.affects_test_outcome``). ``note`` is empty
    or says, in a clause, why ``static`` is narrower than the judged tree
    declares; ``pending`` holds the declared prefixes not in force, so a
    caller prints ``note`` only when a path it judged sits under one of them
    (:meth:`note_for`).
    """

    coupled: tuple[str, ...]
    static: tuple[str, ...]
    note: str = ""
    pending: tuple[str, ...] = ()

    def note_for(self, paths: "list[str]") -> str:
        """``note`` when it bears on ``paths``, else ``""``: a refused or
        unresolvable declaration always bears; a pending prefix only when one
        of ``paths`` is under it."""
        if not self.note:
            return ""
        if not self.pending or any(p.startswith(self.pending) for p in paths):
            return self.note
        return ""


@dataclass(frozen=True)
class IntegrationBase:
    """The merge-base with the integration branch and its ``project-state.yaml``
    text, resolved once per gate evaluation (:func:`integration_base`).
    ``merge_base`` is ``None`` with ``refusal`` saying why when no base can
    authorise a declaration."""

    merge_base: "str | None"
    state: "str | None"
    refusal: str = ""


def _state_in(project_dir: Path, rev: str) -> "str | None":
    from . import evidence  # noqa: PLC0415 — lazy, as this module's other evidence imports are

    rc, out, _err = evidence.run_git(project_dir, "show", f"{rev}:.prawduct/project-state.yaml")
    return out if rc == 0 else None


def integration_base(project_dir: Path, base_ref: "str | None" = None) -> IntegrationBase:
    """Where the integration branch and HEAD last met, for
    :func:`suite_declarations`. ``base_ref`` is the caller's already-resolved
    base, so a gate that diffed against one base judges declarations against
    the same one; ``None`` resolves it here.

    The ``HEAD~1`` fallback is refused: its merge-base is the branch's own
    previous commit, which would let a branch authorise its own declaration.
    """
    from . import evidence  # noqa: PLC0415

    if base_ref is None:
        base_ref, _note = _resolve_base_branch(project_dir)
    if not base_ref or base_ref == MOVING_FALLBACK_BASE:
        return IntegrationBase(
            None, None,
            "no integration branch resolves (set `base_branch:`), so no static declaration "
            "is in force",
        )
    rc, out, _err = evidence.run_git(project_dir, "merge-base", base_ref, "HEAD")
    if rc != 0 or not out:
        return IntegrationBase(
            None, None,
            f"no merge-base with {base_ref} resolves, so no static declaration is in force",
        )
    return IntegrationBase(out, _state_in(project_dir, out))


def suite_declarations(
    project_dir: Path, tree: str, *, base: "IntegrationBase | None" = None
) -> SuiteDeclarations:
    """The suite declarations in force when ``tree`` (a tree or a commit) is
    judged: the one owner of which ``project-state.yaml`` each comes from.

    - **Static content is what ``tree`` declares, within what the merge-base
      with the integration branch declares** (a prefix counts when a base
      prefix covers it, so a branch may narrow an inherited declaration but
      never widen it). A declaration lightens work only once it is on the
      integration branch, where the PR that added it paid the full path. A
      branch that adds or widens one gets nothing lighter from it, for its
      suite runs, its coverage floor or its own boundary review: a governance
      change cannot supply its own authority. Read from the working tree
      instead, an uncommitted edit would lighten a comparison between trees
      that never held it.
    - **Coupling is the union** of the working tree, ``tree`` and the merge-base,
      because widening can only cost a suite run.

    ``base`` is :func:`integration_base`'s answer when the caller already holds
    it (a loop over candidate runs resolves it once). Anything unreadable makes
    nothing static, which costs the full path and never a lighter one.

    **Residual, by the repo's own declaration:** the base comes from
    ``_resolve_base_branch``, which reads ``base_branch:`` from the working
    tree and a bound plan's ``base:``, both editable on the branch itself. One
    naming the checked-out branch makes it its own integration branch. That is
    also exactly what working on the integration branch itself looks like, and
    both keys are the owner's statement of which branch that is.
    """
    from .core import (  # noqa: PLC0415
        YAML_UNPARSEABLE,
        static_content_declaration,
        suite_coupled_prefixes_from_text,
    )

    judged = _state_in(project_dir, tree)
    if base is None:
        base = integration_base(project_dir)

    coupled: list[str] = list(suite_coupled_prefixes(project_dir / ".prawduct"))
    for text in (judged, base.state):
        for prefix in suite_coupled_prefixes_from_text(text):
            if prefix not in coupled:
                coupled.append(prefix)

    status, declared = static_content_declaration(judged)
    if status == YAML_UNPARSEABLE:
        return SuiteDeclarations(
            tuple(coupled), (),
            "static_content_prefixes is declared in a shape prawduct cannot read, so "
            "nothing is static (use a block sequence of plain strings)",
        )
    if not declared:
        return SuiteDeclarations(tuple(coupled), ())
    if base.merge_base is None:
        return SuiteDeclarations(tuple(coupled), (), base.refusal)
    _status, on_base = static_content_declaration(base.state)
    static = tuple(p for p in declared if on_base and p.startswith(on_base))
    pending = tuple(p for p in declared if p not in static)
    note = (
        f"static_content_prefixes {', '.join(pending)} not yet on the integration branch, "
        "so not in force" if pending else ""
    )
    return SuiteDeclarations(tuple(coupled), static, note, pending)


def _coverage_resolve_base(project_dir: Path) -> tuple[str | None, str]:
    """Pick the git diff base for coverage verification. Mirrors
    ``_resolve_base`` in ``bin/test-reference-verify`` so writer (verifier)
    and reader (verify-coverage) examine the same set of changes. If the
    bases diverge, every chunk's verify-coverage would emit spurious
    missing-coverage findings on files outside the verifier's base. Delegates
    to ``_resolve_base_branch`` so the gates honor the ``base_branch:`` knob.
    """
    return _resolve_base_branch(project_dir)


def _coverage_changed_files(project_dir: Path, base: str) -> list[str]:
    """Files changed between ``base`` and the working tree, union untracked.
    Mirrors ``_changed_files`` in ``bin/test-reference-verify`` — same
    union over ``git diff`` + ``git ls-files --others --exclude-standard``
    so verify-coverage sees exactly the file set the verifier scored.
    """
    proc = subprocess.run(
        ["git", "diff", "--name-only", base],
        cwd=str(project_dir),
        capture_output=True,
        encoding="utf-8",
        errors="surrogateescape",
        timeout=30,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git diff failed: {proc.stderr.strip()}")
    from . import gitstate  # noqa: PLC0415 — lazy keeps this module's import DAG light
    files = set(gitstate.git_path_lines(proc.stdout))

    proc2 = subprocess.run(
        ["git", "ls-files", "--others", "--exclude-standard"],
        cwd=str(project_dir),
        capture_output=True,
        encoding="utf-8",
        errors="surrogateescape",
        timeout=30,
    )
    if proc2.returncode == 0:
        files.update(gitstate.git_path_lines(proc2.stdout))
    return sorted(files)


def _pr_diff_is_doc_only(project_dir: Path) -> tuple[bool, str]:
    """Shared helper: does the PR diff (``merge-base...HEAD``) need review?

    Returns ``(is_doc_only, status_message)``. ``is_doc_only`` is True only
    when the diff is non-empty and NO changed file is judgeable — the one
    predicate (``coverage_algebra.is_judgeable_path``, kernel-v3 chunk 04)
    answers this, replacing this helper's own ``.md`` + protected-path copy
    (one of the divergent doc-only sites behind CRT-5D8Q) — **and no changed
    file is live state a non-hermetic test reads** (``TEST_COUPLED_STATE``,
    COV-4H7N). The fast path skips the Critic AND the suite in one move, so
    it has to clear both questions: PR #125 changed only ``.prawduct/*.md`` plus ``project-state.yaml``, rode this path, and broke
    ``test_norm_probes`` on develop with nothing to catch it. The two reasons
    are reported separately because the remedies differ — one needs a review,
    the other needs a suite run. A
    governance-protected ``.md`` (the set ``buildplan_refs.protected_path_violation``
    owns — PR-5K8D) is judgeable, so it still
    never rides the fast path. The status message names the specific reason
    for False (``no-base``, ``git-failed``, ``empty-diff``,
    ``not-doc-only: <files>``) so the CLI gate can surface actionable detail
    without re-implementing the diff inspection. Base resolution mirrors
    ``_coverage_resolve_base`` so the helper sees the same diff surface as the cumulative-Critic flow.
    """
    from . import coverage_algebra  # noqa: PLC0415 — lazy keeps this module's import DAG light

    base, base_note = _coverage_resolve_base(project_dir)
    if base is None:
        return False, f"no-base: {base_note}"

    proc = subprocess.run(
        ["git", "diff", "--name-only", f"{base}...HEAD"],
        cwd=str(project_dir),
        capture_output=True,
        encoding="utf-8",
        errors="surrogateescape",
        timeout=30,
    )
    if proc.returncode != 0:
        return False, f"git-failed: git diff {base}...HEAD failed: {proc.stderr.strip()}"

    from . import gitstate  # noqa: PLC0415 — lazy keeps this module's import DAG light
    files = gitstate.git_path_lines(proc.stdout)
    if not files:
        return False, f"empty-diff: no files changed in {base}...HEAD"

    judgeable = coverage_algebra.judgeable_files(files)
    if judgeable:
        sample = ", ".join(judgeable[:3])
        more = f" (+{len(judgeable) - 3} more)" if len(judgeable) > 3 else ""
        return False, f"not-doc-only: PR includes review-needing files: {sample}{more}"

    coupled = [f for f in coverage_algebra.suite_coupled_files(files) if f not in judgeable]
    if coupled:
        sample = ", ".join(coupled[:3])
        more = f" (+{len(coupled) - 3} more)" if len(coupled) > 3 else ""
        return False, (
            "not-doc-only: PR includes live state a non-hermetic test reads: "
            f"{sample}{more}"
        )

    return True, (
        f"doc-only: {len(files)} file(s) in {base}...HEAD, none judgeable"
    )


#: The remedy every legacy-log verdict names, so the PR gate and the release send
#: an author to the same place: since #1125 a change-log entry is no change record
#: any release reads, and following "add an entry" would only be refused there.
_MOVE_ONTO_FRAGMENTS = (
    "releases read only `.prawduct/changes/` (they refuse an unreleased change-log entry), so "
    "run /prawduct:doctor (its \"Change record still on the legacy log\" check) to move this "
    "repo onto fragments, then add "
    "`.prawduct/changes/<scope>.md` for this work"
)


def _legacy_pending_refused(content: str) -> bool:
    """Print the release's own refusal for each unreleased entry in ``content``.

    Returns whether any was printed. The lines are
    ``release_readiness.legacy_pending_refusals``' verbatim, so this gate refuses
    exactly the entries ``check-releasability`` and the cut would, with the same
    ``/prawduct:doctor`` remedy.
    """
    from . import release_readiness  # noqa: PLC0415 — lazy; release_readiness imports gates

    refusals = release_readiness.legacy_pending_refusals(content)
    for refusal in refusals:
        print(refusal, file=sys.stderr)
    return bool(refusals)


def _read_log_on_disk(project_dir: Path) -> tuple[str | None, Exception | None]:
    """The change-log as the release reads it: from disk, as UTF-8.

    ``(content, None)``, or ``(None, exc)`` when it is missing or unreadable. The
    same pair ``release_readiness.pending_scopes`` reads with: a non-UTF-8 byte is
    as unreadable as a missing file, and an exception escaping a verdict would be
    the one outcome Step 1c cannot route.
    """
    try:
        return (project_dir / CHANGE_LOG_REL_PATH).read_text(encoding="utf-8"), None
    except (OSError, UnicodeDecodeError) as exc:
        return None, exc


def _committed_log_pending_verdict(project_dir: Path) -> int | None:
    """Exit 1 when the change-log holds an unreleased entry, else ``None``.

    The release refuses such an entry whatever else the branch adds (#1125), so
    both paths of :func:`check_change_log_entry` ask it: a fragment does not
    launder a pending legacy entry, whether this branch added it or it was
    already there. The log is judged as committed (``HEAD:``); a log no commit
    holds is judged as the release reads it, from disk, so a repo that ignores
    ``.prawduct/`` wholesale is refused here exactly as ``check-releasability``
    refuses it, unreadable log included (``no-change-log``). The same holds for a
    log git tracks but no commit holds yet (staged): HEAD has none, so the disk
    copy is the one the release will read. A log absent everywhere has nothing to
    refuse.
    """
    listed = subprocess.run(
        ["git", "ls-tree", "--name-only", "HEAD", "--", CHANGE_LOG_REL_PATH],
        cwd=str(project_dir),
        capture_output=True,
        encoding="utf-8",
        errors="surrogateescape",
        timeout=30,
    )
    if listed.returncode != 0:
        print(
            f"git-failed: git ls-tree HEAD {CHANGE_LOG_REL_PATH} failed: {listed.stderr.strip()}."
            " Check the change-log by hand.",
            file=sys.stderr,
        )
        return 1
    if not listed.stdout.strip():
        # No commit holds the log, tracked (staged) or not: the release reads it
        # from disk, so the gate does too, or the two disagree on the same entry.
        content, exc = _read_log_on_disk(project_dir)
        if isinstance(exc, FileNotFoundError):
            return None
        if content is None:
            print(f"no-change-log: cannot read {CHANGE_LOG_REL_PATH}: {exc}", file=sys.stderr)
            return 1
        return 1 if _legacy_pending_refused(content) else None
    shown = subprocess.run(
        ["git", "show", f"HEAD:{CHANGE_LOG_REL_PATH}"],
        cwd=str(project_dir),
        capture_output=True,
        encoding="utf-8",
        errors="surrogateescape",
        timeout=30,
    )
    if shown.returncode != 0:
        print(
            f"git-failed: git show HEAD:{CHANGE_LOG_REL_PATH} failed: {shown.stderr.strip()}."
            " Check the change-log by hand.",
            file=sys.stderr,
        )
        return 1
    return 1 if _legacy_pending_refused(shown.stdout) else None


def _entry_check_without_history(project_dir: Path) -> int:
    """The legacy-log verdict when the change-log is untracked. It never passes.

    Git cannot say whether this branch added an entry to a file it does not
    track, so this check used to read the log from disk and pass on any entry
    there (``entry-present-untracked``). Since releases read only fragments
    (#1125), no entry in that log is a change record a release reads, so nothing
    on disk can vouch for this branch: an unreleased entry is refused with the
    release's own ``legacy-pending-entry`` line, and anything else is
    ``no-entry``. Both name ``/prawduct:doctor``, whose move onto fragments is the
    remedy that clears this gate (an ignored fragment directory then gets
    :func:`_fragment_check_without_history`).
    """
    untracked = f"{CHANGE_LOG_REL_PATH} is untracked here (gitignored, or never added)"
    content, exc = _read_log_on_disk(project_dir)
    if content is None:
        print(
            f"no-entry: {untracked} and could not be read from disk either: {exc}. "
            f"No change record vouches for this branch: {_MOVE_ONTO_FRAGMENTS}.",
            file=sys.stderr,
        )
        return 1
    if _legacy_pending_refused(content):
        return 1
    print(
        f"no-entry: {untracked}, and no entry in it is a change record: {_MOVE_ONTO_FRAGMENTS}.",
        file=sys.stderr,
    )
    return 1


def _fragment_check_without_history(project_dir: Path) -> int:
    """The weaker fragment check available when git ignores the fragment directory.

    The fragment-side twin of :func:`_entry_check_without_history`, weakened for
    the same reason: with no committed history, "this branch ADDED a fragment"
    cannot be asked, so this reads the fragments on disk and says which check
    the caller got. It still fails on the states visible from disk: no fragment
    at all, or one that does not validate.
    """
    from . import change_fragments  # noqa: PLC0415 — lazy keeps this module's import DAG light

    prefix = change_fragments.FRAGMENT_DIR_REL + "/"
    # The lines that narrow the rule have one owner (`core.describe_ignored_by_rule`,
    # which `update-gitignore` prints): narrowing must re-include every committed
    # path under `.prawduct/`, not only this directory.
    unignore = (
        "To restore the real check, narrow the rule so git tracks the directory: "
        "`prawduct-hook update-gitignore --dry-run` prints the lines."
    )
    items = change_fragments.load_pending(project_dir)
    problems = [f"{item.path.name}: {problem}" for item in items for problem in item.problems]
    if problems:
        print(
            "fragment-invalid: fix each problem and re-run:\n  " + "\n  ".join(problems),
            file=sys.stderr,
        )
        return 1
    if not items:
        print(
            f"no-entry: git ignores {prefix}, and the directory on disk holds no fragment. "
            f"Add `{prefix}<scope>.md` for this work (template: `templates/change-fragment.md`) "
            f"before opening the PR. {unignore}",
            file=sys.stderr,
        )
        return 1
    print(
        f"fragment-present-untracked: git ignores {prefix}, so whether this branch added "
        f"a fragment cannot be checked; {len(items)} valid fragment(s) on disk "
        f"({', '.join(item.path.name for item in items[:3])}). Confirm by hand that this "
        f"branch's work has one. {unignore}"
    )
    return 0


def _cut_record_verdict(project_dir: Path, base: str, record) -> int | None:
    """Exit 0 ``fragment-cut`` when the branch's record is an archive entry it
    added by cutting its own fragment (a trunk PR, Step 1d), else ``None``.

    The cut removes the fragment before the review, so the diff no longer holds
    it; :func:`change_fragments.branch_change_record` is what still finds it.
    """
    archived = [change for change in record.changes if change.source == "archive"]
    if record.error is not None or not archived:
        return None
    scopes = ", ".join(sorted({change.scope for change in archived}))
    print(f"fragment-cut: {scopes} cut into the change-log archive in {base}...HEAD.")
    return 0


def _fragment_entry_verdict(
    project_dir: Path, base: str, files: list[str], judgeable: list[str]
) -> int | None:
    """Step 1c's answer when the branch touches the fragment directory, else ``None``.

    A fragment is the one-file-per-scope change record (`lib/change_fragments.py`
    owns the format). A branch passes by ADDING one that validates; editing a
    fragment it did not add vouches for nothing, for the reason editing a legacy
    entry does not. Every changed fragment is validated, not only the added
    ones, so an edit that breaks another scope's record is refused here rather
    than at the release gate. ``None`` hands the branch to the legacy checks, so
    a repo still on the single-file log sees no change.
    """
    from . import change_fragments  # noqa: PLC0415 — lazy keeps this module's import DAG light

    prefix = change_fragments.FRAGMENT_DIR_REL + "/"
    changed = [f for f in files if f.startswith(prefix) and f.endswith(".md")]
    if not changed:
        if not (project_dir / change_fragments.FRAGMENT_DIR_REL).is_dir():
            return None
        # A trunk branch that cut its own fragment at Step 1d has none in its
        # diff, and its Step 1d may also have moved shipped history out of the
        # live log, so the record is asked for before the log is looked at.
        record = change_fragments.branch_change_record(project_dir, base)
        if record.error is not None:
            print(f"git-failed: {record.error}. Check the change record by hand.", file=sys.stderr)
            return 1
        cut = _cut_record_verdict(project_dir, base, record)
        if cut is not None:
            return cut
        # A branch that adds a legacy entry instead goes to the legacy checks,
        # which refuse an unreleased entry as the release does (#1125).
        if CHANGE_LOG_REL_PATH in files:
            return None
        from . import gitstate  # noqa: PLC0415 — lazy keeps this module's import DAG light

        # A fragment git would ignore can never be in the diff, so its
        # absence here proves nothing, and a remedy saying "add one" could
        # not clear the gate however often it was followed.
        if gitstate.git_path_is_ignored(project_dir, f"{prefix}0000.md"):
            return _fragment_check_without_history(project_dir)
        sample = ", ".join(judgeable[:3])
        print(
            f"no-entry: branch changes code ({sample}) but adds no change record — "
            f"add `{prefix}<scope>.md` for this work (template: "
            "`templates/change-fragment.md`) before opening the PR.",
            file=sys.stderr,
        )
        return 1

    # Judged as committed, because that is what merges: a fix sitting only in
    # the working tree must not pass for a broken committed fragment. A path the
    # branch deleted has no HEAD version and is skipped.
    problems = []
    for rel in changed:
        shown = subprocess.run(
            ["git", "show", f"HEAD:{rel}"],
            cwd=str(project_dir),
            capture_output=True,
            encoding="utf-8",
            # A non-UTF-8 byte must reach the validator as a problem, not crash the probe.
            errors="surrogateescape",
            timeout=30,
        )
        if shown.returncode != 0:
            continue
        item = change_fragments.check_fragment_text(shown.stdout, project_dir / rel)
        problems.extend(f"{item.path.name}: {problem}" for problem in item.problems)
    if problems:
        print(
            "fragment-invalid: fix each problem, commit, and re-run:\n  "
            + "\n  ".join(problems),
            file=sys.stderr,
        )
        return 1

    record = change_fragments.branch_change_record(project_dir, base)
    if record.error is not None:
        print(f"git-failed: {record.error}. Check the change record by hand.", file=sys.stderr)
        return 1
    added = [change.path for change in record.changes if change.source == "fragment"]
    if not added:
        cut = _cut_record_verdict(project_dir, base, record)
        if cut is not None:
            return cut
        print(
            f"fragment-edited-not-added: this branch edits {', '.join(changed)} but adds "
            "no fragment of its own; editing another scope's record does not vouch for "
            f"this branch's work. Add `{prefix}<scope>.md` for it.",
            file=sys.stderr,
        )
        return 1
    print(f"fragment-present: {', '.join(added)} added in {base}...HEAD and valid.")
    return 0


def check_change_log_entry(project_dir: Path) -> int:
    """PR-boundary probe: a code-changing branch must add a change record.

    A branch whose ``merge-base...HEAD`` diff contains **judgeable** work — as
    :func:`coverage_algebra.is_judgeable_path` defines it, the same predicate
    ``check-pr-doc-only`` and the coverage gates ask — can only be shipped by the
    release flow if a change record exists for it: since #1125 a fragment, the
    only record a release reads. Historically nothing
    checked this, so a branch could merge with NO entry and the gap surfaced only
    at release reconstruction (REL-6C3W — CRT-7B4M/#82, found at the v2.0.16
    release). The `/prawduct:pr` Create flow (Step 1c) runs this probe and STOPs
    on failure.

    **Judgeability is not "is it ``.md``", and this docstring used to say it
    was.** Session metadata under ``.prawduct/`` is not ``.md`` and is *not*
    judgeable; governance-protected prose (the set
    ``buildplan_refs.protected_path_violation`` owns) *is* ``.md`` and *is* judgeable, because
    skill prose is behavioral logic. Cite the predicate rather than restating its
    rule here — a prose copy is the fourth classifier this function shipped once
    already.

    Exit 0 when:
      * the diff is empty, or holds no judgeable file, or
      * a judgeable diff includes ``.prawduct/change-log.md`` AND that diff
        ADDS at least one entry header (a ``+## `` line) — merely editing an
        existing entry's text does not vouch for new work — no tag line it
        adds carries a retired key (``change_log.RETIRED_TAG_KEYS``), and the
        committed log holds no unreleased entry (a trunk branch whose entry
        already carries ``release=``).

    An unreleased entry in the committed log refuses as the release does
    (#1125): ``legacy-pending-entry``, the release's own lines, naming
    ``/prawduct:doctor``. An UNTRACKED log never passes
    (:func:`_entry_check_without_history`).

    When the branch touches ``.prawduct/changes/``, the fragment checks of
    :func:`_fragment_entry_verdict` answer instead: exit 0 ``fragment-present``,
    or exit 1 ``fragment-invalid`` / ``fragment-edited-not-added``. A fragment
    exit 0 is still refused (``legacy-pending-entry``) when the committed log
    (the on-disk one, when git does not track it) holds an unreleased entry, as
    the release would.

    Exit 1 otherwise, with a named reason on stderr (``no-entry``,
    ``entry-edited-not-added``, ``retired-key``, ``legacy-pending-entry``,
    ``no-change-log``, ``no-base``, ``git-failed``). Un-evaluable
    git state fails closed — the caller falls back to manual judgment rather
    than silently skipping the probe (same posture as ``check_pr_doc_only``).
    An untracked log is not un-evaluable and must not be read as absent: the
    diff simply cannot speak to a path git does not track.
    """
    base, base_note = _coverage_resolve_base(project_dir)
    if base is None:
        print(f"no-base: {base_note}. Check the change-log by hand.", file=sys.stderr)
        return 1

    proc = subprocess.run(
        ["git", "diff", "--name-only", f"{base}...HEAD"],
        cwd=str(project_dir),
        capture_output=True,
        encoding="utf-8",
        errors="surrogateescape",
        timeout=30,
    )
    if proc.returncode != 0:
        print(
            f"git-failed: git diff {base}...HEAD failed: {proc.stderr.strip()}."
            " Check the change-log by hand.",
            file=sys.stderr,
        )
        return 1

    from . import gitstate  # noqa: PLC0415 — lazy keeps this module's import DAG light
    files = gitstate.git_path_lines(proc.stdout)
    # THE predicate, shared with `check-pr-doc-only` (CRT-5D8Q). This used to be
    # an inline `not f.endswith(".md")`, which is a FOURTH classifier that the
    # CRT-5D8Q consolidation never folded in — so the two gates at the same PR
    # boundary answered oppositely about the same file. `.prawduct/` session
    # metadata (`corpus-state.json`, evidence, findings) is not `.md`, so this
    # gate called it code while `check-pr-doc-only` correctly called it
    # non-judgeable and skipped the review gates entirely.
    #
    # Reported from a consuming repo, and worse than a spurious block: the
    # remedy text is executable advice, and it was wrong advice. The
    # `.prawduct/corpus-state.json` that triggered it was another session's
    # corpus refresh riding along on a cherry-pick, so following the gate would
    # have written a change-log entry describing someone else's work as the
    # author's own — a gate demanding a false provenance record.
    from . import coverage_algebra  # noqa: PLC0415 — lazy keeps this module's import DAG light

    judgeable = coverage_algebra.judgeable_files(files)
    if not files:
        print(f"empty-diff: no files changed in {base}...HEAD — no entry required.")
        return 0
    if not judgeable:
        print(
            f"doc-only: none of the {len(files)} changed file(s) are judgeable "
            "(docs and session metadata only) — no entry required."
        )
        return 0

    # The fragment verdict's stdout is held back until the committed-log check
    # has answered: a passing fragment still meets the release's refusal of a
    # pending legacy entry (so the gate and `check-releasability` agree), and
    # a `fragment-present` line beside that refusal would contradict the exit.
    held = io.StringIO()
    with contextlib.redirect_stdout(held):
        fragment_verdict = _fragment_entry_verdict(project_dir, base, files, judgeable)
    if fragment_verdict is not None:
        if fragment_verdict == 0 and _committed_log_pending_verdict(project_dir) is not None:
            return 1
        sys.stdout.write(held.getvalue())
        return fragment_verdict

    if CHANGE_LOG_REL_PATH not in files:
        # A path git does not TRACK can never appear in a diff, so this silence
        # is not evidence of a missing entry — it is the absence of a question
        # git can answer. A repo that gitignores `.prawduct/` wholesale keeps a
        # real change-log on disk that no diff can show, and the `no-entry`
        # remedy below then tells the author to add an entry they already wrote:
        # advice that cannot clear the gate however often it is followed. That is
        # the same failure the block above describes — a wrong `no-entry` is
        # worse than a spurious block because its remedy text is executable.
        # `git_path_is_tracked` is three-valued precisely so a caller cannot
        # collapse "untracked" into "absent"; collapsing them was the defect.
        from . import gitstate  # noqa: PLC0415 — lazy keeps this module's import DAG light

        tracked = gitstate.git_path_is_tracked(project_dir, CHANGE_LOG_REL_PATH)
        if tracked is False:
            return _entry_check_without_history(project_dir)
        if tracked is None:
            print(
                "git-failed: could not ask git whether "
                f"{CHANGE_LOG_REL_PATH} is tracked, so its absence from the "
                "diff proves nothing either way. Check the change-log by hand.",
                file=sys.stderr,
            )
            return 1

        sample = ", ".join(judgeable[:3])
        more = f" (+{len(judgeable) - 3} more)" if len(judgeable) > 3 else ""
        print(
            f"no-entry: branch changes code ({sample}{more}) but adds no change record — "
            f"{_MOVE_ONTO_FRAGMENTS}, before opening the PR.",
            file=sys.stderr,
        )
        return 1

    proc2 = subprocess.run(
        ["git", "diff", f"{base}...HEAD", "--", CHANGE_LOG_REL_PATH],
        cwd=str(project_dir),
        capture_output=True,
        encoding="utf-8",
        errors="surrogateescape",
        timeout=30,
    )
    if proc2.returncode != 0:
        print(
            f"git-failed: git diff of {CHANGE_LOG_REL_PATH} failed: "
            f"{proc2.stderr.strip()}. Check the change-log by hand.",
            file=sys.stderr,
        )
        return 1
    added_header = any(
        line.startswith("+## ") for line in proc2.stdout.splitlines()
    )
    if not added_header:
        print(
            f"entry-edited-not-added: {CHANGE_LOG_REL_PATH} changed but no new "
            f"entry header (+## ...) was added — editing an existing entry does "
            f"not vouch for this branch's code changes.",
            file=sys.stderr,
        )
        return 1

    # The entry is written HERE, at Step 1c, after the last Critic review, so
    # this probe is the one point that sees a retired key on the new tag line
    # before the PR opens — and refusing it here costs one edit, not a review
    # round.
    from . import change_log  # noqa: PLC0415 — lazy keeps this module's import DAG light

    retired = sorted({
        key
        for line in proc2.stdout.splitlines()
        if line.startswith("+") and not line.startswith("+++")
        for key in change_log.retired_keys_on(line[1:])
    })
    if retired:
        print(
            f"retired-key: a tag line this branch adds or edits in {CHANGE_LOG_REL_PATH} "
            "carries " + ", ".join(f"`{k}=`" for k in retired) + ", which "
            "nothing reads. Delete it from that tag line (which chunks "
            "shipped belongs in the entry body), commit, and re-run.",
            file=sys.stderr,
        )
        return 1

    # Judged as committed, as the fragment checks are: the release refuses an
    # unreleased entry in the live log (#1125), so a branch adding one is refused
    # here with the same lines, before it merges, rather than at the release.
    pending = _committed_log_pending_verdict(project_dir)
    if pending is not None:
        return pending

    print(
        f"entry-present: {CHANGE_LOG_REL_PATH} adds a new entry in {base}...HEAD, "
        "already tagged as released."
    )
    return 0


def check_pr_doc_only(project_dir: Path) -> int:
    """Fast-path gate for `/prawduct:pr create`: report whether the PR diff is doc-only.

    Exit 0 when the diff in ``merge-base...HEAD`` is non-empty, contains no
    judgeable file (``coverage_algebra.is_judgeable_path`` — the one predicate)
    AND names no shipped suite-coupled state (``TEST_COUPLED_STATE``, via
    ``suite_coupled_files``). **The repo's declared ``suite_coupled_prefixes``
    are deliberately NOT passed here.** They answer a freshness question — re-run
    the suite — and forwarding them would make a documentation-only PR buy a full
    cumulative Critic, a review cost nothing prices. The freshness
    gate (``gates._test_evidence_tree_valid``) is the caller that passes them.

    The `/prawduct:pr` skill uses this to skip its cumulative-Critic coverage
    gate. It is the PR boundary's counterpart of the Stop hook's carveout,
    which skips its review gate when ``gates.session_work_span(...)["judgeable"]``
    is false; that one asks only the judgeability question, over the session's
    span, and does not ask about suite-coupled state.

    Exit 1 otherwise (any judgeable file — including governance-protected
    ``.md``: skill/methodology/template prose is behavioral logic, never
    "docs" — empty diff, no resolvable base branch, or git failure). Fails
    closed: when the gate cannot be evaluated, fall through to the full
    review path rather than silently skipping it.
    """
    is_doc_only, status = _pr_diff_is_doc_only(project_dir)
    if is_doc_only:
        print(
            f"{status} — the cumulative-Critic gate may be skipped."
        )
        return 0
    suffix = (
        ". Doc-only fast-path is not applicable."
        if status.startswith("empty-diff")
        else ". Falling back to full review path."
        if status.startswith(("no-base", "git-failed"))
        else ". Full review required."
    )
    print(f"{status}{suffix}", file=sys.stderr)
    return 1


# ---------------------------------------------------------------------------
# Pricing a commit before it is made
# ---------------------------------------------------------------------------


def _working_tree_paths(project_dir: Path) -> "tuple[list[str] | None, str | None]":
    """Every path with an uncommitted change — staged, unstaged, untracked —
    as ``(paths, None)``, or ``(None, reason)`` when git cannot be read.

    **The reason is returned rather than dropped** because it is the only
    diagnosis of an ``unknown`` verdict that will ever exist: nothing else logs
    it, so once this function returns, a missing git, a not-a-repository, and
    the 30s timeout are indistinguishable to everyone downstream. The sibling
    advisory in this module (:func:`count_branch_rounds`) already carries its
    git error forward this way, and a waivered broad catch is expected to
    surface its context at a real boundary rather than swallow it.

    Deliberately NOT session-scoped, unlike ``gitstate._get_session_changed_files``:
    the question here is what *this commit* will contain, and a commit takes
    the whole working tree regardless of which session dirtied it. A rename
    contributes BOTH of its paths, because the review interval sees both sides.

    Runs its own ``git status`` rather than reusing
    ``gitstate.git_status_output`` for one reason: ``-uall``. The shared helper
    uses plain ``--porcelain``, which collapses an untracked directory to a
    single ``src/`` entry — enough for the session-baseline comparison it
    serves, and wrong here twice over. Classifying a directory names a path
    the builder cannot act on, and a directory holding only free files
    classifies as judgeable because it is neither metadata nor ``.md``,
    pricing a free commit as costly. The shared helper is left alone: its
    flags are load-bearing for the baseline callers, and widening them there
    would change what every session treats as a change.
    """
    try:
        proc = subprocess.run(
            ["git", "status", "--porcelain", "-uall"],
            cwd=str(project_dir), capture_output=True, encoding="utf-8", errors="surrogateescape", timeout=30,
        )
    except Exception as exc:  # prawduct:allow prawduct/broad-except -- an advisory must not crash the caller; the cause is carried out in `reason`
        return None, f"git status failed ({str(exc).strip()[:80]})"
    if proc.returncode != 0:
        return None, f"git status failed ({proc.stderr.strip()[:80] or 'no detail'})"
    status_output = proc.stdout

    from . import gitstate  # noqa: PLC0415 — lazy keeps this module's import DAG light

    paths: set[str] = set()
    for line in status_output.split("\n"):
        parsed = gitstate.parse_porcelain_line(line)
        if parsed is None:
            continue
        _status, src_path, path = parsed
        paths.add(path)
        if src_path:
            paths.add(src_path)
    return sorted(paths), None


def _expand_directory_arguments(
    project_dir: Path, paths: "list[str]"
) -> "tuple[list[str] | None, str | None]":
    """Replace any argument naming a directory with the changed files under it.

    `git add docs/` stages the changed files beneath `docs/`, never an entry
    called `docs/` — so pricing the directory string is pricing something that
    is never committed. It also gets the answer wrong: a directory is neither
    metadata nor ``.md``, so ``is_judgeable_path`` calls it judgeable, and a
    directory holding nothing but doc files is reported as costing a round.

    This is the explicit-argument twin of the ``-uall`` expansion
    ``_working_tree_paths`` already does for the no-argument form; both exist
    so the command prices what a commit would actually contain. A path that is
    not a directory — including one that does not exist yet — is left exactly
    as given, so a builder can price a file before creating it.

    **A git failure here returns ``(None, reason)``, never an empty expansion.**
    Collapsing the two (`_working_tree_paths(...) or []`) made an unreadable
    tree look like a directory holding no changes, which the caller then priced
    as ``free`` — breaking the module's load-bearing asymmetry on the one form
    it was not pinned for, and telling a builder whose `index.lock` is held
    that the commit is free. The no-argument form has always degraded to
    ``unknown``; this is the twin of that guarantee.
    """
    changed: "list[str] | None" = None
    out: list[str] = []
    for path in paths:
        if not (project_dir / path).is_dir():
            out.append(path)
            continue
        if changed is None:
            changed, reason = _working_tree_paths(project_dir)
            if changed is None:
                return None, reason
        prefix = path.rstrip("/") + "/"
        out.extend(p for p in changed if p.startswith(prefix))
    return sorted(set(out)), None


def commit_cost(project_dir: Path, paths: "list[str] | None" = None) -> dict:
    """Does committing these paths cost a review round?

    The builder-facing half of the question the coverage gates answer after
    the fact. It reuses ``coverage_algebra.is_judgeable_path`` rather than
    re-deriving the classification, which is the whole point: an independent
    copy could disagree with the gate that will actually charge for the
    commit, and a pricing tool that is wrong about the price is worse than
    none. There is one predicate, and this asks it.

    ``paths`` omitted reads the working tree — the real question is almost
    always "does committing what I have now cost a round?", and requiring the
    builder to enumerate paths reintroduces the judgement call this removes.

    Returns ``{"source", "paths", "judgeable", "free"}``, or a ``"reason"``
    alongside an empty path list when git could not be read. ``judgeable``
    non-empty means committing buys a round; empty with a non-empty ``paths``
    means the commit is free.

    **Both forms set ``reason`` on a git failure**, and the reason carries the
    cause rather than a fixed string. The argument form reaches git too — a
    directory argument expands through the working tree — so the "unknown,
    never free" asymmetry has to hold on both, not just on the form that was
    pinned for it.
    """
    from . import coverage_algebra  # noqa: PLC0415 — lazy keeps this module's import DAG light

    if paths is None:
        found, reason = _working_tree_paths(project_dir)
        source = "working-tree"
    else:
        given = sorted({p.strip() for p in paths if p.strip()})
        found, reason = _expand_directory_arguments(project_dir, given)
        source = "arguments"
    if found is None:
        return {
            "source": source,
            "paths": [],
            "judgeable": [],
            "free": [],
            "reason": reason or "git status could not be read",
        }
    paths = found

    judgeable = coverage_algebra.judgeable_files(paths)
    judgeable_set = set(judgeable)
    return {
        "source": source,
        "paths": paths,
        "judgeable": judgeable,
        "free": [p for p in paths if p not in judgeable_set],
    }


def _extension_reason(project_dir: Path) -> "str | None":
    """``critic_mode.extension_deferral`` for the branch's plan, or ``None``.

    ``None`` on any failure: this only ever lowers a price, and a price that
    could not be lowered stays the conservative one.
    """
    from . import critic_mode, gitstate, work_unit  # noqa: PLC0415 — lazy keeps this module's import DAG light

    try:
        prawduct_dir = gitstate.get_prawduct_dir(project_dir)
        # The checkout's binding, as the Stop gate reads it. Unbound or broken
        # has no plan to owe a later review, so nothing is lowered.
        binding = work_unit.resolve(project_dir)
        if binding.plan_path is None:
            return None
        progress = critic_mode.binding_progress(project_dir, binding)
        return critic_mode.extension_deferral(project_dir, prawduct_dir, binding, progress)
    except (OSError, ValueError):
        return None


def cost_of_commit(project_dir: Path, argv: "list[str]") -> int:
    """Body of ``prawduct-hook cost-of-commit [--json] [<paths>...]``.

    Answers, BEFORE the commit, the question a builder could previously only
    answer after making it: does committing this buy a review round? The
    verdict token leads on stdout (the agent-facing channel) so a caller can
    branch on one word; the reasoning follows for a reader.

    Judgeable paths are priced as a round unless, in the no-argument form,
    existing review evidence already covers the working tree
    (:func:`gates.commit_coverage`); the verdict is then ``free`` and names the
    covering review. Pricing a Critic-covered tree as a round pushed builders
    to accept findings they could have fixed for nothing.

    Read-only and advisory — it gates nothing, and it exits 0 whether the
    answer is "free" or "costs a round", because both are answers. Exit 1 is
    reserved for bad arguments, and the degraded git path reports ``unknown``
    with its reason rather than a reassuring "free" that would send the
    builder into exactly the commit this exists to price.
    """
    from . import gitstate  # noqa: PLC0415 — lazy keeps this module's import DAG light

    as_json = False
    paths: list[str] = []
    for arg in argv:
        if arg == "--json":
            as_json = True
        elif arg.startswith("-"):
            print(
                f"cost-of-commit: unknown argument {arg!r} "
                "(usage: cost-of-commit [--json] [<paths>...])",
                file=sys.stderr,
            )
            return 1
        else:
            paths.append(arg)

    given_paths = bool(paths)
    cost = commit_cost(project_dir, paths or None)

    # Unguarded, like this module's sibling lazy imports: telemetry ships in
    # the same package, so a failure here is a broken install and an exception
    # is the honest report. Swallowing it would drop the price sentence
    # silently — and a message that goes quiet when it breaks is the failure
    # mode `format_round_price` exists to avoid.
    from . import telemetry  # noqa: PLC0415 — lazy keeps this module's import DAG light

    price = telemetry.round_price(gitstate.get_prawduct_dir(project_dir))
    price_sentence = telemetry.format_round_price(price)

    if cost.get("reason"):
        verdict = "unknown"
    elif not cost["paths"]:
        verdict = "free"
    elif cost["judgeable"]:
        verdict = "costs-a-round"
    else:
        verdict = "free"

    # Judgeable paths cost a round unless a review already covers the tree
    # they would commit — then the gate composes the verbatim commit with no
    # new pass. Only the no-argument form can ask: an explicit path list may
    # be a partial commit, whose tree no review saw, and `/prawduct:pr`
    # prices a delta with exactly that form. Kept out of `commit_cost`, whose
    # other caller (the Critic close's cost lead) prices the NEXT edit after
    # a review and must not read the review it just wrote as making that free.
    covered_by: list[str] = []
    if verdict == "costs-a-round" and not given_paths:
        from . import gates  # noqa: PLC0415 — lazy: gates imports this module at load

        coverage_answer = gates.commit_coverage(project_dir)
        if coverage_answer["status"] == "covered":
            covered_by = coverage_answer["by"]
            verdict = "free"
    # Not covered yet, but a review the plan still owes will start from the
    # last reviewed state and span this commit (#167), so committing buys no
    # round of its own. Same no-argument restriction as above.
    rides_next_review: "str | None" = None
    if verdict == "costs-a-round" and not given_paths:
        rides_next_review = _extension_reason(project_dir)
        if rides_next_review:
            verdict = "free"

    if as_json:
        print(json.dumps(
            {"verdict": verdict, **cost, "covered_by": covered_by,
             "rides_next_review": rides_next_review, "round_price": price},
            indent=2,
        ))
        return 0

    print(verdict)
    if verdict == "unknown":
        print(
            f"Could not price this commit ({cost['reason']}) — that is a missing "
            f"answer, not a free one. Treat it as costing a round until you can re-run."
        )
        return 0
    if not cost["paths"]:
        # Three readings, not two. A directory argument expands to the changed
        # files beneath it, so `cost-of-commit docs/` on a clean `docs/` arrives
        # here WITH arguments and an empty expansion — and "no paths were given"
        # then reads as "your argument was dropped", which is a wrong-tool
        # inference in an advisory whose only value is being trusted.
        if cost["source"] == "working-tree":
            print("Nothing is uncommitted, so there is nothing to price.")
        elif given_paths:
            print(
                "The path(s) given hold no uncommitted change, so there is nothing "
                "to price."
            )
        else:
            print("No paths were given, so there is nothing to price.")
        return 0

    n_judgeable, n_free, n_total = len(cost["judgeable"]), len(cost["free"]), len(cost["paths"])
    if covered_by:
        print(
            f"{n_judgeable} of {n_total} path(s) are judgeable, but review "
            f"{', '.join(covered_by)} already covers this working tree — committing "
            f"it verbatim buys no review round. The next edit after that commit, "
            f"if judgeable, opens a new delta that does."
        )
        return 0
    if rides_next_review:
        print(
            f"{n_judgeable} of {n_total} path(s) are judgeable and not yet reviewed, but "
            f"no round is owed for them now: {rides_next_review}."
        )
        return 0
    if cost["judgeable"]:
        print(
            f"{n_judgeable} of {n_total} path(s) move review coverage — committing them "
            f"re-opens the cumulative Critic gate, and you pay the cheapest round "
            f"that closes it again:"
        )
        for path in cost["judgeable"]:
            print(f"  {path}")
        if cost["free"]:
            print(f"The other {n_free} move no coverage and cost nothing to commit.")
        print(price_sentence)
        print(
            "If these are fixes for findings that gate nothing, committing them is "
            "optional — accepting those findings costs nothing at all."
        )
    else:
        print(
            f"None of the {n_total} path(s) move review coverage — commit them without "
            f"buying a review round."
        )
    return 0
