"""Core — deterministic CRUD and the return-value envelope (G1, API §3/§4).

Core holds all the operation logic; the CLI and MCP fronts are thin over it
(Test Specs §1.1). It **never** touches a model client (INV-1): no module under
``lib/backlog/`` imports or calls a model — the scrub's model step lives in the
skill/workflow layer, never here. Errors are **return-value based** (the project
convention): every op returns an envelope, never raises into a caller; the only
exceptions caught here are the boundary ``TransportError`` (expected transport
failures) and unexpected ``OSError``/``JSONDecodeError`` from the transport,
which are mapped and logged, never swallowed (ERR-6).

Implemented ops: ``file``, ``get``, the two-axis ``set-status`` transition,
``update`` (optimistic CAS + mass-assignment guard), ``comment``, ``link`` /
``unlink`` (typed relationship edges), and the minimal ``provision``. The read
side (``list`` / ``pick`` / ``counts``) lives in the sibling ``query`` module,
which reuses this module's envelope helpers.

**There is no ``claim`` op**, and its absence is a decision rather than a gap.
Taking an item used to mean assigning it and stamping an expiry, which needed a
TTL nobody could set well, a reap tier in the ranking, and a policy for a stamp
nobody refreshes. It is replaced by ``working-branch`` (a body-block field
``update`` writes like any other): if an item names a pushed branch, someone is
on it, and how alive that work is can be read from the branch itself instead of
inferred from a timestamp. ``assignee`` therefore returns to native/protected —
GitHub's own UI still assigns, and prawduct simply stops reading assignment as
meaning.
"""

from __future__ import annotations

import json
import re
import sys
import time
from collections.abc import Callable
from datetime import datetime, timezone

from . import encode, ids, issuefmt, provision
from .transport import RETRYABLE_DEFAULTS, Transport, TransportError, paginate

# --- The envelope (API §3/§4) ------------------------------------------------
#
# The stable error-code → `retryable` default table is owned by `transport`
# (`RETRYABLE_DEFAULTS`) — the single source of truth, imported here rather than
# copied, so the CLI-generated and transport-generated errors can never drift.


def ok(data, warnings: list[str] | None = None) -> dict:
    return {"status": "ok", "data": data, "warnings": warnings or []}


def error(
    code: str,
    message: str,
    *,
    retryable: bool | None = None,
    details: dict | None = None,
) -> dict:
    return {
        "status": "error",
        "error": {
            "code": code,
            "message": message,
            "retryable": retryable if retryable is not None else RETRYABLE_DEFAULTS.get(code, False),
            "details": details or {},
        },
    }


def is_gone(exc: TransportError) -> bool:
    """Whether ``exc`` is the provider's 410 Gone — a hard-deleted resource, as
    distinct from the ambiguous 404 (never existed, or no access)."""
    return exc.code == "not_found" and exc.details.get("http_status") == 410


def from_transport_error(exc: TransportError) -> dict:
    return error(exc.code, exc.message, retryable=exc.retryable, details=exc.details)


def failure_text(result) -> str | None:
    """The failure text of an envelope, or ``None`` when it succeeded — the one
    spelling every writer of an attempt record stamps (the cache's sync cursor
    and the counts snapshot, #755)."""
    if not isinstance(result, dict) or result.get("status") != "error":
        return None
    err = result.get("error") or {}
    code, message = err.get("code"), err.get("message")
    return f"{code}: {message}" if code and message else (message or code or "error")


#: A write path's local-mirror hook: ``(issue, owner, repo) -> None``. Named once
#: so the eight signatures that thread it agree by construction, and so a reader
#: binding one in Chunk 03 has a shape to bind against rather than a bare `absorb`.
Absorb = Callable[[dict, str, str], None]


def _mirror(absorb: Absorb | None, issue: dict, owner: str, repo: str) -> None:
    """Hand a just-written issue to the local mirror, if a caller bound one.

    **This module stays provider-only and never imports the store.** The write
    paths here are the only place an authoritative post-write issue exists — a
    create response, or the ``get_issue`` a status/field write ends on — so the
    mirror has to be *invoked* from here, but it does not have to be *known*
    here. An injected callback keeps the dependency pointing the right way and
    leaves every function below testable with no store on disk.

    ``owner``/``repo`` travel as arguments rather than being read back out of the
    issue JSON because the caller has already resolved them on ``nid``; deriving
    them again from ``repository_url`` would be a second, weaker spelling of a
    fact this module holds exactly."""
    if absorb is None:
        return
    absorb(issue, owner, repo)


def log_diag(message: str) -> None:
    print(f"backlog: {message}", file=sys.stderr)


# --- file --------------------------------------------------------------------

# The soft-enum facets `file` accepts as flags → their label facet name.
_FILE_FACETS: tuple[str, ...] = ("stage", "kind", "area", "effort", "impact", "source")


def file_item(
    transport: Transport,
    *,
    owner: str,
    repo: str,
    title: str,
    body: str,
    facets: dict[str, str] | None = None,
    automated: bool = False,
    worker: str | None = None,
    absorb: Absorb | None = None,
    refs: str | None = None,
) -> dict:
    """Create one item (AG2): ``title`` + ``body`` suffice; every facet optional.

    Returns the new item's ID immediately (dedup is advisory-async and deferred).
    Attribution is the resolved **API identity** (SEC-3), never the git-push
    identity. New items default to ``open`` (no ``status:`` label — Data Model §4).

    When ``automated`` (an **unattended** run — Security §1a/SEC-6), the block is
    stamped ``automated: true`` + a ``worker`` marker so a background sweep is not
    misattributed to the human. The front resolves the unattended context (see
    ``context.py``); ``core`` just records what it is told.
    """
    facets = facets or {}
    if not title or not title.strip():
        return error("validation", "title is required")
    if body is None:
        return error("validation", "body is required (may be empty text, not omitted)")
    if refs is not None:
        # Same value-level guard as `update` — a create is no less a write path
        # into the block, and this is the one block field settable here.
        bad = encode.check_block_value("refs", refs)
        if bad:
            return error("validation", bad, details={"field": "refs"})
    bad = encode.check_body_text(body)
    if bad:
        return error("validation", bad, details={"field": "body"})

    # Emit the §1 title shape (`area: summary`) before the create so the issue is
    # born standard-compliant (issue-standard §1). Idempotent; never fights a
    # title the author already prefixed.
    title = issuefmt.normalize_title(title, facets.get("area"))

    # The §1 title rules BLOCK (data model: every issue written to the backlog
    # store conforms, on every write path). Lint the NORMALIZED string, because
    # that is the one `create_issue` writes — linting the caller's argument would
    # judge a title that never reaches GitHub. Body and label lints stay WARN-only
    # below; only the title refuses.
    refusal = _title_refusal(title)
    if refusal is not None:
        return refusal

    warnings: list[str] = []
    labels: list[str] = []
    for facet in _FILE_FACETS:
        value = facets.get(facet)
        if value is None:
            continue
        check = encode.check_enum(facet, value)
        if not check.ok:
            return error("validation", check.message or f"invalid {facet}", details={"field": facet})
        if check.warning:
            warnings.append(check.warning)
        labels.append(f"{facet}:{value}")

    try:
        actor = transport.get_authenticated_user().get("login")
        # Provision the labels this create references, so the create never names a
        # non-existent label (the create is the authority; provisioning first is
        # correct regardless of GitHub's auto-create behavior).
        if labels:
            prov = provision.ensure_labels(transport, owner, repo, labels)
            warnings.extend(prov.warnings)
            labels = prov.applied
        full_body = _body_with_block(body, automated=automated, worker=worker, refs=refs)
        issue = transport.create_issue(
            owner, repo, title=title, body=full_body, labels=labels
        )
    except TransportError as exc:
        return from_transport_error(exc)
    except (OSError, json.JSONDecodeError) as exc:  # ERR-6 — unexpected boundary
        log_diag(f"unexpected transport failure on file: {type(exc).__name__}")
        return error("unavailable", "the backend request failed unexpectedly")

    _mirror(absorb, issue, owner, repo)
    canonical = f"{owner}/{repo}#{issue.get('number')}"
    # Not `advise_degraded`: this issue was just composed here, and an omitted
    # `--stage` is the filer's choice rather than a lost label (#745).
    item, decode_warnings = encode.decode_item(
        issue, canonical_id=canonical, advise_degraded=False
    )
    warnings.extend(decode_warnings)
    item["actor"] = actor
    # Audit the created issue against the standard (§4). WARN-only — findings ride
    # in their own `lint` field (a distinct category from operational `warnings`),
    # never block, and reuse the shape the migration audit consumes. Lints the
    # *human* body (no prawduct: block) + the final labels.
    result = ok(item, warnings)
    result["lint"] = [f.as_dict() for f in issuefmt.lint(title, body, labels)]
    return result


