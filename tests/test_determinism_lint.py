"""Tests for the test-scope and test-clock checks (``lib/determinism_lint``).

The detector finds, in what a change adds, the test shapes that widen every test's
dependency closure or stop a result repeating. What is pinned here:

* **Each rule fires on its shape and not on the neighbour it is worst at
  confusing it with**: a test-only import in a root conftest, ``TYPE_CHECKING``, a
  nested conftest, a two-name re-export, a single test reading the clock, a seeded
  generator.
* **Only introduced sites count.** A pre-existing site, a renamed file and an
  unrelated edit report nothing, so a product's existing debt never blocks an
  unrelated change.
* **The waiver needs a reason.** One with a reason drops the site; one without
  waives nothing.
* **Nothing is silently passed.** A Python file that will not parse reports
  ``unchecked`` at the severity record-lint's table gives it. A test file in a
  language without rules adds no line, but answers no count rather than 0, and the
  janitor's scan lists it.

Real git repos with the suite's sterile git environment. The review-layer delivery (dispatch, then consolidation
at each stage) is pinned in ``test_critic_consolidate.py``.
"""

from __future__ import annotations

import subprocess
import sys
import warnings
from pathlib import Path

import pytest

_TESTS_DIR = Path(__file__).resolve().parent
_PLUGIN = _TESTS_DIR.parent / "plugin"
for _p in (str(_PLUGIN), str(_TESTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from lib import determinism_lint, record_lint  # noqa: E402

APP = {
    "myapp/__init__.py": "",
    "myapp/core.py": "X = 1\n",
    "myapp/db.py": "Y = 1\n",
    "myapp/web.py": "Z = 1\n",
    "tests/__init__.py": "",
    "tests/helpers.py": "def helper():\n    return 1\n",
}


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args], cwd=str(repo), capture_output=True, text=True, timeout=15,
    )
    assert proc.returncode == 0, f"git {args} failed: {proc.stderr}"
    return proc.stdout.strip()


def _write(repo: Path, files: "dict[str, str | None]") -> None:
    for rel, text in files.items():
        path = repo / rel
        if text is None:
            path.unlink()
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def _commit(repo: Path, message: str) -> str:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "--allow-empty", "-m", message)
    return _git(repo, "rev-parse", "HEAD^{tree}")


