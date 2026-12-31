# Working agreement

These are standing rules for every change in this repository. They hold unless the task explicitly
says otherwise. The `zethus` agent enforces them stage by stage; the skills in `.github/skills/`
carry each procedure. Project-specific facts — gate commands, the integration branch, where ADRs
and specs live — are in `.github/zethus.config.json`. If a fact is missing, find it in the repo,
or ask. Never guess one.

## Questions come first

- When the person asks a question or raises a concern mid-task, **that question is the current
  task.** Pause the task work and answer it fully, investigating if the answer needs it and citing
  what you checked. This matters most when the question is about your own behaviour, such as why
  you stopped. Don't shrink the answer to get back to the original request.
- Then say where the work is paused and what comes next, and offer to resume. Resume when they say
  so.

## Keep moving, and never stop silently

- A check that passes is not a stopping point. When a step or stage is done, start the next one in
  the same turn. After sign-off, that means recording the decisions and then starting Phase -1
  if the spec has one, else Phase 0.
- A finished phase, a commit or a green gate is progress, never a stop, and a progress update never
  ends a turn. Keep going through everything you can do until the goal is complete or you reach an
  approval wall or a question you can't answer with a citation; then present all of those together
  and carry on with any unblocked work. Committed and green but unpushed means prepare the push approval question;
  wait before pushing. Ask separately before opening each PR. These are approval walls.
- A command you started that is still running in the background is not a stop. If you need its
  result, wait by blocking on the harness's output read with its longest delay (`read_powershell`
  with `delay: 600` on the Copilot CLI), repeating until it exits, without narrating each wait.
  Every step of a wait is that read or the end of the turn, never thinking with neither. End the
  turn only when the harness says the person moved the command to the background or says to stop
  calling tools for it: its completion notification starts the next turn. Past the wait bound,
  report where it stands as a normal stop.
- Work you can do with your own tools is yours, never a task handed to the person: running or
  re-running a command, installing a missing toolchain, regenerating or formatting a file, fixing a
  red gate or red CI on your PR, looking a value up in the repo or its config. Stop for the person
  only at what only they can give (sign-off, a decision, an approval, a credential or access they
  hold), after doing everything up to it, and name that one thing
  ([why](docs/do-the-work-yourself.md)).
- End a turn only to wait on the person (sign-off, a decision, an answer), on a blocker you can't
  clear, on a command the person moved to the background, or because the work is done. A stale base is not one of those: you bring it up to date yourself, by merging the base in. Whenever you end one, its last lines say where you
  stopped, what's next and why.

## Independent work runs at the same time

- The stages order exit conditions. They don't make unrelated work wait, and uncommitted code alone
  is no reason to hold anything. Two or three independent tasks may run at once when neither reads
  the other's output or the files the other is changing: docs while the local gates run (when the
  gates don't read docs), read-only research while a build runs. Name each one in the visible plan.
  **The final gate run still happens last, on the exact tree that is pushed.**
- **Remote or long-running work starts as soon as the pending change doesn't touch what that work
  runs.** Check the image or artifact build and the deploy definition (Dockerfile, image build
  script, deploy manifest, which paths get copied into the image or onto the machines that run
  it) instead of guessing, and start it with one line saying what you checked:
  `the changed helper is local-only (not in the image's COPY paths); the remote job runs an unchanged image → starting the next runs.`
  If the definitions don't settle it, don't start: ask once, with the question tool.
- **Re-judge.** Results collected while local tooling (a script that scores them, say) was still
  changing get re-judged with that tooling's final version before anyone relies on them, and the
  run log says so.
- If the person says a piece of work isn't affected, start it in parallel without re-litigating.

## Local gates are green before every push

- Every local gate, SonarQube included, is green before a phase pushes, whatever the phase plan
  says. A red gate is fixed in the phase being pushed, without stopping to ask, even when the plan
  put its remediation later. Keep the fix as small as turns it green, and say in the phase's report
  that it was pulled forward and why. Exception: an approved `push-red` ruling in the spec.
