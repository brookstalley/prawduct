"""The suite's pins on what would otherwise be read from the checkout it runs in.

The running plugin's build and code identity are `git` answers about the checkout (its commit
and its dirty state). A test that reaches them has a result that changes with every commit, which
testament cannot reuse, so `tests/conftest.py` pins both through test-only environment variables
(a root conftest must not import the app, so it spells the names). This file holds the spellings
to the names production reads, and shows the pins do their work and nothing more.
"""

from __future__ import annotations

import os

from lib import evidence, verdict_cache


def test_the_conftest_spellings_are_the_names_production_reads():
    assert os.environ[evidence.PINNED_BUILD_ENV] == "0123456789ab"
    assert os.environ[verdict_cache.PINNED_CODE_IDENTITY_ENV] == "pinned-by-the-suite"


def test_a_fresh_process_takes_its_build_from_the_pin_and_asks_git_nothing(monkeypatch):
    monkeypatch.setattr(evidence, "_build_memo", evidence._UNREAD)
    monkeypatch.setattr(evidence, "read_plugin_build", lambda root: (_ for _ in ()).throw(AssertionError("asked git")))
    assert evidence._plugin_build() == "0123456789ab"


def test_without_the_pin_the_build_is_read_from_the_checkout(monkeypatch):
    monkeypatch.delenv(evidence.PINNED_BUILD_ENV)
    monkeypatch.setattr(evidence, "_build_memo", evidence._UNREAD)
    seen = []
    monkeypatch.setattr(evidence, "read_plugin_build", lambda root: seen.append(root) or "real")
    assert evidence._plugin_build() == "real"
    assert seen, "the unpinned path must ask the checkout; a pin that always wins would hide a broken probe"


def test_a_memo_set_directly_beats_the_pin(monkeypatch):
    monkeypatch.setattr(evidence, "_build_memo", "from-the-test")
    assert evidence._plugin_build() == "from-the-test"


def test_a_fresh_process_takes_its_code_identity_from_the_pin(monkeypatch):
    monkeypatch.setattr(verdict_cache, "_CODE_IDENTITY", None)
    monkeypatch.setattr(verdict_cache, "probe_code_identity", lambda d: (_ for _ in ()).throw(AssertionError("asked git")))
    assert verdict_cache._code_identity() == "pinned-by-the-suite"


def test_an_empty_pinned_identity_is_still_a_pin(monkeypatch):
    """`""` is the degraded answer the probe may legitimately give; a pin of it must not fall through."""
    monkeypatch.setenv(verdict_cache.PINNED_CODE_IDENTITY_ENV, "")
    monkeypatch.setattr(verdict_cache, "_CODE_IDENTITY", None)
    monkeypatch.setattr(verdict_cache, "probe_code_identity", lambda d: "probed")
    assert verdict_cache._code_identity() == ""


def test_without_the_pin_the_code_identity_is_probed(monkeypatch):
    monkeypatch.delenv(verdict_cache.PINNED_CODE_IDENTITY_ENV)
    monkeypatch.setattr(verdict_cache, "_CODE_IDENTITY", None)
    monkeypatch.setattr(verdict_cache, "probe_code_identity", lambda d: "probed")
    assert verdict_cache._code_identity() == "probed"


def test_an_empty_pinned_build_is_still_a_pin(monkeypatch):
    """The same rule as the code identity's: an empty value pins "no build", it does not fall through."""
    monkeypatch.setenv(evidence.PINNED_BUILD_ENV, "")
    monkeypatch.setattr(evidence, "_build_memo", evidence._UNREAD)
    monkeypatch.setattr(evidence, "read_plugin_build", lambda root: "probed")
    assert evidence._plugin_build() == ""


def test_the_public_reader_is_the_memo(monkeypatch):
    monkeypatch.setattr(evidence, "_build_memo", "from-the-memo")
    assert evidence.running_plugin_build() == "from-the-memo"