def _change(tmp_path: Path, base: "dict[str, str]", head: "dict[str, str | None]"):
    """A repo whose base holds ``APP`` plus ``base`` and whose head applies ``head``.
    Returns ``(repo, changed paths, base tree, head tree)``."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _write(repo, {**APP, **base})
    base_tree = _commit(repo, "base")
    _write(repo, head)
    head_tree = _commit(repo, "head")
    # NUL-separated, as the review's own changed-file list is, so a quoted path is raw.
    changed = [p for p in _git(repo, "diff", "-z", "--name-only", base_tree, head_tree).split("\0") if p]
    return repo, changed, base_tree, head_tree


def _run(tmp_path, base, head):
    repo, changed, base_tree, head_tree = _change(tmp_path, base, head)
    findings, unchecked, no_answer = determinism_lint.check(repo, changed, base_tree, head_tree)
    # A run that left a file unread is partial, and a partial run answers nothing as a
    # count (record-lint's `_count`): every check is None rather than 0. A test file in
    # a language without rules leaves it partial with no unchecked line.
    unruled = any(determinism_lint._subject(p) == "other" for p in changed if (repo / p).exists())
    expected = set(determinism_lint.CHECKS) if (unchecked or unruled) else set()
    assert no_answer == expected, "counts must say whether every candidate was read"
    return findings, unchecked


def _sites(findings) -> "list[tuple[str, str, int]]":
    return sorted((f["check"], f["path"], f["line"]) for f in findings)


# ---------------------------------------------------------------------------
# A root conftest's module-level first-party import
# ---------------------------------------------------------------------------


class TestRootConftestImport:
    def test_a_new_first_party_import_is_reported_at_its_line(self, tmp_path):
        findings, unchecked = _run(
            tmp_path,
            {"tests/conftest.py": "import pytest\n"},
            {"tests/conftest.py": "import pytest\nfrom myapp import core\n"},
        )
        assert _sites(findings) == [(determinism_lint.CONFTEST_CHECK, "tests/conftest.py", 2)]
        assert "`myapp`" in findings[0]["detail"]
        assert unchecked == []

    def test_test_only_and_third_party_imports_are_not(self, tmp_path):
        findings, _ = _run(
            tmp_path,
            {"tests/conftest.py": "\n"},
            {"tests/conftest.py": (
                "import pytest\nimport json\nfrom tests.helpers import helper\n"
                "from . import helpers\n"
            )},
        )
        assert findings == []

    def test_type_checking_is_exempt_and_a_module_level_try_is_not(self, tmp_path):
        findings, _ = _run(
            tmp_path,
            {"tests/conftest.py": "\n"},
            {"tests/conftest.py": (
                "from typing import TYPE_CHECKING\n"
                "if TYPE_CHECKING:\n    import myapp.db\n"
                "try:\n    import myapp.web\nexcept ImportError:\n    pass\n"
            )},
        )
        assert _sites(findings) == [(determinism_lint.CONFTEST_CHECK, "tests/conftest.py", 5)]

    def test_an_import_inside_a_fixture_is_not(self, tmp_path):
        findings, _ = _run(
            tmp_path,
            {"tests/conftest.py": "import pytest\n"},
            {"tests/conftest.py": (
                "import pytest\n\n@pytest.fixture\ndef app():\n"
                "    import myapp.core\n    return myapp.core\n"
            )},
        )
        assert findings == []

    def test_a_nested_conftest_is_not_the_root(self, tmp_path):
        """The root conftest loads for every test; a nested one only for its
        directory, so only the root's import is this check's business."""
        findings, _ = _run(
            tmp_path,
            {"conftest.py": "\n", "tests/conftest.py": "\n"},
            {"tests/conftest.py": "import myapp\n", "conftest.py": "import myapp.core\n"},
        )
        assert _sites(findings) == [(determinism_lint.CONFTEST_CHECK, "conftest.py", 1)]

    def test_a_monorepo_subproject_is_first_party(self, tmp_path):
        """A directory holding a `pyproject.toml` is a project root of its own: one product here
        keeps its package at `app/src/app`, which the repo root alone never sees."""
        repo, changed, base_tree, head_tree = _change(
            tmp_path,
            {
                "svc/pyproject.toml": "[project]\nname = 'svc'\n",
                "svc/src/svc/__init__.py": "",
                "svc/src/svc/a.py": "", "svc/src/svc/b.py": "", "svc/src/svc/c.py": "",
                "svc/tests/conftest.py": "\n",
            },
            {
                "svc/tests/conftest.py": "import svc.a\n",
                "svc/src/svc/__init__.py": "from svc import a, b, c\n",
            },
        )
        findings, _, _ = determinism_lint.check(repo, changed, base_tree, head_tree)
        assert _sites(findings) == [
            (determinism_lint.CONFTEST_CHECK, "svc/tests/conftest.py", 1),
            (determinism_lint.INIT_CHECK, "svc/src/svc/__init__.py", 1),
        ]

    def test_a_src_layout_package_is_first_party(self, tmp_path):
        repo, changed, base_tree, head_tree = _change(
            tmp_path,
            {"src/other/__init__.py": "", "tests/conftest.py": "\n"},
            {"tests/conftest.py": "import other\n"},
        )
        findings, _, _ = determinism_lint.check(repo, changed, base_tree, head_tree)
        assert _sites(findings) == [(determinism_lint.CONFTEST_CHECK, "tests/conftest.py", 1)]


# ---------------------------------------------------------------------------
# Introduced, not present
# ---------------------------------------------------------------------------


class TestOnlyIntroducedSitesCount:
    def test_a_pre_existing_import_reports_nothing_when_its_file_changes(self, tmp_path):
        findings, _ = _run(
            tmp_path,
            {"tests/conftest.py": "import myapp\n"},
            {"tests/conftest.py": "import myapp\nimport pytest\n"},
        )
        assert findings == []

    def test_a_second_import_of_a_new_module_is_reported(self, tmp_path):
        """The control for the case above: the key is the imported module, so a
        site the base did not carry is new even beside one it did."""
        findings, _ = _run(
            tmp_path,
            {"tests/conftest.py": "import myapp\n"},
            {"tests/conftest.py": "import myapp\nimport myapp.db\n"},
        )
        assert _sites(findings) == [(determinism_lint.CONFTEST_CHECK, "tests/conftest.py", 2)]

    def test_a_renamed_conftest_introduces_nothing(self, tmp_path):
        body = "import pytest\nimport myapp\n\n" + "".join(
            f"def helper_{n}():\n    return {n}\n\n" for n in range(10)
        )
        findings, _ = _run(
            tmp_path,
            {"tests/conftest.py": body},
            {"tests/conftest.py": None, "testing/conftest.py": body},
        )
        assert findings == []

    def test_a_change_touching_no_test_file_reads_nothing(self, tmp_path):
        repo, changed, base_tree, head_tree = _change(
            tmp_path, {"tests/conftest.py": "import myapp\n"}, {"myapp/core.py": "X = 2\n"},
        )
        assert changed == ["myapp/core.py"]
        assert determinism_lint.check(repo, changed, base_tree, head_tree) == ([], [], set())


# ---------------------------------------------------------------------------
# Waivers
# ---------------------------------------------------------------------------


class TestTheWaiverNeedsAReason:
    def test_a_waiver_on_the_line_or_above_drops_the_site(self, tmp_path):
        findings, _ = _run(
            tmp_path,
            {"tests/conftest.py": "\n"},
            {"tests/conftest.py": (
                "import myapp  # prawduct:allow prawduct/test-scope -- pytest plugin registration\n"
                "# prawduct:allow prawduct/test-scope -- registers the db fixtures pytest loads\n"
                "import myapp.db\n"
            )},
        )
        assert findings == []

    def test_a_reasonless_or_foreign_waiver_drops_nothing(self, tmp_path):
        findings, _ = _run(
            tmp_path,
            {"tests/conftest.py": "\n"},
            {"tests/conftest.py": (
                "import myapp  # prawduct:allow prawduct/test-scope\n"
                "import myapp.db  # prawduct:allow prawduct/broad-except -- wrong rule\n"
            )},
        )
        assert _sites(findings) == [
            (determinism_lint.CONFTEST_CHECK, "tests/conftest.py", 1),
            (determinism_lint.CONFTEST_CHECK, "tests/conftest.py", 2),
        ]


# ---------------------------------------------------------------------------
# Autouse fixtures and import-everything packages
# ---------------------------------------------------------------------------


class TestAutouseAndInit:
    def test_an_importing_autouse_fixture_in_a_conftest_is_reported_and_others_are_not(self, tmp_path):
        """Renegotiated with the owner (2026-11-24): the rule is a conftest's, because a
        conftest's autouse fixture reaches every test beneath it. The same fixture in a
        test module reaches only that module, and an opt-in fixture reaches only the
        tests that ask for it."""
        autouse = (
            "import pytest\n\n"
            "@pytest.fixture(autouse=True)\ndef registry():\n"
            "    from myapp import core\n    yield core\n\n"
            "@pytest.fixture\ndef opt_in():\n    import myapp.db\n    return 1\n"
        )
        findings, _ = _run(
            tmp_path,
            {"tests/sub/conftest.py": "import pytest\n", "tests/test_a.py": "import pytest\n"},
            {"tests/sub/conftest.py": autouse, "tests/test_a.py": autouse},
        )
        assert _sites(findings) == [(determinism_lint.AUTOUSE_CHECK, "tests/sub/conftest.py", 5)]
        assert "`registry`" in findings[0]["detail"]

    def test_an_init_importing_every_submodule_is_reported(self, tmp_path):
        findings, _ = _run(
            tmp_path,
            {},
            {"myapp/__init__.py": "from . import core, db\nfrom .web import Z\n"},
        )
        assert _sites(findings) == [(determinism_lint.INIT_CHECK, "myapp/__init__.py", 1)]

    def test_an_init_re_exporting_some_submodules_is_not(self, tmp_path):
        findings, _ = _run(
            tmp_path, {}, {"myapp/__init__.py": "from .core import X\nfrom .db import Y\n"},
        )
        assert findings == []

    def test_a_package_with_two_submodules_is_too_small_to_judge(self, tmp_path):
        findings, _ = _run(
            tmp_path,
            {"small/__init__.py": "", "small/a.py": "", "small/b.py": ""},
            {"small/__init__.py": "from . import a, b\n"},
        )
        assert findings == []

    def test_an_init_already_importing_everything_introduces_nothing(self, tmp_path):
        findings, _ = _run(
            tmp_path,
            {"myapp/__init__.py": "from . import core, db, web\n"},
            {"myapp/__init__.py": "from . import core, db, web\n__all__ = ['core']\n"},
        )
        assert findings == []


# ---------------------------------------------------------------------------
# Real clock and randomness
# ---------------------------------------------------------------------------


class TestClockAndRandomness:
    def test_a_fake_reading_the_real_clock_is_reported(self, tmp_path):
        findings, _ = _run(
            tmp_path,
            {"tests/fakes.py": "class FakeKv:\n    def __init__(self):\n        self.t = 0\n"},
            {"tests/fakes.py": (
                "from datetime import datetime\n\n"
                "class FakeKv:\n    def __init__(self):\n        self.t = datetime.now()\n"
            )},
        )
        assert _sites(findings) == [(determinism_lint.CLOCK_FAKE_CHECK, "tests/fakes.py", 5)]
        assert "`FakeKv.__init__`" in findings[0]["detail"]

    def test_a_single_test_reading_the_clock_is_not_a_shared_helper(self, tmp_path):
        findings, _ = _run(
            tmp_path,
            {},
            {"tests/test_t.py": "import time\n\ndef test_t():\n    assert time.time() > 0\n"},
        )
        assert findings == []

    def test_import_time_reads_are_reported_wherever_they_run(self, tmp_path):
        findings, _ = _run(
            tmp_path,
            {},
            {"tests/test_t.py": (
                "import datetime, uuid, os, pytest\n"
                "NOW = datetime.datetime.now()\n"
                "@pytest.mark.parametrize('k', [uuid.uuid4()])\n"
                "def test_k(k, salt=os.urandom(4)):\n"
                "    assert uuid.uuid4() != k\n"
            )},
        )
        assert _sites(findings) == [
            (determinism_lint.CLOCK_IMPORT_CHECK, "tests/test_t.py", 2),
            (determinism_lint.CLOCK_IMPORT_CHECK, "tests/test_t.py", 3),
            (determinism_lint.CLOCK_IMPORT_CHECK, "tests/test_t.py", 4),
        ]

    def test_an_interval_clock_for_a_deadline_is_not_an_ambient_read(self, tmp_path):
        """`time.monotonic` and `time.perf_counter` time a wait or a duration; no
        result carries their value. A polling helper is the population this rule
        would otherwise flood, so it must stay silent — and `time.time` beside it
        must not."""
        findings, _ = _run(
            tmp_path,
            {},
            {"tests/helpers.py": (
                "import time\n\n"
                "def wait_for(cond, timeout=5):\n"
                "    deadline = time.monotonic() + timeout\n"
                "    started = time.perf_counter()\n"
                "    while time.monotonic() < deadline:\n"
                "        if cond():\n"
                "            return time.perf_counter() - started\n"
                "    return time.time()\n"
            )},
        )
        assert [(f["check"], f["line"]) for f in findings] == [(determinism_lint.CLOCK_FAKE_CHECK, 9)]

    def test_a_seeded_generator_is_deterministic_and_an_unseeded_one_is_not(self, tmp_path):
        findings, _ = _run(
            tmp_path,
            {},
            {"tests/helpers.py": (
                "import random\n\n"
                "def seeded():\n    return random.Random(42).random()\n\n"
                "def unseeded():\n    return random.Random()\n"
            )},
        )
        # `random.Random(42).random()` is a method on a seeded instance, not the
        # module-level generator, so only the unseeded constructor is a site.
        assert _sites(findings) == [(determinism_lint.CLOCK_FAKE_CHECK, "tests/helpers.py", 7)]


# ---------------------------------------------------------------------------
# Nothing silently passed
# ---------------------------------------------------------------------------


class TestNothingIsSilentlyPassed:
    def test_a_test_file_in_a_language_without_rules_answers_no_count_and_adds_no_line(self, tmp_path):
        """No review line: a product in that language could do nothing about one on every
        change (architecture.md § Direction). It still never reads as passed: every count
        is None, not 0, and the janitor's scan lists it (the lookalike test below)."""
        repo, changed, base_tree, head_tree = _change(
            tmp_path, {}, {"ios/Tests/AppTests/FooTests.swift": "import XCTest\n"},
        )
        findings, unchecked, no_answer = determinism_lint.check(repo, changed, base_tree, head_tree)
        assert findings == [] and unchecked == []
        assert no_answer == set(determinism_lint.CHECKS), "a file no rule read never counts as 0"
        assert record_lint._count([], no_answer)[determinism_lint.CONFTEST_CHECK] is None

    def test_deleting_a_test_file_in_a_language_without_rules_answers_zero(self, tmp_path):
        """A deleted file is not one the checks failed to read: the early path judges by
        HEAD, as the full path does."""
        repo, changed, base_tree, head_tree = _change(
            tmp_path, {"ios/Tests/OldTests.swift": "import XCTest\n"}, {"ios/Tests/OldTests.swift": None},
        )
        assert changed == ["ios/Tests/OldTests.swift"]
        assert determinism_lint.check(repo, changed, base_tree, head_tree) == ([], [], set())

    def test_a_data_file_under_a_test_tree_is_not_a_test_in_another_language(self, tmp_path):
        """The control: data beside the tests is not code no rule read, so it answers 0."""
        repo, changed, base_tree, head_tree = _change(
            tmp_path, {}, {"tests/fixtures/sample.json": "{}\n"},
        )
        assert determinism_lint.check(repo, changed, base_tree, head_tree) == ([], [], set())

    def test_a_mixed_change_reports_its_python_sites_and_answers_no_count(self, tmp_path):
        repo, changed, base_tree, head_tree = _change(
            tmp_path, {}, {"tests/conftest.py": "import myapp\n", "web/cart.test.ts": "test('x', () => {})\n"},
        )
        findings, unchecked, no_answer = determinism_lint.check(repo, changed, base_tree, head_tree)
        assert _sites(findings) == [(determinism_lint.CONFTEST_CHECK, "tests/conftest.py", 1)]
        assert unchecked == []
        assert no_answer == set(determinism_lint.CHECKS)

    def test_an_unparseable_test_file_is_unchecked_one_step_below_blocking(self, tmp_path):
        findings, unchecked = _run(
            tmp_path, {}, {"tests/conftest.py": "import myapp\ndef broken(:\n"},
        )
        assert findings == []
        [reason] = unchecked
        assert "tests/conftest.py" in reason
        [graded] = record_lint.graded({"findings": [], "unchecked": unchecked})
        assert (graded["check"], graded["severity"]) == (determinism_lint.CONFTEST_CHECK, "warning")

    def test_an_unreadable_tree_answers_nothing_rather_than_clean(self, tmp_path):
        repo, changed, base_tree, _head = _change(
            tmp_path, {}, {"tests/conftest.py": "import myapp\n"},
        )
        findings, unchecked, no_answer = determinism_lint.check(
            repo, changed, base_tree, "0" * 40
        )
        assert findings == []
        assert no_answer == set(determinism_lint.CHECKS)
        assert unchecked and unchecked[0].startswith(f"{determinism_lint.CONFTEST_CHECK} unchecked")


