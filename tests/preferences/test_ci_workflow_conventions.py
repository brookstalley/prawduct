"""Project-preferences enforcement: what the CI workflows may and may not restate.

Two facts about this repo live in `pyproject.toml` — the supported Python floor
(`requires-python`) and the test dependency list (the `dev` extra) — and a CI
workflow is the most natural place in the world to accidentally copy both. The
Direction norm is "every fact has one home; every other mention is a reference to
it," and the failure mode it describes is exact: bump the floor in `pyproject.toml`
and the workflow keeps testing the old one, silently, forever.

So the floor is allowed to appear in the matrix — a matrix cannot be computed from
a constraint expression — and this file is what makes it a *checked* copy rather
than a second home. The dependency list is not allowed to appear at all; there the
reference (`pip install ".[dev]"`) is available and is what CI must use.

Also pinned here: the two things about `verify-release.yml` that are decisions
rather than details — it never publishes, and it never waves through an
unverifiable result — because both are invisible in the diff of a future edit that
removes them.

And what must hold of `tests.yml` now that the suite runs on the owner's self-hosted CI, which
holds the key to testament's pool and never runs a fork's code: GitHub runs only a pull request
from a fork, every job of it gated to one, and no workflow here reads a secret, so a fork's code
has nothing to reach. The pool runs the suite in an image of its own, so that image's Python is
a third copy of the floor and is checked here like the matrix's.
"""

from __future__ import annotations

import functools
import importlib.util
import re
from pathlib import Path

import sys

import pytest

# Imported plainly, not via `importorskip`. PyYAML is a declared dev dependency,
# so its absence is a broken environment rather than a reason to skip — and a
# guard that skips itself is indistinguishable from one that passes.
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
WORKFLOWS = REPO_ROOT / ".github" / "workflows"
TESTS_WORKFLOW = WORKFLOWS / "tests.yml"
VERIFY_WORKFLOW = WORKFLOWS / "verify-release.yml"
POOL_IMAGE = REPO_ROOT / "docker" / "testament.Dockerfile"
LOCAL_STAGE = "python tools/ci-suite.py local"
FALLBACK_STAGE = "python tools/ci-suite.py fallback"
# The two jobs that run pytest, each with its one stage: between them, the whole suite.
PYTEST_JOBS = {"pytest-local": LOCAL_STAGE, "pytest-fallback": FALLBACK_STAGE}
# What every job of tests.yml runs on: a pull request whose head is in another repository.
FORK_ONLY = "${{ github.event.pull_request.head.repo.full_name != github.repository }}"
JOBS = {"pytest-local", "pytest-fallback", "collector"}


