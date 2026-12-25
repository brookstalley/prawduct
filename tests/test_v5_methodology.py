"""Tests for v5 methodology and Critic updates.

Verifies that methodology files, Critic instructions, and cross-cutting concerns
are internally consistent and reflect v5 concepts.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent / "plugin"
REPO_ROOT = Path(__file__).resolve().parent.parent


def read_file(rel_path: str) -> str:
    base = REPO_ROOT if rel_path.startswith(".prawduct/") else ROOT
    return (base / rel_path).read_text()


# MERGE 2026-09-15 (#759 develop sync). The readings below that moved did so because
# BOTH lineages now sit in one tree: this branch's learnings-v2 edits and develop's
# review-loop-termination / upstream-report-bug / live-review-rule edits. Nothing was
# written to spend a ceiling — every number is `estimate_tokens` on the MERGED file, and
# each ceiling is ratcheted to exactly one over its reading, so the merge banks no slack
# and the next addition pays normally. Earlier dated entries in this file are history and
# were left exactly as they were: they record what was true when written.

def estimate_tokens(text: str) -> int:
    return int(len(text.split()) * 1.3)


def assert_inert_count_cap(text: str, path: str) -> None:
    """Both Critic protocol files make an item whose only subject is an inert
    count an observation, and both must carry it in the same place: INSIDE the
    Observation entry of the severity legend (the entry that was NOTE before
    `note` stopped being a finding severity).

    **Placement is the substance and is asserted, not assumed.** A reviewer
    resolving "what severity is this?" reads the legend entry for the severity
    it is weighing; a cap parked in its own paragraph is met either before
    there is a finding to apply it to, or not at all. This repo has shipped
    present-and-inert instruction twice with every artifact-measuring guardrail
    green — `SKILL.md`'s header, and the near-miss that drafted the
    verify-resolutions narrowing into `## Severity`, which sits below all three
    goal sections. The legend entry is the right home here for the opposite
    reason: it is a lookup, and it already owns the parent rule (record-only
    prose is a NOTE).

    **The three components are the cap, not decoration.** A bare "rate it NOTE"
    still hands the builder a defect report, and a builder fixes defect
    reports — which is the commit that buys the next round. The finding has to
    say the number is *right to leave alone*, which takes all three: the true
    figure (or the builder cannot check the claim), that nothing reads it, and
    that no edit is wanted.
    """
    note_bullet = next(
        (
            ln for ln in text.split("\n")
            if ln.lstrip().startswith("- **Observation**") and "ambiguous" in ln
        ),
        None,
    )
    assert note_bullet, f"{path} has no Observation entry in its severity legend"
    assert "inert count" in note_bullet, (
        f"{path} states the inert-count cap outside the Observation legend entry (or "
        "not at all) — a reviewer picking a severity reads the entry, not the file"
    )
    for component, why in (
        ("true figure", "the builder cannot check the claim without the number"),
        ("nothing reads it", "'stale' without 'inert' is just a defect report"),
        ("no edit is wanted", "the only clause that stops the fix commit"),
    ):
        assert component in note_bullet, f"{path}'s cap dropped {component!r} — {why}"


#: The ACTUAL token count of each budgeted file, as last measured. The per-file
#: `test_token_budget` assertions are *ceilings*; this is the reading, and one
#: test below pins it.
#:
#: **Why a table instead of a number in the accounting prose.** Each budgeted
#: file carries a comment narrating what an edit cost and what paid for it, and
#: those narratives kept going stale: on 2026-07-30 a single chunk shipped a
#: post-trim figure that was 4 tokens off, then took its *starting* figure from
#: the previous entry's ending figure — which two earlier chunks had already
#: invalidated by editing the file without updating it. A stale tally propagated
#: into a fresh tally that was wrong for a second reason.
#:
#: This is `record_lint`'s `suite-total-claim` rule applied one level in: do not
#: keep a prose copy of a figure a mechanism can own. The narratives stay (they
#: record *why* an edit was affordable, which no test can); the current reading
#: lives here, where a wrong number fails instead of misleading.
#: **The on-demand methodology guides carry a READING and no ceiling**
#: (decision 2026-08-19, #688; owner-selected from three framed options).
#:
#: #688's premise was wrong and the correction changed the answer. It said
#: `reflection.md` was "the only on-demand methodology guide with no entry" —
#: measured, `discovery.md` (4752) and `planning.md` (4301) were unbudgeted
#: too, and `discovery.md` is LARGER than budgeted `building.md`. So the real
#: state was that on-demand guides were unbudgeted **as a class** with
#: `building.md` the lone exception, which makes this a policy question rather
#: than a bookkeeping line — and answering it for one file would have left two
#: larger ones in the state the issue objected to.
#:
#: **Why a reading and not a ceiling.** The yield #688 names is *undeclared
#: growth*, and a reading delivers exactly that: change the file without
#: restating its size and the assertion below goes red carrying the number to
#: write. A ceiling is a different control — it blocks the growth itself — and
#: these files are the ones where growth is CHEAP. Their cost is opt-in, paid
#: only by a session that opens them, which is precisely why
#: `governance-surface-dedup` moved the standing block's full shape into
#: `reflection.md` rather than the always-injected digest. Pricing the cheap
#: destination would invert the incentive four chunks were spent building
#: (`reflection.md` went 3001 → 4529 in two days, and most of that was that
#: relocation working as designed).
#:
#: **How this discharges `nonfunctional-requirements.md` § Direction**
#: ("proportionality ratchets both ways — every new control must emit its yield
#: observably"). This is an **accounting** control, not a blocking one. It
#: cannot fire-and-annoy, because it never refuses a change — only an
#: unrecorded one — so the failure mode the norm targets (repeated firings, no
#: blocking yield) is unreachable by construction. Its yield IS its emission:
#: every entry below is dated, carries what caused the delta, and the whole
#: history is `git log -p` on this dict. Not a machine-readable fact stream,
#: and it does not need to be for a control that blocks nothing.
#:
#: **What would reverse this**, in either direction: an on-demand guide whose
#: growth is repeatedly recorded and never justified — that is a ceiling's
#: case, and the readings are what would prove it — or a measured session
#: opening a guide it did not need, which is an argument about *routing*, not
#: about size. What separates this class from the files that DO carry a ceiling
#: is not size but who pays: an on-demand guide costs only the session that
#: opens it, while `skills/critic/SKILL.md` is loaded by every Critic dispatch
#: whether or not anyone chose it — which is why that file's reading sits beside
#: a ceiling and these three do not.
#:
LAST_MEASURED_TOKENS = {
    # -1 on 2026-08-13: the evidence-model paragraph said a rebase/amend
    # "demands a fresh look", which the base-advance transfer falsified — the PR
    # gate can now close one case of that gap by computation. Narrowed to "opens
    # a gap", which is what stayed true, and which costs a word less than the
    # remedy it used to name.
    # -1 on 2026-08-13 (net): the comment policy gained the archaeology rule —
    # review/finding ids never ship, and a comment recounting history is a
    # deletion rather than a rewrite. Paid for entirely inside the file, and
    # a token over: the Blocking-findings paragraph restated the disposition
    # menu and the disagreement rule that "Resolve findings" already owns
    # (only "warnings and notes gate nothing" was its own), the Critic-review
    # step said "runs as a separate agent" a second time, and the seven goal
    # names were spelled out beside the pointer to the file that defines them.
    # -86 on 2026-08-19: a CUT, not a relocate. This file restated the whole
    # three-label standing-block shape -- the fenced block, the `---` rule, the
    # trigger, the three failure modes -- while `reflection.md` owns it and the
    # session digest injects it unconditionally. A reader of THIS file has
    # already been handed the shape by the digest before they open it, so the
    # copy here was a second authoritative statement of a fact with a home
    # (`artifacts/architecture.md` § Direction). What stays is the clause only
    # this file can make: `SAFE TO CLEAR` binds to ITS steps 1-7. The ceiling
    # was ratcheted down with the cut, so the standing trim-or-relocate rule is
    # enforced structurally here rather than asserted in prose.
    # +6 on 2026-08-19 (#687): the work-cycle limit was re-priced. It stated one
    # rule on TWO rationales with different expiry dates and a chunk count
    # proxying for both. The compaction half is CEDED (Principle 26 — the
    # cession itself is recorded in the change-log, which is where a re-pricing
    # belongs; purpose.md's responsibility ledger, its eventual home, is not
    # built); the review-scope half survives, re-justified on the reviewer's
    # ATTENTION rather than its window, which is why larger windows do not erode
    # it; the number retires in favour of the diff-size unit the roster rule
    # already uses. Paid for in place, NOT by a bump: the Modes section restated
    # what each of the four modes covers, three lines above its own pointer to
    # the file that defines them and that the reader is told to open. What it
    # keeps is the two facts a reader needs BEFORE opening it (`cumulative`
    # feeds the PR gate; `verify-resolutions` alone records resolutions), which
    # is the part a pointer cannot carry.
    #
    # The cut went FURTHER than the addition, which is why this reading is below
    # where the branch started: the Modes section named
    # `skills/critic/review-cycle.md` three times in five lines — once in the
    # gloss, once in a fail-safe sentence, once in a following aside — while the
    # first draft of the trim ADDED a fourth by pointing at a "per-mode table
    # below" that is not in this file. Merged to one pointer carrying both the
    # per-mode table and the fail-safe. CEILING RATCHETED 4730 -> 4718 with the
    # cut, per the standing rule: slack left behind is a loan the next edit
    # collects silently and green.
    # -53 then +40 on 2026-08-21 (net -13, 4774 -> 4761): the delegation guide's
    # pointer, funded by a CLASS rather than by words — rules the
    # always-injected `session-digest.md` states in full, restated here beyond
    # the part only this file owns. Checked per item, not assumed: (1) Exception
    # Handling's two language-syntax bullets and its "the general waiver
    # mechanism (`docs/waivers.md`)" sentence — the digest gives the pragma
    # string verbatim AND names `docs/waivers.md`, so what stayed is the part it
    # does not carry (when a broad catch is legitimate, that the comment goes on
    # the catch line, and the canary/Critic behaviour); (2) "Two session files,
    # two owners" — the digest owns both the ownership split and the
    # don't-write-there rule, so what stayed is the regeneration inputs and
    # `handoff preview`, which nothing else states; (3) the norm-departure
    # sentence's "never a silent divergence" and "Norms bind; descriptions
    # track" — the digest's own norms bullet, word for word. The TELL ("a norm
    # edited to bless your own code") is in that class too — the digest states
    # it — and was kept anyway, deliberately: it is the clause that makes the
    # tripwire fire, and this file is where a builder is standing when a norm
    # surfaces mid-build. A cut is a judgment about the reader's position, not
    # a rule that every duplicate goes.
    #
    # This is the audit the 4718 -> 4800 raise below skipped. That raise was
    # taken to buy the verification-ceiling rule's *why* without first asking
    # whether a removable class existed — and one did. The ceiling is ratcheted
    # with the cut (4800 -> 4775), so the 25 tokens the audit recovered are
    # given back rather than left as slack for the next edit to spend green.
    #
    # +3 on 2026-08-21 (Critic R-1, same chunk's second pass, 4761 -> 4764). The
    # permissive "also when chunks are independent and parallelizable" survived
    # the chunk built to replace it — and that is the line that was in force for
    # the whole 0.34% measurement, in the file a builder MUST read, while the
    # default lived only in an on-demand guide the pointer sold as "the
    # questions worth asking". A coordinator reading this file and stopping got
    # a permission where R18 says it needs a default. Now it states the default.
    # Paid for almost entirely in place: the override cases (clean context, large
    # main context) are content `delegation.md` owns canonically under this
    # plan's Module Boundaries, so restating them here was the duplication, and
    # the two paragraphs merged into one, dropping a second pointer lead-in.
    # +10 on 2026-08-21 (Chunk 02), 4764 -> 4774, ceiling untouched at 4775.
    # R6 names TWO placements and only one had landed: the delegation question
    # also arrives at a CHUNK CLOSE, and this file is the only surface a
    # coordinator reads there. Paid for in place, in the same bullet: "then the
    # combined suite and Critic" was a third statement of what "What stays in
    # the main agent" owns two paragraphs down, in this same section. The clause
    # carries the trigger ONLY — the why (a plan-time partition is a default,
    # re-checked against what the machine is actually doing) is `delegation.md`'s,
    # and the coordinator is told to open that before fanning out. ONE token of
    # headroom now, so the next addition trims.
    # 4774 -> 4773 on 2026-08-21 (Critic R-1, same chunk): the clause was in
    # the `**Parallel chunks:**` bullet, which addresses a coordinator already
    # fanning out — while the reader it exists for is the one whose plan says
    # serial. Moved to the section preamble, which is unconditional and already
    # states the default. It also got SHORTER there: "when load is finally
    # knowable" was the why, and `delegation.md` owns that ("a default, not a
    # commitment: re-check it at dispatch against what the machine is actually
    # doing") one sentence before the pointer telling you to open it.
    # -10 on 2026-08-21 (Chunk 04's cumulative, R-13), 4773 -> 4763, ceiling
    # ratcheted 4775 -> 4765 with the cut. The rationale is at the ceiling
    # assertion, which is where this file's cuts are narrated.
    # -3 on 2026-08-21, 4763 -> 4760, ceiling ratcheted 4765 -> 4762. A CUT that
    # made the rule simpler: `closed-by:` left the mutable-id exemption list.
    # It was there because the handle used to be allowed to be a chunk id, and a
    # bare chunk id names no plan -- it fails the very test Principle 13 states
    # one sentence later. With the handle required to name the work, the entry
    # needs no exemption and the sentence needs no clause.
    # -5 on 2026-08-21: the ad-hoc trigger reached the delegation section, and
    # paid for itself with room over. What funded it was the pointer's own table
    # of contents — "what overrides that default and what defeats it, what a
    # brief must say, and the anti-patterns each with its tell" enumerated the
    # headings of a file the same sentence tells the reader to open, which is
    # the removable class exactly. What replaced it is the discriminator a
    # reader actually needs to choose between the two files: the guide is the
    # judgment, this section is the mechanics. No prose moved between files —
    # delegation.md already owned every heading that clause listed.
    # NOT a general rule about enumerations: `skills/methodology/SKILL.md` keeps
    # (and grew) the same list, because its reader is choosing AMONG seven files
    # and has not picked one yet. What made the clause removable here is that
    # this reader has already decided to delegate, so the enumeration answers a
    # question they are no longer asking.
    # +/-0 on 2026-09-01 (#547): Boundary Investigation gained the INBOUND
    # direction -- read the producer's emitted signal sequence when you write a
    # consumer -- because Critic Goal 1 blocks on that mismatch in `chunk` mode
    # and nothing guided the builder toward it. PAID FOR IN PLACE, at the
    # ceiling rather than through it, and funded by the same class the delegation
    # pointer used: rules the always-injected `session-digest.md` states in full,
    # restated here beyond the part only this file owns. (1) the "pre-existing"
    # exception's enumeration ("tests, broad exceptions, stale artifacts,
    # anything: fix it, or flag it") -- the digest gives the list and the
    # flag-why clause verbatim, so what stayed is the binding this file owns:
    # every session starts clean; (2) "Never write Critic findings yourself" as
    # its own paragraph, folded into the sentence above it -- the digest carries
    # the rule AND its why ("the independence is the whole value"), and "if the
    # agent is slow, wait" was the neighbouring "Don't poll" a second time; (3)
    # Exception Handling's opening and closing sentences -- "catch specific
    # exceptions", the two syntax examples, and "no waiver can justify silencing
    # errors" are all the digest's bullet, so what stayed is when a broad catch
    # is legitimate, that the comment goes on the catch line, and the
    # canary/Critic behaviour; (4) the PR default's restatement of itself ("do
    # not create PRs proactively; only use /prawduct:pr when the user explicitly
    # requests it" says the heading sentence twice), leaving the heading plus the
    # preference that overrides it.
    # -4 on 2026-09-01 (#300): the dispatcher-side verification rule -- a
    # delegate's "Done" on a REMOVAL or a SWEEP is a claim, re-derived before
    # acceptance -- reached the Delegating section, and came in under what it
    # cost. Weak-model failures cluster here (premature "Done", over-broad
    # allowlists, 5-15% inventory undercounts, all already a learning in a
    # consuming product), and the guide said nothing about verifying a
    # subagent's report. Funded, again, by the digest-states-it-in-full class:
    # (1) the durable-prose rule's chunk-number instance and its bookkeeping
    # exception -- the digest carries both, so what stayed is the clause only
    # this file owns (review and finding ids never ship, history lives in
    # commits and the change-log) plus the worked example; (2) "ticking the LAST
    # box disarms the Stop hook's gates -- review first, tick after", which is
    # the digest's Status bullet word for word, leaving the Context block that
    # nothing else states; (3) "never silently *invent* a requirement any more
    # than you'd *drop* one", the digest's requirements bullet verbatim -- and
    # the digest already points AT this section for the tripwires, which are
    # what it does not carry and what stayed.
    # -4 on 2026-09-01 (#284): the mid-build assumptions checkpoint -- re-check
    # the plan's `[ASSUMPTION: ...]` entries as code reveals new facts. This was
    # the last of the item's four sub-items still open; the emphasis-escalation
    # half (CLAUDE.md's "STOP. Read this before writing ANY code" caps) and the
    # Foreign-API compression were discharged by the 2026-07 prose diet.
    # Assumptions were recorded at plan time by `planning.md` and never
    # checkpointed by anything afterwards, which is the shape the item names:
    # a decision taken on the user's behalf that, unrevisited, is never
    # confirmed.
    #
    # Funded in place again, and this time out of THIS file's own redundancy
    # rather than the digest's: (1) the opening sentence stated the work cycle
    # six lines above the definition that states it in full -- and stated it
    # INCOMPLETELY, stopping at verify where the real cycle runs through Critic
    # and reflect, so the shorter form was also the wrong one; (2) two Common
    # Traps restated the sections directly above them ("Uninvestigated
    # decisions" is Decision Research, "Tuning a mechanism you haven't read" is
    # the cheap-check gate), and both are prose-pinned by NAME, so what a trim
    # can remove is the restated body and not the entry.
    # +7 on 2026-09-01 (#299): two of the four weaker-model scaffolds, placed
    # where the judgement is actually made. (a) The 3-4-FILE TIEBREAK -- the
    # classification heuristic named 1-2 and 5+ and left the middle to taste,
    # which is a judgement offload with nothing behind it; the tiebreak turns on
    # blast radius (contract surface / dependency / state outliving the
    # process), not on taste. (b) The RED-BASELINE PROTOCOL -- "every test must
    # pass; fix any failures" told a builder what the state must be and nothing
    # about the commonest way it is not, and the expensive error is folding
    # someone else's failure into your own diff. It replaces the bare "All tests
    # pass, always. Diagnose and fix every failure", which it makes specific.
    #
    # Nearly self-funded. What paid: the Tests-never-weaken restatement of the
    # digest's contracts bullet; the guilt-pile argument, which
    # `reflection.md`'s Earn-the-backlog-entry rule owns in full; "never
    # silently drop a requirement", the digest again; a compression of the
    # CLAUDE.md-is-instructions paragraph; and one clause of Session Scope
    # Discipline that restated this file's own evidence-model section (nothing
    # expires by session). The other two scaffolds went to `discovery.md` and
    # `reflection.md`, which is where their judgements are made.
    # +/-0 net on 2026-09-01 (#164, then its revert): "The canary skips waived
    # lines" was deleted (-7) when #164 retired `_check_broad_exceptions`, and
    # RESTORED (+7) when the cumulative Critic found that retirement had outrun
    # its Direction precondition and it was reverted. The sentence is true again
    # because the check is back. Recorded as one entry rather than two so the
    # next reader sees a no-op, not a pair of unexplained swings.
    # -2 on 2026-09-02 (learnings-v2-delete chunk 02): the lookup skill is gone,
    # so the two sentences that named it were rewritten to the harness-loaded
    # model — the "run the lookup skill for this chunk" sentence became "open the
    # `.claude/rules/learnings/` area files covering this chunk", and `/clear`'s
    # list of what it does stopped claiming an archive step that no longer
    # exists. A CUT: the path is longer than the slash-command, and it still nets
    # out below because the archive clause shrank to "clears the previous
    # reflection" — where the reflection GOES is already stated by this file's
    # own handoff paragraph, so saying it twice was the spare part. The ceiling
    # is ratcheted by the same -2 rather than banking the slack.
    # +35 on 2026-09-02 (#685): the reflection gate's predicate widened from "a
    # build plan is active" to "this session changed judgeable code", and it now
    # grades a reflection's SHAPE instead of counting characters. Two sentences
    # here stated the old one. The safety-net line said "reflection captured"
    # (+4). The "Reflect — now" step said what to write, and what it said —
    # delivered / caught / surprised — does not satisfy the gate that grades it
    # (+31): a checklist step whose own gate refuses its output routes the
    # reader to the waiver hatch, which is the failure mode a floor exists to
    # prevent. NOT funded by a trim, and the ceiling is RAISED with it (see
    # test_token_budget): the two candidates were another file's content, which
    # this file is the wrong place to spend, and cutting the shape back out,
    # which reintroduces the defect. Declared, per the standing rule that a
    # ceiling is resolved by paying in place or raising with a reason, never by
    # trimming until it fits.
    # MERGED 2026-09-02: Chunk 02's cut and Chunk 03's raise landed together;
    # the number below is the measured merge (B's delta + C's delta), not either side.
    # -3 on 2026-09-03 (learnings-v2-docs Chunk 01): the standing-block pointer
    # now names `session-hygiene.md` instead of a section of reflection.md. A
    # CUT; the ceiling ratchets by the same -3.
    # -6 on 2026-09-17 (review-stages Chunk 03): the Modes pointer said "the
    # fail-safe that a missing, unrecognized or unconfidently-inferred mode runs
    # `final`", which the stage-keyed rigor norm retired; it now says "the
    # default when no rule fires" and lets `review-cycle.md`, the sentence's own
    # pointer target, carry what that default is. A CUT; the ceiling ratchets.
    # +130 on 2026-09-17 (review-stages Chunk 05): the inner loop had no
    # verification ceiling at all. A builder who stopped at the build cycle read
    # "Run the full suite" at baseline and nothing about what to run while
    # iterating, so the declared suite ran on every loop — the wall-clock cost
    # this plan exists to cut. Four additions: the baseline bullet now LEADS
    # with `test-status` (check first; one run of the declared suite only when
    # it is not current); a verification ceiling in the build cycle, written
    # ONCE for both readers — the builder's own loop and a delegate's brief;
    # and two pointers to `review-cycle.md`'s "When Review Is Required" row for
    # the short-plan rule, at the two steps that decide it (the Critic-review
    # step and the Skipping-`final`-mode trap).
    # PAID IN PLACE exactly where the addition created the duplication: the
    # delegate ceiling's *why* — "A cost bound, not a rigor discount" plus the
    # silent-green mechanism — is stated once in the shared paragraph and
    # dropped from the `How:` line, which keeps the mechanics a brief-writer
    # needs. That reader is in this same file and reaches the shared statement,
    # which is what makes it a dedup rather than a deletion.
    # The REST is a DECLARED RAISE (ceiling 4781 -> 4911, narrated at the
    # assertion): the only other ways to fund it were another file's content —
    # `delegation.md` already owns the mechanism, and its reader is not this
    # file's — or cutting the new ceiling rule back down, which reintroduces
    # the defect.
    # Also CORRECTED rather than added, same pass: § Session Scope Discipline
    # said "per-chunk reviews accumulate", which the short-plan rule makes
    # false for a plan of at most 3 chunks touching no risk surface. It now
    # reads "the reviews it owes accumulate" — net -1 word.
    # -2 on 2026-09-18 (test-status-clause): the Critic paragraph said
    # `test-status` "is blind to" a mid-review edit. It is not, since the tree
    # clause is now asked on every call — the printed line names the changed
    # paths. What stayed true is the part the sentence is FOR: the exit code
    # still does not refuse, so the reader's caution is unchanged. Corrected to
    # "still exits 0", which is shorter than what it replaced; ceiling ratcheted
    # with the cut rather than banked.
    # -4 on 2026-09-18 (pr-review-payload Chunk 02): the PR section gained the
    # concurrency fact — the cumulative review and the PR review are dispatched
    # together and neither consumes the other's verdict — which a builder
    # sequencing them by habit pays ~7 minutes for. PAID IN PLACE and then some:
    # the lifecycle sentence restated "full lifecycle" as "(it detects git state
    # and routes to create, update, merge, or status)", which is the skill's own
    # mechanics and its own routing table. Net a CUT, so the ceiling ratchets
    # with it rather than banking the difference.
    # MERGED 2026-09-19 (767 develop sync): both cuts above landed in one tree,
    # so the merged file is smaller than EITHER side claimed (4908 and 4906).
    # The number is the measured merge, not a side — the same resolution the
    # 2026-09-02 merge note below records. Both lineages stand as written.
    # +110 on 2026-09-18 (test-report-scope): § Test Discipline gains the two
    # properties a product's test setup must have — the machine-readable report
    # is a side effect of every run, and the invocation's scope is recorded
    # beside it. A DECLARED RAISE (ceiling 4911 -> 5021, narrated at the
    # assertion), not a pay-in-place: the two candidates were both refused.
    # Deduping against the always-injected digest is a dedup for the main agent
    # and a DELETION for a delegate, which reads this file without the digest
    # (the standing learnings rule); and the only in-file overlap is the Verify
    # bullet's ingest on-ramp list, which is the step-level instruction a
    # builder acts on and is not this bullet's content. The addition itself was
    # written to pointer form — the schema, the reader's rules and the
    # per-ecosystem wiring all live in `docs/test-report-contract.md`, and this
    # file carries only what a builder needs before opening it.
    # MERGED 2026-09-19 (test-report-scope develop sync): develop's two cuts
    # and this branch's +110 landed in one tree, so the reading is neither
    # side's — 5021 was measured against a file without the cuts, 4905 against
    # one without the addition. Re-measured with the suite's own estimator.
    # +23 on 2026-09-19 (#833, review-cost-decision Chunk 02): the two over-fixing
    # rules gain an explicit severity bound. Paid by a DECLARED RAISE at the owner's
    # direction, not by a trim — the owner chose the full-reach amendment (all ten
    # carriers, consumer CLAUDE.md text included) over the four-surface option, and a
    # rule stated without its bound at one carrier is the drift this scope exists to
    # end. Nothing was cut to fund it: the digest's share was written at that surface's
    # own compressed register instead, which is why its 500-char reserve is untouched.
    # RAISED 5038 -> 5055 (review-interval-extension PR review, 2026-09-22): "Resolve findings" told every builder to
    # fix, run verify-resolutions, then commit — the round #167 removes for a
    # non-blocking fix mid-plan. Scoped to "while a blocker remains" and pointed at
    # NEXT-ACTION for the rest. DECLARED: a correction, compressed in place first.
    # RAISED 5055 -> 5072, #820 (owner decision 2026-09-23): the declared suite moves from every chunk's Verify to the boundary — a default every consumer inherits, so the sentence carrying it is owed at each surface its reader meets. Compressed in place first; no duplication to pay from. DECLARED.
    # RAISED 5072 -> 5093, same PR, after its cumulative review (W1/W3): the boundary is defined as where work LANDS, so direct-commit repos and work ending on a single `final` still owe the suite, and `final` reports a stale record as an observation. Compressed in place first. DECLARED.
    # RAISED 5093 -> 5116 (review-friction, 2026-09-25): the chunk-close order (review, fix, then commit), the mid-plan routing rule, and the merge-base start of a clean-tree `chunk` interval, which removes mid-plan boundary reviews (33 `cumulative` rounds since 09-20 across seven repos, ~11 findings each). The new text was compressed in place before declaring. DECLARED. +18 of it states that a DO NOT CLEAR turn defers reflection and Critic, the case in which an untrackable wait no longer blocks.
    # RAISED 5116 -> 5122 (clear-verdict-coherence, 2026-09-27): "nothing is outstanding" read as
    # covering a decision awaiting the user, so a turn handing one over said `DO NOT CLEAR` — a
    # contradiction that strands a reader who returns days later. One sentence now says a recorded
    # decision is not outstanding, and the untrackable-wait line says the deferral needs a turn that
    # is still working. Paid in part by dropping the digest sentence's "so they reach you whether or
    # not you opened this guide", which restated what "injects them into every session" already
    # says. DECLARED for the remainder: the obligation is new, not a restatement.
    # -49 on 2026-09-28 (opus-55-w4, slice B of the prompt audit): builder self-scrub
    # during review (B-1), the consumer-grep subagent (B-2), the separate
    # artifacts-current step (B-36) and the coordinator's re-derivation of a
    # delegate's sweep (B-10) cut; bold emphasis trimmed (B-27). B-16's rule for
    # when a chunk boundary ends the turn was paid for from those cuts, and so
    # was the 3-4-file size the cumulative review found B-25 had dropped (-43 net).
    # RAISED 5079 -> 5294 (requirements-alignment w1, 2026-10-09, owner decision): the
    # Confidence Check becomes the alignment pass (four responses, each acknowledged) and
    # a new Deciding Mid-Build states the owner's durable-first order. Compressed in place
    # first (-150 from the first draft); paid in part by deleting the "Pacing blindness"
    # trap, which Deciding Mid-Build supersedes. DECLARED for the rest: new obligations.
    # RAISED 5294 -> 5310 (requirements-alignment w1 boundary review, 2026-10-09): a
    # decision recorded "in a line" had no home, so it now names the plan's Goals, and Hold
    # up is told apart from Ask by whether the agent can form a reading worth correcting.
    # Both were review WARNINGs on new text, with no duplication left to pay from. DECLARED.
    # +17 more, same review (R-3): the alignment pass says its written form scales with the
    # response, a chunk-01 deliverable the shipped text had dropped. DECLARED.
    # -1 on 2026-10-19 (change-log-fragments): the sentence calling plan and change-log
    # edits "safe" during a review was false once consolidation refused any tracked
    # change; it now points at `review-cycle.md`, which owns the attestation rule.
    # -3 on 2026-10-21 (goal-grounding, #1029): the alignment pass judges the goals under the
    # work, in a one-line pointer to discovery.md, which owns grounded / hedged / inferred.
    # Paid by compressing the "moment for questions" sentence, whose batch-ask half
    # discovery.md already states. Ceiling lowered with it. +1 more: the four-response
    # intro says "clear and grounded", matching the digest (chunk 01 review observation).
    # -4 more (goal-grounding chunk 02): Deciding Mid-Build names fork-tier drift as a reason to
    # stop, paid by pointing the decision-record sentence at planning.md "Goals", which states
    # the same rule. Ceiling lowered with it.
    # -1 on 2026-10-21 (#560, #695): § Test Discipline gains the write-time "Green is evidence
    # only about what could have made it red" paragraph and step 7 names the Stop hook's
    # missing-note advisory, PAID IN PLACE by cutting restatements this file already makes
    # elsewhere: the HEAD-reading hazard (Delegating Work to Subagents), "depth proportionate
    # to risk" (Test coverage is proportionate), the verify step's second `test-status`
    # exit-0 rule (the baseline step's), the Critic section's "after medium+ work" (the
    # Critic-review step), "flag ambiguity" (Working With Specs), "multiple work cycles per
    # session" (implied by `/clear` between cycles), and the `/clear` gloss's list of what
    # resets (the Sessions paragraph's session-scoped state).
    # -1 on 2026-10-21 (#846): the report sentence says "the last run is never unrecordable"
    # in place of "no run in a session is" — the slot is one run, not one session.
    # +2 on 2026-10-21 (#187): "Auto-cleared next session" names its sources (`/clear` or
    # startup) now that the widened session-boundary pin sees the past participle; spends the
    # two words the #695/#846 cuts left, so the reading is back where this branch began.
    # -5 on 2026-10-24 (work-unit binding): the delegating section's "tell it not to write
    # `.prawduct/`" gave way to the scratch-worktree-is-unbound sentence, placed where the
    # coordinator's role is stated so it replaces "The subagent implements; the main agent
    # governs." instead of sitting beside it; paid in place by the shared-worktree briefing
    # clause and the canary's reflection note. A READING; the ceiling follows it down.
    # -22 on 2026-10-25 (chunk-status, owner ruling D1): chunk-close step 5 ("update build plan Status") went with the box it
    # ticked and the steps renumbered 1-6; the handoff line names `plan status`; the
    # scratch-worktree sentence lost its refusal list ("writes no fact" is false once a
    # delegate records narrowed test runs). One clause points the Critic step at
    # planning.md's rule. A READING; the ceiling follows it down.
    # +4 on 2026-10-25 (evidence-transport), DECLARED: the evidence-model sentence says
    # `/prawduct:pr` carries the store's review facts to other clones; mostly paid in place by
    # dropping its `evidence status|list` pointer, which `review-cycle.md` — cited at the
    # paragraph's end as the full model — states in the same sentence.
    # +10 on 2026-10-26 (flaky-rerun, #1087), DECLARED: the Verify bullet names `--rerun-failed`
    # beside the other record flags, so a builder whose boundary run lost one test to load reruns
    # that test rather than the declared suite (on this repo ~18 min per suite run).
    # +71 on 2026-11-10 (audit-guidance, #1135), DECLARED: three obligations in their one home -
    # a ruling from the owner is written, dated, to `.prawduct/owner-rulings.md` before the reply
    # (new "When the Owner Rules"); a third fix on one surface stops for the missing definition and
    # an acceptance loop ratifies one checklist (A Requirement Surfaced Mid-Build); work the agent
    # proposed names the owner goal it serves (the alignment pass) - plus operator verification
    # saying it re-checks a form already seen. PAID IN PLACE for about two thirds: the "Opinionated
    # defaults" trap (discovery.md "Surface Behavioral Choices" owns it), the Critic section's
    # final-mode and coordinator-pattern asides and the roster rule's gloss (review-cycle.md and the
    # Critic skill own them), the Modes "successive overrides" sentence (the Critic-review step
    # says an explicit mode overrides; planning.md owns `Critic mode:`), the mid-build decision
    # sentence's restatement of planning.md "Goals", the coverage contract's parenthetical
    # (`docs/project-state-keys.md` `coverage_required` owns it, now cited), the Boundary-blindness
    # trap's body (the section above it), and `.critic-findings.json`'s "never you" (Modes says it
    # where the temptation arises). The rest is declared rather than cut from the backwards-
    # compatibility trap, the one remaining restatement, because it is the owner's standing rule and
    # the only copy a delegate reads.
    # -2 the same day (audit-guidance, #1131 and #1133, merged): the Session Scope sentence names
    # the closing line, and the Delegating section names the model at dispatch and drops "what
    # stays in the main agent" for delegation.md's "Who does what". -1 more after trying the
    # guidance on a fresh agent, which logged a logo tweak as a ruling: the section now says a
    # ruling is what later work must honour, paid by the examples of where a decision lands (the
    # template owns them). +3 when the full suite showed one of the cuts above was not free: the
    # Critic-review step must name the plan's `Critic mode:` (a structure pin reads it), so the
    # override sentence is back there and `mode_chosen_by` (review-cycle.md owns it) paid most of it.
    # -11 from the boundary review: the alignment pass now reads `.prawduct/owner-rulings.md`
    # (nothing sent a later session to the record it is told to write), paid by the cross-repo
    # clause, which the template owns.
    # +7 when critic-trim met it the same day, DECLARED: the Critic section stops claiming a
    # learnings cross-check and a backlog walk, and "warnings gate nothing" now also says an
    # observation is owed no disposition, the one sentence a builder needs where the temptation
    # to answer one arises. Each branch had paid its own way; the sum is what is declared.
    # -7 on 2026-11-11 (pr-reviewer-fold Chunk 03): `/prawduct:pr` dispatches no reviewer, so the
    # PR section loses the `pr-reviewer` dispatch, its protocol pointer and the concurrency sentence,
    # and names the two gate commands instead; `.gates-waived` loses its `pr` key. A READING;
    # ceiling lowered with it.
    # -8 on 2026-11-11 (asks-last, owner ruling): the Session Scope sentence stops saying where
    # the closing line goes ("last, after every other word"), which the asks that now follow it
    # falsified; session-hygiene.md and the digest own the placement. A CUT; ceiling lowered.
    # +37 on 2026-11-11 (review-round-cost Chunk 02, #900), DECLARED: the red-baseline step gains
    # the run on a clean checkout of the merge-base that lets consolidation waive an inherited
    # failure — the one action the builder owes for the waiver, so it sits at the step that decides
    # it — and the Modes sentence narrows "alone records resolution facts" to an earlier review's
    # findings. Nothing another file owns was left to cut; the ceiling rises with the reading.
    # +11 on 2026-11-11 (review-round-cost Critic round), DECLARED: "if it fails, re-invoke" sent the main session to a fresh
    # review that `critic-begin` refuses over a complete roster, and that archives the partials
    # that passed; the sentence now defers to the remedy the refusal prints (R-8). It replaces
    # the clause it falsified, and the remedy's wording stays in code (one home).
    # Merged with develop on 2026-11-12 (bounded-cumulative and review-round-cost both landed): no new text; the reading is the
    # two branches' declared raises above, summed (within 1 token of tokenizer rounding). Ceiling one over it.
    # -2 on 2026-11-13 (testament-evidence-wiring): the recorder sentence claimed `--from-counts`
    # ingests beside a declared command, which the recorder refuses; the corrected sentence is shorter.
    # +260 on 2026-11-18 (backlog-roi Chunk 09, #1034 + #678), DECLARED: "A Requirement Surfaced
    # Mid-Build" gains the late-requirement record's home and one-line shape, the two added
    # triggers, and the impact walk's sources and limit (#1034's acceptance names building.md as
    # their home, the step a builder reads at the moment of capture); The Critic gains the
    # test-gate/review concurrency paragraph with its two orderings and reconcile point (#678).
    # Paid in place where another file owns the claim: the evidence-model sentence drops "mode labels
    # don't matter" and "blocking findings block until cleared" (review-cycle.md owns both, and the
    # Modes paragraph beside it names what resolves findings). No other restatement was found
    # to cut; the ceiling rises.
    # -8 on 2026-11-18 (backlog-roi-wave2 Chunk 04, #723): Resolve findings names `gates.FIX_ORDER`
    # and cites the anchoring derivation instead of copying the order and restating what committing
    # first does to the pass. A READING; ceiling lowered with it.
    # -2 on 2026-11-22 (delegate-ceiling-whole-tree-guards): the delegate brief's verification
    # ceiling points at delegation.md "What a brief must say", which owns it, instead of restating
    # it, so the whole-tree guard class has one home. A READING; ceiling lowered with it.
    # -5 on 2026-11-22 (same scope, Critic round on a04758d4): the review found the pointer had
    # dropped the `How:` line's reach for the `Delegate verification` row (R-13's fix), and the
    # shared ceiling paragraph still gave a delegate the builder's touched-files ceiling. The `How:`
    # line names the row and the guards again, and the paragraph says a delegate runs its brief's.
    # Paid in place: the removal-evidence paragraph drops "these fail silently, in the direction of
    # looking finished" and "the files it touched", which delegation.md's "The Done taken on faith"
    # owns. A READING; ceiling lowered with it.
    # 0 on 2026-11-23 (chunk-plan-order, native review of the boundary round): the `How:` line read
    # as if the guards joined only the fallback; it now says "either way plus the whole-tree
    # guards", paid by dropping an article. "The files it touched" now lives in delegation.md's
    # "What to return" (the line above was wrong that it already did).
    # 0 on 2026-11-24 (static-content, #1239): the roster unit is "12+ non-static judgeable files",
    # paid by dropping "honest" from the same sentence.
    # -2 on 2026-11-24 (test-determinism Chunk 02): Test Discipline gains the determinism
    # principle and its pointer to docs/test-determinism.md. Paid in place: the test-report
    # paragraph drops how the narrowing record is kept, which docs/test-report-contract.md
    # owns and states. A READING; ceiling lowered with it.
    # +38 on 2026-11-29 (duplicate-groups, #1170): "Resolve findings" says a likely-duplicate
    # group is probably one defect, handled once and resolved per id, the instruction
    # `next_action` carries and a test pins in both. Nothing in that paragraph restates another
    # file, so it is a declared raise.
    # +27 on 2026-11-30 (chunks-named-at-boundary, #1261), DECLARED: the Critic paragraph says how a
    # commit subject or `--chunks` names a chunk. No other file a builder reads before committing
    # said it, and 1261's archives are what that cost, so nothing was cut to fund it.
    # +106 on 2026-12-02 (test-proportionality Chunk 01, owner ruling "test proportionality"),
    # DECLARED: Test Discipline says a test earns its cost (one proof per behaviour at the cheapest
    # level, runs sized to the change, stages never overlap) and defines consolidation, and the
    # baseline stops buying a suite run. Paid in part in place: the build cycle's three-level list
    # became a pointer to Test Discipline, the coverage paragraph absorbed the new one's heading,
    # and the coverage-floor sentence lost what `docs/project-state-keys.md` states. The rest is
    # the rule itself, which no other file a builder reads says.
    # -2 on 2026-12-03 (parallelize-cheap-work, owner ruling "parallelize cheap-to-redo work"):
    # the Critic paragraph frees records while a review runs and says to write them then
    # (Principle 27); paid in place by dropping the snapshot mechanism's gloss and the plan
    # clause the relaxed drift check made false. Ceiling lowered with it. Then -1 in its Critic
    # round: the test-and-review paragraph says an edit the suite reads waits for an overlapping
    # record, paid by compressing that paragraph's own clauses.
    # +48 on 2026-12-07 (ci-retry, owner ruling "flakes and tier 2"): Test Discipline says a flake
    # gets a backlog item of its own and a repeat failure is a defect, the split the ruling asks a
    # builder to make; no clause here restates it elsewhere, so nothing was cut to fund it. Declared.
    # +13 on 2026-12-09 (per-command evidence findable, owner ruling 2026-12-09), DECLARED: Verify says
    # several always-owed suites are `test_commands:` entries, the existing suite listed too (else the
    # default pytest run silently stops being owed), each recorded alone via `--command`, and that a
    # path-conditional suite has no declaration yet. Paid in part in place by dropping two mechanism
    # glosses (why a commit doesn't stale evidence, what the store holds) whose instructions stand
    # without them; the rest is the rule, which no other file a builder reads at Verify states.
    # -4 on 2026-12-17 (review-loop-gaps Chunk 02): the Critic-review paragraph names `--chunks none`, paid
    # by its own glosses on mode inference and overrides. Ceiling lowered with it.
    # -83 on 2026-12-24 (cut-session-reflection): the session reflection, its Stop gate and its step in the
    # chunk close are gone. Ceiling lowered with it.
    # -3 on 2026-12-24 (preference-rows-decide): when to open a PR defers to the preference rows. Ceiling
    # lowered with it.
    "methodology/building.md": 5786,
    # +26 on 2026-08-10: the Documentation-drift rule said "a pointer to a plan
    # resolves", which archival made false for the PATH form while leaving it true
    # for the scope form — a reviewer applying the old sentence waves through the
    # dangling citations that shipped. Paid for by stating only the distinction and
    # dropping the worked example. The narration lives HERE rather than in the file's
    # own budget comment: at 1 token of headroom the file cannot afford to carry one,
    # which is itself the honest reading of how tight this ceiling now is.
    # +45 on 2026-08-13, ceiling 3620 -> 3800: the tactical-efficiency pass adds
    # point-of-action rules to this file — prior_dispositions, the prose
    # severity ceiling and remedy constraint. The file had 1 token
    # of headroom and nothing left to dedupe — its own budget comment already
    # records that. Raising ONCE with the whole pass named beats three creeping
    # raises that each look local; the reading below still fails on any drift, so
    # the ceiling buys room while the pin keeps the accounting honest.
    # +135 on 2026-08-13: the prose severity ceiling and the three permitted
    # remedies, the pass's answer to comment/doc wording being the largest
    # category of finding volume. Spends the ceiling raised above for exactly
    # this, and pays 41 of it back in place: the model-override rule was stated
    # in both Assess and Dispatch (kept at Dispatch, where the Agent calls are),
    # and the drift bullet named the chunk-number case twice and re-derived
    # "archiving moves the file" from "archived, not deleted". The last 18 are
    # the floor clause — without it the ceiling silently outranks the
    # actively-misleading BLOCKING Goal 4 assigns explicitly, so a wrong
    # command ships as a WARNING that gates nothing. This file is now at ONE
    # token of headroom: the next addition trims or relocates, and there is no
    # third raise coming.
    # -128 on 2026-08-18: the uplevel pass. Six repeated shapes measured at 634
    # tokens; three were one property written many times and merged, one was a
    # check written twice, one was a bullet the preamble already owned, and one
    # was measured and deliberately kept. What merged: Goal 4's five drift
    # bullets plus changelog scope became "a description whose subject moved"
    # with the container named as incidental; Goal 5's three missing-rationale
    # bullets became "a decision without a recorded why";
    # `infrastructure_dependencies` was checked in Goal 2 AND Goal 4 and now has
    # one home, Goal 2; Signals lost its Files-changed bullet to the Work-size
    # scale that already implied it; and CLAUDE.md size no longer restates the
    # changeset scoping the History bullet now owns for every Goal 4 check.
    #
    # The first draft recovered 153 and was WRONG BY 31 of them, which is the
    # number worth carrying forward. Family SIZE was read as recoverable
    # redundancy, and two cuts turned out to be deletions: Signals' work-type
    # mapping (Feature -> spec compliance, Bugfix -> root cause, ...) was
    # redirected to "the selector cited above", which is the chunk `Type:`
    # selector -- a different axis this same file calls separate, and the real
    # home is a builder-side file no reviewer opens; and the flat stale-artifact
    # WARNING was folded under the prose ceiling, silently letting a stale
    # architecture.md grade NOTE. Both restored. A scan measures what a shape
    # COSTS; only rewriting it measures what it can give back, and the gap is
    # the checks that only look repeated.
    #
    # WHAT DID NOT MERGE, and why, so the next reader does not retry it. Goal
    # 2's declaration->obligation bullets (`Foreign API:`, `Exposed API:`,
    # `Visual change: yes`, 163 tokens) are literal string matches, each owing a
    # different thing. "A declaration creates an obligation" names neither the
    # string to find nor the thing owed, so merging them silently stops three
    # checks firing — the enumeration IS the trigger, which is the exception
    # framework-checks.md Check 7 requires be stated rather than left implicit.
    #
    # The Goal 4 `**Norms**` bullet DID go, and the trap below is retired with
    # it: test_project_preferences_blocking needs one line carrying both
    # "project-preferences" and "blocking", and the Normative-authority preamble
    # now carries them — the BLOCKING clause names the `project-preferences.md`
    # row or Direction statement the finding cites, which is where a reviewer
    # resolving jurisdiction already reads. The rule kept its only home; it did
    # not lose one.
    # +123 on 2026-08-18: a site-naming finding must answer instance-or-class,
    # and the remedy is graded — the `**Scope:**` slot in the finding template
    # plus its rule in the severity legend. Spends the 128 the uplevel pass
    # above recovered, which is what that pass was for; the ceiling stays at
    # 3800 and this file has 5 tokens of headroom. Nothing was paid back in
    # place because the uplevel already took everything there was — the payment
    # is the -128 entry directly above, not a second trim.
    #
    # This is the file's HALF of the rule, and the split is deliberate rather
    # than budgetary. `final`/`cumulative` reviewers (the single-pass fork and
    # all three coordinator subagents) read this file and write findings, so the
    # tell and the graded remedy live here. The reviewer that GRADES a fix reads
    # neither this file nor `review-cycle.md` — `verify-resolutions` is served by
    # `goals-1-3.md` and by the dispatch directives — so the withholding rule
    # went into `critic_consolidate.RESOLUTION_IS_A_CLAIM_DIRECTIVE`, which
    # already carried it in instance form ("a finding whose second site is in a
    # file this delta does not touch": a list of two where the property was
    # meant). `chunk` mode is UNCOVERED and explicitly so: `goals-1-3.md` has 2
    # tokens of headroom and the rule costs ~65, which is an owner ruling on
    # that ceiling, not a trim to slip into this chunk.
    # 2026-08-25, review-loop-termination Chunk 02 — one change, four readings.
    # Judgeability now governs review SCOPE: `files_reviewed` narrows to the
    # findings-eligible subject set, what it sheds rides as `files_oracle` (read,
    # not rated), and a new Records Pass at `final`/`cumulative` rates that set
    # against the two bars. Each file's ceiling comment carries what funded its
    # share; the raises are justified there, not here.
    # +125 review-protocol.md (3794 -> 3919), +52 goals-1-3.md (2247 -> 2299),
    # +190 review-cycle.md (9596 -> 9786), +9 SKILL.md (3445 -> 3454).
    # Then the chunk's own review corrected the rule it shipped (R-9/R-15 — the
    # subject rule was an absolute the protocol contradicted): +191 review-cycle
    # (9786 -> 9977), +18 goals-1-3 (2299 -> 2317), +66 review-protocol
    # (3919 -> 3985), each ceiling moved with its reading and the reason at the
    # ceiling. The last 9 of the first pass are a widened `governed-by-gap` definition: it now also
    # covers a plan frontmatter no parser can read, the defect class that
    # let THIS plan ship an invalid header past three regex-based readers.
    # -4 on 2026-09-09 (Chunk 04's review): a refund. Two bar COUNTS became
    # relational ("its bars"), which is the remedy for a count restated at four
    # sites, and the Records-Pass precedence moved to its one home in
    # `review-cycle.md` instead of being half-stated here.
    # -9 on 2026-09-02 (learnings-v2 Chunk 04), 3799 -> 3790 across two edits
    # that net to a REFUND. The cutover repointed step 4's read list from one
    # file to "core.md plus the area files `learnings-files --for-diff` lists"
    # (+10), and the Learnings Cross-Check paragraph 100 lines below restated
    # that same list a second time. PAID FOR: that restatement, which now points
    # at step 4 instead (-13); the paragraph's "**`final`/`cumulative` only.**"
    # marker, which `## Modes` already declares of the whole file (-4); and
    # "This file is the Critic's complete instruction set" (-8), the identical
    # sentence `goals-1-3.md`'s entry below records cutting for the identical
    # reason -- the H1 says it, and "complete" stopped being true of this file
    # when `chunk`/`verify-resolutions` were split into `goals-1-3.md`.
    # +58 on 2026-09-03 (learnings-v2-docs Chunk 03): the same two Goal 2
    # bullets as goals-1-3.md, which this file must agree with
    # (tests/test_discipline_table.py pins the pair). Raised, not funded.
    # -33 on 2026-09-03 (PR-boundary review R-6): the same bullet left here.
    # RAISED 4050 -> 4312 (2026-09-17, review-stages Chunk 02). DECLARED, not
    # trimmed to fit: the stage-keyed rigor norm reaches this file's reader as
    # a Stage paragraph (the inner BLOCKING set, stated in the norm's own
    # sentence so the four carriers can be pinned identical), the coordinator
    # prompt's `Signals: [summary]` becoming the manifest's code-rendered
    # `<SIGNALS>`, the BLOCKING legend's stage clause, and the `observations`
    # key in the single-pass schema — a key the reviewer must write while no
    # example carries it is the seam where an identifier degrades. Nothing here
    # was duplication to pay in place with; see the ceiling comment.
    # +13 on 2026-09-19 (#833, review-cost-decision Chunk 02): the two over-fixing
    # rules gain an explicit severity bound. Paid by a DECLARED RAISE at the owner's
    # direction, not by a trim — the owner chose the full-reach amendment (all ten
    # carriers, consumer CLAUDE.md text included) over the four-surface option, and a
    # rule stated without its bound at one carrier is the drift this scope exists to
    # end. Nothing was cut to fund it: the digest's share was written at that surface's
    # own compressed register instead, which is why its 500-char reserve is untouched.
    # +30 on 2026-09-19 (#833 follow-up, cumulative finding R-12): the severity
    # bound was written in the BUILDER's voice on a REVIEWER surface, readable as
    # licence to omit a non-blocking pre-existing finding — finding suppression,
    # the lever #832's closure ruled out. Restated in the reviewer's voice (rate it
    # regardless; the bound is on the builder) with an explicit never-omit clause.
    # A declared raise: correcting a rule that could suppress findings is not
    # fundable by trimming, and the wrong reading cost more than 30 tokens would.
    # RATCHETED 4355 -> 4349 (review-interval-extension, 2026-09-22): a parenthetical calling `final` "the
    # uncommitted diff" became false when its interval began at the covered
    # frontier; deleted, since the stage rule it decorated does not need it.
    # RAISED +43 (reviewer-prompt-file-list, 2026-09-22), DECLARED: the coordinator
    # prompt template names the manifest instead of pasting `files_reviewed` and
    # `files_oracle`, plus the one-line reason not to paste them. Priced against the
    # sum: the coordinator stops writing each file list three times in a row, which
    # on a large review is thousands of output tokens on the dispatch critical path.
    # RAISED 4392 -> 4399, #820 (owner decision 2026-09-23): the declared suite moves from every chunk's Verify to the boundary — a default every consumer inherits, so the sentence carrying it is owed at each surface its reader meets. Compressed in place first; no duplication to pay from. DECLARED. (stale suite: WARNING at `cumulative`, none at `final`.)
    # RAISED 4399 -> 4412, same PR, after its cumulative review (W1/W3): the boundary is defined as where work LANDS, so direct-commit repos and work ending on a single `final` still owe the suite, and `final` reports a stale record as an observation. Compressed in place first. DECLARED.
    # -96 on 2026-09-28 (opus-55-w3), C-21, C-23 and the adopted-norms pointer cut per the Opus 5.5
    # prompt audit's slice C; the ceiling lowered with it.
    # +10 in the same wave, DECLARED: fixes from the wave's own review: pointers into
    # deleted text repaired, and the adopted-norm scope inlined so goals-1-3.md stays self-contained.
    # -523 on 2026-09-28 (opus-55-w3b), C-20: the Coordinator Pattern moves to coordinator.md; the ceiling lowered with it.
    # -9 on 2026-10-09 (requirements-alignment w1): Goal 2 checks Goals instead of
    # Requirements Confidence, in a shorter line that also accepts older plans.
    # +104 on 2026-10-09 (requirements-alignment w2, #975): Goal 5 judges the work against the
    # plan's Goals and the brief, and lists mid-build decisions for the owner. DECLARED with the
    # route sums in test_reviewer_payload_budget.py. A READING.
    # -1 on 2026-10-21 (goal-grounding, #1029): a goal still hedged rates like one still
    # inferred, paid by dropping Goal 2's own definition from its parenthesis. Ceiling lowered.
    # +30 on 2026-10-21 (#706): Goal 2 checks a declared Exposed API surface against the contract
    # artifact, after tightening the bullet's two decision clauses (net of that). DECLARED, a READING.
    # -1 on 2026-10-21 (#301 integration): a missing Trivial-because rationale is a WARNING, not BLOCKING; only a rationale the diff contradicts blocks. A READING.
    # +18 on 2026-10-26 (flaky-rerun, #1087): Goal 1 rates a `flaky:` test-status line carrying
    # `flaky_policy: warn`. DECLARED with the route sums in test_reviewer_payload_budget.py. A READING.
    # -87 on 2026-11-10 (critic-trim): the Backlog Reconciliation, the Learnings Cross-Check, the `priors:` note, the relayed record-lint table and NOTE as a finding severity left the Critic; consolidation records record-lint results itself. A READING; ceiling lowered with it.
    # A few tokens lower after the boundary review: a finding rated `note` is demoted to an
    # observation rather than refused, and the sentence saying so is shorter.
    # +14 on 2026-11-11 (reviewer-model-cap), DECLARED: the single-pass roster may be dispatched
    # (with `reviewer_model` set), so Review Execution says so and the partial instruction tells
    # only the fork to consolidate. Compressed in place first.
    # -5 on 2026-11-11 (pr-reviewer-fold Chunk 03): the boundary stage is `cumulative` alone; the PR
    # review left it. A READING; ceiling lowered with it.
    # +87 on 2026-11-11 (read-cost-review), DECLARED: Goal 7 rates a read whose cost follows the
    # size of what it reads from (owner ruling 2026-11-11). A new check, so there was no
    # restatement to cut. The bullet is one sentence: a blind test found it raises the same
    # planted mistakes as a draft more than twice its size. Priced with the route sums in
    # test_reviewer_payload_budget.py.
    # +50 on 2026-11-11 (bounded-cumulative Chunk 03), DECLARED: the `cumulative` bullet states the bounded span: the subject is the delta, `files_context` is read and never rated,
    # and record-lint and `test-status` still cover the bundle. Not paid by trimming: without it a bounded reviewer
    # either re-rates the bundle (the cost the span removes) or drops the test-evidence relay the owner ruled kept.
    # +48 on 2026-11-11 (bounded-cumulative review round), DECLARED: the boundary review's R-3: the rule for `files_context` is stated relationally in its one home
    # (`review-protocol.md` "Subject and oracle": never rated on its own merits, but a description the delta
    # made false is the delta's finding), and SKILL step 5, `coordinator.md` and the reviewer contract point at it.
    # Not paid by trimming: an absolute "never rated" would make reviewers drop the stale-prose class, the largest
    # residual loss once the sweep was cut.
    # +13 on 2026-11-11 (review-round-cost Critic round), DECLARED: Goal 1 names `failed_tests` on a test-failure finding, as
    # goals-1-3.md does (R-7/R-9) — the input the inherited-baseline waiver reads, so a boundary
    # review can waive an inherited red base too. Priced with the route sums.
    # Merged with develop on 2026-11-12 (bounded-cumulative and review-round-cost both landed): no new text; the reading is the
    # two branches' declared raises above, summed (within 1 token of tokenizer rounding). Ceiling one over it.
    # +9 on 2026-11-16 (coherence-pass Chunk 01), DECLARED: Goal 1's `test-status` and
    # `verify-coverage` bullets say a suite in flight is never a finding — `test-status` and `verify-coverage` exit 1 on a suite in flight (`running:`, a `(running)` void), which the protocol rated as stale or missing evidence — a WARNING or BLOCKING for a non-defect. Paid in part
    # by cutting "Review test quality and coverage through code analysis only", which SKILL.md
    # and critic-reviewer.md state in every payload that reads this file. Priced in
    # `test_reviewer_payload_budget.py`.
    # +40 on 2026-11-18 (backlog-roi-wave2 Chunk 02, #847), DECLARED: the Scope bullet asks for
    # the answer as data (`scope`, `closure`, `members`), which consolidation grades a `fixed`
    # resolution against. Priced in `test_reviewer_payload_budget.py`.
    # +61 on 2026-11-24 (test-determinism Chunk 02), DECLARED: Goal 1 gains the determinism and
    # dependency-scope bullet, naming only what a static read cannot judge. The bullet is pinned
    # identical in both carriers, and the detector's results arrive through record-lint, so nothing
    # another file owns was left to cut. A READING; ceiling raised with it.
    # -1 on 2026-11-26 (boundary-review-per-release Chunk 06): the `cumulative` bullet and the
    # Subject-and-oracle sentence name the release span (`Span: release from <commit>`, its
    # `files_context`). Paid in place by cutting `final`'s wall-clock target and the PR-gate
    # requirement (review-cycle.md and the PR skill own both) and the Modes line's aside on why
    # nothing here restates goals-1-3.md. A READING; ceiling lowered with it.
    # +48 on 2026-11-26 (critic-good-faith-severity, owner ruling 2026-11-26), DECLARED: Severity
    # Levels gains the good-faith cap (a failure needing the repo's own builder, owner or model to act
    # in bad faith later is an observation at most) with its floor and what a competent mistake is. Paid in part
    # by cutting what another surface owns: the BLOCKING bullet's restatement of the Stage paragraph,
    # the Observation bullet's oracle-order sentence (Scope says cross-checks.md owns it), its pointer
    # into review-cycle.md (which no reviewer loads). Pinned identical in both carriers. A READING.
    # +6 on 2026-12-02 (narrow-verify, #1277), DECLARED: the failing-evidence rule's "none in
    # `verify-resolutions` after `narrow-cleared:`", pinned identical in both carriers.
    # +93 on 2026-12-02 (test-proportionality Chunk 02, owner ruling "test proportionality"), DECLARED:
    # Goal 1 gains the `test-economy:` check (a test repeating another's assertion, over-levelled, run
    # more often than its subject needs, or adding a suite-wide cost → WARNING, remedy delete, merge,
    # move down or defer), and the deletion bullet states consolidation in the words every carrier
    # shares (pinned identical in `test_tests_earn_their_cost.py`). Paid in
    # part in place: "Tests verify behavior, not implementation" went, since the well-structured
    # bullet says it. Priced in the reviewer payload test against the SUM.
    # +14 on 2026-12-03 (verify-coverage-judged-none, owner ruling 2026-12-03), DECLARED: the
    # Symbol coverage row gains "Exit 0 with `unchecked:` → neither a pass nor a finding.",
    # pinned in both carriers by test_verify_coverage_gate.py. Priced in the reviewer payload
    # test against the SUM.
    # +14 on 2026-12-09 (per-command evidence findable, owner ruling 2026-12-09), DECLARED: Goal 1 says
    # a suite the project's instructions require that `test_commands` lacks is "no recorded evidence",
    # never "not run", and only an always-owed one is remedied by declaring it. A rule that removes
    # review work: a false "not run" finding cost a builder an argument. Paid in part in place by
    # cutting the `final` bullet (its wall-clock target is review-cycle.md's table; the roster comes
    # from the manifest), the chunk-type axis's restated default (cross-checks.md, same payload) and two
    # signposts to the next heading.
    # -5 on 2026-12-15 (stale-evidence-pr-gate, #1356): stale or missing evidence is an
    # observation (the PR gate refuses it), shorter than the WARNING rule it replaced. Lowered.
    # -13 on 2026-12-15 (review-gates-repeat-rounds Chunk 03, #1355): the `files_context` rule
    # covers every cumulative, a carried repeat's carried files included, in fewer words.
    # +107 on 2026-12-24 (learnings-cut), DECLARED: Goal 1's messages-and-fallbacks bullet and Goal 4's
    # stated guarantee: generic learnings rules reviewers quoted most, moved here so the rule files
    # every session loads can drop them.
    "skills/critic/review-protocol.md": 4170,
    # +71 on 2026-08-13, ceiling 2000 -> 2250: same pass, same reason. This file
    # is the one every chunk and verify reviewer reads, so it is where the
    # volume-cutting instructions have to live: prior_dispositions (don't
    # re-litigate an accepted finding), the prose severity ceiling, and the
    # pre-priced verify observations. Each is shorter than the review round
    # it prevents. Deduped first and found nothing: the file was squeezed to 2
    # tokens of headroom by its last edit.
    # +142 on 2026-08-13: the same two rules plus the floor clause (the
    # ceiling never lowers a severity another rule assigns explicitly), in chunk
    # mode's payload — the ceiling raised above named this addition. Nothing paid
    # it back here: the file was already deduped to 2 tokens of headroom by its
    # prior edit, so this is the raise being spent as declared, not fat traded.
    # +32 on 2026-08-13: the last of the three additions the raise above named —
    # verify-mode observations are delivered pre-priced (ACCEPT is the default,
    # fixing one costs a round, batch survivors). It goes in the sentence that
    # already defines what an observation IS, so it costs the rule and no
    # framing. The raise is now fully spent: 7 tokens of headroom, and the next
    # addition trims.
    # +6 on 2026-08-15: the `chunk-ref-missing no-subject` severity, which this
    # file must state because `chunk`/`verify-resolutions` read nothing else.
    # Paid inside the same two paragraphs: `prior_dispositions` restated
    # "already answered, don't recount" that the record-lint paragraph directly
    # below already owns, `chunk_graded`/`plan_graded` re-listed what they name
    # right after naming it, and the two false-blocker arguments (no-subject and
    # graded) were one sentence said twice. Ceiling 2250 untouched, 1 to spare.
    # +18 on 2026-09-01, ceiling 2250 -> 2280 (#644, #166): the raise is for a
    # NEW OBLIGATION, not for fat. #644 added the API-retention conformance
    # clause -- a `stable`/`deprecated` member removed against a `Retention:`
    # policy is a BLOCKING norm departure -- and this file must state it because
    # `chunk`/`verify-resolutions` read nothing else. #166's fold-in rule landed
    # beside it. Both were first funded by TRIMMING, and the trim took load-
    # bearing prose with it: the two causes of the `graded chunk` assumption
    # shape ("inferred from build-plan Status, or the plan from the
    # `active_build_plan` pointer"), which `test_record_lint.py` requires on
    # every reviewer surface precisely so a surface naming one cause cannot let
    # the other read as a clean grade. That clause is restored here and the +18
    # is what it costs. Deduping was NOT attempted a second time: the entry
    # directly above records this file already squeezed to 1 token of headroom,
    # and hunting a further trim under ceiling pressure is exactly what deleted
    # the clause the first time. Also deleted by that pass and NOT restored:
    # "You are a separate agent and have not seen the builder's reasoning --
    # that independence is the product." It survives in `agents/critic-reviewer.md`
    # for the dispatched roster, but the single-pass modes this file serves do
    # not read that file -- flagged for an owner ruling rather than re-added
    # under the same pressure that removed it.
    # +3 on 2026-09-02 (learnings-v2 Chunk 04), 2272 -> 2275: `learnings-over-budget`
    # joins `chunk-ref-missing` in the record-lint severity mapping. The budget
    # check runs at dispatch for EVERY mode, so a reviewer reading only this file
    # meets a BLOCKING finding with no severity unless the row is here too. Bought
    # at three tokens by folding it into the existing BLOCKING clause rather than
    # writing a second sentence; the ceiling is untouched.
    # -2 on 2026-09-02 (learnings-v2-delete Chunk 01), 2278 -> 2276: the
    # entry-shape clause left the record-lint severity mapping with the check
    # it graded. A CUT, so the ceiling below moves with it — slack a
    # deletion opens is not headroom the next addition inherits.
    # +57 on 2026-09-03 (learnings-v2-docs Chunk 03, discipline rows 5 and 7):
    # two Goal 2 bullets — a removal is repo-wide, and built-but-unconsumed is
    # not delivered — each a rule four or five governed repos re-learned on
    # their own (`docs/discipline.md`). The review is the moment these fire,
    # and this file is what the most frequent modes read. NOT funded by a
    # trim; the ceiling is RAISED with it (see test_token_budget).
    # -32 on 2026-09-03 (PR-boundary review R-6): the removal-is-repo-wide bullet
    # re-owned Goal 4's drift subject at a different severity; it left, and
    # discipline row 5 re-homed on the drift bullet. A CUT; the ceiling ratchets.
    # MERGE 2026-09-16 (#759 develop sync): develop's +26 observations key
    # (2373 learnings-v2 / 2399 develop) lands on this lineage; measured merge.
    # RAISED 2434 -> 2609 (2026-09-17, review-stages Chunk 02). DECLARED. This
    # is the inner-stage file by construction, and it is forbidden to send its
    # reader anywhere (`test_is_self_contained`), so the inner BLOCKING set has
    # to be stated here in full, in the norm's sentence. The plan's candidate
    # payment — dropping the per-rule severity tokens the set now covers as a
    # group — is not available: the goal bullets are pinned identical to
    # `review-protocol.md`'s (`test_discipline_table`, the verdict-count drift
    # detector), and the per-rule ratings are the BOUNDARY ratings the reviewer
    # relays as observations, so they still instruct. Paid in place where it
    # could be: the verify-only sentence merged into the stage rule.
    # +13 on 2026-09-19 (#833, review-cost-decision Chunk 02): the two over-fixing
    # rules gain an explicit severity bound. Paid by a DECLARED RAISE at the owner's
    # direction, not by a trim — the owner chose the full-reach amendment (all ten
    # carriers, consumer CLAUDE.md text included) over the four-surface option, and a
    # rule stated without its bound at one carrier is the drift this scope exists to
    # end. Nothing was cut to fund it: the digest's share was written at that surface's
    # own compressed register instead, which is why its 500-char reserve is untouched.
    # +30 on 2026-09-19 (#833 follow-up, cumulative finding R-12): the severity
    # bound was written in the BUILDER's voice on a REVIEWER surface, readable as
    # licence to omit a non-blocking pre-existing finding — finding suppression,
    # the lever #832's closure ruled out. Restated in the reviewer's voice (rate it
    # regardless; the bound is on the builder) with an explicit never-omit clause.
    # A declared raise: correcting a rule that could suppress findings is not
    # fundable by trimming, and the wrong reading cost more than 30 tokens would.
    # RAISED 2652 -> 2665, #820 (owner decision 2026-09-23): the declared suite moves from every chunk's Verify to the boundary — a default every consumer inherits, so the sentence carrying it is owed at each surface its reader meets. Compressed in place first; no duplication to pay from. DECLARED. (stale suite: no finding at the inner stage.)
    # RAISED 2665 -> 2668, learnings-one-line (the owner-confirmed design in that plan's Requirements Confidence, 2026-09-24): three new record-lint checks, and `TestEveryCheckCarriesASeverity` requires every check NAME on this surface, so there is no shorter form to pay from. DECLARED.
    # -6 on 2026-09-28 (opus-55-w3), C-21 and the adopted-norms pointer cut per the Opus 5.5
    # prompt audit's slice C; the ceiling lowered with it.
    # +5 in the same wave, DECLARED: fixes from the wave's own review: pointers into
    # deleted text repaired, and the adopted-norm scope inlined so goals-1-3.md stays self-contained.
    # -8 on 2026-10-09 (requirements-alignment w1): Goal 2 checks Goals instead of
    # Requirements Confidence, in a shorter line that also accepts older plans.
    # -10 on 2026-10-13 (empty-verify-rounds): `resolutions` now names observation fixes too, in a
    # paragraph compressed in place; the observations line drops a builder-facing reason review-cycle.md owns.
    # +21 the same day, DECLARED (net +11 on the branch): a verify reviewer reads only this file, and in
    # that mode an observation without `about` is dropped by consolidation, so the rule has to be stated
    # here or every observation the reviewer writes vanishes. Priced against the verify round each
    # off-topic observation used to buy (median ~2 min).
    # -12 on 2026-10-19 (change-log-fragments): the record-lint line names the new
    # `change-fragment` check, paid by cutting a reason `cross-checks.md` owns ("that is
    # how a record defect buys a review round"); the ceiling lowered with it.
    # +30 on 2026-10-21 (#706): the same contract-presence clause as review-protocol.md, net of the
    # tightened decision clauses. DECLARED, a READING.
    # -1 on 2026-10-21 (#301 integration): a missing Trivial-because rationale is a WARNING, not BLOCKING; only a rationale the diff contradicts blocks. A READING.
    # -3 on 2026-10-22 (retired-claim-survives): the record-lint WARNING line names the new
    # `retired-claim-survives` check, paid by tightening the chunk-ref-missing parenthesis. A READING.
    # +4 on 2026-10-25 (chunk-status, owner ruling D1): the inferred-chunk caveat names the plan's first open chunk, which is what
    # record_lint emits now, in place of the first unticked Status box; `--chunks`.
    # +18 on 2026-10-26 (flaky-rerun, #1087): the same `flaky_policy` clause as review-protocol.md.
    # DECLARED with the route sums in test_reviewer_payload_budget.py. A READING.
    # -208 on 2026-11-10 (critic-trim): the Backlog Reconciliation, the Learnings Cross-Check, the `priors:` note, the relayed record-lint table and NOTE as a finding severity left the Critic; consolidation records record-lint results itself. A READING; ceiling lowered with it.
    # -5 on 2026-11-11 (pr-reviewer-fold Chunk 03): the boundary stage is `cumulative` alone; the PR
    # review left it. A READING; ceiling lowered with it.
    # +13 on 2026-11-11 (review-round-cost Chunk 02, #900), DECLARED: a test-failure finding lists
    # its failing ids in `failed_tests`, the input consolidation's inherited-baseline waiver reads.
    # Priced against the route sums in test_reviewer_payload_budget.py.
    # +16 on 2026-11-16 (coherence-pass Chunk 01), DECLARED: the same two Goal 1 clauses as
    # review-protocol.md — `test-status` and `verify-coverage` exit 1 on a suite in flight (`running:`, a `(running)` void), which the protocol rated as stale or missing evidence — a WARNING or BLOCKING for a non-defect. Paid in part by cutting the wall-clock figure, which
    # review-cycle.md's "Target wall-clock" row owns. Priced in `test_reviewer_payload_budget.py`.
    # +61 on 2026-11-24 (test-determinism Chunk 02), DECLARED: Goal 1 gains the determinism and
    # dependency-scope bullet, naming only what a static read cannot judge. The bullet is pinned
    # identical in both carriers, and the detector's results arrive through record-lint, so nothing
    # another file owns was left to cut. A READING; ceiling raised with it.
    # +66 on 2026-11-26 (critic-good-faith-severity, owner ruling 2026-11-26), DECLARED: the same
    # good-faith cap as review-protocol.md, since chunk and verify-resolutions reviewers read only this
    # file. Paid in part by merging two Goal bullets that restated paragraphs above them (record checks;
    # norm departures, whose remedy joined the Normative authority Tell) and by dropping the
    # Observation bullet's round-cost clause, which the preamble's pricing of observations states.
    # A READING.
    # +6 on 2026-12-02 (narrow-verify, #1277), DECLARED: the failing-evidence rule's "none in
    # `verify-resolutions` after `narrow-cleared:`", pinned identical in both carriers.
    # +93 on 2026-12-02 (test-proportionality Chunk 02, owner ruling "test proportionality"), DECLARED:
    # Goal 1 gains the `test-economy:` check (a test repeating another's assertion, over-levelled, run
    # more often than its subject needs, or adding a suite-wide cost → WARNING, remedy delete, merge,
    # move down or defer), and the deletion bullet states consolidation in the words every carrier
    # shares (pinned identical in `test_tests_earn_their_cost.py`). Paid in
    # part in place: "Tests verify behavior, not implementation" went, since the well-structured
    # bullet says it. Priced in the reviewer payload test against the SUM.
    # +14 on 2026-12-03 (verify-coverage-judged-none, owner ruling 2026-12-03), DECLARED: the
    # Symbol coverage row gains "Exit 0 with `unchecked:` → neither a pass nor a finding.",
    # pinned in both carriers by test_verify_coverage_gate.py. Priced in the reviewer payload
    # test against the SUM.
    # -5 on 2026-12-15 (stale-evidence-pr-gate, #1356): stale or missing evidence is an
    # observation (the PR gate refuses it), shorter than the WARNING rule it replaced. Lowered.
    # +78 on 2026-12-24 (learnings-cut), DECLARED: the same Goal 1 bullet as review-protocol.md,
    # which this file must agree with.
    "skills/critic/goals-1-3.md": 2832,
    # +9 on 2026-08-13: the PR-gate section gained the base-advance transfer —
    # a computed pass the gate can now print, which a reader who only knows
    # "uncovered means run a cumulative" will otherwise re-review straight
    # through. Paid for three times over inside the section: the gate's span and
    # blocking-remedy mechanics were each stated a second time here after the
    # composition bullets above already owned them, and the selective-commit
    # routing a third.
    # -25 then +17 on 2026-08-15, 9599 -> 9574 -> 9591, ceiling untouched. The
    # demotion table gained the rule that its fallback is NAMED, not assumed --
    # `chunk`/`final` see only HEAD-tree -> working-tree, so a committed delta
    # demotes to `cumulative`. Paid inside the section: the anchoring paragraph
    # narrated both wrong readings of "the trees differ" as incidents and
    # `begin_review`'s comment already owns that derivation, and two more
    # history narrations became their rules. The property itself moved to
    # `SKILL.md` step 4 -- but that is a PLACEMENT decision (every mode reads
    # that file, only `final`/`cumulative` read this one, and the fact was
    # already stated there twice), NOT payment. Funding a budget by moving prose
    # into an unguarded file is the bump-wearing-a-trim's-clothing move this
    # file's own comment warns about, which is why `SKILL.md` is now measured
    # below and the relocation is no longer credited here.
    # +6 more on 2026-08-15 for the same severity rule, stated here at length
    # because this is the table `final`/`cumulative` grade against. Paid in the
    # block it landed in: "a severity with no remedy is a false blocker" was the
    # tail of the `graded` bullet and is now the lead sentence both it and the
    # new bullet lean on, and the BLOCKING bullet's provenance narration went.
    # -3 on 2026-08-24: the reconciliation NOTE template stopped stating WHEN the
    # archive call runs and now routes to the backlog skill, which owns that
    # timing and splits it by backend. Paid in the same sentence -- the template
    # was asserting a timing that is false on the Issues backend, so the routing
    # replaced prose rather than adding to it, and the "why" the routing would
    # have restated stayed at the owner where the reader is already being sent.
    # +371 on 2026-09-09 (review-loop-termination Chunk 04). Three additions,
    # each a rule this file must state or teach falsely. (1) The
    # diminishing-returns paragraph asserted that yield decays; the store says it
    # rises (13.5 -> 18.4 per full round, 99% new), so it was replaced with the
    # measured floor and its number — shipping a budget beside a contradictory
    # stopping rule leaves an agent two rules, one of which it can check and
    # therefore learn to distrust. (2) The round budget itself. (3) `--fixed`,
    # which is a new disposition verb: the three-way ACCEPT/FIX/FILE vocabulary
    # this file owns had a hole exactly where the cheapest correct action sat.
    # Paid down first: the replaced paragraph funds roughly half of (1), the
    # budget prose points at `project-state.yaml` for the knob rather than
    # restating its defaults, and the SKILL.md row stays a route, not a copy.
    # Held at the ceiling on its own review: the exit-4 row's SECOND table (the
    # verify-resolutions demotion table) still priced the nothing-to-verify
    # refusal at exit 1 and routed it as a demotion — a reader following it
    # spends a full cumulative on a bundle the gate already passes, which is the
    # framework-manufactured round this chunk removes, shipping in the same
    # commit. Corrected here, along with the Records-Pass precedence (bars decide
    # WHETHER, Goal 4 decides WHICH — stated once instead of contradicted twice)
    # and the coverage-priced labels the eligibility split left wrong. Paid for
    # in place rather than by a second raise: the diminishing-returns paragraph
    # stopped narrating what this file used to say (durable prose never narrates
    # history), and four clauses that restated their own sentences went.
    # -9 on 2026-09-02 (learnings-v2 Chunk 04), 9599 -> 9590, and the two edits
    # that made it are worth separating. ADDED: the cross-check's read list is
    # now the resolver's answer (core.md plus the diff's area files, printed by
    # `learnings-files --for-diff`) instead of one file path, and R5's goal --
    # a rule added this cycle can be a duplicate, in the wrong area file, or
    # framework content that belongs upstream -- which is the only cross-check
    # output that is about the corpus rather than the code.
    #
    # PAID FOR, all of it from restatement rather than from a diet:
    # * The ordering paragraph and the "two different outputs" paragraph beneath
    #   it stated one conclusion twice -- "the later rule governs, do not
    #   escalate against a superseded rule", then "against the change: no
    #   finding". Merged into one paragraph carrying the rule and its two
    #   outputs once. (The merge also corrected a claim the cutover falsified:
    #   position orders rules WITHIN a file, and the corpus is now several.)
    # * "run two additional passes that `chunk` mode skips" -- the per-mode
    #   table's "Goals skipped" cell already names both cross-checks under
    #   `chunk`, so the sentence restated a row two screens up. The ownership
    #   clause, which the table does not carry, stayed.
    # * "Conversely, if a rule references patterns the changed code handles
    #   correctly, no finding is needed" -- an instruction to do nothing, in a
    #   pass whose default is already nothing.
    # * The record-lint table's closing sentence re-argued the thesis of
    #   "A re-review does not manufacture work" one clause after citing it.
    # * R5's own closing sentence ("it fires whether or not the cycle produced
    #   another finding") restated "get their own pass" in its own heading.
    # -29 on 2026-09-02 (learnings-v2-delete Chunk 01), 9595 -> 9566: the
    # entry-shape row left the record-lint severity table with the check it
    # graded. A CUT, and its ceiling is ratcheted in the same commit.
    # +26 on 2026-09-02: the Learnings Cross-Check gained one sentence — quote
    # the rule's opening words in a finding that rests on it. The citation is
    # the whole input to `learning.fired` (`docs/governance-telemetry.md`): an
    # uncited finding is a rule that fired and is counted as never having fired,
    # which is a measurement reading the opposite of the truth, so the
    # instruction has to reach the reviewer who writes the finding.
    # NOT paid for in this file, and deliberately not: the same wave retires the
    # `learnings-entry-shape` severity row from the record-lint table below,
    # which is a bigger deletion than this addition. Trimming other prose to fit
    # ahead of that would spend a clause twice.
    # Merged 2026-09-02: the two edits above landed together, net -3 against the
    # pre-wave 9595; the reading below is the measured merge, not either side.
    # +4 on 2026-09-02 (learnings-v2-delete Chunk 05, review R-8): the ledger's
    # "single writer" claim made RELATIONAL (`lib.ledger`: the CLI for reviews,
    # in-process for learning events) after a second entry point falsified
    # the CLI-level wording; paid mostly in place by trimming the same
    # paragraph's review-stats clause. Under the 9597 ceiling, not raised.
    # -5 on 2026-09-03 (learnings-v2-docs Chunk 02): the ordering rule now says
    # what a rule UNIT is from the writer (`learnings_files.rule_units`: a
    # heading or a top-level bullet) and drops the "date in a narrative body"
    # clause, stale since narratives left the rules files. Net a cut; the
    # ceiling ratchets with it.
    # -1 on 2026-09-03: `learnings` left the free-writes parenthetical (the
    # corpus is no longer under `.prawduct/`).
    # MERGE 2026-09-16 (#759 develop sync): develop's observations wording
    # (10452 learnings-v2 / 10429 develop); measured merge.
    # RAISED 10448 -> 10864 (2026-09-17, review-stages Chunk 02). DECLARED: a
    # `Stage` row and the re-keyed `New findings rated` row in the per-mode
    # table, the "Severity is stage-keyed" subsection (the norm's one home on
    # the maintainer's side, with the set sentence the reviewer files are
    # pinned against), the manifest key list gaining `stage` / `judgeable_files`
    # / `chunk_type` / `signals`, one sentence scoping the verify-specific
    # reasoning under the general rule, and the supply-side section's two
    # paragraphs re-keyed on the set (they described the directive's pre-norm
    # severity test, which the chunk's own review falsified). Nothing to pay
    # in place with.
    # +/-0 net on 2026-09-17 (review-stages Chunk 03): the canonical
    # fail-safe statement ("run `final`; every layer fails safe to
    # thoroughness") is now the canonical default-when-unsure statement — the
    # inner-stage review of whatever interval exists, two modes named because
    # a clean tree and a dirty one have different intervals, and `final` never
    # a default (+10 on its own). Paid in full inside the file: the
    # risk-surface paragraph SHRANK (the "never reviewed less than before"
    # promise and the 5-file fallback it described are retired; the measurement
    # lives in the roster config block, pointed at), and the per-mode table's
    # `final` row lost "or any time the right answer is unclear" — the retired
    # rule reworded, fourteen lines below the statement that replaced it, found
    # by the chunk's Critic rather than by the grep (it shares no token with
    # the sentence families the norm names). The ceiling holds at 10865.
    # RAISED 10864 -> 11090 (2026-09-17, review-stages Chunk 04). DECLARED: the
    # short-plan deferral (#292) on the three surfaces that state when a
    # review is owed — the "When Review Is Required" row for chunked plans, the
    # precedence list's inference item (`deferred` sits between rules 2 and
    # 3), and the cumulative-final paragraph (a short plan gets that
    # sequencing without the declaration, re-asked at every inference against
    # the branch's paths). The allowed kind of raise: a control that removes
    # review work — whole rounds, on plans of three chunks or fewer. Nothing
    # to pay in place with: no sentence here said the opposite before.
    # +15 on 2026-09-17 (review-stages integration, the bundle review's R-5):
    # the Small row promised `final`; rule 4 answers `chunk` on the uncommitted
    # diff and `final` comes only by declaration, so the row says which. Raised
    # by declaration — the row is the table's one home for what inference does
    # on planless small work, and no duplicate exists to pay it from.
    # +47 on 2026-09-19 (#833, review-cost-decision Chunk 02): the two over-fixing
    # rules gain an explicit severity bound. Paid by a DECLARED RAISE at the owner's
    # direction, not by a trim — the owner chose the full-reach amendment (all ten
    # carriers, consumer CLAUDE.md text included) over the four-surface option, and a
    # rule stated without its bound at one carrier is the drift this scope exists to
    # end. Nothing was cut to fund it: the digest's share was written at that surface's
    # own compressed register instead, which is why its 500-char reserve is untouched.
    # +83 on 2026-09-19 (#640 re-apply, review-convergence Chunk 01): the pointer to
    # the `rule-unenforced` substitution, whose canonical statement lives in
    # `agents/critic-reviewer.md` so this surface carries a pointer rather than a
    # second copy. A declared raise; the rule removes review rounds by substituting
    # ONE finding for N occurrences, which is worth more than 83 tokens of payload.
    # RATCHETED 11235 -> 11232 (review-interval-extension, 2026-09-22): the chunk/final interval row and the
    # Small row restated for the covered frontier, in place and shorter.
    # RAISED 11232 -> 11317 (review-friction, 2026-09-25): the chunk-close order (review, fix, then commit), the mid-plan routing rule, and the merge-base start of a clean-tree `chunk` interval, which removes mid-plan boundary reviews (33 `cumulative` rounds since 09-20 across seven repos, ~11 findings each). The new text was compressed in place before declaring. DECLARED.
    # RAISED a further +48 (11317 -> 11365), learnings-one-line (the owner-confirmed design in that plan's Requirements Confidence, 2026-09-24): the severity table gains the three new record-lint checks and the over-budget row its second regime. Rows compressed in place first (65 -> 48); every check name must appear here (`TestEveryCheckCarriesASeverity`). DECLARED.
    # RAISED +2 (11365 -> 11367, review-friction, 2026-09-26): the interval's merge-base start is bounded by uncommitted JUDGEABLE work, not by a clean tree (cumulative review rev-20260926T141912Z-875cfe56 R-1): a reviewer told 'clean tree' misreads the interval a records-only close gets. DECLARED.
    # -670 on 2026-09-28 (opus-55-w3), C-2, C-3 and C-7's history sweep cut per the Opus 5.5
    # prompt audit's slice C; the ceiling lowered with it.
    # +3 in the same wave, DECLARED: fixes from the wave's own review: pointers into
    # deleted text repaired, and the adopted-norm scope inlined so goals-1-3.md stays self-contained.
    # -3231 on 2026-09-28 (opus-55-w3b), C-8: the reviewer-facing Type selector and cross-checks move to cross-checks.md; the ceiling lowered with it.
    # -9 on 2026-09-29 (opus-55-w6, the Fable coherence pass): a quote of a building.md sentence
    # that no longer exists, and a claim the close directive prints this paragraph verbatim, cut.
    # +77 on 2026-10-10 (#992), DECLARED: the prep paragraph says builder prep that edits a repo
    # file makes consolidation refuse until attested, and the manifest keys name `dispatch_tree`.
    # Compressed in place first (+145 -> +77). Read by the reviewing fork and the builder each
    # review; without it the builder's encouraged prep meets an unexplained refusal.
    # -3 on 2026-10-13 (empty-verify-rounds): a `cumulative-final` last chunk's uncommitted
    # work now infers `deferred`, not `final`; the sentence saying so replaced the old one,
    # and the fix-rides-the-cumulative advice stays with the close and the Stop gate that print it.
    # -2 the same day: a verify-pass observation must name the fix it judges, said in a sentence
    # rewritten in place.
    # -15 the same day (boundary review): the "every observation met twice" claim, false once a
    # verify pass drops off-topic ones, is rewritten to say what is dropped and counted.
    # -10 on 2026-10-14 (agents-md-anchor): the protected set names root AGENTS.md, paid in
    # place by folding "let the gate say otherwise; it is the gate's answer" into one clause.
    # +204 on 2026-10-21 (#95), DECLARED: the integrator section (stage-and-`chunk` pattern, the
    # `.prawduct/` gitignore trap, in-session vs unattended invocation). No review mode loads this
    # file (see test_critic_skill_metadata), so no reviewer route pays it; it serves integrators.
    # -10 on 2026-10-25 (#1050 work-unit binding): the ledger `scope` sentence now says scope
    # is taken from the checkout's binding (`plan resolve`), or null when unbound; paid in place
    # by cutting the restated don't-pick-a-plan reason, which `SKILL.md` step 4 owns, to a
    # pointer. The ceiling lowered with it. A READING.
    # -3 on 2026-10-25 (chunk-status, owner ruling D1): the final-nudge advisory, the plan-override's current chunk and the
    # mid-plan count read open chunks instead of unticked boxes; the free-writes list no
    # longer names a Status block. A READING; the ceiling follows it down.
    # +68 on 2026-10-25 (evidence-transport), DECLARED: one consequence bullet in the evidence
    # model — review facts reach other clones on `refs/notes/prawduct`, and a clone lacking a
    # fact's tree reads a gap, so only committed reviews count everywhere. No review mode loads
    # this file, so no reviewer route pays it.
    # -21 on 2026-11-10 (critic-trim): the Backlog Reconciliation, the Learnings Cross-Check, the `priors:` note, the relayed record-lint table and NOTE as a finding severity left the Critic; consolidation records record-lint results itself. A READING; ceiling lowered with it.
    # +30 on 2026-11-11 (reviewer-model-cap), DECLARED: the manifest key list gains `reviewer_model`
    # and what a set one does to the roster. No reviewer loads this file.
    # -20 on 2026-11-11 (pr-reviewer-fold Chunk 03): the PR review leaves the boundary stage, the
    # ledger paragraph stops saying the PR skill appends `review.pr`, and the PR gate's advisory
    # sentence stops citing the PR reviewer's severity contract. A READING; ceiling lowered with it.
    # +242 on 2026-11-11 (bounded-cumulative Chunk 03), DECLARED: the bounded repeat cumulative — its interval row,
    # the paragraph saying when it bounds and how it falls back, the `full` override, its manifest keys, and the
    # `cumulative-final` sentence that claimed merge-base...HEAD. No reviewer loads this file.
    # +50 on 2026-11-11 (bounded-cumulative review round), DECLARED: the cumulative paragraph stops promising every
    # commit is reviewed and names `cumulative full`; the superseded-blocker sentence is corrected. No reviewer loads it.
    # +71 on 2026-11-11 (review-round-cost Chunk 02, #900), DECLARED: the evidence model gains
    # the inherited-baseline waiver — the one resolution consolidation writes itself — and the
    # three sentences saying only a verify pass resolves name it. No reviewer loads this file.
    # +35 on 2026-11-11 (review-round-cost Critic round), DECLARED: the inherited-failure bullet
    # states the waiver's two new conditions (a base before the reviewed work; every new failure of
    # the reviewed tree named by an unwaived finding) and that a refusal says why on stderr. The
    # bullet was the rule's statement here and would otherwise be false (R-1, R-2, R-10); nothing
    # another file owns sits in it to cut.
    # Merged with develop on 2026-11-12 (bounded-cumulative and review-round-cost both landed): no new text; the reading is the
    # two branches' declared raises above, summed (within 1 token of tokenizer rounding). Ceiling one over it.
    # +5 on 2026-11-12 (review-round-cost merge review), DECLARED: the inherited-failure bullet names where a refused waiver's reason lands (`not_waived` in the cache), R-4. No reviewer loads it.
    # +29 on 2026-11-12 (native-review-paired Chunk 01, #1130), DECLARED: the manifest key list names
    # `native_review`, the paired native review's wrapper. This list is the manifest's described
    # schema, and a key it omits is one no reader knows exists; no reviewer loads this file.
    # +69 on 2026-11-15 (verify-resolutions-lineage, #1150/#1116/#724), DECLARED: the anchoring
    # paragraph says a cached anchor that is not this branch's yields to the branch's newest review
    # (its "both demote" sentence became false), the lineage demotion row says when it still fires,
    # and "Not a demotion" names exit 7 (stale or red test evidence). Compressed in place before
    # declaring; no reviewer loads this file.
    # -3 on 2026-11-15 (branch-review-one-owner, #1179): "builders and briefings read it for content"
    # lost "and briefings" — the briefing now confirms the cached review is this branch's first.
    # -1 on 2026-11-16 (coherence-pass Chunk 03): the anchoring paragraph and the first demotion
    # row say a MISSING pointer (no cache — it is per-worktree — no `fact_id`, a gone fact) also
    # yields to the branch's review, and the manifest key list names `chunks`/`chunks_proposed`
    # for the retired `chunk`. Paid by cutting the paragraph's restatement of why a cross-branch
    # anchor misleads, which `critic_consolidate._prior_review_fact` owns.
    # -2 on 2026-11-18 (backlog-roi Chunk 03, #662): the Demotion rows re-dispatch in the mode the
    # refusal names (the no-`head_tree` trigger joins the undiffable row); paid by cutting the
    # **Committed** flags, whose only job was steering the hand-applied property.
    # -10 on 2026-11-18 (backlog-roi integration, #334): the PR-gate `Superseded:` exception is
    # scoped to blockers the verify roll-call does not name. A READING; ceiling lowered with it.
    # -10 on 2026-11-18 (backlog-roi-wave2, #606): the ledger paragraph says it holds reviews, never
    # outcomes; paid by cutting its single-writer mechanics, which `lib/ledger.py`'s docstring owns.
    # -7 on 2026-11-23 (round-budget-cadence): the budget caps rounds past a plan's cadence; paid by
    # cutting the `--force`-every-time aside, which `docs/project-state-keys.md` owns.
    # +43 on 2026-11-23 (verify-links-review-id, #1220): the anchoring paragraph says a pass's fact
    # names its anchor (`verifies`) and the manifest key list names the key. A raise, not paid in
    # place: the "When NOT to use verify-resolutions" paragraph that looked like the trim is kept,
    # rewritten, because neither of its cases is fully refused by code. "Never a chunk's first
    # review" is refused only when the branch has no review at all, and drift unrelated to the
    # findings only past the Demotion table's scope-widened threshold.
    # -5 on 2026-11-24 (static-content, #1239): the Execution row and the roster paragraph count
    # "12+ non-static judgeable files". Paid in place by pointing the derived default surfaces at
    # `lib/risk.py`, which owns that list, instead of restating it. A READING; ceiling lowered with it.
    # -3 on 2026-11-24 (live-review-writes): "Which writes cost no new review" says that while a
    # review runs only session files are free of the consolidation tree check. Paid in place by
    # pointing the protected-path list at `buildplan_refs.protected_path_violation`, which owns it,
    # and dropping the heading's restated question. A READING; ceiling lowered with it.
    # 0 on 2026-11-26 (boundary-review-per-release Chunk 06): the release batch review's
    # paragraph, the manifest's release `files_context`, and Mode Selection item 1's lane
    # exception. Paid in place by cutting the resolve-base fallback list (the op and
    # project-state-keys.md own it), the rendezvous gloss (`partial_path`/`started_path` own it),
    # the scope-widened row's re-dispatch line (SKILL.md's exit table owns it), and the ten-round
    # measurement (critic_consolidate owns it). A READING; ceiling unchanged.
    # -15 on 2026-11-26 (boundary-review-per-release): the release batch review's paragraph no
    # longer routes a merged branch's blocker through the verify pass, a route the owner's ruling
    # retired. A READING; ceiling unchanged.
    # 0 on 2026-11-26 (boundary-review-per-release round 6, R-3): the manifest key list names
    # `files_since_anchor`/`release_anchor`. Paid in place by cutting `dispatch_tree`'s gloss (its
    # writer's comment owns it). A READING; ceiling unchanged.
    # +10 on 2026-11-30 (chunks-named-at-boundary, #1268), DECLARED: mid-plan excludes a fully built
    # plan under a `cumulative-final` last chunk, the one condition the sentence did not state.
    # +1 on 2026-12-02 (test-ledger Chunk 04): the manifest key list names `slow_tests`, the
    # test-economy evidence the `signals` line renders. A READING; ceiling unchanged.
    # -9 on 2026-12-03 (parallelize-cheap-work): the prep paragraph overlaps the review instead of
    # preceding it and the free-write rule follows the relaxed drift check; paid by cutting the
    # prep paragraph's restatement of "Which writes cost no new review". Ceiling lowered with it.
    # Then -4 in its Critic round: the manifest paragraph names the drift check instead of
    # restating the refusal it no longer always makes; the free-write sentence defers to
    # `drift_needing_attestation` instead of restating its set (-1 net).
    # -1 on 2026-12-03 (principles-roster, carrying parallelize-cheap-work's last review
    # observation): the prep paragraph names `drift_needing_attestation` instead of calling every
    # non-judgeable write free. Ceiling lowered with it.
    # -43 on 2026-12-08 (cumulative-critic-gaps, #1305): the demotion table gains the new-chunk row
    # (+~70), paid by cutting the anchoring paragraph's restatement of the derivation
    # `critic_consolidate.begin_review` carries (the paragraph said so itself). Ceiling lowered with it.
    # +169 on 2026-12-15 (review-gates-repeat-rounds Chunk 02, #1355), DECLARED: "A bounded repeat
    # reads a file once", the maintainer's one home for what a narrowed repeat cumulative reads (the
    # BLOCKING-only and reopened sets, the enforcement, the roster, the never-read full span), and the
    # manifest key list naming the two new keys; compressed in place first, and the verify section's
    # "the boundary review re-reads that delta" corrected in fewer words. No reviewer route loads this
    # file, so it is priced against maintainer reads only, against a repeat round whose warnings on
    # files already read restarted the loop (`documentation/issues/1355-design.md`).
    # +125 on 2026-12-15 (review-gates-repeat-rounds Chunk 03, #1355), DECLARED: "A moved base
    # carries what was read", the maintainer's one home for the carried repeat (its three conditions,
    # "unchanged at both ends", `files_carried` and the edge that counts it, the unpaired native
    # review), compressed in place first. No reviewer route loads this file; priced against maintainer reads only, against the
    # whole-bundle re-read every base sync bought (the design's decision 6).
    # +7 on 2026-12-15 (review-gates-repeat-rounds Chunk 05, #1355), DECLARED: "the tables stand as
    # written" at the boundary now says once per file, and the verify section's "only
    # `verify-resolutions` reviews a delta the framework asked for" no longer says a repeat
    # cumulative rates its whole span. Both were false after the narrowing; the amendment's date (the
    # norm owns it) paid a word. Then the boundary review's fix round: what sends a bounded repeat to
    # the full span is a file still owed a read, not only a never-read one. Priced against
    # maintainer reads only.
    # -5 on 2026-12-23 (review-gates-native-rating Chunk 04, #1355): the manifest's `native_review`
    # line no longer says the wrapper is sampled at the inner stage and never awaited (both false
    # now) and says its BLOCKING items are `source: native` findings; paid by cutting the PR-gate
    # sentence's restatement of the gate the section's first lines already describe.
    "skills/critic/review-cycle.md": 8499,
    # First reading, 2026-08-15, taken because the demotion property landed here
    # and nothing was watching. This is the payload EVERY mode loads -- including
    # the fast `chunk` path whose whole reason for existing is to not read the
    # seven-goal protocol -- so growth here is the most expensive growth in the
    # skill and was, until now, the only growth nobody had to declare.
    # A ceiling sits with this reading (`TestCriticSkillRoutesByMode::
    # test_token_budget`), on that same argument: unconditional payload is where
    # growth is most expensive, so it is the one destination a relocation must
    # not be able to hide in.
    # -5 on 2026-08-19: the abandon-a-review parenthetical said the marker "is
    # swept at the next session boundary — `startup` or `/clear`", which the
    # TTL-gated sweep made false for BOTH sources it named, on the payload every
    # reviewer reads. Replaced by the predicate rather than a longer source list:
    # no session event releases a live marker, because none proves the reviewer's
    # process died. Stating the rule costs less than enumerating the exceptions
    # to it, which is why a correction that ADDED a reason still came in under.
    # -6 on 2026-08-19 (Critic R-4, CLASS): the marker paragraph asserted that
    # "while it is set `prawduct-hook clear` refuses to mutate session state
    # (from any context)". True only because the boundary used to sweep the
    # marker BEFORE mutating; gating that sweep falsified every copy of the
    # claim at once, and this file then taught the opposite of its own closing
    # paragraph. Narrowed to the act that still refuses -- a *bare* `clear`.
    # Paid for past the addition by cutting the file's second verbatim copy of
    # "otherwise it auto-expires after 30 min": the TTL stays where the reader
    # ACTS on it (the abandon-a-review paragraph), not in the data-plane gloss.
    # The boundary behaviour is deliberately NOT restated here -- that same
    # closing paragraph already owns it.
    #
    # +3 on 2026-08-19 (verify-resolutions): R-4 was closed at the two sites it
    # NAMED and the class was left open. Its own prescribed search still
    # returned three survivors, one of them the frontmatter comment 24 lines
    # above the fix -- which is injected verbatim into every Critic fork's
    # prompt, so the reviewer reading it had been handed the false claim while
    # reviewing the correction. Same narrowing applied there. Net for the
    # branch is still -3 (3406 -> 3403): the TTL cut above overpaid, and this
    # spends part of that rather than adding on top of it.
    #
    # +18 on 2026-08-19 (3403 -> 3421). Expiry stopped being sufficient grounds
    # to release the marker — a review whose reviewers have all reported is kept
    # at any age — so this file's abandon-a-review paragraph was stating a rule
    # an agent acts on and would now get wrong, relying on a boundary to release
    # a marker that a boundary keeps. Paid down from the first draft (+60) by
    # naming the state once ("a **complete roster**", the term the same
    # paragraph already uses two sentences later) instead of spelling out
    # "a review whose reviewers have all reported", and by cutting "so
    # restarting the session is not a way to clear it", which the sentence
    # before it already establishes. The remaining +18 is the condition itself:
    # it cannot be inferred from anything else the file says.
    # +24 on 2026-08-19 (3421 -> 3445). `critic-discard` became the Stop hook's
    # printed escape hatch, so the caveat that it degrades to DELETE when the
    # archive cannot be written is now load-bearing at the surface an operator
    # reaches for while wedged — the paragraph offered an undo with no failure
    # mode. Paid down from the first draft (+44) by pointing at the dispatch
    # sweep's identical caveat ("same degrade-to-delete caveat as the dispatch
    # sweep") instead of restating it, and by trimming the restore bound to
    # "the newest few" rather than naming the constant, which would be a second
    # carrier for a number `_ARCHIVE_KEEP` already owns.
    # +1 net on 2026-08-26: the exit-3 rule told the reader a `cumulative` /
    # `verify-resolutions` 3 means the gate is satisfied — true of the PR gate,
    # false of the Stop-hook one when the anchor left judgeable uncommitted work
    # outside the interval it graded, which is the case the refusal block now
    # names. A correctness fix on the payload every mode loads, so it was paid
    # for INSIDE the file rather than by a bump: the "waste this exit exists to
    # prevent" clause restated the two sentences above it, `run it anyway to be
    # safe` was quoted twice, "never add `--force` on your own initiative" is
    # step 4's rule stated in full at step 4, and "(it names the free files)"
    # had become wrong as well as costly — the block names more than those now.
    # The ceiling holds at 3450 untouched; the standing rule there is that the
    # next addition trims or relocates, and this one trimmed.
    # -11 on 2026-09-01 (#730): a REFUND, not a trim. #730's house grant form is
    # one line per command with the star attached; this file carried three spaced
    # stars and, for `classify-diff-risk`, the both-spellings PAIR the form
    # explicitly rules out. Collapsing the pair and attaching the stars removed a
    # duplicate grant line, so the saving is duplication going away rather than
    # any rule being shortened. (#160's +2 from the same burndown is included.)
    # +20 on 2026-09-09 (review-loop-termination Chunk 04): the exit-4 row, for
    # the round budget. A new exit code with no row is an exit code the skill
    # cannot route, and an unrouted refusal is read as a failure and retried in
    # another mode — the round the budget exists to refuse. Funded by dropping
    # exit 3's guard-refusal parenthetical: it named a fact no gate reads and
    # nothing here acts on, and `api-contract.md` § Error Model is its home.
    # +3 on 2026-09-02 (learnings-v2 Chunk 04): the `learnings-files` grant, in
    # the house form, one line. The fork runs the Critic's own cross-check and
    # `review-protocol.md` names the command it enumerates the read list with --
    # a mandate its reader cannot issue is either a permission prompt nobody can
    # answer or a silently skipped check, which is the gap
    # `test_mandated_hook_subcommands_are_granted_on_every_binding_surface`
    # exists to catch. Nothing paid: three tokens against a 3450 ceiling that
    # still holds, and the standing rule (the next addition trims or relocates)
    # is unchanged by a grant line that has no prose to trim. 2026-09-02: +7 for the
    # two `learnings-files` grants (hook and python3 twin) — same kind, nothing to trim.
    # +7 on 2026-09-17 (review-stages Chunk 03), DECLARED: the per-mode scope
    # line now says that every inner-stage mode rates only the inner BLOCKING
    # set, where it used to say so for `verify-resolutions` alone — the fork
    # reads this line before it opens its protocol, so a `chunk` or `final`
    # reviewer that learned the rule only from the protocol file was reading
    # it one step late. Funded first: the fall-through bullet lost its
    # `chunk`-if-plan / `final`-otherwise split, its "fail-safe to
    # thoroughness" gloss and "never silently downgrade" (the default IS the
    # light review now, recorded in `mode_chosen_by`), which is where the rest
    # of the sentence came from. The allowed kind of raise: a control that
    # removes review work (findings become observations at every inner mode).
    # RAISED 3484 -> 3615 (2026-09-17, review-stages Chunk 04). DECLARED: the
    # `deferred` bullet under step 1 — the fork reads the helper's answer
    # before it dispatches, and a fifth token it has never seen would be
    # forwarded to `critic-begin --mode deferred` and refused there; the
    # bullet says dispatch NOTHING, report the rationale, stop, and that an
    # explicit token still wins. Same kind of raise as the row above it: a
    # control that removes review work (the per-chunk round on a short plan).
    # RAISED 3615 -> 3649 (2026-09-18, test-status-clause). DECLARED, and a
    # DIFFERENT kind from the two above it: not a control, a CORRECTION. Step 5
    # told the reviewer that `test-status` exit 0 validates "evidence covers the
    # current tree", which `gates.tests_are_current`'s session-fresh disjunct
    # does not establish — it never reads the tree. The replacement states both
    # disjuncts, points at the printed label, and says neither needs action,
    # because the alternative reading (a WARNING on every session-fresh answer)
    # manufactures a finding per review. NOT paid in place: the sentences a trim
    # would have reached are the ones no test asserts, and this file has already
    # funded three raises that way.
    # RATCHETED 3649 -> 3643 (review-interval-extension, 2026-09-22): the interval and demotion sentences and
    # the `deferred` bullet's second trigger (#167), paid by cutting that
    # bullet's restatement of what its rationale already prints.
    # RAISED (review-interval-extension, 2026-09-22, cumulative finding): the demotion
    # property's list of commits `chunk`/`final` cannot reach — behind an open blocker,
    # before any review, across a base sync — was cut to one case in the same branch and
    # restored. DECLARED, not paid: the sentence has no duplicate to fund it, and a builder
    # reading the one-case version demotes the other three to a mode that cannot see them.
    # RATCHETED 3656 -> 3651 (review-interval-extension PR review, 2026-09-22): "the uncommitted interval" dropped.
    # RAISED 3651 -> 3680 (review-scrub-seams, 2026-09-22). DECLARED: the exit
    # table's new row for `critic-begin` 6 (evidence store unusable). Without it
    # the caller falls to the exit-1 row, which demotes and re-dispatches — a
    # full round that cannot repair a store and, on an unreadable one, appends
    # to a file nothing parses. Paid in place first: the row drafted at +81
    # carried its own remedy, which now rides the refusal's stderr (read only
    # when it fires); what remains is the row itself, which has no duplicate.
    # RAISED 3680 -> 3684 (#820), same PR, after its cumulative review (W1/W3): the boundary is defined as where work LANDS, so direct-commit repos and work ending on a single `final` still owe the suite, and `final` reports a stale record as an observation. Compressed in place first. DECLARED.
    # RAISED 3684 -> 3719 (review-friction, 2026-09-25): the chunk-close order (review, fix, then commit), the mid-plan routing rule, and the merge-base start of a clean-tree `chunk` interval, which removes mid-plan boundary reviews (33 `cumulative` rounds since 09-20 across seven repos, ~11 findings each). The new text was compressed in place before declaring. DECLARED.
    # RAISED +1 (3719 -> 3720, review-friction, 2026-09-26): the interval's merge-base start is bounded by uncommitted JUDGEABLE work, not by a clean tree (cumulative review rev-20260926T141912Z-875cfe56 R-1): a reviewer told 'clean tree' misreads the interval a records-only close gets. DECLARED.
    # -560 on 2026-09-28 (opus-55-w3), C-19: harness mechanics, the restated precedence and incident ids cut per the Opus 5.5
    # prompt audit's slice C; the ceiling lowered with it.
    # -9 in the same wave, DECLARED: fixes from the wave's own review: pointers into
    # deleted text repaired, and the adopted-norm scope inlined so goals-1-3.md stays self-contained.
    # -12 on 2026-09-28 (opus-55-w3b), C-20: the coordinator bullet points at coordinator.md instead of restating it; the ceiling lowered with it.
    # -27 on 2026-10-25 (#1050 work-unit binding): step 4's `--scope` derivation names the binding
    # (`prawduct-hook plan resolve`) in place of the branch-name match and the retired
    # `active_build_plan` pointer argument; the ceiling lowered with it. A READING.
    # -17 on 2026-10-25 (chunk-status, owner ruling D1): step 4's `--chunk`/first-unchecked-box paragraph became `--chunks` — the
    # code proposal, confirm-or-edit, and the off-proposal edit recorded beside it as
    # `chunks_proposed` — and the addition was paid in place: the leftover-partials
    # archive's retention mechanics (newest 3, degrade to delete) left the parenthetical,
    # since the hook states them on stderr and no reader decides by them. The every-mode
    # payload therefore SHRANK. A READING; the ceiling follows it down.
    # +12 on 2026-10-25 (evidence-transport), DECLARED: the `evidence*` grant (both spellings)
    # narrowed to `evidence status*` and `evidence list*`, because `evidence ingest` is a store
    # write a reviewer must not reach — four grants where two stood. Not paid by trimming: the
    # grant line is the reviewer boundary, and no prose in this file restates another's.
    # -7 on 2026-10-26 (final-review-chunks, #1072): step 4's proposal sentence points to
    # `plan_status.propose_chunks` instead of restating a per-mode rule that changed (whole-plan
    # modes propose what the interval built, not every open chunk). A READING; the ceiling follows it down.
    # +5 on 2026-10-27 (chunk-state-table, #1082), DECLARED: the Critic skill's step 4 said
    # `--chunks` names "the chunks this review certifies", which a dispatcher reads as the whole
    # set; a review's span now certifies chunks it does not name, so the sentence says so. Not paid by
    # trimming: no other clause of step 4 restates the rule. Priced against the route sums:
    # ~5 tokens per review against a narrower `--chunks` passed to hold a chunk back that the span
    # certifies anyway.
    # -4 on 2026-10-28 (second-clone-evidence): "`critic-consolidate` is the only writer of both"
    # stopped being true when ingest began deriving the findings cache in a clone that never
    # consolidated one. The reviewer needs only "you never write them", so the clause naming
    # writers went, shorter than the claim it replaced. -1 more the same day: `deferred`'s
    # "mid-plan nothing is unreviewed" lost "mid-plan", since a covered branch now defers too.
    # -23 on 2026-11-10 (critic-trim): the Backlog Reconciliation, the Learnings Cross-Check, the `priors:` note, the relayed record-lint table and NOTE as a finding severity left the Critic; consolidation records record-lint results itself. A READING; ceiling lowered with it.
    # +11 on 2026-11-11 (reviewer-model-cap), DECLARED: step 4's `critic-begin` invocation carries
    # `--session-model`, the dispatcher's own model id, from which code answers the reviewer's
    # model. Not paid by trimming: the flag is the cap's only input, and the clause around it is one
    # sentence. The data-plane paragraph's `--mode <m>` left (-3), since step 4 is where the flags
    # are given.
    # +58 on 2026-11-11 (reviewer-model-cap), DECLARED: a session above the reviewer ceiling hands
    # the review to dispatched reviewers, so the fork routes on the manifest's `reviewer_model` —
    # step 5 skips to step 7 when it is set, step 7 gains the branch that dispatches and stops, and
    # the header scopes `coordinator.md` to it. Not paid by trimming: the concurrency clause is
    # pinned on both dispatch surfaces, and the rest of step 7 is the inline path, which sessions at
    # or below the ceiling still take.
    # +11 on 2026-11-11 (bounded-cumulative Chunk 03), DECLARED: the per-mode scope summary's `cumulative` entry
    # was false once a repeat is bounded; the shortest true one names the delta and the `Span:` signal.
    # +20 on 2026-11-11 (bounded-cumulative review round), DECLARED: step 5 points at the `files_context` rule, and
    # the exit-3 paragraph says a cumulative's interval COMPOSES to the gate's span (it no longer IS it).
    # +57 on 2026-11-11 (review-round-cost Chunk 01, #961), DECLARED: the skill grants `validate-partial`
    # (both spellings, since the single-pass fork writes a partial too), the fork's write step runs it,
    # and one sentence names the one-reviewer re-dispatch remedy a failed partial check points to. Not
    # paid by trimming: the grant and the remedy are the mechanism, and a reviewer that validates its
    # own partial costs one tool call where an unreadable one discarded every valid partial.
    # -15 on 2026-11-11 (review-round-cost Critic round): the refusal sentence names the remedy the fork meets (rewrite its own
    # partial) instead of the coordinator's re-dispatch (R-8). A READING; ceiling lowered.
    # Merged with develop on 2026-11-12 (bounded-cumulative and review-round-cost both landed): no new text; the reading is the
    # two branches' declared raises above, summed (within 1 token of tokenizer rounding). Ceiling one over it.
    # +7 on 2026-11-12 (review-round-cost merge review), DECLARED: the single-pass write step says what the fork does when `validate-partial` exits 3 (stop), R-1/R-3.
    # +38 on 2026-11-15 (verify-resolutions-lineage, #724), DECLARED: the step-4 exit table's row for
    # `critic-begin` 7 (stale or red test evidence on verify-resolutions: stop, never demote), and the
    # exit-4 row's "never refused" qualified "by the budget", which exit 7 made false. Priced in
    # `test_reviewer_payload_budget.py`.
    # -12 on 2026-11-15 (retire-chunk-status-shims, #1055): step 4 lost "`--chunk <id>` is a
    # one-element alias for one release" — the alias is retired.
    # +8 on 2026-11-16 (coherence-pass Chunk 01), DECLARED: step 5 says `running:` is a suite in
    # flight, never a finding. Paid in part by cutting "the builder runs tests before requesting
    # review", false since the suite moved to the boundary. Priced in `test_reviewer_payload_budget.py`.
    # -30 on 2026-11-18 (backlog-roi Chunk 03, #662): step 4's exit-1 `verify-resolutions` row and the
    # demotion property stop telling the reader to apply the property by hand — `critic-begin` now
    # names the covering mode on every demotion. Ceiling lowered with it.
    # -6 on 2026-11-18 (backlog-roi-wave2 Chunk 04, #723): the exit-3 qualifier stops restating which
    # tree a `cumulative`/`verify-resolutions` pass anchored. A READING; ceiling lowered with it.
    # +22 on 2026-11-22 (chunk-plan-order Chunk 02, #1141), DECLARED: the exit table gains exit 8
    # (chunks ambiguous), net of cutting step 4's restated definition of the proposal for a pointer
    # to planning.md "Chunk state", which owns it. Priced in `test_reviewer_payload_budget.py`.
    # +31 on 2026-11-24 (credential-placeholders Chunk 02), DECLARED: the exit table gains exit 9
    # (credential lines the PR gate would refuse, on `cumulative`). Priced in `test_reviewer_payload_budget.py`.
    # 0 on 2026-11-26 (boundary-review-per-release Chunk 06): step 4 names `--span release` and
    # step 5 a release cumulative's `files_context`. Paid in place by cutting the designer-handoff
    # step's "Inlined" aside (its own BEFORE `critic-begin` already says when it fires) and step
    # 4's "(base/head trees)" gloss (the manifest owns it). A READING; ceiling unchanged.
    # -13 on 2026-11-26 (boundary-review-per-release round 6, R-4): the exit-8 row says the
    # `--chunks` line names all chunks under a `per-release lane` rationale. Paid in place by
    # cutting step 4's gloss on what the live-review refusal names (its stderr owns it). A READING;
    # ceiling lowered with it.
    # +108 on 2026-11-26 (fork-project-dir, #1253), DECLARED: the `git -C * <verb> *` grants and
    # the `--project-dir *` form of each bare hook grant (+104, frontmatter), and step 0 / step 4
    # carrying `--project-dir` and leading the report with the tree line (+4, net of cutting the
    # #34164 gloss and the duplicated `--force` sentence). Priced in `test_reviewer_payload_budget.py`.
    # +34 on 2026-11-26 (fork-project-dir Critic round, #1253), DECLARED: both STOP sentences carry the
    # `--project-dir` consolidate exception (R-1), each citing coordinator.md inside its mode-qualified
    # clause (the fast-path citation guard), and the tree line is led with only when printed.

    # +34 on 2026-11-30 (chunks-named-at-boundary, #1261), DECLARED: the argument hint names
    # `--chunks`, step 4 passes on a set the invocation gave, and exit 8's row covers a whole-plan review that leaves chunks unnamed. Priced
    # against archived plans whose reviewed work reads unbuilt because no review named it.
    # -4 on 2026-12-08 (cumulative-critic-gaps, #1305): exit 2's row also names a chunk no full
    # review saw and its `--chunks`, paid by cutting that row's `verify-resolutions` qualifier (the
    # demotion property states it) and exit 4's `--force` clause (step 4 states the rule). Lowered.
    # -4 on 2026-12-15 (review-gates-repeat-rounds Chunk 03, #1355): step 5's pointer to the
    # `files_context` rule names every cumulative, in fewer words.
    # +4 on 2026-12-15 (review-gates-repeat-rounds Chunk 05, #1355), under the ceiling: the per-mode
    # scope's `cumulative` says a directive holds files already read to BLOCKING only, which it
    # omitted; "against the committed bundle" became "over the bundle" and the `Span:` pointer went
    # (step 4 says `critic-begin` derives every interval).
    # -8 on 2026-12-23 (review-gates-native-rating Chunk 02, #1355): the four `critic-consolidate
    # --without-native` grants are paid by cutting two restatements of what the data-plane paragraph
    # says (what consolidation writes; that the fork writes no findings file or ledger line) and
    # step 7's "waits on none", now false: a paired native review's dispatch line says what to wait for. Lowered.
    "skills/critic/SKILL.md": 3428,
    # -8 on 2026-09-28 (opus-55-w3), C-24: the dangling S1/S2/S6 ids cut per the Opus 5.5
    # prompt audit's slice C; the ceiling lowered with it.
    "skills/critic/framework-checks.md": 1108,
    # New on 2026-09-28 (opus-55-w3b). cross-checks.md holds the reviewer-facing half of the review
    # cycle (C-8), and coordinator.md holds the coordinator's dispatch steps (C-20). Each is loaded on
    # a reviewer route, so each carries a ceiling.
    # +24 on 2026-10-19 (change-log-fragments), DECLARED: one severity row for the new
    # `change-fragment` record-lint check. Every check must carry a severity on every reviewer
    # surface (test_record_lint), and this table is the only place the row can live; the row
    # was shortened in place first and there is no duplication left to pay from.
    # -4 on 2026-10-21 (#301): the `trivial` row's file-set wording left with the retired gate.
    # -10 on 2026-10-22 (retired-claim-survives): one severity row for the new
    # `retired-claim-survives` check, paid in place. The section intro stops calling the pass one over
    # the changed records (two arms are repo-wide), and two reasons lost words. Ceiling lowered with it.
    # -4 on 2026-10-25 (chunk-status, owner ruling D1): the inferred-chunk caveat names the plan's first open chunk;
    # `--chunks`. A READING; the ceiling follows it down.
    # -1652 on 2026-11-10 (critic-trim): the Backlog Reconciliation, the Learnings Cross-Check, the `priors:` note, the relayed record-lint table and NOTE as a finding severity left the Critic; consolidation records record-lint results itself. A READING; ceiling lowered with it.
    # -5 on 2026-11-10 (critic-trim review round): the Governing-Artifact Reconciliation loses its WARNING arm to record-lint (its one producer) and is assigned to the `correctness` role, which no role owned. A READING; ceiling lowered.
    # -21 on 2026-11-11 (pr-reviewer-fold Chunk 03): the clause saying the PR reviewer does not
    # re-run the final-mode passes went with the reviewer. A READING; ceiling lowered with it.
    "skills/critic/cross-checks.md": 925,
    # -17 on 2026-11-10 (critic-trim): the Backlog Reconciliation, the Learnings Cross-Check, the `priors:` note, the relayed record-lint table and NOTE as a finding severity left the Critic; consolidation records record-lint results itself. A READING; ceiling lowered with it.
    # +5 on 2026-11-10 (critic-trim review round), DECLARED: the Governing-Artifact Reconciliation loses its WARNING arm to record-lint (its one producer) and is assigned to the `correctness` role, which no role owned. A READING.
    # +30 on 2026-11-11 (reviewer-model-cap), DECLARED: step 2's 'no model override' sentence
    # becomes the rule that replaced it — pass the manifest's `reviewer_model` as each call's
    # `model`, or none when it is null. Not paid by trimming: it replaces the sentence it falsified,
    # compressed first, and this file is read only by a coordinator fork.
    # +51 on 2026-11-11 (reviewer-model-cap), DECLARED: the file now also dispatches the single-pass
    # `reviewer` role when `reviewer_model` is set — the entry condition, one dispatch per roster
    # role, the protocol path for that role, and its goal line. Read only by a fork that dispatches,
    # never by a reviewer.
    # +7 on 2026-11-11 (bounded-cumulative review round), DECLARED: the dispatch template names `files_context`.
    # +36 on 2026-11-11 (review-round-cost Chunk 01, #961), DECLARED: one sentence naming the remedy
    # for a refused partial (re-dispatch only that role's reviewer, never `critic-begin` or
    # `critic-discard`). Read only by a fork that dispatches, never by a reviewer.
    # -36 on 2026-11-11 (review-round-cost Critic round): the refused-partial remedy left — the coordinator stops before
    # consolidation and never meets a refusal (R-8). A READING; ceiling lowered with it.
    # +29 on 2026-11-26 (fork-project-dir, #1253), DECLARED: the reviewer prompt passes
    # `--project-dir [dir]` to every hook probe, and step 3 tells the coordinator to consolidate
    # itself under a `--project-dir` naming another tree, because SubagentStop runs in the launch
    # repo and never merges there. Net of cutting the `[dir]` bullet's restatement of step 2.
    # +18 on 2026-11-26 (fork-project-dir Critic round, #1253), DECLARED: step 3 is unconditional under
    # --project-dir, says how the coordinator knows reviewers returned, and names the builder fallback (R-3).

    "skills/critic/coordinator.md": 695,
    # The on-demand class, first recorded 2026-08-19 (#688) — readings, no
    # ceilings; the block above this dict is the decision and its reasoning.
    # These three are baselines, not achievements: they record where the class
    # stood when the policy landed, so the NEXT edit is the first one that has
    # to say what it cost.
    #
    # `discovery.md` 4752 — grew 4189 → 4752 across the 2026-08-02 critic
    # burndown, then flat. `planning.md` 4301 — slowest mover of the three.
    # `reflection.md` 4529 — the fast one, 3001 → 4529 in two days: the
    # `governance-surface-dedup` relocation of the standing block's full shape
    # (3238 → 4083), then the clear-line verdict and its deadline (#687).
    # That growth is the design working, which is exactly why it is recorded
    # rather than capped.
    # +87 on 2026-09-01 (#298): the advisory obligation attached to DISCOVERY
    # START -- open with your read of the problem before the first question.
    # The tone half of advisor-first shipped in 2026-07 as the digest's stance
    # block, and #298's premise is that a stance living only in adjectives
    # decays under context pressure and on weaker models. So the obligation is
    # now attached at three checkpoints an agent already hits, in the surface
    # that owns each: here, `planning.md` at plan presentation, and CLAUDE.md's
    # Before-Building check. Unfunded by design -- the on-demand class carries a
    # reading and no ceiling (#688), and the always-injected surface (CLAUDE.md)
    # is where the same feature paid at a ceiling.
    # +311 on 2026-09-01 (#299): the domain-concern checklist, SEEDED BY THE
    # SIX STRUCTURAL CHARACTERISTICS. "Detect domain-specific concerns
    # dynamically, no hardcoded lists" is a judgement offload with no floor
    # under it -- on a weaker model, "dynamically" degrades to "from memory",
    # and what a hardcoded list was badly doing was guaranteeing a floor. The
    # seed table restores the floor without becoming the list: it is keyed to
    # characteristics the product already recorded, and the paragraph after it
    # says in terms that the table is the floor and the ceiling is the agent's.
    # Unfunded, and it is the on-demand class -- growth here is declared, not
    # blocked (#688), and paid only by a session that opens the guide.
    # -34 on 2026-09-17 (review-stages Chunk 03): § Surface Risk Surfaces no
    # longer promises that an undeclared product is "never reviewed less than
    # before" or that declaring raises a file-count threshold — the fallback
    # both sentences described is retired, so the paragraph states the one
    # effect that remains (size-independence on the named paths). A CUT.
    # -529 on 2026-09-26 (drop-risk-surface-ask): § Surface Risk Surfaces is
    # removed — owner ruling that the question is not asked; the key stays an
    # unprompted opt-in documented in the project-state template. A CUT.
    # +16 on 2026-09-26 (onboard-ux): § Reconciling states that onboarding in
    # the product's own session enters discovery at once, not only on the
    # DISCOVERY NOT CAPTURED nudge — the old sentence said nothing backfills the
    # state, which onboard now does. Unfunded; declared growth (#688).
    # Both landed together: 5116 - 529 + 16.
    # -356 on 2026-09-28 (opus-55-w4): the API deferral rule's copy becomes a
    # pointer to planning.md "Exposed API" (B-39); the domain-concern table,
    # which restated each characteristic's Implications, goes (B-21), and so do
    # the per-risk question and search quotas (B-22). B-21 and B-22 were held
    # until a Sonnet 5.5 discovery probe showed no lost critical concern. A CUT.
    # -12 on 2026-10-09 (requirements-alignment w1): the asking bar is rebalanced
    # (the owner's intent is the one thing the agent cannot verify; questions go in one
    # batch before a plan), feature-level discovery points at the alignment pass instead
    # of restating three questions, and the near-term / North Star enters initial
    # discovery. The restatements it removed paid for the additions. A READING, no ceiling.
    # +43 on 2026-10-09 (requirements-alignment w1 trial): an example the owner shows is
    # evidence of taste, not a spec. The guidance trial's "creative interlocks" case lifted
    # a reference image's features wholesale, the audit's "round ends" rework. A READING.
    # +61 on 2026-10-09 (requirements-alignment w2, #974): the brief is the product-level
    # goals statement, rewritten in place on amendment, and an inference keeps its mark until
    # the owner confirms it. Merged into the existing inference paragraph rather than added
    # beside it; nothing else here restates it. A READING.
    # +499 on 2026-10-21 (goal-grounding, #1029): the grounding check at investment decisions
    # (cost ranking, the product-vs-solution filter, audience first, the one-sentence stop) and
    # a hedged owner answer kept open with a revisit trigger. New obligations from the settled
    # goal-grounding design; its one home, since grounded and hedged sit beside inferred.
    # building.md and planning.md point here; feature-level discovery says "clear and grounded".
    # A READING.
    # +380 on 2026-10-21 (goal-grounding chunk 02, #1029): drift announced by tier (record,
    # heads-up, fork), the three adjusting rules and the signals read at plan approval, beside
    # the characteristic flip it generalises. New obligations from the settled design. A READING.
    # +61 (goal-grounding chunk 04 replay): a recorded hedge with a lot resting on it is still
    # the fork to raise (t1 recorded it and moved on); publishing is a hard stop at the act, not
    # the design (t4); ownership covers repo, code and data, and a fork comes before the act
    # (t2 minted, then raised it). +28 after run 2: the hedge paragraph now LEADS with the fork
    # judgment (t1 quoted the lead and missed the tail), and record lag checks the brief's
    # audience, personas and scope (t5 caught a lagging line, not the lagging audience). +2 in the
    # second cumulative (R-2): hedges and weak drift signals go to the brief's Open Questions, a
    # template section that now exists. +14 by owner ruling 2026-10-21 ("I do need the ability
    # to defer, just want cost flagged"): a high-stakes hedge is named with its cost, and
    # deferring is the owner's call. A READING.
    # +159 on 2026-11-10 (audit-guidance, #1135): "See it first" (a looked-at deliverable starts as
    # a real specimen in its reader's form, criteria from the reaction, a first look never queued)
    # and "Mark what you originated" (an agent-originated rule labelled, whose need named, "don't
    # have this" first). New obligations whose home is here; paid in part by cutting five Common
    # Traps that restate the section above them (Over-/Under-discovery: Risk Calibration;
    # Interrogation mode: Infer, confirm, proceed; Ignoring developer preferences and Domain
    # blindness: Bring expertise / Detect domain-specific concerns) and the feature-level line's
    # restatement of the four responses building.md owns. A READING.
    # +22 on 2026-12-02 (question-framing): "Ask the fewest questions" points at the framing rule
    # (`/prawduct:methodology principles` § Agent Stance), and the expertise-profile bullet says
    # framing starts from it. Pointers, not the rule. A READING.
    "methodology/discovery.md": 5504,
    # 4301 -> 4791 on 2026-08-21 (Chunk 02): `### Partition: Serial or
    # Delegated`, the plan-time half of the placement bet. The partition prompt
    # where chunk boundaries are drawn (R6), the `partition:` field the decision
    # is recorded in either way (R7), the disclosure a delegating plan owes when
    # it is presented (R8-R9), the four reasons to ask and the three standing
    # negatives as a CLOSED list (R10), and the offer that makes a yes durable
    # (R11).
    #
    # A READING, no ceiling, per the decision block above this dict — and the
    # growth here is the feature rather than an overrun. Guidance placed where
    # the coordinator already STOPS is the whole design; guidance in a file
    # someone might open is what produced 0.34% delegation across 31,220 tool
    # calls. No trim was owed and none was invented — and to be exact about
    # what that does NOT claim: two lines here (the plan-time question, and
    # serial-is-right-but-unexamined-is-not) ARE near-verbatim with
    # `delegation.md`, deliberately, because the guide is on-demand and this
    # section fires whether or not anyone opens it. Both copies are test-pinned
    # on both sides, so they cannot drift into disagreeing. What genuinely
    # stayed out is the rest: the wall-clock reasoning, the anti-patterns and
    # the brief contract, which this section points at instead of restating.
    # +60 on 2026-08-21 (Chunk 04's cumulative, R-7): two of the four
    # ask-for-approval reasons turned on delegation history that nothing in
    # `.prawduct/` records. The closed list exists because an agent resolving
    # vagueness asks defensively every time, so a trigger with no observable
    # behind it reintroduces the exact cost the closure buys — or invites an
    # agent to assert a precedent it never checked. What was added is the
    # observable, not a fifth reason: the `partition:` lines on live and
    # archived plans, and whether `project-preferences.md` carries a Delegation
    # row. NOT paid for in place, and this file has a reading rather than a
    # ceiling, which is exactly the on-demand class #688 decided to account for
    # without blocking — the cost is opt-in, paid by a session that opens the
    # guide. Recorded here rather than absorbed, because an unrecorded change is
    # the only thing a reading refuses.
    # +9 on 2026-08-24: the plan-retention pointer cited "/prawduct:pr merge-flow
    # step 7", which a step inserted into that flow turned into "Clean up evidence
    # file". Replaced with the step's NAME, which costs tokens and cannot rot --
    # a durable pointer must not ride on a position that renumbers.
    # +200 on 2026-08-27 (branch-claim-multiplicity, at the base sync): the
    # multi-claim precedence — sole claimant, then chunks left, then
    # `active_build_plan`, then path order — is written here and nowhere else,
    # and every other surface points at it, so it cannot be a pointer itself.
    # Paid down first rather than recorded whole: the pointer-clear rule kept its
    # RULE here and handed its WHY to `/prawduct:pr`'s Merge Flow step, which
    # states it at length, saving ~58 of the ~258 the merge brought in.
    # +303 on 2026-09-01 (#296): a `### Plan Shape` subsection -- one plan per
    # scope tag, split when the change types differ, a plan that will not ship
    # in ~3 sessions is a program (backlog items plus per-wave plans), and the
    # planner pushes back on a monolithic-plan request. NOT funded by a cut, and
    # the reason is the file rather than the size: `building.md`'s size ladder
    # was reading as an instruction to build ONE big chunked plan, and the
    # long-lived-plan frictions sat in `learnings.md` for weeks without ever
    # reaching the guide that would have prevented the next one. This is the
    # on-demand class -- planning.md carries a reading and no ceiling (#688), so
    # its growth is declared rather than blocked, and the cost is paid only by a
    # session that opens it. The pushback bullet is also #298's plan-creation
    # advisory obligation in its plan-shape form: the obligation is stated where
    # the decision is made, not in the digest's adjectives.
    # +103 on 2026-09-01 (#298): the advisory obligation attached to PLAN
    # PRESENTATION -- say what you would do differently before the chunks, and
    # "nothing, this is the right shape" is a fine answer; what is not an option
    # is a plan handed over with no position on it. Distinct from the Plan Shape
    # pushback above, which is one specific take (this plan is too big); this is
    # the general obligation that take is an instance of.
    # +107 on 2026-09-10: an authoring rule the readers now REQUIRE. The chunk
    # fields are read mid-line, and a period separates composed fields as
    # freely as a `·` does — so a Description sentence that OPENS with
    # `**Type:** designer-handoff` declares the one Type that bypasses the
    # Critic. Narrowing the reader instead would drop the composed forms real
    # plans use, so the bound is here, where the plan's author is. Part-paid in
    # place: the orthogonality paragraph re-listed what over-declaring
    # `designer-handoff` and `trivial` each cost, six lines under the bullets
    # that state both, and now points at them. The last 25 of it are the
    # backtick clause: a first draft told authors to backtick the marker, which
    # is false at a line start — the line-opening class ALLOWS the backtick, on
    # purpose, because line-initial backticked declarations are a real corpus
    # form. Advice that names an escape which is not one costs more than the
    # words it saves.
    # 2026-09-02 (learnings-v2 chunk 05, cumulative R-6): the "program, not a plan" bullet names the learnings rules, not a file.
    # +22 on 2026-09-17 (review-stages Chunk 03): the "Fail-safe default"
    # paragraph became "Default when unsure" (inference, then `chunk`; never
    # `final` by default), and the orthogonality sentence stopped calling
    # under-declaring Type safe — both are sentences the stage-keyed rigor norm
    # names as retired; "the safe option" left the Type default's gloss. The
    # on-demand class: declared, paid by the reader.
    # +107 on 2026-09-17 (review-stages Chunk 04): the "Short plan" bullet in
    # the Critic-mode heuristic — what inference picks on a plan of three
    # chunks or fewer touching no risk surface (nothing per chunk; the last
    # chunk's `cumulative` is every chunk's review) and how a `Critic mode:`
    # on any chunk opts the plan back in. The on-demand class: declared,
    # paid by the reader.
    # +31 on 2026-09-17 (review-stages integration, Chunk 05's review R-5):
    # the single-chunk and multi-chunk heuristic bullets each gained "unless
    # the plan is short" — they promised `final`/`chunk` on plans where
    # inference answers `deferred`, contradicting the bullet below them and
    # the code. Pinned in `test_short_plan_deferral.py`. On-demand class.
    # RATCHETED 5735 -> 5730 (review-interval-extension PR review, 2026-09-22): "of the uncommitted interval" dropped.
    # +40 (pin-status-tick-meaning, 2026-09-22, owner decision): the one home for what
    # a `## Status` tick means — built, committed, reviewed; never merged or released.
    # Readers (the Critic gate, the briefing, the extension deferral) each assumed a
    # different meaning until then. Declared, not paid: nothing here restated it.
    # +34 on 2026-09-25 (review-friction): "Per-chunk commit is the contract" now spells out
    # review, fix, then commit, and the multi-chunk heuristic says a chunk committed first still
    # infers `chunk`. A READING, no ceiling.
    # +57 on 2026-09-28 (short-plan-tick): the tick definition admits a short
    # plan's deferred chunks, and the short-plan bullet says to tick them at
    # commit and why. A READING, no ceiling.
    # -152 on 2026-09-28 (opus-55-w4): phase choreography and its between-phase
    # self-review (B-19), chunk shape restated as advice (B-17), the API
    # deferral rule's second copy (B-39), prawduct's own surface list moved to
    # this repo's learnings (B-20), bold emphasis trimmed (B-28). B-17's line now
    # also states #341's acceptance criterion (a builder who finds a better
    # route takes it and records why), paid from those cuts; the partition
    # paragraph now points at the delegation test rather than restating it.
    # +13 on 2026-09-30 (sibling-hook-perf): the Type field's allowed values
    # name `building.md`'s work types as aliases read as `code` (#934), which
    # authors wrote and the parser used to reject. A READING, no ceiling.
    # +25 on 2026-10-09 (requirements-alignment w1): Requirements Confidence becomes
    # Goals — the response taken, product/architecture goals, constraints, tradeoffs and
    # accepted debt, inferences marked in prose. The bracketed [ASSUMPTION] form and its
    # three-level list were removed to pay for most of it. A READING, no ceiling.
    # +35 on 2026-10-09 (requirements-alignment w1 boundary review): Goals gains "Decisions
    # made mid-build", the home building.md's decision line was missing, and the Foreign API
    # fallback records its assumed surface as an inference in Goals. A READING, no ceiling.
    # +5 on 2026-10-14 (agents-md-anchor): the trivial bound's file-set list names root
    # AGENTS.md and `agents/`, both in the protected set it restates. A READING, no ceiling.
    # +31 on 2026-10-21 (goal-grounding, #1029): the Goals response line names any ungrounded
    # goal the plan rests on, and a hedged answer is marked like an inference. Both point to
    # discovery.md. A READING, no ceiling.
    # +55 on 2026-10-21 (goal-grounding chunk 02): before presenting a plan, read it against the
    # brief's revisit triggers and scope words, pointing to discovery.md's drift tiers. A READING.
    # -8 (chunk 02 review observation): the scope-word list discovery.md owns is no longer
    # restated here. A READING.
    # +26 on 2026-10-21 (#706): the Exposed API rule says the contract must describe the surface. DECLARED.
    # +43 on 2026-10-21 (#999): a chunk that ships as its own PR declares `Critic mode:
    # cumulative`, the boundary the short-plan deferral cannot see. A READING, no ceiling.
    # +4 on 2026-10-21 (#778): a marker after `e.g.`/`i.e.` no longer binds, so the
    # write-about-a-field advice names it. A READING, no ceiling.
    # -82 on 2026-10-21 (#301): the `trivial` bullet's two machine-enforced layers and its
    # over-declaration blocker left with the retired file-set gate; the Critic's rationale check
    # is stated in one sentence instead. A READING.
    # +3 on 2026-10-21 (#301 integration): a missing Trivial-because rationale is a WARNING, not BLOCKING; only a rationale the diff contradicts blocks. A READING.
    # +31 on 2026-10-25 (branch-claimed-plan-no-fallback): the precedence paragraph states that
    # a plan declaring `branch:` governs that branch only (neither fallback resolves it
    # elsewhere), and the retention sentence drops its pointer step, citing that rule rather
    # than restating it. A READING.
    # -169 on 2026-10-24 (work-unit binding): the two branch-resolution paragraphs and their
    # precedence list became one paragraph (a plan claims its branch; unbound is normal; two
    # claimants is broken, never tie-broken), and the lifecycle paragraph lost the pointer
    # bookkeeping split. A READING.
    # +75 on 2026-10-25 (chunk-status, owner ruling D1): the one statement of chunk state — done, dropped (with its frontmatter
    # form), open, `plan status` as a view no gate reads, and the Stop gate arming on the
    # binding — replaces the paragraph defining a Status tick, and the short-plan bullet's
    # tick-at-commit instruction gives way to the boundary review naming its chunks. A
    # RAISE, on-demand class, and the home the other surfaces now point at instead of
    # restating: the digest, template and PR skill shed more than this costs.
    # +15 on 2026-10-25 (merged-plan-chunk-state, #1065): the chunk-state sentence names where
    # a review's commit is placed once the merge has deleted the branch (its base). A RAISE:
    # the rule's one home gains the clause; nothing elsewhere restates it.
    # +23 on 2026-10-26 (final-review-chunks, #1072): the chunk-state rule says a wrong
    # certification is withdrawn with `plan retract`, never edited. A RAISE: the rule's one home
    # gains the clause, and it is the only place a builder learns a certification can be undone.
    # +23 on 2026-10-26 (stub-not-built, #1075): "no gate reads that view" was false — the
    # short-plan Stop gate reads the `built` tag to arm. A CORRECTION, not a raise to spend: the
    # sentence now says no gate certifies from it and names the one arming reader.
    # +22 on 2026-10-27 (chunk-state-table, #1082): a review also completes a chunk whose commit
    # its interval reviewed, though it does not name it. A RAISE: the rule's one home gains the
    # clause; building.md and the Critic skill point at it without restating it.
    # +7 on 2026-10-27 (chunk-state-table review round 2): the span's path half says a
    # Deliverables path counts only when no other chunk lists it, since a shared path let one
    # chunk's commit certify its unbuilt neighbour. A CORRECTION of the clause above, in place.
    # +9 on 2026-10-27 (chunk-state-table, owner ruling on #1082): the span clause states the
    # ruling — an edge the coverage gate composes, a first-parent commit whose scoped subject
    # names the chunk, and no credit for a Deliverables path. A CORRECTION in place, as above.
    # +25 on 2026-11-10 (audit-guidance, #1135): the Verification strategy puts a looked-at
    # output's first look in the first chunk, pointing at discovery.md "See it first" rather than
    # restating it. A READING.
    # -171 the same day (audit-guidance, #1133): the closed list of reasons to ask for approval
    # and its standing negatives are gone; the section discloses and routes to the `Delegation`
    # preference. A READING.
    # +3 on 2026-11-11 (read-cost-review): the Data Model line names the template's Access Paths
    # section. A READING.
    # +17 on 2026-11-11 (bounded-cumulative Chunk 03): `cumulative-final` no longer claims the review spans
    # merge-base...HEAD, and says why either span covers `final`'s interval. A READING.
    # +10 on 2026-11-18 (backlog-roi, #1199): "Chunk state" names the merged-in side of a
    # non-base merge as span credit — a description of the code, recorded as a departure under
    # data-model.md D1 for the owner's confirmation. A READING.
    # +150 on 2026-11-22 (chunk-plan-order Chunk 06, #1141/#1198): "Chunk state" states the
    # plan-order rule (a path proposes a chunk only while every earlier open chunk is proposed),
    # how to name a chunk built ahead of an open one, the `chunk`-mode refusal and `retract --all`;
    # Plan Shape gains "A plan may ship in parts" (owner ruling 2026-11-22, ruling 3 of "yes to all").
    # Each is a rule a builder meets nowhere else before the gate answers; drafted at +260 and cut to
    # this. A READING.
    # +45 on 2026-11-30 (chunks-named-at-boundary, #1261 and #1268), DECLARED: "Chunk state" gains the
    # whole-plan refusal, `--chunks proposed` and the bracketed list, and mode inference its built boundary. This
    # section is their cited home, so nothing here restates another file.
    # +20 on 2026-12-17 (review-loop-gaps Chunk 02, owner ruling 2026-12-17), DECLARED: "Chunk state" states
    # `--chunks none`, the one exception to its own span rule; this section is the rule's cited home.
    # -16 on 2026-12-24 (quiet-advisories): the missing-artifact advisory is gone; doctor's check is named.
    "methodology/planning.md": 5924,
    # 4529 -> 4644 on 2026-08-19, and this is the new control's FIRST firing:
    # the assertion went red the moment the file changed without its reading,
    # carrying the number to write. Cause — Critic R-7, the unpriceable-ledger
    # branch on the live-review deadline. Recorded, not capped, which is the
    # decision above working as intended: the growth is a correction to an
    # instruction that could not be followed in a fresh clone.
    # 4644 -> 4702 on 2026-08-19 (Critic R-5): the deadline recipe named a
    # filter `review-stats` does not accept (it takes none — the figure is a row
    # of its `by role x model x mode` block), and stated the sample floor as "a
    # handful" one clause after citing `MIN_PRICED_SAMPLE`, which is 5. Both
    # were instructions an agent executes at every turn a review is live, so the
    # cost buys a recipe that runs instead of one that reads well.
    # 4702 -> 4885 on 2026-08-21 (+50 for the boundary step, +133 for the clear
    # paragraph): the work-cycle boundary gained REAPING as its first step, and
    # the clear verdict gained the test that generates it. The step states the
    # rule and POINTS for the argument: `delegation.md` already carried "never
    # as a mid-flow interrupt" with its reasoning, and the first draft here
    # restated that reasoning verbatim — two homes for one argument, in the
    # same commit that created the second. The placement itself stays, because
    # a step in a close sequence that does not say when it runs is not a step.
    # Reaping is placed at the boundary and nowhere else because a mechanism
    # that exists to protect focus must not become the thing that breaks it —
    # an interrupt-driven reap is the anti-pattern, so the placement IS the
    # rule and it costs a clause to say. The clear paragraph names the general
    # test (recovery cost — does a clear leave the work alone?) rather than
    # adding a second special case beside the live-review one: this repo got
    # that verdict wrong twice in one session, in opposite directions, and both
    # errors were reasoning from the special case because the principle was
    # never written down. A READING, no ceiling, per the decision block above
    # this dict — the cost is paid by a session that opens the guide.
    # +209 on 2026-09-01 (#299): the ROOT-CAUSE STOPPING RULE. "Stop when you
    # reach something you can change" is true and unusable under pressure --
    # every link in a why-chain is something someone could change, so the rule
    # licensed stopping at the first one. The replacement is three conditions
    # that must ALL hold (changeable here, would have prevented this instance,
    # would prevent instances that look different), plus the tell that the chain
    # stopped early: a terminal that restates the failure ("we were in a hurry",
    # "nobody reviewed it") rather than explaining it. Principle 16 is the norm;
    # this is the procedure that makes it checkable.
    # 2026-09-02 (learnings-v2 chunk 05, cumulative R-6): four write-path sites repointed at .claude/rules/learnings/ (R8 rewrite is Wave 3).
    # -122 on 2026-09-02 (learnings-v2-delete chunk 02): the reflections archive
    # is deleted, not relocated, so § "Reflections Archive" and the provenance
    # tag it documented describe nothing — a section telling a reader to look for
    # a file the boundary no longer writes. What replaces it is one clause on the
    # `.session-reflected` bullet naming the generated handoff as the only
    # carrier. The lookup-skill sentence went with the skill. A READING, no
    # ceiling (see the decision block above this dict); Wave 3's R8 rewrites this
    # file, so nothing else here was restructured.
    # +22 on 2026-09-02 (#685): "the hook checks only a session-end floor —
    # `.session-reflected` exists and has content" described a floor that no
    # longer exists. It now names the gate's actual predicate (judgeable code
    # changed this session) and the shape it grades. A READING, no ceiling, so
    # the cost is paid only by a session that opens this guide.
    # MERGED 2026-09-02: Chunk 02's cut and Chunk 03's raise landed together;
    # the number below is the measured merge (B's delta + C's delta), not either side.
    # Rewritten 2026-09-03 (learnings-v2-docs Chunk 01, discovery R8 + D2): the
    # standing-block specification (~60% of the file) moved whole to the new
    # `session-hygiene.md`, and Step 4 became the four-route write path. A
    # READING, no ceiling (on-demand class).
    # +27 on 2026-09-03 (learnings-v2-docs Chunk 03, discipline row 9): the
    # post-fix step says a reported cause is a hypothesis until reproduced —
    # a rule the fleet re-learned, delivered at the step that needs it. A
    # READING, no ceiling.
    # +65 on 2026-09-03 (learnings-v2-docs Chunk 04 resolutions, review R-9): the
    # framework-repo clause — in prawduct's own repo the last two routes turn
    # around, because the curator is the reader. A READING, no ceiling.
    # +16 on 2026-09-24 (learnings-one-line Chunk 01): the budget paragraph was
    # FALSIFIED by the chunk's gate (16KB core, agent raises, "never trim"), so
    # it was corrected in the same commit rather than left for Chunk 03, and the
    # five-part "good rules have" template that contradicts a one-line rule went
    # with it. A READING, no ceiling.
    # -9 on 2026-09-24 (learnings-one-line Chunk 03): Step 4's product-rule
    # sentence rewritten to the one-line form, shorter than the heading form it
    # replaced. A READING, no ceiling.
    # -9 on 2026-09-28 (opus-55-w1): the learnings-header sentence stopped
    # describing an obligation A-16 removed. A READING, no ceiling.
    # -191 on 2026-09-28 (opus-55-w4): the root-cause stopping rule in one
    # sentence (B-23), Post-Fix Reflection no longer restates Steps 3-4 (B-24),
    # the product-feedback scan every product could not run (B-40). A CUT.
    # Post-Fix now fixes a cause's class through its one owner, not only
    # in-scope instances, to agree with the learnings rule.
    # +57 on 2026-10-09 (requirements-alignment w2, #975): a mid-build decision the owner
    # corrects is an alignment-pass miss, and the reflection names what the pass should have
    # asked. New obligation, no duplicate to fund it. A READING.
    # -16 on 2026-10-25 (chunk-status, owner ruling D1): the work-cycle close lost "update the build plan Status section" and
    # renumbered. A READING.
    # -318 on 2026-12-24 (cut-session-reflection): the file a session wrote, the episode route, the Stop
    # floor and the session-end synthesis are gone. A CUT.
    # -8 on 2026-12-24 (learnings-cut): nothing blocks on the one-line form any more. A CUT.
    # -5 on 2026-12-25 (untracked-learnings-base): "in the same commit" was false for rules git ignores. A CUT.
    "methodology/reflection.md": 2362,
    # First reading, 2026-09-03, taken at birth: the standing block and the
    # forward notes, moved verbatim out of `reflection.md` (D2) so the learning
    # loop's guide is about the learning loop. On-demand class: a reading, no
    # ceiling.
    # +112 on 2026-09-25 (review-friction, the Stop verdict deferral): one
    # paragraph under the Clear line saying what a DO NOT CLEAR turn defers,
    # that only the closing line counts, and what misusing the label costs —
    # the gate now reads the verdict, so its readers are owed the rule. A
    # READING, no ceiling.
    # +275 on 2026-09-27 (clear-verdict-coherence): the Clear line gains "only
    # `RUNNING` may say `DO NOT CLEAR`" with its reason, `YOUR TURN` states it is
    # always `SAFE TO CLEAR`, the precedence rule gains its exception (work a
    # clear would kill), and the Stop-hook paragraph names the gate that refuses
    # the pair; the "outstanding" paragraph scopes `YOUR TURN` to work a clear
    # leaves alone, and the wrong-label list gains the pair. The guide had
    # taught the pair it now forbids. A READING, no ceiling.
    # -158 on 2026-09-28 (opus-55-w4): the live-review deadline paragraph points
    # at `MIN_PRICED_SAMPLE` instead of copying its value (B-34); the "just go"
    # shade and the hard stop that read as licences to end the turn rewritten
    # (B-9, B-35). A CUT.
    # +55 on 2026-09-30 (sibling-hook-perf): the verdict paragraph says a
    # process running on its own is no reason for `DO NOT CLEAR`, since a clear
    # ends the conversation and not the process. Consumers closed `YOUR TURN` +
    # `DO NOT CLEAR` over exactly that belief, and the gate refused them nine
    # times (#932). A READING, no ceiling.
    # +57 on 2026-10-28 (block-append, #1095): one sentence on answering a
    # Stop block — add only what its items ask, and write a close again only
    # when the one above is now wrong. Every blocked turn in the 3.8.0-dev
    # survey re-wrote its whole close; the guide said nothing on it, and the
    # hook's block now does. A READING, no ceiling.
    # +101 on 2026-10-29 (clear-gate-telemetry, owner ruling): `YOUR TURN` may
    # close on `DO NOT CLEAR` beside work a clear would kill, which the hook
    # observes (a background task, a live review). The Clear line, the
    # precedence rule, the Stop-hook paragraph, the outstanding paragraph and
    # the wrong-label list each now say when the pair stands and what the hook
    # cannot see. In the 3.8.0-dev survey 7 of 10 refusals were this pair with
    # live work, a relabel and nothing more. A READING, no ceiling.
    # +50 on 2026-11-10 (audit-guidance, #1131, owner ruling): the close is one line, and a turn
    # that needs the user restates its asks just above it. The three-paragraph shape and `STATE`
    # went; the asks rule and its example are the growth. A READING, no ceiling.
    # -7 on 2026-11-11 (pr-reviewer-fold Chunk 03): "a `/prawduct:pr` reviewer still running" left
    # the outstanding-work list; there is no such reviewer. A READING.
    # +98 on 2026-11-11 (asks-last, owner ruling): the asks move from just above the close to
    # after it, under the fixed `**Needs you:**` header, so they are the last thing the reader
    # sees; the close's reason may no longer point at them by position, and the Stop-hook
    # paragraph says the verdict is then read from the line before the header. A READING.
    # +45 the same day (asks-last follow-up, confirmed by the owner 2026-11-11): "Answering a block" says a turn that
    # ended with asks ends its answer with them again, unchanged, after any re-written close; the
    # Stop-hook paragraph names the `close-pointer` record of a reason pointing "above". A READING.
    # +4 on 2026-11-11 (asks-last review round): the header is read only outside a code fence, and the
    # guide says so instead of "exactly". A READING.
    # +98 on 2026-11-18 (#1190, owner rulings that day): a clear stops no background agent, so
    # "kill" is defined as losing the result, and the delegate paragraph names what the forward notes
    # must carry to make an in-flight delegate clearable (what it is working on and why, where its
    # result lands, what integration it owes) instead of claiming the delegate dies. +4 the same
    # day (review round): the Precedence parenthetical points at that rule instead of restating
    # a second criterion for it. +7 more (verify round): the Stop-hook paragraph says background
    # work passes the clear-verdict check only while the forward notes are empty, as the hook now
    # computes it. A READING.
    # +59 on 2026-11-25 (#1238, owner ruling that day): the forward-notes section says notes stay
    # in each handoff, marked inherited, until a session writes its own, which replaces them, so the
    # writer carries forward what still applies, and that "nothing beyond the plan" ends them — the
    # lifetime rule the boundary now enforces. A READING.
    # +48 on 2026-11-29 (owner ruling that day, clear-verdict-reminder): the delegate paragraph says
    # the close names the record in its `SAFE TO CLEAR`, the owner's "the agent should say so", and
    # the Stop-hook paragraph says a firing over nothing at risk adds an advisory that a clear is
    # safe. A DECLARED RAISE on an on-demand guide; the digest's half of the same rule was paid in place.
    # +52 on 2026-12-02 (question-framing): the `**Needs you:**` paragraph says that where the
    # asks take understanding the framing line goes under the last one, and points at
    # `/prawduct:methodology principles` § Agent Stance; the example block shows the line.
    # A READING.
    # -22 on 2026-12-03 (question-framing Chunk 02, owner ruling "judgment not labels"): the
    # framing line and its pointer sentence became one shorter sentence, the example's line
    # went, and its second ask gained the reason a reader decides on; the asks paragraph's
    # framing sentence became a bare pointer at the rule's home (review rev-20261203T134533Z,
    # a restatement no test pinned). A READING.
    # +71 on 2026-12-03 (question-framing Chunk 03, owner ruling "asks: the recommendation
    # visible"): the asks paragraph says how an ask is laid out (decision bold, *Recommend …*
    # in an indented paragraph under it, one line when plain) and why it opens on *Recommend*;
    # the example shows both forms. A DECLARED RAISE on an on-demand guide; the digest's half
    # was paid in place. A READING.
    # +29 on 2026-12-03 (question-framing Chunk 03 review rev-20261203T141543Z, R-1): the
    # recommendation is laid out only where there is one, and an ask with no choice in it
    # carries none, so the layout never asks for an invented recommendation. A READING.
    # +374 on 2026-12-04 (#1309, owner rulings that day): a new section, § The stage line —
    # the shape, values, position rule and switch of the line a repo may ask for above the
    # close. It is the spec an outside reader (Draupnir) parses against, so it is not cut to
    # fund it. A DECLARED RAISE on an on-demand guide; the digest carries none of it, because
    # only a repo with the switch on is told, through its briefing. A READING.
    # +47 the same day (#1309 Chunk 02): the section's last sentence says the Stop hook
    # measures the stated stage against what it observes and an advisory reports the
    # result, so the guide no longer reads "nothing blocks on it" as "nothing reads it".
    # A READING.
    # -56 on 2026-12-24 (cut-session-reflection): no gate grades a reflection, and `critic` no longer
    # covers one. A CUT.
    # -14 on 2026-12-24 (preference-rows-decide): a known next PR is no longer a reason to hand the turn
    # back. A CUT.
    # +21 the same day (learnings-cut), DECLARED: that cut also let a repo that must ask for a PR close
    # `COMPLETE` with one owed, and left an allowed merge reading as outward-facing. One clause each.
    "methodology/session-hygiene.md": 4154,
    # First reading, 2026-08-21, taken at birth: a new on-demand guide, so it
    # joins the class above — a READING, no ceiling. `test_every_methodology_guide_is_accounted_for`
    # requires the entry; the decision block above this
    # dict is why it is not a ceiling. This guide is the cheap destination that
    # policy exists to protect: its whole cost is paid by a session that opens
    # it, and the reason it exists at all is that `building.md` could not hold
    # the content at any price.
    #
    # The first draft was 1041 and tripped `test_no_suite_total_claims` by
    # quoting the shape it was warning about — the measured pass counts of three
    # contended runs. Restated relationally (three different totals, none more
    # than about half of what the suite collects, all exiting 0), which costs 15
    # tokens and keeps the evidence: the numbers were never the point, the
    # divergence was.
    #
    # -3 in the same chunk's fix pass: the briefing-cost paragraph said the cost
    # "is a real constraint today", a time-anchor in durable prose against a
    # figure an open backlog item exists to move. Restated as the condition
    # ("while that is what one costs"), which is what stays true either way.
    #
    # 1053 -> 1415 on 2026-08-21, and NOT paid for in place: the guide answered
    # how to delegate well and never whether to delegate at all (owner review at
    # the plan's post-Chunk-01 checkpoint — it "leaps right into the weeds").
    # R18 and its ruling are in the discovery artifact. The addition is a
    # `## When to delegate` section leading the guide: the default, the cases
    # that override it, the cases that defeat it, the route to the project's own
    # policy, and the qualifier that a fanned-out plan is only faster once each
    # delegate's verification is bounded.
    #
    # No trim was owed and none was invented. This is an on-demand guide — a
    # READING, no ceiling — and the decision block above this dict says why:
    # growth here is the CHEAP growth, paid only by a session that opens the
    # file, and pricing the cheap destination inverts the incentive that put
    # this content outside `building.md` in the first place. What was paid in
    # place is the ~14 tokens of duplication the addition created: the
    # Considerations list asked "is briefing this delegate cheaper than doing
    # the work inline?", which the new section now answers as a decision rather
    # than re-asks as a question.
    #
    # +4 in the same pass, from a self-scrub the review did not have to catch:
    # the preamble promised "states the goal and supplies the considerations"
    # one screen above a section that states a RULE, so the guide contradicted
    # itself about its own nature — and the title still named only what a
    # delegate verifies, after the "when" became what leads the file.
    # +7 on 2026-08-21 (Chunk 02): "Record it either way" had no destination
    # until this chunk gave the decision one, so the guide now names the plan's
    # `partition:` field. Without it the guide asks for a record and leaves the
    # reader to invent where it goes, which is the gap between encouraged and
    # recorded that the chunk exists to close.
    # +44 on 2026-08-21 (Chunk 03): the unattributable-green anti-pattern had a
    # tell and no remedy, so a coordinator who caught themselves doing it had
    # nowhere to go — the record could not say a run was degraded. Now it can,
    # and the bullet names the flag that says so. Paid at the on-demand
    # destination for the same reason the entries above are: growth here is
    # read only by a session that opens the file.
    # +61 on 2026-08-21 (Chunk 04's cumulative, R-9 + R-13). Two fixes, both
    # about this file telling the truth about itself. R-9: the header promised
    # "nothing here names a command, a marker, a tier or a runner" while the
    # unattributable-green bullet four sections down names
    # `test-evidence record --degraded` — correctly, and pinned there by test.
    # The rule the tests actually encode is narrower than the sentence was:
    # no CONSUMER's runner, markers or a tier of prawduct's invention, while
    # prawduct's own commands are in bounds by ruling 9. The claim is relational
    # now, so it states the rule that holds. R-13: the brief contract is the
    # point where a verification ceiling is actually written, and it did not
    # reach for the `Delegate verification` row a project may already have
    # ratified — so a coordinator could invent a ceiling beside the owner's,
    # which is the retyping the whole feature exists to end. Reading, not
    # ceiling: growth here is paid by the session that opens the file.
    # +936 on 2026-08-21: the ad-hoc trigger — a tangent raised mid-chunk, or
    # work the agent was about to backlog — arrives when no partition was ever
    # drawn, so none of the plan-time framing above reaches it. What the section
    # adds is the three-way decision and its policy dial, the four-paths
    # requirements bar, the brief written into the worktree as the dispatch
    # record, the reapability bound, and six anti-patterns with tells. It is a
    # READING for exactly the reason stated above, and this is the growth that
    # rule was written for: nobody pays it who is not already about to delegate
    # a tangent. Two costs were cut rather than written — the diagnosis of WHY
    # scoping a tangent is expensive lives in the discovery artifact and reaches
    # the reader here as one anti-pattern tell, and two considerations that
    # restated rules stated a paragraph earlier were dropped rather than shipped
    # as a list that looks longer than it is.
    # +231 on 2026-08-22 (Chunk 04's cumulative, R-5 and R-13): the doctrine
    # named the brief and its path but never its writer or its moment, and the
    # mechanics file it defers to documents only harness-created isolation —
    # a tree the dispatcher cannot name before dispatch. So under the one
    # documented shape the brief had no author and the advisory that keys on it
    # was inert by construction. The section now says the coordinator creates
    # the worktree, writes the brief, then dispatches; and that reaping ends
    # with the worktree, because a brief left in a reused checkout raises a
    # delegate advisory about work nobody delegated. A READING, so the cost is
    # paid only by a session already about to delegate a tangent.
    # +68 on 2026-09-01 (#300): the anti-pattern half of the same rule -- the
    # Done taken on faith, with the tell that makes it fire (you accepted a
    # completion report on a removal or a sweep without re-deriving it). Not
    # funded by a cut here and deliberately so: this is the on-demand class, its
    # cost is paid only by a session that opens it, and the paired statement in
    # building.md WAS paid for in place against that file's ceiling. An
    # anti-pattern list is the shape a dispatcher scans at dispatch time, which
    # is the moment this rule has to fire.
    # -4 on 2026-09-03 (learnings-v2-docs Chunk 04 resolutions): the clear-verdict
    # pointer names `session-hygiene` instead of a section of reflection.md. A CUT.
    # +14 on 2026-09-28 (opus-55-w4): a delegate's Done on a sweep now ARRIVES
    # with its evidence, so the brief's return clause asks for it (B-12), and the
    # ownership bullet names the budgets the delegate's files sit under (a W3
    # delegate met its ceilings only as red tests). Mostly paid in place by
    # cutting two incident stories (B-33); the rest is a RAISE, on-demand class.
    # +82 on 2026-10-10 (#221/#791): the ad-hoc dispatch shape was wrong, not
    # wordy. A worktree the coordinator creates and points a delegate at does
    # not hold (the harness keeps no Bash `cd` between calls, and skills fork in
    # the session's directory), so the paragraph now says to dispatch with
    # isolation, where the brief goes, and WHY the pointed-at shape fails — the
    # reason is what stops it being restored. A RAISE, on-demand class: paid
    # only by a session already about to delegate.
    # +39 on 2026-10-21 (backlog-burndown): the worktree is cut from the default
    # branch, not the coordinator's, so a gitflow delegate resets onto the
    # integration branch first; ten delegates built against v3.7.1 without it. A
    # RAISE, on-demand class: paid only by a session about to delegate.
    # -1 on 2026-10-22 (git-hygiene): reaping now names `git-tidy --reap`, paid in
    # place by tightening the reaping paragraph's own next sentence.
    # +23 on 2026-10-24 (work-unit binding): the scratch-worktree-is-unbound sentence replaces
    # the clause describing `prawduct-hook`'s refusal of `.prawduct/` writes; the rule is now
    # a property of the binding, not a refusal list. A READING, on-demand class.
    # -27 on 2026-10-25 (chunk-status, owner ruling D1): "it builds, you govern" is stated once, where the coordinator's role is,
    # and the dispatch paragraph points at it; the governing-delegate tell no longer
    # names a Status box. A READING.
    # -83 on 2026-11-10 (#1133): the owner-approved draft now leads the guide and
    # the rest is reference beneath it. Paid by cutting what the draft states or
    # contradicts: the "you choose the mechanism" preamble, the stay-serial list,
    # the brief-costs-more anti-pattern, "who integrates — you", and the ad-hoc
    # section's restated dispatch mechanics (one dispatch section now serves both
    # triggers). The model-and-effort section and two anti-patterns are new.
    # +43 the same day, from the boundary review: the guide told every delegate to stay on its
    # scratch branch and also asked for the integrator's heavy run to land on the integration
    # branch, which a scratch branch cannot do. It now says the integrator switches its worktree
    # onto that branch, and why. A READING.
    # -4 on 2026-11-11 (pr-reviewer-fold Chunk 03): the reviewer-dispatch sentence names the
    # Critic's skill alone. A READING.
    # +14 on 2026-11-18 (#1190): the reaping paragraph's pointer says the clear verdict's home also
    # says what the forward notes must carry about a delegate, which the delegating agent writes. A READING.
    # +52 on 2026-11-22 (#1210): the ownership-boundary bullet names a per-delegate scratch
    # subdirectory, and the anti-patterns gain its tell. Parallel delegates sharing session scratch
    # overwrote each other's mutation-check backups; no existing clause covered it, so nothing was
    # cut to pay. A READING.
    # +55 on 2026-11-22 (owner ruling, owner-rulings.md): the verification-ceiling bullet names the
    # whole-tree guard class, and the anti-patterns gain its tell. Two delegates' narrow ceilings
    # missed a whole-tree guard in one batch, and tests.md's learning alone was a recall miss both
    # times; no existing clause covered it, so nothing was cut to pay. A READING.
    # +32 on 2026-11-22 (same scope, Critic round on a04758d4): the ceiling bullet says the row sets
    # the narrow run and the guards are added either way (a narrow ratified row otherwise dropped
    # them), and describes the class by property instead of this repo's guard names. A READING.
    # +7 on 2026-11-23 (chunk-plan-order, native review of the boundary round): "What to return"
    # asks a removal or sweep for the files it touched. building.md cut that list on 2026-11-22
    # because this file owned it, and this file never did. It is added here, the owning item.
    # A READING.
    # +24 on 2026-11-26 (fork-project-dir, #1253): beside "a skill forks in the session's own
    # directory", the one sentence saying a delegate in another repository passes `--project-dir`
    # to each `/prawduct:*` skill. No clause here covered it, so nothing was cut. A READING.
    # +20 on 2026-11-26 (fork-project-dir Critic round, #1253), DECLARED: the --project-dir sentence names
    # the forked skills and every hook call the delegate runs itself, not 'each /prawduct:* skill' (R-4/R-5).

    # -1 on 2026-12-24 (cut-session-reflection). A CUT.
    "methodology/delegation.md": 3051,
}


@pytest.mark.parametrize("rel_path", sorted(LAST_MEASURED_TOKENS))
def test_recorded_token_count_matches_the_file(rel_path):
    """A budgeted file's recorded size is the file's actual size.

    Fails the moment a budgeted file changes without its reading being updated,
    and the message carries the number to write — so the figure is never
    re-derived by hand, copied from an adjacent line, or predicted.
    """
    actual = estimate_tokens(read_file(rel_path))
    expected = LAST_MEASURED_TOKENS[rel_path]
    assert actual == expected, (
        f"{rel_path} is ~{actual} tokens; LAST_MEASURED_TOKENS says {expected}. "
        f"Update the entry to {actual} (and say in that file's budget comment "
        f"what paid for the change — the ceiling is not a budget to spend)."
    )


# =============================================================================
# The always-injected footprint
# =============================================================================

#: What a session pays BEFORE it does any work, grouped by session shape.
#:
#: **Why a total, when every one of these files could have its own ceiling.**
#: A per-file ceiling cannot see a NEW file. A digest variant added to save
#: tokens in one repo shape can put ~900 of them into every session of that
#: shape with every per-file assertion in this module still green, because none
#: of them watches the SET. That is the defect this total exists to catch, and
#: `test_every_injectable_digest_is_budgeted` below is the half that catches it
#: -- the numbers here only catch growth in files already known.
#:
#: **Why membership is by LOAD EVENT rather than by importance.** Ranking these
#: files against each other needs a weight nobody can derive, and a weighted
#: score would not have caught the defect above either. Grouping by *when the
#: cost is paid* needs no weight: frequency IS the weight, and it is readable
#: out of `hooks/digest.py` rather than assigned by opinion. These two shapes
#: are the unavoidable tier -- paid every session, no opt-out, before the first
#: useful token. The per-dispatch tier (the subagent briefing, the reviewer
#: payload x N reviewers) is deliberately NOT here: it is larger by two orders
#: of magnitude and owned by its own backlog item, and folding it in would let
#: a win there hide growth here.
#:
#: This generalizes `artifacts/nonfunctional-requirements.md` § Direction --
#: "unit-cost is the reviewer's payload, what a mode must load, per-mode and
#: reducible" -- from reviewer payloads to every injected surface.
INJECTED_SESSION_SHAPES = {
    # A framework-repo session: the always-loaded CLAUDE.md, the AGENTS.md it
    # imports (the contract, since #942), plus the one digest `hooks/digest.py`
    # emits for every governed repo.
    "framework": ("CLAUDE.md", "AGENTS.md", "methodology/session-digest.md"),
    # A product session: the thin governance anchor `migrate_plugin` writes into
    # a governed repo's CLAUDE.md, plus the full digest every product receives.
    "product": ("<STATIC_ANCHOR>", "methodology/session-digest.md"),
}

#: The actual total per shape, as last measured -- the reading, not the ceiling.
#: Same contract as LAST_MEASURED_TOKENS: the assertion's message carries the
#: number to write, so a figure is never re-derived by hand or copied forward.
LAST_MEASURED_INJECTED_TOKENS = {
    # First reading, 2026-08-19, taken with the ceilings below.
    # framework 3455 -> 3315: the framework repo stopped receiving a digest
    # variant of its own and now takes the same one every product does, paid
    # for by trimming CLAUDE.md (-1188) to what that digest does not state --
    # its principles roster, its commit conventions, and the restatements of
    # rules the digest already carries. A CUT at the source of the duplication,
    # not a relocation: no prose moved between two members of this set. The
    # digest then gave back 18 more: the no-attribution rule regained the
    # clause stating it outranks a contrary harness default -- which only
    # CLAUDE.md had carried -- paid for in place by dropping a sentence that
    # restated "never blind-append" two lines after it was said.
    #
    # product 2256 -> 2238: the SAME digest trim, and the only reason this
    # entry moved. The digest is a member of BOTH shapes while CLAUDE.md is a
    # member of one, so a digest edit lands on every reading here and a
    # CLAUDE.md edit lands on one. An edit that updated only the shape being
    # worked on is what this pin caught.
    #
    # +5 on both shapes, 2026-08-19: the disposition labels became
    # `RUNNING`/`YOUR TURN`/`COMPLETE` on one axis (what produces the next turn)
    # and the findings-only clear rule landed. That is ~113 tokens of new rule
    # funded almost entirely IN PLACE -- the size/type table the digest restated
    # from `building.md`, a worked example of the stale-count rule, the stance
    # preamble's second argument for its own first sentence, and four
    # explanations of rules the same bullet had already stated. Net +5 is what
    # the trim could not reach; both ceilings still hold.
    #
    # -3 on both shapes, 2026-08-19 (#687): the standing block's CLEAR line
    # gained the binding it never had. The in-flight rule bound only the
    # DISPOSITION line, so `RUNNING` beside `SAFE TO CLEAR` was emittable --
    # and this repo emitted it three times with a Critic review live. A live
    # review now moves the verdict, and its copy carries a computed deadline
    # rather than only a reason, because the reader about to step away is
    # asking by WHEN to check back.
    #
    # Paid for in place and past the addition, by cutting a CLASS rather than
    # words: three section headings carried a parenthetical restating a fact
    # the preamble or their own body already stated -- `## Principles (apply
    # with judgment, not mechanically)` is verbatim the opening sentence,
    # `## Read on demand (plugin skills -- the full guides ship in the plugin)`
    # is the rest of it, and `## Enforcement (this is what makes governance
    # stick)` is the claim its two sentences go on to make. `(stance)` on the
    # fourth heading is a LABEL, not a restatement, and stays.
    #
    # +3 on both shapes, 2026-08-19 (Critic R-7): the deadline recipe told the
    # agent to compute an expected total and forbade a constant, while naming
    # no branch for the case where the ledger cannot price one — and the ledger
    # is gitignored, so it is EMPTY in every fresh clone and every newly
    # onboarded product. The digest now says "expected when priceable"; the
    # full rule (report elapsed and the roster, name the expectation
    # unavailable, and why a one-sample median is a missing number rather than
    # a small one) lives in `reflection.md`, which is the split this bullet
    # already uses. Three tokens rather than the eight a fuller phrasing cost:
    # the first draft spelled out "where the ledger can price one" and broke
    # the ceiling, which is the ceiling doing its job.
    #
    # +1 on `framework` only, 2026-08-19 (Critic R-8): CLAUDE.md was the FOURTH
    # member of the class three earlier commits narrowed — a surface asserting
    # the marker's guarantee without the *bare*-invocation qualifier. It sat
    # outside the earlier sweeps because those bounded the class by CONTAINER
    # (`plugin/**`) rather than by PROPERTY, and this file is at the repo root.
    # Closed by dropping the mechanism clause rather than qualifying it — the
    # sentence is already a pointer to `SKILL.md`, which owns the fact, so
    # restating it precisely would have been a more accurate second home. One
    # token is what a pointer costs over a claim.
    #
    # framework 3321 -> 3310, product 2243 -> 2236 (2026-08-21). `delegation`
    # joins both always-injected ROSTERS — the name only, never a rule: a
    # roster that omits a live topic is a false statement of fact on the one
    # surface an agent reads before it opens anything, and it is also the only
    # surface reaching an agent that opens no guide at all. The ruled-out thing
    # was a delegation *line* (guidance, priced every session forever); listing
    # the topic is not that, and the owner ruled for the listing.
    #
    # PAID FOR past the addition, by a class in each member. CLAUDE.md's guide
    # roster carried a per-topic when-to-read gloss ("before exploring a
    # problem", "before designing artifacts or a build plan") that
    # `skills/methodology/SKILL.md` owns and states more fully for all seven
    # topics — CLAUDE.md was restating three of them, and adding the sixth
    # guide would have meant writing a fourth. The digest's reader line said
    # "overview and the guide reader: pass a topic to open it" and then
    # demonstrated the form on the next line; the demonstration is the whole
    # instruction, so the sentence explaining it went.
    #
    # The ceilings are deliberately NOT ratcheted with this cut, which departs
    # from the standing slack-is-a-loan rule and says so rather than doing it
    # silently: the owner's ruling was explicitly "start this way and dogfood,
    # and promote to more tokens in CLAUDE.md if we need to". The headroom is
    # reserved for that promotion, and the load-bearing assumption it would
    # answer is recorded in `build-plan-delegation.md`'s Requirements
    # Confidence.
    # framework 3310 -> 3343, product 2236 -> 2269 (2026-08-21). Both shapes
    # move by the same +33, because every token of this change is in the digest.
    # Three edits. Stated as WORD deltas with the token figure derived, because
    # `estimate_tokens` truncates and per-string token deltas therefore do not
    # sum to the file's: the words do, and 1519 -> 1544 is the whole change.
    #
    #   trim across the two boundary bullets        -17 words   -22
    #   the standing block accounts for a delegate   +9 words   +12
    #   the mid-chunk tangent trigger               +33 words   +43
    #
    # THIS TABLE IS NOT THE ONLY BUDGET ON THE DIGEST, and that is the lesson
    # of this entry rather than any figure in it. `session-digest.md` is emitted
    # as SessionStart `additionalContext`, which Claude Code spills to a file
    # above 10,000 CHARACTERS — a hard harness threshold, pinned by
    # `tests/test_plugin_methodology_digest.py`'s two inline-limit assertions
    # and raisable by nobody. It had 216 characters free at this branch point;
    # this change wanted 228, and the first draft went 12 over while every
    # assertion in THIS module was green. The two budgets lived in two modules
    # with no reference between them, so a careful token accounting here could
    # not see the wall it was walking into. Check both. When the character
    # limit binds, the ceilings below are irrelevant — a ratchet is policy and
    # can be declared past, and 10,000 cannot.
    # THE TRIM IS REPORTED, NOT ASSUMED, and it came in under what the two
    # edits needed — which was the plan's stated assumption and is now a
    # number. What it recovered was one CLASS, not a rewrap (a word-count
    # estimator returns nothing for rewrapping): prohibitions restating what
    # the same bullet already requires positively. "Burying, padding or
    # collapsing it fail alike" forbade three things the bullet had already
    # required — "last, after every other word" is the anti-burying rule and
    # "three **separate paragraphs**" is the anti-collapsing one — so only
    # padding and the reason ("the bottom is all they read") survived, folded
    # into the opener. Same class in the handoff bullet's consequence clauses,
    # and `COMPLETE`'s gloss, which said "a blank slate" and "no next action to
    # propose" for one idea. This is an IN-PLACE dedup, the only kind that is
    # honest here: funding a digest cut against an on-demand guide is a
    # deletion for the reader who never opens one, and that reader is the whole
    # reason this surface exists (`learnings.md`, and the plan's `architecture`
    # disposition).
    #
    # The +12 was MANDATORY at any budget: the bullet said an unread background
    # agent is `RUNNING`, never `COMPLETE`, and said nothing about the clear
    # verdict, so an injected rule would otherwise have contradicted the feature
    # it now carries. Sought as a rewording and found one — the findings-only
    # sentence already said "not `SAFE TO CLEAR` until it is on disk", so the
    # delegate joins that clause instead of opening a second one.
    #
    # The +43 is a DECISION and the ceilings below are raised for it. It buys
    # the one moment nothing else in this plan reaches: a tangent arriving
    # mid-chunk, which an agent otherwise resolves silently by doing it inline
    # or dropping it. The backlog-skill prompt covers the second moment only,
    # and only when the instinct was already to file something. The
    # ready-to-build qualifier is load-bearing rather than decorative: an
    # unbounded prompt on a surface with no opt-out is the defensive-asking
    # failure this feature's own discovery names as its live risk, and the
    # qualifier is the same bar the backlog prompt fires on, so the two
    # triggers state one rule instead of two. Five of the 33 words are the
    # `Delegation: off` escape, which is not decoration either: this bullet
    # INSTRUCTS, and without the escape it would have an agent proposing
    # delegation in a repo whose preferences disabled it — the digest overriding
    # a project preference on the one surface that cannot be opted out of. It is
    # also the form the two neighbouring policy bullets already use, naming the
    # governing row inline rather than behind the pointer.
    # framework 3343 -> 3159, product 2269 -> 2085 on 2026-09-01 (#630): the
    # digest's stance block was RELOCATED, not cut. Its nine checkable bars now
    # live in `docs/principles.md` § Agent Stance -- reachable by the pointer the
    # block already carried and by `/prawduct:methodology principles` -- while
    # the digest keeps the lead position (the expert take leads, compliance
    # second) and the roster of nine names. That split is the classification
    # #630 asks for, applied to the one section where it is unambiguous: the
    # LEAD is what a thin-anchor repo is wrong without, and the bars are a
    # lookup a reader consults once they are checking themselves against one.
    # The obligations that the bars used to carry alone are separately being
    # attached to the checkpoints an agent already hits (#298), which is what
    # makes this relocation safe rather than a quiet demotion.
    #
    # THE CEILINGS ARE DELIBERATELY NOT RATCHETED IN THIS COMMIT, and this is
    # the declaration that stops the slack being a silent loan: #298's
    # `CLAUDE.md` line spends part of this relief, and the ratchet lands with it
    # in the next commit, at one over the reading it leaves. Ratcheting here
    # would have forced that commit to RAISE a ceiling to make room for an
    # addition this one had already paid for -- the accounting reading exactly
    # backwards from what happened.
    # framework 3159 -> 3197 on 2026-09-01 (#298): CLAUDE.md's Before-Building
    # check gained a fourth question -- "should it be built as asked?", leading
    # with the expert take. Charged to `framework` alone, since `product` takes
    # the static anchor rather than this file. SPENT OUT OF #630's RELIEF, in
    # the commit that relief's own entry above named: the two commits net to
    # framework 3343 -> 3197 and product 2269 -> 2085, and no ceiling was
    # raised at any point.
    #
    # Why this line is worth a surface with no opt-out. The check already fired
    # at the right moment and asked the right three questions -- and all three
    # are about the WORK, so an agent could answer them completely and never
    # form a view on whether the work should happen. That is the gap: the most
    # expensive failure available here is building the wrong thing well, and it
    # is invisible to a check that only interrogates scope.
    #
    # framework 3197 -> 3218, product 2085 -> 2095 on 2026-09-07
    # (upstream-report-bug): A DECLARED RAISE, and the smallest true one I could
    # write. Both members carried a sentence about `/prawduct:report-bug` that
    # the same commit made FALSE. The digest said the skill "routes upstream or
    # to this product's backlog, and is inert when neither is configured" --
    # three claims, all now wrong: it files an issue, it never captures locally
    # (submit-or-nothing), and nothing is configured. CLAUDE.md said upstream
    # reports arrive in `incoming-bugs/`; they arrive as issues, and that
    # directory now holds only pre-cutover ones.
    #
    # NOT PAID IN PLACE, and the reason is the rule rather than an exemption.
    # There is no duplication between these two members to cut -- the last three
    # entries above already spent it -- and the standing rule's other branch is
    # to trim whichever clause is least defended, which is how a correction gets
    # funded by deleting something nobody was watching. So: declared.
    #
    # What the 10 tokens on EVERY governed session buy (the product delta, the
    # one that compounds): the digest sentence is the only place a model learns
    # this skill exists, and the old one told it the channel was inert unless
    # configured -- which is a reason not to reach for it. A routing line that
    # routes nowhere costs more than it saves. The two clauses that remain are
    # the two a reader needs to decide whether to reach for it at all: it files
    # upstream, and it will show them the bytes before anything leaves. The
    # recomposition clause was drafted and cut -- the skill carries it, and a
    # reader who has not invoked it does not need it.
    #
    # The framework delta is 11 more, all CLAUDE.md, and it is a correction of
    # the same falsified fact in the one file that is not shared.
    #
    # Character budget checked FIRST, as the note in the ceiling table below
    # says to: the digest is at 9129 of its 9500-character budget, so the
    # characters were there before this arithmetic was done.
    # framework 3218 -> 3211, 2026-09-08 (upstream-intake-repoint): the product-
    # feedback row stopped naming the retired drop-box and stopped restating the
    # intake query, which has homes in the design and in the report-bug skill. A
    # CUT at the duplication, not a relocation -- the row now points at both and
    # states neither, and the 7 tokens are a return rather than headroom banked.
    #
    # product 2095 -> 2091 on 2026-09-10 (plugin-absent-governance-anchor), and
    # `framework` does not move because the static anchor is not one of its
    # members -- the CLAUDE.md-edit case in reverse. The anchor gained the notice
    # a plugin-less clone needs -- that `/prawduct:*` being unavailable means
    # governance is OFF, and the one command that ends it -- and came out SMALLER
    # than it went in.
    #
    # The +76 the notice cost was funded IN PLACE, and by cutting restatements
    # rather than words: the marker restated the version-free rule that the block
    # comment above it already owns (and that no session pays for); the opening
    # paragraph said "lives in the plugin" and "never copied into this repo",
    # which are one fact; and the enforcement paragraph closed by restating "no
    # hook and no gate" two paragraphs after the new check says "no Stop gate, no
    # Critic, nothing below enforced". The conditional in its heading is what
    # carries that fact now, so the sentence was a third copy.
    # 2026-09-02 (learnings-v2 chunk 05): CLAUDE.md repointed four learnings references
    # at .claude/rules/learnings/; paid by dropping the lookup-skill mention and the
    # "read learnings.md" instruction (the harness loads the rules now).
    # framework 3194 -> 3192, product 2085 -> 2083 on 2026-09-02
    # (learnings-v2-delete chunk 02): the digest's read-on-demand line stopped
    # listing the lookup skill, which is deleted. Charged to both shapes
    # because the digest is a member of both. A CUT with no addition anywhere in
    # either shape, and the ceilings below move by the same -2.
    # framework 3194 -> 3215, product 2085 -> 2102 on 2026-09-02 (#685): the
    # digest's Enforcement section stated a predicate that stopped being true.
    # Reflection no longer keys on an active build plan — it keys on "did this
    # session change judgeable code" — and it grades a shape rather than a
    # character count. Both halves are here rather than only the first, and that
    # is the whole spend: a repo whose CLAUDE.md is only the governance anchor
    # learns what satisfies the gate here or at a blocker, and a blocked turn
    # costs orders of magnitude more than ~17 tokens a session. The blocker
    # names the missing lines itself, so this is the cheaper of the two teachers,
    # not a second copy of it.
    # MERGED 2026-09-02: Chunk 02's cut and Chunk 03's raise landed together;
    # the number below is the measured merge (B's delta + C's delta), not either side.
    # -2 on both, 2026-09-03 (learnings-v2-docs Chunk 01): the standing-block
    # pointer shortened to the new guide's path and the topic list gained
    # `session-hygiene` — net a cut; ceilings ratchet with it.
    # +33 on both, 2026-09-03 (learnings-v2-docs Chunk 02, discovery R10): one
    # bullet — the harness's auto-memory holds no project state or product rules;
    # `.prawduct/` and the rules directory are authoritative. A framework-wide
    # DEFAULT, and this repo's own rule is that such a default lands on the
    # always-injected surface, because a place-once preference does not reach
    # migrated repos. NOT funded by a trim, and the ceilings are RAISED with it
    # (see the ceilings block): the two shortest cuts on the digest were both
    # rules a test pins.
    # +1 on 2026-09-15 (#759 verify round 2): `CLAUDE.md`'s guide roster named five
    # guides while the directory holds six — `session-hygiene.md`, added by this very
    # branch and left out of its own list. One filename is what a roster that was WRONG
    # costs to make right, so the ceiling ratchets with it and nothing is banked.
    # +8 on both, +43 more on `product`, 2026-09-17 (review-stages Chunk 06):
    # review rigor is stage-keyed — a framework-wide default, so it lands on the
    # always-injected surface (the digest, both shapes) and on the thin anchor
    # (`product` only), the two carriers a migrated or thin-anchor repo actually
    # receives. The digest bullet was paid for IN PLACE past most of its cost by
    # cutting a class: the size-scale parenthetical restating the table
    # `building.md` owns and the same sentence points at. The anchor line is a
    # declared raise — it is the only governance text a plugin-less clone ever
    # loads, so nothing in it is duplicated by a surface that reader receives.
    # The digest sits at 9,422 of the 10,000-character wall, checked first.
    # +14 framework / +34 product on 2026-09-19 (#833, review-cost-decision Chunk 02):
    # the digest's copy of "no pre-existing exception" gains its severity bound. The
    # shapes move by different amounts because the PRODUCT shape carries the rule
    # TWICE — the digest (+14, shared by both shapes) and `STATIC_ANCHOR` (+20), which
    # gained the same bound — while the framework shape's other member, `CLAUDE.md`,
    # is unchanged at 1,380. Dilution plays no part: these are absolute deltas.
    # -2 on both shapes, 2026-09-22 (standing-block-closing-section): the standing
    # block became the digest's closing `## Closing the turn` section instead of a
    # bullet partway up "The hardest rules" — the rule says *after every other
    # word*, and the digest had four sections after it. The heading is paid in
    # place from the rule's own restatements: "last," restates "after every other
    # word", and "on one axis" restates "what produces the next turn".
    # +2 on both shapes, 2026-09-27 (clear-verdict-coherence): the digest taught
    # `YOUR TURN` + `DO NOT CLEAR` as a legal pair (its precedence rule plus "a
    # live review is `DO NOT CLEAR`"), and its Enforcement line read as "close on
    # `DO NOT CLEAR` to pass the Stop hook". It now states that only `RUNNING`
    # may say `DO NOT CLEAR`, and gives the precedence rule its exception. Paid
    # mostly in place: the new rule absorbed the findings-only sentence, which
    # stated the same obligation (persist, then `SAFE TO CLEAR`) for two of
    # its cases. The +2 it could not reach is DECLARED on the ceilings below.
    # framework 3280 -> 3134, product 2221 -> 2191 on 2026-09-28 (opus-55-w1,
    # the Opus 5.5 prompt audit's always-on wave). A CUT: the digest's closing
    # section and four bullets were rewritten plainly and carry A-1's
    # take-the-next-step paragraph inside the saving; CLAUDE.md dropped the
    # requirements check the digest's stance lead already states and the
    # compact-preserve list the compact-time digest re-injects.
    # +11 on both, 2026-09-28 (short-plan-tick). A DECLARED RAISE: the digest's
    # tick bullet gains "a short plan's earlier chunks at commit". Without it the
    # bullet contradicts the inference, which reads unticked boxes, and a short
    # plan never infers its boundary review. Owner-confirmed in session.
    # -3 framework on 2026-09-29 (opus-55-w6, the Fable coherence pass): CLAUDE.md's Critic
    # timing sentence now also covers a short plan's single boundary review, in fewer words.
    # 3142 -> 3134, 2202 -> 2194 on 2026-09-30 (sibling-hook-perf): the digest
    # gains one clause (a server or recorder running on its own survives a
    # clear, #932), paid in place by cutting its opening's second sentence,
    # which restated what "Read on demand" says.
    # framework 3134 -> 3108, product 2194 -> 2232 on 2026-10-09 (requirements-
    # alignment w1, owner decision). The digest's rigor paragraph becomes the alignment
    # pass and durable-first mid-build decisions: a new framework-wide default, which the
    # digest is the only surface to carry to onboarded repos. Compressed in place, and a
    # redundant closing-turn clause was dropped, holding the digest's 500-char reserve;
    # the product +38 is DECLARED. The framework session falls because this repo's
    # CLAUDE.md "Before Building" block became a pointer at the digest's text.
    # product 2232 -> 2226 on 2026-10-14 (agents-md-anchor): the anchor moved to
    # AGENTS.md and gained a host-labelled Claude Code line. Paid in place by
    # folding the opening into one clause and the Critic bullet's command into
    # the digest's, which carries it.
    # framework unchanged at 3108 the same day: this repo's contract moved from
    # CLAUDE.md to AGENTS.md and the shape gained AGENTS.md as a member; the
    # import line's cost was paid in place in AGENTS.md's routing sentence.
    # framework 3108 -> 3080, product 2226 -> 2198 on 2026-10-25 (chunk-status, owner
    # ruling D1): the digest's "`## Status` boxes are yours to tick ... the LAST tick
    # disarms the Critic gate" bullet became one sentence naming `plan status` and
    # pointing at planning.md's rule; nothing derives from a tick any more, so there is
    # no timing to teach. Digest 1911 -> 1883 tokens, 9494 -> 9423 characters.
    # framework 3080 -> 3079, product 2198 -> 2197 on 2026-10-29 (clear-gate-telemetry,
    # owner ruling): `YOUR TURN` may hold `DO NOT CLEAR` beside work a clear would
    # kill. Paid in place: "only `RUNNING` may" became "`COMPLETE` never says", and
    # the precedence exception now says when the hold applies instead of sending it
    # to `RUNNING`. Digest 9423 -> 9416 characters.
    # framework 3079 -> 3074, product 2197 -> 2192 on 2026-11-10 (audit-guidance, owner
    # rulings on #1131, #1133, #1135). In: the one-line close with its asks, delegation as
    # the default with the model named and no heavy tests, an owner's ruling written to
    # `.prawduct/owner-rulings.md`, looked-at output shown first, an originated rule marked.
    # Paid in place: the three-paragraph block and `STATE`, the tangent bullet's three-way
    # choice (delegation.md owns it), the handoff bullet's round-trip clause (the cold-cache
    # reason stays), `--merge`'s parenthetical, and "completed plans are archived"
    # (building.md owns it). Digest 9416 -> 9426 characters.
    # framework 3074 -> 3071 on 2026-11-11 (pr-reviewer-fold Chunk 03): AGENTS.md's PR section
    # stops describing a dispatched release-readiness reviewer and its protocol, and the layout
    # paragraph names the Critic protocol alone.
    # framework 3071 -> 3058, product 2192 -> 2179 on 2026-11-11 (asks-last, owner ruling): the
    # closing section's asks sentence now puts the asks after the line under `**Needs you:**`
    # and bars a reason pointing at them. Paid in place, and then some, by the take-the-next-
    # step paragraph's last clause, which restated the three dispositions the next sentence
    # defines, and "last," in the rule's opening, which the asks sentence now qualifies. Digest
    # 9412 -> 9358 characters.
    # framework 3058 -> 3064, product 2179 -> 2185 on 2026-11-18 (#1190, owner rulings): a
    # DECLARED RAISE. The closing section's persist clause now names each running delegate's
    # task and why, replacing "delegate output", which a delegate still running does not have
    # yet. The ruling lands the rule in the digest, the only surface every onboarded repo
    # re-reads. The cut tried first, the live review's deadline derivation, is pinned on every
    # carrier (`test_a_live_review_moves_the_clear_verdict_on_every_carrier`) and stayed.
    # Digest 9475 -> 9506 characters.
    # framework 3064 -> 3053, product 2185 -> 2174 on 2026-11-18 (#686, owner decision
    # 2026-08-19): the principles roster regrouped from six headings into three genera, and
    # three retired principles leave it. A cut, not a relocation: the full text stays where
    # it always lived, in `docs/principles.md`. Digest 9506 -> 9425 characters.
    # Unchanged at 3053 / 2174 on 2026-11-29 (clear-verdict-reminder, owner ruling that day): the
    # closing section's persist clause ends "then say so: `SAFE TO CLEAR`" (the owner's "if the
    # handoff notes are sufficient ... the agent should say so"), and the live-review rule moved
    # after it, behind "but", so it reads as the exception. Paid in place: "whose reason cites"
    # became "citing", "would kill" became "kills", and "also" and "that" were cut.
    # framework 3053 -> 3072, product 2174 -> 2193 on 2026-12-02 (test-proportionality Chunk 01,
    # owner ruling "test proportionality"): a DECLARED RAISE. The "Tests are contracts" rule
    # names the cost rule (one proof per behaviour, runs sized to the change) and points at its
    # one home, building.md Test Discipline, rather than restating it: the digest is the one
    # surface every onboarded repo re-reads, so the rule's name rides here. Paid in part in
    # place: "not after" went, since "alongside" already says it. Digest 9432 -> 9548 characters.
    # framework 3072 -> 3068, product 2193 -> 2189 on 2026-12-02 (question-framing, owner request
    # and ruling that day: "Accept 21 tokens, try to save elsewhere"). The stance block's "frame
    # decisions" bar gains the register-matching clause: each question in product, business or
    # technical terms the reader can judge from, one that takes understanding saying which and
    # offering the others. Stated in full rather than named, because it fires on every question
    # and the principles guide is read on demand. Paid in place, and a little over, by cuts of
    # text another surface states: "each operationalizing a principle" and "with what it
    # forbids" (§ Agent Stance says both of its own bars), the bare `docs/principles.md` path
    # beside the skill route (the route that resolves from a product repo is the one kept), and
    # the report-bug line's account of outbound bytes and approval (the skill's description,
    # listed in every session, carries it). Digest 9548 -> 9510 characters.
    # framework 3068 -> 3064, product 2189 -> 2185 on 2026-12-03 (question-framing Chunks 02-03,
    # owner rulings "judgment not labels" and "asks: the recommendation visible"). The clause
    # says what goes unnamed ("without naming the framing") and the closing section says how an
    # ask is laid out (decision bold, *Recommend …* under it). Paid in place by text that
    # restated a neighbour: "(Principle 23)" (a number that can change, beside a sentence that
    # reads without it), "explicitly" before "flag why", "never reuse" after "single-use", and
    # "legitimately" and "never read a stale file" (the running-it-first instruction says it).
    # framework 3064 -> 3068, product 2185 -> 2189 on 2026-12-03 (parallelize-cheap-work, owner
    # ruling "parallelize cheap-to-redo work"), DECLARED: the roster names Principle 27, which the
    # owner ruled a numbered principle; the roster is the only surface naming every principle each
    # session. Paid in part in place: the delegation rule's examples shrank, since the principle
    # now states the general case; its pinned bar, "ready to build", stays.
    # framework 3068 -> 3060, product 2189 -> 2181 on 2026-12-03 (principles-roster, #1306, owner
    # ruling "principles roster"): the roster drops Living Documentation and Automatic
    # Reflection, retired into Coherent Artifacts and Close the Learning Loop. A cut; it repays
    # the declared +4 above and more.
    # product 2181 -> 2179 on 2026-12-15 (review-gates-repeat-rounds Chunk 05, #1355, owner ruling
    # "yes fix governance language"): the anchor's boundary clause says the merge-boundary review
    # runs everything once per file, in fewer words than "runs everything and is never skipped".
    # framework 3060 -> 2984, product 2179 -> 2149 on 2026-12-24 (cut-session-reflection): the digest's
    # Enforcement paragraph and handoff bullet, and AGENTS.md's Learning Loop, stop describing
    # the session reflection. A cut.
    # framework 2984 -> 2982, product 2149 -> 2147 on 2026-12-24 (preference-rows-decide): opening and merging PRs
    # defers to the preference rows, paid by two glosses in the merge-commit rule. A cut.
    "framework": 2982,
    "product": 2147,
}

#: Ceilings. HARD, like the per-file prose ceilings in this module and
#: unlike the advisory state-file size threshold in
#: `artifacts/nonfunctional-requirements.md` § Direction -- that norm governs
#: `.prawduct/` STATE files, these are shipped instruction payloads. Recorded as
#: a decision (owner ruling 2026-08-19) rather than assumed, because the norm's
#: wording would otherwise read as covering this: an advisory would not have
#: caught the defect above, since nothing was blocked when the set grew.
#:
#: The standing rule is the per-file one: THE NEXT ADDITION TRIMS OR RELOCATES,
#: IT DOES NOT BUMP -- with "relocates" meaning *into a file outside this set*,
#: never between two members, which buys nothing and is banned outright
#: (owner rule 2026-08-05: total footprint is the only number that matters).
INJECTED_FOOTPRINT_CEILINGS = {
    # Ratcheted with the readings they guard (3460 -> 3325, 2260 -> 2248): a
    # ceiling left at its old value after a cut silently re-funds the growth
    # the cut paid for -- the next addition trims or relocates, it does not
    # bump. Ratcheting with every cut is what that rule MEANS here, and it has
    # driven headroom to a token or two rather than to any target figure: the
    # 2026-08-19 entry below left 1 on `framework` and 2 on `product`. So a cut
    # that does NOT ratchet is a departure and has to say why, whatever the
    # resulting headroom happens to be. (This paragraph used to name "~10 by
    # design" as the target; two ratchets had already falsified it, and a
    # 2026-08-21 review reasoned from the stale figure to the wrong conclusion
    # about whether a departure had occurred.)
    #
    # Both shapes carry the digest, so a digest addition is charged twice and
    # both ceilings bind it; only a CLAUDE.md edit is charged to `framework`
    # alone.
    #
    # -3 on both, 2026-08-19: ratcheted with the readings again. The clear-line
    # binding cost less than the heading-parenthetical class that funded it, so
    # both readings landed BELOW where the branch started; leaving the ceilings
    # would have banked that difference as headroom for the next addition,
    # which is the re-funding this comment's first paragraph forbids.
    # 3322 -> 3344, 2245 -> 2270 on 2026-08-21. A DELIBERATE RAISE, +22 and
    # +25, and the first one this table has taken. The ratchet forbids
    # UNDECLARED growth, not declared growth, and this is the declaration: what
    # it bought is the mid-chunk tangent trigger, priced at +43 in the reading
    # above, against 22 tokens of trim and the headroom that was already
    # reserved for it.
    #
    # BEFORE YOU DECLARE THE NEXT ONE: this table is raisable and the digest's
    # other budget is not. It ships as SessionStart `additionalContext`, which
    # Claude Code spills to a file above 10,000 characters
    # (`tests/test_plugin_methodology_digest.py`), and no ruling buys a
    # character past that. This chunk left the digest at 9987 of 10,000 — so a
    # raise declared here is worth nothing unless the characters are there
    # first, and they very nearly were not. Check that limit BEFORE doing this
    # arithmetic, not after.
    #
    # The headroom was reserved on the record, which is why spending it is not
    # this comment's departure. The 2026-08-21 entry above notes the ceilings
    # were deliberately NOT ratcheted with the cut that funded delegation's
    # first digest mention, on the owner's ruling to "start this way and
    # dogfood, and promote to more tokens if we need to". This is that
    # promotion. What exceeds the reservation is the raise, and it is set to
    # exactly one over the reading — zero headroom, so the NEXT addition is
    # back under the standing trim-or-relocate rule with nothing banked.
    #
    # The counter-case, recorded because a raise that only argues for itself is
    # how the next one gets easier: 43 tokens are paid by every session of
    # every governed repo forever, the trigger fires on a judgement the agent
    # makes constantly, and its failure mode — asking defensively every time —
    # is the risk this feature's discovery flags as unprovable in advance. The
    # ready-to-build qualifier bounds it; whether that holds is a thing to
    # watch. Reverting it is a two-line cut, and the mandatory half alone lands
    # UNDER the ceilings this raise replaces — with room to ratchet down rather
    # than up. (Measured, not asserted; the figure is deliberately not written
    # here, because a revert target copied into prose goes stale the next time
    # either shape moves and reads as fact while it is wrong. Drop the bullet
    # and read what the assertion prints.)
    # 3344 -> 3198, 2270 -> 2086 on 2026-09-01 (#630 + #298, ratcheted here
    # because #630 deliberately deferred it one commit rather than force this
    # one to RAISE for an addition the previous commit had already funded).
    # Back to one over the reading -- zero banked, so the next addition is under
    # the standing trim-or-relocate rule with nothing to collect silently.
    #
    # The reserve #630 restored is NOT held here, and that is the point: this
    # table's unit is tokens and it is raisable by declaration, while the
    # reserve is characters against a harness threshold that no ruling buys past
    # (`tests/test_plugin_methodology_digest.py`'s DIGEST_HEADROOM_RESERVE).
    # Banking headroom in a raisable budget would have protected nothing.
    #
    # 3198 -> 3219, 2086 -> 2096 on 2026-09-07 (upstream-report-bug): ratcheted
    # with the declared raise recorded in the reading table above, staying one
    # over the reading with zero banked -- so the next addition meets the
    # standing trim-or-relocate rule with nothing to collect silently.
    #
    # framework 3219 -> 3212 on 2026-09-08 (upstream-intake-repoint): ratcheted
    # with the drop-box cut in the reading table above, which returned 7 tokens
    # and left them collectable here for a commit. That gap is the exact
    # re-funding this comment's first paragraph forbids, and it is easy to make
    # because the cut and the ratchet are two edits and only one of them is
    # where the work is. `product` did not move and neither does its ceiling.
    #
    # INVARIANT, so the next reader does not have to re-derive it from the
    # entries above: each ceiling is EXACTLY one over its reading unless an
    # entry here declares otherwise and says why. Stated as a rule rather than
    # left as a pattern, because a pattern is what this cut broke.
    #
    # 2096 -> 2092 on 2026-09-10, `product` only: ratcheted with the reading, per
    # the invariant above. The anchor's plugin-absent notice was paid for by more
    # trim than it cost, and leaving the ceiling at 2096 would bank that
    # difference as headroom for the next addition -- the re-funding this
    # comment's first paragraph forbids. NOT a declared raise: nothing here grew.
    # RATCHETED 3198 -> 3196, 2086 -> 2084 (2026-09-02): the digest dropped the
    # deleted lookup skill from its read-on-demand line. Both ceilings move by
    # the same -2 as the readings, so the deletion banks nothing.
    # RAISED 3198 -> 3216, 2086 -> 2103 on 2026-09-02 (#685), by declaration
    # and with its reason. The addition is a governance PREDICATE that changed,
    # on the one surface every session receives; there is no version of this
    # section that is both true and free. Paying in place was considered and
    # refused: the two shortest cuts available were the Enforcement section's
    # own "a block names itself" clause (which is the argument for why the
    # digest need not teach anything else) and CLAUDE.md's compact-instruction
    # parentheticals (a different subject, and collateral to this change). One
    # over each reading, so nothing is banked.
    # MERGED 2026-09-02: Chunk 02's cut and Chunk 03's raise landed together;
    # the number below is the measured merge (B's delta + C's delta), not either side.
    # RATCHETED 3214 -> 3212, 2101 -> 2099 (2026-09-03) with the readings.
    # RAISED 3212 -> 3245, 2099 -> 2132 on 2026-09-03 (learnings-v2-docs Chunk 02,
    # R10), by declaration and with its reason: a new framework-wide default
    # (where project memory lives) on the one surface every session receives.
    # One over each reading, so nothing is banked. The digest sits at 9,455 of
    # the 10,000-character wall — checked before this arithmetic, not after.
    # RAISED 3259 -> 3267, 2137 -> 2188 on 2026-09-17 (review-stages Chunk 06),
    # by declaration and with its reason: the stage-keyed review rule on the
    # digest and the anchor. One over each reading, so nothing is banked.
    # RAISED 3267 -> 3281, 2188 -> 2222 on 2026-09-19 (#833, review-cost-decision
    # Chunk 02). A DECLARED raise, which is one of the two legitimate moves when an
    # addition breaches a ceiling — the other is paying in place from genuine
    # duplication, and there is none here: the bound is a NEW obligation, not a
    # restatement. The owner directed the full-reach amendment over a narrower one,
    # and the digest is a required carrier of it. The 500-char emitted RESERVE was
    # deliberately NOT spent: the digest's sentence is written at that surface's
    # compressed register, inside the 9,500-character working budget, so the next
    # framework-wide default still has the room this reserve is held for.
    # RATCHETED 3281 -> 3279, 2222 -> 2220 (2026-09-22) with the readings: the
    # standing-block move landed both below where it started.
    # RAISED 3279 -> 3281, 2220 -> 2222 on 2026-09-27 (clear-verdict-coherence),
    # by declaration and with its reason: the digest itself prescribed the
    # `YOUR TURN` + `DO NOT CLEAR` pair that stranded readers in every governed
    # repo, and the one surface every session reads is where the correction is
    # owed. Paid in place first (see the reading's entry); the 500-char emitted
    # reserve is NOT spent — the digest sits at 9,499 of its 9,500 working
    # budget. One over each reading, so nothing is banked.
    # 3281 -> 3135, 2222 -> 2192 on 2026-09-28 (opus-55-w1): ratcheted with the
    # cut in the reading table, one over each reading, nothing banked.
    # 3135 -> 3146, 2192 -> 2203 on 2026-09-28 (short-plan-tick): the declared
    # raise in the reading table, one over each reading.
    # 3146 -> 3143 framework on 2026-09-29 (opus-55-w6): ratcheted with the reading's cut.
    # 3143 -> 3135, 2203 -> 2195 on 2026-09-30 (sibling-hook-perf): ratcheted
    # with the reading, one over each.
    # 3135 -> 3109, 2195 -> 2233 on 2026-10-09 (requirements-alignment w1): one over
    # each reading; the product raise is declared in the reading table.
    # 2233 -> 2227 product on 2026-10-14 (agents-md-anchor): ratcheted with the
    # reading, one over.
    # 3109 -> 3081, 2227 -> 2199 on 2026-10-25 (chunk-status): ratcheted with the
    # reading's cut, one over each.
    # 3081 -> 3080, 2199 -> 2198 on 2026-10-29 (clear-gate-telemetry): ratcheted
    # with the reading, one over each.
    # 3080 -> 3075, 2198 -> 2193 on 2026-11-10 (audit-guidance): ratcheted with the
    # reading, one over each.
    # 3075 -> 3072 on 2026-11-11 (pr-reviewer-fold Chunk 03): ratcheted with the reading.
    # 3072 -> 3059, 2193 -> 2180 on 2026-11-11 (asks-last): ratcheted with the reading's cut,
    # one over each.
    # 3059 -> 3065, 2180 -> 2186 on 2026-11-18 (#1190): raised with the declared raise in the
    # reading above, one over each.
    # 3065 -> 3054, 2186 -> 2175 on 2026-11-18 (#686): ratcheted with the reading's cut,
    # one over each.
    # 3054 -> 3073, 2175 -> 2194 on 2026-12-02 (test-proportionality Chunk 01): raised with the
    # declared raise in the reading above, one over each.
    # 3073 -> 3069, 2194 -> 2190 on 2026-12-02 (question-framing): ratcheted with the reading's
    # cut, one over each.
    # 3069 -> 3065, 2190 -> 2186 on 2026-12-03 (question-framing Chunks 02-03): ratcheted with
    # the reading's cut, one over each.
    # 3065 -> 3069, 2186 -> 2190 on 2026-12-03 (parallelize-cheap-work): raised with the declared
    # raise in the reading above, one over each.
    # 3069 -> 3061, 2190 -> 2182 on 2026-12-03 (principles-roster, #1306): ratcheted with the
    # reading's cut, one over each.
    # product 2182 -> 2180 on 2026-12-15 (review-gates-repeat-rounds Chunk 05, #1355): ratcheted
    # with the reading's cut, one over.
    # 3061 -> 2985, 2180 -> 2150 on 2026-12-24 (cut-session-reflection): ratcheted with the reading's cut,
    # one over each.
    "framework": 2983,
    "product": 2148,
}


def test_every_methodology_guide_is_accounted_for():
    """No methodology guide sits outside the #688 answer — including new ones.

    THE HALF THAT MAKES THE DECISION A POLICY RATHER THAN THREE ENTRIES. The
    readings above only watch files someone remembered to add; this watches the
    DIRECTORY, which is what nothing was watching when `reflection.md`,
    `discovery.md` and `planning.md` all went unbudgeted and the issue reporting
    it named only one of them. Adding `methodology/onboarding.md` tomorrow and
    forgetting the table is precisely the mistake being guarded, and it is the
    same blind spot `test_every_injectable_digest_is_budgeted` closes one tier
    up.

    **Two ways to be accounted for, not one.** A guide is covered either by a
    per-file reading in `LAST_MEASURED_TOKENS` (the on-demand class) or by
    membership in an injected session shape, where the total is the budget and a
    per-file reading would be a second, staler copy of it. `session-digest.md`
    is the whole reason the check has to allow both: it is a `methodology/*.md`
    file that is deliberately absent from the readings table because
    `LAST_MEASURED_INJECTED_TOKENS` already prices it — twice, once per shape.

    Deliberately says nothing about ceilings. Whether a guide gets one is the
    decision recorded above this dict, and a test asserting the *absence* of an
    assertion would encode today's answer as structure — which is what makes a
    policy hard to revisit rather than easy to see.
    """
    injected = {m for members in INJECTED_SESSION_SHAPES.values() for m in members}
    guides = sorted(
        str(p.relative_to(ROOT))
        for p in (ROOT / "methodology").glob("*.md")
    )
    assert guides, "found no methodology guides at all — ROOT is wrong"
    unaccounted = [
        g for g in guides
        if g not in LAST_MEASURED_TOKENS and g not in injected
    ]
    assert not unaccounted, (
        f"methodology guide(s) with no size accounting: {unaccounted}. Every "
        "guide is either a per-file reading in LAST_MEASURED_TOKENS (the "
        "on-demand class — see the decision recorded above that dict) or a "
        "member of an injected session shape, where the shape total is the "
        "budget. Add the reading; the sibling assertion will tell you the "
        "number. Do NOT delete this check to make a new guide green."
    )


def _clear_line_guidance() -> str:
    """Just the closing line's CLEAR item from `session-hygiene.md`.

    Pins about what the clear line must and must not say belong to that item,
    not to the whole guide -- a negative assertion run over a 200-line file
    goes red on edits that have nothing to do with it, and a pin that cries
    wolf gets deleted rather than investigated.

    Delimited by the numbered item's own start and the next unindented
    paragraph, because the item's continuation paragraphs are indented and its
    successor is not. Asserts it found both ends: a silently-empty slice would
    make every positive assertion below it fail for the wrong reason and every
    negative one PASS vacuously, which is the worse half.
    """
    text = read_file("methodology/session-hygiene.md")
    opener, closer = "2. **Clear** —", "\n**Four ways to fail this"
    start, end = text.find(opener), text.find(closer)
    for label, found in (("opener", start), ("closer", end)):
        assert found != -1, (
            f"`_clear_line_guidance` cannot find the {label} it slices on "
            f"({opener if label == 'opener' else closer!r}) — `session-hygiene.md`'s "
            "closing-line section was restructured. Re-point the delimiters; "
            "do not delete the pins that depend on this."
        )
    item = text[start:end]
    assert len(item) > 500, (
        "the clear-line slice came back too short to be the real item -- the "
        "delimiters in `_clear_line_guidance` no longer match `session-hygiene.md`, "
        "and every negative assertion using it is now passing vacuously"
    )
    return item


def _injected_member_text(member: str) -> str:
    """One member of an injected set, resolved to its text.

    Two members are not plugin-relative files: the framework repo's own
    `CLAUDE.md` sits at the repo root, and the product anchor is a Python
    constant rather than a file at all. Reading the anchor from its definition
    rather than from a copy is the point -- a copy here would be exactly the
    second authoritative statement this whole plan deletes elsewhere.
    """
    if member == "<STATIC_ANCHOR>":
        from lib.migrate_plugin import STATIC_ANCHOR

        return STATIC_ANCHOR
    if member in ("CLAUDE.md", "AGENTS.md"):
        return (REPO_ROOT / member).read_text()
    return read_file(member)


@pytest.mark.parametrize("shape", sorted(INJECTED_SESSION_SHAPES))
def test_recorded_injected_footprint_matches_the_files(shape):
    """A session shape's recorded total is what its members actually sum to.

    The reading half. Fails the moment any member changes without the total
    being restated, so the number in this module is never a stale copy of a
    measurement someone took once.
    """
    actual = sum(
        estimate_tokens(_injected_member_text(m))
        for m in INJECTED_SESSION_SHAPES[shape]
    )
    expected = LAST_MEASURED_INJECTED_TOKENS[shape]
    assert actual == expected, (
        f"the {shape} session injects ~{actual} tokens; "
        f"LAST_MEASURED_INJECTED_TOKENS says {expected}. Update the entry to "
        f"{actual} and say what paid for the change -- the ceiling is not a "
        f"budget to spend."
    )


@pytest.mark.parametrize("shape", sorted(INJECTED_SESSION_SHAPES))
def test_injected_footprint_under_ceiling(shape):
    """Every session pays this before it does any work. Hold it."""
    actual = sum(
        estimate_tokens(_injected_member_text(m))
        for m in INJECTED_SESSION_SHAPES[shape]
    )
    ceiling = INJECTED_FOOTPRINT_CEILINGS[shape]
    assert actual < ceiling, (
        f"the {shape} session injects ~{actual} tokens, over its {ceiling} "
        f"ceiling. Trim a member, or move the content OUT of the injected set "
        f"into an on-demand guide -- moving it to the other member of this same "
        f"set buys nothing, because this assertion sums them."
    )


@pytest.mark.parametrize("shape", sorted(INJECTED_FOOTPRINT_CEILINGS))
def test_each_ceiling_is_exactly_one_over_its_reading(shape):
    """The ratchet, asserted instead of remembered.

    `test_injected_footprint_under_ceiling` catches growth ABOVE a ceiling; it
    cannot see a ceiling left above its reading after a cut, which silently
    re-funds the growth the cut paid for and is the one thing the ceiling
    comment's first paragraph forbids. That gap was reached in practice: a cut
    landed in the reading table and its paired ratchet did not follow, leaving
    seven tokens collectable with nothing red.

    A DECLARED departure is still available — this is a rule about the two
    tables agreeing, not a ban on raising one. Raise the reading with its
    reason, and this follows for free.
    """
    reading = LAST_MEASURED_INJECTED_TOKENS[shape]
    ceiling = INJECTED_FOOTPRINT_CEILINGS[shape]
    assert ceiling == reading + 1, (
        f"the {shape} ceiling is {ceiling} against a recorded reading of {reading}. "
        f"Each ceiling sits exactly one over its reading, so nothing is banked -- "
        f"set it to {reading + 1} in the same edit that moved the reading, or move "
        f"the reading with a declared reason and let this follow."
    )


def test_every_injectable_digest_is_budgeted():
    """Every digest `hooks/digest.py` can inject appears in a budgeted shape.

    THE HALF THAT CATCHES THE ACTUAL DEFECT. The totals above only watch files
    already known; this watches the SET, which is what nothing was watching the
    last time a digest variant was added. Derived from `digest.py`'s own
    `*_RELPATH` constants rather than from a list kept beside them, because a
    hand-kept list has the same blind spot as the per-file ceilings: adding a
    variant and forgetting the list is precisely the mistake being guarded.

    Positive counterpart to the ceilings, per the paired-assertion rule: a
    ceiling can be satisfied by deleting a surface, and a set-membership check
    can be satisfied by budgeting a surface at zero. Both must hold.
    """
    tree = ast.parse((ROOT / "hooks" / "digest.py").read_text())
    declared = set()
    for node in tree.body:
        # BOTH assignment forms and BOTH sequence literals. A check that read
        # only `x = (...)` was blind to `x: tuple[str, str] = (...)` and to a
        # list -- and the non-empty guard below still passed on the surviving
        # constant, so the blindness looked exactly like coverage. A variant
        # added in either shape is the defect this test exists to catch.
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        value = node.value
        if not isinstance(value, (ast.Tuple, ast.List)) or not value.elts:
            continue
        parts = [
            e.value
            for e in value.elts
            if isinstance(e, ast.Constant) and isinstance(e.value, str)
        ]
        if len(parts) == len(value.elts) and parts[-1].endswith(".md"):
            declared.add("/".join(parts))
    assert declared, (
        "no module-level path sequences found in hooks/digest.py. This test reads "
        "the digest set out of the module's own constants; if the module stopped "
        "declaring them as tuples of string literals, this check has silently "
        "stopped watching anything and needs rewriting, not deleting."
    )
    budgeted = {
        m for members in INJECTED_SESSION_SHAPES.values() for m in members
    }
    unbudgeted = declared - budgeted
    assert not unbudgeted, (
        f"hooks/digest.py can inject {sorted(unbudgeted)}, which no session "
        f"shape in INJECTED_SESSION_SHAPES budgets. A digest variant added "
        f"without a shape is tokens in every session that nothing is watching "
        f"-- add it to a shape and record the total."
    )



# =============================================================================
# building.md
# =============================================================================


def _section(text: str, heading: str) -> str:
    """The body under ``heading`` up to the next heading of any level."""
    start = text.index(heading) + len(heading)
    nxt = re.search(r"^#{1,6} ", text[start:], re.MULTILINE)
    return text[start:start + nxt.start()] if nxt else text[start:]


def _paragraph(text: str, lead: str) -> str:
    """The paragraph that opens with the bold ``lead``."""
    start = text.index(lead)
    end = text.find("\n\n", start)
    return text[start:end if end != -1 else len(text)]


class TestRequirementsGuidanceHomes:
    """The four requirements additions (#1135) each live in ONE guide, and the
    guides that touch the same moment point at that home instead of restating
    it. A restated copy drifts from the original the first time either is
    edited, and a missing pointer leaves a reader of building.md or planning.md
    meeting the operator-verification queue with no idea a first look comes
    earlier. Each assertion is bound to the paragraph or section carrying the
    rule, so a word surviving elsewhere in the file does not keep it green."""

    def test_see_it_first_is_stated_once_in_discovery(self):
        discovery = read_file("methodology/discovery.md")
        assert discovery.count("**See it first.**") == 1
        rule = _paragraph(discovery, "**See it first.**")
        assert "specimen" in rule
        assert "acceptance criteria" in rule
        assert "operator-verification queue" in rule  # the first look is never queued
        for other in ("methodology/building.md", "methodology/planning.md"):
            assert "**See it first.**" not in read_file(other), (
                f"{other} restates the rule discovery.md owns; point at it instead"
            )

    def test_operator_verification_and_plan_point_at_the_first_look(self):
        building = read_file("methodology/building.md")
        queue = _paragraph(building, "**Operator verification.**")
        assert '"See it first"' in queue and "first look" in queue
        strategy = _paragraph(read_file("methodology/planning.md"), "**Verification strategy.**")
        assert '"See it first"' in strategy and "first chunk" in strategy

    def test_a_ruling_names_a_record_that_ships_a_template(self):
        """The section must name a destination AND a template that exists:
        the agent copies the template the first time the owner rules, and a
        pointer at a missing file leaves it to invent the record's shape."""
        section = _section(read_file("methodology/building.md"), "### When the Owner Rules")
        templates = re.findall(r"`templates/([\w.-]+\.md)`", section)
        assert templates, "the ruling section names no template"
        for name in templates:
            assert (ROOT / "templates" / name).is_file(), f"templates/{name} does not ship"
            assert f".prawduct/{name}" in section, "the record's committed home is unnamed"
        assert "before replying" in section
        assert "auto-memory" in section
        template = (ROOT / "templates" / templates[0]).read_text(encoding="utf-8")
        assert f".prawduct/{templates[0]}" in template
        assert "When the Owner Rules" in template  # points back at the guidance

    def test_originated_rule_offers_dont_have_this_first(self):
        rule = _paragraph(read_file("methodology/discovery.md"), "**Mark what you originated.**")
        assert "*don't have this* as the first option" in rule
        assert "whose need it serves" in rule
        assert "Recommend as usual" in rule  # the recommendation bar still stands

    def test_agent_proposed_work_names_the_owner_goal(self):
        section = _section(read_file("methodology/building.md"), "## Before You Build: The Alignment Pass")
        assert "**Work you proposed names the owner goal it serves**" in section

    def test_a_third_fix_stops_for_a_definition(self):
        section = _section(read_file("methodology/building.md"), "### A Requirement Surfaced Mid-Build")
        assert "**A third fix on one surface means a definition is missing**" in section
        assert "ratify one checklist" in section

    LATE = "### A Requirement Surfaced Mid-Build"

    def test_a_late_requirement_has_a_named_home(self):
        """No code reads these records (their parser went with the review check that
        used it), so this prose is all that carries the rule (#1034)."""
        section = _section(read_file("methodology/building.md"), self.LATE)
        assert "`## Late requirements`" in section
        assert "`prawduct-hook jurisdiction` ranks first" in section
        assert "active build plan" in section
        assert "`- **LR-<n>** (" in section
        assert "SUPERSEDED <date>: <reason>" in section

    def test_the_two_added_late_requirement_triggers_are_named(self):
        section = _section(read_file("methodology/building.md"), self.LATE)
        assert "an owner statement that changes behaviour" in section
        assert "a defect whose root cause is a missing requirement" in section

    def test_the_impact_walk_names_its_sources_and_its_limit(self):
        section = _section(read_file("methodology/building.md"), self.LATE)
        walk = section[section.index("**Then walk its impact:**"):]
        for source in ("`prawduct-hook jurisdiction`", "plan chunks whose refs or acceptance",
                       "backlog items", "`git grep`", "the receiving artifact included"):
            assert source in walk, source
        assert "`change` or `checked, unaffected`" in walk
        assert "paraphrased restatement" in walk


class TestBuildingMethodology:
    @pytest.fixture(autouse=True)
    def load(self):
        self.content = read_file("methodology/building.md")

    def test_every_delegate_ceiling_sentence_reaches_the_row_and_the_guards(self):
        """building.md states a delegate's ceiling twice: in the shared ceiling
        paragraph, which a delegate reads because its brief points it at the
        build cycle, and in the `How:` line a coordinator writes the brief from.
        Each must agree with delegation.md "What a brief must say". The
        paragraph defers to the brief, so a delegate never takes the builder's
        narrower touched-files ceiling for its own. The `How:` line reaches for
        a ratified `Delegate verification` row, so a coordinator does not invent
        a ceiling beside the owner's, and it names the whole-tree guards, which
        a narrow run never reads.
        """
        para = next(
            ln for ln in self.content.splitlines() if ln.startswith("**A verification ceiling")
        )
        assert "A delegate runs the one its brief names" in para
        how = next(ln for ln in self.content.splitlines() if ln.startswith("**How:**"))
        assert "`Delegate verification` row" in how
        assert "whole-tree guards" in how
        # The guards join the row as well as the fallback (native review,
        # chunk-plan-order boundary round). "row, else the narrowest run, plus
        # the guards" read as if only the fallback took them.
        assert "either way plus the whole-tree guards" in how

    def test_a_sweeps_return_names_the_files_it_touched(self):
        """building.md cut "the files it touched" from its removal-evidence
        paragraph because delegation.md owned it, which it did not. The owning
        item is "What to return"."""
        from pathlib import Path as _P
        delegation = (_P(__file__).resolve().parents[1] / "plugin/methodology/delegation.md").read_text()
        item = next(ln for ln in delegation.splitlines() if ln.startswith("- **What to return**"))
        assert "the files it touched" in item, item

    def test_work_scaled_governance(self):
        """Has governance model with size/type levels, no v4 phase references."""
        assert "Work-Scaled Governance" in self.content
        lower = self.content.lower()
        assert "current_phase" not in lower
        assert "phase transition" not in lower
        for level in ["Trivial", "Small", "Medium", "Large"]:
            assert level in self.content
        for wtype in ["Feature", "Bugfix", "Refactor", "Optimization", "Debt", "hotfix"]:
            assert wtype.lower() in lower

    def test_investigated_changes(self):
        """Has boundary investigation, decision research, and research subagent."""
        assert "Investigated Changes" in self.content
        assert "boundary" in self.content.lower()
        assert "contract surface" in self.content.lower()
        assert "Decision Research" in self.content
        assert "lock-in" in self.content.lower()
        assert "research subagent" in self.content.lower() or "research subagent" in self.content

    def test_test_discipline_teaches_green_is_evidence_at_write_time(self):
        """The record-time directive (`_GREEN_IS_EVIDENCE_DIRECTIVE`) arrives
        after the tests are written, when re-checking every fixture is
        expensive. § Test Discipline is the write-time surface, and it carries
        the directive's anchor verbatim so the two are one rule (#695)."""
        start = self.content.index("## Test Discipline")
        section = self.content[start:self.content.index("\n## ", start + 1)]
        assert "Green is evidence only about what could have made it red" in section
        assert "fixture" in section

    def test_build_cycle_structure(self):
        """Has build cycle, test discipline, and common traps sections."""
        assert "Build Cycle" in self.content
        assert "Test Discipline" in self.content
        assert "Common Traps" in self.content
        assert "Uninvestigated decisions" in self.content
        assert "Boundary blindness" in self.content

    def test_resolve_findings_dispositions_rather_than_mandating_fixes(self):
        """The guide half of the disposition rule, pinned like the runtime half.

        `TestBatchFixDirective` in tests/test_critic_consolidate.py pins
        `_BATCH_FIX_DIRECTIVE`; nothing pinned this file's copy, and this
        surface took the regression twice on one branch — "Fix them ALL" in
        the runtime string, then "Fix them all in ONE commit" here — both
        caught by a reviewer, neither by a test. The defect is specifically a
        SELF-contradiction: the reflexive-fix instruction sits ~two paragraphs
        above the rule saying warnings gate nothing, so both halves are
        asserted together and the pair is what fails. (The rule named notes
        too until a note stopped being a finding; an observation is owed no
        disposition, and the same sentence now says so.)
        """
        # Render consistency with the runtime half, renegotiated by #723: the
        # guide carried `gates.FIX_ORDER` verbatim, which made correcting the
        # order a two-file edit. It now NAMES the constant the runtime prints
        # (`_BATCH_FIX_DIRECTIVE` and the gate's blocking remedy compose it),
        # and must not paraphrase the order beside the name — a copy here is
        # the drift this pin exists to stop, in either form.
        import sys
        sys.path.insert(0, str(ROOT))
        from lib import gates
        assert "`gates.FIX_ORDER`" in self.content
        assert gates.FIX_ORDER not in self.content
        assert "over the uncommitted fixes" not in self.content
        assert "Warnings gate nothing" in self.content
        assert "an observation is owed no disposition" in self.content
        # The exact phrasings the runtime's own comment records rejecting.
        assert "Fix them all in ONE commit" not in self.content
        assert "Fix them ALL" not in self.content

    def test_retrieval_over_generation_anchors(self):
        """The cheap-check gate and its Common Trap survive future token-diet
        trims — Principle 24's operational anchors, pinned so the newest prose
        isn't the silent casualty of the next compression pass."""
        assert "The cheap-check gate" in self.content
        assert "Retrieval Over Generation" in self.content
        assert "Tuning a mechanism you haven't read" in self.content

    def test_an_inert_count_is_not_written(self):
        """The BUILDER half of the contestable-count rule. The reviewer half is
        the NOTE cap in both Critic protocol files; this is the supply side, and
        it is the half that matters — a count that was never written cannot be
        corrected, re-reviewed, or argued about.

        It sits beside the self-contained-comments rule because they are one
        failure with two carriers: a durable artifact holding something that
        decays. A chunk number goes wrong when the plan is renumbered; a count
        goes stale on the next commit. Both cost a finding, a fix commit, and
        the round the commit buys. (The sibling rule used to say build ids
        dangle because plans are DELETED -- retired 2026-08-08 with the
        deletion; plans are archived, so the pointer resolves and only the id
        inside it drifts.)

        The pinned content is the TEST, not the prohibition. "Avoid counts"
        would also forbid thresholds, versions and limits, which must stay
        exact — so the rule turns on whether anything branches on the number,
        and that clause is what a trim must not quietly drop.
        """
        assert "a count nothing reads is not worth writing" in self.content
        assert "wrong by two" in self.content, (
            "the rule lost the test that separates an inert count from a "
            "load-bearing one — without it this reads as 'avoid numbers'"
        )
        assert "stay exact" in self.content, "the load-bearing exception is gone"
        # Reader model, not presence. A builder writes the count while INSIDE
        # the build cycle (change-log entry, plan prose, docstring), so the rule
        # has to be in that section — Common Traps sits at the end of the file
        # and is read, if at all, after the prose is already written. This repo
        # has shipped present-and-inert placement before (SKILL.md's header) with
        # every artifact-measuring guardrail green.
        cycle_at = self.content.index("## The Build Cycle")
        rule_at = self.content.index("a count nothing reads")
        next_section = self.content.index("\n## ", cycle_at + 1)
        assert cycle_at < rule_at < next_section, (
            "the count rule left The Build Cycle — a builder meets it after "
            "writing the prose it governs, which is presence without effect"
        )

    def test_references(self):
        """References subagent briefing, boundary patterns, the rules corpus.

        The third assertion named the lookup skill until that skill was
        deleted. Retargeted rather than dropped: what it pins is that the build
        cycle tells a builder where this project's rules are, and the answer
        changed from a lookup command to a path the harness loads. Retargeting
        keeps the pin on the requirement instead of on the mechanism that
        happened to satisfy it.
        """
        assert ".subagent-briefing.md" in self.content
        assert "boundary-patterns.md" in self.content
        assert ".claude/rules/learnings/" in self.content

    def test_goal_based_critic(self):
        """References goal-based Critic review."""
        assert "Nothing Is Broken" in self.content
        assert "Design Is Sound" in self.content

    def test_handoff_is_prepared_never_proposed(self):
        """After sustained work the handoff is PREPARED, not proposed.

        Asking "should I write handoff notes?" costs the user a round-trip and,
        if they stepped away while the work ran, replays a large context into a
        cold cache — the exact cost the handoff exists to prevent. Preparing
        unasked costs little and they may continue in place, so the asymmetry
        makes the default unconditional.

        Pinned on both surfaces because this must be framework behaviour a
        consuming product inherits, not a prawduct-local habit: building.md is
        read on demand, and session-digest.md is injected into every session of
        every governed repo, the framework repo included.
        """
        assert "never *ask* whether to prepare a handoff" in self.content
        # Whitespace-normalized, like the two sibling pins in this class. Both
        # carriers hard-wrap, so a raw substring makes the FILL WIDTH part of
        # the contract: a pure rewrap — no word added, removed or reordered —
        # split "never ask / whether to prepare" across two lines and turned
        # this red while the rule was intact. That is a false negative, and a
        # pin that cries wolf gets deleted, which costs more than it ever
        # caught. The phrase is what is pinned; where the line happens to break
        # is not.
        digest = " ".join(read_file("methodology/session-digest.md").split())
        assert "never ask whether to prepare" in digest
        # The why travels with the always-injected surface, not the on-demand one.
        assert "cold cache" in digest

    def test_closing_line_is_on_every_surface_that_claims_it(self):
        """One line — disposition, clear verdict, reason — the asks after it,
        the in-flight rule, and one shared trigger.

        What this guards is COVERAGE: the shape has to reach an agent through a
        surface it actually reads. `session-hygiene.md` is canonical and read on
        demand at the work-cycle boundary; the digest is injected into every
        session with no opt-out, which is what makes it the carrier that cannot
        be missed. Drop the rule from the digest and an agent that never opens
        a guide emits no block at all.

        `building.md` is deliberately NOT here (2026-08-19). It used to restate
        the whole shape, but its reader has already been handed that shape by
        the injected digest before they open the file, so the copy was a second
        authoritative statement of a fact with a home. It keeps the one clause
        only it can make — see
        `test_building_md_binds_the_clear_verdict_to_its_own_steps`, the
        positive half without which this narrowing could be satisfied by
        deleting too much. An earlier docstring here justified the pin as
        protecting a token trim "funded" by relocating this rationale INTO the
        digests; that accounting is disavowed (owner rule 2026-08-05 — moving
        prose between files reduces no total), and the pin stands on coverage.

        Also pins the trigger, which shipped undefined: "every stopping-place
        turn" appeared nowhere else in the plugin, and since every assistant turn
        hands control back, one reasonable reading was "every turn" — which
        appends the block to trivial Q&A and reproduces by volume the burying it
        exists to prevent.
        """
        surfaces = {
            "methodology/session-hygiene.md": read_file("methodology/session-hygiene.md"),
            "methodology/session-digest.md": read_file("methodology/session-digest.md"),
        }
        for name, text in surfaces.items():
            flat = " ".join(text.split())
            # ONE line, last (owner ruling 2026-11-10, #1131: "Cut to one
            # line."). The three-paragraph block it replaced cost every closing
            # turn about 470 characters, most of it a `STATE` paragraph the
            # turn's own text already carried.
            assert "one line" in flat.lower(), f"{name} no longer says the close is one line"
            # The labels are backticked, not bolded: a code span is the only
            # coloured token near the bottom of a turn, so the eye finds it
            # without reading. Owner-requested 2026-07-31 — the block was
            # correct and complete and still scanned as prose.
            # The disposition and clear lines carry the VERDICT in the label,
            # not the topic: the labels are the only coloured tokens near the
            # bottom of a turn, so a label the reader must read past to learn
            # the answer has spent its colour on nothing.
            #
            # The disposition set is chosen on ONE axis -- what produces the
            # next turn: a machine event, a human utterance, or nothing. That
            # is what makes it exhaustive and mutually exclusive. `BLOCKED` is
            # deliberately absent: obstruction is a REASON, and this line owes a
            # verdict, so obstruction rides in the copy as one shade of
            # `YOUR TURN`. Two labels both meaning "you must speak" force a
            # choice an agent makes inconsistently at the boundary.
            for label in (
                "`RUNNING`",
                "`YOUR TURN`",
                "`COMPLETE`",
                "`SAFE TO CLEAR`",
                "`DO NOT CLEAR`",
            ):
                assert label in text, f"{name} dropped the {label} label"
            # THE HALF A PRESENT-LABEL CHECK CANNOT SEE. A half-done rename
            # leaves BOTH vocabularies live on the same surface, which is worse
            # than either alone -- a reader meets two answers to one question
            # and an agent picks whichever it saw last. The positive loop above
            # passes throughout that state.
            for retired, absorbed_by in (
                ("`NEXT`", "`RUNNING`"),
                ("`BLOCKED`", "`YOUR TURN`"),
                ("`STATE`", "the turn's own text"),
            ):
                assert retired not in text, (
                    f"{name} still carries the retired {retired} label; it was "
                    f"replaced by {absorbed_by}. Two live vocabularies for one "
                    "slot is worse than either alone."
                )
            # The ask rule (owner rulings 2026-11-10, #1131, and 2026-11-11,
            # asks-last): a turn that needs the user ends with the asks, AFTER
            # the closing line under a fixed header, because the reader reads
            # the bottom and a pointer upstream is a search, not a question.
            # The 2026-11-10 placement, just above the line, left the close
            # last and its reason pointing back up at the asks — the shape the
            # owner found hard to parse — so it is pinned gone. Pinned on both
            # carriers by its discriminating content: the header (its one code
            # home is `lib/standing_block.ASKS_HEADER`, which the Stop hook
            # reads past), and the pointer that is never one.
            from lib import standing_block

            assert standing_block.ASKS_HEADER in flat, (
                f"{name} no longer names the asks header the Stop hook reads past"
            )
            assert "just above" not in flat, (
                f"{name} still puts the asks just above the closing line"
            )
            assert '"see above"' in flat, (
                f"{name} no longer names \"see above\" as the ask that is not one"
            )
            # The blank line above it: without one, markdown runs the line into
            # the list item or paragraph before it, and the close is buried in
            # the asks it was meant to follow.
            assert "blank line above it" in flat, (
                f"{name} dropped the blank line that keeps the close its own line"
            )
            # NOT asserting the word "backtick". Every surface already shows the
            # labels backticked and the assertion above checks that literal, so
            # requiring the word too is a second statement of one fact — the
            # thing `architecture.md`'s one-home norm exists to stop, and it
            # would fail a surface that demonstrates the shape instead of
            # narrating it.
            # Asserted as the LABELS above, not as prose literals. The old
            # assertions pinned "Safe to `/clear`." / "Not safe to `/clear`
            # yet", which were the sentence the reader had to parse; pinning
            # them now would re-require the shape the change removed.
            # Outstanding includes work that is RUNNING, not merely unstarted —
            # the reported failure was signalling safe while reviewers were live.
            assert "in flight" in text, f"{name} dropped the in-flight rule"
            # One trigger, stated the same way, or the surfaces disagree about
            # when the block is owed.
            assert "work outstanding" in text, f"{name} states a different trigger"

    def test_a_live_review_moves_the_clear_verdict_on_every_carrier(self):
        """A live Critic review is `DO NOT CLEAR`, and the copy carries a deadline.

        THE GAP THIS CLOSES. The in-flight rule binds the *disposition* line
        only — "a dispatched review is `RUNNING`, never `COMPLETE`" — and
        nothing bound the line below it, so `RUNNING` beside `SAFE TO CLEAR`
        was a reachable emission. It is not a hypothetical: this repo emitted
        that pair three times on 2026-08-19 with a review live.

        **Asserted on the verdict, not on the mention.** A carrier that merely
        names a running review in the clear copy — "a review is in flight, but
        the work is committed" — satisfies any pin that greps for "review",
        while being exactly the copy-only phrasing this rule replaces. So the
        discriminating content is the verdict token adjacent to the live-review
        subject, plus the deadline the copy owes; both halves have to be there,
        because a verdict with no clock answers *may I clear* and leaves *by
        when must I check back* unanswered, and that second question is the one
        the person stepping away is actually asking.

        Pinned on both carriers for the same reason the shape is: the digest is
        injected with no opt-out, so an agent that never opens a guide gets the
        binding anyway, and `session-hygiene.md` is where a reader sent by the
        digest's pointer arrives.
        """
        for name in (
            "methodology/session-hygiene.md",
            "methodology/session-digest.md",
        ):
            # Normalized because the digest wraps mid-clause: the subject and
            # its verdict sit on different source lines there, and a raw
            # substring match would pin the line-breaking rather than the rule.
            text = " ".join(read_file(name).split())
            assert re.search(r"live (Critic )?review is (also )?`DO NOT CLEAR`", text), (
                f"{name} no longer states that a live review MOVES the clear "
                "verdict. Naming the review in the copy is not this rule — the "
                "pair `RUNNING` + `SAFE TO CLEAR` stays emittable under it."
            )
            # The clock. `DO NOT CLEAR` with a live review is a deadline, not
            # just a refusal, and the copy owes what it is computed from.
            assert "deadline" in text, (
                f"{name} dropped the deadline the `DO NOT CLEAR` copy owes — "
                "without it the line answers *may I clear* and leaves *by when "
                "must I check back* unanswered"
            )
            for input_name in ("elapsed", "roster"):
                assert input_name in text, (
                    f"{name} stopped naming {input_name!r} as an input to the "
                    "deadline. A deadline with no stated derivation invites the "
                    "constant this rule exists to keep out"
                )
        # The nuance lives on the canonical carrier alone, and is load-bearing:
        # the rule is NOT "`RUNNING` implies `DO NOT CLEAR`". Work a clear
        # leaves alone is legitimately both, and over-reading this into a
        # blanket implication would make the clear line a restatement of the
        # disposition line — which is the collapse the two-axis design exists
        # to prevent (see the "different axis" clause the shape pin guards).
        canonical = read_file("methodology/session-hygiene.md")
        assert "for work a clear leaves alone it is correct" in canonical, (
            "session-hygiene.md dropped the clause scoping the new binding to work "
            "a clear DESTROYS. Without it the rule reads as `RUNNING` implying "
            "`DO NOT CLEAR`, collapsing two lines that answer different axes."
        )

    def test_the_clear_line_answers_should_you_without_a_threshold(self):
        """*Should you clear* is answered, and answered without a number.

        #687 scopes every numeric threshold OUT until rebuild cost and
        per-turn growth are measured from real `/clear`s, and separately
        records why a context-fullness gate was rejected: an agent cannot
        reliably measure its own window, and a gate that fires routinely trains
        dismissal. So this pin has a positive and a negative half, and the
        negative is the one that matters — a later edit "helpfully" adding
        "clear when context passes 50%" ships the rejected design, and the
        positive half alone would stay green through it.

        `session-hygiene.md` only: the digest carries the VERDICT binding in its
        shortest true form (and it is charged to both injected shapes, so a
        digest clause costs twice what a `CLAUDE.md` one does), while the
        reasoning belongs to the canonical carrier. Deliberately no headroom
        figure here: this docstring carried one that was wrong when written and
        wrong at every reading since, and a stale number in a docstring about
        budgets is read as guidance. `LAST_MEASURED_INJECTED_TOKENS` owns it.
        """
        clear_item = _clear_line_guidance()
        assert "*should you*" in clear_item, (
            "session-hygiene.md's clear line no longer answers *should you* — it is "
            "back to answering only *can you*, which is the gap #687 names"
        )
        # Keyed to cost, not to a threshold: coverage survives a clear (so the
        # review argument is not the reason), and the read cost of NOT clearing
        # is what grows.
        assert "review-cycle.md" in clear_item, (
            "session-hygiene.md stopped citing where review coverage's survival "
            "across sessions is defined; without it the cost argument reads as "
            "though clearing risks the accumulated reviews"
        )
        # Scoped to the clear line, not the file. A percentage elsewhere in
        # this guide is nobody's business here, and a whole-file ban would go
        # red on an unrelated edit -- a pin that cries wolf gets deleted, which
        # costs more than it ever caught.
        #
        # A regex rather than the literals a first draft listed ("50%",
        # "% full"): the rejected design is ANY numeric fullness trigger, and
        # banning today's phrasings invites tomorrow's 60%.
        threshold = re.search(r"\d+\s*%", clear_item)
        assert threshold is None, (
            f"session-hygiene.md's clear guidance names a percentage "
            f"({threshold.group(0)!r} if matched) — #687 records the "
            "context-fullness trigger as REJECTED on grounds no later edit "
            "re-derives: the percentage proxies the risk rather than measuring "
            "it, and the agent cannot take the measurement anyway"
        )
        assert "context is full" not in clear_item, (
            "session-hygiene.md's clear guidance gates on context fullness, which "
            "#687 rejects: the agent cannot reliably measure its own window"
        )

    def test_building_md_binds_the_clear_verdict_to_its_own_steps(self):
        """building.md drops the shape but keeps the binding only it can state.

        The clear verdict is not a free-standing judgement: it is owed against
        THIS file's chunk-close sequence, and no other surface enumerates those
        steps. Renumbered 1-7 -> 1-6 on 2026-10-24 (owner ruling D1): the
        "update build plan Status" step went with the box it ticked, since a
        chunk's state is now computed from its review fact. Then 1-6 -> 1-5 on
        2026-12-24, when the reflection step went. So the trim above is bounded from below here — cut the
        pointer or the binding as well and this goes red, which is what stops
        "stop restating the shape" from sliding into "stop mentioning it".

        Asserted as the pointer PLUS the binding, not as either alone: a
        pointer with no binding sends the reader away for a rule that is not
        there, and a binding with no pointer leaves a reader who opened only
        this guide holding a verdict with no shape to put it in.
        """
        assert "closing line" in self.content
        assert "standing block" not in self.content, "building.md names the retired block"
        assert "steps 1-5" in self.content
        assert "steps 1-6" not in self.content, "a stale step count survived the renumbering"
        assert "in flight included" in self.content
        # The shape itself is gone: no fenced example, and none of the labels
        # the carriers above pin. Negative and positive together are the
        # contract -- either alone is satisfiable by the change it exists to
        # prevent.
        for label in ("`STATE`", "`RUNNING`", "`YOUR TURN`", "`COMPLETE`"):
            assert label not in self.content, (
                f"building.md restates the closing line's {label} label; "
                "session-hygiene.md and the injected digest own the shape"
            )
        # Where the reader is sent for the shape. Named, not implied -- a bare
        # "see session-hygiene.md" would survive the section being renamed away.
        assert "methodology/session-hygiene.md" in self.content

    def test_handoff_notes_are_reconciled_not_appended(self):
        """A handoff is reconciled against reality on every write, not grown.

        The failure this pins is second-batch accretion: a session prepares
        notes, the user keeps going instead of clearing, and the next close
        stacks a fresh section on top. The reader then has to guess which layer
        is live — and the layer that reads most current is usually the one the
        later work already discharged. Observed in this repo's own
        `.handoff-notes.md`, which carried three stacked sections, one of them
        annotated with a hand-written "still applies" comment because prose was
        doing the job the reconciliation should have done.
        """
        assert "reconcile" in self.content.lower()
        assert "Never blind-append" in self.content
        assert (
            "never blind-append"
            in read_file("methodology/session-digest.md").lower()
        )

    def test_a_process_running_on_its_own_is_no_reason_to_keep_the_session(self):
        """Consumers closed `YOUR TURN` + `DO NOT CLEAR` because a server or
        recorder they had started was running, and the gate refused them nine
        times (#932). The rule's home says why such a process earns neither
        label, and the digest, the one surface every session reads, carries
        the trigger. Both are pinned: a rule reworded in one carrier is two
        rules that no single-file guard sees."""
        hygiene = read_file("methodology/session-hygiene.md")
        verdict = hygiene[hygiene.index("**Only work a clear would kill earns `DO NOT CLEAR`.**"):]
        verdict = verdict[: verdict.index("\n")]
        assert "runs on its own" in verdict
        assert "a clear ends the conversation, not the process" in verdict
        digest = read_file("methodology/session-digest.md")
        precedence = digest[digest.index("If they must speak it is `YOUR TURN`"):]
        precedence = precedence[: precedence.index("never predict")]
        assert "running on its own survives one" in " ".join(precedence.split())

    def test_a_findings_only_turn_must_persist_before_claiming_safe_to_clear(self):
        """The clear verdict is computed from disk and process state, so a turn
        whose whole output is analysis IN THE CONVERSATION scores as safe while
        clearing destroys everything it produced.

        Pinned for the DISCRIMINATING content, not the phrase. A deliverable of
        INSTRUCTIONS passes every size and word-presence check while having no
        effect on a reader, so the assertions below name the condition
        (findings-only => persist first) and the self-contradiction tell (a
        `SAFE TO CLEAR` whose stated reason cites the message a clear deletes).
        A rule that merely said "persist your findings" would satisfy a phrase
        check and leave the reader unable to recognise the case they are in.
        """
        for surface in ("methodology/session-hygiene.md", "methodology/session-digest.md"):
            text = read_file(surface)
            # Whitespace-normalized because the phrases below span several
            # words, and both carriers hard-wrap. A pure RE-WRAP -- no word
            # added, removed or reordered -- split "citing the message" across
            # two lines and turned this pin red, which is a false negative: the
            # rule was intact and only the line breaks moved. Pinning prose on
            # raw substrings makes the fill width part of the contract.
            lowered = " ".join(text.lower().split())
            assert "findings-only" in lowered, (
                f"{surface} does not name the findings-only turn -- the reader "
                "cannot apply a rule to a case they cannot identify"
            )
            # The condition, not just the topic: persistence PRECEDES the claim.
            assert ".prawduct/.handoff-notes.md" in text, (
                f"{surface} states the findings-only rule without naming where "
                "the findings go, which leaves it unactionable"
            )
            # The self-contradiction tell. This is the half that models the
            # reader: it lets them catch the failure in their OWN draft, which
            # a bare instruction to persist does not.
            assert "cites the message" in lowered or "citing the message" in lowered, (
                f"{surface} dropped the tell -- a `SAFE TO CLEAR` whose reason "
                "points at the thing a clear deletes is the defect said aloud, "
                "and naming it is what makes the rule self-checkable"
            )

    def test_disposition_label_rules_carry_their_discriminating_content(self):
        """The label set differs from a rename by two rules; pin those, not the names.

        `test_closing_line_is_on_every_surface_that_claims_it` proves the
        three labels are present and the retired two are gone. That check passes
        for a pure rename -- which would leave the set no better than what it
        replaced. What makes it behave differently is the precedence rule (a
        human utterance outranks a running job, so the reader is never told to
        act when they cannot) and the refusal to PREDICT a human turn (an agent
        cannot know a running job will need a decision; it may answer its own
        question). Both are reasoning rules, so both are pinned by their
        substance.
        """
        for surface in ("methodology/session-hygiene.md", "methodology/session-digest.md"):
            text = read_file(surface)
            lowered = text.lower()
            # The axis itself. Without it the three labels are just words and an
            # agent picks by vibe at every boundary.
            assert "what produces the next turn" in lowered, (
                f"{surface} no longer states the axis the labels are chosen on"
            )
            # Precedence: the human wins an overlap, and the copy carries what
            # is in flight -- otherwise that fact leaves the block entirely.
            assert "`YOUR TURN` even when" in text or "`YOUR TURN` even though" in text, (
                f"{surface} dropped the precedence rule -- without it a turn "
                "that needs the reader AND has work running has two defensible "
                "labels, and the choice gets made inconsistently"
            )
            # The no-prediction rule, which is the one an agent is most tempted
            # to break because forecasting feels helpful.
            assert "predict" in lowered, (
                f"{surface} dropped the no-prediction rule: a decision that will "
                "be needed only ONCE a running job lands is `RUNNING`, because "
                "the job may answer its own question"
            )

    def test_do_not_clear_needs_work_a_clear_would_kill_on_every_carrier(self):
        """`YOUR TURN` / `DO NOT CLEAR` tells the reader it is their move AND that
        they must not end the session — and they may sit on both for days.

        That pair is honest only while work a clear would kill runs, and
        `COMPLETE` beside `DO NOT CLEAR` never is (the owner's 2026-10-29 ruling
        narrowed the earlier "only `RUNNING`" invariant to this, on the 3.8.0-dev
        survey). So each carrier must state that `COMPLETE` never holds the
        session, and its precedence rule must tie the hold to work a clear would
        kill: an unqualified precedence rule beside a live review prescribes the
        pair with nothing to say when it is true.
        """
        for surface in ("methodology/session-hygiene.md", "methodology/session-digest.md"):
            text = " ".join(read_file(surface).split())
            assert "`COMPLETE` never" in text, (
                f"{surface} no longer states that `COMPLETE` never closes on "
                "`DO NOT CLEAR`"
            )
            precedence = text[text.index("`YOUR TURN` even when"):][:400]
            assert "clear would kill" in precedence or "clear kills" in precedence, (
                f"{surface}'s precedence rule no longer ties `DO NOT CLEAR` to work "
                "a clear would kill, so `YOUR TURN` + `DO NOT CLEAR` reads as legal "
                "for anything running"
            )
        digest = " ".join(read_file("methodology/session-digest.md").split())
        start = digest.index("## Enforcement")
        enforcement = digest[start:digest.index("## ", start + 3)]
        assert "`RUNNING`" in enforcement, (
            "the digest's Enforcement line says the Stop gates pass any turn "
            "closing on `DO NOT CLEAR`, which teaches the pair as a way past them"
        )

    def test_reaching_safe_to_clear_is_part_of_finishing_a_long_task(self):
        """The worst outcome in this space is caused by the agent, not the user.

        A multi-hour task lands while they are away and the turn still says
        `DO NOT CLEAR`: they return to a cold cache they pay full price to
        reload AND a session they cannot leave -- purely because bookkeeping
        trailed the work. Canonical guide only: the rule is about how the agent
        SEQUENCES a long task, which is the on-demand guide's subject, and the
        injected digest is budget-bound to the rules it must carry unconditionally.
        """
        text = read_file("methodology/session-hygiene.md")
        lowered = text.lower()
        assert "before a long wait" in lowered or "before the wait" in lowered, (
            "session-hygiene.md does not say WHEN to write the forward notes for a "
            "long-running task. 'Prepare it, don't ask' is silent on timing, and "
            "notes written after the wait leave an away-reader stranded during it"
        )
        assert "part of the task" in lowered, (
            "session-hygiene.md no longer states that reaching `SAFE TO CLEAR` is part "
            "of finishing a long task rather than a report about it"
        )

    def test_handoff_notes_are_read_before_being_rewritten(self):
        """Reconciling requires READING first, and that had to be said.

        Only `/clear` consumes `.handoff-notes.md`, so within one session a
        second batch finds the first batch's notes still on disk. An agent
        told to "reconcile" but not to read goes straight to a write and
        deletes live items it never saw — the same loss the channel exists to
        prevent, arriving by the door the fix opened. The instruction to write
        these notes long predated any instruction to read them.
        """
        assert "read `.prawduct/.handoff-notes.md` before rewriting it" in self.content
        content = read_file("methodology/session-digest.md")
        assert "before rewriting it" in content
        # The why belongs on the injected surface, not the on-demand one.
        assert "/clear` consumes" in content

    def test_work_cycle_size_is_priced_on_diff_not_chunk_count(self):
        """The re-priced rule (#687) states the rationale that survived, in the
        unit that survived with it.

        The rule used to read "limit work cycles to 1-3 chunks — Critic quality
        degrades across a large diff, and long-session compaction can lose
        governance context." Two rationales, different expiry dates. The
        compaction half was ceded; the review-scope half was not, because a
        large diff is hard to review through the reviewer's ATTENTION, not its
        context window — so a bigger window does not ease it, and arguably makes
        it worse by removing the friction that was incidentally holding diffs
        small.

        Pinned on the DISCRIMINATING content, not on the absence of "1-3". A
        negative-only assertion passes against a sentence that names no unit at
        all, which is the likeliest way this decays: the count is easy to delete
        and the replacement unit is easy to never write. So this asserts the
        attention/window distinction (without which a future reader re-derives
        the ceded rationale and re-adds it) and that a diff-shaped unit is
        named.
        """
        assert "1-3 chunks" not in self.content, (
            "the chunk-count proxy retired with the rationales it stood for"
        )
        lowered = self.content.lower()
        assert "attention" in lowered and "window" in lowered, (
            "building.md no longer says WHY the review-scope rationale survives "
            "a larger context window — without the attention/window distinction "
            "the ceded compaction argument reads as still live"
        )
        assert "judgeable files" in self.content, (
            "the rule names no diff-shaped unit, so 'size by the diff' is "
            "unactionable — deleting the count is not the same as replacing it"
        )
        # Compaction's REAL invariant is untouched and must stay: what was ceded
        # is compaction as a reason to cap cycle length, not the rule that
        # unpersisted state dies at a compaction boundary.
        assert "must be written to a file first" in self.content, (
            "the ceded rationale took the persistence rule with it; only the "
            "cycle-length argument was ceded"
        )

    def test_chunk_close_routes_backlog_to_skill(self):
        """The chunk-close sequence routes backlog work through /prawduct:backlog
        (not hand-edits) — workflow wiring, Chunk 09. Guards the routing."""
        assert "/prawduct:backlog" in self.content

    def test_the_baseline_runs_nothing_until_a_failure_asks_whether_it_predates(self):
        """The baseline buys no suite run, and a failure still finds its origin.

        `test-status` already answers "is this tree green?". When it is not
        current, a session used to run the whole declared suite to learn what
        the boundary run would tell it anyway (owner, 2026-12-02, "test
        proportionality": suites run far more than changes need). The baseline's
        one job is to say whether a failure predates the work, and that question
        only exists once something fails: the narrow run that failed is rerun on
        the merge-base. Both retired fallbacks are pinned ABSENT; the positive
        half pins the merge-base check, because deleting the fallback outright
        satisfies the negatives and leaves no way to learn a failure's origin.
        """
        cycle = self.content.split("## The Build Cycle", 1)[1].split("\n## ", 1)[0]
        assert "*Tests*: Run the full suite." not in cycle, (
            "the baseline prescribes a suite run again — `test-status` current "
            "IS the baseline, and re-running it is the cost this removed"
        )
        assert "else one run of the declared suite" not in cycle, (
            "the baseline buys a whole-suite run at session start again"
        )
        assert "`test-status` current is the baseline" in cycle, (
            "the baseline no longer leads with the check that answers it"
        )
        assert re.search(r"narrow run that fails, unless written to fail first, is rerun on the merge-base", cycle), (
            "the baseline lost its on-demand check — with no suite run and no "
            "merge-base rerun, nothing says whether a failure predates the work"
        )
        assert 'There is no "pre-existing" exception: every session starts clean.' in self.content, (
            "the no-exception rule went with the suite run; it is the half that "
            "was never about how the baseline is measured"
        )

    def test_the_build_cycle_carries_a_verification_ceiling_of_its_own(self):
        """The chunk's acceptance criterion, asserted as a PLACEMENT.

        A reader who stops at the build cycle must know what to run while
        iterating and when the whole suite is owed, WITHOUT opening
        `delegation.md` — so the region is bounded to § The Build Cycle rather
        than searched whole-file, which would pass on the delegate ceiling that
        was already in § Delegating Work to Subagents and has a different
        reader.

        What turns this red: relocating the paragraph into the delegation
        section (verified), or dropping any of the four clauses below. What it
        does not catch: a second copy elsewhere in the file.
        """
        cycle = self.content.split("## The Build Cycle", 1)[1].split("\n## ", 1)[0]
        assert "`Inner-loop verification`" in cycle, (
            "the build cycle does not reach the project's own inner-loop row, "
            "so a builder gets prawduct's guess instead of the owner's words"
        )
        assert "narrowest thing that proves the change" in cycle, (
            "the build cycle no longer states the ceiling itself"
        )
        # Renegotiated 2026-09-23 (#820, owner decision on the issue): the
        # declared suite moved from every chunk's Verify to the boundary. The
        # clause's job is unchanged — say when the suite IS owed — so the
        # assertion follows the new statement and pins the old one gone.
        assert "The declared suite runs at the boundary, before the work lands" in cycle, (
            "nothing in the build cycle says when the declared suite IS owed — "
            "without it the ceiling reads as a rigor discount"
        )
        assert "at Verify and at the boundary" not in cycle, (
            "the per-chunk suite run #820 retired is still stated in the build cycle"
        )
        assert "A cost bound, not a rigor discount" in cycle, (
            "the ceiling lost the clause that stops it being softened later"
        )

    def test_the_short_plan_rule_is_pointed_at_and_never_restated(self):
        """Two decision points get a pointer; neither gets a second copy.

        `review-cycle.md`'s "When Review Is Required" row is the canonical
        statement. Restating its conditions here is two bars for one decision,
        so the conditions are asserted ABSENT — matched on the exact predicates
        that carry them (the chunk bound, the opt-back-in field), not on the
        word "short" — and paired with the pointer being present at BOTH
        surfaces. The row's heading is checked to resolve, because a pointer
        nobody followed is a claim.
        """
        row = '"When Review Is Required"'
        critic_step = self.content.split("**Critic review.**", 1)[1].split("\n\n", 1)[0]
        assert row in critic_step, (
            "the Critic-review step does not say a short plan owes fewer runs, "
            "so a builder mid-plan dispatches one per chunk"
        )
        trap = self.content.split("**Skipping `final` mode**", 1)[1]
        assert row in trap, (
            "the skipping-`final` trap does not reach the short-plan rule, so "
            "it reads as requiring a per-chunk review before the boundary one"
        )
        for restated in ("at most 3 chunks", "no `Critic mode:` declared"):
            assert restated not in self.content, (
                f"building.md restates the short-plan condition ({restated!r}) "
                "instead of pointing at it — two bars for one decision, and "
                "only one of them gets updated"
            )
        cycle_doc = read_file("skills/critic/review-cycle.md")
        assert "## When Review Is Required" in cycle_doc, (
            "both pointers name a section review-cycle.md no longer has"
        )

    def test_token_budget(self):
        # Lowered 4950 -> 4600 in prose-diet Chunk 02 (MET-3Q8V): the editorial
        # compression pass cut building.md to ~4173 est tokens; the ceiling is
        # post-diet +10% and exists to LOCK THE DIET IN. The bump-history
        # narrative that used to live here is in git; the standing posture is
        # unchanged: prefer trimming over bumping, place canonical detail in
        # the file that owns the concept (discovery.md for rigor, review-cycle
        # for per-mode behavior) and keep building.md to condensed pointers.
        # Norm-lifecycle Chunk 5 (GOV-7Q4N) added the "A Norm Surfaced
        # Mid-Build" tripwire and PAID FOR IT in place: the ceiling held at 4600
        # (the plan's "stay green without raising budgets" success line), the
        # addition offset by compressing the Delegating and Decision-Research
        # guidance (canonical norm detail lives in docs/norms.md). The
        # retrieval-over-generation cycle (2026-07-17, MET-4V8Q) added the
        # cheap-check gate + one Common Trap and PAID FOR THEM the same way:
        # pointer form (detectors live in docs/principles.md #24) plus an
        # editorial pass over redundant phrasing. The wait-side cache-warm
        # guidance (2026-07-20, CRT-8Q6R) qualified "don't check on it" so it
        # cannot be read as "go idle", and PAID FOR IT the same way: the full
        # cadence detail lives in review-cycle.md (the file that owns per-mode
        # behavior), the Resolve-findings step dropped a why that CLAUDE.md
        # already carries, and the "Test corruption" trap went — it restated
        # "Tests never weaken" verbatim, closing sentence included. The
        # session-continuity work (2026-07-27) added chunk-close step 7 (write
        # the forward notes) and rewrote the one sentence describing the /clear
        # hook into the two-files-two-owners paragraph, and PAID FOR BOTH the
        # same way — the additions funded entirely by in-file redundancy rather
        # than by cutting content: three Common Traps that restated
        # rules stated earlier in this same file. Surviving coverage checked per
        # item, not assumed: "Silent requirement dropping" -> Working With
        # Specs' closing line + the digest + CLAUDE.md's principle roster;
        # "Pre-existing dismissal" -> the clean-baseline paragraph + the
        # injected digest; "Ignoring the Critic" -> the Blocking-findings paragraph two
        # sections down, and nowhere else — the thinnest of the three, and the
        # first to restore if the ceiling is ever raised. Plus trailing sentences
        # restating their own bullet (multi-hop, PBT, verification theater) and
        # prose fat in the intro, worktree, PR and Critic-timing paragraphs.
        # The trims took it to 4590 — one token BELOW the 4591 the addition
        # found — and the review then required step 7 to say what to write when
        # there is nothing to add (silence there fires the next session's
        # no-forward-note notice on every clean close). That cost 5, paid down
        # from 8 by compressing the same paragraph. 4595 now. Headroom is a few
        # words BY DESIGN; the next addition trims or relocates first.
        #
        # 4600 -> 4660 (2026-07-28, OWNER RULING) — the same ruling that raised
        # review-protocol.md 3530 -> 3620; full rationale lives there, in
        # TestCriticSkill.test_token_budget. What landed here is the builder's
        # half of the same rule: once zero blocking findings remain, FILE the
        # rest rather than fixing them, and re-run the gate instead of
        # inferring another round from stale output.
        #   SUPERSEDED 2026-07-29 — filing-as-default was reversed the same
        #   week it landed. building.md now reads "fix, accept, or file; never
        #   file by default" and review-cycle.md makes FILE the narrowest
        #   disposition, requiring a named trigger. Kept as the budget's
        #   accounting history, NOT as guidance: open items went 50 -> 180 in
        #   26 days under the rule this paragraph records. The two halves are
        # demand-side (here) and supply-side (the Critic's severity contract);
        # landing only one leaves the other half of the loop running, which is
        # why this file could not simply point at review-cycle.md.
        #
        # The trim-or-relocate rule above stands — overridden once, on the
        # record. Headroom is again a few words by design.
        #
        # 2026-07-29 (coverage-perf Chunk 03) added the never-ask-whether-to-
        # prepare-a-handoff prohibition and PAID FOR IT by the trim-or-relocate
        # rule, ending BELOW where it started: 4655 -> 4639, headroom 5 -> 21.
        # The rule landed as a clause on the existing chunk-close header; its
        # *rationale* (a round-trip, and a cold-cache context replay if the user
        # stepped away) went to session-digest.md, which is always injected, so
        # every session carries the why without building.md paying for it. The
        # funding was step 7's "nothing beyond the plan is a valid answer"
        # sentence, which the injected digest already states verbatim in its
        # forward-notes bullet — checked, not assumed. That makes this a dedup
        # rather than a cut; a reader who never opens building.md still gets the
        # guidance, from a surface they cannot skip.
        #
        # 2026-07-30 (record-mechanization Chunk 04) restated the coordinator
        # roster rule on two lines — it is no longer a file count but "a risk
        # surface, or 12+ judgeable files". Measured chain, every figure from
        # estimate_tokens rather than from the line above it:
        # 4657 at branch HEAD (headroom 3) -> 4672 on the first wording, OVER
        # -> 4669 after tightening both restatements -> 4648 after the trim
        # below. Headroom 3 -> 12 at that point; a later commit in the same
        # branch removed the restatements entirely (they were false for any
        # undeclared product), landing where LAST_MEASURED_TOKENS records.
        # **That table is the current reading — this narrative is history and
        # must not be read as a live figure.**
        #
        # Note for the next editor: the 2026-07-29 entry above ends at "4639,
        # headroom 21", and this change did NOT start there — Chunks 02-03 of
        # record-mechanization edited this file without updating that figure.
        # The first draft of this note inherited 4639 and its arithmetic did
        # not close. **Measure the file; do not read the previous entry's
        # ending number as your starting one.**
        # PAID FOR by the trim-or-relocate rule, not a raise. The
        # funding was the cache-warming clause of "The Critic takes time"
        # ("don't go silent either, or your prompt cache expires…"), which
        # `critic_consolidate._CACHE_WARM_DIRECTIVE` emits verbatim into the
        # consolidate no-op the caller reads WHILE waiting — checked, not
        # assumed. So the guidance now reaches the reader from the runtime at
        # the moment it applies, instead of from a guide read hours earlier;
        # a relocate whose destination already existed. 4669 -> 4648,
        # headroom 21 -> 12.
        #
        # 2026-07-31 replaced the one-line "Safe to /clear" close with the
        # three-line standing block (State / Next / Clear) and added the
        # batch-fix clause. Owner report, and it reshaped the requirement
        # twice: the rule already existed, but agents were burying a correct
        # signal mid-summary, and what a user wants after a 30-120 minute wait
        # is not a safety verdict alone — it is state, the next action and who
        # owns it, then the verdict. PAID FOR by the trim-or-relocate rule, not
        # a raise: 4652 -> 4725 on the first draft, then back under budget with
        # room to spare (the live figure is in LAST_MEASURED_TOKENS above; this
        # chain deliberately stops short of it, because an endpoint written here
        # is a hand-maintained copy of a machine-held number and goes stale on
        # the next edit — which is what happened twice in this branch alone).
        # Fundings, each a
        # relocate to a surface the reader cannot skip rather than a cut:
        # (1) the block's RATIONALE (why three lines, the three failure modes,
        # what counts as "outstanding") went to reflection.md, which owns the
        # work-cycle boundary, and to BOTH digests, which are always injected —
        # this file keeps the three line-labels and a pointer; (2) the
        # fix-strategy detail (which writes stay free mid-review) went to
        # `critic_consolidate._BATCH_FIX_DIRECTIVE`, which the runtime emits
        # with the findings themselves, so this file keeps one clause;
        # (3) "Two session files" dropped the rescued-hop gloss that
        # session-digest.md states, and step 7 its blind-append gloss that both
        # digests state — checked, not assumed; (4) the evidence-model paragraph
        # condensed to a pointer at review-cycle.md, the file that owns it;
        # (5) the Verify/Code bullet dropped a parenthetical re-listing the
        # ingest flags named one clause earlier, and Persist-plans a clause
        # that line 11 already states. Two trims were REVERTED because tests
        # pinned them as contracts (the seven goal names, "Never blind-append")
        # — the funding was found elsewhere rather than the tests weakened.
        # One correction rode along and cost nothing: the Blocking/Warnings
        # paragraph said warnings "should be addressed", which review-cycle.md
        # § "The review loop terminates" names BY FILE as the cause of the
        # round pump — it now says warnings and notes gate nothing and are
        # dispositioned. The next addition trims or relocates — read the live
        # headroom off LAST_MEASURED_TOKENS against the assertion below rather
        # than from this narrative, which is history. A figure written here was
        # stale twice in one branch (4655 survived a trim to 4646, and this line
        # said "Headroom 5" above an assertion permitting 14) — the same
        # copy-forward this table was built to end.
        #
        # 2026-08-04 added the builder-side inert-count rule, from ZERO headroom
        # (+0, the tightest this file has ever started an edit), and PAID FOR IT
        # by the trim-or-relocate rule. Two Common Traps went, each checked
        # rather than assumed:
        #   "Gold plating" -> CLAUDE.md's always-loaded principle roster carries
        #   P12 verbatim, the session digest's stance line says "do what was
        #   asked - no more", and "Working With Specs" closes on it. Covered on a
        #   surface the reader cannot skip, which this file's own history calls a
        #   dedup rather than a cut.
        #   "Verification theater / mock-as-implementation" -> the Verify step in
        #   THIS file, both halves: "Launch it, call it, inspect output" and
        #   "mocks are not verification". A trap restating a rule stated earlier
        #   in the same file is the exact class three earlier traps were cut as.
        # Plus three micro-relocates: the Critic's per-mode wall-clock figures
        # (review-cycle.md owns per-mode behavior and its table has a Target
        # wall-clock row -- this file now points), the gloss on "signals" (the
        # same sentence already routes the reader to review-protocol.md for
        # definitions), and "resets nothing and" in the compaction paragraph,
        # which the session paragraph four lines above states of `compact`.
        # NOT cut, and worth recording because it was the obvious candidate: the
        # `changes_referenced`/`changes_unjudged` parenthetical. doctor/SKILL.md
        # points HERE for the evidence shape, so this file is its referenced
        # home, not a copy of one.
        # RAISED 4660 -> 4810 (2026-08-05, #594). Paid for by ACCEPTING the cost,
        # not by offsetting it, and the attempt to offset is why: the two
        # delegation hazards added here (a worktree-isolated subagent reads HEAD,
        # so uncommitted governing artifacts are invisible; a shared-worktree
        # subagent shares your git INDEX, so a pathspec-less commit takes its
        # staged work) are +146 against 3 tokens of headroom. Three candidate
        # trims were tried and reverted: the standing block and the
        # warnings-gate-nothing rule are both pinned by tests in this class —
        # and `test_closing_line_is_on_every_surface_that_claims_it` records
        # that an EARLIER budget trim was already funded by relocating that
        # rule's rationale, so the redundancy a fresh trim would harvest has
        # been spent once already. One trim DID land and is counted in the +146
        # net: the Modes section lost its restatement of the mode-inference rule
        # that line ~100 already owns. Recorded because "three trims tried and
        # reverted" understated what was harvested, and a budget note that
        # misreports its own accounting is the thing this table exists to stop.
        # Relocating prose to another file was rejected
        # outright: it moves cost between files without reducing the total
        # footprint, which is the only number that matters.
        # What the +146 buys: the shared-index hazard has already produced a
        # real commit that deleted three test files under a message asserting no
        # test was deleted, and the HEAD-snapshot hazard put a subagent's
        # governing artifact in contradiction with its own prompt.
        # Retiring the derived views (2026-08-08) had to land two changes here
        # and cost +1 net against a 3-token headroom: the Status paragraph gained
        # the tick-AFTER-review ordering, which is newly load-bearing now that
        # ticking the last box is what disarms this hook's gates, and the
        # self-contained rule was re-derived onto "an id that CHANGES" since
        # plans are archived rather than deleted. Paid for by relocating both
        # rationales to the digests, which are always-injected where this file is
        # read on demand -- the same funding move the +146 above was taken on.
        # #648 (2026-08-12) landed NET ZERO and so moved no number here. Making
        # agent worktrees durable falsified this file's flat claim that
        # `prawduct-hook` refuses a worktree subagent's `.prawduct/` write --
        # true only on the harness's scratch branch now, and a dispatcher reads
        # this line as a backstop. The qualification was funded by two trims in
        # the same pass, both pure restatement: "See Modes below" (the Modes
        # section already back-references the inference rule it follows) and
        # "; never file by default" (the very next clause states the same rule
        # positively, and better). Recorded because a self-funded change is the
        # one most likely to go unlogged -- the ledger is for what was spent
        # AND what paid, not only for movements in the total.
        # The suite-total rule (2026-08-14) landed NET ZERO — the file measures
        # 4806 before and after, so LAST_MEASURED_TOKENS did not move. The
        # addition is one clause on the Same-decay paragraph, which already owns
        # "a count nothing reads is not worth writing"; it names the instance
        # that outlived the generic rule, since ten governed products maintained
        # a hand-kept test count for a year under it. **Its first draft was a
        # separate bullet on the Verify step at +180, and it also tripped
        # `test_no_suite_total_claims`' count-slot guard by quoting the shape it
        # was forbidding** — both facts recorded because the rewrite that fixed
        # the second is what made the first affordable. Paid for by four trims,
        # each pure restatement or a second example of a point already made: the
        # comments rule's second inline example, the Confidence Check's
        # restatement of what its own `discovery.md` pointer implies,
        # consolidate's parenthetical about the SubagentStop trigger, and two
        # words apiece in the research-presentation and cheap-check lines.
        tokens = estimate_tokens(self.content)
        # LOWERED 4730 -> 4718 (2026-08-19, #687): the work-cycle re-pricing was
        # funded by collapsing the Modes section's three pointers to one, and the
        # cut exceeded the addition. Ratcheted in the same commit.
        # LOWERED 4810 -> 4730 (2026-08-19), the same commit that cut the
        # standing-block restatement. A cut that leaves its own slack behind is
        # a cut the next edit spends silently: the drift pin only asks the next
        # editor to update the READING, while this ceiling is the hard gate, so
        # 90 tokens of unratcheted headroom disarms it for the next 89. Every
        # other budgeted file in this module sits within ~1-34 tokens of its
        # ceiling; this restores building.md to that posture and keeps the
        # trim-or-relocate rule meaning what it says.
        # RAISED 4718 -> 4800 (2026-08-21, owner ruling, scoped to the delegation
        # feature; the standing prefer-trimming-over-bumping posture is unchanged).
        # The rule landed net-zero FIRST and the raise bought only its reason. The
        # delegation guidance replaced "run the full suite before and after" — the
        # instruction that had every parallel delegate racing a whole suite on one
        # box — with a narrowest-run ceiling, paid for in place: ownership of the
        # combined run had been stated three times and is now stated once, plus an
        # editorial pass over the section. What would not fit at 4718 was the rule's
        # *why* — a runner whose workers die under N racing suites typically neither
        # re-queues their tests nor fails the run, so the box reports a green that
        # skipped a part nobody can name. That sentence is what stops "never the full
        # suite" from reading as a rigor discount and being softened later, which is
        # exactly how the wrong instruction survived: nothing said what it was for.
        # Requirements and the sweep behind them:
        # .prawduct/artifacts/delegation-and-verification-cost-discovery.md.
        # RATCHETED 4800 -> 4775 (2026-08-21) by the delegation chunk that
        # spent the raise. The pointer to `methodology/delegation.md` was funded
        # by a class the raise had never been audited for — the accounting is in
        # LAST_MEASURED_TOKENS above — and the cut came in 13 tokens over the
        # addition. Slack left behind is a loan the next edit collects silently
        # and green, so the ceiling moves with the cut.
        # RATCHETED AGAIN 4775 -> 4765 (2026-08-21, Chunk 04's cumulative, R-13).
        # RATCHETED AGAIN 4765 -> 4762 (2026-08-21): `closed-by:` left the
        # mutable-id exemption list, which the reading's entry narrates.
        # The `How:` line had to reach for the `Delegate verification` row a
        # project may already have ratified — without it a coordinator writes a
        # brief inventing a ceiling beside the owner's, which is the retyping the
        # whole feature exists to end. Paid in place and then some: the *why*
        # above stays, but its MECHANISM (workers dying under N racing suites,
        # not re-queued, not failing the run) is `delegation.md`'s canonical
        # unattributable-green bullet, restated here in full. What this file
        # needs is that it fails SILENTLY; what it does not need is the retelling.
        # Net -10, and the ceiling moves with it rather than banking the slack.
        # RATCHETED AGAIN 4762 -> 4757 (2026-08-21): the ad-hoc delegation
        # pointer landed and the section got smaller anyway, because the
        # pointer's table of contents went with it. The ceiling moves by the
        # same -5 rather than banking it — unratcheted slack is a loan the next
        # edit collects silently and green.
        # The live-review edit rule (2026-09-12) landed +2 net (4754 -> 4756),
        # so the ceiling does NOT move — it is spent out of the 3 tokens of
        # headroom the last ratchet left, leaving 1.
        # The addition is the read-don't-edit rule on the wait-time paragraph:
        # `critic-begin` snapshots a tree, so editing a reviewed file voids the
        # review and the suite evidence together, and `test-status` cannot see
        # it. Recorded because a self-funded change is the one most likely to go
        # unlogged. What paid, each pure restatement or detail the pointer
        # beside it already owns — no count, because the first draft of this
        # entry said "four" and the review found five: the Cumulative-Critic-gate
        # paragraph (its ordering is "Resolve findings", its existence is Modes,
        # its mechanics are pr/SKILL.md); the "Tuning a mechanism you haven't
        # read" trap's tail (the cheap-check gate lists the trap verbatim as a
        # detector); the coordinator roster's three roles (the next sentence
        # sends the roster rule to review-cycle.md); the build cycle's "Update
        # build plan Status" bullet (chunk-boundary step 5 carries it verbatim);
        # and two words off the wait-time paragraph's own tail.
        # ONE trim was attempted and REVERTED: "major" in the
        # "Uninvestigated decisions" trap. It reads as restatement and is not —
        # § Decision Research is where "major" is DEFINED (lock-in,
        # pervasiveness, structural impact, external dependency, volatility), so
        # the word is the trap's only link to that predicate, and without it the
        # line asserts that every choice owes research. A trim that changes an
        # instruction's SCOPE is not funding, whatever it saves.
        # The narrative why lives in the learnings entry this cycle wrote.
        # RATCHETED AGAIN 4757 -> 4755 (2026-09-02): the lookup-skill sentences
        # were rewritten to the harness-loaded model and the `/clear` list
        # stopped naming a reflections archive that no longer exists. The
        # ceiling moves by the same -2 the reading did.
        # RAISED 4757 -> 4790 on 2026-09-02 (#685), by declaration and with its
        # reason, because neither of the two ways to pay in place was sound
        # here. The reflection gate stopped keying on an active build plan and
        # started grading a reflection's shape; this file's "Reflect — now" step
        # told the builder to write something that gate refuses. The addition is
        # the shape itself, in the step whose output is graded. Funding it by
        # cutting elsewhere in this file would have spent a clause defended by
        # nothing to protect a clause defended by nothing, and funding it by
        # cutting the shape back down reintroduces the defect. One over the
        # reading, so nothing is banked and the next addition is under the
        # standing trim-or-relocate rule with nothing to collect silently.
        # MERGED 2026-09-02: Chunk 02's cut and Chunk 03's raise landed together;
        # the number below is the measured merge (B's delta + C's delta), not either side.
        # RATCHETED 4788 -> 4785 (2026-09-03): the pointer to the standing block
        # got shorter when the block moved to its own guide.
        # MERGE 2026-09-15 (#759 develop sync): ceiling is one over the merged
        # reading — both lineages above are history and stand as written.
        # RATCHETED 4787 -> 4781 (2026-09-17, review-stages Chunk 03): the
        # retired fail-safe clause left the Modes pointer; see LAST_MEASURED_TOKENS.
        # RAISED 4781 -> 4911 (2026-09-17, review-stages Chunk 05), by
        # declaration and with its reason. This file is the only home for the
        # inner-loop verification ceiling: the chunk's acceptance criterion is
        # that a reader who stops at the build cycle knows what to run while
        # iterating and when the whole suite is owed, WITHOUT opening
        # `delegation.md`, so relocating it is the one thing that cannot pay.
        # The two short-plan pointers sit at the steps that decide the
        # question. What was paid in place is accounted in LAST_MEASURED_TOKENS
        # above — the shared *why* is now stated once instead of twice. Cutting
        # further would have spent a clause nothing defends to fund a clause
        # nothing defends, which is the move the standing rule refuses. One
        # over the reading, so nothing is banked.
        # RATCHETED 4911 -> 4909 (2026-09-18, test-status-clause) with the
        # correction that shrank the reading — see LAST_MEASURED_TOKENS.
        # RATCHETED 4911 -> 4907 (2026-09-18, pr-review-payload Chunk 02) in the
        # same commit as the cut that earned it — an unratcheted slack is a loan
        # the next edit collects silently and green.
        # MERGE 2026-09-19 (767 develop sync): ceiling is one over the MERGED
        # reading (4904), which is below both lineages because both cuts landed.
        # Taking either side's number would bank the other side's cut as slack.
        # RAISED 4911 -> 5021 (2026-09-18, test-report-scope), by declaration
        # and with its reason. § Test Discipline gains a standing requirement
        # that had no surface reaching the builder: the report is a side effect
        # of every run, and the invocation's scope is recorded beside it. The
        # detail — schema, reader's rules, per-ecosystem wiring — went to
        # `docs/test-report-contract.md`, which is on-demand, so the bullet here
        # is the only thing a builder who never opens that file will read. The
        # payment alternatives are argued in LAST_MEASURED_TOKENS above; both
        # would have spent a clause to fund a clause. One over the reading, so
        # nothing is banked.
        # MERGE 2026-09-19 (test-report-scope develop sync): one over the
        # MEASURED merged reading (5015). Taking either side would bank the
        # other's delta as silent slack.
        # RAISED 5039 -> 5056 (review-interval-extension PR review, 2026-09-22) — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 5056 -> 5073 (#820, suite at the boundary, 2026-09-23) — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 5094 -> 5117 (review-friction, 2026-09-25) — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 5117 -> 5123 (clear-verdict-coherence, 2026-09-27) — see LAST_MEASURED_TOKENS. Declared.
        # LOWERED 5123 -> 5080 (opus-55-w4, 2026-09-28): slice B's cuts, one over
        # the reading — see LAST_MEASURED_TOKENS.
        # RAISED 5080 -> 5295 (requirements-alignment w1, 2026-10-09) — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 5295 -> 5328 (requirements-alignment w1 boundary review) — see LAST_MEASURED_TOKENS. Declared.
        # LOWERED 5322 -> 5316 (work-unit binding, 2026-10-24): one over the reading — see LAST_MEASURED_TOKENS.
        # LOWERED 5316 -> 5294 (chunk-status, 2026-10-25): one over the reading — see LAST_MEASURED_TOKENS.
        # RAISED 5294 -> 5298 (evidence-transport, 2026-10-25) — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 5298 -> 5308 (flaky-rerun, 2026-10-26) — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 5308 -> 5368 (audit-guidance, #1135, 2026-11-10) — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 5368 -> 5375 (critic-trim merged with audit-guidance, 2026-11-10) — see LAST_MEASURED_TOKENS. Declared.
        # LOWERED 5375 -> 5368 (pr-reviewer-fold, 2026-11-11) with the reading.
        # LOWERED 5368 -> 5360 (asks-last, 2026-11-11) with the reading's cut.
        # RAISED 5368 -> 5405 (review-round-cost, #900, 2026-11-11) — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 5405 -> 5416 (review-round-cost Critic round, R-8) — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 5360 -> 5409 (merge with develop, 2026-11-12): both branches' declared raises summed — see LAST_MEASURED_TOKENS.
        # LOWERED 5409 -> 5407 (testament-evidence-wiring, 2026-11-13) with the reading's cut.
        # RAISED 5407 -> 5667 (backlog-roi Chunk 09, #1034 + #678, 2026-11-18) — see LAST_MEASURED_TOKENS. Declared.
        # LOWERED 5667 -> 5659 (backlog-roi-wave2 Chunk 04, #723) with the reading — see LAST_MEASURED_TOKENS.
        # LOWERED 5659 -> 5657 (delegate-ceiling-whole-tree-guards, 2026-11-22) with the reading — see LAST_MEASURED_TOKENS.
        # LOWERED 5657 -> 5652 (same scope, Critic round on a04758d4) with the reading — see LAST_MEASURED_TOKENS.
        # LOWERED 5652 -> 5650 (test-determinism, 2026-11-24) with the reading — see LAST_MEASURED_TOKENS.
        # RAISED 5650 -> 5688 (duplicate-groups, #1170, 2026-11-29): "Resolve findings" says a
        # likely-duplicate group is handled once and resolved per id, the rule `next_action`
        # carries; no clause there restates another file, so nothing was cut to fund it. Declared.
        # RAISED 5688 -> 5715 (chunks-named-at-boundary, #1261) — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 5715 -> 5821 (test-proportionality Chunk 01) — see LAST_MEASURED_TOKENS. Declared.
        # LOWERED 5821 -> 5818 (parallelize-cheap-work, 2026-12-03) — see LAST_MEASURED_TOKENS.
        # RAISED 5818 -> 5866 (ci-retry, 2026-12-07) — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 5866 -> 5879 (per-command evidence findable, 2026-12-09) — see LAST_MEASURED_TOKENS. Declared.
        # LOWERED 5879 -> 5875 (review-loop-gaps, 2026-12-17) with the reading — see LAST_MEASURED_TOKENS.
        # LOWERED 5875 -> 5792 (cut-session-reflection, 2026-12-24) with the reading — see LAST_MEASURED_TOKENS.
        # LOWERED 5792 -> 5789 (preference-rows-decide, 2026-12-24) the same way.
        assert tokens < 5787, f"building.md is ~{tokens} tokens, should be <5787"


# =============================================================================
# discovery.md, planning.md, reflection.md
# =============================================================================


class TestDelegationGuide:
    """`methodology/delegation.md` — the sixth `/prawduct:methodology` topic.

    The design is guidance, not mechanism (owner rulings, 2026-08-21;
    `.prawduct/artifacts/delegation-and-verification-cost-discovery.md` §6-7):
    prawduct states the goal and the considerations, and the coordinator — which
    can see the machine, the project and the moment's load — chooses how. The
    failure mode of a guidance feature is mechanism creeping back in as
    helpful-sounding prose, so the bar below is a NEGATIVE one as much as a
    positive one.
    """

    content = read_file("methodology/delegation.md")

    def _anti_pattern_bullets(self) -> list[str]:
        section = self.content.split("## Anti-patterns", 1)[1].split("\n## ", 1)[0]
        return [ln for ln in section.splitlines() if ln.startswith("- **")]

    def test_every_anti_pattern_carries_a_tell(self):
        """A tell is what makes an anti-pattern fire at the moment of the error.

        Without one it reads as true afterwards and changes nothing — the
        `learnings.md` preamble's "delivery is not descent". This is the check
        that keeps the section from decaying into a list of names, which is the
        cheapest way for it to look complete while doing nothing.
        """
        bullets = self._anti_pattern_bullets()
        assert len(bullets) >= 7, (
            f"the anti-pattern list has {len(bullets)} entries; the discovery "
            "sweep found seven, each observed in a real transcript"
        )
        tell_less = [b.split("**")[1] for b in bullets if "*Tell:*" not in b]
        assert not tell_less, (
            f"anti-pattern(s) with no tell: {tell_less}. A rule without one is "
            "read afterwards rather than fired at the moment of the error"
        )

    def test_the_guide_opens_with_the_default_and_the_five_things_that_hold(self):
        """R18, renegotiated for #1133. The guide once went straight to how
        (owner review, 2026-08-21: it "leaps right into the weeds"), and the fix
        was a stated DEFAULT leading it. The owner-approved draft (#1133, ruling
        2026-11-10) is now that lead: the default, the cases that defeat it, and
        five things that hold however the coordinator arranges the work.

        Order is asserted, not just presence: the draft must be read before any
        reference section, because everything beneath it is reference to it.
        A default with no defeating cases is a mandate, and one with no route
        to the project's own policy cannot hear `off`.
        """
        lead = self.content.split("\n## ", 1)[0]
        assert lead.index("**Default:") < lead.index("Five things hold"), (
            "the default no longer leads the guide"
        )
        assert "finish it sooner" in lead and "won't collide" in lead, (
            "the default no longer names its two terms (wall clock, and pieces "
            "not colliding) — without both it reads as 'delegate more'"
        )
        assert "Stay serial" in lead, (
            "the default has no cases that defeat it, which makes it a mandate"
        )
        for held in (
            "**Tell the user.**",
            "**Delegates run on Opus- or Sonnet-class models, and you choose.**",
            "**Delegates do not run heavy tests.**",
            "**One integration branch.**",
            "**Nothing outlives the cycle unrecorded.**",
        ):
            assert held in lead, (
                f"the lead lost {held!r} — the draft's five things are the "
                "owner-approved text and each one is load-bearing"
            )
        assert "`project-preferences.md` → `Delegation`" in lead, (
            "the disclosure no longer tells the user where to change the "
            "policy, so `off` and approve-first have no way to be said"
        )

    def test_a_dispatch_names_the_model_and_sets_effort(self):
        """#1133 plus the owner ruling of 2026-11-10 on cost: a dispatch that
        names no model inherits the coordinator's, which on a tier stronger
        than Opus-class is the costliest choice made by accident — N times
        over in a fan-out. And the host sets a subagent's effort only when
        instructions explicitly ask, so the guide must be that ask.
        """
        section = self.content.split("## Model and effort are yours to set", 1)
        assert len(section) == 2, "the model-and-effort section is gone"
        body = section[1].split("\n## ", 1)[0]
        assert "**Always name the model at dispatch.**" in body
        assert "inherits yours" in body, (
            "the guide no longer says what an unnamed model does, which is the "
            "reason to name it"
        )
        assert "never the default" in body, (
            "a delegate on the coordinator's own stronger tier is no longer "
            "marked as the deliberate exception"
        )
        assert "explicitly ask" in body and "effort" in body, (
            "the guide no longer asks for reasoning effort explicitly, and the "
            "host sets it only when instructions do"
        )
        bullet = next(
            (b for b in self._anti_pattern_bullets() if "inherited model" in b.lower()),
            None,
        )
        assert bullet is not None and "*Tell:*" in bullet, (
            "the inherited-model anti-pattern lost its tell"
        )

    def test_reviewer_dispatch_is_left_to_its_own_skills(self):
        """The draft says a review-shaped piece takes the stronger model. That
        is about delegates; the Critic's reviewers are dispatched by its own
        skill. The guide must route there without asserting what that skill
        decides, because that norm is the owner's to amend separately.
        """
        body = self.content.split("## Model and effort are yours to set", 1)[1]
        body = body.split("\n## ", 1)[0]
        assert "governed by its own skill" in body
        assert "inherit the session model" not in body, (
            "the guide restates the reviewer-model rule it does not own"
        )

    def test_the_wall_clock_comparison_survives_plan_time(self):
        """The partition decision is drawn with chunk boundaries, before any
        brief exists — so a qualifier phrased in terms of briefs is unusable at
        the exact moment it applies. The first draft said "compare the plan as
        you will actually brief it", which is that defect.

        What makes it work is that the bound is a property of the CHUNK, and a
        chunk's deliverables are declared. Pinned on the plan-time form of the
        question, because that is the half a rewrite would drop.
        """
        section = self.content.split("## When serial is right", 1)[1].split("\n## ", 1)[0]
        assert "prove each chunk on its own" in section, (
            "the wall-clock qualifier no longer states its plan-time form, so it "
            "cannot be applied where the partition is actually decided"
        )
        assert "not scoped tightly enough" in section, (
            "the guide dropped what an unanswerable chunk MEANS — which is the "
            "qualifier's second yield and the more useful one"
        )

    def test_the_guide_states_the_goal_and_who_owns_integration(self):
        """Renegotiated for #1133. The guide used to say "Who integrates — you";
        the owner's standing pattern is an integrator subagent holding the
        integration branch, and the draft allows it. What did NOT move is
        governance: review, project state and the done decision stay with the
        coordinator, and the integrator is the one delegate that runs heavy
        tests. Pinned on both halves so neither drifts back.
        """
        lower = self.content.lower()
        assert "nothing beyond it" in lower, "the goal sentence (R1) is gone"
        assert "dedicated integrator subagent" in self.content
        assert "Review, project state and the decision that the work is done stay with you" in self.content
        assert "an integrator is the one delegate that runs heavy tests" in lower
        assert "who integrates** — you." not in lower, (
            "the brief contract went back to saying only the coordinator may "
            "integrate, contradicting the draft"
        )

    def test_the_brief_contract_is_qualitative_not_a_template(self):
        """R5: what must be SAID, not a template that says it.

        The tell of the wrong shape is a fill-in-the-blank form, so this pins
        both halves — the ceiling is named, and the guide disclaims the template.
        """
        assert "verification ceiling" in self.content
        assert "not a template" in self.content.lower(), (
            "the brief section no longer refuses to be a template, which is the "
            "one sentence stopping the next editor from writing one"
        )

    def _ceiling_bullet(self) -> str:
        return next(
            ln for ln in self.content.splitlines() if ln.startswith("- **A verification ceiling**")
        )

    def test_the_ceiling_takes_the_ratified_row_first_and_adds_the_whole_tree_guards_either_way(self):
        """A delegate's narrow run never reads the files a whole-tree guard
        checks, so a file it wrote broke such a guard only at the merge: twice
        in one batch, while the rule lived only in a learnings file. The bullet
        is where a brief's ceiling is written, so it carries the class. It must
        also say how the class meets a ratified `Delegate verification` row.
        Without that, a coordinator honouring the row drops the guards, or adds
        them and so writes a ceiling beside the owner's, which the same bullet
        forbids. The row sets the narrow part, and the guards are added on top.
        """
        bullet = self._ceiling_bullet()
        assert "`Delegate verification` row first" in bullet
        assert "whole-tree guards" in bullet
        assert "Either way, add" in bullet, (
            "the ceiling bullet must say the guards are added whether or not a "
            "`Delegate verification` row is ratified"
        )
        tells = [b for b in self._anti_pattern_bullets() if b.startswith("- **The narrow green.**")]
        assert tells and "whole-tree guard" in tells[0], (
            "the narrow-green anti-pattern and its tell are the dispatch-time "
            "check for the ceiling bullet"
        )

    def test_the_guide_names_no_consumer_test_vocabulary(self):
        """§6 of the discovery artifact, and the easiest bar to violate while
        writing helpful prose: prawduct must not name a consumer's test command,
        runner, marker or tier. Consumers' regimes are not knowable in advance,
        and naming one is how a framework-defined taxonomy grows back.
        """
        lower = self.content.lower()
        forbidden = [
            "pytest", "vitest", "jest", "npm test", "maxworkers", "-n auto",
            "xdist", "testmon", "--maxprocesses", "makefile", "justfile",
        ]
        found = [f for f in forbidden if f in lower]
        assert not found, (
            f"delegation.md names a consumer's test toolchain: {found}. The "
            "guidance is qualitative; the project maps it to its own regime"
        )

    def test_the_unattributable_green_names_the_record_that_answers_it(self):
        """R16. Every other anti-pattern here is a tell and nothing more,
        because the remedy is a judgment the coordinator makes. This one is the
        exception: the record `.test-evidence.json` is prawduct's own artifact,
        it could not say a run was degraded, and no guidance to a coordinator
        fixes a record the framework owns (ruling 9). So the bullet carries the
        route, and this pins it TO THAT BULLET — the sentence is useless
        anywhere else in the file, because the reader it exists for has just
        caught themselves accepting a green they cannot attribute.

        The flag string is asserted against the hook that implements it, not
        just against the prose. A guide naming a flag nobody accepts is worse
        than one naming none.
        """
        bullet = next(
            (b for b in self._anti_pattern_bullets() if "unattributable" in b.lower()),
            None,
        )
        assert bullet is not None, "the unattributable-green anti-pattern is gone"
        assert "--degraded" in bullet, (
            "the anti-pattern states the tell and leaves the reader nowhere to "
            "go — the record can say a run was degraded, and this is the only "
            "place a coordinator catching themselves would learn it"
        )
        hook = read_file("bin/prawduct-hook")
        assert '"--degraded"' in hook, (
            "the guide names a flag the hook does not accept — the flag was "
            "renamed or removed without the guidance following it"
        )

    def test_the_guide_points_back_at_the_dispatch_mechanics(self):
        # The split is deliberate: judgment here, mechanics in building.md.
        # Restating either side is how the two drift apart.
        assert "/prawduct:methodology building" in self.content

    def test_building_md_reaches_the_guide(self):
        """A guide nothing reaches is not a deliverable.

        `building.md` § Delegating Work to Subagents is where a builder already
        is when the question arises, so the pointer has to be IN that section —
        a mention elsewhere in the file is met before there is a decision to
        make, or not at all.
        """
        building = read_file("methodology/building.md")
        section = building.split("## Delegating Work to Subagents", 1)[1]
        section = section.split("\n## ", 1)[0]
        assert "/prawduct:methodology delegation" in section, (
            "building.md's delegation section does not route to the guide"
        )


class TestAdHocDelegation:
    """`delegation.md` § Work no plan anticipated — the OTHER trigger.

    The parent feature governs a partition drawn at plan time. This one covers
    work that arrives when no plan anticipated it: a tangent raised mid-chunk,
    or work the agent was about to propose backlogging. Requirements R1-R9 and
    R13, `.prawduct/artifacts/adhoc-delegation-discovery.md` §4-5.

    **Why the bar here is placement and completeness rather than wording.** The
    sibling class above already holds the negative bar this section inherits
    unchanged (no consumer test vocabulary, no template, no mechanism creeping
    back as prose) — it reads the whole file, so nothing needs restating. What
    this class adds is what the ad-hoc trigger alone can get wrong: a rule that
    silently drops one of the four permitted requirements paths, an anti-pattern
    list that decays into names, or a section that states the decision without
    the debt that makes it different from plan-time delegation.
    """

    content = read_file("methodology/delegation.md")
    HEADING = "## Work no plan anticipated"

    def _section(self) -> str:
        assert self.HEADING in self.content, "the ad-hoc section is gone"
        return self.content.split(self.HEADING, 1)[1]

    def _dispatch(self) -> str:
        """`## Dispatch and reaping` — where the brief-in-the-worktree record,
        isolation and reaping now live. They used to sit inside the ad-hoc
        section; #1133 made delegation the default for plan-time work too, and
        every delegate is dispatched, recorded and reaped the same way, so the
        mechanics moved up to serve both triggers. The assertions below are the
        ad-hoc requirements unchanged, read where the text now lives."""
        heading = "## Dispatch and reaping"
        assert heading in self.content, "the dispatch section is gone"
        return self.content.split(heading, 1)[1].split("\n## ", 1)[0]

    def _anti_pattern_bullets(self) -> list[str]:
        section = self._section().split("### Anti-patterns, ad-hoc", 1)[1]
        # Bounded, though the list is last in the file today: an unbounded scan
        # silently absorbs the bullets of whatever section is appended next, and
        # the count assertion below would then pass on somebody else's list.
        section = section.split("\n## ", 1)[0]
        return [ln for ln in section.splitlines() if ln.startswith("- **")]

    def test_the_section_comes_after_the_contract_it_extends(self):
        """Placement is the substance, same as the sibling class's ordering
        check. The ad-hoc section says "everything above binds unchanged" — a
        reader who meets that claim BEFORE the brief contract and the
        verification ceiling has been handed a reference to prose they have not
        read, and the sentence that keeps this feature from restating the parent
        is exactly that reference.
        """
        assert self.content.index("## What a brief must say") < self.content.index(
            self.HEADING
        ), (
            "the ad-hoc section now precedes the brief contract it defers to, so "
            "its 'everything above binds unchanged' points at nothing yet"
        )

    def test_the_decision_is_three_way_and_the_policy_dial_is_reachable(self):
        """R1, R2. Two failure modes, one test.

        A section that offers only *delegate or not* turns every tangent into a
        binary and loses the answer that is usually right — backlog it. And a
        default with no dial is a mandate: `off` is a complete answer the owner
        can give, and it only reaches the agent if the guide names where it is
        written.
        """
        section = self._section()
        lower = section.lower()
        for option in ("do it now", "delegate it", "backlog it"):
            assert option in lower, (
                f"the three-way decision no longer offers {option!r} — a tangent "
                "with fewer than three answers is a decision the guide has "
                "already made for the reader"
            )
        assert "project-preferences.md" in section and "`off`" in section, (
            "the delegation-first default no longer routes to the project's own "
            "policy row, so a repo that has said `off` cannot be heard"
        )

    def test_the_requirements_bar_states_all_four_paths(self):
        """R4. The bar is absolute and the paths are a CLOSED list — the owner's
        ruling was four and no fifth. A guide that drops one path pushes the
        reader to invent it, and the path most easily dropped is the one that
        costs the coordinator nothing to skip: the delegate stopping and
        demanding requirements.
        """
        lower = self._section().lower()
        paths = {
            "stated in the brief": "state them in the brief",
            "an artifact referenced": "reference an artifact",
            "drafted by the delegate": "drafts them as its first deliverable",
            "the delegate refuses": "stops and demands them",
        }
        missing = [name for name, phrase in paths.items() if phrase not in lower]
        assert not missing, (
            f"the requirements bar no longer offers: {missing}. Four paths and "
            "no fifth was the ruling; a reader who cannot find their path "
            "invents one, which is the un-ratified requirement anti-pattern"
        )

    def test_drafted_requirements_come_back_proposed(self):
        """R5, and the sharp edge of path three. A delegate drafting
        requirements is doing discovery, and discovery output that arrives
        already implemented reads as ratified — the branch's existence standing
        in for approval. The word `proposed` is what stops that, so it is
        pinned rather than left to phrasing.
        """
        lower = self._section().lower()
        assert "proposed" in lower, (
            "drafted requirements no longer come back marked proposed, so a "
            "delegate's discovery arrives pre-ratified by the branch it sits on"
        )
        assert "ratif" in lower, (
            "the section names no ratification step, which leaves the debt "
            "path three creates with nobody owed it"
        )

    def test_the_integration_debt_and_who_cannot_pay_it_are_stated(self):
        """The reframe the whole feature rests on. A delegated tangent is not
        finished work, and the trigger that produced it — a context that is full
        — guarantees the agent that incurred the debt is not the one who pays.
        Without that sentence the section reads as a spawn mechanism, which is
        the design the discovery artifact rejected.
        """
        lower = self._section().lower()
        assert "integration debt" in lower, (
            "the section no longer names what comes back as a debt, so a "
            "delegated tangent reads as done"
        )
        assert "on disk" in lower and "held in memory" in lower, (
            "the section dropped WHY the debt has to be recorded — a debt "
            "living only in the dispatching agent's context evaporates at the "
            "next /clear, and that is the whole reason the record exists"
        )

    def test_the_brief_is_the_dispatch_record_at_a_named_path(self):
        """R8. The brief was always required; writing it INTO the worktree is
        what makes it the dispatch record, and what makes an abandoned worktree
        detectable from the filesystem without inventing state.

        The path is pinned because a probe depends on it. The negative half is
        pinned too: the discovery artifact rules out a registry, schema or lease
        (§6), and the prior design collapsed for proposing exactly those.
        """
        section = self._dispatch()
        assert ".prawduct/.delegate-brief.md" in section, (
            "the brief has no named location, so nothing can find an abandoned "
            "delegate worktree without a registry — which is the design that "
            "was ruled out"
        )
        lower = section.lower()
        for refused in ("registry", "schema", "lease"):
            assert refused in lower, (
                f"the section no longer refuses a {refused}, which is the "
                "sentence stopping the next editor from adding one"
            )

    def test_a_delegate_reaches_its_worktree_by_isolation_not_by_path(self):
        """The dispatch shape is pinned because the obvious one silently fails.
        A worktree the coordinator creates and names in the prompt does not
        hold: the harness keeps no Bash `cd` between calls, and a skill forks
        in the session's own directory, so the delegate's commits and reviews
        land in the coordinator's checkout and report success. Harness
        isolation is the only shape that moves it, and the brief is writable
        because the launch result names the tree.
        """
        section = self._dispatch()
        assert 'isolation: "worktree"' in section, (
            "the ad-hoc dispatch no longer uses harness isolation, so a "
            "delegate is placed by a path its own Bash calls do not keep"
        )
        assert ".claude/worktrees/agent-<id>" in section, (
            "the section no longer says where an isolated delegate's tree is, "
            "so the coordinator cannot write the brief into it"
        )
        lower = section.lower()
        assert "does not persist" in lower, (
            "the section dropped WHY a pointed-at worktree fails, which is the "
            "sentence stopping the next editor from restoring that shape"
        )

    def test_dispatch_is_bounded_by_whether_this_session_can_reap_it(self):
        """R9. The worst outcome available is not a bad delegate — it is an
        unreapable one: compute spent, no result read, a worktree orphaned. The
        comparison that prevents it (expected runtime against remaining useful
        context) has to be in the guide, because nothing measures it for you.
        """
        lower = self._dispatch().lower()
        assert "reap" in lower, "the section states no reapability bound"
        assert "backlog" in lower, (
            "the reapability bound names no alternative, so 'cannot reap' has "
            "no answer and the reader dispatches anyway"
        )
        assert "work-cycle boundary" in lower, (
            "reaping lost its timing — a reap that fires mid-flow is the "
            "focus-protecting mechanism breaking focus"
        )

    def test_every_ad_hoc_anti_pattern_carries_a_tell(self):
        """The same bar the parent list holds, applied to the list this feature
        adds. The sibling class's check splits on the FIRST `## Anti-patterns`
        and stops at the next `##`, so it never reaches these bullets — a fact
        worth stating, because a reader assuming coverage would leave the new
        list ungraded.
        """
        bullets = self._anti_pattern_bullets()
        assert len(bullets) >= 6, (
            f"the ad-hoc anti-pattern list has {len(bullets)} entries; the "
            "discovery sweep found six, each traced to a cost the design exists "
            "to hold down"
        )
        tell_less = [b.split("**")[1] for b in bullets if "*Tell:*" not in b]
        assert not tell_less, (
            f"ad-hoc anti-pattern(s) with no tell: {tell_less}. A rule without "
            "one is read afterwards rather than fired at the moment of the error"
        )

    def test_buildings_delegation_section_names_the_ad_hoc_trigger(self):
        """R13. `building.md` carries a pointer, not the doctrine — but a
        pointer that mentions only plan-time partition is met by a builder mid
        chunk and answers a question they are not asking.

        Asserted on the SECTION, not the file, for the sibling's reason: a
        mention elsewhere is met before there is a decision to make, or not at
        all.
        """
        building = read_file("methodology/building.md")
        section = building.split("## Delegating Work to Subagents", 1)[1]
        section = section.split("\n## ", 1)[0]
        lower = section.lower()
        assert "tangent" in lower or "backlog" in lower, (
            "building.md's delegation section frames the question as plan-time "
            "only, so work arriving mid-cycle never reaches the guide"
        )


class TestAdHocDelegationBacklogPrompt:
    """R14 — the ad-hoc trigger's second moment, in `skills/backlog/SKILL.md`.

    The guide above is where the judgment lives; nobody reads it who was not
    already about to delegate. This class covers the surface that catches the
    other half: an agent whose instinct was to *file* something, at the one
    stopping point that already fires for it.

    **Why this class lives beside the guide's and not in a backlog module.**
    The bar the prompt fires on is shared with the session digest's mid-chunk
    trigger, deliberately — two prompts stating one rule. A guard that reads
    only one of the two carriers cannot see them drift apart, and the only
    module that already reads both is this one.
    (`.prawduct/artifacts/adhoc-delegation-discovery.md` §5 R14, §8.3.)

    **The skill has two `add` procedures, and the first draft only pinned one.**
    `SKILL.md`'s `### add` is the markdown-backend path; once
    `backlog_service_repo` is set, `adapter-mode.md` carries its own end-to-end
    `### add` that *replaces* it — it re-states the dedup step for itself, which
    is the tell. So a prompt living only in `SKILL.md` never fires on the
    backend this repo actually runs. The fix keeps ONE statement of the offer
    and has the adapter path route to it; the assertions below therefore read
    three carriers, not two.

    **The bar here is placement and boundedness, not wording.** A prompt in the
    wrong step of `add` is decoration, and an *unbounded* one is worse than
    absent: §8.3 names defensive asking as this feature's live risk, and a
    prompt that fires on every `add` is a prompt people route around.
    """

    skill = read_file("skills/backlog/SKILL.md")
    adapter = read_file("skills/backlog/adapter-mode.md")
    digest = read_file("methodology/session-digest.md")

    #: The qualifier both carriers fire on. Shared on purpose — see the class
    #: docstring. Rewording it is legitimate; rewording it in ONE carrier is
    #: what this pins, so re-pin here and change both together.
    QUALIFIER = "ready to build"

    def _add_step(self) -> str:
        """The `add` subcommand's body, bounded at the next subcommand.

        Unbounded, the scan absorbs `pick`'s stage-aware routing, which names
        every term below for its own reasons — the assertions would then pass
        with the `add` path carrying nothing at all.
        """
        assert "### add\n" in self.skill, "the `add` subcommand is gone"
        body = self.skill.split("### add\n", 1)[1]
        return body.split("\n### ", 1)[0]

    def test_the_prompt_precedes_the_write_and_follows_the_dedup(self):
        """Placement is the substance (the reader test, not a word test).

        Two orderings make the prompt inert. Before the dedup, it offers to
        delegate work an existing item already tracks. After the append, the
        item exists and the decision has been made by default — which is the
        exact reflex R14 exists to interrupt.
        """
        step = self._add_step()
        dedup = step.lower().index("dedup first")
        write = step.index("append the item under `## Open`")
        offer = min(
            (step.index(o) for o in ("delegate it", "Delegate it") if o in step),
            default=-1,
        )
        assert offer != -1, (
            "`add` no longer offers to delegate, so the backlog instinct has "
            "two options again and the third is never said out loud"
        )
        assert dedup < offer < write, (
            "the delegation offer moved out of its slot in `add` (dedup at "
            f"{dedup}, offer at {offer}, append at {write}): before the dedup "
            "it proposes delegating work already tracked; after the append the "
            "item is filed and the reflex has already won"
        )

    def test_the_offer_is_three_way_and_names_the_delegate_cost(self):
        """R1 and R3 (Visible Costs), at the moment the offer is made.

        A two-way offer is not the doctrine's decision, and an offer with no
        price attached is the "delegation as a way to say yes" anti-pattern
        with the framework's own voice behind it. Outstanding branches are
        part of the price: a fifth is a different proposal from a first.
        """
        step = self._add_step()
        lower = step.lower()
        for option in ("do it now", "delegate it", "backlog it"):
            assert option in lower, (
                f"`add`'s offer no longer includes {option!r} — the three-way "
                "decision has collapsed back into a binary"
            )
        assert "integration debt" in lower, (
            "`add` offers a delegate without naming what comes back with it; a "
            "branch presented as finished work is the debt this feature exists "
            "to keep visible"
        )
        assert "await integration" in lower or "awaiting integration" in lower, (
            "`add`'s offer no longer discloses how many ad-hoc branches are "
            "already outstanding, so every proposal reads like the first one"
        )

    def test_the_prompt_is_bounded_by_the_bar_the_digest_fires_on(self):
        """§8.3's guard, and the one-rule-two-carriers property.

        The qualifier is what keeps this from becoming the defensive-asking
        failure. It is asserted on BOTH carriers because a bar reworded in one
        of them is two bars for one decision, which is the drift no single-file
        guard can see. Both must also state the quiet side explicitly — the
        `stage:` lifecycle in the skill, since "everything earlier files
        silently" is the half a reader acts on most often.
        """
        step = self._add_step()
        assert self.QUALIFIER in step.lower(), (
            f"`add`'s prompt no longer bounds itself to {self.QUALIFIER!r}, so "
            "it fires on idea-stage capture too — an unbounded prompt on the "
            "backlog's own front door is what trains people to route around it"
        )
        assert self.QUALIFIER in self.digest.lower(), (
            f"the digest's mid-chunk trigger no longer says {self.QUALIFIER!r}. "
            "It and `add`'s prompt state ONE bar on purpose; re-pin QUALIFIER "
            "and reword both, or the two triggers have quietly diverged"
        )
        assert "stage:" in step, (
            "`add`'s prompt no longer names the `stage:` lifecycle it reads to "
            "decide whether to fire, so nothing tells a reader which items stay "
            "silent"
        )

    def test_add_stamps_the_stage_its_own_prompt_reads(self):
        """The gap that made the qualifier inoperable, found while re-reading
        `add` as the agent who runs it.

        `add` filed every item stageless — the field was canonical, `import`
        inferred it, triage backfilled it, and the one path that creates items
        never set it. So the bar above had no input, and worse, an item the
        agent had just judged ready enough to offer *delegating* landed as one
        `pick` would refuse to present as buildable. The adapter's `file` op
        already took `--stage`; only this prose omitted it.
        """
        step = self._add_step()
        write = step.index("append the item under `## Open`")
        stamp = step.lower().find("stamp `stage:`")
        assert stamp > write, (
            "`add` no longer stamps `stage:` when it writes the item, so every "
            "item it files is born not-ready and the ready-to-build prompt "
            "above reads a field nothing sets"
        )
        assert "`--stage=`" in self.skill, (
            "`add` no longer accepts `--stage=`, so a machine caller cannot "
            "supply the one field that decides whether an item is buildable"
        )

    def test_the_prompt_carries_the_off_switch_inline(self):
        """R2, and the reason it is not left behind the pointer.

        This step INSTRUCTS. A reader of `add` who never opens the guide would
        otherwise propose delegation in a repo whose preferences disabled it —
        a skill overriding a project policy it did not read. The digest's
        neighbouring policy bullets name their governing row inline for the
        same reason.
        """
        step = self._add_step()
        assert "project-preferences.md" in step and "Delegation: off" in step, (
            "`add`'s prompt no longer carries the `Delegation: off` escape "
            "inline; a repo that declined delegation gets offered it anyway by "
            "the one path that never reads the guide"
        )

    def test_the_prompt_points_at_the_doctrine_instead_of_restating_it(self):
        """One home, N pointers — the architecture this whole feature is built
        on. A skill that grows its own copy of the judgment is the second home,
        and the copy is the one that goes stale, because the guide is what a
        reader of the *other* trigger is sent to.
        """
        step = self._add_step()
        assert "/prawduct:methodology delegation" in step, (
            "`add`'s prompt no longer routes to the guide that owns the "
            "judgment, so the offer is made with no way to reason about it"
        )
        # The four requirements paths and the anti-pattern list are the guide's.
        # Their tells are distinctive enough to catch a copy without catching a
        # legitimate one-line reference.
        for owned in ("no fifth", "four paths", "*Tell:*"):
            assert owned not in step, (
                f"`add` has started restating the guide's own material "
                f"({owned!r}); the pointer exists so this surface stays a "
                "trigger and the doctrine keeps one home"
            )

    def _adapter_add(self) -> str:
        """`adapter-mode.md`'s own `### add`, bounded at the next op."""
        assert "### add\n" in self.adapter, "adapter-mode's `add` op is gone"
        return self.adapter.split("### add\n", 1)[1].split("\n### ", 1)[0]

    def _adapter_offer(self) -> str:
        """The one paragraph of that op which hands over to `SKILL.md` step 2.

        Bounded to the paragraph rather than the section, and the reason is a
        mutation that stayed green: `ready to build` also appears in the
        neighbouring `--stage` paragraph, so a section-wide scan passed with the
        bar stripped out of the offer itself. A substring assertion is only as
        precise as the region it reads.
        """
        paras = [q for q in self._adapter_add().split("\n\n") if q.strip()]
        hits = [q for q in paras if "step 2" in q.lower() and "SKILL.md" in q]
        assert len(hits) == 1, (
            "`adapter-mode.md`'s `add` no longer has exactly one paragraph "
            f"handing over to `SKILL.md` step 2 (found {len(hits)}); either the "
            "handover is gone or it has been split into copies that can drift"
        )
        return hits[0]

    def test_the_offer_reaches_the_post_cutover_path_too(self):
        """The gap the first draft shipped: one prompt, two `add` procedures.

        `adapter-mode.md` replaces `SKILL.md`'s steps rather than adding to
        them, so an offer written only in `SKILL.md` is silent on every repo
        that has cut over to Issues — this one included. The routing is
        asserted rather than a second copy: the adapter names the offer, its
        bar, and where the statement lives, and `SKILL.md` says which of its
        steps survives the handover.
        """
        lower = self._adapter_offer().lower()
        assert self.QUALIFIER in lower, (
            f"the adapter's `add` no longer names the {self.QUALIFIER!r} bar, so "
            "a reader on that path cannot tell when the offer applies"
        )
        for option in ("do it now", "delegate it", "backlog it"):
            assert option in lower, (
                f"the adapter's `add` names the offer without {option!r}; a "
                "reader who never opens `SKILL.md` gets a pointer with no idea "
                "what it points at"
            )
        assert "step 2 is backend-independent" in self.skill.lower(), (
            "`SKILL.md`'s `add` no longer says which of its steps survives the "
            "handover to `adapter-mode.md`, so the next editor has no way to "
            "know the offer is not markdown-only"
        )

    def test_the_adapter_translates_the_two_markdown_specific_halves(self):
        """A pointer that hands over untranslatable instructions is worse than
        none — the reader follows it, finds `accepted-by:`, and invents a
        field. Both halves the offer depends on have a different spelling here:
        the stage it reads, and the in-flight mark it writes.
        """
        adapter_add = self._adapter_add()
        assert "--stage" in adapter_add and "stageless" in adapter_add.lower(), (
            "the adapter's `add` no longer tells the agent to infer and pass "
            "`--stage`, so items are filed stageless and the ready-to-build bar "
            "has nothing to read"
        )
        assert "in-progress" in adapter_add and "--working-branch" in adapter_add, (
            "the adapter's `add` no longer translates the in-flight mark; a "
            "reader following the pointer would try to write `accepted-by:`, "
            "which does not exist on this backend"
        )


class TestPlanTimePartition:
    """The plan-time half of the placement bet — `planning.md` and the template.

    `building.md` has said "when chunks are independent and parallelizable" the
    whole time and delegation ran at 0.34% (31,220 tool calls, 106 dispatches).
    The design's answer is placement, not machinery: the question arrives where
    the coordinator is ALREADY stopping — when chunk boundaries are drawn, and
    at a chunk close. This class holds the first of those two, plus the field
    the decision lands in.

    Requirements R6-R11,
    `.prawduct/artifacts/delegation-and-verification-cost-discovery.md` §4.5-4.6.
    """

    content = read_file("methodology/planning.md")

    HEADING = "### Partition: Serial or Delegated"

    def _section(self) -> str:
        assert self.HEADING in self.content, "the partition section is gone"
        return self.content.split(self.HEADING, 1)[1].split("\n### ", 1)[0]

    def test_the_question_fires_where_chunk_boundaries_are_drawn(self):
        """R6, plan-time half. Placement is the substance: a partition section
        parked outside Build Planning is read after the boundaries are drawn,
        which is after the decision it governs has been made.
        """
        build_planning = self.content.split("\n## Build Planning", 1)
        assert len(build_planning) == 2, "Build Planning section is gone"
        assert self.HEADING in build_planning[1].split("\n## ", 1)[0], (
            "the partition section left Build Planning — it now arrives after "
            "the chunk boundaries it is supposed to be drawn with"
        )

    def test_the_plan_time_form_of_the_question_is_the_chunk_not_the_brief(self):
        """R18's qualifier, which only works because the verification bound is a
        property of the CHUNK. At plan time no brief exists, so a question
        phrased in terms of briefs is unusable at the exact moment it fires.
        The second yield is the more useful one and is pinned with it: a chunk
        nobody can answer for is a finding about the chunk.
        """
        section = self._section()
        assert "prove this chunk on its own" in section, (
            "the partition prompt no longer asks the plan-time question, so it "
            "cannot be answered where the partition is actually decided"
        )
        assert "not scoped tightly enough" in section, (
            "dropped what an unanswerable chunk MEANS — a finding about the "
            "chunk, which is worth more than the estimate it replaces"
        )
        assert "/prawduct:methodology delegation" in section, (
            "the section no longer routes to the guide that owns the default, "
            "so planning.md would have to restate it and the two would drift"
        )

    def test_the_decision_is_recorded_either_way(self):
        """R7. "Serial, because X" is an answer; silence is not — and silence is
        what a plan produces when nothing asks for the line. The field is named
        so the record has somewhere to go rather than being encouraged.
        """
        section = self._section()
        assert "`partition:`" in section, (
            "the section no longer names the field the decision is recorded in"
        )
        assert "serial" in section.lower() and "unexamined" in section.lower(), (
            "the section no longer says WHICH case the field catches — serial "
            "is very often right, and a rule read as anti-serial gets ignored"
        )

    def test_the_disclosure_names_the_four_things_that_vary(self):
        """R8-R9. Disclosure is the cheap half of the asymmetry, so it is
        unconditional — and it carries what varies between plans, because a
        disclosure that could be copy-pasted from the last one is boilerplate.
        """
        section = self._section().lower()
        for owed in (
            "how many delegates",              # the count
            "isolated worktrees or the shared one",  # where they write
            "what each touches",               # the ownership boundary
            "what they will *not* do",         # what stays with the coordinator
            "on which models",                 # #1133: the model is disclosed
            "who integrates",                  # #1133: coordinator or integrator
        ):
            assert owed in section, (
                f"the disclosure no longer says {owed!r} — a delegation the "
                "user cannot picture is the surprise this rule exists to prevent"
            )
        assert "boilerplate" in section, (
            "the disclosure lost the rule that keeps it informative; a "
            "boilerplate disclosure satisfies the letter and is never read"
        )

    def test_disclosure_replaces_the_ask(self):
        """R10, renegotiated for #1133 (owner ruling 2026-11-10). The closed
        list of four reasons to ask, and its three standing negatives, are
        retired: disclosure and the project's `Delegation` row replace them.
        What survives from R10 is its point — no defensive asking — now stated
        as the absence of any ask the preferences did not request. Pinned both
        ways: the new rule present, and the enumerated ask list gone, since a
        stale list beside the new rule would read as still binding.
        """
        section = self._section()
        lower = section.lower()
        assert "disclosure replaces asking" in lower
        assert "and proceed" in lower, (
            "the section no longer says the plan proceeds after disclosing"
        )
        assert "`Delegation: off`" in section, (
            "`off` no longer reaches the plan-time decision"
        )
        numbered = [ln for ln in section.splitlines() if re.match(r"^\d+\. ", ln.strip())]
        assert numbered == [], (
            f"an enumerated ask list is back: {numbered}"
        )
        for retired in ("pre-approved", "standing negatives", "four reasons"):
            assert retired not in lower, (
                f"{retired!r} survives in the partition section after its rule "
                "was retired"
            )

    def test_the_section_routes_to_the_preference_that_changes_it(self):
        """R11, renegotiated for #1133: there is no approval to make durable
        any more, but the user still needs to know where the policy lives —
        the first disclosure of a session says so.
        """
        section = self._section()
        assert "`project-preferences.md` → `Delegation`" in section, (
            "the disclosure no longer names where the user changes the policy"
        )

    def test_the_section_names_no_consumer_test_vocabulary(self):
        """§6 of the discovery artifact, applied to the surface this chunk adds.

        Same bar as `TestDelegationGuide`, and it has to be repeated per surface
        rather than stated once: the failure mode of a guidance feature is
        mechanism creeping back in as helpful-sounding prose, and it creeps into
        whichever file is being written at the time.
        """
        lower = self._section().lower()
        forbidden = [
            "pytest", "vitest", "jest", "npm test", "maxworkers", "-n auto",
            "xdist", "testmon", "--maxprocesses", "makefile", "justfile",
        ]
        found = [f for f in forbidden if f in lower]
        assert not found, (
            f"the partition section names a consumer's test toolchain: {found}. "
            "The guidance is qualitative; the project maps it to its own regime"
        )

    def test_the_template_carries_the_field_and_it_round_trips(self):
        """R7's other half: a field nothing writes is a field nothing records.

        Read back through `_frontmatter_scalar` — the private helper is the
        point, not a shortcut. Its docstring says why it is the ONE value-level
        reader: two readers over the same block let a later fix to quoting or
        comment handling land on one key and not the other. A test that parsed
        the line itself would be exactly that second reader.

        `scope:` and `branch:` are asserted alongside it because the regression
        that matters is the neighbours: a new key is the cheapest way to break
        a block that was parsing fine.
        """
        from lib.plan_index import (  # noqa: PLC0415 - lib import is path-dependent
            _frontmatter_scalar,
            frontmatter_lines,
            parse_build_plan_frontmatter_branch,
            parse_build_plan_frontmatter_scope,
        )

        template = read_file("templates/build-plan.md")
        fm = frontmatter_lines(template)
        assert fm is not None, "the template's frontmatter no longer parses"

        present, value = _frontmatter_scalar(fm, "partition")
        assert present, "the template has no `partition:` field to fill in"
        assert value, (
            "`partition:` is present but empty — a blank field records nothing, "
            "and the whole point is that serial is an ANSWER"
        )
        assert "serial" in value.lower(), (
            "the filled example no longer demonstrates the serial case, which "
            "is the one a reader is most likely to be writing"
        )
        assert parse_build_plan_frontmatter_scope(template) == (True, "pantry-v1")
        assert parse_build_plan_frontmatter_branch(template) is None, (
            "the template's `branch:` is deliberately commented out — a "
            "placeholder branch is one no repo has"
        )

    def test_building_md_fires_the_question_at_a_chunk_close(self):
        """R6's SECOND placement, and the one `planning.md` cannot serve.

        A plan-time partition is a default, not a commitment: what the machine
        is actually doing is knowable only at dispatch. `building.md` is the
        only file a coordinator reads at a chunk close, so the trigger lives in
        its delegation section — the why stays in the guide it points at.
        """
        building = read_file("methodology/building.md")
        section = building.split("## Delegating Work to Subagents", 1)[1]
        section = section.split("\n## ", 1)[0]
        # PLACEMENT, not presence. The first draft put this inside the
        # `**Parallel chunks:**` bullet, which opens "launch independent chunks
        # as separate subagents" — so it reached only a coordinator ALREADY
        # fanning out. The reader R6's second placement exists for is the
        # opposite one: a plan that recorded `partition: serial` and whose load
        # at a chunk close now justifies delegating. That reader has no parallel
        # chunks and never reaches the bullet. A whole-section search cannot
        # tell the two apart, so the preamble is asserted explicitly.
        preamble = section.split("\n**How:**", 1)[0]
        assert "chunk close" in preamble, (
            "the chunk-close re-check left the section preamble — wherever it "
            "went, it now reaches only readers who are already delegating"
        )
        assert "`partition:`" in preamble, (
            "the chunk-close re-check no longer names the field it re-checks"
        )



class TestDelegationPolicyAndPromotion:
    """R12-R14 — where a project records what it decided, and how it gets there.

    §2.3 of the discovery artifact is the failure this chunk answers: the right
    rule was stated by the owner three times, in three sessions, and never became
    durable anywhere. So policy needs a home in the project's own words
    (`project-preferences.md`), and there has to be a one-step route from a
    practice the repo already runs to a row the next session reads
    (`/prawduct:doctor`).

    `.prawduct/artifacts/delegation-and-verification-cost-discovery.md` §4.7.
    """

    prefs = read_file("templates/project-preferences.md")
    doctor = read_file("skills/doctor/SKILL.md")

    #: `Delegation approval` was retired by #1133 (owner ruling 2026-11-10):
    #: disclosure replaced the ask, and approve-first is prose in `Delegation`.
    ROWS = ("Delegation", "Delegate verification")

    #: The rows Health Check #18 may branch on. The membership rule is "ships
    #: blank", never the count: a row that shipped filled would make every
    #: freshly scaffolded repo a mixed state that reads as "recorded" and
    #: silently turns the check off for exactly the repos the template reaches.
    #: `Inner-loop verification` joined (review-stages) because it ships UNSET.
    TRIGGER_ROWS = ("Delegation", "Delegate verification", "Inner-loop verification")

    def _workflow(self) -> str:
        """The Workflow section, bounded by whichever comes first — the next
        `## ` heading or the `---` rule.

        Bounding on `---` alone was wrong and mutation caught it: the rule sits
        several headings down, so a row relocated into a section of its own was
        still inside the slice and the placement assertion passed on prose it
        was meant to reject.
        """
        assert "\n## Workflow\n" in self.prefs, "the Workflow section is gone"
        rest = self.prefs.split("\n## Workflow\n", 1)[1]
        ends = [i for i in (rest.find("\n## "), rest.find("\n---")) if i != -1]
        return rest[:min(ends)] if ends else rest

    def _check(self) -> str:
        """The delegation-policy health check, anchored on its TITLE.

        Not on its number: checks renumber when one is removed, and an anchor
        that renumbers turns a passing guard into a silent one. The file itself
        cross-references by number, which is right for prose a reader is
        scanning; a test picking the same handle inherits the decay for nothing.
        """
        marker = "**Delegation policy unrecorded"
        assert marker in self.doctor, (
            "the delegation-policy health check is gone — nothing in doctor "
            "looks at delegation policy, so R13's detection has no surface"
        )
        return self.doctor.split(marker, 1)[1].split("\nClassify and report:", 1)[0]

    def _flow(self) -> str:
        heading = "## Delegation Policy Flow"
        assert heading in self.doctor, "the promotion flow is gone"
        return self.doctor.split(heading, 1)[1].split("\n## ", 1)[0]

    def test_the_three_policy_rows_are_in_the_workflow_section(self):
        """R12. Placement is the substance again: these are read by a session
        about to draw a plan, and the sections above Workflow are about how code
        is written. A row parked outside Workflow is read by nobody deciding a
        partition.
        """
        workflow = self._workflow()
        for row in self.ROWS:
            assert f"- **{row}**:" in workflow, (
                f"the `{row}` row left the Workflow section of "
                "project-preferences.md — R12's policy has nowhere to be written"
            )

    def test_off_is_a_complete_answer_and_says_so(self):
        """`off` stays supported and ceremony-free — §6 rules out mandating
        delegation, and a setting that is honoured but still nagged about is
        mandate with extra steps. Asserted on BOTH surfaces: the row has to
        offer it, and the check has to stop on it.
        """
        assert "`off`" in self._workflow(), (
            "the Delegation row no longer offers `off`, which §6 requires stay "
            "a supported setting"
        )
        check = self._check()
        assert "off` ends the check" in check or "off` ends this check" in check, (
            "Health Check #18 no longer stops on `off` — a repo that declined "
            "delegation now gets nudged about it, which is mandating it slowly"
        )

    def test_the_approval_row_is_retired_everywhere(self):
        """R11/R14, renegotiated for #1133. The approval row existed so a
        durable yes stopped the partition ask returning with every plan; the
        ask itself is gone, so the row is too — and a doctor that still
        offered it would write a setting nothing reads. A repo that already
        carries the row is told it is retired rather than left guessing.
        """
        assert "Delegation approval" not in self._workflow(), (
            "the template still ships the retired approval row"
        )
        assert "pre-approved" not in self._workflow()
        flow = self._flow()
        assert "Delegation approval" not in flow and "pre-approved" not in flow, (
            "the promotion flow still offers the retired approval row"
        )
        assert "no separate approval row" in flow.lower(), (
            "the flow no longer says where a wish to approve fan-outs goes"
        )
        assert "retired and read as nothing" in self._check(), (
            "Health Check #18 no longer says what a leftover approval row means"
        )

    def test_the_proposal_is_derived_from_evidence_not_emitted_unconditionally(self):
        """The load-bearing property of R13, and the one that decides whether
        this check is worth its line.

        A proposal that fires in every repo carries no information; `norms.md`
        names the cost from this repo's own orphan-term hook. So the check must
        say the found-nothing case propose nothing, and must require the
        proposal to quote what the repo actually says about itself.
        """
        check = self._check()
        lower = check.lower()
        assert "found nothing" in lower and "propose nothing" in lower, (
            "Health Check #18 no longer says what to do when the repo encodes "
            "nothing — and the silent default is to invent a policy, which is "
            "the unconditional proposal this check is shaped to avoid"
        )
        assert "the repo's own names" in check, (
            "the proposal is no longer required to quote the repo's own "
            "vocabulary, so it can be assembled from prawduct's instead"
        )
        assert "naming the file each came from" in check, (
            "the proposal no longer has to cite where each item came from — an "
            "owner who cannot check the claim can only rubber-stamp it"
        )

    def test_the_check_grades_nothing(self):
        """A missing delegation policy is not a defect. Check #17 is the
        precedent and says why in its own words: grading optional advice makes
        it behave like the install contract. Here the stakes are higher —
        `Mandating delegation` is out of scope by ruling, and a check that
        reports `degraded` until you delegate has mandated it.
        """
        check = self._check()
        assert "a recommendation, not a conformance check" in check, (
            "Check #18 lost the label that keeps it out of the classification"
        )
        assert "never degrade the repo on this" in check.lower(), (
            "Check #18 can now degrade a repo for having no delegation policy, "
            "which mandates delegation through the grading system"
        )
        classify = self.doctor.split("\nClassify and report:", 1)[1].split("\n## ", 1)[0]
        assert "delegation" not in classify.lower(), (
            "the classification block now mentions delegation — whatever it "
            "says there, a grade is being assigned to an optional policy"
        )

    def test_the_flow_writes_rows_that_are_absent_not_only_blank(self):
        """The reach gap, and it is the whole difference between shipping this
        feature and shipping it to new repos only.

        `project-preferences.md` is scaffolded once at onboard and never
        regenerated, so the template rows added in this chunk reach a repo that
        onboards AFTER them and no other. Every already-onboarded repo has no
        such rows at all. This is Health Check #14's bug exactly — "the fix
        reached new onboards and nothing else" — and this flow is the only path
        by which an existing repo gets the rows.
        """
        flow = self._flow()
        lower = flow.lower()
        assert "absent" in lower, (
            "the flow no longer distinguishes a blank row from a missing one, "
            "so on every already-onboarded repo it has nothing to fill and "
            "silently does nothing"
        )
        assert "never regenerated" in lower or "scaffolded once" in lower, (
            "the flow no longer says WHY the rows are missing; without the "
            "reason the instruction reads as an edge case and gets trimmed"
        )

    def test_the_flow_is_one_step_and_one_confirmation(self):
        """R14 — one step, not an interview. The Norm Ratification Flow is the
        heavy path and it is the wrong shape here: four rows do not need
        surface-by-exception, and per-row prompting is the confirmation fatigue
        `security-model.md` § Direction calls a safety regression in itself.
        """
        flow = self._flow()
        assert "One confirmation covers the set" in flow, (
            "the flow no longer commits to a single confirmation, so it can "
            "grow back into the interview R14 exists to replace"
        )
        assert "per-row prompting is forbidden" in flow.lower(), (
            "per-row prompting is no longer refused — 'discouraged' has never "
            "held anywhere else in this file either"
        )

    def test_a_row_the_evidence_does_not_support_is_not_drafted(self):
        """The asymmetry that makes a proposal safe to accept: a blank row is
        honest, a guessed row is a decision the next session reads as the
        owner's.
        """
        flow = self._flow()
        assert "only the rows the evidence supports" in flow.lower(), (
            "the flow can now draft all four rows regardless of what it found, "
            "which puts prawduct's guess in the owner's voice"
        )

    def test_doctors_write_rule_survives_the_second_writing_flow(self):
        """This chunk gives doctor a SECOND flow that writes, and two sentences
        said there was one. The count was never the invariant — what the owner
        confirmed, into `.prawduct/` state, never product code, is. Pinned
        because a skill that quietly grows write paths is exactly what makes
        running prawduct an unsafe trust decision.
        """
        assert "one doctor flow that writes" not in self.doctor, (
            "the skill still claims a single write path while shipping two — "
            "a reader who believes it will not look for the second"
        )
        assert "Doctor's write rule" in self.doctor, (
            "the skill-level write rule is gone; without it the constraint "
            "lives only inside whichever flow happens to restate it"
        )
        rule = self.doctor.split("Doctor's write rule", 1)[1].split("\n\n", 1)[0]
        for owed in ("only what the owner confirmed", "never product code"):
            assert owed in rule, (
                f"the write rule dropped {owed!r} — the clause is the rule; "
                "what is left is a description of where doctor happens to write"
            )

    def test_the_enforcement_row_is_assigned_a_mechanism_and_stays_a_handle(self):
        """Two project norms meet here. Every preference is assigned a mechanism
        at birth or it becomes aspirational — and prose policy is
        judgment-required by construction, so it is `Critic` with `janitor` as
        its audit home (`advisory` needs a named mechanical hook, and there is
        none). And an index entry is a name, not a copy: the row points at the
        policy rather than restating it, or the two drift.
        """
        assert "takes `Critic`" in self.prefs, (
            "a filled delegation row no longer has an assigned mechanism, so it "
            "is a preference nothing grades"
        )
        assert "audit home `janitor`" in self.prefs, (
            "the audit home is unassigned — the rule for adding a preference "
            "requires both, and `advisory` would need a hook nobody built"
        )
        flow = self._flow()
        assert "a handle, not a second copy" in flow, (
            "the Enforcement row the flow writes may now restate the policy, "
            "which is the duplication `one home per fact` exists to refuse"
        )

    def test_the_shipped_enforcement_table_still_has_no_rows(self):
        """The reason no Enforcement row ships with the template, asserted here
        rather than only in `test_norm_probes.py`: a populated row is a HOMED
        NORM, so shipping one claims a norm registry every new product has
        ratified nothing into. This chunk's rows are written at ratification
        instead. Read the real template, per the rule this repo learned the hard
        way when hand-written fixtures agreed with each other and disagreed with
        the shipped file.
        """
        index = self.prefs.split("| Preference / norm | Mechanism |", 1)
        assert len(index) == 2, "the norm index table is gone"
        body = index[1].split("\n\n", 1)[0]
        data_rows = [
            ln for ln in body.splitlines()
            if ln.strip().startswith("|") and not re.match(r"^\|[\s:|-]+\|$", ln.strip())
        ]
        assert data_rows == [], (
            f"the norm index ships {len(data_rows)} populated row(s): {data_rows}. "
            "It must ship empty — a row here is a ratified norm, and the "
            "delegation rows get theirs from /prawduct:doctor, not from onboard"
        )

    def test_the_trigger_set_is_the_rows_that_ship_unset(self):
        """The state the template actually ships is the one the check must not
        misread. Renegotiated for #1133: the row that shipped FILLED (`Delegation
        approval`) is retired, so every delegation row now ships unset and the
        trigger set is all of them. The inclusion rule is still stated in the
        check — "ships blank", never the count — so a future filled-default row
        is excluded by reason rather than by memory.
        """
        check = self._check()
        # Bounded to the TRIGGER SENTENCE — the text up to the branching rule —
        # not the whole check: the rationale and the evidence guidance below it
        # both mention the rows by name, so a whole-body substring stayed green
        # with the third row deleted from the set it was meant to pin.
        trigger = check.split("branch per row rather than on the set", 1)[0]
        for row in self.TRIGGER_ROWS:
            assert f"`{row}`" in trigger, (
                f"the check's trigger set no longer names the `{row}` row, so a "
                "policy the owner can state has no detector"
            )
        assert "what would exclude a row is shipping filled, not being a third" in check, (
            "the check no longer says WHY a third unset row is safe to read, so "
            "the inclusion rule reads as a rule about the count"
        )
        workflow = self._workflow()
        for row in self.TRIGGER_ROWS:
            assert f"- **{row}**: (unset" in workflow, (
                f"`{row}` no longer ships unset, so it can no longer be the "
                "thing the check detects as missing"
            )

    def test_the_check_branches_per_row_not_on_the_set(self):
        """Branching collectively is what made the mixed state unreadable — a
        set is either "filled" or "unset" and a repo's rows are neither.
        """
        check = self._check()
        assert "branch per row rather than on the set" in check, (
            "the check went back to branching on the row set as a whole, so a "
            "repo with one row filled and one blank has no defined behaviour"
        )
        assert "a blank one beside it is still a candidate" in check, (
            "the check no longer says what happens to a blank row sitting next "
            "to a filled one, which is the mixed state itself"
        )

    def test_neither_surface_invents_a_test_vocabulary(self):
        """§6, applied to this chunk's two surfaces — and scoped differently for
        each, which is the point.

        The **template row** is guidance to a project about what to write, so it
        is held to the same bar as the guide: no runner, no tier, no command.
        The **doctor check** is the opposite job — it READS a consumer's repo,
        so naming the kinds of file it opens is its function, not a violation.
        What it may not do is arrive with a taxonomy of its own, so the ruled-out
        tier names are what is asserted there.
        """
        workflow = self._workflow().lower()
        runners = [
            r for r in ("pytest", "vitest", "jest", "npm test", "xdist",
                        "-n auto", "maxworkers", "testmon", "go test", "cargo test")
            if r in workflow
        ]
        assert not runners, (
            f"the delegation rows name a consumer's toolchain: {runners}. The "
            "project writes its own regime; prawduct does not supply one"
        )
        tiers = [
            t for t in ("`focused`", "`adjacent`", "`whole`", "`live`",
                        "contention class", "tier")
            if t in self._check().lower()
        ]
        assert not tiers, (
            f"Health Check #18 arrives with a framework tier vocabulary: "
            f"{tiers}. §6 rules those out by name — the proposal is assembled "
            "from what the repo says, not from a taxonomy prawduct brought"
        )

class TestOtherMethodology:
    def test_discovery_continuous(self):
        content = read_file("methodology/discovery.md")
        lower = content.lower()
        assert "continuous" in lower or "isn't a phase" in lower
        for char in ["human interface", "unattended", "programmatic interface",
                      "multiple party", "sensitive data"]:
            assert char in lower

    def test_planning_continuous(self):
        content = read_file("methodology/planning.md")
        lower = content.lower()
        assert "not a one-time phase" in lower or "isn't a one-time phase" in lower or "continuous" in lower
        # Named the lookup skill; retargeted when that skill was deleted. The
        # requirement is unchanged — planning starts from this project's rules —
        # and only where they live moved.
        assert ".claude/rules/learnings/" in content

    def test_chunk_state_has_one_home_and_the_others_point_at_it(self):
        """Renegotiated 2026-10-25 from `test_a_status_tick_has_one_pinned_meaning`.

        Owner ruling D1 (2026-10-24, `documentation/issues/1050-design.md`
        "Rulings recorded"): a chunk's state is computed from review facts, so
        there is no tick left to give a meaning to. What survives of the old pin
        is its shape — ONE statement of the rule, in `planning.md` — and its
        invariant that done is never merged or released. The new half is the
        reason the old one existed: readers had assumed three meanings because
        three surfaces each described the box. So each surface that used to
        describe it must now POINT at the rule, and must not restate it.

        Bound to the smallest span each surface carries the rule in — the
        defining paragraph, the digest bullet, the template's frontmatter
        legend, building.md's Critic-review step — so a stray phrase elsewhere
        cannot satisfy it. The control: the restatement markers ARE present in
        the defining paragraph, so their absence elsewhere is a fact about those
        spans, not about markers that match nothing.
        """
        planning = read_file("methodology/planning.md")
        rule = next(
            (p for p in planning.split("\n\n") if p.startswith("**Chunk state is a query")), ""
        )
        assert rule, "planning.md lost the one statement of chunk state"
        # Each clause of the rule, so a trim that drops one goes red.
        for clause in (
            "`critic-begin --chunks`",
            "no unresolved blocking finding",
            "anchor commit is in the branch's history",
            "`- <id>: <reason>`",
            "the reason is required",
            "an unquoted ` #` starts a YAML comment",
            "never merged or released",
            "`prawduct-hook plan status`",
            "no gate certifies from it",
            "only to arm",
            "arms on the branch's binding",
            "no box to tick and no last-box exception",
        ):
            assert clause in rule, f"the chunk-state rule lost {clause!r}"
        # Words only a restatement would carry: the definition's own terms.
        restated = ("no unresolved blocking finding", "anchor commit", "the reason is required")
        assert all(m in rule for m in restated), "control: the markers must match the rule"

        pointer = '"Chunk state"'
        digest = read_file("methodology/session-digest.md")
        bullet = next(
            (b for b in digest.split("\n- ") if "`prawduct-hook plan status`" in b), ""
        )
        template = read_file("templates/build-plan.md")
        legend = template[template.index("# dropped:"):template.index("depends_on:")]
        building = read_file("methodology/building.md")
        critic_step = next(
            (p for p in building.split("\n\n") if p.startswith("**Critic review.**")), ""
        )
        for name, span in (("session-digest.md", bullet), ("templates/build-plan.md", legend),
                           ("building.md", critic_step)):
            assert span, f"{name}: the span that should reference the rule is gone"
            assert pointer in span and "planning" in span, (
                f"{name} no longer points at planning.md's \"Chunk state\" rule"
            )
            for marker in restated:
                assert marker not in span, (
                    f"{name} restates the chunk-state rule ({marker!r}) instead of "
                    "pointing at it — a second statement is how three meanings arose"
                )
        # The retired instruction must be gone from every surface that taught it.
        for name, text in (("planning.md", planning), ("session-digest.md", digest),
                           ("templates/build-plan.md", template), ("building.md", building)):
            assert "## Status" not in text, (
                f"{name} still describes a `## Status` block"
            )
            assert "yours to tick" not in text and "marked `[x]`" not in text, (
                f"{name} still tells the reader to tick a box"
            )

    def test_discovery_operationalizes_coverage_expectation(self):
        # Recording structural characteristics is tied to the strategy-class
        # coverage chain — the methodology must not drift from the mechanism.
        content = read_file("methodology/discovery.md")
        lower = content.lower()
        assert "classification.structural" in content
        assert "coverage" in lower
        assert "coverage-scaffold" in content  # the one-act stub helper is named
        assert "not relevant" in lower  # a stub satisfies coverage (the decision)

    def test_planning_cross_references_coverage(self):
        content = read_file("methodology/planning.md")
        assert "coverage check names one that was *never created*" in content
        assert "coverage-scaffold" in content
        assert "/prawduct:doctor" in content

    def test_reflection_names_the_three_routes_and_the_payment_rule(self):
        """R8 — the write path is a ROUTING decision with three destinations, and
        the budget's payment rule travels with it. Each route is pinned by the
        phrase that names its destination, because a guide that lists two of
        the three teaches the reader to write the third somewhere. The fourth,
        the session's episode, was retired: nothing read it.
        """
        content = read_file("methodology/reflection.md")
        assert ".session-reflected" not in content
        assert "one of three things" in content
        assert "`.claude/rules/learnings/`" in content              # the product rule
        assert "`/prawduct:report-bug`" in content                  # framework friction
        assert "is **not written as a product rule**" in content    # portable discipline
        # Renegotiated 2026-09-24 (learnings-one-line Chunk 03): the product
        # rule was "a heading that carries the rule, its brief why, and the
        # instance that earned it, inline", the form the corpus regrew in. It is
        # one `- ` line now, with the instance as a clause on that line.
        assert "one `- ` line" in content
        assert "the instance that earned it" in content
        # Renegotiated 2026-09-24 (learnings-one-line): the payment rule used to
        # end "never trim a rule to fit" and let an agent raise any budget. The
        # corpus regrew four times under it; a rule is now one line, and
        # core.md's cap is the owner's.
        assert "one line of at most 250 characters" in content
        assert "only the owner raises it" in content
        assert "never trim" not in content
        # The closing line lives elsewhere now; this guide only points.
        assert "`methodology/session-hygiene.md`" in content
        for label in ("`STATE`", "`RUNNING`", "`SAFE TO CLEAR`"):
            assert label not in content, f"reflection.md restates the closing line's {label}"

    def test_session_hygiene_carries_the_closing_line_shape(self):
        """D2 — the moved guide owns the shape whole: the fenced line, all
        five labels, the procedure, and the forward notes. The
        `STATE` paragraph was cut when the close became one line (#1131)."""
        content = read_file("methodology/session-hygiene.md")
        for label in ("`RUNNING`", "`YOUR TURN`", "`COMPLETE`", "`SAFE TO CLEAR`", "`DO NOT CLEAR`"):
            assert label in content, f"session-hygiene.md lacks the {label} label"
        assert "`STATE`" not in content, "session-hygiene.md still teaches the retired `STATE` paragraph"
        assert "Choosing the label is a procedure" in content
        assert "`.prawduct/.handoff-notes.md` looks forward at what the next session needs" in content
        assert "methodology/reflection.md" in content  # it says where it was sent from

    def test_reflection_learning_lifecycle(self):
        content = read_file("methodology/reflection.md")
        assert "Learning Lifecycle" in content
        for stage in ["Provisional", "Confirmed", "Incorporated"]:
            assert stage in content
        # The recurrence concept by its substance (renegotiated 2026-09-03): a
        # confirmed rule violated again is promoted to structure and deleted.
        assert "violated again despite capture" in content
        assert "phase transition" not in content.lower()
        # Renegotiated 2026-09-03 (learnings-v2-docs Chunk 01): the two-file
        # corpus is gone; the lifecycle's home is the rules directory and its
        # end state is a deletion, not an archive.
        assert ".claude/rules/learnings/" in content
        assert "deleted from the rules file" in content
        assert "learnings-detail.md" not in content


# =============================================================================
# Methodology prose hygiene (prose-diet Chunk 02)
# =============================================================================


class TestMethodologyProseHygiene:
    """Methodology guides teach the method; implementation narration belongs in
    git history. Two classes the prose-diet removed and this test keeps out:
    internal bug-ID citations (CRT-/STH-/TST-style tags meaningless to product
    builders) and set-theory glyphs weaker models parse unreliably. Scope is
    methodology/*.md only — skills/critic may keep operational IDs where a gate
    message names them (e.g. the CRT-4J8W chain)."""

    METHODOLOGY_GUIDES = [
        "methodology/building.md",
        "methodology/discovery.md",
        "methodology/planning.md",
        "methodology/reflection.md",
        "methodology/session-hygiene.md",
    ]

    @pytest.mark.parametrize("rel_path", METHODOLOGY_GUIDES)
    def test_no_bug_id_citations(self, rel_path: str):
        import re
        content = read_file(rel_path)
        hits = re.findall(r"\b(?:CRT|STH|TST|MET|STN|PRW|REL)-[0-9A-Z]{4}\b", content)
        assert not hits, f"{rel_path} carries internal bug-ID citations: {hits}"

    @pytest.mark.parametrize("rel_path", METHODOLOGY_GUIDES)
    def test_no_set_theory_glyphs(self, rel_path: str):
        content = read_file(rel_path)
        glyphs = [g for g in ("∪", "⊇", "⊆", "∈", "∅") if g in content]
        assert not glyphs, f"{rel_path} carries set-theory glyphs: {glyphs}"


# =============================================================================
# SKILL.md (Critic)
# =============================================================================


class TestCriticSkill:
    @pytest.fixture(autouse=True)
    def load(self):
        self.content = read_file("skills/critic/review-protocol.md")

    def test_an_inert_count_is_capped_at_an_observation(self):
        """The `final`/`cumulative` half of the sink-side cap.

        Both protocol files carry it because both are read by a reviewer that
        can raise the finding, and neither reads the other. `TestCriticGoals13`
        holds the `chunk`/`verify-resolutions` half against the same helper, so
        the two copies cannot drift into disagreeing about the cap.
        """
        assert_inert_count_cap(self.content, "review-protocol.md")

    def test_a_site_naming_finding_must_answer_instance_or_class(self):
        """The rule and the slot are BOTH asserted, and so is where each sits.

        The defect this screens for was observed three times in one session on
        one branch: a finding named two commands, the builder fixed those two,
        and the class — every subcommand reading an option with `"--flag" in
        argv` — survived twice more, caught by a reviewer each time. The
        reviewers had the knowledge; nothing asked them to write it down, so the
        builder received a list of sites instead of a bounded class.

        **Placement is the substance, same as `assert_inert_count_cap`.** The
        rule goes in the severity legend because that is the lookup a reviewer
        performs while rating the finding in front of it; the slot goes in the
        finding template because a template is filled every time and a paragraph
        is re-read never. A version of this rule parked in its own section would
        satisfy any word-presence check and change no finding.

        **The three components are the rule, not decoration.** "Say instance or
        class" alone is a coin flip: the tell has to be mechanical (a
        one-sentence reason that does not name the site names a class), the
        members have to be located outside the diff (or the reviewer searches
        the delta and finds nothing), and the remedy has to be graded (or an
        enumeration of the named sites reads as a resolution, which is the
        observed defect exactly).
        """
        # Scoped to the legend SECTION, not to the file: a file-wide scan for a
        # bold "Scope" matches any other bullet that opens with the word, passes,
        # and asserts nothing about where this rule sits. Bounding the search by the section
        # that a reviewer actually reads while rating is the placement claim.
        section = self.content.split("## Severity Levels", 1)
        assert len(section) == 2, "the Severity Levels section is gone"
        legend = [
            ln for ln in section[1].split("\n## ", 1)[0].split("\n")
            if ln.lstrip().startswith("- **") and "Scope" in ln
        ]
        assert legend, (
            "review-protocol.md has no Scope entry in its severity legend — a "
            "reviewer picking a severity reads the legend, not the file"
        )
        rule = legend[0]
        for component, why in (
            ("one sentence", "without a mechanical tell the answer is a coin flip"),
            ("outside the diff", "else the reviewer searches the delta and clears it"),
            ("construction", "the only remedy that closes an unbounded class"),
            ("longer list", "naming the wrong remedy is what shipped the defect"),
        ):
            assert component in rule, (
                f"review-protocol.md's Scope rule dropped {component!r} — {why}"
            )

        template = self.content.split("## Output Format", 1)
        assert len(template) == 2, "the Output Format section is gone"
        finding_block = template[1].split("### Summary", 1)[0]
        assert "**Scope:**" in finding_block, (
            "the finding template has no **Scope:** slot, so the answer depends "
            "on the reviewer remembering a paragraph rather than filling a field"
        )
        assert "instance | class" in finding_block, (
            "the slot no longer offers the two answers, so it reads as free "
            "prose and collects a restatement of the finding title"
        )

    def test_goal_based_structure(self):
        """The five goals, numbered in order, and no other."""
        assert re.findall(r"^### (\d)\. (.+)$", self.content, re.M) == [
            ("1", "Nothing Is Broken"), ("2", "Nothing Is Missing"),
            ("3", "Nothing Is Unintended"), ("4", "Everything Is Coherent"),
            ("5", "The Design Is Sound"),
        ]

    def test_a_failure_nobody_can_see_still_blocks(self):
        """Goal 6 went with the third reviewer; this one line of it caught real
        defects at BLOCKING, so it moved to the design reviewer's goal."""
        design = self.content.split("### 5. The Design Is Sound", 1)[1].split("\n## ", 1)[0]
        assert "no way to detect its failure** → **BLOCKING**" in design

    def test_severity_and_output(self):
        """Severity levels, findings JSON, signals in output, goal key."""
        assert "BLOCKING" in self.content
        assert "WARNING" in self.content
        # NOTE is not a finding severity at any stage; its legend entry is now
        # the Observation, which is owed no disposition.
        assert "**Observation**" in self.content
        assert ".critic-findings.json" in self.content
        assert "### Signals" in self.content
        assert '"goal"' in self.content
        assert "independent" in self.content.lower()

    def test_quality_checks(self):
        """Security, documentation, design, coordinator pattern, preferences."""
        lower = self.content.lower()
        assert "injection" in lower
        assert "hardcoded secrets" in lower or "credentials" in lower
        assert "auth" in lower
        assert "documentation drift" in lower or "doc" in lower
        assert "encapsulation" in lower
        assert "coupling" in lower
        assert "coordinator" in lower
        # The reviewer roster moved to coordinator.md (opus-55 W3b, C-20).
        roster = read_file("skills/critic/coordinator.md").lower()
        assert "correctness reviewer" in roster
        assert "design reviewer" in roster
        assert "project-preferences.md" in self.content
        assert "cross-component contract" in lower

    def test_note_severity_semantics(self):
        """NOTE severity indicates genuine ambiguity."""
        for line in self.content.split("\n"):
            if line.startswith("- **NOTE**"):
                assert "ambiguous" in line.lower() or "unsure" in line.lower() or "genuinely" in line.lower()
                break

    def test_project_preferences_blocking(self):
        for line in self.content.split("\n"):
            if "project-preferences" in line.lower() and "blocking" in line.lower():
                break
        else:
            pytest.fail("project-preferences compliance should be BLOCKING")

    def test_readme_and_changelog_scope(self):
        """Critic checks README and scopes changelog review to current changeset.

        Both halves assert on the LINE carrying the rule, not on the file. The
        README half used to accept a bare "read the" anywhere in the file, which
        a `record_lint` sentence four sections away satisfied — so the check
        passed for a release in which the README rule had been merged away.

        `\\bread\\b` and not `"read" in line`: "README".lower() CONTAINS "read",
        so the substring form is entailed by the line naming README at all, and
        the guard reads as two conditions while being one. The word boundary is
        the whole assertion — it fails the moment an editor trims the reading
        instruction and leaves README sitting in the container list.
        """
        readme_line = next(
            (ln for ln in self.content.split("\n")
             if "README" in ln and re.search(r"\bread\b", ln.lower())),
            None,
        )
        assert readme_line, "no line tells the reviewer to read the project's README"
        scope_line = next(
            (ln for ln in self.content.split("\n")
             if "hangelog" in ln and ("history" in ln.lower() or "changeset" in ln.lower())),
            None,
        )
        assert scope_line, "no line scopes changelog review to the current changeset"

    def test_framework_specific_checks(self):
        assert "Framework-Specific Checks" in self.content
        assert "Generality" in self.content
        assert "Instruction Clarity" in self.content

    def test_token_budget(self):
        # The ceiling is the number this test asserts, and nothing else restates
        # it — a second copy here went stale at the raise below and shipped as
        # fact. This file is the `final` / `cumulative` payload, and the
        # prose-diet audit found it LEAN -- every goal bullet is a specific,
        # severity-mapped check, so there is no slack to reclaim by rewording.
        #
        # The standing rule, and the only part of this comment that decides
        # anything: THE NEXT ADDITION TRIMS OR RELOCATES, IT DOES NOT BUMP.
        # Raising the ceiling requires showing the framework is provably better
        # for the raise AND that no headroom remains in upleveling -- cutting
        # detail, dates, worked examples, and definitions the reader never
        # applies. The ceiling has been raised exactly once, by owner ruling,
        # for a rule that removes more review work than it costs; every other
        # addition has been funded in place.
        #
        # Three cuts that funded real additions, kept because they generalize:
        # a definition another file owns and the reader is told to open is not
        # worth restating here (Framework-Specific Checks now names the four
        # checks and points at framework-checks.md); a message the reviewer can
        # compose is not worth quoting verbatim; and history -- what a mechanism
        # USED to do -- is never worth carrying in an instruction payload.
        #
        # The trap that caught two editors is gone, and how it was retired is
        # the reusable part: Goal 4's `**Norms**` bullet read as a restatement of
        # the Normative-authority preamble but was the only LINE carrying both
        # "project-preferences" and "blocking", which
        # test_project_preferences_blocking contracts on. Both editors deleted
        # the duplicate and left the contract unhomed. It is now satisfied at the
        # rule's real home -- the preamble's BLOCKING clause names the
        # `project-preferences.md` row the finding cites -- so the duplicate
        # could go. A test pinning prose pins WHERE the rule lives; move the rule
        # before deleting its only carrier.
        #
        # 3599 -> 3611 (2026-08-02) -- the coordinator prompt template gained
        # the reviewer's FIRST-action liveness marker (`<ROLE>.started`), the
        # signal that stops "no partial yet" reading as reviewer death. Paid by
        # keeping the template line to the bare imperative; the rationale and
        # full instruction live in agents/critic-reviewer.md, which every
        # dispatched reviewer loads anyway. 9 tokens of headroom remain.
        #
        # 3611 -> 3612 (2026-08-04) -- the reviewer must relay consolidate's
        # `NEXT-ACTION:` line, the only carrier of the loop-termination rule
        # with a reader in the BUILDER role. Paid in full by the fourth application of
        # this comment's own first rule: the `resolutions` schema arm was
        # restated here for a mode that does not read this file, and where
        # emitting one FAILS consolidation -- so it was not merely redundant,
        # it invited a fail-closed error.
        #
        # 3612 -> 3589 (2026-08-04) -- the inert-count NOTE cap, funded with room
        # to spare by RELOCATING "Extending This Skill" to review-cycle.md. Fifth
        # application of this comment's own first rule, and the cleanest: that
        # section tells a MAINTAINER how to grow the Critic, and a reviewer never
        # extends the skill while reviewing. Maintainer-facing rationale inside a
        # per-review payload is the same class the goals-1-3.md budget comment
        # records cutting twice. Relocated, not deleted -- review-cycle.md is the
        # maintainer's companion file, which is the audience that section serves.
        #
        # 3589 -> 3611 (2026-08-05) -- a partial is now bound to the review that
        # dispatched it, not to the commit alone, so the coordinator template
        # carries the review id and the two rendezvous paths, and the single-pass
        # schema carries `dispatch_id`. Two trims paid part of it, both this
        # comment's own first rule: "the coordinator never resumes to aggregate"
        # was the parenthetical form of step 3's own heading, and "never compose
        # the paths yourself" is a REVIEWER instruction whose home is
        # agents/critic-reviewer.md.
        #
        # NOT paid in full, and deliberately so. The obvious remaining cut is
        # step 2's `model:` restatement -- and it must not be taken: that prose
        # is an emergency patch against reviewer-model tiering, pinned by
        # tests/preferences/test_reviewer_model_dispatch_prose.py, and buying
        # tokens by thinning a safety instruction is the wrong trade at any
        # exchange rate. 9 tokens of headroom remain, which is the intended
        # state, not an oversight: the next addition trims or relocates.
        #
        # 3611 -> 3612 (2026-08-07) -- the dormancy-era backlog gate here said
        # "when set, skip the walk", which the read-through cache made false: it
        # is the file every coordinator reviewer reads, so a sustainability
        # reviewer stopping here would skip the restored walk on every cut-over
        # product. Caught by the cumulative review, NOT by the suite -- the
        # tripwire asserted a substring of the old sentence that stayed true
        # while the clause around it inverted, so that assertion now pins the
        # direction of the gate instead of a prefix of it. The replacement was
        # drafted 10 tokens heavier and trimmed to +1 rather than bumped: the
        # backend condition and the query list live in cache-reads.md, and this
        # file needs only the route and the exit-6 rule. 8 tokens of headroom.
        # -19 on 2026-08-08: the derived-views bullet went with the views. No
        # replacement Status check was written HERE on purpose -- "Done when"
        # puts the Critic before the tick, so an unticked box during a chunk
        # review is the correct state and a check for it would false-positive on
        # every correctly-sequenced chunk. The PR reviewer's protocol carries it
        # instead, where the sequencing is finished.
        tokens = estimate_tokens(self.content)
        #
        # RAISED 3800 -> 3922 (2026-08-25, review-loop-termination Chunk 02).
        # The one raise the standing rule allows: a control that removes more
        # review work than it costs. Judgeability now governs review SCOPE —
        # `files_reviewed` narrows to the findings-eligible subject set and what
        # it sheds is handed over as `files_oracle`, read and not rated — which
        # takes 36% of ALL findings out of per-round review, measured across
        # 3,826 findings in 728 review facts. The reviewer payload grows ~3%
        # to buy that, and the trade is checkable in both directions from the
        # store. Funded first where it could be: the NOTE bullet's
        # record-only-text clause is gone, because record-only text is no longer a
        # per-round subject at all — it was a rule about severity for a class this
        # file's reader can no longer rate.
        #
        # RAISED AGAIN 3922 -> 3988 (2026-08-25, Chunk 02's own cumulative
        # review, R-9/R-15). The first raise priced the narrowing and UNDERPRICED
        # it: the subject rule shipped as an absolute while the protocol still
        # mandated findings about oracle files, and this review proved it by
        # producing one — its single `record_lint` finding sits on an oracle
        # path. Closing that by construction costs the carve-out naming the three
        # passes that own oracle findings, plus the third Records-Pass bar that
        # keeps record-only BLOCKING reachable (54 of 236, 23%) instead of
        # trading it away silently. Corrections to a rule this file introduced
        # two commits ago, not new scope — but they are a real cost the first
        # estimate missed, and recording that is the point of this dict.
        # RAISED 3988 -> 3995 (2026-09-09, base advance from develop). Not new
        # authorship: this branch and develop each grew this file under its own
        # declared budget, and the merge carries both. develop's addition is the
        # "a finding's subject is never another finding" bullet; this branch's is
        # the Records-Pass reach on Goal 4's severities. Neither is duplication
        # the other pays for, so there is nothing to pay in place with — the sum
        # is the honest number. The one trim available WAS taken, in
        # goals-1-3.md: see the raise recorded there.
        # RAISED AGAIN 3995 -> 4035 (2026-09-09, Chunk 03's own review, R-1).
        # This file is the final/cumulative reviewer's protocol and it still
        # taught eligibility as "findings-eligible, judgeable paths only" — the
        # exact rule Chunk 03 removed from the code. A reviewer reading it would
        # apply the removed rule, which is the load-bearing-prose bar, not a
        # wording preference. Paid down first: the draft spelled out the
        # question and why judgeability answers a different one and cost 50;
        # naming the predicate and leaving the case to
        # `coverage_algebra.is_review_subject` costs 31.
        # RAISED 3800 -> 3849 on 2026-09-03 (learnings-v2-docs Chunk 03), by
        # declaration: two fleet-rediscovered rules delivered as Goal 2 bullets
        # (`docs/discipline.md` rows 5 and 7). One over the reading; nothing banked.
        # RATCHETED 3849 -> 3816 (2026-09-03) with the reading.
        # MERGE 2026-09-15 (#759 develop sync): ceiling is one over the merged
        # reading — both lineages above are history and stand as written.
        # RAISED 4051 -> 4313 (2026-09-17, review-stages Chunk 02): the stage
        # rule reaches the final/cumulative reviewer — see LAST_MEASURED_TOKENS.
        # RATCHETED 4356 -> 4350 (review-interval-extension, 2026-09-22) with the reading.
        # RAISED 4350 -> 4393 (reviewer-prompt-file-list, 2026-09-22) — see LAST_MEASURED_TOKENS.
        # RAISED 4393 -> 4400 (#820, 2026-09-23) — see LAST_MEASURED_TOKENS.
        # LOWERED 3804 -> 3795 (requirements-alignment w1, 2026-10-09) with the reading.
        # RAISED 3795 -> 3899 (requirements-alignment w2, 2026-10-09): the goals check, declared
        # with the reading.
        # RAISED 3928 -> 3945 (flaky-rerun, 2026-10-26), DECLARED — see LAST_MEASURED_TOKENS.
        # LOWERED 3945 -> 3855 (critic-trim, 2026-11-10) with the reading.
        # RAISED 3855 -> 3869 (reviewer-model-cap, 2026-11-11): only the fork consolidates — see
        # LAST_MEASURED_TOKENS. Declared.
        # LOWERED 3869 -> 3864 (pr-reviewer-fold, 2026-11-11) with the reading.
        # RAISED 3864 -> 3951 (read-cost-review, 2026-11-11), DECLARED — see LAST_MEASURED_TOKENS.
        # RAISED 3951 -> 4001 (bounded-cumulative, 2026-11-11), DECLARED — see LAST_MEASURED_TOKENS.
        # RAISED 4001 -> 4049 (bounded-cumulative review round), DECLARED — see LAST_MEASURED_TOKENS.
        # RAISED 3951 -> 3964 (review-round-cost Critic round, R-7/R-9) — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 4049 -> 4062 (merge with develop, 2026-11-12): both branches' declared raises summed — see LAST_MEASURED_TOKENS.
        # RAISED 4062 -> 4071 (coherence-pass Chunk 01, 2026-11-16) — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 4071 -> 4111 (backlog-roi-wave2 Chunk 02, #847) — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 4111 -> 4172 (test-determinism Chunk 02, 2026-11-24) — see LAST_MEASURED_TOKENS. Declared.
        # LOWERED 4172 -> 4171 (boundary-review-per-release Chunk 06) with the reading.
        # RAISED (critic-good-faith-severity, 2026-11-26, owner ruling 2026-11-26): the
        # good-faith cap, a rule that removes review work, net of in-place cuts — see
        # LAST_MEASURED_TOKENS. Declared.
        # RAISED 4223 -> 4229 (narrow-verify, #1277, 2026-12-02) — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 4229 -> 4322 (test-proportionality Chunk 02) — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 4322 -> 4336 (verify-coverage-judged-none, 2026-12-03) — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 4336 -> 4350 (per-command evidence findable, 2026-12-09) — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 4345 -> 4439 (learnings-cut, 2026-12-24) — see LAST_MEASURED_TOKENS. Declared.
        assert tokens < 4171, f"review-protocol.md is ~{tokens} tokens, should be <4171"


# =============================================================================
# goals-1-3.md — the chunk / verify-resolutions payload
# =============================================================================


class TestExposedApiContractPresence:
    """#706: a declared `Exposed API:` surface must appear in the contract artifact.

    Both Goal 2 carriers state it, with the same anchor phrase, because the
    chunk reviewer and the final reviewer read different files and neither
    reads the other; `planning.md` states the author-side rule.
    """

    @pytest.mark.parametrize(
        "rel", ["skills/critic/goals-1-3.md", "skills/critic/review-protocol.md"]
    )
    def test_goal_2_checks_the_surface_against_the_contract(self, rel):
        text = read_file(rel)
        assert "Contract presence:" in text
        assert "must appear in the API contract artifact" in text
        assert "naming the surface and its artifact" in text

    def test_planning_states_the_rule(self):
        text = read_file("methodology/planning.md")
        assert "contract must describe the named surface by the time the chunk ships" in text


class TestCriticGoals13:
    """`chunk` and `verify-resolutions` read this file INSTEAD of
    review-protocol.md + review-cycle.md.

    Why the split exists, measured over all 267 review facts carrying a
    duration: `chunk` missed its 1-2 min target in 30 of 30 recorded runs and
    `verify-resolutions` in 148 of 155, while `final` — loading the same
    protocol for more than twice the goals — sat INSIDE its target 85% of the
    time. The 96 smallest verify runs (<=5 changed files) still took a median
    240s, so the floor is not diff size; it is what gets loaded before a single
    changed line is read.
    """

    @pytest.fixture(autouse=True)
    def load(self):
        self.content = read_file("skills/critic/goals-1-3.md")
        self.protocol = read_file("skills/critic/review-protocol.md")

    def test_payload_at_most_half_the_full_protocol(self):
        """The chunk's acceptance criterion, pinned: measured payload for these
        modes drops by at least half.

        Compared against what these modes loaded BEFORE — review-protocol.md
        plus review-cycle.md, which the protocol pointed at eight times, so a
        reviewer following its pointers read both. SKILL.md is common to every
        mode and cancels out of the comparison."""
        cycle = read_file("skills/critic/review-cycle.md")
        before = estimate_tokens(self.protocol) + estimate_tokens(cycle)
        after = estimate_tokens(self.content)
        assert after * 2 <= before, (
            f"goals-1-3.md is ~{after} tokens against a ~{before}-token predecessor "
            f"({100 * after // before}%) — the split must at least halve the payload"
        )

    def test_token_budget(self):
        # The ceiling is the number this test asserts, and nothing else should
        # restate it. This file is the chunk / verify-resolutions payload and
        # orders its reader to open nothing else, so every pointer-chase it
        # would cause has to be inlined here instead -- which is why it is long,
        # and why the ceiling is the thing that governs rather than a line count.
        #
        # The standing rule, and the only part of this comment that decides
        # anything: THE NEXT ADDITION TRIMS OR RELOCATES, IT DOES NOT BUMP. A
        # check belonging to goals 1-3 is funded by compressing prose here,
        # never by dropping a check and never by raising the ceiling. Raising it
        # requires showing the framework is provably better for the raise AND
        # that no headroom is left in upleveling -- cutting detail, dates,
        # worked examples and definitions the reader never applies.
        #
        # Two cuts that paid for real additions, kept because they generalize:
        # a definition the machine already emits is not worth restating (the
        # reviewer is told to read `record_lint`'s own message and raise it), and
        # neither is a rationale explaining why this file is short, addressed to
        # a maintainer, inside the file whose purpose is minimum reviewer
        # payload.
        #
        # Standing trim candidates when the next editor needs room: the
        # normative-authority block, the longest passage that is not a
        # per-finding severity. (The chunk-`Type:` paragraph was the other
        # standing candidate and has now been spent — see below.)
        #
        # 1960 -> 1992 (2026-08-04) -- the reviewer must relay consolidate's
        # `NEXT-ACTION:` line, the only carrier of the loop-termination rule
        # with a reader in the BUILDER role: measured on a released version, one
        # consumer branch ran ten Critic rounds while the rule sat in two files
        # that branch never opened and in a directive that printed into seven
        # reviewer forks and zero builder contexts. Bought at 32 tokens rather
        # than ~160 by having CODE own the wording (`next_action_line`) and the
        # prose only order the relay -- the ceiling held without a bump, which
        # is this comment's standing rule.
        #
        # Paid twice, because the first version of the relay order sat where the
        # no-findings shorthand swallowed it -- dropping the carrier in exactly
        # the clean-pass case it exists for -- and making it unconditional cost
        # more than the order itself. Funded by compressing the chunk-`Type:`
        # paragraph, and by cutting a regrown instance of the very clause this
        # comment already records cutting once: a rationale addressed to a
        # MAINTAINER ("following a pointer at review time is the payload this
        # file exists to remove") inside the file whose purpose is minimum
        # reviewer payload.
        #
        # 1992 -> 1994 (2026-08-04) -- `verify-resolutions` rates new findings
        # BLOCKING only, so a re-review cannot manufacture the non-blocking work
        # that supplies the next round. Bought at 17 words for the same reason
        # the NEXT-ACTION relay was bought at 32: the worked instances live in
        # CODE (`VERIFY_RATES_BLOCKING_ONLY_DIRECTIVE`, printed at dispatch) and
        # this file carries only the rule. Funded by the standing candidate
        # above -- "Judge jurisdiction yourself; applicability is recorded,
        # never assumed", the most abstract sentence in the normative-authority
        # block and the only one that assigns no verdict -- plus the opening
        # "The complete instruction set for these two modes", which the H1 and
        # the self-contained clause on the same line both already say.
        #
        # It sits in the PREAMBLE, not in `## Severity`, and that is a budget
        # fact as much as a design one: Severity is below all three goal
        # sections, so the cheap placement would have been read after every
        # severity it governs -- paying 17 words for nothing. Ordering beats
        # presence (`test_the_protocol_carries_it_before_any_severity_is_assigned`).
        #
        # 1994 -> 1990 (same day, that chunk's review): the narrowing needed two
        # more clauses to be TRUE, and both were funded with room left over.
        # "record-lint entries included" (+2) resolves a specific-over-general
        # conflict -- the record-lint paragraph 20 lines below assigns WARNING
        # and NOTE imperatively, inside the one mode that records neither, and
        # this is the only protocol file that mode may open. "no observations"
        # (+2) stops the report contract's clean-pass line instructing "No
        # issues found" from a pass that demoted three observations, which
        # would have defeated the cost-bound the whole narrowing rests on.
        # PAID BY the `## Severity` BLOCKING legend's example list (-8):
        # "(broken tests, dropped requirements, security vulnerabilities,
        # unlisted deps)" restates four checks stated in full above it, in the
        # legend that DEFINES the severity -- the definition is "must fix before
        # proceeding" and the examples were a fourth restatement. Generalizes
        # with the two cuts recorded above: a legend that re-lists its own
        # section's contents is paying twice for one instruction.
        #
        # NOTE for the next editor: the two normative-authority blocks (here and
        # review-protocol.md) diverged for the first time with the trim above,
        # and nothing measures the seam. Mandatory in BOTH: every claim that
        # assigns a verdict (what binds, the departure -> BLOCKING/NOTE rule,
        # the stale-registry NOTE). Droppable HERE first: claims that assign
        # none. That is the rule the divergence was chosen under.
        #
        # 1990 -> 1994 (2026-08-04) -- the inert-count NOTE cap, plus dropping
        # `numeric counts` from the doc-only Goal 1 target list (a REMOVAL that
        # part-funds its own addition: the protocol stops asking for the finding
        # the cap then has to rate). Funded the rest by the `## Record your
        # judgment` sentence enumerating what `critic-consolidate` does (appends
        # the fact, regenerates the cache, anchors the ledger, clears the
        # marker) -- mechanism the reviewer neither verifies nor uses; the
        # actionable half ("run it yourself", "You write nothing else") stayed.
        #
        # **The trim tried FIRST was rejected by a guard, and that is the entry
        # worth reading.** The `graded chunk` record-lint entry spells out both
        # guess-paths (chunk inferred from build-plan Status, plan from
        # `active_build_plan`), twenty lines under this file's own instruction
        # that each entry "carries its own explanation - raise it, don't restate
        # it" -- so the surrounding prose appeared to argue for the cut, and it
        # was taken. `test_both_unchecked_shapes_are_graded_on_every_reviewer
        # _surface` in tests/test_record_lint.py failed, and its docstring names
        # this exact edit as the predicted casualty of a token-diet pass on this
        # file. Naming only ONE guess-path leaves the other readable as a clean
        # grade, which is how the assumption shape gets read as BLOCKING -- a
        # false blocker no `--chunk` can clear. The generalization is already in
        # learnings and now has a second instance: prose that reads as redundant
        # may be the only witness to a contract. Uplevel aggressively, then run
        # the suite; the guards decide what was redundant, not the reading.
        #
        # The cap sits in the `## Severity` NOTE legend and the narrowing does
        # NOT, which is not an inconsistency: the narrowing governs whether to
        # report at all, decided continuously while reading the goals, so it had
        # to precede them; a severity cap is a LOOKUP made once at write-up, and
        # the legend entry already owns its parent rule (record prose is a NOTE).
        # Both placements
        # are asserted, not assumed -- `assert_inert_count_cap` requires the cap
        # INSIDE the legend entry, and the ordering pin keeps the narrowing above
        # goal 1.
        #
        # 1994 -> 1998 (2026-08-05) -- +4 across two passes: the
        # write path now points at the manifest's `rendezvous` entry instead of
        # a literal filename, and the schema gained `dispatch_id`. Paid by two
        # cuts of this comment's own kind, and the record here is the SECOND
        # attempt, kept because the first is the more useful lesson.
        #
        # The first attempt funded the addition by compressing the closing
        # "**Either way** your last line is consolidate's `NEXT-ACTION:` ... the
        # clean pass is where it matters most" down to one word. It looked like
        # de-duplication -- the relay order IS stated 30 lines above -- and it
        # was not: `test_goals_1_3_relay_survives_the_clean_pass_shorthand`
        # exists precisely because that sentence's job is to stop the
        # no-findings shorthand swallowing the relay, and it pins "Either way"
        # for that reason. THE LESSON: a sentence that restates a nearby rule in
        # the one place a reader is about to shortcut it is not a copy, it is
        # placement -- and a guard that names a phrase is naming a function.
        # Reverted in full.
        #
        # What paid instead: "read the manifest's `record_lint`, never re-derive
        # it" carried an imperative that the very next sentence carries WITH its
        # reason attached ("never recount what it counted: that is how a record
        # defect buys a review round"), and Goal 2's record-checks bullet ended
        # "raise them at the severities given there" -- a pointer to severities
        # the preamble had already assigned, eight lines up.
        #
        # The +4 is the cumulative review's R-9, paid at face value: the
        # `dispatch_id` / `resolutions[].review_id` disambiguation had landed in
        # agents/critic-reviewer.md, whose reader never writes `resolutions`.
        # THIS file is the only surface whose reader writes both, and they sat
        # eight lines apart with no cue. Three words in the schema example.
        #
        # 2265 -> 2272 (2026-09-02) -- the budget gate's two findings are graded
        # here because an ungraded record-lint check reaches a reviewer with no
        # verdict — a check has shipped in exactly that state. Spent from
        # headroom, not paid: one clause, two check names and a severity, and
        # the rule behind it lives with the check in `review-cycle.md`.
        #
        # 2275 -> 2278 (2026-09-02) -- the `unchecked` rule became RELATIONAL
        # ("one step below the check it names") because it was an enumeration of
        # prefixes: every new BLOCKING check landed silently in the NOTE default,
        # so a check that could not run read as advisory -- the state the
        # `chunk-ref-missing unchecked` bullet exists to prevent. PAID FOR: the
        # four per-severity sentences merged into three (the merge seam had
        # graded `learnings-over-budget` BLOCKING twice in consecutive
        # sentences), and "Every other entry is a NOTE you must still state"
        # became "State every entry" -- the severity is now the rule's, not the
        # sentence's. Net +3, carrying one added check name.
        tokens = estimate_tokens(self.content)
        #
        # RAISED 2250 -> 2302 (2026-08-25, review-loop-termination Chunk 02).
        # The one raise the standing rule allows: a control that removes more
        # review work than it costs. Judgeability now governs review SCOPE —
        # `files_reviewed` narrows to the findings-eligible subject set and what
        # it sheds is handed over as `files_oracle`, read and not rated — which
        # takes 36% of ALL findings out of per-round review, measured across
        # 3,826 findings in 728 review facts. The reviewer payload grows ~2%
        # to buy that, and the trade is checkable in both directions from the
        # store. Funded first where it could be: the same record-only-text clause in the
        # Severity section, and `files_changed` dropped from step 1's scope list —
        # the subject/oracle split is what a reviewer scopes by now.
        #
        # RAISED AGAIN 2302 -> 2320 (2026-08-25, Chunk 02's own cumulative
        # review, R-9/R-15). The first raise priced the narrowing and UNDERPRICED
        # it: the subject rule shipped as an absolute while the protocol still
        # mandated findings about oracle files, and this review proved it by
        # producing one — its single `record_lint` finding sits on an oracle
        # path. Closing that by construction costs the carve-out naming the three
        # passes that own oracle findings, plus the third Records-Pass bar that
        # keeps record-only BLOCKING reachable (54 of 236, 23%) instead of
        # trading it away silently. Corrections to a rule this file introduced
        # two commits ago, not new scope — but they are a real cost the first
        # estimate missed, and recording that is the point of this dict.
        # RAISED 2320 -> 2345 (2026-09-09, base advance from develop) — same
        # cause as review-protocol.md's raise above, same two contributions.
        # Paid in place first: step 1's scope list went back to naming the
        # review interval rather than re-enumerating `files_changed`, because
        # the subject/oracle sentence below it is what a reviewer scopes by now
        # and the flat list restated it. That trim funded 4 of the 25.
        # Ceiling 2280 -> 2278 on 2026-09-02 (learnings-v2-delete Chunk 01),
        # ratcheted by the two tokens the retired entry-shape clause freed.
        # A cut that leaves the ceiling where it was converts a deletion into a
        # standing credit the next addition spends without declaring it.
        tokens = estimate_tokens(self.content)
        # RAISED 2278 -> 2334 on 2026-09-03 (learnings-v2-docs Chunk 03), by
        # declaration: two fleet-rediscovered rules delivered as Goal 2 bullets
        # (`docs/discipline.md` rows 5 and 7). One over the reading; nothing banked.
        # RATCHETED 2334 -> 2302 (2026-09-03) with the reading.
        # MERGE 2026-09-15 (#759 develop sync): ceiling is one over the merged
        # reading — both lineages above are history and stand as written.
        # RAISED 2345 -> 2400 (2026-09-16, observations become recordable).
        # DECLARED, not trimmed to fit, per the rule that a ceiling forces a
        # decision and trimming spends whichever clause is least defended.
        # What it bought: a `verify-resolutions` reviewer now writes its demoted
        # items into the partial's `observations` array, so the builder can
        # ACCEPT one on the record instead of fixing it purely to leave a trace
        # — measured as rounds 4 and 5 of six on one consumer branch. The file
        # has to SHOW the key, because this JSON block is the schema a reviewer
        # transcribes and a key it must write while no example carries it is the
        # seam where an identifier silently degrades. The rule "have CODE own
        # the wording" was applied as far as it goes: the entry shape, the
        # refusal and the reasoning all live in
        # `VERIFY_RATES_BLOCKING_ONLY_DIRECTIVE`, printed at dispatch, and what
        # is bought here is the key plus two sentences, one of them the mode
        # scope: this file serves `chunk` mode too, and consolidation
        # fail-closes on an `observations` array from a non-verify dispatch.
        # Paid in place first: step 4's "Nothing else executes" restated the
        # bolded never-run rule three lines above it. That trim funded 5 of the
        # 66.
        # MERGE 2026-09-16 (#759 develop sync): both raises above are real and
        # additive — learnings-v2's Goal 2 bullets and develop's observations key.
        # Ceiling is one over the measured merged reading; nothing banked.
        # RAISED 2435 -> 2610 (2026-09-17, review-stages Chunk 02): the inner
        # BLOCKING set, stated in full because this file may point nowhere —
        # see LAST_MEASURED_TOKENS.
        # RAISED 2653 -> 2666 (#820, 2026-09-23) — see LAST_MEASURED_TOKENS.
        # LOWERED 2668 -> 2660 (requirements-alignment w1, 2026-10-09) with the reading.
        # LOWERED 2660 -> 2650 (empty-verify-rounds, 2026-10-13) with the reading.
        # RAISED 2650 -> 2671 the same day, DECLARED — see LAST_MEASURED_TOKENS (net +11 on the branch).
        # RAISED 2689 -> 2707 (flaky-rerun, 2026-10-26), DECLARED — see LAST_MEASURED_TOKENS.
        # LOWERED 2707 -> 2499 (critic-trim, 2026-11-10) with the reading.
        # LOWERED 2499 -> 2494 (pr-reviewer-fold, 2026-11-11) with the reading.
        # RAISED 2494 -> 2507 (review-round-cost, #900, 2026-11-11) — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 2507 -> 2523 (coherence-pass Chunk 01, 2026-11-16) — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 2523 -> 2584 (test-determinism Chunk 02, 2026-11-24) — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 2584 -> 2662 (critic-good-faith-severity, 2026-11-25, owner ruling 2026-11-26): the
        # good-faith cap, a rule that removes review work, net of in-place cuts — see
        # LAST_MEASURED_TOKENS. Declared.
        # RAISED 2650 -> 2656 (narrow-verify, #1277, 2026-12-02) — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 2656 -> 2749 (test-proportionality Chunk 02) — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 2749 -> 2763 (verify-coverage-judged-none, 2026-12-03) — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 2758 -> 2836 (learnings-cut, 2026-12-24) — see LAST_MEASURED_TOKENS. Declared.
        assert tokens < 2833, f"goals-1-3.md is ~{tokens} tokens, should be <2833"

    def test_is_self_contained(self):
        """No follow-the-pointer reads at review time — the acceptance criterion
        the line count was traded for. A reviewer in these modes reads this file
        and stops.

        The rule is about *directives*, not the strings: the file names the two
        protocol files precisely once, to forbid opening them, and a concrete
        prohibition instructs better than "don't read the others." So every line
        mentioning one must be that prohibition — which also means a future edit
        cannot smuggle a read-directive back in under the same filename."""
        pointers = _files_the_fast_path_must_not_open()
        offenders = [
            ln for ln in self.content.split("\n")
            if any(p in ln for p in pointers) and "do not open" not in ln
        ]
        assert not offenders, f"goals-1-3.md sends the reviewer elsewhere: {offenders}"

    def test_no_check_from_goals_1_3_was_dropped(self):
        """The distillation must lose no check. Every check in the protocol is
        severity-mapped, so a dropped one shows up as a missing verdict — this
        counts them rather than trusting the prose, and anchors the named checks
        that a recount alone would not catch.

        **This test is also what makes the duplication safe.** Goals 1-3 now
        exist in two files, which is real duplication and the obvious objection
        to the split. It is deliberate and policed rather than tolerated: the
        count invariant below is directional (`got >= src`), so adding a check
        to review-protocol.md's goals 1-3 without adding it here FAILS — the two
        copies cannot drift apart in the direction that matters, which is a
        check the chunk-mode reviewer never sees.

        The alternative considered and rejected: delete goals 1-3 from
        review-protocol.md and have `final`/`cumulative` read both files. That
        removes the duplication outright, but it re-splits the full
        payload across two files to fix a problem this test already closes, and
        the plan scopes `final`/`cumulative` to keep the full protocol. Revisit
        if the anchor list below starts needing maintenance every time a goal
        changes — that would mean the coupling had become the cost.
        """
        goals = self.protocol[
            self.protocol.index("### 1. Nothing Is Broken"):
            self.protocol.index("### 4. Everything Is Coherent")
        ]
        # Compare goal section to goal section. Counting the WHOLE of
        # goals-1-3.md against a protocol *slice* silently bought slack: the
        # inlined record-lint table, the normative-authority preamble and the
        # `## Severity` legend all carry verdicts of their own and have no
        # counterpart inside the slice, which left room for two unmirrored
        # WARNING checks — and WARNING is the modal severity here. Slack in a
        # drift detector is indistinguishable from the drift it is watching for.
        mine = self.content[
            self.content.index("## 1. Nothing Is Broken"):
            self.content.index("## Severity")
        ]
        for sev in ("BLOCKING", "WARNING", "NOTE"):
            src = goals.count(f"**{sev}**")
            got = mine.count(f"**{sev}**")
            assert got >= src, (
                f"goals-1-3.md's goal sections carry {got} {sev} verdicts against the "
                f"protocol's {src} — a check was added to one copy and not the other"
            )
        for anchor in (
            "test-status", "verify-coverage", "missing-coverage:", "pre-existing",
            "exact-match", "property-based", "injection", "hardcoded secrets",
            "trust boundaries", "explicitly descoped", "observable behavior",
            "Goals present", "record_lint", "project-preferences.md",
            "accessibility", "infrastructure_dependencies", "Foreign API",
            "Exposed API", "api_error_model_approach", "operator-verification",
            "unlisted dependencies", "undocumented architectural", "broad exception",
            "prawduct:allow", "Trivial because",
        ):
            assert anchor.lower() in self.content.lower(), f"goals-1-3.md dropped check anchor {anchor!r}"

    def test_carries_what_the_pointers_used_to_fetch(self):
        """Self-containment is only real if the inlined content is here. These
        are the four pointer-chases the old payload forced."""
        # Record-lint's ratings left this payload for code (`record_lint.SEVERITY`,
        # applied by consolidation); what must be here is the rule that the
        # reviewer neither raises nor re-derives one.
        assert "record_lint" in self.content and "Never raise, restate or recount one" in " ".join(self.content.split())
        assert "designer-handoff" in self.content     # the chunk `Type:` selector
        assert "Normative authority" in self.content  # Goal 3's binding preamble
        assert '"resolutions"' in self.content        # the verify-resolutions schema arm
        # The ceiling was raised 2345 -> 2400 to buy this key, on the argument
        # that the JSON block has to SHOW what a reviewer is told to write. The
        # argument is only honoured while the key is here: the file sits one
        # token under its ceiling, so the next editor needing room trims the
        # least-defended clause, and an unpinned one is undefended by
        # definition. The twin carrier in `VERIFY_RATES_BLOCKING_ONLY_DIRECTIVE`
        # is already pinned; this is the half that was not.
        assert '"observations"' in self.content       # the demotion record's schema arm

    def test_an_inert_count_is_capped_at_an_observation(self):
        """The `chunk`/`verify-resolutions` half of the sink-side cap — same
        helper as `TestCriticSkill`, so the two copies cannot disagree."""
        assert_inert_count_cap(self.content, "goals-1-3.md")

    def test_the_doc_only_selector_no_longer_hunts_counts(self):
        """The source side: the protocol stopped ASKING for count findings.

        The doc-only row aimed Goal 1 at "prose and numeric counts", which made
        the contestable-count finding an *instruction* rather than an accident —
        roughly one finding in eleven across the measured window was
        count-shaped. Removing the direction is the cheaper half of R4 and the
        only half that acts before a reviewer has formed an opinion; the NOTE
        cap above only limits the damage once one has.

        Asserted on BOTH carriers because the row exists twice — here (what a
        chunk / verify-resolutions reviewer reads) and `cross-checks.md`'s
        selector table (what every other reader consults). Dropping it from one
        leaves the other instructing the opposite, which is worse than leaving
        both: a reviewer that finds the surviving copy has an explicit mandate.
        """
        doc_only = next(ln for ln in self.content.split("\n") if "`doc-only`:" in ln)
        assert "numeric counts" not in doc_only, (
            "goals-1-3.md still directs doc-only Goal 1 at counts"
        )
        assert "Goal 1 prose only" in doc_only
        row = next(
            ln for ln in read_file("skills/critic/cross-checks.md").split("\n")
            if ln.startswith("| `doc-only`")
        )
        assert "numeric counts" not in row, (
            "cross-checks.md's Per-Chunk Type selector still asks for counts — "
            "the two carriers now instruct opposite things"
        )

    def test_the_clean_pass_shorthand_does_not_swallow_observations(self):
        """`verify-resolutions` demotes findings into prose, so "no findings" and
        "nothing to report" stopped being the same thing.

        The report contract's shorthand ("No issues found.") is keyed on the
        `findings` array. Left keyed there, a pass that demoted five
        observations reports silence — and the entire cost argument for the
        narrowing is that the builder still READS them. The first real use of
        the rule demoted five, so this is not hypothetical.
        """
        closing = self.content[self.content.index("Then report to the user"):]
        assert "No findings, no observations" in closing, (
            "the clean-pass shorthand is keyed on findings alone again — a pass "
            "that demoted observations now reports 'No issues found', which "
            "deletes the only channel the demotion leaves them"
        )

    def test_never_runs_anything(self):
        """The no-execution rule is load-bearing and must survive distillation."""
        lower = self.content.lower()
        assert "never run tests" in lower or "do not run tests" in lower

    def test_does_not_carry_the_final_only_payload(self):
        """The split is only worth its cost if the seven-goal content is gone —
        a copy that regrew into the full protocol would pass every test above."""
        for absent in (
            "Everything Is Coherent", "Decisions Were Deliberate",
            "The Design Is Sound", "Coordinator Pattern",
            "Framework-Specific Checks", "Backlog Reconciliation",
        ):
            assert absent not in self.content, f"goals-1-3.md regrew {absent!r} — that is final-mode payload"


def _files_the_fast_path_must_not_open() -> tuple[str, ...]:
    """Every Critic file a `chunk`/`verify-resolutions` reviewer must not be sent
    to: each file `SKILL.md` routes by `${CLAUDE_SKILL_DIR}/` other than the fast
    path's own `goals-1-3.md`, plus `review-cycle.md`, which no reviewer loads.

    Derived rather than listed: the hand-kept tuples this replaced missed
    `framework-checks.md` in two places and needed two new files added when the
    review cycle was split (opus-55 W3b)."""
    skill = read_file("skills/critic/SKILL.md")
    routed = set(re.findall(r"\$\{CLAUDE_SKILL_DIR\}/([\w-]+\.md)", skill))
    files = (routed - {"goals-1-3.md"}) | {"review-cycle.md"}
    assert {"review-protocol.md", "cross-checks.md", "coordinator.md", "framework-checks.md"} <= files, files
    return tuple(sorted(files))


class TestCriticSkillRoutesByMode:
    """SKILL.md step 2 selects the payload; without this the new file exists and
    nothing reads it."""

    @pytest.fixture(autouse=True)
    def load(self):
        self.content = read_file("skills/critic/SKILL.md")

    def test_token_budget(self):
        # Ceiling 3450 against a reading of 3445 (`estimate_tokens`, recorded in
        # LAST_MEASURED_TOKENS above): four tokens of slack under the strict
        # `<`, and deliberately tighter than any sibling ceiling in this module.
        # This is the one payload EVERY mode loads -- the skill body a reviewer
        # reads before step 1 has told it which protocol file it needs -- so a
        # token added here is paid by the fast `chunk` path whose whole reason
        # for existing is to not read the seven-goal protocol, and paid again by
        # each coordinator reviewer on a `final`/`cumulative`. Unconditional
        # payload is therefore the most expensive place in the skill to grow and
        # the worst available relocation target, not an exempt one; the ceiling
        # is what stops it being the cheap destination instead. Same standing
        # rule as every other budget comment here: THE NEXT ADDITION TRIMS OR
        # RELOCATES, IT DOES NOT BUMP.
        #
        # It lives in this class because this class owns SKILL.md; the mode
        # routing it asserts around it is the reason the ceiling is this tight.
        tokens = estimate_tokens(self.content)
        #
        # RAISED 3450 -> 3457 (2026-08-25, review-loop-termination Chunk 02).
        # The one raise the standing rule allows: a control that removes more
        # review work than it costs. Judgeability now governs review SCOPE —
        # `files_reviewed` narrows to the findings-eligible subject set and what
        # it sheds is handed over as `files_oracle`, read and not rated — which
        # takes 36% of ALL findings out of per-round review, measured across
        # 3,826 findings in 728 review facts. The reviewer payload grows ~0.3%
        # to buy that, and the trade is checkable in both directions from the
        # store. Funded first where it could be: nothing here — step 5 is one line and
        # the +9 is the split it now names.
        #
        # RAISED 3457 -> 3475 (2026-09-09, review-loop-termination Chunk 04).
        # The same allowed raise, for the same reason: a control that removes
        # more review work than it costs. The round budget ends a loop the
        # measured store says has no natural fixed point — yield per full round
        # RISES (13.5 -> 18.4, 99% of findings new), so nothing else stops it —
        # and its refusal needs a row here or the skill cannot route the exit
        # code, which is worse than not having one: an unrouted refusal reads as
        # a dispatch failure and gets retried in another mode, buying the round.
        # Funded first: exit 3's guard-refusal parenthetical went (a fact no gate
        # reads, documented in `api-contract.md`), and the row is a route rather
        # than a copy of `review-cycle.md`'s explanation.
        #
        # RAISED 3478 -> 3485 (2026-09-17, review-stages Chunk 03). The stage
        # rule on the per-mode scope line, funded first by the fall-through
        # bullet's retired clauses — see LAST_MEASURED_TOKENS.
        # RAISED 3485 -> 3616 (2026-09-17, review-stages Chunk 04). The
        # `deferred` bullet: a fifth helper answer the fork must not forward to
        # `critic-begin` — see LAST_MEASURED_TOKENS. Same allowed kind: a
        # control that removes review work (the per-chunk round on short plans).
        # RAISED 3616 -> 3650 (2026-09-18, test-status-clause). Step 5's
        # `test-status` claim corrected: exit 0 does not establish tree
        # coverage on the session-fresh disjunct — see LAST_MEASURED_TOKENS,
        # where the reason is recorded. One over the reading, nothing banked.
        # RATCHETED 3650 -> 3644 (review-interval-extension, 2026-09-22) with the reading.
        # RAISED 3644 -> 3657 (review-interval-extension, 2026-09-22): the demotion
        # property's full case list — see LAST_MEASURED_TOKENS. Declared, one over the reading.
        # RATCHETED 3657 -> 3652 (review-interval-extension PR review, 2026-09-22) with the reading.
        # RAISED 3652 -> 3681 (review-scrub-seams, 2026-09-22): the exit-6 row;
        # the reason is at the LAST_MEASURED_TOKENS entry.
        # RAISED 3681 -> 3685 (#820, 2026-09-23) — see LAST_MEASURED_TOKENS.
        # RAISED 3685 -> 3720 (review-friction, 2026-09-25) — see LAST_MEASURED_TOKENS.
        # RAISED 3720 -> 3721 (review-friction, 2026-09-26) — see LAST_MEASURED_TOKENS.
        # RATCHETED 3140 -> 3113 (#1050 work-unit binding, 2026-10-25) with the reading.
        # RATCHETED 3113 -> 3096 (chunk-status, 2026-10-25) with the reading.
        # RAISED 3096 -> 3108 (evidence-transport, 2026-10-25): the `evidence` grant narrowed
        # to `status`/`list` — see LAST_MEASURED_TOKENS. Declared.
        # LOWERED 3108 -> 3101 (final-review-chunks, 2026-10-26) — see LAST_MEASURED_TOKENS.
        # RAISED 3101 -> 3106 (chunk-state-table, 2026-10-27): `--chunks` no longer bounds what a
        # review certifies — see LAST_MEASURED_TOKENS. Declared.
        # LOWERED 3106 -> 3101 (second-clone-evidence, 2026-10-28) with the reading.
        # LOWERED 3101 -> 3078 (critic-trim, 2026-11-10) with the reading.
        # RAISED 3078 -> 3089 (reviewer-model-cap, 2026-11-11): step 4 passes `--session-model` —
        # see LAST_MEASURED_TOKENS. Declared.
        # RAISED 3089 -> 3147 (reviewer-model-cap, 2026-11-11): the hand-off branch — see
        # LAST_MEASURED_TOKENS. Declared.
        # RAISED 3147 -> 3158 (bounded-cumulative, 2026-11-11), DECLARED — see LAST_MEASURED_TOKENS.
        # RAISED 3158 -> 3178 (bounded-cumulative review round), DECLARED — see LAST_MEASURED_TOKENS.
        # RAISED 3147 -> 3204 (review-round-cost Chunk 01, #961): `validate-partial` grant, step and
        # remedy sentence — see LAST_MEASURED_TOKENS. Declared.
        # LOWERED 3204 -> 3189 (review-round-cost Critic round, R-8) with the reading.
        # RAISED 3178 -> 3221 (merge with develop, 2026-11-12): both branches' declared raises summed — see LAST_MEASURED_TOKENS.
        # RAISED 3221 -> 3228 (review-round-cost merge review, 2026-11-12) — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 3228 -> 3266 (verify-resolutions-lineage, #724, 2026-11-15) — see LAST_MEASURED_TOKENS. Declared.
        # LOWERED 3266 -> 3254 (retire-chunk-status-shims, #1055, 2026-11-15) — see LAST_MEASURED_TOKENS.
        # RAISED 3254 -> 3262 (coherence-pass Chunk 01, 2026-11-16) — see LAST_MEASURED_TOKENS. Declared.
        # LOWERED 3262 -> 3232 (backlog-roi Chunk 03, #662, 2026-11-18) — see LAST_MEASURED_TOKENS.
        # LOWERED 3232 -> 3226 (backlog-roi-wave2 Chunk 04, #723) with the reading — see LAST_MEASURED_TOKENS.
        # RAISED 3226 -> 3248 (chunk-plan-order Chunk 02, #1141): exit 8's row — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 3248 -> 3279 (credential-placeholders Chunk 02): exit 9's row — see LAST_MEASURED_TOKENS. Declared.
        # LOWERED 3279 -> 3266 (boundary-review-per-release round 6, R-4) with the reading — see LAST_MEASURED_TOKENS.
        # RAISED 3266 -> 3374 (fork-project-dir, #1253): `git -C` and `--project-dir` grants — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 3374 -> 3408 (fork-project-dir Critic round, R-1) — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 3408 -> 3442 (chunks-named-at-boundary, #1261) — see LAST_MEASURED_TOKENS. Declared.
        # LOWERED 3442 -> 3438 (cumulative-critic-gaps, #1305) with the reading — see LAST_MEASURED_TOKENS.
        # LOWERED 3438 -> 3430 (review-gates-native-rating Chunk 02, #1355) with the reading — see LAST_MEASURED_TOKENS.
        assert tokens < 3429, f"SKILL.md is ~{tokens} tokens, should be <3429"

    def test_step_2_names_both_payloads(self):
        line = next(ln for ln in self.content.split("\n") if ln.startswith("2. "))
        assert "goals-1-3.md" in line
        assert "review-protocol.md" in line
        for mode in ("chunk", "verify-resolutions", "final", "cumulative"):
            assert mode in line, f"SKILL step 2 does not route {mode}"

    def test_header_scopes_every_final_only_file_it_names(self):
        """The header is the FIRST instruction in the skill body, so it beats
        step 2 on reading order — an agent obeys it before it knows its mode.

        It used to say `review-protocol.md` "(read this first)" and not mention
        `goals-1-3.md` at all, so a chunk-mode review loaded the entire
        10,519-token predecessor payload before step 2 told it not to. The split
        was correct on disk and inert on the instruction path, and every
        size-measuring guardrail stayed green through it.

        Asserting the class, not that one instance: pinning the literal string
        "read this first" would pass the moment someone reworded the directive.
        Every header bullet naming a final-only file must scope itself to the
        modes that read it, which no rewording escapes."""
        header = self.content.split("## Structural Constraints", 1)[0]
        assert "goals-1-3.md" in header, "the header omits the fast-mode protocol file"
        assert "after step 1" in header.lower() or "only after" in header.lower(), (
            "the header must state that the protocol read follows mode resolution"
        )
        # The file-list BULLETS are the routing; the surrounding prose is not
        # (one line names `review-cycle.md` as an example of resolving a bare
        # sibling path, which is a rule about where files live, not an
        # instruction to read one).
        unscoped = [
            ln.strip()[:110] for ln in header.split("\n")
            if ln.lstrip().startswith("- ")
            and any(f in ln for f in _files_the_fast_path_must_not_open())
            and not any(m in ln for m in ("final", "cumulative", "reviewer_model"))
        ]
        assert not unscoped, f"header lists a final-only file without scoping it: {unscoped}"

    def test_the_single_pass_bullet_never_cites_a_final_only_file(self):
        """The single-pass roster bullet is the fast path's write-up
        instruction, and everything it needs is in goals-1-3.md.

        This is its own test because a line-level check cannot police it: the
        bullet permanently contains the words "small `final`/`cumulative`" (it
        describes when small final reviews go single-pass), so any rule that
        excuses a line for mentioning `final` excuses THIS line unconditionally
        — and it is the exact line that carried the `(schema: review-protocol.md
        …)` pointer a blocking round was spent removing. Zero citations here."""
        bullet = next(
            ln for ln in self.content.split("\n")
            if 'Roster `["reviewer"]`' in ln
        )
        for cited in _files_the_fast_path_must_not_open():
            assert cited not in bullet, (
                f"the single-pass bullet cites {cited} — that read is the payload "
                f"the split removed, and goals-1-3.md already carries it"
            )

    def test_fast_path_steps_never_send_the_reviewer_to_a_final_only_file(self):
        """Steps 1-7 run in EVERY mode, so an unqualified citation there is a
        read a chunk-mode reviewer will make.

        Judged per *clause*, not per line: a qualifier anywhere on a long line
        used to excuse a citation elsewhere on it.

        **No line-level exemptions.** The coordinator bullet used to be skipped
        wholesale — legitimate in itself (that roster only exists in
        `final`/`cumulative`) but an escape hatch excusing anything later
        appended to that line, which is the same shape as the defect this test
        was written to catch. Its prose now qualifies its own citation
        (it now reads "On that `final`/`cumulative` roster, read `coordinator.md`"), so
        the skip was deleted rather than documented."""
        steps = self.content.split("## Getting Started", 1)[1]
        offenders = []
        for ln in steps.split("\n"):
            for clause in re.split(r"(?<=\.)\s|[;()]", ln):
                if not any(f in clause for f in _files_the_fast_path_must_not_open()):
                    continue
                # "no reviewer loads" qualifies too: after C-8 no review mode opens
                # review-cycle.md, so a clause saying so sends no one there.
                # "reviewer_model" qualifies `coordinator.md`: a fast-path fork
                # opens it only when the manifest sets one, and then reviews
                # nothing — it dispatches the reviewer and stops.
                if any(q in clause for q in ("final", "cumulative", "goals-1-3.md", "no reviewer loads", "reviewer_model")):
                    continue
                offenders.append(clause.strip()[:110])
        assert not offenders, f"fast-path steps cite a final-only file unqualified: {offenders}"

    def test_the_per_mode_scope_line_carries_the_severity_narrowing(self):
        """SKILL.md is the FIRST file the fork reads, and its per-mode scope
        line exists so that no mode has to open `review-cycle.md` for scope.
        The narrowing IS scope, so a summary omitting it is an incomplete
        description of the mode — and this is the only carrier of the rule with
        no other guard.

        Without this pin the next token trim of that already-long line removes
        the narrowing from the fork's first read with CI green, which is the
        plan's own Verification Strategy applied to itself: *prose changes to a
        fork-read protocol are pinned by test, because nothing else can observe
        them.*
        """
        line = next(
            (ln for ln in self.content.split("\n") if "Per-mode scope" in ln), None
        )
        assert line is not None, "SKILL.md no longer summarises per-mode scope"
        # The narrowing is stage-keyed now, not verify-specific: every inner
        # mode rates from the inner BLOCKING set and demotes the rest. The pin
        # used to match the fragment "BLOCKING only"; it asks the property.
        assert "inner BLOCKING set" in line and "observation" in line, (
            "SKILL.md's per-mode scope line no longer states that inner-stage "
            "modes rate new findings from the inner BLOCKING set only and demote "
            "the rest to observations — the fork reads this before its protocol, "
            "so the omission is read as 'this mode rates everything'"
        )
        narrowing = line[line.index("inner BLOCKING set") - 200 : line.index("inner BLOCKING set")]
        for mode in ("chunk", "final", "verify-resolutions"):
            assert f"`{mode}`" in narrowing, (
                f"the narrowing sentence no longer names `{mode}` as an inner-stage mode"
            )

    def test_review_cycle_table_records_the_routing(self):
        """`review-cycle.md` owns per-mode behavior, so the routing is recorded
        there too — a reader who checks the mode table must not learn a
        different answer from the one SKILL.md acts on."""
        cycle = read_file("skills/critic/review-cycle.md")
        row = next((ln for ln in cycle.split("\n") if "Protocol read" in ln), None)
        assert row is not None, "review-cycle.md's per-mode table has no protocol-read row"
        assert row.count("goals-1-3.md") == 2, "chunk and verify-resolutions both read goals-1-3.md"
        assert row.count("review-protocol.md") == 2, "final and cumulative both read review-protocol.md"


# =============================================================================
# review-cycle.md
# =============================================================================


class TestReviewCycle:
    def test_token_budget(self):
        # The ceiling is the number this test asserts, and nothing else restates
        # it — a second copy here would go stale at the next raise and ship as
        # fact. It exists because the absence of one was being SPENT:
        # `review-protocol.md`'s relocated "Extending This Skill" and the
        # verify-narrowing argument both landed here justified by "review-cycle
        # carries no ceiling", while the ceiling test one file over passed on a
        # token DROP. Relocation across an unguarded boundary is a bump wearing
        # a trim's clothing -- the P0 wall-clock norm is about the payload a
        # reviewer loads, and `SKILL.md` lists this file as part of it (
        # `test_payload_at_most_half_the_full_protocol` counts it too).
        #
        # The ceiling is deliberately loose relative to its siblings: this file
        # is ~2.6x review-protocol.md and a tight bound would force an immediate
        # diet that nothing has argued for. It exists to make the NEXT growth a
        # decision, not to relitigate the current size. Same standing rule as
        # every other budget comment here: THE NEXT ADDITION TRIMS OR RELOCATES,
        # IT DOES NOT BUMP.
        #
        # A ceiling binds ONE file, so nothing written here can be true of the
        # skill as a whole -- and "'relocate to the unbudgeted file' is no
        # longer an available move anywhere in this skill" is the sentence this
        # comment must never carry. That is a claim about a SET THAT GROWS: the
        # next payload file added falsifies it silently while it goes on reading
        # as settled fact to the maintainer deciding where to put prose, and a
        # third ceiling would only make it true until the sixth file.
        #
        # State the mechanism instead, which survives the set growing: every
        # accounted payload file has a reading in `LAST_MEASURED_TOKENS`, and
        # `test_recorded_token_count_matches_the_file` turns an undeclared
        # change red wherever it lands -- so a relocation out of this file has
        # to be declared at its destination. Whether that destination also
        # carries a CEILING is a separate per-file decision, stated at that
        # file's own assertion and nowhere else.
        #
        # 9471 -> 9532 (2026-08-05) -- the manifest key list gained `rendezvous`
        # and the consolidation contract gained the `dispatch_id` binding. Not
        # paid by a trim, and the reason is this file's own role: it is the
        # maintainer's companion and the one home for the manifest's key list,
        # so a key that exists and is not listed here has no home at all. The
        # additions are two clauses on lines that already existed. The last +2
        # is the cumulative review's R-13: the entry called `rendezvous` "the
        # one home for those filenames", which it is not -- `partial_path` and
        # `started_path` own the shape and every reader recomputes from them.
        # A key list that misdescribes what it records is worse than a long one.
        #
        # 9532 -> 9586 (2026-08-06) -- the "close coverage" block now answers the
        # question it raises: dispatch itself refuses a round the gate would not
        # require (exit 3), so a builder standing at that decision asks instead
        # of reasoning about judgeability. This is the decision point the
        # measured waste came from -- 62 of 492 reviews spent on free intervals
        # -- so the file that owns the close-coverage rule is where it belongs.
        # PAID FOR, not spent: the "do not retry in another mode" clause came
        # back out, because SKILL.md's exit-3 step already owns it and that is
        # the surface that reads the exit code. Net of both, +54.
        #
        # 9586 -> 9596 (2026-08-06) -- the cumulative's R-11: the exit-3 answer
        # had been hung on the gate's FAILING branch, the one branch where a
        # refusal cannot fire (an `uncovered` verdict entails the span is not
        # free) -- the same false implication this bundle withdrew a sibling
        # deliverable for. Moved to the post-fix `verify-resolutions` decision,
        # where free deltas genuinely occur, and the correction itself now rides
        # the existing "if it passes" sentence rather than adding one. +10.
        #
        # 9596 -> 9578 (2026-08-07) -- Backlog Reconciliation came off the frozen
        # markdown file and onto the backlog cache, and the restored walk is
        # SMALLER than the dormancy notice it replaced. What paid for it was a
        # RELOCATION, not a trim: the query mechanics the walk needs are the same
        # ones the PR reviewer and the janitor need, so stating them here would
        # have been the first of three copies -- and drift between exactly those
        # three copies is what `tests/test_cutover_prose_coherence.py` exists to
        # catch. They live in `skills/backlog/cache-reads.md` and this file routes
        # to it, keeping only what is specific to this walk: which queries it
        # asks, and the NOTE it emits when the store cannot answer. The addition
        # that did land is the per-check yield line the proportionality norm
        # requires of a re-added control. Net -18.
        #
        # +14 (2026-08-07): C-B1's trigger was WRONG, not merely terse -- it read
        # "a new item in the diff", and post-cutover a new item is an Issue that
        # never appears in a diff, so the check could not fire on the backend the
        # walk was restored for. `created-since` was already built and listed in
        # the walk's query set with nothing reaching it. Paid for by stating the
        # reason in one clause rather than the paragraph the first draft carried:
        # a correction to an instruction that cannot fire is not spending the
        # ceiling, but the explanation of it would have been.
        #
        # 9591 -> 9599 (2026-09-02) -- the budget gate's two rows. An ungraded
        # record-lint check reaches a reviewer with no verdict, and a check has
        # shipped in exactly that state, so a row is not optional. PAID FOR:
        # the standalone line-scoping sentence named "the suite-total tripwire"
        # and read as a property of the whole pass -- which the budget check,
        # reading file sizes on a diff that changed no record, contradicts. It
        # folded into the two rows that own the scope, where a reader meets it
        # beside the check instead of as a claim two of six rows deny. Net +8.
        #
        # 9590 -> 9591 (2026-09-02) -- the same relational `unchecked` rule, plus
        # the `learnings-area-dead` row. PAID FOR three ways, all of them things
        # this change made wrong or spare: the record set's "(markdown; the
        # archive excluded)" gloss had been wrong since YAML under `.prawduct/`
        # joined the set and is wrong a second way now that two rows read
        # neither; the `no-subject` bullet's "there is no deliverable set to
        # grade" restates "deliberately plan-less" one clause earlier; and the
        # retired-checks example named two checks that no longer exist, which is
        # history a reviewer never acts on -- the rule it illustrated stays, and
        # `record_lint.py` carries the instance where a re-adding author reads.
        # Net +5.
        content = read_file("skills/critic/review-cycle.md")
        tokens = estimate_tokens(content)
        #
        # RAISED 9600 -> 9789 (2026-08-25, review-loop-termination Chunk 02).
        # The one raise the standing rule allows: a control that removes more
        # review work than it costs. Judgeability now governs review SCOPE —
        # `files_reviewed` narrows to the findings-eligible subject set and what
        # it sheds is handed over as `files_oracle`, read and not rated — which
        # takes 36% of ALL findings out of per-round review, measured across
        # 3,826 findings in 728 review facts. The reviewer payload grows ~2%
        # to buy that, and the trade is checkable in both directions from the
        # store. Funded first where it could be: the two-bar severity rule RELOCATED
        # within this file into the new Records Pass (where it is now a pass, not a
        # severity floor); `## Directional Change Review` CUT — three bullets
        # restating Goals 1, 4 and 5 under a trigger condition that is just
        # `cumulative`, referenced by nothing; and the ledger section's second,
        # verbatim statement of where `scope` comes from.
        #
        # RAISED AGAIN 9789 -> 9980 (2026-08-25, Chunk 02's own cumulative
        # review, R-9/R-15). The first raise priced the narrowing and UNDERPRICED
        # it: the subject rule shipped as an absolute while the protocol still
        # mandated findings about oracle files, and this review proved it by
        # producing one — its single `record_lint` finding sits on an oracle
        # path. Closing that by construction costs the carve-out naming the three
        # passes that own oracle findings, plus the third Records-Pass bar that
        # keeps record-only BLOCKING reachable (54 of 236, 23%) instead of
        # trading it away silently. Corrections to a rule this file introduced
        # two commits ago, not new scope — but they are a real cost the first
        # estimate missed, and recording that is the point of this dict.
        # RAISED 9980 -> 10065 (2026-09-09, Chunk 03). The Records Pass taught
        # eligibility as "is it judgeable", which is the defect Chunk 03 closes:
        # judgeability prices a round, eligibility decides what a finding may be
        # ABOUT, and deriving the second by negating the first left a review
        # subagent's own prompt unrateable and, for a markdown-deliverable
        # product, its whole output. Correcting a rule this file states is not
        # optional — leaving it would have the skill teaching the negation the
        # code no longer implements. Paid down first by keeping only the RULE
        # here and pointing at `coverage_algebra.is_review_subject` for the
        # case, per one-home: the first draft restated both worked examples and
        # cost 116; this costs 78.
        # RAISED 10065 -> 10435 (2026-09-09, Chunk 04). Two mechanisms and one
        # correction, and the correction is why the raise is not optional: this
        # file asserted that review yield decays by round 3, and the store it is
        # written against says it rises (13.5 -> 15.4 -> 15.5 -> 18.4 per full
        # round, 99% of findings new). Shipping a round budget while that
        # paragraph stood would leave two stopping rules, and the false one is
        # the one an agent can check — which is how a protocol file teaches
        # itself to be distrusted. The mechanisms are the budget (exit 4,
        # auto-accept, BLOCKING untouchable) and `--fixed`, a third disposition
        # verb closing the hole where a free fix had no recordable answer. Paid
        # down first: the replaced paragraph funds about half of the correction,
        # the budget prose points at `project-state.yaml` for its knob instead
        # of restating it, and SKILL.md's row routes rather than duplicates.
        # Ceiling 9600 -> 9571 on 2026-09-02 (learnings-v2-delete Chunk 01),
        # ratcheted by the 29 tokens the retired entry-shape row freed. Same
        # rule as the reading above: slack a deletion opens is not headroom.
        # 9571 -> 9597 on 2026-09-02 (learnings-v2-delete Chunk 04): the Learnings
        # Cross-Check gained the citation sentence `learning.fired` reads (+26),
        # funded by Chunk 01's row cut (-29) — the wave nets -3 against the 9600
        # this ceiling was before the wave, so it lands at 9600-3, ratcheted.
        # RATCHETED 9597 -> 9592 (2026-09-03, learnings-v2-docs Chunk 02): the
        # rule-unit sentence stated from the writer cost less than the stale
        # narrative-body clause it replaced.
        # RATCHETED 9592 -> 9591 (2026-09-03) with the reading.
        # MERGE 2026-09-15 (#759 develop sync): ceiling is one over the merged
        # reading — both lineages above are history and stand as written.
        # RAISED 10453 -> 10865 (2026-09-17, review-stages Chunk 02): the Stage
        # row, the stage-keyed severity subsection and the manifest keys — see
        # LAST_MEASURED_TOKENS.
        # HELD at 10865 (2026-09-17, review-stages Chunk 03): the canonical
        # default-when-unsure statement, paid in place — see LAST_MEASURED_TOKENS.
        # RAISED 10865 -> 11091 (2026-09-17, review-stages Chunk 04): the
        # short-plan deferral on the three surfaces that say when a review is
        # owed — see LAST_MEASURED_TOKENS. A control that removes whole rounds.
        # RAISED 11091 -> 11106 (2026-09-17, review-stages integration, R-5): the
        # Small row now states what inference answers (`chunk`; `final` by
        # declaration). Declared, not paid — reading + 1.
        # RATCHETED 11236 -> 11233 (review-interval-extension, 2026-09-22) with the reading.
        # RAISED 11233 -> 11318 (review-friction, 2026-09-25) — see LAST_MEASURED_TOKENS. Declared.
        # RAISED a further +48 -> 11366 (learnings-one-line, 2026-09-24) — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 11366 -> 11368 (review-friction, 2026-09-26) — see LAST_MEASURED_TOKENS.
        # RAISED 7461 -> 7538 (#992, 2026-10-10) — see LAST_MEASURED_TOKENS. Declared.
        # RATCHETED 7538 -> 7518 (empty-verify-rounds, 2026-10-13) with the reading.
        # RATCHETED 7518 -> 7508 (agents-md-anchor, 2026-10-14) with the reading.
        # RATCHETED 7712 -> 7702 (#1050 work-unit binding, 2026-10-25) with the reading.
        # RATCHETED 7702 -> 7699 (chunk-status, 2026-10-25) with the reading.
        # RAISED 7699 -> 7767 (evidence-transport, 2026-10-25) — see LAST_MEASURED_TOKENS. Declared.
        # LOWERED 7767 -> 7746 (critic-trim, 2026-11-10) with the reading.
        # RAISED 7746 -> 7776 (reviewer-model-cap, 2026-11-11): the `reviewer_model` manifest key —
        # see LAST_MEASURED_TOKENS. Declared.
        # LOWERED 7776 -> 7756 (pr-reviewer-fold, 2026-11-11) with the reading.
        # RAISED 7756 -> 7998 (bounded-cumulative, 2026-11-11), DECLARED — see LAST_MEASURED_TOKENS.
        # RAISED 7998 -> 8048 (bounded-cumulative review round), DECLARED — see LAST_MEASURED_TOKENS.
        # RAISED 7756 -> 7827 (review-round-cost, #900, 2026-11-11) — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 7827 -> 7862 (review-round-cost Critic round, R-1/R-2/R-10) — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 8048 -> 8153 (merge with develop, 2026-11-12): both branches' declared raises summed — see LAST_MEASURED_TOKENS.
        # RAISED 8153 -> 8158 (review-round-cost merge review, 2026-11-12) — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 8158 -> 8187 (native-review-paired Chunk 01, 2026-11-12) — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 8187 -> 8256 (verify-resolutions-lineage, #1150/#1116/#724, 2026-11-15) — see LAST_MEASURED_TOKENS. Declared.
        # LOWERED 8256 -> 8253 (branch-review-one-owner, #1179, 2026-11-15) — see LAST_MEASURED_TOKENS.
        # LOWERED 8253 -> 8252 (coherence-pass Chunk 03, 2026-11-16) — see LAST_MEASURED_TOKENS.
        # LOWERED 8252 -> 8250 (backlog-roi Chunk 03, #662, 2026-11-18) — see LAST_MEASURED_TOKENS.
        # LOWERED 8250 -> 8240 (backlog-roi integration, #334, 2026-11-18) — see LAST_MEASURED_TOKENS.
        # LOWERED 8240 -> 8230 (backlog-roi-wave2, #606, 2026-11-18) — see LAST_MEASURED_TOKENS.
        # LOWERED 8230 -> 8223 (round-budget-cadence, 2026-11-23) — see LAST_MEASURED_TOKENS.
        # RAISED 8223 -> 8266 (verify-links-review-id, #1220, 2026-11-23) — see LAST_MEASURED_TOKENS.
        # LOWERED 8266 -> 8261 (static-content, #1239, 2026-11-24) — see LAST_MEASURED_TOKENS.
        # LOWERED 8261 -> 8258 (live-review-writes, 2026-11-24) — see LAST_MEASURED_TOKENS.
        # LOWERED 8258 -> 8241 (parallelize-cheap-work, 2026-12-03) — see LAST_MEASURED_TOKENS.
        # LOWERED 8241 -> 8239 (principles-roster, 2026-12-03) — see LAST_MEASURED_TOKENS.
        # LOWERED 8239 -> 8196 (cumulative-critic-gaps, #1305, 2026-12-08) — see LAST_MEASURED_TOKENS.
        # RAISED 8196 -> 8365 (review-gates-repeat-rounds Chunk 02, #1355) — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 8365 -> 8490 (review-gates-repeat-rounds Chunk 03, #1355) — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 8490 -> 8497 (review-gates-repeat-rounds Chunk 05, #1355) — see LAST_MEASURED_TOKENS. Declared.
        # LOWERED 8497 -> 8492 (review-gates-native-rating Chunk 04): the trim landed under it.
        assert tokens < 8500, f"review-cycle.md is ~{tokens} tokens, should be <8500"

    def test_cross_checks_token_budget(self):
        # cross-checks.md is the reviewer-facing half review-cycle.md used to
        # carry (C-8). Every `final`/`cumulative` reviewer loads it, three times
        # on a coordinator roster, so growth here is paid per reviewer. The next
        # addition trims or relocates; it does not bump.
        tokens = estimate_tokens(read_file("skills/critic/cross-checks.md"))
        # RATCHETED 3405 -> 3391 (retired-claim-survives, 2026-10-22) with the reading.
        # RATCHETED 3391 -> 3387 (chunk-status, 2026-10-25) with the reading.
        # LOWERED 3387 -> 1735 (critic-trim, 2026-11-10) with the reading.
        # LOWERED 1735 -> 1730 (critic-trim review round) with the reading.
        # LOWERED 1730 -> 1709 (pr-reviewer-fold, 2026-11-11) with the reading.
        assert tokens < 926, f"cross-checks.md is ~{tokens} tokens, should be <926"

    def test_coordinator_token_budget(self):
        # coordinator.md is read only by the fork on a coordinator roster (C-20).
        # It exists so that text leaves every dispatched reviewer's payload
        # without landing in SKILL.md, which the cheap `chunk`/`verify` route loads.
        tokens = estimate_tokens(read_file("skills/critic/coordinator.md"))
        # LOWERED 595 -> 578 (critic-trim, 2026-11-10) with the reading.
        # RAISED 578 -> 583 (critic-trim review round), DECLARED — see LAST_MEASURED_TOKENS.
        # RAISED 583 -> 613 (reviewer-model-cap, 2026-11-11): step 2 passes the manifest's
        # `reviewer_model` — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 613 -> 664 (reviewer-model-cap, 2026-11-11): the single-pass `reviewer` dispatch —
        # see LAST_MEASURED_TOKENS. Declared.
        # RAISED 664 -> 671 (bounded-cumulative review round), DECLARED — see LAST_MEASURED_TOKENS.
        # RAISED 664 -> 700 (review-round-cost Chunk 01, #961): the failed-partial remedy sentence —
        # see LAST_MEASURED_TOKENS. Declared.
        # LOWERED 700 -> 664 (review-round-cost Critic round, R-8) with the reading.
        # RAISED 671 -> 700 (fork-project-dir, #1253): reviewers carry `--project-dir`, and the
        # coordinator consolidates a review in another tree itself — see LAST_MEASURED_TOKENS. Declared.
        # RAISED 700 -> 718 (fork-project-dir Critic round, R-3) — see LAST_MEASURED_TOKENS. Declared.
        assert tokens < 696, f"coordinator.md is ~{tokens} tokens, should be <696"

    def test_framework_checks_token_budget(self):
        # Ceiling 1150. This file is `final`/`cumulative` payload: SKILL.md's
        # header bullets route those reviewers here for the four
        # Framework-Specific Check definitions, and `review-protocol.md` names
        # the file rather than restating them. A relocation is only honest while
        # its destination is bounded, and this ceiling is what bounds this one.
        # It says nothing about any other file -- which payload files carry a
        # ceiling is stated at each one's own assertion, because no comment here
        # can speak for a set that grows.
        #
        # Small file, so the ceiling is proportionally looser than its siblings'
        # few-token headroom: the point is that the NEXT addition is a decision,
        # not to force a diet on 87 lines nothing has argued are too many. Same
        # standing rule: THE NEXT ADDITION TRIMS OR RELOCATES, IT DOES NOT BUMP.
        content = read_file("skills/critic/framework-checks.md")
        tokens = estimate_tokens(content)
        assert tokens < 1109, f"framework-checks.md is ~{tokens} tokens, should be <1109"

    def test_structure(self):
        content = read_file("skills/critic/review-cycle.md")
        for level in ["Trivial", "Small", "Medium", "Large"]:
            assert level in content
        assert "goal-based" in content.lower() or "Goal" in content
        assert ".critic-findings.json" in content

    def test_the_per_mode_table_records_the_severity_narrowing(self):
        """`review-cycle.md` owns per-mode behavior, so the table is where a
        maintainer looks up what a mode rates.

        The reviewer never reads this file (`goals-1-3.md` forbids it), so
        nothing here reaches the actor — which is exactly why it must not
        contradict what does. This pins the row that says `verify-resolutions`
        rates BLOCKING only against the same claim in the reviewer's protocol.
        """
        content = read_file("skills/critic/review-cycle.md")
        row = next(
            (ln for ln in content.split("\n") if "New findings rated" in ln), None
        )
        assert row is not None, (
            "the per-mode table no longer says what each mode rates — a "
            "maintainer reading it learns nothing about the narrowing"
        )
        assert "BLOCKING only" in row, (
            "the table's verify-resolutions cell no longer records the "
            "narrowing the reviewer is actually instructed to apply"
        )
        # Renegotiated 2026-09-17 (review-stages Chunk 02): rigor is
        # stage-keyed, so ONE mode — the boundary, `cumulative` — rates every
        # severity and the three inner-stage modes rate the inner BLOCKING set.
        # It used to be three-and-one the other way. A row that said "Every
        # severity" everywhere, or nowhere, would pass a presence check and
        # describe a framework nobody built.
        # Renegotiated again: `note` is not a finding severity at any stage, so
        # the boundary cell names the two it rates instead of "Every severity".
        assert row.count("BLOCKING and WARNING; anything lesser is an OBSERVATION") == 1, (
            "the table no longer distinguishes the boundary mode from the "
            "three inner-stage modes"
        )
        cells = [c.strip() for c in row.strip().strip("|").split("|")]
        assert len(cells) == 5, row
        assert "inner BLOCKING set" in cells[1], "the chunk cell does not name the inner set"
        assert "chunk" in cells[2], "the final cell does not follow chunk's"
        assert cells[3] == "BLOCKING and WARNING; anything lesser is an OBSERVATION", (
            "the cumulative cell is not the boundary"
        )

    def test_the_stopping_rule_carries_its_measured_figure(self):
        """The paragraph this replaces said review yield DECAYS by round 3. The
        store it is written against says it rises, and shipping a round budget
        beside a contradictory stopping rule leaves an agent two rules — one of
        which it can check, and therefore learn to distrust.

        Asserting the parts of the argument, not its wording: that the claim is
        the rising one, that it carries the measurement rather than asserting a
        direction, and that the budget it hands off to names its own bounds.
        """
        content = read_file("skills/critic/review-cycle.md")
        assert "no natural fixed point" in content, (
            "the stopping rule no longer states WHY a declared budget is needed "
            "— without it the budget reads as an arbitrary cap"
        )
        assert "18.4" in content and "13.5" in content, (
            "the yield correction lost its measurement, which is the only thing "
            "that makes it checkable against the store"
        )
        assert "review_round_budget" in content
        for bound in ("verify-resolutions", "BLOCKING"):
            assert bound in content.split("round budget is the backstop", 1)[1][:900], (
                f"the budget paragraph never states the {bound} bound — those "
                "two are what keep it from being able to open a gate"
            )

    def test_the_supply_side_section_states_the_cost(self):
        """A rule that removes review output has to name what it gives up, or
        the next maintainer re-derives the tradeoff from scratch and reverses it
        on the strength of the risk alone.

        Asserting the parts of the argument, not its wording: the rule, the
        carve-out that keeps it safe, and the admission of what the narrowing
        gives up.

        **The cost this checks for has changed once, and the change is the
        point.** It used to be that a demoted observation left no trace at all —
        unanswerable, invisible to a later reader of the store. Observations now
        ride the review fact, so that cost is paid off and asserting it would
        pin a falsehood. What is NOT paid off is the narrowing itself: the fix
        delta's own content is rated at BLOCKING only, so a genuine
        warning-level defect introduced by a fix is recorded as something that
        gates nothing.
        """
        content = read_file("skills/critic/review-cycle.md")
        heading = "### A re-review does not manufacture work"
        assert heading in content, (
            "review-cycle.md no longer carries the supply-side section the "
            "per-mode table points at"
        )
        # Split on the HEADING, not the phrase — the per-mode table cites the
        # section by name, so a phrase split lands in the table and every
        # assertion below then reads the wrong text.
        section = content.split(heading, 1)[1].split("\n### ", 1)[0]
        assert "OBSERVATION" in section, "the section never names where a demoted finding goes"
        assert "fix-by-fudging" in section, (
            "the section states the narrowing without its carve-out — the "
            "classes that stay BLOCKING are what make it safe"
        )
        assert "BLOCKING only" in section and "own content was not" in section, (
            "the section sells the benefit without stating the cost: the fix "
            "delta's own content is rated at BLOCKING only, so a real "
            "warning-level defect in the fix is recorded as something that "
            "gates nothing"
        )

    def test_the_verify_step_no_longer_rates_a_workaround_warning(self):
        """Per-Chunk Cycle step 3 used to rate "a workaround instead of root
        cause" **WARNING** — inside the one mode that now records no warnings.

        Two things were wrong with it and only one is the contradiction. A
        WARNING gates nothing, so it was also the wrong instrument: when a fix
        works around a root cause the finding named, the honest verdict is that
        the finding is *unresolved*, which is expressed by withholding the
        resolution and fails closed.
        """
        content = read_file("skills/critic/review-cycle.md")
        step = next(
            ln for ln in content.split("\n") if ln.startswith("3. **If BLOCKING")
        )
        assert "workaround instead of root cause (**WARNING**)" not in step, (
            "step 3 rates a fix-by-fudging class WARNING inside "
            "verify-resolutions, which records no warnings — the reviewer is "
            "told two different things by two files it may read in either order"
        )
        assert "resolutions" in step, (
            "step 3 no longer routes fix-by-fudging to the mechanism that "
            "actually holds the gate shut — withholding the resolution"
        )


# =============================================================================
# Cross-cutting concerns
# =============================================================================


class TestCrossCuttingConcerns:
    def test_content(self):
        content = read_file(".prawduct/cross-cutting-concerns.md")
        assert "Boundary coherence" in content
        assert "Subagent governance" in content
        assert "Goal" in content
        assert "Nothing Is Broken" in content or "Nothing Is Missing" in content
        assert "boundary-patterns.md" in content
        assert "subagent-briefing.md" in content
        assert "compliance canary" in content.lower() or "canary" in content.lower()


# =============================================================================
# Cross-file consistency
# =============================================================================


class TestMethodologyConsistency:
    """Verify methodology files reference each other correctly."""

    @pytest.fixture(autouse=True)
    def load(self):
        self.building = read_file("methodology/building.md")
        self.reflection = read_file("methodology/reflection.md")
        self.critic = read_file("skills/critic/review-protocol.md")

    def test_cross_references(self):
        """Key cross-references between methodology files."""
        # building.md points readers to the Critic protocol — now the plugin's
        # bundled skills/critic/review-protocol.md (was .prawduct/critic-review.md
        # under file-sync; repointed in the v2.0.0 Chunk-14 docs sweep).
        assert "review-protocol.md" in self.building
        assert ".subagent-briefing.md" in self.building
        assert "project-preferences.md" in self.critic
        # Renegotiated 2026-09-03: the detail file no longer exists; the guide
        # cross-references the rules directory the harness loads.
        assert ".claude/rules/learnings/" in self.reflection

    def test_no_old_check_names(self):
        """v5 uses goal names, not check names."""
        for content in [self.building, self.critic]:
            assert "### Check 1:" not in content
            assert "### Check 2:" not in content
            assert "### Check 3:" not in content


# =============================================================================
# Property-based testing across methodology
# =============================================================================


class TestMethodologyPBT:
    """Verify PBT guidance flows through discovery, building, and cross-cutting concerns."""

    def test_discovery_mentions_domain_driven_testing_strategies(self):
        """Discovery methodology mentions testing strategies tied to domains."""
        discovery = read_file("methodology/discovery.md")
        assert "property-based" in discovery.lower()
        assert "test-specifications" in discovery.lower()

    def test_building_has_test_strategies_principle(self):
        """Building methodology has 'test strategies match the domain' principle."""
        building = read_file("methodology/building.md")
        assert "Test strategies match the domain" in building

    def test_building_pbt_in_test_discipline(self):
        """PBT is mentioned in Test Discipline section."""
        building = read_file("methodology/building.md")
        td_start = building.index("## Test Discipline")
        critic_start = building.index("## The Critic")
        td_section = building[td_start:critic_start]
        assert "property-based" in td_section.lower()

    def test_cross_cutting_concerns_updated(self):
        """Cross-cutting concerns registry reflects PBT pipeline coverage."""
        ccc = read_file(".prawduct/cross-cutting-concerns.md")
        lower = ccc.lower()
        assert "pbt" in lower or "property-based" in lower
        assert "testing strategies" in lower


# =============================================================================
# docs/principles.md — the principles (canonical source)
# =============================================================================


class TestPrinciplesDoc:
    """Every principle is present, named, and keeps its number in the canonical source.

    Before M4 this contract was held by `test_v5_templates.py::TestProductClaudePrinciples`
    against the file-sync `product-claude.md` template *copy*. Chunk 4 deleted that
    template (and its test) as file-sync residue; this re-anchors the contract to the
    real source of truth — `docs/principles.md` — so an accidental drop or rename of a
    principle fails loud (M4 cumulative-Critic NOTE 1).

    Numbers are permanent addresses: learnings, specs and code cite `(#15)` and
    `Principle 6`, so the roster is grouped by genus rather than numeric order, a
    retired principle keeps its number under § Retired Numbers with a pointer to the
    principle that absorbed it, and no number is reused. Roster history: 24 added
    2026-07-17 (MET-4V8Q); 25 and 26 added 2026-08-13 (owner decision 2026-08-12);
    12, 19 and 20 retired by owner decision 2026-08-19 (brookstalley/prawduct#686);
    27 added by owner ruling 2026-12-03 ("parallelize cheap-to-redo work"); 3 and 17
    retired into 13 and 18 by owner ruling 2026-12-03 (brookstalley/prawduct#1306).
    """

    PRINCIPLES = [
        (1, "Tests Are Contracts"),
        (2, "Complete Delivery"),
        (4, "Reasoned Decisions"),
        (5, "Honest Confidence"),
        (6, "Requirements Precede Code"),
        (7, "Bring Expertise"),
        (8, "Accessibility From the Start"),
        (9, "Visible Costs"),
        (10, "Clean Deployment"),
        (11, "Proportional Effort"),
        (13, "Coherent Artifacts"),
        (14, "Independent Review"),
        (15, "Validate Before Propagating"),
        (16, "Root Cause Discipline"),
        (18, "Close the Learning Loop"),
        (21, "Structural Awareness"),
        (22, "Governance Is Structural"),
        (23, "Challenge Gently, Defer Gracefully"),
        (24, "Retrieval Over Generation"),
        (25, "Third Rework Is a Deletion Signal"),
        (26, "Graceful Cession"),
        (27, "Parallelize When Rework Is Cheap"),
    ]

    #: number -> (former name, where it went). `None` is the preamble's amendment clause.
    RETIRED = {
        12: ("Scope Discipline", 2),
        19: ("Evolving Principles", None),
        20: ("Infer, Confirm, Proceed", 7),
        3: ("Living Documentation", 13),
        17: ("Automatic Reflection", 18),
    }

    #: The three genera, each a `## ` section holding exactly these numbers.
    GENERA = {
        "Craft": {1, 2, 4, 5, 13, 15, 16, 24},
        "Governance and Stance": {6, 7, 11, 14, 18, 22, 23, 25, 26, 27},
        "Coverage": {8, 9, 10, 21},
    }

    @staticmethod
    def _headings(text: str) -> list[tuple[int, str]]:
        return [(int(n), rest) for n, rest in re.findall(r"^### (\d+)\. (.+)$", text, re.MULTILINE)]

    @staticmethod
    def _section(text: str, heading: str) -> str:
        start = text.index(heading)
        nxt = re.search(r"^#{2,3} ", text[start + len(heading):], re.MULTILINE)
        return text[start: start + len(heading) + nxt.start()] if nxt else text[start:]

    @pytest.mark.parametrize("num,name", PRINCIPLES, ids=[f"{n}-{name}" for n, name in PRINCIPLES])
    def test_principle_present_and_numbered(self, num: int, name: str):
        principles = read_file("docs/principles.md")
        assert f"### {num}. {name}\n" in principles, (
            f"docs/principles.md is missing the `### {num}. {name}` heading — "
            "the principles are the framework's foundation; a drop or rename must fail loud."
        )

    def test_every_number_appears_once_and_none_is_reused(self):
        """A principle is added, retired or renumbered only by updating this contract,
        and a retired number is never handed to a new principle."""
        headings = self._headings(read_file("docs/principles.md"))
        numbers = [n for n, _ in headings]
        assert sorted(numbers) == list(range(1, 28)), (
            f"expected each principle number 1..27 exactly once, found {sorted(numbers)}"
        )
        live = {n for n, rest in headings if not rest.startswith("Retired: ")}
        assert live == {n for n, _ in self.PRINCIPLES}, (
            f"live principles {sorted(live)} do not match the roster; a retired number "
            f"must stay retired: {sorted(self.RETIRED)}"
        )

    @pytest.mark.parametrize("num", sorted(RETIRED), ids=lambda n: f"retired-{n}")
    def test_retired_number_points_at_its_absorber(self, num: int):
        principles = read_file("docs/principles.md")
        name, absorber = self.RETIRED[num]
        heading = f"### {num}. Retired: {name}"
        assert heading in principles, f"retired #{num} lost its slot — `{heading}` is missing"
        body = self._section(principles, heading)
        if absorber is None:
            assert "amendment clause" in body, f"retired #{num} must point at the amendment clause"
            assert "**The constitution can be amended.**" in principles.split("\n## ")[0], (
                "the preamble must carry the amendment clause that absorbed #19"
            )
        else:
            absorber_name = dict(self.PRINCIPLES)[absorber]
            assert f"#{absorber} {absorber_name}" in body, (
                f"retired #{num} must point at #{absorber} {absorber_name}"
            )

    def test_absorbed_text_lives_in_its_absorber(self):
        """Retiring a number must not drop its content: each absorber carries the
        retired principle's operative sentence."""
        principles = read_file("docs/principles.md")
        assert "Do what was asked." in self._section(principles, "### 2. Complete Delivery\n")
        assert "Lead with your reading, not a questionnaire" in self._section(
            principles, "### 7. Bring Expertise\n"
        )
        coherent = self._section(principles, "### 13. Coherent Artifacts\n")
        assert "Documentation that describes the system says what it does now" in coherent
        assert "update the docs in the same change" in coherent
        assert "Generated documentation is preferred" in coherent
        # The owner's 2026-12-03 ruling: future state is allowed, labelled, never banned.
        assert "current state and target state never share a voice" in coherent
        assert "reflect at once, while the context is fresh" in self._section(
            principles, "### 18. Close the Learning Loop\n"
        )

    @pytest.mark.parametrize("genus", sorted(GENERA))
    def test_roster_is_grouped_by_genus(self, genus: str):
        principles = read_file("docs/principles.md")
        start = principles.index(f"\n## {genus}\n")
        end = principles.index("\n## ", start + 1)
        found = {n for n, _ in self._headings(principles[start:end])}
        assert found == self.GENERA[genus], f"§ {genus} holds {sorted(found)}"

    def test_governance_is_structural_frames_gates_as_backstops(self):
        principles = read_file("docs/principles.md")
        body = self._section(principles, "### 22. Governance Is Structural\n")
        assert "**Gates are backstops.**" in body
        assert "pass every gate the first time" in body

    def test_session_digest_roster_matches_the_genera(self):
        """The digest's grouped roster is the always-injected copy; it names every
        live principle once, under its genus, and no retired one."""
        digest = read_file("methodology/session-digest.md")
        roster = digest[digest.index("## Principles\n"): digest.index("## How the agent shows up")]
        flat = " ".join(roster.split())
        labels = {"Craft": "**Craft** —", "Governance and Stance": "**Governance and stance** —",
                  "Coverage": "**Coverage** —"}
        names = dict(self.PRINCIPLES)
        segments = {}
        for genus, label in labels.items():
            assert flat.count(label) == 1, f"digest roster must carry the {genus} group once"
            segments[genus] = flat.split(label, 1)[1].split("- **", 1)[0]
        for genus, seg in segments.items():
            for n, name in names.items():
                where = n in self.GENERA[genus]
                assert (name in seg) is where, (
                    f"digest lists {name} under {genus}" if not where
                    else f"digest lacks {name} under {genus}"
                )
        for name, _ in self.RETIRED.values():
            assert name not in flat, f"digest still lists retired principle {name}"


class TestRigorIsStageKeyed:
    """Principle 11 names the two review stages, and no plugin surface still
    tells a reader that more review is the safe failure direction.

    The norm is `nonfunctional-requirements.md` § Direction, *Review rigor is
    stage-keyed* (owner decision 2026-09-17): the inner loop proves the change,
    the boundary proves the bundle, and the failure direction is symmetric.
    Three sentence families in `plugin/` said the opposite — that unsure
    defaults to the fullest review and redundant review is the cheap error.
    The norm records their retirement; the sweep that performs it lands under
    the same scope (`review-stages`), so the grep is held red here until then.
    """

    TWO_STAGES = "Rigor also has two stages: the inner loop proves the change, the boundary proves the bundle."

    def test_principle_11_names_the_two_stages(self):
        principles = read_file("docs/principles.md")
        start = principles.index("### 11. Proportional Effort")
        end = principles.index("\n### ", start)
        assert self.TWO_STAGES in principles[start:end], (
            "Principle 11 must carry the two-stage sentence — it is the principle "
            "the stage-keyed rigor norm amends, and the norm's `Ratified:` line "
            "records the owner's yes to this exact wording"
        )

    # The property, not a spelling: every phrasing under `plugin/` that names
    # thoroughness / the fuller review as the SAFE direction to fail toward.
    # `CHANGELOG.md` is excluded on purpose — the v3.2.2 section quotes the
    # "never reviewed less than before" promise as released history, and a
    # released section is not a surface a reader is instructed by.
    THOROUGHNESS_IS_SAFE = re.compile(
        r"fails?[- ]safe to thoroughness"
        r"|under-declaring[^.\n]{0,40}is safe"
        r"|never reviewed \*?less\*? than before",
        re.IGNORECASE,
    )

    def _scan(self) -> tuple[set[str], list[str]]:
        """``(files scanned, sites hit)`` — the scanned set is returned so a
        caller can assert the walk reached the surfaces it is about; a walker
        that visits nothing returns no sites and would read as a clean sweep."""
        scanned: set[str] = set()
        hits = []
        for path in sorted(ROOT.rglob("*")):
            if not path.is_file() or path.name == "CHANGELOG.md":
                continue
            if path.suffix not in {".md", ".py", ".yaml", ".yml", ".json", ""}:
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            rel = str(path.relative_to(ROOT))
            scanned.add(rel)
            for n, line in enumerate(text.splitlines(), 1):
                if self.THOROUGHNESS_IS_SAFE.search(line):
                    hits.append(f"{rel}:{n}")
        return scanned, hits

    def test_the_walk_reaches_every_surface_the_norm_names(self):
        """The norm's Retires line enumerates the carriers by file; the sweep
        is only a sweep if the walk visits each of them. Asserted outside the
        xfail below, where a walker that visited nothing would pass as red."""
        scanned, _ = self._scan()
        for rel in (
            "methodology/planning.md",
            "methodology/discovery.md",
            "skills/critic/review-cycle.md",
            "skills/critic/SKILL.md",
            "lib/critic_mode.py",
            "bin/prawduct-hook",
            "templates/project-state.yaml",
        ):
            assert rel in scanned, f"the retired-sentence walk never read {rel}"

    def test_the_grep_can_see_the_sentences_it_hunts(self):
        """A zero from this scan is only evidence once the scan has returned
        non-zero on text it should catch — the canonical fail-safe statement
        and the under-declaring sentence are the two the norm names."""
        assert self.THOROUGHNESS_IS_SAFE.search("Every layer fails safe to thoroughness.")
        assert self.THOROUGHNESS_IS_SAFE.search("defaults to `final` (fail-safe to thoroughness)")
        assert self.THOROUGHNESS_IS_SAFE.search("Under-declaring Type is safe (worst case: redundant Critic work)")
        assert self.THOROUGHNESS_IS_SAFE.search("is never reviewed *less* than before")
        assert not self.THOROUGHNESS_IS_SAFE.search("a control that never fires is removed")

    def test_no_plugin_surface_still_says_thoroughness_is_the_safe_direction(self):
        """Born `xfail(strict=True)` with the norm, flipped to a plain assertion
        by the sweep that performed the retirement — so a sentence that comes
        back, in any file under `plugin/`, is red on the day it lands."""
        _, sites = self._scan()
        assert sites == [], (
            "these surfaces still state that more review is the safe failure "
            "direction, which the stage-keyed rigor norm retired: " + ", ".join(sites)
        )


class TestInnerBlockingSetIsOneSentence:
    """The inner BLOCKING set is carried on purpose by four surfaces, and the
    module that reads all four is what keeps them one rule.

    The norm (`nonfunctional-requirements.md` § Direction, *Review rigor is
    stage-keyed*) states the set. `goals-1-3.md` must restate it in full — it
    is the inner-stage file and is forbidden to send its reader anywhere
    (`test_is_self_contained`); `review-protocol.md` restates it because an
    inner-stage `final` reviewer decides finding-or-observation per bullet and
    a pointer would cost it the 10k-token maintainer file; `review-cycle.md`
    is the rule's one home on the maintainer's side. A bar reworded in one
    carrier is two bars for one decision, and no single-file guard sees that.
    """

    SET = ("a test failure in the evidence; a test deleted or weakened; changed behavior with no "
           "test at all; a silently dropped requirement; exploitable security in changed code; a "
           "cross-component contract break; a norm departure without a recorded decision; an "
           "unlisted dependency")

    CARRIERS = (
        "skills/critic/goals-1-3.md",
        "skills/critic/review-protocol.md",
        "skills/critic/review-cycle.md",
    )

    @staticmethod
    def _flowed(rel: str) -> str:
        return " ".join(read_file(rel).split())

    def test_the_norm_states_the_set_this_pin_carries(self):
        """The source of truth first: if the norm's sentence moves, this class's
        constant is the stale copy, and the failure must say so."""
        norm = self._flowed(".prawduct/artifacts/nonfunctional-requirements.md")
        assert self.SET in norm, (
            "the stage-keyed rigor norm no longer states the inner BLOCKING set in "
            "the sentence this pin carries — update SET from the norm, then the "
            "three carriers below"
        )

    @pytest.mark.parametrize("rel", CARRIERS)
    def test_each_carrier_states_the_set_verbatim(self, rel):
        assert self.SET in self._flowed(rel), (
            f"{rel} no longer states the inner BLOCKING set in the norm's sentence "
            "— a reworded copy is a second bar for the same decision"
        )

    @pytest.mark.parametrize("rel", CARRIERS)
    def test_each_carrier_states_it_exactly_once(self, rel):
        assert self._flowed(rel).count(self.SET) == 1, (
            f"{rel} states the set more than once — one statement per surface"
        )

    def test_the_dispatch_directives_carry_the_same_sentence(self):
        """The fourth carrier is CODE: `INNER_BLOCKING_SET`, which a narrowed
        repeat cumulative's directive embeds, and the set the verify pass's
        directive embeds, which is the same one except for a finding's own fix with
        no test (owner ruling, 2026-12-24). That directive used to rate against "everything the
        protocol rates BLOCKING", a second bar its chunk's own review caught.
        Pinned here, beside the prose
        carriers, so a re-worded set in either kind of home fails the same
        module."""
        import sys
        sys.path.insert(0, str(ROOT))
        from lib import critic_consolidate as cc
        assert cc.INNER_BLOCKING_SET == self.SET
        # Class by class: a verify pass drops none, and excepts only the fix. An
        # untested change that answers no finding must still block there.
        inner, verify = self.SET.split("; "), cc.VERIFY_BLOCKING_SET.split("; ")
        assert len(inner) == len(verify)
        assert [(i, v) for i, v in zip(inner, verify) if i != v] == [(
            "changed behavior with no test at all",
            "changed behavior with no test at all, unless it is a prior finding's fix",
        )]
        directive = " ".join(cc.VERIFY_RATES_BLOCKING_ONLY_DIRECTIVE.split())
        assert directive.count(cc.VERIFY_BLOCKING_SET) == 1
        assert "An untested fix (a `missing-coverage:` line too) is an observation" in directive
        narrowed = " ".join(cc.narrowed_cumulative_directive(["a.py"], ["a.py"]).split())
        assert narrowed.count(self.SET) == 1
        for stale in ("no list to check", "never membership in any list", "whatever they are rated elsewhere"):
            assert stale not in directive, f"the directive still carries the pre-norm clause {stale!r}"

    @pytest.mark.parametrize("rel,sentence", [
        ("skills/critic/goals-1-3.md",
         "a prior finding's fix with no test (a `missing-coverage:` line too) leaves the set"),
        ("skills/critic/review-cycle.md", "in `verify-resolutions` so is a fix with no test"),
        ("skills/critic/SKILL.md", "`verify-resolutions` less a fix with no test"),
        (".prawduct/artifacts/nonfunctional-requirements.md",
         "a fix with no test is an observation naming the fix"),
    ])
    def test_each_carrier_says_what_a_verify_pass_leaves_out(self, rel, sentence):
        """A carrier stating only the whole set tells a verify reviewer to block on
        the class the directive tells it not to."""
        assert self._flowed(rel).count(sentence) == 1, rel

    @pytest.mark.parametrize("rel,sentence", [
        ("skills/critic/goals-1-3.md", "In `verify-resolutions` a prior finding's fix with no test"),
        ("skills/critic/review-cycle.md", "an untested change that fixes no prior finding still blocks"),
        (".prawduct/artifacts/nonfunctional-requirements.md",
         "An untested change that fixes no finding still blocks there"),
    ])
    def test_the_exception_stops_at_the_fix(self, rel, sentence):
        """The ruling exempts a fix. Read as the whole class, new behavior added
        after the last boundary review merges untested with nothing recorded."""
        assert self._flowed(rel).count(sentence) == 1, rel

    def test_an_untested_change_still_blocks_outside_a_verify_pass(self):
        """The ruling moved one class at one mode. Both rating tables keep it."""
        for rel in ("skills/critic/goals-1-3.md", "skills/critic/review-protocol.md"):
            assert "Changed/added behavior has test coverage → **BLOCKING** if untested." in self._flowed(rel), rel

    def test_the_set_precedes_the_first_goal_in_both_reviewer_files(self):
        """Ordering beats presence: a reviewer assigns a severity as it reads
        each goal, so a rule stated after the goals is read after the
        decisions it governs."""
        for rel in ("skills/critic/goals-1-3.md", "skills/critic/review-protocol.md"):
            text = self._flowed(rel)
            first_goal = text.index("1. Nothing Is Broken")
            assert text.index(self.SET) < first_goal, f"{rel} states the set below Goal 1"

    def test_the_per_mode_table_carries_a_stage_row(self):
        cycle = read_file("skills/critic/review-cycle.md")
        row = next((ln for ln in cycle.split("\n") if ln.startswith("| **Stage**")), None)
        assert row is not None, "review-cycle.md's per-mode table has no Stage row"
        cells = [c.strip() for c in row.strip().strip("|").split("|")]
        assert cells[1:] == ["`inner`", "`inner`", "`boundary`", "`inner`"], cells

    def test_the_stage_row_agrees_with_the_code(self):
        """The table describes what `critic-begin` writes; the code is the
        authority. Column order is the table's own header row."""
        import sys
        sys.path.insert(0, str(ROOT))
        from lib import critic_consolidate as cc
        cycle = read_file("skills/critic/review-cycle.md")
        header = next(ln for ln in cycle.split("\n") if ln.startswith("| Aspect |"))
        modes = [c.strip().strip("`") for c in header.strip().strip("|").split("|")][1:]
        row = next(ln for ln in cycle.split("\n") if ln.startswith("| **Stage**"))
        stages = [c.strip().strip("`") for c in row.strip().strip("|").split("|")][1:]
        assert dict(zip(modes, stages)) == cc.STAGE_OF_MODE

    def test_the_reviewer_agent_hands_the_stage_to_the_dispatched_reviewer(self):
        """The coordinator's reviewers read neither protocol file's Stage
        paragraph before their prompt; the agent definition is where they
        learn what the `Signals:` line means and where the severity rule lives."""
        agent = self._flowed("agents/critic-reviewer.md")
        assert "Stage: <inner|boundary>" in agent
        assert "`Stage` decides what is a finding" in agent
        assert '"observations"' in agent, (
            "the dispatched reviewer's partial schema has no observations arm — at "
            "inner stage it has nowhere to put what it demotes"
        )
        protocol = read_file("skills/critic/coordinator.md")
        assert "Signals: <SIGNALS>" in protocol and "`signals` verbatim" in protocol, (
            "the coordinator prompt template no longer substitutes the manifest's "
            "code-rendered signals line — a coordinator composes one again"
        )
        assert "Signals: [summary]" not in protocol


# =============================================================================
# Subject vs oracle — judgeability governs review SCOPE, not review READING
# =============================================================================


class TestSubjectAndOracleReachTheReviewer:
    """The narrowing is delivered to every surface a reviewer meets, and the
    ORACLE half is delivered with it.

    Blinding the reviewer and narrowing the reviewer produce the same reading —
    fewer findings, less reader load — so the success metric cannot tell them
    apart. These pin the half the metric is blind to: that each surface still
    hands the reviewer what the code is judged against.
    """

    SURFACES = [
        "skills/critic/goals-1-3.md",
        "skills/critic/review-protocol.md",
        "skills/critic/SKILL.md",
        "agents/critic-reviewer.md",
    ]

    @pytest.mark.parametrize("rel_path", SURFACES)
    def test_every_reviewer_surface_names_both_sets(self, rel_path):
        content = read_file(rel_path)
        assert "files_reviewed" in content, f"{rel_path} does not name the subject set"
        assert "files_oracle" in content, (
            f"{rel_path} narrows the subject set without delivering the oracle — "
            "a reviewer reading it would rate less AND read less"
        )

    #: The surfaces corrected when `test-status` stopped claiming tree coverage.
    #: Parametrized rather than asserted once, because the defect they were
    #: corrected for is a claim repeated across surfaces: pinning the one that
    #: happened to be noticed is what left the other two rewritable in silence.
    TEST_STATUS_CLAIM_SURFACES = [
        "skills/critic/SKILL.md",
        "skills/pr/SKILL.md",
        # `skills/pr/review-protocol.md` was the third, until it left with the
        # PR reviewer (#1129).
    ]

    @pytest.mark.parametrize("rel_path", TEST_STATUS_CLAIM_SURFACES)
    def test_no_surface_claims_exit_0_proves_tree_coverage(self, rel_path):
        """`test-status` exit 0 does not establish that the run met this tree.

        Its session-fresh disjunct answers *when* a run happened; these three
        surfaces each told their reader it answers *which tree*. Negative and
        positive together: the negative alone is satisfied by deleting the
        sentence, which would leave a reader unable to act on the exit code at
        all, so each surface must still say the exit code is what it reads.

        Goes red if any of the three is reworded back toward tree coverage.
        """
        content = read_file(rel_path)
        assert "covers the current tree" not in content, (
            f"{rel_path} again tells its reader that `test-status` exit 0 means "
            "the evidence covers the current tree. The session-fresh disjunct "
            "never establishes that — it is satisfied by a run from earlier in "
            "the session, on a tree it never met."
        )
        assert "test-status" in content, (
            f"{rel_path} no longer names `test-status` at all — the correction "
            "must narrow the claim, not remove the instruction that carries it."
        )

    @pytest.mark.parametrize("rel_path", TEST_STATUS_CLAIM_SURFACES)
    def test_every_corrected_surface_states_both_grounds(self, rel_path):
        """Each corrected surface says exit 0 rests on one of TWO grounds.

        Without this, a surface satisfies the negative above while leaving its
        reader with a bare exit code and no way to read the label the command
        prints — which is the state these corrections exist to end.
        """
        content = read_file(rel_path)
        assert "session-fresh" in content, (
            f"{rel_path} does not name the session-fresh ground, so its reader "
            "cannot tell which guarantee an exit 0 rests on."
        )
        assert "tree-valid" in content, (
            f"{rel_path} does not name the tree-valid ground — the stronger of "
            "the two, and the one the reader was previously told was the only one."
        )

    @pytest.mark.parametrize("rel_path", ["skills/critic/goals-1-3.md",
                                          "skills/critic/review-protocol.md",
                                          "agents/critic-reviewer.md"])
    def test_a_spec_violation_stays_in_scope(self, rel_path):
        """The class the narrowing must not touch: a finding that the code
        violates a spec has the CODE as its subject."""
        content = read_file(rel_path)
        assert "violates this spec" in content, (
            f"{rel_path} does not say that code-violates-spec stays in scope — "
            "the reviewer is left to infer that the narrowing swallowed it"
        )

    def test_a_record_that_ships_is_rated_and_no_other_record_is(self):
        """The one window the narrowing leaves is a falsehood in a record that
        reaches a consumer. Goal 4 rates it, at a severity that can stop a
        merge, and the subject rule names both exceptions to itself, so neither
        a reviewer reading it as an absolute nor one reading it as an invitation
        gets the wrong set."""
        protocol = read_file("skills/critic/review-protocol.md")
        goal_4 = protocol.split("### 4. Everything Is Coherent", 1)[1].split("\n### ", 1)[0]
        bullets = [l for l in goal_4.splitlines() if l.startswith("- **A record that ships**")]
        assert len(bullets) == 1, "Goal 4 no longer rates a record that ships"
        for phrase in ("`files_oracle`", "breaking change with no changelog entry", "runbook",
                       "API contract", "**BLOCKING**", "Any other record is read, never rated"):
            assert phrase in bullets[0], phrase
        scope = protocol.split("**Subject and oracle", 1)[1].split("\n\n", 1)[0]
        assert "One oracle finding is yours: Goal 4's record that ships" in scope
        assert "Goal 4" in read_file("skills/critic/review-cycle.md").split(
            "a record is not a review subject", 1)[1].split("\n\n", 1)[0]

    def test_the_owners_goals_and_rulings_are_the_correctness_reviewers(self):
        """The check moved from the third reviewer to the pass the correctness
        reviewer holds. Its dispatch prompt names its goals, so its own brief
        has to say this rides with them."""
        section = " ".join(read_file("skills/critic/cross-checks.md").split(
            "### Governing-Artifact Reconciliation", 1)[1].split("\n### ", 1)[0].split())
        assert "the owner's recorded rulings" in section
        assert "a goal or ruling the owner stated → **BLOCKING**" in section
        assert "pass is the `correctness` reviewer's" in section
        agent = read_file("agents/critic-reviewer.md")
        brief = " ".join(agent.split("- **correctness**", 1)[1].split("\n- **", 1)[0].split())
        assert "the work against the owner's goals and rulings" in brief


class TestReviewerFileSetsRideTheManifest:
    """A coordinator reviewer's subject and oracle sets travel in the manifest,
    never pasted into its prompt.

    The coordinator writes the three dispatch prompts one after another, so any
    slot whose size grows with the review's file count delays the last reviewer's
    start by that much. The reviewer opens the manifest anyway, so pointing it
    there costs nothing — as long as the manifest is where it actually reads
    them, and an unreadable one stops the review rather than emptying it.
    """

    #: Every slot the prompt template may substitute. Each is fixed-size: a
    #: role, a SHA, an id, a path, the one-line signals rendering.
    FIXED_SIZE_SLOTS = {
        "<ROLE>", "<GOALS>", "<SHA>", "<ID>", "<STARTED>", "<PARTIAL>",
        "<SIGNALS>", "<MANIFEST>", "[dir]", "[critic path]",
    }

    @staticmethod
    def _template() -> str:
        protocol = read_file("skills/critic/coordinator.md")
        section = protocol.split("## Coordinator Pattern", 1)[1]
        lines = [ln for ln in section.splitlines() if ln.lstrip().startswith('> "Critic reviewer')]
        assert len(lines) == 1, "the coordinator prompt template is no longer one quoted line"
        return lines[0]

    def test_the_template_substitutes_only_fixed_size_slots(self):
        """Red when any list-valued slot comes back — `[`files_reviewed`]` was
        one, and it is what made the dispatch lag grow with the file count."""
        # Any angle or square bracket span is a slot, whatever its spelling, so an
        # underscored or lowercase name (`<FILES_REVIEWED>`) cannot slip past.
        slots = set(re.findall(r"<[^<>\s]+>|\[[^\]]+\]", self._template()))
        assert slots, "the slot pattern matched nothing, so this test would pass vacuously"
        extra = slots - self.FIXED_SIZE_SLOTS
        assert not extra, (
            f"the reviewer prompt template substitutes {sorted(extra)}; a slot that is "
            "not in the fixed-size set can grow with the review and delay dispatch"
        )

    def test_the_template_sends_the_reviewer_to_the_manifest_for_both_sets(self):
        template = self._template()
        assert "<MANIFEST>" in template
        # The oracle half is what a narrowing silently loses, so both are named.
        assert "`files_reviewed`" in template and "`files_oracle`" in template
        protocol = " ".join(read_file("skills/critic/coordinator.md").split())
        assert "`<MANIFEST>` as `[dir]` + `.prawduct/.critic-partials/manifest.json`" in protocol

    def test_the_reviewer_is_told_its_sets_come_from_the_manifest(self):
        agent = read_file("agents/critic-reviewer.md")
        given = " ".join(
            agent.split("## What the coordinator gives you", 1)[1].split("\n## ", 1)[0].split()
        )
        assert "changed-files list" not in given, (
            "the reviewer still expects the file lists in its prompt, which no longer carries them"
        )
        assert "file sets are read from the manifest, never from your prompt" in given

    def test_an_unusable_manifest_stops_the_review_instead_of_emptying_it(self):
        """Without this a reviewer that cannot read the manifest has no subject
        set, and a review of nothing reads exactly like a clean one."""
        agent = " ".join(read_file("agents/critic-reviewer.md").split())
        step = agent.split("**The manifest is part of the same check.**", 1)
        assert len(step) == 2, "the manifest guard is gone from the reviewer's tree check"
        guard = step[1].split("A review with no subject set", 1)[0]
        for condition in ("cannot be read", "is not the review id in your prompt", "`files_reviewed` is empty"):
            assert condition in guard, f"the manifest guard no longer covers: {condition}"
        assert "`dispatch-mismatch` partial" in guard
        # In every case this guard covers, the manifest's commit and id are
        # missing or another review's, and consolidation rejects a partial
        # carrying either — so the builder would never be told.
        assert "taking `commit_reviewed` and `dispatch_id` from your prompt" in guard
        assert "manifest's `commit_reviewed`" not in guard


class TestFarBehindBranchGuidance:
    """PR Step 1's instruction for landing a branch far behind its base, pinned so
    a budget trim cannot take it silently. The audit is BIDIRECTIONAL on purpose:
    a `merge=union` record resurrects archived entries as ADDITIONS, which an
    audit of removals alone cannot see."""

    def test_pr_step_1_covers_a_far_behind_branch(self):
        skill = read_file("skills/pr/SKILL.md")
        step1 = skill[skill.index("### Step 1: Branch hygiene"): skill.index("### Step 1b")]
        for phrase in ("tree content, never by ancestry", "REMOVED and what it ADDED",
                       "`merge=union`", "moved goes to its new home"):
            assert phrase in step1, f"PR Step 1 lost: {phrase!r}"


# The Requirements Confidence field, its [ASSUMPTION] notation and building.md's
# Confidence Check were retired for the alignment pass and the plan's Goals
# (requirements-alignment w1, 2026-10-09). A retired instruction left in live
# prose tells a builder to fill a field the template no longer has, which the
# wave's own boundary review found three surfaces still doing.
RETIRED_REQUIREMENTS_VOCABULARY = ("[ASSUMPTION", "Confidence Check", "Open assumptions")
# "Requirements Confidence" survives only where a surface accepts plans that
# predate Goals; each such line names "older plans".
_OLDER_PLANS_CLAUSE = "older plans"


def _live_instruction_files():
    roots = [REPO_ROOT / "plugin", REPO_ROOT / ".prawduct" / "cross-cutting-concerns.md"]
    for root in roots:
        paths = [root] if root.is_file() else sorted(root.rglob("*.md"))
        for path in paths:
            if path.name == "CHANGELOG.md":
                continue  # history: records what each release changed
            yield path


def test_retired_requirements_vocabulary_is_gone_from_live_prose():
    hits = []
    for path in _live_instruction_files():
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if any(term in line for term in RETIRED_REQUIREMENTS_VOCABULARY):
                hits.append(f"{path.relative_to(REPO_ROOT)}:{n}")
            elif "Requirements Confidence" in line and _OLDER_PLANS_CLAUSE not in line:
                hits.append(f"{path.relative_to(REPO_ROOT)}:{n}")
    assert not hits, (
        "retired requirements vocabulary (Requirements Confidence, [ASSUMPTION], the "
        f"Confidence Check) still instructs in live prose: {hits}. The plan's Goals and "
        "building.md's alignment pass replaced it."
    )