# ---------------------------------------------------------------------------
# Record-lint carries it
# ---------------------------------------------------------------------------


class TestRecordLintCarriesIt:
    def test_the_arm_runs_over_all_changed_paths_and_rates_at_the_table(self, tmp_path):
        repo, changed, base_tree, head_tree = _change(
            tmp_path,
            {"tests/conftest.py": "\n", "tests/fakes.py": "class F:\n    pass\n"},
            {"tests/conftest.py": "import myapp\n",
             "tests/fakes.py": "import time\nclass F:\n    def now(self):\n        return time.time()\n"},
        )
        result = record_lint.lint_records(repo, changed, base_tree, head_tree)
        rated = {(g["check"], g["severity"]) for g in record_lint.graded(result)}
        assert (determinism_lint.CONFTEST_CHECK, "blocking") in rated
        assert (determinism_lint.CLOCK_FAKE_CHECK, "warning") in rated
        assert result["counts"][determinism_lint.CONFTEST_CHECK] == 1
        assert result["counts"][determinism_lint.INIT_CHECK] == 0

    def test_the_scope_checks_block_and_the_clock_checks_warn(self):
        """Owner ruling 2026-11-24: blocking at the merge boundary. The inner
        stage reports each as an observation (`test_critic_consolidate.py`)."""
        for check in (determinism_lint.CONFTEST_CHECK, determinism_lint.AUTOUSE_CHECK, determinism_lint.INIT_CHECK):
            assert record_lint.SEVERITY[check] == "blocking"
        for check in (determinism_lint.CLOCK_FAKE_CHECK, determinism_lint.CLOCK_IMPORT_CHECK):
            assert record_lint.SEVERITY[check] == "warning"