@functools.cache
def _runner():
    """`tools/ci-suite.py`, imported by path (its name is not a module name), so the figures and
    names the workflow must agree with are read from their one home."""
    spec = importlib.util.spec_from_file_location("ci_suite_conventions", REPO_ROOT / "tools" / "ci-suite.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # a dataclass resolves its module through sys.modules
    spec.loader.exec_module(module)
    return module


def _load(path: Path) -> dict:
    """Parse a workflow, normalising YAML 1.1's `on` → `True` key collision.

    PyYAML reads the bare key `on` as the boolean `True`, so `doc["on"]` is a
    `KeyError` on every GitHub workflow ever written. Normalise once here rather
    than letting each test rediscover it.
    """
    doc = yaml.safe_load(path.read_text())
    if True in doc:
        doc["on"] = doc.pop(True)
    return doc


def _scalars(node: object) -> list[str]:
    """Every string in a parsed workflow — keys and values, recursively.

    These checks look at what the workflow *executes*, never at its raw text.
    A workflow that deliberately omits something explains the omission in a
    comment, and a text scan reads that explanation as the very thing it forbids:
    the sentence "`--allow-unverifiable` is absent on purpose" contains
    `--allow-unverifiable`. Parsing drops comments, so the assertion lands on the
    steps and not on the prose about them.
    """
    found: list[str] = []
    if isinstance(node, str):
        found.append(node)
    elif isinstance(node, dict):
        for key, value in node.items():
            if isinstance(key, str):
                found.append(key)
            found.extend(_scalars(value))
    elif isinstance(node, list):
        for item in node:
            found.extend(_scalars(item))
    return found


def _requires_python_floor() -> str:
    """The lower bound declared by `pyproject.toml`, e.g. `"3.14"`."""
    text = (REPO_ROOT / "pyproject.toml").read_text()
    match = re.search(r'^requires-python\s*=\s*"[><=~^]*\s*([0-9]+\.[0-9]+)', text, re.MULTILINE)
    assert match, "pyproject.toml must declare requires-python with a floor version"
    return match.group(1)


class TestWorkflowsExist:
    def test_both_workflows_are_present(self):
        # Red if a workflow is deleted or renamed without updating this file —
        # which is the point: the rest of these assertions would otherwise pass
        # vacuously against a repo with no CI at all.
        assert TESTS_WORKFLOW.exists(), "the suite must run in CI (.github/workflows/tests.yml)"
        assert VERIFY_WORKFLOW.exists(), (
            "a published release must be verified in CI (.github/workflows/verify-release.yml)"
        )


class TestPythonFloorIsNotASecondHome:
    @pytest.mark.parametrize("job", sorted(PYTEST_JOBS))
    def test_matrix_covers_the_declared_floor(self, job):
        # Red if `requires-python` is raised (say to 3.11) and the matrix is not,
        # or vice versa. Either way one of the two is lying about what is supported.
        floor = _requires_python_floor()
        matrix = _load(TESTS_WORKFLOW)["jobs"][job]["strategy"]["matrix"]["python-version"]
        versions = [str(v) for v in matrix]
        assert floor in versions, (
            f"pyproject.toml declares requires-python >= {floor}, but the CI matrix of {job} "
            f"({', '.join(versions)}) never exercises it — the floor would be an "
            "untested claim"
        )

    def test_the_enforced_floor_is_the_declared_floor(self):
        # Red if `requires-python` moves and the floor the hooks enforce does not.
        # A stale FLOOR passes CI silently: the suite runs on the new floor, so
        # nothing below it is ever exercised.
        path = REPO_ROOT / "plugin" / "bin" / "_python_floor.py"
        spec = importlib.util.spec_from_file_location("python_floor_pin", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        assert module.floor_text() == _requires_python_floor()

    def test_release_verification_runs_the_declared_floor(self):
        steps = _load(VERIFY_WORKFLOW)["jobs"]["verify"]["steps"]
        versions = [
            str(s["with"]["python-version"]) for s in steps
            if str(s.get("uses", "")).startswith("actions/setup-python") and "with" in s
        ]
        assert versions == [_requires_python_floor()], versions

    def test_the_doctor_check_names_the_declared_floor(self):
        doctor = (REPO_ROOT / "plugin" / "skills" / "doctor" / "SKILL.md").read_text()
        check = next(line for line in doctor.splitlines() if line.startswith("26. "))
        assert f"{_requires_python_floor()} or newer" in check

    @pytest.mark.parametrize("job", sorted(PYTEST_JOBS))
    def test_matrix_does_not_test_below_the_declared_floor(self, job):
        # Red if the matrix keeps an EOL leg after the floor moves up. Testing
        # below what the project supports is wasted CI and a misleading green.
        floor = tuple(int(part) for part in _requires_python_floor().split("."))
        matrix = _load(TESTS_WORKFLOW)["jobs"][job]["strategy"]["matrix"]["python-version"]
        below = [
            str(v) for v in matrix if tuple(int(p) for p in str(v).split(".")) < floor
        ]
        assert not below, (
            f"CI tests Python {', '.join(below)}, below the declared floor "
            f"{'.'.join(str(p) for p in floor)}"
        )


class TestThePoolImageRunsTheDeclaredFloor:
    def test_the_image_python_is_the_declared_floor(self):
        # Red if `requires-python` moves and the image does not, or the reverse. A run
        # the pool takes executes in this image and not on the matrix's interpreter, so
        # on that path the image is what exercises the floor: a matrix that still names
        # it would be covering a run that no longer happens there.
        bases = re.findall(r"^FROM\s+python:([0-9]+\.[0-9]+)", POOL_IMAGE.read_text(), re.MULTILINE)
        assert bases == [_requires_python_floor()], (
            f"docker/testament.Dockerfile builds on Python {bases}, and pyproject.toml "
            f"declares requires-python >= {_requires_python_floor()}"
        )


class TestGitHubRunsOnlyAForksPullRequestAndHoldsNoSecret:
    """The suite runs on the owner's self-hosted CI, which holds the key to testament's pool and
    never starts for a fork's pull request. GitHub runs that pull request, and only that: it gives
    a fork's run no secrets, and this repository gives GitHub none to give. Each test here is one
    edit that would hand a fork's code something, or run a branch of this repository twice.

    The rule the key itself obeys there (a step that runs no test and installs nothing from a
    package index) is pinned where that CI is defined; this file pins the half that lives here.
    """

    def test_no_workflow_runs_on_pull_request_target(self):
        # Red if any workflow adds the trigger. `pull_request_target` runs with the base
        # repository's secrets, and a job that then checks out the pull request's head
        # has handed a fork's code whatever secret the repository holds.
        workflows = sorted(WORKFLOWS.glob("*.y*ml"))
        assert TESTS_WORKFLOW in workflows, "the scan must reach the workflow that runs a fork's code"
        for path in workflows:
            triggers = _load(path)["on"]
            names = [triggers] if isinstance(triggers, str) else list(triggers)
            assert "pull_request_target" not in names, (
                f"{path.name} triggers on pull_request_target, which gives a fork's "
                "pull request this repository's secrets"
            )

    def test_no_workflow_reads_a_secret(self):
        # Red if any workflow names `secrets` (a key, `secrets: inherit`, `secrets.GITHUB_TOKEN`):
        # the pool's key is not GitHub's to hold any more, and a fork's run must reach nothing.
        workflows = sorted(WORKFLOWS.glob("*.y*ml"))
        assert TESTS_WORKFLOW in workflows and VERIFY_WORKFLOW in workflows
        found = {path.name: [s for s in _scalars(_load(path)) if "secrets" in s] for path in workflows}
        assert {name: hits for name, hits in found.items() if hits} == {}

    def test_no_job_of_the_fork_workflow_is_given_the_workflows_token(self):
        # The token is no key to the pool, but a fork's tests run in these jobs: none is given
        # even a read of the repository through it.
        assert not [s for s in _scalars(_load(TESTS_WORKFLOW)) if "github.token" in s]

    def test_no_checkout_leaves_the_token_where_a_test_can_read_it(self):
        # `actions/checkout` writes the workflow's token into `.git/config` unless told not to,
        # and every process of the job, a fork's tests included, can read that file.
        checkouts = [
            step for job in _load(TESTS_WORKFLOW)["jobs"].values() for step in job.get("steps", [])
            if str(step.get("uses", "")).startswith("actions/checkout")
        ]
        assert len(checkouts) == len(JOBS), "every job checks out the tree once"
        assert [(step.get("with") or {}).get("persist-credentials") for step in checkouts] == [False] * len(JOBS)

    def test_it_triggers_on_pull_requests_only(self):
        # Red if `push` comes back: the self-hosted CI runs every push to a branch here, so a
        # GitHub push run would be a second run of the same commit.
        assert _load(TESTS_WORKFLOW)["on"] == {"pull_request": None}

    def test_every_job_runs_only_for_a_fork(self):
        # Red if a job loses the condition, or it is widened (an `||`) or inverted: a branch of
        # this repository is the self-hosted CI's to run, and a second run here is a second
        # answer. A new job must say here that it is gated too.
        jobs = _load(TESTS_WORKFLOW)["jobs"]
        assert set(jobs) == JOBS, "a new job must be added here, gated to a fork's pull request"
        for name, job in jobs.items():
            assert job.get("if") == FORK_ONLY, (name, job.get("if"))

    def test_the_two_pytest_jobs_run_the_whole_suite_with_nothing_crossing(self):
        # Red if the fallback job is handed a word (it would then skip the pool's share, which no
        # pool runs for a fork) or either job waits on another: nothing passes between them.
        runner = _runner()
        jobs = _load(TESTS_WORKFLOW)["jobs"]
        for name, stage in PYTEST_JOBS.items():
            steps = [step for step in jobs[name]["steps"] if step.get("run") == stage]
            assert len(steps) == 1, f"{name} must run its stage, once"
            assert not steps[0].get("env"), f"{name}'s stage is handed nothing"
            assert "needs" not in jobs[name], name
            assert not [s for s in _scalars(jobs[name]) if "needs." in s or runner.RAN_ON in s], name

    def test_no_step_runs_the_pool_stage(self):
        # The pool stage is the self-hosted CI's: here no key exists for it to use.
        runs = [str(step.get("run", "")) for job in _load(TESTS_WORKFLOW)["jobs"].values()
                for step in job.get("steps", [])]
        assert runs, "the scan must reach the steps"
        assert not [r for r in runs if "ci-suite.py pool" in r], runs

    def test_the_jobs_token_is_read_only(self):
        # A fork's tests run under this token; what they can do to this repository is bounded
        # by it, as `verify-release.yml`'s no-publish rule is.
        doc = _load(TESTS_WORKFLOW)
        assert doc.get("permissions") == {"contents": "read"}, doc.get("permissions")
        widened = {name: job["permissions"] for name, job in doc["jobs"].items() if "permissions" in job}
        assert widened == {}, widened

    def test_no_step_runs_pytest_but_through_the_runner(self):
        # Red if a step runs `pytest` itself. The runner owns where the suite runs; a
        # second invocation is a second answer to that, and the place a pytest flag would
        # next be written.
        runs = [
            str(step.get("run", "")) for job in _load(TESTS_WORKFLOW)["jobs"].values()
            for step in job.get("steps", [])
        ]
        assert LOCAL_STAGE in runs and FALLBACK_STAGE in runs
        assert not [r for r in runs if "pytest" in r], runs


class TestNoRestatedConfiguration:
    def test_dependencies_are_installed_through_the_dev_extra(self):
        # Red if someone replaces the extra with an explicit `pip install pytest
        # pytest-xdist ...` list, which is the second home the module docstring
        # exists to prevent.
        scalars = _scalars(_load(TESTS_WORKFLOW))
        assert any('".[dev]"' in s for s in scalars), (
            "CI must install test dependencies via the dev extra, not by listing them"
        )
        for package in ("pytest-xdist", "pytest-timeout", "pyyaml"):
            assert not [s for s in scalars if package in s], (
                f"{package} is named in tests.yml; the dev extra in "
                "pyproject.toml is its one home"
            )

    def test_pytest_flags_are_not_restated_in_the_workflow(self):
        # Red if a future edit inlines `-n auto` / `--timeout` into the run step.
        # Those live in pyproject's addopts; two copies means tuning one of them.
        scalars = _scalars(_load(TESTS_WORKFLOW))
        # `--timeout` needs no trailing space: the job's own `timeout-minutes`
        # key does not contain it, so the bare form still catches `--timeout=30`.
        for flag in ("-n auto", "--dist", "--timeout", "testpaths"):
            offenders = [s for s in scalars if flag in s]
            assert not offenders, (
                f"{flag!r} appears in tests.yml ({offenders}); pytest configuration "
                "belongs in pyproject.toml's [tool.pytest.ini_options]"
            )


class TestSuiteRunsOnEverything:
    def test_no_path_filters_narrow_the_trigger(self):
        # Red if anyone adds `paths:` / `paths-ignore:` to skip doc-only changes.
        # `tests/test_norm_probes.py` reads the live project-state.yaml, so a
        # `.md`-and-`.prawduct/**` change genuinely can turn the suite red — a
        # filter calling those paths untestable would hide exactly that break.
        triggers = _load(TESTS_WORKFLOW)["on"]
        for event, config in triggers.items():
            if not isinstance(config, dict):
                continue
            for key in ("paths", "paths-ignore"):
                assert key not in config, (
                    f"tests.yml filters {event} by {key}; a docs-only change can "
                    "still break this suite"
                )


class TestVerifyReleaseNeverPublishes:
    def test_the_token_cannot_publish(self):
        """The property, not the spelling.

        `test_no_publish_step` below is a denylist of six literals, and a
        denylist only ever catches what someone thought to list — `gh api
        --method POST /repos/{owner}/{repo}/releases` or a bare `curl` walks
        straight through it. What actually makes publishing impossible is the
        token: the Releases API needs `contents: write`, so pinning the
        workflow to `contents: read` enforces the owner's ruling against every
        spelling at once, including ones that do not exist yet.
        """
        permissions = _load(VERIFY_WORKFLOW).get("permissions")
        assert permissions == {"contents": "read"}, (
            "verify-release.yml must grant exactly `contents: read`; publishing a "
            f"Release needs `contents: write`, and this is what makes the no-publish "
            f"ruling structural rather than a matter of spelling (found: {permissions!r})"
        )
        job = _load(VERIFY_WORKFLOW)["jobs"]["verify"]
        assert "permissions" not in job, (
            "the verify job overrides workflow-level permissions; the read-only "
            "grant above is only binding while nothing widens it"
        )

    def test_no_publish_step(self):
        # Red the moment a `gh release create` (or an upload/publish action)
        # appears. Publishing notifies watchers and is not cleanly retractable;
        # the owner ruling is that CI verifies and a human publishes.
        scalars = _scalars(_load(VERIFY_WORKFLOW))
        for forbidden in (
            "gh release create",
            "gh release edit",
            "gh release upload",
            "softprops/action-gh-release",
            "ncipollo/release-action",
            "actions/create-release",
        ):
            assert not [s for s in scalars if forbidden in s], (
                f"verify-release.yml runs {forbidden!r} — this workflow verifies "
                "a release and never publishes one (owner ruling)"
            )

    def test_unverifiable_is_not_waved_through(self):
        # Red if `--allow-unverifiable` is added to quiet a failing job. Exit 3
        # exists so that "could not check the Releases page" is not green; passing
        # that flag in CI turns the check back into the thing it replaced.
        scalars = _scalars(_load(VERIFY_WORKFLOW))
        assert not [s for s in scalars if "--allow-unverifiable" in s], (
            "verify-release.yml passes --allow-unverifiable; CI must fail when a "
            "check could not run"
        )

    def test_fetches_the_ref_containment_is_checked_against(self):
        # Red if the explicit origin/main fetch is dropped. actions/checkout leaves
        # no origin/main on a tag build, and without it every run reports
        # unverifiable — a permanently red job that says nothing about the release.
        scalars = _scalars(_load(VERIFY_WORKFLOW))
        assert [s for s in scalars if "refs/remotes/origin/main" in s], (
            "verify-release.yml must fetch origin/main; the containment check "
            "cannot answer without it"
        )

    def test_triggers_on_tag_push(self):
        triggers = _load(VERIFY_WORKFLOW)["on"]
        assert "push" in triggers, "verify-release.yml must trigger on tag push"
        assert triggers["push"].get("tags"), (
            "verify-release.yml must be scoped to tag pushes, not every push"
        )
