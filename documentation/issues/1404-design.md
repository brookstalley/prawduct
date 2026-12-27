# Issue #1404: a round does not close on a native list it already holds (design)

Status: **proposed, for the owner**. Written 2026-12-27 against develop 71a2cff9. The failure was
reproduced with the pairing suite's own fixtures (results below). No plugin code has changed. Two
decisions are for the owner, each with a recommendation.

Issue: https://github.com/brookstalley/prawduct/issues/1404. Related: #1355 (decision 2, the pairing),
#1363 (unread lists), #1372 (the trial's checkpoint, 2027-01-08). Development builds only: released
builds never pair.

## The goal

A defect the paired native review found, and would have rated BLOCKING, does not pass a round because
the clock ran out while it was being rated. When a list does miss its round, the record says what
happened, and the rating is not lost.

## What happens today

A native run has two steps after the review itself. `native-review record` copies the **text** into the
session. Then the wrapper **rates** it (`brief`, then `submit`), and only a rated list can gate.

`native_review.native_wait` puts one 300-second limit over both steps, starting when a consolidation
first finds every Critic reviewer in. At the limit it closes the round whether the native review is still
running or its text is already on disk and being rated.

The evidence this repo shares (`refs/notes/prawduct`, read 2026-12-27) holds 47 paired rounds, from
2026-12-23 to 12-25:

| Outcome | Rounds |
|---|---|
| Rated into the round | 45 |
| Closed at the limit, text landed, not rated (`unrated`, `timed-out`) | 2 |
| Closed at the limit with no text (`unread`, `timed-out`) | 0 |

**Both misses were rounds that already held the text.** One is the round this issue reports
(`rev-20261225T154858Z-e1944ae6`). The other is a `chunk` review (`rev-20261223T212050Z-c82e3a54`). Two
of the 45 rated rounds also reached the limit, and got their list only because nothing closed them first.

The other case does exist. #1372 records one `unread` timeout in another repo, and the plan that set the
limit measured the text landing more than 300 s after the Critic consolidated in 2-3% of 721 reviews.

Reproduced, with the text landed, the brief printed and the limit passed:

1. The round closes with 0 blocking and `native.state: unrated`.
2. `submit` with a valid list holding a BLOCKING item exits 3, "there is nothing to rate: stop". The list
   is not copied into the session. Only the text is there.
3. `NEXT-ACTION` says the list "did not land within the 5-minute wait". It had landed. A test pins that
   sentence for a landed text (`test_past_the_limit_it_closes_and_records_the_list_unrated`).
4. On an inner round, that sentence is all the builder is told.
5. The printed removal command deletes the rating. Its guard asks `git status --porcelain`, which does not
   list ignored files, and `git worktree remove` does not refuse over them. Checked in a throwaway repo:
   exit 0, file gone.

Point 5 corrects the issue slightly: the text survives in the session's `.native-reviews/`. What exists
only in the review worktree, and is deleted, is the rated list.

## What the design has to respect

- **Owner, 2026-12-23:** consolidation waits, with a limit of about 5 minutes. Rejected: "rating on
  arrival, which can turn a passed round blocking minutes later".
- **Owner, 2026-12-23:** an inner round shows only native items rated BLOCKING. #1363's stopgap, pointing
  the builder at an unrated list, was rejected.
- Facts are immutable, and consolidation is their one writer. No process waits.
- An agent can die. A hook cannot tell whether one is alive, so "stay open while the native review is
  alive", as the issue suggests, needs a bound anyway.

## Design

### D1. The rating gets its own limit, once the text is in

`record` stamps the sidecar with `text_recorded_at`, on the plugin's clock. `native_wait` then answers by
phase:

| Phase | Deadline |
|---|---|
| `running` (no text) | wait start + 300 s, as today |
| `landed` (text, no rating) | the later of that and `text_recorded_at` + 300 s |

A text that arrives in time therefore always gets the full rating allowance, and one that has not arrived
costs what it does today. The longest wait after the last Critic reviewer becomes 10 minutes, reached only
when the text lands in the last second. A missing or unreadable stamp gives today's deadline.

Every surface that reports the wait already asks `native_wait`, so none needs a rule of its own.
`--without-native` and the Stop backstop still close at once. `waited_seconds` is capped at the 300 s
constant today, and must be capped at the deadline that applied, or #1372 under-counts the cost.

The 300 s for rating is a guess at a safe value, because no shared record holds how long a rating takes.
The per-clone ledgers do: for a round the native `submit` consolidated, it is the time from the
`native.review` event to the `review.critic` event with `trigger: native`. The build reads those first and
sets the constant above the 95th percentile, no higher than 300 s without asking again.

### D2. A rating that misses its round is kept and reported