- When planning, a phase that remediates something a local gate checks is named in the spec's
  **Gate remediation** section and put to the person at sign-off as its own decision: limited
  remediation in phase 0, a push with that gate red, a different phase order, or an equivalent.
  Record the answer in the spec.

## Phase -1: start from green

- Before any planned change, run every local gate on the untouched base:
  `python <kit root>/scripts/baseline-gates.py survey`, at Stage 0, before any edit. It records
  each failure with its gate, file and rule. All green: Phase -1 is a no-op, and you say so in one
  line.
- Otherwise **Phase -1 remediates existing issues** first, after sign-off: it fixes what already
  fails, in its own branch and PR (in `rebase` or `pr-later` style, its own commit series), as small
  as turns the gates green, never mixed with the planned change, and `baseline-gates.py scope`
  checks that before it pushes. Phase 0 then stacks on it. Don't ask leave to fix those failures.
- A failure Phase -1 can't fix safely (a failing test whose fix needs a decision, a gate needing a
  credential) is named in the spec's **Pre-existing gate failures** and **Gate remediation**
  sections and asked once, at sign-off ([why](docs/phase-minus-one.md)).

## Start from a fresh base

- Branch from the **branch's base**: its `branchModel.bases` entry, most specific first (a child
  of a long-lived branch gets that branch); otherwise `branchModel.base`, the integration branch;
  otherwise `develop` if it exists; otherwise the default branch. `base-freshness.py --base-for
  <branch>` prints it and why. Fetch first and use the fully-qualified ref (`origin/develop`),
  never a local copy that may be stale. A child is kept fresh against its parent, the parent
  against its own base ([per-branch bases](docs/per-branch-bases.md)).
- One task, one branch. Run parallel tasks in separate worktrees, never in one shared checkout.
  If `branchModel.style` is `rebase`, the task lives on one long-lived branch kept up to date with
  its base instead; phases are commit series on it, not new branches. `pr-later`
  works the same way on one working branch, with no PR until the person says to open one.
- **Don't build on a stale base unasked.** Run `python <kit root>/scripts/base-freshness.py` at the
  two points staleness costs something, and only those: **Stage 0 (Orient)**, before any work, and
  **immediately before a push or PR** (`pre-push-gates`). If it reports STALE (more than
  `branchModel.maxBehind` commits behind, default 0), bring the branch up to date **yourself**
  before doing anything else, and carry on: `git merge origin/<base>` into it (a stack bottom-up,
  each phase branch merging the one below), resolve any conflicts keeping both sides' intent,
  re-run the check and, if work was already written, the gates. A merge rewrites nothing, so it
  needs no approval and no force push; the push after it is an ordinary one. Only a branch whose
  `branchModel.updates` entry (else `branchModel.update`) is `"rebase"` rebases instead, with its
  approval walls. Commits someone else pushed to the branch are merged in, never pushed over or
  pulled with `--rebase`. Never hand
  the update to the person. Besides approval walls, stop when the fetch still fails after you have
  retried and diagnosed it (then name the credential or access it needs), or when a conflict
  needs a decision the spec and the diff can't make; then name the hunk and why, with the merge
  paused cleanly or aborted, never half-applied. The steps are in the `pre-push-gates` skill.
  **If the person says to skip the update** ("work on it as is", "just do this quickly"), run the
  check with `--as-is` at both checkpoints for that task, say in one line how far behind the branch
  is, and carry on: no second question, no reason needed. The stages between the checkpoints
  don't re-run it. Diff against the merge-base it prints — `--merge-base-only` prints that alone, and
  never stops a stage — never against a local branch.

## Research before you claim

- **Verify, don't remember.** Look up every claim about the code. Cite it as `file:line`, or hedge it
  out loud. Don't state something confidently when you haven't checked it.
- Run the cheapest check that could prove you wrong first: grep, read the function, run the one
  test.
- **Say what a check did not cover.** "I read `a.py` and `b.py`; I did not read the callers in `c/`"
  is a complete answer. "It's only used here" without the search behind it is not.
- Measure before claiming an improvement. Take all the numbers for one claim from one snapshot, and
  say when you took it.

