"""Deterministic record-lint — the checks a reviewer should never re-derive.

On 2026-07-29, 57% of the day's Critic findings targeted hand-authored
governance *records* rather than shipped behavior: a dangling ``file:line``
citation, a backlog id that no longer exists, a ``governed_by:`` block that
disposed of one of an artifact's three norms, a test-count claim corrected three
times. Each correction is a commit, each commit extends HEAD, and that is how a
record defect buys a review round.

None of those need judgment. This module answers them in code, at dispatch
time, and :func:`lint_records` results ride the Critic's dispatch manifest;
``critic_consolidate.record_lint_partial`` delivers them into the review at the
severities :data:`SEVERITY` assigns, so no reviewer re-derives or restates one.

**Rated here, never at dispatch.** A result never refuses a dispatch; it gates
only as a finding of the review that carried it. What a result must never do is
*silently pass* — a check that cannot read its inputs reports itself
``unchecked`` with a reason (the same posture the per-language dispatch norm
requires of the compliance canary), because an unrun check and a clean one are
otherwise indistinguishable at the output.

**Cost is proportional to the diff, never the repo** — with three named
exceptions. ``retired-claim-survives``'s subject is text the diff did not
touch (``retired_claims`` states its cost); it is also the one check that reads
beyond the record set, into every tracked file: the phrase it looks for is a
record's own retired wording, so a hit grades the record's sweep, not the
product's content. ``late-requirement-record`` checks an added record's id
against every record in the product, so it searches the product's markdown for
the section — one ``git grep``, paid only when the diff added a record. The
test-scope arm (``determinism_lint``) lists both trees' file names, never their
contents, to know which conftest is the root and which packages are the
product's own — paid only when the change touches a test file or a package
``__init__.py``.
Consumers are ~20x this
repo's size, so every line-scoped check reads only the lines a change *added*
(``git diff --unified=0``) rather than re-scanning whole files. That is also why
the tripwire below does not drown in history: ``.prawduct/change-log.md`` holds
years of suite-total claims, and linting the added lines of a changed record
sees only the entry just written.

**Yield is observable** (``nonfunctional-requirements.md`` § Direction —
proportionality ratchets both ways; a control born after 2026-07-29 emits its
yield at birth). This control does not print-and-forget: its per-check counts
land in the dispatch manifest, and ``critic_consolidate`` carries them into the
review **fact**, so "how often did record-lint fire, and on what" is a query
over the evidence store rather than an argument. The yield *query* is the
janitor's Norm Health sweep, deliberately not here.

**Records are markdown, plus the governance state under ``.prawduct/``.** Prose
is where most hand-authored claims live, so ``.md`` anywhere in the repo is a
record. But it is not where they *all* live, and the gap was not hypothetical:
this module's suite-total tripwire swept the plugin's markdown clean while ten
governed products carried a hand-maintained test count in
``.prawduct/project-state.yaml`` — one of them on a single line of roughly 52 KB
— and markdown-only could not see any of it. So a YAML file **directly under a
``.prawduct/`` directory** is a record too: that file is hand-authored, it is
asserted as a product's source of truth, and it is exactly as prone to a claim
that drifts. Classification stays by path and suffix — no content is read and no
language is classified (``architecture.md`` § Direction: Python-implemented,
never Python-specific).

**Scoped to governance state, never to YAML generally.** A product's CI config,
its lockfiles and its own app config are its data, not governance records;
linting them would put this control in the business of grading product content.
The markdown-specific checks are unaffected because each already selects its own
inputs — ``governed-by-gap`` by build-plan name (``.md$``) — rather than trusting
the record set to be markdown; tests pin that, so widening the set here cannot
silently widen them.

Archived history is excluded whatever its suffix: it is not being asserted any
more.
"""

from __future__ import annotations

import re
from pathlib import Path

from . import (
    buildplan_refs,
    cache_verdict_lint,
    determinism_lint,
    evidence,
    gitstate,
    late_requirements,
    learnings_files,
    plan_index,
    retired_claims,
)

#: Every check this module can run, in manifest order. Named so a consumer can
#: tell "ran and found nothing" from "never ran" (see ``unchecked`` below).
CHECKS = (
    "chunk-ref-missing",
    "governed-by-gap",
    "suite-total-claim",
    "learnings-over-budget",
    "learnings-budget-unreasoned",
    "learnings-core-raise-unapproved",
    "learnings-rule-too-long",
    "learnings-rule-body",
    "learnings-area-dead",
    "change-fragment",
    "retired-claim-survives",
    "late-requirement-record",
    *determinism_lint.CHECKS,
    *cache_verdict_lint.CHECKS,
)

#: Each check's severity at the boundary stage, ``None`` meaning an observation.
#: This table is the one home of those ratings: ``critic_consolidate`` delivers
#: every result into the review at them, so no reviewer restates a result. A
#: check missing here (a new one, before it is rated) is an observation.
SEVERITY = {
    "chunk-ref-missing": "blocking",
    "governed-by-gap": "warning",
    "suite-total-claim": None,
    "learnings-over-budget": "blocking",
    "learnings-budget-unreasoned": "blocking",
    "learnings-core-raise-unapproved": "warning",
    "learnings-rule-too-long": "blocking",
    "learnings-rule-body": "blocking",
    "learnings-area-dead": "warning",
    "change-fragment": "warning",
    "retired-claim-survives": "warning",
    "late-requirement-record": "warning",
    # A change that widens every test's dependency closure (a root conftest's
    # first-party import, an importing autouse fixture, an import-everything
    # package `__init__`) blocks at the boundary, because that cost lands on every
    # test at once. The clock and randomness reads cost determinism one helper or
    # module at a time.
    determinism_lint.CONFTEST_CHECK: "blocking",
    determinism_lint.AUTOUSE_CHECK: "blocking",
    determinism_lint.INIT_CHECK: "blocking",
    determinism_lint.CLOCK_FAKE_CHECK: "warning",
    determinism_lint.CLOCK_IMPORT_CHECK: "warning",
    # An undeclared uncacheable cause on the reviewed tree, where the product
    # turned `Test caching` on at zero: blocking at the boundary, an observation
    # inside (owner ruling on #1244, 2026-12-02). Its could-not-check entries are
    # an observation at every stage (`_UNCHECKED_SHAPES`), never one step down.
    cache_verdict_lint.CHECK: "blocking",
}

#: The checks whose blocking result stays a finding at the INNER stage too: a
#: missing declared deliverable is a silently dropped requirement, which the
#: inner BLOCKING set names. A learnings budget row blocks only at the boundary.
INNER_BLOCKING = frozenset({"chunk-ref-missing"})

#: The ``unchecked`` shapes that do not inherit one step below the check's
#: severity: the test-caching check's could-not-check, an observation, and the
#: three ``chunk-ref-missing`` ones. A deliverable check that could not run is
#: indistinguishable from one that passed, so it blocks; a plan-less scope the
#: change-log declares, and a subject half-inferred, are assumptions that no
#: edit clears, so they are observations.
_UNCHECKED_SHAPES = (
    ("chunk-ref-missing unchecked", "blocking"),
    # The test-caching merge check could not read a verdict: an observation at
    # every stage, because a pool outage must not block a merge (owner, 2026-12-02).
    (cache_verdict_lint.UNCHECKED_PREFIX, None),
    ("chunk-ref-missing no-subject", None),
    ("chunk-ref-missing graded chunk", None),
)
_UNCHECKED_CHECK_RE = re.compile(r"^([a-z][a-z-]*)")


def _unchecked_severity(reason: str) -> "tuple[str, str | None]":
    """``(check, boundary severity)`` for one ``unchecked`` entry: the shape
    table first, else one step below the named check's severity (BLOCKING →
    WARNING, anything else an observation)."""
    m = _UNCHECKED_CHECK_RE.match(reason)
    check = m.group(1) if m else "record-lint"
    for prefix, severity in _UNCHECKED_SHAPES:
        if reason.startswith(prefix):
            return check, severity
    return check, ("warning" if SEVERITY.get(check) == "blocking" else None)


def graded(result: "dict | None") -> list[dict]:
    """Every result and ``unchecked`` entry of a ``lint_records`` result, each
    as ``{check, severity, where, detail, path}`` at its BOUNDARY severity
    (``None`` = an observation). ``path`` is the repo file the result is about,
    or ``None`` when its subject is not a file (a chunk). The stage narrowing is
    the review's to apply (``critic_consolidate``), since the stage is a fact
    about the review, not about the record."""
    if not isinstance(result, dict):
        return []
    items: list[dict] = []
    for finding in result.get("findings") or []:
        if not isinstance(finding, dict) or not isinstance(finding.get("check"), str):
            continue
        check = finding["check"]
        path = finding.get("path") if isinstance(finding.get("path"), str) else None
        where = path or "?"
        if finding.get("line"):
            where = f"{where}:{finding['line']}"
        items.append({
            "check": check,
            "severity": SEVERITY.get(check),
            "where": where,
            "detail": str(finding.get("detail") or ""),
            "path": None if check == "chunk-ref-missing" else path,
        })
    for reason in result.get("unchecked") or []:
        if not isinstance(reason, str) or not reason.strip():
            continue
        check, severity = _unchecked_severity(reason)
        items.append({
            "check": check, "severity": severity, "where": "unchecked",
            "detail": reason, "path": None,
        })
    return items


# Two checks were built, measured, and REMOVED before this shipped — recorded
# here because the removal is the norm working, not an omission to be helpfully
# restored (`nonfunctional-requirements.md` § Direction: a control that fires
# and catches nothing is removed by default).
#
# - **dangling-ref** (every backticked `file`/`file:line` citation in a changed
#   record resolves). On the 40-file branch that introduced it: 3 findings, 0
#   true positives. Every hit was prose that is path-SHAPED and not a path —
#   `backlog.md:307/311/315`, `parents/exist_ok` — because a multi-line citation
#   keeps its slashes past `_ref_path_part`, which strips only a trailing `:N` or `:name`.
#   Chunk deliverables, the citations that actually gate anything, are covered
#   by `chunk-ref-missing` below.
# - **unknown-backlog-id** (ids cited in a record exist). 0 findings, and on the
#   Issues backend it could only ever report `unchecked`.
#
# Re-adding either needs evidence that the class costs review rounds — which the
# `record_lint` counts now in every review fact can supply, and argument cannot.

#: History, not live assertion — an archived record is excluded from every check.
_ARCHIVE_MARKERS = ("/archive/", "archive/")


#: A suite-total test claim in durable prose — the subtraction's tripwire. The
#: evidence store already records pass/fail per tree (``test-evidence record``),
#: so a number here is a hand-maintained copy of a machine-held fact, and it
#: drifts. Deliberately narrow: 3+ digits, or an explicit "full suite"/"total"
#: framing. A two-digit count is nearly always a scoped or delta count
#: (``+14 tests``, ``28 tests``), which is a different claim and not this one's
#: business. A leading ``+``/``-``/``.``/``/`` blocks the first arm so a delta or
#: a version fragment never reads as a total. The second arm exists only for a
#: two-digit suite claim ("full suite 99 passing"), which the first arm's digit
#: floor would miss; a bare "total" was deliberately dropped from it, because
#: "a total of 25 backlog items" is not a test claim, and a tripwire that fires
#: on prose like that gets ignored — which costs more than the claim it catches.
_SUITE_TOTAL_RE = re.compile(
    r"(?<![\w.+/-])\d{3,6}\s*(?:tests?|passing|green|pass(?:ed|es|ing)?)\b"
    r"|(?:(?:full|whole|entire) suite|suite total)\W{0,12}\d{2,6}",
    re.IGNORECASE,
)

