"""The ``## Direction`` reader, and the advisory for dated ``revisit:`` clocks.

**The reader** (:func:`_direction_lines`, :func:`_direction_scan`,
:func:`_direction_norm_count`) says what counts as a norm entry in an artifact's
``## Direction`` section. ``record_lint`` and ``retired_claims`` read through it, and
:func:`registry_unratified` answers ``coverage-status``'s question of whether the
product's norms are ratified.

**The advisory**, ``revisit-due`` (:func:`probe_revisit_due`), fires when an open
backlog item's ``revisit: YYYY-MM-DD`` is past. It is the only one of this family:
dead whys, stalled transitions, lapsed stopgaps and an overdue sweep are the
janitor's Norm Health sweep, and an unratified registry is ``/prawduct:doctor``'s,
each asked for rather than announced (owner ruling 2026-12-24).

Registered at the composition root (``lib/probe_families.register_all``).
"""

from __future__ import annotations

import re
import shlex
from datetime import date
from pathlib import Path

from . import clock
from .advisory_store import AdvisoryCandidate, Codebase, CouldNotLook, ProjectState, register_probe
from .backlog.legacy import BacklogItem, parse_backlog
from . import backlog_selector

# Any of these existing means the product has architectural direction that may carry
# norms. Imported from coverage_probes, the one home of the list.
from .coverage_probes import STRATEGY_CLASS_ARTIFACTS

FEATURE = "norm-lifecycle"
PROBE_VERSION = 1


# The norm columns the preferences Enforcement index table gains at ratification
# (templates/project-preferences.md). Exact cell text — these are machine-readable
# markers, not prose; missing either one means the table predates the norm index.
_NORM_INDEX_COLUMNS = ("Audit home", "Why")

# Shared-state answer that settles :func:`registry_unratified` (mirrors
# api_versioning_probes.RESOLUTION_FACT). Truthy — including a recorded "none —
# no norms to ratify" — suppresses for everyone on next sync. Top-level scalar:
# load_project_state reads only column-0 keys.
RATIFIED_FACT = "norm_registry_ratified"


# A markdown heading line: capture level and text so a ``## Direction`` heading is
# distinguishable from prose that merely mentions ``## Direction`` in a code span.
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")

# A physical line that STARTS a new logical unit inside a Direction section: a
# list item (``- `` / ``* ``) or a capitalized ``Field:`` label (``Why:``,
# ``Status:``, ``Retroactivity:``, ``Rulings:``). Anything else non-blank is a
# markdown soft-wrap continuation of the previous logical line.
#
# The label may carry markdown emphasis (``**Why:**``, ``_Why:_``). Without
# that, an emphasised marker is not a line start, so it soft-wraps onto the
# bullet above and :data:`_FIELD_MARKER_RE` — anchored at ``^`` — can never see it. The
# two must widen together or widening either alone accomplishes nothing.
# ``**Statement.**`` is unaffected: the label alternative needs a single word
# followed immediately by a colon, and a bold statement has neither.
_FIELD_OR_ITEM_RE = re.compile(r"^\s*(?:[-*]\s|(?:\*{1,2}|_{1,2})?[A-Z][A-Za-z-]*:)")

# A leading markdown blockquote prefix: one or more `>` (nesting is ordinary
# markdown), each optionally followed by a space, at the head of a line.
#
# Stripped in `_direction_lines` rather than tolerated in each matcher, because
# every field matcher below anchors at `^\s*` and `>` is not whitespace, so a
# product writing `> **Why:** ...` lost entry detection and the ratification
# signal together. Tolerating it in the matchers would also leave the soft-wrap
# joiner folding a `>` into the middle of the prose.
_BLOCKQUOTE_PREFIX_RE = re.compile(r"^\s*(?:>\s?)+")

# Norm-entry field markers (docs/norms.md § Anatomy). Case-sensitive to the
# canonical capitalization — these are machine-readable markers, not prose —
# but tolerant of markdown emphasis around them.
#
# Emphasis tolerance is an owner decision (2026-08-03), not a convenience: the
# `Why:` marker decides whether a norm registry EXISTS, so a product writing
# ``**Why:**`` lost the ratification signal, silently, for a formatting choice the
# spec never forbade. `docs/norms.md` § Anatomy still shows the bare form as
# canonical; this reads what authors write.
_EMPH = r"(?:\*{1,2}|_{1,2})?"