def _title_refusal(title: str) -> dict | None:
    """The blocking half of the issue standard: a ``validation`` error when
    ``title`` fails any §1 rule, else ``None``.

    Shared by ``file`` and ``update`` so the two paths cannot drift into
    disagreeing about what a conforming title is — the norm binds *that* the
    rules are enforced, and `issuefmt` stays the one home for the rules
    themselves.

    The message names the failing rule AND echoes the title, because the caller
    on both these paths is an agent that has to decide what to write instead; a
    refusal it cannot act on just gets retried verbatim."""
    findings = issuefmt.lint_title(title)
    if not findings:
        return None
    detail = "; ".join(f"{f.rule}: {f.message}" for f in findings)
    return error(
        "validation",
        f"title does not conform to the issue standard §1 — {detail}. "
        f"Rewrite it and retry (got: {title!r})",
        details={
            "title": title,
            "rules": [f.rule for f in findings],
            "lint": [f.as_dict() for f in findings],
        },
    )


def _body_with_block(
    body: str,
    *,
    automated: bool = False,
    worker: str | None = None,
    refs: str | None = None,
) -> str:
    """Append a minimal ``prawduct:`` block (``v: 1``) to the issue body.

    An unattended create stamps ``automated: true`` + a ``worker`` marker (CC4/
    SEC-6) so a background sweep is not misattributed to the human.

    ``refs`` is the one editorial field settable at birth. Without it a natively
    filed item could never carry a ``refs:`` at all: the field is block-resident,
    and before this the only writer was the importer — so post-cutover items were
    structurally incapable of the link the skill's triage step asks for."""
    fields = {"v": "1"}
    if automated:
        fields["automated"] = "true"
        if worker:
            fields["worker"] = worker
    if refs:
        fields["refs"] = refs
    # The body↔block framing is shared with the importer via encode.compose_body,
    # so the two fresh-block writers can never diverge on separator/newline.
    return encode.compose_body(body, fields)


def _body_update_preserving_block(old_body: str, new_body: str) -> str:
    """Apply a caller's body edit while **preserving the existing ``prawduct:``
    block**.

    The block carries body-authoritative fields (``id_aliases``, ``verified``,
    ``superseded_by`` …) that live ONLY in the body (Data Model §2) — a naive
    full-body replacement would silently drop them (an MG2 / permanent-alias-loss
    footgun). So: merge EVERY block in the existing body, strip any block the
    caller pasted into the new text (the block is edited through its own fields,
    not free-text ``--body``), and re-append the preserved block. No existing
    block → a fresh ``v: 1`` (same as ``file``).

    **Merged, not re-parsed** — via :func:`encode.merge_all_block_fields`, the
    one home for how a writer reads a body's blocks. Using ``parse_block`` here
    kept only the LAST block while ``strip_block`` removed them all, so an
    ``update --body`` over a two-block body dropped the earlier block's
    ``id_aliases`` — the exact footgun this docstring names — and emitted one
    block, so the multi-block warning could never fire to signal it. Third site
    of that pairing found on one branch; the first two were in ``encode.py``,
    which is why bounding the class by MODULE missed this one.
    """
    fields = encode.merge_all_block_fields(old_body)
    human = encode.strip_block(new_body)
    rendered = encode.serialize_block(fields) if fields else encode.serialize_block({"v": "1"})
    if human:
        return f"{human}\n\n{rendered}\n"
    return f"{rendered}\n"


# --- get ---------------------------------------------------------------------


def get_item(
    transport: Transport,
    *,
    id_raw: str,
    default_owner: str | None = None,
    default_repo: tuple[str, str] | None = None,
    settle_retries: int = 0,
    sleeper=None,
    on_gone: Callable[[str, str, int], None] | None = None,
) -> dict:
    """Fetch one item by any accepted ID spelling **or a hand-minted ``PFX`` alias**;
    decode into the item shape.

    ``on_gone`` (``(owner, repo, number) -> None``) is offered the item's
    coordinates when the provider answers **410 Gone** — proof the issue was
    hard-deleted — so a caller holding a local cache can evict the ghost (#1080).
    It fires on 410 only: a 404 also means "no access", which is not proof of
    deletion. The error envelope is the same with or without it.

    A ``PFX`` (e.g. ``BKL-0QR1``) is resolved via its ``id:PFX`` alias label against
    ``default_repo`` (``--repo``); see :func:`resolve_ref` for the not-found /
    collision / no-repo verdicts. ``settle_retries`` handles the **observed** brief
    post-create replication window (QRY-1): reading *your own just-written item* can
    404 momentarily. It is opt-in and **only** for a read-your-own-write
    (a create's own verify read) — a plain ``get`` keeps ``settle_retries=0`` so a genuine
    not-found stays fast and the never-block floor is never diluted with retries on
    real absences.
    """
    nid = None
    try:
        nid = resolve_ref(
            transport, id_raw, default_owner=default_owner, default_repo=default_repo
        )
        if not nid.ok:
            return error(nid.error or "validation", nid.message or f"bad ID {id_raw!r}")
        issue = _get_issue_settling(
            transport, nid.owner, nid.repo, nid.number, settle_retries, sleeper
        )
    except TransportError as exc:
        # Only the single-item read above is proof of deletion: a 410 from the
        # alias search in `resolve_ref` (nid still unresolved) says nothing about
        # one item, so `nid.ok` gates the callback.
        if on_gone is not None and is_gone(exc) and nid is not None and nid.ok:
            on_gone(nid.owner, nid.repo, nid.number)
        return from_transport_error(exc)
    except (OSError, json.JSONDecodeError) as exc:  # ERR-6
        log_diag(f"unexpected transport failure on get: {type(exc).__name__}")
        return error("unavailable", "the backend request failed unexpectedly")

    item, warnings = encode.decode_item(issue, canonical_id=nid.canonical)
    # The DM5 drill-down: `get` is the one read that carries the comment thread,
    # because clarifications and solution links land there after filing. Skipped
    # when the payload count says there is nothing to fetch; a failed fetch
    # degrades to the payload count + a warning, never a failed get (ERR-6).
    item["comments"] = []
    if issue.get("comments") != 0:
        try:
            item["comments"] = transport.list_comments(nid.owner, nid.repo, nid.number)
            item["comments_count"] = len(item["comments"])
        except (TransportError, OSError, json.JSONDecodeError) as exc:  # ERR-6
            log_diag(f"comment fetch failed on get: {type(exc).__name__}")
            warnings.append(
                "the comment thread could not be fetched — the item may carry "
                "discussion (clarifications, solution links) you are not seeing"
            )
    superseded = item.get("superseded_by")
    if superseded:
        # A merged-away source: follow the redirect chain so the caller learns
        # the survivor (BKL-5R2K — MG1's "old refs resolve forever" includes
        # resolving THROUGH a merge). The item itself is still returned — the
        # redirect is surfaced, not silently substituted; an unresolvable chain
        # degrades to no enrichment, never a failed get (ERR-6 posture).
        try:
            survivor = resolve_survivor(transport, nid.canonical, owner=nid.owner)
        except (TransportError, OSError, json.JSONDecodeError) as exc:  # ERR-6
            log_diag(f"redirect-follow failed on get: {type(exc).__name__}")
            survivor = None
        if survivor and survivor != nid.canonical:
            item["resolves_to"] = survivor
            warnings.append(
                f"{nid.canonical} was merged away — superseded by {survivor}"
            )
    return ok(item, warnings)


def resolve_survivor(transport: Transport, canonical: str, *, owner: str) -> str:
    """Follow a merged-away source to its survivor: read each hop's block
    ``superseded_by`` and chase it via :func:`ids.resolve_redirect` (bounded,
    cycle-safe — fail-open at the last resolvable node). The transport wiring
    for the pure redirect-follow (CRASH-2)."""

    def fetch(canon: str) -> str | None:
        nid = ids.normalize_stored_ref(canon)
        if not nid.ok:
            return None
        try:
            issue = transport.get_issue(nid.owner, nid.repo, nid.number)
        except TransportError:
            return None
        target = encode.parse_block(issue.get("body")).superseded_by()
        if not target:
            return None
        # Parsed out of issue body text: `ids.normalize_stored_ref` owns the rule
        # (no default owner). Normalized HERE, not on the next hop, because
        # `resolve_redirect` reports whatever this returns as the survivor.
        hop = ids.normalize_stored_ref(target)
        return hop.canonical if hop.ok else None

    return ids.resolve_redirect(canonical, fetch=fetch)


def _get_issue_settling(
    transport: Transport,
    owner: str,
    repo: str,
    number: int,
    settle_retries: int,
    sleeper,
) -> dict:
    """``get_issue`` with a bounded retry on ``not_found`` (the post-create
    replication window). Raises the last ``TransportError`` if it never settles."""
    sleep = sleeper if sleeper is not None else _default_settle_sleep
    attempt = 0
    while True:
        try:
            return transport.get_issue(owner, repo, number)
        except TransportError as exc:
            if exc.code == "not_found" and attempt < settle_retries:
                sleep(attempt)
                attempt += 1
                continue
            raise


def _default_settle_sleep(attempt: int) -> None:
    time.sleep(0.25 * (attempt + 1))


# --- ref resolution (spelling + PFX alias) -----------------------------------
#
# Every id-taking op normalizes its ``id_raw`` through here. A canonical/short
# spelling resolves purely (``ids.normalize_id``); a hand-minted ``PFX`` (e.g.
# ``BKL-0QR1``, minted by a source before migration) has no ``owner/repo#number``
# form, so it is resolved via its permanent ``id:PFX`` **alias label** — the read-
# path half of MG1's "a migrated item's original id stays a valid ref forever".


