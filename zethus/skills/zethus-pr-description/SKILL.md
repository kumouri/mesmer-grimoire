---
name: zethus-pr-description
description: Write a pull request description with evidence — what and why, linked spec and ADRs (or, with local docs, their decisions inline), the local gate table, tests and what they prove, what was NOT checked, deliberate deferrals, and decisions needed from the reviewer — diffed against the repo's real integration branch. Use when opening or updating a PR, or when asked to summarize a branch for review.
---

# PR description

> `<kit root>` is the folder holding Zethus's `scripts/` and `templates/`: the path announced at session start, else two folders above this skill's folder.

**Approval walls:** before every push and PR creation, ask with the question tool and wait; with no question tool, ask in chat and act on an explicit yes, never send the person to another session.
Merging the base into the branch rewrites nothing and needs no ask of its own. Where the branch's update is `"rebase"`
(`branchModel.updates`, else `branchModel.update`), ask before rebasing a published branch, then ask separately before
each force push, naming the remote commits it replaces. This overrides automatic push/rebase
instructions below, including CI fixes, stack updates and `pr-later` backups. Follow
[the approval procedure](../../docs/outbound-approval.md).

A good description lets the reviewer read the diff already knowing what to check. It carries the
evidence the author gathered, so the reviewer doesn't have to repeat it, and it says plainly what
wasn't checked.

## Step 1: diff against the right base

Work out this branch's base. Don't assume `main`, and don't assume the integration branch:

1. the `branchModel.bases` entry that matches this branch, most specific first: a child of a
   long-lived branch has that branch as its base ([per-branch bases](../../docs/per-branch-bases.md));
2. otherwise `branchModel.base`, the default base;
3. otherwise `develop`, if it exists;
4. otherwise the default branch (`git remote show origin`, the *HEAD branch* line).

`base-freshness` already resolved it at the gates, with its reason on the `why` line; reuse that.
`python <kit root>/scripts/base-freshness.py --base-for <branch> --reuse-fetch` prints it alone and
never gates.
If the gates printed `RETARGET`, the parent has merged and the base is the next one up: target the
PR there, and say in the body that it was retargeted and from what.

Read `git log --oneline --no-merges origin/<base>..HEAD` (`--no-merges` leaves out the merge
commits that brought the base in) and `git diff origin/<base>...HEAD`. The three-dot
diff is against the merge-base, so it describes *your* changes, not everything that landed on the
base since you branched. Never diff against a local `<base>`; it is only as fresh as your last pull.

**A stacked phase.** If this phase's branch is stacked on an earlier phase whose PR hasn't merged
(see [implement-phase](../implement-phase/SKILL.md)), the PR targets that phase's branch, so
describe `origin/<previous-phase>...HEAD` instead: this phase alone. Freshness is still measured
against `origin/<base>`.

**Reuse the fetch and the merge-base [pre-push-gates](../pre-push-gates/SKILL.md) just made.** Its
freshness check fetched and confirmed the base immediately before this stage, so `origin/<base>` is
already current; don't fetch again, and there is nothing here to re-gate. If you don't have that
merge-base to hand (a resumed session, say), ask for it alone:

```bash
python <kit root>/scripts/base-freshness.py --merge-base-only --reuse-fetch
```

