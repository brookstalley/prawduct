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

And what must hold of `tests.yml` now that it holds a key to testament's pool, a key that
runs code on the pool's machines: no workflow hands that key to a fork's code, the job
that holds it installs nothing from a package index and runs no test, and the jobs that
run the tests reference no secret. The pool runs the suite in an image of its own, so
that image's Python is a third copy of the floor and is checked here like the matrix's.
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
POOL_KEY = "${{ secrets.TESTAMENT_KEY }}"
POOL_STAGE = "python tools/ci-suite.py pool"
LOCAL_STAGE = "python tools/ci-suite.py local"
FALLBACK_STAGE = "python tools/ci-suite.py fallback"
# The two jobs that run pytest, each with its one stage: the tests the pool never runs, beside
# the pool, and the pool's share when the pool did not run it.
PYTEST_JOBS = {"pytest-local": LOCAL_STAGE, "pytest-fallback": FALLBACK_STAGE}
PLAN_STAGE = "python tools/ci-suite.py plan"
# What each job below the plan job waits on: run unless the plan job said the push run of the same
# commit already tests this tree. `!cancelled()` is what keeps a plan job that failed, or that was
# never created (a push, a fork), from skipping the suite along with it.
NOT_COVERED = "${{ !cancelled() && needs.plan.outputs.skip != 'true' }}"
# The fallback job's condition: that, and the pool did not run its share. Any word but "pool",
# an empty one from a pool job that died included, runs it.
POOL_DID_NOT_RUN = "${{ !cancelled() && needs.plan.outputs.skip != 'true' && needs.pool.outputs.suite != 'pool' }}"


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