For a text that lands after the round has closed, or a rating that overruns D1:

- `brief` and `submit` go on working when the round **consolidated without the list**, meaning its review
  fact exists with `native.state` `unread` or `unrated`. They read what they need from the sidecar and
  the fact. There are no Critic references to offer, so `duplicate_of` is not accepted. They still exit 3
  when the round was discarded.
- `submit` writes the rated list to `.prawduct/.native-reviews/<review id>.rated.json` and prints the
  BLOCKING items (title, file, failure). With none, it prints one line saying so. `native-review show`
  prints the rating with the text.
- **It gates nothing and changes no fact.** Whether it should gate is decision 2.

The reader is whoever dispatched the wrapper, since the wrapper's last act is to report that output. To
check at build: that the report still reaches the main session after the reviewing fork has ended. If it
does not, the `NEXT-ACTION` render, which reads the same directory, is the fallback and names the BLOCKING
items from the file.

### D3. Cleanup does not delete a rating

`cleanup_command`'s guard, and `leftover_tree`'s `clean`, also require that the review tree holds no
`.prawduct/.native-reviews/<review id>.partial.json`. `submit` removes that file once it has copied it, so
an ordinary run is unaffected. A tree that still has one gets the existing "may hold work" sentence.

### D4. The sentence says which thing was late

`unrated_lead` words `timed-out` by `state`: `unread` keeps "it did not land within the wait"; `unrated`
says "its text landed, but was not rated within the wait". The minutes come from the limit that applied.
The test in point 3 changes with it.

## Rejected

- **A longer single limit.** It charges every absent native run the extra minutes. Neither miss in the
  table was an absent run.
- **Rating at arrival for every round, with no wait.** Ruled out by the owner on 2026-12-23.
- **Holding the round until the agent ends.** A dead agent would hold it forever.
- **Gating on the unrated text.** The gate rests on the calibrated rating (81% precision). The raw list
  has none.

## Decisions for the owner

**1. May a round whose native text has arrived wait up to 5 more minutes for its rating?** This stretches
the limit you set at about 5 minutes to 10 at worst. It would have given both missed rounds above more
time; whether 5 minutes was enough for them is not recorded. **Recommended: yes.**

**2. Should a list that still misses its round gate the branch when its rating arrives?** This is close to
what you rejected on 2026-12-23, now only for the leftover case. **Recommended: not yet.** Build D1 to D4,
count the leftovers, and decide at #1372's checkpoint, which may change the pairing itself. The cost of
waiting: a BLOCKING item in that leftover is reported but can still be ignored.

If the answer to 2 is yes, the shape is known. `submit` appends a second `review` fact with the round's
trees, files and mode, only the BLOCKING items as findings, and a `late_native_of` key naming the round.
Run against today's `coverage_algebra`, unchanged:

| Situation | Verdict |
|---|---|
| The round alone | covered |
| With the late fact | blocked |
| With the late fact, after a later verify round passed | blocked |
| With its finding resolved as fixed | covered |
| After a clean review spanning the whole branch | covered |
| A new branch forked from the reviewed tree after it merged | **blocked** |

The last row means the fact must not be written once the reviewed commit is in the base; the item goes to
the backlog instead. Everything that counts review facts as rounds would also have to skip it: the round
budget (`_round_budget_verdict`), the branch tally (`coverage.count_branch_rounds`) and the stats rollup
(`stats.py`). That is the larger part of the work.

## Build

One chunk, effort S, in `plugin/lib/native_review.py`, the wrapper prompt in `critic_consolidate.py`, and
the contract rows in `api-contract.md` and `data-model.md`. Decision 1 gates D1 only. D2, D3 and D4 fit
the existing rulings and can be built without an answer.

Tests, in `tests/test_native_review_pairing.py`:

- Text recorded 10 s before the first limit: the round still waits at the limit, and `submit` then merges
  a BLOCKING item that gates.
- Text recorded, never rated: the round closes at the second limit as `unrated`, and not one second
  earlier.
- No text: the round closes at 300 s, as today. This is the control for D1.
- `submit` after a close keeps the list, prints its BLOCKING items, and leaves the fact unchanged.
- `submit` after `critic-discard` still exits 3.
- The removal command, run for real on a tree holding a rating, leaves the tree. On one without, it
  removes it.
- The timeout sentence for each of `unread` and `unrated`.

**Done when** those pass, and #1372's reading reports, for rounds after the build, how many closed
`timed-out` in each state and how many late ratings held a BLOCKING item.

## Not checked

- How long a rating takes (D1 says where to read it).
- Whether the wrapper's report reaches the main session after the fork ends (D2).
- Paired rounds in other repos. The table is this repo's shared notes only, which may omit rounds never
  pushed.
