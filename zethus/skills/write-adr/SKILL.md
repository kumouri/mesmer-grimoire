---
name: write-adr
description: Record a decision as an Architecture Decision Record — one imperative decision sentence, context, options with the chosen one marked, consequences, where the decision is enforced, and when to revisit it — composed whole and written in one new-adr.py call, never edited afterwards. Plain Markdown that pastes cleanly into a wiki page or ticket. Use whenever a decision is made in chat, a meeting, a spec review or a PR thread, or when a spec's open question is answered.
---

# Write an ADR

> `<kit root>` is the folder holding Zethus's `scripts/` and `templates/`: the path announced at session start, else two folders above this skill's folder.

A decision made in conversation binds nobody. It gets forgotten, then asked again, and sometimes
answered differently the second time. It counts as a decision only once it is recorded somewhere
tracked, in the same change that acts on it.

**Write it whole, in one call, and never edit it afterwards.** Compose the entire record first,
then run `new-adr.py --body-file` once. The script checks the body before it writes anything, and
writes the record whole or not at all. Never create the record from the bare template and then
fill its sections in with edits: those edits are where ADR writing fails and gets retried
([why](../../docs/check-cost.md#4-new-adrs-2888-writes)).

## Procedure

1. **Compose the body, whole, in one new scratch file** outside the repo (your session's
   scratch folder or the system temp folder), made with one create and never edited. It holds
   every section of the template, `<kit root>/templates/adr.md` (or `adr.template`), from `## Decision`
   to `## Revisit when`, in that order, each heading exactly as the template writes it, and
   nothing before the first heading: the title and the header rows come from flags.
   - **Decision.** One imperative sentence with no reasoning in it: "Retry webhook deliveries
     with exponential backoff, capped at 1 hour." If it takes two sentences, it is two decisions
     and needs two ADRs.
   - **Context.** What forced the decision, citing `file:line` or the spec's facts by number.
   - **Options considered.** Keep the template's table header, and give one row per option,
     "do nothing" included. Mark exactly one row `**Chosen**` in the last column.
   - **Consequences.** What gets easier, what gets harder, and what new obligations it creates.
     If nothing enforces it, say here what will catch a violation, or that nothing will.
   - **Why not the others.** One line per rejected option, so it isn't re-proposed later.
   - **Revisit when.** The condition that would reopen the decision.

   Replace every line of the template's guidance and every `…` cell with your own text, and leave
   no `{{…}}` placeholder.
2. **Write it, once:**

   ```text
   python <kit root>/scripts/new-adr.py "<decision as a short title>" --body-file <scratch>/adr-body.md \
       --source "<spec section, ticket, PR or meeting>" --enforced-where "<file and symbol, CI check, branch rule, or convention only>"
   ```

   `--body-file -` reads the body from stdin instead. `--source` names where the decision was
   made. `--enforced-where` names the mechanism: a file and symbol, a CI check, a branch-protection
   rule, a lint rule. If nothing enforces it, pass `"convention only"`, which tells readers the
   rule will decay unless someone builds a mechanism for it. Both are required with `--body-file`.
   This writes `docs/adr/<YYYY-MM-DD>-<slug>.md` (or `adr.dir` from config) under the docs folder
   and adds a row to that directory's `README.md` index. The docs folder is the repo root. With
   `docs.localDir` set, it is that git-excluded folder, the record and index are not tracked, and
   the decision reaches the team through the PR body, stated inline
   ([local docs](../zethus-conduct/SKILL.md#local-docs)). The id is keyed to the date, not numbered, so two branches
   adding ADRs at the same time never collide.
   **Deciders** defaults to the person you work for, resolved by `<kit root>/scripts/identity.py`
   (config `identity.name`, then `git config user.name`, then the forge account) and printed with
   its source. Pass `--deciders "<names>"` only when someone else decided, writing each name as
   that person writes it. *Recorded by* names you, the agent: you write the record, you never
   decide. If the script exits 2 because nobody could be resolved, ask the person once with the
   question tool for the name to record, offer to save it (`identity.py --save --name "…"`),
   and re-run. Never pass a stand-in such as `TBD` or `Requester`; the script refuses one.
   Pass `--question-class` (the kind of question it answers, e.g. `"merge strategy"`) and
   `--option` (the option chosen, e.g. `"merge commits"`) to fill the record's *Question class*
   and *Chosen option* rows; left out, they read `—`. `--spec` names the spec or ticket it belongs
   to (default: a ticket key in the branch name, else the branch), and `--config-key` /
   `--config-value` the config key the answer maps to. All are optional. With Mnemosyne
   installed, the script also records a lessons-capture candidate from them, so the same answer
   in three ADRs across two specs can surface as one "promote to standard?" question; without
   it, nothing changes.
3. **If it refuses (exit 2), nothing was written.** It lists every problem at once: a missing or
   out-of-order heading, an empty section, guidance text left in, the number of **Chosen** rows, a
   missing `--source` or `--enforced-where`. Fix them all by creating a new body file whole,
   rather than editing the old one, and run the same command again: the ADR path is still free.
   Exit 1 means a write failed: before the record, nothing was written, so run it again; after
   the record, the message says which step failed, and the record on disk is whole, so finish
   that step only.
4. **Link both ways.** Cite the ADR id in the spec, where the open question now reads
   `DECIDED (date, ADR id)`, and in the PR description. Those are edits of the spec and the PR,
   never of the ADR.

## Changing a decision

Don't edit an accepted ADR, its decision or anything else. Write a new ADR the same way, adding
`--supersedes <old id>` to the one call. The script sets the new record's *Supersedes*, the old
record's *Superseded by* and its status to `Superseded`, and both rows in the index, changing
nothing else in the old file. Neither file is edited by hand.

## Pasting into a wiki or ticket

The template is plain Markdown: headings, one field table, one options table. There is no HTML and
there are no diagrams. It pastes as-is into Markdown-aware wikis and trackers. The file in the repo
stays the canonical copy: link to it from the wiki page, not the other way round.

## Asking for the decision

If the decision hasn't been made yet, ask for it first, with the question tool: the options,
recommendation first and marked **(Recommended)**, with a one-line cost each. Without a question
tool, ask a short numbered list and accept the number or any clear wording
([why](../../docs/ask-with-the-question-tool.md)). Write the ADR once you have the answer.