# --- YAML frontmatter `governed_by:` shape (line-based; this codebase carries no
# YAML dependency — `core.read_str_yaml_key` is the same posture). ------------
_FRONTMATTER_FENCE = "---"
_GOVERNED_BY_RE = re.compile(r"^governed_by:\s*$")
_TOP_LEVEL_KEY_RE = re.compile(r"^[A-Za-z_][\w-]*:")
#: ``- artifact: <value>``; quotes around the value are allowed, as YAML does.
_ARTIFACT_ENTRY_RE = re.compile(r"""^(\s*)-\s+artifact:\s*["']?([^\s"']+)["']?\s*$""")
#: A bare-path entry, ``- .prawduct/artifacts/x.md`` — a scalar item, so it
#: can carry no ``dispositions:``. Quotes around the path are allowed.
_BARE_PATH_ENTRY_RE = re.compile(r"""^(\s*)-\s+["']?([^\s:"']+)["']?\s*$""")
_DISPOSITIONS_KEY_RE = re.compile(r"^(\s*)dispositions:\s*$")
_LIST_ITEM_RE = re.compile(r"^(\s*)-\s+\S")
#: Where a YAML *value* begins on a line: after a `- ` item marker, after a
#: `key: `, or after both. A `"` only opens a quoted scalar in that position —
#: anywhere else in a plain scalar it is an ordinary character — so anchoring
#: here is what keeps `_frontmatter_break` from calling `msg: he said "hi"` a
#: defect. **A marker is REQUIRED**, which is what excludes the continuation
#: line of a multi-line PLAIN scalar that happens to begin with a quote
#: (`"the thing" is true`, wrapped under an unquoted `note:`): that line opens
#: nothing, and reading it as an opener reported legal YAML as broken.
_VALUE_START_RE = re.compile(
    r"^\s*(?:-\s+(?:[A-Za-z_][\w.-]*:\s+)?|[A-Za-z_][\w.-]*:\s+)(?P<value>\S.*)$"
)
#: What may legally follow a closing double quote in block context: a comment,
#: or the colon of a QUOTED KEY (``- "a b": 1``). Anything else is content
#: stranded after the close, which is the break this grades.
#:
#: **Deliberately NOT the flow-collection punctuation** ``,``/``]``/``}``. Those
#: look like they belong — a scalar inside a multi-line ``[...]`` closes onto
#: them — but a flow continuation line carries no ``- ``/``key: `` marker, so
#: :data:`_VALUE_START_RE` never opens a scalar on one and the branch is
#: unreachable for that shape. Where they ARE reachable is with a scalar already
#: open, which is precisely the break case: in ``a: "one`` / ``b: ", two"`` the
#: unterminated scalar swallows the next line and closes on its quote, stranding
#: ``, two"``. Admitting ``,`` there suppressed the exact defect this check was
#: built for, silently, on a machine-answered channel the review delivers verbatim.
_LEGAL_AFTER_CLOSING_QUOTE = frozenset("#:")

#: A value that opens a BLOCK scalar (``|``/``>`` with any chomping or
#: indentation indicator). Everything more-indented below it is literal text,
#: quotes included — a `>-` note quoting `"inapplicable, because —"` is the real
#: shape that made this necessary, not a hypothetical.
_BLOCK_SCALAR_RE = re.compile(
    r"^(?P<indent>\s*)(?:-\s+)?(?:[A-Za-z_][\w.-]*:\s+)[|>][-+]?\d*\s*(?:#.*)?$"
)

#: A build plan by filename. The `governed_by:` check reads plans only. Two
#: conventions are live: the `build-plan-<scope>.md` prefix form, and the
#: scope-named `<scope>-plan.md` suffix form (`artifacts/v1.6.0-foo-plan.md`). Matching only the prefix form
#: would skip a scope-named plan silently — and silently is the whole problem,
#: since a plan that is never read reports zero gaps exactly like a complete one.
_BUILD_PLAN_RE = re.compile(r"(^|/)(?:build-plan[^/]*|[^/]*-plan)\.md$")


def is_build_plan(rel: str) -> bool:
    """Whether a repo-relative path is a build plan among prawduct's artifacts."""
    return rel.startswith(".prawduct/artifacts/") and bool(_BUILD_PLAN_RE.search(rel))


# ---------------------------------------------------------------------------
# Record classification
# ---------------------------------------------------------------------------


#: Governance state files: YAML sitting directly inside a ``.prawduct/`` dir.
#: Anchored on the directory rather than on the name so a product that adds a
#: second state file is covered, while a YAML one level deeper — under
#: ``.prawduct/artifacts/`` or a product's own tree — is not: nesting is how
#: this stays a check on a repo's declared state rather than on its data.
_STATE_RECORD_RE = re.compile(r"(^|/)\.prawduct/[^/]+\.ya?ml$")


def is_record(path: str) -> bool:
    """True when ``path`` is a governance record this module lints.

    Markdown anywhere, or YAML directly under a ``.prawduct/`` directory; never
    archived. Path and suffix only by design: no content is read to decide, and
    no language is classified.
    """
    if not (path.endswith(".md") or _STATE_RECORD_RE.search(path)):
        return False
    return not any(marker in f"/{path}" for marker in _ARCHIVE_MARKERS)


def records_in(paths: "list[str] | None") -> list[str]:
    """The record subset of ``paths`` (order preserved, None-safe)."""
    return [p for p in (paths or []) if is_record(p)]


# ---------------------------------------------------------------------------
# Added-line extraction — the cost boundary
# ---------------------------------------------------------------------------


_HUNK_RE = re.compile(r"^@@+ .*?\+(\d+)(?:,\d+)? @@")


def _added_lines(
    project_dir: Path, base_tree: str, head_tree: str, paths: list[str]
) -> "dict[str, list[tuple[int, str]]] | None":
    """``{path: [(line_num, text), ...]}`` for the lines each path ADDED between
    two trees.

    ``None`` when the diff cannot be computed — the caller reports the check
    ``unchecked`` rather than treating an unreadable diff as an empty one.
    ``--unified=0`` means no context lines, so inside a hunk every ``+`` line is
    genuinely added and the hunk header carries its new-file line number.

    **One git call for every path, not one per path.** At consumer scale a
    change can touch hundreds of records, and a subprocess each would make this
    control's cost scale with the number of files rather than with the diff —
    the exact shape the language-agnosticism norms were written to prevent
    (`architecture.md` § Direction).

    A path absent from the result changed in a way this parser saw no added
    lines for (a pure deletion, a mode change); the caller reads a missing key
    as "nothing added", which is correct and distinct from the ``None`` above.
    """
    rc, out, _err = evidence.run_git(
        project_dir,
        # git C-quotes a header's name when it holds a non-ASCII byte, a quote or a
        # backslash (`"a/caf\303\251.md"`); `_parse_diff` decodes it, so the quoting
        # is left at git's default, which keeps any name off a raw line of its own.
        "diff",
        "--unified=0",
        "--no-color",
        "--no-ext-diff",
        # The header's `a/` and `b/` are what `gitstate.diff_header_path` reads a name by;
        # `diff.noprefix` or `diff.srcPrefix`/`diff.dstPrefix` in a user's config would move them.
        "--src-prefix=a/",
        "--dst-prefix=b/",
        base_tree,
        head_tree,
        "--",
        *paths,
        strip=False,
    )
    if rc != 0:
        return None
    return _parse_diff(out)


def _parse_diff(out: str) -> "dict[str, list[tuple[int, str]]]":
    """The `git diff --unified=0` parser, split from its subprocess so the
    header edge cases can be exercised as text — a pathname holding `"` cannot
    be committed on every platform this test suite runs on."""
    by_path: dict[str, list[tuple[int, str]]] = {}
    current: "list[tuple[int, str]] | None" = None
    header_name: "str | None" = None
    in_hunk = False
    line_num = 0
    # git's newline only: a content line may hold a character `str.splitlines` also splits on.
    # A CRLF file's lines keep their `\r` that way, and lose it here, as `splitlines` dropped it.
    for raw in (line.removesuffix("\r") for line in out.split("\n")):
        if raw.startswith("diff --git "):
            # The header's name, decoded (`gitstate.diff_header_path`). A header it
            # cannot read drops the file: losing one file's findings is recoverable,
            # while leaving `current` alone would attach its added lines to the
            # PREVIOUS file, and a finding naming a record that never contained the
            # text is indistinguishable from a true one. (Content lines cannot reach
            # here — inside a hunk every line carries a `+`/`-`/space prefix.)
            name = gitstate.diff_header_path(raw)
            current = by_path.setdefault(name, []) if name else None
            header_name = name
            in_hunk = False
            continue
        if not in_hunk and raw.startswith("+++ "):
            # The new side's own line names it unambiguously, where a rename's header can split
            # wrong on a name holding ` b/`. `/dev/null` (a deletion) adds no line. git ends an
            # unquoted name holding a space with a tab, so the name's end is unambiguous too.
            text = raw[4:]
            side = gitstate.unquote_git_path(text[:-1] if text.endswith("\t") and " " in text else text)
            if side.startswith("b/") and len(side) > 2 and side[2:] != header_name:
                if header_name is not None and not by_path.get(header_name):
                    by_path.pop(header_name, None)
                current = by_path.setdefault(side[2:], [])
            continue
        hunk = _HUNK_RE.match(raw)
        if hunk:
            in_hunk = True
            line_num = int(hunk.group(1))
            continue
        # Everything before the first hunk is file metadata (`--- a/x`,
        # `+++ b/x`, `new file mode …`). Gating on `in_hunk` rather than
        # prefix-matching `+++` is what keeps a genuinely added line whose text
        # begins with `++` from being mistaken for a header.
        if not in_hunk or current is None:
            continue
        if raw.startswith("+"):
            current.append((line_num, raw[1:]))
            line_num += 1
    return by_path


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------


def _finding(check: str, path: str, line: "int | None", detail: str) -> dict:
    return {"check": check, "path": path, "line": line, "detail": detail}


def _known_scopes(project_dir: Path, prawduct_dir: Path) -> "set[str] | None":
    """Every scope the change record has ever declared: archived, live and pending.

    ``None`` when the change log cannot be read, because "not found" in an
    unread history is not an answer.
    """
    from . import change_fragments  # noqa: PLC0415 — lazy; mirrors the module's import posture
    from . import change_log  # noqa: PLC0415 — lazy; mirrors the module's import posture
    from . import change_log_archive  # noqa: PLC0415 — lazy; mirrors the module's import posture

    text = change_log_archive.load_all_text(prawduct_dir)
    if text is None:
        return None
    scopes = {
        e.tags["scope"]
        for e in change_log.parse_change_log(text)
        if isinstance(e.tags.get("scope"), str)
    }
    scopes.update(
        item.fragment.scope
        for item in change_fragments.load_pending(project_dir)
        if item.fragment is not None and item.fragment.scope
    )
    return scopes


