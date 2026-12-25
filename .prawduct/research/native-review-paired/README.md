# Native review paired with the Critic — the experiment (#1130)

On a development build of the plugin (a `-dev` version), a Critic review also starts the host's
native `/code-review` at `high` over the same interval, unless the repo sets
`native_review_pairing: false`. Which reviews pair is decided in one place, `native_review_pairing`
in `plugin/lib/critic_consolidate.py`, and described under that key in
`plugin/docs/project-state-keys.md`. The rule has changed during the trial (#1166, #1355, #1372), so
a review with no `native` block may be one that was never meant to pair: check the rule in force at
its date before reading it as a run that failed. Each native run is recorded as a `native.review` ledger event, and
its text is kept per clone in `.prawduct/.native-reviews/`. Since #1355 the wrapper rates its
findings and the ones it rates BLOCKING gate (`../native-review-rating/`). The build plans and their decisions are `.prawduct/artifacts/build-plan-native-review-paired.md`
and `build-plan-native-review-inner.md`. The host facts the design rests on are in
`host-facts-2026-11-12.md`, which `fork_costs.py` re-derives. The native review runs in a worktree
of its own (#1177): the host's review checks out the commit it reads, in whatever directory it was
forked in, and forked in the session's checkout it detached the session's HEAD.

## Monthly comparison

1. Run the script over every repo that takes `../prawduct-live` as its plugin:

       python3 -I .prawduct/research/native-review-paired/compare.py <repo> [<repo> ...] \
           --out <scratch dir> [--transcripts <a session's subagents dir> ...]

   It prints, per Critic goal, the findings both raised (and, apart, native findings matching a
   Critic observation), only the Critic raised, and only the native review raised; the same per
   stage and Critic severity (blocking, warning, observation —
   a native finding is matched against the Critic's observations too, since the Critic rated
   that defect, only lower); each instrument's wall clock per stage; native fork tokens when given
   transcripts; per stage, how many native findings name a file outside the Critic's interval (a
   high share at the inner stage means the native review read more than the Critic did); each
   instrument's re-raise candidates; and progress toward the stop condition, which counts boundary
   pairs only. With `--out` it writes `blind-sheet.json` and
   `blind-key.json`. Read before the table: the `count check` line (each text against what the
   ledger recorded; a disagreement means the parse changed or a text was edited since) and every
   `WARNING` line the script prints. The comparison assumes each native run matched its Critic
   review's level and model and read the tree the Critic read, and each warning names runs where
   that failed (a model mismatch, a recipe other than `high`, a tree that moved before the run
   landed) — investigate those before trusting the table.
2. Hand `blind-sheet.json` alone to a verifier that has not seen the key. A fresh subagent is
   enough: have it read the code at each finding's location **as reviewed**, from the item's
   `repo` at its `head_tree` (`git -C <repo> show <head_tree>:<path>`, and `git -C <repo> diff
   <base_tree> <head_tree>` for the change), not the current checkout, where many findings are already
   fixed. Then have it answer each item's `ask`. That is
   "same defect?" for a pair the file match proposed; "real defect? and which goal?" for every
   unique finding, whichever instrument raised it; and, for a re-raise candidate,
   whether the finding repeats one of the earlier findings listed with it. A candidate is
   proposed by file, against what the Critic would have been handed as prior dispositions (and
   earlier boundary runs' native findings, by the same rules), so most are different defects; only
   the confirmed ones are re-raises. No item carries a line number, since only native findings
   have one.
   An item marked `tree_moved` came from a review whose working tree changed before the native
   run landed, so the code at `head_tree` may differ a little from what was read. Runs dispatched
   since #1177 read their own worktree, detached at the reviewed head, so none of them is marked. A re-raise
   item's `earlier` findings are read at `earlier_head_tree`. The two instruments still word
   findings differently (a native finding names one file and reads "summary — scenario"), so the
   sheet hides the source as far as the words allow, not completely.
3. Join the answers to `blind-key.json` and fill in the decision table below. A pair's order on
   the sheet is shuffled; its key entry's `first_source` says whether the Critic's or the native
   finding came first.

### A sheet too large to verify whole: `sample.py`

The final check's sheet held 7,439 items, and the owner ruled (2026-12-22) that a stratified
sample is verified instead: about 1,000 new items, plus every item an earlier check already
answered. Between steps 1 and 2:

    python3 -I .prawduct/research/native-review-paired/sample.py --dir <dir> \
        --repo <repo> [--repo <repo> ...] --carry-from <earlier check's dir> [--split N] [--seed S]

It writes `answers-carried.json` (earlier verdicts, under this sheet's ids), `weights.json` (each
stratum's population and the ids drawn from it) and `verify-1.json` … `verify-N.json`, which
replace step 2's whole sheet: hand each verifier one. It refuses when a sheet review is in none
of the given repos, because an unstaged item would be taken whole. Then join with `--weights
<dir>/weights.json` and pass `answers-carried.json` among the answers: every count becomes an
estimate for the whole sheet, and each goal's shares carry a 95% bootstrap interval.

### Joining the answers: `join.py` (#1197)

    python3 -I .prawduct/research/native-review-paired/join.py --key <dir>/blind-key.json \
        --answers <dir>/answers-*.json --repo <repo> [--repo <repo> ...] [--weights <dir>/weights.json]

**Inputs** are all arguments (no scratch directory is assumed): the `blind-key.json` that
`compare.py --out` wrote beside the sheet; each verifier's answers file (a JSON array of answers
keyed by the sheet item's `id`; a later file wins for a repeated id); and the repos the sheet
covers, read only to look up each Critic finding's goal and severity by (review id, finding id)
and each review's stage. Run it from the same checkout state as the sheet was cut from; a sheet
review the repos no longer hold is named in a `WARNING` and tallied under `(unknown)`.

**Outputs**, to stdout: the verdict counts; per Critic goal the verified-real findings as
`both / Critic only (minor) / native only (minor)`, with the **native share** (both plus native
only, of all verified-real) beside the **non-minor native share** (the same over findings the
verifier did not mark `minor`) and the Critic-unique findings per review; the same per stage
(boundary, inner); the Critic's verified-real findings per severity and how many the native review
also raised; and the re-raise candidates by instrument. Verdicts join to the key by id, never by
position, so the order of the answers files does not matter. `missing` lists sheet ids with no
answer.

**Denominator.** Every rate is over the reviews the frozen sheet covers (the distinct `review`
ids in the key), never over a live re-load of the repos' pairs, so a review paired after the
sheet was cut changes no figure. A native finding's goal is the verifier's; a Critic finding's is
the review fact's. A pair's `minor` is the verifier's single flag for the item (true only when
every real finding in it is minor).

The 2026-11-18 third check is reproduced by pointing it at that run's key and answers.

## Decision table (#1130 step 6)

A goal is ceded to the native review when the native review raised most of that goal's
verified-real findings, **and** that goal's unique verified-real yield per review is small against
its cost. The thresholds are the owner's to set when they read the table; this file does not
pre-commit them. Three columns bear on handing the native review a gate rather than a goal
(#1164-#1166): whether it raised the Critic's verified-real **blocking** findings, and not only its
warnings; whether that holds at the **inner** stage, where most correctness review happens; and its
confirmed **re-raise** rate against the Critic's, since a gate that re-raises settled findings
does not terminate.

## Keeping the reviewed trees

Each native run's base and head trees are pinned under `refs/prawduct/native-trees/<review-id>/`
when the run is recorded, so `git gc` cannot prune them before verification (#1174). They are
clone-local: prawduct's evidence sync pushes only its notes ref, though a mirror push would
publish these. `compare.py --pin` pins the trees of runs recorded before that, and `compare.py`
warns about any review whose tree is already gone. At the stop, release them (a no-op when there
are none):

    git for-each-ref --format='delete %(refname)' refs/prawduct/native-trees | git update-ref --stdin

## Stop

The experiment stops after four weeks or sixty paired reviews, whichever is later. `compare.py`
prints `stop: True` once both hold. Record the table and the owner's decision on #1130, then
remove the pairing (or keep it, if the owner rules so).
