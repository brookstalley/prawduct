"""Chunk status as a query — the walker of a plan's progress (#1051).

"Is chunk N done" and "is this plan finished" are to have one answer each,
derived from the facts the Critic already writes, never from a hand-ticked box
or a commit (``1050-design.md`` § 3). This module computes it, and it is the
only module outside ``plan_index`` (the Status section's bounds and walk) and
the hook's ``plan import-status`` writer that reads a ``## Status`` box —
``tests/test_handoff_parser_correctness.py::TestOneCurrentChunkImplementation``
pins that over every ``lib`` module and the hook.

- :func:`chunk_states` — each chunk's state, ``open``, ``done`` or ``dropped``;
- :func:`is_finished` — every chunk ``done`` or ``dropped`` (the only function
  here answering "finished");
- :func:`current_chunks` — the ``open`` chunks, in plan order, real ids only
  (the fail-closed entries below are left out; see :attr:`ChunkState.synthetic`);
- :func:`built_chunks` — the ``built`` tag: rendered, and read by one gate
  only to ARM it (``critic_mode.short_plan_deferral``'s ``read_built``: a
  short plan's last chunk), never to disarm one; :func:`chunk_states` never
  calls it;
- :func:`chunk_proposal` — the chunk set a review dispatch proposes (ST8),
  under the one-owner and plan-order rules, with notes saying why it named
  fewer than it might; :func:`propose_chunks` is its chunk list alone. It and :func:`built_chunks` are the two git-walking
  answers here, sharing one ``git log`` reader;
- :func:`retraction_target` — whether a fact's certification of a chunk can be
  withdrawn, the one check ``plan retract`` writes behind, and
  :func:`retraction_plan` every pair ``plan retract --all`` writes;
- :func:`render_table` — the ``plan status`` table, the one renderer the CLI,
  the ``/clear`` handoff and the PR payload print;
- :func:`built_not_done_notice` — the bound plan's chunks that are built and
  not done, for the two deliberately-run surfaces that print it.

**done** is a ``review`` fact whose body ``scope`` is this plan's ``scope:``,
whose blocking findings are zero or all resolved by a passing ``resolution``
fact (``dispositions.census`` owns that rule), whose anchor commit is reachable
from the plan's ``branch:`` or a declared ``working-branches:`` entry — or,
once every one of those is gone from every local and remote ref (the merge took
them), from the plan's base, which is where their commits went
(:class:`_Reachability`, #1065, #1079) — and which either names the chunk
(``chunks`` when present, else ``[chunk]`` when ``chunk`` is set, else nothing)
or SPANS it: the fact is an edge the coverage algebra composes
(``coverage_algebra.review_edges``) and its own interval, read along the
branch's first parents and the sides of any merge that brought in the branch's
own work rather than the base's (#1199), holds a commit whose subject carries
the plan's scope and the chunk (:class:`_Spans`; #1082, owner ruling
2026-10-27). A fact recording no ``base_commit`` — a ``verify-resolutions``
pass over a dirty-tree review — spans from the review it extends, and only
while every review on that line certifies too (:func:`_extended_reviews`,
#1191). Only a fact
the coverage algebra accepts as an edge may span, so chunk state never credits
an interval the coverage gate rejects — though an edge may certify no chunk. A
Deliverables path gives no span credit: a chunk whose commits do not name it
needs a review that does. A review the builder declared to complete no chunk
(``--chunks none``, :func:`declares_no_chunk`) does neither. Naming answers first, in store order, and a span only
for a chunk naming left open. Both answers refuse a fact for the same reasons
(``cannot_certify`` in :func:`chunk_states`). Mode labels do not matter. A
``chunk-imported`` fact (``{scope, chunk, source: "status-box", imported_at}``,
written by the MG2 migration) is ``done`` too, tagged ``imported``. Until a plan
is migrated, each ticked ``## Status`` box reads exactly as such a fact would —
in memory, nothing written (MG1).

**Retracted** is a ``chunk-retracted`` fact naming this plan's scope, a chunk
and the fact that certified it, by name or by span: that fact no longer certifies that chunk, and
the chunk says so in its ``reason`` while it stays open. Only that pair is
withdrawn — the fact's other chunks stay done, and a later fact naming the
chunk certifies it again. A box read in memory has no fact to retract.

**dropped** is a frontmatter declaration, hand-written on purpose and never
inferred: a block sequence under ``dropped:`` whose items read ``- <id>:
<reason>`` (``<id>`` as the plan prints it, ``Chunk 02`` or ``02``). The reason
is required.

**Authority fails closed** (``architecture.md`` § Direction): what cannot be
read leaves a chunk ``open``, which keeps every gate armed, and says why in its
``reason``. An unreadable ``dropped:`` entry drops nothing; a review fact whose
blocking findings cannot all be read certifies nothing; an anchor git cannot
place completes nothing. A plan file that cannot be read answers with one open
:data:`UNREADABLE_PLAN` entry rather than the empty mapping, which would read as
finished, and a chunk heading the parser rejects is an open entry of its own
rather than an absence. Both are ``synthetic``: they keep :func:`is_finished`
false, but they are not chunk ids, so :func:`current_chunks` and
:func:`chunk_proposal` never hand one out.

**Cost (NF1).** :func:`chunk_states` is called on every Stop. It makes no
network call and never walks the branch's or the base's whole history: its
subprocesses are one ``git merge-base --is-ancestor`` per distinct anchor, run
only for a fact that could still certify an open chunk, memoized per call — so
a store holding no such fact costs no subprocess at all — and, for a spanning
fact while a chunk is open, one first-parent ``git log`` of that fact's own
interval (two for a placed dirty-tree fact: its committed part, and the commits
descending from its dispatch commit, where its verbatim commit is looked for),
memoized per interval; a refused spanning fact's interval is read too, so the
chunks it would have carried say why they did not. A merge in such an interval
adds, per merged-in tip, one ``merge-base --is-ancestor`` against the plan's
base (resolved once per call), a first-parent ``rev-list`` bounded by the
base's commits since the tip when the base holds it, and one log of the side
it brought in (:class:`_Spans`). Following a ``verify-resolutions`` line back
reads the store, never git; each review on it costs what its own anchor does.
Only an anchor the first
probe refuses pays more: one ``for-each-ref`` per call to place the claimed
branches, one further probe per anchor against a remote tracking ref or the
base, and on the base, for an anchor that is its review's own ``base_commit``,
one first-parent ``rev-list`` bounded by the base's commits since it, memoized
per anchor — and, for a dirty-tree fact refused there, one ``--ancestry-path``
log and a ``rev-list`` per commit carrying its reviewed tree. Pinned by call in
``tests/test_plan_status.py`` (``TestNoGitWalk``) and
``tests/test_chunk_state_table.py`` (rows G1, G2).
That is also why precedence follows cost: an import (fact or box) answers
first, then ``dropped:``, and a review fact only for a chunk those leave open —
so a chunk both ticked and reviewed reads ``done, imported`` with no fact cited.
"""

from __future__ import annotations

import heapq
import re
from collections import deque
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Iterable, Iterator, Literal

from . import (
    buildplan_refs, change_fragments, core, coverage, coverage_algebra, dispositions, evidence,
    gitstate, plan_index, work_unit,
)

if TYPE_CHECKING:
    # For readers only: a runtime import would close a cycle, because
    # plan_lifecycle imports release_readiness, which imports gates, which
    # imports this module.
    from . import plan_lifecycle

State = Literal["open", "done", "dropped"]

#: How a review fact came to name a chunk (:func:`_route`). ``subject`` is a
#: whole-plan proposal's scoped ``(Chunk N)`` commit subject, and ``proposal``
#: is a path (or a proposal that did not record which).
Route = Literal["proposal", "subject", "declared", "span", "unrecorded"]

#: The routes that are the builder's own words: ``--chunks``, a scoped commit
#: subject, a span's scoped subject. A chunk certified by one of these was
#: named on purpose, so the out-of-order flag expects it and the Stop-path
#: deferral does not question it. What remains (``proposal``, ``unrecorded``)
#: is the code's own naming, which is how a path a chunk merely touched once
#: certified it (#1141). The one answer to "was this the builder's naming?":
#: every reader asks :attr:`ChunkState.named_by_builder`.
BUILDER_ROUTES: "frozenset[Route]" = frozenset({"declared", "subject", "span"})

#: How a commit subject names the chunk it carries, as every surface tells a
#: builder to write it: the plan's scope, and the chunk in brackets
#: (:func:`_subject_chunks` reads it).
CHUNK_SUBJECT_FORM = "<type>(<scope>): … (Chunk <id>)"

#: Frontmatter key declaring chunks the plan will not build.
DROPPED_KEY = "dropped"

#: The fact kind the MG2 migration writes for a ticked ``## Status`` box.
IMPORTED_KIND = "chunk-imported"

#: The fact kind ``plan retract`` writes: ``{scope, chunk, fact_id, reason,
#: retracted_at}`` withdraws one fact's certification of one chunk. A fact is
#: never edited, so a wrong certification is answered by a new fact; it can
#: only reopen a chunk, never close one.
RETRACTED_KIND = "chunk-retracted"

#: The key :func:`chunk_states` answers under when the plan file itself cannot
#: be read — one open entry, so the answer is "not finished" rather than the
#: empty mapping a plan with no chunks gives.
UNREADABLE_PLAN = "?"

#: Resolution dispositions that clear a blocking finding — the values
#: ``dispositions.finding_state`` returns for a passing ``resolution`` fact,
#: an inherited-baseline waiver among them.
_PASSING = dispositions.RESOLVED_STATES

#: Review modes whose proposal also counts the chunks a commit subject names;
#: ``chunk`` proposes by diff alone (:func:`chunk_proposal`).
_WHOLE_PLAN_MODES = frozenset({"final", "cumulative"})

_DROPPED_ID_RE = re.compile(r"^\w+(?:\.\w+)*$")


@dataclass(frozen=True)
class ChunkState:
    """One chunk's answer.

    ``fact_id`` and ``date`` (``YYYY-MM-DD``) name the fact that certified a
    ``done`` chunk; both are ``None`` for a box read in memory, which no fact
    backs yet. ``imported`` marks a ``done`` that came from a box, as a
    ``chunk-imported`` fact or in memory. ``reason`` is the declared reason for
    a ``dropped`` chunk; for an ``open`` one it says why something that looked
    like an answer was not one (an unreadable ``dropped:`` entry, a review that
    names the chunk but cannot certify it, an unparseable heading); for a
    ``done`` one a review fact certified it says how that fact came to name it
    (:func:`_route`: the proposal's path or commit, ``--chunks``, a span, or
    that the fact predates the record), derived from the fact alone, with no
    git. ``None`` for a plain open chunk and a done one from an import or a
    box. ``route`` is that route's kind (:data:`Route`), and
    :attr:`named_by_builder` is the one reading of it the out-of-order line
    and the Stop-path deferral turn on.

    ``ahead_of`` is, for a chunk ``done`` by a review fact, the earliest open
    chunk before it in plan order, else ``None``. Advice: out of order is
    legitimate for a delegated chunk, and no gate reads it.

    ``synthetic`` marks an entry that is not a chunk of the plan but stands in,
    open, for what could not be read — the :data:`UNREADABLE_PLAN` key and a
    ``?L<line>`` key per rejected heading. Its key is not a chunk id: never name
    it in a fact or a dispatch. It keeps the plan unfinished.
    """

    state: State
    fact_id: str | None = None
    date: str | None = None
    imported: bool = False
    reason: str | None = None
    synthetic: bool = False
    route: "Route | None" = None
    ahead_of: str | None = None

    @property
    def named_by_builder(self) -> bool:
        """Whether a review certified this chunk by the builder's own words
        (:data:`BUILDER_ROUTES`)."""
        return self.route in BUILDER_ROUTES


# ---------------------------------------------------------------------------
# The plan: chunk ids, scope, branches, dropped declarations
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Plan:
    chunks: tuple[str, ...]  # ids as the plan prints them, plan order
    unparsed: tuple[tuple[str, str], ...]  # (key, heading) rejected headings
    scope: str | None
    branch: str | None  # the integration branch, argv-safe
    branches: tuple[str, ...]  # integration + working branches, argv-safe
    dropped: dict[str, str]  # normalized id -> reason
    dropped_faults: dict[str, str]  # normalized id -> why its entry is unreadable
    dropped_plan_faults: tuple[str, ...]  # why the declaration, or an entry naming no chunk, dropped nothing
    ticked: frozenset[str]  # normalized ids of ticked Status boxes


def _norm(chunk_id: object) -> str:
    return buildplan_refs._normalize_chunk_id(str(chunk_id))


def _ref_token(value: str | None) -> str | None:
    """A frontmatter branch name fit for a git argv, else ``None``.

    The one guard every frontmatter token reaching git passes: a value opening
    with ``-`` would be read as an option (the exposure ``gitstate.is_object_id``
    documents for ids).
    """
    return value if value and not value.startswith("-") else None


def _read_plan(content: str) -> _Plan:
    chunks: list[str] = []
    seen: set[str] = set()
    in_fence = False
    for line in content.splitlines():
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        heading = buildplan_refs._CHUNK_HEADING_RE.match(stripped)
        if heading and _norm(heading.group(1)) not in seen:
            seen.add(_norm(heading.group(1)))
            chunks.append(heading.group(1))

    ticked: set[str] = set()
    for checked, text in plan_index.iter_status_section_items(content):
        chunk_id = buildplan_refs._chunk_id_from_item_text(text)
        if chunk_id is None:
            continue
        if _norm(chunk_id) not in seen:
            # A roster entry with no heading is still a chunk of this plan.
            seen.add(_norm(chunk_id))
            chunks.append(chunk_id)
        if checked:
            ticked.add(_norm(chunk_id))

    unparsed = tuple(
        (f"?L{line_num}", text)
        for line_num, text in buildplan_refs._unparsed_chunk_headings(content)
    )

    fm = plan_index.frontmatter_lines(content) or []
    _present, scope = plan_index.parse_build_plan_frontmatter_scope(content)
    branch = _ref_token(plan_index.parse_build_plan_frontmatter_branch(content))
    working = work_unit._working_branches(fm) or ()
    branches = tuple(dict.fromkeys(b for b in (branch, *map(_ref_token, working)) if b))
    dropped, faults, plan_faults = _read_dropped(fm, seen)
    return _Plan(
        tuple(chunks), unparsed, scope, branch, branches, dropped, faults, plan_faults,
        frozenset(ticked),
    )