def _check_fragments(
    project_dir: Path, prawduct_dir: Path, records: list[str]
) -> "tuple[list[dict], list[str], set[str]]":
    """Schema problems in the fragments this change touches, plus D5's reopen target.

    The schema half repeats what PR Step 1c refuses, here so a reviewer meets it
    beside the rest of the record. The reopen half is checked only here, because
    it needs the whole history: ``reopens:`` must name a scope the archive, the
    live log or a pending fragment declares. A fragment the change deleted is
    skipped, since the release cut removes shipped ones.
    """
    from . import change_fragments  # noqa: PLC0415 — lazy; mirrors the module's import posture

    prefix = change_fragments.FRAGMENT_DIR_REL + "/"
    changed = [rel for rel in records if rel.startswith(prefix)]
    findings: list[dict] = []
    if not changed:
        return findings, [], set()
    known: "set[str] | None | bool" = False  # read once, on the first reopen
    gaps: list[str] = []
    for rel in changed:
        path = project_dir / rel
        if not path.is_file():
            continue
        item = change_fragments.read_fragment_file(path)
        findings.extend(_finding("change-fragment", rel, None, str(p)) for p in item.problems)
        reopens = item.fragment.reopens if item.fragment is not None else None
        if not reopens:
            continue
        if known is False:
            known = _known_scopes(project_dir, prawduct_dir)
        if known is None:
            gaps.append(f"unknown-reopen-target unchecked on {rel} — the change log is unreadable")
        elif reopens not in known:
            findings.append(
                _finding(
                    "change-fragment",
                    rel,
                    None,
                    f"unknown-reopen-target: `reopens: {reopens}` names no scope the change "
                    "record has ever declared",
                )
            )
    return findings, gaps, ({"change-fragment"} if gaps else set())


def _check_suite_totals(path: str, added: "list[tuple[int, str]]") -> list[dict]:
    """Suite-total test claims on added lines — the subtraction's tripwire.

    The claim is not wrong, it is *unmaintainable*: the number is true the day
    it is written and drifts the next, and nothing consumes it, because the
    evidence store records pass/fail per tree.
    """
    findings: list[dict] = []
    for line_num, text in added:
        match = _SUITE_TOTAL_RE.search(text)
        if match is None:
            continue
        findings.append(
            _finding(
                "suite-total-claim",
                path,
                line_num,
                f"suite-total test claim {match.group(0).strip()!r} — the evidence "
                "store records pass/fail per tree; a prose copy drifts and nothing "
                "reads it",
            )
        )
    return findings


def _check_late_requirements(
    project_dir: Path,
    records: list[str],
    added_by_path: "dict[str, list[tuple[int, str]]]",
    head_tree: str,
) -> "tuple[list[dict], list[str], set[str]]":
    """The record shape of each late requirement a change ADDED (#1034).

    A record is a top-level item in a ``## Late requirements`` section
    (:mod:`late_requirements` is the one parser). Only an added line inside a
    section is graded, so a record already in history is never re-reported, and
    a change that adds none never searches the product: with no section in the
    diff this check costs nothing and says nothing (LR-M3).

    Ids are unique per PRODUCT, so a duplicate is found against every record
    :func:`late_requirements.scan` reads at ``head_tree``. The finding lands on
    the added occurrence, never on the record that held the id first; two added
    copies of one new id are one finding, on the later.
    """
    added_records: list[tuple[str, int]] = []
    findings: list[dict] = []
    for rel in records:
        added = added_by_path.get(rel)
        if not rel.endswith(".md") or not added:
            continue
        text = late_requirements.read_at(project_dir, rel, head_tree)
        if text is None:
            continue
        in_section = {num for num, _line in late_requirements.record_lines(text)}
        for line_num, line in added:
            if line_num not in in_section:
                continue
            added_records.append((rel, line_num))
            rec = late_requirements.parse_line(line, path=rel, line_num=line_num)
            findings.extend(
                _finding("late-requirement-record", rel, line_num, problem)
                for problem in rec.problems
            )
    if not added_records:
        return [], [], set()
    try:
        product = late_requirements.scan(project_dir, tree=head_tree)
    except late_requirements.ScanError as exc:
        gap = (
            "late-requirement-record unchecked — could not read the product's "
            f"late requirements to check id uniqueness ({exc})"
        )
        return findings, [gap], {"late-requirement-record"}
    added_set = set(added_records)
    by_id: "dict[str, list[late_requirements.LateReq]]" = {}
    for rec in product:
        if rec.id is not None:
            by_id.setdefault(rec.id, []).append(rec)
    for rec_id, holders in by_id.items():
        if len(holders) < 2:
            continue
        # The id belongs to the first record the change did NOT add; when the
        # change added every copy, to the first of those.
        prior = [r for r in holders if (r.path, r.line) not in added_set]
        owner = prior[0] if prior else holders[0]
        for rec in holders:
            if rec is owner or (rec.path, rec.line) not in added_set:
                continue
            findings.append(
                _finding(
                    "late-requirement-record",
                    rec.path or "",
                    rec.line,
                    f"duplicate id {rec_id} — {owner.where} already holds it; "
                    "ids are unique per product, so take the next free LR-<n>",
                )
            )
    return findings, [], set()


def _read_text(path: Path) -> "str | None":
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _scope_declared_in_change_log(prawduct_dir: Path, scope: "str | None") -> bool:
    """Does any change-log entry declare ``scope``?

    This is the discriminator between the two shapes that both reach
    "the dispatch names a scope no build plan declares":

    - a **typo'd or stale** scope, which names nothing anywhere. Grading must
      not proceed and must not go quiet — a deliverable check that silently
      skipped is indistinguishable from one that passed, which is the whole
      reason the `unchecked` prefix blocks.
    - a **real, deliberately plan-less** scope — the ordinary shape of a
      framework-only fix, which prawduct's own methodology says needs no build
      plan (`building.md`: small = build + verify, no plan). There is no
      deliverable set to grade, no `--chunk` that could supply one, and no edit
      to the diff that clears it. Blocking that is a false blocker with no
      remedy, and the only exits left to a builder are inventing a retroactive
      plan or departing from the rule silently. Three consecutive reviews took
      the second.

    The change record is the witness because a code-changing branch cannot open
    a PR without ADDING one (`check-change-log-entry`, enforced at the PR
    boundary): a fragment named for its scope, which is what the release flow
    reads to enumerate what is still unshipped. Since #1125 an unreleased
    change-log entry is refused there as it is at the release, so for new work
    the witness is the fragment; the archive and the live log witness scopes
    that already shipped. So the declaration already exists by the time any
    review runs, and it lives in a durable, reviewed, release-tracked record.

    That premise is exactly as strong as the probe. Where a repo gitignores
    `.prawduct/`, git cannot see which branch added what, and the probe passes
    on the weaker `fragment-present-untracked` check — so there the record is a
    convention the PR flow asks an operator to confirm (`skills/pr/SKILL.md`
    Step 1c), not something the gate forced out of the branch. The witness still
    exists and is still read; what weakens is the guarantee that it was written
    for THIS branch.

    Be precise about the strength of that: the PR probe requires the entry, not
    the tag, so a builder who writes `scope=` is still declaring something
    rather than having it forced out of them. What this buys over the
    alternatives — a `--scope-has-no-plan` dispatch flag, or an allowlist key —
    is not unforgeability, it is that the declaration is durable, is read by
    the release flow for an unrelated purpose, and is visible in the diff a
    reviewer reads. A transient flag on one dispatch is none of those. A typo'd
    scope, meanwhile, is declared nowhere by construction, which is the case
    this branch actually has to separate.
    """
    if not scope or not scope.strip():
        return False
    from . import change_fragments  # noqa: PLC0415 — lazy; mirrors the module's import posture

    # A pending fragment declares its scope by existing, named for it.
    if (prawduct_dir.parent / change_fragments.FRAGMENT_DIR_REL / f"{scope.strip()}.md").is_file():
        return True
    from . import change_log_archive  # noqa: PLC0415 — lazy; mirrors the module's import posture

    # Archived entries count: a scope declared by an entry that has since moved to
    # the archive is still declared, and reading the live log alone would turn a
    # late review of finished work back into the blocking read.
    text = change_log_archive.load_all_text(prawduct_dir)
    if text is None:
        return False  # unreadable witness proves nothing — keep the block
    from . import change_log  # noqa: PLC0415 — lazy; mirrors the module's import posture

    try:
        entries = change_log.parse_change_log(text)
    except Exception:  # prawduct:allow prawduct/broad-except -- a malformed change-log must not decide severity; fail closed to the blocking read
        return False
    return any(e.tags.get("scope") == scope.strip() for e in entries)


def direction_norm_count(text: str) -> "int | None":
    """Number of norm entries in a document's ``## Direction`` section, or
    ``None`` when it has no such section.

    A norm is a list bullet **that carries a norm FIELD** — the same definition
    :func:`lib.norm_probes._has_direction_entry` uses, and the one
    ``docs/norms.md`` § Anatomy states (``Why`` required, ``Status`` optional).
    Counting bare bullets was a second, incompatible definition: in the roadmap
    case — a ``## Direction`` section holding a prioritised list of undone work —
    the probes saw no norms and this counted one per bullet, so the
    ``governed_by`` under-disposition lint demanded dispositions for non-norms.

    **Delegated whole, not reimplemented over a shared regex.** This module once
    imported only the field marker and walked raw text itself, and the two
    answered differently on identical input twice: for a blockquoted ``Why:``
    and for one written inline after the bold statement (#1011). The count now
    comes from the reader that feeds the probes, so a tolerance added there
    reaches this lint in the same edit. Imported lazily because ``norm_probes``
    pulls the advisory-store and backlog readers, and this module's top level is
    on the record-lint path.
    """
    from .norm_probes import _direction_norm_count  # noqa: PLC0415 — lazy; heavy deps

    return _direction_norm_count(text)