# ---------------------------------------------------------------------------
# Edges the review surfaced
# ---------------------------------------------------------------------------


class TestReviewedEdges:
    def test_a_new_read_does_not_hide_behind_an_old_waived_one(self, tmp_path):
        """Ordinal keys pair the n-th read with the n-th; a waived base read must
        leave the matching, or a new unwaived read above it pairs with it and
        vanishes."""
        waived = "A = time.time()  # prawduct:allow prawduct/test-scope -- the clock is the subject\n"
        findings, _ = _run(
            tmp_path,
            {"tests/test_t.py": "import time\n" + waived},
            {"tests/test_t.py": "import time\nB = time.time()\n" + waived},
        )
        assert _sites(findings) == [(determinism_lint.CLOCK_IMPORT_CHECK, "tests/test_t.py", 2)]

    def test_a_read_in_a_nested_function_is_attributed_once(self, tmp_path):
        findings, _ = _run(
            tmp_path,
            {},
            {"tests/helpers.py": (
                "import time\n\ndef outer():\n    def inner():\n        return time.time()\n"
                "    return inner\n"
            )},
        )
        assert [(f["check"], f["line"]) for f in findings] == [
            (determinism_lint.CLOCK_FAKE_CHECK, 5),
        ]
        assert "`outer.inner`" in findings[0]["detail"]

    def test_aliased_clock_imports_resolve(self, tmp_path):
        findings, _ = _run(
            tmp_path,
            {},
            {"tests/helpers.py": (
                "import time as t\nfrom uuid import uuid4 as fresh\n\n"
                "def stamp():\n    return t.time(), fresh()\n"
            )},
        )
        assert [f["line"] for f in findings] == [5, 5]
        assert {d for f in findings for d in ("time.time", "uuid.uuid4") if d in f["detail"]} == {
            "time.time", "uuid.uuid4",
        }

    def test_an_import_in_a_module_level_with_block_counts(self, tmp_path):
        findings, _ = _run(
            tmp_path,
            {"tests/conftest.py": "\n"},
            {"tests/conftest.py": (
                "import warnings\nwith warnings.catch_warnings():\n    import myapp\n"
            )},
        )
        assert _sites(findings) == [(determinism_lint.CONFTEST_CHECK, "tests/conftest.py", 3)]

    def test_an_unparseable_base_makes_every_head_site_new(self, tmp_path):
        findings, _ = _run(
            tmp_path,
            {"tests/conftest.py": "import myapp\ndef broken(:\n"},
            {"tests/conftest.py": "import myapp\n"},
        )
        assert _sites(findings) == [(determinism_lint.CONFTEST_CHECK, "tests/conftest.py", 1)]

    def test_an_unreadable_blob_answers_nothing_rather_than_clean(self, tmp_path, monkeypatch):
        repo, changed, base_tree, head_tree = _change(
            tmp_path, {}, {"tests/conftest.py": "import myapp\n"},
        )
        monkeypatch.setattr(determinism_lint, "_blobs", lambda *a, **k: None)
        findings, unchecked, no_answer = determinism_lint.check(
            repo, changed, base_tree, head_tree
        )
        assert findings == []
        assert no_answer == set(determinism_lint.CHECKS)
        assert unchecked[0].startswith(f"{determinism_lint.CONFTEST_CHECK} unchecked")

    def test_co_located_tests_in_other_languages_are_listed_by_the_scan_and_lookalikes_are_not(self, tmp_path):
        """Which files no rule read is said by the janitor's scan, not by a review line; a
        change of only lookalikes answers 0, not None."""
        repo, changed, base_tree, head_tree = _change(
            tmp_path,
            {},
            {
                "pkg/store_test.go": "package pkg\n",
                "web/cart.test.ts": "test('x', () => {})\n",
                "App/MyApp.Tests/CartTests.cs": "class CartTests {}\n",
                "web/latest.js": "export const x = 1\n",
                "pkg/contest.go": "package pkg\n",
            },
        )
        findings, unchecked, no_answer = determinism_lint.check(repo, changed, base_tree, head_tree)
        assert findings == [] and unchecked == []
        assert no_answer == set(determinism_lint.CHECKS)
        assert determinism_lint.scan_tree(repo)["unruled"] == [
            "App/MyApp.Tests/CartTests.cs", "pkg/store_test.go", "web/cart.test.ts",
        ]
        lookalikes = ["web/latest.js", "pkg/contest.go"]
        assert determinism_lint.check(repo, lookalikes, base_tree, head_tree) == ([], [], set())

    def test_the_detector_module_is_not_itself_a_test_file(self):
        assert not determinism_lint.is_test_path("plugin/lib/determinism_lint.py")
        assert determinism_lint.is_test_path("pkg/foo_test.py")


# ---------------------------------------------------------------------------
# The whole-tree listing
# ---------------------------------------------------------------------------


class TestScanTree:
    def test_existing_sites_are_listed_by_blast_radius_and_waived_ones_are_not(self, tmp_path):
        repo, _changed, _base, _head = _change(
            tmp_path,
            {
                # Sorts BEFORE the conftest by path, so only the rank can put it second.
                "tests/a_fakes.py": "import time\nclass F:\n    def now(self):\n        return time.time()\n",
                "tests/conftest.py": (
                    "import myapp\n"
                    "import myapp.db  # prawduct:allow prawduct/test-scope -- registers fixtures\n"
                ),
            },
            {},
        )
        result = determinism_lint.scan_tree(repo)
        assert [(s["check"], s["path"], s["line"]) for s in result["sites"]] == [
            (determinism_lint.CONFTEST_CHECK, "tests/conftest.py", 1),
            (determinism_lint.CLOCK_FAKE_CHECK, "tests/a_fakes.py", 4),
        ]
        assert result["scanned"] >= 4  # conftest, fakes, helpers, both __init__s

    def test_a_clean_tree_lists_nothing_over_a_scanned_set(self, tmp_path):
        repo, _changed, _base, _head = _change(tmp_path, {"tests/conftest.py": "import pytest\n"}, {})
        result = determinism_lint.scan_tree(repo)
        assert result["sites"] == []
        assert result["scanned"] > 0, "an empty listing must be a scan of something"
        assert result["unparsed"] == [] and result["unruled"] == []

    def test_an_unreadable_tree_is_none(self, tmp_path):
        repo, _changed, _base, _head = _change(tmp_path, {}, {})
        assert determinism_lint.scan_tree(repo, "0" * 40) is None


