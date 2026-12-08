"""Which backlog backend is live — the one owner of that answer.

A product's backlog lives in exactly one place, and every reader that has to
know where (the session briefing, the advisory probes, the PR gate's ``closes:``
check, release readiness, the retired-claims search, the hook's worktree guard)
asks here instead of reading ``project-state.yaml`` keys itself. Before this
module each reader tested ``backlog_service_repo`` on its own, so adding a
backend meant finding every one of them, and a reader that was missed kept
answering from a backlog that was no longer live.

The answer, from two committed keys:

- ``backlog_service_repo: owner/repo`` set → :data:`ISSUES`. The repo it names
  is the Issues backend's store, and :func:`issues_repo` hands it out only when
  the answer is ``issues``.
- otherwise → :data:`MARKDOWN`, the ``.prawduct/backlog.md`` file.
  ``backlog_backend: markdown`` does not change the answer; it declares the
  markdown backlog permanent, which only the migration nudge reads
  (:func:`markdown_declared_permanent`). A product that declared ``markdown``
  and later cut over answers ``issues``: the cutover is the later act.

Two front doors, one decision. :func:`backend` and :func:`issues_repo` take the
advisory probes' ``ProjectState`` (anything with ``.get``); the ``*_at``
variants read the file directly with ``core.read_str_yaml_key``, for callers on
a hot path or outside the probe framework. Each front door parses the file the
way its callers always have; both feed :func:`_decide`.

``tests/test_backlog_selector.py`` fails when a module outside this one reads
either key by name, so a new reader cannot route around the owner.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

MARKDOWN = "markdown"
ISSUES = "issues"

#: The Issues backend's store, ``owner/repo``.
SERVICE_REPO_KEY = "backlog_service_repo"
#: The declared backend. Its one value today, ``markdown``, declares the
#: markdown backlog permanent.
BACKEND_KEY = "backlog_backend"


class _State(Protocol):
    def get(self, key: str, default=None): ...


def _decide(service_repo: object) -> str:
    return ISSUES if service_repo else MARKDOWN


def backend(state: _State) -> str:
    """:data:`MARKDOWN` or :data:`ISSUES`, from a loaded ``ProjectState``."""
    return _decide(state.get(SERVICE_REPO_KEY))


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
    return state.get(BACKEND_KEY) == MARKDOWN


def _read(state_path: Path, key: str) -> str | None:
    from .core import read_str_yaml_key  # noqa: PLC0415 — lazy, like the hook's own imports

    return read_str_yaml_key(state_path, key)


def backend_at(state_path: Path) -> str:
    """:func:`backend`, read from ``project-state.yaml`` at ``state_path``."""
    return _decide(_read(state_path, SERVICE_REPO_KEY))


def issues_repo_at(state_path: Path) -> str | None:
    """:func:`issues_repo`, read from ``project-state.yaml`` at ``state_path``."""
    repo = _read(state_path, SERVICE_REPO_KEY)
    return repo if _decide(repo) == ISSUES else None


def configured_repo_at(state_path: Path) -> str | None:
    """``backlog_service_repo`` as written, whichever backend is live.

    Never for choosing a store. Two callers need the key as written: upstream
    filing's no-self-file check, which needs every repo the product answers to
    (a declared Issues repo is one of them), and onboarding's writer, which
    must not record the key twice."""
    return _read(state_path, SERVICE_REPO_KEY)
