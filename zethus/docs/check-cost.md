# What each check costs: measure it, and stop paying twice

**Status:** SIGNED-OFF (all seven [questions](#questions-for-ceryce) ruled) · **Owner:** Ceryce Armstrong · **Date:** 2026-12-30 · **Related:**
[`run-once-per-phase.md`](run-once-per-phase.md), [`log-from-the-start.md`](log-from-the-start.md),
[`phase-minus-one.md`](phase-minus-one.md), [`session-review-guarantee.md`](session-review-guarantee.md),
[`base-freshness-cadence.md`](base-freshness-cadence.md), [`local-docs.md`](local-docs.md)

**Requested by:** Ceryce Armstrong · **Signed off:** Ceryce Armstrong, 2026-12-30 · **Written by:** Claude Code (AI agent)

> Every `file:line` below is cited at commit `641baec`, the tip of `develop` when this was written.
> This is a spec only: no code changes in this PR. The five decisions only Ceryce could make are
> [Questions for Ceryce](#questions-for-ceryce). She ruled on all five on 2026-12-30, each is
> recorded under [Decisions](#decisions), and the design is written to them.
> Phase 5 was added later on 2026-12-30, from a third measurement and a sixth ruling. Its facts
> (F28 to F35) are cited at commit `94fe325`, the top of the stack it is built on. A seventh
> ruling, on whether to keep Phase 5's stored gate list, came once its build was measured.

## The ask

Ceryce asked which parts of Zethus are overkill: which checks cost time without catching enough.
A measurement run on a real install, 2026-12-30, read Zethus's own logs
(`~/.copilot/zethus/logs/`) and ran `session-review.py`. On its results she chose to have the
fixes specced (2026-12-30). This spec covers five things:

1. A result cache for `baseline-gates.py survey`, and why the same commit was surveyed more than
   once.
2. `session-review.py`: why a scan of 31 sessions failed twice, why the reason wasn't seen, why a
   later full run couldn't read the newest sessions and lost definitions to its line limit, and
   time per stage (agent time and waiting time) in its report.
3. Duration and identifier logging for every check and guard, cheap enough to leave on.
4. Why `new-adr` shows 2,888 writes against `new-spec`'s 25, and whether ADR writing is slow.
5. How to re-measure, so the same measurement run after the fix shows the change.
6. Added later the same day (Phase 5): where gates and fetches overlap inside one push, from a
   third measurement. The fetch a checkpoint already made, the gate list already resolved, and a
   fingerprint of each gate's inputs so "the same command on the same input" can be counted.

## The problem, measured

**Table A, per-check cost**, from the measurement run (durations are approximate, because the logs
stamp whole seconds, F6):

| Check | Runs | Total min | Real catches / changes | Repeats on same commit | Min per catch |
|---|---|---|---|---|---|
| base-freshness | 210 | ~18.483 | 30 | unavailable | ~0.616 |
| baseline-gates | 72 | ~368.200 | 25 | 10 confirmed* | ~14.728 |
| docs-location | 1 | ~0.033 | 0 | unavailable | - |
| new-spec | 25 | unavailable | 25 writes | unavailable | - |
| new-adr | 2,888 | unavailable | 2,888 writes | unavailable | - |
| stop_guard | 511 | unavailable | 5 guard actions | unavailable | - |
| approval_guard | 26,541 | unavailable | 73 guard actions | unavailable | - |
| run-local-gates, docs-pointer-check, gate-remediation-check, overseer-gate | not observable in logs | | | | |

\*10 repeats among the 45 baseline-gates runs whose commit and gate commands both matched; the
other 27 runs lacked the identifiers to match.

**Table B**, agent minutes and waiting minutes per stage (Orient, Research, Spec, Sign-off wait,
Implement, Tests, Docs, Gates, PR), came out entirely *unavailable*. `session-review.py list`
showed 31 sessions, and both scans exited 1 with no report. The first was over the default limit
of 30. The second passed a limit of 31, and its refusal text was never seen. Even a report that
got written has no stage or waiting-time section (F17).

The run's own suggestions, which this spec takes up:

- **baseline-gates:** cache results, keyed on the commit, the effective gate configuration and the
  toolchain. A commit-only key would miss a config or toolchain change.
- **base-freshness:** keep both checkpoints. It is cheap, and it catches stale bases.
- **approval_guard:** can't be ranked without durations, and weakening its checks would risk
  losing approval protection. So it gets measured, not changed.

**A second measurement: a full session-review run on a real install, 2026-12-30.** Ceryce got
`session-review` to finish over 378 sessions. Its report, by the report's own fixed names:

| Sessions | Count |
|---|---|
| Read | 234 |
| Partly read | 33 |
| Could not read | 108 |
| No exchanges | 3 |

The *could not read* sessions are overwhelmingly the **newest**, Sessions 146 to 378. A long run
from 115 to 369 was read with a format that was not checked on a real session. So the reader is
failing on the current transcript format, and every count below leans toward old sessions (F26).
*Correction, Phase 1:* a scan numbers its sessions in list order, newest first, so Sessions 146 to
378 were the **oldest** of that scan, and the counts lean toward new sessions. See
[As built](#as-built), Phase 1. *Amendment, 2026-12-30:* the 108 include sessions with no
exchanges, counted as could not read by a reader bug, so the real unread share is unknown until
re-measured (the amendment under F26 in
[Design §2](#2-session-review-the-limit-the-lost-reason-and-time-per-stage)).

| Turns | Count | | Actions | Count |
|---|---|---|---|---|
| Ended with a reply | 2,055 | | Shell | 43,376 |
| Interrupted | 189 | | File read | 32,122 |
| No reply | 830 | | File edit | 12,007 |
| Ended mid-turn | 100 | | Search | 11,452 |
| | | | Web | 111 |
| | | | Other | 10,612 |

| Failure pattern | Count |
|---|---|
| Retried straight after its own error | 1,771 |
| Turn ended with no reply | 830 |
| Same failure in more than one session | 474 |
| Long stall | 384 |
| Files edited, nothing run after | 326 |
| Command failed at the parser | 232 |
| User corrected or interrupted the agent | 228 |
| Question answered with edits | 67 |
| Turn ended with a background command running | 34 |
| Change request answered with only talk | 20 |
| Claimed done after a failed command | 6 |
| Asked to stop or wait, kept acting | 3 |
| Run request with no command run | 2 |
| Flip-flopped between two edits | not seen |

Each pattern count is a lower bound, since 141 sessions were unread or only partly read. The
report also ended by saying it had been shortened to fit, with 13 patterns' definitions lost, and
told the reader to raise the line limit to see them (F27). The
commonest pattern, a retry straight after the agent's own error, is the churn Ceryce's reason for
[question 5](#decisions) describes, though the report counts it across all tools and doesn't split
out edits.

**A third measurement: where gates and fetches overlap, 2026-12-30.** Another agent read eight
log streams on a work install, over the 30 days to 2026-12-30 17:03. It reports counts only:

| Overlap | What it found | What this spec does |
|---|---|---|
| A gate run again after a logged pass on the same recorded commit | 28 gate executions, 33.5 min measured. Maven verify was 4 of those reruns and 26.3 of the minutes | Already covered by §1's survey cache (Phase 3), and these numbers corroborate it. A rerun that was a pre-push `run-local-gates` run stays uncached, by the 2026-10-19 ruling (F21). §5.3's fingerprint lets the next measurement tell the two kinds apart |
| The same command on the same input, baseline against pre-push | Not verifiable. The local runner logs timings with no fingerprint of the input (F33), and the approval log clips tool output | [§5.3](#53-an-input-fingerprint-on-every-gate-line): a fingerprint on every gate line |
| Duplicate fetches inside one push workflow | 24 successful and 5 failed fetches in lookup-only modes. They can't be attributed to one push | [§5.1](#51-a-lookup-at-a-checkpoint-reuses-that-checkpoints-fetch): a lookup that follows a checkpoint reuses its fetch |
| Gate discovery repeated without running gates | The remediation check, the pre-push listing and the gate run each resolve the gate list again (F32) | [§5.2](#52-one-resolved-gate-list-per-checkpoint): one resolved list, reused while nothing it depends on changed |

It raised two more ideas, which are not adopted ([Out of scope](#out-of-scope)): running only the
tests of affected modules, and carrying gate results from the baseline survey to pre-push.

The headline numbers this spec must move are in [Before and after](#before-and-after).

## What is true today

| # | Fact | Where (`file:line` @ `641baec`) | How verified |
|---|---|---|---|
| F1 | `survey` never reads an existing record. Every call runs every gate (`run_gate` per gate), then overwrites the record | `zethus/scripts/baseline-gates.py:207-312`, run loop `:240-254`, write `:266-269` | read |
| F2 | The record is per worktree: `git rev-parse --git-path zethus/baseline-gates.json` is under the worktree's own git directory, so a second worktree at the same commit can't see the first one's record | `baseline-gates.py:181-188`, docstring `:24-26` | read |
| F3 | Nothing in the kit calls `survey` except the agent, at Stage 0. No script or hook runs it. The stop guard only names `scope` in a refusal text | `zethus/agents/zethus.agent.md:213`; `zethus/copilot-instructions.md:76-78`; `zethus/docs/phase-minus-one.md:35-41`; `zethus/com.github.copilot/hooks/stop_guard.py:564` | `grep -rn baseline-gates zethus` |
| F4 | An incomplete survey (a gate SKIP or MANUAL, exit 3) tells the agent to install the missing toolchain and **re-run**, on the same commit | `baseline-gates.py:300-304`, `:310` | read |
| F5 | A survey logs the commit and branch (`tree: clean … at <head>`) and each gate's command. A `scope` run logs neither, and a refused survey (tracked changes) stops before the commit is logged. The repo is named only when `--repo` is passed | `baseline-gates.py:224`, `:241`; `:382-383`; `:218`; `:457` | read |
| F6 | Every log stamps whole seconds: `RunLog` lines, its run id, and both hooks' JSON rows | `zethus/scripts/_common.py:99`, `:112`; `zethus/com.github.copilot/hooks/approval_guard.py:760`; `stop_guard.py:777` | read |
| F7 | `run-local-gates` times each gate (`time.monotonic`) but keeps no run log; its per-gate seconds reach only the printed table. `docs-pointer-check`, `gate-remediation-check` and `overseer-gate` keep no run log either | `zethus/scripts/run-local-gates.py:268-291`, `:411-452`; no `RunLog` import in any of the four | `grep -n RunLog` over `zethus/scripts` |
| F8 | `approval_guard` runs on every `preToolUse`, every `postToolUse` and every `userPromptSubmitted`, and writes **two rows per run**: the event, then the decision. A line count is about twice the run count. No row has a duration | `zethus/com.github.copilot/hooks/hooks.json`; `approval_guard.py:789-812` | read |
| F9 | `stop_guard` runs on `userPromptSubmitted` and `agentStop` and writes one row per run (session, verdict, rule). No duration | `hooks.json`; `stop_guard.py:769-808` | read |
| F10 | `new-adr` and `new-spec` have no log of their own: they write to `identity.log`, two lines per successful ADR (`new-adr: <id>`, `new-adr: wrote …`), with no duration | `zethus/scripts/new-adr.py:111`, `:123`, `:131`; `new-spec.py:58`; `zethus/scripts/_identity.py:101-109` | read |
| F11 | `new-adr` cannot re-write an ADR: it refuses a path that exists, and `write_new` opens with `"x"`. Changing a decision is a new, superseding ADR | `new-adr.py:120-122`; `_common.py:433-439`; `zethus/skills/write-adr/SKILL.md` (*Changing a decision*) | read |
| F12 | Two test modules run `new-adr.py` as a subprocess with the real home and no `ZETHUS_IDENTITY_LOG`, so every test run appends to the real `~/.copilot/zethus/logs/identity.log` | `tests/test_zethus_lessons_capture.py:36-43`; `tests/test_mnemosyne_standards.py:63-70`, `:86-92` | read; measured (F13) |
| F13 | One run of those two modules, with a throwaway home, wrote **81 `new-adr` runs (162 lines), 19 distinct ids**, one id 24 times, each in its own temporary repo. Every one passes `--deciders`, so each logs `who decided: given explicitly` | the throwaway home's `identity.log` | ran it, 2026-12-30 |
| F14 | The whole suite, run module by module with one throwaway home, wrote only `identity.log` (255 lines) and one `approval-guard.log` row. No `baseline-gates`, `base-freshness` or `stop-guard` log | the same throwaway home | ran it, 2026-12-30 |
| F15 | An ADR write costs: the config read, identity resolution (config, then `git config`; `gh api user`, with an 8-second timeout, only when both give nothing), the template fill, two file writes, and a Mnemosyne candidate when that package is installed | `new-adr.py:111-136`; `_identity.py:56`, `:250-290`; `mnemosyne/src/mnemosyne/candidates.py:1221-1251` | read |
| F16 | `session-review`'s defaults are `listLimit` 30 and `maxSessions` 30. `--select all` picks every session found, not only the ones listed, so 31 sessions are over the limit and refused, exit 1 | `zethus/scripts/session-review.py:56`, `:1455-1456`, `:1487-1489` | read |
| F17 | `--limit` exists only on `list`; `scan` takes `--max-sessions`. The list's own footer says "raise --limit". `scan --select all --limit 31` is an argparse usage error, **exit 2**, not 1 | `session-review.py:1446`, `:1533`, `:1541` | ran it, 2026-12-30 |
| F18 | Every refusal and error goes to stderr only, and nothing to stdout. The catch-all prints one fixed sentence and withholds even the exception's type. The script keeps no run log | `session-review.py:1545-1560`; imports `:54` | read |
| F19 | The report has no stage and no waiting-time line. Its adapters do see each shell command's text in `action()` and keep only enums, integers and hashes, and each exchange keeps its start and end times | `session-review.py:148-178`, `:198-215`, `:1138` (`TEMPLATES`), `:1328-1359`; docstring `:15-16` | read |
| F20 | The guarantee says the script writes one file | `zethus/docs/session-review-guarantee.md:36` | read |
| F21 | On 2026-10-19 Ceryce declined caching gate results (option B), for two reasons: a cached green isn't a run, and SNAPSHOT dependencies make a cache impure | `zethus/docs/run-once-per-phase.md:47`, `:66-67` | read |
| F22 | A survey accepts untracked files and can't see ignored ones (`git status --porcelain`). Installed packages, build output and a local Maven repo are ignored or outside the repo, and gates depend on them | `baseline-gates.py:211-216` | read |
| F23 | `base-freshness` already logs its start, config, fetch result, verdict and exit, one flushed line each | `zethus/scripts/base-freshness.py:791-857` | read |
| F24 | The agent file has 167 characters left under its 28,000 budget (the plugin copy, 189) | `scripts/check_zethus_agent_budget.py`, run 2026-12-30 | ran it |
| F25 | Open PRs #105 and #106 (local docs, Phases 2 and 3) change `new-adr.py`, `new-spec.py`, `baseline-gates.py` and `run-local-gates.py`. #106 adds a commit, in the local docs repo, to every `new-adr` write | `git diff origin/develop...origin/feature/zethus-local-docs-phase3 --stat` | read |
| F26 | On a real install, `session-review` could not read 108 of 378 sessions, nearly all of them the newest as first read (the oldest, by list order: [As built](#as-built), Phase 1), and read a long run of others with a format not checked on a real session. The stores' formats were last checked in November 2026. *Amended 2026-12-30:* the 108 include sessions with no exchanges, miscounted by a reader bug fixed in Phase 1, so they don't show a format break by themselves | the second measurement ([above](#the-problem-measured)); `session-review-guarantee.md` (*Where sessions live*); the amendment under F26 in [Design §2](#2-session-review-the-limit-the-lost-reason-and-time-per-stage) | measured, 2026-12-30 |
| F27 | The same report, at the default line limit, dropped 13 patterns' definitions and said so only in its last line. A reader at the default limit gets counts without what they count | the second measurement ([above](#the-problem-measured)) | measured, 2026-12-30 |
| F28 | *(at `94fe325`)* `base-freshness` fetches once per run whenever fetching is on, in the lookup-only modes `--merge-base-only` and `--base-for` too. In those modes a failed fetch falls back to the last one | `zethus/scripts/base-freshness.py:817-833` | read |
| F29 | *(at `94fe325`)* With a stacked parent, a run that fetched also asks the remote whether each parent below the default base still exists (`git ls-remote`), one more round trip per link | `base-freshness.py:385-393`, `:432-434` | read |
| F30 | *(at `94fe325`)* The PR-description skill tells the agent to reuse pre-push's fetch. But its fallback, `--merge-base-only`, fetches again, and so does the `--base-for` it names for the base | `zethus/skills/zethus-pr-description/SKILL.md:31-32`, `:46-56` | read |
| F31 | *(at `94fe325`)* Stage 0's `--base-for` runs before Stage 0's gating run, to know what to cut the branch from. So it comes before the checkpoint's fetch, not after it | `zethus/agents/zethus.agent.md:38` | read |
| F32 | *(at `94fe325`)* Three scripts resolve the gate list on their own, each with config first and discovery second: `run-local-gates` (its `--list` and its run are separate invocations, pre-push steps 1 and 2), `baseline-gates survey`, and `gate-remediation-check` for its gate names | `zethus/scripts/run-local-gates.py:456-461`; `zethus/scripts/baseline-gates.py:228-232`; `zethus/scripts/gate-remediation-check.py:53-66`; `zethus/skills/pre-push-gates/SKILL.md:49-55` | read |
| F33 | *(at `94fe325`)* A gate's log line holds its name, status, seconds, exit code and command, and nothing about its input. The gate signature hashes the gate list and the timeout only. `check-cost.py` groups repeats by mode, commit and signature, so a run on a changed working tree at the same commit counts as a repeat | `run-local-gates.py:320-333`; `baseline-gates.py:248`; `zethus/scripts/check-cost.py:224-241` | read |
| F34 | *(at `94fe325`)* §1's survey cache is not built yet: `survey` still runs every gate, and the Phases row for Phase 3 has no PR. No code exists yet for the parts of §1's key | `baseline-gates.py:241-258`; [Phases](#phases) | read; `grep -n cache zethus/scripts/baseline-gates.py` finds nothing |
| F35 | *(at `94fe325`)* Discovery reads or tests for a fixed set of files at the repo root (`package.json`, the lock files, `Makefile`, `pyproject.toml`, `setup.py`, `setup.cfg`, `tox.ini`, `pytest.ini`, `conftest.py`, the ruff configs, the Gradle and Maven wrappers, `pom.xml`, `go.mod`, `Cargo.toml`), the root's `*.sln` and `*.csproj`, and whether `tests/` holds a `test*.py`. It also puts the running interpreter's path in a Python gate's command | `run-local-gates.py:167-237` | read |

**What this research did not cover.** The measured install's logs: they are not in this repo, and
this spec quotes only the measurement's numbers. Whether the Copilot CLI gives an agent's shell
command its session id in the environment (Phase 0 probes it). How the measurement counted
`approval_guard` and `new-adr` runs, as lines or as runs (F8, F10). The re-measure counts them
both ways. Which store and host version the second measurement's unread sessions came from: the
report doesn't say. Phase 1 adds `session-review.py census` to find out (F26).

## Assumptions checked

1. **That the 10 repeats were the agent ignoring its instructions.** The code allows four honest
   paths to a second survey of the same commit, and none of them needs a mistake:
   - two worktrees or branches cut from the same base commit (F2);
   - a new session on the same branch that starts Stage 0 again, since nothing reads the old
     record (F1);
   - an incomplete survey, which tells the agent to re-run (F4);
   - a shell timeout that kills a long survey, after which the agent runs it again.
   The fix has to work without the agent's memory, so it is a cache in the script, not a rule in
   the skill.
2. **That 2,888 ADR writes means ADRs being re-written.** `new-adr` can't re-write one (F11). But
   this repo's own tests write 81 ADRs into the real log per run, with the same id up to 24 times
   (F12, F13). In the log those look exactly like re-writes of one ADR. Wherever this suite runs
   on the measured machine, about 18 suite runs explain 2,888 lines (if lines were counted), or
   about 36 explain 2,888 runs. Real agent runs rarely pass `--deciders`, and the test runs all
   do, so the log can tell them apart (F13).
3. **That a cache contradicts the 2026-10-19 ruling.** It does, in part. That ruling was about
   `run-local-gates`, the run that proves a pushed tree (F21). Stage 0's survey describes the
   untouched base so the spec can plan Phase -1. Nothing is pushed on its word, and Stage 6 still
   runs every gate fresh. This changes **Design**: the cache is for `survey` only. Ceryce reopened
   the ruling for it, and for nothing else, on 2026-12-30 ([question 1](#decisions)). The
   reopening is recorded as an
   [addendum to `run-once-per-phase.md`](run-once-per-phase.md#addendum-2026-12-30-stage-0s-survey-may-reuse-a-cached-result).
4. **That session-review's second scan failed on its limit.** If `--limit 31` was passed to
   `scan`, argparse refused it with exit 2 (F17), not the exit 1 recorded. If `--max-sessions 31`
   was passed, the limit passed, and something later refused the scan: the report length, the
   output path, or the vocabulary check. Its reason went only to stderr (F18). The code can't say
   which, so the fix makes every refusal visible and logged, and the re-measure will show it.

## Design

### 1. A result cache for `baseline-gates.py survey`

**What a hit is.** A survey is reused only when every part of its key matches a stored result, and
that result is younger than the cache age: **24 hours by default, set by
`baselineGates.cacheHours`** ([question 2](#decisions)). The key is the SHA-256 of these parts, each
one logged:

| Part | Why it is in the key |
|---|---|
| `HEAD` commit | The tracked tree. A survey already refuses tracked changes (`baseline-gates.py:217-221`), so the commit is the whole tracked state |
| The untracked files: sorted names and sizes | A survey allows them (F22), and a gate can read one |
| The effective gate list: each gate's name, argv as run, expected exit code and source, plus `--timeout` | The same commit under a different `gates.steps`, or a newly discovered gate, is a different survey. The list is taken after config and discovery resolve (`baseline-gates.py:226-232`), so it is the gates that would actually run |
| The config file's bytes, hashed, or `none` | A key outside `gates.*` (such as `spec.dir`) can change what a gate does |
| The toolchain fingerprint: for each gate's executable, its resolved path, size and mtime (`shutil.which`, the way `run-local-gates` resolves it), plus the Python version | An upgraded JDK, Node or Maven on `PATH` changes results without a commit. Size and mtime cost one `stat` each, where `--version` would spawn a process per gate |
| `baseline-gates.py` and `run-local-gates.py`, hashed | A new finding shape or a changed runner makes an old record wrong |

**Not in the key, by design:** ignored files and state outside the repo (installed packages, a
local Maven repo, SNAPSHOT dependencies). That is F21's impurity. No key can see it cheaply. It is
bounded instead: by the 24-hour cache age, by a per-gate `"cache": false` in `gates.steps` for a gate known
to pull moving dependencies (such a gate always runs, and the rest may still hit), and by Stage 6,
which never uses the cache.

**Storage.** One JSON file per key, under the clone's **common** git directory:
`$(git rev-parse --git-common-dir)/zethus/baseline-cache/<key>.json`. Every worktree of a clone
shares it, which covers the commonest repeat (two worktrees at one base commit, F2). It is never
committed and goes away with the clone. A file holds the full survey record (`baseline-gates.py:258-265`),
plus the key's parts, the run id that produced it and the time it finished. The per-worktree record
stays as it is, since `scope` reads it. On a hit, `survey` writes the cached record there, marked
`"cached": true` with the source run id. Entries older than the cache age are deleted on the next
survey. Writes go through a temp file and a rename, so two concurrent surveys can't tear one.

**What is cached.** Green, red and incomplete results alike. A red survey's findings are as true
on a second look as on the first. An incomplete one (exit 3) is the exception: it is **not
reused**, because F4 re-runs it after a toolchain fix, and the fingerprint would usually catch that
anyway.

**How a hit is reported, so it is never taken for a run.** The exit code is the same as the
original survey's, so callers need nothing new. The output's first line, the spec sentence and the
log say *cached*:

```text
Phase -1: nothing to remediate — CACHED, not re-run: all 4 gate(s) were green on the untouched
base (641baec), surveyed 2026-12-30 11:02 by run 20261230T110215.123-4242 (key 3f9c…, 41 min old).
Write `None — every local gate was green on the untouched base (641baec), surveyed 2026-12-30
(cached result of run 20261230T110215.123-4242).` in the spec's Pre-existing gate failures section.
`--fresh` re-runs it.
```

A red hit prints the same table as the original, under a `CACHED, not re-run` heading. The record
and the log carry `cached: true`, the key and the source run. `write-spec-full`,
`write-spec-minimum` and both spec templates accept the cached form of the `None —` sentence
(`zethus/templates/spec-full.md:108`, `spec-minimum.md:50`).

**How to force a fresh run.** `survey --fresh` skips the lookup and replaces the entry.
`ZETHUS_BASELINE_CACHE=off`, or `baselineGates.cache: false` in config, turns the cache off.
`baselineGates.cacheHours` sets the age, 24 by default.
`survey --cache-clear` deletes every entry for the clone. A miss logs which part of the key
differed from the newest entry for the same commit, so "why did it re-run?" has an answer.

**What it does not change.** `run-local-gates` stays uncached, and Stage 6 runs every gate fresh on
the pushed tree. That is the part of F21 that still holds. `scope` is unchanged.

### 2. `session-review`: the limit, the lost reason, and time per stage

**Why 31 sessions failed.** The first scan: `--select all` takes every session found (F16), 31
against a `maxSessions` of 30, so `cmd_scan` refused it at `session-review.py:1487-1489`. The
second: the list's footer names `--limit` (`:1446`), which is a `list` flag only (`:1533`). Passed
to `scan`, argparse rejects it, with exit 2 (F17). An exit of 1 means `--max-sessions 31` passed the
limit and a later check refused: the report's length (`:1511-1514`), the output path
(`:1493-1499`), the vocabulary check (`:1510`), or an internal error (`:1557-1560`). Each of those
prints only to stderr (F18), and stderr was lost on the way to the caller. The code alone can't
tell which one it was. The run log below records it from now on.

**Fixes:**

- **A refusal is never suppressed.** Each refusal gets a fixed code (`R1 too many sessions`,
  `R2 report too long`, `R3 path inside git`, `R4 file exists`, `R5 stale listing`,
  `R6 vocabulary check`, `R7 internal error`). It prints to **stdout and stderr**, as
  `session-review: refused (R1): …` with the flag that lifts it. A caller that keeps only one
  stream still sees it.
- **The internal error names its place, not its text:** the exception's type and the line in
  `session-review.py` where it was raised, both taken from the traceback's frames inside this
  script. Neither can hold transcript text, so the guarantee holds. The message stays withheld.
- **One flag name per meaning.** The list footer says how to list more (`--limit`) and how to scan
  more (`--max-sessions`). `scan --limit` stays a usage error, but its message names
  `--max-sessions`.
- **A run log, in fixed vocabulary** ([question 4](#decisions)):
  `~/.copilot/zethus/logs/session-review.log`, one line per step. It holds the subcommand, the
  counts (sessions found, selected and read), the limits used, the refusal code, the exit code and
  the duration. The same vocabulary check that guards the report checks every line before it is
  written. No title, handle, path or session text ever goes in. The guarantee changes from "writes
  one file" to one report plus this checked log, recorded as an
  [amendment to `session-review-guarantee.md`](session-review-guarantee.md#amendment-2026-12-30-one-report-plus-a-checked-run-log).

**The reader fails on the current transcript format (F26).** A report that leaves out most recent
sessions measures the past, and nothing on it says so loudly enough. It is fixed in Phase 1,
with the limit and the hidden refusal:

- **Support the current format, checked on a real session.** Phase 1 first finds which store and
  host version the unread sessions come from, without opening their contents. It then checks the adapter against a fixture from a throwaway session on that version, running an
  invented task, the way the November check was made (`session-review-guarantee.md`, *Where
  sessions live*). No session from real use is read. The fixture joins the canary test, and the
  store's row in that table gets the new version.
- **The unread share goes first.** The report's first line, in fixed text, gives sessions read,
  partly read, could not read and no exchanges, out of the total, with the share unread or partly
  read as a percentage. A second fixed line says when the unread sessions are mostly the newest,
  so a skew toward old sessions is never silent. The counts below those lines stay as they are.

**Amendment, 2026-12-30: the *could not read* count was inflated by a reader bug.** After the
measurement, Ceryce had the report's unread sessions looked into on the measured install, and that
found a bug: a session with no exchanges could be counted as *could not read*. The reader took a
file with no recognised row for a format it didn't know, and a file with nothing in it, or a VS
Code chat opened and never used (an empty `requests` list), has no recognised row. On a second
install every never-used VS Code chat had been counted that way. Phase 1 fixes it in
`read_session`: an adapter now counts every row it parsed (`Parsed.rows`), so a well-formed session
with zero exchanges is *no exchanges* in every store, and text that isn't JSON, or JSON in no shape
the reader knows, is still *could not read*. So:

- **The measured 108 are too high, and the 3 too low,** by an unknown number of no-exchange
  sessions. The real unread share is unknown until the scan is re-run on that install with the fix
  ([How to re-measure](#how-to-re-measure)), and the census there shows which store and version
  any sessions still unread come from.
- **The measurement no longer shows a format break by itself.** F26's claim that the reader fails
  on the current format rested on that count. The throwaway-session check of the current format
  stays: it is still the right guard against a format that drifts, whatever the count turns out to
  be.

**The line limit drops definitions (F27).** It is the same kind of fault as the hidden refusal:
the default quietly withholds what the reader needs, and says so only at the end. Fixed in Phase 1
too:

- **Every pattern that fires keeps its definition at the default limit.** Definitions go in a
  fixed appendix at the end of the report, one per pattern that fired, and the line limit never
  applies to that appendix. When the limit has to shorten the report, it cuts findings' detail
  rows, never a definition.
- **A shortened report says so first.** If anything was cut, a fixed line under the unread share
  says what was cut and which flag shows it, rather than a closing line alone.

**Time per stage, for Table B.** Stages are inferred from the scripts run, with no marker step
([question 3](#decisions)). The report gains one fixed
section, *Time by stage*: one row per stage with agent minutes, waiting minutes and the sessions
the stage was seen in.

- **Stage boundaries** come from the Zethus scripts the agent runs. `action()` already sees each
  shell command (F19). A new exact lookup, `STAGE`, maps a script name (and subcommand) to a stage
  enum, the way `CATEGORY` maps tool names: `base-freshness`, `identity.py` and `baseline-gates
  survey` start *Orient*; the first `new-spec` starts *Spec*; `docs-pointer-check` starts *Docs*;
  `run-local-gates` starts *Gates*; a shell command whose head is `gh` with `pr create` starts *PR*.
  The text is dropped there, as now. *Research* is Orient's end to Spec's start. *Implement* and
  *Tests* are told apart by a test runner in the command head (`pytest`, `unittest`, `mvn test`,
  `gradle test`, `npm test`, `go test`, `cargo test`, `dotnet test`).
- **Agent minutes** are the exchange's span, from its ask to its last event (`Exchange.start` to
  `Exchange.end`), credited to the stage in force at the time.
- **Waiting minutes** are the gap from an exchange's end to the next ask, credited to the stage
  the agent stopped in. *Sign-off wait* is the waiting time after the exchange that wrote the spec
  and before the next ask, when no implementation command has run yet.
- A session with no Zethus script in it shows as *no stage seen*, never as zero minutes. VS Code's
  store has no per-part timestamps (`session-review-guarantee.md:82`), so its sessions count as
  *time unknown*.

The approximation is stated in the report itself, in a fixed line.

### 3. Duration and identifier logging for every check and guard

**One shape for every script's run log** (`_common.RunLog`, used by all of them):

- Timestamps to the millisecond (`isoformat(timespec="milliseconds")`), and the run id with
  milliseconds too (F6).
- A `start` line carrying the identifiers a repeat is detected by: the script and mode; `repo` and
  `worktree`, each a 12-character hash of its resolved root (the path itself stays out of the
  log); the `HEAD` commit; the branch; and `session` when the host gives one ([Phase 0
  probe](#phase-0-probe-does-a-shell-command-know-its-session)).
- An `exit <code> in <seconds>s` line from `time.perf_counter()`, taken when the log opens. A
  crash logs its traceback and its elapsed time.
- Step timings where a step is worth seeing: each gate's seconds, the fetch, identity resolution,
  the capture candidate.

**Per script:**

| Script or hook | Today | Adds |
|---|---|---|
| `run-local-gates` | no log (F7) | `run-local-gates.log`: config source, each gate's argv, status, seconds and exit, the verdict and the waivers applied. The **gate command signature** (hash of the effective gate list, as in §1) goes on the start line, so a repeat on the same commit and the same gates can be counted |
| `docs-pointer-check`, `gate-remediation-check`, `overseer-gate` | no log (F7) | A log each: start, inputs (file counts, mode), verdict, exit, duration |
| `baseline-gates` | logs the commit only for a survey (F5) | Common start line for both modes, the cache key, `hit`/`miss` and the part that missed |
| `base-freshness` | logs start to exit (F23) | Common start line and duration only |
| `new-adr`, `new-spec` | two lines in `identity.log` (F10) | Their own `new-adr.log` and `new-spec.log`, with the identity lines of that run in the same file: start, id or path, the identity step's milliseconds and source, the write, the capture candidate's milliseconds, exit, duration. `identity.log` keeps `identity.py` and the hook |
| `stop_guard` | one row per run, whole seconds (F9) | `ts` to the millisecond, `ms` (handler time), and `run` (an id per invocation) |
| `approval_guard` | two rows per run, whole seconds (F8) | The same three fields on both rows, so the pair joins on `run`. It still logs the event before deciding, so a crash keeps the event (`approval_guard.py:790`). `ms` goes on the decision row. Nothing about its decisions changes |

**What a hook can't time itself:** starting the interpreter. Phase 0's benchmark measures it from
outside, as wall time per hook run, so the cost of the hooks as wired (two spawns per tool call,
F8) is known as a number, not a guess.

**The overhead, measured and small.** The log is an append of one flushed line. The budget: a
median of **2 ms or less** added per hook run and per script run, logging on against logging off,
over 50 runs each on the same machine. Phase 0 records the measured number in *As built*. Timing is
too noisy for a CI gate, so the test asserts the shape and the benchmark reports the number. Any
log still turns off with its `off` setting, as each does now.

**Tests stop writing the real logs.** `tests/__init__.py` points every `ZETHUS_*_LOG` variable
at one temporary folder for the whole run, before any module loads. Subprocesses inherit it. A
test that reads a log already sets its own path, and keeps doing so. A guard test then runs one
`new-adr` subprocess and asserts that the real home's `identity.log` and `new-adr.log` didn't
change. That ends F12.

### 4. `new-adr`'s 2,888 writes

**What triggers an ADR write:** only the agent running `new-adr.py`, at the write-adr skill's
step 1, when a decision is made or a spec question is answered
(`zethus/skills/write-adr/SKILL.md`; `zethus/copilot-instructions.md:201-202`;
`zethus/agents/zethus.agent.md:298`). No hook or other script calls it (F3's grep, for `new-adr`).

**Are they re-writes of one ADR?** Not by `new-adr`, which refuses an existing file (F11). The
count is very likely this repo's own test suite writing into the real log (F12, F13). Wherever the
suite runs on the measured machine, each run adds 81 ADR runs in throwaway repos, and the same id
appears up to 24 times. That is what the log shows as repeated writes of one ADR. Wherever it
doesn't run, the number needs another explanation, and the re-measure below separates the two.

**Why ADR writing feels slow: the edits after `new-adr`, and the ones that fail.** `new-adr` itself
is short (F15). It writes the template with only the header filled in. The agent then finishes the
ADR in its editor, in steps 2 to 8 of the skill: decision, context, options, consequences,
*Enforced where*, *Revisit when*, links, and for a superseding ADR an edit of the old record too.
Ceryce's own observation, in her ruling on [question 5](#decisions), paraphrased: the agent keeps
struggling to edit files, and ADRs most of all. It can't work out how to make an edit, an edit
doesn't land, a change rewrites the whole file instead of editing it, or a patch file fails to
apply. So the slowness she feels comes from those failed edits and their retries, not from
`new-adr`. Each edit also starts `approval_guard` twice (F8), so a retried edit costs its hook
starts again. `approval-guard.log` can count both today. Its `pre` rows hold the edit tool's
clipped arguments, including the path, and its `post` rows hold the clipped result, by session
(`approval_guard.py:769-786`).

**Fix:** the edits go, rather than getting faster. The agent composes the whole ADR and `new-adr`
writes it in one call, so no ADR file is ever edited after it is written.

1. **`new-adr --body-file <md>`** (Phase 4, built straight after Phase 0). The body file holds
   every section from *Decision* to *Revisit when*, composed whole by the agent. It is a new
   scratch file outside the repo, made with one create and never edited, or `-` for stdin. The
   header rows the template leaves for the agent today come from flags: `--source` and
   `--enforced-where`, beside the existing `--deciders`, `--status`, `--question-class` and
   `--option`.
2. **Validated before anything is written.** The body has every `##` heading of the ADR template
   (`zethus/templates/adr.md`), in the template's order. No section is empty or still holds the
   template's guidance text. The options table has exactly one row marked **Chosen**. No `{{…}}`
   placeholder is left, and `--source` and `--enforced-where` are given. A body that fails is
   refused with exit 2, and the error names each problem: the missing heading, the empty section,
   the count of **Chosen** rows. Nothing is written, so the ADR path stays free and the fix is to
   re-create the body file whole and run the same command again.
3. **Never a half-written file.** The ADR is written to a temporary file beside it, then moved into
   place only if its name is still free (F11's refusal to overwrite stays). The index row and the
   capture candidate follow, in that order. A failure after the ADR is in place says which step
   failed, and the ADR on disk is whole. A refusal or a crash before then leaves no ADR file at all.
4. **A superseding ADR in the same call.** `--supersedes <id>` sets the old record's *Superseded
   by* and status, and updates both index rows, through the same temporary-file-and-rename. So
   *Changing a decision* in the skill needs no edit of an accepted ADR either.
5. **The skill's flow.** Steps 2 to 7 of `write-adr` become "compose the whole body, then run
   `new-adr --body-file` once". Step 8's links are edits of the spec and the PR, not of the ADR,
   and stay. Running `new-adr` with no `--body-file` still writes the template as today, so
   nothing else breaks, but the skill no longer uses it.
6. **Measured, so the change can be judged.** Phase 0 gives `new-adr` its own log with a duration
   and step timings. The re-measure counts, per ADR file, the edit calls on its path, the ones that
   failed or were retried, and whole-file overwrites ([How to re-measure](#how-to-re-measure)). The
   target is no edit on an ADR file after `new-adr` writes it.

PR #106 adds a commit in the local docs repo to every write (F25). The new log times that step too.

### 5. Gate overlap: one fetch per checkpoint, one gate list, an input fingerprint

The third measurement found work done twice inside one push ([above](#the-problem-measured)).
Ceryce ruled to spec all three fixes ([question 6](#decisions)). None of them changes a verdict,
an exit code or which gates run. The order below is the build order. The fingerprint comes first,
because it is logging, and logging is the first deliverable.

#### 5.3 An input fingerprint on every gate line

**What it is.** A 12-character hash of everything a gate's result can depend on that the kit can
see cheaply. Its parts are §1's key parts, so one module computes them for both,
`zethus/scripts/_gate_inputs.py`:

| Part | How it is taken | Why |
|---|---|---|
| Tree | `HEAD`'s tree id, plus a hash of `git diff --binary HEAD` when a tracked file changed | `run-local-gates` checks the working tree, not `HEAD` (its docstring), so the commit alone is not the input. A survey refuses tracked changes, so there the tree is the commit's |
| Untracked files | Their count, and a hash of their sorted names and sizes (`git ls-files --others --exclude-standard`) | §1's part: a gate can read an untracked file |
| Config | A hash of the config file's bytes, or `none` | §1's part. Any key can change what a gate does |
| Command | The gate's name, argv as configured, expected exit code, whether it is MANUAL, and the timeout | The effective command, as `gate_signature` has it, but per gate |
| Toolchain | The resolved executable's path, size and modification time, the way `run-local-gates` resolves it (`resolve`), and the Python version. The path is hashed in, never shown | §1's part. A new JDK, Node or Maven on `PATH` changes a result without a commit. A `stat` per gate, no process |

**Where it goes.** One line per run, before the first gate:
`inputs: tree=<12> untracked=<n>:<12> config=<12> python=<version>`, so a changed fingerprint
can be explained part by part. Then every gate's line ends with `input=<12>`: in
`run-local-gates.log`, and on `baseline-gates.log`'s result line for each gate. The survey record
gives each gate an `input` field. The parts are taken once per run, before any gate runs: they
are the input the run was given. A gate that writes an untracked file changes the next run's
input, which is true.

**Shared with §1.** Phase 3's cache key is these same parts, plus the gate signature and the hashes
of `baseline-gates.py` and `run-local-gates.py`, from the same module. Phase 3 is not built yet
(F34), so Phase 5 writes the module, and Phase 3 builds its key from it. The two can't drift.

**What it costs.** Two git calls for the tree (`rev-parse`, `diff`), one for the untracked files,
one `stat` per gate. That is about a tenth of a second on Windows (measured in
[As built](#as-built)), against gates that take seconds to minutes. `--list` computes none of
it, since it runs no gate.

**What it changes.** No gate decision: the fingerprint is written to logs and the record only, and
nothing reads it to decide anything. `check-cost.py` reads it to count gate executions on the
same input, and again after a pass, with their minutes
([How to re-measure](#how-to-re-measure), step 6).

#### 5.2 One resolved gate list per checkpoint

**One resolver.** `resolve_gates()` in `run-local-gates.py` resolves the list: config first, then
discovery, as today. `run-local-gates` (run and `--list`), `baseline-gates survey` and
`gate-remediation-check` all call it, rather than each resolving the list itself (F32).

**A list from config is not stored.** It is the config, which every script reads anyway, so there
is nothing to save, and a config edit is seen at once. The log says `gates: list from config`.

**A discovered list is reused while nothing it reads has changed.** Within one invocation it is
kept in memory. Across invocations it is stored in `<git dir>/zethus/gate-list.json` under the worktree's
git directory, the folder the survey record uses, so it is never committed. It is reused when its
key matches and it is at most **60 minutes** old, the same bound as a checkpoint's fetch
([5.1](#51-a-lookup-at-a-checkpoint-reuses-that-checkpoints-fetch)). The ruling allows reuse within
one invocation or checkpoint, and a checkpoint lasts about that long. The key is a hash of:

- every file discovery reads or tests for (F35): a file it reads by its content, a file it only
  tests for by whether it is there;
- the names of the root's `*.sln` and `*.csproj` files, and whether `tests/` holds a `test*.py`;
- the config file's bytes, or `none`. Adding `gates.steps` sends the list to config anyway, but a
  config change of any kind is a miss, so a newly required gate is never left out;
- `run-local-gates.py`'s own bytes, the interpreter's path and the OS family, since discovery puts
  the interpreter in a Python gate and picks a wrapper by OS.

A miss discovers again, replaces the entry, and logs which part differed. A hit logs
`gates: list reused from run <id> (<n>s old)`. `ZETHUS_GATE_LIST_REUSE=off` turns the reuse off.

**What it buys, honestly.** Discovery costs milliseconds, and checking the key costs nearly as
much, since it reads the same files. The gain is one list per checkpoint: the remediation check,
the listing and the run see the same gates by construction, and the log can count each reuse.
*As built* records the measured cost of a resolve and of a reuse. With that cost in hand, Ceryce
ruled to keep the stored list ([question 7](#decisions)).

**What it does not change.** The 2026-10-19 ruling stands: the pre-push gates run fresh, every
time (F21). A list says which gates run, never how they did.

#### 5.1 A lookup at a checkpoint reuses that checkpoint's fetch

**A checkpoint run always fetches.** `base-freshness` in its gating form, or with `--as-is`, is a
checkpoint: Stage 0 and pre-push, as `base-freshness-cadence.md` decided. That includes the run
that confirms a branch is FRESH after it was brought up to date: it is a gate, and it proves the
branch fresh against the remote as it is now. Nothing here makes a checkpoint skip its fetch, and
`--reuse-fetch` on one is a usage error.

**What a checkpoint leaves behind.** A checkpoint run whose fetch succeeded writes
`<git dir>/zethus/checkpoint-fetch.json` under the worktree's git directory: its run id and time, the
remote, the branch and `HEAD`, the base, its ref and that ref's commit, the merge-base, and each
parent's answer from `git ls-remote` (F29). The write goes through a temporary file and a rename.
A checkpoint run whose fetch failed, or that ran with `--no-fetch`, deletes the file. So the file
is always the latest checkpoint's, or absent, and an older checkpoint can never be reused in
place of a newer one.

**A follow-up lookup says so.** `--merge-base-only --reuse-fetch` and `--base-for <branch>
--reuse-fetch` are the lookups that follow a checkpoint. They reuse its fetch when the file
exists, names the same remote, and is at most 60 minutes old. Then:

- no `git fetch`. The fetched ref is already in the clone, put there by the checkpoint;
- no `git ls-remote` for a parent the file has an answer for. A parent it has none for, such as
  another branch's in `--base-for`, is asked as before;
- the merge-base is computed from `HEAD` and the fetched ref, a local git call. It is the
  checkpoint's merge-base, unless `HEAD` gained a merge since;
- the report adds `fetch    reused from this checkpoint's run <id>, <n> min ago`, and the log
  `fetch <remote>: reused from checkpoint run <id> (<n>s old)`.

When the file is missing, too old, or for another remote, the lookup fetches as it does today and
logs why it didn't reuse.

**Why a flag, not a guess.** A lookup between the two checkpoints, such as research's
`--merge-base-only`, must not reuse Stage 0's fetch: reuse across checkpoints is ruled out,
because it could miss remote changes. A script can't tell a follow-up from a mid-change lookup by
itself, but the skill step that follows a checkpoint can say so. So only that step passes the
flag: the PR description's base and merge-base lookups, which follow pre-push (F30). A lookup
without it is exactly as today.

**Why 60 minutes.** A checkpoint's follow-ups come during its own gate run and push question. A
slower follow-up fetches again, which costs one fetch and never gives a stale answer. And pre-push
always runs its own gating fetch first and replaces the file, so a pre-push lookup can only find
pre-push's fetch, or nothing.

**Not changed.** Stage 0's `--base-for` runs *before* Stage 0's gate (F31), so it is not a
follow-up, and it keeps its fetch. Folding it into the gate would mean changing the agent file,
which has no room (F24). The two checkpoints, `--as-is`, the fallback to the last fetch, and every
exit code are as before.

## Phases

Phase -1 is dropped: the untouched base is green ([below](#pre-existing-gate-failures)). Every
phase logs what it builds, in that script's run log. Phases that touch `new-adr.py`,
`new-spec.py`, `baseline-gates.py` or `run-local-gates.py` start after PRs #105 and #106 merge, or
merge them in first (F25).

| Phase | What | Behaviour change | Gated on | Verified by |
|---|---|---|---|---|
| 0, merged (PR #108) | Measurement before any fix. The tests stop writing the real logs (§3). `RunLog` gets milliseconds, identifiers and durations. Run logs are added to the four scripts that keep none (F7), and to `new-adr` and `new-spec`. Both hooks get `ts` to the millisecond, `ms` and `run`. A new report-only script, `check-cost.py`, reads every log and prints Table A ([How to re-measure](#how-to-re-measure)). The overhead benchmark and the session-id probe run, and their results go under *As built* | **None** beyond logs: no verdict, exit code or decision changes | Sign-off of this spec | Unit tests for each log line's shape; the guard test for F12; `check-cost.py` reproduces Table A's counts from a fixture log in today's format; the benchmark's number in *As built* |
| 1, merged (PR #110) | `session-review`: refusal codes on stdout and stderr, the internal error's type and line, flag names in the hints, the fixed-vocabulary run log (question 4), and the guarantee doc's layers 4 and 6 rewritten to match its amendment. The reader supports the current transcript format, checked on a throwaway session's fixture, and the report states its unread share first (F26). Every fired pattern's definition is kept in an appendix the line limit never cuts (F27) | A refusal is seen where it was lost. Recent sessions are read, and an unread share is stated. No definition is dropped at the default limit. The exit codes are unchanged | Phase 0 pushed | The tests in [Test plan](#test-plan); a scan of 31 fixture sessions shows R1 on stdout and in the log |
| 2, merged (PR #113) | `session-review`: the *Time by stage* section, stages inferred from the scripts run (question 3) | The report gains a section | Phase 1 pushed | Fixture sessions with known script calls and gaps give known minutes per stage; the vocabulary check passes |
| 3, in review (PR #114) | `baseline-gates survey`: the cache (questions 1 and 2), `--fresh`, `--cache-clear`, the config switch, and the cached `None —` sentence in the spec skills and templates. The addendum to `run-once-per-phase.md` that records question 1 is written in this PR; this phase fills in where it is enforced | A repeated survey with the same key is reported as cached and not re-run | Phase 0 pushed (it needs the log's key fields) | The tests below; `check-cost.py` shows hits and misses |
| 4, merged (PR #109) | `new-adr --body-file`, `--source`, `--enforced-where` and `--supersedes`, with validation before any write and no half-written file (§4); the write-adr skill's steps 2 to 7 become one composed body and one call (question 5). Built straight after Phase 0, before Phases 1 to 3, and not gated on the re-measure | An ADR, and a superseding one, is written whole in one call; no ADR file is edited afterwards | Phase 0 pushed | The tests in [Test plan](#test-plan); the re-measure's ADR rows |
| 5, merged (PR #111) | Gate overlap (§5, question 6), in this order: the input fingerprint on every gate line and in the survey record, from the shared `_gate_inputs.py` (5.3); one gate resolver, its discovered list reused while its key matches (5.2); `--reuse-fetch` and the checkpoint file in `base-freshness`, and the PR-description skill's two lookups passing it (5.1); `check-cost.py`'s counts of all three; the amendment to `base-freshness-cadence.md`. Stacked on Phase 1's PR | A follow-up lookup at a checkpoint makes no fetch. A repeat resolution of a discovered list is a reuse. No verdict, exit code or gate changes | Phase 1 pushed | The tests in [Test plan](#test-plan); `check-cost.py` over fixture logs |

When a phase is pushed, mark it `in review (PR #n)` here, and `merged (PR #n)` once its PR merges.

No phase changes the agent file. It has 167 characters left (F24). Every wording change goes in
the skills and the templates.

### Phase 0 probe: does a shell command know its session?

The hooks get `sessionId` in their event (`approval_guard.py:774`, `stop_guard.py:778`). A script
the agent runs gets only its environment. Phase 0 lists the environment a shell command sees under
the Copilot CLI, and under VS Code where it can. If one variable holds the session id, the scripts
log it. If none does, `check-cost.py` joins a script run to its session through `approval_guard`'s
`pre` row for the same shell command: the same time window and the same script name in the clipped
arguments. *As built* records which of the two it is.

### As built

**Phase 0** (measurement only; no verdict, exit code or decision changed):

- **Tests stop writing the real logs.** `tests/__init__.py` points all 14 `ZETHUS_*_LOG`
  variables at one temporary folder before any module loads. A test checks that list against
  every such variable in the kit's source, and a guard test runs `new-adr` as a subprocess and
  checks that its id reaches neither the real `identity.log` nor the real `new-adr.log` (F12).
- **`RunLog`** (`_common.py`) stamps to the millisecond, and so does its run id. `start()` writes
  the common start line: `repo` and `worktree` as 12-character hashes, `head`, `branch` and
  `session`. These are read from the files under `.git`, with no git process. `exit()` writes
  `exit <code> in <seconds>s`, and `step()` times a step. Every script that keeps a run log now
  writes both lines, `docs-location`, `set-branch-base` and `identity.py` included, so "every
  script's log" holds. `baseline-gates` no longer puts the repo folder's name on its start line.
- **New logs:** `run-local-gates.log` has the config source, the gate signature, and each gate's
  status, seconds, exit and command, with a path outside the repo shown as `…/<name>`. It also
  has the waivers and the verdict. `docs-pointer-check.log`, `gate-remediation-check.log` and
  `overseer-gate.log` hold the inputs as counts, the verdict, the exit and the duration.
  `new-adr.log` and `new-spec.log` hold the identity step's milliseconds and source, the write,
  the capture candidate and the local docs commit. `baseline-gates` surveys log the same gate
  signature, so repeats can be counted on the commit and the gates.
- **Both hooks:** `ts` to the millisecond, `run` on every row, and `ms` on `stop_guard`'s row and
  on `approval_guard`'s decision row. The hooks still log the event before they decide.
- **`check-cost.py`** prints Table A from the logs, in either format, with `--since`. It applies
  the counting rules in [How to re-measure](#how-to-re-measure), step 1, and splits `new-adr` runs
  into `--deciders` given and resolved. Its test builds a fixture in the format the logs had at
  `641baec`, with Table A's counts, and checks every row against the table in this spec.
  `--overhead` is the benchmark. It keeps its own `check-cost.log`, which it does not read.
- **Usage errors in the new logs** go through `_common.scrubbed`, which shows the repo root as
  `<repo>` and the home folder as `~`. A path the person passed can't put a login name in a log.

**Departures from the design, each small.** The gate signature is on its own `gates: signature`
line in the same run, not on the start line, because the gates are resolved after the log opens.
A log line still holds a repo-relative path or a spec's name where it did before: those are inside
the repo. The re-measure's per-ADR edit counts (step 3's list) are left to Phase 4, which the
re-measure judges. Table B is left to Phases 1 and 2. Opening a log now makes its folder only when
it is missing, because `mkdir` on every write cost about 0.3 ms on Windows.

**Session-id probe, 2026-12-30.** Under the Copilot CLI 1.0.130 on Windows, a shell command the
agent ran saw `COPILOT_AGENT_SESSION_ID`, and its value was the session's own id: the one
`--resume` takes. So scripts log `session=` with its first 12 characters, the same length
`approval_guard` logs. The probe recorded variable names only, never values. VS Code was not
probed. Its sessions log `session=-` until someone checks it, and the `approval_guard` join
stays the fallback there.

**Overhead benchmark, 2026-12-30.** `check-cost.py --overhead`, 50 runs per arm with the two arms
interleaved, Idle priority, 4 threads, Python 3.14 on Windows 10:

| Run | Median ms, log off | Median ms, log on | Added |
|---|---|---|---|
| `RunLog` for one script run (open, start, 10 lines, exit), in-process | 0.035 | 1.573 | **+1.54** |
| `approval_guard`'s two rows, in-process | 0.081 | 1.238 | **+1.16** |
| `stop_guard`'s row, in-process | 0.018 | 0.503 | **+0.49** |
| `approval_guard pre`, as a process | 211.5 | 231.9 | can't tell: 115 ms spread |
| `stop_guard prompt`, as a process | 197.6 | 196.2 | can't tell: 45 ms spread |
| One script (the spec checker), as a process | 315.5 | 297.9 | can't tell: 164 ms spread |

The process-run script is the spec checker that reads a spec's remediation section. It runs on
an empty repo, so the row is a process start plus its log. Every in-process cost is inside the
2 ms budget. A process start varies by far more than 2 ms, so
the three process rows can't show logging's share. What they do show is the hook spawn cost
(F8): about 200 ms per hook run on this machine, which is about 0.4 s per tool call for
`approval_guard`'s `pre` and `post`. Logging is not the cost there. Merging those hooks is still
[out of scope](#out-of-scope).

**Phase 4** (one-call ADRs; built straight after Phase 0, stacked on its PR):

- **`new-adr --body-file <md>`**, or `-` for stdin, with `--source` and `--enforced-where`. The
  record is the template's header, its rows filled from flags, then the body as given. The
  template's note to the author ("Delete this note.") is dropped, since nobody edits the file to
  delete it. CRLF and a BOM in the body are normalised to LF.
- **Validation before any write**, in `body_problems()`. The checks are every `##` heading of the
  template, in its order and once each; no text before the first heading; no empty section; no
  line of the template's guidance left in a section; no table cell still `…`; exactly one
  **Chosen** row in the section whose template holds **Chosen**; no `{{…}}` placeholder; and
  `--source` and `--enforced-where` given and not stand-ins (`_identity.is_placeholder`). The
  headings and guidance are read from the template in use, so an `adr.template` override is
  checked against itself. Each problem has a fixed code (`PROBLEMS`). All of them are printed at
  once, the run exits 2, and the log gets `new-adr: refused: <codes>`, with codes only and never
  the body's text.
- **Never a half-written file.** `place_new()` writes a temporary file beside the record, then
  moves it into place only while the name is free: `os.rename` on Windows, which refuses an
  existing target, and `os.link` elsewhere. The index and a superseded record are replaced whole
  with `os.replace`. A failure before the record is in place removes the temporary file and exits
  1 with "Nothing was written". A failure after it names the step that failed, and the record on
  disk is whole.
- **`--supersedes <id>`** links the new record's *Supersedes* row. It sets the old record's
  *Superseded by* row and its *Status* to `Superseded`, and changes no other byte, CRLF files
  included. It also sets the old index row's status. An unknown id or a record already superseded
  is a refusal found before any write.
- **The write-adr skill** has four steps: compose the whole body in one new scratch file, write it
  with one `--body-file` call, handle a refusal by re-creating the body file whole and running
  the same command, then link from the spec and PR. *Changing a decision* is the same call with
  `--supersedes`. The working agreement's ADR line says the same.
- **`check-cost.py`** gives the re-measure's ADR rows (step 3). It splits `new-adr` writes by
  `--body-file` or not, using the start line's `body=`; runs from before Phase 4 count as
  *without*. It counts refusals by code. Per ADR file it counts, from `approval-guard.log`'s event
  rows after the write, edit calls, failed edits, retried edits, whole-file overwrites, failed
  patches and their `pre` to `post` wall time. A call whose result doesn't say whether it landed
  makes the count read `unknown` or `≥n`.

**Departures, each small.** Exit 1 is new: a write that failed, distinct from a refusal (2).
A `##` heading the template doesn't have is allowed, since a misspelt required heading already
shows as missing. `--source`, `--enforced-where` and `--supersedes` also work without
`--body-file`, filling the bare template's rows. The index is replaced whole on every write
rather than appended to, so it is never half-written either. The edit counts print summed by
`--body-file` or not, and `--json` lists each file's counts. Neither prints a file name, because
`check-cost.py` prints counts only. Edit tools are matched by exact name from fixed lists, like
`session-review`'s `CATEGORY`, and a call names an ADR by its path argument, so an index edit that
mentions the id is not counted. The target in [Before and after](#before-and-after), no edit on an
ADR written with `--body-file`, is judged by the next re-measure, not by this PR.

**Phase 1** (session-review; stacked on Phase 4's PR, because its run log is Phase 0's `RunLog` and
its variable joins Phase 0's list of log variables in `tests/__init__.py`):

- **Every refusal has a code** (`REFUSALS`): `R1` too many sessions, `R2` report too long, `R3` path
  inside git, `R4` file exists, `R5` stale listing, `R6` vocabulary check, `R7` internal error. Each
  prints `session-review: refused (R<n>): …` on stdout and on stderr, with the flag that lifts it,
  such as `Pass --max-sessions 31`. Usage errors, argparse's included, go to both streams too. Exit
  codes are unchanged.
- **`R7`** names the exception's built-in type and the line of `session-review.py` it was raised
  from, read from the traceback's frames (`_where`). A class that isn't built in shows as the
  built-in it derives from, so the type is always one of a fixed list. The message is never read.
- **Flag names.** The list's footer says to raise `--limit` to list more and, when more sessions
  exist than a scan may read, gives the `--max-sessions` that scans them all. `scan --limit 31` is
  still a usage error, exit 2, and its message names `--max-sessions 31`.
- **The run log**, `~/.copilot/zethus/logs/session-review.log` (`ZETHUS_SESSION_REVIEW_LOG`, `off`
  for none): the mode, the limits, sessions found, selected and read, the report's lines and
  definition lines and whether it was shortened, the refusal code, and `exit <code> in <seconds>s`.
  Each line is filled from `LOG_TEMPLATES` and matched against them before it is written. A line
  that fails is replaced by a fixed line saying one was withheld. `session-review-guarantee.md`'s
  layers 4 and 6 now say so.
- **The current format (F26).** One throwaway Claude Code session ran on this PC's installed
  version, 2.1.358, on an invented task, with user settings, hooks and MCP servers off, then was
  deleted. Today's adapter read it as *read*: one exchange, three shell calls, one read, two edits
  and a reply, matching what the task did. 2.1.358 writes many bookkeeping rows around each turn,
  and the adapter skips them correctly. So the adapter needed no change, and the format the
  measured report couldn't read is not this version of Claude Code. The shape is now the
  `claude_2_1_358` fixture, in the adapter tests and the canary, and the guarantee's *Where
  sessions live* row records 2.1.358. Only this one throwaway session was run, so Copilot CLI's
  current version was not re-checked here.
- **No exchanges is not could not read** (the amendment under F26, 2026-12-30). `read_session`
  called any file with no recognised row unreadable, which caught empty files and never-used VS
  Code chats. Adapters now count the rows they parse (`Parsed.rows`), and a VS Code state counts as
  one recognised row. A file with nothing in it, or rows a session writes before its first ask, is
  *no exchanges* in every store. A file with content in no known shape is still *could not read*.
  The report's first line, the census, `list` and the run log all take the corrected reading.
- **`session-review.py census`**, so the unread format can be found where the sessions are: one
  row per store, file layout and host version, with the session count, the span of list numbers,
  and how many were read, partly read, could not read and had no exchanges. The layout comes from
  the path, the version from a version key, printed only if it is digits and dots. No title,
  handle, path or text, and the output is checked like the report.
- **The measurement's sessions were the oldest, not the newest.** Labels follow the list, newest
  first, so Sessions 146 to 378 were the 233 oldest of the 378. The *read with a format not
  checked* run, 115 to 369, can only be JetBrains or VS Code sessions, the two stores marked not
  verified. One likely source of the unread ones is the old Copilot CLI
  `history-session-state/*.json` layout, which the reader lists on purpose so that it shows as
  could not read. The census on that machine settles it.
- **The share goes first.** Line 1: `378 sessions: read 234, partly read 33, could not read 108, no
  exchanges 3. Not fully read: 37%.` A percentage never rounds a share to 0% or 100%. Line 2, when
  more than half the sessions not fully read sit in the newer half of the selection, says they are
  mostly the newest. The design named only that direction. The mirror line, mostly the oldest, is
  added, since that is the direction the measurement turned out to have.
- **Definitions in an appendix (F27).** *What each fired pattern means*, at the end, holds every
  fired pattern's definition, and the stall limit beside the stall's. The line limit doesn't count
  it. To fit the limit, findings lose their detail from the least frequent up, first to one line
  with their sessions and then to a count. Then the session table and session lists become counts.
  If it still doesn't fit, `R2`. A shortened report says so on the lines under the share, with the
  `--max-lines` that shows it whole, and no longer only at the end.
- **The tests can't see the machine's sessions.** Two tests ran `list` in a subprocess that kept
  `CLAUDE_CONFIG_DIR`, `CODEX_HOME` and `APPDATA`. On a machine that sets them, the suite listed
  that machine's real sessions. Every test and subprocess now drops all four store-root variables.

**Departures, each small.** `R8`, no such folder, is new: the design's list had no code for a
report folder that doesn't exist. The log's start line holds the mode only, not the repo, worktree,
head and branch of Phase 0's common start line, because a branch name is free text and the log is
fixed vocabulary. *Time by stage* is Phase 2, as the [Phases](#phases) table orders it, and is not
in this PR.

**Phase 5** (gate overlap, question 6; stacked on Phase 1's PR), in the design's order:

- **The fingerprint (5.3).** `_gate_inputs.py` holds the parts and `RunInputs`, which reads the
  tree, untracked and config parts once per run. Its three git calls run at the same time.
  `run-local-gates` logs one `inputs:` line, then `input=<12>` on every gate line, between the
  exit code and the command. `baseline-gates survey` does the same on each gate's result line, and
  its record gains `inputs` and each gate's `input`. A survey and a gate run on the same clean
  tree give the same fingerprints, which a test checks. With its log off, `run-local-gates`
  reads none of it.
- **The gate list (5.2).** `resolve_gates()` returns the list, its source and how it was got
  (`config`, `discovered`, `reused`). `run-local-gates`, `baseline-gates survey` and
  `gate-remediation-check`'s `gate_names` call it, each with its own log, and each logs
  `gates: list …`. A discovered list is kept in memory for the process, and in
  `<git dir>/zethus/gate-list.json` with its key, its parts, the run id and the time. A miss
  names the parts that changed, such as `key changed: package.json`. Reused lists are new `Gate`
  objects, so one run's results are never another's.
- **The fetch (5.1).** `--reuse-fetch` and `CHECKPOINT_MINUTES` (60, in `_common.py`, shared with
  the gate list). A checkpoint run deletes `<git dir>/zethus/checkpoint-fetch.json` first, before
  its fetch, then writes it once its fetch has succeeded, with the parents' `ls-remote` answers
  that `choose_base` collected. A flagged lookup that reuses it passes those answers back, so a
  parent already asked about is not asked again. The `zethus-pr-description` skill's base lookup
  and merge-base fallback pass `--reuse-fetch`, and no other skill does, which a test checks.
- **`check-cost.py`** prints *Gate overlap (Phase 5)*: fetches made and failed, by checkpoint runs
  and lookups, and lookups that reused; gate lists from config, discovered and reused; and gate
  executions with and without a fingerprint, the repeats of an earlier input and of one that
  passed, with their minutes. `--json` has the same counts under `overlap`.
- **Version** 0.33.0, in `zethus/plugin.json` and the Copilot marketplace entry.

**What it costs, measured 2026-12-30.** Median of 50 runs each, Idle priority, 4 threads, Python
3.14 on Windows 10. The repo had a `package.json`, a `pyproject.toml` and 30 test files:

| Step | Median ms |
|---|---|
| `discover()`, a fresh resolve | 2.59 |
| The key alone | 1.11 |
| A reuse from `gate-list.json` | 1.87 |
| A reuse from memory | 1.46 |
| `RunInputs.read` on this repo's worktree, with tracked changes | 121.8 |

The first build checked the key more slowly than it discovered, at 5.4 ms against 2.4 ms. It
stat-ed each file on its own and resolved the repo path, so it now lists the root once and
skips the resolve. The fingerprint first cost 240 ms with its git calls run one after another.

**Kept as built.** A stored reuse saves under a millisecond against a fresh discovery, so PR #111
asked whether to keep `gate-list.json`. Ceryce ruled to keep it
([question 7](#questions-for-ceryce)), and nothing in the build changed.

**Departures, each small.** A file discovery reads is keyed by its content, not by its size and
modification time as the design said. A stat check can miss two writes of the same size in one
timestamp tick, and a test suite makes exactly those writes. Reading five small files costs about
what a stat of each would. The gate-list log line says `gates: list from config`, not `gates: from
config`. `--reuse-fetch` with `--no-fetch` doesn't fetch, as `--no-fetch` says, and reports *NOT
fetched*.

**Phase 2** (*Time by stage*, question 3; PR #113, built on `develop` once Phases 0, 1, 4 and 5 had
merged):

- **The lookup.** `action()` sees each shell command, as before, and keeps one more enum,
  `Action.stage`: the stage that command starts, or nothing. `STAGE` maps a Zethus script's name,
  and `survey` for `baseline-gates`, to its stage by exact lookup, like `CATEGORY`. A token ending
  in `.py` is the script, so `python`, `python3`, a call operator or a full path in front changes
  nothing, and `my-base-freshness.py` is not `base-freshness`. `gh pr create` is PR. A test runner
  in the head is `pytest`, `python -m pytest` or `python -m unittest`, or `test` after `mvn`,
  `gradle`, their wrappers, `npm` (and `npm run test`), `go`, `cargo` or `dotnet`. The command's
  text is dropped there.
- **The stage machine** (`stage_marks`). Orient starts at the design's three scripts, Spec at
  `new-spec`, Docs at `docs-pointer-check`, Gates at `run-local-gates` and PR at `gh pr create`.
  A code edit, an edit of a file that isn't `.md`, `.txt`, `.rst` or `.adoc`, starts Implement,
  and a test runner after that starts Tests. Research starts where the last Orient script of a run
  ended. Nothing but a Zethus script starts a session's first stage.
- **The minutes** (`stage_time`). Each exchange's span, `Exchange.start` to `Exchange.end`, is split
  at the stage marks inside it, and each piece goes to the stage in force. Each gap to the next ask
  goes to the stage in force when the exchange ended, as *Sign-off wait* when that was Spec.
- **The section.** *Time by stage* sits after *What was asked and what happened*: one fixed line
  saying it is approximate, then a table of agent time, waiting time and sessions for each stage
  seen, then *Stages not seen* by name. How it is counted is a second appendix after the
  definitions, *How time by stage is counted*, which the line limit doesn't count either. Its
  lines are fixed (`STAGE_NOTES`) and checked like the rest, and a stage name is a typed hole.
- **Time unknown.** A store now says whether it keeps a time per step (`Store.timed`). VS Code's
  doesn't, so its sessions, and any session with no timestamps at all, are counted on a *Time
  unknown* line and left out of the table.
- **Logged first.** `session-review.log` gains `time by stage: <n> sessions with a stage, <n> with
  no stage seen, <n> with time unknown`, written before the report is rendered.
- **Version** 0.34.0, in `zethus/plugin.json` and the Copilot marketplace entry.

**Departures, each small.**

- *Research* runs from Orient's end to the next stage's start, whichever that is. The design names
  Spec's start. A session that takes up work whose spec an earlier session wrote runs no
  `new-spec`, and its reading before the first edit is research too.
- An Orient script starts Orient only before any stage or after a PR. `base-freshness` also runs at
  pre-push, and as a lookup while researching, so later in the work it changes nothing. Pre-push's
  few seconds of `base-freshness` count toward the stage before Gates.
- A test runner starts Tests only once Implement has begun, so a baseline run of the tests while
  orienting is not Tests. A `new-spec` while Spec is in force keeps Spec, which is the design's
  "the first `new-spec`".
- *Sign-off wait* is every wait while Spec is in force, since Spec ends at the first
  implementation. So Spec's own waiting time is always 0, and the appendix says so.
- Two rows the design didn't list. *Before the first stage* is time in a session before its first
  Zethus script. *No stage seen* is a session with no Zethus script, with its agent and waiting time
  rather than a blank, so it is never zero minutes.
- Times print as whole-minute durations (`1h 4m`), the report's one format for time, rather than
  bare minutes.
- The section is not cut by the line limit, and adds 6 to 21 lines to a report, 10 for sessions
  with no Zethus script. Two tests that pin where cuts begin, at 50 and 46 lines, now use 60 and
  56.

**Phase 3** (the survey cache, questions 1 and 2; PR #114, built on `develop` once Phases 0, 1, 2,
4 and 5 had merged):

- **The key** is `survey_key()` in `_gate_inputs.py`, from the parts Phase 5's fingerprint already
  reads (`RunInputs`, `toolchain_part`), so the two can't drift. Its parts: `head`, `tree`,
  `untracked` (count and the hash of names and sizes), `gates` (the gate signature, which holds
  each gate's name, argv, expected exit, source and MANUAL flag, and the timeout), `config`,
  `python`, one `toolchain <gate>` per gate, and `baseline-gates.py` and `run-local-gates.py`, each
  a hash of the script's bytes (`file_hash`). The parts are stored with the entry, so a miss
  names the ones that differed: `cache: miss (key changed: untracked)`.
- **The store**: `zethus/baseline-cache/<key>.json` under the clone's common git directory, found
  from the files under `.git` with no git process. An entry holds the version, the key and its
  parts, the run id, the time, the exit code, the full record and each failed gate's output tail.
  It is written with `write_json_atomic`, a temporary file and a rename. An entry older than the
  cache age, or one that can't be read, is deleted by the next survey that uses the cache.
- **A hit** prints `CACHED, not re-run` with the source run, the time it was surveyed, the key and
  its age, and exits with the stored code. Green is one line, holding the cached `None —`
  sentence. Red is the stored table and output tails under a `CACHED, not re-run` first line. The
  record gets the stored results, marked `cached: true`, with `sourceRun`, `cacheKey`, `surveyed`,
  `cachedAt` and `ageMinutes`. `runId` and `branch` are the run that wrote it, so a second worktree
  on another branch records its own branch. `scope` reads a cached record like any other.
- **Logged first.** `cache: key <key>` on every survey that reached its gates, then one of
  `cache: hit from run <id> (<n>s old, key …)`, `cache: miss (<why>)`, `cache: bypassed (--fresh)`
  or `cache: off (<why>)`, and `cache: stored`, `cache: not stored (…)` or `cache: deleted …`. A
  hit logs each gate as `gate <name>: cached <status> from run <id> input=…` and its verdict as
  `verdict: CACHED from run <id>: …`. Neither matches a gate execution or a `verdict: RED` line, so
  `check-cost.py` counts no gate run and no catch for a hit. The start line gains
  `cache=on|fresh|off|clear`.
- **Bypasses.** `--fresh` skips the lookup and replaces the entry. `$ZETHUS_BASELINE_CACHE=off` and
  `baselineGates.cache: false` neither read nor write it. A gate with `"cache": false` runs fresh
  on a hit and its result replaces the stored one in the output and the record, which marks it
  `fresh`. The cached sentence then says which gates ran fresh. `--cache-clear` deletes every entry.
- **Bounds.** An exit-3 survey is never stored, and a fresh exit 3 deletes the entry for its key.
  `baselineGates.cacheHours` sets the age, 24 by default.
- **`check-cost.py`** groups fresh survey runs by cache key, and older ones by commit and gate
  signature as before. A hit is never a repeat, and the footnote says so. *Survey cache (Phase 3)*
  lists fresh runs and fresh repeats on one key, the target being none; cached hits; misses, by
  each part that missed; and runs that bypassed the cache or had it off. `--json` has the same
  counts under `survey-cache`.
- **The spec skills and templates.** Both write-spec skills and both spec templates give the
  cached form of the `None —` sentence and say a cached result is never written as a fresh run.
  `phase-minus-one.md`'s first rule and `pre-push-gates` say the pre-push gates never reuse it.
  The addendum to `run-once-per-phase.md` now says where it is enforced.
- **Version** 0.35.0, in `zethus/plugin.json` and the Copilot marketplace entry.

**Departures, each small.**

- `--cache-clear` deletes every entry and exits 0 without running a gate. The design said it
  deletes the entries and didn't say whether a survey follows. Clearing and then surveying is
  `--cache-clear`, then `survey`.
- The key also holds the tree id, from the shared parts. A survey refuses tracked changes, so it
  adds nothing to the commit, but it keeps the key's parts the fingerprint's. The key is the first
  24 characters of the SHA-256, not all 64, to keep the file name short under a deep git
  directory.
- The toolchain is one part per gate, `toolchain <gate>`, rather than one part for all of them, so
  a miss names the gate whose tool changed.
- A miss on another commit says `no entry for this commit`. The parts are compared with the newest
  entry for the same commit, as the design said, and with none there is nothing to compare.
- `"cache": false` is read in `gates.mandatedChecks` too. A value that isn't a boolean, and a
  `cacheHours` that isn't a number above 0, are usage errors, exit 2, found before the tree is
  checked. When every gate has `"cache": false`, the survey neither looks up nor stores.
- On a hit with a gate that has `"cache": false`, the entry is not rewritten: its other gates'
  results keep their original age.
- A fresh survey's record gains `cacheKey` too, so a record says which key it was surveyed under.

## Pre-existing gate failures

None — every local gate is green on the untouched base (`641baec`): `python -m unittest` over every
test module, `scripts/check_identifiers.py`, `scripts/check_doc_pointers.py`, `install.py --check`
and `markdownlint-cli2`, run 2026-12-30. The agent-budget check warns, but it doesn't fail (F24).

## Gate remediation

None needed.

## Test plan

| Phase | Test | Kind | Proves |
|---|---|---|---|
| 0 | Every script's log has a `start` line with `repo`, `worktree`, `head` and `branch`, and an `exit … in …s` line; timestamps have milliseconds | unit | §3's shape, per script |
| 0 | Both hooks' rows carry `ts` with milliseconds, `ms` and `run`; `approval_guard`'s two rows share `run` | unit | F8 and F9 become joinable and timed |
| 0 | A `new-adr` subprocess under the suite leaves the real home's logs unchanged | unit | F12 is closed |
| 0 | `check-cost.py` over a fixture log in today's format gives the fixture's run counts, counting `approval_guard` runs as decision rows and `new-adr` runs as `wrote` lines | unit | The before numbers can be recomputed, not just quoted |
| 0 | No log line holds a path outside the repo, an email address or a config value | unit | Logs stay free of personal data (`log-from-the-start.md`) |
| 1 | A scan over the limit prints `refused (R1)` on stdout and on stderr, and logs it | unit | A refusal is never lost |
| 1 | An injected exception in a scan prints `R7` with its type and line, and never its message | unit | The guarantee holds while the error gets a place |
| 1 | Every session-review log line passes the vocabulary check; a line built with a title in it is refused | unit | The log can't become a second copy of a session |
| 1 | A fixture from a throwaway session on the current host version is read, not *could not read*, and its canary markers reach no output | unit | F26's format gap is closed without weakening the guarantee |
| 1 | A scan where some sessions can't be read puts the read, partly read, could not read and no exchanges counts and the unread share on the report's first line, and the skew line when the unread ones are the newest | unit | An unread share is never silent |
| 1 | In every store, a blank file and a session that ends before its first ask read as *no exchanges*, and text that isn't JSON or JSON in no known shape as *could not read*; the first line and `list` count them so | unit | A no-exchange session never inflates the unread share (the amendment under F26) |
| 1 | A scan where every pattern fires, at the default line limit, has every pattern's definition in the appendix; a limit low enough to shorten the report cuts detail rows only, and says so on a line near the top | unit | F27 is closed: the default never drops a definition |
| 2 | Fixture sessions give the expected agent and waiting minutes per stage; a session with no Zethus script shows *no stage seen* | unit | Table B is measurable, and an unknown is never a zero |
| 3 | Same key: the second survey is a hit, runs no gate (a gate that writes a sentinel file proves it) and prints `CACHED` | unit | A hit is a hit, and is labelled |
| 3 | Changing the commit, an untracked file, a gate's argv, the config bytes or a tool's mtime each makes a miss, and the log names the part that differed | unit | The key catches what the measurement said a commit-only key would miss |
| 3 | `--fresh`, `ZETHUS_BASELINE_CACHE=off`, `baselineGates.cache: false` and a gate with `"cache": false` each run the gate | unit | The cache can always be bypassed |
| 3 | An exit-3 survey is never reused; an entry past the cache age (24 hours by default, or `baselineGates.cacheHours`) is a miss and is deleted | unit | F4 and F21's bounds |
| 3 | Two worktrees of one clone at one commit: the second hits | integration | The commonest repeat (F2) is covered |
| 3 | `run-local-gates` never reads the cache | unit | Stage 6 stays a real run |
| 4 | A complete body file writes an ADR whose sections, header rows and index row match it, in one run | unit | An ADR is one call |
| 4 | A body missing a heading, with an empty or untouched section, with zero or two **Chosen** rows, or a run without `--source` or `--enforced-where`, exits 2, names each problem, and leaves no ADR file and no index row | unit | A refusal never leaves a half-written file, and the retry is the same command |
| 4 | A failure injected while writing the temporary file leaves no ADR file; an existing ADR path is still refused | unit | Never a partial ADR, and F11 holds |
| 4 | `--supersedes` sets the old record's *Superseded by* and status and both index rows, with no other change to the old file | unit | A superseding ADR needs no edit either |
| 4 | The write-adr skill tells the agent to compose the whole body and run `new-adr --body-file` once, and no longer to fill sections by editing | unit | The flow changed where the agent reads it |
| 5 | Every gate line in `run-local-gates.log` and every gate result line in `baseline-gates.log` ends `input=<12 hex>`, each run has one `inputs:` line, and the survey record gives each gate an `input` | unit | Ruling 3: the fingerprint is on every gate line and the survey |
| 5 | Two runs on an unchanged tree give the same fingerprints. A tracked edit, a new untracked file, a changed argv, changed config bytes or a newer tool each change it | unit | It is stable when nothing changed, and moves with each part |
| 5 | A second resolution of a discovered list, in the same process and in a new one, is a reuse. A change to the config bytes or to a build file discovery reads (`package.json` gaining a script, a new `pom.xml`) is a miss, and the new gate is in the list. An entry over 60 minutes old is a miss. `ZETHUS_GATE_LIST_REUSE=off` resolves every time | unit | Ruling 2: reused within a checkpoint, and a newly required gate is never left out |
| 5 | `run-local-gates`, `baseline-gates survey` and `gate-remediation-check` resolve through the one resolver | unit | The three resolutions of F32 are one |
| 5 | After a gating run, `--merge-base-only --reuse-fetch` and `--base-for <b> --reuse-fetch` make no fetch: a commit landed on the remote after the checkpoint is not seen, and with the remote made unreachable they still answer with no fetch error | unit | Ruling 1: no fetch twice at one checkpoint, ls-remote included |
| 5 | A second gating run always fetches and sees the new commit. `--reuse-fetch` on a gating run is a usage error. A checkpoint file over 60 minutes old, or for another remote, means a fetch. A checkpoint whose fetch fails deletes the file, so the next flagged lookup fetches. A lookup without the flag fetches as before | unit | Cross-checkpoint fetches still happen; reuse never crosses a checkpoint |
| 5 | `check-cost.py` over fixture logs counts fetches made and reused by mode, gate-list resolves and reuses, and gate executions repeated on the same input and after a pass, with minutes | unit | The next measurement can count all three |

## Rollout and rollback

Each phase is its own PR against `develop`. Phase 0 changes only logs. Rolling it back loses the
timings and nothing else. The cache in Phase 3 turns off with one config key or one environment
variable, without a code change. Deleting `$(git rev-parse --git-common-dir)/zethus/baseline-cache/`
removes every entry. The log format change is additive: `check-cost.py` reads both formats, so the
logs from before the change still count.

Phase 5's three parts roll back one at a time, with no code change. The fingerprint is log-only,
and goes with each log's `off`. The gate list's reuse turns off with
`ZETHUS_GATE_LIST_REUSE=off`. The fetch reuse happens only where a skill passes `--reuse-fetch`, so
taking the flag out of the PR-description skill restores the old fetch. Deleting `<git dir>/zethus/gate-list.json` and
`<git dir>/zethus/checkpoint-fetch.json` from the worktree's git directory clears what they stored. A log
line without `input=` is still read, as a gate execution with no fingerprint.

## How to re-measure

Run this once the fix is installed, over a window as long as the first measurement's. Older log
lines stay in the same files. `check-cost.py --since <date>` picks the window, and lines with
millisecond stamps are the ones written after Phase 0.

1. **Table A, in one command:**
   `python <kit root>/scripts/check-cost.py --since <date>`. It prints one row per check and
   guard: runs, total minutes, catches, repeats on the same key, cached hits, and minutes per
   catch. What counts as a catch is the same as in the first run: a `STALE` verdict, a red survey,
   a stop guard refusal or reminder, an approval guard `deny` or `ask`, and a write for `new-spec`
   and `new-adr`. It counts `approval_guard` runs as decision rows and `new-adr` runs as `wrote`
   lines, and it prints the raw line counts beside them, so the result compares with either way the
   first run counted.
2. **The repeats.** For `baseline-gates`, `check-cost.py` groups survey runs by cache key, with the
   commit and gate signature where the key is missing (older lines). It lists fresh runs, cached
   hits and misses with the part of the key that missed. The target is **zero fresh repeats on the
   same key**.
3. **The ADR count.** It splits `new-adr` runs into `--deciders` given explicitly (the tests'
   fingerprint, F13) and resolved. After Phase 0 the suite writes none, so the count is the
   agent's real ADRs. It splits them again into written with `--body-file` and without, and counts
   `--body-file` refusals by the problem named. For each ADR file it reports, from
   `approval-guard.log`, the tool calls on its path after `new-adr` wrote it, and their wall time
   (each pair's `pre` to `post` rows):
   - **edit calls**, all of them;
   - **failed edits**, whose `post` row's result reports the edit didn't land;
   - **retried edits**, an edit on the same path after a failed one;
   - **whole-file overwrites**, a create or full write on the ADR's path once it exists;
   - **failed patches**, a shell command applying a patch that names the path and exits nonzero.

   Where a host's result doesn't say whether an edit landed, the count reads *unknown*, never zero.
   These counts are kept after Phase 4 is built, so its effect can be judged on the next window.
4. **Table B:** `session-review.py list`, then
   `session-review.py scan --select all --max-sessions <n>`, with `<n>` at least the listed count.
   The report's *Time by stage* section is Table B. If the scan refuses, its code is on stdout and
   in `session-review.log`. The same scan re-reports the second measurement's counts, each from the
   report's own line, so they compare one for one: sessions read, partly read, could not read and
   no exchanges; turns by how they ended; actions by category; and every failure pattern that
   measurement counted, including the one not seen. Read them beside the unread share on the report's first line. A pattern
   count rises when more sessions are read, so compare the counts per session read as well as the
   totals.
5. **The overhead.** `check-cost.py --overhead` re-runs Phase 0's benchmark and prints the
   per-hook and per-script cost of logging, against the 2 ms budget.
6. **Gate overlap (Phase 5).** The same `check-cost.py` run prints three more lines, one per
   overlap the third measurement looked for:
   - **fetches:** `base-freshness` fetches made, split by checkpoint runs and lookups, with the
     failed ones, and the lookups that reused a checkpoint's fetch. The target is no fetch by a
     lookup that passed `--reuse-fetch` within 60 minutes of its checkpoint;
   - **gate lists:** resolutions from config, discoveries, and reuses, across the three scripts;
   - **same input:** gate executions with a fingerprint, the ones that repeat an earlier
     execution's fingerprint, and the ones that repeat one that passed, with their minutes, so
     "the same command on the same input" is a count. Gate lines from before Phase 5 have no
     fingerprint and are counted apart, never matched.

   The first measurement's rerun counts (28 executions, 33.5 min) were by recorded commit. This
   step counts by input, so it is a stricter count and is reported beside the commit count, not
   in place of it.

Until Phase 0 ships, the same measurement prompt can follow these counting rules by hand: an
`approval_guard` run is a row with a `decision` key; a `new-adr` run is a `new-adr: wrote` line;
a `baseline-gates` run is a `start mode=` line, split by mode.

## Before and after

| Measure | Before (2026-12-30) | After (target) |
|---|---|---|
| `baseline-gates` fresh repeats on the same commit and gates | 10 of 45 matchable runs, about 51 min if a repeat costs the average run (368.2 min ÷ 72) | 0 fresh repeats on the same key; hits shown as cached |
| Checks with no duration in any log | 8 of the 11 (4 of them not observable at all) | 0 |
| Timestamp resolution | 1 s | 1 ms |
| Survey runs matchable on commit and gates | 45 of 72 | every survey and scope run |
| `new-adr` lines written by one test-suite run into the real log | 162 (81 runs) | 0 |
| Table B cells measured | 0 of 18 | 18, where the session store has timestamps |
| `session-review` refusal reasons that reach the caller | 0 of 2 | every one, with a code, on stdout and in the log |
| Edits on an ADR file after `new-adr` writes it, and how many failed, were retried or overwrote the file | not measured | 0 for every ADR written with `--body-file` |
| Sessions `session-review` could not read or only partly read | 141 of 378 (108 + 33), mostly the oldest by list order; the 108 include no-exchange sessions a reader bug miscounted (amended 2026-12-30) | every format the census finds read; the unread share on the report's first line |
| Failure patterns, from the same scan | the 14 in [the second measurement](#the-problem-measured), led by retried after its own error 1,771 and turn ended with no reply 830 (lower bounds) | re-reported by the same scan, in total and per session read |
| Pattern definitions dropped at the default line limit | 13 | 0 |
| Fetches by lookups that follow a checkpoint | 24 successful and 5 failed lookup-mode fetches in 30 days, not attributable to a push | 0 by a lookup that passed `--reuse-fetch` within 60 minutes of its checkpoint; reuses counted |
| Gate-list resolutions per pre-push, with nothing changed | 3 (remediation check, listing, run) | 1 discovery and 2 reuses, or 3 config reads for a list from config |
| Gate executions on the same input | not verifiable: no fingerprint | counted by fingerprint, with minutes, beside 28 executions and 33.5 min by commit |

## Out of scope

- **Weakening `approval_guard` or `stop_guard`.** This spec measures them and changes no decision.
  Ranking them waits for the numbers.
- **The two `base-freshness` checkpoints.** Kept, as the measurement suggested and as
  `base-freshness-cadence.md` decided. It gains only the common log fields.
- **Caching `run-local-gates`.** The 2026-10-19 decision stands for it (F21), and the 2026-12-30
  addendum that reopened it for Stage 0's survey says so.
- **What `approval_guard` logs.** Its event rows hold clipped tool arguments and prompts
  (`approval_guard.py:769-786`). Whether that should shrink is a separate question.
- **Hook spawn cost.** Two interpreter starts per tool call (F8) may turn out to be the biggest
  cost. This spec measures it. Merging the `pre` and `post` hooks, or a resident helper, would be
  a spec of its own.
- **The same edit trouble outside ADRs.** Ceryce's observation behind question 5 is about editing
  files in general, with ADRs the worst case: edits that don't land, whole-file rewrites, patches
  that don't apply. Specs and code suffer it too. `--body-file` ends it for ADRs only, because an
  ADR can be composed whole. Other files are edited in place, so they need their own fix. The
  re-measure's failed, retried and overwrite counts could run over every path, not only ADR files,
  to size it. That is a follow-up spec, not this one.
- **Running only the tests of affected modules.** The third measurement raised it. Choosing which
  tests a change can affect is a design of its own, with its own way to be wrong (a missed
  dependency is a red CI the local run said was green), so it needs its own spec.
- **Carrying gate results from the baseline survey to pre-push.** The 2026-10-19 ruling stands:
  the pre-push gates run fresh on the tree that is pushed (F21). Phase 5's fingerprint is logged
  so the overlap can be measured, never so a result can be reused.
- **Reusing a fetch across checkpoints.** Ruled out in question 6: it could miss remote changes.
  A checkpoint run always fetches, and a reuse is bounded to one checkpoint (§5.1).
- **Stage 0's `--base-for` fetch.** It runs before Stage 0's gate (F31), so it is not a follow-up.
  Moving it after the gate is an agent-file change, and the agent file has no room (F24).

## Questions for Ceryce

All seven are ruled. Ceryce answered each on 2026-12-30 on a Telegram picker, choosing the
recommended option for questions 1 to 4 and 7, option B for question 5, and all three options of
question 6. Each question keeps its options as asked, with the ruling below them.

1. **Reopen the 2026-10-19 "don't cache gate results" decision for Stage 0's survey only?**
   - **A — cache `survey` only (Recommended).** Stage 0 reuses a result with the full key, labelled
     `CACHED` with its source run, and `--fresh` forces a run. `run-local-gates` and Stage 6 stay
     uncached. Cost: an addendum to `run-once-per-phase.md`; a cached red or green is reused, not
     re-proved, at Stage 0 only. About 200 lines and their tests.
   - **B — no cache; reuse the record by instruction.** The skill tells the agent to read this
     worktree's survey record before re-running. Cost: skill text only, but it misses repeats
     across worktrees and new sessions (F1, F2), which are most of the paths, and relies on the
     agent remembering.
   - **C — do nothing.** Cost: about 51 minutes per measurement window keeps going to repeats,
     and `baseline-gates` stays the most expensive check per catch (about 14.7 min).

   **RULED (2026-12-30 12:08 CT, Telegram picker): "Cache the Stage 0 survey only", option A.**
   Recorded in an
   [addendum to `run-once-per-phase.md`](run-once-per-phase.md#addendum-2026-12-30-stage-0s-survey-may-reuse-a-cached-result)
   and under [Decisions](#decisions). · Decided by: Ceryce
2. **How long may a cached survey be reused, given state git can't see (installed packages, a
   local Maven repo, SNAPSHOT dependencies)?**
   - **A — 24 hours by default, set by `baselineGates.cacheHours`, plus `"cache": false` per gate
     (Recommended).** Cost: within a day, an upstream SNAPSHOT change can go unseen at Stage 0. The
     fresh Stage 6 run still catches it before any push.
   - **B — within one session only.** Cost: it depends on the session id reaching scripts (the
     Phase 0 probe), and misses repeats across sessions, such as two worktrees started a day apart.
   - **C — no age limit; the key alone decides.** Cost: the most hits, but a result can be reused
     days after a dependency moved.

   **RULED (2026-12-30 12:09 CT, Telegram picker): "24 h default, configurable", option A.**
   Recorded under [Decisions](#decisions). · Decided by: Ceryce
3. **Where should stage boundaries for Table B come from?**
   - **A — inferred by `session-review` from the Zethus scripts the agent runs (Recommended).**
     Cost: approximate. Research and Implement are the time between markers. No new agent step,
     and it fits the guarantee (enums only).
   - **B — the agent marks each stage by running a one-line `stage.py <name>`.** Cost: exact when
     followed, but it is one more step per stage that the agent can skip, and each call starts the
     approval hook twice.
   - **C — both: inferred, and refined by marks when present.** Cost: the most code, and both
     sources to keep in step.

   **RULED (2026-12-30 12:09 CT, Telegram picker): "Inferred from scripts run", option A.**
   Recorded under [Decisions](#decisions). · Decided by: Ceryce
4. **May `session-review` keep a run log, amending "writes one file" in its guarantee?**
   - **A — yes, fixed vocabulary only, checked like the report, plus every refusal on stdout and
     stderr (Recommended).** Cost: a second file on disk, and the guarantee doc changes from one
     file to one report plus a checked log.
   - **B — no log; refusals on stdout and stderr only.** Cost: keeps the one-file promise, but a
     refusal that scrolls away, or runs where output isn't kept, is lost again, and the re-measure
     can't count refusals.

   **RULED (2026-12-30 12:10 CT, Telegram picker): "Yes, checked fixed-vocabulary log", option
   A.** Recorded in an
   [amendment to `session-review-guarantee.md`](session-review-guarantee.md#amendment-2026-12-30-one-report-plus-a-checked-run-log)
   and under [Decisions](#decisions). · Decided by: Ceryce
5. **ADR writing feels slow. Build a one-call ADR now, or measure first?**
   - **A — measure first (Recommended).** Phase 0 times `new-adr` and the re-measure counts the
     edits and hook time per ADR. `--body-file` is built only if edits dominate. Cost: the
     slowness stays until the next measurement, one window.
   - **B — build `new-adr --body-file` now (Phase 4 straight after Phase 0).** Cost: the write-adr
     skill's flow changes before anyone knows that is where the time goes, and if the cost is
     elsewhere, such as hook starts or the model, it buys little.

   **RULED (2026-12-30 12:10 CT, Telegram picker): "Build new-adr --body-file now", option B,
   against the recommendation.** Recorded under [Decisions](#decisions), with her reason. ·
   Decided by: Ceryce
6. **Which of the third measurement's overlap fixes should be specced?** A multi-select: any, all
   or none. The options are as the brief that built Phase 5 relayed them, and the costs are this
   spec's reading of each.
   - **Reuse the fetch within one checkpoint.** Follow-up lookups at a checkpoint use the base and
     merge-base its fetch produced. Stage 0 and pre-push keep their own fetches. Cost: a lookup
     must be told it follows a checkpoint, and the reuse must never cross one.
   - **Reuse the resolved gate list** within one invocation or checkpoint, invalidated when the
     config or the build files change. Cost: a stored list and its key, for a saving of
     milliseconds per resolution.
   - **Log an input fingerprint with every gate's timing:** the tree, the untracked files, the
     command, the config and the toolchain, §1's key parts. Cost: a few git calls per gate run.
     It changes no gate decision.

   **RULED (2026-12-30 about 18:51 CT, Telegram picker `cc69237b`): all three chosen, "Reuse the
   fetch within one checkpoint", "Reuse the resolved gate list" and "Log an input fingerprint with
   every gate's timing".** Recorded under [Decisions](#decisions) and in an
   [amendment to `base-freshness-cadence.md`](base-freshness-cadence.md#amendment-2026-12-30-a-lookup-at-a-checkpoint-reuses-its-fetch).
   · Decided by: Ceryce
7. **Phase 5's stored gate list saves only about 1 ms a run. Keep it or drop it?** Asked in PR
   #111 once the build was measured (*As built*: a reuse from `gate-list.json` takes 1.87 ms, a
   fresh discovery 2.59 ms).
   - **Keep the stored gate list (Recommended).** Keep `gate-list.json` as built. Cost: a stored
     file and its key for a saving under a millisecond per resolution. Its value is that the
     listing, the remediation check and the run see one list across invocations, and that the log
     can count each reuse.
   - **Drop it.** Keep the one resolver and the in-memory reuse, and remove `gate-list.json`.
     Cost: each invocation discovers again, so a reuse is counted only within one process.

   **RULED (2026-12-30 about 19:59 CT, Telegram picker `564783af`): "Keep the stored gate list",
   the recommended option.** Recorded under [Decisions](#decisions). · Decided by: Ceryce

## Decisions

- **The fixes are specced, rather than built straight off the measurement.** Ceryce's choice,
  2026-12-30.

The rulings on the [questions](#questions-for-ceryce), each given by Ceryce on 2026-12-30 on a
Telegram picker, quoted by the label she chose. Each reason and cost is the one the spec gave for
that option. A ruling that reopens or amends a standing record is also written into that record.

1. **Cache the Stage 0 survey only** (12:08 CT, option A). `baseline-gates.py survey` reuses a
   result whose full key matches (§1), labelled `CACHED` with its source run, and `--fresh` forces
   a run. `run-local-gates` and Stage 6 stay uncached. Because the survey only describes the
   untouched base for planning, nothing is pushed on its word, and Stage 6 still runs every gate
   fresh, while a rule in the skill would miss the repeats across worktrees and new sessions that
   are most of them (F1, F2). The cost: about 200 lines and their tests, and a Stage 0 result is
   reused, not re-proved. It reopens the 2026-10-19 decision against caching gate results (F21)
   for this one use, recorded as an
   [addendum to `run-once-per-phase.md`](run-once-per-phase.md#addendum-2026-12-30-stage-0s-survey-may-reuse-a-cached-result).
2. **24 h default, configurable** (12:09 CT, option A). A cached survey is reused for up to 24
   hours, set by `baselineGates.cacheHours`, and a gate with `"cache": false` in `gates.steps`
   always runs. Because the state git can't see (installed packages, a local Maven repo, SNAPSHOT
   dependencies) needs a bound that doesn't depend on the session id reaching scripts, and a
   session-only limit would miss repeats across sessions. The cost: within a day an upstream
   SNAPSHOT change can go unseen at Stage 0. The fresh Stage 6 run still catches it before any
   push.
3. **Inferred from scripts run** (12:09 CT, option A). `session-review` infers stage boundaries
   from the Zethus scripts the agent runs (§2), through a fixed `STAGE` lookup, and there is no
   `stage.py` marker. Because it adds no agent step that can be skipped, and no extra pair of hook
   starts per stage, and it fits the guarantee, since only enums leave the adapter. The cost: the
   minutes are approximate, and Research and Implement are the time between markers.
4. **Yes, checked fixed-vocabulary log** (12:10 CT, option A). `session-review` keeps
   `session-review.log`, in fixed vocabulary and checked like the report, and every refusal prints
   to stdout and stderr. Because a refusal that scrolls away, or runs where output isn't kept, was
   lost once already (F18), and the re-measure needs to count refusals. The cost: a second file on
   disk, and the guarantee becomes one report plus a checked log, recorded as an
   [amendment to `session-review-guarantee.md`](session-review-guarantee.md#amendment-2026-12-30-one-report-plus-a-checked-run-log).
5. **Build new-adr --body-file now** (12:10 CT, option B, not the recommended option). Phase 4
   runs straight after Phase 0 and is not gated on the re-measure (§4). Her reason, given at 12:11
   CT and paraphrased: the agent keeps struggling to edit files, ADRs most of all. It can't work
   out how to edit, an edit doesn't land, a change rewrites the whole file, or a patch fails to
   apply. So the slowness she feels is failed edits, not `new-adr`. The design follows from that
   reason: the agent composes the
   whole ADR, `new-adr` validates it and writes it in one call, and no ADR file is edited
   afterwards, a superseded one included. A refusal names each problem and writes nothing. The
   cost, as the option gave it: the write-adr flow changes before the measurement says that is
   where the time goes, and if the cost is in hook starts or the model, it buys little. The
   re-measure's ADR rows, which now count failed and retried edits and overwrites, stay, so the
   change can still be judged afterwards.

6. **Reuse the fetch within one checkpoint · Reuse the resolved gate list · Log an input
   fingerprint with every gate's timing** (about 18:51 CT, picker `cc69237b`, all three of a
   multi-select). The labels are quoted as the brief that built Phase 5 relayed them. §5 is the
   design:
   - **The fetch.** Follow-up lookups at one checkpoint use the fetched base and merge-base that
     checkpoint's fetch produced, and don't fetch again. Stage 0 and pre-push keep their own
     separate fetches, as `base-freshness-cadence.md` decided. Reuse across checkpoints is not
     allowed, because it could miss remote changes. It amends that record, so it is written there
     too, as an
     [amendment](base-freshness-cadence.md#amendment-2026-12-30-a-lookup-at-a-checkpoint-reuses-its-fetch).
   - **The gate list.** It is reused within one invocation or checkpoint, and is invalid once the
     config or the build files change, so a newly required gate is never left out.
   - **The fingerprint.** Every `run-local-gates` gate line, and the survey, carries a fingerprint
     of that gate's inputs: the tree, the untracked names and sizes, the effective command, the
     config and the toolchain. Its parts are §1's key's, in shared code. It lets the next
     measurement count "the same command on the same input", and changes no gate decision.

   Not adopted, from the same measurement: running only the affected modules' tests, which needs a
   spec of its own, and carrying gate results from the baseline to pre-push, since the 2026-10-19
   ruling stands and pre-push gates run fresh ([Out of scope](#out-of-scope)).
7. **Keep the stored gate list** (about 19:59 CT, picker `564783af`, the recommended option).
   `gate-list.json` stays as built in PR #111 (§5.2), alongside the one resolver and the in-memory
   reuse. Because the saving was never the point: the listing, the remediation check and the run
   see one list across invocations by construction, and the log can count each reuse. The cost: a
   stored file and its key for a saving under a millisecond per resolution (1.87 ms against
   2.59 ms, *As built*).

Questions 1, 4 and 6 change standing records, so each is also written into that record, as an
addendum or an amendment. Questions 2, 3, 5 and 7 are design choices inside this spec, recorded
here.

## Docs updated in this change

None describe this yet: this is the spec. The Zethus README gains one line pointing here.
[`run-once-per-phase.md`](run-once-per-phase.md) gains an addendum recording question 1's ruling,
which reopens its option B for Stage 0's survey only.
[`session-review-guarantee.md`](session-review-guarantee.md) gains an amendment recording question
4's ruling, one report plus a checked run log. Each phase updates the docs its code changes: the
script docstrings, the README's script table, `phase-minus-one.md`, layers 4 and 6 and the
*Where sessions live* table and *A format that drifts shows up* of `session-review-guarantee.md` in Phase 1, the spec skills and templates, the *Enforced where*
of `run-once-per-phase.md`'s addendum in Phase 3, and the `write-adr` skill and `new-adr.py`'s
docstring in Phase 4. Phase 5 adds an
[amendment to `base-freshness-cadence.md`](base-freshness-cadence.md#amendment-2026-12-30-a-lookup-at-a-checkpoint-reuses-its-fetch)
for question 6's fetch ruling, and updates the docstrings of `base-freshness.py`,
`run-local-gates.py`, `baseline-gates.py`, `gate-remediation-check.py` and `check-cost.py`, the
PR-description skill's two lookups, and the README's rows for those scripts. Phase 2 updates
`session-review.py`'s docstring, the report paragraph and layer 1 of
`session-review-guarantee.md`, and the README's row for the script.

## Self-check

The core of this is not "run fewer checks". Every check and guard says what it cost, to the
millisecond, with the identifiers that show a repeat. A survey whose inputs haven't changed is
reused and says so, and never counts as a run. A refusal always reaches the person who ran the
script. The tests stop writing into the log they are meant to measure. Every number in the
before column can be recomputed by `check-cost.py` from the logs, so the after column is measured
the same way.