def _read_dropped(
    fm: list[str], chunk_ids: "set[str]"
) -> tuple[dict[str, str], dict[str, str], tuple[str, ...]]:
    """``(dropped, faults, plan_faults)`` from the frontmatter's ``dropped:`` block.

    One form: a block sequence of ``- <id>: <reason>``, ``<id>`` normalized as
    every chunk id is (``Chunk 02`` and ``2`` both name ``02``). Nothing that
    cannot be read drops anything, and each such case says why: an item whose
    id reads but whose reason is empty is reported against that chunk; a
    declaration the sequence reader cannot read whole, an item naming no id
    this reader reads, and an id that is no chunk of the plan are reported
    against every chunk, because none of them can be pinned to one.
    ``chunk_ids`` are the plan's normalized ids.
    """
    status, items = core.read_block_sequence("\n".join(fm), DROPPED_KEY)
    if status == core.YAML_UNPARSEABLE:
        return {}, {}, (
            f"`{DROPPED_KEY}:` is declared in a shape this reader does not parse — "
            f"write a block of `- <id>: <reason>` items — so it drops nothing",
        )
    dropped: dict[str, str] = {}
    faults: dict[str, str] = {}
    plan_faults: list[str] = []
    for item in items:
        raw_id, colon, reason = item.partition(":")
        written = core.unquote_scalar(raw_id.strip())
        chunk_id = _norm(written)
        reason = core.unquote_scalar(reason.strip())
        if not _DROPPED_ID_RE.match(chunk_id):
            plan_faults.append(
                f"`{DROPPED_KEY}:` entry `{item}` names no chunk id "
                f"(write `- <id>: <reason>`), so it drops nothing"
            )
            continue
        if chunk_id not in chunk_ids:
            plan_faults.append(
                f"`{DROPPED_KEY}:` names {written}, which is not a chunk of this plan"
            )
            continue
        if not colon or not reason:
            faults[chunk_id] = (
                f"`{DROPPED_KEY}:` entry for {written} gives no reason "
                f"(write `- {written}: <reason>`), so it drops nothing"
            )
            continue
        dropped[chunk_id] = reason
    return dropped, faults, tuple(plan_faults)


# ---------------------------------------------------------------------------
# Facts
# ---------------------------------------------------------------------------


def _store(facts: object) -> dict:
    """The ``read_facts`` result, or an empty store for anything else."""
    return facts if isinstance(facts, dict) else {"facts": []}


def fact_chunks(body: dict) -> list[str]:
    """The chunk ids a review fact names, by the reader rule the plan's fact
    shape fixes — the rule every reader of the field is to take from here.

    ``chunks`` when present, else ``[chunk]`` when ``chunk`` is set, else
    ``[]``. A ``chunks`` that is not a list names nothing.
    """
    chunks = body.get("chunks")
    if chunks is not None:
        if not isinstance(chunks, list):
            return []
        return [str(c) for c in chunks if isinstance(c, (str, int)) and str(c).strip()]
    chunk = body.get("chunk")
    if isinstance(chunk, (str, int)) and str(chunk).strip():
        return [str(chunk)]
    return []


def declares_no_chunk(body: dict) -> bool:
    """Whether a review fact says it completes no chunk (``--chunks none``): an
    empty set the builder declared. An empty set the code proposed says only
    that nothing named a chunk, and a span may still credit one."""
    return body.get("chunks") == [] and body.get("chunks_declared") is True


def retractions(store: dict, scope: "str | None") -> dict[tuple[str, str], str]:
    """``(fact id, normalized chunk id) → reason`` for this scope's
    ``chunk-retracted`` facts. An entry missing its fact id, chunk or reason
    withdraws nothing: what cannot be read must not reopen a chunk on a guess
    either, and the writer refuses all three."""
    if not scope:
        return {}
    pairs: dict[tuple[str, str], str] = {}
    for fact in evidence.facts_of_kind(store, RETRACTED_KIND):
        body = fact.get("body") or {}
        fact_id, chunk, reason = body.get("fact_id"), body.get("chunk"), body.get("reason")
        if body.get("scope") != scope or not all(
            isinstance(v, str) and v.strip() for v in (fact_id, chunk, reason)
        ):
            continue
        pairs.setdefault((fact_id, _norm(chunk)), reason.strip())
    return pairs


def _date(value: object) -> str | None:
    return value[:10] if isinstance(value, str) and len(value) >= 10 else None


def _blocking_clear(store: dict, review_ids: list[str]) -> dict[str, str | None]:
    """review id → ``None`` when every blocking finding is resolved, else why not.

    The rule is ``dispositions.census``'s; this adds only the read-it-all check:
    a review whose ``counts.blocking`` exceeds the blocking findings census
    could read (one with no ``fid`` is skipped there) certifies nothing.
    """
    if not review_ids:
        return {}
    report = dispositions.census(store, review_ids=review_ids)
    if report.get("status") != "ok":
        return {rid: "its findings could not be read" for rid in review_ids}
    verdicts: dict[str, str | None] = {}
    bodies = {
        f.get("id"): f.get("body") or {} for f in evidence.facts_of_kind(store, "review")
    }
    for review in report.get("reviews", []):
        rid = review.get("review_id")
        blocking = [r for r in review.get("rows", []) if r.get("severity") == "blocking"]
        open_ids = [r["fid"] for r in blocking if r.get("state") not in _PASSING]
        counts = (bodies.get(rid) or {}).get("counts")
        declared = counts.get("blocking") if isinstance(counts, dict) else None
        if open_ids:
            verdicts[rid] = f"blocking {', '.join(open_ids)} not resolved"
        elif isinstance(declared, int) and declared > len(blocking):
            verdicts[rid] = "a blocking finding carries no id, so its resolution cannot be read"
        else:
            verdicts[rid] = None
    for rid in review_ids:
        verdicts.setdefault(rid, "its findings could not be read")
    return verdicts


def _resolve_base(repo_dir: Path, content: str) -> tuple[str | None, str | None]:
    """``(base ref, cause)`` for the plan whose frontmatter is in ``content``:
    the plan's ``base:`` (``origin/<b>`` preferred over ``<b>``), else the
    repo's integration base. A declared ``base:`` that resolves to no ref is a
    cause, never a fallback to the repo's base, which would answer for a
    different interval as though it were this one. Exactly one of the two is
    ``None``."""
    declared_base = _ref_token(plan_index.parse_build_plan_frontmatter_base(content))
    if declared_base:
        base = next(
            (r for r in (f"origin/{declared_base}", declared_base)
             if coverage._git_ref_exists(repo_dir, r)),
            None,
        )
        if base is None:
            return None, f"the plan's `base: {declared_base}` names no ref in this clone"
        return base, None
    base, why = coverage.repo_base_branch(repo_dir)
    if base is None:
        return None, why or "no base branch resolves"
    return base, None


@dataclass(frozen=True)
class _Placement:
    """Where a plan's claimed branches are, asked once per :func:`chunk_states`
    call and only after a probe by name refused (:class:`_Reachability`)."""

    remote_refs: tuple[str, ...]  # tracking refs of claimed branches present only on a remote
    gone: bool  # no claimed branch is on any local or remote ref
    base: str | None  # the base a gone plan's commits are placed on, when it resolves
    base_cause: str | None  # why no base resolves, for the reason a chunk left open prints


class _Reachability:
    """Whether an anchor is in the history of the plan's branches, memoized per
    anchor. Answers ``None`` when it is, else the reason it is not.

    The claimed branches are probed by name first, so the common path costs one
    ``merge-base --is-ancestor`` per anchor and nothing else (NF1). Only when
    every name refuses is git asked, once per call, where those branches are:
    a branch present only on a remote is probed by its tracking ref, and a plan
    whose claimed branches are all gone is probed against its base — which is
    where a merged branch's commits went once ``/prawduct:pr`` deleted it, and
    the case that read every chunk of a merged plan as open (#1065).

    On the base path an anchor that is its own review's ``base_commit`` is
    refused only when it is on the base's FIRST-PARENT history: the fork point
    of a review dispatched before the branch's first commit is there, held by
    the base before the review ran, so finding it says nothing about a merge.
    A dirty-tree review's ``base_commit`` is the branch HEAD the tree sat on,
    which a merge commit brings in through its second parent; that anchor is
    accepted (#1079). A dirty-tree review dispatched before the branch's first
    commit is anchored at the fork point itself, on the first-parent history;
    it is accepted when the nearest commit carrying its reviewed tree, verbatim,
    on a first-parent chain from the anchor (:func:`_verbatim_chain`, the commit
    :class:`_Spans` reads) reached the base only through a merge
    (:meth:`_merged_verbatim`). A fast-forward puts the branch's commits
    on the first-parent history too, so there such an anchor still reads as a
    fork point — open, failing closed. When git cannot answer either question
    the anchor is refused, and the reason says git failed.

    :meth:`holder` names the ref that held an accepted anchor, which is where
    a dirty-tree review's verbatim commit is looked for (:class:`_Spans`).
    """

    def __init__(self, repo_dir: Path, plan: _Plan, content: str):
        self._repo_dir = repo_dir
        self._plan = plan
        self._content = content
        self._memo: dict[str, bool] = {}
        self._holder: dict[str, str] = {}
        self._placement: _Placement | None = None

    def _probe(self, anchor: str, target: str) -> bool:
        return (
            evidence.run_git(self._repo_dir, "merge-base", "--is-ancestor", anchor, target)[0]
            == 0
        )

    def _first_held(self, anchor: str, refs: "tuple[str, ...]") -> bool:
        held = next((r for r in refs if self._probe(anchor, r)), None)
        if held is not None:
            self._holder[anchor] = held
        return held is not None

    def _merged_verbatim(self, anchor: str, tree: str, base: str) -> "bool | str":
        """Whether the commit carrying the reviewed ``tree`` verbatim — the end
        of :func:`_verbatim_chain` from ``anchor``, the commit :class:`_Spans`
        reads too — reached ``base`` only through a merge; or, when git fails,
        the failure. It is how a dirty-tree review dispatched before the
        branch's first commit — anchored at the fork point, which the base held
        all along — still shows its work merged: the commit carrying the
        reviewed tree is the branch's, and off the base's first-parent history."""
        commits = _log_commits(self._repo_dir, "--ancestry-path", f"{anchor}..{base}")
        if isinstance(commits, str):
            return commits
        chain = _verbatim_chain(commits, anchor, tree)
        if not chain:
            return False
        answer = first_parent_answer(self._repo_dir, chain[-1].sha, base)
        return answer if isinstance(answer, str) else not answer

    def holder(self, anchor: str) -> "str | None":
        """The ref an accepted ``anchor`` was found on, else ``None``."""
        return self._holder.get(anchor)

    def placement(self) -> _Placement:
        if self._placement is None:
            refs = gitstate.branch_refs(self._repo_dir, self._plan.branches)
            if refs is None:
                # Git could not say where the branches are: not evidence they are
                # gone (``gitstate.local_branches``), so no fallback is taken.
                self._placement = _Placement((), False, None, None)
            elif not refs:
                base, cause = _resolve_base(self._repo_dir, self._content)
                self._placement = _Placement((), True, base, cause)
            else:
                remote = tuple(r for r in sorted(refs) if not r.startswith("refs/heads/"))
                self._placement = _Placement(remote, False, None, None)
        return self._placement

    def __call__(self, anchor: str, body: "dict | None" = None) -> str | None:
        """``None`` when ``anchor`` is placed, else why not. ``body`` is the
        review fact's: its ``base_commit`` says whether the anchor is where the
        reviewed interval began, and a dirty-tree fact's ``head_tree`` is what
        can still show such an anchor's work merged."""
        body = body or {}
        fork_point = body.get("base_commit")
        names = " or ".join(f"`{b}`" for b in self._plan.branches)
        if anchor not in self._memo:
            self._memo[anchor] = self._first_held(anchor, self._plan.branches)
        if self._memo[anchor]:
            return None
        where = self.placement()
        if where.remote_refs:
            key = f"remote:{anchor}"
            if key not in self._memo:
                self._memo[key] = self._first_held(anchor, where.remote_refs)
            return None if self._memo[key] else f"its commit is not on {names}"
        if not where.gone:
            return f"its commit is not on {names}"
        if where.base is None:
            return f"{names} is on no local or remote branch, and {where.base_cause}"
        key = f"base:{anchor}"
        if key not in self._memo:
            self._memo[key] = self._probe(anchor, where.base)
        if not self._memo[key]:
            return (
                f"its commit is not on `{where.base}` ({names} is on no local or remote "
                "branch, so the base it merged into is asked)"
            )
        if anchor == fork_point:
            first = f"first-parent:{anchor}"
            if first not in self._memo:
                self._memo[first] = first_parent_answer(self._repo_dir, anchor, where.base)
            answer = self._memo[first]
            if isinstance(answer, str):
                return f"its commit could not be placed on `{where.base}`: {answer}"
            tree = body.get("head_tree")
            merged = answer and (
                not gitstate.is_object_id(body.get("head_commit"))
                and gitstate.is_object_id(tree)
                and self._merged_verbatim(anchor, tree, where.base)
            )
            if isinstance(merged, str):
                return f"its commit could not be placed on `{where.base}`: {merged}"
            if answer and not merged:
                return (
                    f"its commit is the review's own base commit, which is on `{where.base}`'s "
                    "first-parent history, so the base held it before the review ran"
                )
        self._holder[anchor] = where.base
        return None