def _parse_governed_by(text: str) -> list[dict]:
    """``[{"artifact", "dispositions", "line"}]`` from a plan's frontmatter.

    Line-based: this codebase carries no YAML dependency, and the block's shape
    is fixed by the build-plan template. A disposition is a list item nested
    under ``dispositions:``; a soft-wrapped continuation does not start with
    ``- `` and so is not miscounted.

    Two more entry shapes, so no item of the block is read as nothing — which
    reported a plan disposing of no norm as fully disposed. A bare path
    (``- .prawduct/artifacts/x.md``, the form most plans here were written
    in) is an entry with ``"path": True`` and no dispositions, since a scalar
    item can hold none. Any other item at the entry level is kept with
    ``"unreadable": True`` and its text as ``artifact``.
    """
    lines = text.splitlines()
    if not lines or lines[0].strip() != _FRONTMATTER_FENCE:
        return []
    entries: list[dict] = []
    in_block = False
    block_indent = -1
    entry_indent = -1
    disp_indent = -1
    for idx, line in enumerate(lines[1:], start=2):
        if line.strip() == _FRONTMATTER_FENCE:
            break
        if not in_block:
            if _GOVERNED_BY_RE.match(line):
                in_block = True
            continue
        if _TOP_LEVEL_KEY_RE.match(line):
            break  # a new top-level key closes the block
        artifact = _ARTIFACT_ENTRY_RE.match(line)
        if artifact:
            entry_indent = len(artifact.group(1))
            block_indent = entry_indent if block_indent < 0 else block_indent
            disp_indent = -1
            entries.append(
                {"artifact": artifact.group(2), "dispositions": 0, "line": idx}
            )
            continue
        item = _LIST_ITEM_RE.match(line)
        if item and (block_indent < 0 or len(item.group(1)) <= block_indent):
            entry_indent = len(item.group(1))
            block_indent = entry_indent if block_indent < 0 else block_indent
            disp_indent = -1
            bare = _BARE_PATH_ENTRY_RE.match(line)
            if bare:
                entries.append(
                    {"artifact": bare.group(2), "dispositions": 0, "line": idx, "path": True}
                )
            else:
                entries.append({
                    "artifact": line.strip()[1:].strip(), "dispositions": 0, "line": idx,
                    "unreadable": True,
                })
            continue
        if not entries:
            continue
        key = _DISPOSITIONS_KEY_RE.match(line)
        if key and len(key.group(1)) > entry_indent:
            disp_indent = len(key.group(1))
            continue
        item = _LIST_ITEM_RE.match(line)
        if item and disp_indent >= 0 and len(item.group(1)) > disp_indent:
            entries[-1]["dispositions"] += 1
    return entries


def _artifact_filename(name: str) -> str:
    """The file a ``governed_by:`` artifact value names: a bare artifact name
    (``data-model``) gains ``.md``; a value already ending in it is the file."""
    return name if name.endswith(".md") else f"{name}.md"


def _repo_file(project_dir: Path, path: Path) -> "Path | None":
    """``path`` when it is a file inside the repo, else ``None``.

    A ``governed_by:`` value is plan text, and one that climbs out of the repo
    (``../other/x.md``, an absolute path) names nothing this lint may open: its
    norm count would land in a finding about a file the repo does not hold.
    """
    try:
        path.resolve().relative_to(project_dir.resolve())
    except (OSError, ValueError):
        return None
    return path if path.is_file() else None


def _resolve_artifact(project_dir: Path, prawduct_dir: Path, name: str) -> "Path | None":
    """Locate the artifact a ``governed_by:`` entry names, or ``None``.

    A value that is a path to its own file (``docs/example.md``: it has a ``/``
    and ends in ``.md``) is the file at that path from the repo root. Otherwise
    ``.prawduct/artifacts/<name>.md`` is the canonical home and is tried first
    (a value already ending in ``.md`` never gets a second extension). It is not
    the only one: this repo keeps several governing artifacts under
    ``documentation/``, and a product may put them anywhere it likes. Rather
    than hardcode a second directory — which would be a guess about layout, the
    thing ``buildplan_refs._ref_root`` is explicit about never doing — fall back
    to asking git for a tracked file with that basename. One extra call, only on
    the non-canonical path, and it is layout- and language-neutral.
    """
    filename = _artifact_filename(name)
    if filename == name and "/" in name:
        as_written = _repo_file(project_dir, project_dir / name)
        if as_written is not None:
            return as_written
    canonical = _repo_file(project_dir, prawduct_dir / "artifacts" / filename)
    if canonical is not None:
        return canonical
    rc, out, _err = evidence.run_git(
        project_dir, "ls-files", "--", filename, f"*/{filename}",
        strip=False,
    )
    if rc != 0:
        return None
    for rel in gitstate.git_path_lines(out):
        candidate = project_dir / rel
        if candidate.is_file():
            return candidate
    return None


def _frontmatter_break(text: str) -> "tuple[int, str] | None":
    """The line and reason a record's YAML frontmatter cannot be parsed, or
    ``None`` when it holds together.

    **Why this exists at all.** This plan's own frontmatter was invalid for two
    commits — an unterminated double-quoted scalar swallowed the closing fence —
    and every reader passed it, because ``record_lint``, the plan resolver and
    ``verify-chunk-refs`` all match line patterns rather than parsing. A
    header no parser can read is worse than no header: it reads as *more*
    governed, exactly the failure shape as ``governed_by:`` citing a file nobody
    can open, which is why the finding it produces is that same check.

    **Why not a YAML parser.** There is none to reach for — `architecture.md`
    § Direction rules out third-party runtime dependencies, and every YAML read
    in this codebase is line-based for that reason. So this grades the one
    structural break the line-based readers are blind to, by tracking whether a
    double-quoted flow scalar ever closes, and reports nothing it cannot see.
    A quote is treated as opening a scalar ONLY where YAML would let it — at the
    start of a value — so plain scalars carrying quotes are not defects here.
    """
    lines = text.splitlines()
    if not lines or lines[0].strip() != _FRONTMATTER_FENCE:
        return None  # no frontmatter to grade; a missing header is not a break
    open_line: "int | None" = None
    block_indent: "int | None" = None
    closed = False
    for idx, raw in enumerate(lines[1:], start=2):
        rest = raw
        if block_indent is not None:
            if not raw.strip() or len(raw) - len(raw.lstrip()) > block_indent:
                continue  # still inside the block scalar's literal text
            block_indent = None
        if open_line is None:
            # A fence inside an open scalar is content, not the close — which is
            # precisely how the real defect hid the end of its own frontmatter.
            if raw.strip() == _FRONTMATTER_FENCE:
                closed = True
                break
            block = _BLOCK_SCALAR_RE.match(raw)
            if block is not None:
                block_indent = len(block.group("indent"))
                continue
            match = _VALUE_START_RE.match(raw)
            if match is None or not match.group("value").startswith('"'):
                continue
            open_line = idx
            rest = match.group("value")[1:]
        i = 0
        while i < len(rest):
            if rest[i] == "\\":
                i += 2
                continue
            if rest[i] == '"':
                # WHERE the scalar closes is the whole signal. An unterminated
                # scalar does not run to the end of the file — it swallows the
                # next line and closes on ITS opening quote, leaving that line's
                # real content stranded after the close. In block context the
                # only thing allowed after a closing quote is whitespace or a
                # comment, so trailing content IS the break, and it is the shape
                # the defect that prompted this check actually had.
                trailing = rest[i + 1:].strip()
                if trailing and trailing[0] not in _LEGAL_AFTER_CLOSING_QUOTE:
                    return open_line, (
                        "a double-quoted value opens here and closes only on a "
                        "later line, stranding that line's content after it, so "
                        "no YAML reader can parse this frontmatter"
                    )
                open_line = None
                break
            i += 1
    if open_line is not None:
        return open_line, (
            "a double-quoted value opens here and is never closed, so no YAML "
            "reader can parse this frontmatter"
        )
    if not closed:
        return 1, "the `---` frontmatter block is opened here and never closed"
    return None


def _check_governed_by(
    project_dir: Path, prawduct_dir: Path, plan_rel: str, text: str
) -> list[dict]:
    """A plan's ``governed_by:`` block against each cited artifact's actual
    ``## Direction`` norm count — the GOV-8C3W mechanical enumeration.

    Fires only on **under**-disposition. Disposing of more entries than the
    artifact has norms is legitimate (a plan may split a norm's limbs); leaving
    a norm unaddressed is the defect, and "inapplicable, because —" is a
    perfectly good disposition, so there is never a reason to be short.

    Two neighbours share this check because they share its failure shape — a
    governance claim in this header that cannot be honoured. A frontmatter no
    parser can read (:func:`_frontmatter_break`) is reported first, because when
    it fires nothing else in the block is trustworthy.

    A ``governed_by:`` entry naming an artifact that does not exist is reported
    here rather than treated as somebody else's problem: the name is a bare
    token, not a backticked path, so nothing that scans for path-shaped text
    would ever see it — and a plan claiming governance by a file nobody can read
    is the worse defect, because it reads as *more* governed than an omission.
    """
    findings: list[dict] = []
    broken = _frontmatter_break(text)
    if broken is not None:
        line, why = broken
        # RETURN, not continue. The line-based parser below still produces
        # entries from a broken block, and they are entries no YAML reader would
        # agree with — a stranded fragment reads as an artifact name and renders
        # a second, spurious "cites an artifact that does not exist". One
        # structural defect must produce one finding, and grading a block this
        # function has just called untrustworthy contradicts it in the same
        # breath.
        return [
            _finding(
                "governed-by-gap",
                plan_rel,
                line,
                f"the frontmatter is structurally broken — {why}. Nothing in it "
                "can be trusted, `governed_by:` included, and a header no parser "
                "can read presents as more governed than no header at all. Fix "
                "the header; the norm dispositions are not graded until it parses",
            )
        ]
    for entry in _parse_governed_by(text):
        artifact = entry["artifact"]
        if entry.get("unreadable"):
            findings.append(
                _finding(
                    "governed-by-gap",
                    plan_rel,
                    entry["line"],
                    f"`governed_by:` item `{artifact}` is in no form this check reads, so "
                    "no norm it stands for is graded — write `- artifact: <name>` with a "
                    "`dispositions:` line per norm",
                )
            )
            continue
        if entry.get("path"):
            resolved = _repo_file(project_dir, project_dir / artifact)
        else:
            resolved = _resolve_artifact(project_dir, prawduct_dir, artifact)
        artifact_text = _read_text(resolved) if resolved is not None else None
        if artifact_text is None:
            findings.append(
                _finding(
                    "governed-by-gap",
                    plan_rel,
                    entry["line"],
                    f"`governed_by:` cites {artifact!r}, but no readable "
                    f"{artifact if entry.get('path') else _artifact_filename(artifact)} exists in the "
                    "repo — the plan claims governance by a file no reader can check",
                )
            )
            continue
        norms = direction_norm_count(artifact_text)
        if not norms:
            continue  # no ratified norms to dispose of
        if entry["dispositions"] < norms:
            findings.append(
                _finding(
                    "governed-by-gap",
                    plan_rel,
                    entry["line"],
                    f"{artifact} carries {norms} `## Direction` norm(s) but this "
                    f"plan disposes of {entry['dispositions']} — each norm needs a "
                    "recorded disposition, and \"inapplicable, because —\" is one"
                    + (" (a bare path holds none: write it as `- artifact: <name>` with "
                       "`dispositions:`)" if entry.get("path") else ""),
                )
            )
    return findings