class TestThePoolKeyIsHeldByAJobThatRunsNoTest:
    """`TESTAMENT_KEY` submits code to the pool, where it runs on the owner's machines.

    GitHub gives a pull request from a fork no secrets, and that is the whole reason a
    stranger's code cannot reach the pool. Inside a run, the key is kept from the tests
    and from everything they import by being in a different job: a step's environment is
    readable by its child processes' children (`/proc/<ppid>/environ`), so a step, or a
    stripped environment, is not a boundary. Each test here is one way of undoing that.
    """

    def test_no_workflow_runs_on_pull_request_target(self):
        # Red if any workflow adds the trigger. `pull_request_target` runs with the base
        # repository's secrets, and a job that then checks out the pull request's head
        # has handed a fork's code the key.
        workflows = sorted(WORKFLOWS.glob("*.y*ml"))
        assert TESTS_WORKFLOW in workflows, "the scan must reach the workflow that holds the key"
        for path in workflows:
            triggers = _load(path)["on"]
            names = [triggers] if isinstance(triggers, str) else list(triggers)
            assert "pull_request_target" not in names, (
                f"{path.name} triggers on pull_request_target, which gives a fork's "
                "pull request this repository's secrets"
            )

    def test_the_key_is_named_once_by_the_pool_jobs_own_step(self):
        # Red if the key moves to a job's or the workflow's `env`, if a second step or
        # job names it, or if the step that holds it runs anything but the pool stage.
        doc = _load(TESTS_WORKFLOW)
        holders = [
            (name, step) for name, job in doc["jobs"].items() for step in job.get("steps", [])
            if POOL_KEY in (step.get("env") or {}).values()
        ]
        assert [(name, step.get("run")) for name, step in holders] == [("pool", POOL_STAGE)]
        mentions = [s for s in _scalars(doc) if "secrets" in s]
        assert mentions == [POOL_KEY], (
            "tests.yml reads `secrets` somewhere other than the pool step's own env "
            f"(every mention: {mentions})"
        )

    def test_no_workflow_reads_a_secret_except_that_step(self):
        # The same property over the whole directory: a new workflow that reads the key,
        # or passes every secret on with `secrets: inherit`, is a second holder.
        found = {
            path.name: [s for s in _scalars(_load(path)) if "secrets" in s]
            for path in sorted(WORKFLOWS.glob("*.y*ml"))
        }
        assert {name: hits for name, hits in found.items() if hits} == {"tests.yml": [POOL_KEY]}

    def test_the_job_that_holds_the_key_installs_nothing_and_runs_no_test(self):
        # Red if the pool job gains a step: a `pip install`, a `pytest`, a third-party
        # action. Whatever runs in that job runs within reach of the key, so the job is
        # held to exactly what it needs: GitHub's own checkout and Python, and the stage.
        steps = _load(TESTS_WORKFLOW)["jobs"]["pool"]["steps"]
        assert [step["run"] for step in steps if "run" in step] == [POOL_STAGE]
        actions = [str(step["uses"]).split("@")[0] for step in steps if "uses" in step]
        assert actions == ["actions/checkout", "actions/setup-python"], actions
        assert len(steps) == 3, "a step that neither runs nor uses is not one this test can read"

    def test_the_fallback_job_is_given_no_secret_and_only_the_pool_jobs_word(self):
        # The fallback job's one input from the pool job is where the pool's share ran.
        # Anything else passed across (a second output, the job's whole context) is a channel
        # the key could be put on by a later edit. The plan job's answer is the one other thing
        # it reads, and only in its `if`: that job holds no secret.
        doc = _load(TESTS_WORKFLOW)
        assert doc["jobs"]["pool"].get("outputs") == {"suite": "${{ steps.pool.outputs.suite }}"}
        job = doc["jobs"]["pytest-fallback"]
        stage = [step for step in job["steps"] if step.get("run") == FALLBACK_STAGE]
        assert len(stage) == 1, "the fallback job must run the fallback stage, once"
        assert stage[0].get("env") == {_runner().RAN_ON: "${{ needs.pool.outputs.suite }}"}
        crossing = [s for s in _scalars(job) if "needs." in s]
        assert sorted(crossing) == sorted(["${{ needs.pool.outputs.suite }}", POOL_DID_NOT_RUN]), crossing
        assert not [s for s in _scalars(job) if "secrets" in s]

    def test_the_local_job_reads_nothing_of_the_pool_job_and_holds_no_secret(self):
        # Red if the local job is made to wait for the pool, or to read its word. Its share does
        # not depend on the pool's outcome, which is the whole reason it runs beside the pool
        # instead of after it; a `needs: pool` would put it back in line.
        job = _load(TESTS_WORKFLOW)["jobs"]["pytest-local"]
        assert job.get("needs") == "plan", job.get("needs")
        stage = [step for step in job["steps"] if step.get("run") == LOCAL_STAGE]
        assert len(stage) == 1, "the local job must run the local stage, once"
        assert not stage[0].get("env"), "the local stage is handed nothing"
        assert [s for s in _scalars(job) if "needs." in s] == [NOT_COVERED]
        assert not [s for s in _scalars(job) if "secrets" in s]

    def test_the_pool_jobs_time_limit_outlasts_what_the_runner_may_wait(self):
        # Red if the allowance is raised and only its pin is updated. A job killed at its
        # limit writes no `suite=` output, so the fallback job runs the pool's share with
        # nothing saying why. The margin is for checkout, setup and the install itself.
        runner = _runner()
        limit = _load(TESTS_WORKFLOW)["jobs"]["pool"]["timeout-minutes"] * 60
        margin = 120
        assert limit >= runner.POOL_WAIT_SECONDS + runner.DOWNLOAD_SECONDS + margin, (
            limit, runner.POOL_WAIT_SECONDS, runner.DOWNLOAD_SECONDS)

    def test_the_fallback_job_runs_whatever_the_pool_jobs_result_unless_the_pool_ran_its_share(self):
        # Red if the `if` loses `!cancelled()`: a job that `needs` a failed job is skipped by
        # default, so a refused key would leave the pool's share with no verdict at all, a red
        # run that says nothing about the code. Red too if it loses the pool's word: the job
        # would then rerun the pool's share after a failing pool run, a second answer to a
        # question the pool already answered.
        job = _load(TESTS_WORKFLOW)["jobs"]["pytest-fallback"]
        assert job.get("needs") == ["plan", "pool"]
        assert job.get("if") == POOL_DID_NOT_RUN, job.get("if")

    def test_the_jobs_token_is_read_only(self):
        # The pool job runs a CLI it downloaded. What that process can do to this
        # repository is bounded by the token, as `verify-release.yml`'s no-publish rule is.
        doc = _load(TESTS_WORKFLOW)
        assert doc.get("permissions") == {"contents": "read"}, doc.get("permissions")
        # One job widens the grant, and only to a read: the plan job lists the push runs of a
        # head, which is `actions: read`. It holds no pool key and runs no test.
        widened = {name: job["permissions"] for name, job in doc["jobs"].items() if "permissions" in job}
        assert widened == {"plan": {"contents": "read", "actions": "read"}}, widened

    def test_the_workflows_own_token_is_in_one_step_of_the_plan_job(self):
        # Red if the token reaches another job or step. It is no pool key, but the pool job
        # runs a CLI it downloaded and the pytest jobs run the tree's tests: none is given
        # even a read of the repository's runs.
        doc = _load(TESTS_WORKFLOW)
        holders = [
            (name, step.get("run")) for name, job in doc["jobs"].items() for step in job.get("steps", [])
            if any("github.token" in str(value) for value in (step.get("env") or {}).values())
        ]
        assert holders == [("plan", PLAN_STAGE)], holders
        assert [s for s in _scalars(doc) if "github.token" in s] == ["${{ github.token }}"]
        env = next(
            step["env"] for step in doc["jobs"]["plan"]["steps"] if step.get("run") == PLAN_STAGE
        )
        assert env["GITHUB_TOKEN"] == "${{ github.token }}"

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

    def test_the_pool_addresses_are_variables_not_text(self):
        # The addresses are the pool operator's to change; a tracked file is not where
        # they are kept.
        env = next(
            step["env"] for step in _load(TESTS_WORKFLOW)["jobs"]["pool"]["steps"]
            if step.get("run") == POOL_STAGE
        )
        assert env["TESTAMENT_COORDINATOR"] == "${{ vars.TESTAMENT_COORDINATOR }}"
        assert env["TESTAMENT_CONSOLE"] == "${{ vars.TESTAMENT_CONSOLE }}"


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
        # `tests/test_git_hygiene_merge.py` reads the live project-state.yaml, so a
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

    def test_runs_on_push_and_pull_request(self):
        triggers = _load(TESTS_WORKFLOW)["on"]
        assert "push" in triggers and "pull_request" in triggers, (
            "the suite must run on both push and pull_request"
        )


