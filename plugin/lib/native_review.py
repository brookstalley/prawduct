"""The paired native review's record (#1130).

On a development build, ``critic-begin`` pairs every ``cumulative``,
``chunk`` and ``verify-resolutions`` review with the host's native
``/code-review`` over the same interval (the pairing decision, the range
and the manifest block are ``critic_consolidate.native_review_pairing``,
``native_review_range`` and ``native_review_block``). This module is what
happens to the native run after that:

- **At dispatch** :func:`write_dispatch` writes a sidecar beside the text the
  wrapper will write. The manifest cannot carry the run's record: consolidation
  deletes it on success, and the native run may finish after that.
- **When the wrapper finishes** it writes the review's text in its own
  worktree (:func:`own_text_path`) and runs ``native-review record <review
  id>`` from the session's checkout: :func:`record` copies the text into the
  session's :data:`DIRNAME`, reads the sidecar and appends ONE ``native.review``
  ledger event — counts, the range, the clocked duration, the file and line of
  each finding, never the finding text (the text stays in the per-clone,
  gitignored file).
- **Then it rates its findings** (#1355 decision 2): :func:`brief` prints
  each native finding beside the Critic's items and the rule they are rated
  by; the wrapper writes the rated list in its own tree, and :func:`submit`
  checks it (:func:`check_rated_list`), copies it into the round as the
  ``native`` partial and consolidates. A round whose Critic reviewers are in
  waits for that list (:func:`native_wait`), up to
  :data:`NATIVE_WAIT_SECONDS`, so whichever lands last consolidates it.
- **When the round consolidates** the rated list merges into the fact and the
  fact's ``native`` block (:func:`native_block`) says what became of it. The
  builder's ``NEXT-ACTION`` names it (:func:`rated_clause`). An item rated
  BLOCKING is a BLOCKING finding of the round, gated and resolved like the
  Critic's (owner, 2026-12-23, after the calibration); an inner round says
  nothing more of the list, so it does not manufacture rounds over items
  rated lower, and a boundary round points to the whole rated list (owner,
  2026-12-23). A round consolidated without a rating
  falls back to :func:`next_action_clause`'s sidecar reading: at the boundary,
  that a second list exists and how to read it; on an inner round, nothing.

- **Where it runs** (#1177): the host review checks out what it reads, and
  forked in the session's checkout it detached the session's HEAD. So the
  wrapper is dispatched in a worktree of its own, and runs
  ``native-review prepare`` first: :func:`prepare` refuses in the session's
  checkout and otherwise detaches the wrapper's OWN tree at the reviewed head,
  where the review then reads the reviewed code. :func:`record` deletes the
  text it copied out of that tree, returns the tree to the commit it started
  on — so the harness, which removes an agent's worktree only when it is
  unchanged as the agent ends, can clean it up — and reports, through
  ``head_guard``, a session HEAD that left its branch anyway. A review tree
  still on disk once the text has landed is named in ``NEXT-ACTION``
  (:func:`leftover_tree`), with a removal command guarded to fire only on a
  tree still as it was made (:func:`cleanup_command`).

The native review returns prose. At ``high`` its findings arrive as a JSON array
(``file``, ``line``, ``summary``, ``failure_scenario``); an empty run prints
``(none)``. :func:`parse_findings` reads those two shapes and says ``None`` —
not countable — for anything else, rather than guessing a number.
"""

from __future__ import annotations

import json
import re
import shlex
from datetime import datetime, timezone
from pathlib import Path

from . import clock
from .core import atomic_write_text

#: The per-clone, gitignored home of every native text and sidecar, under
#: ``.prawduct/``. A session path (``core.GITIGNORE_ENTRIES``): the wrapper
#: writes here while the Critic's reviewers still run, and consolidation exempts
#: session paths from its changed-tree refusal by path.
DIRNAME = ".native-reviews"

#: How the builder reads a native review's text. Named once, here, because the
#: ``NEXT-ACTION`` clause and the command's own usage line both say it.
SHOW_COMMAND = "prawduct-hook native-review show"

#: A review id this module will turn into a path: the minted shape's alphabet,
#: with no separator or dot that could leave :data:`DIRNAME`.
_SAFE_ID = re.compile(r"rev-[A-Za-z0-9-]+")

_NONE_LINE = re.compile(r"^\s*\(none\)\s*$", re.MULTILINE)


def reviews_dir(prawduct_dir: Path) -> Path:
    return Path(prawduct_dir) / DIRNAME


def is_safe_id(review_id) -> bool:
    return isinstance(review_id, str) and bool(_SAFE_ID.fullmatch(review_id))


def text_path(prawduct_dir: Path, review_id: str) -> Path:
    return reviews_dir(prawduct_dir) / f"{review_id}.md"


def sidecar_path(prawduct_dir: Path, review_id: str) -> Path:
    return reviews_dir(prawduct_dir) / f"{review_id}.json"


def own_text_path(review_tree: Path, review_id: str) -> Path:
    """Where the wrapper writes the review's text: in its OWN worktree, the one
    place an isolated agent's Write tool may write. The harness refuses a Write
    to the session's checkout from there ("This agent is isolated in the
    worktree ...", the first live run, 2026-11-15), so :func:`record`, run from
    the session's checkout, copies the text across: a read crosses worktrees."""
    return Path(review_tree) / ".prawduct" / DIRNAME / f"{review_id}.md"


def own_partial_path(review_tree: Path, review_id: str) -> Path:
    """Where the wrapper writes its rated list: beside its text, in its own
    worktree, for the reason :func:`own_text_path` gives. :func:`submit`, run
    from the session's checkout, copies it across."""
    return Path(review_tree) / ".prawduct" / DIRNAME / f"{review_id}.partial.json"


