# Issue #1291: prove the test proportionality program on three repos (requirements)

Status: **draft, for the owner**. Written 2026-12-26 against develop 4d03040f. Issue:
https://github.com/brookstalley/prawduct/issues/1291. This is wave 4 of #1338 and expands R12 of
`.prawduct/artifacts/test-proportionality-requirements.md`. Requirements here are numbered P1 to P12 so
they are not confused with that file's R1 to R12.

What was checked: the measuring tool was read, and two of its counting rules were run on made-up facts.
No repo was measured. The evidence stores are on the owner's machine and are never copied between clones.

## Problem

The program claims that governed repos will spend less on tests without losing protection. R12 asks for
"a before/after table" on prawduct, testament and discodon. It does not say what the two sides are, what
counts as cheaper, or what happens if a repo is not. Decided after the numbers are in, those answers
will tend to fit the numbers.

The tool as it stands would also give a misleading table:

1. **It cannot reproduce the "before" side.** `tools/measure-test-runs.py` has `--since` and no end date.
   Run today, the baseline command also counts every run since. The stores are append-only, so the old
   window can still be read once the tool can stop at a date.
2. **Wave 2 can raise the run count while lowering the cost.** Two separate `record --command` runs count
   as two runs; a whole record of both commands counts as one (confirmed on made-up facts). A repo that
   reruns only the command it needs looks worse.
3. **Wave 2's narrow reruns are invisible.** They are left out of the run counts and of the time (also
   confirmed). Work moved from whole runs to narrow ones reads as work that vanished.
4. **Runs nobody recorded are invisible.** An agent that runs the whole suite in its inner loop and does
   not record it leaves no fact. That habit is a large part of the owner's complaint.
5. **Two measures have no "before".** Wall time per command starts with wave 2, and cache counts start
   with testament v0.103.0. The baseline has one duration per suite, which for an ingested report can be
   test time summed across machines.
6. **The median is too coarse.** Medians of 3, 2 and 2 runs per branch cannot show a one-third fall.

## Goals

- G1. The owner can read one table and know, for each repo, whether testing got cheaper and by how much.
- G2. What counts as success is fixed before the "after" side is read.
- G3. A saving that came from losing protection is not reported as a saving.
- G4. A repo that did not get cheaper is a valid result, and it leads to a named next step.

## Requirements

### The measurement

- **P1. Fixed windows.** "Before" is 2026-11-01 up to, not including, 2026-12-02. "After" starts when the
  last change being judged is in use in that repo. It ends after 28 days or 40 branches with a recorded
  run, whichever is later. A repo that has not reached 40 branches in 90 days is reported as "too few to
  judge", with its numbers. The first weeks after the holidays may be quiet, so days alone will not do.
- **P2. Every figure can be re-derived.** Each figure in the table comes with the command and dates that
  produce it. The tool needs an end date for this. Re-reading the "before" window must first come out
  close to the recorded baseline (271, 477 and 500 runs on 68, 243 and 206 branches); a gap of more than
  5% is explained before anything is compared. An exact match is not expected, because the baseline was
  read partway through 2026-12-02.
- **P3. Four measures decide, per repo.** All are per branch, so a quiet month is not mistaken for a saving.

  | Measure | Before: prawduct / testament / discodon | Passes when |
  |---|---|---|
  | M1. Test time per branch, every recorded run included, narrow and single-command ones too | to be re-read under P2 | down by at least 25% |
  | M2. Whole-suite runs per branch, mean | 3.99 / 1.96 / 2.43 | the part above 1 is down by a third: at most 3.0 / 1.64 / 1.95 |
  | M3. Refused verify passes per branch, for stale test evidence | 0.07 / 0.18 / 0.10 | at most 0.02 |
  | M4. Protection | see P5 | nothing lost |

  M2 and M3 are computed from the requirements file's table. One run per branch is the floor for M2,
  because the PR owes one. The pass marks are proposals (decision 1).
- **P4. Like is compared with like.** Single-command and narrow runs are counted on their own lines, beside
  M2 and inside M1. Each time is labelled as wall clock or summed test time, and the two are never
  compared or added together. If a repo changed how it records between the windows (live run or ingested
  report), M1 is "cannot compare" for it, not a pass. Wall time and cache share are shown for "after"
  only, and marked as having no baseline.
