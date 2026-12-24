"""Guards for two things the PR flow gets wrong quietly: the class of claim
that a GitHub closing keyword closes a backlog item, and whether Step 1 names
the command that records a suite run as well as the one that dates it.

Both defects these guards close were found the same way: by a PR that completed
cleanly and left something undone — one that merged with work outstanding, and
one that merged correctly having paid for a second full suite run to get there.

(This file also carried the PR-review evidence contract — the `commit_reviewed`
field a reviewer wrote and the caller read. That contract left with the PR
reviewer (#1129); `tests/test_pr_skill.py` pins its absence.)

**The closing-keyword claim is a class, not an instance.** A PR-review agent
dispositioned a backlog item as closed-by-the-merge because the PR body opened
with `Closes #676`. GitHub fires closing keywords only for PRs merged into the
repository's *default* branch; that PR based on `develop` against a `main`
default, so the merge closed nothing and the item stayed open through an
independent review that had explicitly signed off on its closure. The guard
below is therefore written against the keyword family rather than that one
sentence: any plugin surface that names a closing keyword must also name the
condition under which it fires.

**Honest limits (Principle 5).** These are prose guards over a curated
vocabulary, not a proof. Three things they do not do. They cannot catch a
paraphrase that never writes the keyword ("the merge will close the issue") --
the same scoping rationale `tests/test_backlog_instruction_surface.py` states for
its own vocabulary. `_paragraphs` splits on blank lines, so a whole markdown
bullet list is one "paragraph": on list-shaped surfaces the locality these guards
claim is looser than it reads, and a qualification several bullets away still
counts. And the closing-keyword check asserts that two words are *present*, not
that the claim around them is *right* -- it prevents omission, not divergence, so
a future correction to GitHub's semantics has to be applied at each site.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / "plugin"
PR_SKILL = PLUGIN / "skills" / "pr" / "SKILL.md"
BACKLOG_SKILL = PLUGIN / "skills" / "backlog" / "SKILL.md"

# Append-only history. A release note that writes `Closes #12` is recording what
# happened, not instructing anyone, and editing it to satisfy a prose guard would
# mean rewriting history to please a test.
_RECORD_FILENAMES = {"CHANGELOG.md", "change-log.md", "learnings.md", "learnings-detail.md"}


def instruction_surfaces() -> list[Path]:
    """Every live instruction surface in the repo, bounded by the property that
    justifies the guard — "prose that tells an agent what to do" — rather than by
    the directory it happens to sit in. `documentation/` carries runbooks and
    requirements that instruct exactly as `plugin/` does; excluding it would have
    left the class open at the container boundary, which is the failure this
    repo's own learnings name."""
    out = []
    for root in (PLUGIN, REPO / "documentation"):
        if not root.is_dir():
            continue
        for path in root.rglob("*.md"):
            if path.name in _RECORD_FILENAMES:
                continue
            if "archive" in path.parts:
                continue
            out.append(path)
    return sorted(out)

# The keyword family GitHub actually honours, spelled as prose writes them.
# GitHub honours the keyword only immediately before an issue reference, so
# require one -- a bare "closes the loop" is not a closing keyword. This narrows
# the match; it does not make it exact. "suggested fix #2" still matches, because
# the shape is genuinely ambiguous in prose. That residual is accepted rather than
# chased: the surface set excludes append-only records. Narrowing further would
# start missing the instruction prose this exists to catch, and a guard that
# misfires trains its reader to ignore the one real catch.
CLOSING_KEYWORD_CANDIDATE = re.compile(
    r"\b(close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s+#(?:\d+|N)\b",
    re.IGNORECASE,
)

# The three past-participle members. Only these can read as an adjective; the
# imperative and third-person forms (`Closes`, `fix`) cannot, which is why the
# determiner rule below is scoped to this set and not to the whole family. That
# scoping -- NOT the presence of backticks -- is what keeps "the `Closes #N`
# keyword" matching: `Closes` is not in this set, so no determiner can excuse it.
_PARTICIPLES = frozenset({"closed", "fixed", "resolved"})