def resolve_ref(
    transport: Transport,
    id_raw: str,
    *,
    default_owner: str | None = None,
    default_repo: tuple[str, str] | None = None,
) -> "ids.NormalizedId":
    """Normalize ``id_raw`` to a canonical ``owner/repo#number``, resolving a hand-
    minted ``PFX`` alias via its ``id:PFX`` label when the plain spellings don't
    match (MG1). ``default_repo`` (``(owner, repo)``, from ``--repo``) is the repo a
    bare ``PFX`` is resolved against, and the repo a bare ``621``/``#621`` resolves
    against; absent it neither can resolve and both are a ``validation`` error
    (never a silent guess). A ``PFX`` that matches no live item
    is ``not_found``; one that matches more than one is an ``alias_collision`` (the
    §5 uniqueness invariant broke — flag it, never pick one).

    A digit-suffix token (``ADR-12``) matches BOTH the shell ``repo-number``
    spelling and the PFX grammar. With ``default_repo`` present the alias is
    authoritative when an item carries it — an exact, uniqueness-checked match
    (MG1) beats a guess at a repo name — and the ``repo-number`` reading stands
    when no item does. The ``#`` spellings never match the PFX grammar, so
    ``repo#number`` / ``owner/repo#number`` are the unambiguous escape hatch.

    **Does a label search for any token that can be an alias** (with
    ``default_repo`` set), so it may raise ``TransportError`` — call it inside
    the caller's transport ``try``/``except`` (a ``#`` or ``/`` spelling does
    no I/O)."""
    # `default_repo` goes to the parser too, not only to the PFX branch below:
    # it is what lets a bare `621` — the number an operator reads off a GitHub
    # URL — resolve here the same way it does on the cache path. A bare number
    # can never collide with the PFX grammar, which requires a leading letter.
    nid = ids.normalize_id(
        id_raw, default_owner=default_owner, default_repo=default_repo
    )
    if nid.ok:
        if default_repo and ids.is_pfx(id_raw):
            # Both grammars match — alias-if-exists precedence (see docstring).
            owner, repo = default_repo
            verdict = _alias_verdict(transport, owner, repo, id_raw.strip())
            if verdict is not None:
                return verdict
        return nid
    if not ids.is_pfx(id_raw):
        # An unresolved token that isn't a PFX either — return normalize_id's
        # verdict verbatim (its error message is the right one).
        return nid
    pfx = id_raw.strip()
    if not default_repo:
        return ids.NormalizedId(
            canonical=None,
            error="validation",
            message=(
                f"hand-minted id {id_raw!r} needs a target repo to resolve — "
                "pass --repo owner/repo (or use its owner/repo#number id)"
            ),
        )
    owner, repo = default_repo
    verdict = _alias_verdict(transport, owner, repo, pfx)
    if verdict is None:
        return ids.NormalizedId(
            canonical=None,
            error="not_found",
            message=f"no item with alias {ids.alias_label(pfx)} in {owner}/{repo}",
        )
    return verdict


# --- own-target guard (#1013) -------------------------------------------------
#
# The id-addressed writes (`comment`, `update`, `status`, `link`/`unlink`) take
# their target from the id, so `other/x#1` would write as the session's user into
# another project with no prompt. The check runs HERE, where the id resolves, and
# twice: on the resolved coordinates before any write, and on the repo the fetched
# issue actually lives in, because GitHub follows a transferred issue's old
# coordinates to wherever it went. `own_repos` is the running repo's identities
# (`upstream.resolve_self_identity`), injected by the CLI; empty refuses (nothing
# confirmed the target is this repo). `None` means an owner-prompted caller
# (`import`, `merge`) that does not take this guard.


def _target_refusal(
    own_repos: tuple[str, ...] | None, owner: str, repo: str, op: str
) -> dict | None:
    """The ``foreign-target`` envelope when ``owner/repo`` is not this repo's own."""
    if own_repos is None:
        return None
    from . import upstream  # noqa: PLC0415 — upstream imports core; lazy breaks the cycle

    refusal = upstream.check_own_target(f"{owner}/{repo}", own_repos, op=op)
    if refusal is None:
        return None
    return error(refusal.code, refusal.message, retryable=False, details=refusal.details)


def _landed_repo(issue: dict) -> tuple[str, str] | None:
    """The ``(owner, repo)`` a fetched issue lives in, from the API's own URLs.

    ``repository_url`` (``https://api.github.com/repos/o/r``) first, then
    ``html_url`` (``https://github.com/o/r/issues/N``); ``None`` when neither
    parses."""
    api = issue.get("repository_url") or ""
    marker = "/repos/"
    if marker in api:
        parsed = ids.parse_repo(api.split(marker, 1)[1].strip("/"))
        if parsed:
            return parsed
    html = issue.get("html_url") or ""
    if "://" in html:
        parts = html.split("://", 1)[1].split("/")
        if len(parts) >= 3:
            return ids.parse_repo(f"{parts[1]}/{parts[2]}")
    return None


def _landed_refusal(
    own_repos: tuple[str, ...] | None, issue: dict, nid, op: str
) -> dict | None:
    """The ``foreign-target`` envelope when a transfer redirect carried ``nid``'s
    issue into another repo — or when the issue names no repo at all (fail closed)."""
    if own_repos is None:
        return None
    landed = _landed_repo(issue)
    if landed is None:
        return error(
            "foreign-target",
            f"`{op}` could not confirm which repo {nid.canonical} lives in (the "
            "fetched issue names none), so it was not written",
            retryable=False,
            details={"reason": "unresolved", "target": nid.canonical},
        )
    return _target_refusal(own_repos, landed[0], landed[1], op)


def _alias_verdict(
    transport: Transport, owner: str, repo: str, pfx: str
) -> "ids.NormalizedId | None":
    """The alias reading of ``pfx`` against ``owner/repo``: the canonical id of
    the unique item carrying ``id:PFX``, the ``alias_collision`` error when the
    §5 uniqueness invariant broke, or ``None`` when no item carries the alias
    (the caller decides whether that is ``not_found`` or a fallback)."""
    numbers = _numbers_for_alias(transport, owner, repo, pfx)
    if len(numbers) > 1:
        return ids.NormalizedId(
            canonical=None,
            error="alias_collision",
            message=(
                f"alias {ids.alias_label(pfx)} resolves to {len(numbers)} items "
                f"in {owner}/{repo} "
                f"({', '.join(f'#{n}' for n in numbers)}) — alias uniqueness violated"
            ),
        )
    if not numbers:
        return None
    number = numbers[0]
    return ids.NormalizedId(
        canonical=f"{owner}/{repo}#{number}", owner=owner, repo=repo, number=number
    )


def _numbers_for_alias(
    transport: Transport, owner: str, repo: str, pfx: str
) -> list[int]:
    """The issue numbers carrying the ``id:PFX`` alias label (all states — a
    migrated item may be closed). Exactly one on a healthy repo (§5)."""
    issues = transport.list_issues(
        owner, repo, state="all", labels=[ids.alias_label(pfx)], per_page=100, page=1
    )
    # A labeled PR must never resolve as the aliased item (BKL-5T3J — the raw
    # issues list interleaves PRs).
    return [
        issue["number"]
        for issue in issues
        if issue.get("number") is not None and not encode.is_pull_request(issue)
    ]


# --- status (set-status: the crash-safe two-axis transition) -----------------


