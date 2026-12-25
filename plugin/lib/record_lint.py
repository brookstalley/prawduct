"""The machine-answered checks a review carries, and the learnings size cap.

:func:`lint_records` runs at dispatch; its result rides the Critic's dispatch
manifest, and ``critic_consolidate.record_lint_partial`` delivers each result into
the review at the severity :data:`SEVERITY` assigns, so no reviewer re-derives or
restates one. Two families ride it, both about code: test determinism
(:mod:`determinism_lint`) and test caching (:mod:`cache_verdict_lint`).

**A result never refuses a dispatch.** It gates only as a finding of the review
that carried it. What a result must never do is *silently pass*: a check that
cannot read its inputs reports itself ``unchecked`` with a reason, because an
unrun check and a clean one are otherwise indistinguishable at the output.

**No check here grades a governance record, by owner ruling (2026-12-24).** Eight
did, over plans, change fragments, requirement records and retired phrases: at
most 4% of what they blocked on was real, and each correction moved the tree and
bought a review round. A record's form is refused once, by the gate that owns it:
the change record's by ``check-change-log-entry``, the learnings size cap by the
Stop hook. A plan's cited paths have no gate: whether a chunk's work was built is
the reviewer's to judge, and ``verify-chunk-refs`` answers for the paths by hand.

The cap lives here with its readers' helpers (:func:`_check_learnings_budget` for
Stop, :func:`corpus_status` for the briefing), and no review runs it. The per-check
counts reach the review fact, so what a check fired on is a query over the
evidence store.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import cache_verdict_lint, core, determinism_lint, evidence, gitstate, learnings_files

#: Every check a review carries, in manifest order. Named so a consumer can
#: tell "ran and found nothing" from "never ran" (see ``unchecked`` below).
CHECKS = (*determinism_lint.CHECKS, *cache_verdict_lint.CHECKS)

#: Each check's severity at the boundary stage, ``None`` meaning an observation;
#: at the inner stage every one is an observation. This table is the one home of
#: those ratings: ``critic_consolidate`` delivers every result into the review at
#: them. A check missing here (a new one, before it is rated) is an observation.
SEVERITY = {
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
    # inside (owner ruling on #1244, 2026-12-02).
    cache_verdict_lint.CHECK: "blocking",
}

_UNCHECKED_CHECK_RE = re.compile(r"^([a-z][a-z-]*)")


def _unchecked_severity(reason: str) -> "tuple[str, str | None]":
    """``(check, boundary severity)`` for one ``unchecked`` entry: one step below
    the named check's severity (BLOCKING → WARNING, anything else an observation).
    The test-caching check is the exception, an observation at every stage: a pool
    outage must not block a merge (owner, 2026-12-02)."""
    m = _UNCHECKED_CHECK_RE.match(reason)
    check = m.group(1) if m else "record-lint"
    if reason.startswith(cache_verdict_lint.UNCHECKED_PREFIX):
        return check, None
    return check, ("warning" if SEVERITY.get(check) == "blocking" else None)


def graded(result: "dict | None") -> list[dict]:
    """Every result and ``unchecked`` entry of a ``lint_records`` result, each
    as ``{check, severity, where, detail, path}`` at its BOUNDARY severity
    (``None`` = an observation). ``path`` is the repo file the result is about,
    or ``None`` when it names none. The stage narrowing is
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
            # A retired check's result (an older plugin's dispatch) may hold a chunk
            # name here, not a file.
            "path": path if check in CHECKS else None,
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


# ---------------------------------------------------------------------------
# Added-line extraction (`pr_gate`'s credential scan reads it)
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
    change can touch hundreds of files, and a subprocess each would make this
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
            # PREVIOUS file, and a finding naming a file that never contained the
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


def _read_text(path: Path) -> "str | None":
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


# ---------------------------------------------------------------------------
# The learnings budget — a core.md cap only the owner raises
# ---------------------------------------------------------------------------


#: Default ceiling for one learnings rules file, in KB. Every session pays for
#: ``core.md`` at launch and for an area file the moment a matching path is read,
#: so the cost of a rule is paid by every session that follows it, forever. The
#: number is a *curation* trigger, not a storage limit: the two prior compactions
#: (2026-06-10, 2026-07-17) were one-time subtractions against a continuous
#: addition, and the file regrew past its starting size both times. A ceiling
#: that fires per addition is the standing form of the same sweep.
_LEARNINGS_BUDGET_DEFAULT_KB = learnings_files.AREA_CAP_KB

