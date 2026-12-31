# Hand off to the next stage, and never stop silently

| Field | Value |
|---|---|
| Status | Accepted |
| Date | 2026-11-01 |
| Deciders | Ceryce Armstrong |
| Source | Ceryce's report of using the kit, 2026-11-01 (below) |
| Enforced where | The `agentStop` / `userPromptSubmitted` hook [`../com.github.copilot/hooks/stop_guard.py`](../com.github.copilot/hooks/stop_guard.py) (see *Enforcement*); *Hand off to the next stage, and never stop silently* and *How you behave at every turn* in [`../com.github.copilot/agents/zethus.agent.md`](../com.github.copilot/agents/zethus.agent.md), with their long form in [`../skills/zethus-conduct/SKILL.md`](../skills/zethus-conduct/SKILL.md) since 2026-11-20; *Keep moving, and never stop silently* in [`../copilot-instructions.md`](../copilot-instructions.md); the **Next** line closing every stage skill, including *On sign-off* in [`../skills/write-spec-full/SKILL.md`](../skills/write-spec-full/SKILL.md) and [`../skills/write-spec-minimum/SKILL.md`](../skills/write-spec-minimum/SKILL.md); `tests/test_zethus.py`. The first version was convention only; the hook was added after a recurrence (below) |
| Supersedes | — |
| Superseded by | — |

## Decision

When a stage's exit condition is met, start the next stage in the same turn; end a turn only at a
listed stop, and end it with where you stopped, what's next and why.

## Context

Ceryce's report, paraphrased: after updating the documentation, the agent ran the pointer check and
`git diff --check`, then stopped. It never started the Phase 0 test implementation that comes next,
and it never said it had stopped. It sat mid-thought, with Copilot showing "processing", until she
interrupted to ask what had happened. She noted that the cause might lie in the model (GPT-6-Luna),
the Copilot CLI or something else rather than in the agent.

Documentation, then Phase 0, is the Stage 2 → Stage 3 transition: after sign-off the agent records
the decisions as ADRs and marks the spec `SIGNED-OFF` (both are doc edits), and Phase 0 is the next
work. The kit as it stood left that handoff implicit:

