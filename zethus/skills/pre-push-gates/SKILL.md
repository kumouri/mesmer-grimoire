---
name: pre-push-gates
description: Run every lint, build and test gate CI would run, locally on the working tree, before pushing — and report the result honestly, where a skipped gate is not a passed gate. Uses run-local-gates for a PASS/FAIL table to paste into the PR. Also holds the procedure for bringing a stale branch up to date yourself (merge the base in, resolve conflicts, re-run the gates), used at both freshness checkpoints, and for working on it as it stands when the person says to skip that. Use before any push, before opening or updating a PR, or when asked "is this ready".
---

# Pre-push gates

> `<kit root>` is the folder holding Zethus's `scripts/` and `templates/`: the path announced at session start, else two folders above this skill's folder.

**Approval walls:** before every push and PR creation, ask with the question tool and wait; with no question tool, ask in chat and act on an explicit yes, never send the person to another session.
The push question names the branch, remote, commits going up and gate result; recommend
**Push** when green, and offer **Hold**. One answer covers one push, including retries.
Merging the base into the branch rewrites nothing, so it needs no ask of its own; the push after
it is an ordinary push. Where the branch's update is `"rebase"`
(`branchModel.updates`, else `branchModel.update`), ask before rebasing a published
branch, then ask separately before each force push, naming the remote commits it replaces. This
overrides automatic push/rebase instructions below, including CI fixes, stack updates and
`pr-later` backups. Follow [the approval procedure](../../docs/outbound-approval.md).

CI's job is to show that a different machine agrees with yours. It shouldn't be where you first
find out a gate is red. Every red found in CI after a push costs a round trip that a local run
would have saved, and it tells the reviewer the author didn't check.

## Procedure

Run this stage last, after [docs-sync-check](../docs-sync-check/SKILL.md) and immediately before
the push, so one full run covers everything you push, docs and spec edits included. If you edit
anything after it goes green, run it again.

That binds the final run, not an earlier one. An early run may overlap docs work when the gates
don't read docs ([why](../../docs/independent-work-runs-concurrently.md)), but it can only find a
red. The run that clears the push starts after the last edit, on the exact tree that is pushed.

