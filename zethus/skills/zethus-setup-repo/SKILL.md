---
name: zethus-setup-repo
description: "Set up Zethus for a new repo: inspect the repo, pick a recommended value and a one-line reason for every option in zethus.config.json, ask the person with the question tool (recommendation first, related options batched into few calls), then write the file and validate it with the kit's own scripts. If a config already exists it shows a diff and asks before changing anything, and never overwrites one silently. Use when a repo has no Zethus config, or when asked to set up, configure or re-check Zethus for a repo."
---

# Set up a new repo

> `<kit root>` is the folder holding Zethus's `scripts/` and `templates/`: the path announced at session start, else two folders above this skill's folder.

Every key in the config is optional, and a repo that sets none still works from repository
evidence. This skill is for the repo where that isn't enough: it reads the repo, **decides every
option itself, with a reason**, and asks the person only to confirm or change those decisions, so a
new repo gets a config that matches it in a few taps rather than a blank file to fill in. For one
branch's parent or update type, use [zethus-branch-base](../zethus-branch-base/SKILL.md).

It writes one config file and stops. It doesn't commit, push or open a PR: the file is a tracked
change when it lives under `.github/`, so landing it is an ordinary change with its own approvals
([the procedure](../../docs/outbound-approval.md)).

## Procedure

### 1. See what is already there

The scripts read the **first** of these that exists, whole, so it is the one to look at (or
replace); the rest are shadowed by it:

| # | Location |
|---|---|
| 1 | `.github/zethus.config.json` |
| 2 | `$ZETHUS_CONFIG` |
| 3 | `.copilot/zethus.config.json` |
| 4 | `.claude/amphion.config.json` |
| 5 | `~/.copilot/zethus/config.json` (the person's defaults for every repo, not this repo's) |

Read the one in force, if any. Its values are the starting point: **an answer already in the file
is the recommendation**, unless the repo's evidence now contradicts it, and then the plan says so
in that row's reason. Never start from the example as if the repo had no config.

### 2. Inspect the repo

Read, don't guess. Each row says what to look at and which keys it decides:

| Look at | How | Decides |
|---|---|---|
| Remotes and the integration branch | `git remote -v`; `git symbolic-ref --short refs/remotes/origin/HEAD`; `git branch -r` | `branchModel.base`: `develop` when `origin/develop` exists beside `main` or `master` (Git Flow), else the remote's default branch (trunk) |
| Branch names in use | `git for-each-ref --format="%(refname:short)" refs/remotes`, grouped by prefix (`feature/`, `epic/`, `release/`, `spike/`, a ticket key) | `branchModel.bases` and `branchModel.updates`: long-lived branches other branches are cut from, and throwaway prefixes |
| How work lands | `git log --first-parent --merges -50 origin/<base>`; whether the base's history is linear; a CONTRIBUTING file or a branch rule that forbids merge commits | `branchModel.style`, `branchModel.update` |
| Build tool and test commands | `package.json` scripts, `pom.xml`, `build.gradle*`, `pyproject.toml`, `Makefile`, `go.mod`, `Cargo.toml`, `*.csproj`; `python <kit root>/scripts/run-local-gates.py --list` for what discovery already finds | `gates.steps` |
| Existing CI | `.github/workflows/*`, `Jenkinsfile`, `.gitlab-ci.yml`, `azure-pipelines.yml`, `.circleci/config.yml`: the commands each job runs | `gates.steps` (gate for gate), `jenkins.*` |
| Where docs live | `docs/specs`, `docs/adr`, `docs/decisions`, `docs/stories`, a root `README.md`, nested `README.md` files, generated Markdown such as `CHANGELOG.md` | `spec.dir`, `adr.dir`, `docSync.map`, `docs.pointerIgnore`, `stories.dir` |
| Commit conventions | `git log -200 --format=%B`: `Co-authored-by:` trailers that name an AI, a signature line, Conventional Commits | `commits.aiTrailer`, `commits.signature` |
| Issue tracker | ticket keys such as `ABC-123` in branch names and subjects; `acli` or `jira` on the PATH | `jira.*`, `stories.dir` |
| Legacy-modernization signs | Struts, JSP, `ksh` wrappers, Control-M or PL/SQL sources, a target architecture document | `modernization.*`, `overseer.*` |

Say what you could not read (no remote, a shallow clone, no CI) in the plan below, because each gap
turns a recommendation into a weaker one.

### 3. Pick a value for every option, with a reason