class TestAPullRequestThatRepeatsAPushIsSkipped:
    """A branch with an open pull request is pushed and pulled at once, and when the base was
    merged into the branch the two runs are one tree. The `plan` job says so and the rest of the
    pull request's run is skipped. Each test is an edit that would skip a run that must happen,
    or stop skipping one that need not."""

    def test_the_plan_job_exists_only_for_a_pull_request_from_this_repository(self):
        # Red if the fork clause is dropped. A fork's pull request has no push run here, so a
        # skip would leave its tree with no verdict; and a job that exists for it runs the
        # fork's copy of the runner. With this file unmodified the expression is GitHub's own
        # reading of the event, so an unmodified workflow never skips a fork's pull request.
        # A pull request's workflow file is the merge commit's: a fork that edits this file
        # decides its own run, and the diff shows it. This pins the file, not that diff.
        condition = _load(TESTS_WORKFLOW)["jobs"]["plan"].get("if")
        assert isinstance(condition, str), "the plan job must say where it exists"
        assert "github.event.pull_request.head.repo.full_name == github.repository" in condition
        assert "github.event_name == 'pull_request'" in condition
        assert " || " not in condition, f"an `or` can let the clauses above be bypassed: {condition}"

    def test_the_plan_job_is_told_the_head_by_the_event_and_runs_only_the_plan_stage(self):
        # Red if the stage is told another head, or a second step joins it. The values are the
        # event's and travel as environment values; the stage compares them with the checkout.
        job = _load(TESTS_WORKFLOW)["jobs"]["plan"]
        runs = [step for step in job["steps"] if "run" in step]
        assert [step["run"] for step in runs] == [PLAN_STAGE]
        assert runs[0]["env"] == {
            "GITHUB_TOKEN": "${{ github.token }}",
            _runner().PR_HEAD_REPO: "${{ github.event.pull_request.head.repo.full_name }}",
            _runner().PR_HEAD_SHA: "${{ github.event.pull_request.head.sha }}",
        }
        assert job["outputs"] == {"skip": "${{ steps.plan.outputs.skip }}"}
        actions = [str(step["uses"]).split("@")[0] for step in job["steps"] if "uses" in step]
        assert actions == ["actions/checkout", "actions/setup-python"], actions
        assert not [s for s in _scalars(job) if "secrets" in s]

    def test_a_failure_of_the_plan_job_is_not_a_failure_of_the_run(self):
        # Red if `continue-on-error` is dropped. A checkout, a runner or the time limit failing
        # the plan job would fail the run whatever the suite said, which turns a job that exists
        # only to save a run into one that can cost a verdict its green.
        job = _load(TESTS_WORKFLOW)["jobs"]["plan"]
        assert job.get("continue-on-error") is True, job.get("continue-on-error")

    def test_the_runner_asks_about_this_workflows_push_runs(self):
        # The lookup names the workflow file; red if the file is renamed and the name is not,
        # which would find no push run and run every pull request in full without a word.
        assert _runner().WORKFLOW_FILE == TESTS_WORKFLOW.name

    def test_the_plan_job_checks_out_the_merge_commit_and_both_parents(self):
        # Red if the depth drops to 1: the second parent is then absent, git cannot answer, and
        # the stage runs every pull request in full, which is correct and defeats the job.
        checkout = next(
            step for step in _load(TESTS_WORKFLOW)["jobs"]["plan"]["steps"]
            if str(step.get("uses", "")).startswith("actions/checkout")
        )
        depth = checkout["with"]["fetch-depth"]
        assert depth == 0 or depth >= 2, depth

    def test_every_job_that_runs_the_suite_waits_for_the_plan_and_skips_only_on_its_word(self):
        # Red if a job is added or left out: a job without the `if` runs for a pull request
        # that was skipped, and one with `needs: plan` alone is skipped when the plan job
        # fails or is not created (a push, a fork), which would leave those with no run at all.
        # The fallback job's `if` adds one clause to the same condition, pinned above.
        jobs = _load(TESTS_WORKFLOW)["jobs"]
        assert set(jobs) == {"plan", "pool", "pytest-local", "pytest-fallback", "collector"}, (
            "a new job must say here whether the plan job's word skips it"
        )
        expected = {"pytest-fallback": POOL_DID_NOT_RUN}
        for name in ("pool", "pytest-local", "pytest-fallback", "collector"):
            needs = jobs[name]["needs"]
            assert "plan" in ([needs] if isinstance(needs, str) else needs), name
            assert jobs[name].get("if") == expected.get(name, NOT_COVERED), (name, jobs[name].get("if"))

    def test_only_the_plan_job_decides_a_skip_and_installs_nothing(self):
        # An install here would put a stranger's dependency in the one job that decides
        # whether the suite runs.
        jobs = _load(TESTS_WORKFLOW)["jobs"]
        assert [name for name, job in jobs.items() if "skip" in (job.get("outputs") or {})] == ["plan"]
        runs = [str(step.get("run", "")) for step in jobs["plan"]["steps"]]
        assert not [r for r in runs if "pip" in r], runs

    def test_the_trigger_comment_names_what_still_runs(self):
        # The workflow's own account of the pair was once false ("they test different trees").
        # Parsing drops comments from every other test here, so this reads the text: the fork
        # rule, and the case where the pull request still runs.
        text = TESTS_WORKFLOW.read_text()
        trigger = text[text.index("\non:\n"):text.index("  push:\n  pull_request:")]
        flat = " ".join(line.strip().lstrip("#").strip() for line in trigger.splitlines())
        flat = " ".join(flat.split())
        for claim in (
            "A fork's pull request is not skipped by this file as it stands",
            "a fork that edits this file decides its own run",
            "when the base moved and was not merged in",
            "a commit pushed with a workflow's own token starts none, and a run can be cancelled",
        ):
            assert claim in flat, claim
        assert "different trees" not in trigger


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