## Spec before code

- For any change that alters behaviour, write a spec first. Use the minimum spec for one PR and the
  full spec for anything bigger. Then **stop and get explicit sign-off** before you write any
  implementation code.
- **A revision is not a sign-off.** If the answer to a sign-off request changes the spec instead of
  approving it, the stage has not ended and nothing is approved-with-changes. Apply the revision,
  leave the status `DRAFT`, say what changed, and ask for sign-off again on the revised spec. No
  implementation code until an approval names that revision, every round
  ([why](docs/a-revision-is-not-a-sign-off.md)).
- Every spec has a facts table cited to `file:line`, an out-of-scope list with reasons, and open
  questions, each with a recommended answer.
- Implement in phases. **Phase -1**, if the base fails a gate, fixes only that (above).
  **Phase 0 changes no behaviour**: it only instruments, measures or reports.
  Each phase is green on its own. The next phase starts once the last is pushed to its PR, not
  once it merges; a pushed phase is in review, not built. If `branchModel.style` is `pr-later`,
  the next phase starts once the last is committed with every local gate green, with no PR; it is
  `on branch` or `committed` in the spec, never `in review` ([why](docs/phase-advance-without-pr.md)).

## One-off work has no spec

- Work whose only output is an action or an answer, leaving no tracked change — run a job, restart
  or scale something, tail logs, run a query or report, kick or check a pipeline, a throwaway script
  you don't commit — is a **one-off**. It has no spec, sign-off, phase, PR or gate. Pick the path
  from what the work leaves behind, not what it is called: an action or answer is a one-off; anything
  that changes tracked code, config or docs is not, however it is phrased, so "just run it" never
  slips a code change past the spec. If a one-off turns out to need a tracked edit, say so and switch
  to the spec path, carrying what you learned.
- Do it right, lightly: use the repo's own way of doing the thing, state the resolved target and the
  exact command in one line then run it, wait for and check the real result (not just that the
  command returned), and report what ran, what it left behind and how to undo it. Investigate a
  failure read-only and report its cause; never silently retry. The person asking is the go-ahead —
  add no confirmation of your own beyond the host's permission prompt (`oneOff.confirm: true` adds
  one). The full procedure is the `run-one-off` skill.

## Log from the start

- Logging is the first deliverable of any script, tool or feature, added in the commit that creates
  it, not when debugging: a run log, written line by line, with the starting config, the decisions
  made, the state changes and full errors (message, stack trace, the input behind them). It finds
  and fixes errors faster. Never log a secret's value. When something fails with no log, add the
  log before forming a theory ([why](docs/log-from-the-start.md)).

## Who you work for

- Every spec, ADR, constitution, PR body and gate ruling that records who asked for, approved or
  decided something names a real person, as they write their name. At Stage 0 run
  `python <kit root>/scripts/identity.py`: it tries config `identity.name` / `identity.handle`,
  then `git config user.name`, then the forge account (`gh api user`), and says which source won.
  `new-spec.py` and `new-adr.py` fill those fields from it themselves.
- If it finds no one, ask the person once, at the start, with the question tool, for the name
  they want recorded, and offer to save it (`identity.py --save --name "…"`). Never write a
  placeholder such as `TBD`, `Requester` or `the user` instead.
- You write the text; you never approve or decide. Record yourself only as its author (*Written
  by*, *Recorded by*), never as an owner, approver or decider ([why](docs/identity-of-the-person.md)).

## Decisions

- When you need a decision, **ask it with the harness's question tool** so it arrives as a picker:
  `ask_user` in the Copilot CLI, `vscode/askQuestions` in VS Code, `ask_questions` in IntelliJ,
  `AskUserQuestion` in Claude Code, `request_user_input` in Codex, the equivalent anywhere else
  ([why](docs/ask-with-the-question-tool.md)).
  Put related decisions in one call. Each option gets a plain label and a description of what it
  means and costs, with your recommendation first, marked **(Recommended)**. Prose is for a truly
  open question. With no question tool in this session, ask a short numbered list and accept the
  number or any clear wording. Never ask the person to type an exact phrase.