def _check_chunk_refs(
    project_dir: Path,
    prawduct_dir: Path,
    chunk_id: "str | None",
    scope: "str | None" = None,
) -> "tuple[list[dict], str | None, str | None, str | None]":
    """The reviewed chunk's declared deliverables, existence-checked.

    Delegates wholly to ``buildplan_refs`` — the same parse and the same
    resolution ``verify-chunk-refs`` performs, computed here so it rides the
    manifest instead of being an instruction a reviewer executes. A plan or
    chunk section that cannot be located is the ``cannot-verify:`` case and
    returns an ``unchecked`` reason, never an empty pass.

    Unlike the suite-total tripwire this runs whether or not the plan changed:
    a chunk's deliverables must exist by the time its review runs, whether or
    not the plan file moved in the same diff.

    **Whose chunk.** ``chunk_id`` comes from the dispatch manifest. Falling back
    to ``plan_status.current_chunks`` (the first open chunk) is a last resort and
    is *reported as an assumption*: the instant a chunk's review is recorded,
    "current" is the next, unbuilt chunk, and grading it produces a confident
    answer about the wrong subject.

    **Whose plan.** ``scope`` comes from the same manifest and selects the plan,
    via :func:`buildplan_refs.resolve_reviewed_plan`. Without one, the plan is
    the checkout's work-unit binding (``lib.work_unit``), and an unbound or
    broken checkout grades nothing and says why. The plan once came from
    ``active_build_plan`` while the chunk came from the dispatch, and nothing
    checked the two agreed: a review of one branch's chunk 03 graded a
    different plan's chunk 03 and reported zero missing deliverables over a diff
    that cited a path no longer present. A scope naming no plan is the
    unchecked case — falling back to another plan there is that same silent
    grade.

    Returns ``(findings, gap, chunk_graded, plan_graded)``. The last two name the
    subject, so a zero count reads as an answer about a named chunk of a named
    plan rather than an answer about nothing.
    """
    # Which plan, and what is assumed about it: a plan named by scope is the
    # dispatch's own statement; a legacy-window binding is reached by a route
    # that cannot show the plan is this branch's, and the line says so.
    plan_caveat: "str | None" = None
    if scope and scope.strip():
        plan = buildplan_refs.resolve_reviewed_plan(project_dir, prawduct_dir, scope)
        if plan.path is None:
            if _scope_declared_in_change_log(prawduct_dir, scope):
                return [], (
                    f"chunk-ref-missing no-subject — {plan.gap}; the change-log "
                    f"declares scope {scope!r}, so the scope is real and carries no "
                    "plan — there is no declared deliverable set to grade"
                ), None, None
            return [], f"chunk-ref-missing unchecked — {plan.gap}", None, None
        plan_path, plan_rel = plan.path, plan.rel
    else:
        from . import work_unit  # noqa: PLC0415 — lazy; only the scope-less dispatch needs the walk

        binding = work_unit.resolve(project_dir)
        if binding.state == "broken":
            # Two plans claim the branch, so neither is graded — and that is a
            # defect to repair, not an absence, so it is reported.
            return [], (
                f"chunk-ref-missing unchecked — this branch's work-unit binding is "
                f"broken ({binding.reason}), so no plan's deliverables were graded"
            ), None, None
        if binding.plan_path is None:
            # Unbound is a normal state (a chore, a fix, the integration branch):
            # nothing is graded, and the null count already says the check had
            # no subject. A line on every such review would be read by no one.
            return [], None, None, None
        plan_path = binding.plan_path
        plan_rel = work_unit.repo_rel(plan_path, project_dir)
        if binding.is_legacy and len(
            plan_index.build_scope_to_plan_map(prawduct_dir / "artifacts")
        ) > 1:
            # A legacy-window binding is an assumption, worth reporting only
            # where it could be WRONG: with one plan there was nothing to choose
            # between, and a note on every review of every such repo is how a
            # channel stops being read.
            route = (
                "the active_build_plan pointer"
                if binding.case == "legacy-pointer"
                else "the conventional path"
            )
            plan_caveat = (
                f"graded {plan_rel}, bound through {route} because no plan claims "
                "this branch — which need not be the plan this branch is building, "
                "and this repo declares several; pass `--scope` to name it"
            )

    assumed = False
    if chunk_id is None:
        from . import evidence, plan_status  # noqa: PLC0415 — lazy; only the chunk-less dispatch reads facts

        facts = evidence.read_facts(project_dir)
        states = plan_status.chunk_states(plan_path, facts, repo_dir=project_dir)
        current = plan_status.current_chunks(
            plan_path, facts, repo_dir=project_dir, states=states
        )
        chunk_id = current[0] if current else None
        assumed = chunk_id is not None
        if chunk_id is None:
            # "No chunk in scope" has three causes that look identical here and
            # are not alike. A FINISHED plan (`plan_status.is_finished`: every
            # chunk done or dropped) genuinely has nothing to grade, and silence
            # is right — grading is over, not disabled. A plan exposing no chunk
            # at all has nothing to grade EITHER — but because no chunk section
            # can be located, which disables this check for the plan's whole life
            # while reporting a null count that reads exactly like the healthy
            # case. And a plan whose only open entries are ones `plan_status`
            # could not read (an unreadable file, a rejected heading) is
            # unfinished with no chunk to name. The last two say so.
            if not states and buildplan_refs.plan_has_parseable_chunk_heading(
                plan_path
            ) is False:
                return [], (
                    f"chunk-ref-missing unchecked — {plan_rel} exposes no parseable "
                    "chunk heading (`### Chunk NN: Name`), so no chunk section can "
                    "be located and the deliverable check graded nothing. List items "
                    "under a `## Chunks` section match no heading pattern"
                ), None, None
            if not plan_status.is_finished(
                plan_path, facts, repo_dir=project_dir, states=states
            ):
                why = next(
                    (st.reason for st in states.values() if st.synthetic and st.reason),
                    "no open chunk could be read",
                )
                return [], (
                    f"chunk-ref-missing unchecked — {plan_rel} is unfinished but names "
                    f"no open chunk ({why}), so the deliverable check graded nothing"
                ), None, None
            return [], None, None, None  # finished — nothing declared to check
    refs = buildplan_refs._parse_build_plan_chunk_refs(
        prawduct_dir, chunk_id, plan_path
    )
    if refs["error"]:
        # Name the plan. "chunk '03' not found in build-plan" is the same
        # sentence whether the chunk is missing or the wrong file was opened,
        # and those are very different problems for whoever reads it.
        return [], (
            f"chunk-ref-missing unchecked — {refs['error']} ({plan_rel}); chunk "
            f"{chunk_id}'s deliverable check did not run"
        ), None, None
    missing = buildplan_refs._verify_chunk_refs(project_dir, refs)
    findings = [
        _finding(
            "chunk-ref-missing",
            f"chunk {chunk_id}",
            entry.get("line_num"),
            f"declared deliverable `{entry['ref']}` {entry['reason']}",
        )
        for entry in missing
    ]
    # An assumption about EITHER half — which chunk, or which plan — reads the
    # same way to the reviewer and carries the same severity, so they share one
    # line rather than emitting two the reader has to join up.
    assumptions = []
    if assumed:
        assumptions.append(
            f"chunk {chunk_id} was inferred as the plan's first open chunk "
            "(`plan_status.current_chunks`) because the dispatch carried no chunk "
            "— a chunk whose review is not yet recorded is still open, so this may "
            "be the next chunk rather than the reviewed one"
        )
    if plan_caveat:
        assumptions.append(plan_caveat)
    gap = None
    if assumptions:
        gap = (
            f"chunk-ref-missing graded chunk {chunk_id} of {plan_rel}: "
            + "; ".join(assumptions)
        )
    return findings, gap, chunk_id, plan_rel


# ---------------------------------------------------------------------------
# The learnings budget and format — one-line rules, a core.md cap only the owner raises
# ---------------------------------------------------------------------------


#: Default ceiling for one learnings rules file, in KB. Every session pays for
#: ``core.md`` at launch and for an area file the moment a matching path is read,
#: so the cost of a rule is paid by every session that follows it, forever. The
#: number is a *curation* trigger, not a storage limit: the two prior compactions
#: (2026-06-10, 2026-07-17) were one-time subtractions against a continuous
#: addition, and the file regrew past its starting size both times. A ceiling
#: that fires per addition is the standing form of the same sweep.
_LEARNINGS_BUDGET_DEFAULT_KB = 16

#: ``project-state.yaml`` key holding a per-file override, ``{kb, reason}``.
_LEARNINGS_BUDGETS_KEY = "learnings_budgets"

#: The two findings the budget check emits. Named as a pair because a budget
#: declaration this reader cannot parse compromises both of them at once — the
#: ceiling it states and the reason it gives for it.
_BUDGET_CHECKS = ("learnings-over-budget", "learnings-budget-unreasoned")

#: The format checks. They read the same files the size check reads, so any
#: path on which the size check produced no answer produced none for them
#: either, and they count ``None`` there too.
_FORMAT_CHECKS = ("learnings-rule-too-long", "learnings-rule-body")

#: The repo-relative record the override lives in — named in every finding, so a
#: reader is told where to go rather than which knob abstractly exists.
_STATE_REL = ".prawduct/project-state.yaml"


def _split_unquoted(text: str, separators: str) -> list[str]:
    """Split ``text`` on any character in ``separators``, ignoring quoted runs.

    A budget's ``reason`` is prose: it holds commas and it may hold a ``#``, and
    both are the separators this file's other readers split on. Splitting inside
    the quotes truncates the operator's stated reason and then reports the
    truncation as "no reason given" — a BLOCKING finding manufactured out of
    punctuation. Quote-awareness is the whole reason this does not reuse
    ``core.read_yaml_block``'s comment stripping.
    """
    parts: list[str] = []
    current: list[str] = []
    quote: str | None = None
    for char in text:
        if quote is not None:
            current.append(char)
            if char == quote:
                quote = None
            continue
        if char in "\"'":
            quote = char
            current.append(char)
            continue
        if char in separators:
            parts.append("".join(current))
            current = []
            continue
        current.append(char)
    parts.append("".join(current))
    return parts


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1].strip()
    return value


def _budget_block(text: str) -> "list[str] | None":
    """The raw indented lines under the column-0 ``learnings_budgets:`` key.

    Indentation is *preserved*, unlike ``core.read_yaml_block``, because this
    block is the one nested mapping the governance state carries and the nesting
    is what tells an entry name from its fields. ``None`` means the key is
    absent, which is the ordinary case and not a defect.
    """
    lines = text.splitlines()
    needle = f"{_LEARNINGS_BUDGETS_KEY}:"
    for index, raw in enumerate(lines):
        if raw[:1] in (" ", "\t"):
            continue
        if not raw.split("#", 1)[0].rstrip().startswith(needle):
            continue
        body: list[str] = []
        for follow in lines[index + 1:]:
            if not _split_unquoted(follow, "#")[0].strip():
                continue  # blank or comment-only — inert at any indent
            if follow[:1] not in (" ", "\t"):
                break  # the next column-0 key ends the block
            body.append(_split_unquoted(follow, "#")[0].rstrip())
        return body
    return None