def set_status(
    transport: Transport,
    *,
    id_raw: str,
    target: str,
    default_owner: str | None = None,
    default_repo: tuple[str, str] | None = None,
    absorb: Absorb | None = None,
    own_repos: tuple[str, ...] | None = None,
) -> dict:
    """Idempotent, crash-safe two-axis status transition (Data Model §4 B1, CC1/M5).

    Canonical write order so a crashed client never half-writes:
      1. **state authority first** — for a *closed* target set closed +
         ``state_reason`` (that alone makes the decoded status correct even if steps
         2–3 never run); for an *open* target reopen if needed (clearing any stale
         close reason);
      2. **add** the target's ``status:`` label *before* removing any other — never a
         zero-label window (this step exists only for the open sub-states, whose one
         encoding is the label; ``open``/``shipped``/``dropped`` have no such label);
      3. remove every *other* ``status:`` label (the losers / stale sub-state).
    Each step is guarded (skipped when already satisfied), so a re-run — including
    the re-run after an injected mid-transition crash — is a no-op and converges.

    (For a closed target this reduces to state-first-then-strip-labels — there is no
    ``status:shipped``/``status:dropped`` label in the taxonomy, and the closed
    ``state_reason`` is the authority the decoder reads regardless of any transient
    label, so there is never an unreadable window. ``closed_by`` recording landed with
    #550/#564: the native timeline handle plus the ``--closed-by`` block stamp,
    Data Model §1.1 / API §2.6. It is not a flag on *this* op -- ``status`` takes
    no ``--closed-by`` -- so a caller that wants the scope recorded pairs this
    call with ``update <id> --closed-by <scope>``.)
    """
    if target not in encode.STATUS_VALUES:
        return error(
            "validation",
            f"unknown status {target!r}; expected one of {', '.join(encode.STATUS_VALUES)}",
        )

    target_state, target_reason, target_label = encode.encode_status(target)
    warnings: list[str] = []
    try:
        # A bare hand-minted PFX resolves via its id:PFX alias (a label search — I/O),
        # so resolution lives inside the transport try/except (MG1). A '#' or '/'
        # spelling does no I/O.
        nid = resolve_ref(transport, id_raw, default_owner=default_owner, default_repo=default_repo)
        if not nid.ok:
            return error(nid.error or "validation", nid.message or f"bad ID {id_raw!r}")
        refused = _target_refusal(own_repos, nid.owner, nid.repo, "status")
        if refused is not None:
            return refused
        issue = transport.get_issue(nid.owner, nid.repo, nid.number)
        refused = _landed_refusal(own_repos, issue, nid, "status")
        if refused is not None:
            return refused

        # Step 1 — move the state authority first.
        cur_state = (issue.get("state") or "open").lower()
        cur_reason = issue.get("state_reason")
        needs_state = cur_state != target_state or (
            target_state == "closed" and cur_reason != target_reason
        )
        if needs_state:
            # A close sets the reason; a (re)open clears any stale close reason.
            fields = {
                "state": target_state,
                "state_reason": target_reason if target_state == "closed" else None,
            }
            issue = transport.update_issue(nid.owner, nid.repo, nid.number, fields=fields)

        # Steps 2–3 — reconcile the status: labels toward the target: add the
        # target's label BEFORE removing any loser (never a zero-label window),
        # then strip the losers (remove is idempotent).
        present = encode.status_labels_present(encode.label_names(issue))
        to_add, to_remove = encode.reconcile_status_labels(present, target_label)
        for name in to_add:
            prov = provision.ensure_labels(transport, nid.owner, nid.repo, [name])
            warnings.extend(prov.warnings)
            transport.add_labels(nid.owner, nid.repo, nid.number, prov.applied)
        for name in to_remove:
            transport.remove_label(nid.owner, nid.repo, nid.number, name)

        issue = transport.get_issue(nid.owner, nid.repo, nid.number)
    except TransportError as exc:
        return from_transport_error(exc)
    except (OSError, json.JSONDecodeError) as exc:  # ERR-6
        log_diag(f"unexpected transport failure on status: {type(exc).__name__}")
        return error("unavailable", "the backend request failed unexpectedly")

    _mirror(absorb, issue, nid.owner, nid.repo)
    item, decode_warnings = encode.decode_item(issue, canonical_id=nid.canonical)
    warnings.extend(decode_warnings)
    return ok(item, warnings)


# --- update (field-wise edit; optimistic CAS + mass-assignment guard) ---------

# The ONLY fields `update` may write (SEC-2 allowlist). `status` goes through
# set-status; native/protected fields — `assignee` among them — are never writable
# from request input.
#
# `assignee` was reachable once, through the retired `claim` op, and its return to
# this side of the line is deliberate: prawduct no longer reads assignment as
# meaning, so writing it would be prawduct asserting something it does not itself
# consult. GitHub's UI still assigns; `working-branch` is where prawduct records
# that someone is on an item.
_UPDATE_DIRECT: tuple[str, ...] = ("title", "body")
_UPDATE_FACETS: tuple[str, ...] = ("stage", "kind", "area", "effort", "impact", "source")


# A DELIBERATE WIDENING of the SEC-2 allowlist, in two new categories rather than
# three more facets — and the split is mechanical, not stylistic.
#
# `_UPDATE_FACETS` is a label *swap*: add the new value, strip every other label
# with the same prefix. That is exactly right for `area` (exactly-one, wired to
# the title) and exactly wrong for both new shapes. `tags` is the one facet that
# accumulates, so a swap would silently make setting a second tag remove the
# first; `affected` and `working-branch` are body-block fields, so routing them
# through the facet loop would write `affected:…` labels for data that has no
# label representation at all.
#
# Every field a caller may write still passes one allowlist check, which is the
# property SEC-2 rests on: reject off-list keys rather than ignoring them, so a
# mass-assignment attempt or a caller typo surfaces instead of being dropped.
_UPDATE_MULTI_FACETS: tuple[str, ...] = ("tags",)
_UPDATE_BLOCK_FIELDS: tuple[str, ...] = ("affected", "working-branch")

#: Domain field name → the `prawduct:` block key that carries it. The block's
#: keys are snake_case throughout and are additive-only-forever (Data Model §7),
#: so `working-branch` keeps its kebab spelling on the CLI and gets its snake one
#: in the body; this mapping is the single place the two meet on the write side
#: (`encode.Block.working_branch` is its read-side twin).
_BLOCK_KEY: dict[str, str] = {"affected": "affected", "working-branch": "working_branch"}


def _prepare_new_fields(fields: dict):
    """Validate ``affected`` / ``tags`` / ``working-branch`` offline.

    Returns ``(block_values, desired_tags, working_ref)`` or an **error
    envelope**. ``block_values`` maps each named block field to its formatted
    value (``None`` = clear the key); ``desired_tags`` is the whole intended tag
    set or ``None`` when the caller did not name ``tags``; ``working_ref`` is the
    parsed ``(owner, repo, branch)`` whose pushed-ness still has to be asked of
    the provider, or ``None``.

    ``None`` means *not named* everywhere here and an empty value means *clear* —
    the two are never conflated, because conflating them is how "unset this
    field" becomes a silent no-op.
    """
    block_values: dict[str, str | None] = {}
    working_ref: tuple[str, str, str] | None = None

    if "affected" in fields:
        entries, message = encode.validate_affected(encode.parse_list(fields["affected"] or ""))
        if message:
            return error("validation", message, details={"field": "affected"})
        block_values["affected"] = encode.format_list(entries) if entries else None

    if "working-branch" in fields:
        raw = (fields["working-branch"] or "").strip()
        if not raw:
            block_values["working-branch"] = None
        else:
            parsed = encode.parse_working_branch(raw)
            if parsed is None:
                return error(
                    "validation",
                    f"`working-branch` must be repo-qualified as owner/repo@branch "
                    f"(got {raw!r}) — the backlog repo and the code repo are not "
                    "necessarily the same one, so a bare branch name names nothing.",
                    details={"field": "working-branch"},
                )
            working_ref = parsed
            block_values["working-branch"] = raw

    desired_tags: list[str] | None = None
    if "tags" in fields:
        tags, message = encode.validate_tags(encode.parse_list(fields["tags"] or ""))
        if message:
            return error("validation", message, details={"field": "tags"})
        desired_tags = tags

    return block_values, desired_tags, working_ref


# The editorial block fields `update` may write — metadata whose value is a
# human/agent judgment about the item and which GitHub has no native slot for.
# Before these existed the block was **write-once at import** for them, so the
# skill's own instructions to set `refs:` / `closed-by:` named writes no exposed
# op could perform, and `--body` looked like it worked because
# `_body_update_preserving_block` re-appends the OLD block by design.
#
# Deliberately NOT writable, each for a different reason — this list is the
# extension of the SEC-2 guard, not a hole in it:
#   `added`                     native `created_at` already answers it, unforgeably;
#                               a creation date is never updated.
#   `id_aliases` `v`            identity and schema version — permanent-alias loss
#                               is the MG2 footgun the block exists to prevent.
#   `original_title/_body`      write-once migration provenance (MG6).
#   `automated` `worker`        the unattended-actor marker; caller-settable
#                               attribution is exactly the SEC-6 forgery it guards.
#   `provenance`                self-asserted, untrusted-until-triaged (Security §5).
#   `claimed_at` `related`      owned by link/unlink and merge — a bare field write
#   `superseded_by`             would bypass their invariants (edge symmetry, redirect).
#   `verified` `attachments`    structured values, not free text; no flag shape yet.
#   `reviewed`                  has no consumer: the stale-items sweep takes its date
#                               from native `updated_at` (#550 scope reshape 2026-08-07),
#                               so a second, forgeable copy would answer nothing.
#
# `closed-by` is HYPHENATED because that is what 149 live items spell and zero
# spell `closed_by`; the data-model's prose is what gets corrected, not the data.
# An empty value CLEARS a field — an expired `revisit:` has to be removable — so
# these are valued flags, never booleans.
_UPDATE_BLOCK: tuple[str, ...] = ("refs", "revisit", "closed-by")

# `closed-by` names what shipped an item in one of three validated forms (BL2) —
# the unit's identity, its PR, or the release — never free text: a back-reference
# a reader cannot follow is one nobody can check, and the old free-text field
# collected branch names that stop resolving the day the branch is deleted.
CLOSED_BY_SCOPE_PREFIX = "scope:"
# The PR form is forge-neutral: a number (`123`, `#123`, `PR 123`) or ANY
# absolute http(s) link to it. `closed-by` is validated on the markdown backend
# too, so a GitLab `/-/merge_requests/N` or Bitbucket `/pull-requests/N` URL is
# as followable as GitHub's `/pull/N`; what is refused is text with no handle.
_CLOSED_BY_PR_RE = re.compile(r"(?:#|[Pp][Rr] ?)?[1-9][0-9]*|https?://[^/\s]+(?:/\S*)?")
_CLOSED_BY_RELEASE_RE = re.compile(r"v?[0-9]+\.[0-9]+\.[0-9]+(?:[-+][0-9A-Za-z.-]+)?")
CLOSED_BY_FORMS = (
    "`scope:<slug>` naming a unit this repo declares (a live or archived plan, or a "
    "change fragment), a PR number or URL (`123`, `#123`, `PR 123`, or any "
    "`https://` link to it), "
    "or a release tag (`v3.7.2`)"
)