0. **Check the base is fresh:** `python <kit root>/scripts/base-freshness.py`.
   Gates run on a stale base check a tree that won't be the one that merges, and the PR describes
   a diff against a base that has moved. Exit 1 (STALE) means bring the branch up to date
   **yourself**, now, with [the procedure below](#bring-a-stale-branch-up-to-date), then go on to
   step 1: by default a merge from the base, with no approval but the push's; never hand that work
   to the person. Exit 3 means the fetch
   failed and freshness is unknown, so don't treat the base as fresh: retry and diagnose it
   yourself ([when the fetch fails](#when-the-fetch-fails)). It is a stop only once what is left
   is something only the person can give, such as a credential or network access.

   **This is one of the change's two freshness checkpoints** — the other is Stage 0, when the
   branch is created or brought up to date. The stages in between don't check, because staleness
   costs nothing until a diff leaves the machine; that makes this run the one that catches a base
   which moved while you were building. If the person said to skip the update for this task, run
   it with `--as-is` instead ([work on it as it stands](#work-on-it-as-it-stands)).
1. **See what will run:** `python <kit root>/scripts/run-local-gates.py --list`.
   Gates come from `gates.steps` in `.github/zethus.config.json`, or else from the repo's build
   files (`package.json`, `Makefile`, `pyproject.toml`, Gradle, Maven, .NET, Go, Cargo). **Compare
   the list against the CI config** (a workflow, a Jenkinsfile, whatever the repo's CI runs). If CI
   runs a gate the list doesn't have, add it to `gates.steps` now. A local run that skips a CI gate
   is a partial run. The Phase -1 survey at Stage 0 runs the same list on the untouched base. It
   may reuse a cached survey; this run never does: every gate here runs fresh.
2. **Run them all:** `python <kit root>/scripts/run-local-gates.py`.
   The script checks the **working tree on disk**, uncommitted changes included, and its header
   says so. Commit after it goes green, not before, so what you push is what you checked.
3. **Read the verdict line, not just the table:**

   | Exit | Verdict | What you do |
   |---|---|---|
   | 0 | `GREEN — every gate ran and passed` | Prepare the push question; recommend Push, then wait. |
   | 1 | `RED — fix before pushing: …` | Fix it **in this phase**, with the smallest change that turns it green, even if the plan scheduled that gate's remediation for a later phase, and without asking first. Say in the phase's report that it was pulled forward and why. The failing gate's output tail is printed below the table. Don't push. |
   | 4 | `GREEN except gate(s) the approved plan lets stay red` | The person approved a `push-red` ruling for those gates in the spec's *Gate remediation* table. Ask before pushing, and say in the PR which gates are red and where the ruling is. |
   | 3 | `GREEN on what ran, but N gate(s) NOT checked` | A `SKIP` gate: install the missing toolchain yourself (the repo's wrapper, its version manager, or the package manager) and re-run. A `MANUAL` gate: the script ran its command and printed the output; judge that output against the gate's `expect` yourself and give your verdict, with the output, in the PR's *Evidence*. Only a gate this machine really can't run goes under *What was not checked*, with why. |
   | 2 | No gates found / usage error | Configure `gates.steps` yourself, starting from the CI workflow's steps. No gates is not a green run. |

4. **Paste the table into the PR's *Evidence* section,** unedited.
5. **Phase -1 only:** before its push, run `python <kit root>/scripts/baseline-gates.py scope`. Exit
   1 means Phase -1 changed a file no pre-existing finding names, or a layout-only file beyond
   whitespace: move that change to Phase 0 (or name a file the fix truly needs with `--also`, and
   list it under *As built*), then re-run step 2. Paste its table into the PR's *Phase -1* section
   ([why](../../docs/phase-minus-one.md)).
6. **With `docs.localDir` set** ([local docs](../zethus-conduct/SKILL.md#local-docs)), run the docs
   checks with the leak scan: `python <kit root>/scripts/docs-pointer-check.py --local-leaks
   origin/<base>`. It fails when a line the branch adds, a commit message, or a link names a local
   spec or ADR. Fix each by saying what the doc decided instead of where it is (reword the commit
   if a message names one, before it is pushed), then re-run step 2.

A green verdict is progress, not a report to hand over and wait on. Next, in the same turn once the verdict lets you push: commit, push, and open the PR with
[zethus-pr-description](../zethus-pr-description/SKILL.md). In `pr-later` style: commit and push
the branch, open no PR, and paste the table into the phase's *As built* list in the spec instead
([zethus-pr-description](../zethus-pr-description/SKILL.md#in-pr-later-style-no-pr-until-the-person-asks)).

## Bring a stale branch up to date

Both freshness checkpoints use this: Stage 0 (Orient), before any work, and step 0 above, before
the push. A stale base is not built on or pushed unless the person said to work on the branch as it
stands ([below](#work-on-it-as-it-stands)), and catching the branch up is your job, not the
person's ([why](../../docs/base-freshness-cadence.md#amendment-2026-12-09-merge-the-base-in-and-skip-the-update-when-asked)).
`base-freshness` has just fetched, so `origin/<base>` is current. `<base>` is this branch's own
base, the one the report names with its `why` line: the default base, or a long-lived parent from
`branchModel.bases` ([per-branch bases](../../docs/per-branch-bases.md)).

**How is a setting per branch, the same in every style:** `"merge"` or `"rebase"`. The branch's
`branchModel.updates` entry decides (a name or glob, resolved like `branchModel.bases`), else the
repository's `branchModel.update`, else `"merge"`. The report's `update` line names the one that
applied. Merge is the default because you can't see who has built on a branch: a merge leaves every
branch on top of it valid, a teammate's included, where a rebase makes each of them redo its own
([why](../../docs/base-freshness-cadence.md#amendment-2026-12-24-merge-or-rebase-per-branch-and-merge-by-default)).
A merge rewrites no history, so it needs no approval of its own and never a force push; the push
after it is an ordinary push.

1. **Keep uncommitted work safe.** `git stash push --include-untracked`, and `git stash pop` after
   the update. A pop that conflicts is resolved like any other conflict (step 3).
2. **Update, by `branchModel.update`:**

   | Update | Layout | What you run |
   |---|---|---|
   | `merge` (default) | one branch, any style | `git merge origin/<base>` on the branch: a merge commit. Nothing is rewritten |
   | `merge` | a stack of phase branches | Bottom-up: on the lowest phase branch `git merge origin/<base>`; then on each branch above it, `git merge <the branch below>`, the one you just updated. Push them bottom-up afterwards, each with its own push approval |
   | `rebase` | one branch | Ask first if it is published, naming the remote tips and commits that would be rewritten; no answer means no rebase. Then `git rebase origin/<base>`, or, when replaying commits one by one is the messier route, keep the old tip (`git branch <branch>-pre-rebase`), `git switch -C <branch> origin/<base>`, and `git cherry-pick <old merge-base>..<branch>-pre-rebase`; delete the kept tip once step 6 is green |
   | `rebase` | a stack of phase branches | Ask first, naming every published branch in the stack. Then, from the top of the stack, `git rebase --update-refs origin/<base>`, which moves every phase branch in one go |

   These report lines change these commands:

   - **`upstream`**, the branch's pushed copy. *Contained in HEAD*: a plain push. *Has N
     commit(s) pushed from elsewhere*: a teammate pushed to this shared branch, or you did from
     another checkout. Merge them in first, `git merge origin/<branch>`, then push plainly, in
     either mode. Never push over them, and never `git pull --rebase` (the approval hook holds it
     as a rebase): it rewrites this branch and replays the commits its merges brought in as copies.
     *Rewritten since the last push*: under `rebase`, the force push of step 7; under `merge`, which
     never rewrites, something else did (an amend, a reset). Ask the person, naming the remote
     commits a force push would replace, and offer to merge them back instead.
   - **`built on`** (under `rebase`): a `branchModel.bases` entry or a remote branch is built on this
     one, so rebasing it makes each of them redo its own. Name them in the rebase question and
     recommend merging this time.
   - **`merges`** (under `rebase`): the branch holds merge commits from earlier updates. A rebase
     drops them and keeps none of their conflict resolutions, so those conflicts can come back
     commit by commit: resolve them as the merges did (`git show --cc <merge>`), or merge instead.
   - **`onto`**: the base was rewritten since this branch forked from it (someone rebased it), or
     the branch was retargeted past a parent that merged away. Under `merge`, the merge brings the
     base in as it is now: where only the old and new copies of the same commits differ, keep the
     base's side. Under `rebase`, use the `git rebase --onto origin/<base> <commit>` it prints, so
     only this branch's own commits are replayed.
   - **`RETARGET`**: the parent has merged, so the base is now the next one up the chain. Update
     from that, retarget the PR to it (`gh pr edit --base <base>`; in `pr-later`, note it in the
     spec), and offer once to remove the stale `branchModel.bases` entry.
3. **Resolve conflicts yourself, keeping both sides' intent.** For each conflicted file, read what
   the base changed (`git log -p <old merge-base>..origin/<base> -- <file>`) and what this change
   does (its own commits, and the spec), then write the result that keeps both: the base's change
   and this change's behaviour. `git add` it, then `git merge --continue` (`git rebase --continue`
   under `rebase`). Most conflicts are of this kind: both sides edited nearby lines, or the base
   renamed or moved something the change touches. A merge shows each conflict once, against the
   whole branch, where a rebase can show the same one at every commit.
4. **Stop only for a conflict you can't decide.** That is one where the base changed the very
   behaviour this change edits, in a way the two can't both keep, and neither the spec nor the diff
   says which wins. Then:
   - Leave the merge clean and resumable, never half-applied. Stay paused with every other file
     resolved and staged and the undecided hunk's conflict markers intact, so `git merge --continue`
     (or `git rebase --continue`) finishes it once the person rules. Commit nothing partly
     resolved, build nothing on the paused tree, and push nothing. If the tree has to be usable
     meanwhile, `git merge --abort` (or `git rebase --abort`) returns the branch exactly to where it
     was.
   - Ask with the question tool: the file and the hunk (its line range), what the base did (commit
     id and subject), what this change does there, why the spec and the diff don't settle it, and
     your recommendation first. That is the stop-table row *a merge or rebase conflict needs a
     decision*.
5. **Confirm:** re-run `python <kit root>/scripts/base-freshness.py`. It must report FRESH. This is
   the same checkpoint finishing, not a third one.
6. **Re-run what the update made stale.** If work was already written (always at the pre-push
   checkpoint, and at Stage 0 when resuming a branch with commits of its own), run
   `run-local-gates` again on the updated tree: a green run from before the update cleared a tree
   that no longer exists. Take diffs, research notes and the PR body against the new merge-base,
   which after a merge is the base's tip, so `git diff origin/<base>...HEAD` is still only this
   change.
7. **Push as usual, and say what came in.** After a merge the branch's history only grew, so the
   push is a plain one, behind the ordinary push approval. A branch that updates by merge is never
   force-pushed by you: if a plain push is refused, the remote copy moved, so fetch, merge it in,
   and push again. The PR body says the base was merged in
   and which conflicts you resolved and how ([zethus-pr-description](../zethus-pr-description/SKILL.md)).
   Under `rebase`, a branch that was already pushed has been rewritten: ask for that specific force
   push, push it (each branch of a stack) with `git push --force-with-lease`, never a plain
   `--force`, and the PR body says it was rebased. In `pr-later` there is no PR: the note goes in
   the spec's *As built* list, and the working branch is pushed only if it was pushed before.

Then carry on where you were: at Stage 0, the next stage; here, step 1. A stale base stops the
turn in only two cases: exit 3 (the fetch failed, so there is nothing to update from), and a
conflict you can't decide (step 4). Under `rebase`, its approval walls stop it too. The number of
commits behind and a conflict you can resolve never do.

## Work on it as it stands

When the person says to skip the update for this task ("don't update the branch", "just do this
quickly", "work on it as is"), do the work on the branch as it stands, at both checkpoints:
`python <kit root>/scripts/base-freshness.py --as-is`. It exits 0, and when the branch is behind
it prints one `AS IS` line with how many commits (a branch that isn't behind reports FRESH as
usual). Say that line once and carry on. Their words are enough:
no second question, no reason asked for, no config edit, and no refusal. It holds for that task;
the next task checks as usual. The gates still run on the tree you push, and the PR body says the
branch was left behind its base, by how many commits, at the person's word.

## Keep a chain of bases in sync

With `branchModel.bases`, a child branch's base is a long-lived parent, and the parent's base is
the integration branch ([per-branch bases](../../docs/per-branch-bases.md)). Each link is kept
fresh at its own branch's checkpoints:

- **The child, against the parent's current tip.** That is the check above: the parent gaining
  commits makes the child STALE, and the child merges `origin/<parent>` in (under `rebase`, rebases
  onto it, with `--onto` when the report prints an `onto` line, because the parent was rewritten).
- **The parent, against the integration branch,** when the parent is the branch being worked on.
- **A `parent` line at the child's checkpoint** means the parent is behind its own base. It doesn't
  gate the child, and you don't sync the parent from the child's session unasked: it is a branch
  this change isn't on, and other work may be built on it. Name it in the phase report and the PR
  body, and offer once, with the question tool, to sync it now. Keep working on the child while the
  question is open.

Syncing a parent, when it is worked on or the person says to, is the same update as any branch:
`git merge origin/<its base>` on the parent, then a plain push. Nothing is rewritten, so branches
other people built on it are safe, and each child is behind its parent at its next checkpoint and
merges it in as usual: the commits each child was built on are still in the parent, so no child
needs `--onto` or a rewrite. Under `rebase`, and only for a parent that is yours alone:
`git rebase --update-refs origin/<its base>` from the top of the children checked out here, then
`git push --force-with-lease` for each branch, after the approvals above; a child not checked out
here prints `onto` at its next checkpoint and rebases with `--onto`. The gates run on the parent
after either kind of sync.

## When the fetch fails

`base-freshness` exit 3 means `git fetch` failed, so nothing is known about the base. Find out why
and fix what is yours before you stop, the same way you'd fix a red gate:

1. **Retry once.** A dropped connection or a timeout often clears on a second try.
2. **Read the error line it printed,** then check the remote: `git remote -v` names it, and
   `git ls-remote --heads <remote>` tries it without touching the checkout.
3. **Fix what you can:** a remote with another name (`--remote`, and offer to record it in
   config), a base branch that was renamed (`branchModel.base`, or its `branchModel.bases` entry), or a remote URL with a typo that
   the other remotes or the repo's docs settle. Re-run `base-freshness` after the fix.
4. **Stop only for what this machine can't give you,** and name exactly that one thing: a
   credential that is missing or rejected (a token, SSO or 2FA sign-in), or a network the person
   must join (a VPN, a proxy). Say what you tried. Don't build on the base, and don't use
   `--no-fetch` as a way round: the last fetch is not a fresh base.

## Rules

- **Every local gate is green before a phase pushes, whatever the phase plan says,** unless the
  signed-off spec records an approved `push-red` ruling for that gate
  ([why](../../docs/gate-remediation-in-the-plan.md)).
- **Never report a gate as passed if you didn't run it.** Write "not run", with the reason.
- **Don't weaken a gate to get green:** no skipped tests, loosened lint, or `--no-verify`. If a gate
  is wrong, fixing it is a separate decision for a person, recorded as an ADR.
- **A new gate starts report-only.** If you're adding a gate to the repo, clear the existing
  findings before making it blocking. A gate that is red on the day it lands gets switched off.
- **Pending CI is not green,** and neither is red CI that "looks unrelated". Neither one merges.
  Red CI on your own PR is yours to fix, like a red local gate
  ([zethus-pr-description](../zethus-pr-description/SKILL.md#step-4-read-ci-and-fix-a-red-check)):
  read the failing check's log, reproduce it locally, fix it, re-run the gates and push. What a
  person decides is only whether to merge, wait or waive.