#: ``project-state.yaml`` key holding a per-file override, ``{kb, reason}``.
_LEARNINGS_BUDGETS_KEY = "learnings_budgets"

#: The two findings the budget check emits. Named as a pair because a budget
#: declaration this reader cannot parse compromises both of them at once — the
#: ceiling it states and the reason it gives for it.
_BUDGET_CHECKS = ("learnings-over-budget", "learnings-budget-unreasoned")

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
    file: its declared ``kb`` when positive, else the default. The session record
    keys its budgets by digest (:func:`learnings_files.path_digest`).
    """
    entry = budgets.get(name) or budgets.get(learnings_files.path_digest(name)) or {}
    declared = entry.get("kb")
    if name == learnings_files.CORE_NAME:
        if isinstance(declared, int) and declared > 0 and entry.get("owner_approved"):
            return declared
        return learnings_files.CORE_CAP_KB
    if isinstance(declared, int) and declared > 0:
        return declared
    return _LEARNINGS_BUDGET_DEFAULT_KB


def _state_rel(project_dir: Path, prawduct_dir: Path) -> str:
    try:
        return (prawduct_dir / "project-state.yaml").relative_to(project_dir).as_posix()
    except ValueError:
        return _STATE_REL


def _absent_from(project_dir: Path, tree: str, rels: "list[str]") -> "set[str]":
    """The ``rels`` that ``tree`` has no entry for, from one git call however
    many are asked: session start runs this. Raises ``OSError`` when git cannot
    say, since a guess would be recorded as the session's start. The tree itself is
    asked for first: git answers "missing" for every path of one it does not hold."""
    asked = [tree, *(f"{tree}:{rel}" for rel in rels)]
    rc, out, err = evidence.run_git(
        project_dir, "cat-file", "--batch-check", strip=False,
        input="".join(f"{name}\n" for name in asked),
    )
    lines = out.split("\n")[:-1]
    if rc != 0 or len(lines) != len(asked) or lines[0] == f"{tree} missing":
        raise OSError(f"git could not read the base tree {tree[:12]}: {err.strip() or 'no answer'}")
    return {rel for rel, line in zip(rels, lines[1:]) if line == f"{tree}:{rel} missing"}


def record_session_base(project_dir: Path, prawduct_dir: Path, base_tree: str) -> None:
    """Record, at a session boundary, what ``base_tree`` cannot say about the
    learnings files, for the readers that ask what stood when the session began:

    - ``sizes`` and ``units``: the byte size and rule hashes of each rules file it has
      no entry for, and of the legacy corpus file, which a migration moves into them.
      That file's size is of the text the migration carries over
      (``learnings_migrate.moved_bytes``), the one size the files it becomes can match.
    - ``in_base_tree``: the files it does hold, so Stop can tell a new file from a
      tracked one without asking git (:func:`learnings_files.untracked_rules_owe_check`).
    - ``budgets``: the ceilings declared, when it has no entry for project-state.

    Without it a repo that ignores those files has no "before": each one reads as
    grown from nothing, and an approved raise never counts. Files are named only by
    :func:`learnings_files.path_digest`, rules only by ``unit_hash``, and a budget's
    reason is left out, because the record may be committed by a repo that keeps all
    three private. ``null`` marks what could not be read, which readers treat as not
    recorded.

    Written ONLY at a boundary. Writing it where it is found missing would let a
    deletion reset the base to whatever stands now. ``base_tree`` empty (no commit
    yet) records everything. Raises on failure; the boundary turns that into its NOTE.
    """
    digest = learnings_files.path_digest
    state_rel = _state_rel(project_dir, prawduct_dir)
    files = {
        path.relative_to(project_dir).as_posix(): path
        for path in learnings_files.resolve(project_dir).files
    }
    legacy = project_dir / learnings_files.LEGACY_REL
    if legacy.is_file():
        files[learnings_files.LEGACY_REL] = legacy
    asked = [state_rel, *files]
    absent = _absent_from(project_dir, base_tree, asked) if base_tree else set(asked)

    sizes: "dict[str, int | None]" = {}
    units: "dict[str, list[str] | None]" = {}
    for rel, path in files.items():
        if rel not in absent:
            continue
        text = _read_text(path)
        if rel == learnings_files.LEGACY_REL:
            from . import learnings_migrate  # noqa: PLC0415 — lazy; only a repo that owes a migration pays

            sizes[digest(rel)] = None if text is None else learnings_migrate.moved_bytes(text)
        else:
            try:
                sizes[digest(rel)] = path.stat().st_size
            except OSError:
                sizes[digest(rel)] = None
        units[digest(rel)] = None if text is None else sorted(
            {learnings_files.unit_hash(unit) for unit in learnings_files.rule_units(text)}
        )
    budgets = None
    if state_rel in absent:
        state = prawduct_dir / "project-state.yaml"
        text = _read_text(state) if state.exists() else ""
        if text is not None:
            budgets = {
                digest(name): {"kb": e.get("kb"), "owner_approved": e.get("owner_approved")}
                for name, e in parse_learnings_budgets(text)[0].items()
            }
    core.atomic_write_text(
        prawduct_dir / learnings_files.SESSION_BASE_BASENAME,
        json.dumps({
            "schema": learnings_files.SESSION_BASE_SCHEMA,
            "sizes": sizes,
            "units": units,
            "in_base_tree": sorted(digest(rel) for rel in files if rel not in absent),
            "budgets": budgets,
        }) + "\n",
    )


def budgets_at(project_dir: Path, prawduct_dir: Path, tree: "str | None") -> dict:
    """``learnings_budgets`` as declared when the session whose base is ``tree``
    began: by the tree's project-state, or by the boundary's record when the tree
    has none. ``{}``, the default ceilings, when neither can say. For
    :func:`budget_in_force` alone: the record's keys are digests, not names."""
    if not tree:
        return {}
    text = _git_text(project_dir, tree, _state_rel(project_dir, prawduct_dir))
    if text is not None:
        return parse_learnings_budgets(text)[0]
    return (learnings_files.read_session_base(prawduct_dir) or {}).get("budgets") or {}