def _verbatim_chain(after: "list[_Commit]", start: str, tree: str) -> "list[_Commit]":
    """The first-parent chain from ``start`` (exclusive) to the nearest commit
    in ``after`` whose tree is ``tree``, else ``[]`` — a non-merge commit
    preferred, so a merge carrying the same tree does not stand in for the
    branch's commit. The one answer to "which commit holds a review's tree,
    verbatim": :class:`_Spans` reads the chain, :meth:`_Reachability._merged_verbatim`
    asks whether its last commit reached the base through a merge."""
    children: dict[str, list[_Commit]] = {}
    for commit in sorted(after, key=lambda c: len(c.parents) > 1):
        if commit.parents:
            children.setdefault(commit.parents[0], []).append(commit)
    frontier: list[tuple[str, list[_Commit]]] = [(start, [])]
    seen = {start}
    while frontier:
        nxt: list[tuple[str, list[_Commit]]] = []
        for sha, chain in frontier:
            for child in children.get(sha, ()):
                if child.sha in seen:
                    continue
                seen.add(child.sha)
                if child.tree == tree:
                    return [*chain, child]
                nxt.append((child.sha, [*chain, child]))
        frontier = nxt
    return []


def first_parent_answer(repo_dir: Path, anchor: str, base: str) -> "bool | str":
    """Whether ``anchor`` — known to be in ``base``'s history — is on its
    first-parent chain: there before any merge brought it, rather than brought
    in by one; or, when git fails, the failure, so a refusal can say it could
    not place the anchor rather than that the base held it.

    ``rev-list --first-parent anchor..base`` walks from the base down to the
    first commit ``anchor`` reaches; the anchor is on the chain exactly when
    that last commit's first parent is the anchor (or nothing is listed: the
    base is the anchor). The walk is bounded by the base's commits since the
    anchor, never its whole history."""
    rc, out, err = evidence.run_git(
        repo_dir, "rev-list", "--first-parent", "--parents", f"{anchor}..{base}"
    )
    if rc != 0:
        detail = (err or "").strip().splitlines()
        return f"`git rev-list --first-parent {anchor[:12]}..{base}` failed ({detail[0] if detail else f'exit {rc}'})"
    lines = out.splitlines()
    if not lines:
        return True
    last = lines[-1].split()
    return len(last) > 1 and last[1] == anchor


def on_first_parent(repo_dir: Path, anchor: str, base: str) -> bool:
    """:func:`first_parent_answer` as a refusal: a git failure answers yes,
    because authority fails closed. A review anchored at its own
    ``base_commit`` proves a merge only when this is false (#1079);
    ``plan_lifecycle`` asks the same question of the same anchors, so this is
    the one place it is answered."""
    return first_parent_answer(repo_dir, anchor, base) is not False


class _IntervalGraph:
    """The commits ``floor..tops`` in memory, answering what git would about
    ancestry inside them — for a caller with a question per merge, which is too
    many to spawn git for each.

    Bounded by the interval, so a commit missing here is one ``floor`` reaches.
    Where that leaves an answer unsettled, :meth:`first_parent_range` says so
    rather than guessing. With no ``floor`` it holds all of ``tops``' history,
    and nothing is unsettled."""

    def __init__(self, floor: "str | None", commits: "list[_Commit]"):
        self._floor = floor
        self._commits = {c.sha: c for c in reversed(commits)}  # parents first
        self._depth: dict[str, int] = {}  # greater than every loaded ancestor's
        self._above = {floor} if floor else set()  # what has the floor among its ancestors
        for commit in self._commits.values():
            self._depth[commit.sha] = 1 + max(
                (self._depth.get(p, 0) for p in commit.parents), default=0
            )
            if any(p in self._above for p in commit.parents):
                self._above.add(commit.sha)

    def holds(self, shas: "Iterable[str]") -> bool:
        return all(s in self._commits for s in shas)

    def oldest(self, shas: "set[str]") -> "list[str]":
        """``shas`` less any that descends from another: a common ancestor of
        these is one of them all, and git pays for each it is handed."""
        below: set[str] = set()  # what has one of ``shas`` among its ancestors
        for sha, commit in self._commits.items():
            if any(p in below or p in shas for p in commit.parents):
                below.add(sha)
        return sorted(shas - below)

    def first_parent_range(self, exclude: str, tip: str) -> "list[_Commit] | None":
        """``git log --first-parent exclude..tip``: ``tip``'s first-parent line
        down to the first commit ``exclude`` reaches by any parent. ``None``
        when the line leaves the interval first and ``exclude`` does not
        descend from the floor: which older commits it reaches is not here.

        ``exclude``'s ancestors are visited deepest first and only down to the
        depth of the commit being asked about, so a side costs the commits
        since its fork."""
        out: list[_Commit] = []
        reached = {exclude}
        frontier = [(-self._depth[exclude], exclude)] if exclude in self._commits else []
        sha: "str | None" = tip
        while sha is not None and sha not in reached:
            commit = self._commits.get(sha)
            if commit is None:
                return out if self._floor is None or exclude in self._above else None
            while frontier and -frontier[0][0] > self._depth[sha]:
                for parent in self._commits[heapq.heappop(frontier)[1]].parents:
                    if parent not in reached:
                        reached.add(parent)
                        if parent in self._commits:
                            heapq.heappush(frontier, (-self._depth[parent], parent))
            if sha in reached:
                break
            out.append(commit)
            sha = commit.parents[0] if commit.parents else None
        return out


#: Per repo, the interval reads this process has made: a session start asks for
#: every live plan's states several times over. Keys are commit ids, which never
#: change meaning. :data:`_READ_FAILED` marks a repo git could not read, so a read
#: that times out is paid once and not once per review; what was already
#: answered stays answered, so one process never gives two answers.
_INTERVAL_READS: "dict[Path, dict[tuple[str, ...], object]]" = {}
_READ_FAILED = ("failed",)

#: How many times :meth:`_Spans._with_merged` steps its read further back before
#: it reads all the history there is. Each step settles one more level of sides
#: merged inside older sides, for one ``merge-base`` and one read. Never a call
#: per merge, at any count: that is what the reads replace.
_DEEPER_READS = 16


class _Spans:
    """Which chunks a review fact's own interval carries a commit for — the
    span half of ``done`` (#1082, owner ruling 2026-10-27), asked by
    :func:`chunk_states` only for a fact the cheap answers leave able to
    certify an open chunk.

    A commit carries a chunk only by its SUBJECT: one carrying the plan's scope
    and the chunk (:func:`_subject_chunks`, the certifying rule,
    ``<type>(<scope>): … (Chunk N)``). Touching a Deliverables path carries
    nothing — a path says what a commit changed, never whose work it was, and
    crediting by path certified unbuilt chunks three ways (a path two chunks
    list, a commit merged in from the base, a commit labelled for another
    chunk).

    Only the branch's own commits count, so the interval is read along FIRST
    parents: ``base_commit..head_commit`` with ``--first-parent``, which drops
    whatever a merge of the base brought in; for a dirty-tree fact,
    ``base_commit..dispatch_commit`` likewise, then the first-parent chain from
    ``dispatch_commit`` to the first commit whose tree is the fact's
    ``head_tree`` — the reviewed tree, committed verbatim (a non-merge commit
    preferred, so a merge carrying the same tree does not stand in for the
    branch's commit). A tree edited again before it was committed was not the
    tree reviewed, so that part carries nothing. The interval is the fact's,
    never the branch's, so it reads the same after the merge deletes the
    branch. A fact whose ``base_commit`` is not a commit id (and that
    :func:`chunk_states` gives no extended base, :func:`_extended_reviews`),
    whose interval git cannot list, or — dirty-tree — whose anchor's holding
    ref is unknown carries nothing.

    A merge on those first parents brings in either the base's work or the
    branch's own: a delegate's branch merged with ``--no-ff`` puts the
    delegate's ``(Chunk N)`` commit on the merge's second parent (#1199). The
    two are told apart by the merged-in tip: the base's own work is on the
    base's FIRST-PARENT history (:func:`first_parent_answer`), where a
    delegate's tip never is — not before the plan merges (it is not in the
    base at all), and not after (it reached the base through a merge). So a
    merged-in parent the base does not hold on its first parents adds that
    side's own first-parent commits (``first..tip``, expanded the same way); a
    base merge adds nothing, as before. The base is the plan's
    (:func:`_resolve_base`); when it resolves to no ref, or git cannot answer,
    the side carries nothing — naming fewer keeps the chunk open.

    One :func:`_log_commits` per distinct interval, memoized per call. An
    interval holding a merge adds the plan's base resolved once and two reads
    of the interval (:meth:`_read_interval`), kept for the process; its merges
    then cost no git call each, because a repo that works by merging has
    thousands in an interval and a call for each held a session start past the
    host's hook limit. A side that forked before the interval began moves the
    read back to where it forked; only :data:`_DEEPER_READS` steps, or histories
    with no common commit, read back to the start.
    """

    def __init__(self, repo_dir: Path, plan: _Plan, content: str):
        self._repo_dir = repo_dir
        self._plan = plan
        self._content = content
        self._logs: dict[tuple[str, ...], "list[_Commit] | None"] = {}
        self._reads = _INTERVAL_READS.setdefault(Path(repo_dir).resolve(), {})
        self._base: "tuple[str | None] | None" = None

    def _log(self, *revs: str) -> "list[_Commit] | None":
        if revs not in self._logs:
            commits = _log_commits(self._repo_dir, *revs)
            self._logs[revs] = None if isinstance(commits, str) else commits
        return self._logs[revs]

    def _plan_base(self) -> "str | None":
        """The commit the plan's base is at, else ``None``."""
        if self._base is None:
            ref = _resolve_base(self._repo_dir, self._content)[0]
            sha = None
            if ref is not None:
                rc, out, _err = evidence.run_git(
                    self._repo_dir, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"
                )
                sha = out if rc == 0 and gitstate.is_object_id(out) else None
            self._base = (sha,)
        return self._base[0]

    def _read_interval(
        self, floor: "str | None", merges: "list[str]", base: str
    ) -> "tuple[_IntervalGraph, frozenset[str]] | None":
        """``floor..merges`` as a graph, and the base's first-parent line above
        ``floor`` (all of both with no ``floor``); ``None`` when git cannot list
        either, now or earlier in this process."""
        # A read of everything takes every ref, so one serves every interval.
        key = ("read", floor, base, *merges) if floor else ("read all", base)
        held = self._reads.get(key)
        if held is None or not (floor or held[0].holds(merges)):  # type: ignore[index]
            if _READ_FAILED in self._reads:
                return None
            commits = _log_commits(
                self._repo_dir, "--topo-order", "--no-show-signature", *(() if floor else ("--all",)),
                files=False,
                stdin="".join(f"{r}\n" for r in [*merges, *([f"^{floor}"] if floor else [])]),
            )
            rc, line, _err = (1, "", "") if isinstance(commits, str) else evidence.run_git(
                self._repo_dir, "rev-list", "--first-parent", f"{floor}..{base}" if floor else base
            )
            if isinstance(commits, str) or rc != 0:
                self._reads[_READ_FAILED] = None
                return None
            self._reads[key] = (_IntervalGraph(floor, commits), frozenset(line.split()))
        return self._reads[key]  # type: ignore[return-value]

    def _with_merged(self, commits: "list[_Commit]", floor: str) -> "list[_Commit]":
        """``commits``, an interval starting at ``floor``, and for each merge
        among them (and among what they add) the branch's own commits its other
        parents brought in. What cannot be read is left out, since whose work
        a merge brought in then cannot be told: ``commits`` alone when the base
        cannot, the sides already settled when a read further back cannot."""
        merges = [c.sha for c in commits if len(c.parents) > 1]
        base = self._plan_base() if merges else None
        if base is None:
            return commits
        key = ("expanded", floor, base, *(c.sha for c in commits))
        if key not in self._reads:
            self._reads[key] = self._expand_from(commits, merges, floor, base)
        return self._reads[key]  # type: ignore[return-value]

    def _expand_from(
        self, commits: "list[_Commit]", merges: "list[str]", floor: str, base: str
    ) -> "list[_Commit]":
        """:meth:`_with_merged`'s answer: read from ``floor``, stepping back
        while a side forked earlier leaves something unsettled."""
        out: list[_Commit] = commits
        start: "str | None" = floor
        for step in range(_DEEPER_READS + 2):
            read = self._read_interval(start, merges, base)
            if read is None:
                break
            out, unsettled = self._expand(commits, *read)
            if not unsettled:
                break
            # A side forked before the read's start. Every unsettled first
            # parent descends from this older commit, so a read from it
            # settles them; with none, or out of steps, read everything.
            older = None
            if step < _DEEPER_READS:
                rc, sha, err = evidence.run_git(
                    self._repo_dir, "merge-base", "--octopus", str(start), *read[0].oldest(unsettled)
                )
                if rc == 0 and gitstate.is_object_id(sha):
                    older = sha
                elif rc != 1 or err.strip():  # git failed; a quiet 1 is "no common commit"
                    self._reads[_READ_FAILED] = None
                    break
            start = older
        return out

    def _expand(
        self, commits: "list[_Commit]", graph: _IntervalGraph, base_line: "frozenset[str]"
    ) -> "tuple[list[_Commit], set[str]]":
        """``commits`` and the sides their merges brought in, with the first
        parents ``graph`` could not settle, whose sides are left out."""
        out: list[_Commit] = []
        unsettled: set[str] = set()
        seen: set[str] = set()
        queue = deque(commits)
        while queue:
            commit = queue.popleft()
            if commit.sha in seen:
                continue
            seen.add(commit.sha)
            out.append(commit)
            for tip in commit.parents[1:]:
                if tip in base_line:
                    continue
                side = graph.first_parent_range(commit.parents[0], tip)
                if side is None:
                    unsettled.add(commit.parents[0])
                else:
                    queue.extend(side)
        return out, unsettled

    def carried(
        self, body: dict, holder: "str | None", base: "str | None" = None
    ) -> "set[str]":
        """The normalized ids of the chunks ``body``'s interval carries a
        commit for. ``holder`` is the ref the fact's anchor was found on;
        ``base``, when given, stands in for an unrecorded ``base_commit``
        (:func:`_extended_reviews`)."""
        base = body.get("base_commit") if base is None else base
        head = body.get("head_commit")
        head_tree = body.get("head_tree")
        if not gitstate.is_object_id(base) or not gitstate.is_object_id(head_tree):
            return set()
        if gitstate.is_object_id(head):
            commits = self._log("--first-parent", f"{base}..{head}")
        else:
            dispatch = body.get("dispatch_commit")
            if not gitstate.is_object_id(dispatch) or holder is None:
                return set()
            before = [] if dispatch == base else self._log("--first-parent", f"{base}..{dispatch}")
            after = self._log("--ancestry-path", f"{dispatch}..{holder}")
            if before is None or after is None:
                return set()
            commits = [*before, *_verbatim_chain(after, dispatch, head_tree)]
        if not commits:
            return set()
        commits = self._with_merged(commits, base)
        return _subject_chunks((c.subject for c in commits), self._plan.scope, self._plan.chunks)


