---
name: write-spec-minimum
description: Write a one-screen minimum spec for a change that fits in one PR — the verbatim ask, a cited facts table, the design, phases (Phase 0 changes no behaviour), a test plan, out-of-scope, and open questions with a recommendation — then stop for sign-off. Use for small behaviour changes, bug fixes that change behaviour, and whenever someone says "just code it" (this is the fast path).
---

# Write a minimum spec

> `<kit root>` is the folder holding Zethus's `scripts/` and `templates/`: the path announced at session start, else two folders above this skill's folder.

This is the fast path, not a way around the process. A minimum spec takes about ten minutes. It
still catches the two most expensive mistakes: building the wrong thing, and building on a wrong
belief about the code.

**Use the full spec instead** ([write-spec-full](../write-spec-full/SKILL.md)) if any of these is
true:

- the change needs more than one PR;
- a measurement justifies it;
- there is more than one open decision;
- it changes a public contract: an API, a schema, a message format, a CLI.

## Procedure

1. **Create the file:** `python <kit root>/scripts/new-spec.py minimum "<title>"`. It writes
   `docs/specs/<slug>.md` (or `spec.dir`) under the docs folder: the repo root, or with
   `docs.localDir` set that git-excluded folder, where the file is not tracked
   ([local docs](../zethus-conduct/SKILL.md#local-docs)). *Owner* and
   *Requested by* are the person you work for (`<kit root>/scripts/identity.py`) unless you pass
   `--owner` or `--requester` for someone else; *Written by* is you, never the owner. If it exits 2
   because nobody could be resolved, ask the person once, offer to save the name
   (`identity.py --save`), and re-run. Never write a placeholder.
2. **The ask.** Paste the request verbatim, then say what the spec answers and what it doesn't.
3. **What is true today.** Write two to six facts cited to `file:line`, from
   [research-existing-code](../research-existing-code/SKILL.md), plus a one-line *not covered*.
4. **Design.** A short paragraph that cites the facts. If there was a real alternative, name it in
   one line, along with why you didn't choose it.
5. **Phases.** Phase 0 changes no behaviour. For many small changes Phase 0 is "add the test that
   shows the current behaviour", which ships green. Phase 1 changes the behaviour and flips the
   test. Every phase logs what it builds: name the run log each phase adds (starting config,
   decisions, state changes, full errors), built with the code, not when debugging
   ([why](../../docs/log-from-the-start.md)).
   **Phase -1.** Paste the Stage 0 survey (`<kit root>/scripts/baseline-gates.py survey`) into the
   spec's **Pre-existing gate failures** section: `None — …` if every gate was green (then drop the
   Phase -1 row), else its table, each row `fix` or `ask`. A survey whose inputs all match one
   already run prints `CACHED, not re-run` and the run it came from: write the cached form it
   prints, `None — … (cached result of run <id>).`, or its table, never as a fresh run. `--fresh`
   re-runs it ([why](../../docs/check-cost.md#1-a-result-cache-for-baseline-gatespy-survey)).
   Phase -1 fixes the `fix` rows before
   Phase 0. An `ask` row (a failure that can't be fixed safely) gets a **Gate remediation** row with
   Remediation phase `Phase -1` (step 7), asked at sign-off ([why](../../docs/phase-minus-one.md)).
6. **Test plan.** At least one test for the change, and one for its failure or refusal path.
7. **Gate remediation.** If a phase remediates something a local gate checks (SonarQube findings,
   lint, types), fill in the spec's **Gate remediation** section and ask for a ruling at sign-off,
   as its own decision labelled "Gate left for a later phase": limited remediation in phase 0,
   push with the gate red, a different phase order, or an equivalent you name; recommend one. If no
   phase does, write `None — …` and ask nothing new. Run
   `python <kit root>/scripts/gate-remediation-check.py <spec>` before asking.
8. **Out of scope.** At least one line, even for a small change.
9. **Open questions.** At most one, with a **recommended** answer. If there are more, you need the
   full spec.
10. **Stop and ask for sign-off.** Ask the open question, if there is one, as a short option list
   with your recommendation first and marked **(Recommended)**; if step 7 applies, that ruling goes
   in the same list, first. Then ask the sign-off picker: approve the spec as written, or change it.

**If the answer revises the spec instead of approving it,** that is not an approval, and there is no
approval-with-changes. Apply the revision, leave the status `DRAFT` and *Signed off* empty, report
what changed, then ask the picker again over the revised spec and end the turn there. Write no
implementation code, and repeat for every round, however small the revision
([why](../../docs/a-revision-is-not-a-sign-off.md),
[long form](../zethus-conduct/SKILL.md#a-revision-is-not-a-sign-off)).

On sign-off, record the decision with [write-adr](../write-adr/SKILL.md), if there was one, and
record the gate-remediation ruling in the spec's table (`Approved` as `yes — who, date`) so a later
phase and session can read it. Set the status to `SIGNED-OFF` and *Signed off* to `who, date`. *Who*
is always the person who gave it, as they write their name, never you. Then run `gate-remediation-check.py`
on the spec: it fails while a ruling is still `PENDING`.

**Next:** in the same turn, start Phase -1 if the spec has one; otherwise start Phase 0 with [implement-phase](../implement-phase/SKILL.md).
Write its steps, then begin the first one. These records, and any check you run over them
(`docs-pointer-check`, `git diff --check`), finish the spec stage. They are not a place to stop.

## When it grows

If the minimum spec starts to need a second open question, a second PR, or a measurement, promote
it. Add the missing full-template headings from `<kit root>/templates/spec-full.md` in their
template order. Don't start over.