def budget_in_force(name: str, budgets_now: dict, budgets_base: dict) -> int:
    """The byte ceiling that governs ``name`` THIS interval: the lower of the
    ceiling declared now and the one declared at the base (:func:`budgets_at`),
    so a raise counts only once it predates the session. The one home for that
    rule; the Stop gate and ``learnings-compact`` both ask it, so a compaction
    can never be approved by one and blocked by the other."""
    return min(_effective_kb(name, budgets_now), _effective_kb(name, budgets_base)) * 1024


def _check_learnings_budget(
    project_dir: Path,
    prawduct_dir: Path,
    base_tree: str,
    layout: "learnings_files.Layout | None" = None,
) -> "tuple[list[dict], list[str], set[str]]":
    """The curation gate: size of the learnings rules files.

    Returns ``(findings, unchecked, no_answer)``.

    A file over its budget may not grow, with no credit and no waiver. One that
    did not grow passes, whatever put it over: a corpus not yet compacted, or a
    ceiling lowered this interval. The briefing names it either way.

    **The migration session** is the one whose base holds the legacy
    ``.prawduct/learnings.md`` and no ``core.md``. The corpus moved, it did not
    grow, so ``core.md`` is judged against the corpus TOTAL at base. Where the
    boundary's record held the legacy file, both totals are of rule text
    (``learnings_migrate.rule_text_bytes``), because the command's own layout makes
    the new files bigger; a tracked one is judged on plain bytes. That applies
    only to that session: a per-file credit measured against the legacy file let
    discodon's core.md grow 47KB before it registered.

    **Raises:** ``core.md``'s cap moves only with ``owner_approved``, and a raise
    that was not declared when the interval began (:func:`budgets_at`) does not
    count for it, so growth and the raise that would excuse it cannot land together.

    **A file the base tree has no entry for** is measured against the boundary's
    record (:func:`record_session_base`); one that record does not name is new. With
    no record, a file git does not track, ignored or not, has no base at all: over its
    ceiling it is still a finding, because a gate that cannot tell must not pass, and
    the finding says so.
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
                    f"`{_LEARNINGS_BUDGETS_KEY}.{name}` declares "
                    + (f"{budgets[name]['kb']}KB" if budgets[name].get("kb") else "a budget")
                    + " with no `reason:`. Add one that says what this file earns the "
                    "room for, or delete the entry: a ceiling with no argument "
                    "behind it only ever rises.",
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
            "comparison needs both sides"
        )
        no_answer.add(_BUDGET_CHECKS[0])
        return findings, unchecked, no_answer

    # The ceilings in force THIS interval: a raise written in the same interval
    # as the growth it would excuse does not count yet (`budget_in_force`).
    base_budgets = budgets_at(project_dir, prawduct_dir, base_tree)
    record = learnings_files.read_session_base(prawduct_dir)

    core_rel = f"{learnings_files.RULES_DIR_REL}/{learnings_files.CORE_NAME}"
    # The legacy corpus file's size when the interval began, None when there was none:
    # its rule text where the record says it, its plain bytes where the base tree does.
    legacy_rel = learnings_files.LEGACY_REL
    legacy_base = None
    legacy_recorded = legacy_unsized = False
    if _git_text(project_dir, base_tree, legacy_rel) is not None:
        legacy_base = _git_size(project_dir, base_tree, legacy_rel)
    elif record and learnings_files.path_digest(legacy_rel) in record["sizes"]:
        legacy_base = record["sizes"][learnings_files.path_digest(legacy_rel)]
        legacy_recorded = legacy_base is not None
        legacy_unsized = not legacy_recorded

    rows = []
    for path in layout.files:
        try:
            rel = path.relative_to(project_dir).as_posix()
            now = path.stat().st_size
        except (ValueError, OSError) as exc:
            unchecked.append(
                f"{_BUDGET_CHECKS[0]} unchecked on {path.name} — "
                f"{type(exc).__name__}: {exc}"
            )
            no_answer.add(_BUDGET_CHECKS[0])
            continue
        base_text = _git_text(project_dir, base_tree, rel)
        # The boundary's record, asked only where the base tree has no entry; None
        # when it cannot say either.
        recorded = None
        if base_text is None:
            recorded = learnings_files.at_session_start(record, rel, "sizes", 0)
        if rel == core_rel and legacy_unsized and not recorded:
            recorded = None  # it may be that corpus, moved: "grown from 0B" would be a guess
        kb_now = _effective_kb(path.name, budgets)
        kb_base = _effective_kb(path.name, base_budgets)
        rows.append({
            "rel": rel,
            "name": path.name,
            "now": now,
            "base": (
                _git_size(project_dir, base_tree, rel) if base_text is not None else recorded or 0
            ),
            "at_base": base_text is not None or bool(
                record and learnings_files.path_digest(rel) in record["sizes"]
            ),
            "recorded": recorded is not None,
            "witnessed": base_text is not None or recorded is not None,
            "budget": budget_in_force(path.name, budgets, base_budgets),
            "raise_pending": kb_now > kb_base,
        })

    migration = legacy_base is not None and not any(
        r["rel"] == core_rel and r["at_base"] for r in rows
    )

    # Only an over-ceiling file's message asks this, and only of what has no witness.
    state_rel = _state_rel(project_dir, prawduct_dir)
    unwitnessed = [r["rel"] for r in rows if not r["witnessed"] and r["now"] > r["budget"]]
    # Whether a raise has to be committed to count, for the messages that offer one.
    state_in_tree = True
    if any(r["now"] > r["budget"] for r in rows):
        state_in_tree = _git_text(project_dir, base_tree, state_rel) is not None
        if not state_in_tree and (record or {}).get("budgets") is None:
            unwitnessed.append(state_rel)
    no_base = learnings_files.untracked(project_dir, unwitnessed)
    commit_raise = state_in_tree or (state_rel in unwitnessed and state_rel not in no_base)
    fresh = "a fresh session or `/clear`"

    for r in rows:
        grew = r["now"] > r["base"]
        over = r["now"] > r["budget"]
        if r["recorded"]:
            since = f"{r['base']}B when this session began (" + (
                "recorded then, because git's tree does not hold it)" if r["at_base"]
                else "it did not exist then)"
            )
        else:
            since = f"{r['base']}B at the base tree (the commit this session is measured from" + (
                ")" if r["at_base"] else ", which does not hold it)"
            )
        target = f"bring it to {max(r['base'], r['budget'])}B or less"
        also = ""
        if migration and r["rel"] == core_rel:
            # The migration commit: judged on the corpus total. Area files are
            # sized as usual below.
            legacy_now = project_dir / learnings_files.LEGACY_REL
            total_base = legacy_base + sum(x["base"] for x in rows)
            if legacy_recorded:
                from . import learnings_migrate  # noqa: PLC0415 — lazy; only a migration session asks

                # A file the record holds was not written by the move: plain bytes, as recorded.
                total_now = learnings_migrate.moved_bytes(_read_text(legacy_now) or "") + sum(
                    x["now"] if x["at_base"] else
                    learnings_migrate.rule_text_bytes(_read_text(project_dir / x["rel"]) or "")
                    for x in rows
                )
                since = (
                    f"{total_base}B of rules when this session began, {legacy_rel} included, to "
                    f"{total_now}B now across every rules file (the layout the migration added "
                    "is not counted)"
                )
            else:
                total_now = sum(x["now"] for x in rows) + (
                    legacy_now.stat().st_size if legacy_now.is_file() else 0
                )
                since = (
                    f"{total_base}B at the base tree (the commit this session is measured from), "
                    f"{legacy_rel} included, to {total_now}B now across every rules file (the "
                    "headings and layout the migration added are counted)"
                )
            grew = total_now > total_base
            # Moving a rule shrinks core.md and not the total, so the two are said apart.
            target = f"bring it to {r['budget']}B or less"
            also = f". Taking {total_now - total_base}B out of that total clears it too"
        elif over and r["rel"] in no_base:
            # The `no_base` key keeps the Stop hook from heading this "grew this session".
            findings.append({
                **_finding(
                    "learnings-over-budget",
                    r["rel"],
                    None,
                    f"{r['now']}B, over its {r['budget']}B budget. Neither git nor "
                    f".prawduct/{learnings_files.SESSION_BASE_BASENAME} says what "
                    "size it was when this session began, so this gate cannot tell whether it "
                    f"grew. To record it, start {fresh} (a resume or a compact does not): from "
                    "then on it is charged only if it grows, and a raise "
                    f"{'committed' if commit_raise else 'declared'} by then counts"
                    + (f" (the one in {_STATE_REL} does not yet)" if r["raise_pending"] else "")
                    + f". Or bring it under {r['budget']}B now, by merging, retiring or moving a rule.",
                ),
                "no_base": True,
            })
            continue
        if over and grew:
            key = f"`{_LEARNINGS_BUDGETS_KEY}.{r['name']}`"
            remedy = f"{target}, by merging or retiring a rule, or by moving "
            if r["name"] == learnings_files.CORE_NAME:
                remedy += (
                    f"a path-scoped rule to an area file{also}. Only the owner raises core.md's cap "
                    f"(`owner_approved:` on {key})"
                )
            else:
                remedy += "one to another area file"
                if migration and not r["at_base"]:
                    remedy += (
                        f". Rules a migration moves into an area file count as new: {legacy_rel} "
                        "is credited to core.md alone"
                    )
            commit_first = "commit it, then start" if commit_raise else "start"
            if not r["raise_pending"]:
                pending = (
                    f" A raise of {key}, with a reason, cannot pay for this session: it counts "
                    f"from the next one ({commit_first} {fresh})."
                )
            elif state_rel in no_base:
                pending = (
                    f" Git does not track {_STATE_REL} and its budgets were not recorded "
                    f"when this session began, so the raise in it counts only after {fresh}."
                )
            else:
                pending = (
                    f" The raise in {_STATE_REL} was not "
                    f"{'committed' if commit_raise else 'there'} when this session began, so it "
                    f"does not count until the next one: {commit_first} {fresh}."
                )
            findings.append(
                _finding(
                    "learnings-over-budget",
                    r["rel"],
                    None,
                    f"{r['now']}B, over its {r['budget']}B budget and grown from "
                    f"{since} — {remedy}.{pending}",
                )
            )
    return findings, unchecked, no_answer


def corpus_status(project_dir: Path, prawduct_dir: Path, layout=None) -> "dict | None":
    """Whether the rules corpus is within its budgets, as it stands.

    ``None`` when there is no rules tree. Otherwise ``{compliant, core_bytes,
    core_cap_bytes, over, unapproved_raise}``: the numbers the session
    briefing prints. A file that cannot be read makes the corpus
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
            path.read_text(encoding="utf-8")  # a file no session can load is named, not sized
            size = path.stat().st_size
        except (OSError, UnicodeDecodeError):
            status["compliant"] = False
            status["unreadable"].append(path.name)
            continue
        if path.name == learnings_files.CORE_NAME:
            status["core_bytes"] = size
        if size > _effective_kb(path.name, budgets) * 1024:
            status["over"].append(path.name)
    if status["over"]:
        status["compliant"] = False
    return status


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def lint_records(
    project_dir: Path, paths: "list[str] | None", base_tree: str, head_tree: str
) -> dict:
    """Run every check over the change between the two trees.

    Returns ``{"findings", "unchecked", "counts", "not_run_because"}``, plus four
    keys nothing has filled since the record checks went (``records``,
    ``chunk_graded``, ``chunks_graded``, ``plan_graded``), kept empty because
    ``verify-records --json`` prints this block and its keys are a contract until a
    major version. Severity is :func:`graded`'s, never this function's.
    ``unchecked`` names each check that could not run and why, so an unrun check
    is never mistaken for a clean one; ``not_run_because`` maps a ``None`` count no
    unchecked reason explains to why it did not run.
    """
    # Its subject is the test code and package `__init__` files among the changed
    # paths, read at both trees.
    findings, unchecked, no_answer = determinism_lint.check(
        project_dir, paths, base_tree, head_tree
    )
    findings, unchecked = list(findings), list(unchecked)
    # A no-answer with no unchecked reason has one cause: test files in a language
    # without rules. It is said beside the counts, not as an unchecked line, because
    # such a product could do nothing about a line on every review.
    not_run_because = (
        {check: determinism_lint.UNRULED_NOTE for check in sorted(no_answer)}
        if no_answer and not unchecked else {}
    )
    # The reviewed tree's whole-suite run and the runner's cache verdict on it,
    # where the product turned `Test caching` on.
    cache_findings, cache_gaps, cache_no_answer = cache_verdict_lint.check(project_dir, head_tree)
    findings.extend(cache_findings)
    unchecked.extend(cache_gaps)
    return _result(findings, unchecked, set(no_answer) | set(cache_no_answer), not_run_because)