- **P5. Protection is checked, not assumed.** For each repo: the number of tests before and after; every
  removed test with the surviving test that makes its assertions (R1's rule); every test moved to a later
  stage, with the last date that stage ran; and how often the integration branch's own recorded suite was
  red, in both windows. A removed test with no named survivor, or a later stage that has never run,
  fails M4.
- **P6. Unrecorded runs are estimated from the runner.** Where the repo runs on testament, its own report
  gives all whole-suite runs in the "after" window, recorded or not. The table shows that number beside
  M2. If testament's history does not reach back to the "before" window, the table says so. This number
  informs and does not decide.

### The work in each repo

- **P7. One sweep per repo, in its own session.** The janitor's test-efficiency sweep, as extended by
  wave 3 (R10), runs in each repo under that repo's governance, on the owner's yes, and ends in a PR the
  owner merges. Nothing in testament or discodon is edited from a prawduct session.
- **P8. The program and the sweep are read apart.** Waves 1 to 3 reach a repo through the plugin; the sweep
  is a one-time clean-up of that repo. The table has a column before the sweep and one after it.
  Otherwise a good clean-up would hide a mechanism that does nothing. Waves 1 and 2 both shipped in
  v3.12.0 and cannot be told apart; the report does not try.
- **P9. Findings go where they can be fixed.** Findings about testament are filed in testament's tracker.
  Findings about prawduct are filed here as children of #1338. This repo is public, so what is written
  here about the other two is totals only: no test names, branch names, paths or failure text.

### The result

- **P10. One results document**, `documentation/issues/1291-results.md`: the table, one sentence per repo
  saying "cheaper", "not cheaper" or "cannot tell", and the P5 lists (counts only, for the other two
  repos). "Cheaper" needs M1 and M4 plus at least one of M2 and M3; a missed measure is named beside it.
- **P11. A miss has a consequence.** For each repo that is "not cheaper", the document says which cause from
  the requirements file ("Why prawduct produces this", 1 to 7) is still active, and files an item for it.
  A mechanism with no visible use in any of the three repos is proposed for removal, as the
  proportionality norm requires.
- **P12. An early reading does not wait for wave 3.** #1289 stays open only for its own measurement: refusals
  near zero and runs per branch falling. M2 and M3 can be read for waves 1 and 2 as soon as the tool has
  an end date and P1's window is full. Counted from v3.12.0 (2026-12-07), that is 2027-01-04 at the earliest. That reading is also P8's first column.

## Acceptance

- [ ] The pass marks are ruled on before any "after" figure is read.
- [ ] The tool stops at a given date, reports the mean, and counts single-command and narrow runs apart. A
      test shows a repo that swapped one whole run for two narrow ones not reading as free.
- [ ] The "before" window has been re-read and agrees with the recorded baseline within 5%, or the gap is
      explained.
- [ ] The early reading is posted on #1289.
- [ ] Each repo has had its sweep, or the owner's no to it, on record.
- [ ] The results document is on develop and linked from #1338, with a verdict for every repo.

## Order of work

1. The owner rules on the decisions below.
2. The tool change. It is small and can land before wave 3. The wave 3 design (#1290, D6) moves this same
   summary into the plugin, and should carry these counting rules with it.
3. The early reading, on the owner's machine (P12).
4. Wave 3 ships. The three sweeps follow, then the last window and the results document.

## Decisions for the owner

1. **The pass marks in P3.** *Recommend accepting them.* They ask for a saving you would notice and leave
   room for ordinary variation. They come from judgment, not from a measured spread.
2. **Take the early reading without waiting for wave 3.** *Recommend yes.* It can settle #1289, and if
   waves 1 and 2 already did most of the work, that bears on how much of wave 3 to build.
3. **Accept "not cheaper" as a finished result for this item.** *Recommend yes.* #1338 asks for a table that
   shows all three repos cheaper, so it would stay open, with the follow-ups from P11 as its children.

## Not in scope

- The other governed repos. Three were named, and the shipped cost signal (R11) covers the rest.
- Changing testament, or any gate.
- Proving that waves 1, 2 and 3 each helped. There is no control repo, and other work goes on in all three.

## Norms reconciled

- *Proportionality ratchets both ways* → P11 makes removal a possible outcome.
- *Tests Are Contracts* → P5: a lost assertion fails the repo's result however much time it saved.
- *Never specific to Python* → the deciding measures read recorded facts from any runner; P6's
  testament-only number decides nothing.
- *Prawduct guides; it never implements* → P7: each sweep runs in its own repo, on the owner's yes.
