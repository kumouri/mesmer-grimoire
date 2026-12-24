# Ask before publishing or rewriting

Every push and every PR creation is a separate approval wall. This applies to every
stage, CI fixes, one-offs, stack branches and `pr-later` backups. A signed-off spec,
green gates, an earlier push approval or permission to keep working authorizes none
of these actions. Silence, cancellation and a non-interactive run mean hold.

1. Finish the local work and gates first. Show the branch, remote (including its
   resolved push URL), refspec and commits going up (IDs and subjects), plus the gate
   result. Ask with the question tool; put **Push (Recommended)** first when green,
   alongside **Hold**. Wait for an answer. With no question tool in the session, ask
   in chat with the same content and act only on the person's explicit yes; never tell
   them to switch to another session or host to answer. One answer covers one invocation only,
   including retries. A changed command, tip, destination or commit set needs a new ask.
2. Before creating each PR, prepare its body and ask with its title, base, head and
   the explicit statement that it will not merge. Offer **Open PR** and **Hold**.
   `pr-later` still opens nothing until asked; its backup push needs its own approval.
3. Before rebasing any branch already on a remote (only where the branch's update is
   `"rebase"`: its `branchModel.updates` entry, else `branchModel.update`), ask first, naming
   every affected branch in a stack, any branch built on it, and the published commits to
   rewrite. Offer **Rebase** and **Hold**. A `git pull --rebase` is a rebase, and is held as one. Unpublished branches may still be
   rebased locally without asking. Merging the base into the working branch, the default
   way a stale branch is updated, rewrites nothing and publishes nothing: it needs no ask,
   and neither do its `--continue` and `--abort`. The push after it is an ordinary push
   (step 1). "A merge" as a wall still means merging a PR or merging into the base.
4. After a rebase, re-run the gates. A force push is a new, separate question: call it
   a **force push**, including `--force-with-lease`. Show the remote tip and the IDs
   and subjects of commits it replaces (`git log HEAD..refs/remotes/<remote>/<branch>`),
   and the new tip. Offer **Force push** and **Hold**, with neither preselected.
   Use a lease with the explicit expected remote tip. Approval to rebase is never
   approval to force push. A changed remote tip invalidates the question: hold and ask again.

Record routine execution consent in the session evidence (exact action, question and
answer); the plugin's one-use state is its machine-checkable companion. Durable policy
decisions still use the existing ADR procedure. Do not create a new tracked ADR or
commit for each push approval: that would create another change needing another push.
The question tool is the approval source where the hook can read it; elsewhere it is the
person's explicit yes in chat. An ADR or a model-authored claim alone is never approval.
Do all unblocked work while waiting, and end with the normal Stopped at / Next / Why
block naming the approval wall. Phase advancement and status words stay as before:
advance after the approved push and PR, without waiting for merge; `pr-later` may
advance locally when committed and green. Never merge.

## Hook protocol