def _result(findings: list, unchecked: list, no_answer: set, not_run_because: dict) -> dict:
    return {
        "records": [],
        "chunk_graded": None,
        "chunks_graded": [],
        "plan_graded": None,
        "findings": findings,
        "unchecked": unchecked,
        "counts": _count(findings, no_answer),
        "not_run_because": not_run_because,
    }


def lint_records_safe(
    project_dir: Path, paths: "list[str] | None", base_tree: str, head_tree: str
) -> dict:
    """:func:`lint_records`, but a crash degrades to a reported ``unchecked``
    instead of taking the caller down with it.

    **This is the only form the review-dispatch path may call**: ``critic-begin``
    has no handler between this module and ``main()``, so one unreadable file
    would otherwise abort every review dispatch with a raw traceback. The reason
    lands in ``unchecked`` as one entry naming every family that did not run, filed
    under a check that blocks, so it is rated a warning.
    """
    try:
        return lint_records(project_dir, paths, base_tree, head_tree)
    except Exception as exc:  # prawduct:allow prawduct/broad-except -- advice must never abort review dispatch; reported as unchecked, never swallowed
        return _result(
            [],
            [
                f"{determinism_lint.CONFTEST_CHECK} unchecked — record-lint did not run at all "
                f"({type(exc).__name__}: {exc}). The review proceeds; no test-scope, test-clock "
                "or test-caching check was performed."
            ],
            set(CHECKS),
            {},
        )


def _count(findings: list[dict], no_answer: "set[str] | None" = None) -> dict:
    """Per-check tallies with every check present, so a zero is visibly a zero
    rather than a missing key a consumer has to interpret.

    A check in ``no_answer`` counts ``None``, not ``0``: it produced no answer,
    and the two are different facts that a bare integer cannot tell apart. Every
    consumer that renders these must read ``None`` as "did not run" — a
    ``0``-vs-``None`` slip reads as clean, which is the direction that loses
    governance.

    **``no_answer`` wins over findings, including a PARTIAL run.** A check can be
    both skipped and productive — unreadable on one file while others still
    contribute findings — and reporting the partial tally as a bare integer says "this check ran and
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