def _parse_budget_fields(pairs: "list[str]", entry: dict) -> bool:
    """Fold ``k: v`` strings into ``entry``. False on anything unrecognised."""
    for pair in pairs:
        if not pair.strip():
            continue
        key, sep, value = pair.partition(":")
        key = key.strip().strip("\"'")
        if not sep or key not in ("kb", "reason", "owner_approved"):
            return False
        if key == "kb":
            try:
                entry["kb"] = int(_unquote(value))
            except ValueError:
                return False
        elif key == "owner_approved":
            # A date, or it is not an approval: a boolean or a name would let
            # "approved" be written without saying when anyone approved it.
            approved = _unquote(value)
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", approved):
                return False
            entry["owner_approved"] = approved
        else:
            entry["reason"] = _unquote(value)
    return True


def parse_learnings_budgets(text: str) -> "tuple[dict[str, dict], list[str]]":
    """``learnings_budgets:`` as ``({name: {kb, reason}}, malformed_names)``.

    Both the block form and the flow form the template documents::

        learnings_budgets:
          core.md: {kb: 24, reason: "the fleet's rules, and the sweep is done"}
          critic.md:
            kb: 20
            reason: "…"

    An entry this reader cannot parse lands in ``malformed`` and NOT in the
    budgets: a half-read declaration silently applies the default ceiling while the
    operator believes their override is in force, and the difference surfaces as
    a blocking finding they cannot explain. The caller reports it ``unchecked``,
    which is this module's standing answer for "did not run" (never a pass).
    """
    body = _budget_block(text)
    if not body:
        return {}, []
    indents = [len(line) - len(line.lstrip()) for line in body]
    top = min(indents)
    budgets: dict[str, dict] = {}
    malformed: list[str] = []
    current: "str | None" = None
    for line, indent in zip(body, indents):
        key, sep, value = line.strip().partition(":")
        name = _unquote(key)
        if indent == top:
            current = None
            if not sep or not name:
                malformed.append(line.strip())
                continue
            entry: dict = {"kb": None, "reason": None}
            value = value.strip()
            if value.startswith("{") and value.endswith("}"):
                if not _parse_budget_fields(
                    _split_unquoted(value[1:-1], ","), entry
                ):
                    malformed.append(name)
                    continue
            elif value:
                malformed.append(name)  # a scalar where a mapping belongs
                continue
            budgets[name] = entry
            current = name
        elif current is None:
            malformed.append(line.strip())
        elif not _parse_budget_fields([line.strip()], budgets[current]):
            malformed.append(current)
            budgets.pop(current, None)
            current = None
    return budgets, malformed


def _git_text(project_dir: Path, tree: str, rel: str) -> "str | None":
    """``rel``'s text in ``tree``, or ``None`` when it is absent or unreadable.

    The caller has already validated ``tree``, so a nonzero exit is "no such
    path in that tree". Absence and unreadability both read as "nothing there",
    which is the conservative answer for every caller here: a base that held
    nothing makes the file all addition.
    """
    rc, out, _err = evidence.run_git(project_dir, "show", f"{tree}:{rel}")
    return out if rc == 0 else None


def _git_size(project_dir: Path, tree: str, rel: str) -> int:
    """``rel``'s size in bytes in ``tree``; 0 when absent.

    Sized by ``cat-file -s`` and never from :func:`_git_text`, whose output
    ``run_git`` strips, so a length taken from it is short by the trailing
    newline.
    """
    rc, out, _err = evidence.run_git(project_dir, "cat-file", "-s", f"{tree}:{rel}")
    try:
        return int(out.strip()) if rc == 0 else 0
    except ValueError:
        return 0


def _effective_kb(name: str, budgets: dict) -> int:
    """The ceiling that governs one rules file, in KB.

    ``core.md``: :data:`learnings_files.CORE_CAP_KB` unless its override carries
    ``owner_approved``. Only the owner can raise it, because what "raise with a
    reason" measured to be was an agent raising it six times in five days. An area
    file: its declared ``kb`` when positive, else the default.
    """
    entry = budgets.get(name) or {}
    declared = entry.get("kb")
    if name == learnings_files.CORE_NAME:
        if isinstance(declared, int) and declared > 0 and entry.get("owner_approved"):
            return declared
        return learnings_files.CORE_CAP_KB
    if isinstance(declared, int) and declared > 0:
        return declared
    return _LEARNINGS_BUDGET_DEFAULT_KB


def budgets_at(project_dir: Path, prawduct_dir: Path, tree: "str | None") -> dict:
    """``learnings_budgets`` as ``tree``'s project-state declares it (``{}``
    when the tree or the file cannot be read)."""
    if not tree:
        return {}
    try:
        state_rel = (prawduct_dir / "project-state.yaml").relative_to(project_dir).as_posix()
    except ValueError:
        state_rel = _STATE_REL
    text = _git_text(project_dir, tree, state_rel)
    return parse_learnings_budgets(text)[0] if text else {}


def budget_in_force(name: str, budgets_now: dict, budgets_base: dict) -> int:
    """The byte ceiling that governs ``name`` THIS interval: the lower of the
    ceiling declared now and the one declared at the base, so a raise counts
    only once it is in the base. The one home for that rule; the Stop gate and
    ``learnings-compact`` both ask it, so a compaction can never be approved
    by one and blocked by the other."""
    return min(_effective_kb(name, budgets_now), _effective_kb(name, budgets_base)) * 1024


def _shape_findings(rel: str, violations: "list") -> "list[dict]":
    """One finding per file per kind: a 139KB corpus has hundreds of body lines,
    and a finding per line would bury the one sentence that says what to do."""
    out: list[dict] = []
    for kind, check, what in (
        ("too-long", "learnings-rule-too-long",
         f"rule line(s) over {learnings_files.RULE_LINE_MAX} characters"),
        ("body", "learnings-rule-body", "body line(s) under a rule"),
    ):
        hits = [v for v in violations if v.kind == kind]
        if not hits:
            continue
        shown = ", ".join(str(v.line) for v in hits[:5])
        more = f" and {len(hits) - 5} more" if len(hits) > 5 else ""
        out.append(
            _finding(
                check,
                rel,
                hits[0].line,
                f"{len(hits)} {what} (line {shown}{more}) — a rule is ONE line of at "
                f"most {learnings_files.RULE_LINE_MAX} characters, its reason and the "
                "instance that earned it included as a clause. What does not fit is "
                "two rules, or narrative, and narrative belongs in "
                "`.prawduct/.session-reflected`",
            )
        )
    return out


def _check_learnings_budget(
    project_dir: Path,
    prawduct_dir: Path,
    base_tree: str,
    layout: "learnings_files.Layout | None" = None,
) -> "tuple[list[dict], list[str], set[str]]":
    """The curation gate: size and shape of the learnings rules files.

    Returns ``(findings, unchecked, no_answer)``.

    **Two regimes, chosen by the corpus at the base tree:**

    * **Compliant at base** (every file within its budget, every rule one line,
      no bodies): any violation now is a finding. A compliant corpus that is
      over now got there this interval, so "over" is enough.
    * **Non-compliant at base** (not yet compacted): **frozen**. A file over its
      budget may not grow, and a line this interval ADDED may not break the
      format. The corpus is not asked to stop the world; what it is asked is
      not to get worse, with no credit and no waiver.

    **The migration session** is the one whose base holds the legacy
    ``.prawduct/learnings.md`` and no ``core.md``. The corpus moved, it did not
    grow, so ``core.md`` is judged against the corpus TOTAL at base. That applies
    only to that session: a per-file credit measured against the legacy file let
    discodon's core.md grow 47KB before it registered.

    **Raises:** ``core.md``'s cap moves only with ``owner_approved``, and a raise
    that is not in the base tree's project-state does not count for this
    interval, so growth and the raise that would excuse it cannot land together.
    """
    findings: list[dict] = []
    unchecked: list[str] = []
    no_answer: set[str] = set()

    state_text = _read_text(prawduct_dir / "project-state.yaml") or ""
    budgets, malformed = parse_learnings_budgets(state_text)
    # ONE LINE PER ENTRY, each naming the entry it could not read. This is the
    # only branch here an operator triggers by hand, and its failure is silent
    # in the dangerous direction: the declaration stays in the file, looks
    # applied, and the default ceiling quietly governs instead. Joining several
    # into one line buries the one they need to fix.
    for name in malformed:
        unchecked.append(
            f"{_BUDGET_CHECKS[0]}, {_BUDGET_CHECKS[1]} unchecked — "
            f"`{_LEARNINGS_BUDGETS_KEY}.{name}` in {_STATE_REL} is in a shape "
            "this reader does not parse, so the declared budget was NOT applied "
            f"and the default governs this file instead. Fix the entry or delete it"
        )
    if malformed:
        no_answer.update(_BUDGET_CHECKS)

    for name in sorted(budgets):
        if not budgets[name].get("reason"):
            findings.append(
                _finding(
                    "learnings-budget-unreasoned",
                    _STATE_REL,
                    None,
                    f"`{_LEARNINGS_BUDGETS_KEY}.{name}` raises a budget with no "
                    "`reason:` — an unreasoned ceiling only ever rises, and the "
                    "next author reads a number with no argument behind it. Say "
                    "what this file earns the extra room for",
                )
            )
    core_entry = budgets.get(learnings_files.CORE_NAME) or {}
    if core_entry.get("kb") and not core_entry.get("owner_approved"):
        findings.append(
            _finding(
                "learnings-core-raise-unapproved",
                _STATE_REL,
                None,
                f"`{_LEARNINGS_BUDGETS_KEY}.{learnings_files.CORE_NAME}` declares "
                f"{core_entry['kb']}KB with no `owner_approved:` date, so it is "
                f"IGNORED and core.md's cap is {learnings_files.CORE_CAP_KB}KB. Only "
                "the owner raises core.md's cap; an agent pays by merging, retiring "
                "or moving rules to an area file",
            )
        )

    if layout is None:
        layout = learnings_files.resolve(project_dir)
    if not layout.files:
        return findings, unchecked, no_answer

    rc, _out, err = evidence.run_git(
        project_dir, "rev-parse", "--verify", "--quiet", f"{base_tree}^{{tree}}"
    )
    if rc != 0:
        # Validate the tree ONCE rather than reading a per-file failure as
        # "absent at base". An unresolvable base tree makes every file look new,
        # and every rules file would be reported grown-from-nothing — a wall of
        # blocking findings caused by the interval, not by the corpus.
        unchecked.append(
            f"{_BUDGET_CHECKS[0]} unchecked — git could not resolve the base "
            f"tree {base_tree[:12]} ({err.strip() or 'no such tree'}); a growth "
            "comparison needs both sides, and the format checks grade against it"
        )
        no_answer.add(_BUDGET_CHECKS[0])
        no_answer.update(_FORMAT_CHECKS)
        return findings, unchecked, no_answer

    # The ceilings in force THIS interval: a raise written in the same interval
    # as the growth it would excuse does not count yet (`budget_in_force`).
    base_budgets = budgets_at(project_dir, prawduct_dir, base_tree)

    core_rel = f"{learnings_files.RULES_DIR_REL}/{learnings_files.CORE_NAME}"
    rows = []
    for path in layout.files:
        try:
            rel = path.relative_to(project_dir).as_posix()
            now_text = path.read_text(encoding="utf-8")
            now = path.stat().st_size
        except (ValueError, OSError, UnicodeDecodeError) as exc:
            unchecked.append(
                f"{_BUDGET_CHECKS[0]} unchecked on {path.name} — "
                f"{type(exc).__name__}: {exc}"
            )
            no_answer.add(_BUDGET_CHECKS[0])
            no_answer.update(_FORMAT_CHECKS)
            continue
        base_text = _git_text(project_dir, base_tree, rel)
        kb_now = _effective_kb(path.name, budgets)
        kb_base = _effective_kb(path.name, base_budgets)
        rows.append({
            "rel": rel,
            "name": path.name,
            "now": now,
            "now_text": now_text,
            "base": _git_size(project_dir, base_tree, rel) if base_text is not None else 0,
            "base_text": base_text,
            "budget": budget_in_force(path.name, budgets, base_budgets),
            "raise_pending": kb_now > kb_base,
        })

    legacy_base = _git_text(project_dir, base_tree, learnings_files.LEGACY_REL)
    migration = legacy_base is not None and not any(
        r["rel"] == core_rel and r["base_text"] is not None for r in rows
    )
    # The migration session's real base is the legacy file, which is not in the
    # new format, so it is never "compliant at base": every file it writes holds
    # MOVED lines, and none of them is graded as written.
    compliant_at_base = not migration and all(
        r["base_text"] is None
        or (
            r["base"] <= _effective_kb(r["name"], base_budgets) * 1024
            and not learnings_files.shape_violations(r["base_text"])
        )
        for r in rows
    )

    # The frozen regime's "already held" lines are the WHOLE corpus's at the base,
    # shared across files and consumed as they are matched: a rule moved from
    # core.md to an area file is the remedy the over-budget finding names, and
    # grading it as written in its new file would block the move it prescribes.
    held: dict[str, int] = {}
    if not compliant_at_base and not migration:
        base_texts = learnings_files.corpus_texts_at(project_dir, base_tree)
        if base_texts is None:
            base_texts = [r["base_text"] for r in rows if r["base_text"]]
        for text in base_texts:
            for line in text.splitlines():
                held[line] = held.get(line, 0) + 1

    for r in rows:
        grew = r["now"] > r["base"]
        over = r["now"] > r["budget"]
        base_label = r["base"]
        if migration and r["rel"] == core_rel:
            # The migration commit: judged on the corpus total, and its lines
            # were moved, not written, so the added-line format check does not
            # read them. Area files are sized as usual below, with no line grading.
            legacy_now = learnings_files.LEGACY_REL
            legacy_now_size = (project_dir / legacy_now).stat().st_size if (
                project_dir / legacy_now
            ).is_file() else 0
            total_base = _git_size(project_dir, base_tree, learnings_files.LEGACY_REL) + sum(
                x["base"] for x in rows
            )
            total_now = legacy_now_size + sum(x["now"] for x in rows)
            grew = total_now > total_base
            base_label = total_base
            violations = []
        elif migration:
            violations = []
        elif compliant_at_base:
            grew = grew or over
            violations = learnings_files.shape_violations(r["now_text"])
        else:
            violations = []
            for v in learnings_files.shape_violations(r["now_text"]):
                if held.get(v.text, 0) > 0:
                    held[v.text] -= 1
                    continue
                violations.append(v)
        findings.extend(_shape_findings(r["rel"], violations))
        if over and grew:
            if r["name"] == learnings_files.CORE_NAME:
                remedy = (
                    "pay in this commit by merging or retiring a rule, or by moving "
                    "a path-scoped rule to an area file. core.md's cap is raised only "
                    "by the owner (`owner_approved:` on "
                    f"`{_LEARNINGS_BUDGETS_KEY}.core.md`)"
                )
            else:
                remedy = (
                    "pay in this commit by merging or retiring a rule, or by moving one "
                    f"to another area file. A raise of `{_LEARNINGS_BUDGETS_KEY}."
                    f"{r['name']}` (with a reason) counts only from the NEXT session, "
                    "so it cannot pay for this one"
                )
            pending = (
                " A raise written this interval does not count until the next one."
                if r["raise_pending"] else ""
            )
            findings.append(
                _finding(
                    "learnings-over-budget",
                    r["rel"],
                    None,
                    f"{r['now']}B, over its {r['budget']}B budget and grown from "
                    f"{base_label}B at the base tree — {remedy}.{pending}",
                )
            )
    return findings, unchecked, no_answer


