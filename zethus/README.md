# Zethus 🪨

**A development process for GitHub Copilot, in a form Copilot can follow and enforce.** One custom
agent runs every change through research → spec → sign-off → phased implementation → tests → docs →
local gates → a PR with evidence, and refuses to skip a stage. Twelve core skills hold one procedure
each (one, `zethus-conduct`, the long form of the agent's rules; one, `run-one-off`, the light path for operational work that leaves no tracked change). Two setup skills, `zethus-setup-repo` and `zethus-branch-base`, write the config for you, and optional extension skills (modernization, Jira, CLI tools, session review) add more. Four Markdown templates and a set of stdlib Python scripts do the mechanical parts. Install it as a
Copilot plugin from this repo's marketplace, so it follows you into every repo without changing any
of them, or copy it into a repository's `.github/` folder for a whole team and the cloud agent.
Nothing in it is specific to one organization.

> Amphion and his twin Zethus built the walls of Thebes. Amphion played his lyre and the stones set
> themselves. Zethus carried each stone by hand and set it true. [Amphion][amphion] is the
> Claude Code pipeline. This is its Copilot twin: same walls, the other brother's method.

## The procedure

Every push and PR creation waits for its own approval, asked with the question tool (in a session
with none, asked in chat, and acted on only at your explicit yes). Force pushes
(including leases) require explicit approval naming the remote commits replaced;
rebasing a published branch (under `branchModel.update: "rebase"`) requires approval before
rewriting. Merging the base into the branch rewrites nothing, so it needs no approval of its own.
These walls override
the keep-going rules, including CI fixes and `pr-later` backups. See the
[approval procedure, hook protocol and reinstall notes](docs/outbound-approval.md).

```mermaid
flowchart LR
    O["0 · Orient<br/><i>fresh base · survey its gates</i>"] --> R["1 · Research<br/><i>facts cited to file:line</i>"]
    R --> S["2 · Spec<br/><i>minimum or full</i>"]
    S --> SO{{"sign-off"}}
    SO -->|"decisions → ADRs"| I["3 · Implement<br/><i>one phase; Phase -1 fixes the base, Phase 0 changes nothing</i>"]
    I --> T["4 · Tests<br/><i>incl. refusals · mutation check</i>"]
    T --> D["5 · Docs<br/><i>docs-pointer-check</i>"]
    D --> G["6 · Gates<br/><i>fresh base · run-local-gates</i>"]
    G --> P["7 · PR<br/><i>evidence · never self-merged</i>"]
    P -.->|"next phase"| I
    I -.->|"stuck twice"| F["fresh-eyes<br/>investigation"]
    F -.->|"ranked leads"| I
```

The agent states which stage and step it's on at the top of every reply, and keeps its plan visible
throughout (see [Seeing the plan](#seeing-the-plan)). It asks decisions as a short list
of options with the recommendation first and marked, and it records each answer as an ADR. Its
refusals are written into the agent file as a table. "Skip the spec" gets the minimum spec, about
ten minutes. "Just push, CI will tell us" gets the local gates. "Merge it" gets a no: a person
merges, only on green. One narrow exemption is written down too. A change with no behaviour change
(a typo, a comment, formatting) may skip research, spec and tests, but never docs, gates or the PR.

Not every request is a change to land. Work whose only output is an **action or an answer** — run a
Kubernetes job, restart or scale a service, tail logs, run a query or report, kick a pipeline, check
a status, a throwaway script that isn't committed — leaves no tracked change behind, and takes a
lighter third path beside the two specs: a **one-off**. It skips the whole procedure (no spec, ADR,
sign-off, phase, PR or gate) and runs under [`run-one-off`](skills/run-one-off/SKILL.md). The path
is picked automatically from what the work leaves behind, not from what it is called: an action or
answer is a one-off; anything that changes tracked code, config or docs is not, however it is
phrased, so "just run it" can't slip a code change past the spec. The person's word wins either
way, and if a one-off turns out to need a tracked edit the agent says so and switches to the spec
path, carrying what it learned. A one-off is still done right, lightly: it uses the repo's own way
of doing the thing (its manifests, scripts, runbooks, CLI skills), states the resolved target and
the exact command in one line and runs it, waits for and checks the real result (the job completed,
the pods, the exit code, the logs), and reports what ran, what it left behind and how to undo it. A
failure is investigated read-only and reported with its cause, never silently retried.

Only an approval ends the spec stage. Answer the sign-off request with a revision instead and the
agent applies it, keeps the spec a `DRAFT`, says what changed, and asks for sign-off again on the
revised spec — for as many rounds as it takes, with no implementation code written in any of them
([a revision is not a sign-off](docs/a-revision-is-not-a-sign-off.md)).

It doesn't stop between stages. When one stage's exit condition is met, it starts the next in the
same turn, and every stage's skill names that next action. That includes the step after sign-off,
where recording the ADRs and checking those doc edits finish Stage 2 and Phase 0 starts. It ends a
turn only at a listed stop: an approval wall (sign-off, a decision, a merge), a question it can't
answer with a citation, a failed fetch or a merge conflict it can't decide, a failure it couldn't
resolve, a refusal, a question answered, or the goal complete. A stale base isn't a stop: the
agent brings it up to date by merging the base in, or leaves it as it stands when you say so. Nor is any job it can do with its own tools: it runs,
installs, regenerates and fixes those itself, red CI on its own PR included, and stops for you only
at what only you can give, named exactly ([do the work yourself](docs/do-the-work-yourself.md)). A finished phase, a commit or a green gate is progress, not a stop: it keeps
going through everything it can do, gathers every wall it reached and presents them together, and
carries on with the unblocked work meanwhile. Each time it does stop, it ends with where it
stopped, what's next and why, and a plugin hook refuses a turn that ends without that
([never stop silently](docs/never-stop-silently.md)). A command still running in the background
is not a stop either: it waits by blocking on the harness's output read until the command exits,
and only reports past a stated bound ([how](docs/never-stop-silently.md#addendum-2026-11-06-waiting-on-a-background-command)).
If you move the command to the background yourself, the harness forbids that read, so it ends the
turn and the command's completion notification resumes it ([why](docs/never-stop-silently.md#addendum-2026-11-11-when-the-person-moves-the-command-to-the-background)).

Your questions come first. Ask something mid-task, above all about the agent's own behaviour, and
answering it becomes the current task: answered fully, investigated if needed, before the agent
offers to resume ([questions come first](docs/questions-come-first.md)).
It asks every decision with the harness's own question tool, never for an exact phrase
([ask with the question tool](docs/ask-with-the-question-tool.md)).

Every local gate is green before a phase pushes, whatever the phase plan says. A red gate (SonarQube
included) is fixed in the phase being pushed, without stopping to ask, even if the plan scheduled
its remediation for a later phase; the fix is kept as small as turns it green, and the phase's
report says it was pulled forward. A plan that schedules such a remediation phase says so in its
**Gate remediation** section and asks for a ruling at sign-off: limited remediation in phase 0, a
push with that gate red, a different phase order, or an equivalent. The ruling is recorded in the
spec, `run-local-gates` honours it, and the stop hook refuses a stop that asks leave to move the fix
([gate remediation in the plan](docs/gate-remediation-in-the-plan.md)).

Your change starts from green. Before any planned change, Stage 0 runs every local gate on the
untouched base (`baseline-gates.py survey`) and records each failure with its gate, file and rule.
If all are green, **Phase -1** is a no-op and says so in one line. Otherwise Phase -1 fixes what
already fails (checkstyle's CRLF findings, lint, a broken test setup) in its own branch and PR, or
its own commit series, as small as turns the gates green and never mixed with your change;
`baseline-gates.py scope` checks that, and Phase 0 stacks on it. A failure it can't fix safely (a
failing test whose fix needs a decision, a gate needing a credential) is named in the plan and asked
once, at sign-off, as a **Gate remediation** row. See [Phase -1](docs/phase-minus-one.md).

Each expensive check runs once per phase. Docs comes before Gates, so the full build and test suite
runs once, last, on the exact tree that is pushed, docs included. The phase's tests run once, in
Stage 4. Implement exits once they're written and compiling, and the mutation check proves its
restore with `git diff --quiet` instead of re-running them. The base is fetched at the two freshness
checkpoints and when a new phase branch is cut, and nowhere else: the PR stage reuses the fetch the
gates just made. See [run each check once per phase](docs/run-once-per-phase.md). Measuring what
each check costs, and the fixes that measurement called for, are specced in
[what each check costs](docs/check-cost.md).

The next phase starts once the previous one is pushed to its PR, not once it merges. Merging is
the team's call, on the team's schedule, so a process that merges only when a whole feature is done
doesn't block the work. A pushed phase is marked *in review* in the spec, never *built*. See
[the next phase starts on push](docs/phase-advance-on-push.md).

On a busy, closely watched repo where a PR shouldn't open yet, `branchModel.style: "pr-later"`
drops the PR gate too: the next phase starts once the previous one is committed on the working
branch with every local gate green. The branch is pushed as a backup, but no PR opens, not even a
draft, until you say so; every backup push also requires its own approval. The spec marks those phases *on branch* or *committed*, never *in review*.
See [the next phase can start with no PR open](docs/phase-advance-without-pr.md) and
[Branch models](#branch-models). Keeping specs and ADRs out of the repository altogether, on such a
repo, is `docs.localDir`: [keep specs and ADRs local](docs/local-docs.md). Specs and ADRs then
live in a git-excluded folder inside the repo, every script that writes or reads them uses it, and
the PR body carries their decisions inline instead of a link.

Each branch has a base of its own. `branchModel.base` is the default, the integration branch, and
`branchModel.bases` maps a branch name or glob to another base, so a long-term-branch workflow
works as it is: shorter-lived children are kept fresh against the long-term branch, and the
long-term branch against the integration branch. When the parent moves, the child is measured
against its current tip; when it merges, the child moves up to the next base. See
[Per-branch bases](#per-branch-bases).

Every doc it writes names the real person who asked, approved or decided, never a stand-in like
"Requester" or `TBD`. At Stage 0 `identity.py` resolves who you are, from the first of: your own
config (`identity.name`, `identity.handle`), `git config user.name`, and your forge account
(`gh api user`). It logs each step and which source won. If none answers, the agent asks you once
and offers to save the answer; it never writes a placeholder. Names are written as you write them,
and the agent records itself only as the author of the text, never as an approver or decider. See
[name the person, never a placeholder](docs/identity-of-the-person.md).

Logging is the first deliverable of anything the agent builds: every new script, tool or feature
gets a run log (starting config, decisions, state changes, full errors) in the commit that creates
it, not when debugging, because it finds and fixes errors faster. See
[log from the start](docs/log-from-the-start.md).

Independent work doesn't wait in line. The stages order exit conditions, and uncommitted code alone
doesn't hold anything. Two or three independent tasks may run at once when neither reads the
other's output or the files the other is changing, such as docs while the local gates run (when the
gates don't read docs) or read-only research while a build runs. Each is named in the visible plan,
and the final gate run still happens last, on the exact tree that is pushed. Remote or long-running
work starts as soon as the pending change doesn't touch what that work runs: the agent checks the
image build and deploy definition instead of guessing, says so in one line, and asks once if the
definitions don't settle it. Results collected while local tooling was still changing are re-judged
with its final version, and the run log says so. If you say a piece of work isn't affected, it
starts without being re-litigated. See
[independent work runs concurrently](docs/independent-work-runs-concurrently.md).

### Seeing the plan

On starting, and on entering each stage, the agent writes the plan before doing the stage's work.
The plan is the stage map (done, current, still to come) plus the current stage's concrete steps,
each worded so you can tell what "done" means. One step is in progress at a time, or two or three
when they are independent and each is named in the plan, and the header line of every reply names
what's in progress. The list itself is updated when a stage is entered and when
the plan changes, not each time a step finishes: finished steps are ticked at the next update. That
saves a todo call, and a model round trip, per step ([plan update cadence](docs/plan-update-cadence.md)).
When the plan changes, the list changes in the same turn and the reply says what changed and why. A stage isn't exited while any of its steps is open, unless the step was
dropped with a reason you've seen.

Where you see it depends on the Copilot surface, because only some of them render the `todo` tool:

| Surface | `todo` tool | Where the plan shows |
|---|---|---|
| VS Code agent mode | Supported ([GitHub][gh-agents-config]); the list shows at the top of the Chat view. It shipped as experimental in 1.103, behind `chat.todoListTool.enabled` ([VS Code][vsc-todo]) | The todo list. Each reply's header names the current step, and the full checklist appears in the reply only on the turn the plan is written or changes. |
| Copilot CLI | Not documented as supported, and reported to resolve to nothing ([copilot-sdk#1641][cli-todo]) | The checklist under the header of every reply |
| JetBrains agent mode | Not documented either way | Whichever the agent has. If it has the tool but you can't see a list, say so once, or set `plan.checklist` to `"always"` |
| Copilot cloud agent | "Not supported in cloud agent today" ([GitHub][gh-agents-config]) | The checklist under the header of every reply |

The checklist looks like this, directly under the header line:

```markdown
Stage 3 · Implement — Phase 1, step 2 of 4: wire `retryLimit` into the retry loop

✓ 0 Orient · ✓ 1 Research · ✓ 2 Spec · **▶ 3 Implement** · 4 Tests · 5 Docs · 6 Gates · 7 PR

- [x] Add `retryLimit` to the config loader, default 3; a test reads it back
- [ ] ▶ Wire `retryLimit` into the retry loop in `RetryingClient.send`
- [ ] Log the attempt number at WARN on each retry
- [ ] Flag anything outside Phase 1's scope in the *As built* list
```

Where the todo tool is shown, the agent doesn't repeat the full list in every reply. Two copies of
the same list would be noise, and the step named in the header is enough to tie a reply to the
plan. `plan.checklist: "always"` turns the copy back on.

**No script checks the plan.** The kit's scripts check the repository, and the plan lives in the
chat. A script could check a plan file the agent wrote, but not that you saw it, so a green result
would vouch for the wrong thing. The plan is held instead the way the rest of the procedure is: a
rule in the agent file, a stage exit condition (no open steps), a row in the refusal table, and a
header on every reply that names the step, so a missing plan shows straight away.
[`tests/test_zethus.py`](../tests/test_zethus.py) pins those rules into the agent file.

### Signed commits

Every commit Zethus authors is signed with its name as well as carrying the AI co-author trailer.
The signature (`commits.signature`, default `— Zethus`) sits on its own line just before the
trailer block, because git and GitHub only read trailers in the last paragraph:

```text
feat(retry): phase 1 — read retryLimit from config

Read the retry limit from config instead of the hard-coded 3.

— Zethus

Co-authored-by: <the commits.aiTrailer value>
```

Set `commits.signature` to `""` to leave the signature off; the trailer is still required. Like the
plan, this is a rule in the agent file rather than a script check: the kit has no commit hook, and
[`tests/test_zethus.py`](../tests/test_zethus.py) pins the rule in the agent file and the order in
the example, which is in [`zethus-conduct`](skills/zethus-conduct/SKILL.md#sign-your-commits).

## What's in the kit

| File | Installs to | Purpose |
|---|---|---|
| [`copilot-instructions.md`](copilot-instructions.md) | `.github/copilot-instructions.md` | The standing rules, short and imperative. Copilot loads them for every request in the repo. |
| [`com.github.copilot/rules/zethus-docs.instructions.md`](com.github.copilot/rules/zethus-docs.instructions.md) | `.github/instructions/docs.instructions.md` | Path-scoped rules (`applyTo: "**/*.md"`): Markdown is canonical, router vs leaf docs, pointers resolve, spec status vocabulary, ADRs superseded rather than rewritten. |
| [`com.github.copilot/agents/zethus.agent.md`](com.github.copilot/agents/zethus.agent.md) | `.github/agents/` | **The enforcer.** The stage table with exit conditions, the visible plan, per-turn behaviour, and the refusal table. Each rule in short form, under a character budget ([why](docs/agent-file-budget.md)). |
| [`skills/zethus-conduct`](skills/zethus-conduct/SKILL.md) | `.github/skills/` | The long form of the agent's rules: handoffs, waiting on a background command, parallel work, answering a question, the plan format, each branch model, the signed-commit format. |
| [`skills/research-existing-code`](skills/research-existing-code/SKILL.md) | `.github/skills/` | Facts cited to `file:line`, the search behind every negative claim, and what the research did *not* cover. |
| [`skills/write-spec-minimum`](skills/write-spec-minimum/SKILL.md) | `.github/skills/` | The one-screen spec for one PR, and the fast path when someone says "just code it". |
| [`skills/write-spec-full`](skills/write-spec-full/SKILL.md) | `.github/skills/` | Verbatim ask, measured problem, facts, assumptions checked, options, phases, rollback, out of scope, open questions, then stop for sign-off. |
| [`skills/run-one-off`](skills/run-one-off/SKILL.md) | `.github/skills/` | The third path, for operational work that leaves no tracked change (run a job, restart or scale, tail logs, a query, a throwaway script): no spec, sign-off, PR or gate. Use the repo's own way, state the target and command in one line then run it, verify the real result, report what it left behind and how to undo it. Switches to a spec if a tracked file must change. |
| [`skills/zethus-setup-repo`](skills/zethus-setup-repo/SKILL.md) | `.github/skills/` | Sets up a new repo's `zethus.config.json`. Inspects the repo first (remotes, Git Flow or trunk, branch names, build tool and test commands, CI, docs folders, commit conventions), then picks a recommended value, with a one-line reason, for **every** option in the example config. It asks with the question tool (recommendation first, related options batched into few calls), writes the file and checks it with the kit's own scripts. Where a config exists it shows a diff and asks before changing anything. [Which options it always asks](skills/zethus-setup-repo/SKILL.md#what-this-skill-always-asks) are listed in the skill. |
| [`skills/zethus-branch-base`](skills/zethus-branch-base/SKILL.md) | `.github/skills/` | Sets one branch's parent (`branchModel.bases`) and how it is updated (`branchModel.updates`, merge or rebase), for a branch name or a glob. Shows what `base-freshness.py --base-for` resolves before and after, warns when the new entry ties with or hides another glob, and recommends merge unless the branch is unshared or the repo-wide setting says otherwise. Edits through [`set-branch-base.py`](scripts/set-branch-base.py). |
| [`skills/write-adr`](skills/write-adr/SKILL.md) | `.github/skills/` | One imperative decision sentence, options, consequences, *enforced where*, *revisit when*, composed whole and written in one `new-adr.py --body-file` call, never edited afterwards, a superseding ADR included. Pastes cleanly into a wiki or ticket. |
| [`skills/fresh-eyes-investigation`](skills/fresh-eyes-investigation/SKILL.md) | `.github/skills/` | Artifact plus one line of intent in; ranked leads out, each established or conjecture. Never a diagnosis; an empty list is valid. |
| [`skills/implement-phase`](skills/implement-phase/SKILL.md) | `.github/skills/` | One phase per branch, stacked on the previous phase's (or per commit series, in `rebase` and `pr-later` style), Phase -1 first when the base already fails a gate, then Phase 0; the next phase starts once this one is pushed, not merged (in `pr-later`, once it is committed with green gates, with no PR). Logging goes in with the code, in every phase. Stay inside the phase; classify anything unplanned; keep an *As built* list. |
| [`skills/test-plan`](skills/test-plan/SKILL.md) | `.github/skills/` | Per-phase tests covering the change, the failure path, the refusal, and what must not change, plus a mutation check. |
| [`skills/pre-push-gates`](skills/pre-push-gates/SKILL.md) | `.github/skills/` | Every CI gate run locally, on the working tree, before a push. A skip is not a pass. Also how the agent brings a stale branch up to date itself (a merge from the base, by default), at either freshness checkpoint, and how it works on the branch as it stands when you say to skip that. |
| [`skills/zethus-pr-description`](skills/zethus-pr-description/SKILL.md) | `.github/skills/` | An evidence-first PR body diffed against the real integration branch, including *What was not checked*. |
| [`skills/docs-sync-check`](skills/docs-sync-check/SKILL.md) | `.github/skills/` | Fix the docs that describe the changed code in the same PR, in place. Leave every other doc alone. |
| [`templates/spec-full.md`](templates/spec-full.md) · [`spec-minimum.md`](templates/spec-minimum.md) | `.github/zethus/templates/` | Both spec shapes. The minimum spec's headings are a strict subset of the full spec's, so promoting one only adds sections. A test enforces this. |
| [`templates/adr.md`](templates/adr.md) | `.github/zethus/templates/` | The ADR record: a field table (including *Deciders*, *Recorded by* and *Enforced where*), decision, context, options, consequences. |
| [`templates/pr.md`](templates/pr.md) | `.github/zethus/templates/` | The PR body: What · Why · Changes · Evidence · Phase -1 and gates pulled forward · What was not checked · deferrals · decisions · docs · AI assistance. |
| [`scripts/run-local-gates.py`](scripts/run-local-gates.py) | `.github/zethus/scripts/` | Discovers and runs lint/build/test, then prints a PASS/FAIL/SKIP table and an explicit verdict. Prefers a repo's `mvnw`/`gradlew` wrapper; on Windows a bare `mvn` or `./mvnw` resolves to `mvn.cmd`/`mvnw.cmd` through `PATHEXT`. Exit codes: `0` full green · `1` red · `3` green but incomplete · `4` green except a gate the signed-off spec lets stay red (`push-red`; with `docs.localDir`, read from the local folder and the tracked `spec.dir`, a local ruling marked so) · `2` nothing to run. Its gate resolver is shared with `baseline-gates` and `gate-remediation-check`: a discovered list is reused for up to an hour while nothing discovery reads has changed (`ZETHUS_GATE_LIST_REUSE=off` turns that off), and every gate still runs ([why](docs/check-cost.md#52-one-resolved-gate-list-per-checkpoint)). Logs to `~/.copilot/zethus/logs/run-local-gates.log`, each gate line with an `input=` fingerprint of its tree, untracked files, config, command and toolchain ([why](docs/check-cost.md#53-an-input-fingerprint-on-every-gate-line)). |
| [`scripts/gate-remediation-check.py`](scripts/gate-remediation-check.py) | `.github/zethus/scripts/` | Checks a spec's **Gate remediation** section: present (`None — …` counts), not `None` beside a phase that reads like gate remediation, rulings readable, none `PENDING` once the spec is signed off. Also its **Pre-existing gate failures** section (Phase -1): present in a draft, each row `fix` or `ask`, each `ask` with a Gate remediation row for `Phase -1`, a Phase -1 row when there is anything to fix. [`scripts/_gate_rulings.py`](scripts/_gate_rulings.py) is the parser `run-local-gates` shares. Exit `1` on problems. Logs to `~/.copilot/zethus/logs/gate-remediation-check.log`. |
| [`scripts/baseline-gates.py`](scripts/baseline-gates.py) | `.github/zethus/scripts/` | [Phase -1](docs/phase-minus-one.md). `survey`: runs every gate `run-local-gates` would, on a tree with no tracked changes, and records each failure's gate, file and rule (checkstyle, ruff, flake8, ESLint, javac and `git diff --check` shapes; a failure it can't place is kept as one row). All green prints one line. The record is `baseline-gates.json` in a `zethus` folder of the worktree's git directory, never committed. A survey whose commit, untracked files, gate list, config bytes, toolchain and scripts all match one already run in any worktree of the clone, within 24 hours, is not run again: it prints `CACHED, not re-run` with the run it came from and exits as that run did (`--fresh` runs it, `--cache-clear` empties the cache, [why](docs/check-cost.md#1-a-result-cache-for-baseline-gatespy-survey)). `scope`: fails if Phase -1 changed a file no finding names (beyond the spec and `--also`), or a layout-only file beyond whitespace; after a merge from the base, only the branch's own changes count, not the files the base brought in. Logs to `~/.copilot/zethus/logs/baseline-gates.log`; each gate's result line, and the record, carry its input fingerprint. Exit codes: `0` green or in scope · `1` red base or out of scope · `2` usage error (tracked changes, no gates, no record) · `3` survey incomplete. |
| [`scripts/base-freshness.py`](scripts/base-freshness.py) | `.github/zethus/scripts/` | Fetches, picks the branch's base (`branchModel.bases`, else `branchModel.base`; [Per-branch bases](#per-branch-bases)), counts the commits in `HEAD..origin/<base>`, and reports STALE if there are more than `branchModel.maxBehind`, saying what the agent does next: it brings the branch up to date itself before any other work, by merging `origin/<base>` in unless `branchModel.update` is `"rebase"` ([how](skills/pre-push-gates/SKILL.md#bring-a-stale-branch-up-to-date)). `--as-is`, when you said to skip the update, says in one line how far behind the branch is and exits 0. Prints the merge-base to diff against, and whether the branch was rewritten since its last push. The agent runs it at **two** points: Stage 0 (Orient) and immediately before the push (`pre-push-gates`) — see [Branch models](#branch-models). `--merge-base-only` prints the merge-base alone and exits 0 whatever the branch's freshness (only a usage error is non-zero), for a stage that needs a diff base and must not be stopped; `--base-for <branch>` prints the base a branch gets, and also never gates. Straight after a checkpoint, either lookup with `--reuse-fetch` uses that checkpoint's fetch, if it is at most an hour old, instead of fetching again; a checkpoint itself always fetches ([why](docs/base-freshness-cadence.md#amendment-2026-12-30-a-lookup-at-a-checkpoint-reuses-its-fetch)). It logs which base it chose and why to `~/.copilot/zethus/logs/base-freshness.log`. Exit codes: `0` fresh, or `--as-is` · `1` stale, the agent brings the branch up to date first · `2` usage error · `3` no answer (the fetch failed), which is a stop. |
| [`scripts/set-branch-base.py`](scripts/set-branch-base.py) | `.github/zethus/scripts/` | Sets one branch's entry in `branchModel.bases` and `branchModel.updates` (`--branch` takes a name or a glob; `--base`, `--update`, `--unset`, `--dry-run`). Edits the first config the scripts read as text, so only the entry it was asked about changes: key order, one-line objects, indentation and line endings stay, and a missing key is inserted beside its sibling. Checks the entry with `base-freshness.py`'s own resolver: a tie with another entry is refused (exit 2) and nothing is written, a glob it hides or is hidden by is warned. Refuses to create a config unless `--create`. Logs to `~/.copilot/zethus/logs/set-branch-base.log`. Exit codes: `0` done, or `--dry-run` · `2` usage error, a tie, or a config it can't edit safely. |
| [`scripts/new-adr.py`](scripts/new-adr.py) | `.github/zethus/scripts/` | Creates `docs/adr/YYYY-MM-DD-slug.md` and adds its row to the ADR index. Ids are keyed by date, so parallel branches never collide. With `--body-file` (a scratch file outside the repo, or `-` for stdin) it writes the whole record in one call: the body holds every section from *Decision* to *Revisit when*, and `--source` and `--enforced-where` fill the header rows. The body is checked before anything is written: every template heading in order, no empty or untouched section, exactly one **Chosen** option, no placeholder. A refusal names every problem, writes nothing and exits 2, so the retry is the same command. The record is written to a temporary file and moved into place only while its name is free, so a crash never leaves half an ADR. `--supersedes <id>` sets the old record's *Superseded by* and status and both index rows in the same call ([why one call](docs/check-cost.md#4-new-adrs-2888-writes)). Without `--body-file` it writes the bare template, as before. *Deciders* is the person `identity.py` resolves unless `--deciders` names someone else; with no one to name, or a placeholder, it writes nothing and exits 2. Optional `--question-class`, `--option`, `--spec`, `--config-key` and `--config-value` record which question the ADR answered, with what, in which spec or ticket, and which config key it maps to; with Mnemosyne installed they let the same answer in three ADRs across two specs surface as one "promote to standard?" question ([how](../mnemosyne/README.md#standards-the-same-answer-in-different-work)). With `docs.localDir`, the record and its index go under that folder, only if git ignores it, and are committed in the folder's own repo, and Mnemosyne gets a `local:` pointer. Logs to `~/.copilot/zethus/logs/new-adr.log`. |
| [`scripts/new-spec.py`](scripts/new-spec.py) | `.github/zethus/scripts/` | `new-spec.py full\|minimum "Title"` creates `docs/specs/<slug>.md` as `DRAFT`, with *Owner* and *Requested by* resolved the same way (`--owner`, `--requester` to name others). With `docs.localDir`, under that folder, only if git ignores it, and committed in the folder's own repo. Logs to `~/.copilot/zethus/logs/new-spec.log`. |
| [`scripts/identity.py`](scripts/identity.py) | `.github/zethus/scripts/` | Says who Zethus works for: config `identity.*` (most personal config first), then `git config user.name`, then `gh api user`, tried only when the others gave nothing. Logs each step and the winning source, never the values, to `~/.copilot/zethus/logs/identity.log`. `--save --name` stores the answer the person gave. [`scripts/_identity.py`](scripts/_identity.py) is the resolver the other scripts and the hook share. Exit codes: `0` resolved or saved · `1` not resolved, ask the person · `2` usage error. |
| [`scripts/docs-pointer-check.py`](scripts/docs-pointer-check.py) | `.github/zethus/scripts/` | Fails on relative Markdown links that don't resolve, including case mismatches that only break on Linux, and on a link from a doc git tracks or will track to a file git ignores, which exists only on this machine. With `docs.localDir` set it also walks that folder, so the local docs' own links are checked. `--local-leaks <base>` fails when the branch's added lines, its commit messages or, with `--body-file`, a PR body name a local doc ([keep them local](docs/local-docs.md)). With `--sync-base`, it also lists docs whose described code changed (report-only). Logs to `~/.copilot/zethus/logs/docs-pointer-check.log`. |
| [`scripts/docs-location.py`](scripts/docs-location.py) | `.github/zethus/scripts/` | Report only, and it writes nothing: where `docs.localDir` puts specs and ADRs ([keep them local](docs/local-docs.md)), through the resolver every reader shares (`docs_root()` in [`_common.py`](scripts/_common.py)). It covers this checkout and, in a linked worktree, the main checkout; which config set the value (read most personal first, like `identity`) and which it overrode; whether git ignores the folder, and by which exclude line; whether the folder is a git repo of its own; and every tracked line that names a spec or ADR path today. Logs to `~/.copilot/zethus/logs/docs-location.log`. `--exclude` adds the folder to the clone's `info/exclude` when git doesn't ignore it yet, and makes the folder a git repo of its own, with no remote, so local docs keep history and survive `git clean -fdx`. `--commit "<message>"` commits everything in that repo, at the end of each phase. Exit codes: `0` report, or excluded · `2` usage error, including a value that is unset (for `--exclude`), absolute, or climbs out of the repo. |
| [`scripts/check-cost.py`](scripts/check-cost.py) | `.github/zethus/scripts/` | Report only: reads every Zethus log and prints [what each check cost](docs/check-cost.md#how-to-re-measure), one row per check and guard (runs, minutes, catches, repeats on the same commit, minutes per catch, raw line counts), from lines in either log format. For ADRs it also splits writes by `--body-file` or not, counts refusals by the problem named, and counts the edits on each ADR file after `new-adr` wrote it (failed, retried, whole-file overwrites, failed patches), from `approval-guard.log`. For gate overlap it counts fetches made and reused, gate lists discovered and reused, and gate runs repeated on the same input fingerprint. `--since` picks the window; `--overhead` runs the logging benchmark. It logs its own runs to `~/.copilot/zethus/logs/check-cost.log`. Each gate, check and writer script in this table that keeps a run log writes it to `~/.copilot/zethus/logs/<script>.log` (its `ZETHUS_*_LOG` variable, or `--log` where the script has one, moves it; `off` turns it off), each run a start line with hashed repo and worktree ids, the commit, the branch and the session, then `exit <code> in <seconds>s`; `new-adr` and `new-spec` have their own logs, and both hooks' rows carry `ts` to the millisecond, `ms` and `run`. Exit codes: `0` report · `2` usage error. |
| [`zethus.config.example.json`](zethus.config.example.json) | `.github/zethus.config.json` | Project facts: integration branch, gate commands, spec and ADR dirs, the doc-to-code map, the AI co-author trailer and commit signature. Its `identity` block stays empty: a shared file doesn't name one person. |
| [`plugin.json`](plugin.json), [`com.github.copilot/hooks/`](com.github.copilot/hooks/session_start.py) | — | The [plugin](#install-the-plugin-default): its manifest, the `sessionStart` hook that injects the working agreement and says where the scripts and templates are (and the plugin version), who the session works for and, with `docs.localDir` set, where specs and ADRs go, and the [`agentStop` / `userPromptSubmitted` stop guard](docs/never-stop-silently.md#enforcement-the-stop-guard-hook) that refuses a turn ending at a progress point or on a job the agent could do itself. The guard logs each decision, with the rule that made it and the closing lines it read, to `~/.copilot/zethus/logs/stop-guard.log` (`ZETHUS_STOP_GUARD_LOG` moves it; `off` turns it off). Last, the [outbound approval guard](docs/outbound-approval.md) (`preToolUse`, `postToolUse` and `userPromptSubmitted`): it holds each push, force push, PR creation and rebase until a question-tool or chat answer it can read approves that exact call, never holds a plain merge from the base, and lets a call through for the agent's chat approval where it can read no answer at all. It logs every event to `~/.copilot/zethus/logs/approval-guard.log` (`ZETHUS_APPROVAL_GUARD_LOG` moves it; `off` turns it off); `ZETHUS_APPROVAL_GUARD=off`, or an empty `~/.copilot/zethus/approval-guard.off`, turns the guard off. |
| [`agents/`](agents/zethus.agent.md), [`hooks/hooks.json`](hooks/hooks.json) | — | Generated copies of the agent and the hook registration at the plugin root, for IntelliJ ([why](#one-plugin-two-layouts)). |
| [`install.py`](install.py) | — | Copies all of the above into place: into a repo (`--target`) or for your user account (`--user`, with `--uninstall` and `--migrate-to-plugin`). Writes nothing if there are conflicts; `--force` overwrites them, except that the user install never overwrites a file it didn't write, and a repo's own `copilot-instructions.md` and `zethus.config.json` are always left alone. `--with-mnemosyne` also sets up [Mnemosyne](#add-mnemosyne-in-the-same-step); `--with-core` adds the shared core too. |

The scripts are Python 3.10+ standard library only. There are no PowerShell twins: Python runs
natively on Windows, and a second implementation would be a second thing to drift.

The kit's Markdown writes `<kit root>` for the folder holding `scripts/` and `templates/`, because a
plugin can live anywhere. `install.py` turns it into a real path, and the plugin's hook announces it.

## Install

The plugin is the default for VS Code, IntelliJ and the Copilot CLI. `install.py` is for repo mode,
and so for the cloud agent, which never loads a user's plugins.

| | Plugin (default) | Repo mode (`--target`) | User mode (`--user`) |
|---|---|---|---|
| Where it goes | The client's plugin folder | The repo's `.github/`, committed | `~/.copilot/`, on your machine only |
| Who gets it | You, in every repo you open | Everyone who clones the repo, plus the Copilot cloud agent | You, in every repo you open |
| Changes the repo | No | Yes: a PR adding `.github/` files | No. Optional per-repo config stays untracked |
| Updates | From the marketplace | Re-run in a PR | Re-run on each machine |
| Right when | You want it everywhere, with one setting | The team adopts the process, or the cloud agent must follow it | A client on your machine can't use plugins |

### Install the plugin (default)

Add the marketplace `kumouri/mesmer-grimoire#main`, then install **zethus** from it. Pin `#main`:
the repo's default branch is `develop`, which would serve unreleased work. If `#main` doesn't list
**zethus**, the plugin hasn't reached `main` in a release yet; use `#develop` until it has.

```bash
copilot plugin marketplace add kumouri/mesmer-grimoire#main
copilot plugin install zethus@mesmer-grimoire
```

- **Copilot CLI:** the commands above. It needs a build with Agent Plugins 1.0; 1.0.65 ignored this
  layout's agent and hooks, and 1.0.105 and 1.0.106-2 run it.
- **VS Code:** add the same entry to `chat.plugins.marketplaces`, then install from the Extensions
  view. Its hooks are in preview, and organizations can turn them off.
- **IntelliJ:** add the same entry under *Tools → GitHub Copilot → Customizations → Plugin
  Marketplaces*. It takes GitHub shorthand, a git URI or a local repo (as a `file:///` URI). A
  shorthand and a URI for one repo count as one marketplace, so adding both installs nothing twice.

Then pick the **zethus** agent, or invoke a skill as `/zethus:write-spec-minimum`. Set per-repo
facts as in [Config for user-level use](#config-for-user-level-use). The same marketplace carries
**mnemosyne**, whose hooks record lessons-capture candidates while Zethus works; its
[README](../mnemosyne/README.md#github-copilot-the-plugin) says what else it needs.

| What a plugin can't do by itself | What Zethus does |
|---|---|
| Ship always-on instructions: the Copilot CLI doesn't load a plugin's `rules/` | A `sessionStart` hook injects `copilot-instructions.md` as `additionalContext` |
| Expand a variable inside a skill's text | The same hook announces the kit root. If it didn't run, a skill's own note says the kit is two folders above that skill's folder |

If an organization turns hooks off, the working agreement doesn't load. The agent file still
carries the procedure, so select it. The docs rule is in `com.github.copilot/rules/`, which only
VS Code loads, as its source reads it.

**Beside an `install.py` copy.** Project and personal skills silently beat a plugin's skills of the
same name, and the agreement would load twice, so the two never both act:

- `install.py --user` finds a plugin the Copilot CLI recorded, writes nothing and says so. `--force`
  installs anyway.
- `install.py --user --migrate-to-plugin` removes an earlier user-mode copy. It removes what
  `--uninstall` removes, keeps your own files, and exits 1 if an edited skill stays and still
  shadows the plugin (`--force` removes edited files too). **It keeps
  `~/.copilot/agents/zethus.agent.md`:** it can only see a plugin the Copilot CLI recorded, and
  IntelliJ lists a custom agent from that folder or from a plugin installed *in IntelliJ*, never
  from the CLI's plugin install. Deleting the file on an IntelliJ machine made the agent vanish
  from the dropdown. If the agent then shows twice, run it again with `--drop-agent`.
- In a repo with the kit in `.github/zethus/`, the plugin's hook prints nothing: the repo's copy is
  in charge there.
- If it finds a user-mode copy, the hook injects only a line telling the agent to offer to run
  the migration itself, as a picked choice, since it deletes files outside the repo. That covers a
  plugin installed by VS Code or IntelliJ, which the installer may not see.

#### What each install gives, on each host

"Plugin" means installed in that host: the Copilot CLI, VS Code and IntelliJ each keep their own
plugin list, and installing in one does not install in another. `install.py --user` and
`--target` need no plugin support.

| Install | Copilot CLI | VS Code | IntelliJ |
|---|---|---|---|
| **Plugin, installed in that host** | Agent, skills, working agreement, `sessionStart` hook (with the version line), `agentStop` and `userPromptSubmitted` stop guard, outbound approval guard | Same, hooks in preview | Agent, skills and hooks listed; hooks not yet seen running |
| **`install.py --user`** (no plugin) | Agent, skills, working agreement. No hooks, so no version line and no stop guard | Same | Same, from `~/.copilot/agents`, `skills` and `instructions` |
| **`install.py --target`** (repo) | Same as `--user`, for that repo, committed | Same | Same |
| **Plugin in the CLI only, plus `--migrate-to-plugin`** | Everything the plugin gives | Nothing, unless also installed there | Agent only, because the migration keeps the user-level agent; skills and agreement are gone until the plugin is added in IntelliJ |

The `agentStop` guard, the outbound approval guard and the `Plugin version:` line in the session
announcement come **only** from a plugin install, because only a plugin carries `hooks.json`. `install.py` never writes hooks for
Zethus.

**A machine on the non-plugin install gets the current prompts** (the agent, skills and working
agreement) by pulling the clone and re-running the installer; it updates the files it wrote,
leaves edited ones and asks for `--force` to overwrite them:

```bash
git pull
python zethus/install.py --user            # or: --target path/to/repo --force
```

Restart the IDE afterwards. Moving to the plugin on IntelliJ: add the marketplace and install
**zethus** in IntelliJ first (*Tools → GitHub Copilot → Customizations → Plugin Marketplaces*),
confirm the agent is in the dropdown, and only then run `--migrate-to-plugin`.

#### One plugin, two layouts

The Copilot CLI and IntelliJ look for a plugin's agent and hooks in places that don't overlap, so
Zethus ships both:

| Host | Reads the agent from | Reads hooks from |
|---|---|---|
| Copilot CLI (1.0.105, 1.0.106-2) | `com.github.copilot/agents/` only, because `plugin.json` declares the Agent Plugins 1.0 `$schema` | `com.github.copilot/hooks/hooks.json` only |
| IntelliJ's Copilot language server (plugin 1.20.0, server 1.555.7) | `agents/` at the plugin root | `hooks.json`, else `hooks/hooks.json`, at the root |

With only the first layout, IntelliJ listed the 32 skills but no agent and no hook. Neither host
reads the other's place, so nothing loads or fires twice there. `plugin.json` can't point IntelliJ
at `com.github.copilot/` instead: the 1.0 schema is closed, and the CLI ignores unknown keys and
logs each one as an error. The files under `com.github.copilot/` are the canonical ones, and the
ones `install.py` copies. [`scripts/sync_zethus_plugin_root.py`](../scripts/sync_zethus_plugin_root.py)
writes the root copies from them. VS Code hasn't been checked against either layout: if it
reads both places, it would load the agreement twice.

**What was tested.** On Windows, with a temporary `COPILOT_HOME`:

- **Copilot CLI:** a local marketplace on 1.0.105 (`--no-auto-update`) and 1.0.106-2, both from npm
  copies. The model quoted the kit root the hook announced, the hook ran once per session, and the
  **zethus** agent loaded. Before the root copies existed, a GitHub marketplace on 1.0.106-2 also
  ran a bundled script from that root.
- **IntelliJ:** its bundled language server, driven over stdio with a sandboxed home. It added a
  local marketplace, installed **zethus** through its own install call, and listed the `zethus`
  agent, the `SessionStart` hook and all 32 skills. It only lists the hook; nothing here ran the
  hook inside the IDE.
- **VS Code:** nothing has been run, so its steps rest on its docs and settings screens.

### Install with `install.py`

Two more modes. Pick one per machine and repo; they don't need each other.

### Install into a repository

```bash
git clone https://github.com/kumouri/mesmer-grimoire.git
python mesmer-grimoire/zethus/install.py --target path/to/your-repo --dry-run   # see the plan
python mesmer-grimoire/zethus/install.py --target path/to/your-repo
```

Then, in the target repo:

1. Edit `.github/zethus.config.json`. Set `gates.steps` to mirror your CI workflow, gate for gate.
   `run-local-gates.py --list` shows what it would run.
2. Commit the `.github/` changes in a PR like any other change.
3. In your Copilot chat, pick the **zethus** agent to run the whole procedure. Or invoke a single
   skill, such as `/write-spec-minimum` or `/fresh-eyes-investigation`, on its own.

If the repo already has a `.github/copilot-instructions.md`, the installer leaves it alone and
installs the rules as `.github/instructions/zethus.instructions.md` with `applyTo: "**"`. Copilot
combines path-specific and repository-wide instructions, so both apply. Copying by hand works too:
the *Installs to* column above is the whole mapping.

Repo mode never deletes anything. If you are upgrading a repo from a kit where the PR skill was
called `pr-description`, delete `.github/skills/pr-description/` in the same PR, unless it is
Amphion's skill of that name (the shared core's, which `--with-core` installs). User mode removes files that left the kit by itself.

### Install for your user account (every repo, no commit)

```bash
python mesmer-grimoire/zethus/install.py --user --dry-run   # see the plan
python mesmer-grimoire/zethus/install.py --user
python mesmer-grimoire/zethus/install.py --user --uninstall # later, to remove it
```

Add `--jetbrains-legacy` only for an older JetBrains Copilot plugin that doesn't read
`~/.copilot/instructions` (see the support table below).

| Kit piece | User-mode location |
|---|---|
| Working agreement (`copilot-instructions.md`) | `~/.copilot/instructions/zethus.instructions.md`, with `applyTo: "**"`. Your own `~/.copilot/copilot-instructions.md` is left alone. |
| `com.github.copilot/rules/zethus-docs.instructions.md` | `~/.copilot/instructions/zethus-docs.instructions.md` |
| `com.github.copilot/agents/zethus.agent.md` | `~/.copilot/agents/` |
| `skills/<name>/` | `~/.copilot/skills/<name>/` |
| Templates, scripts | `~/.copilot/zethus/templates/`, `~/.copilot/zethus/scripts/` |
| Example config | `~/.copilot/zethus/config.example.json`, for reference only |
| Working agreement, for older JetBrains builds | Only with `--jetbrains-legacy`: `global-copilot-instructions.md` in JetBrains' Copilot folder, and only if you don't have one |

The installed Markdown is rewritten on the way. Every `<kit root>/…` path becomes the absolute
path of your user-level copy, and each mention of the config lists the full resolution order
below. So the agent and skills run `python <home>/.copilot/zethus/scripts/run-local-gates.py`
from any repo.

The user install is careful about your files:

- **A file it didn't write is never overwritten**, even with `--force`. If you already have a
  `~/.copilot/skills/zethus-pr-description/`, for example, it stops, lists the clash, and writes nothing.
- Every file it writes is recorded with its SHA-256 in `~/.copilot/zethus/install-manifest.json`.
  Re-running it upgrades the files you haven't edited. A kit file you *have* edited is a conflict
  unless you pass `--force`.
- `--uninstall` removes only the manifest's files that you haven't edited (`--force` removes
  edited ones too), then any folders that became empty. Your own files, including
  `~/.copilot/zethus/config.json`, stay.
- It writes no `config.json`. A user default holding example gates would override discovery in
  every repo, so `npm run lint` would run in a Maven project.

`~/.copilot` is used even when `COPILOT_HOME` is set. Only the Copilot CLI honours that variable, so
a kit installed there would be invisible to VS Code and JetBrains.

#### Which Copilot clients read the user-level files

VS Code and the CLI were checked against GitHub's and VS Code's documentation in September 2026.
The JetBrains column rests on something stronger than the docs: a user's own IntelliJ settings
screen (below). User-level files are local, so **the Copilot cloud agent on github.com never sees
them**; it needs repo mode.

| Piece | VS Code Copilot Chat | Copilot CLI | JetBrains (IntelliJ etc.) |
|---|---|---|---|
| Agent, `~/.copilot/agents/` | Yes ([docs][vsc-agents]) | Yes ([docs][cli-ref]) | Yes: a default location in the settings screen ([changelog][jb-agents] agrees) |
| Skills, `~/.copilot/skills/` | Yes ([docs][vsc-skills]) | Yes ([docs][cli-skills]) | Yes: a default location in the settings screen ([docs][gh-skills] agree). Older builds: see bug #1517 below |
| Instructions, `~/.copilot/instructions/*.instructions.md` | Yes ([docs][vsc-instructions]) | Yes ([docs][cli-instr]) | Yes: a default location in the settings screen. The docs still describe only `global-copilot-instructions.md` ([docs][jb-instr]) |
| Hooks, `~/.copilot/hooks/` (`--with-mnemosyne`) | Not checked | Not checked | Yes: a default location in the settings screen |
| JetBrains `global-copilot-instructions.md` (`--jetbrains-legacy` only) | — | — | Windows: `%LOCALAPPDATA%\github-copilot\intellij\`. macOS: `~/.config/github-copilot/intellij/`. **Linux: not documented**, so the installer skips it and says so ([docs][jb-instr]) |

**The JetBrains evidence.** In September 2026, the IntelliJ Copilot settings page *Tools → GitHub
Copilot → Customizations* listed these default locations, all enabled. The plugin version wasn't
visible, so it is unknown which build introduced them.

| Setting | Default locations |
|---|---|
| Instruction File Locations (`*.instructions.md`) | `.github/instructions`, `~/.copilot/instructions` |
| Agent File Locations (`*.agent.md`) | `.claude/agents`, `.github/agents`, `~/.copilot/agents` |
| Skill File Locations (folders of `SKILL.md`) | `.agents/skills`, `.claude/skills`, `.github/skills`, `~/.agents/skills`, `~/.claude/skills`, `~/.copilot/skills` |
| Prompt File Locations (`*.prompt.md`) | `.github/prompts`, `~/.copilot/prompts` |
| Hook File Locations (`*.json`) | `.github/hooks`, `~/.copilot/hooks` |

The same page has toggles for organization instructions, `AGENTS.md` and `CLAUDE.md` (nested
variants experimental), plus a *Plugin Marketplaces* list.

**Older JetBrains builds.** Before this settings page, the docs described one global instructions
file, `global-copilot-instructions.md`, and no `~/.copilot/instructions` ([docs][jb-instr]). An open
report says user-level `.copilot` skills weren't detected on Windows ([#1517][jb-skills-bug]). If
your plugin has no *Customizations* page, or the kit doesn't show up:

- update the plugin; or
- re-run with `--jetbrains-legacy` to also write `global-copilot-instructions.md`.

Don't use the flag on a current build. Copilot would then read the working agreement twice, once
from each file.

Sources, with the sentence each claim rests on:

- [VS Code: custom agents][vsc-agents]: Agent Host reads agents "from the selected host's folder",
  `~/.copilot/agents` or `~/.claude/agents`.
- [VS Code: agent skills][vsc-skills]: personal skills in `~/.copilot/skills/`, `~/.claude/skills/`
  or `~/.agents/skills/`.
- [VS Code: custom instructions][vsc-instructions]: "For personal, always-on instructions in Copilot
  Agent Host sessions, use `~/.copilot/copilot-instructions.md`", and "User instructions in Agent
  Host folders, such as `~/.copilot/instructions` … do not roam through Settings Sync."
- [VS Code: Copilot settings reference][vsc-settings]: the defaults of `chat.agentFilesLocations`,
  `chat.agentSkillsLocations` and `chat.instructionsFilesLocations`, each deprecated and used only
  by the Local agent.
- [Copilot CLI: customization reference][cli-ref]: user agents in `~/.copilot/agents/` load first.
- [Copilot CLI: add skills][cli-skills]: personal skills in `~/.copilot/skills` or `~/.agents/skills`.
- [Copilot CLI: add custom instructions][cli-instr]: `$HOME/.copilot/copilot-instructions.md` and
  `$HOME/.copilot/instructions/**/*.instructions.md`; `COPILOT_HOME` replaces `$HOME/.copilot`.
- [About agent skills][gh-skills]: lists `~/.copilot/skills` and `~/.agents/skills` for agent mode
  in IDEs, JetBrains included.
- [GitHub changelog, 2026-05-13][jb-agents]: in JetBrains, "define custom agents at the global level
  using the `.agent.md` file under `~/.copilot/agents`."
- [copilot-intellij-feedback #1517][jb-skills-bug]: open report that the JetBrains plugin doesn't
  detect user-level `.copilot` skills on Windows. It predates the settings screen above.
- [Repository instructions in your IDE, JetBrains tab][jb-instr]: a global
  `global-copilot-instructions.md` on macOS and Windows. The page documents no path-specific
  instruction files for JetBrains, and no Linux location. The settings screen above contradicts
  the first point for current builds.

Notes:

- VS Code has two kinds of session. **Agent Host** sessions (the Copilot or Claude harness) read
  `~/.copilot/` directly ([agents][vsc-agents], [instructions][vsc-instructions]). **Local
  agent** sessions read the folders listed in `chat.agentFilesLocations`,
  `chat.agentSkillsLocations` and `chat.instructionsFilesLocations`. All three default to include
  `~/.copilot/agents`, `~/.copilot/skills` and `~/.copilot/instructions` ([docs][vsc-settings]).
  Those settings are deprecated but still work, and they are also how you would add another folder.
- Files under `~/.copilot/` don't roam through Settings Sync ([docs][vsc-instructions]). Run the
  installer on each machine.
- In JetBrains, the settings page above is where to look if the **zethus** agent doesn't appear.
  Check that `~/.copilot/agents` and `~/.copilot/skills` are listed and enabled.
- With `--jetbrains-legacy`, an existing `global-copilot-instructions.md` is left alone. Paste the
  rules from `~/.copilot/instructions/zethus.instructions.md` into it yourself. On an older build,
  the path-scoped docs rules have no user-level equivalent.
- No current documentation lists a **repository** `.copilot/` folder for agents, skills or
  instructions; the repo-level folders are `.github/`, `.claude/` and `.agents/`. Zethus uses a
  repo's `.copilot/` only for its own untracked config (below).

#### Config for user-level use

The scripts take the first config they find. `--config` beats all of them. Two keys are the
exception, `identity` and `docs.localDir`. Each is read from every file, most personal first
(`--config`, `$ZETHUS_CONFIG`, `.copilot/zethus.config.json`, `~/.copilot/zethus/config.json`, then
`.github/zethus.config.json` and `.claude/amphion.config.json`), so a team's committed config never
hides your own name, or your choice to [keep specs and ADRs local](docs/local-docs.md). In a
linked worktree, `docs.localDir` alone is also read from the main checkout's untracked
`.copilot/zethus.config.json`, right after the worktree's own.

| # | Location | Use it for |
|---|---|---|
| 1 | `.github/zethus.config.json` | The team's committed answers (repo mode). |
| 2 | `$ZETHUS_CONFIG` | A path, relative to the repo root unless absolute. Point it anywhere. |
| 3 | `.copilot/zethus.config.json` | Per-repo answers you may not commit. Keep it untracked (below). |
| 4 | `.claude/amphion.config.json` | Amphion's config; the shared keys mean the same thing. |
| 5 | `~/.copilot/zethus/config.json` | Your defaults for every repo, such as `commits.aiTrailer` and `identity`. Leave `gates` out unless every repo you use runs the same gates. |
| — | *(none)* | Discovery from the repo's build files, then ask. |

To keep a per-repo config out of git without touching the repo's `.gitignore` (which is itself a
tracked change), use the clone's private exclude file:

```bash
mkdir -p .copilot
cp ~/.copilot/zethus/config.example.json .copilot/zethus.config.json   # then edit it
echo ".copilot/" >> .git/info/exclude
git status --short          # .copilot/ must not appear
```

In a worktree, `.git` is a file, not a folder. `git rev-parse --git-path info/exclude` prints the
exclude file to use.

For a Maven project on Windows, discovery alone gives `./mvnw.cmd -B verify` if the repo has the
wrapper, else `mvn -B verify`, which resolves to `mvn.cmd`. To mirror a CI that runs
`mvn verify`, write that gate explicitly:

```json
{ "gates": { "steps": [ { "name": "maven verify", "command": "mvn -B verify" } ] } }
```

### Add Mnemosyne in the same step

[Mnemosyne](../mnemosyne/README.md) is the reflexion memory whose hooks record lessons-capture
candidates while Zethus works. `--with-mnemosyne` installs it after the kit, in either mode:

```bash
python mesmer-grimoire/zethus/install.py --user --with-mnemosyne --dry-run
python mesmer-grimoire/zethus/install.py --user --with-mnemosyne
python mesmer-grimoire/zethus/install.py --target path/to/your-repo --with-mnemosyne
python mesmer-grimoire/zethus/install.py --user --with-mnemosyne --mnemosyne-repo ~/notes/memory
python mesmer-grimoire/zethus/install.py --user --with-mnemosyne --mnemosyne-copilot-hooks-dir ~/my-hooks
python mesmer-grimoire/zethus/install.py --user --uninstall --with-mnemosyne
```

`--with-core` is the same step with the shared core: it runs the grimoire installer's `core` bundle
for Copilot, which adds the three skills Zethus and Amphion share (`flag-or-fix`,
`resume-interrupted-phase`, the general `pr-description`) and, through the core, Mnemosyne, so it
replaces `--with-mnemosyne`. Those files are recorded in the grimoire installer's own manifest, not
Zethus's, so re-running an older `install.py` over the result leaves them alone. See
[the core](../core/README.md#installing-from-it).

`--with-mnemosyne` doesn't repeat any of Mnemosyne's setup. It calls Mnemosyne's own installer,
[`mnemosyne/install.py`](../mnemosyne/install.py), and passes on `--target` or `--user`,
`--dry-run`, `--uninstall`, `--migrate-to-plugin`, `--mnemosyne-repo` (as `--repo`) and
`--mnemosyne-copilot-hooks-dir` (as `--copilot-hooks-dir`). That installer sets up:

- the `mnemosyne-reflexion` package;
- a local git memory repo at `~/repos/mnemosyne-local`, with no remote;
- `MNEMOSYNE_REPO`, set persistently;
- the Claude Code plugin;
- with `--target`, the repo's Copilot hook files, `.github/hooks/mnemosyne.json` and its bridge
  script, which you commit along with the kit;
- with `--user`, the same two files in `~/.copilot/hooks`, for every repo. The IntelliJ plugin
  [reads that folder](#which-copilot-clients-read-the-user-level-files) and can add others;
  `--mnemosyne-copilot-hooks-dir` writes to one of those instead. These files aren't committed, and
  a repo that has its own copy doesn't fire twice.

The [Mnemosyne README](../mnemosyne/README.md#install) has the details. Mnemosyne runs only after
the kit installs cleanly (an uninstall or a `--migrate-to-plugin` runs both), and the run's exit
code is the worse of the two. `--force` isn't passed
on, so an existing `MNEMOSYNE_REPO` pointing somewhere else, or a hook file you edited, stops the
Mnemosyne step until you run its installer yourself with `--force`.

### Configuration

Every key is optional. Where a value is missing, the scripts and agent work it out from the
repository, then ask.

Where the config file lives is covered in [Config for user-level use](#config-for-user-level-use).
The keys are the same in every location.

To set up a new repo, ask for the [`zethus-setup-repo`](skills/zethus-setup-repo/SKILL.md) skill: it reads
the repo, recommends a value and a reason for every key below, asks you with the question tool to
confirm or change them, then writes the file and checks it. To set one branch's parent and update
type, use [`zethus-branch-base`](skills/zethus-branch-base/SKILL.md).

| Key | Used by | Meaning |
|---|---|---|
| `branchModel.base` | agent, `zethus-pr-description`, `docs-sync-check`, `base-freshness` | The default base: the integration branch. Default: `develop` if it exists, else the default branch. |
| `branchModel.bases` | agent, `base-freshness`, `pre-push-gates`, `zethus-pr-description`, `implement-phase` | Branch name or glob → that branch's base, e.g. `{"epic/search": "develop", "search/*": "epic/search"}`. An exact name beats a glob, the glob with the most literal characters beats the rest, and a tie is an error. A base from the map has its own base, up to `branchModel.base`. Unset or `{}`: every branch's base is `branchModel.base`, as before. See [Per-branch bases](#per-branch-bases). |
| `branchModel.style` | agent, `implement-phase`, `zethus-pr-description`, `base-freshness` | `"branch-per-change"` (default): a new branch per change, cut from the freshly fetched base, one branch and PR per phase, each phase stacked on the previous one's pushed branch. `"rebase"`: one long-lived branch kept up to date with the base (the name is historical: it merges like every style unless `branchModel.update` says `"rebase"`); phases are commit series on it, every diff is taken against the merge-base with `origin/<base>`, and the PR body says when the base came in. `"pr-later"`: one working branch like `rebase`, but the next phase starts once the previous one is committed with green gates, the branch is pushed as a backup, and no PR opens until you say so. See [Branch models](#branch-models). |
| `branchModel.update` | `base-freshness`, agent, `pre-push-gates`, `zethus-pr-description`, `implement-phase` | How a stale branch is brought up to date, in every style: `"merge"` (default) merges `origin/<base>` into it, a merge commit, so nothing is rewritten, no force push is needed, and the only approval is the push's; `"rebase"` rebases it, asking first for a published branch and again for the force push. An install with no such key merges, whatever its `branchModel.style`. A branch's `branchModel.updates` entry overrides it. See [Branch models](#branch-models). |
| `branchModel.updates` | `base-freshness`, agent, `pre-push-gates`, `implement-phase` | Branch name or glob → `"merge"` or `"rebase"`: how that branch is brought up to date, resolved like `branchModel.bases` (an exact name beats a glob, the most specific glob wins, a tie is an error). Unmatched branches use `branchModel.update`. For example `{"epic/*": "merge", "spike/*": "rebase"}` keeps long-running branches that others build on merging, and lets short throwaway ones rebase. Unset or `{}`: every branch uses `branchModel.update`. See [Branch models](#branch-models). |
| `branchModel.maxBehind` | `base-freshness`, agent, `pre-push-gates` | How many commits the branch may be behind `origin/<base>` before a freshness checkpoint (Stage 0, and the pre-push gates) brings it up to date before continuing. Default `0`: any commit behind means the agent updates it first. |
| `gates.steps[]` | `run-local-gates` | Ordered `{name, command, exitCode?, cache?}`. `command` is a string or an argv list; there's no shell. `"cache": false` makes the Stage 0 survey run that gate even when it reuses a cached survey, for a gate that pulls dependencies that move under one commit. |
| `baselineGates.cache`, `baselineGates.cacheHours` | `baseline-gates survey` | Whether the Stage 0 survey reuses a result whose every input matches (default `true`; `$ZETHUS_BASELINE_CACHE=off` also turns it off), and for how many hours (default `24`). `run-local-gates` never reuses one. See [the survey cache](docs/check-cost.md#1-a-result-cache-for-baseline-gatespy-survey). |
| `gates.lint` / `.build` / `.test` / `.mandatedChecks[]` | `run-local-gates` | Amphion's gate keys, read when `gates.steps` is absent. A mandated check with only a prose `expect` shows as **MANUAL** (not checked). |
| `spec.dir`, `spec.templates.{full,minimum}` | `new-spec` | Default `docs/specs`, and the kit's templates. |
| `adr.dir`, `adr.template` | `new-adr` | Default `docs/adr`, and the kit's template. |
| `docSync.map[]` | `docs-pointer-check --sync-base` | `{doc, describes[globs]}`: which code each doc describes. Globs use `fnmatch` rules, so `*` also matches `/`. |
| `docs.pointerIgnore[]` | `docs-pointer-check` | Markdown files to skip, such as generated changelogs. |
| `docs.localDir` | `new-spec`, `new-adr`, `docs-location`, `docs-pointer-check`, `run-local-gates`, `gate-remediation-check`, `baseline-gates scope`, the `sessionStart` hook, agent | Keep specs and ADRs out of git: a folder inside the repo, such as `.copilot/zethus`, that the clone's `.git/info/exclude` ignores (`docs-location.py --exclude` adds the line). `spec.dir` and `adr.dir` are read relative to it. Read most personal first, like `identity`, so set it in the untracked `.copilot/zethus.config.json`; in a linked worktree the folder is the main checkout's. A writer refuses (exit 2) when git would see the file; no tracked file, commit message or PR body may name a local doc (`docs-pointer-check.py --local-leaks`), and the PR body states the decisions inline. Readers also read the tracked `spec.dir`, for specs committed before the switch. The folder is a git repo of its own with no remote, and each write is a commit there. Unset or `""`: committed, as before. See [keep specs and ADRs local](docs/local-docs.md). |
| `commits.aiTrailer` | agent | The co-author trailer that AI-assisted commits carry. |
| `commits.signature` | agent | The line Zethus signs its commits with, just before the trailer block. Default `"— Zethus"`; `""` means no signature line. It goes alongside `commits.aiTrailer`, never instead of it. See [Signed commits](#signed-commits). |
| `identity.name`, `identity.handle` | `identity.py`, `new-adr`, `new-spec`, the `sessionStart` hook, agent | Who Zethus works for, written as you write it, in every field that records who asked, approved or decided. Highest priority, before `git config user.name` and `gh api user`. Set it in a personal config, not the committed one; `identity.py --save --name "…"` writes it. See [name the person, never a placeholder](docs/identity-of-the-person.md). |
| `plan.checklist` | agent | `"auto"` (default): the plan goes in the todo tool where the agent has one, else as a checklist in every reply. `"always"`: the checklist goes in every reply as well, for a surface that accepts the tool but doesn't show it. See [Seeing the plan](#seeing-the-plan). |
| `oneOff.confirm` | agent, [`run-one-off`](skills/run-one-off/SKILL.md) | `false` (default): a one-off command runs under the host's own permission prompt alone — the person asking is the go-ahead. `true`: the agent asks once, with the question tool, before running a one-off. Extra caution is a setting, never a new wall the agent invents. |
| `memory.*` | [Mnemosyne](../mnemosyne/README.md#lessons-capture), when installed: its hooks, and the candidates `new-adr` and `run-local-gates` hand it | Lessons capture: `enabled` (default `true`) and `mode` (`"shadow"`, the default, records candidates only; `"active"` stores and asks), plus the watched paths, signals and standard thresholds. One schema for Zethus and Amphion: [`core/memory.schema.json`](../core/memory.schema.json). |
| `jenkins.baseUrl` | [`jenkins-cli`](skills/jenkins-cli/SKILL.md), [`scripts/jenkins-url.py`](scripts/jenkins-url.py) | This repository's Jenkins controller, e.g. `https://jenkins.example.com`: an http(s) URL, trailing slash trimmed. Read first. Unset: the variable named by `jenkins.baseUrlEnv`. Both empty: the skill asks once and never guesses a URL or reuses one from another repository. See [Jenkins base URL](#jenkins-base-url). |
| `jenkins.baseUrlEnv` | `jenkins-cli`, `jenkins-url.py` | The environment variable read when `jenkins.baseUrl` is unset. Default `JENKINS_URL`, the name `jenkins-cli.jar` itself reads. |
| `jenkins.jobPath` | `jenkins-cli`, `jenkins-url.py` | Optional. The folder path to this repository's job on the controller, slash-separated (`team/app`). It becomes `/job/team/job/app` on the base URL, each name percent-encoded. Unset: the skill asks which job, or lists them. |

### Jenkins base URL

`jenkins.baseUrl` is the one place a repository says where its Jenkins is. Anything that needs the
URL (the `jenkins-cli` skill's REST calls, its jar download from the controller) asks
[`scripts/jenkins-url.py`](scripts/jenkins-url.py), which resolves it in this order and says which
step answered:

1. `jenkins.baseUrl` in the Zethus config (`config`).
2. The environment variable `jenkins.baseUrlEnv` names, `JENKINS_URL` by default (`env`).
3. Neither: exit `1`, and the skill asks the person once and offers to save the answer as
   `jenkins.baseUrl`. It never guesses, never reads a URL out of a remote, a Jenkinsfile or a build
   log, and never reuses one seen earlier.

A value that is not an http(s) URL exits `2`; it is reported, not repaired. If the repository's job
sits in folders on the controller, set `jenkins.jobPath` to `team/app` and the script prints the
job's URL as `<baseUrl>/job/team/job/app`. Commit a placeholder host in the shared config and put
the real one in an untracked `.copilot/zethus.config.json` or `~/.copilot/zethus/config.json`.
Credentials are never config: `JENKINS_USER` and `JENKINS_API_TOKEN` stay in the environment.

### Branch models

Zethus assumes nothing about how long a branch lives. It keeps the base fresh unless you say to
work on the branch as it stands. The style lays out branches and PRs; how a stale branch is
brought up to date is a separate key, `branchModel.update`, the same in every style: a merge from
the base by default.

| | `branch-per-change` (default) | `rebase` | `pr-later` |
|---|---|---|---|
| Branches | A new one per change, cut from `origin/<base>` | One long-lived branch, kept up to date with `origin/<base>` (the style's name is historical) | One working branch, kept up to date like `rebase` |
| Phases | One branch and one PR each, Phase 0 first; each branch stacked on the previous phase's, its PR targeting that branch | One commit series each, on the same branch, Phase 0 first, pushed to the same PR | One commit series each, on the same branch, Phase 0 first; no PR |
| Next phase starts | Once the previous phase is committed, green on the gates and pushed. Its PR need not be merged | The same | Once the previous phase is committed with green gates. No PR and no merge needed; pushing is a backup, not a gate |
| PR | One per phase | One per feature | None until you say to open one; then one per feature, as in `rebase` |
| Spec says | `in review (PR #n)`, then `merged (PR #n)` | The same | `on branch (<sha>)` once pushed, `committed (<sha>)` while local; `in review` only once the PR opens |
| Diff base | `origin/<base>...HEAD`; for a stacked phase, `origin/<previous-phase>...HEAD` | The merge-base with the freshly fetched `origin/<base>`, never a local ref | The same as `rebase` |
| Merging | A person merges the stack bottom-up, when their process allows; GitHub retargets the next PR to `<base>` | A person merges the one PR, when the feature is done | The same as `rebase`, once the PR exists |
| Base moved (`update: "merge"`, default) | Merge it in bottom-up, each phase branch merging the one below; plain pushes, each with its push approval | `git merge origin/<base>`; a plain push; the PR body says the base came in | The same; the spec's *As built* list says the base came in |
| Base moved (`update: "rebase"`) | Ask before a published-stack rebase; after gates, ask separately before each force push with `--force-with-lease` | Ask before each force push with `--force-with-lease`; the PR body names the new base | Ask before each force push with `--force-with-lease` if published; the spec's *As built* list names the new base |

No style waits for a merge to start the next phase. See
[the next phase starts on push](docs/phase-advance-on-push.md) for why, and for a stack whose lower
PR was squash-merged. Use `pr-later` on a busy, closely watched repo where an open PR, even a
draft, would draw reviewers or automation before the team wants it; see
[the next phase can start with no PR open](docs/phase-advance-without-pr.md) for what happens when
the PR is finally opened.

In every style, the agent runs `base-freshness.py` at **exactly two** points per change:

1. **Stage 0 · Orient** — before any work, so the branch is cut from, or brought up to date with, a
   base just confirmed current;
2. **`pre-push-gates`** — immediately before the push and the PR, so the gates, the diff and the PR
   body are against the base as it stands now.

The stages in between don't re-run it. A stale base doesn't look stale — diffs, measurements and
research notes taken on one quietly compare branch drift instead of the change, and the PR can
revert work that already landed — so the check counts commits rather than trusting the checkout.
But that only *costs* something when the branch is created and when a diff leaves the machine,
which is what makes two checkpoints enough and seven pure interruption
([the cadence decision](docs/base-freshness-cadence.md)). A stage that needs the merge-base to
diff against gets it from `--merge-base-only`, which prints that one line and exits 0 whatever
the branch's freshness.
Raise `branchModel.maxBehind` only as a recorded decision; the default of `0` means any commit
behind is caught at the checkpoint.

When a checkpoint finds the branch stale, the agent merges `origin/<base>` into it (a stack
bottom-up, each phase branch merging the one below), resolves conflicts in the merge keeping both
sides' intent, re-runs the check and the gates, and pushes as usual. Nothing is rewritten, so
there is no force push, and the only approval is the push's. It stops only when the fetch still
fails after it has retried and diagnosed it (naming the credential or access it needs), or when a
conflict needs a decision the spec and the diff can't make; it then names the hunk and why, with
the merge paused cleanly or aborted ([the steps](skills/pre-push-gates/SKILL.md#bring-a-stale-branch-up-to-date),
[the decision](docs/base-freshness-cadence.md#amendment-2026-12-09-merge-the-base-in-and-skip-the-update-when-asked)).
To rebase instead, set `branchModel.update` to `"rebase"`, or set it for some branches only in
`branchModel.updates` (a name or glob to `"merge"` or `"rebase"`): the agent then asks before
rewriting a published branch, and again for the exact `--force-with-lease` push, and says so in
the PR. Merge is the default, for every branch, because Zethus can't see who has built on a
branch: merging the base into a long-running branch leaves every branch on top of it valid, your
own stacked ones and a teammate's alike, where rebasing it makes each of them rebase in turn
([the decision](docs/base-freshness-cadence.md#amendment-2026-12-24-merge-or-rebase-per-branch-and-merge-by-default)).
Under a merge nothing is ever force-pushed: commits someone else pushed to the branch are merged
in first, and the approval hook holds `git pull --rebase` as a rebase. Under a rebase, the report
names what it can see is built on the branch, and warns when a rebase would drop merge commits
from earlier updates.

**Skipping the update.** Say so ("don't update the branch", "just do this quickly", "work on it as
is") and the agent works on the branch as it stands, at both checkpoints, for that task: it says in
one line how many commits behind the branch is and carries on. It asks nothing back, and no config
changes.

```json
{ "branchModel": { "base": "develop", "style": "rebase", "update": "merge",
                  "updates": { "spike/*": "rebase" }, "maxBehind": 0 } }
```

### Per-branch bases

`<base>` above is the branch's own base. For most repos that is `branchModel.base`, the integration
branch, for every branch. In a long-term-branch workflow it isn't: a feature lives on a long-term
branch for weeks, and shorter-lived branches off it, which still last more than a day or two, merge
into it rather than into the integration branch. Map them in `branchModel.bases`:

```json
{
  "branchModel": {
    "base": "develop",
    "bases": { "epic/search": "develop", "search/*": "epic/search" }
  }
}
```

`search/ranking` then has the chain `search/ranking → epic/search → develop`, and every piece that
used `<base>` uses the branch's own:

- **Freshness.** `search/ranking` is checked against the current tip of `origin/epic/search`, and
  `epic/search` against `origin/develop` when it is the branch being worked on. Still two
  checkpoints per change. A child's check also reports, without gating, when its parent is behind
  the parent's own base.
- **The parent moves.** New commits on the parent make the child STALE; it merges
  `origin/epic/search` in. If someone rebased and force-pushed the parent, the report prints an
  `onto` line: the merge brings the rewritten parent in as it is now. Under `branchModel.update:
  "rebase"`, that line is `git rebase --onto origin/epic/search <fork point>`, so the parent's old
  commits don't come back.
- **The parent merges.** Once `epic/search` has merged into `develop` with a merge commit, or is
  deleted from the remote, the report prints `RETARGET`: the child's base is now `develop`, its PR
  is retargeted there, and the map entry can go.
- **Keeping the parent in sync.** The parent takes the integration branch by merge, so nobody's
  branch is rewritten, and each child, which still holds what it was built on, just merges the
  parent in at its next checkpoint. Where the parent's update is `"rebase"` (`branchModel.updates`,
  else `branchModel.update`), one only you build on can be rebased
  with `--update-refs`
  ([how](skills/pre-push-gates/SKILL.md#keep-a-chain-of-bases-in-sync)).
- **PRs and stacks.** A branch's PR targets its base; a stacked phase still targets the previous
  phase's branch, and a `pr-later` branch's one PR targets its base when it opens.
- **Where it lives.** Any config location, like the other keys: committed for a team's shared
  chain, or the untracked or user-level file for your own.

`base-freshness.py --base-for <branch>` prints the base a branch of that name gets, and why, without
gating, and each run logs its choice. See [each branch has its own base](docs/per-branch-bases.md).

**Setting an entry.** The [`zethus-branch-base`](skills/zethus-branch-base/SKILL.md) skill sets a
branch's parent (`branchModel.bases`) and update type (`branchModel.updates`), for a name or a glob.
It shows `--base-for` before and after, warns when the new entry ties with or hides another, and
recommends merge unless the branch is unshared or the repo-wide `branchModel.update` says otherwise.
It edits through [`scripts/set-branch-base.py`](scripts/set-branch-base.py), which changes only that
entry and leaves the rest of the file as it was.

## Copilot formats used, and where they're documented

The formats were checked against GitHub's and VS Code's documentation in September 2026.

| Piece | Format | Documentation |
|---|---|---|
| Repository instructions | `.github/copilot-instructions.md`, plain Markdown | [Adding repository custom instructions][gh-repo-instructions] · [support matrix][gh-instructions-support] |
| Path-specific instructions | `.github/instructions/*.instructions.md` with `applyTo` | [VS Code custom instructions][vsc-instructions] |
| Copilot plugin | Agent Plugins 1.0: `plugin.json`, `skills/`, `com.github.copilot/{agents,rules,hooks}/`, plus root `agents/` and `hooks/` for IntelliJ ([why](#one-plugin-two-layouts)); catalogue in `.github/plugin/marketplace.json` | [CLI plugin reference][cli-ref] · [VS Code agent plugins][vsc-plugins] · [Agent Plugins spec][ap-spec] |
| Custom agent | `.github/agents/*.agent.md`: `name`, `description`, `tools` | [Custom agents configuration][gh-agents-config] · [Creating custom agents][gh-agents-create] · [VS Code custom agents][vsc-agents] |
| Skills | `.github/skills/<name>/SKILL.md`: `name` (matches the folder), `description` | [About agent skills][gh-skills] · [Creating skills][gh-skills-create] · [VS Code agent skills][vsc-skills] |

**Why skills and not prompt files.** Prompt files (`.github/prompts/*.prompt.md`) work only in
IDEs, are in public preview, and are deprecated in current VS Code in favour of skills. Skills load
in VS Code and JetBrains agent mode, the Copilot CLI, and the Copilot cloud agent, and they can be
invoked by `/name` as well as picked automatically from their description. The agent's tool list
uses GitHub's portable aliases (`read`, `search`, `edit`, `execute`, `web`, `todo`, `agent`),
plus the Copilot CLI's `read_powershell` and `read_bash` and every question tool the approval
hook reads (`ask_user`, `vscode/askQuestions`, `vscode_askQuestions`, `ask_questions`,
`AskUserQuestion`, `request_user_input`), so a host that treats the list as an allowlist still
offers one. Surfaces that don't support a tool ignore it; for example, `web` and `todo` aren't used by the
cloud agent, and `todo` is documented only for VS Code. The agent's plan falls back to a checklist
in its replies wherever `todo` isn't available (see [Seeing the plan](#seeing-the-plan)).

**The limit of enforcement.** Copilot now has a blocking hook: a `preToolUse` hook in
`.github/hooks/*.json` can deny a tool call on the Copilot CLI and the cloud agent
([hooks configuration][gh-hooks]). The plugin now registers a pre-tool approval guard,
a post-tool question-result recorder and a prompt-time reader of chat answers, in both layouts; see
[what it enforces and where it cannot](docs/outbound-approval.md#enforcement-limits-and-installation).
Non-plugin installs still receive prose rules only. Merging remains protected by the
platform's branch protection and the never-merge rule. The existing stop guard remains
separate ([never stop silently](docs/never-stop-silently.md#enforcement-the-stop-guard-hook)).

## Modernization extensions

Two design specs for pluggable Zethus extensions — specialized skill families that recover
business rules from legacy source, pin exact legacy behaviour in a "constitution" before any
rewrite, and add a stage-gate overseer. The shared design and both consuming extensions now have a
v1 build:

| Doc | Targets | Status |
|---|---|---|
| [`docs/modernization-shared.md`](docs/modernization-shared.md) | The shared design both extensions build on: rule recovery, the constitution template, the overseer gate | PARTIAL — v1 built, below |
| [`docs/batch-modernization.md`](docs/batch-modernization.md) | Spring/JPA/JDBC batches, `ksh` scripts, Control-M-scheduled jobs, stored-procedure-heavy jobs; first dialect Oracle/PL-SQL | PARTIAL — v1 built, below |
| [`docs/webapp-modernization.md`](docs/webapp-modernization.md) | Struts, old Spring MVC + JSP, plain JSP/servlets, and thirteen other legacy web targets, ranked | PARTIAL — v1 built, below |

### v1 — batch modernization (Copilot CLI)

Installs the same way as the core kit, alongside it: copy the pieces below into your repo's
`.github/`, or run `install.py` (its skill/script discovery is generic — it finds these
automatically, no separate flag needed). Nothing here is required by the twelve core skills;
install it only if you're recovering rules from legacy batch source.

| Piece | Installs to | Purpose |
|---|---|---|
| [`skills/recover-business-rules`](skills/recover-business-rules/SKILL.md) | `.github/skills/` | The generic rule-recovery shape (in the manner of `research-existing-code`), aimed at legacy source |
| [`skills/dialect-oracle-plsql`](skills/dialect-oracle-plsql/SKILL.md) | `.github/skills/` | Oracle 12c-era PL/SQL reader: packages, triggers, autonomous transactions, a keep/wrap/port disposition per procedure |
| [`skills/batch-type-spring-jpa-jdbc`](skills/batch-type-spring-jpa-jdbc/SKILL.md) | `.github/skills/` | Reading guide for plain Spring JPA/JDBC batch loops — commit boundaries, restart/idempotency, skip policy — no dedicated script; see the skill for why |
| [`skills/batch-type-ksh-scripts`](skills/batch-type-ksh-scripts/SKILL.md) | `.github/skills/` | `ksh` wrapper reader: `getopts` args, exit codes, `trap`, locking, retry/backoff loops |
| [`skills/batch-type-cron-scheduler-wrappers`](skills/batch-type-cron-scheduler-wrappers/SKILL.md) | `.github/skills/` | Scheduler reader, Control-M first: dependency graph + calendar rules, mapped onto a Spring Batch flow or a cloud workflow orchestrator |
| [`templates/constitution.md`](templates/constitution.md) | `.github/zethus/templates/` | The behaviour-constitution artifact: eleven fixed sections (the web-app extension added the last two), each rule cited to the ledger |
| [`templates/fixture-manifest.example.json`](templates/fixture-manifest.example.json) | `.github/zethus/templates/` | Example shape for a golden-master fixture manifest |
| [`scripts/overseer-gate.py`](scripts/overseer-gate.py) | `.github/zethus/scripts/` | The overseer's three script-gates: constitution completeness before Implement, golden-master coverage before Tests report done, and a standing higher-environment-credential detector. Logs to `~/.copilot/zethus/logs/overseer-gate.log`. |
| [`scripts/hla-input-check.py`](scripts/hla-input-check.py) | `.github/zethus/scripts/` | Stops before Stage 2 unless a target HLA document with a default stored-procedure disposition is configured |
| [`scripts/plsql-ddl-intake.py`](scripts/plsql-ddl-intake.py) | `.github/zethus/scripts/` | PL/SQL DDL intake: objects, provenance, wrapped/invisible-body flags, repo-vs-live-extract drift, `DBMS_SCHEDULER`/`DBMS_JOB` batch discovery |
| [`scripts/control-m-reader.py`](scripts/control-m-reader.py) | `.github/zethus/scripts/` | Control-M job-definition reader: dependency graph, calendar rules, Spring Batch flow / Step Functions mapping |
| [`scripts/ksh-wrapper-reader.py`](scripts/ksh-wrapper-reader.py) | `.github/zethus/scripts/` | `ksh` wrapper reader used by `batch-type-ksh-scripts` |
| [`scripts/_ledger.py`](scripts/_ledger.py) | `.github/zethus/scripts/` | Shared rule-ledger and constitution parsing every script above uses |

New config keys these scripts read, all optional (see
[`zethus.config.example.json`](zethus.config.example.json)): `modernization.hlaDoc`,
`overseer.environments`, `overseer.currentEnvironment`, `overseer.credentialCheck.*`.

**Decided and unchanged from the design docs:** the overseer stays a script-gate, no second agent
("script-gates now, agent later"); this build targets the Copilot CLI, matching the base kit's own
primary validation target.

**Deferred, per the batch spec's own "ship the ask's named first target" phasing:**
`batch-type-spring-batch-xml`, `batch-type-stored-procedure-heavy`, and the `dialect-db2-sql-pl` /
`dialect-tsql` / `dialect-postgres-plpgsql` named seams — none built yet, no code or skill files
exist for them. Reporting a flagged credential to security and rotating it stay manual steps in v1;
the overseer's job stops at detection.

### v1 — legacy web-app modernization (Copilot CLI)

Installs the same way, alongside the core kit and the batch pieces above — `install.py`'s discovery
finds these automatically too. Built for this build's own first real target shape: a **hybrid** app
where Struts actions are wrapped in or invoked from Spring MVC controllers, rendering JSP views,
already part-way migrated to REST microservices plus a new frontend (the frontend and the auth
strategy are both read from the target HLA — see
[`docs/webapp-modernization.md`](docs/webapp-modernization.md#open-questions) — never a hardcoded
default).

| Piece | Installs to | Purpose |
|---|---|---|
| [`skills/webapp-target-struts`](skills/webapp-target-struts/SKILL.md) | `.github/skills/` | Struts 1.x/2.x reader: routes, form-beans/validation, session scope, `roles` authz, hybrid Spring delegation |
| [`skills/webapp-target-spring-mvc-jsp`](skills/webapp-target-spring-mvc-jsp/SKILL.md) | `.github/skills/` | Old Spring MVC + JSP reader: routes, view resolution, `@SessionAttributes`, method-security authz, hybrid Struts delegation, already-migrated-to-REST detection |
| [`skills/webapp-target-plain-jsp-servlets`](skills/webapp-target-plain-jsp-servlets/SKILL.md) | `.github/skills/` | Plain JSP + scriptlets/JSTL + servlet reader: `web.xml` routes/authz/session-timeout, inline scriptlet/JSTL logic, and the shared raw `HttpSession` scan every reader's Java sources can use |
| [`skills/webapp-strangler-planner`](skills/webapp-strangler-planner/SKILL.md) | `.github/skills/` | Groups recovered routes into cutover units — per-screen-flow where they share session state, per-route otherwise — and excludes already-migrated routes |
| [`skills/webapp-session-state-to-stateless`](skills/webapp-session-state-to-stateless/SKILL.md) | `.github/skills/` | Classifies every recovered session attribute into one of five stateless destinations, and the auth-shim decision |
| [`templates/fixture-manifest-http.example.json`](templates/fixture-manifest-http.example.json) | `.github/zethus/templates/` | Example shape for an HTTP-shaped, scripted-synthetic-walk golden-master fixture manifest, including a session-carrying fixture sequence |
| [`scripts/webapp-hla-input-check.py`](scripts/webapp-hla-input-check.py) | `.github/zethus/scripts/` | Stops before Stage 2 unless the target HLA names a frontend and an auth strategy (`shim`/`replace`) |
| [`scripts/struts-reader.py`](scripts/struts-reader.py) | `.github/zethus/scripts/` | Reader backing `webapp-target-struts` |
| [`scripts/spring-mvc-jsp-reader.py`](scripts/spring-mvc-jsp-reader.py) | `.github/zethus/scripts/` | Reader backing `webapp-target-spring-mvc-jsp` |
| [`scripts/jsp-servlet-reader.py`](scripts/jsp-servlet-reader.py) | `.github/zethus/scripts/` | Reader backing `webapp-target-plain-jsp-servlets` |
| [`scripts/strangler-planner.py`](scripts/strangler-planner.py) | `.github/zethus/scripts/` | Reader backing `webapp-strangler-planner` |
| [`scripts/_routes.py`](scripts/_routes.py) | `.github/zethus/scripts/` | Shared route-manifest shape the three readers emit and the planner consumes |
| [`scripts/_session_state.py`](scripts/_session_state.py) | `.github/zethus/scripts/` | Shared session/state ledger shape, the raw `HttpSession` scan, and the still-reads-`HttpSession` check the overseer uses |

Also extends pieces the batch v1 build shipped, rather than forking them: `templates/constitution.md`
gains two sections, **Session / state** and **Auth shim** (a batch constitution with neither marks
both "No rule found," same as any other inapplicable section); `scripts/overseer-gate.py` gains two
subcommands, `session-state` (a flow can't be marked migrated while any session attribute is
unclassified or still read from `HttpSession` by the new code) and `http-fixtures` (alongside
`golden-master`: HTTP-shaped fixtures have the fields a replay needs, and none looks like it
captured real user data).

**Decided (2026-09-28, Telegram pickers — see
[`docs/webapp-modernization.md`](docs/webapp-modernization.md#open-questions) for the full
rationale):** no hardcoded frontend default (React/Vite and Next.js stay documented guidance for
what to write into the HLA, not an assumption); strangler cutover is per-screen-flow where routes
share session state, per-route otherwise; the auth strategy is read from the HLA, with a missing
answer stopping the pipeline and recommending shim first; HTTP golden masters are a scripted
synthetic walk first, live recording deferred; targets with no clean HTTP boundary get a
constitution convention, not a new skill family.

**Deferred, per Open question 5's own recommendation:** ranked targets 4-16 (JSF, Web Flow, EJB,
SOAP, Velocity/FreeMarker, Wicket, GWT, Vaadin, Seam, Tapestry, portlets, legacy JS frontends,
app-server packaging) — no reader exists for any of them yet; live-traffic golden-master recording;
the OAuth2/OIDC auth-replacement phase itself.

## How it relates to Amphion

[Amphion][amphion] is a spec-to-PR pipeline of six Markdown skills for Claude Code. Zethus uses
the same design where they overlap, rather than duplicating it:

- **One config vocabulary.** The keys that exist in both (`gates.*`, `branchModel.base`) mean
  the same thing. `branchModel.bases`, `branchModel.style`, `branchModel.update`, `branchModel.updates` and `branchModel.maxBehind` are Zethus's
  own; Amphion ignores them. When no Zethus config is found in the repo, the scripts read
  `.claude/amphion.config.json`, so a repo using both answers each question once.
- **Different stages.** Amphion covers what happens *after* the decisions: loading decided
  context, `flag-or-fix` when the spec runs out, `resume-interrupted-phase` when a delegate dies,
  `initialize-ci`, and `log-friction`. Zethus covers the *front* of the process, which Amphion
  assumes already happened: research, specs, ADRs and fresh-eyes investigation. It also covers the
  enforcement, which Amphion leaves to the operator. `implement-phase` points to Amphion's two
  exception handlers rather than re-implementing them; both now ship in the shared core, which
  `install.py --with-core` adds.
- **Shared headings.** Zethus's `zethus-pr-description` keeps Amphion's *Not in this PR (intentional)*
  and *Noticed but out of scope* headings, so `flag-or-fix` deferrals land in the same place.
  `docs-sync-check` keeps the narrow rule Amphion's retired `sync-claude-md` followed: change
  only the docs that describe code this diff touched, in place.
- **Installing both.** Amphion's skills use the same `SKILL.md` format, and Copilot can load
  them. The two PR skills have different names, so both can be installed side by side:
  `zethus-pr-description` is Amphion's `pr-description` plus evidence, what was not checked, and
  decisions. Pick one per repo so the agent doesn't have to choose.

## Jira integration

Two optional, standalone skills that translate between specs and Jira stories. Like the
modernization extensions above, neither is part of the core twelve and both install the same way,
alongside them. Neither writes to Jira without an explicit human approval given in the same
session — see [`docs/jira-skills.md`](docs/jira-skills.md) for what "decent" means and the full
guardrail.

| Piece | Installs to | Purpose |
|---|---|---|
| [`skills/spec-to-stories`](skills/spec-to-stories/SKILL.md) | `.github/skills/` | Turns a Markdown spec into one Jira-ready story per file plus an index, each INVEST-checked with a self-check table and a flag on any failing criterion; groups stories into epics when the spec has phases |
| [`skills/story-enrich`](skills/story-enrich/SKILL.md) | `.github/skills/` | Researches an existing Jira story against the real codebase (via `research-existing-code`, cited to `file:line`) and proposes a human-relevant enrichment plus a diff against the original |
| [`scripts/jira-access.py`](scripts/jira-access.py) | `.github/zethus/scripts/` | Detects a `jira`/`acli` CLI or a REST token in the environment. It sees only the file name, so it can't tell go-jira from `jira-cli`, the tool [`skills/jira-cli`](skills/jira-cli/SKILL.md) documents. An available Jira/Atlassian MCP tool is checked by the skill itself, not this script. Exit codes: `0` CLI or REST found · `1` neither, degrade to pasted input · `2` usage error |
| [`templates/story.md`](templates/story.md) | `.github/zethus/templates/` | One story: user story statement, context, acceptance criteria, out of scope, dependencies, INVEST self-check |
| [`templates/stories-index.md`](templates/stories-index.md) | `.github/zethus/templates/` | The index a batch of stories is listed under, grouped by epic when the spec has phases |

New config keys, all optional (see [`zethus.config.example.json`](zethus.config.example.json)):
`stories.dir`, `jira.cli`, `jira.baseUrlEnv`, `jira.emailEnv`, `jira.tokenEnvVars`.

Unlike the rest of this kit, these two skills also work unmodified under Claude Code — the
`SKILL.md` format is shared between the two harnesses, see
[`docs/jira-skills.md`](docs/jira-skills.md#harness).

## CLI tool skills

Five optional, standalone skills that drive the tools a team already runs, from the terminal.
Like the Jira pair above, none is part of the core twelve, and they install the same way, alongside
them. Each is PowerShell-first with labelled bash equivalents, reads its credentials from the
environment only and never prints them, and shows every write in full and waits for a picked go-ahead
([question tool](docs/ask-with-the-question-tool.md)) before it runs. The skill names carry a `-cli` suffix on purpose: a personal skill of the plain tool name
(`~/.copilot/skills/jira`, say) silently beats a plugin skill of the same name, and a differing file
there stops `install.py --user`.

| Piece | Installs to | Purpose |
|---|---|---|
| [`skills/jira-cli`](skills/jira-cli/SKILL.md) | `.github/skills/` | Jira Cloud or Data Center through `ankitpokhrel/jira-cli`: JQL search, view, create, edit, transition, comment, assign, worklog, epics and sprints. [`story-enrich`](skills/story-enrich/SKILL.md) and [`spec-to-stories`](skills/spec-to-stories/SKILL.md) use it when they reach Jira |
| [`skills/confluence-cli`](skills/confluence-cli/SKILL.md) | `.github/skills/` | Confluence through `cfl`, with a PowerShell REST fallback for the two things `cfl` lacks (comments, labels): CQL search, pages, attachments, spaces |
| [`skills/datadog-cli`](skills/datadog-cli/SKILL.md) | `.github/skills/` | Datadog through the official Pup CLI: logs (with a cursor-paginated REST fallback), metrics, monitors, events, APM spans, dashboards, downtimes |
| [`skills/jenkins-cli`](skills/jenkins-cli/SKILL.md) | `.github/skills/` | Jenkins or CloudBees CI through `jenkins-cli.jar` and the JSON API: jobs, builds, console logs, queue, nodes, plus CloudBees RBAC, service accounts and CasC bundle reload |
| [`scripts/jenkins-url.py`](scripts/jenkins-url.py) | `.github/zethus/scripts/` | Resolves the Jenkins base URL for `jenkins-cli`: `jenkins.baseUrl`, then `jenkins.baseUrlEnv` (default `JENKINS_URL`), never a guess. Exit codes: `0` resolved · `1` none, ask the person · `2` usage error or not an http(s) URL |
| [`skills/sonarqube-cli`](skills/sonarqube-cli/SKILL.md) | `.github/skills/` | SonarQube Server or Cloud: `sonar-scanner` to analyse, the official `sonar` CLI to read projects, quality gates, issues, hotspots and measures |

**Not run live.** The commands were carried over from reviewed research notes. Nobody has run them
against a live Jira, Confluence, Datadog, Jenkins or SonarQube instance. Their checks are
structural, in [`tests/test_zethus_tool_skills.py`](../tests/test_zethus_tool_skills.py): valid
frontmatter, a description under the 1024-character limit that silently drops a longer one, the
safety rules still present, and every PowerShell block passing PowerShell's own parser. The
checklist at the end of each skill lists the live checks to do first.

## Session review

One optional, standalone skill, for use in a workplace where transcripts can't leave. It lists your
local agent sessions, scans the ones you select, pairs each ask with what the agent did, and writes a
short report of failure patterns. It installs the same way as the rest, through all three routes.

A script writes the report, from fixed wording, integers, dates and "Session N" labels, and refuses
to write anything else. Nothing from a transcript reaches it, tool names included, so it can be shown
to someone who must learn nothing about the work. A session it can't parse shows as "could not read",
never as clean. [The guarantee](docs/session-review-guarantee.md) says how this works, what it can't
catch, and which session stores were checked against a real session.

| Piece | Installs to | Purpose |
|---|---|---|
| [`skills/session-review`](skills/session-review/SKILL.md) | `.github/skills/` | The procedure: list, select with the question tool, scan, hand over the file as written |
| [`scripts/session-review.py`](scripts/session-review.py) | `.github/zethus/scripts/` | `list` (on-screen only), `scan --select ...` and `census` (counts per store, file layout and host version only). The report includes *Time by stage*: agent and waiting time per Zethus stage, inferred from the Zethus scripts each session ran. Reads read-only, no network, spawns nothing. Writes the report, by default outside any git working tree, and a run log in the same checked vocabulary, `~/.copilot/zethus/logs/session-review.log` (`ZETHUS_SESSION_REVIEW_LOG`, `off` for none). A refusal has a code, `R1` to `R8`, and prints to stdout and stderr. Exit codes: `0` listed, counted or written · `1` refused · `2` usage error |

New config keys, all optional defaults a flag can also set (see
[`zethus.config.example.json`](zethus.config.example.json)): `sessionReview.listLimit`,
`sessionReview.maxSessions`, `sessionReview.maxReportLines`, `sessionReview.maxTableRows`,
`sessionReview.stallMinutes`. `maxReportLines` doesn't count the appendix of definitions at the
report's end, so the limit never drops what a count means.

## Maintaining this kit

- Keep it **organization-neutral**. It must contain no company, client, or project names and no
  private paths. A project-specific fact goes in a config key, not in the text.
- Keep the skills standalone. Each one must work when invoked alone, and cross-links between skills
  are relative (`../<skill>/SKILL.md`).
- Keep the plugin's version in `plugin.json` and its entry in
  [`.github/plugin/marketplace.json`](../.github/plugin/marketplace.json) equal, and bump both on a
  release: clients use it for update checks. [`tests/test_copilot_plugins.py`](../tests/test_copilot_plugins.py)
  enforces that, and that no skill text says `.github/zethus/`: only `install.py` writes that.
- Keep the scripts stdlib-only, with no shell and no network, and cover them in
  [`tests/test_zethus.py`](../tests/test_zethus.py). That file also enforces Copilot's frontmatter
  rules on every skill, the minimum ⊂ full spec contract, and that this kit's own Markdown has no
  broken pointers.
- Quote any frontmatter `description:` that contains a colon followed by a space. The Copilot CLI
  drops the whole agent or skill on that, with only a log line to show for it;
  [`tests/test_frontmatter.py`](../tests/test_frontmatter.py) parses every agent, mirror and skill.
- Keep the agent file under its budget: 28,000 characters fails, 24,000 warns, against Copilot's
  30,000-character limit on an agent prompt. A new rule goes in the agent file in a few lines; its
  examples, formats and edge cases go in [`zethus-conduct`](skills/zethus-conduct/SKILL.md) or the
  stage's skill, which it links ([why](docs/agent-file-budget.md)).
  [`scripts/check_zethus_agent_budget.py`](../scripts/check_zethus_agent_budget.py) measures both
  copies, or any copy you pass it, such as your own edited one.
- Edit the agent and the hook registration only under `com.github.copilot/`, then run
  `python scripts/sync_zethus_plugin_root.py` to rewrite their root copies. `tests/test_copilot_plugins.py`
  fails while the copies are stale.
- When a Copilot format changes, update the table above along with the files that use it.

## License

[Apache-2.0](../LICENSE) © 2026 Ceryce Armstrong

[amphion]: https://github.com/kumouri/mesmer-grimoire/tree/develop/amphion
[gh-repo-instructions]: https://docs.github.com/en/copilot/how-tos/configure-custom-instructions/add-repository-instructions
[gh-instructions-support]: https://docs.github.com/en/copilot/reference/custom-instructions-support
[vsc-instructions]: https://code.visualstudio.com/docs/copilot/customization/custom-instructions
[gh-agents-config]: https://docs.github.com/en/copilot/reference/custom-agents-configuration
[gh-agents-create]: https://docs.github.com/en/copilot/how-tos/use-copilot-agents/cloud-agent/create-custom-agents
[vsc-agents]: https://code.visualstudio.com/docs/copilot/customization/custom-agents
[vsc-plugins]: https://code.visualstudio.com/docs/copilot/customization/agent-plugins
[ap-spec]: https://agent-plugins.org/specification
[gh-hooks]: https://docs.github.com/en/copilot/reference/hooks-configuration
[gh-skills]: https://docs.github.com/en/copilot/concepts/agents/about-agent-skills
[gh-skills-create]: https://docs.github.com/en/copilot/how-tos/use-copilot-agents/cloud-agent/create-skills
[vsc-skills]: https://code.visualstudio.com/docs/copilot/customization/agent-skills
[vsc-settings]: https://code.visualstudio.com/docs/copilot/reference/copilot-settings
[vsc-todo]: https://code.visualstudio.com/updates/v1_103
[cli-todo]: https://github.com/github/copilot-sdk/issues/1641
[cli-ref]: https://docs.github.com/en/copilot/reference/cli-plugin-reference
[cli-skills]: https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-skills
[cli-instr]: https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-custom-instructions
[jb-agents]: https://github.blog/changelog/2026-05-13-introducing-copilot-cli-agent-and-unified-sessions-view-in-github-copilot-for-jetbrains-ides/
[jb-skills-bug]: https://github.com/microsoft/copilot-intellij-feedback/issues/1517
[jb-instr]: https://docs.github.com/en/copilot/how-tos/configure-custom-instructions-in-your-ide/add-repository-instructions-in-your-ide?tool=jetbrains
