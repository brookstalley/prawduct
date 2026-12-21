---
runbook: promote-a-pruned-release
tier: 3
owner: prawduct maintainer
last_verified: 2026-12-21   # every step executed at the v3.13.1 cut
verified_by: brookstalley
---

# Promote a pruned release to `main`

> First run end to end at the v3.13.1 cut (2026-12-21): two fixes over v3.13.0, three scopes withheld, three version
> conflicts and nothing else. Every step worked as written; the corrections it earned are in steps 5, 6 and 8.

## When to use this

You finished Phase 1 of `cut-and-publish-a-plugin-release.md` and some of what is on `develop` is
**withheld** from this release. This document replaces that runbook's Phase 2 (steps 14–21).
Everything before Phase 2 is unchanged and is not repeated here.

> **Phase 3 is AFTER Phase 2 and is not replaced — go back and run it.** When you finish this
> document, return to `cut-and-publish-a-plugin-release.md` **Phase 3 (step 22)** and reopen
> `develop` at the next patch `-dev` version. This is easy to lose and nothing detects it here:
> Phase 1 step 7 already bumped `develop` to the bare release number, and the pruned completion
> test is the *path partition*, not the whole-develop five-file diff — so a pruned release that
> skips Phase 3 leaves `develop` reporting the released version all cycle, which is exactly the
> defect Phase 3 exists to remove. The whole-develop path catches this; this one does not.

Confirm you are in that situation:

```
./plugin/bin/prawduct-hook check-releasability --release vX.Y.Z
```

**Expected:** `releasable: vX.Y.Z — N release-pending scope(s), M shipping, K withheld` where **K is
1 or more**, followed by the withheld list.

**Also valid:** `cannot-verify-blockers: …` when a withholding blocker's liveness could not be read —
on the GitHub Issues backlog, because the local backlog cache could not be opened or does not hold
the id (sync it with `prawduct-hook backlog sync --repo <owner/repo>` and re-run first). The gate
refuses rather than guessing. You are still in the right document — confirm each withholding blocker is open **by hand**,
record that confirmation in the release plan beside the classification table, and proceed to step 1.

**Blocker liveness is the only check that refusal withholds.** Every other one still ran, so any
other `ERROR:` line printed beside it is a real problem and must be fixed first — an unclassified
scope in particular, which is the thing Phase 0 exists to catch.

## When NOT to use this

- **If `K withheld` is 0:** → `cut-and-publish-a-plugin-release.md` Phase 2.
- **If Phase 1 is not finished and pushed:** → `cut-and-publish-a-plugin-release.md`, from the top.
  The one exception is the section below, which Phase 0 step 0a of that runbook sends you to
  **before** Phase 1.

---

## Before Phase 1 — find the collateral

*Run from `cut-and-publish-a-plugin-release.md` Phase 0 step 0a, whenever the gate reports
`K withheld` of 1 or more, and before its Phase 1. Then return there.*