| What the kit said | Where | The gap |
|---|---|---|
| *On sign-off*: record the ADRs and set the status to `SIGNED-OFF`. Nothing after | `write-spec-full` and `write-spec-minimum` | No next action. Research, Implement and Docs each named theirs (`research-existing-code`'s *Next* section, `implement-phase`'s "Next: that verify step", `docs-sync-check`'s "Next: [pre-push-gates]") |
| The stage table gave each stage an exit condition | the agent file | Nothing said what to do when one is met. The only spelled-out transition was "After the PR opens, go back to stage 3" |
| "While you wait, you may improve the spec" and the header example "waiting for sign-off" | the agent file | The only turn-ending point described anywhere, and no rule on which other points may end a turn, or what a turn that ends must say |
| `test-plan`'s verify step, `pre-push-gates`, `zethus-pr-description` | the skills | No next action either |

`git diff --check` appears nowhere in the kit; the agent added it itself, which is fine. The pointer
check is [`../scripts/docs-pointer-check.py`](../scripts/docs-pointer-check.py), which only reads
files and runs local `git` commands, and exits.

### What the kit can't fix

Copilot showing "processing" for over thirty minutes with no output means the host still held the
turn. By her account both checks had returned, so no kit process was running, and nothing in the
kit runs in the background (*correction, 2026-11-06: true of the kit's own scripts, but a session can
start a command that runs in the background, and the kit had no rule for waiting on one; see the
[addendum](#addendum-2026-11-06-waiting-on-a-background-command)*). A model or CLI that stops emitting mid-turn is outside anything
instructions or scripts control. This record doesn't claim a fix for it. It fixes the gap the kit
does own, at the point where the stall happened, and makes any turn that does end say why. Whether
the missing handoff contributed to the stall can't be shown from the files.

### Why no hook (superseded by *Enforcement* below)

A hook that forces a status line at phase boundaries was considered and not added:

- **It wouldn't have fired.** The turn never ended, so neither `agentStop` nor `sessionStart`
  runs. A stop hook catches a turn that ends silently, not one that never ends.
- **Copilot's `agentStop` wasn't known to block.** It has since been checked: it can (see
  *Enforcement*).
- **The other events don't help.** `sessionStart`'s `additionalContext` reaches the start of a
  session, which the standing instructions already reach on every request, and a
  `userPromptSubmitted` hook's output is dropped (same spec, §3.1).

The rule is held the way the plan rule is ([plan update cadence](plan-update-cadence.md)): in the
agent file, in the working agreement, in each skill's closing line, and pinned by tests.

## Recurrence, 2026-11-03: stopped between Phase 0 and Phase 1

Ceryce's report, paraphrased: two days after the rule above, a session ended its turn after Phase 0
with a short update saying the phase was committed, had no errors and had passed the local gates.
Phase 1 was never started, and nothing in the turn was a listed stop. The plan allowed it to go
on: the work it could do was waiting, and no approval or open question was in the way.

What the files show, and what they can't:

| Question | Finding |
|---|---|
| Was the rule in the text the model saw? | On the machine checked, the installed plugin was the version that already carried it, in the agent file and in both plugin layouts. A different machine's install can't be seen from the repo, and the session didn't announce its plugin version, so a stale install would have been invisible. It now announces it (`sessionStart`) |
| Was anything in code enforcing it? | No. The record above declined a hook; the rule was prose only. The kit has no plan-state file for a hook to read: `_session_state.py` and `_ledger.py` are the web-app session inventory and the rule ledger, not a session plan |
| Did the wording leave a gap? | Yes. The stop table had one row about the end (*the PR is open*) and said nothing about a turn that ends after a commit or green gates but before the push, and nothing treated a progress update as a non-stop. It also had no general rule for the two real walls (an approval, or a question with no citation) or for presenting all of them together |

Which of these was *the* cause can't be told from here: no transcript of the session is in the
repo. The prose was present on the checked install, so the likeliest causes are the missing
enforcement and the wording gap; both are closed below, and the version line closes the third.

## Enforcement: the stop guard hook

[`stop_guard.py`](../com.github.copilot/hooks/stop_guard.py) is registered for two events in the
plugin's hook file:

- **`agentStop`** (Copilot CLI: checked that it can block, and that a block's reason arrives as a
  queued message the model acts on). It reads the last assistant message from the transcript. If it
  is a Zethus turn (it opens with the `Stage N ·` header, or `Answering your question`) and does
  not end with `Stopped at:` and a `Why:` that names a real wall, the hook refuses the stop and
  states the next action. After two
  refusals in a session it lets the turn end, so it cannot trap one.
- **`userPromptSubmitted`**: the fallback for a host whose stop event can't block. If the previous
  turn ended without a real stop, the next prompt carries a reminder to continue first.

It also refuses a Stage 3+ stop that asks leave to move a failing local gate's remediation into the
phase being pushed, even though a decision looks like a wall: [every local gate is green before a
push](gate-remediation-in-the-plan.md), so there is nothing to ask. The Stage 2 planning stop is
exempt, since asking for that ruling there is the point.

Since 2026-11-20 it also refuses a stop outside Stage 2 that asks leave to fix, or to skip, a gate
failure that was already on the base: [Phase -1](phase-minus-one.md) fixes those before Phase 0,
and asks about one it can't fix safely once, at sign-off.

It refuses a stop whose `Why:` is a stale base, too: the agent [rebases a stale branch
itself](base-freshness-cadence.md#amendment-2026-11-10-zethus-rebases-a-stale-branch-itself)
(since 2026-12-09, [by merging the base in](base-freshness-cadence.md#amendment-2026-12-09-merge-the-base-in-and-skip-the-update-when-asked)). A
`Why:` that names a failed fetch or a merge or rebase conflict it can't decide is still a real
stop, and so is one saying the branch was left as it stands at the person's word.

Since 2026-11-10 it also refuses a stop that hands the person a job the agent can do itself
([do the work yourself](do-the-work-yourself.md)): a `Why:` that waits on the person to run,
install, fix or regenerate something, unless it names what only they can give; a failed-fetch
`Why:` that doesn't name the credential or network left; and a done stop over red CI.

Since 2026-11-28 a stop whose `Why:` asks approval for a push, a force push, a rebase or a PR
creation is a stop that none of the refusals above overrides, in either mode: each of those is an
[outbound approval wall](outbound-approval.md).

Since 2026-11-30 it also *accepts* a `Why:` that names something only the person or an admin can
give — access, a permission or grant, a credential or token, SSO, a VPN, or an auth refusal — as a
wall in its own right ([addendum](#addendum-2026-11-30-a-wall-only-an-admin-can-open-is-a-stop)).

Since 2026-12-03 it also accepts a stop whose `Stopped at:` or `Next:` line names the person's
answers or decisions as what it waits on, when the reply lists the questions above the block; one
that says it awaits answers but lists none is refused with a reason that says to list them
([addendum](#addendum-2026-12-03-a-stop-that-awaits-the-persons-answers)). The labels are read
however they are dressed: indented, bulleted, quoted, or bold with the colon inside or outside.

Every run logs one JSON line to `~/.copilot/zethus/logs/stop-guard.log`: `ts` to the
millisecond, `run` (one id per invocation), `ms` (the handler's time; see
[what each check costs](check-cost.md)), the mode, the session id, the verdict, the rule that
decided it (`stop:wall-word:sign-off`, `refuse:progress-point`,
`allow:refusal-cap (…)`, …) and the `Stopped at:`, `Next:` and `Why:` lines it read, each clipped to
300 characters. `ZETHUS_STOP_GUARD_LOG` moves the log, and `off` turns it off. The log is on the
person's own machine and holds the text of those three lines; a log that can't be written is skipped.

Limits, stated plainly:

- The hook cannot see the plan. The kit keeps it in the host's todo tool, which a hook can't read,
  so the test is on the closing block, not on whether a phase is unfinished. A model can still write
  a `Why:` that names a wall it hasn't reached; the hook only catches the progress-report ending.
- The transcript's shape isn't verified on every host. A transcript it can't read means allow.
- IntelliJ's Copilot server may not run `agentStop` at all; the same registration is mirrored to
  its root and is simply inert there if so. Repo-mode and user-mode `install.py` copies carry the
  text rules but no hook, because the kit's hooks ship only in the plugin.

## Addendum, 2026-11-06: waiting on a background command

Ceryce's report, paraphrased: in a Copilot CLI session the model started an install that takes a few
minutes as a background shell. It then spent its reasoning working out how to wait: it believed it had
no wait tool, could not ask the person, and considered reading the shell's output as a silent wait.
It got there, but with effort and some risk each time, because the kit said nothing.

The gap: a command still running in the background is not a listed stop, so ending the turn is
silent, yet the kit never said how to wait. The stop table, the stage hand-offs and the independent
work rules all assumed the work was in the foreground.

What changed, adding to the decision above and replacing none of it:

| Where | Change |
|---|---|
| The agent file, in *Hand off to the next stage* | When a command runs in the background and its result is needed, block on the harness's output read with a long delay (on the Copilot CLI, `read_powershell` with the shell's id; the tool describes a delay of 120 seconds or more as right for waiting, and documents no cap), repeat until it exits, don't narrate each read, don't end the turn, don't start work that depends on the result |
| The stop table | A new row: the command outlived the wait bound (the one the person gave, else 30 minutes of waiting). The stop block says it is still running in the background, how long was waited, what it waits on and what is next |
| [`stop_guard.py`](../com.github.copilot/hooks/stop_guard.py) | See below |
| The working agreement | The short form of the rule |

**Can the guard fire on a turn that is legitimately waiting?** Not while it waits: the model is inside
a tool call, and `agentStop` runs when a turn ends. It could fire on the report after the bound runs
out, because the guard's wall words did not include a running command, so that honest stop would have
been refused as a progress report. The guard now accepts a `Stopped at:` block whose `Why:` says the
command is still running in the background **and** whose closing lines give a duration waited
("waited 30 minutes"). It is deliberately narrow:

- "Waiting on the background install" with no duration is still refused, which is the silent stop
  the rule exists to prevent. Its refusal now says to block on the output read, not to start the next
  phase, since the next phase may read the result.
- The guard can't see the bound or check the duration against it, only that a duration is stated, so
  a model can still write one it didn't wait. That is the same limit as a `Why:` naming a wall it
  hasn't reached (see the limits above), and the same bounded refusals apply.

The next-prompt reminder gets the same distinction: a turn that ended to wait on a background command
is told to resume the wait first.

Declined: a "sleep" or poll loop run as a command, since it holds the shell and hides the real
command's output; and asking the person whether to keep waiting, since a wait is not a decision and
the person can't be asked in a headless run.

*(Correction, 2026-11-11: the read does have a cap, 600 seconds, and it returns as soon as the command
exits. The [next addendum](#addendum-2026-11-11-when-the-person-moves-the-command-to-the-background)
has the evidence and the one case where the read is the wrong door.)*

## Addendum, 2026-11-11: when the person moves the command to the background

Ceryce's report, paraphrased, with two photos of a Copilot CLI session (GPT-6 Luna): during a merge of
an upstream branch, the merge ran in a shell the CLI showed as moved to the background by the user.
The model then spent nine reasoning steps in a row, from nearly a minute down to a few seconds each,
with no tool call. It quoted the harness telling it not to call any more tools for that command and
to wait for a completion notification, weighed that against the kit's rule not to end a turn to wait,
and couldn't tell whether it was allowed to stop, while the session's usage meter climbed. When the
completion notice came (exit code 1, two merge conflicts) it read the output and carried on.

### What the Copilot CLI does

Checked on this PC with Copilot CLI 1.0.110-1, by two headless probes, and from the shell tools' text
in the 1.0.108-1 runtime:

| Question | Finding |
|---|---|
| The output read | `read_powershell` (`read_bash` elsewhere) takes `shellId` and `delay`, the seconds to wait before reading. A `delay` over 600 is rejected with "Please supply a valid delay between 0 and 600 seconds". A read with `delay: 300` on a command that finished 30 seconds in came back at 30 seconds: the read ends when the command exits, so a long delay is a held wait, not a sleep |
| A command that outlives `initial_wait` | The result says it is still running, that a notification will come, and that if the result is needed the model may end its response with no tool calls to wait for it. Either door works |
| How completion arrives | Never mid-response. After the response ends and `agentStop` has run, the CLI submits a `<system_notification>` that the shell completed as a new prompt, by itself (`userPromptSubmitted` fires with it as the prompt), reads the output and starts a new turn. No person is involved |
| A command the person moved | The result says the person moved it to the background and has already seen a confirmation, and tells the model not to respond about it, not to call any more tools for it, and to wait for the person's next instruction. A variant, for a read the person interrupted by typing, says to answer them and stop calling tools for the command. The completion notification still comes |

### The bind

The kit had one door for a wait: block on the read, and don't end the turn. For a command the person
moved, the harness shuts that door. The guard could shut the other: a silent end of turn (the harness
asks for no reply) is judged on the last message with text, which was a Zethus progress message, and
refused with a reason that says to read the output. Whether the guard fired in that session can't be
told from the photos; the reasoning on screen is enough, since the model quoted both instructions and
found no action that obeyed both. A model with both doors shut keeps thinking, and each step costs.

### What changed

| Where | Change |
|---|---|
| The agent file, *Waiting on a background command* (since 2026-11-20 a paragraph of *Hand off to the next stage*, with its long form in [`zethus-conduct`](../skills/zethus-conduct/SKILL.md#waiting-on-a-background-command)) | One action per step: `read_powershell` with `delay: 600`, again and again. Each step of a wait is a tool call or the end of the turn, never thinking with neither. The end of the turn is right only when the harness says the person moved the command or says to stop calling tools for it; the completion notification starts the next turn |
| The stop table | A row for that case |
| The working agreement | The short form |
| [`stop_guard.py`](../com.github.copilot/hooks/stop_guard.py) | While the transcript shows a shell the person moved and no completion for it, any stop is let through. It reads that from the CLI's own tool result, not the model's words, so a model can't talk its way past it. A prompt that is the CLI's completion notification gets no reminder. The refusal names `delay 600` |
| `tests/test_zethus_wait_on_background.py` | The case from the photos: refused before, let through now, and refused again once the command completes |

The read stays the default although the CLI also offers ending the turn: it keeps the work in one turn
with the result in hand, it is checked only on the Copilot CLI (IntelliJ's server is unknown), and
every end of turn runs the stop hook. Both are a push, not a poll.

Declined: accepting any stop whose text mentions a notification, since the words can't show that the
person moved the command and the transcript can.

Limits: the guard knows the person-moved case by the CLI's wording, which may change between
versions; it then falls back to the refusal, bounded at two as before. `session-review`'s "turn ended
with a background command running" pattern still counts this stop, which is now legitimate.

## Addendum, 2026-11-30: a wall only an admin can open is a stop

Ceryce's report, paraphrased: a turn reached a repository read it had no permission for. It said so
plainly, listed what it had already tried, and closed with a correct block — stopped at Stage 7,
the next action named, and a `Why:` saying that both configured endpoints deny access with HTTP 403.
The guard refused it as a progress point, and the agent went back to retrying the one thing it had
just shown it could not fix.

The cause was in `is_real_stop`: it accepted a `Why:` only when the reason contained one of `WALLS`
(sign-off, approval, decision, question, citation, conflict, fetch, refusal, stuck, merge, done).
"deny access with HTTP 403" contains none of those words. The guard already held two patterns that
describe precisely that wall — `HUMAN_ONLY_RE`, which lists what only the person can give, and the
auth-refusal words inside `FETCH_CAUSE_RE` — but it consulted them only to judge a hand-off or the
cause of a failed fetch, never to recognise a stop. The wall was described in the hook and still
invisible to it.

| What changed | How |
|---|---|
| [`stop_guard.py`](../com.github.copilot/hooks/stop_guard.py) | `names_human_only_wall()` reuses those two patterns, with the auth-refusal words factored out of `FETCH_CAUSE_RE` as `AUTH_REFUSAL` so there is one list, not a third. `is_real_stop` accepts a `Why:` that names access, a permission or grant, a credential or token, SSO, a VPN or network access, physical presence, or an auth refusal (401, 403, denied, forbidden, unauthorized) |
| [`zethus.agent.md`](../com.github.copilot/agents/zethus.agent.md) | One row in the stop table: something only the person or an admin can grant, after the agent tried |
| `tests/test_zethus_access_wall.py` | The reported shape with generic names, and every refusal that has to keep working: a hand-off of the agent's own work, a bare fetch failure naming no cause, a stale-base hand-back, a pre-existing gate failure, an ask to move a gate fix into the phase, a done stop over red CI, and a background wait with no duration |

Why widening `is_real_stop` is safe for those: each of them is decided by its own test in `refuse()`,
independently of `is_real_stop`, so a stop that asks a refused question is still refused even when
its `Why:` happens to name access. One test pins that directly.

Limits: as before, the guard reads the `Why:` line, so a wall named but never reached still gets
through — and the widened reading makes that a little cheaper (a `Why:` that merely mentions access
ends the turn). The trade is deliberate: refusing a real wall costs more than allowing a claimed
one, because the agent cannot act on either, and the refusal sends it back into work it has already
proved futile.

## Addendum, 2026-12-03: a stop that awaits the person's answers

Ceryce's report, paraphrased, with the names made generic: a research turn ended by listing five
numbered questions only she could answer: which deliverable she wanted, whether two services were
already running and at which local URLs, whether the proposed request flow matched her intent,
whether it could create and keep synthetic records in a shared environment, and which approved auth
source to use. Its block said it had stopped at Research, awaiting scope, data-retention, endpoint
and auth decisions; that next it would apply her answers and then run the smoke test; and, as the
`Why:`, that the outstanding choices decide the shared-environment writes and how both services are
exercised. The guard refused it as a progress point and told the agent to "apply your answers" now.

That is case (b), questions the agent can't answer with a citation, and one of them (writing records
to a shared environment) is an approval. The refusal was false.

The cause, reproduced on the code as it stood: `is_real_stop` judged the stop on the `Why:` line
alone, and that `Why:` named no wall. "Choices" is not one of `WALLS` (which has "decision",
"answer" and "question"), and nothing in it is only the person's to give, so it fell through to the
progress-point refusal. The line that did say what the turn was waiting on, `Stopped at: … awaiting
… decisions`, was never read for a reason, and neither was a `Next:` that starts from the person's
answers. The numbered questions above the block weren't counted either. The em dash, bold and
indentation were not the cause in the reported turn, but bold with the colon outside (`**Why**:`)
and a bulleted or quoted block did defeat the label patterns, so those were fixed too.

| What changed | How |
|---|---|
| [`stop_guard.py`](../com.github.copilot/hooks/stop_guard.py) | `stop_rule()` names which listed stop the block matches. After the `Why:` tests it reads the `Stopped at:` and `Next:` lines: `awaits_persons_answers()` finds the person's answers, decisions, choices, ruling or confirmation named as the blocker ("awaiting … decisions", "apply your answers", "once you answer"), and `questions_listed()` checks the reply lists them (a line asking a question, or a numbered list under a line naming questions or decisions). Both must hold. A stop that awaits answers but lists none is refused with `QUESTIONS_REASON`: answer what the repo can, then list the rest |
| The same | The run log (see *Enforcement*), so the next disputed refusal says which rule fired and on which line instead of being reconstructed from a photo |
| [`zethus-conduct`](../skills/zethus-conduct/SKILL.md) | The long form says a stop on questions lists them above the block, with the block naming what it awaits. The agent file is unchanged, to keep it inside its [budget](agent-file-budget.md) |
| `tests/test_zethus_awaiting_answers.py` | The reported shape, refused before and let through now; its formatting variants; the near misses that still refuse (`Next: run the tests` with nothing awaited, questions in the body under a progress-report block, awaiting test results or CI, `Next: apply the fix`, awaiting answers with none listed); and the hand-off, gate-fix and stale-base refusals over a block that also awaits answers |

Why it can't reopen an earlier door: the gate-fix ask, the pre-existing-failure ask, the stale-base
hand-back, the hand-off of work and the done-over-red-CI stop are each decided by their own test in
`refuse()` before `is_real_stop` is consulted, so a block that awaits answers doesn't excuse them;
the tests pin three directly.

Limits: the guard can't tell whether the listed questions could have been answered from the repo
(the rule is "look first"), nor whether they are the person's to answer. A model that lists
questions it should have answered gets through, as a `Why:` naming a wall it hasn't reached does.
The trade is the one made on 2026-11-30: a refused real stop pushes the agent to act on answers it
doesn't have.

## Addendum, 2026-12-08: a sign-off stop with nothing running

Ceryce's report, paraphrased: after a rebase and a freshness check, a Copilot session ended its turn
at Stage 1 to wait for her sign-off, with no command running. The guard refused it with the
background-wait reason, and the agent went listing shell sessions instead of answering her.

Two gaps lined up. `stop_rule()` read the sign-off only as ASCII words on the `Why:` line, so a
`Why:` written with the non-breaking hyphen GPT models use ("sign‑off"), or a sign-off named only on
the `Stopped at:` line, was not a stop. The turn then fell to `waits_on_background()`, which decided
"background" from the closing lines' words ("background shell", a `shellId`) and never asked whether
anything was still running. Neither came from a recent change: the guard was unchanged since
2026-12-03, and the rebase's and freshness check's shells put those words in the reply.

| What changed | How |
|---|---|
| [`stop_guard.py`](../com.github.copilot/hooks/stop_guard.py) | `normalise()` folds typographic hyphens, dashes, quotes and non-breaking spaces to ASCII before any test. `stop_rule()` reads a sign-off or approval on the `Stopped at:` line as well as the `Why:`. `background_running()` gives the background-wait refusal only while the transcript shows a shell still running (or shows no shells at all, so only the words are left); `shell_states()` reads that off the Copilot CLI's results and completion notices |
| [The agent file](../com.github.copilot/agents/zethus.agent.md) | One line: a skill that fails to load is reported once and the work continues, since Zethus needs no skill outside its kit. In the same session a skill from another plugin failed to load and the turn stalled |
| `tests/test_zethus_signoff_idle_shell.py` | The reported stop, let through; a sign-off on the `Stopped at:` line; a shell that finished after the wait; and the controls: a real background command still refused with the wait reason, and background words over finished shells refused as a progress point |

## Options considered

| Option | What it means | What it costs | |
|---|---|---|---|
| A — explicit handoffs, listed stops, a stop block | Every stage skill names its next action; the agent file lists the only points where a turn ends; a turn that ends says where, what's next and why | A few lines per skill and one section in the agent file | **Chosen** |
| B — a stop hook | `agentStop` checks the last reply for the stop block | Unverified on Copilot, and it wouldn't have fired in the reported case | Declined |
| C — the docs-check script prints a "next" line | One deterministic nudge at the point it stalled | The script is shared by Stage 5 and by people, so it can't know the next step; a generic line is noise | Declined |

## Consequences

- **Easier:** a turn that ends says why, so "is it working or stuck?" has an answer on screen. A
  hang inside the host now shows as a missing stop block, since a turn the agent ended itself
  should have one.
- **Harder:** nothing new to run; replies at a stop are three lines longer.
- **New obligations:** a new stage skill ends with its next action; a new turn-ending point is
  added to the agent file's stop table, not improvised. `tests/test_zethus.py` pins both.
