"""Reading `.prawduct/change-log.md` tag lines, and validating what they say.

This module knows **tags and nothing about plans**. Scope→plan resolution lives
in :mod:`lib.plan_index`; the two were one module named ``views`` that did both
jobs under a name describing neither, which is part of why a dual-reading defect
reached three consumers before anyone generalised it.

Tagged-entry format — one line after each ``## YYYY-MM-DD:`` header (blank lines
between are tolerated). New work is recorded as a change fragment
(``lib/change_fragments.py``), never here: this format is the change-log archive's,
which the release cut writes, and the live log's shipped history. **An archived
entry carries two keys**::

    <!-- prawduct: scope=pantry-v1 | release=v1.3.18 -->

Older entries carry two more, and the parser still accepts them because every
onboarded repo's committed log is full of them::

    <!-- prawduct: chunks=00,01,02 | release=v1.3.18 | status=shipped | scope=pantry-v1 -->

**Accepting is not the same as reading.** ``chunks`` and ``status`` are retired
and inert: nothing consults either, no value of them means anything, they are
neither rewritten nor removed, and the parser gives neither any treatment of its
own — each is kept as the plain string any unknown key is. Anything below describing them is describing what
a *historical* entry may contain. Keys, and who reads them:

* ``scope``   — the work identifier, named for the work rather than a version. Read by the release gate to
  answer which scopes already shipped in a release, and by :mod:`lib.plan_index`
  to find the plan that declares the same scope in its frontmatter.
* ``release`` — the version that carried this entry. Its ABSENCE marks a legacy
  entry release-pending, which releases no longer read: the release gate refuses
  on such an entry (``release_readiness.legacy_pending_refusals``), so a
  malformed value is an error rather than a curiosity (see
  :func:`validate_change_log_tags`).
* ``chunks``  — chunk IDs. **RETIRED**, with the derived views that were its
  only reader. It is no longer split on commas, and two tag lines setting it to
  different values are a conflict like any other key's. Which chunks an entry
  shipped belongs in the entry BODY, where release notes and readers look.
* ``status``  — ``shipped`` | ``merged``. **RETIRED**, with ``chunks``: nothing
  reads it and the commands that wrote it are gone. Release-pending is now
  carried by the ABSENCE of ``release=`` alone. Historical entries carrying
  either value still parse, because the parser preserves unknown keys and both
  are now among them. A tag line a change adds or edits that still carries
  either is refused at the PR boundary when the log is tracked
  (:data:`RETIRED_TAG_KEYS`).

Unknown keys are preserved verbatim so a future reader can pick them up without
a schema bump. Entries with no tag line are ignored — untagged historical
entries coexist with tagged ones.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


# Where the log lives, relative to the product root. Homed here — the module
# named for the file — because three unrelated readers (the PR-boundary entry
# check, the release gate, the merge-attribute advisory) each need the literal,
# and a path spelled independently in each is a path that can be corrected in
# one place and stay wrong in the other two.
CHANGE_LOG_REL_PATH = ".prawduct/change-log.md"

TAG_LINE_RE = re.compile(r"<!--\s*prawduct:\s*(.+?)\s*-->")
H2_RE = re.compile(r"^##\s+(.+?)\s*$")


@dataclass
class ChangeLogEntry:
    """A change-log entry with optional tagged metadata."""

    title: str
    tags: dict[str, object] = field(default_factory=dict)
    line_number: int = 0  # 1-indexed line of the H2 header
    # How many `<!-- prawduct: ... -->` lines headed this entry. The canonical
    # format is exactly one; >1 means the tags above are a union and
    # `validate_change_log_tags` will warn.
    tag_line_count: int = 0
    # Keys set twice to DIFFERENT values — first-wins, the losing value recorded
    # here for the error. Both halves of that shape land here: a repeat WITHIN
    # one tag line (`parse_tag_line_with_conflicts`) and a repeat ACROSS two
    # (`_merge_tag_line`). They were not always both caught; see the former.
    tag_conflicts: list[str] = field(default_factory=list)
    # Tag lines found in the entry's body, PAST the block that heads it — so
    # they were parsed by nobody and their pairs are in no `tags` dict. This is
    # what a union merge of a two-sided tag-line edit actually produces: the
    # driver concatenates whole hunks, so the second version lands after the
    # first version's prose rather than beside it, and the head-of-body loop
    # stops at the first prose line. Counted rather than merged: merging would
    # change which value wins on a shape nobody authored deliberately, while the
    # failure worth preventing is that it is read by NOTHING and says so.
    unconsumed_tag_lines: int = 0

    # A `shipped_chunks` property stood here, composing `status=shipped` with
    # `chunks=` to answer "which chunks did this entry ship". Both keys are
    # retired and its only caller — the derived-view regenerator that flipped
    # checkboxes from that answer — is gone, so it was retired with them rather
    # than left as a helper with no consumer. Both keys still PARSE, as plain
    # strings: the parser preserves unknown keys, and both are now among them.


def parse_tag_line(tag_body: str) -> dict[str, object]:
    """Parse the body of a tag line (between ``prawduct:`` and ``-->``).

    Pipe-delimited ``key=value`` pairs, every value kept as a plain string.
    Unknown keys are preserved as-is so a future reader can pick them up without
    a schema bump.

    Kept as the dict-returning form because eight call sites want only the
    pairs. :func:`parse_tag_line_with_conflicts` is the same parse with the
    duplicate report, and the parser uses that one.
    """
    tags, _conflicts = parse_tag_line_with_conflicts(tag_body)
    return tags


def parse_tag_line_with_conflicts(
    tag_body: str,
) -> tuple[dict[str, object], list[str]]:
    """:func:`parse_tag_line` plus the keys this line set more than once.

    **A key repeated WITHIN one tag line is the same defect as one repeated
    ACROSS two, and it was the unguarded half.** Cross-line duplicates have been
    caught since :func:`_merge_tag_line` existed; a same-line repeat was assigned
    last-wins into a bare dict with nothing recorded, so
    ``release=unreleased | release=v3.2.8`` parsed clean and
    ``scope=alpha | scope=beta`` silently re-attributed an entry to a scope its
    author never named. That is precisely the shape the single validator is
    required to cover — malformed value, duplicate key, duplicate tag line — and
    the incident behind it (``release=unreleased`` on six entries hiding a whole
    branch from a release) is a duplicate-key failure, not a malformed-value one.

    **First-wins, matching :func:`_merge_tag_line`.** The two halves of "this key
    was set twice" now resolve the same way, so the resolved value does not
    depend on which side of a line break the repeat fell on. The resolution is
    close to moot in practice — a recorded conflict is a hard error from
    :func:`validate_change_log_tags`, so nothing downstream consumes the value —
    but a parser that resolves one way here and the other way there is the
    inconsistency that makes a repair unpredictable.
    """
    tags: dict[str, object] = {}
    conflicts: list[str] = []
    for part in tag_body.split("|"):
        part = part.strip()
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        k = k.strip()
        v = v.strip()
        if not k:
            continue
        if k in tags:
            if tags[k] != v:
                conflicts.append(f"{k}: kept {tags[k]!r}, ignored {v!r}")
            continue  # first-wins, as across lines
        tags[k] = v
    return tags, conflicts


def _merge_tag_line(entry: ChangeLogEntry, new_tags: dict[str, object]) -> None:
    """Merge a subsequent tag line's pairs into an entry, union semantics.

    A key not yet present is adopted; a key already present with a *different*
    value is first-wins, the ignored value recorded in ``tag_conflicts`` so
    :func:`validate_change_log_tags` can surface it. (``chunks`` lists were once
    concatenated here; the key is retired and gets no treatment of its own.)
    """
    for k, v in new_tags.items():
        if k not in entry.tags:
            entry.tags[k] = v
            continue
        existing = entry.tags[k]
        if existing != v:
            entry.tag_conflicts.append(f"{k}: kept {existing!r}, ignored {v!r}")


def parse_change_log(content: str) -> list[ChangeLogEntry]:
    """Parse change-log markdown into a list of entries.

    An entry is ``## YYYY-MM-DD: title`` followed (after up to a few blank
    lines) by ``<!-- prawduct: key=value | ... -->``. The tag block, if present,
    must begin before the next non-blank content line under the H2.

    The canonical format is ONE tag line per entry, but **all consecutive** tag
    lines at the head of the body are consumed (blank lines between them
    tolerated, the same leniency as before the first one). The historical
    first-line-only parse silently dropped the later lines' pairs, which nearly
    shipped a second line's ``chunks=`` unflipped at v2.1.0. Multiple lines are
    unioned per :func:`_merge_tag_line`, ``tag_line_count`` records how many were
    seen, and :func:`validate_change_log_tags` warns on >1 and errors when they
    disagree.

    **A tag line after intervening prose is still body content, never entry
    metadata — and it is now COUNTED rather than passed over in silence**
    (``unconsumed_tag_lines``). That shape is not a typo somebody makes; it is
    what ``merge=union`` produces from a two-sided edit to one entry's tag line,
    because the driver concatenates whole hunks and the second version therefore
    lands after the first version's prose. Parsing it as metadata would let a
    merge decide which ``release=`` wins; not noticing it at all let a merge
    delete one silently.
    """
    entries: list[ChangeLogEntry] = []
    lines = content.splitlines()
    i = 0
    while i < len(lines):
        m = H2_RE.match(lines[i])
        if not m:
            i += 1
            continue
        entry = ChangeLogEntry(title=m.group(1), line_number=i + 1)
        j = i + 1
        while j < len(lines):
            stripped = lines[j].strip()
            if not stripped:
                j += 1
                continue
            tag_match = TAG_LINE_RE.search(lines[j])
            if not tag_match:
                # First non-blank non-tag line ends the tag block.
                break
            new_tags, same_line_conflicts = parse_tag_line_with_conflicts(
                tag_match.group(1)
            )
            entry.tag_conflicts.extend(same_line_conflicts)
            entry.tag_line_count += 1
            if entry.tag_line_count == 1:
                entry.tags = new_tags
            else:
                _merge_tag_line(entry, new_tags)
            j += 1
        # ...and then the rest of the entry, for tag lines nothing consumed.
        # Scanned to the next header rather than stopping at the block above,
        # because that block's terminator — the first prose line — is exactly
        # what a union merge inserts between the two versions of an edited tag
        # line. Without this the second version is invisible to every reader,
        # which is the silent half of the trade the merge attribute makes.
        k = j
        while k < len(lines) and not H2_RE.match(lines[k]):
            if _is_standalone_tag_line(lines[k]):
                entry.unconsumed_tag_lines += 1
            k += 1
        entries.append(entry)
        i += 1
    return entries


def _is_standalone_tag_line(line: str) -> bool:
    """Whether ``line`` IS a tag line, rather than prose that mentions one.

    Two conditions, and both are load-bearing against the corpus this runs on:
    the line must *begin* with the comment (a sentence quoting a tag line
    mid-prose is documentation, and this change log contains one), and it must
    carry at least one real ``key=value`` (``<!-- prawduct: … -->`` written as an
    illustration parses to nothing). ``TAG_LINE_RE`` alone matches both of those
    and would report the file that documents the format as malformed.
    """
    stripped = line.strip()
    if not stripped.startswith("<!--"):
        return False
    match = TAG_LINE_RE.search(stripped)
    if not match:
        return False
    tags, _conflicts = parse_tag_line_with_conflicts(match.group(1))
    return bool(tags)


@dataclass(frozen=True)
class TagSection:
    """One tag line of an entry and the prose under it, up to the next tag line."""

    tags: dict[str, object]
    #: Keys this one line set more than once (:func:`parse_tag_line_with_conflicts`).
    conflicts: tuple[str, ...]
    body: str


def tag_sections(entry_text: str) -> tuple[str, list[TagSection]]:
    """``(lead, sections)``: an entry cut at each of its standalone tag lines.

    ``entry_text`` is one entry, header line first. ``lead`` is the text between
    the header and the first tag line, and each section holds one tag line's own
    pairs — not merged with its neighbours', unlike :func:`parse_change_log` — and
    the stripped prose under it. An entry holding several changes, each written
    as a tag line over its own paragraph, reads here as one section per change;
    a duplicated tag line reads as a section with an empty body.
    """
    lines = entry_text.splitlines()[1:]
    starts = [i for i, line in enumerate(lines) if _is_standalone_tag_line(line)]
    if not starts:
        return "\n".join(lines).strip(), []
    sections = []
    for n, start in enumerate(starts):
        end = starts[n + 1] if n + 1 < len(starts) else len(lines)
        tags, conflicts = parse_tag_line_with_conflicts(TAG_LINE_RE.search(lines[start]).group(1))
        sections.append(TagSection(tags, tuple(conflicts), "\n".join(lines[start + 1 : end]).strip()))
    return "\n".join(lines[: starts[0]]).strip(), sections


#: Keys a tag line being written must not carry. The parser keeps accepting them, because
#: every onboarded repo's history is full of them; what it cannot do is tell an
#: author they are dead, and a key that parses clean looks live. Copied forward
#: from a neighbouring entry, ``chunks=`` kept reaching PR review. The
#: PR-boundary entry probe refuses one by reading this set, so retiring a third
#: key is one edit here.
RETIRED_TAG_KEYS = ("chunks", "status")


def retired_keys_on(line: str) -> list[str]:
    """The retired keys ``line`` sets, in :data:`RETIRED_TAG_KEYS` order.

    Empty for any line that is not a standalone tag line, so a sentence quoting
    an old tag line (as this log's own history does) is not one. Callers pass
    only the lines a change ADDED, which keeps historical entries out of it.
    An edited old tag line is an added line too, and is meant to be caught: a
    change that touches the line can drop the dead key in the same edit.
    """
    if not _is_standalone_tag_line(line):
        return []
    tags, _conflicts = parse_tag_line_with_conflicts(TAG_LINE_RE.search(line).group(1))
    return [key for key in RETIRED_TAG_KEYS if key in tags]


# Three or four numeric parts: some products tag four (`v1.2.3.4`), and refusing
# them left their change-log archive and release gate unusable. The fourth part
# is explicit rather than open-ended, so a mistyped version still fails closed.
RELEASE_VALUE_RE = re.compile(r"^v\d+\.\d+\.\d+(?:\.\d+)?(?:-[0-9A-Za-z.]+)?$")


def normalize_version(release: str) -> str:
    """``3.2.0`` and ``v3.2.0`` name the same release; tags carry the ``v``.

    Public because ``release_verification`` needs the identical rule: the two
    gates sit at opposite ends of the same release and must agree on what the
    operator's argument means, and a second copy is how they would stop agreeing.
    """
    return release if release.startswith("v") else f"v{release}"


def release_order(version: object) -> "tuple | None":
    """An ordering key for a release value (:data:`RELEASE_VALUE_RE`, its ``v``
    optional: :func:`normalize_version`), else None.

    The one home of release order: a date an entry carries says when it was
    written, not which release cut it. A prerelease sorts below its release, and
    prerelease identifiers compare as SemVer orders them: split on dots, a
    numeric identifier by number and below any alphanumeric one, and a shorter
    run below a longer one it begins (``rc.9`` < ``rc.10`` < ``rc.10.1``)."""
    version = normalize_version(version) if isinstance(version, str) else ""
    if not RELEASE_VALUE_RE.match(version):
        return None
    numbers, _, pre = version[1:].partition("-")
    release = tuple(int(part) for part in numbers.split("."))
    if not pre:
        return release, (1,)
    return release, (0, tuple((0, int(part), "") if part.isdigit() else (1, 0, part)
                              for part in pre.split(".")))


def release_rank(release: object, date: str) -> tuple:
    """How a scope's tagged entries order: by release (:func:`release_order`),
    a tag that is no version below every version, and the ``date`` only between
    entries the release cannot tell apart. The maximum is the scope's newest
    entry of its highest release."""
    order = release_order(release)
    return (0, (), date) if order is None else (1, order, date)


def validate_change_log_tags(
    entries: list[ChangeLogEntry],
) -> tuple[list[str], list[str]]:
    """Check the tag lines, returning ``(errors, warnings)``.

    One validator over the three failure shapes that can affect a **surviving**
    tag key — malformed value, the same key set twice to different values, and
    an entry assembled from more than one tag line. Its caller is the size
    archive (``change_log_archive``), which refuses to move entries out of a log
    carrying an error, because a bad ``release=`` is what makes pending work look
    shipped. The release gate stopped calling it when releases moved to fragments
    only (#1125): it now refuses a malformed ``release=`` on a live-log entry as
    ``legacy-pending-entry``, through the migration's own converter.

    **Errors** (the caller fails closed — an unevaluable record must never read
    as "fine"):

    * ``release=`` present but not a version. This fails in the worst possible
      direction. The release-pending set is every ``scope=``-tagged entry with
      NO ``release=``, so *any* value at all — including a placeholder naming
      the absence — removes the whole scope from that set, and the gate answers
      "nothing to cut" while the work never ships. That is not hypothetical:
      ``release=unreleased`` on six entries hid an entire branch from the
      v3.2.8 release, and it read as deliberate, which is exactly why nothing
      questioned it. Release-pending is *statusless with no* ``release=`` *tag*.
      Accepts ``vMAJOR.MINOR.PATCH`` or a four-part ``vMAJOR.MINOR.PATCH.N``,
      either with an optional ``-suffix``.
    * Tag lines that CONFLICT. When several tag lines set one scalar key to
      different values, :func:`_merge_tag_line` keeps the first — a repair that
      may have picked the wrong one (two ``release=`` lines disagreeing about
      whether something shipped). Fix the entry; do not guess.

    **Warnings** (the caller reports and proceeds):

    * More than one tag line on an entry. The union produces correct output, so
      this is a style problem the repair already fixed — surfaced so the author
      merges the lines, not to stop a release.

    Entries whose tags are absent are never flagged: an untagged historical
    entry is not a malformed tagged one.
    """
    errors: list[str] = []
    warnings: list[str] = []
    for entry in entries:
        where = f"change-log entry {entry.title!r} (line {entry.line_number})"

        release = entry.tags.get("release")
        if release is not None and not (
            isinstance(release, str) and RELEASE_VALUE_RE.match(release)
        ):
            errors.append(
                f"{where} has release={release!r}, which is not a version — "
                f"expected vMAJOR.MINOR.PATCH or vMAJOR.MINOR.PATCH.N (e.g. v1.2.3 "
                f"or v1.2.3.4), optionally with a -suffix. Any release= tag marks "
                f"this entry as already released, so its whole scope drops out of "
                f"the release-pending set and the work never ships. If the entry "
                f"has shipped, set release= to the version it shipped in; if it "
                f"has not, delete the tag — release-pending is statusless with NO "
                f"release= tag."
            )

        if entry.tag_conflicts:
            # The remedy differs by shape, so the message must not assume the
            # cross-line one: a single tag line setting `scope=` twice has
            # nothing to merge, and telling its author to merge tag lines sends
            # them looking for a second line that is not there.
            span = (
                f"across its {entry.tag_line_count} prawduct tag lines"
                if entry.tag_line_count > 1
                else "on its prawduct tag line"
            )
            errors.append(
                f"{where} sets the same key twice to different values {span} "
                f"(kept first-wins: " + "; ".join(entry.tag_conflicts) + ") — the "
                f"wrong value may have won. Resolve the conflict so each key is "
                f"set exactly once."
            )

        if entry.tag_line_count > 1:
            warnings.append(
                f"{where} has {entry.tag_line_count} prawduct tag lines — the "
                f"canonical format is one per entry; the pairs were unioned "
                f"across them. Merge them into a single tag line."
            )

        if entry.unconsumed_tag_lines:
            warnings.append(
                f"{where} has {entry.unconsumed_tag_lines} prawduct tag line(s) "
                f"further down its body, past the prose — READ BY NOTHING, so "
                f"any `release=` or `scope=` they set is invisible to this gate. "
                f"This is what a `merge=union` merge makes of a two-sided edit "
                f"to one entry's tag line: both versions survive, and only the "
                f"first is metadata. Fold the values you meant to keep into the "
                f"tag line under the header and delete the stray."
            )
    return errors, warnings