# What makes a bullet a NORM ENTRY rather than a list item: it carries one of
# the anatomy's fields. Deliberately NOT `Why:` alone, though `Why` is the
# required field — because doctor Health Check #10 exists to report "every
# Direction entry carries a Why", and a Why-only definition makes that check
# vacuous: the whyless entries it is meant to flag would stop being entries.
# The roadmap case #567 is about is still excluded, since a prioritised list of
# undone work carries no fields at all.
_NORM_FIELDS = ("Why", "Status", "Rulings", "Retroactivity")
_FIELD_MARKER_RE = re.compile(
    rf"^\s*{_EMPH}(?:{'|'.join(_NORM_FIELDS)}):"
)


# A field written INLINE, on the bullet's own line after the bold statement:
# ``- **Statement.** Detail. *Why:* reason.`` (#1011). Every matcher above anchors
# at a logical line's start, so :func:`_direction_lines` splits such a line at the
# marker and each piece reads exactly as its line-start form does — one change in
# the reader rather than a mid-line concession in every matcher.
#
# Bounded, because a mid-line ``Why:`` is far weaker evidence than a line-start
# one. A split happens only inside a bullet opening with the bold statement the
# anatomy requires (:data:`_BOLD_STATEMENT_RE`), and only where a sentence starts:
# right after the statement, or after ``.``/``!``/``?``/``;``. So "Users asked
# Why: nobody knew" stays prose, as does a bullet or paragraph with no bold
# statement.
#
# ``Status`` never opens an inline field on its own: a roadmap bullet reading
# "Targeted for Q3. Status: blocked." is exactly the non-norm #567 excluded, and
# letting inline ``Status:`` split would mint it an entry. It splits only once an
# earlier inline field has already made the bullet a norm.
_BOLD_STATEMENT_RE = re.compile(r"^\s*[-*]\s+(\*\*|__)(?:(?!\1).)+\1")
_INLINE_OPENING_FIELDS = ("Why", "Rulings", "Retroactivity", "Stopgap", "Re-affirmed")
_INLINE_FIELD_RE = re.compile(
    rf"\s+(?={_EMPH}({'|'.join(_INLINE_OPENING_FIELDS + ('Status',))}):)"
)
_SENTENCE_END = ".!?;"

# A list item's opening bullet and its indentation — the unit :func:`_group_entries`
# groups on. Indentation is captured because a NESTED bullet belongs to the entry
# above it rather than opening a new one; grouping on "any bullet" would let a
# sub-list split one entry into two.
_BULLET_RE = re.compile(r"^(\s*)[-*]\s")

# A bare ISO date, matched in full — a partial/free-text ``revisit:`` trigger must
# NOT parse as a date (it belongs to the janitor sweep, not this probe).
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# Terminal backlog statuses — an item in one of these (or under an Archive
# heading) is "dead" for decay purposes.
_TERMINAL_STATUSES = ("shipped", "dropped")


# =============================================================================
# Shared read helpers (read-only, non-raising — the probe convention)
# =============================================================================


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def _backlog_path(codebase: Codebase) -> Path:
    return codebase.root / ".prawduct" / "backlog.md"


def _artifact_paths(codebase: Codebase) -> list[Path]:
    """The product's generated artifacts (``.prawduct/artifacts/*.md``), sorted.

    Sorted so a probe's summary of ``artifact→id`` pairs is deterministic. A
    missing directory yields ``[]`` (``glob`` on an absent dir is empty, no raise).
    """
    artifacts = codebase.root / ".prawduct" / "artifacts"
    try:
        return sorted(p for p in artifacts.glob("*.md") if p.is_file())
    except OSError:
        return []