def _extended_reviews(reviews: "list[dict]", fact: dict) -> "list[dict] | None":
    """The reviews ``fact``'s interval extends, nearest first, when it records
    no ``base_commit`` — else ``None`` (it extends none, or the line cannot be
    followed to a review that records one).

    A ``verify-resolutions`` pass over a dirty-tree review records no
    ``base_commit``: the writer copies the prior's ``head_commit``, and a
    dirty-tree review has none (#1191). Its interval starts at a tree no commit
    holds, so its commits are counted from where that tree was built: the
    nearest review's anchor (:func:`evidence.review_anchor`). The commit then
    carries work both intervals reviewed, so the span is the line's — every
    review on it must certify too (:func:`chunk_states` asks). The link is
    ``coverage_algebra.prior_review`` — the one rule ``critic_mode.review_chain``
    and the verify roll-call follow too: the review a verify pass recorded as
    its anchor, else the newest review recorded before it whose ``head_tree``
    is its ``base_tree``; followed back through reviews recording no
    ``base_commit`` to the first that does. A ``base_tree`` that is not an
    object id names no tree a commit could hold, so the line ends there, as it
    does at an anchor the store does not hold. ``reviews`` is the store's
    review facts in store order. The steps and the walk's end are
    ``coverage_algebra.walk_links``': a walk that ends before a review
    recording a commit (no link, or a revisit on a malformed cycle) is a line
    that cannot be followed to a commit, so no line."""
    line: list[dict] = []
    for current in coverage_algebra.walk_links(reviews, fact):
        if current is not fact:
            line.append(current)
        body = current.get("body") or {}
        if gitstate.is_object_id(body.get("base_commit")):
            return line or None
        if not gitstate.is_object_id(body.get("base_tree")):
            return None
    return None


# ---------------------------------------------------------------------------
# The answers
# ---------------------------------------------------------------------------


def _route(body: dict, norm_id: str, by_norm: "dict[str, str]") -> "tuple[Route, str]":
    """How a review fact came to name a chunk, as ``(kind, text)`` for the
    ``done`` row: read off the fact alone (``chunks_declared``,
    ``chunks_proposed``, ``chunks_evidence``), never recomputed with git.

    A proposal never names outside itself, so a chunk outside
    ``chunks_proposed`` was declared whatever ``chunks_declared`` says: on a
    fact from before that field, and on an inconsistent store holding
    ``False`` there. Inside it, a fact without the field cannot say which.

    A chunk whose evidence records a commit was named by that commit's scoped
    subject (``subject``), the builder's words, even where a path also
    proposed it: the proposal records commits only for chunks the subject walk
    kept (:func:`chunk_proposal`)."""
    def shown(ids: object) -> str:
        return ", ".join(by_norm.get(_norm(c), str(c)) for c in ids or []) or "none"

    if not isinstance(body.get("chunks"), list) or not isinstance(body.get("chunks_proposed"), list):
        return "unrecorded", "named; route not recorded (fact predates chunks_proposed)"
    proposed = {_norm(c) for c in body.get("chunks_proposed") or []}
    declared = body.get("chunks_declared")
    if norm_id not in proposed:
        return "declared", (
            f"named by --chunks, outside the proposal ({shown(body.get('chunks_proposed'))})"
        )
    if declared is True:
        return "declared", "named by --chunks (in the proposal)"
    if declared is None:
        return "unrecorded", (
            "named; whether by --chunks or the proposal is not recorded (fact predates #1141)"
        )
    # Read defensively: `chunk_states` never raises, and a hand-edited store
    # can hold what the dispatch's validator would have refused.
    evidence_map = body.get("chunks_evidence") if isinstance(body.get("chunks_evidence"), dict) else {}
    entry = next((v for k, v in evidence_map.items() if _norm(k) == norm_id), None)
    entry = entry if isinstance(entry, dict) else {}
    paths = [p for p in entry.get("paths") or [] if isinstance(p, str)] if isinstance(entry.get("paths"), list) else []
    commits = [c for c in entry.get("commits") or [] if isinstance(c, str)] if isinstance(entry.get("commits"), list) else []
    more = entry.get("paths_more")
    if commits:
        return "subject", f"named by commit {commits[0]}'s scoped subject"
    if paths:
        extra = f" (+{more} more)" if isinstance(more, int) and not isinstance(more, bool) and more > 0 else ""
        return "proposal", f"named by its proposal: path `{paths[0]}`{extra}"
    return "proposal", "named by its proposal; what proposed it is not recorded"


