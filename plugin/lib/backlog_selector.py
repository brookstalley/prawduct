"""Which backlog backend is live — the one owner of that answer.

A product's backlog lives in exactly one place, and every reader that has to
know where (the session briefing, the advisory probes, the PR gate's ``closes:``
check, release readiness, the retired-claims search, the hook's worktree guard)
asks here instead of reading ``project-state.yaml`` keys itself. Before this
module each reader tested ``backlog_service_repo`` on its own, so adding a
backend meant finding every one of them, and a reader that was missed kept
answering from a backlog that was no longer live.

``backlog_backend`` is the setting that picks the backend. With it unset the
answer is inferred exactly as it was before the setting picked anything:

- ``backlog_backend: external`` → :data:`EXTERNAL`. The backlog lives in a
  tracker prawduct does not read or write (``backlog_external_tracker`` names it,
  :func:`external_tracker`); prawduct's GitHub backlog paths switch off, whatever
  ``backlog_service_repo`` still says.
- otherwise, ``backlog_service_repo: owner/repo`` set → :data:`ISSUES`. The repo
  it names is the Issues backend's store, and :func:`issues_repo` hands it out
  only when the answer is ``issues``. ``backlog_backend: issues`` says the same
  thing explicitly and needs the repo too.
- otherwise → :data:`MARKDOWN`, the ``.prawduct/backlog.md`` file.
  ``backlog_backend: markdown`` does not change the answer; it declares the
  markdown backlog permanent, which only the migration nudge reads
  (:func:`markdown_declared_permanent`). A product that declared ``markdown``
  and later cut over answers ``issues``: the cutover is the later act.

A declaration that cannot be honoured (``external`` with no tracker named,
``issues`` with no repo, a value this plugin does not know) is reported by
:func:`problems`. ``issues`` with no repo falls back to the markdown file; an
unknown value, like ``external`` with no name, reads as ``external``: a product
that said its backlog is elsewhere must not have prawduct write to GitHub
because a name is missing or misspelled.

Two front doors, one parse, one decision. :func:`backend` and :func:`issues_repo`
take the advisory probes' ``ProjectState`` (anything with ``.get``); the
``*_at`` variants read the file for callers on a hot path or outside the probe
framework, through ``core.parse_top_level_scalars`` — the parse behind
``ProjectState`` too — so a repeated key or a ``none`` reads the same at both
doors. The answer is always one of the three: a declared value this plugin does
not know reads as ``external``.

``tests/test_backlog_selector.py`` fails when a module outside this one reads
either key by name, so a new reader cannot route around the owner.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

MARKDOWN = "markdown"
ISSUES = "issues"
EXTERNAL = "external"

#: The Issues backend's store, ``owner/repo``.
SERVICE_REPO_KEY = "backlog_service_repo"
#: The declared backend: ``markdown``, ``issues`` or ``external``.
BACKEND_KEY = "backlog_backend"
#: The external tracker's name, shown to people and agents (e.g. ``Jira``).
TRACKER_KEY = "backlog_external_tracker"
#: Optional URL template for an external item, with ``{key}`` for its key.
ITEM_URL_KEY = "backlog_external_item_url"

_DECLARABLE = (MARKDOWN, ISSUES, EXTERNAL)

#: Where a product on an external tracker writes how that tracker carries
#: prawduct's backlog items, relative to the project root. The file is the
#: product's own: its agent writes it from the questions in the plugin's
#: ``docs/backlog-tracker-definitions.md`` and the owner confirms it; prawduct
#: only checks that it exists and points agents at it. Spelled only here
#: (``tests/test_tracker_definitions.py``).
DEFINITIONS_PATH = ".prawduct/backlog-tracker.md"


class _State(Protocol):
    def get(self, key: str, default=None): ...


def _text(value: object) -> str | None:
    """A scalar as text, or ``None`` when it is absent or blank."""
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _declared(value: object) -> str | None:
    """The declared backend, case folded: ``External`` is ``external``."""
    text = _text(value)
    return text.lower() if text else None


def _decide(service_repo: object, declared: object) -> str:
    """The answer is always one of the three. A declared value this plugin does
    not know (``jira``, a typo) is :data:`EXTERNAL`: whoever wrote it said the
    backlog is somewhere other than the default, so prawduct writes to neither
    of its own stores, and :func:`problems` says what was not understood."""
    named = _declared(declared)
    if named is not None and named not in (MARKDOWN, ISSUES):
        return EXTERNAL
    return ISSUES if service_repo else MARKDOWN


def backend(state: _State) -> str:
    """:data:`MARKDOWN`, :data:`ISSUES` or :data:`EXTERNAL`, from a loaded
    ``ProjectState``."""
    return _decide(state.get(SERVICE_REPO_KEY), state.get(BACKEND_KEY))


def markdown_is_live(state: _State) -> bool:
    """Whether ``.prawduct/backlog.md`` is the live backlog.

    For the readers whose premise is "the markdown file IS the backlog": they
    retire when this is false, because after a cutover the file is frozen
    history and anything derived from it is stale. A reader that instead
    *chooses* where to look asks :func:`backend` and handles each answer."""
    return backend(state) == MARKDOWN


def issues_repo(state: _State) -> str | None:
    """The Issues store's ``owner/repo`` as declared, or ``None`` when the live
    backend is not Issues. Returned verbatim: the backlog cache is keyed on the
    spelling that was declared."""
    if backend(state) != ISSUES:
        return None
    return str(state.get(SERVICE_REPO_KEY))


def markdown_declared_permanent(state: _State) -> bool:
    """Whether ``backlog_backend: markdown`` declares the markdown backlog
    permanent. Says nothing about which backend is live."""
    return _declared(state.get(BACKEND_KEY)) == MARKDOWN


def external_tracker(state: _State) -> str | None:
    """The external tracker's name when the backend is :data:`EXTERNAL` and
    one is named, else ``None``."""
    if backend(state) != EXTERNAL:
        return None
    return _text(state.get(TRACKER_KEY))


def external_item_url(state: _State, key: str) -> str | None:
    """The link to external item ``key``, from ``backlog_external_item_url``,
    or ``None`` when the backend is not external or no usable template is set."""
    if backend(state) != EXTERNAL:
        return None
    template = _text(state.get(ITEM_URL_KEY))
    if not template or "{key}" not in template:
        return None
    return template.replace("{key}", key)


def declared_unknown(state: _State) -> bool:
    """Whether ``backlog_backend`` holds a value this plugin does not know — read
    as :data:`EXTERNAL`, so prawduct uses neither of its own backlogs until the
    owner corrects it."""
    named = _declared(state.get(BACKEND_KEY))
    return named is not None and named not in _DECLARABLE


def problems(state: _State) -> list[str]:
    """Why the declared backend cannot be honoured as written, one sentence
    each; empty when it can (or when nothing is declared)."""
    declared = _declared(state.get(BACKEND_KEY))
    if declared is None:
        return []
    if declared not in _DECLARABLE:
        return [
            f"`{BACKEND_KEY}: {_text(state.get(BACKEND_KEY))}` is not a backend this plugin "
            f"knows ({', '.join(_DECLARABLE)}), so it is read as `external`: prawduct uses "
            "neither of its own backlogs until it is corrected"
        ]
    if declared == EXTERNAL and _text(state.get(TRACKER_KEY)) is None:
        return [
            f"`{BACKEND_KEY}: external` names no tracker: set `{TRACKER_KEY}` "
            "(e.g. `Jira`) so prawduct can say where the backlog lives"
        ]
    template = _text(state.get(ITEM_URL_KEY))
    if declared == EXTERNAL and template and "{key}" not in template:
        return [
            f"`{ITEM_URL_KEY}` has no `{{key}}` where an item's key goes, so no link is "
            "built from it"
        ]
    if declared == ISSUES and not state.get(SERVICE_REPO_KEY):
        return [
            f"`{BACKEND_KEY}: issues` names no repo: set `{SERVICE_REPO_KEY}: owner/repo`; "
            "until then the markdown backlog is the live one"
        ]
    return []


def _state_at(state_path: Path) -> dict:
    """``project-state.yaml``'s top-level scalars, parsed exactly as the probes'
    ``load_project_state`` parses them (``core.parse_top_level_scalars``): a key
    set twice keeps its last value, ``none`` is unset. Empty when unreadable."""
    from .core import parse_top_level_scalars  # noqa: PLC0415 — lazy, like the hook's own imports

    try:
        text = state_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}
    return parse_top_level_scalars(text)


def backend_at(state_path: Path) -> str:
    """:func:`backend`, read from ``project-state.yaml`` at ``state_path``."""
    return backend(_state_at(state_path))


def issues_repo_at(state_path: Path) -> str | None:
    """:func:`issues_repo`, read from ``project-state.yaml`` at ``state_path``."""
    return issues_repo(_state_at(state_path))


def external_tracker_at(state_path: Path) -> str | None:
    """:func:`external_tracker`, read from ``project-state.yaml`` at ``state_path``."""
    return external_tracker(_state_at(state_path))


def definitions_exist(project_root: Path) -> bool:
    """Whether the product has written its tracker definitions
    (:data:`DEFINITIONS_PATH`) under ``project_root``."""
    return (Path(project_root) / DEFINITIONS_PATH).is_file()


def definitions_answer(project_root: Path) -> tuple[str | None, str]:
    """``(path, pointer)`` from one look at the file: the definitions path when
    they exist (else ``None``), and where an agent working an external tracker
    looks next — follow them, or write them first. A caller that reports both
    takes them from here, so its two halves describe the same state even if the
    file appears or goes between reads."""
    if definitions_exist(project_root):
        return DEFINITIONS_PATH, f"work it as {DEFINITIONS_PATH} defines"
    return None, (
        f"it has no definitions yet ({DEFINITIONS_PATH}): "
        "/prawduct:backlog define asks the questions"
    )


def definitions_pointer(project_root: Path) -> str:
    """The pointer half of :func:`definitions_answer`: the one wording the
    adapter's refusal and the session briefing both print, so the two never
    disagree about which state the product is in."""
    return definitions_answer(project_root)[1]


def _read(state_path: Path, key: str) -> str | None:
    from .core import read_str_yaml_key  # noqa: PLC0415 — lazy, like the hook's own imports

    return read_str_yaml_key(state_path, key)


def configured_repo_at(state_path: Path) -> str | None:
    """``backlog_service_repo`` as written, whichever backend is live.

    Never for choosing a store, so it reads the key through the plain scalar
    reader rather than the parse :func:`backend_at` uses. Two callers need the key as written: upstream
    filing's no-self-file check, which needs every repo the product answers to
    (a declared Issues repo is one of them), and onboarding's writer, which
    must not record the key twice."""
    return _read(state_path, SERVICE_REPO_KEY)