def _parse_date(value) -> date | None:
    """Parse a full ``YYYY-MM-DD`` string to a date, else ``None``.

    Strict full-match: a free-text ``revisit:`` trigger ("when export ships") does
    not parse, so the dated and event-bound expiry paths stay honestly split
    (docs/norms.md § Exceptions expire)."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not _DATE_RE.match(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _is_dead(item: BacklogItem) -> bool:
    """True when a backlog item is shipped/dropped or lives under an Archive heading."""
    if (item.status or "").lower() in _TERMINAL_STATUSES:
        return True
    return "archive" in item.section.lower()


def _label(item: BacklogItem) -> str:
    """A short, stable handle for an item in a summary line."""
    if item.item_id:
        return item.item_id
    title = (item.title or "").strip()
    return (title[:40] or "(untitled)")


def _split_inline_fields(line: str) -> list[str]:
    """``line``, cut before each inline field marker (:data:`_INLINE_FIELD_RE`).

    Returns ``[line]`` unchanged unless the line is a bold-statement bullet holding
    a marker at a sentence start; otherwise the statement piece first, then one
    piece per field, each beginning at its marker.
    """
    statement = _BOLD_STATEMENT_RE.match(line)
    if statement is None:
        return [line]
    cuts: list[tuple[int, int]] = []
    for found in _INLINE_FIELD_RE.finditer(line, statement.end()):
        at = found.start()
        if at != statement.end() and line[at - 1] not in _SENTENCE_END:
            continue
        if found.group(1) == "Status" and not cuts:
            continue
        cuts.append((at, found.end()))
    if not cuts:
        return [line]
    pieces = [line[: cuts[0][0]]]
    for i, (_, marker) in enumerate(cuts):
        end = cuts[i + 1][0] if i + 1 < len(cuts) else len(line)
        pieces.append(line[marker:end])
    return pieces


def _direction_lines(text: str) -> list[str]:
    """Every LOGICAL line inside a ``## Direction`` section — :func:`_direction_scan`'s lines."""
    return _direction_scan(text)[1]


def _direction_scan(text: str) -> tuple[bool, list[str]]:
    """``(any Direction heading seen, every LOGICAL line inside one)`` — headings excluded.

    The flag is what lets a caller tell "no section" from "a section holding no
    entry", which are different problems for the owner to fix.

    A section opens at a heading whose text is exactly ``Direction`` (any level)
    and closes at the next heading of equal-or-higher level. Heading lines are
    never yielded, so a ``Why:``/``Status:`` scan sees only entry content. Prose
    that mentions ``## Direction`` inside a paragraph or code span is not a
    heading and never opens a section.

    Physical lines that don't start a new logical unit (:data:`_FIELD_OR_ITEM_RE`)
    and don't follow a blank line are markdown soft-wrap continuations, joined
    onto the previous logical line — the spec's own Anatomy example wraps its
    ``Why:`` across physical lines, and a reader must see the whole of it.
    A paragraph after a blank line stands alone: detached descriptive
    surroundings never merge into a field line.

    Leading blockquote markers are stripped (:data:`_BLOCKQUOTE_PREFIX_RE`)
    before any of that, so `> **Why:** ...` behaves exactly as the unquoted form
    does — as a line start for the soft-wrap rule and as a field marker
    downstream. A line that is only a marker (`>`) becomes blank, which is the
    correct reading: an empty quoted line separates logical units just as an
    empty plain one does.

    A field written inline after a bullet's bold statement is then split onto a
    logical line of its own (:func:`_split_inline_fields`), so
    ``- **S.** Detail. Why: x`` yields ``- **S.** Detail.`` and ``Why: x`` and
    every anchored matcher reads it as the line-start form.

    **The strip runs before HEADING detection too, so `> ## Direction` opens a
    section and a quoted sibling heading closes one.** That is deliberate and
    wider than the field lines the change was aimed at: a heading inside a
    blockquote is still a heading of the quoted document, and stripping for
    fields but not for headings would leave a wholly-quoted artifact with field
    lines belonging to no section — a silent zero rather than a visible error.
    Both directions are pinned by ``TestBlockquotedHeadingsOpenASection``,
    because a strip applied when opening but not when closing would swallow the
    rest of the document."""
    out: list[str] = []
    seen = False
    in_section = False
    section_level = 0
    for raw in text.splitlines():
        line = _BLOCKQUOTE_PREFIX_RE.sub("", raw)
        heading = _HEADING_RE.match(line)
        if heading:
            level = len(heading.group(1))
            if heading.group(2).strip() == "Direction":
                in_section, section_level, seen = True, level, True
            elif in_section and level <= section_level:
                in_section = False
            continue  # never treat a heading line itself as entry content
        if not in_section:
            continue
        if line.strip() and not _FIELD_OR_ITEM_RE.match(line) and out and out[-1].strip():
            out[-1] = out[-1].rstrip() + " " + line.strip()
        else:
            out.append(line)
    # Split only once every soft wrap is joined: an inline marker may arrive on a
    # continuation, and a piece split early would take the joined text as its own.
    return seen, [piece for line in out for piece in _split_inline_fields(line)]


def _group_entries(lines: list[str]) -> list[list[str]]:
    """Group logical Direction lines into entries: a bullet and what belongs to it."""
    entries: list[list[str]] = []
    open_indent: int | None = None
    for line in lines:
        bullet = _BULLET_RE.match(line)
        if bullet is not None:
            indent = len(bullet.group(1))
            if open_indent is None or indent <= open_indent:
                entries.append([line])
                open_indent = indent
                continue
        if not entries:
            entries.append([])  # prose ahead of the first bullet; not an entry
        entries[-1].append(line)
    return entries