# A determiner immediately before a participle makes the adjectival reading the
# natural one -- "the closed #422" describes an issue's state. Not every member
# forecloses a verb reading in the abstract ("one closed #5" can parse as subject
# plus verb); what makes the exclusion safe is narrower and empirical -- prose
# giving GitHub an instruction reaches for `Closes #N`, never for these shapes.
# The list is open on purpose: a writer reaching for "every closed #19" means
# what one reaching for "the closed #19" means. Add to it rather than letting a
# true adjective redden the suite.
_DETERMINERS = frozenset(
    """the a an this that these those its their his her our your my
    every each any some no one both either neither""".split()
)

# Whitespace-insensitive by construction, because this repo hard-wraps at ~100
# columns: "the closed #422" and "the\nclosed #422" are the same sentence, and a
# rule keyed to a literal space would fire on one and not the other purely by
# where the line broke. The live sentence that prompted this rule tripped the
# guard only because both words happened to land on one line.
_DETERMINER_BEFORE = re.compile(r"(\w+)\s+$")


def names_closing_keyword(text: str) -> bool:
    """True when `text` uses a GitHub closing keyword as an INSTRUCTION.

    An issue described as closed is not an instruction to close one. Every
    candidate survives unless it is a participle behind a determiner -- the one
    shape in the family that instruction prose never uses."""
    for match in CLOSING_KEYWORD_CANDIDATE.finditer(text):
        if match.group(1).lower() not in _PARTICIPLES:
            return True
        preceding = _DETERMINER_BEFORE.search(text[: match.start()])
        if preceding is None or preceding.group(1).lower() not in _DETERMINERS:
            return True
    return False


def _paragraphs(text: str) -> list[str]:
    return [p for p in re.split(r"\n\s*\n", text) if p.strip()]


class TestClosingKeywordClaims:
    @pytest.mark.parametrize("path", instruction_surfaces(), ids=lambda p: p.name)
    def test_closing_keyword_is_never_named_without_its_condition(self, path: Path):
        """Wherever a plugin surface names `Closes #N` and friends, the same
        paragraph must name the default-branch condition. Paragraph scope, not
        file scope: a qualification three sections away is not read by someone
        following the sentence in front of them."""
        for para in _paragraphs(path.read_text()):
            if not names_closing_keyword(para):
                continue
            qualified = "default" in para.lower() and "branch" in para.lower()
            assert qualified, (
                f"{path.relative_to(REPO)} names a GitHub closing keyword without saying "
                "it fires only for merges into the repository's DEFAULT branch. On a "
                "gitflow base the keyword is inert and the item silently stays open.\n\n"
                f"Paragraph:\n{para[:400]}"
            )

    @pytest.mark.parametrize(
        "prose",
        [
            "Closes #123",
            "Fixes #7",
            "Resolves #9",
            "Closes #N",
            "Closed #55 by hand",
            "a `Closes #N` line for each item",
            "the `Closes #N` keyword",
            "the Closes #N keyword",
            "was closed #422 by the release",
        ],
    )
    def test_the_keyword_shapes_instruction_prose_uses_still_match(self, prose: str):
        """The guard's reach, pinned against a narrowing that quietly un-covers
        the prose it exists for.

        The last two are the boundary cases. `the Closes #N` survives its
        determiner because `Closes` is not a participle -- backticks are
        irrelevant, and a rule that leaned on them would let `the Closes #N`
        through. `was closed` survives because "was" is not a determiner: the
        exclusion is deliberately narrow, and anything it cannot positively
        identify as adjectival stays covered."""
        assert names_closing_keyword(prose), (
            f"{prose!r} no longer reads as a closing keyword, so a paragraph "
            "containing it would skip the default-branch check. That check is "
            "what stops a gitflow PR promising a close the merge never fires."
        )

    @pytest.mark.parametrize(
        "prose",
        [
            "adjacent to the closed #422",
            "a fixed #19",
            "this closed #422",
            "every resolved #5",
            "its fixed #7",
            # Hard-wrapped: the same sentence, broken where ~100 columns fall.
            "a note adjacent to the\nclosed #422, which shipped",
        ],
    )
    def test_a_participle_behind_a_determiner_is_not_a_keyword(self, prose: str):
        """An issue described as closed is not an instruction to close one, and
        the determiner is what settles it. Live prose hit this and reddened the
        suite; the repair belongs in the classifier, because the alternative is
        reflowing correct English to satisfy a guard -- which teaches every later
        author that the guard, not the sentence, decides how they write.

        The wrapped case is not hypothetical padding. This repo hard-wraps at
        ~100 columns, so whether a determiner and its participle share a line is
        an accident of column count; the sentence that first reddened the suite
        tripped it only because they happened to."""
        assert not names_closing_keyword(prose), (
            f"{prose!r} matches as a GitHub closing keyword, but the determiner "
            "makes the adjectival reading the natural one, and no instruction prose "
            "uses that shape. A false positive here "
            "trains readers to ignore the one real catch."
        )