def closed_by_value(raw: str, scope_known: Callable[[str], bool | None] | None) -> "tuple[str, str | None] | dict":
    """``(value to store, warning)`` for a ``closed-by`` write, or an error envelope.

    ``scope_known(slug)`` answers whether the repo declares that unit — ``None``
    from it, or no callable at all, means the question cannot be answered here,
    and a ``scope:`` that cannot be checked is refused rather than stored
    unchecked: WU2 is that the identity is validated where it is written.

    A bare slug that IS a known scope is the one tolerated variant. It names
    exactly one unit, it is the spelling every instruction asked for before this
    form existed, and refusing it would fail every close those instructions
    produce. It is stored as ``scope:<slug>`` and the result says so, so the
    field has one spelling from here on. A bare word that is not a known scope —
    a branch name, a chunk id — is refused with the three forms.
    """
    from .. import change_fragments  # noqa: PLC0415 — lazy: only a closed-by write needs the slug rule

    value = raw.strip()
    if value.startswith(CLOSED_BY_SCOPE_PREFIX):
        slug = value[len(CLOSED_BY_SCOPE_PREFIX):]
        if not change_fragments.is_scope(slug):
            return error(
                "validation",
                f"`closed-by: {value}` — {slug!r} is not a scope slug; `closed-by` takes "
                f"{CLOSED_BY_FORMS}",
                details={"field": "closed-by"},
            )
        known = scope_known(slug) if scope_known is not None else None
        if known is None:
            return error(
                "validation",
                f"`closed-by: {value}` cannot be checked — this repo's plans and change "
                "record could not be read — so it is not written",
                details={"field": "closed-by"},
            )
        if not known:
            return error(
                "validation",
                f"`closed-by: {value}` names no unit this repo declares — no live or "
                "archived plan and no change fragment has that scope. Use the unit's own "
                "`scope:` exactly as its plan or fragment spells it.",
                details={"field": "closed-by"},
            )
        return value, None
    if _CLOSED_BY_PR_RE.fullmatch(value) or _CLOSED_BY_RELEASE_RE.fullmatch(value):
        return value, None
    if change_fragments.is_scope(value) and scope_known is not None and scope_known(value):
        return (
            f"{CLOSED_BY_SCOPE_PREFIX}{value}",
            f"`closed-by: {value}` was stored as `{CLOSED_BY_SCOPE_PREFIX}{value}` — the "
            "validated form of a unit's identity",
        )
    return error(
        "validation",
        f"`closed-by: {value}` is free text; it takes {CLOSED_BY_FORMS}",
        details={"field": "closed-by"},
    )


