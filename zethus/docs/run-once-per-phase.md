# Run each expensive check once per phase

| Field | Value |
|---|---|
| Status | Accepted |
| Date | 2026-10-19 |
| Deciders | Ceryce Armstrong |
| Source | Ceryce's ruling, 2026-10-19, on a read-only analysis of where the kit repeats work between stages |
| Enforced where | The stage table in [`../com.github.copilot/agents/zethus.agent.md`](../com.github.copilot/agents/zethus.agent.md); [`../skills/implement-phase/SKILL.md`](../skills/implement-phase/SKILL.md) (preconditions, *Done when*); [`../skills/test-plan/SKILL.md`](../skills/test-plan/SKILL.md) (*After implementing — verify*); [`../skills/pre-push-gates/SKILL.md`](../skills/pre-push-gates/SKILL.md); [`../skills/docs-sync-check/SKILL.md`](../skills/docs-sync-check/SKILL.md); [`../skills/zethus-pr-description/SKILL.md`](../skills/zethus-pr-description/SKILL.md) step 1; `tests/test_zethus.py` |
| Supersedes | the stage order Gates (5) → Docs (6), and the Stage 3 exit "tests exist and pass" |
| Superseded by | — |
| Amended | 2026-12-30: option B is reopened for Stage 0's `baseline-gates.py survey` only. `run-local-gates` and Stage 6 stay uncached ([below](#addendum-2026-12-30-stage-0s-survey-may-reuse-a-cached-result), with where it is enforced) |

## Decision

Run Docs before Gates, run the phase's tests once (in Stage 4), and fetch only where a fetch can
change what happens next.

## Context

An analysis of `develop` found the same checks running several times per phase over a tree that
had barely changed. Three repetitions came from the procedure itself:

1. **The full gate suite ran twice.** Gates was Stage 5 and Docs Stage 6. Docs edits the tree after
   the green run, and three standing rules then call for another full run before the push: run
   every gate before every push, commit after green so what you push is what you checked, and
   `pre-push-gates` is for "before opening or updating a PR". On a Maven or Gradle repo one extra
   `verify` costs minutes. The cause was the order, not the rules.
2. **The phase's tests ran up to four times before the gates.** Stage 3 exited on "tests exist and
   pass". Stage 4 checked "exists and passes" again on the same tree, and the mutation check ran a
   failing run and then a restored run. Each separate run pays for compiling and starting the test
   runner, and its raw output fills the context.
3. **The base was fetched three to five times.** The two freshness checkpoints (Stage 0 and
   pre-push) fetch, which [the cadence decision](base-freshness-cadence.md) requires.
   `implement-phase` also told the agent to fetch before every phase, including the first, whose
   branch Stage 0 had cut minutes earlier, and `zethus-pr-description` opened with "Fetch first",
   immediately after the pre-push check had fetched. Neither fetch could change anything: the PR
   skill forbids re-gating.

Ceryce ruled on 2026-10-19 to build these three, together with a coarser todo cadence
([plan update cadence](plan-update-cadence.md)), in one change.

## Addendum, 2026-12-30: Stage 0's survey may reuse a cached result

A measurement run on a real install found the Stage 0 survey (`baseline-gates.py survey`) repeated
on the same commit and gates, 10 times among the 45 runs that could be matched, at an average of
about 5 minutes a run. The repeats follow honest paths: two worktrees cut from one base, a new
session on the same branch, an incomplete survey re-run after a toolchain fix
([what each check costs](check-cost.md#assumptions-checked)).

Ceryce ruled on 2026-12-30, on a Telegram picker, to **cache the Stage 0 survey only**. A survey is
reused when every part of its key matches: the commit, the untracked files, the effective gate
list, the config bytes, the toolchain and the two scripts. It is reported as `CACHED, not re-run`
with the run it came from, and `--fresh` forces a run. Option B below stays declined for everything
else: `run-local-gates` keeps no cache, and Stage 6 runs every gate fresh on the exact tree that is
pushed.

Why the 2026-10-19 reasons don't bind the survey:

- **"A cached green isn't a run."** The survey proves nothing that is pushed. It describes the
  untouched base so the spec can plan Phase -1, and a reused result says so in its own words, so it
  is never reported as a run. The rule "never report a gate as passed if you didn't run it" still
  binds Stage 6 in full.
- **"SNAPSHOT dependencies make it impure."** They still do, and no key can see them cheaply. A
  cached survey is bounded by an age limit, by a per-gate opt-out for a gate that pulls moving
  dependencies, and by Stage 6, which never reads the cache.

**Enforced where.** Built in Phase 3 of [what each check costs](check-cost.md#phases):
[`../scripts/baseline-gates.py`](../scripts/baseline-gates.py) (`survey`'s lookup, store, `--fresh`
and `--cache-clear`, the `CACHED, not re-run` output, and `cached: true` in the record and the log);
the key from [`../scripts/_gate_inputs.py`](../scripts/_gate_inputs.py) (`survey_key`), the same
parts as the input fingerprint; the per-gate `"cache": false`, read by `gates_from_config` in
[`../scripts/run-local-gates.py`](../scripts/run-local-gates.py), which itself reads no cache; the
cached `None —` sentence in the two write-spec skills and both spec templates; `check-cost.py`'s
hit and miss counts; and `tests/test_zethus_survey_cache.py`, which also checks that
`run-local-gates` runs every gate after a cached survey.

## Options considered

| Option | What it means | What it costs | |
|---|---|---|---|
| A — reorder and de-duplicate | Docs becomes Stage 5 and Gates Stage 6, last before the PR. Stage 3 exits on "tests written and compiling". Stage 4 runs them once, mutation-checks the key test, and proves the restore with `git diff --quiet`. Stage 7 reuses the pre-push fetch; only a new phase branch fetches | Renumbers the stage table and every cross-reference to it | **Chosen** |
| B — cache gate results | `run-local-gates` reuses a green result keyed on the tree | A cached green isn't a run, which brushes against "never report a gate as passed if you didn't run it", and SNAPSHOT dependencies make it impure | Declined |
| C — do nothing | Keep the order and the runs | The second full suite and two to three extra test runs, every phase | |

## Consequences

- **Easier:** a phase runs the full gate suite once instead of twice, and its own tests once (plus
  the key test's mutated run) before that suite instead of up to four times. The gates are also
  *more* accurate: their one green run is on the exact tree that is pushed, docs included.
- **Harder:** anything edited after the gates go green sends the agent back to Stage 6. That was
  always true; the new order just makes it rare.
- **New obligations:**
  - Nothing that edits the tree may sit between Gates and the push. A new stage goes before Gates.
  - The two freshness checkpoints, the full-suite run and the sign-off stop are unchanged, and stay
    so: each has inputs that can change in between, so they protect rather than repeat.
  - The mutation check's restore is proven, not assumed: `git diff --quiet` must exit 0.
  - `tests/test_zethus.py` pins the stage order, the single-run wording and the absence of the PR
    skill's fetch, so a repetition creeping back lands red.

## Why not the others

- **B — cache gate results:** declined; a cache only hides the second run that A removes. Reopened
  on 2026-12-30 for Stage 0's survey alone, which pushes nothing
  ([addendum](#addendum-2026-12-30-stage-0s-survey-may-reuse-a-cached-result)).
- **C — do nothing:** the cost is paid on every phase of every change.