class TestIssuesBackendCloseIsDeferred:
    """The remedy this bugfix installs, pinned. Without these, deleting the
    deferral from either surface leaves the whole suite green — a bugfix whose
    behavioural fix has no regression test, in a repo whose idiom is to pin
    exactly such prose norms.

    Class-scoped where it can be: the timing rule has ONE owner, and what the
    other surfaces must not do is restate it. That is checkable — a surface that
    tells the reader to archive "now, on this branch" unconditionally is asserting
    the timing itself."""

    def test_backlog_skill_owns_the_timing_and_splits_it_by_backend(self):
        """`skills/backlog/SKILL.md` is the single home. It must name both
        backends where it states when the call runs — the unconditional version
        was false for every Issues-backend product (#697)."""
        text = BACKLOG_SKILL.read_text()
        para = next(
            (p for p in _paragraphs(text) if "When to mark shipped" in p), None
        )
        assert para, "`skills/backlog/SKILL.md` lost its 'When to mark shipped' rule"
        block = text[text.index(para):text.index(para) + 3000]
        assert "Markdown backend" in block and "Issues backend" in block, (
            "The 'When to mark shipped' rule no longer splits by backend. Archiving is "
            "atomic with the merge only when it IS a commit: a markdown archive is a file "
            "edit and rides the branch, an Issues close is an API call that does not."
        )
        assert "backlog_service_repo" in block, (
            "The rule must name the scalar that selects the backend, or the reader "
            "cannot tell which half applies to them."
        )

    def test_pr_skill_defers_the_close_to_the_merge_and_names_the_step(self):
        skill = PR_SKILL.read_text()
        assert "Close the backlog items this PR resolves" in skill, (
            "The Merge Flow lost its named close step — the sole discharge point for the "
            "deferral Step 1d makes."
        )
        step_1d = skill[skill.index("Step 1d"):skill.index("### Step 2")]
        assert "Close the backlog items this PR resolves" in step_1d, (
            "Step 1d defers the Issues-backend close but no longer names where it lands. "
            "A deferral with no named target is a drop."
        )

    def test_the_close_step_follows_the_merge_and_precedes_the_cleanup(self):
        """Ordering is the property, so assert the order — not the numbers. The
        close fires right after the merge it is owed by, and before the cleanup
        that moves this worktree off the branch: a close numbered after the
        cleanup is one more step for a session to end before reaching. (It also
        used to precede the PR-review evidence deletion; that step left with the
        reviewer.)"""
        skill = PR_SKILL.read_text()
        merge_flow = skill[skill.index("## Merge Flow"):]
        merge_at = merge_flow.index("gh pr merge --merge")
        close_at = merge_flow.index("Close the backlog items this PR resolves")
        # The branch-cleanup step is the one `git-tidy --after-merge` call.
        cleanup_at = merge_flow.index("git-tidy --after-merge")
        assert merge_at < close_at < cleanup_at, (
            "The close must come right after the merge and before the branch "
            "cleanup — this step is its own only detector."
        )

    def test_no_surface_restates_the_timing_as_unconditionally_on_the_branch(self):
        """The class: any live instruction surface that tells the reader WHEN to
        archive a backlog item is restating the timing the backlog skill owns —
        and every such restatement found so far took the on-branch form, which is
        false on the Issues backend. The owner's own rule paragraph is exempt: it
        states the branch case as one half of an explicit split, which is the
        correct form. The exemption is scoped to that paragraph and not to the
        owner FILE — the file-wide version hid a live member sitting three
        sections below the rule.

        Matched as a family of phrasings rather than the one sentence that broke,
        because pinning that sentence would pass the moment someone reworded it.
        The residual limit is real and stated in the module docstring: a
        paraphrase outside the family still escapes. What this buys is that the
        obvious rewordings do not."""
        # Each names a TIME for the call. "on the branch that closes it" is the
        # owner's own phrasing and appears in its routing sentences, so it is
        # matched too -- only the rule paragraph itself is exempt.
        TIMING_CLAIMS = re.compile(
            r"archive it now"
            r"|now, on this branch"
            r"|on this branch,? so it ships"
            r"|so it ships in this PR"
            r"|archiv\w+ (?:an? )?item \*?on the branch",
            re.IGNORECASE,
        )
        offenders = []
        for path in instruction_surfaces():
            for para in _paragraphs(path.read_text()):
                # The owner's OWN rule is the one place a timing may be stated,
                # and it states both halves. Two narrowings, each from a real
                # miss: exempting the whole owner FILE hid a live member three
                # sections below the rule, and keying the exemption on the
                # section NAME re-exempted it the moment it routed to the owner
                # by that name. The key is the rule's own opening clause, which
                # only the rule itself carries.
                if path == BACKLOG_SKILL and "the timing rule lives here" in para:
                    continue
                if "status=shipped" not in para:
                    continue
                hit = TIMING_CLAIMS.search(para)
                if hit:
                    offenders.append(
                        f"{path.relative_to(REPO)}: ...{hit.group(0)}... in {para[:160]}"
                    )
        assert not offenders, (
            "These surfaces state WHEN a backlog item is archived, which the backlog "
            "skill's 'When to mark shipped' rule owns — and state it in the on-branch "
            "form that is false on the Issues backend, where an API close on an unmerged "
            "branch survives an abandoned PR. Route to the owner instead of "
            "restating:\n" + "\n".join(offenders)
        )