def _direction_norm_count(text: str) -> "int | None":
    """Number of norm entries in ``text``'s ``## Direction`` sections, or ``None``
    when it has no such section.

    A norm is an entry (:func:`_group_entries`) opened by a bullet and holding
    a field line. The home of the count :mod:`lib.record_lint` reports, so that
    module and these probes read one definition through one reader — sharing the
    field regex alone let them disagree twice (#568 blockquotes, #1011 inline
    fields), each time because the other module walked raw text.
    """
    seen, lines = _direction_scan(text)
    if not seen:
        return None
    return sum(
        1
        for entry in _group_entries(lines)
        if entry
        and _BULLET_RE.match(entry[0])
        and any(_FIELD_MARKER_RE.match(line) for line in entry[1:])
    )


def _has_direction_entry(text: str) -> bool:
    """True if the text carries a real ``## Direction`` **entry**, not just the heading.

    The heading alone is not evidence of a norm registry. An entry is a bullet
    carrying one of the anatomy's **fields** (:data:`_NORM_FIELDS`) — that is
    what separates a norm from a roadmap item, whose bullets carry none.

    Field-bearing rather than ``Why``-bearing, although ``docs/norms.md``
    § Anatomy makes ``Why`` the *required* field: doctor Health Check #10
    exists to report "every Direction entry carries a Why", and a Why-only
    definition makes that check vacuous, since the whyless entries it is meant
    to flag would stop being entries at all. Requiredness is a property the
    checks assert ABOUT entries, not the test for whether something IS one.

    Matching on the heading alone meant a section **empty of the thing being
    checked did not fail the check, it passed it silently** — the same shape as
    an unfilled template counting as a present artifact. Observed in the wild:
    a repo whose only ``## Direction`` section was a prioritized list of undone
    work certified as a ratified registry.

    :func:`_direction_lines` already yields exactly the right lines — heading
    lines excluded, soft-wraps joined — so this needs no parsing of its own.
    """
    return any(_FIELD_MARKER_RE.match(line) for line in _direction_lines(text))


#: The advisory raised when the backlog cache cannot answer. The evidence is hashed
#: into the advisory id, so it keeps its wording: a dismissal stays a dismissal.
_CACHE_UNAVAILABLE_TYPE = "backlog-cache-unreadable"
_CACHE_UNAVAILABLE_EVIDENCE = (
    "the backlog cache could not be read, so norm checks that read the backlog cannot run",
)


class _CacheUnanswerable(Exception):
    """The backlog cache could not answer, and why.

    Never leaves this module: :func:`_cache_advisory` turns it into the advisory
    above. **Reporting it is the point** — a probe that swallowed it and returned
    ``[]`` would be indistinguishable from one that ran and found nothing.
    """


def _cache_advisory(exc: "_CacheUnanswerable", scope: str) -> CouldNotLook:
    """The advisory for a backlog cache that could not be read, with its repair.

    Returned as :class:`~lib.advisory_store.CouldNotLook`: the check could not look,
    so an open ``revisit-due`` must stay open on this sync rather than resolve (R-2).

    The scope is interpolated because a fresh clone of any post-cutover product meets
    this at every session start until a sync runs, and a literal ``<placeholder>`` in
    that position is a command that does not run. It is quoted because it is read
    verbatim from the committed project state, and an agent runs this line.
    """
    return CouldNotLook([
        AdvisoryCandidate(
            type=_CACHE_UNAVAILABLE_TYPE,
            evidence=_CACHE_UNAVAILABLE_EVIDENCE,
            trigger_summary=(
                f"The check for passed `revisit:` dates could not run: {exc}. It is reporting "
                "nothing because it could not look, not because there is nothing to find."
            ),
            # Nothing for the owner to decide: the sync is mechanical and the agent's.
            # What they own is knowing that silence here is not a clean bill of health.
            owner_action=(
                "Nothing to decide — I will sync the backlog's local copy. Until that is "
                "done, treat the check's silence as unmeasured rather than clean."
            ),
            recommended_action=f"prawduct-hook backlog sync --repo {shlex.quote(scope)}",
            priority="info",
        )
    ])


def _live_scope(state: ProjectState) -> str | None:
    """The Issues scope whose cache holds the live backlog, or ``None`` when the live
    backlog is not on Issues (``backlog_selector.issues_repo``)."""
    return backlog_selector.issues_repo(state)