def write_dispatch(prawduct_dir: Path, manifest: dict, session_model: "str | None") -> Path:
    """Write the sidecar for a manifest that pairs a native review: everything
    :func:`record` needs once the manifest is gone. The model recorded is the
    one the wrapper runs on — the block's, else the session's it inherits."""
    block = manifest["native_review"]
    sidecar = {
        "review_id": manifest["id"],
        "mode": block.get("mode", "cumulative"),
        "stage": manifest.get("stage"),
        "synthetic_range": bool(block.get("synthetic_range")),
        "level": block["level"],
        "args": block["args"],
        "model": block.get("model") or session_model,
        "dispatched_at": block["dispatched_at"],
        "scope": manifest.get("scope"),
        "base_tree": manifest.get("base_tree"),
        "head_tree": manifest.get("head_tree"),
        "base_commit": manifest.get("base_commit"),
        "head_commit": manifest.get("head_commit"),
        # The session's checkout and the branch it was on at dispatch: where
        # `prepare` must never run, and the branch `head_guard` checks HEAD is
        # still on (#1177).
        "worktree": manifest.get("worktree"),
        "session_branch": manifest.get("branch"),
    }
    path = sidecar_path(prawduct_dir, manifest["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    # The directory ignores itself: a repo whose `.gitignore` has not yet been
    # reconciled to the session-path contract would otherwise show every native
    # review as untracked, for the next `git add -A` to commit.
    ignore = path.parent / ".gitignore"
    if not ignore.is_file():
        atomic_write_text(ignore, "*\n")
    atomic_write_text(path, json.dumps(sidecar, indent=2))
    return path


def _json_arrays(text: str):
    """Every JSON array that parses starting at a ``[`` in ``text``, in order."""
    decoder = json.JSONDecoder()
    for match in re.finditer(r"\[", text):
        try:
            value, _end = decoder.raw_decode(text, match.start())
        except ValueError:
            continue
        if isinstance(value, list):
            yield value


def findings_detail(text: str) -> "list[dict] | None":
    """The findings a native review's text holds, with their words — ``file``,
    ``line``, ``summary``, ``failure_scenario`` — or ``None`` when the text says
    nothing countable. For the comparison's blind sheet, which reads the
    per-clone text; nothing durable stores these words.

    A JSON array of objects wins — the ``high`` recipe's output. With no such
    array, a ``(none)`` line in the review's own body is an empty run. The host
    opens EVERY result with a ``(none)`` line of its own, whatever the review
    found, so a leading one is its header, not the review's answer, and does
    not count. Anything else is not counted: a guessed zero would read as a
    clean review."""
    def _str(value):
        return value if isinstance(value, str) else None

    for candidate in _json_arrays(text):
        if candidate and all(isinstance(item, dict) for item in candidate):
            return [
                {
                    "file": _str(item.get("file")),
                    "line": item["line"] if isinstance(item.get("line"), int)
                    and not isinstance(item.get("line"), bool) else None,
                    "summary": _str(item.get("summary")),
                    "failure_scenario": _str(item.get("failure_scenario")),
                }
                for item in candidate
            ]
    if _NONE_LINE.search(_without_host_header(text)):
        return []
    return None


def _without_host_header(text: str) -> str:
    """``text`` minus the host's result header: a ``Result:`` line, which the
    wrapper is told to drop and may keep, and the ``(none)`` the host prints
    under it or beside it, blank lines between them allowed. The header's answer
    must not depend on its layout. A text that is only the header keeps one
    ``(none)``: there is no review body to hold any other answer."""
    lines = [line.strip() for line in text.strip().splitlines()]
    saw_none = False
    if lines and lines[0].startswith("Result:"):
        saw_none = lines[0][len("Result:"):].strip() == "(none)"
        lines = lines[1:]
    while lines and not lines[0]:
        lines = lines[1:]
    if not saw_none and lines and lines[0] == "(none)":
        saw_none = True
        lines = lines[1:]
    if not any(lines):
        return "(none)" if saw_none else ""
    return "\n".join(lines)


def _read_text(path: Path) -> str:
    """A native text as written by a model: read leniently, because one bad byte
    must not make every retry of ``record`` or ``critic-consolidate`` fail."""
    return path.read_text(encoding="utf-8", errors="replace")


def parse_findings(text: str) -> "list[dict] | None":
    """:func:`findings_detail` without the words — ``{file, line}`` per finding,
    the most the ledger may carry."""
    detail = findings_detail(text)
    if detail is None:
        return None
    return [{"file": f["file"], "line": f["line"]} for f in detail]


def _read_sidecar(prawduct_dir: Path, review_id: str) -> "tuple[dict | None, str]":
    path = sidecar_path(prawduct_dir, review_id)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, f"no paired native review was dispatched as {review_id} ({path} is absent)"
    except (OSError, ValueError) as exc:
        return None, f"{path} is unreadable ({exc.__class__.__name__})"
    if not isinstance(data, dict) or data.get("review_id") != review_id:
        return None, f"{path} does not describe {review_id}"
    return data, ""


def _update_sidecar(prawduct_dir: Path, review_id: str, fields: dict) -> "str | None":
    """Merge ``fields`` into the sidecar; ``None`` on success, else why not."""
    sidecar, reason = _read_sidecar(prawduct_dir, review_id)
    if sidecar is None:
        return reason
    sidecar.update(fields)
    try:
        atomic_write_text(sidecar_path(prawduct_dir, review_id), json.dumps(sidecar, indent=2))
    except OSError as exc:
        return f"the sidecar could not be rewritten ({exc.__class__.__name__}: {exc})"
    return None


def _hook_command() -> str:
    """The hook binary that wrote the sidecar, never whatever ``prawduct-hook``
    PATH finds: the sidecar's writer and readers must be one build (a framework
    checkout and its installed plugin differ)."""
    from . import core  # noqa: PLC0415 — lazy, matching the lib's other imports

    return f'python3 "{core.FRAMEWORK_DIR / "bin" / "prawduct-hook"}"'


def prepare_command(review_id: str, project: str) -> str:
    """What the wrapper runs first, from its own worktree (its default
    directory): :func:`prepare`, naming the session's checkout."""
    return f'{_hook_command()} native-review prepare {review_id} "{project}"'


def record_command(review_id: str, project: "str | None" = None) -> str:
    """What the wrapper runs once the text is written. Given ``project`` it changes directory into
    the session's checkout first: the wrapper's own tree is disposable, the
    hook's ephemeral-worktree guard refuses a state write from it, and the
    sidecar is not there. It needs no ``--text-file``: the sidecar names the
    wrapper's tree, where record reads the text (:func:`own_text_path`)."""
    command = f"{_hook_command()} native-review record {review_id}"
    return f'cd "{project}" && {command}' if project else command


def brief_command(review_id: str, project: str) -> str:
    """What the wrapper runs once its text is recorded: :func:`brief`, from the
    session's checkout, where the Critic's partials are."""
    return f'cd "{project}" && {_hook_command()} native-review brief {review_id}'


def submit_command(review_id: str, project: str) -> str:
    """What the wrapper runs last: :func:`submit`, from the session's checkout,
    which copies its rated list across from its own worktree."""
    return f'cd "{project}" && {_hook_command()} native-review submit {review_id}'


#: How long one :func:`brief` call waits for the Critic's partials, and how
#: often it looks. Short enough to fit a tool call's default limit; a longer
#: wait is the wrapper calling again on :data:`BRIEF_EXIT_WAITING`.
BRIEF_WAIT_SECONDS = 90
BRIEF_POLL_SECONDS = 5

#: The Critic's partials are not all in yet: run the brief again.
BRIEF_EXIT_WAITING = 75
#: The round this native run belonged to is gone (consolidated without it, or
#: abandoned): there is nothing to rate, and the wrapper stops.
BRIEF_EXIT_CLOSED = 3
#: ``submit``'s exit when the list landed in the round and the round itself
#: refused to consolidate (a tree changed since dispatch, a bad Critic partial).
SUBMIT_EXIT_ROUND_REFUSED = 4


def _pending_manifest(prawduct_dir: Path, review_id: str) -> "dict | None":
    """The pending review's manifest when it is ``review_id``'s, else ``None``."""
    from . import critic_consolidate as cc  # noqa: PLC0415 — lazy, matching the lib's other imports

    try:
        manifest = json.loads(cc.manifest_path(prawduct_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(manifest, dict) or manifest.get("id") != review_id:
        return None
    return manifest


def _critic_partials(prawduct_dir: Path, manifest: dict) -> "tuple[list[dict], list[str]]":
    """The roster's partials consolidation would take, and the roles not in
    yet. "In" is consolidation's own judgement of one partial
    (``critic_consolidate._load_partial``), so the wrapper never rates against
    a draft its reviewer is about to rewrite: one still being written, or one
    that fails validation and goes back to its reviewer, is "not in"."""
    from . import critic_consolidate as cc  # noqa: PLC0415 — lazy, matching the lib's other imports

    partials, missing = [], []
    for role in manifest.get("roster") or []:
        data, _why = cc._load_partial(prawduct_dir, manifest, role, cc.partial_path(prawduct_dir, role, manifest["id"]))
        if data is None:
            missing.append(role)
        else:
            partials.append(data)
    return partials, missing


_CLOSED = (
    "the review {review_id} paired with is no longer pending — it consolidated without the "
    "native list, or was abandoned — so there is nothing to rate: stop."
)


def _reviewers_still_coming(prawduct_dir: Path) -> bool:
    """Whether the Critic's missing partials can still arrive: the review is
    live (``critic_marker``: the marker is there and within its age limit).
    Asked only while a partial is missing. A round whose reviewers have all
    reported consolidates whatever its marker's age, so the marker never
    closes it; a round still missing one, whose marker is gone (``critic-end``,
    ``critic-discard``) or expired, has no reviewer left to report, and a
    wrapper polling it would poll forever."""
    from . import critic_marker  # noqa: PLC0415 — lazy, matching the lib's other imports

    return critic_marker.review_active(prawduct_dir)[0]


def _native_rule(mode: "str | None") -> str:
    from . import critic_consolidate as cc  # noqa: PLC0415 — lazy, matching the lib's other imports

    is_verify = mode == cc.MODE_TOKEN_TO_VERBOSE["verify-resolutions"]
    blocking = cc.VERIFY_BLOCKING_SET if is_verify else cc.INNER_BLOCKING_SET
    return (
        "Rate each native finding against the code as reviewed. It is BLOCKING when it names a "
        "concrete failure this change ships — a wrong result, a crash, lost or corrupted data, a "
        "broken contract — that the reviewed code actually produces on an input you can name, or "
        f"when it is one of this set: {blocking}. Anything else — "
        "style, a hypothetical with no failing input, a risk the code already guards, a matter of "
        "taste — is an observation. Rate what the code does, not how the finding is worded."
    )


def _reading_line(sidecar: dict) -> str:
    """How to read the code as reviewed. By the time the wrapper rates,
    :func:`record` has returned its tree to where it started, and the session's
    checkout may have moved on; the reviewed range's commits are pinned
    (:func:`pin_trees`), so git still reads them, an inner review's
    working-tree commit included."""
    tokens = str(sidecar.get("args") or "").split()
    span = tokens[1] if len(tokens) > 1 and "..." in tokens[1] else None
    if span is None:
        return ("Read the code as reviewed, which is neither your worktree nor the session's "
                "checkout: neither holds the reviewed tree any more.")
    base, head = span.split("...", 1)
    return (
        "Read the code as reviewed, which is neither your worktree nor the session's checkout: "
        f"`git show {head}:<path>` for a file, and `git diff {base} {head}` for the change."
    )


def _render_brief(review_id: str, manifest: dict, detail: "list[dict] | None",
                  partials: "list[dict]", project: str, sidecar: "dict | None" = None) -> str:
    from . import critic_consolidate as cc  # noqa: PLC0415 — lazy, matching the lib's other imports

    lines = [f"Rate the native review paired with Critic review `{review_id}`.", "",
             _native_rule(manifest.get("mode")),
             _reading_line(sidecar or {}), ""]
    if detail:
        lines.append("The native review's findings:")
        for n, f in enumerate(detail, start=1):
            where = f"{f.get('file') or '?'}" + (f":{f['line']}" if f.get("line") is not None else "")
            lines.append(f"- native #{n} ({where}): {f.get('summary') or '(no summary)'}")
            if f.get("failure_scenario"):
                lines.append(f"  failure scenario: {f['failure_scenario']}")
    else:
        lines.append(
            "The native review's text holds no countable findings: write the partial with empty "
            "`findings` and `observations`, and a `summary` that says so."
        )
    lines += ["", "The Critic's items, by the reference `duplicate_of` takes:"]
    refs = cc.critic_item_refs(partials)
    if refs:
        for ref, item in refs.items():
            rating = item.get("severity") or "observation"
            files = f" ({', '.join(item['files'])})" if item.get("files") else ""
            lines.append(f"- `{ref}` [{item.get('goal')}] {rating}: {item.get('name')}{files}")
    else:
        lines.append("- (none)")
    example = {
        "role": cc.NATIVE_ROLE, "dispatch_id": review_id,
        "commit_reviewed": manifest.get("commit_reviewed"), "goals": list(cc.NATIVE_GOALS),
        "summary": "<one line>",
        "findings": [{"native_index": 1, "name": "<title>", "goal": cc.NATIVE_GOALS[0],
                      "severity": "blocking", "recommendation": "<the failure it ships, and the fix>",
                      "files": ["<path>"], "duplicate_of": "<optional: a reference above>"}],
        "observations": [{"native_index": 2, "name": "<title>", "goal": cc.NATIVE_GOALS[1],
                          "recommendation": "<why it is not BLOCKING>", "files": ["<path>"]}],
    }
    lines += [
        "",
        "Answer every native finding exactly once: a `findings` entry when it is BLOCKING, an "
        "`observations` entry otherwise, each with its `native_index`. When it is the same defect "
        "as a Critic item, add `duplicate_of` with that item's reference and still rate it yourself. "
        f"`goal` is one of {list(cc.NATIVE_GOALS)}. The shape:",
        "",
        "```json",
        json.dumps(example, indent=2),
        "```",
        "",
        f"Write it with the Write tool at `{own_partial_path(Path(), review_id).as_posix()}` "
        "under your OWN worktree's root, never in the session's "
        f"checkout, then run `{submit_command(review_id, project)}`. If it exits 1, fix the file "
        "as its message says and run it again; on any other non-zero exit, stop.",
    ]
    return "\n".join(lines)


def brief(prawduct_dir: Path, review_id: str, *, wait_seconds: float = BRIEF_WAIT_SECONDS,
          sleep=None) -> "tuple[int, str]":
    """What the wrapper rates from: its findings numbered, the Critic's items
    by reference (``critic_consolidate.critic_item_refs``), the rating rule and
    the partial's shape. ``(0, brief)``; ``(BRIEF_EXIT_WAITING, why)`` when the
    Critic's partials are not all in after ``wait_seconds``;
    ``(BRIEF_EXIT_CLOSED, why)`` when the round is gone; ``(1, reason)`` when
    the text has not been recorded or the id is not a paired review.

    Waits by polling a bounded number of times, never by reading a clock, so a
    test that passes ``wait_seconds=0`` reads no time at all."""
    if not is_safe_id(review_id):
        return 1, f"not a review id: {review_id!r}"
    sidecar, reason = _read_sidecar(prawduct_dir, review_id)
    if sidecar is None:
        return 1, reason
    try:
        text = _read_text(text_path(prawduct_dir, review_id))
    except OSError:
        text = ""
    if not text.strip():
        return 1, f"the native review's text is not recorded yet: run `native-review record {review_id}` first"
    manifest = _pending_manifest(prawduct_dir, review_id)
    if manifest is None:
        return BRIEF_EXIT_CLOSED, _CLOSED.format(review_id=review_id)
    if sleep is None:
        import time  # noqa: PLC0415 — only a real wait pays for it

        sleep = time.sleep
    import math  # noqa: PLC0415 — lazy, matching the lib's other imports

    finite = isinstance(wait_seconds, (int, float)) and math.isfinite(wait_seconds)
    polls = int(max(wait_seconds, 0) // BRIEF_POLL_SECONDS) if finite else 0
    partials, missing = _critic_partials(prawduct_dir, manifest)
    for _ in range(polls):
        if not missing or not _reviewers_still_coming(prawduct_dir):
            break
        sleep(BRIEF_POLL_SECONDS)
        if _pending_manifest(prawduct_dir, review_id) is None:
            return BRIEF_EXIT_CLOSED, _CLOSED.format(review_id=review_id)
        partials, missing = _critic_partials(prawduct_dir, manifest)
    if missing and not _reviewers_still_coming(prawduct_dir):
        return BRIEF_EXIT_CLOSED, _CLOSED.format(review_id=review_id)
    if missing:
        return BRIEF_EXIT_WAITING, (
            f"the Critic's {', '.join(missing)} partial(s) are not in yet: run "
            f"`native-review brief {review_id}` again"
        )
    project = str(sidecar.get("worktree") or Path(prawduct_dir).parent)
    return 0, _render_brief(review_id, manifest, findings_detail(text), partials, project, sidecar)


def check_rated_list(prawduct_dir: Path, manifest: dict, data, partials: "list[dict]") -> "tuple[bool, str]":
    """Whether ``data`` is a rated list this round can take: a valid ``native``
    partial (``critic_consolidate.validate_native_partial``) answering every
    finding of the recorded text once, naming only items of the Critic
    ``partials`` as they were written, for this review and the commit it read.
    ``submit`` asks before it writes the list into the round, and consolidation
    asks again before it merges it, so a list put there by hand meets the same
    bar."""
    from . import critic_consolidate as cc  # noqa: PLC0415 — lazy, matching the lib's other imports

    review_id = manifest["id"]
    try:
        detail = findings_detail(_read_text(text_path(prawduct_dir, review_id)))
    except OSError:
        return False, f"the native review's text is not recorded yet: run `native-review record {review_id}` first"
    ok, why = cc.validate_native_partial(data, len(detail or []), cc.critic_item_refs(partials))
    if not ok:
        return False, why
    if data["dispatch_id"].strip() != review_id:
        return False, f"'dispatch_id' {data['dispatch_id']!r} is not this review ({review_id})"
    if data["commit_reviewed"] != manifest.get("commit_reviewed"):
        return False, (
            f"'commit_reviewed' {data['commit_reviewed']!r} is not the commit this review "
            f"read ({manifest.get('commit_reviewed')})"
        )
    return True, ""


def submit(project_dir: Path, prawduct_dir: Path, review_id: str,
           partial_file: "Path | None" = None) -> "tuple[int, str]":
    """Copy the wrapper's rated list into the session as the ``native``
    partial, once it validates (:func:`check_rated_list`), then consolidate
    the round, which may have been waiting for it alone. ``(0, message)``: the
    list is in and consolidation ran (or no-op'd while a Critic reviewer is
    still out); ``(1, reason)`` with nothing written, the file left where the
    wrapper can fix it; ``(SUBMIT_EXIT_ROUND_REFUSED, why)`` when the list is in
    but the round refused to consolidate, which is the round's to resolve,
    not the list's; ``(BRIEF_EXIT_CLOSED, why)`` when the round is gone.

    Read from ``partial_file`` (absolute) when given, else from the wrapper's
    own tree, which the sidecar names (:func:`own_partial_path`); the copy in
    that tree is then deleted, so the harness can clean the tree up."""
    from . import critic_consolidate as cc  # noqa: PLC0415 — lazy, matching the lib's other imports

    if not is_safe_id(review_id):
        return 1, f"not a review id: {review_id!r}"
    sidecar, reason = _read_sidecar(prawduct_dir, review_id)
    if sidecar is None:
        return 1, reason
    manifest = _pending_manifest(prawduct_dir, review_id)
    if manifest is None:
        return BRIEF_EXIT_CLOSED, _CLOSED.format(review_id=review_id)
    if partial_file is not None:
        if not Path(partial_file).is_absolute():
            return 1, f"--partial-file must be an absolute path, not {str(partial_file)!r}"
        source = Path(partial_file)
    else:
        kept = sidecar.get("review_tree")
        tree = kept.get("path") if isinstance(kept, dict) else None
        if not isinstance(tree, str):
            return 1, (
                "the sidecar names no review tree to read the rated list from: pass "
                "`--partial-file <absolute path>`"
            )
        source = own_partial_path(Path(tree), review_id)
    try:
        data = json.loads(source.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return 1, f"no rated list at {source}: write it there first"
    except (OSError, ValueError) as exc:
        return 1, f"{source} does not parse ({exc})"
    partials, missing = _critic_partials(prawduct_dir, manifest)
    if missing:
        return 1, (
            f"the Critic's {', '.join(missing)} partial(s) are not in, so references cannot be "
            f"checked yet: run `native-review brief {review_id}` until it prints the brief"
        )
    ok, why = check_rated_list(prawduct_dir, manifest, data, partials)
    if not ok:
        return 1, why if why.startswith("the native review's text") else f"{source}: {why}"
    data = cc.pin_native_references(data, partials)
    target = cc.partial_path(prawduct_dir, cc.NATIVE_ROLE, review_id)
    try:
        atomic_write_text(target, json.dumps(data, indent=2))
    except OSError as exc:
        return 1, f"the rated list could not be written to {target} ({exc.__class__.__name__}: {exc})"
    if partial_file is None:
        _moved_out_of_review_tree(source, sidecar, project_dir)
    findings, observations = data.get("findings") or [], data.get("observations") or []
    duplicates = sum(1 for item in (*findings, *observations) if item.get("duplicate_of"))
    submitted = (
        f"native rating for {review_id} submitted: {len(findings)} blocking, {len(observations)} "
        f"observation(s), {duplicates} duplicate(s) of a Critic item"
    )
    # The round may have been waiting on this list alone: consolidate, which
    # no-ops while a Critic reviewer is still out and merges once otherwise.
    # The list is in the round either way, so a refusal is the round's, never
    # the list's: its own exit, so the wrapper does not "correct" a file that is
    # valid and gone. The session's `critic-consolidate` meets the same refusal
    # and its remedy, and merges the list once it is resolved.
    if cc.consolidate(project_dir, trigger="native") != 0:
        return SUBMIT_EXIT_ROUND_REFUSED, (
            f"{submitted}; the list is in the round, but the round could not consolidate (its reason "
            "is above): stop. The session's `critic-consolidate` reports the same refusal and "
            "merges the list once it is resolved."
        )
    return 0, f"{submitted}; consolidation ran (its result is above)"


#: How long a round waits for the paired native review's rated list once every
#: Critic reviewer has reported (owner, 2026-12-23: consolidation waits, with a
#: limit). Measured on 721 paired reviews: the native text lands after the
#: Critic consolidated by a median 34 s at the boundary and 81 s on inner rounds,
#: and later than 300 s in 2-3% of them.
NATIVE_WAIT_SECONDS = 300

#: What became of a round's native list, on the fact's ``native`` block:
#: rated (its partial merged), unrated (its text landed, no rating merged),
#: unread (no text when the round closed), refused (``prepare`` refused, so no
#: review ran). How the round came to close is ``closed_by``.
NATIVE_STATES = ("rated", "unrated", "unread", "refused")

#: How a paired round closed, on the fact's ``native`` block beside ``state``:
#: ``list`` (its rated list merged), ``list-refused`` (a list was there and
#: did not check; ``unrated_reason`` says why), ``no-run`` (no native run was
#: on its way: never started, or refused), ``timed-out`` (it waited the whole
#: limit), ``closed-early`` (closed without waiting: ``--without-native`` or
#: the Stop backstop), ``no-wait`` (the wait could not be held: an unwritable
#: sidecar). The trial's checkpoint reads this to judge the limit, so a round
#: closed by hand never counts as one that ran out of time.
NATIVE_CLOSED_BY = ("list", "list-refused", "no-run", "timed-out", "closed-early", "no-wait")


def native_phase(prawduct_dir: Path, review_id: str, sidecar: "dict | None" = None) -> str:
    """Where a paired round's native run is, from its sidecar and files — the
    one reading every surface asks: ``refused`` (``prepare`` refused),
    ``not-started`` (no sidecar, or ``prepare`` never ran), ``running``
    (prepared, no text yet), ``landed`` (text, no rated list), ``submitted``
    (a rated list is in the round, valid or not)."""
    from . import critic_consolidate as cc  # noqa: PLC0415 — lazy, matching the lib's other imports

    if sidecar is None:
        sidecar, _reason = _read_sidecar(prawduct_dir, review_id)
    if sidecar is not None and sidecar.get("prepare_refused"):
        return "refused"
    if cc.partial_path(prawduct_dir, cc.NATIVE_ROLE, review_id).is_file():
        return "submitted"
    if text_path(prawduct_dir, review_id).is_file():
        return "landed"
    if sidecar is None or not isinstance(sidecar.get("review_tree"), dict):
        return "not-started"
    return "running"


def _wait_started(sidecar: "dict | None") -> "float | None":
    """When the round began waiting for its rated list (``native_wait_started``,
    on the plugin's clock), or ``None`` when it has not."""
    raw = (sidecar or {}).get("native_wait_started")
    if not isinstance(raw, str):
        return None
    try:
        return datetime.strptime(raw, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


def _stamp(moment: float) -> str:
    return datetime.fromtimestamp(moment, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def native_wait(prawduct_dir: Path, manifest: dict, *, start: bool = False) -> "str | None":
    """The UTC deadline (``YYYY-MM-DDTHH:MM:SSZ``) a paired round waits for its
    native rated list until, or ``None`` when it does not wait. Asked only of
    a round whose Critic reviewers have all reported.

    The wait runs from the first consolidation that found them all in, which
    passes ``start`` and stamps that moment in the sidecar on the plugin's
    clock; a reader that does not start it sees no wait until then. It runs for
    :data:`NATIVE_WAIT_SECONDS`, and only for a native run that STARTED:
    ``prepare``, the wrapper's first act, records its tree in the sidecar
    seconds after dispatch, long before any Critic reviewer reports. A round
    whose wrapper never ran (never dispatched, or refused) has nothing on the
    way, and waiting for it would cost every such round the whole limit for
    nothing. It does not wait once the rated list is in."""
    if not manifest.get("native_review") or not is_safe_id(manifest.get("id")):
        return None
    review_id = manifest["id"]
    sidecar, _reason = _read_sidecar(prawduct_dir, review_id)
    if (sidecar is None or native_phase(prawduct_dir, review_id, sidecar) not in ("running", "landed")
            or not isinstance(sidecar.get("review_tree"), dict)):
        return None
    now = clock.now().timestamp()
    began = _wait_started(sidecar)
    if began is None:
        if not start:
            return None
        began = now
        if _update_sidecar(prawduct_dir, review_id, {"native_wait_started": _stamp(now)}) is not None:
            return None  # an unwritable sidecar cannot hold a wait, so the round does not wait
    deadline = began + NATIVE_WAIT_SECONDS
    return None if now >= deadline else _stamp(deadline)


def wait_sentence(deadline: str) -> str:
    """What every surface says of a round waiting for its native list."""
    return (
        "every Critic reviewer has reported, and the round waits for its paired native review's "
        f"rated list until {deadline} (#1355): whichever lands last consolidates it. Past that "
        "time, `critic-consolidate` closes the round without the native list, and the record says "
        "it was not read."
    )


def native_block(prawduct_dir: Path, manifest: dict, partial: "dict | None", *,
                 waited_for: bool = True, unrated_reason: "str | None" = None) -> dict:
    """The fact's ``native`` block for a paired round: its state
    (:data:`NATIVE_STATES`), how the round closed (:data:`NATIVE_CLOSED_BY`),
    how its items were rated, and how many seconds the round waited for it
    (:func:`native_wait`; 0 when it never waited, and at most
    :data:`NATIVE_WAIT_SECONDS`). ``partial`` is the list consolidation took,
    or ``None``; ``waited_for`` is False when the caller closed the round
    without waiting; ``unrated_reason`` is why a list that was there was not
    taken."""
    review_id = manifest["id"]
    sidecar, _reason = _read_sidecar(prawduct_dir, review_id)
    phase = native_phase(prawduct_dir, review_id, sidecar)
    items = [*(partial or {}).get("findings", []), *(partial or {}).get("observations", [])]
    began = _wait_started(sidecar)
    if partial is not None:
        state, closed_by = "rated", "list"
    elif phase == "refused":
        state, closed_by = "refused", "no-run"
    else:
        state = "unread" if phase in ("not-started", "running") else "unrated"
        if phase == "submitted":
            closed_by = "list-refused"
        elif phase == "not-started":
            closed_by = "no-run"
        elif not waited_for:
            closed_by = "closed-early"
        elif began is not None:
            closed_by = "timed-out"
        else:
            closed_by = "no-wait"
    # Capped at the limit: past it the round was not waiting for the native
    # list but for someone to close it, which is not the native review's cost.
    waited = 0 if began is None else round(min(NATIVE_WAIT_SECONDS, max(0.0, clock.now().timestamp() - began)))
    block = {
        "state": state,
        "closed_by": closed_by,
        "rated_blocking": len((partial or {}).get("findings") or []),
        "rated_observation": len((partial or {}).get("observations") or []),
        "duplicates": sum(1 for item in items if item.get("duplicate_of")),
        "waited_seconds": waited,
    }
    if closed_by == "list-refused" and unrated_reason:
        block["unrated_reason"] = unrated_reason
    return block


def _range_head(sidecar: dict) -> "str | None":
    """The head of the range the native review was handed (``<level>
    <base>...<head>``): a real commit, or the unreachable one an inner review's
    working tree was named by."""
    tokens = str(sidecar.get("args") or "").split()
    if len(tokens) < 2 or "..." not in tokens[1]:
        return None
    return tokens[1].split("...", 1)[1] or None


def _toplevel(path: Path) -> "Path | None":
    from . import evidence  # noqa: PLC0415 — lazy, matching the lib's other imports

    rc, out, _err = evidence.run_git(path, "rev-parse", "--show-toplevel")
    return Path(out).resolve() if rc == 0 and out else None


def _review_tree_refusal(tree: Path, session: Path) -> "str | None":
    """Why ``tree`` is not a tree the native review may detach, or ``None``.

    Strict on purpose: a refusal costs one native sample, a wrong tree costs
    someone's checkout. Only a clean tree of the same repository, other than
    the session's, on no real branch (detached, or on the harness's scratch
    branch) is the disposable tree an isolated agent is given."""
    from . import evidence, gitstate  # noqa: PLC0415 — lazy, matching the lib's other imports

    if not Path(tree).is_dir():
        return f"{tree} is not a directory"
    top = _toplevel(tree)
    if top is None:
        return f"{tree} is not a git checkout"
    session_top = _toplevel(session) or Path(session).resolve()
    if top == session_top:
        return (
            f"this is the session's checkout `{session_top}`, which a review must never move: the "
            "native review runs in a worktree of its own (the wrapper is dispatched with "
            '`isolation: "worktree"`)'
        )
    common = gitstate.git_common_dir(top)
    if common is None or common != gitstate.git_common_dir(session_top):
        return f"{top} is not a worktree of the same repository as {session_top}"
    branch = gitstate.current_branch(top)
    if branch is not None and not gitstate.is_scratch_branch(branch):
        return f"{top} holds branch `{branch}`: someone's checkout, not a disposable review tree"
    rc, dirty, err = evidence.run_git(top, "status", "--porcelain", "--untracked-files=no")
    if rc != 0:
        return f"the status of {top} could not be read ({err or rc})"
    if dirty:
        return f"{top} has uncommitted changes to tracked files"
    return None


def prepare(review_tree: Path, session_dir: Path, review_id: str) -> "tuple[int, str]":
    """Detach the wrapper's own worktree at the reviewed head, or refuse.

    ``(0, message)`` once ``review_tree`` is detached there; ``(1, reason)``
    when it is the session's checkout, or any tree but a disposable one
    (:func:`_review_tree_refusal`), with nothing checked out. A refusal is kept
    in the sidecar (``prepare_refused``), so a run that never happened says
    why. Where the tree started is kept too (``review_tree``), so
    :func:`record` can return it."""
    from . import evidence, gitstate  # noqa: PLC0415 — lazy, matching the lib's other imports

    stop = " Nothing was checked out; do not invoke the review."
    if not is_safe_id(review_id):
        return 1, f"not a review id: {review_id!r}.{stop}"
    prawduct_dir = Path(session_dir) / ".prawduct"
    sidecar, reason = _read_sidecar(prawduct_dir, review_id)
    if sidecar is None:
        return 1, f"{reason}.{stop}"
    refusal = _review_tree_refusal(Path(review_tree), Path(session_dir))
    head = _range_head(sidecar)
    if refusal is None and head is None:
        refusal = f"the sidecar's range {sidecar.get('args')!r} names no head"
    if refusal is not None:
        unkept = _update_sidecar(prawduct_dir, review_id, {"prepare_refused": refusal})
        return 1, f"{refusal}.{stop}" + (f" ({unkept})" if unkept else "")
    tree = _toplevel(Path(review_tree))
    rc, start, err = evidence.run_git(tree, "rev-parse", "HEAD")
    if rc != 0 or not start:
        return 1, f"the HEAD of {tree} could not be read ({err or rc}).{stop}"
    branch = gitstate.current_branch(tree)
    rc, _out, err = evidence.run_git(tree, "checkout", "--quiet", "--detach", head)
    if rc != 0:
        return 1, f"{tree} could not be detached at {head[:12]} ({err or rc}).{stop}"
    own = own_text_path(tree, review_id)
    unkept = _update_sidecar(
        prawduct_dir, review_id,
        {"review_tree": {"path": str(tree), "branch": branch, "commit": start, "text": str(own)},
         "prepare_refused": None},
    )
    kept = "" if unkept is None else (
        f" Its starting point was not kept ({unkept}), so record cannot return it or find the text "
        f"by itself: pass `--text-file {own}` to record."
    )
    session_top = _toplevel(Path(session_dir)) or session_dir
    return 0, (
        f"review tree {tree} detached at {head[:12]}, the reviewed head; the session's checkout "
        f"{session_top} was not touched. Invoke the review now. When it is done, write its text "
        f"with the Write tool to `{own}`, in your own worktree, never in the session's checkout.{kept}"
    )


def _return_review_tree(project_dir: Path, sidecar: dict) -> str:
    """Put the review tree back where :func:`prepare` found it, so the harness
    finds the tree it made and can clean it up. A clause for record's message;
    ``""`` when there is no tree to return (never prepared, or already gone)."""
    from . import evidence  # noqa: PLC0415 — lazy, matching the lib's other imports

    kept = sidecar.get("review_tree")
    if not isinstance(kept, dict) or not isinstance(kept.get("path"), str):
        return ""
    path = Path(kept["path"])
    if not path.is_dir():
        return ""
    top = _toplevel(path)
    if top is None or top == (_toplevel(project_dir) or Path(project_dir).resolve()):
        return ""  # never the session's checkout: prepare refuses that, so this record is stale
    rc, dirty, err = evidence.run_git(top, "status", "--porcelain", "--untracked-files=no")
    if rc != 0 or dirty:
        why = "it has uncommitted changes" if rc == 0 else f"its status could not be read ({err or rc})"
        return f"; its review tree {top} was left where the review put it: {why}"
    branch, commit = kept.get("branch"), kept.get("commit")
    if isinstance(branch, str) and branch:
        rc, _out, err = evidence.run_git(top, "switch", "--quiet", branch)
        where = f"branch `{branch}`"
    elif isinstance(commit, str) and commit:
        rc, _out, err = evidence.run_git(top, "checkout", "--quiet", "--detach", commit)
        where = commit[:12]
    else:
        return f"; its review tree {top} was left: no starting point was kept"
    if rc != 0:
        return f"; its review tree {top} could not be returned to {where} ({err or rc})"
    command = cleanup_command(project_dir, leftover_tree(project_dir, sidecar))
    if command is None:
        return f"; its review tree {top} returned to {where}"
    return (
        f"; its review tree {top} returned to {where}, unchanged, which the harness removes when "
        f"the native review's agent ends — if it is still there after that, remove it: `{command}`"
    )


def leftover_tree(project_dir: Path, sidecar: "dict | None") -> "dict | None":
    """The review tree :func:`prepare` recorded, while it is still on disk:
    ``{"path", "branch", "commit", "clean"}``, or ``None`` when there is none
    (never prepared, already removed, or not a worktree of this repository
    other than the session's).

    ``clean`` is True only for the tree as the harness made it — HEAD at the
    commit it started on, on the branch it started on, that branch still at
    that commit, and nothing modified or untracked. The harness removes such a
    tree when its agent ends, and keeps any other (the first live run's was
    kept, still detached, because record had failed). Anything else may hold
    work and is never offered for removal."""
    from . import evidence, gitstate  # noqa: PLC0415 — lazy, matching the lib's other imports

    kept = sidecar.get("review_tree") if isinstance(sidecar, dict) else None
    if not isinstance(kept, dict) or not isinstance(kept.get("path"), str):
        return None
    if not Path(kept["path"]).is_dir():
        return None
    top = _toplevel(Path(kept["path"]))
    session_top = _toplevel(Path(project_dir)) or Path(project_dir).resolve()
    if top is None or top == session_top:
        return None
    common = gitstate.git_common_dir(top)
    if common is None or common != gitstate.git_common_dir(session_top):
        return None
    branch = kept.get("branch") if isinstance(kept.get("branch"), str) and kept.get("branch") else None
    commit = kept.get("commit") if isinstance(kept.get("commit"), str) else None
    rc, head, _err = evidence.run_git(top, "rev-parse", "HEAD")
    clean = bool(commit) and rc == 0 and head == commit and gitstate.current_branch(top) == branch
    if clean and branch is not None:
        rc, tip, _err = evidence.run_git(top, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")
        clean = rc == 0 and tip == commit
    if clean:
        rc, dirty, _err = evidence.run_git(top, "status", "--porcelain")
        clean = rc == 0 and not dirty
    return {"path": str(top), "branch": branch, "commit": commit, "clean": clean}


def cleanup_command(project_dir: Path, left: "dict | None") -> "str | None":
    """The shell line that removes a clean :func:`leftover_tree` and its
    branch, or ``None`` for a tree that is not clean. It re-checks when it runs,
    so a tree that gained a commit, a changed or new file, or a branch that
    moved since it was printed is left alone: HEAD at the starting commit,
    nothing in ``git status``, the branch still at that commit. ``worktree
    unlock`` first because the harness locks an agent's tree; ``worktree
    remove`` without ``--force`` also refuses a tree with changes by itself."""
    if not isinstance(left, dict) or not left.get("clean"):
        return None
    session = shlex.quote(str(_toplevel(Path(project_dir)) or Path(project_dir).resolve()))
    tree, commit, branch = shlex.quote(left["path"]), left["commit"], left.get("branch")
    guard = (
        f'[ "$(git -C {tree} rev-parse HEAD)" = {commit} ] '
        f'&& [ -z "$(git -C {tree} status --porcelain)" ]'
    )
    remove = f"git -C {session} worktree unlock {tree} 2>/dev/null; git -C {session} worktree remove {tree}"
    if branch:
        ref = shlex.quote(f"refs/heads/{branch}")
        guard += f' && [ "$(git -C {session} rev-parse --verify --quiet {ref})" = {commit} ]'
        remove += f" && git -C {session} branch -D {shlex.quote(branch)}"
    return f"{guard} && {{ {remove}; }}"


def _leftover_clause(project_dir: Path, sidecar: "dict | None") -> str:
    """`` <sentence>`` naming a review tree still on disk, or ``""``."""
    left = leftover_tree(project_dir, sidecar)
    if left is None:
        return ""
    command = cleanup_command(project_dir, left)
    if command is not None:
        return (
            f" Its review worktree `{left['path']}` is still on disk, unchanged since it was made: "
            f"once the native review's agent has ended, remove it with `{command}` (it removes "
            "nothing that has changed since)."
        )
    return (
        f" Its review worktree `{left['path']}` is still on disk and is not as it was made (a "
        "commit, a changed or new file, or another HEAD), so it may hold work and is not removed "
        "for you: look at it before removing it."
    )


def _head_warning(project_dir: Path, sidecar: "dict | None") -> str:
    """`` <loud sentence>`` when the session's HEAD has left the branch this
    review was dispatched on, else ``""``."""
    from . import head_guard  # noqa: PLC0415 — lazy, matching the lib's other imports

    if not isinstance(sidecar, dict):
        return ""
    left = head_guard.left_branch(project_dir, sidecar.get("session_branch"))
    return f" {head_guard.message(left)}" if left else ""


#: How long after dispatch a moved HEAD is put on this review in its
#: ``NEXT-ACTION``. The mover guarded against is the native run, which the
#: wrapper keeps alive at most a background ``sleep 900`` past a review of about
#: a hundred seconds; an hour covers it, and keeps a record re-rendered the next
#: day from blaming this review for a deliberate detach made since.
HEAD_WATCH_SECONDS = 3600


def _seconds_since(stamp) -> "float | None":
    """Seconds from ``stamp`` (the sidecar's ``dispatched_at``) to now, on the plugin's
    clock: the clock ``critic-begin`` stamped it by and the ledger event's ``ts`` reads,
    so the duration recorded here and the interval a reader measures from the event
    are the same span."""
    try:
        then = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None
    return round((clock.now() - then).total_seconds(), 1)


def _tree_moved(project_dir: Path, sidecar: dict) -> "bool | None":
    """Whether a file in the reviewed interval, outside ``.prawduct/``, differs
    in the working tree now from the tree the review read — the native review
    reads source and docs from the tree it runs in, and a builder may fix one
    before it lands. A run :func:`prepare` placed read its own tree at the
    reviewed head, so for it the answer is ``False``. ``.prawduct/`` holds the records about the work, which
    consolidation and the builder write during any review. ``None`` when it
    cannot be told: unknown, never "no"."""
    from . import evidence  # noqa: PLC0415 — lazy, matching the lib's other imports

    if isinstance(sidecar.get("review_tree"), dict):
        return False  # read in its own tree at the reviewed head: nothing could move under it
    base, head = sidecar.get("base_tree"), sidecar.get("head_tree")
    if not (isinstance(base, str) and base and isinstance(head, str) and head):
        return None
    capture = evidence.capture_tree(project_dir)
    if capture.get("status") != "ok":
        return None
    rc_a, reviewed, _ = evidence.run_git(project_dir, "diff", "--name-only", base, head, strip=False)
    rc_b, moved, _ = evidence.run_git(project_dir, "diff", "--name-only", head, capture["tree"], strip=False)
    if rc_a != 0 or rc_b != 0:
        return None
    from . import gitstate  # noqa: PLC0415 — lazy; one reader here decodes git's names

    both = set(gitstate.git_path_lines(reviewed)) & set(gitstate.git_path_lines(moved))
    return any(not path.startswith(".prawduct/") for path in both)


#: Where a native run's reviewed trees are pinned. A dirty working tree's tree
#: is written through a temporary index, so nothing else references it, and
#: `git gc` prunes an unreferenced object after gc.pruneExpire (two weeks by
#: default) — before the experiment's blind verification reads the code there.
#: Clone-local: prawduct's evidence sync pushes only its notes ref, though a
#: mirror push would publish these too. Released when the experiment stops (the
#: research README says how). Whether a run is pinned is read from the refs,
#: never stored, so a later pin is never contradicted by a stale record.
PIN_PREFIX = "refs/prawduct/native-trees"


def pin_trees(project_dir: Path, review_id: str, base: "str | None", head: "str | None") -> bool:
    """Point ``<PIN_PREFIX>/<review_id>/{base,head}`` at the reviewed trees.
    True only when both are pinned. Never raises: a pin that fails costs the
    verification later, never the record now. A review id that is not a safe
    ref component pins nothing."""
    from . import evidence  # noqa: PLC0415 — lazy, matching the lib's other imports

    if not is_safe_id(review_id):
        return False
    pinned = True
    for name, tree in (("base", base), ("head", head)):
        if not tree:
            pinned = False
            continue
        rc, _out, _err = evidence.run_git(project_dir, "update-ref", f"{PIN_PREFIX}/{review_id}/{name}", tree)
        pinned = pinned and rc == 0
    return pinned


def _text_source(prawduct_dir: Path, review_id: str, sidecar: dict,
                 text_file: "Path | None") -> "tuple[Path | None, str]":
    """Where :func:`record` reads the text: ``text_file`` when given; else the
    session's own copy when one exists (recorded before, or placed by hand);
    else the wrapper's own tree, where it writes (:func:`own_text_path`)."""
    if text_file is not None:
        if not Path(text_file).is_absolute():
            return None, f"--text-file must be an absolute path, not {str(text_file)!r}"
        if not Path(text_file).is_file():
            return None, f"--text-file {text_file} is not a file"
        return Path(text_file), ""
    session = text_path(prawduct_dir, review_id)
    if session.exists():
        return session, ""
    kept = sidecar.get("review_tree")
    own = kept.get("text") if isinstance(kept, dict) and isinstance(kept.get("text"), str) else None
    if own and Path(own).is_file():
        return Path(own), ""
    looked = f"{own} (the wrapper's own worktree) or {session}" if own else str(session)
    return None, f"the native review's text has not been written: nothing at {looked}"


def _moved_out_of_review_tree(source: Path, sidecar: dict, project_dir: Path) -> None:
    """Delete ``source`` when it is the copy in the review tree, so that tree
    is again as the harness made it and can be cleaned up, and remove the empty
    directories the Write made. A file outside the review tree is left."""
    kept = sidecar.get("review_tree")
    if not isinstance(kept, dict) or not isinstance(kept.get("path"), str):
        return
    tree = Path(kept["path"]).resolve()
    if tree == (_toplevel(Path(project_dir)) or Path(project_dir).resolve()):
        return
    resolved = source.resolve()
    if not resolved.is_relative_to(tree):
        return
    try:
        resolved.unlink()
        for parent in (resolved.parent, resolved.parent.parent):
            if parent != tree and parent.is_relative_to(tree) and not any(parent.iterdir()):
                parent.rmdir()
    except OSError:
        pass  # the copy is made; a tree left holding it is named by `leftover_tree`


def record(project_dir: Path, prawduct_dir: Path, review_id: str,
           text_file: "Path | None" = None) -> "tuple[int, str]":
    """Append the native run's ``native.review`` ledger event. ``(0, message)``
    on an append or when it is already recorded; ``(1, reason)`` when there is
    nothing to record. Idempotent per review id.

    The text is copied into the session's ``.native-reviews/`` from where the
    wrapper wrote it — its own worktree, or ``text_file`` (:func:`_text_source`)
    — and a copy in the review tree is then deleted, so the tree is unchanged
    when the wrapper ends."""
    from . import ledger  # noqa: PLC0415 — lazy, matching the lib's other imports

    if not is_safe_id(review_id):
        return 1, f"not a review id: {review_id!r}"
    sidecar, reason = _read_sidecar(prawduct_dir, review_id)
    if sidecar is None:
        return 1, reason
    source, reason = _text_source(prawduct_dir, review_id, sidecar, text_file)
    if source is None:
        return 1, reason
    try:
        text = _read_text(source)
    except OSError as exc:
        return 1, f"{source} is unreadable ({exc.__class__.__name__})"
    if not text.strip():
        return 1, f"{source} is empty — write the review's text there first"
    path = text_path(prawduct_dir, review_id)
    if source != path:
        try:
            if not ledger.native_review_event_exists(prawduct_dir, review_id):
                atomic_write_text(path, text)
            if _read_text(path) == text:
                _moved_out_of_review_tree(source, sidecar, project_dir)
        except OSError as exc:
            return 1, f"the text could not be copied to {path} ({exc.__class__.__name__}: {exc})"
    pinned = pin_trees(project_dir, review_id, sidecar.get("base_tree"), sidecar.get("head_tree"))
    unpinned = "" if pinned else (
        f"; its reviewed trees could not be pinned under {PIN_PREFIX}/{review_id}/, so git gc may "
        "prune them before verification (run it again, or `compare.py --pin`)"
    )
    after = _return_review_tree(project_dir, sidecar) + _head_warning(project_dir, sidecar)
    if ledger.native_review_event_exists(prawduct_dir, review_id):
        return 0, f"native review {review_id} is already recorded; nothing appended{unpinned}{after}"
    findings = parse_findings(text)
    # A sidecar written before inner reviews paired carries no mode or stage;
    # every run dispatched then was a boundary `cumulative`.
    payload = {
        "critic_review_id": review_id,
        "mode": sidecar.get("mode") or "cumulative",
        "stage": sidecar.get("stage") or "boundary",
        "synthetic_range": bool(sidecar.get("synthetic_range")),
        "tree_moved": _tree_moved(project_dir, sidecar),
        "level": sidecar.get("level"),
        "args": sidecar.get("args"),
        "base_tree": sidecar.get("base_tree"),
        "head_tree": sidecar.get("head_tree"),
        "base_commit": sidecar.get("base_commit"),
        "head_commit": sidecar.get("head_commit"),
        "findings": findings or [],
        "findings_parsed": findings is not None,
    }
    ledger.append_native_review_event(
        project_dir, prawduct_dir, payload,
        model=sidecar.get("model"), scope=sidecar.get("scope"),
        dispatched_at=sidecar.get("dispatched_at"),
        duration_seconds=_seconds_since(sidecar.get("dispatched_at")),
    )
    counted = f"{len(findings)} finding(s)" if findings is not None else "findings not countable from the text"
    return 0, f"native review {review_id} recorded: {counted}{unpinned}{after}"


def show(prawduct_dir: Path, review_id: "str | None" = None) -> "tuple[int, str]":
    """``(0, text)`` for one native review's text — the newest when no id is
    given — or ``(1, reason)``."""
    if review_id is None:
        texts = sorted(reviews_dir(prawduct_dir).glob("rev-*.md"), key=lambda p: p.stat().st_mtime)
        if not texts:
            return 1, f"no native review text in {reviews_dir(prawduct_dir)}"
        path = texts[-1]
    elif not is_safe_id(review_id):
        return 1, f"not a review id: {review_id!r}"
    else:
        path = text_path(prawduct_dir, review_id)
    try:
        return 0, f"native review {path.stem} ({path}):\n\n{_read_text(path)}"
    except FileNotFoundError:
        return 1, f"no native review text at {path} — it may still be running"
    except OSError as exc:
        return 1, f"{path} is unreadable ({exc.__class__.__name__})"


def rated_clause(review_id: str, native: dict, stage: "str | None", native_fids: "list[str]") -> str:
    """The sentence NEXT-ACTION gains for a round that read its native rated
    list into its fact (``native`` block state ``rated``; #1355 decision 2).
    An item rated BLOCKING is a BLOCKING finding of the round (owner ruling
    2026-12-23), so the sentence names which of the round's blocking ids are
    the native review's (``native_fids``); per the ruling of the same day an
    inner round says nothing more of the list, and a boundary round points to
    the whole of it."""
    counted = (
        f" The paired native review's list was rated (#1355): {native.get('rated_blocking', 0)} "
        f"BLOCKING, {native.get('rated_observation', 0)} observation(s), "
        f"{native.get('duplicates', 0)} the same defect as a Critic item."
    )
    if native_fids:
        counted += (
            f" Its BLOCKING items gate like the Critic's: {', '.join(native_fids)} "
            "(`source: native`) are among this round's blocking findings."
        )
    if stage == "boundary":
        return counted + (
            " The rest of the list is under `observations` with `source: native`, or, as the same "
            f"defect, under the Critic item's `native`; the text is `{SHOW_COMMAND} {review_id}`."
        )
    return counted


#: What a round's NEXT-ACTION adds when it closed without rating the native
#: list it was paired with, ahead of the sidecar's own reading.
UNRATED_LEAD = " The paired native review's list was not rated into this round, so nothing on it gates."

_CLOSED_BY_WHY = {
    "list-refused": "its rated list did not check",
    "no-run": "no native run was on its way",
    "timed-out": f"it did not land within the {NATIVE_WAIT_SECONDS // 60}-minute wait",
    "closed-early": "the round was closed without waiting for it",
    "no-wait": "the wait could not be recorded",
}


def unrated_lead(block: dict) -> str:
    """:data:`UNRATED_LEAD`, saying why when the fact records how the round
    closed (``closed_by``; a fact from before the field says only that)."""
    why = _CLOSED_BY_WHY.get(block.get("closed_by"))
    if not why:
        return UNRATED_LEAD
    reason = block.get("unrated_reason")
    return (" The paired native review's list was not rated into this round ("
            f"{why}{': ' + reason if reason else ''}), so nothing on it gates.")


def next_action_clause(prawduct_dir: Path, review_id: "str | None", rated: "str | None" = None,
                       lead: str = "") -> str:
    """The sentence the Critic's ``NEXT-ACTION`` gains when its review was
    paired, or ``""``. Paired means a sidecar exists for the review — the record
    ``critic-begin`` wrote — so every path that renders the findings record from
    the fact says it, not only the consolidation that had the manifest in hand.

    Worded to stay true as the cache ages, in four states: a count once the text
    has landed and parses (it is written once); "landed, not countable" when it
    landed and holds no countable answer; "text unreadable" when it exists and
    cannot be read; and otherwise that it may still be running — never "still
    running", which the next session's briefing would repeat after it finished.
    Unrated, the native list gates nothing, and an inner round says nothing of
    its text (the module docstring says why) beyond ``lead``.

    ``rated`` is :func:`rated_clause`'s sentence for a round that read its
    rated list into its fact (#1355): it replaces all of the above, at either
    stage. ``lead`` goes ahead of the sidecar's reading otherwise
    (:func:`unrated_lead`): a round that closed without rating its list says so
    at either stage, since its native list is one of the round's two gating
    instruments. The moved-HEAD warning and the leftover tree ride
    with either.

    Either stage leads with ``head_guard``'s sentence when the session's HEAD
    has left the branch the review was dispatched on, within
    :data:`HEAD_WATCH_SECONDS` of the dispatch (#1177): a moved HEAD is not a
    finding, and it is what the builder must act on before their next commit."""
    if not is_safe_id(review_id) or not sidecar_path(prawduct_dir, review_id).is_file():
        # The sidecar is per clone; the rated sentence and the unrated lead come
        # from the fact, so a clone that ingested the review still says them.
        return rated or lead
    # Only a sidecar that SAYS inner silences the list: one that exists and
    # cannot be read still means a native list was dispatched, and the builder
    # is owed the pointer to it.
    sidecar, _reason = _read_sidecar(prawduct_dir, review_id)
    elapsed = _seconds_since((sidecar or {}).get("dispatched_at"))
    watched = elapsed is not None and elapsed <= HEAD_WATCH_SECONDS
    warning = _head_warning(Path(prawduct_dir).parent, sidecar) if watched else ""
    unreadable = False
    try:
        text = _read_text(text_path(prawduct_dir, review_id))
    except FileNotFoundError:
        text = ""
    except OSError:
        text, unreadable = "", True
    # Once the text has landed the run is over, so a review tree still on disk
    # is a leftover; before that the wrapper is working in it.
    landed = bool(text.strip()) or unreadable
    leftover = _leftover_clause(Path(prawduct_dir).parent, sidecar) if landed else ""
    if rated is not None:
        return warning + rated + leftover
    if sidecar is not None and (sidecar.get("stage") or "boundary") != "boundary":
        return warning + lead + leftover
    command = f"`{SHOW_COMMAND} {review_id}`"
    findings = parse_findings(text) if text.strip() else None
    if unreadable:
        counted = " (text unreadable)"
    elif findings is not None:
        counted = f" ({len(findings)} finding(s))"
    elif text.strip():
        counted = " (landed, not countable)"
    elif sidecar is not None and sidecar.get("prepare_refused"):
        # `prepare` refused its tree, so no review ran and none will land:
        # "may still be running" would be false for good (#1177).
        return warning + lead + (
            " A paired native review of this range (#1130) did not run: its worktree check "
            f"refused ({sidecar['prepare_refused']}), so nothing from it gates."
        )
    else:
        counted = " (it may still be running)"
    return warning + lead + (
        f" A paired native review of this range (#1130) ran beside it{counted}: read its list "
        f"with {command} and work from both lists before fixing. Unrated, it gates nothing."
    ) + leftover