Write the plan before asking anything: **one row per option in
[`zethus.config.example.json`](../../zethus.config.example.json)** (a user install keeps it as
`config.example.json`), each with the value you recommend and a one-line reason that cites what you
found. A key the repo gives no evidence for still gets a row, and its pick is **omit**, with the
reason.

| Option | Recommend | Because |
|---|---|---|
| `branchModel.base` | The integration branch found above | `origin/develop` exists beside `main`: Git Flow |
| `branchModel.bases` | `{}`, unless long-lived branches have children | no `epic/*` branch has another branch cut from it |
| `branchModel.style` | `"branch-per-change"` | a new branch per change is the default, and nothing here asks for a long-lived working branch; `"pr-later"` only if the person says PRs must not open yet |
| `branchModel.update` | `"merge"` | merge leaves every branch built on this one valid and needs no force push; `"rebase"` only if the repo forbids merge commits on branches |
| `branchModel.updates` | `{}`, or `{"spike/*": "rebase"}`-style entries | only for a prefix of throwaway branches nobody builds on; ask |
| `branchModel.maxBehind` | `0` | any commit behind is caught at the checkpoint; raising it is a recorded decision |
| `gates.steps` | CI's commands, gate for gate; else discovery's list | the workflow runs lint, test and build as these three commands |
| `spec.dir`, `adr.dir` | The folder already used, else `docs/specs`, `docs/adr`, under the docs folder (the repo root, or `docs.localDir`) | `docs/adr` holds 12 records |
| `docs.localDir` | **omit** (specs and ADRs committed), unless the person said the team doesn't want them committed; then `".copilot/zethus"` | the folder holds the per-repo config already, so one exclude line covers both ([local docs](../zethus-conduct/SKILL.md#local-docs)) |
| `docSync.map` | Pairs the repo's own docs name, else `[]` | the root README describes `package.json` and the workflows |
| `docs.pointerIgnore` | Tracked generated Markdown, else `[]` | `CHANGELOG.md` is generated |
| `commits.aiTrailer` | The trailer already in history, else ask | recent commits carry one; it is the team's text, never invented |
| `commits.signature` | `"— Zethus"` | the default; `""` only if the team doesn't want it |
| `plan.checklist` | `"auto"` | the todo tool where there is one, a checklist in the reply where there isn't |
| `oneOff.confirm` | `false` | the person asking is already the go-ahead |
| `memory.enabled`, `memory.mode` | `true`, `"shadow"` | records lessons candidates and stores nothing until the person turns it up |
| `sessionReview.*` | The built-in values | no reason to differ |
| `baselineGates.cache`, `baselineGates.cacheHours` | `true`, `24` | the Stage 0 survey reuses a matching result for a day; `false`, or fewer hours, only when a gate pulls dependencies that move under one commit (then `"cache": false` on that gate in `gates.steps` is the narrower fix) |
| `stories.dir`, `jira.*` | Include only with tracker evidence, else omit | ticket keys appear in 40 of the last 200 subjects |
| `jenkins.*` | Include only with Jenkins evidence, else omit; never a URL | a `Jenkinsfile` is present |
| `modernization.*`, `overseer.*` | Omit | no legacy-modernization signs |
| `identity.*` | Omit, always | a shared file never names one person; `identity.py --save` stores it privately |

The reasons above are the shape, not the wording: each cites the real evidence for this repo.

**Gates are the one row to get exactly right.** List every CI job's command, mark the ones that
can't run on a laptop (a deploy, a step needing a secret) as left out and say why, and add a gate
discovery wouldn't find. A local run that skips a CI gate is a partial run.

### 4. Ask, with the question tool

Ask the way [the kit always asks](../../docs/ask-with-the-question-tool.md): the harness's question
tool (`ask_user`, `vscode/askQuestions`, `ask_questions`, `AskUserQuestion`, `request_user_input`),
never a prose list, never a request to type an exact phrase. Each option has a plain label and a
description of what it means and costs; the recommendation is **first** and marked
**(Recommended)**; no option is preselected. With no question tool in the session, ask a short
numbered list and accept the number or any clear wording.

Show the plan table first, in the reply, so the person can see every pick. Then ask in **as few
calls as the tool allows**, batching related options into one call (most tools take about four
questions a call):

1. **The questions with real alternatives.** Where the file goes; how branches are updated and laid
   out (`style`, `update`, and `updates` if throwaway prefixes were found); the AI co-author trailer.