The prune is by **commit range, not by feature**: everything that merged at or before the cut point
waits for a later release, including work unrelated to the withheld scopes. That held work is the
**collateral**. Phase 1's cut ships every `ships` row, so a collateral scope left `ships` would be
archived as shipped in vX.Y.Z and have its fragment removed, while its code stays on `develop`.
That is why the collateral is found and declared here, before the cut, and not in Phase 2 (#1024).

**C1.** Find the cut point — the newest commit that delivered **withheld** work. The gate named the
withheld scopes; the boundary between them and the ship set is normally a PR merge, since
feature work arrives that way:

```
git log --oneline --merges <prev-tag>..origin/develop
```

**Expected:** one sha you can name, and the PR title beside it belongs to withheld work. Record
it in the release plan. (Full history, if the boundary is not a merge:
`git log --oneline <prev-tag>..origin/develop`.)

**C2.** Confirm nothing withheld would ship — read the range **after** the cut point:

```
git log --oneline <cut-point>..origin/develop
```

**Expected:** every line is work you intend to ship.
**If a withheld scope's commit appears here:** the two streams interleave and a range prune
cannot separate them. Re-take the classification — either withhold the shipping scope too, or
ship the withheld one. Do **not** try to split by file: on v3.1.2 the ship and withhold sets
overlapped in 11 files.

**C3.** List the collateral — the fragments that arrived **at or before** the cut point:

```
git log --format= --name-only --diff-filter=A <prev-tag>..<cut-point> -- .prawduct/changes/
git log --oneline <prev-tag>..<cut-point>
```

**Expected:** the first command lists one `.prawduct/changes/<scope>.md` per scope that merged
in that range. Each one that is not already `withheld` in the table is collateral. Read the
second command's commits against that list: every commit is a withheld scope's work or a
collateral scope's.

**Declare each collateral scope in the classification table**, as `withheld` with
`collateral-of <scope>` naming the withheld scope whose cut point holds it:

```markdown
| big-feature | withheld | BKL-6J2X |
| small-fix   | withheld | collateral-of big-feature |
```

The gate holds a collateral row behind its parent's blocker, refuses one written `ships`
(``… `ships` but declared `collateral-of …` ``), and refuses a parent that is missing, not
`withheld`, or itself collateral. Re-run `check-releasability --release vX.Y.Z`: `K` now
counts the collateral too, and the withheld list names each as `(collateral of <scope>, blocked
by <id>)`. That table is the record of what a consumer is missing.

**If you are not willing to hold the collateral,** the alternative is to ship the withheld
scope, which is re-taking the classification.

## Before you start

**Blast radius:** every repo with the plugin installed re-resolves `main` at its next session start
and picks this version up on its own. There is no recall — the only way back is another release.

**What is different here.** `main`'s tree is deliberately **not** `develop`'s, so the whole-develop
completion test (`git diff --stat origin/develop HEAD` prints nothing) can never pass and must not be
used. The binding test is the **partition**: every path in `origin/main..origin/develop` accounted
for as shipped or deliberately withheld, nothing unclassified (`operational-spec.md` § Direction,
amended 2026-07-29). Step 10 is that test.

**Prerequisites** — check every line before step 1:

- [ ] Phase 1 complete and pushed: on `develop`, `git status -sb` prints `## develop...origin/develop`
      and no file lines.
- [ ] Push access to `origin` for `main` and for tags.
- [ ] The previous release tag: `git describe --tags --abbrev=0 origin/main`.
- [ ] `.prawduct/artifacts/release-plan-vX.Y.Z.md` exists with its `## Release classification` table
      — Phase 0 required it — and it records the cut point (C1) and declares every collateral scope
      `withheld | collateral-of <scope>` (C3). You add the conflict resolutions to it as you go.
      Worked example: `release-plan-v3.1.2-pruned.md`.

---

## Steps

1. Confirm the cut point recorded at Phase 0 (C1) still holds. Only Phase 1's release-prep commit
   should have reached `develop` since:

   ```
   git log --oneline <cut-point>..origin/develop
   ```

   **Expected:** the ship-set commits C2 read, plus the release-prep commit on top.
   **If anything else appears:** work merged after Phase 0. Classify its scope (re-run
   `check-releasability --release vX.Y.Z`), and if it is withheld work, go back to C1.

2. Confirm nothing withheld would ship: in that same output, no line belongs to a withheld scope.
   **If one does:** the two streams interleave. C2's remedy applies, and Phase 1 must be redone
   (its cut shipped by the old table).

3. Confirm the withheld and collateral work is still pending on `develop`:

   ```
   ls .prawduct/changes/
   ```

   **Expected:** a fragment for every `withheld` row, collateral rows included. Phase 1's cut
   removed only the fragments the classification table marked `ships`.
   **If a collateral scope has no fragment here:** the cut archived it as shipped in vX.Y.Z, and
   this tree will not carry its code — it was left `ships` instead of declared at C3. The archive is
   append-only, so do not edit the entry. Instead:
   - **Before the prep commit** (Phase 1 step 12): undo the cut as Phase 1 step 3's note says,
     declare the scope `withheld | collateral-of <scope>`, and redo Phase 1 from step 1.
   - **After it:** write a fragment `.prawduct/changes/<scope>-reopen-1.md` with
     `reopens: <scope>` (`plugin/templates/change-fragment.md`), carrying the collateral's change,
     so it is pending again and ships with the release that actually carries its code. Classify it
     `withheld | collateral-of <scope>` here, and record the misclassification and the reopen
     fragment in the release plan under the classification table. Also delete the scope's
     paragraph from the release notes at step 14, since this tree does not carry it.

4. Create the candidate worktree on the previous release's tree:

   ```
   git worktree add --detach ../prawduct-candidate <prev-tag>
   ```

   **Expected:** `Preparing worktree (detached HEAD <sha>)`, then `HEAD is now at <sha> release: …`.

5. Apply the ship set onto it:

   ```
   git diff <cut-point> origin/develop > /tmp/ship.patch
   git -C ../prawduct-candidate apply --3way /tmp/ship.patch
   ```

   **Expected:** `Applied patch to '<path>' cleanly.` lines, `Falling back to direct application…`
   lines, and — normally — some `U <path>` lines. Conflicts here are routine, not a fault.

   > *Steps 4 to 10 can run before Phase 1's prep is committed: stage it, and use `git write-tree` in place of
   > `origin/develop`. The candidate's suite then runs beside develop's. Rebuild the candidate if the prep's shipping
   > paths change afterwards.*

   > ⚠️ **A clean apply is not evidence of a sound tree.** On v3.1.2 `git apply` reported
   > `plugin/lib/briefing.py` applied cleanly and the result raised `NameError: name 'sys' is not
   > defined` with 11 tests failing. The ship set used `sys.stderr`; `import sys` had been added by
   > the **withheld** work. Steps 7 and 8 exist for exactly that class, and neither is optional.

6. List the conflicted paths:

   ```
   git -C ../prawduct-candidate diff --name-only --diff-filter=U
   ```

   **Expected:** the `U` paths from step 5, one per line.

   The three version files always conflict, because the previous release's tree says `vX.Y.Z` and develop's said
   `-dev`: take the ship set's side (`git checkout --theirs -- <path>`).

   - 6a. Resolve each path in that list: keep the ship set's additions, and take the **previous
     release's** side for anything the withheld work introduced. For this repo's own state files
     (`.prawduct/backlog.md`, `.prawduct/change-log-archive/`), resolve so the file describes the
     tree it ships with, not `develop`'s. Withheld fragments in `.prawduct/changes/` do not belong
     in the candidate: they were added at or before the cut point, so the candidate should not have
     them.
   - 6b. Write every resolved path and its resolution into the release plan. Step 10a reads that
     list — a resolution you did not record will read there as dropped work.

7. Find imports the prune removed from code that still uses them:

   ```
   git diff --name-only <cut-point> origin/develop -- '*.py' | while read -r f; do
     [ -f "../prawduct-candidate/$f" ] || continue
     m=$(comm -23 <(git show "origin/develop:$f" 2>/dev/null | grep -E '^ *(import|from) ' | sort -u) \
                  <(grep -E '^ *(import|from) ' "../prawduct-candidate/$f" | sort -u))
     [ -n "$m" ] && printf '%s\n%s\n' "$f" "$m"
   done
   ```

   **Expected:** zero or more file paths, each followed by the import lines `develop` has and the
   candidate lacks.

   - 7a. For each file listed, open the candidate's copy and find whether its own code uses the
     missing import.

     **If only the withheld code used it:** the prune was correct — nothing to do.
     **If the candidate's own code uses it:** add that import to the candidate by hand, and record it
     in the release plan. It is shipped code that exists in no reviewed commit, so it must be visible.

8. Run the suite on the candidate tree:

   ```
   (cd ../prawduct-candidate && testament run)
   ```

   > *In a subshell on purpose: steps 9–14 all address the candidate as
   > `../prawduct-candidate`, and a bare `cd` here would silently repoint every one of them.*

   **Expected:** `passed`, and **fewer than `develop`'s count** — the withheld subsystem's own
   tests do not exist in this tree. On v3.1.2: 2131 passed, 1 skipped, against 2683 on `develop`.
   **If anything fails:** the tree is wrong, not the tests. Back to step 6.

9. Commit the candidate:

   ```
   git -C ../prawduct-candidate add -A
   git -C ../prawduct-candidate commit -m "release: vX.Y.Z — <headline>"
   ```

   **Expected:** `[detached HEAD <candidate-sha>] release: vX.Y.Z — <headline>`. Its parent is
   `<prev-tag>`, not `develop` — that single parent is the promotion.

10. List the shipping paths that still differ from `develop`:

    ```
    comm -12 <(git diff --name-only <cut-point> origin/develop | sort) \
             <(git diff --name-only <candidate-sha> origin/develop | sort)
    ```

    **Expected:** a list of paths, normally under 15. It is a shortlist to read, not a pass.

    - 10a. Read each path on that list:

      ```
      git diff <candidate-sha> origin/develop -- <path>
      ```

      **Expected:** every hunk is withheld code, or a resolution you recorded at step 6b.
      **If a hunk is neither:** it is shipping work the prune silently dropped → back to step 6a.

    > *This replaces the whole-develop test (`git diff --stat origin/develop HEAD` prints nothing).
    > Here the trees differ by design, so an empty diff would mean the withheld work shipped.*

11. Confirm the candidate carries the bump:

    ```
    git show <candidate-sha>:plugin/VERSION
    ```

    **Expected:** the new number — not the previous release's.
    **If not:** the bump never reached `develop`. Discard the candidate with
    `git worktree remove --force ../prawduct-candidate`, fix it at Phase 1 step 7, push, and start
    again from step 4.

> ⚠️ **IRREVERSIBLE — step 12 publishes to every installed consumer.**
> **Proceed only if:** step 8 passed, step 10's list held no unexplained hunk, and step 11 printed
> the new number.
> **Abort if:** any of those disagrees, or you are unsure → stop. Nothing on `origin` has moved yet,
> so aborting costs only the time to redo steps 4–11.
> **Recovery after this point:** none. Repos that have re-resolved `main` keep what they got.
> Recovery is forward-only: fix on `develop`, bump the version again, and run the release again.

12. Publish by ref:

    ```
    git push origin <candidate-sha>:refs/heads/main
    ```

    **Expected:** a line ending `-> main`.

    > *Why by ref rather than checking `main` out: `main` is checked out in a sibling worktree, where
    > `git checkout main` cannot run at all, and moving the ref under it would leave that worktree's
    > index inconsistent with its HEAD. Pushing by ref touches no other worktree.*

13. Remove the candidate worktree:

    ```
    git worktree remove ../prawduct-candidate
    ```

    **Expected:** no output. `git worktree list` no longer shows it.

    > *`<candidate-sha>` is still needed at step 15 — it is a value you wrote down, not
    > something the worktree holds. Keep it.*

14. Extract the notes — **and edit them before publishing**:

    ```
    tail -n +3 .prawduct/releases/vX.Y.Z.md > /tmp/notes-vX.Y.Z.md   # the section without its heading
    ```

    **Expected:** a file whose first line is the release headline. `.prawduct/releases/vX.Y.Z.md`
    is the section the cut wrote, so it holds exactly what `plugin/CHANGELOG.md` received.

    > *Why the whole section and not just the headline: `plugin/CHANGELOG.md` ships inside the
    > plugin, so the Releases page is its only public copy. A pushed tag lands on `/tags` and
    > nowhere else.*

    > ⚠️ **This is a pruned release. Open `/tmp/notes-vX.Y.Z.md` and delete every paragraph
    > describing withheld work or collateral.** The cut wrote notes only for the fragments it
    > shipped, but the headline was written against all of `develop`. Publishing them verbatim announces a feature that is not in the
    > tree.

    > *Take as long as this needs. No tag exists yet, so nothing is watching — which is the
    > point of doing the edit here. This step used to sit **after** the tag push, where the
    > minutes it takes were minutes of a dispatched `verify-release` job asking whether a
    > Release existed that you had not published yet.*

15. Publish, using the file you just edited. **This is also what creates the tag** —
    there is no separate `git tag`:

    ```
    gh release create vX.Y.Z --target <candidate-sha> \
      --title vX.Y.Z --notes-file /tmp/notes-vX.Y.Z.md
    ```

    **Expected:** one line — the release URL, ending `/releases/tag/vX.Y.Z`.
    **If it reports the tag already exists:** something tagged ahead of this step. Confirm
    `git rev-parse vX.Y.Z` is `<candidate-sha>`, then re-run without `--target`.

    > *Why the Release creates the tag rather than a `git tag && git push` before it:
    > `verify-release.yml` fires on the tag push and one of the three things it checks is
    > whether a Release exists. Tag first and the job is dispatched before the fact it checks
    > becomes true — a race the whole-develop path won by 9 seconds at v3.2.4, and this path
    > would have lost outright, because the tag push used to come first and step 14's hand-edit
    > sat in the middle of the window. One call creates both, so no instant exists at which the
    > tag is there without its Release.*

16. Bring the tag back locally, and run the check both ways:

    ```
    git fetch origin --tags
    ./plugin/bin/prawduct-hook check-released vX.Y.Z
    gh workflow run verify-release.yml -f tag=vX.Y.Z
    ```

    **Expected:** the tag arrives in the fetch output, then `released: vX.Y.Z — 3 of 3
    verified`, then silence from the dispatch. Give the run ~30s and read it — it is a
    `Done when` item below:

    ```
    gh run list --workflow verify-release.yml --event workflow_dispatch --limit 1 \
      --json databaseId,status,conclusion,createdAt
    ```

    **Expected:** `"conclusion":"success"`, with a `createdAt` from the last few minutes.
    **If `createdAt` is old:** your dispatch has not registered yet and this is a *previous*
    dispatch — wait and re-run. Do not grade the release on it.

    > *`--event workflow_dispatch` names the run you just asked for. A tag-push run appearing
    > beside it is not an error, but it is a different run, and "newest" would let the two
    > trade places.*

    > *Why by hand: a tag created through the Releases API emits `create` and `release`
    > webhook events, not `push`, so nothing fires the workflow on this path. See the
    > same step in `cut-and-publish-a-plugin-release.md` (step 21) for the unverified
    > half of that claim.*

---

## Done when

- `git show origin/main:plugin/VERSION` prints the new number.
- `git ls-remote --tags origin` shows a line ending `refs/tags/vX.Y.Z`.
- `./plugin/bin/prawduct-hook check-released vX.Y.Z` exits 0. **Exit 3 is not a pass** — a check
  could not run. (Repo-local on purpose: the *installed* plugin is the previous release, which
  does not carry this subcommand.)
- The `verify-release` workflow run dispatched at step 16 is green
  (`gh run list --workflow verify-release.yml --limit 1`) — the same check, run with a token, on
  the release nobody verified by hand. It publishes nothing: the pruned-release hazard below is a
  human-read warning precisely because no automation touches the Release text. **A red run is a
  fact about the release, not a suspect workflow** — this job has been exercised both ways at
  v3.2.4, green against a real tag and red with a `not-released` verdict against a bogus one.
- **Your install does NOT hold the released plugin, and that is correct here.** The sibling runbook's
  install-sha check has no pruned equivalent — do not run it and do not import it.

  Why it cannot exist on this path: the marketplace source is `./plugin`, resolved from whatever the
  **primary worktree** has checked out, and this procedure deliberately never checks `main` out
  there (step 12 pushes by ref precisely to avoid it). Meanwhile step 6 builds the candidate by a
  classified `--3way` apply, so `main`'s tree is *deliberately unlike* `develop`'s — the very next
  bullet requires `git diff --stat origin/main origin/develop` to be **non-empty**. A correct install
  therefore holds `develop`'s plugin and the release holds the pruned one, and they differ **by
  construction, in exactly the withheld work**. Comparing them and following the mismatch into the
  sibling's case (2)/(3) triage would delete the cache of a perfectly correct install — the same
  false-remedy loop #646 removed next door.

  What you can check instead, and what it means:

  ```
  # Is my install current with what I have checked out? (Not a fact about the release.)
  echo "worktree:  $(git rev-parse HEAD:plugin)"
  echo "installed: $(git rev-parse "$(python3 -c "import json,os,pathlib;p=pathlib.Path(os.environ.get('CLAUDE_CONFIG_DIR','~/.claude')).expanduser()/'plugins/installed_plugins.json';print(json.loads(p.read_text())['plugins']['prawduct@prawduct'][0]['gitCommitSha'])"):plugin")"
  ```

  A difference here means your cache is stale relative to your own checkout — start a new session.
  It says nothing about whether the release published correctly; `check-released` above is what
  grades that.

  > *v3.3.4 (#646) fixed the sibling's commit-vs-tree defect and, in the same pass, copied the fix
  > here — where the problem was never commit identity. Caught by the Critic before it shipped. The
  > lesson is narrow and worth keeping: a check copied into a runbook whose invariants differ is a
  > new defect wearing the old one's fix.*
- `git diff --stat origin/main origin/develop` is **non-empty**, and what it lists is the withheld
  work plus the collateral the classification table declares, nothing else. *Unlike a whole-develop promotion, an empty diff here
  means the withheld work shipped.*

## If this doesn't work

- **If a step doesn't match what you're seeing:** stop where you are. Everything before step 12 is
  undoable — `git worktree remove --force ../prawduct-candidate` and nothing on `origin` has moved.
  A step that doesn't make sense is a defect in this document, not in you.
- **Escalate to:** this repo has one maintainer, so escalating means stopping — leave `develop` as it
  is and come back to it. An unfinished release is invisible to consumers.
- **Act immediately if:** you pushed `main` and then found something wrong. Consumers pick `main` up
  at their next session start, so the fix is a new release with a higher version — a revert without a
  version bump does not ship.
