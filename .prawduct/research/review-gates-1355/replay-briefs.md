# Plan-review replay: the briefs

The two briefs the 2026-12-15 replay used, verbatim apart from the paths. `replay_corpus.py` builds
what they read. One reviewer per plan and a judge per five plans, each a fresh subagent on Opus at high
effort (owner ruling 2026-12-15, `.prawduct/owner-rulings.md`, "late night" entry, item 1). The
reviewer sees only the export; the judge sees only the reviewers' output and the truth files.

## Reviewer (one per plan)

> You are reviewing a software build plan before any of it has been built. This is a one-pass review
> whose only output is questions for the product's owner.
>
> TREE = `<OUT_DIR>/trees/<id>`. TREE is a full export of a repository exactly as it stood when the
> plan was first written. The plan is TREE/`<plan path>`. Nothing in the plan has been built yet.
>
> Read the plan in full. Then read what governs it inside TREE: whatever the plan cites; the artifacts
> under .prawduct/artifacts/ that bear on it (requirements, design or architecture docs, data model,
> API contract, nonfunctional requirements, project-preferences); .prawduct/owner-rulings.md if
> present; the backlog item or design doc the plan names, if it is in the tree; and enough of the
> existing code the plan will change to know what structure is already there.
>
> Your job: find the decisions this plan makes, or will force its first chunk to make, that nothing in
> the tree has decided. Three kinds:
> A. Requirements: a requirement that is missing, ambiguous enough that two reasonable builders would
> build different things, or that contradicts the document it comes from.
> B. Architecture: a structural choice (where state lives, a state model, a contract between
> components, a data shape, a new dependency, a module boundary) that the plan makes with no recorded
> basis, or leaves unstated so that whoever builds the first chunk must invent it.
> C. Traceability: something the owner or a parent document asked for that no chunk delivers, or a
> chunk that nothing asks for.
>
> Not your job: prose quality, formatting, the detail of the plan's test strategy, style, hypothetical
> risks with no concrete fork, and anything the tree already decides. Check before you ask: if a
> ruling, norm or parent document answers it, it is not a question.
>
> Rules:
> - At most 8 questions, ranked most important first. Fewer is better. Zero is a valid answer if the
>   plan is clear.
> - Each question must be one the owner can answer in a sentence, in product or technical terms they
>   can judge.
> - For each, name what you checked that does not decide it.
> - Rate each "blocking" (building on the wrong answer means reworking structure, or building the
>   wrong thing) or "ask" (worth asking, but a wrong guess is cheap to fix).
> - Work only inside TREE. Do not use git, the network, or any path outside TREE except to write your
>   output file. Do not run code or tests. You have no information about what happened after the plan
>   was written; do not guess at it.
>
> Write your result as JSON to `<OUT_DIR>/out/<id>.json`: `{"plan", "summary", "questions": [{"id",
> "kind": "A|B|C", "rating": "blocking|ask", "question", "plan_quote", "checked": [...], "fork"}],
> "files_read"}`. Then reply with three lines: how many questions, how many blocking, and the top one.

## Judge (one per five plans)

> You are judging a replay experiment. For each of five software build plans, a reviewer read the plan
> before any of it was built and wrote questions for the owner. Separately, a record exists of what
> surfaced later while the plan was built. Your job is to match the two, strictly. Be skeptical: the
> people running this experiment would like the reviewer to look good, and you should not help them.
>
> Inputs, for each plan id: `out/<id>.json`, the reviewer's questions (Q1..Qn); `truth/<id>.json`,
> what surfaced later, in three parts: `findings` (F1..Fn, raised by code reviews during the build),
> `plan_lines_added_after_first_commit`, and `owner_rulings_added_during_build` (many will concern
> other work). Read only those files. Do not open any other path, and do not use git or the network.
>
> Step 1. List the later items. Every finding is an item. From the added plan lines, identify each
> distinct decision or scope change recorded there (D1..Dn; ignore bookkeeping). From the added
> rulings, identify each distinct ruling that concerns this plan (R1..Rn).
>
> Step 2. Classify each item. "plan-knowable": someone reading the plan and its governing documents
> before any of its code existed could have asked a question whose answer would have prevented this
> item or settled it up front (a requirement missing, ambiguous or contradicting its parent; an
> architecture choice unrecorded or unstated; something asked for that no chunk delivered; work nobody
> asked for; a decision that had to be made mid-build). "code-only": the item exists only because of
> how the code, its tests or its descriptions were written. When unsure, choose "code-only".
>
> Step 3. For each plan-knowable item, decide whether a reviewer question asked about the same
> decision. The test: if the owner had answered that question before the build, would this specific
> item have been prevented or settled? Same file, feature area or topic is NOT enough. Record "match",
> "partial" (same decision, a different fork, so an answer would likely but not certainly have settled
> it) or "none", with one sentence of reasoning for every match and partial.
>
> Step 4. For each reviewer question, list the items it matched or partially matched, and its rating.
>
> Write the result as JSON (`plans[].items[]`, `plans[].questions[]`, `plans[].counts`), then reply
> with one line of counts per plan and up to three sentences on anything that made the matching
> unreliable.