# ---------------------------------------------------------------------------
# The doctor's command
# ---------------------------------------------------------------------------


def _scan(repo: Path, *args: str):
    from _hook_inproc import run_hook  # noqa: PLC0415 — only the CLI tests need it

    return run_hook("determinism-scan", *args, cwd=repo,
                    env={"CLAUDE_PLUGIN_ROOT": str(_PLUGIN)})


class TestDeterminismScanCommand:
    def test_its_text_output_names_the_test_files_no_rule_read(self, tmp_path):
        """The janitor runs the text form; a review no longer names these files, so
        this line must, capped with a remainder."""
        many = {f"web/t{i:02}.test.ts": "test('x', () => {})\n" for i in range(22)}
        repo, _c, _b, _h = _change(tmp_path, {"ios/Tests/FooTests.swift": "import XCTest\n", **many}, {})
        result = _scan(repo)
        assert result.returncode == 0
        [line] = [l for l in result.stdout.splitlines() if "no rules for the language" in l]
        assert "23 test file(s): ios/Tests/FooTests.swift, web/t00.test.ts" in line, line
        assert "web/t18.test.ts" in line and "web/t19.test.ts" not in line
        assert "and 3 more (--json lists every one)" in line

    def test_it_lists_the_sites_at_head_and_exits_zero(self, tmp_path):
        repo, _c, _b, _h = _change(
            tmp_path, {"tests/conftest.py": "import myapp\n"}, {},
        )
        result = _scan(repo)
        assert result.returncode == 0, result.stderr
        lines = result.stdout.splitlines()
        assert lines[0].startswith("determinism-scan: 1 site(s) and 0 tool-state finding(s) over ")
        assert lines[1].startswith(f"  {determinism_lint.CONFTEST_CHECK}  tests/conftest.py:1 — ")

    def test_json_carries_the_listing_and_its_scanned_count(self, tmp_path):
        import json

        repo, _c, _b, _h = _change(tmp_path, {"tests/conftest.py": "import pytest\n"}, {})
        result = _scan(repo, "--json")
        assert result.returncode == 0, result.stderr
        body = json.loads(result.stdout)
        assert body["status"] == "scanned"
        assert body["sites"] == [] and body["scanned"] > 0

    def test_an_unknown_argument_is_a_usage_error(self, tmp_path):
        repo, _c, _b, _h = _change(tmp_path, {}, {})
        result = _scan(repo, "--apply")
        assert result.returncode == 2
        assert "determinism-scan: unknown argument '--apply'" in result.stderr

    def test_a_repo_with_no_commit_is_unchecked(self, tmp_path):
        repo = tmp_path / "empty"
        repo.mkdir()
        _git(repo, "init", "-q")
        result = _scan(repo)
        assert result.returncode == 3
        assert "unchecked" in result.stdout


class TestHypothesisDatabase:
    def test_an_in_tree_example_database_is_reported(self, tmp_path):
        repo, _c, _b, _h = _change(
            tmp_path,
            {"tests/test_p.py": "from hypothesis import given\n"},
            {},
        )
        [item] = determinism_lint.scan_tree(repo)["tool_state"]
        assert item["path"] == "tests/test_p.py"
        assert "example database" in item["detail"]

    def test_following_the_remedy_clears_it(self, tmp_path):
        """The advice's effect, not its wording: point the database out of the
        checkout as the detail says, and the finding goes."""
        repo, _c, _b, _h = _change(
            tmp_path,
            {"tests/test_p.py": "from hypothesis import given\n"},
            {"tests/conftest.py": (
                "from hypothesis import settings\n"
                "settings.register_profile('ci', database=None)\n"
                "settings.load_profile('ci')\n"
            )},
        )
        assert determinism_lint.scan_tree(repo)["tool_state"] == []

    def test_a_suite_without_hypothesis_has_nothing_to_report(self, tmp_path):
        repo, _c, _b, _h = _change(tmp_path, {"tests/test_p.py": "import pytest\n"}, {})
        assert determinism_lint.scan_tree(repo)["tool_state"] == []


# ---------------------------------------------------------------------------
# The boundary review's findings, each pinned at the shape that broke
# ---------------------------------------------------------------------------