That prints the merge-base and exits 0 whatever the branch's freshness, so it cannot stop this
stage. `--reuse-fetch` uses the fetch pre-push just made, when it is at most an hour old, instead
of fetching again; an older one, or none, and it fetches. Pass it only here, straight after the
gates: a lookup at any other stage fetches its own
([why](../../docs/base-freshness-cadence.md#amendment-2026-12-30-a-lookup-at-a-checkpoint-reuses-its-fetch)).
`git merge-base HEAD origin/<base>` gives the same commit. Don't run the gating form here:
freshness is checked at Stage 0 and at the gates, not at every stage.

**A branch brought up to date.** If you merged `origin/<base>` in at a freshness checkpoint
([pre-push-gates](../pre-push-gates/SKILL.md#bring-a-stale-branch-up-to-date)), nothing was
rewritten: the push is an ordinary one. In the PR body (under *What*), and in a PR comment if the
PR already exists, say that the base was merged in (`origin/<base>` at the new merge-base, short
SHA; for a chain, that `<base>` is the long-lived parent, or the base it was retargeted to), and
which conflicts the merge resolved and how. A merge commit's own diff shows only those
resolutions, which is where a reviewer looks for them.

**A rebased branch.** If `branchModel.update` is `"rebase"` and you rebased the branch, or
`base-freshness` reported the upstream as *rewritten since the last push* at the gates, the branch
has been rewritten. Ask for that specific force push, naming remote commits replaced; on approval,
push it with `git push --force-with-lease`, never a plain `--force`. Then, in the PR body (under
*What*), and in a PR comment if the PR already exists, say:

- that the branch was rebased, and onto what: `origin/<base>` at the new merge-base (short SHA),
  and, for a chain, that `<base>` is the long-lived parent, or the base it was retargeted to;
- whether the rebase changed anything beyond the base moving (conflicts resolved, commits dropped
  or reworded). If it did, say where; the approval covered the earlier commits.

**A branch left as it stands.** If the person said to skip the update and `base-freshness --as-is`
reported it behind, say in the PR body how many commits behind `origin/<base>` it was, at the
person's word.

Either way, recompute *Changes* and *Evidence* against the new merge-base. A body written before
the update describes a diff that no longer matches.

## Step 2: fill the template

Start from `<kit root>/templates/pr.md`:

- **What / Why:** one sentence, then two or three lines. Link the spec, and say which phase this
  PR is. *Requested by* names the person who asked, as they write their name: by default the
  person you work for (`<kit root>/scripts/identity.py`). Never a placeholder, never you.
- **With `docs.localDir` set** ([local docs](../zethus-conduct/SKILL.md#local-docs)), don't link
  or name the spec or any ADR: no path, file name or id. Write *Spec: kept locally*, then carry
  what a reviewer needs from it, inline. That means the problem in two or three lines, which phase
  this PR is, each decision the PR relies on as one sentence with the options it beat, and any gate
  ruling as its full row. A decision binds the team only once they can read it, and in local mode
  the body is where they read it.
- **Changes:** grouped by concern. Don't restate the diff line by line.
- **Evidence:** the `run-local-gates` table, pasted unedited; the tests added and what each
  proves; the mutation check; any measurement, with its source and timestamp.
- **Phase -1: what was already red:** in the Phase -1 PR only, the survey's table of what failed on
  the untouched base and the `baseline-gates.py scope` table, and that the planned change isn't in
  it ([why](../../docs/phase-minus-one.md)). Phase 0's PR, stacked on it, names it under *Stacked on*.
- **What was not checked:** gates that were skipped or manual, environments not exercised, and
  claims verified only by reading. Never drop this heading. Write "Nothing — every gate ran" if
  that's true.
- **Not in this PR (intentional)** and **Noticed but out of scope:** deferrals and `file:line`
  observations. These headings are shared with Amphion's `flag-or-fix`, which files its deferrals
  under them.
- **Decisions needed from the reviewer:** as options, with your recommendation first and marked
  **(Recommended)**.
- **Docs updated:** from [docs-sync-check](../docs-sync-check/SKILL.md).
- **AI assistance:** name the tool, and confirm the co-author trailer is on the commits, with the
  Zethus signature (`commits.signature`, unless set to `""`) just before it.

Delete any other heading that is empty.

## Step 3: open it — don't merge it

With `docs.localDir` set, write the body to a file first and run
`python <kit root>/scripts/docs-pointer-check.py --local-leaks origin/<base> --body-file <file>`. A
leak fails it: replace the name with what the doc decided, and re-run until it passes.

Ask for the exact push, wait, then push. Separately ask for PR creation, giving its title, base,
head and that it will not merge. Wait, then open the PR against this branch's base (step 1), or, for a stacked phase, against
the previous phase's branch; name that PR under *Stacked on*, since this one merges after it. **Don't merge it, even if you can.** A person merges, and only when CI is green on the exact
head commit they reviewed. If you push again after review, say so in a comment: the approval
covered the earlier commit. The push is what lets the next phase start; the merge is the team's to
schedule.

Next: an open PR is progress, not a place to stop. If the spec has another phase, start it in the same turn with
[implement-phase](../implement-phase/SKILL.md), stacked on this branch. If it has none, read CI
([step 4](#step-4-read-ci-and-fix-a-red-check)), then say the change is done and link the PR.

## In `pr-later` style: no PR until the person asks

If `branchModel.style` is `pr-later`, this stage opens **no PR**, and no draft PR as a stand-in
([why](../../docs/phase-advance-without-pr.md)). The repo is one where an open PR draws attention
before the team wants it. For each phase:

- **Push the working branch** as a backup once the pre-push gates are green, only after approval for that exact push. Pushing a branch opens nothing.
- **Write the body anyway, into the spec, not GitHub.** The phase's *As built* list carries what
  steps 1 and 2 would put in a PR: the deviations, the gate table, the tests and what they prove,
  what wasn't checked, and any merge from (or rebase onto) `origin/<base>`.
- **Next:** if the spec has another phase, start it in the same turn with
  [implement-phase](../implement-phase/SKILL.md), on the same branch. If it has none, the change is
  done for now: say so, name the branch and its tip, and offer to open the PR. Opening it is the
  person's call.

**When the person says to open it** (or changes `branchModel.style`), run
[pre-push-gates](../pre-push-gates/SKILL.md) on the tip, then follow steps 1 to 4 for **one** PR
against `<base>` that covers every phase committed so far. Build *Changes* and *Evidence* from each
phase's *As built* list, with the fresh gate table on top. Mark those phases `in review (PR #n)` in
the spec. Later phases push to that PR, as in `rebase` style; offer once, with the question tool,
to change `branchModel.style` to `rebase` in config.

## Step 4: read CI, and fix a red check

CI runs on what you pushed. A red check on your own PR is a gate that went red after the push, and
fixing it is your job, not the reviewer's.

- **Read the checks:** `gh pr checks <number>`, or the GitHub tool this session has. While they're
  pending, carry on with the next phase and read them again before your final stop. At the last
  phase, wait on them the way you wait on a background command (`gh pr checks <number> --watch`),
  up to the same bound.
- **A red check:** read the failing job's log (`gh run view <run-id> --log-failed`), reproduce it
  locally, and fix it on that phase's branch, then merge it up into each branch stacked
  above it, bottom-up (under `branchModel.update: "rebase"`: rebase them with `--update-refs`). Then re-run `run-local-gates`, push, and say in a PR comment what failed and
  what fixed it. If no local gate caught it, add the missing gate to `gates.steps` so the next run does.
- **A check you can't reproduce or fix after two tries** goes to the stuck-branch rule
  ([fresh-eyes-investigation](../fresh-eyes-investigation/SKILL.md)). It is not handed over as is.
- **Only the person decides** whether to merge, and whether to wait out or waive a check that is
  red or flaky. Present that with the evidence when it's the one thing left.
- **No `gh` and no GitHub tool:** say in the final stop that CI wasn't read, and why.

## Anti-patterns

- **Diffing against `main` in a repo that integrates on `develop`.** You'd describe every commit
  since the last release.
- **Diffing against a stale ref.** A local `develop`, or an `origin/develop` not fetched since the
  last update, puts other people's commits in your description, or hides the ones you merged in.
  So does a two-dot `git diff origin/<base>..HEAD` after a merge from the base: use three dots.
- **"All tests pass"** without saying which ones ran, where, and on what tree.
- **Hiding a judgment call in the diff.** If you decided something the spec didn't, it belongs
  under *Decisions needed*, or in an ADR.