2. **What can't be inferred**, in the same call if there is room: the Jenkins URL, the tracker, the
   parents of long-lived branches. Each is a question only when the repo showed it is needed.
3. **One multi-select for everything else**: "Change any of these?", listing the evidence-backed
   rows (gates, directories, `docSync.map`, memory, the defaults). Nothing selected means accept
   them all. Ask a follow-up call only for the rows they select.

Prose is right for the open ones: the trailer's text, the Jenkins URL, a branch's parent when no
branch name suggests it. Ask each once, together if they fit in one message.

**Where the file goes** is always asked: `.github/zethus.config.json` (**Recommended** where the
person may change the repo: the team's shared answers, committed), `.copilot/zethus.config.json`
(untracked: add `.copilot/` to the clone's private exclude, `git rev-parse --git-path
info/exclude`, never to the tracked `.gitignore`), or a path for `$ZETHUS_CONFIG`.

**Commit specs and ADRs to this repo?** is always asked, as one question. Options: *Commit them*
(**Recommended**, first, unless the person already said the team doesn't want Zethus's specs and
ADRs committed), and *Keep them local* (in `.copilot/zethus`, git-excluded, with each PR body
carrying their decisions inline instead). A local answer is a fact about this clone. Write
`"docs": {"localDir": ".copilot/zethus"}` to the untracked `.copilot/zethus.config.json`, never
the committed file, whichever file the rest of the answers went to. Then run
`python <kit root>/scripts/docs-location.py --exclude` yourself and say in one line that it added
the exclude line.

A dismissed picker, or no answer, means **no change**: write nothing for that question and say so.

### 5. Write the file, then validate it

Write the picks, nothing else: every option the plan decided, in the example's order and layout,
without its `_…Readme` notes, and without a block whose pick was *omit*. Never write `identity`,
a credential, or a real Jenkins URL into a committed file (a placeholder host in the shared file,
the real one in the untracked file, as [the README](../../README.md#jenkins-base-url) says).

**If a config already exists** at the location chosen, do not write over it:

1. Write the proposal beside it, outside the repo's tracked paths (a scratch folder), and show the
   difference: `git diff --no-index --no-color -- <existing> <proposal>`.
2. Ask with the question tool: **Apply only the changes shown** (Recommended, keeps every key the
   proposal doesn't mention), **Replace the file** (every key you didn't pick is lost), **Keep the
   existing file**. A dismissed picker means keep it.
3. Apply only what was chosen, then continue.

Then check the file with the kit's own scripts and fix what they report, in the same turn:

| Check | Command | Proves |
|---|---|---|
| It parses, and the gates are well formed | `python <kit root>/scripts/run-local-gates.py --list --config <file>` | valid JSON; the gate list is the one the plan promised |
| The branch model is valid | `python <kit root>/scripts/base-freshness.py --base-for <a branch of the repo> --config <file>` | `branchModel.*` is accepted, a map entry resolves, and the base it names exists |
| Jenkins, if written | `python <kit root>/scripts/jenkins-url.py --config <file>` | the URL resolves, from config or the environment |
| Local docs, if chosen | `python <kit root>/scripts/docs-location.py` | the folder is the one chosen, it is set by `.copilot/zethus.config.json`, and git ignores it |
| No misspelt key | read the file against the example config | every key written is one the example has |

A check that fails is a defect in the file, not a note for the person: correct it and run it again.

### 6. Report

Say where the file is and whether git tracks it; each option's final value with its reason (the
plan table, updated for what the person changed); what you left out and why; the checks and their
results; and what was not checked (a CI job you couldn't map, a branch pattern you couldn't see).
Then say what's next: for a tracked file, taking it through the normal procedure.

## What this skill always asks

These can't be read from a repo, so they are asked whenever they apply, never guessed:

- **Where the file goes**, because who may change the repo isn't in it.
- **Whether specs and ADRs are committed**, because whether the team wants them in the repo isn't
  in it either.
- **The AI co-author trailer's text**, when history doesn't show one.
- **The parent of a long-lived branch**, because a branch name doesn't say what it was cut from.
- **Which prefixes are throwaway** (the ones that may rebase).
- **The Jenkins URL and job path**, never read from a remote, a `Jenkinsfile` or a log.
- **Whether the team uses a tracker**, when the evidence is thin.
- **Whether this is a modernization**, before any `modernization.*` or `overseer.*` key.
- **Who Zethus works for**: not written here; `identity.py` resolves it, or asks once.