class TestBoundaryReviewEdges:
    def test_a_new_read_above_an_old_one_is_reported_at_its_own_line(self, tmp_path):
        findings, _ = _run(
            tmp_path,
            {"tests/helpers.py": "import time\n\ndef h():\n    a = time.time()\n    return a\n"},
            {"tests/helpers.py": (
                "import time\n\ndef h():\n    b = time.time()\n    a = time.time()\n    return a, b\n"
            )},
        )
        assert _sites(findings) == [(determinism_lint.CLOCK_FAKE_CHECK, "tests/helpers.py", 4)]

    def test_a_trailing_waiver_does_not_cover_the_next_statement(self, tmp_path):
        findings, _ = _run(
            tmp_path,
            {"tests/conftest.py": "\n"},
            {"tests/conftest.py": (
                "import myapp  # prawduct:allow prawduct/test-scope -- plugin registration\n"
                "import myapp.db\n"
            )},
        )
        assert _sites(findings) == [(determinism_lint.CONFTEST_CHECK, "tests/conftest.py", 2)]

    def test_a_sample_project_under_tests_is_not_the_product(self, tmp_path):
        findings, _ = _run(
            tmp_path,
            {
                "tests/fixtures/sample/pyproject.toml": "[project]\nname='sample'\n",
                "tests/fixtures/sample/sample/__init__.py": "",
                "tests/conftest.py": "\n",
            },
            {"tests/conftest.py": "import sample\n"},
        )
        assert findings == []

    def test_a_python_product_module_named_like_a_spec_is_not_a_test_helper(self, tmp_path):
        findings, _ = _run(
            tmp_path,
            {},
            {
                "myapp/job_spec.py": "import time\n\ndef stamp():\n    return time.time()\n",
                "spec/stamp.py": "import time\n\ndef stamp():\n    return time.time()\n",
            },
        )
        assert findings == []
        assert not determinism_lint.is_test_path("myapp/job_spec.py")
        assert determinism_lint.is_test_path("web/cart.spec.ts")

    def test_handing_a_clock_on_in_a_fake_is_a_read(self, tmp_path):
        """`default_factory=datetime.now` and `lambda: time.time()` read the clock
        later, per instance: a static read can see them, so the detector owns them."""
        findings, _ = _run(
            tmp_path,
            {},
            {"tests/fakes.py": (
                "import time\nfrom dataclasses import dataclass, field\nfrom datetime import datetime\n\n"
                "@dataclass\nclass Entry:\n    created: datetime = field(default_factory=datetime.now)\n\n"
                "STAMP = lambda: time.time()\n"
            )},
        )
        assert sorted((f["check"], f["line"]) for f in findings) == [
            (determinism_lint.CLOCK_FAKE_CHECK, 7),
            (determinism_lint.CLOCK_FAKE_CHECK, 9),
        ]

    def test_helpers_and_fixtures_inside_module_level_blocks_are_read(self, tmp_path):
        findings, _ = _run(
            tmp_path,
            {"tests/conftest.py": "\n"},
            {"tests/conftest.py": (
                "import pytest, time\n"
                "if True:\n"
                "    @pytest.fixture(autouse=True)\n"
                "    def reg():\n"
                "        import myapp.core\n"
                "try:\n"
                "    def stamp():\n"
                "        return time.time()\n"
                "except ImportError:\n"
                "    pass\n"
            )},
        )
        assert sorted((f["check"], f["line"]) for f in findings) == [
            (determinism_lint.CLOCK_FAKE_CHECK, 8),
            (determinism_lint.AUTOUSE_CHECK, 5),
        ]

    def test_paths_with_spaces_and_quotes_are_read_not_dropped(self, tmp_path):
        findings, unchecked = _run(
            tmp_path,
            {},
            {
                "tests/my helper.py": "import time\nT = time.time()\n",
                'tests/test_q"x.py': "import time\nT = time.time()\n",
            },
        )
        assert unchecked == []
        assert sorted(f["path"] for f in findings) == ["tests/my helper.py", 'tests/test_q"x.py']

    def test_a_file_too_deep_to_parse_is_unchecked_not_a_crash(self, tmp_path):
        # A generated expression long enough that the parser recurses past its limit:
        # RecursionError, not SyntaxError, which is the case the catch exists for.
        deep = "x = " + "+".join(["1"] * 100000) + "\n"
        findings, unchecked = _run(tmp_path, {}, {"tests/test_deep.py": deep})
        assert findings == []
        assert unchecked and unchecked[0].startswith(f"{determinism_lint.CONFTEST_CHECK} unchecked")

    def test_deleting_the_conftest_above_makes_an_untouched_one_the_root(self, tmp_path):
        findings, _ = _run(
            tmp_path,
            {"conftest.py": "\n", "tests/conftest.py": "import myapp\n"},
            {"conftest.py": None},
        )
        assert _sites(findings) == [(determinism_lint.CONFTEST_CHECK, "tests/conftest.py", 1)]

    def test_deleting_the_last_unimported_submodule_makes_an_untouched_init_a_site(self, tmp_path):
        findings, _ = _run(
            tmp_path,
            {"myapp/extra.py": "", "myapp/__init__.py": "from . import core, db, web\n"},
            {"myapp/extra.py": None},
        )
        assert _sites(findings) == [(determinism_lint.INIT_CHECK, "myapp/__init__.py", 1)]

    def test_any_code_file_under_a_test_tree_is_never_counted_and_data_is_not(self, tmp_path):
        """Code no rule read answers no count and the scan lists it; data beside it is
        neither, and neither adds a review line."""
        repo, changed, base_tree, head_tree = _change(
            tmp_path,
            {},
            {
                "tests/run.bats": "@test 'x' { true; }\n",
                "tests/web/a.test.mts": "test('x', () => {})\n",
                "tests/fixtures/data.json": "{}\n",
                "tests/snapshots/a.snap": "x\n",
            },
        )
        assert determinism_lint.check(repo, changed, base_tree, head_tree) == (
            [], [], set(determinism_lint.CHECKS),
        )
        assert determinism_lint.scan_tree(repo)["unruled"] == ["tests/run.bats", "tests/web/a.test.mts"]


class TestHypothesisHeuristic:
    def test_an_unrelated_database_setting_does_not_hide_the_database(self, tmp_path):
        repo, _c, _b, _h = _change(
            tmp_path,
            {
                "tests/test_p.py": "from hypothesis import given\n",
                "tox.ini": "[testenv]\nsetenv = database=postgres\n",
            },
            {},
        )
        assert len(determinism_lint.scan_tree(repo)["tool_state"]) == 1

    def test_a_fixture_projects_settings_under_tests_are_not_the_products(self, tmp_path):
        repo, _c, _b, _h = _change(
            tmp_path,
            {
                "tests/test_p.py": "from hypothesis import given\n",
                "tests/fixtures/sample/pyproject.toml": "[project]\nname='sample'\n",
                "tests/fixtures/sample/tox.ini": "[testenv]\nsetenv = HYPOTHESIS_STORAGE_DIRECTORY=/tmp/h\n",
            },
            {},
        )
        assert len(determinism_lint.scan_tree(repo)["tool_state"]) == 1

    def test_a_subprojects_own_settings_are_read(self, tmp_path):
        repo, _c, _b, _h = _change(
            tmp_path,
            {
                "svc/pyproject.toml": "[project]\nname='svc'\n",
                "svc/tests/test_p.py": "from hypothesis import given\n",
                "svc/tox.ini": "[testenv]\nsetenv = HYPOTHESIS_STORAGE_DIRECTORY=/tmp/h\n",
            },
            {},
        )
        assert determinism_lint.scan_tree(repo)["tool_state"] == []


def _autouse(body: str, *, top: str = "") -> str:
    """A conftest with one autouse fixture ``fix`` whose body is ``body``; the body's
    first line is line 5, and ``top`` is line 2."""
    indented = "".join(f"    {line}\n" if line else "\n" for line in body.splitlines())
    return f"import pytest\n{top}\n@pytest.fixture(autouse=True)\ndef fix(request):\n{indented}"


