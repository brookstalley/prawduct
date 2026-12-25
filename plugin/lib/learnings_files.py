"""The one resolver for a repo's learnings rules — where they are, which state
the repo is in, and which paths each area file's globs match.

Learnings are ordinary committed ``.claude/rules/`` files, so the **harness**
loads them: ``core.md`` carries no ``paths:`` frontmatter and is in context from
launch; every ``<area>.md`` declares ``paths:`` globs and arrives when Claude
reads a file those globs match. Prawduct therefore builds no retrieval at all.
What it still needs is an *agreement* with the harness about which files exist
and which paths each area file's globs reach — the budget gate must size the same
set the session pays for. This module is that agreement,
and it is the only place in the plugin that knows the layout.

**The matcher must agree with the harness's, not merely be reasonable.** A glob
this module reads more widely or more narrowly than the harness does sends a
rule to an area file sessions do not load where it applies. So :func:`glob_to_regex` implements the documented semantics
literally (``**/`` spans zero or more directories, ``*`` stops at a separator,
patterns are root-relative and anchored), and the frontmatter reader below is
deliberately *stricter* than the build-plan one in ``plan_index``: it accepts a
block only at the very top of the file, because that is the only place the
harness accepts one. Sharing ``plan_index``'s reader would have bought
deduplication at the price of the two disagreeing about what a rules file is,
which is the disagreement that costs the most here.

Layout::

    .claude/rules/learnings/
        core.md          # no `paths:` — always loaded, always first
        <area>.md        # `paths:` globs — loaded on a matching read

The legacy corpus (``.prawduct/learnings.md``) is not read by anything here.
:data:`LEGACY_REL` exists only so :func:`resolve` can report *which of four
states* a repo is in, which is what the migration directive and the Stop floor
are driven from.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

#: The rules directory, repo-relative. Named ``learnings/`` rather than a flat
#: prefix under ``.claude/rules/`` so a repo's own hand-written rules files stay
#: unambiguously theirs — nothing prawduct budgets, migrates or deletes is
#: outside this one directory.
RULES_DIR_REL = ".claude/rules/learnings"

#: The always-loaded file. It carries no ``paths:``, so the harness puts it in
#: context at launch alongside CLAUDE.md; it is the file every session pays for
#: and therefore the one the budget gate exists to keep small.
CORE_NAME = "core.md"

#: The pre-cutover corpus. Read by nothing — its only role is telling the four
#: states apart (see :func:`resolve`).
LEGACY_REL = ".prawduct/learnings.md"

#: Layout states. ``new`` and ``none`` are healthy; ``legacy`` and ``both`` each
#: carry their own directive (a repo to migrate, and a repo whose migration was
#: interrupted or whose branch reintroduced the old file).
STATE_NEW = "new"
STATE_LEGACY = "legacy"
STATE_BOTH = "both"
STATE_NONE = "none"

#: The longest a rule may be, in characters, counted on the rule's own line
#: (the ``- `` or ``#`` marker included). A rule is ONE line. The reason and
#: the instance that earned it fit as a clause, or the rule is two rules, or
#: what is left over is narrative, and narrative goes in the commit
#: message. Four compactions of this corpus regrew because the narrative
#: moved into whichever channel was not being measured (bodies, then headings),
#: so this measures both at once: the line and the absence of a body.
RULE_LINE_MAX = 250

#: ``core.md``'s ceiling, in KB. It is loaded in every session, so this is the
#: one number that prices every session the repo will ever have. Unlike an area
#: file's budget, an agent cannot raise it: a ``learnings_budgets.core.md``
#: override counts only with an ``owner_approved:`` date, because six
#: agent-authored raises in five days is what "raise with a reason" measured to be.
CORE_CAP_KB = 12

#: An area file's default ceiling, in KB. It loads only on a matching read, so it is
#: larger than core.md's and a ``learnings_budgets`` entry with a reason raises it.
AREA_CAP_KB = 16

#: What a scaffolded ``core.md`` opens with. The instruction is here rather
#: than in a pointer because this file is the one thing every session reads. It
#: asks for a citation only where a rule changed the work, not a rule-by-rule
#: account of which rules apply: that narration lengthens every reply without
#: changing what gets done.
CORE_HEADER = (
    "# Learnings — core\n"
    "\n"
    "**Apply a rule below where it bears on the decision in front of you, and cite "
    "it where it changed what you did.**\n"
    "\n"
    f"Each rule is one line of at most {RULE_LINE_MAX} characters. This file is capped, "
    "so a new rule is paid for by merging or retiring one.\n"
)


# ---------------------------------------------------------------------------
# Frontmatter
# ---------------------------------------------------------------------------


def _expand_braces(pattern: str) -> list[str]:
    """``a/{x,y}/b`` → ``["a/x/b", "a/y/b"]``; nested and repeated groups too.

    Expanded at parse time rather than in the matcher so that everything
    downstream — :class:`AreaFile`, the finding text — deals in plain globs. A reader debugging why a file did or did not load sees
    the pattern that actually matched, not the shorthand it came from.

    An unbalanced brace is left alone and matched literally: a malformed pattern
    should scope its own file oddly, never raise inside session start.
    """
    start = pattern.find("{")
    if start == -1:
        return [pattern]
    depth = 0
    for i in range(start, len(pattern)):
        if pattern[i] == "{":
            depth += 1
        elif pattern[i] == "}":
            depth -= 1
            if depth == 0:
                head, body, tail = pattern[:start], pattern[start + 1 : i], pattern[i + 1 :]
                options = _split_top_level(body)
                out: list[str] = []
                for option in options:
                    out.extend(_expand_braces(head + option + tail))
                return out
    return [pattern]  # unbalanced — literal


def _split_top_level(body: str) -> list[str]:
    """Split on commas that are outside any brace group and outside quotes.

    Serves both brace expansion and the inline ``paths: [a, b]`` form, which is
    why it is not simply ``body.split(",")``: an inline list holding
    ``src/{a,b}/**`` would otherwise be torn into three nonsense globs, each of
    which then silently matches nothing.
    """
    parts: list[str] = []
    depth = 0
    quote = ""
    current: list[str] = []
    for ch in body:
        if quote:
            if ch == quote:
                quote = ""
        elif ch in ("'", '"'):
            quote = ch
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append("".join(current))
            current = []
            continue
        current.append(ch)
    parts.append("".join(current))
    return parts


def _strip_inline_comment(value: str) -> str:
    """Everything before the first comment ``#``, by YAML's own rule.

    A ``#`` opens a comment only when it is unquoted AND at the start or
    preceded by whitespace. Both halves of that are load-bearing here, and each
    was a real under-match:

    * *unquoted* — ``"src/#tmp/**"`` is one glob, not a glob and a comment.
    * *preceded by whitespace* — so is the bare ``src/#tmp/**``. Cutting at any
      unquoted ``#`` would silently truncate it to ``src/``.

    Comment removal happens BEFORE unquoting, never after, because deciding
    "is this quoted" from the last character is wrong the moment a comment
    follows the closing quote — ``- "src/**" # web`` ends in ``b``, reads as
    unquoted, and yields a glob that demands literal quote characters and
    therefore matches no path at all.
    """
    quote = ""
    for i, ch in enumerate(value):
        if quote:
            if ch == quote:
                quote = ""
            continue
        if ch in ("'", '"'):
            quote = ch
        elif ch == "#" and (i == 0 or value[i - 1].isspace()):
            return value[:i]
    return value


def _inline_list_body(value: str) -> str:
    """The contents of a leading ``[...]``, up to its matching unquoted bracket.

    ``value.strip("[]")`` cannot do this job: it only reaches characters at the
    very ends, so ``["src/**"] # c`` keeps its ``]`` and the glob never matches.
    An unterminated list yields everything after the opening bracket, which
    degrades to "read the globs anyway" rather than raising.
    """
    quote = ""
    depth = 0
    for i, ch in enumerate(value):
        if quote:
            if ch == quote:
                quote = ""
            continue
        if ch in ("'", '"'):
            quote = ch
        elif ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                return value[1:i]
    return value[1:]


def _clean_glob(raw: str) -> str:
    """Strip a list dash, an inline comment, quoting and a leading ``./`` or ``/``.

    In that order — see :func:`_strip_inline_comment` for why the comment must
    go before the quotes. Globs are root-relative, so a leading separator is
    decoration rather than an absolute path; normalising it here means
    ``/src/**`` and ``src/**`` cannot scope the same file differently.
    """
    value = raw.strip()
    if value.startswith("- "):
        value = value[2:]
    elif value == "-":
        return ""
    value = _strip_inline_comment(value).strip()
    if len(value) >= 2 and value[:1] in ("'", '"') and value[-1:] == value[:1]:
        value = value[1:-1]
    while value.startswith("./"):
        value = value[2:]
    return value.lstrip("/")


def parse_frontmatter(text: str) -> tuple[list[str], str]:
    """``(globs, body)`` for a rules file.

    ``globs`` is the ``paths:`` list — block form (``- "src/**"`` on following
    lines) or inline form (``paths: ["a/**", "b/**"]``), quoted or bare, with
    ``{a,b}`` groups expanded. It is empty for a file with no frontmatter and for
    one whose frontmatter declares no ``paths:``; both cases mean the same thing
    to the harness, which loads such a file unconditionally.

    ``body`` is everything after the closing ``---`` (the whole text when there
    is no block), so a caller counting rules or hashing content never has to
    re-find the boundary.

    **The block must open on the first line.** ``plan_index`` tolerates a leading
    HTML-comment header before a build plan's frontmatter because a third of this
    repo's plans have one; that tolerance is wrong here, where the format belongs
    to the harness and a block it would not read must not be read as scoping.
    A file whose frontmatter never closes reads as having none — degrading to
    "always loaded" rather than raising inside session start.
    """
    # `keepends` so ``body`` is a verbatim slice of the input: the migrate
    # command's byte-accounting test asserts that every rule byte of a source
    # file reappears in the output, and a reader that quietly drops a trailing
    # newline would make that accounting wrong by one byte per file.
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return ([], text)
    close = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if close is None:
        return ([], text)  # unterminated — no frontmatter, whole file is body
    return (_parse_paths(lines[1:close]), "".join(lines[close + 1 :]))


def _parse_paths(fm: list[str]) -> list[str]:
    """The ``paths:`` value from already-extracted frontmatter lines."""
    raw: list[str] = []
    for index, line in enumerate(fm):
        if line[:1] in (" ", "\t"):
            continue  # nested under another key, not the top-level declaration
        if not line.strip().startswith("paths:"):
            continue
        # The comment goes first, so `paths: # the globs` followed by a block
        # list is recognised as an empty inline value rather than mistaken for a
        # one-glob scalar that then cleans down to nothing.
        inline = _strip_inline_comment(line.split(":", 1)[1]).strip()
        if inline.startswith("["):
            raw.extend(_split_top_level(_inline_list_body(inline)))
        elif inline:
            raw.append(inline)  # `paths: src/**` — a bare scalar, one glob
        else:
            for follower in fm[index + 1 :]:
                if not follower.strip():
                    continue
                if not follower.startswith((" ", "\t", "-")):
                    break  # next top-level key ends the list
                if follower.strip().startswith("#"):
                    continue
                if not follower.strip().startswith("-"):
                    break
                raw.append(follower)
        break
    globs: list[str] = []
    for item in raw:
        cleaned = _clean_glob(item)
        if not cleaned:
            continue
        for expanded in _expand_braces(cleaned):
            if expanded and expanded not in globs:
                globs.append(expanded)
    return globs


# ---------------------------------------------------------------------------
# Globs
# ---------------------------------------------------------------------------

#: Characters a regex would read as syntax and a glob reads as text. ``*`` and
#: ``?`` are handled by the translator; ``[`` is escaped rather than translated
#: into a character class, because the harness documents no bracket syntax and
#: guessing one would make a pattern mean something here that it does not mean
#: where it is actually loaded.
_ESCAPE = set(".^$+(){}[]|\\")


@lru_cache(maxsize=512)
def glob_to_regex(pattern: str) -> re.Pattern[str]:
    """Compile a ``paths:`` glob to an anchored regex over ``/``-joined paths.

    The documented semantics, literally:

    ==============  ===========================================================
    ``**/``         zero or more directories (``**/*.ts`` matches ``a.ts`` and
                    ``src/a.ts``)
    ``**``          anything, separators included (``src/**``)
    ``*``           anything within one segment (``*.md`` is root-level only)
    ``?``           one character within one segment
    ==============  ===========================================================

    Patterns are root-relative and matched whole, so ``src/components/*.tsx``
    matches nothing under ``web/src/components/``. Compiled results are cached:
    matching a large path set re-uses each area's handful of globs once per
    path.
    """
    out: list[str] = []
    i = 0
    while i < len(pattern):
        ch = pattern[i]
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif ch == "*":
            out.append("[^/]*")
            i += 1
        elif ch == "?":
            out.append("[^/]")
            i += 1
        elif ch in _ESCAPE:
            out.append("\\" + ch)
            i += 1
        else:
            out.append(ch)
            i += 1
    return re.compile("".join(out) + r"\Z")


def _normalize(path: str | Path) -> str:
    text = Path(path).as_posix() if isinstance(path, Path) else str(path).replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text.lstrip("/")


def matches(globs: Iterable[str], changed: Iterable[str | Path]) -> bool:
    """True when any glob matches any changed path."""
    paths = [_normalize(p) for p in changed]
    if not paths:
        return False
    for glob in globs:
        rx = glob_to_regex(glob)
        if any(rx.match(p) for p in paths):
            return True
    return False


# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AreaFile:
    """One scoped rules file and the globs its frontmatter declares.

    An area with **no** globs is not a broken area — it is a rules file the
    harness loads unconditionally, exactly like ``core.md``, and is reported
    with an empty ``globs``.
    """

    path: Path
    globs: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Layout:
    """What ``resolve`` found: the state, the core file, the areas, the ordered set.

    ``state`` is one of :data:`STATE_NEW`, :data:`STATE_LEGACY`,
    :data:`STATE_BOTH`, :data:`STATE_NONE`. ``core`` is ``None`` whenever
    ``core.md`` is absent — including in a ``new`` repo whose rules directory
    holds only area files, which is unusual but not an error.

    ``files`` is every rules file, core first then areas in path order: the set
    the budget gate sizes.
    """

    state: str
    core: Path | None
    areas: list[AreaFile] = field(default_factory=list)
    files: list[Path] = field(default_factory=list)



def _read(path: Path) -> str:
    """A rules file's text, or ``""`` when it cannot be read.

    Unreadable reads as unscoped, so the file still appears in ``files`` and is
    still budgeted. Dropping it would leave it in the session's context and
    out of the budget, silently.
    """
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def resolve(project_dir: str | Path) -> Layout:
    """The repo's learnings layout.

    The rules directory counts as present when it holds at least one ``.md``
    file, not merely when it exists: git does not track empty directories, so a
    leftover empty one is local debris, and letting it read as ``new`` would
    silence the migration directive for a repo that has migrated nothing.

    Discovery is recursive because the harness loads ``.claude/rules/``
    subdirectories recursively — a nested area file is in context whether or not
    prawduct expected the nesting, and anything in context must be budgeted and
    reviewed.
    """
    root = Path(project_dir)
    rules_dir = root / RULES_DIR_REL
    core_path = rules_dir / CORE_NAME

    found = sorted(
        (p for p in rules_dir.rglob("*.md") if p.is_file()),
        key=lambda p: p.relative_to(rules_dir).as_posix(),
    )
    new_present = bool(found)
    legacy_present = (root / LEGACY_REL).is_file()

    if new_present and legacy_present:
        state = STATE_BOTH
    elif new_present:
        state = STATE_NEW
    elif legacy_present:
        state = STATE_LEGACY
    else:
        state = STATE_NONE

    core = core_path if core_path in found else None
    areas = [
        AreaFile(path=p, globs=parse_frontmatter(_read(p))[0])
        for p in found
        if p != core_path
    ]
    files = ([core] if core is not None else []) + [a.path for a in areas]
    return Layout(state=state, core=core, areas=areas, files=files)


#: What git's base tree cannot say about the session's start, under
#: ``.prawduct/``; written by ``record_lint.record_session_base``. A file of its own
#: because every file the boundary already rewrites is read whole as one value: a
#: timestamp, a tree id, or the lines of a ``git status``. Its readers are here
#: rather than beside its writer because every Stop needs them, and this module is
#: already loaded there.
SESSION_BASE_BASENAME = ".session-learnings-base.json"
SESSION_BASE_SCHEMA = 3


def path_digest(name: str) -> str:
    """How the session record refers to a file: by the sha256 of its repo-relative
    path, or of its bare name where a budget is declared by name. A repo whose
    ``.gitignore`` does not list the record yet commits it with ``git add -A``, and
    the names of files it chose to ignore must not go with it."""
    return hashlib.sha256(name.encode("utf-8", "surrogateescape")).hexdigest()


def read_session_base(prawduct_dir: Path) -> "dict | None":
    """The boundary's record, or ``None`` when there is none this reader can
    vouch for. One that is unreadable or in an unknown shape is no record: read
    as an empty one, it would claim that every rules file is new."""
    try:
        record = json.loads(
            (prawduct_dir / SESSION_BASE_BASENAME).read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return None
    if not isinstance(record, dict) or record.get("schema") != SESSION_BASE_SCHEMA:
        return None

    def texts(value: object) -> bool:
        return isinstance(value, list) and all(isinstance(item, str) for item in value)

    sizes, units, budgets = (record.get(key) for key in ("sizes", "units", "budgets"))
    if not (
        isinstance(sizes, dict)
        and all(size is None or type(size) is int for size in sizes.values())
        and isinstance(units, dict)
        and all(hashes is None or texts(hashes) for hashes in units.values())
        and texts(record.get("in_base_tree"))
        and (
            budgets is None
            or isinstance(budgets, dict) and all(isinstance(e, dict) for e in budgets.values())
        )
    ):
        return None
    return record


#: The four answers to "what was this rules file when the session began?".
START_TREE = "tree"  # git's base tree holds it
START_RECORD = "record"  # the boundary's record sized it, because the tree does not
START_NEW = "new"  # a usable record and the tree both lack it: created this session
START_UNKNOWN = "unknown"  # neither can say, whatever git tracks now


class SessionStart(NamedTuple):
    state: str
    #: Bytes when the session began; ``None`` when unknown, or when the base tree
    #: holds it and the caller did not ask for that tree.
    size: "int | None"
    #: The rule hashes the record adds to the base tree's; ``None`` when nobody
    #: knows which rules the file held, so none of its rules may be called new.
    units: "tuple[str, ...] | None"


def tree_sizes(project_dir: Path, tree: str, rels: "list[str]") -> "dict[str, int]":
    """The byte size of each of ``rels`` that ``tree`` holds, from one git call
    however many are asked: session start runs this. Raises ``OSError`` when git
    cannot say, since a guess would pass for what the session began with. Read
    NUL-delimited, so a newline in one file's name cannot shift another's answer.
    """
    if not rels:
        return {}
    from . import evidence  # noqa: PLC0415 — lazy; a quiet Stop asks no tree

    rc, out, err = evidence.run_git(
        project_dir, "ls-tree", "-l", "-z", "--full-tree", tree, "--", *rels, strip=False,
    )
    if rc != 0:
        raise OSError(f"git could not read the base tree {tree[:12]}: {err.strip() or 'no answer'}")
    sizes = {}
    for entry in out.split("\0"):
        meta, _, rel = entry.partition("\t")  # `<mode> <type> <id> <size>`, then the name
        if meta.split()[1:2] == ["blob"]:
            sizes[rel] = int(meta.split()[3])
    return sizes


def session_starts(
    project_dir: Path, record: "dict | None", rels: "list[str]", tree: str = ""
) -> "tuple[dict[str, SessionStart], str]":
    """``(starts, git_error)``: what each of ``rels`` was when the session began.
    The ONE place that is worked out, so the Stop trigger, the size check and the
    telemetry cannot disagree. ``tree`` is the base tree, asked with one git call;
    without it, the record alone says which files that tree holds.

    A git failure is not an answer. When the tree cannot be read, ``git_error``
    says why and the files only it could answer for are LEFT OUT of ``starts``:
    those the record says it holds, or every file when there is no record. The
    caller reports those unchecked, and never as unknown.

    What git tracks NOW is never asked. A file staged or committed since is still
    one nobody can vouch for, and calling it new would charge or log its whole
    corpus to a session that edited none of it. Nor is a file called new while the
    legacy corpus has no answer: it may be that corpus, moved.
    """
    held, git_error = {}, ""
    if tree:
        try:
            held = tree_sizes(project_dir, tree, rels)
        except OSError as exc:
            git_error = str(exc)
    unknown = SessionStart(START_UNKNOWN, None, None)
    legacy = path_digest(LEGACY_REL)
    starts = {}
    for rel in rels:
        digest = path_digest(rel)
        if rel in held:
            starts[rel] = SessionStart(START_TREE, held[rel], ())
        elif record is None:
            if not git_error:
                starts[rel] = unknown
        elif digest in record["in_base_tree"]:
            if not git_error:
                starts[rel] = unknown if tree else SessionStart(START_TREE, None, ())
        elif digest in record["sizes"]:
            size, units = record["sizes"][digest], record["units"].get(digest)
            starts[rel] = unknown if size is None else SessionStart(
                START_RECORD, size, None if units is None else tuple(units)
            )
        elif record["sizes"].get(legacy, 0) is None:
            starts[rel] = unknown
        elif not (git_error and legacy in record["in_base_tree"]):
            starts[rel] = SessionStart(START_NEW, 0, ())
    return starts, git_error


def untracked(project_dir: Path, rels: "list[str]") -> "set[str]":
    """The ``rels`` git does not track now, ignored or not, from one git call; none
    when nothing is asked. All of them when git cannot answer, so a caller never
    takes git as holding a copy it did not vouch for. It says nothing about the
    session's start (:func:`session_starts`)."""
    if not rels:
        return set()
    try:
        listed = subprocess.run(  # noqa: S603 — list-form argv, no shell (project preference)
            ["git", "ls-files", "-z", "--", *rels], cwd=str(project_dir),
            capture_output=True, timeout=30, encoding="utf-8", errors="surrogateescape",
        )
    except (OSError, subprocess.SubprocessError):
        return set(rels)
    return set(rels) - (set(listed.stdout.split("\0")) if listed.returncode == 0 else set())


def untracked_rules_owe_check(project_dir: Path, prawduct_dir: Path, files: "list[Path]") -> bool:
    """Whether a rules file git does not track gives Stop a reason to run the size
    check. ``git status`` never lists an ignored file, so nothing else shows that a
    session grew one. It decides whether the check runs, never what it answers.

    By :func:`session_starts`: a file whose start is known owes it at another size;
    one whose start is unknown owes it over its DEFAULT ceiling. Growth cannot be
    ruled out there, and the next boundary would record the grown size as the base,
    so silence would pass it for good. A lower ceiling declared in project-state is
    not seen by this test: that would read the file on every quiet Stop.

    Every Stop asks, so an unchanged corpus costs a read and a stat per file, and
    git is asked, once, only about files that meet the above. When git cannot
    answer, the check runs.
    """
    paths = {path.relative_to(project_dir).as_posix(): path for path in files}
    record = read_session_base(prawduct_dir)
    asked = []
    for rel, start in session_starts(project_dir, record, list(paths))[0].items():
        if start.state == START_TREE:
            continue
        cap_kb = CORE_CAP_KB if paths[rel].name == CORE_NAME else AREA_CAP_KB
        try:
            size = paths[rel].stat().st_size
        except OSError:
            asked.append(rel)
            continue
        if size > cap_kb * 1024 if start.state == START_UNKNOWN else size != start.size:
            asked.append(rel)
    # One git tracks is left to the session's own span, which shows what was written.
    return bool(untracked(project_dir, asked))


def scaffold_core(project_dir: str | Path) -> Path:
    """Create ``.claude/rules/learnings/core.md`` with :data:`CORE_HEADER`.

    Returns the path either way. **Never overwrites**: this is a product's own
    authored corpus from its second session onward, and a scaffold that rewrites
    it on a re-run of onboarding or a repair would delete rules nobody has a copy
    of. Absence is the only trigger.
    """
    path = Path(project_dir) / RULES_DIR_REL / CORE_NAME
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(CORE_HEADER, encoding="utf-8", errors="backslashreplace")
    return path


def rules_dir_is_gitignored(project_dir: str | Path) -> bool:
    """Would a NEW file under the rules directory be ignored by git?

    The one home for this question (two chunks answered it independently, one
    against the directory and one against ``core.md``, and the two disagree
    under check-ignore's index awareness: a directory pathspec is satisfied by
    any tracked file beneath it, so a half-committed corpus read as "tracked").
    Asking about a path that does not exist, with ``--no-index``, asks the
    question every caller means: the briefing wants to know whether the corpus
    will survive a clone, and the migration wants to know whether what it is
    about to write will. Not a git repo, or git missing: False — there is no
    commit for the answer to be about, and the callers say nothing.
    """
    probe = f"{RULES_DIR_REL}/__prawduct_probe__.md"
    try:
        proc = subprocess.run(  # noqa: S603 — list-form argv, no shell (project preference)
            ["git", "check-ignore", "-q", "--no-index", "--", probe],
            encoding="utf-8", errors="surrogateescape",
            cwd=str(project_dir), capture_output=True, timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return proc.returncode == 0


def corpus_texts_at(project_dir: str | Path, tree: str) -> "list[str] | None":
    """The text of every rules file in ``tree``: the WHOLE corpus at a revision.

    The one answer to "what did the corpus already hold at the base?". It is the whole
    corpus and never the same file's base text, because a rule moved verbatim
    between rules files (a compaction's split, or the over-budget remedy's
    "move it to an area file") is an old rule in a new place, not a written
    one. Files deleted since ``tree`` are included for the same reason.
    ``None`` when git cannot list the tree; a file it lists but cannot show is
    skipped, which reads as "held nothing", the conservative answer.
    """
    def _git(*args: str) -> "subprocess.CompletedProcess[str] | None":
        try:
            return subprocess.run(  # noqa: S603 — list-form argv, no shell (project preference)
                ["git", *args], cwd=str(project_dir), capture_output=True, timeout=30,
                encoding="utf-8", errors="surrogateescape",
            )
        except (OSError, subprocess.TimeoutExpired):
            return None

    listed = _git("ls-tree", "-r", "--name-only", tree, "--", f"{RULES_DIR_REL}/")
    if listed is None or listed.returncode != 0:
        return None
    texts = []
    from . import gitstate  # noqa: PLC0415 — lazy; only this tree reader decodes git's names

    for rel in gitstate.git_path_lines(listed.stdout):
        if not rel.endswith(".md"):
            continue
        shown = _git("show", f"{tree}:{rel}")
        if shown is not None and shown.returncode == 0:
            texts.append(shown.stdout)
    return texts


# ---------------------------------------------------------------------------
# Rule units — the addressable thing a telemetry event is about
# ---------------------------------------------------------------------------

#: How many opening words identify a unit in a citation. Eight is long enough
#: that two rules in a 300-rule corpus do not share an opening, and short
#: enough that a reviewer quoting a rule in a finding will reach it without
#: transcribing the whole sentence.
CITATION_WORDS = 8

#: Below this, a "citation" is a WORD, and a word matches by accident. A rules
#: file's section banner (``## Unsorted``) is a unit by the same grammar every
#: rule is — telling one from the other means parsing prose for intent — so the
#: floor is what stops it firing on any finding that happens to use the word,
#: which would report a rule as exercised by a review that never read it.
MIN_CITATION_WORDS = 3

#: Trailing characters a unit may end with that carry no identity: sentence
#: punctuation and the markdown emphasis that closes a heading. Stripped from
#: the END only — the same characters INSIDE a unit are its text.
_TRAILING = ".,;:!?-–—…*_`\"'"


def normalize_unit(text: str) -> str:
    """The comparison form of a rule unit: lowercased, whitespace collapsed,
    trailing punctuation stripped.

    One definition, because two things depend on the answer agreeing: the hash
    a ``learning.written`` event carries, and the substring a ``learning.fired``
    citation is matched by. A normalizer that differed between them would make
    the fired-event's join key point at nothing, and the join is the whole
    reason the events exist (``docs/governance-telemetry.md``).
    """
    return " ".join(text.split()).lower().rstrip(_TRAILING).strip()


def unit_hash(text: str) -> str:
    """The stable id of a rule unit: sha256 of :func:`normalize_unit`, first 16
    hex characters.

    Truncated because this is a join key inside one repo's ledger, not a
    security primitive: 64 bits over a corpus of a few hundred units has no
    reachable collision, and the shorter token keeps a ledger line readable.
    Rewording a rule mints a new id ON PURPOSE — a rule whose text changed is a
    different rule to a reader, so "this rule has never fired" must not be
    answered from the text it used to have.
    """
    return hashlib.sha256(normalize_unit(text).encode("utf-8", "surrogateescape")).hexdigest()[:16]


def unit_citation(text: str, words: int = CITATION_WORDS) -> str:
    """The opening of a unit, normalized — what a finding must contain for the
    citation to count. The WHOLE unit when it is shorter than ``words``.

    Trailing punctuation is stripped from the CUT as well as from the unit: the
    eighth word routinely ends in a comma, and the text a citation is matched
    against has had its own trailing punctuation removed — so a citation landing
    at the end of a finding would miss on a character neither side kept.

    ``""`` — "no citation is possible", which a caller must treat as never
    matching rather than as a substring that matches everything — for an empty
    unit and for one shorter than :data:`MIN_CITATION_WORDS`. Such a unit is
    still a unit with a hash: it can be WRITTEN, it just cannot be cited, which
    is the honest answer for a heading too short to quote.
    """
    normalized = normalize_unit(text)
    cut = " ".join(normalized.split()[:words]).rstrip(_TRAILING)
    return cut if len(cut.split()) >= MIN_CITATION_WORDS else ""


def rule_units(text: str) -> list[str]:
    """The addressable rules in a rules file, in document order.

    A unit is a ``##``/``###`` heading below the file's title, or a top-level
    ``- `` bullet. Excluded, each for its own reason:

    * **The ``#`` title.** A file's ``#`` heading names the file, not a rule.
      Exclusion is by LEVEL, not by position: a rules file with no title is
      still all rules, so "the first heading" would silently eat one.
    * **The scaffold's header** (:data:`CORE_HEADER`'s instruction and format
      paragraphs) — plain paragraphs, so they are excluded by the grammar rather
      than by a name check; a header that grew a heading would need this
      docstring re-read, not a regex tightened.
    * **Fenced code.** A ``#`` comment or a ``- `` list item inside a fence is
      an illustration, and counting it would mint a unit that no reviewer can
      cite and that shows up forever in "rules that never fired".
    * **Indented bullets**, which continue the unit above them rather than
      starting one.

    A section BANNER (``## Unsorted``) is a heading and therefore reads as a
    unit. That is deliberate: telling a banner from a rule means parsing prose
    for intent, which ``docs/norms.md`` § Deliberate Non-Design forbids, and the
    cost is one row in a report a person reads.

    Frontmatter is skipped, so an area file's ``paths:`` block cannot contribute
    a unit; the ``---`` fence lines cannot either.
    """
    return [unit for _line, unit, _raw in _unit_lines(text)]


def _unit_lines(text: str) -> "list[tuple[int, str, str]]":
    """``(line_number, unit, raw_line)`` for every rule unit, 1-based lines.

    The one walk behind :func:`rule_units` and :func:`shape_violations`, so the
    two can never disagree about which lines are rules.
    """
    return [(n, unit, raw) for n, unit, raw, _kind in _classified_lines(text) if unit]


def _classified_lines(text: str) -> "list[tuple[int, str, str, str]]":
    """Every line after the frontmatter, as ``(line, unit, raw, kind)``.

    ``kind`` is ``unit`` (``unit`` holds its text), ``blank``, ``title`` (a
    ``#`` heading), or ``other``: fenced code, fence markers, indented bullets
    and prose paragraphs. ``other`` is exactly what a body is made of.
    """
    lines = text.splitlines()
    start = 0
    if lines and lines[0].strip() == "---":
        close = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
        if close is not None:
            start = close + 1
    out: list[tuple[int, str, str, str]] = []
    fence: str | None = None
    for index in range(start, len(lines)):
        line = lines[index]
        number = index + 1
        stripped = line.strip()
        # Fences: ``` or ~~~, closed by the same marker (a longer run closes a
        # shorter opener, per CommonMark; the extra length is ignored here
        # because nothing in a rules corpus nests fences).
        if fence is not None:
            if stripped.startswith(fence):
                fence = None
            out.append((number, "", line, "other"))
            continue
        if stripped.startswith("```") or stripped.startswith("~~~"):
            fence = stripped[:3]
            out.append((number, "", line, "other"))
            continue
        if line.startswith("## ") or line.startswith("### "):
            unit = line.lstrip("#").strip()
            out.append((number, unit, line, "unit" if unit else "other"))
        elif line.startswith("- "):
            unit = line[2:].strip()
            out.append((number, unit, line, "unit" if unit else "other"))
        elif not stripped:
            out.append((number, "", line, "blank"))
        elif line.startswith("# "):
            out.append((number, "", line, "title"))
        else:
            out.append((number, "", line, "other"))
    return out


@dataclass(frozen=True)
class ShapeViolation:
    """One line of a rules file that is not a one-line rule.

    ``kind`` is ``too-long`` (a rule over :data:`RULE_LINE_MAX`) or ``body`` (a
    line that is not a rule, below the first rule).
    """

    line: int
    kind: str


def shape_violations(text: str) -> "list[ShapeViolation]":
    """Every line in a rules file that breaks the one-line-rule format.

    **A body** is any non-blank line after the file's first rule that is not
    itself a rule or a ``#`` title: a prose paragraph, an indented bullet, fenced
    code. What sits BEFORE the first rule is the file's header (the scaffold's
    instruction paragraph, an area file's one-line scope note). It is not
    flagged, and it still counts toward the file's byte budget, so it cannot
    grow for free.

    **A too-long rule** is a rule line over :data:`RULE_LINE_MAX` characters. A
    ``##`` section banner is measured the same way as a rule, because this
    grammar cannot tell a banner from a rule without parsing prose for intent,
    and a 250-character banner is no hardship.

    ``learnings-compact`` holds what it writes to this; nothing blocks on it.
    """
    out: list[ShapeViolation] = []
    seen_unit = False
    for number, _unit, raw, kind in _classified_lines(text):
        if kind == "unit":
            seen_unit = True
            if len(raw.rstrip()) > RULE_LINE_MAX:
                out.append(ShapeViolation(number, "too-long"))
        elif kind == "other" and seen_unit:
            out.append(ShapeViolation(number, "body"))
    return out



@dataclass(frozen=True)
class RuleBlock:
    """One rule unit with the body lines under it, as ``learnings-compact``
    reads a rules file. ``raw`` is the unit's own line; ``body`` the lines
    after it, up to the next unit, blank lines at either edge dropped."""

    line: int
    unit: str
    raw: str
    body: str


def rule_blocks(text: str) -> "tuple[str, str, list[RuleBlock]]":
    """``(frontmatter, preamble, blocks)`` for one rules file.

    ``frontmatter`` is the verbatim ``---`` block (with its fences, ``""`` when
    absent), so a rewrite reproduces an area file's scoping byte for byte.
    ``preamble`` is everything between it and the first rule. Built on the
    same walk as :func:`rule_units`, so compaction and telemetry can never
    disagree about which lines are rules.
    """
    lines = text.splitlines()
    frontmatter = ""
    if lines and lines[0].strip() == "---":
        close = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
        if close is not None:
            frontmatter = "\n".join(lines[: close + 1]) + "\n"
    classified = _classified_lines(text)
    preamble: list[str] = []
    blocks: list[list] = []
    for number, unit, raw, kind in classified:
        if kind == "unit":
            blocks.append([number, unit, raw, []])
        elif blocks:
            blocks[-1][3].append(raw)
        else:
            preamble.append(raw)
    out = []
    for number, unit, raw, body in blocks:
        while body and not body[-1].strip():
            body.pop()
        while body and not body[0].strip():
            body.pop(0)
        out.append(RuleBlock(number, unit, raw, "\n".join(body)))
    return frontmatter, "\n".join(preamble).strip("\n"), out