def update_item(
    transport: Transport,
    *,
    id_raw: str,
    fields: dict,
    expected_updated_at: str | None = None,
    default_owner: str | None = None,
    default_repo: tuple[str, str] | None = None,
    absorb: Absorb | None = None,
    own_repos: tuple[str, ...] | None = None,
    scope_known: Callable[[str], bool | None] | None = None,
) -> dict:
    """Field-wise edit with optimistic CAS (CC2) and a mass-assignment guard (SEC-2).

    Writes **only** the documented item fields the caller named — ``title``,
    ``body``, the soft-enum facets (``stage``/``kind``/``area``/``effort``/
    ``impact``/``source``), the multi-valued ``tags``, the block-authoritative
    ``affected`` / ``working-branch``, and the editorial block fields in
    :data:`_UPDATE_BLOCK` (``refs``/``revisit``/``closed-by``). ``status`` goes
    through set-status, and ``assignee`` is not writable at all; any other key — a
    native/protected field
    (``node_id``, ``number``, ``state``, ``history``), an ``automated:`` marker,
    foreign attribution — is **rejected**, never written from request input
    (attribution comes only from the API identity). When ``expected_updated_at``
    is supplied, a live ``updated_at`` mismatch returns a **retryable
    ``conflict``** (the lost-update guard) so the caller re-reads and retries.

    ``tags`` sets the **whole** tag set (missing ones added, absent ones stripped)
    rather than appending, because that is the only semantics under which a
    caller can *remove* a tag; ``tags=`` clears them. ``affected=``,
    ``working-branch=`` and each of the editorial block flags likewise clear
    their block keys.

    ``closed-by`` is validated by :func:`closed_by_value` against
    ``scope_known`` — the running repo's answer to "is this a unit", which only a
    caller holding the project directory can give (the CLI passes it).
    """
    if not fields:
        return error("validation", "update requires at least one field to change")
    # SEC-2 — reject any field off the allowlist. Reject (not silently ignore) so a
    # mass-assignment attempt or a caller typo is surfaced, never quietly dropped.
    allowed = (
        set(_UPDATE_DIRECT)
        | set(_UPDATE_FACETS)
        | set(_UPDATE_MULTI_FACETS)
        | set(_UPDATE_BLOCK_FIELDS)
        | set(_UPDATE_BLOCK)
    )
    rejected = sorted(key for key in fields if key not in allowed)
    if rejected:
        return error(
            "validation",
            f"update cannot write field(s) {rejected}; writable fields are {sorted(allowed)}",
            details={"rejected": rejected},
        )
    # The allowlist above guards which KEYS a caller may name; this guards what
    # their VALUES expand into. Block values are free text and land in a
    # line-based format, so without this a legal key smuggles forbidden siblings
    # (`--refs $'a\nautomated: true'`) straight past the allowlist that just ran.
    for key in _UPDATE_BLOCK:
        if key in fields:
            bad = encode.check_block_value(key, fields[key])
            if bad:
                return error("validation", bad, details={"field": key})
    # What the value MEANS, after what it can expand into: `closed-by` is a
    # reference in one of three forms (BL2), checked offline like the rest so a
    # refusal costs no round-trip. An empty value still clears the field.
    closed_by_note: str | None = None
    if fields.get("closed-by"):
        resolved = closed_by_value(fields["closed-by"], scope_known)
        if isinstance(resolved, dict):
            return resolved
        fields = {**fields, "closed-by": resolved[0]}
        closed_by_note = resolved[1]
    # The sibling route: `--body` is caller text that lands in the same body an
    # unterminated fence can turn into block fields. Guarding the flags but not
    # this would leave the identical forgery one flag to the left.
    if "body" in fields:
        bad = encode.check_body_text(fields["body"])
        if bad:
            return error("validation", bad, details={"field": "body"})

    # The §1 title rules block on the title BEING WRITTEN — not on the issue's
    # resulting title (owner ruling 2026-08-06). Checked before any I/O: a
    # refusal should cost no round-trip.
    #
    # The narrow scope is load-bearing, not a softening. An AGENT is at this
    # write — nothing automated calls `update` — so gating every field on the
    # stored title would not block the ~11% of live issues that predate the rule;
    # it would make an agent silently RETITLE them to get past the gate, one at a
    # time, as a side effect of archiving them, with none of the aggregate owner
    # approval the import scrub keeps. That breaches the norm's own
    # `Retroactivity: contain` — the containment boundary is the write path —
    # and it is the confirmation-fatigue shape `security-model.md` rejects.
    if "title" in fields:
        refusal = _title_refusal(fields["title"] or "")
        if refusal is not None:
            return refusal

    # Same discipline for the three new fields: everything decidable without the
    # network is decided here, so a malformed value costs no round-trip. The one
    # question that cannot be answered offline — is this branch actually pushed —
    # waits until the transport try below.
    prepared = _prepare_new_fields(fields)
    if isinstance(prepared, dict):
        return prepared
    block_values, desired_tags, working_ref = prepared

    # Facet values too: the facet loop below runs after the title/body PATCH, so a
    # value refused there would leave the item half-updated.
    warnings: list[str] = [closed_by_note] if closed_by_note else []
    for facet in _UPDATE_FACETS:
        if facet in fields:
            check = encode.check_enum(facet, fields[facet])
            if not check.ok:
                return error("validation", check.message or f"invalid {facet}", details={"field": facet})
            if check.warning:
                warnings.append(check.warning)

    try:
        # A bare hand-minted PFX resolves via its id:PFX alias inside the transport
        # try (a label search — I/O); a '#' or '/' spelling does no I/O (MG1).
        nid = resolve_ref(transport, id_raw, default_owner=default_owner, default_repo=default_repo)
        if not nid.ok:
            return error(nid.error or "validation", nid.message or f"bad ID {id_raw!r}")
        refused = _target_refusal(own_repos, nid.owner, nid.repo, "update")
        if refused is not None:
            return refused
        issue = transport.get_issue(nid.owner, nid.repo, nid.number)
        refused = _landed_refusal(own_repos, issue, nid, "update")
        if refused is not None:
            return refused

        # CC2 — optimistic CAS on updated_at (only when the caller supplied one).
        if expected_updated_at is not None and issue.get("updated_at") != expected_updated_at:
            return error(
                "conflict",
                "the item changed since you last read it; re-fetch and retry",
                details={
                    "expected_updated_at": expected_updated_at,
                    "actual_updated_at": issue.get("updated_at"),
                },
            )

        # The pushed-ref check (Cache Spec §3): `working-branch` names a branch
        # another agent can go and look at, so an unpublished one is an invisible
        # claim of the item — the single failure the field exists to prevent. Asked before the
        # PATCH so a refusal leaves the item untouched.
        if working_ref is not None:
            branch_owner, branch_repo, branch_name = working_ref
            if not transport.branch_exists(branch_owner, branch_repo, branch_name):
                return error(
                    "validation",
                    f"`working-branch` must name a PUSHED branch, and "
                    f"{branch_owner}/{branch_repo}@{branch_name} is not on the remote. "
                    "Push the branch, then set the field — do not rename the branch or "
                    "point the field at a different one to get past this.",
                    details={"repo": f"{branch_owner}/{branch_repo}", "branch": branch_name},
                )

        # Direct fields — one PATCH; labels are untouched by this. A body edit
        # preserves the existing prawduct: block (block-authoritative fields live
        # only in the body — Data Model §2); other direct fields pass through.
        patch: dict = {k: fields[k] for k in _UPDATE_DIRECT if k in fields and k != "body"}
        # The block-authoritative fields ride the SAME body, layered on top of any
        # `--body` edit in this call rather than beside it: two `patch["body"]`
        # writers would mean the last one wins and the other's edit is lost.
        new_body = None
        if "body" in fields:
            new_body = _body_update_preserving_block(issue.get("body") or "", fields["body"])
        for name, value in block_values.items():
            base = new_body if new_body is not None else (issue.get("body") or "")
            new_body = encode.upsert_block_field(base, _BLOCK_KEY[name], value)
        # The editorial fields compose into the same chain, in the same order and
        # for the same reason. Empty value → clear the field outright rather than
        # write an empty one, so an expired `revisit:` can be removed, not blanked.
        for key in [k for k in _UPDATE_BLOCK if k in fields]:
            base = new_body if new_body is not None else (issue.get("body") or "")
            new_body = encode.upsert_block_field(base, key, fields[key] or None)
        # A caller who PASTES a block into `--body` is editing it, and that edit is
        # discarded: `_body_update_preserving_block` strips what they wrote and
        # re-appends the stored block. Silently, before this — the operator got
        # `ok`, the field they had just deleted was still there, and nothing said
        # so. That is how a stale `superseded_by` survives a deliberate removal,
        # and `resolve_redirect` walks it on every resolve, so the lookup keeps
        # landing on the wrong item.
        #
        # **Compared against the FINAL block, not the stored one**, because the
        # flags layer on above and can land the very edit the paste asked for:
        # `update <id> --body "<…refs: b…>" --refs b` gets what it wanted, and
        # reporting it discarded would be a false alarm — the fastest way to teach
        # a reader to skip the notice that matters.
        #
        # Only a pasted block is reported. A body with NO block is genuinely
        # ambiguous — "I deleted it" and "I never included it" are the same text —
        # so it is left alone rather than warned about on every ordinary body edit.
        if "body" in fields:
            pasted = encode.merge_all_block_fields(fields["body"])
            if pasted:
                final = encode.merge_all_block_fields(
                    new_body if new_body is not None else (issue.get("body") or "")
                )
                differing = sorted(
                    k for k in set(pasted) | set(final) if pasted.get(k) != final.get(k)
                )
                if differing:
                    warnings.append(
                        "block fields are not editable through `--body` — your pasted "
                        f"block asked for {', '.join(differing)} and the write did not "
                        "land it. Edit block fields with their own flags "
                        "(`--refs`, `--revisit`, `--closed-by`); `superseded_by` is "
                        "owned by `merge` and has no inverse yet, so clearing one still "
                        "needs a direct edit at the provider."
                    )
        # Only PATCH a body that actually changed — clearing a field that was
        # never set would otherwise spend a write and bump `updated_at`, and that
        # stamp is not inert: it is the sync watermark and the CAS comparand, so a
        # no-op write makes the item look edited to every later reader.
        if new_body is not None and new_body != (issue.get("body") or ""):
            patch["body"] = new_body
        # #322 — a stage change swaps the label and nothing else, so prose that
        # justifies the OLD stage is left contradicting the field. Advisory only:
        # the data plane does not rewrite prose, and a historical mention is legitimate.
        if "stage" in fields:
            old_stage = encode.facet_value(encode.label_names(issue), "stage")
            if old_stage and old_stage.casefold() != str(fields["stage"]).casefold():
                final_body = new_body if new_body is not None else (issue.get("body") or "")
                mentions = encode.stage_mentions(final_body, old_stage)
                if mentions:
                    line_no, text = mentions[0]
                    warnings.append(
                        f"body still describes stage `{old_stage}` — e.g. line {line_no}: "
                        f"\"{text[:80]}\". Reconcile it in the same call with `--body`."
                    )
        if patch:
            issue = transport.update_issue(nid.owner, nid.repo, nid.number, fields=patch)

        # Facet edits — each is a label swap (add the new value before removing the
        # old, same never-empty-window discipline as set-status). Facets are
        # independent prefixes, so each reads its own present set off `issue`.
        for facet in _UPDATE_FACETS:
            if facet not in fields:
                continue
            value = fields[facet]
            new_label = f"{facet}:{value}"
            # Case-insensitive throughout, as GitHub is: `area:Docs` already IS
            # `area:docs`, and removing it as an "old" value strips the new one.
            present = encode.facet_labels(encode.label_names(issue), facet)
            if new_label.casefold() not in {n.casefold() for n in present}:
                prov = provision.ensure_labels(transport, nid.owner, nid.repo, [new_label])
                warnings.extend(prov.warnings)
                transport.add_labels(nid.owner, nid.repo, nid.number, prov.applied)
            for old in present:
                if old.casefold() != new_label.casefold():
                    transport.remove_label(nid.owner, nid.repo, nid.number, old)

        # Tags — a set reconciliation, not a swap. `desired_tags` is the whole
        # intended set, so what is missing is added and what is absent is
        # stripped; that is the only shape under which a caller can remove one.
        # Add before remove, the same never-empty-window discipline as above.
        if desired_tags is not None:
            prefix = f"{encode.TAG_FACET}:"
            present_tags = encode.facet_labels(encode.label_names(issue), encode.TAG_FACET)
            wanted = [f"{prefix}{value}" for value in desired_tags]
            present_folded = {n.casefold() for n in present_tags}
            wanted_folded = {n.casefold() for n in wanted}
            to_add = [name for name in wanted if name.casefold() not in present_folded]
            if to_add:
                prov = provision.ensure_labels(transport, nid.owner, nid.repo, to_add)
                warnings.extend(prov.warnings)
                transport.add_labels(nid.owner, nid.repo, nid.number, prov.applied)
            for old in present_tags:
                if old.casefold() not in wanted_folded:
                    transport.remove_label(nid.owner, nid.repo, nid.number, old)

        issue = transport.get_issue(nid.owner, nid.repo, nid.number)
    except TransportError as exc:
        return from_transport_error(exc)
    except (OSError, json.JSONDecodeError) as exc:  # ERR-6
        log_diag(f"unexpected transport failure on update: {type(exc).__name__}")
        return error("unavailable", "the backend request failed unexpectedly")

    _mirror(absorb, issue, nid.owner, nid.repo)
    item, decode_warnings = encode.decode_item(issue, canonical_id=nid.canonical)
    warnings.extend(decode_warnings)

    # An update that did NOT write a title still REPORTS a stored title that fails
    # §1 — advisory, never blocking (see the ruling above). Advice failing soft is
    # not advice failing silent: the finding names the rule, and the line beside it
    # names the consequence, so a reader is not left inferring whether this write
    # quietly fixed the title. It did not, deliberately.
    #
    # Accrued BEFORE `ok()`, which snapshots the list — appending afterwards
    # reaches nobody. (Found by the test below, which is the third time on this
    # branch that enriching one exit path missed the constructor building it.)
    stored_findings: list = []
    if "title" not in fields:
        stored_findings = issuefmt.lint_title((issue.get("title") or "").strip())
        if stored_findings:
            warnings.append(
                f"this item's stored title does not conform to the issue standard §1 "
                f"({', '.join(f.rule for f in stored_findings)}) — NOT changed by this update; "
                "retitle it deliberately with `update <id> title=...` if it matters"
            )

    # A body this call WROTE is audited exactly as `file` audits one — WARN-only,
    # against the human text and the labels as they now stand. A body it did not
    # write is not reported on, for the same containment reason as the stored
    # title above. When the body was written `lint` is always present, so `[]`
    # reads as "checked and clean" and an absent `lint` as "not checked".
    body_findings: list | None = None
    if "body" in fields:
        body_findings = issuefmt.lint_body(
            encode.strip_block(issue.get("body")), encode.label_names(issue)
        )

    result = ok(item, warnings)
    if stored_findings or body_findings is not None:
        result["lint"] = [f.as_dict() for f in stored_findings + (body_findings or [])]
    return result


# --- comment -----------------------------------------------------------------