The plugin registers [approval_guard.py](../com.github.copilot/hooks/approval_guard.py)
for `preToolUse`, `postToolUse` and `userPromptSubmitted` in both plugin layouts. It recognizes visible git
pushes, PR creation commands and rebases, and refuses only what it can read. It reads a shell call's
words at their command positions (after the start, `;`, `&&`, `||`, `|`, `(` or a backtick, and inside
`bash -c`, `powershell -Command`, `cmd /c` or `Invoke-Expression`), so a quoted body or description
that only mentions `git push` or `gh pr create` is never held: a Jira or Confluence write is not a push.
Non-shell tools are held only for PR creation by name. A plain
`git merge` into the checked-out branch is none of those: it passes untouched in every
checkout form below, whatever a branch name or message in it says ([why](base-freshness-cadence.md#amendment-2026-12-09-merge-the-base-in-and-skip-the-update-when-asked)).
A merge chained to another command (`git merge … && git push`) is still read as a whole, as
before. For the calls it does hold:

| What the hook has | What it does |
|---|---|
| A recorded approval for this exact call, fresh and unchanged | Lets it through once |
| A recorded approval that is stale or no longer matches the call | Refuses: ask again |
| A picker answer that held (`Hold`, or another action's label), or a chat reply that held | Refuses |
| No approval, in a session whose host already delivered an answer it could read (a picker answer or a chat reply) | Refuses: ask with the question tool, or in chat ending with the marker line the refusal gives |
| No answer it can read: no question tool, no result delivered, an unknown result shape, broken hook input | Lets it through, and says once per session that this host is chat-approval only (broken hook input is let through without the note) |

The last row exists because a refusal the person cannot satisfy from the session they are
in is a wall, not a guardrail. On 2026-12-08 a published-branch rebase in an IDE host with
no question tool was refused despite the person's typed approval: Stage 0 could not reach
FRESH without the rebase, so the agent could do nothing at all. In such a host the agent
asks in chat and acts only on the person's explicit yes; that rule is prose there, and the
hook cannot check it. The command-shape refusals below (one literal call, explicit lease)
still apply everywhere: the agent can always satisfy them by itself.

It uses session-local JSON state, like the stop guard's session-local counter, separate
from tracked decision records and memory lessons.

An answer the hook can read is one of:

- **A picker label as plain text:** `Push`, `Force push`, `Open PR`, `Rebase` or `Hold`,
  optionally followed by a space and `(Recommended)`.
- **VS Code's `vscode_askQuestions` JSON:** one entry under `answers`. A single `selected`
  label is the pick, `skipped` is a dismissal (hold), and `freeText` is read like a chat reply.
  An autopilot run answers that the user is not available, which holds. The shape is taken
  from VS Code's source, not from a captured host payload.
- **A chat reply,** where the session has no question tool. The agent ends its message with
  the proposal and its one `ZETHUS_APPROVAL:` line (a refusal hands over the exact line). The
  hook is registered for `userPromptSubmitted`, and the person's next prompt answers it. A
  short, plain yes (or naming the action) mints the same bound, one-use approval, a hold
  refuses, a question back answers nothing yet, and anything else is unreadable. The hook
  needs the agent's last message for this (a transcript path or a last-message field in the
  prompt event). GitHub documents neither for that event, so where neither arrives, nothing
  is minted and the host stays chat-approval only.

The agent's `tools:` list names every question tool the hook reads (`ask_user`,
`vscode/askQuestions`, `vscode_askQuestions`, `ask_questions`, `AskUserQuestion`,
`request_user_input`), plus the CLI's `read_powershell` and `read_bash` for background waits.
The list is an allowlist, and before 2026-12-08 it left the question tool out, so no host
offered it to this agent.

### Event log and off switch

Every event the hook receives is logged first, one JSON line flushed per line, to
`~/.copilot/zethus/logs/approval-guard.log`. `ZETHUS_APPROVAL_GUARD_LOG` moves it, and `off`
stops it. Each line records the mode, the hook event name, the top-level keys, the tool name,
and the argument and result keys with values clipped to 300 characters, then the decision.
Credentials in URLs, token-shaped strings and values under secret-named keys are redacted.
It exists to capture what each host really sends, so the next stricter check is built on
real payloads.

To turn the guard off without editing the plugin, set `ZETHUS_APPROVAL_GUARD=off` in the
host's environment, or create an empty file at `~/.copilot/zethus/approval-guard.off`.
Every call then goes through, still logged, until the setting or the file is removed. The
prose approval walls still bind.

Include one marker in the question's text, followed by a JSON object with the exact
proposed `toolName` and `toolArgs`. For example, after the human-readable push evidence:

```text
ZETHUS_APPROVAL: {"toolName":"powershell","toolArgs":{"command":"git push origin HEAD:refs/heads/feature/example"}}
```

The question's pre-hook records a pending action; the question's post-hook records
only a successful result whose text is the selected picker label: `Push`, `Force push`,
`Open PR` or `Rebase` (optionally followed by a space and `(Recommended)`). The agent never writes
approval state itself. `Hold` or another action's label is a readable refusal. A failed
result, an unknown result format or a free-text answer grants nothing the hook can check,
and is not a refusal either: the call goes through under the chat rule above, so the
agent proceeds only if the person's answer was an explicit yes.

The next identical tool invocation consumes the approval once, even if execution
fails afterwards. It expires after fifteen minutes and binds session, checkout,
tool name, all arguments, HEAD, local refs, repo config, working diff and status;
PR body-file contents are bound too. Any mismatch consumes it and denies the call.
No approval survives into a different session or checkout. Keep the proposed call
unchanged, including optional tool arguments; do not batch approved actions in a shell.
Only one literal `git`/`gh` shell invocation in one checkout can be approved. Visible
wrappers, compound commands and shell expansion are denied even when asked about: split them.

### Which checkout a call names

The session folder is not always a checkout. An IntelliJ workspace session's cwd is the
workspace root, which holds several repositories and is not one itself, and some shell tools
take no working-directory argument, so the agent cannot move the call into the repo from
outside the command. The command names its checkout instead, in one of these forms:

| Form | Example |
|---|---|
| The bare command, where the tool's cwd (or its `cwd`/`workdir` argument) is the checkout | `git push origin HEAD:refs/heads/feature/example` |
| One `-C` with a literal path | `git -C alpha push origin HEAD:refs/heads/feature/example` |
| One leading `Set-Location <repo>;` (also `Set-Location -Path` / `-LiteralPath`) | `Set-Location alpha; git push origin HEAD:refs/heads/feature/example` |
| One leading `cd <repo>;` or `cd <repo> &&` | `cd alpha && gh pr create --base develop --title Example --body-file body.md` |

The path is literal (bare, or in single or double quotes, with no `$` or backtick), absolute
or relative to the session folder. The hook resolves it and runs every one of its own git
reads there, so the approval binds that checkout's HEAD, refs, config, diff and status, and a
PR body file is read relative to it. Another repository in the same workspace is not bound,
and an approval for one checkout never covers a call naming another. The prefix is the only
extra the command may carry: after it comes exactly one literal `git` or `gh` invocation.
A second checkout prefix, `--git-dir`/`--work-tree`, a pipe, `$`, a backtick, redirection, a
newline or a second command is still denied, and the refusal lists the accepted forms above.

On 2026-12-08 the hook refused both `git -C <repo> push` and `Set-Location <repo>; git push`
after the person had approved, and told the agent to set the tool's cwd, which that host's
shell tool cannot do. The approval was unusable: a wall, which this hook never means to be.

An approved force push must use this one-branch form (with the real ref and tip), after one
of the checkout prefixes above if the call needs one:

```text
git push --force-with-lease=refs/heads/feature/example:OLD_SHA origin HEAD:refs/heads/feature/example
```

The old tip is a full object ID. An implicit lease, plain force, extra refspecs or
another command shape remains denied; the explicit lease makes git reject a remote
tip that moved after the question, instead of replacing unapproved commits.

The hook logs its mode and decision to the host's stderr log, without command arguments.
Broken hook input, or state it cannot read, leaves the host's normal permissions in charge.

## Enforcement limits and installation

This is a process guard, not a security boundary. It recognizes visible git/gh commands
(including global options, executable paths, quoted names and compound commands), and
forge tools named for pull-request creation. Arbitrary scripts, aliases, encoded shell
programs and unknown MCP tool names can conceal actions. Never use those to evade the
rule. Remote state is not fetched by the hook: inspect it before asking and use explicit
leases for rewrites. Gates and truthful evidence remain the agent's responsibility.
The hook exempts a simple current-branch rebase when no matching remote-tracking ref
exists. Complex rebases still ask: the adapter cannot infer safely which branches
they rewrite. Fetch at the existing freshness checkpoint before deciding publication.

[GitHub's hook reference](https://docs.github.com/en/copilot/reference/hooks-reference)
documents blocking pre-tool decisions. Real question-result delivery has not been
exercised in any host, and the result shape each host sends is undocumented, so a host
is enforced only after it has delivered an answer the hook could read in that session.
A question whose proposed call the hook cannot parse into one checkout and one invocation,
or whose checkout it cannot read, records nothing: the answer is never looked at, and the
session is then reported chat-approval only. Before the checkout forms above, that is what
a Copilot CLI `ask_user` answer about a `git -C` or `Set-Location` push hit, so the report
that the hook did not recognise it says nothing about `ask_user`'s result shape. That shape
(what its `textResultForLlm` holds) is still unconfirmed: no captured payload, test or GitHub
document shows it, and the approval log will record it the first time one arrives.
Until then the hook is chat-approval only there and says so once (as additional context
on the allowed call, which a host may not show the model). Hooks may also be disabled by
host policy. Do not claim enforcement from a registration alone. Copilot hook timeouts can
fail open; the prose rules still bind.

Update the Zethus plugin in each host and start a fresh session. A marketplace pinned
to `main` receives this after release there. User/repo `install.py` copies receive the
agent, skills and agreement on reinstall, **without hooks**, as before. Re-run the
installer in the existing mode; review edited-file conflicts before using `--force`.
Customized agent files, personal skills and repo working agreements may shadow these
changes. Carry over the approval paragraph, stop row and freshness/branch wording as
well as the updated gates, conduct, implementation and PR skills. No project config
or identity overrides are changed. Refreshing installations on another machine is
the maintainer's step.