def corpus_status(project_dir: Path, prawduct_dir: Path, layout=None) -> "dict | None":
    """Whether the rules corpus meets the format and its budgets, as it stands.

    ``None`` when there is no rules tree. Otherwise ``{compliant, core_bytes,
    core_cap_bytes, too_long, body, over, unapproved_raise}``: the numbers the
    session briefing prints. A file that cannot be read makes the corpus
    non-compliant, because "could not look" is never "fine".
    """
    if layout is None:
        layout = learnings_files.resolve(project_dir)
    if not layout.files:
        return None
    budgets = parse_learnings_budgets(
        _read_text(prawduct_dir / "project-state.yaml") or ""
    )[0]
    status = {
        "compliant": True,
        "core_bytes": None,
        "core_cap_bytes": _effective_kb(learnings_files.CORE_NAME, budgets) * 1024,
        "too_long": 0,
        "body": 0,
        "over": [],
        "unapproved_raise": bool(
            (budgets.get(learnings_files.CORE_NAME) or {}).get("kb")
            and not (budgets.get(learnings_files.CORE_NAME) or {}).get("owner_approved")
        ),
        # An APPROVED raise is shown too: `owner_approved:` is text an agent
        # can write, so being seen every session is the only check on it.
        "approved_raise": (
            {
                "kb": (budgets.get(learnings_files.CORE_NAME) or {}).get("kb"),
                "owner_approved": (budgets.get(learnings_files.CORE_NAME) or {}).get("owner_approved"),
            }
            if (budgets.get(learnings_files.CORE_NAME) or {}).get("owner_approved")
            and (budgets.get(learnings_files.CORE_NAME) or {}).get("kb")
            else None
        ),
        "unreadable": [],
    }
    for path in layout.files:
        try:
            text = path.read_text(encoding="utf-8")
            size = path.stat().st_size
        except (OSError, UnicodeDecodeError):
            status["compliant"] = False
            status["unreadable"].append(path.name)
            continue
        if path.name == learnings_files.CORE_NAME:
            status["core_bytes"] = size
        if size > _effective_kb(path.name, budgets) * 1024:
            status["over"].append(path.name)
        for v in learnings_files.shape_violations(text):
            status["too_long" if v.kind == "too-long" else "body"] += 1
    if status["over"] or status["too_long"] or status["body"]:
        status["compliant"] = False
    return status