def comment_item(
    transport: Transport,
    *,
    id_raw: str,
    body: str,
    default_owner: str | None = None,
    default_repo: tuple[str, str] | None = None,
    own_repos: tuple[str, ...] | None = None,
) -> dict:
    """Add a native, attributed comment (DM5). Not idempotent. Attribution is the
    **API identity** (GitHub stamps the authenticated user), never caller-supplied.

    With ``own_repos`` set, the issue is read before the comment is posted, so a
    transfer redirect into another repo is refused rather than followed (#1013).
    """
    if not body or not body.strip():
        return error("validation", "comment body is required")
    try:
        # A bare hand-minted PFX resolves via its id:PFX alias inside the transport
        # try (a label search — I/O); a '#' or '/' spelling does no I/O (MG1).
        nid = resolve_ref(transport, id_raw, default_owner=default_owner, default_repo=default_repo)
        if not nid.ok:
            return error(nid.error or "validation", nid.message or f"bad ID {id_raw!r}")
        refused = _target_refusal(own_repos, nid.owner, nid.repo, "comment")
        if refused is not None:
            return refused
        if own_repos is not None:
            issue = transport.get_issue(nid.owner, nid.repo, nid.number)
            refused = _landed_refusal(own_repos, issue, nid, "comment")
            if refused is not None:
                return refused
        comment = transport.create_comment(nid.owner, nid.repo, nid.number, body=body)
    except TransportError as exc:
        return from_transport_error(exc)
    except (OSError, json.JSONDecodeError) as exc:  # ERR-6
        log_diag(f"unexpected transport failure on comment: {type(exc).__name__}")
        return error("unavailable", "the backend request failed unexpectedly")

    data = {
        "id": comment.get("id"),
        "item": nid.canonical,
        "url": comment.get("html_url"),
        "actor": (comment.get("user") or {}).get("login"),
    }
    return ok(data)


# --- link / unlink (typed relationship edges) --------------------------------

# The typed edges `link`/`unlink` set (API §2.3). `blocks`/`blocked-by` are native
# dependencies (so a blocker is queryable — DM3, the ready-work predicate);
# `parent`/`child` are native sub-issues; `related` has no native GitHub edge, so
# it lives in the block as a `related: [ids]` list (block-authoritative, Data
# Model §2 — parallel to `id_aliases`).
_EDGE_TYPES: tuple[str, ...] = ("blocks", "blocked-by", "parent", "child", "related")
_NATIVE_EDGES: frozenset[str] = frozenset(("blocks", "blocked-by", "parent", "child"))


def _pull_request_refusal(transport: Transport, edge: str, ends) -> dict | None:
    """Explain a native edge GitHub refused to CREATE because an end is a pull request.

    GitHub's dependency and sub-issue endpoints relate issues only, and answer a
    pull request at either end with a bare 422 that names neither the end nor the
    reason. The ends are read only after that refusal, so a link that succeeds
    pays nothing. ``None`` when no end is a pull request, or one cannot be read
    for any reason: the caller then keeps GitHub's own refusal rather than
    guessing at a cause. Only ``link`` calls this; removing an edge to a pull
    request has not been seen to fail, and advice to link something would not
    fit an ``unlink``."""
    for end in ends:
        try:
            landed = transport.get_issue(end.owner, end.repo, end.number)
        except (TransportError, OSError, json.JSONDecodeError):
            return None
        if encode.is_pull_request(landed):
            kind = "dependencies" if edge in ("blocks", "blocked-by") else "sub-issues"
            return error(
                "validation",
                f"{end.canonical} is a pull request, and GitHub's {kind} relate issues "
                f"only — use `--edge related`, or link the issue the pull request resolves",
            )
    return None


def link(
    transport: Transport,
    *,
    id_raw: str,
    edge: str,
    target_raw: str,
    default_owner: str | None = None,
    default_repo: tuple[str, str] | None = None,
    absorb: Absorb | None = None,
    own_repos: tuple[str, ...] | None = None,
) -> dict:
    """Set a typed edge from an item to a target (idempotent). ``edge`` is one of
    ``blocks``/``blocked-by``/``parent``/``child``/``related``. Either endpoint may
    be a hand-minted ``PFX`` alias, resolved against ``default_repo`` (``--repo``).
    With ``own_repos`` set, both endpoints must be this repo's own (#1013)."""
    return _mutate_edge(
        transport, id_raw, edge, target_raw, default_owner, default_repo,
        add=True, absorb=absorb, own_repos=own_repos,
    )


def unlink(
    transport: Transport,
    *,
    id_raw: str,
    edge: str,
    target_raw: str,
    default_owner: str | None = None,
    default_repo: tuple[str, str] | None = None,
    absorb: Absorb | None = None,
    own_repos: tuple[str, ...] | None = None,
) -> dict:
    """Clear a typed edge from an item to a target (idempotent)."""
    return _mutate_edge(
        transport, id_raw, edge, target_raw, default_owner, default_repo,
        add=False, absorb=absorb, own_repos=own_repos,
    )


def _mutate_edge(
    transport: Transport,
    id_raw: str,
    edge: str,
    target_raw: str,
    default_owner: str | None,
    default_repo: tuple[str, str] | None,
    *,
    add: bool,
    absorb: Absorb | None = None,
    own_repos: tuple[str, ...] | None = None,
) -> dict:
    if edge not in _EDGE_TYPES:
        return error(
            "validation",
            f"unknown edge {edge!r}; expected one of {', '.join(_EDGE_TYPES)}",
        )
    try:
        nid = resolve_ref(
            transport, id_raw, default_owner=default_owner, default_repo=default_repo
        )
        if not nid.ok:
            return error(nid.error or "validation", nid.message or f"bad ID {id_raw!r}")
        tid = resolve_ref(
            transport, target_raw, default_owner=default_owner, default_repo=default_repo
        )
        if not tid.ok:
            return error(
                tid.error or "validation", tid.message or f"bad target ID {target_raw!r}"
            )
        if nid.canonical == tid.canonical:
            return error("validation", "an item cannot be linked to itself")
        # BOTH endpoints must be this repo's own: whichever side the edge is
        # written on, GitHub surfaces a native edge (and a `related` ref's
        # cross-reference) on the other issue too.
        verb = "link" if add else "unlink"
        for end in (nid, tid):
            refused = _target_refusal(own_repos, end.owner, end.repo, verb)
            if refused is not None:
                return refused
        if own_repos is not None:
            for end in (nid, tid):
                landed = transport.get_issue(end.owner, end.repo, end.number)
                refused = _landed_refusal(own_repos, landed, end, verb)
                if refused is not None:
                    return refused

        if edge in _NATIVE_EDGES:
            try:
                if edge == "blocked-by":
                    _dep(transport, nid, tid, add=add)
                elif edge == "blocks":
                    # A blocks B ⇔ B is blocked-by A.
                    _dep(transport, tid, nid, add=add)
                elif edge == "parent":
                    # target is the parent ⇒ this item is target's sub-issue.
                    _sub(transport, tid, nid, add=add)
                else:  # child
                    _sub(transport, nid, tid, add=add)
            except TransportError as exc:
                if not add or exc.code != "validation":
                    raise
                refused = _pull_request_refusal(transport, edge, (nid, tid))
                if refused is None:
                    raise
                return refused
        else:  # related — block-list machinery
            # The ONLY edge the cache holds anything for. `blocks`/`blocked-by`
            # and `parent`/`child` are native GitHub edges with no column and no
            # index here — `pick` reads dependencies live, permanently — so
            # mirroring them would be mirroring nothing. `related` lives in the
            # body block, which the store does hold and index.
            #
            # Two independent body writes, owned by this one call so the edge can
            # never be visible from one end only (#835). The source goes first and
            # is mirrored before the target is attempted, so a target failure
            # leaves the cache true to what actually landed.
            written = _related(transport, nid, tid.canonical, add=add)
            if written is not None:
                _mirror(absorb, written, nid.owner, nid.repo)
            try:
                written = _related(transport, tid, nid.canonical, add=add)
            except TransportError as exc:
                return _related_target_failed(exc, nid, tid, add=add)
            except (OSError, json.JSONDecodeError) as exc:  # ERR-6
                log_diag(
                    f"unexpected transport failure on {verb} (target side): {type(exc).__name__}"
                )
                return _related_target_failed(
                    TransportError(
                        "unavailable", "the backend request failed unexpectedly"
                    ),
                    nid, tid, add=add,
                )
            if written is not None:
                _mirror(absorb, written, tid.owner, tid.repo)
    except TransportError as exc:
        return from_transport_error(exc)
    except (OSError, json.JSONDecodeError) as exc:  # ERR-6
        verb = "link" if add else "unlink"
        log_diag(f"unexpected transport failure on {verb}: {type(exc).__name__}")
        return error("unavailable", "the backend request failed unexpectedly")

    data = {"item": nid.canonical, "edge": edge, "target": tid.canonical, "linked": add}
    if edge == "related":
        data["target_written"] = True
    return ok(data)


