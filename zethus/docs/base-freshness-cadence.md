# Base freshness runs at two checkpoints, not at every stage

| Field | Value |
|---|---|
| Status | Accepted |
| Date | 2026-10-07 |
| Deciders | Ceryce Armstrong |
| Source | Ceryce's report of using the kit, 2026-10-07 |
| Enforced where | [`../com.github.copilot/agents/zethus.agent.md`](../com.github.copilot/agents/zethus.agent.md) ("Check the base at two points"), [`../copilot-instructions.md`](../copilot-instructions.md), [`../skills/pre-push-gates/SKILL.md`](../skills/pre-push-gates/SKILL.md) step 0 and *Bring a stale branch up to date*, `--merge-base-only` and the STALE message in [`../scripts/base-freshness.py`](../scripts/base-freshness.py), the stale-base refusal in [`../com.github.copilot/hooks/stop_guard.py`](../com.github.copilot/hooks/stop_guard.py), and the base-merge pass-through in [`../com.github.copilot/hooks/approval_guard.py`](../com.github.copilot/hooks/approval_guard.py) |
| Supersedes | the original cadence: `base-freshness.py` at the start of every stage, plus separately inside several skills |
| Superseded by | — |
| Amended | 2026-10-19: Docs moved before Gates, so the stages between the checkpoints are now 1–5 and 7 ([run each check once per phase](run-once-per-phase.md)). The two checkpoints are unchanged. 2026-11-10: the agent rebases a stale branch itself instead of asking the person to ([below](#amendment-2026-11-10-zethus-rebases-a-stale-branch-itself)). The two checkpoints, and that neither is skippable, are unchanged. 2026-11-19: each branch has its own base ([per-branch bases](per-branch-bases.md)); the two checkpoints run per branch, against that base, and `--base-for`, like `--merge-base-only`, never gates. 2026-12-09: a stale branch is brought up to date by merging the base in, not by rebasing, in every style (`branchModel.update`), and the person can skip the update for a task, which runs both checkpoints with `--as-is` ([below](#amendment-2026-12-09-merge-the-base-in-and-skip-the-update-when-asked)). 2026-12-24: merge or rebase is a setting per branch (`branchModel.updates`), merge stays the default for every branch, and the checks read a branch with merges, or one others push to, without ever planning a force push for it ([below](#amendment-2026-12-24-merge-or-rebase-per-branch-and-merge-by-default)). 2026-12-30: a lookup that follows a checkpoint reuses that checkpoint's fetch, and never another's ([below](#amendment-2026-12-30-a-lookup-at-a-checkpoint-reuses-its-fetch)). |

This repo keeps no `docs/adr/` of its own (`zethus/scripts/new-adr.py` writes ADRs into a
*consuming* project), so the kit's own decisions are recorded here, in ADR shape.

## Decision

Run the base-freshness gate at exactly two points in a change — Stage 0 (Orient) and immediately
before the push and PR (`pre-push-gates`) — and nowhere else. A stage that needs the merge-base to
diff against obtains it without a gate.

## Amendment: outbound approval walls

Every push, including a backup or CI fix, and every PR creation now waits for its own
question-tool approval. A published-branch rebase waits for approval before rewriting;
each subsequent force push waits for a separate explicit approval naming remote commits
replaced. These walls supersede automatic rebase/push instructions in this record. Since
2026-12-09 a stale branch is updated by a merge, which rewrites nothing and needs no approval of
its own; the rebase walls apply only where a branch's update is `"rebase"` (its
`branchModel.updates` entry, else `branchModel.update`, since 2026-12-24).
Phase advancement still follows the approved push and PR; `pr-later` retains its local
committed-and-green advance condition. See [the procedure](outbound-approval.md).

## Context

The gate was wired in at the start of **every** stage, and then again, independently, inside
`research-existing-code`, `implement-phase`, `pre-push-gates` and `zethus-pr-description`. With the
default `branchModel.maxBehind` of `0`, any one of those runs can stop work for a rebase.

Ceryce, reporting on using the kit (2026-10-07):

> "Zethus checks branch freshness WAAAAAAAAY too often. It does it at the beginning of every stage,
> sometimes it goes through all 7 stages in an hour, though."

Two facts in that sentence decide it. Seven stages can pass in an hour, so the gate fires roughly
every few minutes, on a base that moves at the speed of other people's merges — far slower. And a
check that stops the work has a cost of its own, paid every time it fires, whether or not anything
had moved.

What staleness actually costs is unchanged, and is why the gate exists at all: a stale base doesn't
look stale, every diff and measurement taken on one compares *branch drift* instead of the change,
and a PR cut from one can revert work that already landed. But that cost is only realised at two
moments — when the branch is **created or rebased** (everything downstream inherits the base chosen
here) and when a diff **leaves the machine** (the gates check a tree that must be the one that
merges; the PR body describes a diff against the base as it stands). Between those two, a base that
moves costs nothing yet: the next checkpoint catches it before any of it is published.

## Options considered

| Option | What it means | What it costs | |
|---|---|---|---|
| A — two checkpoints | Stage 0 and `pre-push-gates`; `--merge-base-only` for stages that just need a diff base | A base that moves mid-change is noticed at the gates, not the moment it moves — one rebase late in the change rather than one early | **Chosen** |
| B — keep every stage | No change | The reported friction: up to seven stop-the-work checks an hour, on a base that rarely moves that fast | |
| C — raise `maxBehind` | Leave the cadence, widen the tolerance to (say) 10 commits | Fires less often but weakens the gate everywhere, including at the push, which is the one place the count must be exact | |
| D — one checkpoint, at the push only | Drop the Stage 0 check too | Work gets built on a base that was never confirmed, so a rebase lands after the implementation instead of before it — the expensive order | |

## Consequences

- **Easier:** a change runs end to end with two freshness checks instead of seven-plus; stages 1–5
  and 7 never interrupt for a rebase.
- **Harder:** a base that moves while a phase is being built is now found at the gates. The rebase
  then happens with the work already written. This is the deliberate trade: it is one rebase, at a
  point where the branch has to be touched anyway, instead of a possible stop at every stage.
- **New obligations:**
  - `--merge-base-only` must stay non-gating (so must `--base-for`, since 2026-11-19). It prints
    the merge-base and exits 0 whatever the branch's freshness, and a failed fetch falls back to the last one rather than returning 3.
    Any stage that needs a diff base uses that mode, never the gating form.
  - The two checkpoints stay non-skippable. The agent's refusal table covers "skip the freshness
    check" at both; a tolerance remains a config decision (`branchModel.maxBehind`), recorded once.
    *Amended 2026-12-09:* the person can skip the update for a task; both checkpoints then run with
    `--as-is` and report how far behind the branch is ([below](#amendment-2026-12-09-merge-the-base-in-and-skip-the-update-when-asked)).
  - A new or rewritten skill must not add a third gate call. `tests/test_zethus.py` holds the
    cadence to the two checkpoints, so a third would land red rather than quietly accumulate.

## Why not the others

- **B — every stage:** the reported problem.
- **C — raise `maxBehind`:** trades precision for quiet in both directions. The push checkpoint
  needs the count exact.
- **D — push only:** gets the order wrong. A rebase before the work is cheap; after it is not.

## Revisit when

The gate stops catching anything at the push (meaning Stage 0 is sufficient in practice), or a
change routinely runs long enough that a base confirmed at Stage 0 is reliably stale by the gates —
in which case the right fix is a cheap non-blocking *notice* mid-change, not a third gate.

## Amendment, 2026-11-10: Zethus rebases a stale branch itself

| Field | Value |
|---|---|
| Status | Accepted |
| Deciders | Ceryce Armstrong |
| Source | Ceryce's report, paraphrased, 2026-11-10 |

**What was wrong.** At either checkpoint, a STALE result was a stop: the agent told the person how
many commits behind the branch was and asked them to rebase it, and `rebase` style said outright
that the person rebases. Ceryce's report, paraphrased: Zethus shouldn't break off its work to make
the person rebase the branch; when it notices the branch is behind its configured base, it should
fix that itself.

Bringing a branch up to date is mechanical work the agent can do and check: it has the fetch, the
diff, the spec and the gates. Handing it over cost a round trip at exactly the two points the
change is busiest, and at the pre-push checkpoint it stranded finished, green work behind a step
nobody needed to be asked for.

**Decision.** When `base-freshness` reports STALE, at Stage 0 or before the push and in either
branch style, the agent brings the branch up to date itself and carries on. The steps are in
[pre-push-gates, *Bring a stale branch up to date*](../skills/pre-push-gates/SKILL.md#bring-a-stale-branch-up-to-date):

- `branch-per-change`: rebase onto the freshly fetched `origin/<base>` (a stack from its top with
  `--update-refs`), or cut a fresh branch from it and move the work across when that is cleaner.
- `rebase`: `git rebase origin/<base>`, with `--update-refs` for anything stacked on it.
- Both: resolve conflicts keeping both sides' intent, re-run `base-freshness` until it is FRESH,
  re-run the gates if work was already written, push a rewritten branch with `--force-with-lease`,
  and say in the PR body that it was rebased.

It still stops in two cases, because a rebase can't settle them:

- **No answer (exit 3).** The fetch failed, so there is no known base to rebase onto. Since
  2026-11-10 that is a stop only after the agent has retried and diagnosed the fetch itself, and
  what is left is a credential or network access only the person has
  ([do the work yourself](do-the-work-yourself.md)).
- **A conflict that needs a decision the spec and diff can't make,** such as the base changing the
  very behaviour this change edits, incompatibly. It names the file, the hunk and why, and leaves
  the rebase paused cleanly at that commit (every other file resolved and staged, nothing partly
  resolved committed or pushed) or aborted, never half-applied.

*Superseded in part, 2026-12-09:* the update is now `git merge origin/<base>` in every style unless
`branchModel.update` is `"rebase"`, and the rebase steps above apply only then
([below](#amendment-2026-12-09-merge-the-base-in-and-skip-the-update-when-asked)), and the person
can skip the update for a task (`--as-is`), so "neither is skippable" below no longer holds. That
the agent does the update itself, and the two cases where it stops, are unchanged.

**What doesn't change.** The two checkpoints, and that neither is skippable. A stale base is still
never built on or pushed: what changed is who brings it up to date, not whether it is. The
re-run of `base-freshness` after the rebase finishes the same checkpoint; it is not a third one.

**Enforcement.** The STALE line `base-freshness.py` prints says what the agent is about to do, not
what a person should do. The `agentStop` hook refuses a stop whose `Why:` is a stale base, unless it
names a failed fetch or a conflict. `tests/test_zethus_self_rebase.py` holds the agent files, the
working agreement and the skills to it, including that no agent file asks the person to rebase.

**Kept small in the agent file on purpose.** The change to `zethus.agent.md` is four lines that
used to hand the rebase over: the stop-table row, the STALE row of the exit-code table, the
`rebase`-style Stage 0 bullet, and the refusal-table row. The procedure lives in the skill, the
script and this record, so a customized copy of the agent file can take the change by hand.

## Amendment, 2026-12-09: merge the base in, and skip the update when asked

| Field | Value |
|---|---|
| Status | Accepted |
| Deciders | Ceryce Armstrong |
| Source | Ceryce's request, paraphrased, 2026-12-09 |
| Enforced where | `branchModel.update`, the STALE plan and `--as-is` in [`../scripts/base-freshness.py`](../scripts/base-freshness.py); `base_merge()` in [`../com.github.copilot/hooks/approval_guard.py`](../com.github.copilot/hooks/approval_guard.py); `SKIP_UPDATE_RE` in [`../com.github.copilot/hooks/stop_guard.py`](../com.github.copilot/hooks/stop_guard.py); [pre-push-gates](../skills/pre-push-gates/SKILL.md#bring-a-stale-branch-up-to-date); the agent's freshness section; `tests/test_zethus_merge_update.py` |

**What was wrong.** Two kinds of friction, both at the checkpoints.

1. **Updating a branch meant rewriting it.** A stale branch was brought up to date by a rebase,
   which rewrites history. A published branch then needed a rewrite approval before the rebase
   and a separate force-push approval after it, at each checkpoint where the base had moved, and a
   stack needed them for every branch in it. The approval hook had to recognise and hold rebases,
   and the run of fixes before this one (the hook refusing a rebase the person had approved, then
   refusing an approved push named by its checkout) came from that hook standing in ordinary work.
2. **The person couldn't say "leave it as it is".** For a quick task, catching the branch up could
   cost more than the task. The agent's refusal table declined exactly that request, and this
   record said neither checkpoint was skippable. Ceryce's request, paraphrased: Zethus should
   update a branch by merging instead of rebasing, and when she says to skip the update for
   something quick, it should just do the work on the branch as it is.

**Decision.**

- **Merge, not rebase, by default, in every style.** A stale branch is brought up to date with
  `git merge origin/<base>`: a merge commit, nothing rewritten. How a branch is updated is a key of
  its own, `branchModel.update`: `"merge"` (default) or `"rebase"`. `branchModel.style` lays out
  branches and PRs, and no longer decides it, so an install whose config says `style: "rebase"` or
  `"pr-later"` and has no `update` key merges, with no config edit. Rebasing stays available as the
  explicit `update: "rebase"`, with its approval walls as before.
- **A stack updates bottom-up.** The lowest phase branch merges `origin/<base>`, and each branch
  above it merges the one below. Each is then pushed with its ordinary push approval.
- **Conflicts are resolved in the merge as they were in the rebase:** keep both sides' intent, and
  stop only for a hunk the spec and the diff can't decide, with the merge paused cleanly (the
  hunk's markers intact, everything else staged) or undone with `git merge --abort`. A merge shows
  each conflict once, against the whole branch, where a rebase could show it at every commit.
- **No approval for the merge.** Merging the base into the working branch neither rewrites nor
  publishes anything, so it is not an approval wall. The approval hook lets `git merge`, and its
  `--continue` and `--abort`, through without asking, in every command form it reads (bare,
  `git -C <repo>`, a leading `Set-Location`/`cd`), whatever a branch name or message in it says.
  The push after it is an ordinary push, held as every push is, and needs no force. "A merge" as
  an approval wall still means merging a PR, or merging into the base, and that wall is unchanged:
  a person merges PRs, and a merge into the base reaches anyone only through a push the hook holds.
- **The person can skip the update.** When they say so ("don't update the branch", "just do this
  quickly", "work on it as is"), the agent does the work on the branch as it stands, at both
  checkpoints, for that task: `base-freshness.py --as-is` prints one `AS IS` line with how many
  commits behind the branch is and exits 0, and the agent says that line and carries on. Their
  words are enough: no second question, no reason asked for, no config edit, no refusal. The
  refusal-table row and the "neither is skippable" rule are gone. The stop guard neither refuses a
  stop nor reminds the next prompt to update a branch the person said to leave as it stands.

**Diffs and reviews after a merge.** The merge-base is then the base's tip, so `git diff
origin/<base>...HEAD`, which every diff, research note and PR body already used, still shows only
this branch's change. A commit list leaves the merges out with `--no-merges`. A two-dot diff would
be wrong, and the PR skill says so. `baseline-gates.py scope`, which diffs from the commit Phase -1
surveyed, follows the branch's own first-parent history when it holds a merge, so files that came
in from the base aren't counted as Phase -1's.

**What it costs.** The branch's history is no longer linear: it carries merge commits from its
base, and the PR's commit list shows them. A team that wants a linear branch sets
`branchModel.update: "rebase"` and keeps the walls that come with it. A skipped update means the
gates and the PR describe a tree that is behind its base; the PR body says by how many commits, at
the person's word, so a reviewer sees it.

**What doesn't change.** The two checkpoints and their fetch; `--merge-base-only` and `--base-for`
never gating; a failed fetch is still a stop once diagnosed (under `--as-is` it reports as of the
last fetch instead, since there is nothing to wait for); the push and PR approval walls; and a
person merging PRs. Nothing in this amendment adds a refusal, a confirmation or a gate.

## Amendment, 2026-12-24: merge or rebase, per branch, and merge by default

| Field | Value |
|---|---|
| Status | Accepted |
| Deciders | Ceryce Armstrong |
| Source | Ceryce's request, paraphrased, 2026-12-24 |
| Enforced where | `branchModel.updates`, `update_for()`, `upstream_state()`, `pushed_elsewhere()` and the rebase plan's `built on` and `merges` lines in [`../scripts/base-freshness.py`](../scripts/base-freshness.py); `pull_rebases()` in [`../com.github.copilot/hooks/approval_guard.py`](../com.github.copilot/hooks/approval_guard.py); the stale-base text in [`../com.github.copilot/hooks/stop_guard.py`](../com.github.copilot/hooks/stop_guard.py); [pre-push-gates](../skills/pre-push-gates/SKILL.md#bring-a-stale-branch-up-to-date); [per-branch bases](per-branch-bases.md#how-each-branch-is-updated); the agent's freshness section; `tests/test_zethus_merge_first_class.py` |

**What was wrong.** Ceryce's request, paraphrased: she has come to prefer merging the base (the
integration branch, or another base) into most of her long-running branches over rebasing them.
A long-running branch tends to have other branches built on it: her own, stacked, and other
people's, branched from hers. Rebasing it sets off a cascade, since every branch on top has to be
rebased in turn, and the people who own those branches have to do it, or she does it for them.
Merging the base in leaves all of them valid. She asked for merge to be a first-class way to bring a
branch up to date with its base, beside rebase.

The 2026-12-09 amendment had already made a merge the default. Three things still fell short of
first-class:

1. **One setting for the whole repository.** `branchModel.update` chose merge or rebase for every
   branch at once. A team that wanted short throwaway branches rebased and long-lived ones merged
   couldn't say so.
2. **Checks that assumed only the author pushes to a branch.** The `upstream` line called any
   pushed copy that HEAD doesn't contain "rewritten since the last push" and planned a force push
   for it, under merge too. On a shared branch that is a teammate's push, and the force push it
   planned would delete their commits. The rebase plan didn't say that a rebase drops the merge
   commits earlier updates made, with their conflict resolutions, or that branches are built on
   the branch being rebased.
3. **`git pull --rebase` went through unheld.** On a branch holding merges from its base it
   replays the base's commits as copies onto the shared branch, and the push after it is a plain
   one, so no approval wall saw the rewrite.

**Decision.**

- **A setting per branch.** `branchModel.updates` maps a branch name or glob to `"merge"` or
  `"rebase"`, resolved by the same rules as `branchModel.bases`: an exact name beats a glob, the
  glob with the most literal characters wins, and a tie between different values is a usage error.
  A branch no entry matches uses `branchModel.update`, the repository's setting, and with neither
  it merges. The report's `update` line and `--base-for` name the setting that applied, and the
  run log records it.
- **Merge stays the default, for every branch.** Her reason holds for any branch that something
  is built on, and the kit can't see that reliably: a teammate's branch built on yours may not be
  pushed yet, and a stacked phase is built on the one below from the moment it is cut. Rebasing a
  branch nothing is built on saves a merge commit; rebasing one that has branches on it costs every
  one of them a rebase, someone else's included, a cascade that lands on people the kit never
  asked. A merge costs the same small thing either way: merge commits in the branch's history. So
  merge is the default that is never wrong for long-running, shared or stacked branches, and a
  branch that should stay linear opts in with an entry such as `"spike/*": "rebase"`.
- **Merge never force-pushes.** The `upstream` line now tells three cases apart. Contained in HEAD:
  a plain push. Commits *pushed from elsewhere* (on the remote copy, never held by this checkout's
  branch, read from its reflog): merge them in with `git merge <upstream>`, then a plain push, in
  either mode, and never push over them. Rewritten here (an amend, a reset or a rebase): under
  `"rebase"`, the force push that update brings, behind its approval; under `"merge"`, which never
  rewrites, the person decides, and the agent offers to merge the remote commits back instead.
- **Merge commits in history, check by check.** The behind count (`HEAD..<base>`) needs nothing:
  a merge brings the base's commits into HEAD. After a merge the merge-base is the base's tip, so
  the three-dot diff is still only the change, and `--no-merges` keeps commit lists to it; the
  `ahead` line now says how many of the branch's commits are merges. A parent that merged its own
  base in still holds its old tip, so the fork-point check doesn't read it as rewritten and its
  children print no `onto`; and it is not an ancestor of its base, so the retarget check doesn't
  read it as merged. `baseline-gates.py scope` already followed first-parent history. Under
  `"rebase"`, the STALE plan warns when the branch holds merge commits a rebase would drop.
- **A rebase names what is built on the branch.** Under `"rebase"` the STALE plan lists every
  `branchModel.bases` entry that names the branch as a base, and every remote branch holding its
  pushed tip, and the agent names them in the rebase question, recommending a merge this time.
- **`git pull --rebase` is a rebase.** The approval hook holds `--rebase`, `-r` and
  `--rebase=<anything but false>` on `git pull` as it holds `git rebase`. A bare `git pull` follows
  `pull.rebase` in git config, which the hook doesn't read; the kit brings in a teammate's pushes
  with `git merge <upstream>` instead.
- **Conflicts are resolved as before:** keep both sides' intent, and stop only for a hunk the spec
  and the diff can't decide, with the merge paused cleanly or aborted.

**Options considered.**

| Option | What it means | What it costs | |
|---|---|---|---|
| A — per-branch map, merge by default | `branchModel.updates` beside `branchModel.update` | One more key | **Chosen** |
| B — infer it: merge long-lived or shared branches, rebase the rest | No config | "Long-lived" and "shared" aren't visible to a checkout; a wrong guess rebases a branch someone built on, the expensive way round | Declined |
| C — a per-branch field inside `branchModel.bases` | One map for both | Changes the shape of a key teams already use, and a branch can want an update setting with no base entry | Declined |

**What it costs.** Seeing what is built on a branch is limited to evidence: a branch nobody has
pushed, or one built on a branch with no `bases` entry for it, isn't listed. A commit this checkout
never held reads as pushed from elsewhere even when it was yours from another checkout; the answer
there, merge it in, is right either way.

**What doesn't change.** The two checkpoints, `--as-is`, the push and PR approval walls, and
rebase with its walls wherever a branch's setting says `"rebase"`. Rebase stays fully supported.

## Amendment, 2026-12-30: a lookup at a checkpoint reuses its fetch

| Field | Value |
|---|---|
| Status | Accepted |
| Deciders | Ceryce Armstrong |
| Source | Ceryce's ruling on a measurement of gate overlap, 2026-12-30 ([check-cost, question 6](check-cost.md#decisions)) |
| Enforced where | `--reuse-fetch`, `forget_checkpoint`, `remember_checkpoint` and `reusable_checkpoint` in [`../scripts/base-freshness.py`](../scripts/base-freshness.py), and `CHECKPOINT_MINUTES` in [`../scripts/_common.py`](../scripts/_common.py); the two lookups in [zethus-pr-description](../skills/zethus-pr-description/SKILL.md#step-1-diff-against-the-right-base); `tests/test_zethus_gate_overlap.py` |

**What was wrong.** A measurement found lookup-only runs (`--merge-base-only`, `--base-for`)
fetching on their own: 24 successful and 5 failed in 30 days on one install. Each lookup fetched
once per run, a stacked parent added a remote query, and the PR description's merge-base fallback
fetched again straight after pre-push had fetched.

**Decision.** A lookup that follows a checkpoint says so, with `--reuse-fetch`, and then uses the
base and merge-base that checkpoint's fetch produced, with no fetch and no remote query for a
parent the checkpoint already asked about. A checkpoint run leaves a file in the worktree's git
directory, and the lookup reuses it for at most 60 minutes. A checkpoint whose fetch failed, or
that didn't fetch, deletes it. The design is in
[check-cost §5.1](check-cost.md#51-a-lookup-at-a-checkpoint-reuses-that-checkpoints-fetch).

**What doesn't change.** Stage 0 and pre-push each keep their own fetch, and so does the run that
confirms a branch is FRESH after an update, since each is a gate. A fetch is never reused across
checkpoints, because that could miss remote changes: `--reuse-fetch` on a gating run is a usage
error, and a lookup without the flag fetches as it always did. `--merge-base-only` and
`--base-for` still never gate.