def chunk_states(plan_path: Path, facts: object, *, repo_dir: Path) -> dict[str, ChunkState]:
    """Each chunk's :class:`ChunkState`, keyed by the id the plan prints, in plan order.

    ``facts`` is an ``evidence.read_facts`` result. ``repo_dir`` is the work
    tree git runs in for the reachability probe. A plan with no chunks answers
    ``{}``; an unreadable plan answers ``{UNREADABLE_PLAN: open}``; each heading
    the chunk parser rejects adds an open entry keyed ``?L<line>``. Those two
    are ``synthetic`` (:class:`ChunkState`). Never raises; never walks the
    branch's history and never calls :func:`built_chunks` — a span reads only
    the interval its own fact records (module docstring, NF1).
    """
    try:
        content = Path(plan_path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return {
            UNREADABLE_PLAN: ChunkState("open", reason=f"plan unreadable ({exc})", synthetic=True)
        }
    plan = _read_plan(content)
    store = _store(facts)

    states: dict[str, ChunkState] = {}
    by_norm: dict[str, str] = {}
    plan_fault = "; ".join(plan.dropped_plan_faults) or None
    for chunk_id in plan.chunks:
        by_norm[_norm(chunk_id)] = chunk_id
        states[chunk_id] = ChunkState(
            "open", reason=plan.dropped_faults.get(_norm(chunk_id)) or plan_fault
        )

    def still_open(norm_id: str) -> bool:
        key = by_norm.get(norm_id)
        return key is not None and states[key].state == "open"

    def note(norm_id: str, why: str) -> None:
        key = by_norm[norm_id]
        if states[key].reason is None:
            states[key] = ChunkState("open", reason=why)

    # The answers that cost nothing come first, so the reachability probe below
    # runs only for a chunk they leave open (NF1). Imports: a `chunk-imported`
    # fact, then — MG1 — a box not yet migrated, read exactly as the fact MG2
    # would write, in memory. Then the hand-written `dropped:` declaration.
    retracted = retractions(store, plan.scope)

    def withdrawn(fact_id: str, norm_id: str, what: str, how: str = "names it") -> bool:
        reason = retracted.get((fact_id, norm_id))
        if reason is None:
            return False
        note(norm_id, f"{what} {fact_id} {how}, but it was retracted: {reason}")
        return True

    if plan.scope:
        for fact in evidence.facts_of_kind(store, IMPORTED_KIND):
            body = fact.get("body") or {}
            if body.get("scope") != plan.scope or not isinstance(fact.get("id"), str):
                continue
            n = _norm(body.get("chunk")) if body.get("chunk") is not None else None
            if n is not None and still_open(n) and not withdrawn(fact["id"], n, "import"):
                states[by_norm[n]] = ChunkState(
                    "done",
                    fact["id"],
                    _date(body.get("imported_at")) or _date(fact.get("ts")),
                    imported=True,
                )
    for n in plan.ticked:
        if still_open(n):
            states[by_norm[n]] = ChunkState("done", imported=True)
    for n, reason in plan.dropped.items():
        if still_open(n):
            states[by_norm[n]] = ChunkState("dropped", reason=reason)

    if plan.scope:
        # Review facts: scope and chunks first (free), census next (no git), the
        # reachability probe last and only for a fact that would certify. A
        # fact certifies the chunks it names, then — for chunks still open —
        # those its interval carries a commit for (`_Spans`), but only when it
        # is an edge the coverage algebra composes: chunk state never spans an
        # interval the coverage gate rejects (#1082).
        candidates = []
        spanning = []
        reviews = evidence.facts_of_kind(store, "review")
        for fact in reviews:
            body = fact.get("body") or {}
            if body.get("scope") != plan.scope or not isinstance(fact.get("id"), str):
                continue
            named = [
                n for n in dict.fromkeys(_norm(c) for c in fact_chunks(body))
                if still_open(n) and not withdrawn(fact["id"], n, "review")
            ]
            if named:
                candidates.append((fact, body, named))
            if not declares_no_chunk(body) and coverage_algebra.review_edges([fact]):
                spanning.append((fact, body))
        if not any(still_open(n) for n in by_norm):
            spanning = []
        # A spanning fact recording no `base_commit` spans from the reviews it
        # extends, and only when each of them certifies too (#1191). Store
        # walk only, no git; their census joins the one below.
        extends = {
            f["id"]: _extended_reviews(reviews, f)
            for f, b in spanning if not gitstate.is_object_id(b.get("base_commit"))
        }
        verdicts = _blocking_clear(store, list(dict.fromkeys(
            [f["id"] for f, _b, _n in candidates] + [f["id"] for f, _b in spanning]
            + [str(p.get("id")) for line in extends.values() for p in line or ()]
        )))
        reachable = _Reachability(Path(repo_dir), plan, content)

        def cannot_certify(fact: dict, body: dict) -> "str | None":
            """Why ``fact`` certifies nothing, else ``None`` — the one rule both
            the naming and the span answer take, so a refusal added here binds
            both. Order is cost: the census (no git) first, the probe last."""
            blocked = verdicts.get(fact["id"])
            if blocked is not None:
                return blocked
            if not plan.branches:
                return "the plan declares no `branch:` its commit could be on"
            # A dirty-tree review records no `head_commit`; its
            # `dispatch_commit` is the anchor (critic_consolidate's prior-fact
            # rule). Such a review certifies the chunks it NAMES once that
            # commit is in the branch's history; that the reviewed TREE was
            # committed is the Stop gate's coverage verdict to carry. A span is
            # stricter, because it certifies chunks nobody named: its
            # uncommitted part counts only once committed verbatim (`_Spans`).
            anchor = evidence.review_anchor(body)
            if not gitstate.is_object_id(anchor):
                return "it records no commit to place"
            return reachable(anchor, body)

        for fact, body, named in candidates:
            targets = [n for n in named if still_open(n)]
            if not targets:
                continue
            why = cannot_certify(fact, body)
            if why is not None:
                for n in targets:
                    note(n, f"review {fact['id']} names it, but {why}")
                continue
            for n in targets:
                kind, text = _route(body, n, by_norm)
                states[by_norm[n]] = ChunkState(
                    "done", fact["id"], _date(fact.get("ts")), reason=text, route=kind,
                )

        def line_refusal(line: "list[dict]") -> "str | None":
            """Why a review ``line`` an extended span stands on certifies
            nothing, else ``None``: each must be an edge and certify, by the
            one rule (``cannot_certify``)."""
            for prior in line:
                pid = prior.get("id")
                if not isinstance(pid, str) or not coverage_algebra.review_edges([prior]):
                    return f"the review it extends, {pid}, is no edge the coverage algebra composes"
                if declares_no_chunk(prior.get("body") or {}):
                    return f"the review it extends, {pid}, was declared to complete no chunk"
                prior_why = cannot_certify(prior, prior.get("body") or {})
                if prior_why is not None:
                    return f"the review it extends, {pid}, certifies nothing: {prior_why}"
            return None

        spans = _Spans(Path(repo_dir), plan, content)
        for fact, body in spanning:
            if not any(still_open(n) for n in by_norm):
                break
            why = cannot_certify(fact, body)
            anchor = evidence.review_anchor(body)
            holder = None if why else reachable.holder(anchor)
            extended_base = None
            line = extends.get(fact["id"])
            if line:
                extended_base = evidence.review_anchor(line[0].get("body"))
                why = why or line_refusal(line)
            carried = spans.carried(body, holder, extended_base)
            for n in sorted(carried):
                if not still_open(n):
                    continue
                if why is not None:
                    note(n, f"review {fact['id']}'s interval carries its commit, but {why}")
                elif not withdrawn(fact["id"], n, "review", "carries its commit in its interval"):
                    states[by_norm[n]] = ChunkState(
                        "done", fact["id"], _date(fact.get("ts")),
                        reason="by span: its review's interval carries a commit whose subject "
                        "names the chunk",
                        route="span",
                    )

    for key, heading in plan.unparsed:
        states[key] = ChunkState(
            "open",
            reason=f"{buildplan_refs.UNPARSED_HEADING_MARKER}: `{heading}` is not a chunk "
            "heading the parser reads, so it cannot be certified — fix the heading",
            synthetic=True,
        )
    # Out of order, flagged (#1198): one pass over plan order and the states
    # just computed, no git. A box or an import is a hand claim on a retiring
    # path, so only a review-certified chunk is flagged.
    earliest_open: "str | None" = None
    for key in list(plan.chunks):
        st = states[key]
        if st.state == "open" and earliest_open is None:
            earliest_open = key
        elif st.state == "done" and st.fact_id and not st.imported and earliest_open is not None:
            states[key] = replace(st, ahead_of=earliest_open)
    return states


def ahead_of_line(chunk_id: str, st: ChunkState) -> "str | None":
    """The advice printed under a ``done`` row with an open chunk before it,
    worded by its route: the builder's own words
    (:attr:`ChunkState.named_by_builder`) make out of order expected, a path
    proposal or an unrecorded route does not. ``None`` when the row is in order."""
    if st.ahead_of is None:
        return None
    retract = f"`prawduct-hook plan retract {chunk_id} --all --reason …`"
    if st.named_by_builder:
        how = {"declared": "named by --chunks", "subject": "by its scoped subject"}.get(
            st.route or "", "by span"
        )
        return (
            f"done ahead of open chunk {st.ahead_of} ({how}) — expected when chunks are built "
            f"out of order; if {chunk_id}'s work is not built, {retract}"
        )
    return f"done ahead of open chunk {st.ahead_of} — if chunk {chunk_id}'s work is not built, {retract}"


def done_chunks_touched(
    plan_path: Path, states: "dict[str, ChunkState]", paths: "Iterable[str]", *, repo_dir: Path,
) -> "list[tuple[str, str]]":
    """``(chunk id, certifying fact id)`` for each chunk ``done`` by a review
    fact whose Deliverables cover one of ``paths``, in plan order — the path
    rule's one home (:func:`_deliverable_chunks`, every owner credited, since
    this names chunks to look at and certifies nothing). ``[]`` when the plan
    cannot be read."""
    try:
        content = Path(plan_path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    done = [k for k, st in states.items() if st.state == "done" and st.fact_id and not st.imported]
    if not done:
        return []
    hit = _deliverable_chunks(
        content, done, _read_plan(content).chunks, paths, _read_worktree(Path(repo_dir)),
        certifying=False,
    ).chunks
    return [(k, states[k].fact_id) for k in done if _norm(k) in hit]


@dataclass(frozen=True)
class RetractionTarget:
    """:func:`retraction_target`'s answer.

    ``status`` is ``"ok"`` (write it), ``"already"`` (this pair is already
    withdrawn; write nothing) or a refusal code — ``no-scope``,
    ``unknown-chunk``, ``box-import``, ``not-certified``, ``unknown-fact``,
    ``other-scope``, ``not-named`` — with ``detail`` saying why and what to do.
    ``chunk`` is the id as the plan prints it, ``fact_id`` the fact to withdraw.
    """

    status: str
    detail: str
    scope: "str | None" = None
    chunk: "str | None" = None
    fact_id: "str | None" = None


def retraction_target(
    plan_path: Path, facts: object, chunk: str, fact_id: "str | None" = None, *, repo_dir: Path
) -> RetractionTarget:
    """Whether ``fact_id``'s certification of ``chunk`` can be withdrawn, and
    the exact pair to record — the one check ``plan retract`` writes behind.

    ``fact_id`` omitted: the fact that certifies the chunk now, by name or by
    span. Given: a ``review`` or ``chunk-imported`` fact of this plan's scope
    that names the chunk — the chunk need not read ``done`` (a fact blocked
    today may certify tomorrow, once its blocker resolves) — or the review fact
    certifying it by span now; a span that does not certify it today cannot be
    withdrawn ahead of time. A chunk whose ``## Status`` box is
    ticked is refused whatever the fact: the box certifies it in memory after
    any withdrawal, so unticking it comes first. ``fact_id`` omitted on a chunk
    whose certification is already withdrawn answers ``already``, so a re-run
    is idempotent.
    """
    try:
        content = Path(plan_path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return RetractionTarget("unknown-chunk", f"the plan cannot be read ({exc})")
    plan = _read_plan(content)
    if not plan.scope:
        return RetractionTarget(
            "no-scope", "the plan declares no `scope:`, so no fact certifies its chunks"
        )
    states = chunk_states(plan_path, facts, repo_dir=repo_dir)
    key = next(
        (k for k, st in states.items() if not st.synthetic and _norm(k) == _norm(chunk)), None
    )
    if key is None:
        return RetractionTarget(
            "unknown-chunk", f"`{chunk}` is not a chunk of this plan", plan.scope
        )
    state = states[key]
    store = _store(facts)
    if _norm(key) in plan.ticked:
        # Read after every fact (MG1), a ticked box re-certifies the chunk
        # whatever is withdrawn, and a later `import-status --apply` would mint
        # an import no retraction names.
        return RetractionTarget(
            "box-import",
            f"chunk {key}'s `## Status` box is ticked, and a ticked box certifies it "
            "whatever fact is withdrawn — untick the box first",
            plan.scope, key, fact_id,
        )
    withdrawn = [fid for (fid, n) in retractions(store, plan.scope) if n == _norm(key)]
    if fact_id is None:
        if state.fact_id is None and withdrawn:
            return RetractionTarget(
                "already",
                f"chunk {key} is {state.state}; its certification by {', '.join(withdrawn)} "
                "is already retracted",
                plan.scope, key, withdrawn[-1],
            )
        if state.fact_id is None:
            return RetractionTarget(
                "not-certified",
                f"chunk {key} is {state.state} and no fact certifies it, so there is "
                "nothing to retract (name one with `--fact` to withdraw it before it can certify)",
                plan.scope, key,
            )
        fact_id = state.fact_id
    fact = next(
        (f for kind in ("review", IMPORTED_KIND) for f in evidence.facts_of_kind(store, kind)
         if f.get("id") == fact_id),
        None,
    )
    if fact is None:
        return RetractionTarget(
            "unknown-fact",
            f"no review or chunk-imported fact `{fact_id}` is in the evidence store",
            plan.scope, key, fact_id,
        )
    body = fact.get("body") or {}
    if body.get("scope") != plan.scope:
        return RetractionTarget(
            "other-scope",
            f"`{fact_id}` is a fact of scope `{body.get('scope')}`, not this plan's "
            f"`{plan.scope}`, so it certifies nothing here",
            plan.scope, key, fact_id,
        )
    named = (
        fact_chunks(body) if fact.get("kind") == "review"
        else ([str(body["chunk"])] if body.get("chunk") is not None else [])
    )
    # A recorded retraction of this pair already proves the fact certified the
    # chunk, so it answers first: once a span pair is withdrawn the chunk is
    # open and the span test below can no longer see it.
    if (fact_id, _norm(key)) in retractions(store, plan.scope):
        return RetractionTarget(
            "already", f"`{fact_id}`'s certification of chunk {key} is already retracted",
            plan.scope, key, fact_id,
        )
    # A fact certifies a chunk it names, or one its interval carries while it
    # is the fact certifying it now (`chunk_states`' span answer).
    by_span = state.state == "done" and state.fact_id == fact_id
    if _norm(key) not in {_norm(c) for c in named} and not by_span:
        return RetractionTarget(
            "not-named",
            f"`{fact_id}` does not name chunk {key} (it names "
            f"{', '.join(named) or 'no chunk'}) and does not certify it by its interval, "
            "so it certifies nothing to retract",
            plan.scope, key, fact_id,
        )
    return RetractionTarget("ok", "", plan.scope, key, fact_id)


def retraction_plan(
    plan_path: Path, facts: object, chunk: str, *, repo_dir: Path
) -> "list[RetractionTarget] | RetractionTarget":
    """Every pair ``plan retract <chunk> --all`` writes, in the order to write
    them — the answer, not a walker — or the one :class:`RetractionTarget`
    that refuses (or says ``already``). It only reads, so nothing is half
    written by the planning.

    1. :func:`retraction_target` with no fact, once, for its refusals: a ticked
       box refuses first. Its ``already`` (withdrawn, nothing certifying now)
       is the answer only when steps 2 and 3 find nothing left to withdraw.
    2. Every ``review`` and ``chunk-imported`` fact of the plan's scope that
       names the chunk and is not yet withdrawn for it. Each must answer
       ``ok``. A blocked fact naming it is taken too, since it certifies once
       its blocker resolves.
    3. Then, with those pairs added to an in-memory copy of the store, while
       the chunk still reads ``done`` (by a span, since every naming fact is
       withdrawn), that fact is added and the states re-read. The loop is
       bounded by the store's review facts and stops on a repeated fact or a
       refusal.
    """
    first = retraction_target(plan_path, facts, chunk, None, repo_dir=repo_dir)
    # `already` and `not-certified` describe the chunk NOW; a blocked fact that
    # names it still certifies once its blocker resolves, so step 2 runs for
    # both, and `first` is the answer only when it finds nothing.
    if first.status not in ("ok", "already", "not-certified"):
        return first
    scope, key = first.scope, first.chunk
    store = _store(facts)
    withdrawn = {fid for (fid, n) in retractions(store, scope) if n == _norm(key)}
    planned: list[RetractionTarget] = []
    for kind in ("review", IMPORTED_KIND):
        for fact in evidence.facts_of_kind(store, kind):
            body = fact.get("body") or {}
            fid = fact.get("id")
            if body.get("scope") != scope or not isinstance(fid, str) or fid in withdrawn:
                continue
            names = (
                fact_chunks(body) if kind == "review"
                else ([str(body["chunk"])] if body.get("chunk") is not None else [])
            )
            if _norm(key) not in {_norm(c) for c in names} or fid in {t.fact_id for t in planned}:
                continue
            target = retraction_target(plan_path, facts, key, fid, repo_dir=repo_dir)
            if target.status == "already":
                continue
            if target.status != "ok":
                return target
            planned.append(target)

    def with_planned() -> dict:
        synthetic = [
            {"schema": evidence.SCHEMA_VERSION, "kind": RETRACTED_KIND, "id": f"planned-{i}",
             "ts": "", "actor": {},
             "body": {"scope": scope, "chunk": key, "fact_id": t.fact_id, "reason": "planned"}}
            for i, t in enumerate(planned)
        ]
        return {**store, "facts": [*(store.get("facts") or []), *synthetic]}

    bound = len(evidence.facts_of_kind(store, "review")) + 1
    for _ in range(bound):
        augmented = with_planned()
        state = chunk_states(plan_path, augmented, repo_dir=repo_dir).get(key)
        if state is None or state.state != "done" or not state.fact_id:
            break
        if state.fact_id in {t.fact_id for t in planned}:
            break
        target = retraction_target(plan_path, augmented, key, state.fact_id, repo_dir=repo_dir)
        if target.status != "ok":
            return target
        planned.append(target)
    if not planned:
        return first
    return planned


def is_finished(
    plan_path: Path,
    facts: object,
    *,
    repo_dir: Path,
    states: "dict[str, ChunkState] | None" = None,
) -> bool:
    """Every entry ``done`` or ``dropped``. A plan with no chunks is finished;
    a synthetic entry (always open) keeps it unfinished.

    ``states`` is this plan's :func:`chunk_states` answer when the caller
    already holds it, so the walk is not run twice.
    """
    if states is None:
        states = chunk_states(plan_path, facts, repo_dir=repo_dir)
    return all(s.state != "open" for s in states.values())


def current_chunks(
    plan_path: Path,
    facts: object,
    *,
    repo_dir: Path,
    states: "dict[str, ChunkState] | None" = None,
) -> list[str]:
    """The ``open`` chunk ids, in plan order — synthetic entries left out.

    So a plan can be unfinished with no current chunk: when all that is open is
    an unreadable plan or a rejected heading. "Finished" is :func:`is_finished`'s
    question, never ``not current_chunks(...)``. ``states`` as for
    :func:`is_finished`.
    """
    if states is None:
        states = chunk_states(plan_path, facts, repo_dir=repo_dir)
    return [k for k, s in states.items() if s.state == "open" and not s.synthetic]


# ---------------------------------------------------------------------------
# Deliverables paths, the diff proposal, and the `built` tag
# ---------------------------------------------------------------------------


def _path_shaped(token: str) -> bool:
    if not token or any(ch.isspace() for ch in token):
        return False
    return "/" in token or bool(re.search(r"\.[A-Za-z][A-Za-z0-9]{0,7}$", token))


def deliverable_paths(content: str, chunk_id: str) -> list[str]:
    """The backticked paths in a chunk's ``**Deliverables:**`` field, in order.

    Only that field: the section is located by the one chunk-section walk, and
    a later field label (``**Tests:**`` …) ends it. ``path::symbol``,
    ``path:line`` and ``file.ext:name`` reduce to the path. A token is path-shaped when it has a
    ``/`` or a file extension — no git is asked.
    """
    section = buildplan_refs._chunk_section_lines(content, chunk_id)
    paths: list[str] = []
    in_field = False
    for _line_num, line in section.lines:
        label = buildplan_refs._chunk_field_label(line)
        if label is not None:
            in_field = label in ("deliverables", "delivers")
        if not in_field:
            continue
        for match in buildplan_refs._BUILD_PLAN_PATH_RE.finditer(line):
            path = buildplan_refs._ref_path_part(match.group(1))
            if _path_shaped(path) and path not in paths:
                paths.append(path)
    return paths


def _touches(deliverables: list[str], changed: "set[str]") -> bool:
    """Whether a changed path is a deliverable, or under a deliverable directory.

    A directory matches what is under it only when it has two or more segments
    (``plugin/lib/backlog/``): a one-segment token (``.prawduct/``, ``tests/``)
    names a whole tree, and in a Deliverables bullet it is prose about that
    tree — matching it would read every governance write as this chunk's work.
    """
    for path in deliverables:
        bare = path.rstrip("/")
        if path in changed or bare in changed:
            return True
        if bare.count("/") >= 1 and any(c.startswith(bare + "/") for c in changed):
            return True
    return False


#: Reads a repo-relative path's text at one tree; ``None`` when it cannot.
_ReadAt = Callable[[str], "str | None"]


def _read_at(repo_dir: Path, treeish: str) -> _ReadAt:
    """A reader of paths at ``treeish``, a commit, ref or tree id."""
    def read(rel: str) -> "str | None":
        rc, out, _err = evidence.run_git(repo_dir, "show", f"{treeish}:{rel}", strip=False)
        return out if rc == 0 else None
    return read


def _read_worktree(repo_dir: Path) -> _ReadAt:
    def read(rel: str) -> "str | None":
        try:
            return (repo_dir / rel).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return None
    return read


def _work_paths(changed: "set[str]", read: _ReadAt) -> "set[str]":
    """``changed`` less each change fragment that, read at the tree the caller
    judges, is still the stub ``plan new`` mints
    (:func:`change_fragments.is_unwritten_stub`). The stub lands in the plan's
    first commit while a plan's change-record chunk lists the fragment under
    Deliverables, so without this the plan commit reads as that chunk built.
    A fragment that cannot be read at that tree (deleted, or git failed) is
    left out too: on the certifying path that names fewer chunks, which fails
    closed. Every other path stands. Both readers of "which chunks have work"
    — :func:`built_report` and :func:`chunk_proposal` — ask here."""
    def scaffold(rel: str) -> bool:
        if not change_fragments.is_fragment_path(rel):
            return False
        text = read(rel)
        return text is None or change_fragments.is_unwritten_stub(text)
    return {p for p in changed if not scaffold(p)}


@dataclass(frozen=True)
class ChunkProposal:
    """:func:`chunk_proposal`'s answer: the chunks, in plan order, and notes
    for the dispatch to print — each one a reason the proposal named fewer
    than a reader might expect. Advice: no gate reads the notes."""

    chunks: "list[str]"
    notes: "tuple[str, ...]" = ()
    #: Open chunks a path alone proposed while an earlier open chunk was left
    #: out (the plan-order rule), as the plan prints them, in plan order.
    withheld: "tuple[str, ...]" = ()
    #: Every open chunk whose Deliverables cover a changed path, before either
    #: certifying rule (one owner, plan order): the Stop-path deferral's
    #: question, "does this work touch an open chunk?", is wider than which
    #: chunks a review may name.
    touched: "tuple[str, ...]" = ()
    #: Per proposed chunk, what named it: ``{"paths": [<=3], "paths_more": n,
    #: "commits": [<=3 12-char ids]}`` — the paths that proposed it and the
    #: commits whose scoped subject did. Recorded at dispatch, because the route
    #: costs a git walk to recompute.
    evidence: "dict[str, dict]" = field(default_factory=dict)
    #: In a whole-plan mode, the open chunks not proposed, in plan order, when a
    #: review can certify the plan's chunks at all (it declares a ``scope:`` and
    #: a ``branch:``). A whole-plan dispatch with no ``--chunks`` asks about
    #: them (critic_consolidate): naming fewer than the builder meant is how
    #: built work came to be archived as uncertified (#1261).
    left_out: "tuple[str, ...]" = ()
    #: Whether the builder's words named these chunks, for the fact's
    #: ``chunks_declared`` when the dispatch passed no ``--chunks``. ``False``
    #: for a proposal this function derives. A ``verify-resolutions`` pass's
    #: proposal is the review it verifies, so it carries that fact's value,
    #: ``None`` included (critic_consolidate's verify proposal).
    declared: "bool | None" = False


def propose_chunks(
    plan_path: Path,
    facts: object,
    diff_paths: "list[str] | set[str]",
    mode: str,
    *,
    repo_dir: Path | None = None,
    since: "str | None" = None,
    head_tree: "str | None" = None,
    head: "str | None" = None,
) -> list[str]:
    """:func:`chunk_proposal`'s chunk list alone, for a caller that prints nothing."""
    return chunk_proposal(
        plan_path, facts, diff_paths, mode, repo_dir=repo_dir, since=since, head_tree=head_tree, head=head,
    ).chunks


def chunk_proposal(
    plan_path: Path,
    facts: object,
    diff_paths: "list[str] | set[str]",
    mode: str,
    *,
    repo_dir: Path | None = None,
    since: "str | None" = None,
    head_tree: "str | None" = None,
    head: "str | None" = None,
) -> ChunkProposal:
    """The chunks a review dispatched in ``mode`` proposes to name (ST8).

    A mode sets a review's depth, never its reach: every mode proposes only
    chunks there is work for, because the proposal is what the fact names when
    the builder declares nothing, a named chunk is certified (beside what the
    fact's span certifies, ``methodology/planning.md`` "Chunk state"), and a
    certified chunk is never reviewed again. The path and subject halves are
    :func:`_deliverable_chunks` and :func:`_subject_chunks`; a span applies the
    subject half alone. A path proposal is a NAME the dispatch prints for the
    builder to keep or narrow with ``--chunks`` before the fact is written — the
    ruling that took path credit from spans kept naming as it was — so it stays,
    with its two certifying rules (:func:`_deliverable_chunks`): one owner, and
    plan order. Under plan order a path proposes a chunk only while every open
    chunk before it is proposed too, in every mode, and a chunk it holds back is
    in ``withheld`` with a note; a chunk a scoped subject names is kept out of
    order, so the subject walk runs first. ``touched`` is every open chunk the
    work covers before either rule, and ``evidence`` what named each proposed
    chunk.

    ``chunk`` mode: the open chunks whose Deliverables paths intersect
    ``diff_paths`` (repo-relative; a deliverable directory matches what is
    under it), less a change fragment still the ``plan new`` stub
    (:func:`_work_paths`), less what the one-owner and plan-order rules hold
    back. ``head_tree`` is the full id of the tree
    ``diff_paths`` ends at, which is where a fragment is read; without one,
    the working tree.
    ``final`` / ``cumulative``: those, and the open chunks a commit subject in
    the review's own commit range names (``since..head``, ``head`` the checkout a
    dispatch reviews, else the plan's branch; ``since`` being the
    interval's base commit; from the plan's base when the caller has none)
    — so a mid-plan ``final`` names nothing built before its interval, while
    the boundary ``cumulative``, whose interval starts at the merge-base, spans
    every chunk built so far, including one whose Deliverables name no path
    and which reads as built only by its subject. When the plan declares
    ``scope:``, only a subject carrying that scope counts here, never
    :func:`built_report`'s fallback to every subject: another plan's
    ``Chunk N`` on the branch would certify this plan's. Never
    :func:`built_report`'s path rule either: a later chunk's Deliverable that
    an earlier commit touched reads as built there before anyone builds it. A
    touch inside the review's interval is already the diff's answer. When git
    cannot say, the diff's answer stands alone: naming fewer leaves a chunk
    open, which keeps every gate armed — and a note says so, as one does for a
    chunk only an unscoped subject names. A chunk left out whose Deliverables
    are all bare names (:func:`_bare_only`) is noted in those modes, because
    only a subject can find it. Any other mode proposes nothing.
    ``repo_dir`` defaults to the work tree that holds the plan's
    ``.prawduct/``.

    Only the whole-plan modes walk git (one ``git log``), and they are asked
    only at a review's dispatch; ``chunk`` mode is also asked on the Stop path
    (``critic_mode.extension_deferral_owed``) and stays walk-free: it reads at
    most one file per changed fragment path.
    """
    if mode != "chunk" and mode not in _WHOLE_PLAN_MODES:
        return ChunkProposal([])
    if repo_dir is None:
        repo_dir = _repo_of(Path(plan_path))
    repo_dir = Path(repo_dir)
    open_ids = current_chunks(plan_path, facts, repo_dir=repo_dir)
    try:
        content = Path(plan_path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ChunkProposal([])
    if head_tree is None:
        read = _read_worktree(repo_dir)
    elif gitstate.is_object_id(head_tree):
        read = _read_at(repo_dir, head_tree)
    else:
        read = lambda _rel: None  # noqa: E731 — never a git argv; every fragment unreadable, naming fewer
    notes: list[str] = []
    # The subject walk runs first: a chunk a scoped subject names is kept
    # whatever the plan order, and the plan-order rule must know which.
    by_words: set[str] = set()
    walk: "_BranchWalk | str | None" = None
    if mode in _WHOLE_PLAN_MODES and open_ids:
        walk = _walk_branch(Path(plan_path), repo_dir, since, head)
        if isinstance(walk, str):
            notes.append(
                f"no chunk named only by a commit subject is proposed: {walk}"
            )
        elif walk is not None:
            by_words = {c for c in open_ids if _norm(c) in walk.scoped_named}
            unscoped = [
                c for c in open_ids
                if c not in by_words and _norm(c) in walk.all_named
            ]
            if unscoped:
                notes.append(
                    f"chunk(s) {', '.join(unscoped)} not proposed: a commit subject names "
                    f"them without this plan's scope `{walk.plan.scope}` "
                    f"(`<type>({walk.plan.scope}): …`), and an unscoped subject may be "
                    "another plan's; pass --chunks if they are this plan's work"
                )
    by_path = _deliverable_chunks(
        content, open_ids, _read_plan(content).chunks, (str(p) for p in diff_paths), read,
        kept_by_words=by_words,
    )
    proposed = by_words | {c for c in open_ids if _norm(c) in by_path.chunks}
    withheld = [c for c in open_ids if _norm(c) in by_path.withheld]
    for c in withheld:
        path, gap = by_path.withheld[_norm(c)]
        notes.append(
            f"chunk {c} not proposed: this diff touches `{path}`, which only chunk {c}'s "
            f"Deliverables cover, but chunk {gap} is earlier in the plan, still open and not "
            f"in this review, so the touch cannot say it was {c}'s work. "
            + (
                f"A scoped `(Chunk {c})` commit subject or `--chunks {c}` names it"
                if mode in _WHOLE_PLAN_MODES
                # A `chunk` review walks no commit subjects, so only the
                # declaration reaches its proposal.
                else f"`--chunks {c}` names it"
            )
        )
    # Whole-plan modes only: a `chunk` review mid-plan has every later, unbuilt
    # chunk open, and would note each one on every dispatch.
    for c in open_ids if mode in _WHOLE_PLAN_MODES else ():
        if c in proposed or c in withheld:
            continue
        bare = _bare_only(deliverable_paths(content, c), repo_dir)
        if bare:
            notes.append(
                f"chunk {c} not proposed: its Deliverables name only bare file names "
                f"({', '.join(f'`{b}`' for b in bare)}), which no path in the diff can equal "
                "and the record lint does not check — write them from the repo root, or "
                "pass --chunks if it is this review's work"
            )
    # A shared path names no chunk; say so when it is why an open owner was left out.
    for path, owners in by_path.shared.items():
        left_out = [c for c in owners if c in open_ids and c not in proposed]
        if left_out:
            notes.append(
                f"`{path}` proposes none of chunk(s) {', '.join(owners)}: each lists it under "
                "Deliverables, so a touch cannot say whose work it is — a scoped "
                "`(Chunk N)` subject or --chunks names "
                f"{'it' if len(left_out) == 1 else 'them'}"
            )
    chunks = [c for c in open_ids if c in proposed]
    plan = _read_plan(content)
    left_out: tuple[str, ...] = ()
    if mode in _WHOLE_PLAN_MODES and plan.scope and plan.branches:
        left_out = tuple(c for c in open_ids if c not in proposed)
    commits = walk.scoped_commits if isinstance(walk, _BranchWalk) else {}
    evidence = {}
    for c in chunks:
        paths = by_path.paths.get(_norm(c), [])
        evidence[c] = {
            "paths": paths[:3],
            "paths_more": max(0, len(paths) - 3),
            "commits": [sha[:12] for sha in commits.get(_norm(c), [])[:3]] if c in by_words else [],
        }
    return ChunkProposal(
        chunks,
        tuple(notes),
        withheld=tuple(withheld),
        touched=tuple(c for c in open_ids if _norm(c) in by_path.touched),
        evidence=evidence,
        left_out=left_out,
    )


def names_every_open_chunk(plan_path: Path, facts: object, *, repo_dir: Path) -> bool:
    """Whether a ``cumulative`` of the whole checkout would name every open chunk:
    the commits from the plan's base to HEAD name each in a subject or touch a
    path only it lists.

    The boundary's question (``critic_mode``, #1268), asked of the proposal and
    not of :func:`built_chunks`, whose render rule credits every owner of a
    touched path, so a file two chunks list would read the unbuilt one as built.
    A proposal holds real chunk ids only, so an open entry that is not a chunk
    (an unreadable heading) answers ``False``. Walks git; ``False`` when git
    or the plan cannot answer."""
    walk = _walk_branch(Path(plan_path), Path(repo_dir), head="HEAD")
    if not isinstance(walk, _BranchWalk):
        return False
    states = chunk_states(Path(plan_path), facts, repo_dir=Path(repo_dir))
    open_entries = [k for k, st in states.items() if st.state == "open"]
    if not open_entries:
        return False
    proposal = chunk_proposal(
        Path(plan_path), facts, walk.changed, "cumulative", repo_dir=Path(repo_dir), head="HEAD"
    )
    return set(open_entries) <= set(proposal.chunks)


def _bare_only(deliverables: "list[str]", repo_dir: Path) -> "list[str]":
    """``deliverables`` when every one is a bare name (no ``/``) naming no file
    at the repo root, else ``[]``. Such a chunk can be found only by a commit
    subject naming it: a diff path is repo-relative, and a root-level file is
    the one bare name that is also a path (#1081)."""
    if deliverables and all("/" not in d and not (repo_dir / d).exists() for d in deliverables):
        return deliverables
    return []


def _repo_of(plan_path: Path) -> Path:
    for parent in plan_path.resolve().parents:
        if parent.name == ".prawduct":
            return parent.parent
    return plan_path.resolve().parent


# A subject CARRIES a chunk in one of four anchored forms, in any case — never a
# mention anywhere in it ("…carried to Chunk 04" is prose), and, outside brackets,
# digits-and-dots only, so "close Chunk work" names no id. `chunk 01:` (the id then a colon) is a
# form because `<scope> chunk 01: …` is how products write it (#1081). Which
# subjects count has two answers, by what a wrong one costs. A review proposal,
# which certifies, counts only subjects carrying the plan's scope when it
# declares one — as `<type>(<scope>):` or as the subject's first word — because
# another plan's `Chunk N` on the branch must not certify this plan's. The render tag counts a scoped plan's
# scoped subjects too, but when none carries the scope (scope tags are a
# convention, and drift), every subject — a misread table tag is cheap. A plan
# with no scope counts every subject in both. `_subject_chunks` is the rules' one home.
#
# The bracketed form alone also reads an id as the plan's headings print it
# (`(Chunk E2)`, `(Chunk A)`) and a list (`(Chunk 01, Chunk 02)`, `(Chunks 1, 2,
# and 3)`). The plan is the source of what an id is: a bracket names its chunks
# only when EVERY item is one the plan declares (`_named_ids`), so
# `(Chunk 01, part 1)`, `(Chunk 01, M7)` and `(Chunk work)` name nothing: they
# qualify the chunk or are prose, and a review of some of a chunk would certify
# all of it.
_LIST_ID = r"\w+(?:\.\w+)*"
_LIST_SEP = r"\s*(?:,\s*(?:and\b|&)?|&|\band\b)\s*(?:Chunk\s+)?"
_CHUNK_COMMIT_RE = re.compile(
    rf"\(Chunks?\s+({_LIST_ID}(?:{_LIST_SEP}{_LIST_ID})*)\)"
    r"|:\s*Chunk\s+(\d+(?:\.\d+)*)\b"
    r"|\bclos(?:e|es|ed)\s+Chunk\s+(\d+(?:\.\d+)*)\b"
    r"|\bChunk\s+(\d+(?:\.\d+)*)\s*:",
    re.IGNORECASE,
)
_LIST_SEP_RE = re.compile(_LIST_SEP, re.IGNORECASE)
_COMMIT_SCOPE_RE = re.compile(r"^\w+\(([^)]+)\)!?:")


def _carries_scope(subject: str, scope: str) -> bool:
    """Whether ``subject`` carries ``scope``: as a conventional commit's
    ``<type>(<scope>):``, or as its whole first word (``<scope> chunk 01: …``,
    ``<scope>: …``) — never a word that merely starts with it."""
    m = _COMMIT_SCOPE_RE.match(subject)
    if m:
        return m.group(1).strip() == scope
    return re.match(rf"{re.escape(scope)}(?::|\s)", subject) is not None


def _named_ids(subjects: "Iterable[str]", roster: "Iterable[str]") -> "set[str]":
    """The normalized chunk ids ``subjects`` carry, in :data:`_CHUNK_COMMIT_RE`'s
    anchored forms. ``roster`` is the plan's chunk ids: a bracket holding
    anything else names none of them. Which subjects to pass is the caller's
    scope rule."""
    known = {_norm(c) for c in roster}
    named: set[str] = set()
    for s in subjects:
        for m in _CHUNK_COMMIT_RE.finditer(s):
            ids = {_norm(i) for i in _LIST_SEP_RE.split(next(g for g in m.groups() if g is not None))}
            if ids <= known:
                named |= ids
    return named


#: Opens each commit's line in the log; file names follow it. Not a control
#: character: `str.strip` treats \x1c-\x1f as whitespace.
_COMMIT_MARK = "@@prawduct-commit@@ "

#: Separates a logged commit's ids from its subject. Read only after the
#: commit mark, so a subject holding it still parses: the split is the first.
_FIELD_SEP = "\x1f"


@dataclass(frozen=True)
class _Commit:
    sha: str
    tree: str
    parents: tuple[str, ...]
    subject: str
    files: frozenset[str]


def _log_commits(
    repo_dir: Path, *revs: str, files: bool = True, stdin: "str | None" = None
) -> "list[_Commit] | str":
    """The commits ``git log <revs>`` lists, each with the paths it touched —
    the one reader every chunk-to-commit answer here takes its commits from
    (:func:`_walk_branch`, :class:`_Spans`, :meth:`_Reachability._merged_verbatim`,
    :class:`_IntervalGraph`). ``files=False`` leaves every ``files`` empty and
    spares git the diffs, which are most of a long log's cost. ``stdin`` is
    revisions one a line, for more than a command line holds. A cause string
    when git fails."""
    rc, out, err = evidence.run_git(
        repo_dir, "log", f"--format={_COMMIT_MARK}%H %T %P{_FIELD_SEP}%s",
        *(("--name-only",) if files else ()), *(("--stdin",) if stdin is not None else ()),
        *revs, "--", strip=False, input=stdin,
    )
    if rc != 0:
        detail = (err or "").strip().splitlines()
        return f"`git log {' '.join(revs)}` failed ({detail[0] if detail else f'exit {rc}'})"
    parsed: list[tuple[str, str, tuple[str, ...], str, set[str]]] = []
    for line in out.split("\n"):
        if line.startswith(_COMMIT_MARK):
            ids, _sep, subject = line[len(_COMMIT_MARK):].partition(_FIELD_SEP)
            sha, tree, *parents = ids.split()
            parsed.append((sha, tree, tuple(parents), subject, set()))
        elif line and parsed:
            parsed[-1][4].add(gitstate.unquote_git_path(line))
    return [_Commit(s, t, p, subj, frozenset(f)) for s, t, p, subj, f in parsed]


def _subject_chunks(
    subjects: "Iterable[str]", scope: "str | None", roster: "Iterable[str]", *, fallback: bool = False
) -> "set[str]":
    """The normalized chunk ids commit ``subjects`` carry, by the scope rule
    in the comment above :data:`_CHUNK_COMMIT_RE` — its one home. With
    ``scope``, only subjects carrying it count: the certifying rule, which the
    proposal and a span both apply. ``fallback`` is the render tag's rule:
    every subject when none carries the scope."""
    subjects = list(subjects)
    if not scope:
        return _named_ids(subjects, roster)
    scoped = [s for s in subjects if _carries_scope(s, scope)]
    return _named_ids(subjects if fallback and not scoped else scoped, roster)


@dataclass(frozen=True)
class _PathAnswer:
    """:func:`_deliverable_chunks`' answer, every id normalized unless said.

    ``chunks``: the ids of ``chunk_ids`` credited. ``shared``: each touched path
    more than one chunk's Deliverables cover, with those chunks as the plan
    prints them, which the certifying rule credits to none. ``withheld``: per
    chunk the plan-order rule held back, the path that proposed it and the
    earlier open chunk left out (as the plan prints it). ``touched``: every
    chunk of ``chunk_ids`` a changed path covers, before either certifying rule.
    ``paths``: per credited chunk, the changed paths that credited it, sorted."""

    chunks: "set[str]"
    shared: "dict[str, tuple[str, ...]]"
    withheld: "dict[str, tuple[str, str]]" = field(default_factory=dict)
    touched: "set[str]" = field(default_factory=set)
    paths: "dict[str, list[str]]" = field(default_factory=dict)


def _deliverable_chunks(
    content: str,
    chunk_ids: "Iterable[str]",
    plan_chunks: "Iterable[str]",
    paths: "Iterable[str]",
    read: "_ReadAt",
    *,
    certifying: bool = True,
    kept_by_words: "Iterable[str]" = (),
) -> _PathAnswer:
    """The chunks of ``chunk_ids`` that touched ``paths`` attribute work to —
    the path half of the chunk-to-commit rule, the one home every reader of it
    asks. A change fragment still the ``plan new`` stub as ``read`` reads it
    touches nothing (:func:`_work_paths`).

    A path is attributed by who OWNS it among all ``plan_chunks``: every chunk
    whose Deliverables cover it (the path itself, or a directory above it). The
    ``built`` tag, which certifies nothing and arms a gate only early, passes
    ``certifying=False`` and credits every owner. The certifying rules (the
    proposal; a span takes no path credit at all) are two, and this is the
    home of both:

    - **One owner.** A path two chunks list cannot say whose work a touch was,
      and crediting both certified the unbuilt one, so it is credited to none.
    - **Plan order.** ``chunk_ids`` are the open chunks in plan order. A chunk
      credited by a path alone is kept only while every open chunk before it
      is kept, by a path or by ``kept_by_words`` (normalized ids a scoped
      subject names, which the caller walked first). Once one open chunk is
      left out, every later path-only chunk is withheld: a later chunk's file
      written early says what a commit changed, never that the chunk was
      built. Words still name a chunk out of order, which is how a delegated
      chunk landing first is credited."""
    changed = _work_paths(set(paths), read)
    deliverables = {c: deliverable_paths(content, c) for c in plan_chunks}
    ordered = list(chunk_ids)
    wanted = {_norm(c) for c in ordered}
    credited: set[str] = set()
    owned: set[str] = set()
    shared: dict[str, tuple[str, ...]] = {}
    by_chunk: dict[str, list[str]] = {}
    for path in sorted(changed):
        owners = tuple(c for c, d in deliverables.items() if _touches(d, {path}))
        owned |= {_norm(c) for c in owners}
        if len(owners) > 1:
            shared[path] = owners
            if certifying:
                continue
        for c in owners:
            credited.add(_norm(c))
            by_chunk.setdefault(_norm(c), []).append(path)
    withheld: dict[str, tuple[str, str]] = {}
    if certifying:
        words = {_norm(c) for c in kept_by_words}
        gap: "str | None" = None
        for c in ordered:
            n = _norm(c)
            if n in words:
                continue
            if n in credited and gap is None:
                continue
            if n in credited:
                withheld[n] = (by_chunk[n][0], gap)
                credited.discard(n)
            elif gap is None:
                gap = c
    kept = credited & wanted
    return _PathAnswer(
        kept, shared, withheld, owned & wanted, {c: by_chunk[c] for c in kept},
    )


@dataclass(frozen=True)
class BuiltReport:
    """:func:`built_report`'s answer: the built chunk ids, and why git could not
    say when it could not.

    ``unavailable`` is ``None`` when the walk ran — ``built`` is then the whole
    answer, empty meaning nothing is built — else a short cause (the plan could
    not be read, no base ref resolves, ``git log`` failed), and ``built`` is
    empty because nothing could be asked, not because nothing was built.
    """

    built: "set[str]"
    unavailable: "str | None" = None


@dataclass(frozen=True)
class _BranchWalk:
    """One ``git log base..head`` (:func:`_walk_branch` says which head), read once for both
    of its answers: which chunks a subject names, and which paths changed."""

    content: str
    plan: _Plan
    head: str  # the ref walked to, where a changed path's text is read
    named: "set[str]"  # normalized ids, by the render rule (scoped, else every subject)
    scoped_named: "set[str]"  # normalized ids a subject carrying the plan's scope names
    all_named: "set[str]"  # normalized ids any subject names
    changed: "set[str]"  # every path a commit on the branch touched
    #: normalized id -> the commits (newest first) whose scope-carrying subject names it
    scoped_commits: "dict[str, list[str]]" = field(default_factory=dict)


def _walk_branch(
    plan_path: Path, repo_dir: Path, since: "str | None" = None, head: "str | None" = None
) -> "_BranchWalk | str | None":
    """The walk :func:`built_report` and :func:`chunk_proposal` answer
    from; a cause string when git or the plan cannot answer; ``None`` for a
    plan with no chunks, which has nothing to walk for.

    ``branch`` is ``head`` when given (a review walks the checkout it reviews,
    which on a working branch is not the plan's ``branch:``, and its span reads
    the same commits), else the plan's ``branch:`` when that ref resolves, else ``HEAD``;
    ``base`` is ``since`` when given (a full commit id: a review interval's
    base), else the plan's ``base:`` (``origin/<b>`` preferred), else the
    repo's. A declared ``base:`` that resolves to no ref is a cause, never a
    fallback to the repo's base: that would walk a different interval and
    answer as though it were this one. A subject counts when it carries a
    chunk in one of :data:`_CHUNK_COMMIT_RE`'s anchored forms, filtered by
    scope as that pattern's comment says: ``named`` is the render rule,
    ``scoped_named`` the proposal's, ``all_named`` every subject's.
    """
    try:
        content = Path(plan_path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return f"the plan cannot be read ({exc})"
    repo_dir = Path(repo_dir)
    plan = _read_plan(content)
    if not plan.chunks:
        return None
    if since is not None:
        if not gitstate.is_object_id(since):
            return f"the interval's base {since!r} is not a commit id"
        base, cause = since, None
    else:
        base, cause = _resolve_base(repo_dir, content)
    if base is None:
        return cause
    if head is None:
        on_ref = plan.branch and coverage._git_ref_exists(repo_dir, plan.branch)
        head = plan.branch if on_ref else "HEAD"
    commits = _log_commits(repo_dir, f"{base}..{head}")
    if isinstance(commits, str):
        return commits
    subjects = [c.subject for c in commits]
    changed = set().union(*(c.files for c in commits)) if commits else set()
    scoped_commits: dict[str, list[str]] = {}
    for c in commits:
        for n in _subject_chunks([c.subject], plan.scope, plan.chunks):
            scoped_commits.setdefault(n, []).append(c.sha)
    return _BranchWalk(
        content, plan, head,
        named=_subject_chunks(subjects, plan.scope, plan.chunks, fallback=True),
        scoped_named=set(scoped_commits),
        all_named=_named_ids(subjects, plan.chunks),
        changed=changed,
        scoped_commits=scoped_commits,
    )


def built_report(plan_path: Path, repo_dir: Path, *, head: "str | None" = None) -> BuiltReport:
    """Chunks with work committed on the plan's branch — git-walking, certifying nothing.

    A chunk is built when a commit on ``base..branch`` names it in its subject
    or touches one of its Deliverables paths (:func:`_walk_branch` says which
    commits and subjects count), a change fragment still the ``plan new`` stub
    at the branch head touching nothing (:func:`_work_paths`). Returns the ids
    as the plan prints them. A gate may read it only to ARM itself
    (``critic_mode.short_plan_deferral``), and no review proposal reads it: a
    Deliverables path another chunk's commit touched first reads as built
    here, which a tag and an early arm can afford and a certification cannot
    (:func:`chunk_proposal`).
    """
    walk = _walk_branch(plan_path, repo_dir, head=head)
    if walk is None:
        return BuiltReport(set())
    if isinstance(walk, str):
        return BuiltReport(set(), walk)
    built = walk.named | _deliverable_chunks(
        walk.content, walk.plan.chunks, walk.plan.chunks, walk.changed,
        _read_at(Path(repo_dir), walk.head), certifying=False,
    ).chunks
    return BuiltReport({c for c in walk.plan.chunks if _norm(c) in built})


def built_chunks(plan_path: Path, repo_dir: Path, *, head: "str | None" = None) -> set[str]:
    """:func:`built_report`'s ids alone — ``set()`` both when nothing is built and
    when git could not say. A caller that prints or advises from the answer asks
    :func:`built_report`, so the second case is named rather than read as the
    first. ``head`` is the checkout, for a caller asking about the one it stands
    on: on a working branch the plan's ``branch:`` holds none of its commits."""
    return built_report(plan_path, repo_dir, head=head).built


def chunks_first_built_in(
    plan_path: Path,
    repo_dir: Path,
    *,
    since: str,
    head: str,
    full_reviews: "Iterable[dict]" = (),
    paths: "Iterable[str]" = (),
    at: "str | None" = None,
    unfinished: bool = False,
) -> "list[str] | str":
    """The chunks whose work first appears in the interval after ``since``, as
    the plan prints them, in plan order; a cause string when the plan or git
    cannot answer; ``[]`` for a plan with no chunks.

    A ``verify-resolutions`` pass is trusted to carry only fixes (owner ruling
    2026-11-24), and its interval is rated at BLOCKING only. Work a full review
    never saw must not ride one, or a chunk ships reviewed at that depth and the
    PR gate composes it as covered (#1305). This answers which chunks would.

    A chunk counts when a commit on ``base..head`` names it, by the subject rule
    :func:`built_report` uses (scoped, every subject when none carries the
    scope), and that chunk is NOT already seen. A chunk is seen when a naming
    commit lies outside the interval (reachable from ``since``: an earlier round
    saw its work), when a naming commit's tree is one a review in
    ``full_reviews`` read as its head (so the verbatim commit of a dirty-tree
    review is not new work), or when one of those reviews of this plan's scope
    names it (:func:`fact_chunks`). A fix commit naming an already-reviewed
    chunk is therefore not new work, which is the common case: a fix round for
    chunk N names chunk N.

    Subjects are only one route in. ``paths`` are the interval's changed paths,
    uncommitted ones included, read at ``at`` (default ``head``): a path that
    only one chunk's Deliverables cover, for a chunk not yet seen, counts that
    chunk too (:func:`_deliverable_chunks`, certifying). So work committed as
    ``wip`` or not committed at all is found, and a fix touching a file two
    chunks share credits neither. A plan with no ``scope:`` counts only
    reviews anchored on this branch's commits as seeing a chunk: unscoped ids
    (01, 02, ...) repeat across plans in the clone-shared store.

    ``unfinished`` says the review at ``since`` was declared to complete no
    chunk (:func:`declares_no_chunk`). A commit it read then shows only that
    part of the chunk was seen, so it makes no chunk seen; a review naming the
    chunk still does.

    ``since`` is a full commit id. ``full_reviews`` are review fact bodies; the
    caller decides which reviews are full, and this module parses no modes.
    """
    try:
        content = Path(plan_path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return f"the plan cannot be read ({exc})"
    plan = _read_plan(content)
    if not plan.chunks:
        return []
    if not gitstate.is_object_id(since):
        return f"the interval's start {since!r} is not a commit id"
    repo_dir = Path(repo_dir)
    base, cause = _resolve_base(repo_dir, content)
    if base is None:
        return cause or "the plan's base resolves to no ref"
    branch = _log_commits(repo_dir, f"{base}..{head}")
    if isinstance(branch, str):
        return branch
    interval = _log_commits(repo_dir, f"{since}..{head}")
    if isinstance(interval, str):
        return interval
    in_interval = {c.sha for c in interval}
    on_branch = {c.sha for c in branch}
    reviews = [b for b in full_reviews if isinstance(b, dict)]
    trees = {b.get("head_tree") for b in reviews if isinstance(b.get("head_tree"), str)}
    seen = {
        _norm(c) for b in reviews
        if (b.get("scope") == plan.scope if plan.scope
            else evidence.review_anchor(b) in on_branch)
        for c in fact_chunks(b)
    }
    scope = plan.scope if plan.scope and any(
        _carries_scope(c.subject, plan.scope) for c in branch
    ) else None
    first_in: set[str] = set()
    for commit in branch:
        for n in _subject_chunks([commit.subject], scope, plan.chunks):
            if commit.sha not in in_interval or commit.tree in trees:
                if not unfinished:
                    seen.add(n)
            else:
                first_in.add(n)
    changed = [p for p in paths if isinstance(p, str)]
    if changed:
        unseen = [c for c in plan.chunks if _norm(c) not in seen]
        by_path = _deliverable_chunks(
            content, unseen, plan.chunks, changed, _read_at(repo_dir, at or head),
            kept_by_words=first_in,
        )
        first_in |= by_path.chunks
    return [c for c in plan.chunks if _norm(c) in first_in - seen]


def gate_arms(binding: "work_unit.Binding") -> bool:
    """Whether the Stop hook's Critic and reflection gates arm for this checkout (ST2).

    The one predicate both the Stop hook and the briefing's previous-session
    check read, so the two never disagree. It is binding-derived and reads no
    chunk progress: a ``broken`` binding arms (authority fails closed — it blocks
    what ``bound`` would have blocked); a ``bound`` binding arms while its plan
    is live, i.e. the claimed plan file exists and is not under ``archive/``;
    ``unbound`` never arms. A tick, a commit or an edit before the review cannot
    disarm it; only archiving the plan (or the branch losing its claim) does.

    So nothing commit-derived may feed it — not :func:`built_chunks`, not
    :func:`built_not_done_notice`. A chunk's last commit lands BEFORE its review
    and its reflection; a gate reading commits once switched the blocking gates
    off for the whole complete-but-unmerged window, silently.
    """
    if binding.state == "broken":
        return True
    if binding.state != "bound" or binding.plan_path is None:
        return False
    plan_path = Path(binding.plan_path)
    # Live is `work_unit.is_live_plan_file`'s rule, asked of the plan's own
    # `.prawduct/artifacts/` — never an `archive` component anywhere in the
    # absolute path, which disarmed every repo checked out under `~/archive/`
    # (cumulative R-1). A plan with no `.prawduct` above it cannot be placed;
    # authority fails closed, so it arms while the file exists.
    prawduct = next((d for d in plan_path.parents if d.name == ".prawduct"), None)
    if prawduct is None:
        return plan_path.is_file()
    return work_unit.is_live_plan_file(plan_path, prawduct / "artifacts")


# ---------------------------------------------------------------------------
# Rendering: the chunk table, a chunk's title, the built-but-not-done notice
# ---------------------------------------------------------------------------


def render_table(
    states: "dict[str, ChunkState]",
    *,
    built: "set[str] | frozenset[str]" = frozenset(),
    built_unavailable: "str | None" = None,
) -> list[str]:
    """The ``plan status`` chunk table, as lines — the one renderer.

    Columns: chunk id, state, the certifying fact id, its date, and the tags
    ``imported`` and ``built`` (``built`` is :func:`built_chunks`' answer, passed
    in because it walks git and only the caller knows whether to pay for it);
    a chunk's ``reason`` is indented beneath its row, and beneath that the
    out-of-order line (:func:`ahead_of_line`) when one applies. ``plan status``, the
    ``/clear`` handoff's progress block and the PR payload's build-plan section
    all print these lines, each under its own indent. ``[]`` for a plan with no
    chunks. ``built_unavailable`` is :class:`BuiltReport`'s cause: when set, a
    closing ``built: unavailable (<cause>)`` line says no row's missing
    ``built`` tag means "not built".
    """
    if not states:
        return []
    rows = [
        (
            chunk_id,
            st.state,
            st.fact_id or "-",
            st.date or "-",
            ", ".join(
                tag for tag, on in (("imported", st.imported), ("built", chunk_id in built)) if on
            ) or "-",
            st.reason,
            ahead_of_line(chunk_id, st),
        )
        for chunk_id, st in states.items()
    ]
    table = [("chunk", "state", "fact", "date", "tags", None, None), *rows]
    widths = [max(len(row[i]) for row in table) for i in range(4)]
    lines: list[str] = []
    for row in table:
        line = "  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row[:4]))
        lines.append(f"{line}  {row[4]}".rstrip())
        if row[5]:
            lines.append(f"    {row[5]}")
        if row[6]:
            lines.append(f"    {row[6]}")
    if built_unavailable:
        lines.append(f"built: unavailable ({built_unavailable})")
    return lines


def render_lifecycle(lifecycle: "plan_lifecycle.Lifecycle") -> str:
    """The ``plan status`` lifecycle line: ``lifecycle: <state>[ <release>] — <reason>``.

    ``lifecycle`` is a ``plan_lifecycle.observe`` answer. The release tag
    follows the state when there is one; the reason, which says what was
    observed, closes the line.
    """
    release = f" {lifecycle.released_in}" if lifecycle.released_in else ""
    return f"lifecycle: {lifecycle.state}{release} — {lifecycle.reason}"


def chunk_title(content: str, chunk_id: str) -> str:
    """``Chunk 04: The Critic summary`` — the chunk's own heading, for display.

    A chunk with no heading (an entry only an unmigrated Status roster lists)
    is named by that roster line's text; only its words are read, never whether
    it is ticked. ``Chunk <id>`` otherwise.
    """
    target = _norm(chunk_id)
    for line in content.splitlines():
        stripped = line.strip()
        match = buildplan_refs._CHUNK_HEADING_RE.match(stripped)
        if match and _norm(match.group(1)) == target:
            return stripped.lstrip("#").strip()
    for _ticked, text in plan_index.iter_status_section_items(content):
        item_id = buildplan_refs._chunk_id_from_item_text(text)
        if item_id is not None and _norm(item_id) == target:
            return text
    return f"Chunk {chunk_id}"


#: Opens every :func:`built_not_done_notice`, so its firings can be counted when
#: deciding whether it still earns its place. Do not reword it.
BUILT_NOT_DONE_TOKEN = "built-not-done"


def built_not_done_notice(project_dir: Path) -> "str | None":
    """Name the bound plan's chunks that are built and not done, or ``None``.

    A chunk is named when :func:`chunk_states` reads it ``open`` (a real chunk,
    not a synthetic entry) and :func:`built_chunks` sees work for it on the
    plan's branch: committed work no review has certified. The remedy is a
    review, so that is what the notice says. It reports and never writes.

    ``None`` for an unbound or broken checkout (no plan is borrowed), and when
    nothing is both open and built. When git cannot say what is built
    (:class:`BuiltReport`), one degraded line names the cause instead. It walks git, so it is printed only by the
    two deliberately-run surfaces — the ``/clear`` boundary and ``handoff`` —
    never by SessionStart or Stop (NF1).
    """
    project_dir = Path(project_dir)
    binding = work_unit.resolve(project_dir)
    if binding.state != "bound" or binding.plan_path is None:
        return None
    plan_path = Path(binding.plan_path)
    states = chunk_states(plan_path, evidence.read_facts(project_dir), repo_dir=project_dir)
    open_ids = [k for k, s in states.items() if s.state == "open" and not s.synthetic]
    if not open_ids:
        return None
    report = built_report(plan_path, project_dir)
    if report.unavailable:
        # Advice fails soft and names its consequence: silence here would read
        # as "nothing committed is unreviewed", which is exactly what is unknown.
        subject = (
            f"whether {plan_path.name}'s open chunk has"
            if len(open_ids) == 1
            else f"which of {plan_path.name}'s {len(open_ids)} open chunks have"
        )
        return (
            f"WARNING: {BUILT_NOT_DONE_TOKEN}: cannot tell {subject} committed work — "
            f"{report.unavailable}; committed work no review has certified is not named here."
        )
    flagged = [k for k in open_ids if k in report.built]
    if not flagged:
        return None
    try:
        content = plan_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        content = ""
    count, verb = ("1 chunk", "has") if len(flagged) == 1 else (f"{len(flagged)} chunks", "have")
    subject = (
        f"{count} of {plan_path.name} {verb} work committed on the plan's branch "
        "that no review has certified"
    )
    lines = [f"WARNING: {BUILT_NOT_DONE_TOKEN}: {subject} — built, not done — run the Critic."]
    lines.extend(f"  - {chunk_title(content, k)}" for k in flagged)
    return "\n".join(lines)
