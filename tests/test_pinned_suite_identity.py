"""The suite's pins on what would otherwise be read from the checkout it runs in.

The running plugin's build and code identity are `git` answers about the checkout (its commit
and its dirty state). A test that reaches them has a result that changes with every commit, which
testament cannot reuse, so `tests/conftest.py` pins both through test-only environment variables
(a root conftest must not import the app, so it spells the names). This file holds the spellings
to the names production reads, and shows the pins do their work and nothing more.
"""

from __future__ import annotations

import os

from lib import evidence, plugin_activation, record_progress, verdict_cache


def test_the_conftest_spellings_are_the_names_production_reads():
    assert os.environ[evidence.PINNED_BUILD_ENV] == "0123456789ab"
    assert os.environ[verdict_cache.PINNED_CODE_IDENTITY_ENV] == "pinned-by-the-suite"
    assert os.environ[record_progress.PINNED_HOST_ENV] == "pinned-host.suite.invalid"
    assert os.environ[record_progress.PINNED_MACHINE_ENV] == "pinned-machine-of-the-suite"
    managed = os.environ[plugin_activation.PINNED_MANAGED_DIR_ENV]
    assert managed.endswith("managed-settings") and managed.startswith(os.environ["HOME"])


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


def test_the_host_comes_from_the_pin_and_asks_the_os_nothing(monkeypatch):
    monkeypatch.setattr(record_progress.socket, "gethostname",
                        lambda: (_ for _ in ()).throw(AssertionError("asked the OS")))
    assert record_progress.this_host() == "pinned-host.suite.invalid"


def test_without_the_pin_the_host_is_the_machines(monkeypatch):
    monkeypatch.delenv(record_progress.PINNED_HOST_ENV)
    monkeypatch.setattr(record_progress.socket, "gethostname", lambda: "real-host")
    assert record_progress.this_host() == "real-host"


def test_the_machine_comes_from_the_pin_and_probes_nothing(monkeypatch):
    record_progress.this_machine.cache_clear()
    try:
        monkeypatch.setattr(record_progress.subprocess, "run",
                            lambda *a, **k: (_ for _ in ()).throw(AssertionError("probed")))
        assert record_progress.this_machine() == "pinned-machine-of-the-suite"
    finally:
        record_progress.this_machine.cache_clear()


def test_an_empty_machine_pin_is_the_platform_not_saying(monkeypatch):
    monkeypatch.setenv(record_progress.PINNED_MACHINE_ENV, "")
    record_progress.this_machine.cache_clear()
    try:
        assert record_progress.this_machine() is None
    finally:
        record_progress.this_machine.cache_clear()


def test_without_the_pin_the_machine_is_probed(monkeypatch):
    monkeypatch.delenv(record_progress.PINNED_MACHINE_ENV)
    monkeypatch.setattr(record_progress.sys, "platform", "darwin")
    seen = []

    def fake_run(cmd, **kwargs):
        seen.append(cmd)
        return type("P", (), {"stdout": "{ sec = 17, usec = 5 } x", "returncode": 0})()

    monkeypatch.setattr(record_progress.subprocess, "run", fake_run)
    record_progress.this_machine.cache_clear()
    try:
        assert record_progress.this_machine() == "boot:17.5"
        assert seen, "the unpinned path must probe; a pin that always wins would hide a broken probe"
    finally:
        record_progress.this_machine.cache_clear()