def _preferences_lines(codebase: Codebase) -> list[str]:
    """The product's `project-preferences.md`, split into lines (``[]`` if absent)."""
    text = _read_text(codebase.root / ".prawduct" / "artifacts" / "project-preferences.md")
    return text.splitlines() if text else []


def _norm_index_header(lines: list[str]) -> "tuple[int, list[str]] | None":
    """Locate the Enforcement **index** table: ``(header line number, cells)``.

    The index table is identified by its header row — a markdown table row whose
    first cell starts with ``Preference`` (the ratified header reads
    ``Preference / norm``; the pre-norm template read ``Preference``). The FIRST
    matching header decides, per the template's one-index-table-per-file shape.

    One locator, deliberately: both the "does the index carry the norm columns"
    question and the "does it carry a populated norm row" question must be
    answered about the SAME table. Locating it twice with different acceptance
    rules — the first ``Preference`` header vs. the first one carrying the
    columns — lets a file with two such tables get contradictory nudges out of a
    single read.
    """
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if cells and cells[0].startswith("Preference"):
            return idx, cells
    return None


def _norm_index_lacks_columns(codebase: Codebase) -> bool:
    """True when the preferences Enforcement index table exists but lacks the norm columns.

    Lacking either :data:`_NORM_INDEX_COLUMNS` cell means the table predates the
    norm index. No preferences file, or no such table, fails toward silence —
    there is nothing to extend, and structural absence of the registry is the
    first trigger arm's job."""
    header = _norm_index_header(_preferences_lines(codebase))
    if header is None:
        return False
    return not all(col in header[1] for col in _NORM_INDEX_COLUMNS)


# =============================================================================
# Probes
# =============================================================================


def probe_revisit_due(state: ProjectState, codebase: Codebase):
    """Fire when an open backlog item's ``revisit: YYYY-MM-DD`` date is past.

    The field carries two intents, and the probe cannot tell them apart: a norm
    exception's expiry (``docs/norms.md`` § Exceptions expire) and a dated re-check,
    such as a measurement booked for a date. The summary and owner line name both.

    Non-date ``revisit:`` values are ignored (the janitor Norm Health sweep walks
    event triggers). One stable advisory; the past-due items are listed in the
    summary (id-independent evidence keeps the advisory id put).

    **Two backends, one question.** Pre-cutover the clock is read from the
    markdown backlog's metadata bar; post-cutover from each open issue's
    ``prawduct`` block, served by the backlog cache. ``revisit:`` records intent
    (*granted until date X*), which no age-based query can reconstruct — so the
    cache arm reads the *field*, not a date column. The arm was dark until the
    field had a write path on the Issues backend (``backlog update --revisit``,
    #564); with one, items carry dated clocks that nothing fired, which is the
    silence ``docs/norms.md`` § Exceptions expire forbids. An unreadable store is
    reported as one (:func:`_cache_advisory`), never as "nothing due".

    **An external tracker** (``backlog_backend: external``): silent. Neither the
    file nor the cache is the live backlog there, and prawduct cannot read the
    tracker's clocks, so there is no store to ask; a repo left set from an earlier
    cutover is not consulted.

    An earlier pass retired the function outright, on the reasoning that exception
    clocks had already migrated to prose on the norm. **That is true of this repo
    and of no other**: for every markdown-backend product the probe was live and
    working, and ``docs/norms.md`` § Exceptions expire states the two-path split
    normatively — dated values fire mechanically here, event-bound ones in the
    janitor's sweep, which explicitly declines dated clocks *because* this fires
    them. Removing it would have taken a working control away from a whole class
    of products to suit one repo's arrangement, and left four surfaces promising a
    mechanism that no longer existed.
    """
    today = clock.now().date()
    scope = _live_scope(state)
    if scope is not None:
        try:
            labels = _cached_revisits_due(codebase, scope, today)
        except _CacheUnanswerable as exc:
            return _cache_advisory(exc, scope)
    else:
        if not backlog_selector.markdown_is_live(state):
            return []  # the markdown file is not the live backlog, and there is no Issues store to ask
        labels = _markdown_revisits_due(codebase, today)
    if not labels:
        return []
    listed = ", ".join(sorted(labels))
    return [
        AdvisoryCandidate(
            type="revisit-due",
            # The evidence is hashed into the advisory id (`advisory_store.compute_id`):
            # rewording it re-mints the id and lapses every dismissal, so it moves only with
            # a PROBE_VERSION bump (tests/test_advisory_evidence_pins.py).
            evidence=("one or more open backlog items carry a past-dated `revisit:` exception clock",),
            trigger_summary=(
                f"`revisit:` date passed on: {listed}. "
                "Do what the item scheduled, renew (fresh `revisit:` date + reason), or schedule removal."
            ),
            owner_action=(
                "For each item, decide what its date asks for. If it scheduled work for "
                "that date, confirm and I will do it. If it is an exception, decide whether "
                "it still earns its keep: renew it with a fresh date and a reason, or let it "
                "lapse and I will schedule the cleanup. Only you can say whether the original "
                "reason still holds."
            ),
            # `/prawduct:backlog` and not prose (docs/norms.md § Exceptions expire is the
            # rule; the pointer belongs here, not in text an owner reads). Renewing the
            # date and closing the item out are metadata edits this skill makes; scheduled
            # work is done first, then the item is shipped through it.
            recommended_action="/prawduct:backlog",
            priority="info",
        )
    ]