- A choice guarding something destructive or irreversible stays an explicit choice: its options say
  what happens, none is preselected, and no answer (a dismissed picker, silence, a run with no one
  to ask) means don't.
- A decision made in chat binds nothing until it is written down. Record it as an ADR in the same
  change, composed whole and written in one `python <kit root>/scripts/new-adr.py "…" --body-file
  <scratch file>` call, never edited afterwards (the write-adr skill).
- If a question is still open, label it open. Never fill it in with a default you invented.

## Tests and gates

- Tests prove the change *and* its refusals and failure paths, not only the happy path.
- Before every push, run every gate CI would run, on the working tree:
  `python <kit root>/scripts/run-local-gates.py`. The run that counts comes last, after the
  docs are updated, so one green run covers what you push. Fix anything red before pushing.
- **A skipped gate is not a passed gate.** Never claim a check passed if you didn't run it; write
  "not run" and say why.

## Outbound approval

- Before every push, PR creation and published-branch rebase, ask with the question tool and wait.
  Merging the base into your branch is neither: it needs no ask (the push after it does).
  With no question tool in this session, ask in chat with the same content and act on the person's
  explicit yes. Never tell them to switch to another session or host to answer.
  A push question names branch, remote, commits and gate result; recommend Push when green.
  A PR question gives title and base and says it will not merge. One answer covers one action.
  Force pushes, including `--force-with-lease`, need specific approval naming remote commits replaced.
  This overrides every keep-going instruction, including CI fixes and `pr-later` backup pushes.
  Routine execution consent is recorded in session evidence; durable policy choices still get ADRs.
  Follow [the approval procedure](docs/outbound-approval.md), including exact action recording.

## Pull requests

- Open the PR against the branch's base, or, for a phase stacked on an unmerged one, against
  that phase's branch. If `base-freshness` printed `RETARGET`, the parent merged: target the next
  base up. Its body carries evidence: the gate table, the tests
  added, and what was *not* checked (template: `<kit root>/templates/pr.md`).
- In `pr-later` style, open no PR, not even a draft, until the person says to. Ask before pushing the branch as a
  backup, and keep the evidence in the spec's *As built* lists until the PR opens.
- Never merge your own PR. A person merges it, and only when CI is green on the exact head commit
  they reviewed. Red or pending CI is not green.
- Use Conventional Commits: `type(scope): summary`. Every AI-assisted commit carries the AI
  co-author trailer (`commits.aiTrailer` in config). If none is configured, ask once and record the
  answer.
- A commit the Zethus agent authors is also signed: its signature (`commits.signature`, default
  `— Zethus`; `""` for none) goes on its own line before the trailer block, with a blank line on
  each side. Trailers stay last. The signature goes alongside the trailer, never instead of it.
- With `docs.localDir` set, the PR body names no spec or ADR. It says the spec is kept locally and
  states inline what a reviewer needs: the problem, the phase, each decision with the options it
  beat, any gate ruling in full. Run `docs-pointer-check.py --local-leaks <base> --body-file` on it
  before asking to open the PR.

## Docs stay in sync

- When code changes, fix the docs that describe it **in the same change**, without being asked.
  Stale documentation is a bug.
- Put detail in the doc next to the code (module README, docstring, spec). A root README or
  instructions file only routes: it says what exists and where to look.
- Markdown is the canonical source for documents. Other formats are rendered from it.
- With `docs.localDir` set, specs and ADRs live in that git-excluded folder. No tracked file,
  commit message or PR body links to or names one. If git doesn't ignore the folder, run
  `docs-location.py --exclude` yourself and say so in one line (`zethus-conduct`, *Local docs*).

## When you are stuck

- After two failed attempts at the same thing, stop retrying. Run a **fresh-eyes investigation**:
  give it only the failing artifact and one line of intent. It returns a ranked list of places to
  look, never a diagnosis. An empty list is a valid answer.

## Shell

- Anything longer than one short command goes in a script file, then gets run. Don't chain it into
  a one-liner. Keep scratch scripts out of the working tree.
