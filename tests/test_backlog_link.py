"""Tests for lib/backlog/core.py link / unlink (Chunk 03, L1).

DM3 typed edges — ``blocks``/``blocked-by`` (native dependencies, so blockers are
queryable by ``pick``), ``parent``/``child`` (native sub-issues), and ``related``
(no native GitHub edge → a block-authoritative ``related:`` list). Idempotent
set/clear; self-links and unknown edges are rejected.
"""

from __future__ import annotations

import sys
from pathlib import Path

_TESTS_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _TESTS_DIR.parent
for _p in (str(_REPO_ROOT), str(_TESTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pytest  # noqa: E402

from lib.backlog import cli, core, encode, ids  # noqa: E402
from fakes.fake_github import FakeGitHub, own_tracker  # noqa: E402

OWNER, REPO = "octo", "repo"


@pytest.fixture
def fake():
    return FakeGitHub(user={"login": "agent-a", "id": 1})


def _file(fake, *, title="link: the t item under test", owner=OWNER, repo=REPO):
    result = core.file_item(fake, owner=owner, repo=repo, title=title, body="b")
    assert result["status"] == "ok", result
    return result["data"]["id"]


def _num(id_raw):
    return int(id_raw.split("#")[1])


class TestLinkByPfxAlias:
    """BKL-4W7H: either endpoint may be a hand-minted PFX alias, resolved via its
    id:PFX label against --repo — the same read-resolution ``get`` uses."""

    def _seed_alias(self, fake, pfx):
        label = ids.alias_label(pfx)
        fake.seed_labels(OWNER, REPO, [label])
        return fake.create_issue(OWNER, REPO, title="link: the t item under test", body="b", labels=[label])["number"]

    def test_pfx_endpoint_resolves_to_its_issue(self, fake):
        src = self._seed_alias(fake, "BKL-SRC1")
        tgt = _file(fake, title="link: the blocker item under test")
        result = core.link(
            fake, id_raw="BKL-SRC1", edge="blocked-by", target_raw=tgt,
            default_repo=(OWNER, REPO),
        )
        assert result["status"] == "ok", result
        assert result["data"]["item"] == f"{OWNER}/{REPO}#{src}"
        assert [x["ref"] for x in fake.list_blocked_by(OWNER, REPO, src)] == [tgt]

    def test_pfx_endpoint_without_a_repo_is_validation(self, fake):
        self._seed_alias(fake, "BKL-SRC1")
        tgt = _file(fake, title="link: the blocker item under test")
        result = core.link(fake, id_raw="BKL-SRC1", edge="related", target_raw=tgt)
        assert result["status"] == "error"
        assert result["error"]["code"] == "validation"


class TestBlockedBy:
    def test_link_blocked_by_registers_native_dependency(self, fake):
        a = _file(fake, title="link: the a item under test")
        b = _file(fake, title="link: the blocker item under test")
        result = core.link(fake, id_raw=a, edge="blocked-by", target_raw=b)
        assert result["status"] == "ok"
        assert result["data"] == {"item": a, "edge": "blocked-by", "target": b, "linked": True}
        blockers = fake.list_blocked_by(OWNER, REPO, _num(a))
        assert [x["ref"] for x in blockers] == [b]

    def test_blocks_is_the_inverse_of_blocked_by(self, fake):
        a = _file(fake, title="link: the a item under test")
        b = _file(fake, title="link: the b item under test")
        # "a blocks b" ⇔ "b is blocked-by a"
        core.link(fake, id_raw=a, edge="blocks", target_raw=b)
        assert [x["ref"] for x in fake.list_blocked_by(OWNER, REPO, _num(b))] == [a]
        assert fake.list_blocked_by(OWNER, REPO, _num(a)) == []

    def test_unlink_removes_dependency_idempotently(self, fake):
        a = _file(fake, title="link: the a item under test")
        b = _file(fake, title="link: the b item under test")
        core.link(fake, id_raw=a, edge="blocked-by", target_raw=b)
        core.unlink(fake, id_raw=a, edge="blocked-by", target_raw=b)
        assert fake.list_blocked_by(OWNER, REPO, _num(a)) == []
        # unlinking again is a no-op (idempotent), not an error
        again = core.unlink(fake, id_raw=a, edge="blocked-by", target_raw=b)
        assert again["status"] == "ok"

    def test_link_is_idempotent(self, fake):
        a = _file(fake, title="link: the a item under test")
        b = _file(fake, title="link: the b item under test")
        core.link(fake, id_raw=a, edge="blocked-by", target_raw=b)
        core.link(fake, id_raw=a, edge="blocked-by", target_raw=b)
        assert len(fake.list_blocked_by(OWNER, REPO, _num(a))) == 1


class TestSubIssues:
    def test_parent_makes_this_a_sub_issue_of_target(self, fake):
        child = _file(fake, title="link: the child item under test")
        parent = _file(fake, title="link: the parent item under test")
        core.link(fake, id_raw=child, edge="parent", target_raw=parent)
        # target is the parent → child registered under parent
        assert (OWNER, REPO, _num(child)) in fake._repo(OWNER, REPO).sub_issues[_num(parent)]

    def test_child_registers_target_under_this(self, fake):
        parent = _file(fake, title="link: the parent item under test")
        child = _file(fake, title="link: the child item under test")
        core.link(fake, id_raw=parent, edge="child", target_raw=child)
        assert (OWNER, REPO, _num(child)) in fake._repo(OWNER, REPO).sub_issues[_num(parent)]

    def test_unlink_child_removes_sub_issue(self, fake):
        parent = _file(fake, title="link: the parent item under test")
        child = _file(fake, title="link: the child item under test")
        core.link(fake, id_raw=parent, edge="child", target_raw=child)
        core.unlink(fake, id_raw=parent, edge="child", target_raw=child)
        assert fake._repo(OWNER, REPO).sub_issues[_num(parent)] == set()


class TestRelated:
    def test_related_stored_in_block_list(self, fake):
        a = _file(fake, title="link: the a item under test")
        b = _file(fake, title="link: the b item under test")
        core.link(fake, id_raw=a, edge="related", target_raw=b)
        issue = fake.get_issue(OWNER, REPO, _num(a))
        block = encode.parse_block(issue["body"])
        assert encode.parse_list(block.get("related")) == [b]

    def test_related_unlink_removes_from_list(self, fake):
        a = _file(fake, title="link: the a item under test")
        b = _file(fake, title="link: the b item under test")
        c = _file(fake, title="link: the c item under test")
        core.link(fake, id_raw=a, edge="related", target_raw=b)
        core.link(fake, id_raw=a, edge="related", target_raw=c)
        core.unlink(fake, id_raw=a, edge="related", target_raw=b)
        issue = fake.get_issue(OWNER, REPO, _num(a))
        block = encode.parse_block(issue["body"])
        assert encode.parse_list(block.get("related")) == [c]

    def test_related_preserves_the_prawduct_block(self, fake):
        a = _file(fake, title="link: the a item under test")
        b = _file(fake, title="link: the b item under test")
        core.link(fake, id_raw=a, edge="related", target_raw=b)
        issue = fake.get_issue(OWNER, REPO, _num(a))
        # The block still parses and keeps v:1 (the related list rode alongside it).
        block = encode.parse_block(issue["body"])
        assert block.version() == 1

    def test_related_keeps_edges_from_an_earlier_block(self, fake):
        """The read-modify-write must not disagree with itself.

        `_related` writes through `upsert_block_field`, which merges every
        block — but it used to compute the new list from `parse_block`, which
        keeps only the LAST. So on a body whose EARLIER block carries `related`
        and whose later block does not, the merged-in earlier value was
        overwritten by a list that never saw it: the same silent loss the
        writers were just fixed for, arriving through the read.

        A two-block body is reachable by hand-editing an issue on GitHub, which
        is exactly what a filer does — every writer now collapses to one block,
        so this is the one way the state still arises.
        """
        a = _file(fake, title="link: the a item under test")
        b = _file(fake, title="link: the b item under test")
        c = _file(fake, title="link: the c item under test")

        # Simulate a hand-edited body: an earlier block carrying an edge, and a
        # later block that does not.
        issue = fake.get_issue(OWNER, REPO, _num(a))
        two_block = (
            "Why this matters.\n\n"
            f"```prawduct\nv: 1\nrelated: [{c}]\n```\n\n"
            "More prose.\n\n"
            "```prawduct\nv: 1\n```"
        )
        fake.update_issue(OWNER, REPO, _num(a), fields={"body": two_block})
        # Guard the fixture: the last-block read must NOT see the edge, or this
        # grades a body that never had the defect's shape.
        assert encode.parse_block(two_block).get("related") is None, (
            "fixture does not build the earlier-block-carries-the-edge shape"
        )

        core.link(fake, id_raw=a, edge="related", target_raw=b)

        issue = fake.get_issue(OWNER, REPO, _num(a))
        related = encode.parse_list(encode.parse_block(issue["body"]).get("related"))
        assert b in related, "the new edge was not written"
        assert c in related, (
            "the earlier block's existing `related` edge was destroyed by the "
            "read-modify-write — computed from a last-block read, written over "
            "a merged one"
        )



def _related_of(fake, ref):
    """What ``ref``'s own stored block says it is related to — read back through
    the provider, never inferred from the source side of the call (#835)."""
    owner_repo, number = ref.split("#")
    owner, repo = owner_repo.split("/")
    issue = fake.get_issue(owner, repo, int(number))
    return encode.parse_list(encode.parse_block(issue["body"]).get("related"))


def _update_calls(fake):
    return [c for c in fake.calls if c[0] == "update_issue"]


class TestRelatedIsSymmetric:
    """#835 — ``related`` has no native GitHub edge, so it is two body writes. One
    call must own both, or the edge reads right from the source and is invisible
    from the target."""

    def test_link_writes_the_edge_on_both_items(self, fake):
        a = _file(fake, title="link: the a item under test")
        b = _file(fake, title="link: the b item under test")
        result = core.link(fake, id_raw=a, edge="related", target_raw=b)
        assert result["status"] == "ok", result
        assert _related_of(fake, a) == [b]
        assert _related_of(fake, b) == [a], "the target never learned about the edge"
        assert result["data"]["target_written"] is True

    def test_unlink_removes_the_edge_from_both_items(self, fake):
        a = _file(fake, title="link: the a item under test")
        b = _file(fake, title="link: the b item under test")
        core.link(fake, id_raw=a, edge="related", target_raw=b)
        result = core.unlink(fake, id_raw=a, edge="related", target_raw=b)
        assert result["status"] == "ok", result
        assert _related_of(fake, a) == []
        assert _related_of(fake, b) == [], "unlink left the edge on the target"

    def test_unlink_from_the_target_end_clears_both_too(self, fake):
        a = _file(fake, title="link: the a item under test")
        b = _file(fake, title="link: the b item under test")
        core.link(fake, id_raw=a, edge="related", target_raw=b)
        core.unlink(fake, id_raw=b, edge="related", target_raw=a)
        assert _related_of(fake, a) == []
        assert _related_of(fake, b) == []

    def test_other_edges_on_the_target_survive(self, fake):
        a = _file(fake, title="link: the a item under test")
        b = _file(fake, title="link: the b item under test")
        c = _file(fake, title="link: the c item under test")
        core.link(fake, id_raw=b, edge="related", target_raw=c)
        core.link(fake, id_raw=a, edge="related", target_raw=b)
        assert sorted(_related_of(fake, b)) == sorted([a, c])
        core.unlink(fake, id_raw=a, edge="related", target_raw=b)
        assert _related_of(fake, b) == [c]

    def test_repeating_link_is_a_no_op_on_both_sides(self, fake):
        a = _file(fake, title="link: the a item under test")
        b = _file(fake, title="link: the b item under test")
        core.link(fake, id_raw=a, edge="related", target_raw=b)
        before = len(_update_calls(fake))
        result = core.link(fake, id_raw=a, edge="related", target_raw=b)
        assert result["status"] == "ok"
        assert len(_update_calls(fake)) == before, "the repeat wrote a body"

    def test_repeating_unlink_is_a_no_op_on_both_sides(self, fake):
        a = _file(fake, title="link: the a item under test")
        b = _file(fake, title="link: the b item under test")
        core.link(fake, id_raw=a, edge="related", target_raw=b)
        core.unlink(fake, id_raw=a, edge="related", target_raw=b)
        before = len(_update_calls(fake))
        assert core.unlink(fake, id_raw=a, edge="related", target_raw=b)["status"] == "ok"
        assert len(_update_calls(fake)) == before

    def test_each_side_is_mirrored_with_its_own_owner_and_repo(self, fake):
        a = _file(fake, title="link: the a item under test")
        b = _file(fake, title="link: the b item under test", owner="other", repo="up")
        seen = []
        core.link(
            fake, id_raw=a, edge="related", target_raw=b,
            absorb=lambda issue, owner, repo: seen.append((owner, repo, issue["number"])),
        )
        assert seen == [(OWNER, REPO, _num(a)), ("other", "up", _num(b))]

    def test_a_no_op_side_is_not_mirrored(self, fake):
        a = _file(fake, title="link: the a item under test")
        b = _file(fake, title="link: the b item under test")
        core.link(fake, id_raw=a, edge="related", target_raw=b)
        seen = []
        core.link(
            fake, id_raw=a, edge="related", target_raw=b,
            absorb=lambda *args: seen.append(args),
        )
        assert seen == []

    def test_native_edges_are_untouched_by_the_related_rewrite(self, fake):
        """Control: `blocked-by` stays one provider call and reports no
        `target_written`, which belongs to the two-write edge only."""
        a = _file(fake, title="link: the a item under test")
        b = _file(fake, title="link: the b item under test")
        result = core.link(fake, id_raw=a, edge="blocked-by", target_raw=b)
        assert "target_written" not in result["data"]
        assert _update_calls(fake) == []


class TestRelatedPartialFailure:
    """The target write is a second, independent provider write. What a failure of
    it means depends on whether a retry can ever succeed."""

    def _pair(self, fake, *, cross_repo=False):
        a = _file(fake, title="link: the a item under test")
        b = (
            _file(fake, title="link: the b item under test", owner="other", repo="up")
            if cross_repo
            else _file(fake, title="link: the b item under test")
        )
        return a, b

    def test_a_retryable_target_failure_is_an_error_marked_partial(self, fake):
        a, b = self._pair(fake)
        fake.fail_at_mutation(2, code="unavailable")  # 1 = source write, 2 = target write
        result = core.link(fake, id_raw=a, edge="related", target_raw=b)
        assert result["status"] == "error", result
        assert result["error"]["retryable"] is True
        details = result["error"]["details"]
        assert details["partial"] is True
        assert details["written"] == a
        assert details["unwritten"] == b
        assert _related_of(fake, a) == [b], "the source write must stay landed"
        assert _related_of(fake, b) == []

    def test_replay_after_a_partial_writes_only_the_target(self, fake):
        a, b = self._pair(fake)
        fake.fail_at_mutation(2, code="rate_limited")
        core.link(fake, id_raw=a, edge="related", target_raw=b)
        before = len(_update_calls(fake))
        replay = core.link(fake, id_raw=a, edge="related", target_raw=b)
        assert replay["status"] == "ok", replay
        new_calls = _update_calls(fake)[before:]
        assert [c[1:4] for c in new_calls] == [(OWNER, REPO, _num(b))], new_calls
        assert _related_of(fake, b) == [a]

    def test_a_partial_unlink_is_marked_the_same_way(self, fake):
        a, b = self._pair(fake)
        core.link(fake, id_raw=a, edge="related", target_raw=b)
        fake.fail_at_mutation(2, code="unavailable")
        result = core.unlink(fake, id_raw=a, edge="related", target_raw=b)
        assert result["status"] == "error"
        assert result["error"]["details"]["partial"] is True
        assert _related_of(fake, a) == []
        assert _related_of(fake, b) == [a]

    def test_the_source_failing_is_the_plain_error_with_nothing_written(self, fake):
        a, b = self._pair(fake)
        fake.fail_at_mutation(1, code="unavailable")
        result = core.link(fake, id_raw=a, edge="related", target_raw=b)
        assert result["status"] == "error"
        assert "partial" not in result["error"]["details"]
        assert _related_of(fake, a) == [] and _related_of(fake, b) == []

    def test_a_permanent_target_failure_is_ok_with_a_warning(self, fake):
        a, b = self._pair(fake, cross_repo=True)
        fake.fail_at_mutation(2, code="auth")
        result = core.link(fake, id_raw=a, edge="related", target_raw=b)
        assert result["status"] == "ok", result
        assert result["data"]["target_written"] is False
        assert len(result["warnings"]) == 1
        assert f"recorded on {a} only" in result["warnings"][0]
        assert b in result["warnings"][0]
        assert _related_of(fake, a) == [b]

    def test_a_permanent_target_failure_on_unlink_warns_the_same_way(self, fake):
        a, b = self._pair(fake, cross_repo=True)
        core.link(fake, id_raw=a, edge="related", target_raw=b)
        fake.fail_at_mutation(2, code="not_found")
        result = core.unlink(fake, id_raw=a, edge="related", target_raw=b)
        assert result["status"] == "ok"
        assert result["data"]["target_written"] is False
        assert f"removed from {a} only" in result["warnings"][0]

    def test_the_mirror_is_offered_the_source_even_when_the_target_fails(self, fake):
        a, b = self._pair(fake)
        fake.fail_at_mutation(2, code="unavailable")
        seen = []
        core.link(
            fake, id_raw=a, edge="related", target_raw=b,
            absorb=lambda issue, owner, repo: seen.append((owner, repo, issue["number"])),
        )
        assert seen == [(OWNER, REPO, _num(a))]


class TestLinkValidation:
    def test_self_link_rejected(self, fake):
        a = _file(fake, title="link: the a item under test")
        result = core.link(fake, id_raw=a, edge="related", target_raw=a)
        assert result["status"] == "error" and result["error"]["code"] == "validation"

    def test_unknown_edge_rejected(self, fake):
        a = _file(fake, title="link: the a item under test")
        b = _file(fake, title="link: the b item under test")
        result = core.link(fake, id_raw=a, edge="sideways", target_raw=b)
        assert result["status"] == "error" and result["error"]["code"] == "validation"

    def test_bad_target_id_rejected(self, fake):
        a = _file(fake, title="link: the a item under test")
        result = core.link(fake, id_raw=a, edge="related", target_raw="not-an-id")
        assert result["status"] == "error" and result["error"]["code"] == "validation"


class TestNativeEdgeToAPullRequest:
    """GitHub's dependency and sub-issue edges relate issues only, and refuse a
    pull request at either end with a bare 422. The refusal names the pull
    request and the edge that does take one (`related`); a 422 with no pull
    request involved keeps GitHub's own words."""

    def _pr(self, fake):
        (number,) = fake.seed_pull_requests(OWNER, REPO, 1, state="open")
        return f"{OWNER}/{REPO}#{number}"

    @pytest.mark.parametrize(
        ("edge", "pr_end", "kind"),
        [
            ("blocked-by", "target", "dependencies"),
            ("blocks", "target", "dependencies"),
            ("blocked-by", "item", "dependencies"),
            ("parent", "target", "sub-issues"),
            ("child", "target", "sub-issues"),
        ],
    )
    def test_a_pull_request_end_is_named_with_the_edge_that_takes_it(
        self, fake, edge, pr_end, kind
    ):
        issue = _file(fake, title="link: the issue item under test")
        pr = self._pr(fake)
        item, target = (issue, pr) if pr_end == "target" else (pr, issue)
        result = core.link(fake, id_raw=item, edge=edge, target_raw=target)
        assert result["status"] == "error", result
        assert result["error"]["code"] == "validation"
        message = result["error"]["message"]
        assert f"{pr} is a pull request" in message
        assert f"GitHub's {kind} relate issues only" in message
        assert "--edge related" in message
        assert fake._repo(OWNER, REPO).blocked_by == {}
        assert fake._repo(OWNER, REPO).sub_issues == {}

    def test_a_422_between_two_issues_keeps_githubs_words(self, fake):
        a = _file(fake, title="link: the a item under test")
        b = _file(fake, title="link: the b item under test")
        fake.fail_at_mutation(1, code="validation")
        result = core.link(fake, id_raw=a, edge="blocked-by", target_raw=b)
        assert result["status"] == "error" and result["error"]["code"] == "validation"
        assert "pull request" not in result["error"]["message"]

    @pytest.mark.parametrize(
        "failure",
        [core.TransportError("unavailable", "GitHub is unreachable"), OSError("reset")],
        ids=["transport-error", "os-error"],
    )
    def test_an_end_unreadable_after_the_422_keeps_githubs_words(
        self, fake, monkeypatch, failure
    ):
        issue = _file(fake, title="link: the issue item under test")
        pr = self._pr(fake)
        real_get = fake.get_issue

        def get_issue(owner, repo, number):
            # Reads that resolve the ends succeed; once GitHub has refused the
            # edge, the explaining read fails.
            if any(call[0] == "add_blocked_by" for call in fake.calls):
                raise failure
            return real_get(owner, repo, number)

        monkeypatch.setattr(fake, "get_issue", get_issue)
        result = core.link(fake, id_raw=issue, edge="blocked-by", target_raw=pr)
        assert result["status"] == "error" and result["error"]["code"] == "validation"
        assert result["error"]["message"] == "GitHub rejected the request as invalid"

    def test_unlink_refused_on_a_pull_request_keeps_githubs_words(self, fake):
        # The explanation advises linking something, which fits only `link`.
        issue = _file(fake, title="link: the issue item under test")
        pr = self._pr(fake)
        fake.fail_at_mutation(1, code="validation")
        result = core.unlink(fake, id_raw=issue, edge="blocked-by", target_raw=pr)
        assert result["status"] == "error" and result["error"]["code"] == "validation"
        assert "pull request" not in result["error"]["message"]

    def test_related_to_a_pull_request_still_links(self, fake):
        issue = _file(fake, title="link: the issue item under test")
        pr = self._pr(fake)
        result = core.link(fake, id_raw=issue, edge="related", target_raw=pr)
        assert result["status"] == "ok", result


class TestLinkCli:
    def test_link_and_unlink_through_cli(self, fake, capsys, tmp_path):
        import json

        a = _file(fake, title="link: the a item under test")
        b = _file(fake, title="link: the b item under test")
        # Run from a checkout that IS octo/repo: link writes only to its own tracker.
        project = own_tracker(tmp_path, f"{OWNER}/{REPO}")
        code = cli.run(project, ["link", a, "--edge", "blocked-by", "--to", b, "--json"], transport=fake)
        env = json.loads(capsys.readouterr().out)
        assert code == 0 and env["data"]["linked"] is True

        code = cli.run(project, ["unlink", a, "--edge", "blocked-by", "--to", b, "--json"], transport=fake)
        env = json.loads(capsys.readouterr().out)
        assert code == 0 and env["data"]["linked"] is False

    def test_link_missing_edge_is_validation_error(self, fake, capsys):
        import json

        a = _file(fake, title="link: the a item under test")
        b = _file(fake, title="link: the b item under test")
        code = cli.run(None, ["link", a, "--to", b, "--json"], transport=fake)
        env = json.loads(capsys.readouterr().out)
        assert code == 2 and env["error"]["code"] == "validation"