class TestEveryRerunRunsTheFlakyTestsBullet:
    """Create Step 1d owns what a flake earns: an item, or word to the user when
    its item is already closed. Every later point where the suite may have run
    again runs that bullet by name. Points that restated it instead each lost a
    part of it: the Update Flow filed flakes and told nobody of a closed item."""

    def test_the_bullet_tells_the_user_about_a_closed_item(self):
        bullets = [p for p in PR_SKILL.read_text().splitlines() if p.startswith("- **Flaky tests:**")]
        assert len(bullets) == 1
        assert "If that item is closed, tell the user" in bullets[0]

    def test_each_rerun_point_names_the_bullet(self):
        reruns = [p for p in PR_SKILL.read_text().splitlines() if "If the suite ran" in p]
        assert len(reruns) == 2, "Create Step 4 and the Update Flow"
        for line in reruns:
            assert "Step 1d's **Flaky tests** bullet on it" in line, line[:120]


class TestThePreferenceRowsDecideWhoOpensAPr:
    """An owner who set `PR creation` or `PR merge` to `automatic` was still
    asked, because the digest every session reads said not to open a PR unless
    asked. Every shipped sentence that says when to open or merge a PR defers
    to the rows, and keeps the ask where no row allows it."""

    @pytest.mark.parametrize(
        ("surface", "start", "still_asks"),
        [
            ("methodology/session-digest.md", "Open and merge PRs", "else ask"),
            ("methodology/building.md", "**Open and merge as", "with no row, ask"),
            ("methodology/session-hygiene.md", "*approve* (", "except a PR or merge `project-preferences.md` allows"),
            ("templates/build-plan.md", "`/prawduct:pr create` is gated on it", "with no row, ask"),
            ("skills/janitor/SKILL.md", "- Open and merge PRs", "with no row, ask"),
        ],
    )
    def test_the_sentence_defers_to_the_rows(self, surface, start, still_asks):
        text = (PLUGIN / surface).read_text()
        assert text.count(start) == 1
        sentence = " ".join(text[text.index(start):][:260].split())
        assert "`project-preferences.md`" in sentence
        assert still_asks in sentence

    def test_a_pr_the_rows_do_not_allow_is_never_closed_as_complete(self):
        # A turn labelled COMPLETE says nothing is owed, so a branch whose PR
        # needs the owner's word would be left behind without a mention.
        text = (PLUGIN / "methodology/session-hygiene.md").read_text()
        start = "- `COMPLETE` — nothing needs to."
        assert text.count(start) == 1
        bullet = " ".join(text[text.index(start):].split("\n\n", 1)[0].split())
        assert "a PR or merge the rows do not allow is an ask you still owe, so `YOUR TURN`" in bullet

    def test_no_shipped_prose_waits_for_the_user_to_ask_for_a_pr(self):
        waits = re.compile(
            r"unless asked|when the user asks for a PR|wait for the user to (?:ask|request)", re.IGNORECASE
        )
        assert waits.search("Don't create PRs unless asked")
        surfaces = [p for d in ("methodology", "templates", "skills") for p in (PLUGIN / d).rglob("*.md")]
        assert len(surfaces) > 20
        found = [
            f"{p.relative_to(PLUGIN)}: {line.strip()[:120]}"
            for p in surfaces
            for line in p.read_text().splitlines()
            if waits.search(line) and re.search(r"\bPRs?\b", line)
        ]
        assert found == []