class TestAnImportTheConftestAlreadyLoads:
    """A new import counts only if the conftest's unchanged top-level imports do not
    already load what it asks for: then no test depends on more."""

    #: `myapp.app` loads `myapp.services`, whose `__init__` loads `spend` by a relative import.
    PRODUCT = {
        "myapp/app.py": "from myapp.services import container\n",
        "myapp/services/__init__.py": "from .spend import Spend\n",
        "myapp/services/container.py": "import os\n",
        "myapp/services/spend.py": "Spend = 1\n",
    }

    def _lines(self, tmp_path, old, new, product=None):
        findings, _ = _run(
            tmp_path, {**self.PRODUCT, **(product or {}), "tests/conftest.py": old}, {"tests/conftest.py": new},
        )
        return [f["line"] for f in findings]

    def test_a_module_split_out_of_one_already_loaded_is_not_reported(self, tmp_path):
        """The calibrated shape: the module is new in the same change."""
        base = {**self.PRODUCT, "tests/conftest.py": "from myapp.app import container\n"}
        del base["myapp/services/spend.py"]
        base["myapp/services/__init__.py"] = "Spend = 1\n"
        findings, _ = _run(tmp_path, base, {
            "myapp/services/__init__.py": self.PRODUCT["myapp/services/__init__.py"],
            "myapp/services/spend.py": self.PRODUCT["myapp/services/spend.py"],
            "tests/conftest.py": base["tests/conftest.py"] + "from myapp.services.spend import Spend\n",
        })
        assert findings == []

    def test_one_that_loads_something_more_is_still_reported(self, tmp_path):
        old = "import myapp.app\n"
        assert self._lines(tmp_path, old, old + "import myapp.services.spend\nimport myapp.db\n") == [3]

    def test_an_autouse_import_is_judged_the_same_way(self, tmp_path):
        assert self._lines(
            tmp_path, "import pytest\nimport myapp.app\n",
            _autouse("import myapp.services.spend\nimport myapp.db", top="import myapp.app"),
        ) == [6]

    def test_the_imports_a_change_adds_do_not_excuse_each_other(self, tmp_path):
        assert self._lines(tmp_path, "\n", "import myapp.app\nimport myapp.services.spend\n") == [1, 2]

    def test_nor_does_a_nested_conftests_added_import(self, tmp_path):
        """Its top-level import is not a site of its own, and is new all the same."""
        findings, _ = _run(
            tmp_path, {**self.PRODUCT, "tests/conftest.py": "\n", "tests/sub/conftest.py": "\n"},
            {"tests/sub/conftest.py": _autouse("import myapp.services.spend", top="import myapp.app")},
        )
        assert _sites(findings) == [(determinism_lint.AUTOUSE_CHECK, "tests/sub/conftest.py", 5)]

    def test_nor_does_one_the_change_put_under_a_condition(self, tmp_path):
        assert self._lines(
            tmp_path, "import myapp.app\n", "import sys\nif sys.platform:\n    import myapp.app\nimport myapp.services\n",
        ) == [4]

    def test_an_unedited_import_does_not_excuse_itself(self, tmp_path):
        """It is introduced here because deleting the conftest above makes this one the root."""
        findings, _ = _run(
            tmp_path, {"tests/conftest.py": "\n", "tests/sub/conftest.py": "import myapp.core\n"},
            {"tests/conftest.py": None},
        )
        assert _sites(findings) == [(determinism_lint.CONFTEST_CHECK, "tests/sub/conftest.py", 1)]

    @pytest.mark.parametrize("old, app", [
        ("import myapp.app\n", "try:\n    import myapp.db\nexcept ImportError:\n    pass\n"),
        ("import myapp.app\n", "def later():\n    import myapp.db\n"),
        ("import sys\nif sys.platform == 'win32':\n    import myapp.app\n", "import myapp.db\n"),
    ])
    def test_an_import_not_sure_to_run_excuses_nothing(self, tmp_path, old, app):
        assert self._lines(tmp_path, old, old + "import myapp.db\n", {"myapp/app.py": app}) == [old.count("\n") + 1]

    @pytest.mark.parametrize("names", [
        "heavy = 1\n", "heavy: int = 1\n", "light, heavy = 1, 2\n", "def heavy():\n    pass\n",
        "class heavy:\n    pass\n", "from json import loads as heavy\n", "heavy = 1\ndel heavy\nheavy = 2\n",
        "heavy = 1\nif heavy:\n    def close(heavy):\n        del heavy\n",
        "heavy = 1\nif heavy:\n    class Close:\n        heavy = 2\n        del heavy\n",
    ])
    def test_a_name_a_loaded_module_defines_is_not_reported(self, tmp_path, names):
        old = "import myapp.names\n"
        assert self._lines(
            tmp_path, old, old + "from myapp.names import heavy\n",
            {"myapp/names.py": names, "myapp/names.graphqls": "", "myapp/names": ""},
        ) == []

    #: What makes a module answer for a name it does not hold, by loading `myapp.db`.
    LAZY = "def __getattr__(name):\n    import myapp.db\n    return myapp.db\n"

    @pytest.mark.parametrize("names, name", [
        ("", "heavy"),
        ("heavy: int\n", "heavy"),
        ("if len(__name__):\n    heavy = 1\n", "heavy"),
        ("def __getattr__(name):\n    from myapp import db\n    return db\n", "heavy"),
        ("from myapp.core import *\n", "X"),
        ("from myapp.core import *\n", "*"),
        ("heavy = 1\n__all__ = ['db']\n", "*"),
        ("heavy = 1\ndef (:\n", "heavy"),
        ("heavy = 1\ndel heavy\n" + LAZY, "heavy"),
        ("light = heavy = 1\nif light:\n    del (light, heavy)\n" + LAZY, "heavy"),
        ("heavy = 1\nif heavy:\n    class Close:\n        global heavy\n        del heavy\n" + LAZY, "heavy"),
        ("import sys\nheavy = 1\nsys.modules[__name__] = object()\n", "heavy"),
    ])
    def test_a_name_no_loaded_module_plainly_defines_is_reported(self, tmp_path, names, name):
        """Taking it may load something."""
        old = "import myapp.names\n"
        assert self._lines(
            tmp_path, old, f"{old}from myapp.names import {name}\n", {"myapp/names.py": names},
        ) == [2]

    @pytest.mark.parametrize("product", [
        {"myapp/heavy.py": ""}, {"myapp/heavy/part.py": ""}, {"myapp/heavy.c": ""},
        {"myapp/heavy.py": "", "myapp/__init__.py": "heavy = 1\ndel heavy\n"},
        {"myapp/__init__.py": "heavy = 1\n"},
    ])
    def test_a_name_taken_from_a_package_is_reported_unless_it_is_a_loaded_module(self, tmp_path, product):
        """It may be a submodule, and the package's source does not settle which. The last
        case loads nothing and is reported all the same: telling it apart is not attempted."""
        old = "import myapp.core\n"
        assert self._lines(
            tmp_path, old, old + "from myapp import heavy\nfrom myapp import core\n", product,
        ) == [2]

    #: Ways a package can bind the name of its own submodule `db`, and one that does not.
    BINDS_DB = [
        "", "db = 1\n", "from .core import X as db\n", "from . import db\n",
        "try:\n    db = 1\nexcept OSError:\n    pass\n", "def (:\n",
    ]

    @pytest.mark.parametrize("init", BINDS_DB)
    def test_a_name_taken_from_a_package_does_not_prove_its_submodule_loaded(self, tmp_path, init):
        old = "from myapp import db\n"
        assert self._lines(tmp_path, old, old + "import myapp.db\n", {"myapp/__init__.py": init}) == [2]

    @pytest.mark.parametrize("init", BINDS_DB)
    def test_importing_the_submodule_by_its_full_name_does(self, tmp_path, init):
        old = "import myapp.db\n"
        assert self._lines(
            tmp_path, old, old + "from myapp.db import Y\nfrom myapp import db\n", {"myapp/__init__.py": init},
        ) == []

    @pytest.mark.parametrize("terms", [2000, 200_000])
    def test_a_product_module_with_a_huge_expression_does_not_stop_the_check(self, tmp_path, terms):
        """One parses and is too deep to walk by recursion; the other does not parse."""
        old = "import myapp.app\n"
        assert self._lines(
            tmp_path, old, old + "import myapp.db\n", {"myapp/app.py": "X = " + "+".join(["1"] * terms) + "\n"},
        ) == [2]

    def test_a_name_two_projects_share_is_not_followed(self, tmp_path):
        old = "import common\n"
        assert self._lines(tmp_path, old, old + "import myapp.db\n", {
            "one/pyproject.toml": "", "one/common.py": "import myapp.db\n",
            "two/pyproject.toml": "", "two/common.py": "",
        }) == [2]

    def test_an_old_import_of_the_package_is_not_taken_for_the_new_one(self, tmp_path):
        """Both name `myapp`; the new one is reported although it comes first."""
        old = "from myapp import core\n"
        assert self._lines(tmp_path, old, "from myapp import db\n" + old) == [1]

    def test_a_harmless_new_import_does_not_hide_another_from_the_same_package(self, tmp_path):
        """Two replace one, so one of them is new: it is the one that loads more."""
        old = "import myapp.web\nfrom myapp import core\n"
        new = "import myapp.web\nfrom myapp import db\nfrom myapp import web\n"
        assert self._lines(tmp_path, old, new) == [2]

    def test_what_the_parser_only_warns_about_in_the_product_is_not_repeated(self, tmp_path):
        old = "import myapp.app\n"
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            assert self._lines(
                tmp_path, old, old + "import myapp.db\n", {"myapp/app.py": "import myapp.db\nP = '\\d'\n"},
            ) == []