def _markdown_revisits_due(codebase: Codebase, today: date) -> list[str]:
    """Labels of open markdown-backlog items whose dated ``revisit:`` is past."""
    text = _read_text(_backlog_path(codebase))
    if not text:
        return []
    return [
        _label(item)
        for item in parse_backlog(text).items
        if not _is_dead(item) and (when := _parse_date(item.revisit)) is not None and when < today
    ]


def _cached_revisits_due(codebase: Codebase, scope: str, today: date) -> list[str]:
    """Ids of open Issues-backend items whose ``prawduct`` block carries a past
    dated ``revisit:``.

    Raises :class:`_CacheUnanswerable` when the store cannot answer, so the caller
    reports an outage rather than an empty result. Open means every non-terminal
    status (``cachequery.open_items``), the same set the markdown arm reaches by
    skipping dead items.
    """
    from .backlog import cachequery  # noqa: PLC0415 — lazy: only the post-cutover arm
    from .backlog.encode import parse_block  # noqa: PLC0415 — same

    result = cachequery.open_items(codebase.root, scope=scope, now=clock.now())
    if result.get("status") != "ok":
        err = result.get("error") or {}
        raise _CacheUnanswerable(err.get("message") or "unknown reason")
    due = []
    for row in result["data"].get("items") or []:
        when = _parse_date(parse_block(row.get("body")).get("revisit"))
        if when is not None and when < today:
            due.append(str(row.get("id")))
    return due


def registry_unratified(state: ProjectState, codebase: Codebase) -> list[str]:
    """Why the norm registry is unratified, or ``[]`` when it is ratified or not owed.

    Layer 2 of the structural-coverage chain, read by ``coverage-status``. Two arms:
    (a) no ``## Direction`` **entry** exists in ANY artifact — a heading with nothing
    normative under it is not a registry (:func:`_has_direction_entry`); (b) the
    preferences Enforcement index table lacks the norm columns
    (:func:`_norm_index_lacks_columns`). Both are gated on a strategy-class artifact
    existing. A recorded :data:`RATIFIED_FACT` answers it for everyone ("no norms to
    ratify" is a valid outcome). ``/prawduct:doctor``'s ratification flow resolves both."""
    if state.get(RATIFIED_FACT):
        return []
    paths = _artifact_paths(codebase)
    if not any(p.name in STRATEGY_CLASS_ARTIFACTS for p in paths):
        return []
    arms: list[str] = []
    texts = [_read_text(p) for p in paths]
    if not any(_has_direction_entry(t) for t in texts):
        # Two causes, two fixes: "no section" tells the owner ratification never
        # happened, which was false for a product whose entries the reader could
        # not see (#1011). Naming the second cause sends them to the entries.
        if any(_direction_scan(t)[0] for t in texts):
            arms.append(
                "`## Direction` sections exist, but no entry in them carries a field "
                "the registry reads (`Why:`, `Status:`, `Rulings:` or `Retroactivity:`)"
            )
        else:
            arms.append("no artifact has a `## Direction` section")
    if _norm_index_lacks_columns(codebase):
        arms.append("the preferences Enforcement table lacks the norm columns (Audit home / Why)")
    return arms


def register() -> None:
    """Register the dated-clock probe. Idempotent (register_probe overwrites)."""
    register_probe(FEATURE, "revisit-due", PROBE_VERSION, probe_revisit_due,
                   emits=(_CACHE_UNAVAILABLE_TYPE,))