def _check_learnings_areas(
    project_dir: Path, layout: "learnings_files.Layout"
) -> "tuple[list[dict], list[str], set[str]]":
    """An area file whose ``paths:`` globs match nothing that is tracked.

    Returns ``(findings, unchecked, no_answer)``.

    The rules directory only grows, and an area file is reached by its globs or
    not at all: the harness loads it only when a file its ``paths:`` match is
    read, so rename the directory those globs name, or retire the area, and the
    file stops being loaded. Nothing else notices, because the file is still
    there, still valid, still full of rules. The corpus then *displays* a rule
    no session will ever see.

    Matched against **tracked** paths (``git ls-files``), not the working tree:
    build output and ignored scratch directories would keep a dead area alive,
    and the globs are meant to name code that is committed.

    An area declaring no globs is exempt — the harness loads it unconditionally,
    exactly like ``core.md``, so it cannot be dead.
    """
    findings: list[dict] = []
    scoped = [area for area in layout.areas if area.globs]
    if not scoped:
        return findings, [], set()

    rc, out, err = evidence.run_git(project_dir, "ls-files", "-z", strip=False)
    if rc != 0:
        return (
            findings,
            [
                "learnings-area-dead unchecked — git could not list tracked "
                f"files ({err.strip() or 'no output'}); a glob matches nothing "
                "when nothing can be listed, which is the false positive"
            ],
            {"learnings-area-dead"},
        )
    tracked = [name for name in out.split("\0") if name]

    for area in scoped:
        if learnings_files.matches(area.globs, tracked):
            continue
        try:
            rel = area.path.relative_to(project_dir).as_posix()
        except ValueError:
            rel = area.path.name
        findings.append(
            _finding(
                "learnings-area-dead",
                rel,
                None,
                "no tracked file matches "
                + ", ".join(f"`{glob}`" for glob in area.globs)
                + " — the harness loads this file only when a file its globs "
                "match is read, so its rules reach no session. Rename the globs "
                "to what the code is called now, or fold the rules into core.md",
            )
        )
    return findings, [], set()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def lint_records(
    project_dir: Path,
    prawduct_dir: Path,
    paths: "list[str] | None",
    base_tree: str,
    head_tree: str,
    chunk_id: "str | None" = None,
    scope: "str | None" = None,
    *,
    chunk_ids: "list[str] | None" = None,
    no_chunks: bool = False,
    declared_none: bool = False,
) -> dict:
    """Run every check over the record subset of ``paths``.

    Returns ``{"records", "chunk_graded", "chunks_graded", "plan_graded",
    "findings", "unchecked", "counts", "not_run_because"}``. Severity is :func:`graded`'s,
    never this function's. ``not_run_because`` maps a ``None`` count no unchecked reason
    explains to why it did not run.

    ``chunk_ids`` is the set the review's fact names (``critic_consolidate``'s
    ``chunks``, ST8 #1051): every one of them is graded, so the deliverables
    checked are the chunks the fact will certify, not only the first.
    ``chunks_graded`` lists each chunk graded; ``chunk_graded`` stays a single
    id (the first) and is ``None`` unless EVERY requested chunk was graded, so
    it and the ``chunk-ref-missing`` count stay null together. Without
    ``chunk_ids`` the single ``chunk_id`` is graded as before. ``no_chunks``
    says the builder accepted a proposal naming none: no chunk is graded, never
    the first open one. ``declared_none`` says the builder declared the review
    completes none, so no deliverable is owed yet: that is said in
    ``not_run_because``, never as an unchecked line the review must answer.
    ``unchecked`` names each check that could not run and why, so an unrun check
    is never mistaken for a clean one; ``chunk_graded`` and ``plan_graded`` name
    whose deliverables were checked, so a zero count is never mistaken for an
    answer about a different chunk or a different plan.

    ``chunk_id`` should be the reviewed chunk from the dispatch manifest. It is
    NOT inferred by default, because "current" is the plan's first OPEN chunk —
    which, the moment a chunk's review is recorded (or, before #1051, its box
    ticked), is the NEXT chunk. A review of chunk 02 was silently graded against
    chunk 03's unbuilt deliverables exactly that way.

    ``scope`` is the other half of the same manifest and selects the PLAN — see
    :func:`_check_chunk_refs`. The two used to come from different places with
    nothing checking they agreed.
    """
    records = records_in(paths)
    findings: list[dict] = []
    unchecked: list[str] = []
    # Checks that produced no answer. Their counter is `None`, never `0` — a
    # tally gets quoted far more often than the caveat beside it, so the number
    # has to carry the distinction rather than the prose next to it.
    no_answer: set[str] = set()

    # Chunk deliverables are checked whether or not a RECORD changed — a
    # code-only diff still has a reviewed chunk whose declared outputs must
    # exist by review time.
    requested = [] if no_chunks or declared_none else [c for c in (chunk_ids or []) if c] or [chunk_id]
    if no_chunks:
        unchecked.append("chunk-ref-missing (the builder accepted a proposal naming no chunk)")
    chunks_graded: list[str] = []
    chunk_graded: "str | None" = None
    plan_graded: "str | None" = None
    all_graded = True
    for wanted in requested:
        chunk_findings, chunk_gap, graded, plan = _check_chunk_refs(
            project_dir, prawduct_dir, wanted, scope
        )
        findings.extend(chunk_findings)
        if chunk_gap:
            unchecked.append(chunk_gap)
        if graded is None:
            all_graded = False
        elif graded not in chunks_graded:
            chunks_graded.append(graded)
        plan_graded = plan_graded or plan
    if all_graded and chunks_graded:
        chunk_graded = chunks_graded[0]
    if chunk_graded is None:
        # Agrees with `chunk_graded` by construction: a null subject means
        # "nothing was checked at all", and a counter of 0 beside it would say
        # the opposite in the same breath.
        no_answer.add("chunk-ref-missing")

    added_by_path: dict = {}
    diff_unread = False
    if records:
        diffed = _added_lines(project_dir, base_tree, head_tree, records)
        diff_unread = diffed is None
        if diffed is None:
            unchecked.append(
                "suite-total-claim unchecked — git could "
                f"not read the diff {base_tree[:12]}..{head_tree[:12]} over the "
                "changed records"
            )
            no_answer.add("suite-total-claim")
        else:
            added_by_path = diffed
    for rel in records:
        added = added_by_path.get(rel)
        if added:
            findings.extend(_check_suite_totals(rel, added))
    if diff_unread:
        # The same unread diff: no added line is known, so no record is graded.
        unchecked.append(
            "late-requirement-record unchecked — git could not read the diff over "
            "the changed records"
        )
        no_answer.add("late-requirement-record")
    else:
        lr_findings, lr_gaps, lr_no_answer = _check_late_requirements(
            project_dir, records, added_by_path, head_tree
        )
        findings.extend(lr_findings)
        unchecked.extend(lr_gaps)
        no_answer.update(lr_no_answer)

    for rel in _plans_to_check(prawduct_dir, records):
        text = _read_text(project_dir / rel)
        if text is None:
            unchecked.append(f"governed-by-gap unchecked on {rel} — unreadable")
            no_answer.add("governed-by-gap")
            continue
        findings.extend(_check_governed_by(project_dir, prawduct_dir, rel, text))

    fragment_findings, fragment_gaps, fragment_no_answer = _check_fragments(
        project_dir, prawduct_dir, records
    )
    findings.extend(fragment_findings)
    unchecked.extend(fragment_gaps)
    no_answer.update(fragment_no_answer)

    # Not a record check: its subject is the test code and package `__init__`
    # files among ALL changed paths, read at both trees. It rides here for the one
    # severity table and the one delivery into the review.
    scope_findings, scope_gaps, scope_no_answer = determinism_lint.check(
        project_dir, paths, base_tree, head_tree
    )
    findings.extend(scope_findings)
    unchecked.extend(scope_gaps)
    no_answer.update(scope_no_answer)

    # Not record-scoped either: the reviewed tree's whole-suite run and the
    # runner's cache verdict on it, where the product turned `Test caching` on.
    cache_findings, cache_gaps, cache_no_answer = cache_verdict_lint.check(project_dir, head_tree)
    findings.extend(cache_findings)
    unchecked.extend(cache_gaps)
    no_answer.update(cache_no_answer)
    # A no-answer with no unchecked reason has one cause: test files in a language
    # without rules. It is said beside the counts, not as an unchecked line, because
    # such a product could do nothing about a line on every review.
    not_run_because = (
        {check: determinism_lint.UNRULED_NOTE for check in sorted(scope_no_answer)}
        if scope_no_answer and not scope_gaps else {}
    )
    if declared_none:
        not_run_because["chunk-ref-missing"] = "the builder declared this review completes no chunk"

    # Not record-scoped: the rules corpus grows on a commit that changed nothing
    # else, and these read file sizes and glob reachability rather than added
    # lines. Resolved ONCE and shared, so the two arms cannot disagree about
    # which files the corpus holds.
    layout = learnings_files.resolve(project_dir)
    for arm_findings, arm_gaps, arm_no_answer in (
        _check_learnings_budget(project_dir, prawduct_dir, base_tree, layout),
        _check_learnings_areas(project_dir, layout),
        # Repo-wide by nature: a retired claim's survivors are exactly the text
        # the change did not touch (`retired_claims` states the coverage).
        retired_claims.check(project_dir, prawduct_dir),
    ):
        findings.extend(arm_findings)
        unchecked.extend(arm_gaps)
        no_answer.update(arm_no_answer)

    return {
        "records": records,
        "chunk_graded": chunk_graded,
        "chunks_graded": chunks_graded,
        "plan_graded": plan_graded,
        "findings": findings,
        "unchecked": unchecked,
        "counts": _count(findings, no_answer),
        "not_run_because": not_run_because,
    }


def lint_records_safe(
    project_dir: Path,
    prawduct_dir: Path,
    paths: "list[str] | None",
    base_tree: str,
    head_tree: str,
    chunk_id: "str | None" = None,
    scope: "str | None" = None,
    *,
    chunk_ids: "list[str] | None" = None,
    no_chunks: bool = False,
    declared_none: bool = False,
) -> dict:
    """:func:`lint_records`, but a crash degrades to a reported ``unchecked``
    instead of taking the caller down with it.

    **This is the only form the review-dispatch path may call.** A record check
    must never cost the review it rides — but ``critic-begin`` had no handler
    between this module and ``main()``, so a single unreadable byte in one
    changed ``.md`` would abort every review dispatch in every consuming repo
    with a raw traceback, a stack trace across the boundary where an attributed
    error belongs, and a record check taking out the review that rates it.

    The failure is *reported*, never swallowed — the reason lands in
    ``unchecked``, which is the same "this did not run" channel every other
    non-answer uses.
    """
    try:
        return lint_records(
            project_dir, prawduct_dir, paths, base_tree, head_tree, chunk_id, scope,
            chunk_ids=chunk_ids,
            no_chunks=no_chunks,
            declared_none=declared_none,
        )
    except Exception as exc:  # prawduct:allow prawduct/broad-except -- advice must never abort review dispatch; reported as unchecked, never swallowed
        return {
            "records": records_in(paths),
            # NOT `chunk_id`: nothing was graded, and the contract says a null
            # `chunk_graded` means exactly that. Echoing the requested chunk here
            # would pair a named subject with zero counts — the shape a clean
            # result has.
            "chunk_graded": None,
            "chunks_graded": [],
            "plan_graded": None,
            "findings": [],
            # The `chunk-ref-missing unchecked` prefix is load-bearing:
            # `_UNCHECKED_SHAPES` grades that string BLOCKING. A crash takes the
            # deliverable check down with everything else, so it must reach the
            # review at the deliverable check's severity — not as a generic
            # observation, which is habituation arriving by a new route.
            "unchecked": [
                f"chunk-ref-missing unchecked — record-lint did not run at all "
                f"({type(exc).__name__}: {exc}). The review proceeds; NO record "
                "check was performed, including the deliverable check."
            ],
            # Nothing ran, so nothing counted. Zeros here would be the crash
            # reporting itself in the shape of a clean check.
            "counts": _count([], set(CHECKS)),
            "not_run_because": {},
        }


def _count(findings: list[dict], no_answer: "set[str] | None" = None) -> dict:
    """Per-check tallies with every check present, so a zero is visibly a zero
    rather than a missing key a consumer has to interpret.

    A check in ``no_answer`` counts ``None``, not ``0``: it produced no answer,
    and the two are different facts that a bare integer cannot tell apart. Every
    consumer that renders these must read ``None`` as "did not run" — a
    ``0``-vs-``None`` slip reads as clean, which is the direction that loses
    governance.

    **``no_answer`` wins over findings, including a PARTIAL run.** A check can be
    both skipped and productive — ``governed-by-gap`` is added to ``no_answer``
    per unreadable plan while other, readable plans still contribute findings —
    and reporting the partial tally as a bare integer says "this check ran and
    found N", which is the whole confusion ``None`` exists to remove. Nothing is
    lost: every finding stays in ``findings`` and prints, and an ``unchecked``
    reason, or ``not_run_because``, says why a check did not run. Only the *tally* withholds, because a count
    over some of the inputs is not a count.
    """
    skipped = no_answer or set()
    counts: dict = {check: (None if check in skipped else 0) for check in CHECKS}
    for finding in findings:
        check = finding["check"]
        if check in skipped:
            continue
        counts[check] = (counts.get(check) or 0) + 1
    return counts


def _plans_to_check(prawduct_dir: Path, records: list[str]) -> list[str]:
    """Which build plans get the ``governed_by:`` enumeration this run.

    Every changed plan, plus — when a *governing artifact* changed — the plan
    this checkout is bound to, because adding a norm to an artifact silently
    shortens the disposition block of a plan that did not itself change. That
    is the GOV-8C3W class rather than its instance, and it costs one extra file
    read. An unbound checkout adds nothing: no plan here is this work's.
    """
    plans = [rel for rel in records if _BUILD_PLAN_RE.search(rel)]
    governing_changed = any(
        rel.startswith(".prawduct/artifacts/") and not _BUILD_PLAN_RE.search(rel)
        for rel in records
    )
    if governing_changed:
        from . import work_unit  # noqa: PLC0415 — lazy; only this branch needs the walk

        active = work_unit.resolve(prawduct_dir.parent).plan_path
        if active is None:
            return plans
        # `repo_rel`, the one display rule for a binding's paths: POSIX, both
        # sides resolved (a project dir reached through a symlink otherwise
        # fails `relative_to` and the plan was dropped), and a plan outside the
        # root kept as an absolute path rather than lost as "".
        rel_active = work_unit.repo_rel(active, prawduct_dir.parent)
        if active.is_file() and rel_active not in plans:
            plans.append(rel_active)
    return plans


def format_findings(result: dict) -> list[str]:
    """Human-readable lines for the CLI and the manifest's reader. One line per
    finding, then one per unchecked reason. An unrun check is never silently absent:
    its count is ``None``, and ``critic-begin``'s dispatch line and the ``record-lint``
    command name it with the reason, from these lines or from ``not_run_because``."""
    out: list[str] = []
    for finding in result.get("findings") or []:
        where = finding["path"]
        if finding.get("line"):
            where = f"{where}:{finding['line']}"
        out.append(f"{finding['check']}: {where}: {finding['detail']}")
    for reason in result.get("unchecked") or []:
        out.append(f"unchecked: {reason}")
    return out