class TestAnImportOnlyOnceAModuleIsLoaded:
    def _lines(self, tmp_path, body):
        findings, _ = _run(tmp_path, {"tests/conftest.py": "\n"}, {"tests/conftest.py": _autouse(body)})
        return [f["line"] for f in findings]

    def test_the_calibrated_shape_is_not_reported(self, tmp_path):
        """The fixture patches a module only where a test loaded it."""
        assert self._lines(tmp_path, (
            "import sys\n"
            "if request.node.get_closest_marker('real'):\n    return\n"
            "tokens = sys.modules.get('vendor.tokens')\n"
            "if tokens is not None and hasattr(tokens, 'new_id'):\n"
            "    import uuid\n"
            "    from myapp import core\n"
        )) == []

    def test_the_other_spellings_of_that_guard(self, tmp_path):
        assert self._lines(tmp_path, (
            "import sys\n"
            "if 'myapp.db' in sys.modules:\n    import myapp.db\n"
            "elif sys.modules.get('myapp.core'):\n    import myapp.core\n"
            "if (web := sys.modules.get('myapp.web')) is not None:\n    import myapp.web\n"
            "app: object = sys.modules.get('myapp.app')\nif app:\n    import myapp.app\n"
        )) == []

    def test_an_import_that_loses_its_guard_is_reported(self, tmp_path):
        guarded = _autouse("import sys\nif 'myapp.db' in sys.modules:\n    import myapp.db\n")
        findings, _ = _run(
            tmp_path, {"tests/conftest.py": guarded}, {"tests/conftest.py": _autouse("import sys\nimport myapp.db\n")},
        )
        assert [f["line"] for f in findings] == [6]

    def test_a_guarded_import_does_not_stand_in_for_one_without_the_guard(self, tmp_path):
        """Both name `myapp`, and the new one is reported."""
        guarded = "import sys\nif 'myapp.db' in sys.modules:\n    from myapp import db\n"
        findings, _ = _run(
            tmp_path, {"tests/conftest.py": _autouse(guarded)},
            {"tests/conftest.py": _autouse(guarded + "from myapp import core\n")},
        )
        assert [f["line"] for f in findings] == [8]

    def test_any_other_condition_still_counts(self, tmp_path):
        """Each of these imports in a test that loaded nothing, or may."""
        assert self._lines(tmp_path, (
            "import sys\n"                                                     # line 5
            "if not request.node.get_closest_marker('docker'):\n"
            "    import myapp.core\n"                                          # 7
            "if 'myapp.db' not in sys.modules:\n"
            "    import myapp.db\n"                                            # 9
            "if 'myapp.web' in sys.modules or request.param:\n"
            "    import myapp.web\n"                                           # 11
            "if 'vendor' in sys.modules:\n"
            "    pass\n"
            "else:\n"
            "    import myapp.a\n"                                             # 15
            "b = sys.modules.get('vendor')\n"
            "b = request.param\n"
            "if b is not None:\n"
            "    import myapp.b\n"                                             # 19
            "c = sys.modules.get('vendor')\n"
            "if c is None:\n"
            "    import myapp.c\n"                                             # 22
            "d = sys.modules.get('vendor')\n"
            "if request is not None:\n"
            "    import myapp.d\n"                                             # 25
        )) == [7, 9, 11, 15, 19, 22, 25]


class TestOneFindingPerModuleImported:
    def test_two_statements_importing_one_module_are_one_finding(self, tmp_path):
        findings, _ = _run(tmp_path, {}, {"tests/conftest.py": (
            "from myapp.core import X\nfrom myapp.core import X as Y\nfrom myapp.db import Y as Z\n"
        )})
        assert [f["line"] for f in findings] == [1, 3]
        assert findings[0]["detail"].endswith("`from myapp.core import X as Y`, `from myapp.core import X`")
        assert "the new imports" not in findings[1]["detail"]

    def test_a_findings_text_changes_only_when_another_import_joins_it(self, tmp_path):
        """A recorded answer to it is matched by the text, and answers for what it names."""
        one, two, three = (f"from myapp.core import X as {name}\n" for name in "ABC")
        texts = []
        for i, new in enumerate([one + two, "import os\n\n" + two + one, one + two + three]):
            (tmp_path / str(i)).mkdir()
            findings, _ = _run(tmp_path / str(i), {}, {"tests/conftest.py": new})
            texts.append([f["detail"] for f in findings])
        assert texts[0] == texts[1] != texts[2]

    def test_the_same_module_in_two_fixtures_is_two(self, tmp_path):
        one = _autouse("import myapp.core")
        findings, _ = _run(tmp_path, {}, {"tests/conftest.py": one + one.replace("def fix", "def other")})
        assert len(findings) == 2


def test_the_unchecked_line_names_the_python_that_could_not_read_the_file(tmp_path):
    _findings, unchecked = _run(tmp_path, {}, {"tests/conftest.py": "def (:\n"})
    assert f"Python {sys.version_info.major}.{sys.version_info.minor}" in unchecked[0]
