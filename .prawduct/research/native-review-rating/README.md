# Rating the native review's findings — calibration (#1355, chunk 03)

The paired native review's wrapper rates each native finding BLOCKING or observation, and names the
Critic item it duplicates (`native_review._native_rule`, the brief from `native-review brief`). Before
a native BLOCKING may gate, the rating is checked against #1130's blind verdicts
(`.prawduct/.native-reviews/verdicts-2026-12-22/`, per clone): did a finding rated BLOCKING turn
out to be real and not minor, and did a named duplicate turn out to be the same defect?

## Method

`rating.py prepare` sampled 120 paired reviews (seed 0): 60 inner and 60 boundary, from the 479
whose native findings carry a verdict and whose text and fact this clone can read. Each review went
to a rater with what the wrapper would have seen: every native finding, every Critic item on the
review fact, the rating rule, and the trees to read the code at. The raters were 8 Opus subagents,
one batch each, reading the code as reviewed. They never saw the verdicts. They rated the 377 native
findings that carry a verdict. `rating.py score` joined the ratings to the verdicts.
`rating.py baseline` read the Critic's own BLOCKING findings against the same verdict sheet.

How each count was derived:

- **Real and not minor:** from findings judged alone. A pair's verdict judges each side real or
  not, but its `minor` covers both sides, so pairs count only toward duplicate agreement.
- **Unweighted:** the shares describe the sampled reviews' findings, not the verdict sheet's
  weighted strata.
- **Duplicate agreement:** measured over the 118 proposed same-file pairs inside the sampled
  reviews, not all 2,179 on the sheet.

## Results (2026-12-23; intervals are 95% Wilson)

| | inner | boundary | all |
|---|---|---|---|
| Precision: rated BLOCKING that is real and not minor | 28/36 = 78% [62–88] | 15/17 = 88% [66–97] | 43/53 = 81% [69–89] |
| Recall: real and not minor that was rated BLOCKING | 28/57 = 49% [37–62] | 15/28 = 54% [36–70] | 43/85 = 51% [40–61] |
| Duplicate agreement over proposed pairs | 29/30 = 97% [83–99] | 83/88 = 94% [87–98] | 112/118 = 95% [89–98] |

- Of the 10 rated BLOCKING that missed, 1 was not real and 9 were real but minor.
- Of the 23 pairs judged the same defect, 21 were named as the duplicate (91% [73–98]).
- 4 of the 95 pairs judged different defects were named anyway.
- A rater marking everything BLOCKING would score 85/253 = 34% precision on the same findings.

Baseline: the Critic's own BLOCKING findings, judged alone on the whole verdict sheet.

| Raised by | real and not minor | not real |
|---|---|---|
| a reviewer | 11/17 = 65% [41–83] | 1 |
| record-lint | 0/20 = 0% [0–16] | 17 |
| either | 11/37 = 30% [17–46] | 18 |

The Critic's reviewer-raised WARNING findings score 137/187 = 73% [66–79].

Nearly all of record-lint's false BLOCKINGs are `chunk-ref-missing` findings. They come from review
rounds in 2026-11 and early 2026-12, and most predate that check's 2026-12-08 fixes.

**Today's record-lint over the same 20 cases (2026-12-24, #1371).** One still raises a BLOCKING finding, and
it is real but minor. `baseline` reads the recorded findings, so its row above does not move; this is each
case put to the current code, at the trees it was reviewed at:

| Check | cases | judged not real | still blocks |
|---|---|---|---|
| `chunk-ref-missing` | 16 | 15 | none: the check left review |
| `learnings-over-budget` | 1 | 0 | none: the check left review |
| `test-scope-conftest`, `test-scope-autouse` | 3 | 2 | 1, the one judged real (minor) |

Real and not minor is therefore 0 of 1, and not real is 0 of 1: too few to give a precision.

## Recommendation and ruling

Recommended: let a native BLOCKING gate at both stages. Its precision matches or beats the Critic's own
reviewer-raised BLOCKING, a wrong gate costs one fix-or-dispute round, and the inner round is where a real
defect is cheapest to fix. The owner ruled yes, at both stages (2026-12-23, `.prawduct/owner-rulings.md`).

## Reproduce

    python3 -I .prawduct/research/native-review-rating/rating.py prepare \
        --verdicts .prawduct/.native-reviews/verdicts-2026-12-22 \
        --out .prawduct/.native-reviews/rating-2026-12-23 --reviews 120 --batches 8
    # dispatch one Opus rater per batch with the out dir's BRIEF.md; each writes ratings-N.json
    python3 -I .prawduct/research/native-review-rating/rating.py score \
        --out .prawduct/.native-reviews/rating-2026-12-23
    python3 -I .prawduct/research/native-review-rating/rating.py baseline \
        --verdicts .prawduct/.native-reviews/verdicts-2026-12-22

The inputs (verdicts, native texts, batches, ratings) are per clone and gitignored. This file and
the script name no repo.

Limits:

- One rater per finding, so the rating's own variance is unmeasured.
- The raters ran on Opus. The wrapper runs on the model the dispatch line names (the reviewer
  model, else the session's), so a round on another model gates on a rating this did not measure.
- The verifier and the raters are both models.
- A rater stood in for the wrapper with the same rule and the same inputs, but it is not the
  wrapper's own run.