def _related_target_failed(
    exc: TransportError, nid, tid, *, add: bool
) -> dict:
    """The ``related`` target write failed **after** the source side was done.

    Never silent, and the shape depends on whether a retry can ever succeed:

    * **Retryable** (``rate_limited``, ``unavailable``, ``conflict``): an error
      envelope, because the edge is half-present and a retry-driver must see it.
      ``details`` carries ``partial: true`` with the ``written`` side and the
      ``unwritten`` one. A replay is safe and completes only the missing side,
      since each side is idempotent on its own.
    * **Permanent** (``auth``, ``not_found``, ``validation`` — typically a
      cross-repo target this identity cannot write): ``ok`` with
      ``data.target_written: false`` and a warning. Retrying would fail forever,
      and failing the call would make ``related`` links from a product to an
      upstream issue unusable; the source side is still useful.

    The source write is never rolled back: a rollback is a third write that can
    itself fail, and either half-state is repairable by replaying the call."""
    if exc.retryable:
        details = dict(exc.details)
        details.update({"partial": True, "written": nid.canonical, "unwritten": tid.canonical})
        verb = "recorded on" if add else "removed from"
        return error(
            exc.code,
            f"{exc.message}; `related` was {verb} {nid.canonical} only — "
            f"re-run the same command to complete {tid.canonical}",
            retryable=True,
            details=details,
        )
    verb = "recorded on" if add else "removed from"
    return ok(
        {
            "item": nid.canonical,
            "edge": "related",
            "target": tid.canonical,
            "linked": add,
            "target_written": False,
        },
        [
            f"`related` {verb} {nid.canonical} only — {tid.canonical} is not "
            f"writable by this identity ({exc.code})"
        ],
    )


def _dep(transport: Transport, blocked, blocker, *, add: bool) -> None:
    """Add/remove a native dependency: ``blocked`` is blocked-by ``blocker``."""
    fn = transport.add_blocked_by if add else transport.remove_blocked_by
    fn(
        blocked.owner,
        blocked.repo,
        blocked.number,
        blocker_owner=blocker.owner,
        blocker_repo=blocker.repo,
        blocker_number=blocker.number,
    )


def _sub(transport: Transport, parent, child, *, add: bool) -> None:
    """Add/remove a native sub-issue edge: ``child`` under ``parent``."""
    fn = transport.add_sub_issue if add else transport.remove_sub_issue
    fn(
        parent.owner,
        parent.repo,
        parent.number,
        child_owner=child.owner,
        child_repo=child.repo,
        child_number=child.number,
    )


def _related(transport: Transport, nid, target_canonical: str, *, add: bool) -> dict | None:
    """Add/remove a ``related`` ref in the item's block list (no native edge).

    Returns the **updated issue** when a write happened, else ``None`` — an
    idempotent no-op has nothing for a caller to mirror, and returning the
    unchanged issue would make one look like a write."""
    issue = transport.get_issue(nid.owner, nid.repo, nid.number)
    # Read through the WRITER's view, not `parse_block`'s. The write below
    # merges every block, but a value computed from a last-block-wins read would
    # then overwrite the merged-in earlier one — so a body whose EARLIER block
    # carries `related` and whose later block does not would lose those edges,
    # silently, the same shape the writers were just fixed for. Reading and
    # writing may disagree (`parse_block` says why); a read-modify-WRITE may not
    # disagree with itself.
    fields = encode.merge_all_block_fields(issue.get("body"))
    current = set(encode.parse_list(fields.get("related")))
    if add:
        current.add(target_canonical)
    else:
        current.discard(target_canonical)
    value = encode.format_list(sorted(current)) if current else None
    old_body = issue.get("body") or ""
    new_body = encode.upsert_block_field(old_body, "related", value)
    if new_body == old_body:
        return None
    return transport.update_issue(nid.owner, nid.repo, nid.number, fields={"body": new_body})


# --- alias self-heal (id:PFX label ↔ block id_aliases drift) -----------------
#
# The permanent ``id:PFX`` label is both the read-resolution key and the import
# skip-authority, but a human can delete a per-issue label. The block
# ``id_aliases`` field is the durable record of the same alias, so it is the
# recovery source: this scan pairs every block-recorded PFX with the issue that
# carries it, letting the importer skip-not-duplicate (``migrate._find_issues_by_key``)
# and ``reconcile-labels`` restore a deleted label — both keyed off one scan.


def iter_alias_issues(transport: Transport, owner: str, repo: str):
    """Yield ``(number, pfxs, label_names, status)`` for every issue in the repo (all
    states, paginated): ``pfxs`` are the well-formed hand-minted ids recorded in the
    body block ``id_aliases``; ``label_names`` are the issue's current label names
    (so a caller can tell whether the matching ``id:PFX`` label is present); ``status``
    is the **decoded** status. Raises ``TransportError`` on a transport failure
    (caught at each caller's boundary), including a page-cap trip — an alias scan
    that stopped early would report an existing item as missing, which is the
    opposite of the skip-not-duplicate guarantee it exists to provide.

    **Why the decoded status and not the raw ``state``.** The completeness gate has
    to answer "is this item on the target *at the status the source says it should
    be*", and reconstructing that from ``state`` means re-implementing the decoder's
    rules — closed + ``state_reason``, open sub-state labels — at a second site,
    where they can drift from :func:`encode.decode_status`. Yielding it costs
    nothing: this scan already fetches with ``state="all"`` and already parses each
    body, so the state and labels the decode needs are in hand and were previously
    discarded. Decode advisories (a torn or unrecognized encoding) are *not*
    surfaced here — this is a coverage scan, not a decoder audit, and the decode
    fails open to a safe value by design.

    **An issue carrying ``superseded_by`` is skipped entirely.** A redirected
    issue is not an independent claimant of the id: the redirect already encodes
    "this is not the authoritative record", and every consumer of this scan wants
    the authoritative one. Without the skip, ``merge`` — which upserts
    ``superseded_by`` on the loser and closes it, but never strips its
    ``id_aliases`` entry — left the pair still recording one PFX at two
    disagreeing statuses, so the completeness gate's ``duplicate_alias`` list
    survived the very remedy the gate prescribed for it, and the cutover could
    not proceed (#534). The other two consumers want the skip for the same
    reason: the alias-label restorer would otherwise re-add a label to a
    redirected loser, and the import's skip-authority would key the item to it
    rather than to the survivor.
    """
    issues = paginate(
        lambda page, size: transport.list_issues(
            owner, repo, state="all", per_page=size, page=page
        ),
        what="alias scan",
    )
    for issue in issues:
        if encode.is_pull_request(issue):
            continue  # PRs interleave the raw issues list (BKL-5T3J)
        number = issue.get("number")
        if number is None:
            continue
        block = encode.parse_block(issue.get("body"))
        if block.superseded_by():
            continue  # redirected away — not an independent claimant of its ids
        pfxs = [pfx for pfx in block.id_aliases() if ids.is_pfx(pfx)]
        label_names = {
            name for label in issue.get("labels", []) if (name := label.get("name"))
        }
        status, _decode_warnings = encode.decode_status(issue, sorted(label_names))
        yield number, pfxs, label_names, status


# --- provision ---------------------------------------------------------------


def provision_labels(transport: Transport, *, owner: str, repo: str) -> dict:
    """Create/reconcile the base namespaced taxonomy (minimal — PROV-1)."""
    try:
        result = provision.ensure_labels(
            transport, owner, repo, provision.base_labels()
        )
    except TransportError as exc:
        return from_transport_error(exc)
    except (OSError, json.JSONDecodeError) as exc:  # ERR-6
        log_diag(f"unexpected transport failure on provision: {type(exc).__name__}")
        return error("unavailable", "the backend request failed unexpectedly")

    data = {
        "repo": f"{owner}/{repo}",
        "created": result.created,
        "existing": result.existing,
    }
    return ok(data, result.warnings)


def reconcile_labels(transport: Transport, *, owner: str, repo: str) -> dict:
    """Reconcile the full namespaced taxonomy (GV6): create any missing base
    label, leave every existing/foreign label untouched, **re-derive any deleted
    per-issue ``id:PFX`` alias label from the durable block ``id_aliases``**, and
    report the coexistence picture. Idempotent and collision-free — drift is
    corrected by *adding* what is missing, never by removing (Data Model §3, PROV-1,
    DM7). The alias restore keeps MG1's "a migrated id resolves forever" true even
    after a human deletes an alias label (the same drift the importer self-heals)."""
    try:
        result = provision.reconcile(transport, owner, repo)
        restored = _restore_alias_labels(transport, owner, repo)
    except TransportError as exc:
        return from_transport_error(exc)
    except (OSError, json.JSONDecodeError) as exc:  # ERR-6
        log_diag(f"unexpected transport failure on reconcile-labels: {type(exc).__name__}")
        return error("unavailable", "the backend request failed unexpectedly")

    data = {
        "repo": f"{owner}/{repo}",
        "created": result.created,
        "existing": result.existing,
        "foreign_untouched": result.foreign_untouched,
        "aliases_restored": restored,
    }
    return ok(data, result.warnings)


def _restore_alias_labels(transport: Transport, owner: str, repo: str) -> list[str]:
    """Re-add any ``id:PFX`` alias label that the block ``id_aliases`` records but
    the issue no longer carries (a human deleted it). Add-only (ensures the label
    definition, then adds it to the issue); returns the ``owner/repo#n → id:PFX``
    restorations made. A repo with no drift restores nothing (idempotent)."""
    restored: list[str] = []
    for number, pfxs, label_names, _status in iter_alias_issues(transport, owner, repo):
        for pfx in pfxs:
            label = ids.alias_label(pfx)
            if label in label_names:
                continue  # the alias label is present — nothing to restore
            prov = provision.ensure_labels(transport, owner, repo, [label])
            transport.add_labels(owner, repo, number, prov.applied)
            restored.append(f"{owner}/{repo}#{number} → {label}")
    return restored