class TestStepOneNamesTheRecorder:
    """Step 1 tells the caller to run the suite; it must also name the command
    that RECORDS one, because the two are the same command and only one of them
    is discoverable.

    The defect this closes was paid in wall clock, not correctness. Step 1 said
    "when you do run, write fresh evidence so the next caller can skip it" and
    named no command, so a caller ran the declared suite by hand and then asked
    `test-evidence record` to ingest the counts. With a `test_command:` declared
    that is refused (the runner emits JUnit, so hand-typed counts are the weakest
    posture available), and the hand-run emitted no report to ingest instead —
    leaving a second full suite run as the only way forward. Bare
    `prawduct-hook test-evidence record` runs the declared command, substitutes
    `{junit_xml}` where the repo declares `test_command:`, and falls back to
    pytest where it does not — which is the default, since the template ships
    that key commented out.

    Bounded to the paragraph rather than the file: `SKILL.md` names
    `test-evidence` in other steps, so a file-wide substring check would pass
    with the instruction itself silent — the shape this repo's learnings call a
    guard that cannot go red.
    """

    def _suite_paragraph(self) -> str:
        paras = [
            p for p in _paragraphs(PR_SKILL.read_text())
            if "test-status" in p and "run the suite" in p
        ]
        assert len(paras) == 1, (
            "Expected exactly one Step 1 paragraph instructing the caller about the "
            f"suite; found {len(paras)}. If the step was split, re-bound this guard "
            "rather than widening it to the file."
        )
        return paras[0]

    def test_the_instruction_names_the_recorder_command(self):
        para = self._suite_paragraph()
        assert "test-evidence record" in para, (
            "Step 1 tells the caller to run the suite without naming "
            "`test-evidence record`. A caller who runs the declared suite by hand "
            "cannot record it — `--from-counts` is refused when `test_command:` is "
            "declared — so the omission costs a second full suite run."
        )

    def test_the_recorder_clause_survives_for_a_repo_that_declares_nothing(self):
        """Naming the recorder is only safe prose while the sentence also covers
        the repo that declares no `test_command:`.

        `plugin/templates/project-state.yaml` ships that key commented out, so
        undeclared is the DEFAULT consumer state: there `record` falls back to
        pytest, which exits 2 for a non-Python product. An earlier draft of this
        clause asserted the declared command unconditionally and left such a
        reader with nowhere to go, because the same edit dropped the ingest
        on-ramps from the skill's view. Without this guard that draft comes back
        green — the sibling above only asks whether the recorder is *named*.
        """
        para = self._suite_paragraph()
        assert "fallback" in para or "else a pytest" in para, (
            "Step 1 names the recorder without saying what it runs for a repo "
            "that declares no `test_command:` — the default consumer state."
        )
        for route in ("--from-junit", "--from-counts"):
            assert route in para, (
                f"Step 1 no longer names `{route}`. A product whose toolchain the "
                "fallback cannot run needs an on-ramp named where it is reading."
            )

    def test_the_paragraph_quotes_the_labels_the_command_actually_prints(self):
        """The prose tells a PR agent to read a printed label; pin both ends.

        Step 1 hard-codes the two strings `test-status` puts in front of its
        reason. Nothing otherwise ties them to the code, so a reword on either
        side leaves the skill instructing an agent to look for a string the
        command never prints — with the suite green, because the only other
        assertions on this file are token counts.

        The literals are IMPORTED, never retyped here: a second hand-copy would
        make this guard agree with a stale prose copy instead of grading it.
        Goes red if either constant is reworded without the prose following.
        """
        import sys  # noqa: PLC0415
        sys.path.insert(0, str(PR_SKILL.parents[3]))
        from lib import gates  # noqa: PLC0415 — mirrors the other lib unit tests

        para = self._suite_paragraph()
        for label in (gates.CURRENT_TREE_LABEL, gates.CURRENT_SESSION_LABEL):
            assert label in para, (
                f"Step 1 tells the caller to read the printed label but does not "
                f"quote {label!r}, which is what `test-status` prints. Update the "
                "prose to match `lib.gates`, not this test."
            )

    def test_the_paragraph_does_not_claim_exit_0_proves_tree_coverage(self):
        """The #767 claim, pinned negative AND positive.

        The negative alone is satisfied by deleting the sentence; the positive
        alone is satisfied by a paragraph that states the disjunction and then
        overclaims anyway. Both are needed, and the negative is matched on the
        exact phrasing that carried the defect rather than on any sentence
        containing the word "tree".
        """
        para = self._suite_paragraph()
        assert "covers the current tree" not in para, (
            "Step 1 again claims exit 0 means the evidence covers the current "
            "tree. The session-fresh disjunct never reads the tree (#767)."
        )
        assert "session-fresh" in para and "tree-valid" in para, (
            "Step 1 must still state BOTH grounds for exit 0 — a paragraph that "
            "merely drops the false claim leaves the caller unable to read the "
            "label it is told to read."
        )

    def test_the_instruction_still_leads_with_the_freshness_check(self):
        """The recorder sentence must not displace the cheaper answer. Running
        nothing at all is the best outcome, and `test-status` is what licenses
        it; a paragraph that only named the recorder would spend a suite run on
        every PR."""
        para = self._suite_paragraph()
        # Precondition, stated rather than assumed: without it `.index` raises
        # ValueError and this test reports the SIBLING's defect as its own.
        assert "test-evidence record" in para, (
            "The recorder is not named at all — see "
            "test_the_instruction_names_the_recorder_command; this guard asks "
            "only about ORDER and cannot speak to its absence."
        )
        assert para.index("test-status") < para.index("test-evidence record"), (
            "Step 1 now reaches for the recorder before the freshness check. "
            "`test-status` exit 0 means no run is needed at all."
        )
