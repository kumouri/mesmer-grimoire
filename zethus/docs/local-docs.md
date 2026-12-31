# Keep specs and ADRs local: `docs.localDir`

**Status:** DRAFT (every question answered, not signed off; build under way, see [Phases](#phases)) · **Owner:** Ceryce Armstrong · **Date:** 2026-12-29 · **Related:**
[`phase-advance-without-pr.md`](phase-advance-without-pr.md), [`phase-advance-on-push.md`](phase-advance-on-push.md),
[the config chain](../README.md#config-for-user-level-use), [`identity-of-the-person.md`](identity-of-the-person.md)

**Requested by:** Ceryce Armstrong · **Signed off:** not yet · **Written by:** Claude Code (AI agent)

> The build is under way, one PR per phase: [Phases](#phases) says which are merged and which in review, and
> [As built](#as-built) lists each deviation. Every fact below is cited at commit `b04960d` (the tip of
> `develop` when this was written). Where local docs live, and all ten
> [open questions](#open-questions), are decided: Ceryce's rulings, 2026-12-29, are under
> [Decisions](#decisions). The spec is still `DRAFT` because it is not signed off, and sign-off is
> hers.

## The ask

Ceryce, 2026-12-29, two requests about Zethus, paraphrased:

1. Zethus should be able to keep its documentation local, mainly specs and ADRs.
2. Pushing to a branch without opening a PR should count as progress toward a goal.

- **Answers:** item 1. On a busy or closely watched work repo, the team doesn't want Zethus's specs
  and ADRs committed. Zethus still has to write them, read them at every stage that needs them, and
  keep every pointer to them honest, so that nothing committed or published points at a file no one
  else can see.
- **Does not answer:** item 2. It is already built, as the `pr-later` branch style
  ([the record](phase-advance-without-pr.md)), and Ceryce confirmed on 2026-12-29 that it leaves no
  gap.

## The problem, measured

This is a missing capability, not a rate, so there is no incident count to take. The evidence is
structural: every place below assumes a spec or ADR is a tracked file. One number is measurable,
and it is the headline in [Before and after](#before-and-after): the tracked files Zethus adds to a
repo for one specced change with one decision. Today that is at least three (the spec, the ADR and
the ADR index, F1, F2). The ask needs it to be zero.

## What is true today

| # | Fact | Where (`file:line` @ `b04960d`) | How verified |
|---|---|---|---|
| F1 | `new-spec.py` writes `<repo>/<spec.dir>/<slug>.md`, `spec.dir` defaulting to `docs/specs` | `zethus/scripts/new-spec.py:64-67` | read |
| F2 | `new-adr.py` writes `<repo>/<adr.dir>/<id>.md` and appends a row to `<adr.dir>/README.md`, creating it if missing | `zethus/scripts/new-adr.py:118-133`, `:79-89` | read |
| F3 | An absolute `spec.dir` or `adr.dir` already writes elsewhere, because joining an absolute path onto the repo root replaces it. Nothing else in the kit knows the docs moved | `new-spec.py:64`; `new-adr.py:118` | pathlib probe: `PurePosixPath('/repo') / '/opt/notes'` gives `/opt/notes`, and the Windows form does the same |
| F4 | Config is the **first file found**, `.github/zethus.config.json` first. A personal file is never read when a committed one exists. `identity` is the one key read from every file, most personal first, through `identity_config_candidates` | `zethus/scripts/_common.py:40-47`, `:110-127`; `zethus/scripts/_identity.py:110-128`; `zethus/README.md:556-560` | read |
| F5 | The README already documents keeping a per-repo file out of git with the clone's `.git/info/exclude` (`.copilot/`), never the tracked `.gitignore`, and `git rev-parse --git-path info/exclude` for a worktree | `zethus/README.md:571-582` | read |
| F6 | One `info/exclude` covers every worktree of a clone: from a linked worktree, `--git-path info/exclude` prints the main clone's `.git/info/exclude` | — | scratch repo, git 2.45.2: `.copilot/` excluded in the main clone; a new file under it in a linked worktree stayed out of `git status` |
| F7 | Excluded files are lost silently. `git worktree remove` (no `--force`) deletes a worktree that holds them, and `git clean -fdx` deletes them in any checkout | — | the same scratch repo: both removed the excluded spec files without a prompt |
| F8 | An excluded folder that is **its own git repo** survives `git clean -fdx`; only `git clean -ffdx` removes it. `git worktree remove` still deletes it with the worktree | — | the same scratch repo, `git init` inside the excluded folder |
| F9 | The config is looked for from the checkout's own root, the nearest folder holding `.git`. A linked worktree's root is the worktree, so the main checkout's untracked `.copilot/zethus.config.json` is never read there, and a linked worktree falls back to the next config, or none | `_common.py:38-47`, `:101-107` | read; F6's probe shows the folder is not shared |
| F10 | `docs-pointer-check` lists Markdown with `git ls-files --cached --others --exclude-standard`, so it never scans an excluded file. Paths given on the command line are walked directly, with no git listing | `zethus/scripts/docs-pointer-check.py:55-68` | read |
| F11 | A pointer passes if its target exists on **this disk** with exact case. Whether git tracks or ignores the target is never asked, so a committed doc linking to an excluded local spec passes here and breaks on every other clone and in CI | `docs-pointer-check.py:73-93`, `:128-135` | read |
| F12 | `run-local-gates` honours a `push-red` waiver only from a signed-off spec under `<repo>/<spec.dir>`. A waiver in a spec kept elsewhere is never seen, so the gate blocks a push the person allowed | `zethus/scripts/run-local-gates.py:440`; `zethus/scripts/_gate_rulings.py:179-188` | read |
| F13 | `gate-remediation-check`, with no arguments, checks every live spec under `<repo>/<spec.dir>` and nothing else | `zethus/scripts/gate-remediation-check.py:123-128` | read |
| F14 | `baseline-gates.py scope` lets Phase -1 change files under `spec.dir` without a finding naming them | `zethus/scripts/baseline-gates.py:380-391` | read |
| F15 | `implement-phase` updates the spec "in the same branch" each phase, and the spec rides with the bottom phase | `zethus/skills/implement-phase/SKILL.md:87`, `:122` | read |
| F16 | In `pr-later`, each phase's evidence (deviations, gate table, merges from the base) lives in the spec's *As built* list until the PR opens | `zethus/docs/phase-advance-without-pr.md:95-97` | read |
| F17 | The PR template asks for the spec's path or link and the ADR ids, and for the spec that records any gate ruling | `zethus/templates/pr.md:9`, `:11`, `:36`, `:42` | read |
| F18 | The `sessionStart` hook announces the kit root, the config order and who the session works for. It says nothing about where docs go | `zethus/com.github.copilot/hooks/session_start.py:82-91` | read |
| F19 | Neither the stop guard nor the approval guard reads a spec or ADR path | — | `grep -niE "spec\|adr\|docs/"` over both hooks: only comments, prompt text and the approval doc's name |
| F20 | The agent file is 27,811 characters against a 28,000 budget that fails CI, so 189 characters are left | `scripts/check_zethus_agent_budget.py`, run 2026-12-29 | ran it |
| F21 | `new-adr.py` gives Mnemosyne a repo-relative pointer to the record. For an excluded file, that names a path other clones don't have | `new-adr.py:61-72`; `_common.py:178-188` | read |
| F22 | `new-adr.py`'s own docstring says a decision binds nothing until it is written down "somewhere tracked" | `new-adr.py:13-15` | read |
| F23 | `spec-to-stories`' story template cites the spec by repo path, and Jira is outward-facing | `zethus/templates/story.md:4` | read |
| F24 | `write-spec-full`, `write-adr` and `zethus-setup-repo` name `docs/specs` and `docs/adr` as where these go | `zethus/skills/write-spec-full/SKILL.md:18-19`; `zethus/skills/write-adr/SKILL.md:17-18`; `zethus/skills/zethus-setup-repo/SKILL.md:75` | read |
| F25 | A `docs.*` namespace already exists in config: `docs.pointerIgnore` | `zethus/README.md:661`; `docs-pointer-check.py:198` | read |
| F26 | No Zethus skill or script runs `git clean` | — | `grep -rn "git clean" zethus` over `*.md` and `*.py`: no hit outside this spec |

**What this research did not cover:** whether each Copilot surface lets the agent's `read` and
`edit` tools reach the main checkout's folder from a linked worktree without a prompt.
[Question 2](#decisions) chose the main checkout, so Phase 0 measures this.
Amphion's own skills were not read, beyond knowing that they share some config keys with Zethus.
The modernization artefacts and the session-review report were not traced, because they are out
of scope.

## Assumptions checked

1. The ask could be read as needing only a config value, since an absolute `spec.dir` already
   writes elsewhere (F3). It doesn't: four readers would miss the spec (F12 to F15), the pointer
   check would pass leaks (F11), and the PR body would link a file the reviewer can't open (F17).
   This changes **Design**: one resolver that every reader and writer asks.
2. An excluded folder is easy to lose: worktree removal and `git clean -fdx` delete it without a
   word (F7). A config file is cheap to re-create; a signed-off spec isn't. This raised
   question 5, ruled yes: the folder becomes its own git repo ([Decisions](#decisions)). It also
   added the warnings in **What changes**.
3. A personal config would seem enough to opt one repo in. It isn't, twice over: on a repo with a
   committed Zethus config, the committed file is read first and alone (F4), and in a linked
   worktree the untracked per-repo file isn't read at all (F9). Without a fix, a linked worktree
   would quietly write specs into the tree to be committed. This changes **How the setting is
   chosen**.

## Design

### Approach

One new key, `docs.localDir`, holds the path of a **git-excluded folder inside the repo**. It is
one key for both kinds ([question 6](#decisions)): when it is set, specs and ADRs live under it;
`spec.dir` and `adr.dir` keep their meaning, relative to that folder instead of the repo root. With the suggested value `.copilot/zethus`, a spec is at
`.copilot/zethus/docs/specs/<slug>.md` and an ADR at `.copilot/zethus/docs/adr/<id>.md`, and the
relative links between them (`../adr/…`) work exactly as they do in a committed `docs/`.

The folder is kept out of git through the clone's `.git/info/exclude`, never a committed
`.gitignore`, which would itself be a tracked change (F5). Zethus checks that git ignores it before
it writes anything there.

A single resolver in `_common.py`, `docs_root(repo, config)`, returns the folder, whether it is
local, and why. Every script that writes or reads a spec or ADR asks it, so no reader can miss a
spec that moved (F12 to F15). It logs its choice and the config that set it, the way `identity.py`
and `base-freshness.py` do.

Unset or `""`, the default, means committed docs. A repo that doesn't set the key gets byte for
byte what it gets today: the same paths, the same hook text, the same PR body.

### Where local docs live

**Decided** by Ceryce, 2026-12-29: a git-excluded folder inside the repo, its path a setting in
`zethus.config.json`. The options weighed:

| Option | What it means | What it costs | |
|---|---|---|---|
| **A — a git-excluded folder in the repo, path in config** | `docs.localDir`, e.g. `.copilot/zethus`, excluded in `.git/info/exclude` | `git worktree remove` and `git clean -fdx` delete it silently (F7); [questions 2 and 5](#decisions) and the warnings answer that. A fresh clone starts empty. If the exclude line goes missing, `git add -A` would commit it, so Zethus checks before every write | **Chosen.** Inside the workspace, so every Copilot surface's tools and the person's editor read and edit it with no prompt. One exclude line covers every worktree (F6), and with `.copilot/zethus` it is the same line that already keeps the per-repo config untracked (F5) |
| B — a user-level folder per repo | `~/.copilot/zethus/repos/<repo key>/` | Outside the workspace: the agent's own tools may prompt or refuse on some surfaces. Needs a stable key per repo, which a rename or a new remote breaks | Rejected: Ceryce prefers the folder in the repo. It would have survived every git operation, which is why question 5 was asked |
| C — inside the git directory | `$(git rev-parse --git-common-dir)/zethus/docs/`, the way `baseline-gates` keeps its record | Hidden inside `.git`: editors and Copilot's search skip it, so neither the person nor the agent browses it easily | Rejected. A spec the person can't easily open fails the sign-off step |
| D — B, linked into the workspace | B's folder, with an excluded junction or symlink pointing to it | B's key plus A's exclude setup. Untested: how `git clean` and `git worktree remove --force` treat a junction on Windows | Rejected |

**Across branches.** The folder is untracked, so it stays put when the branch changes and every
branch sees it. That suits Zethus: one change's phases span several branches (a stack) or several
commit series (`rebase`, `pr-later`), and one spec covers them all. Two tasks can't create a spec
with the same slug, because `new-spec.py` refuses to overwrite (`zethus/scripts/_common.py:241-247`),
and ADR ids are date-keyed, so parallel work doesn't collide there either.

**Across worktrees.** Each worktree has its own working tree, so a relative `docs.localDir` names a
different folder in each. Zethus's own rule puts parallel tasks in separate, short-lived worktrees
(`zethus/copilot-instructions.md:96`), and removing one deletes its folder (F7). The ADR record is
repo-wide and grows over months. So a linked worktree uses the **main checkout's** folder, found
from `git rev-parse --git-common-dir`: one store per clone, outliving every worktree
([question 2](#decisions)). If Phase 0's probe finds that the agent's tools can't reach that folder
from a linked worktree without a prompt, the worktree uses its own folder instead, and Zethus warns
before the task ends.

**Backup and history.** Committed docs get history from git, local docs don't, and `git clean -fdx`
is a common reset. So the folder is a git repo of its own, with no remote
([question 5](#decisions)), built in Phase 3: that gives history and survives `git clean -fdx`
(F8). Nothing in Zethus runs `git clean` (F26).

### How the setting is chosen

- **The key.** `docs.localDir`: a path relative to the checkout's root, which in a linked worktree
  is the main checkout's ([question 2](#decisions)). An absolute path, or one that leaves the
  repo, is a usage error: the decision is a folder in the repo. `spec.dir` and `adr.dir` are read
  relative to it.
- **The default value to suggest.** `.copilot/zethus`, because the README's recipe already
  excludes `.copilot/` for the per-repo config (F5), so one exclude line covers both
  ([question 3](#decisions)).
- **Read most personal first, like `identity`.** Every other key is the first config found, with
  the committed file read first (F4). That would make this key useless where it matters most: a
  repo whose committed config the person doesn't control. So `docs.localDir`, like `identity`, is
  read from every file, most personal first: `--config`, `$ZETHUS_CONFIG`,
  `.copilot/zethus.config.json`, `~/.copilot/zethus/config.json`, then `.github/zethus.config.json`
  and `.claude/amphion.config.json`, reusing `identity_config_candidates` rather than a second
  copy of that order. When a personal value overrides a committed one, the session
  announcement and the script output say so ([question 1](#decisions)).
- **In a linked worktree,** the resolver also reads the main checkout's untracked
  `.copilot/zethus.config.json`, after the worktree's own and before the user-level file, so the
  setting doesn't silently vanish (F9). That covers this key only; changing how every key is read
  in a worktree is a separate change.
- **Where the choice is written.** The per-repo untracked `.copilot/zethus.config.json`: it is a
  fact about this repo. `zethus-setup-repo` asks it as one question ("Commit specs and ADRs to this
  repo?", with *Commit them (Recommended)* first unless the person said the team doesn't want
  them), writes a local answer to the untracked file, never the committed one, and adds the
  exclude line.

### What changes

**Writers.**

- `new-spec.py` and `new-adr.py` write under `docs_root()`. Before writing, they run
  `git check-ignore` on the target. If git would see the file, they write nothing and exit 2,
  naming the exclude file (`git rev-parse --git-path info/exclude`) and the line to add. Their
  output names the location in one line: `created .copilot/zethus/docs/specs/retry.md (local, not
  tracked)`. The ADR index goes with the ADRs.
- A new `docs-location.py --exclude` appends the line to that exclude file, once, and logs it. The
  agent runs it itself and says so in one line: it changes one local file in `.git`, which no one
  else sees ([do the work yourself](do-the-work-yourself.md), [question 4](#decisions)).
- `new-adr.py` hands Mnemosyne a pointer marked local (`local:docs/adr/<id>.md`), so a lesson
  promoted to a shared store doesn't name a file other clones lack (F21).
- Each logs the resolver's choice to its existing run log.

**Readers: phase gates that look for a spec.**

- `run-local-gates` reads `push-red` waivers from the local folder and from the tracked `spec.dir`,
  the union of both (F12, [question 9](#decisions)); writers write only to the local folder. A
  waiver found only locally is honoured, and the output says the ruling is local, so the PR body
  states it in full.
- `gate-remediation-check` with no arguments checks the live specs in both places (F13).
- `baseline-gates.py scope` exempts the tracked `spec.dir` only in committed mode (F14). With local
  docs, a tracked change under `docs/specs/` is no longer exempt: it is a file no finding names.
- `implement-phase` step 6 updates the spec where the resolver says, and says so: in local mode the
  phase's commits carry no spec and their messages say nothing about it
  ([question 10](#decisions)), and its *As built* list is written in the local folder (F15, F16).
  The precondition (the spec is `SIGNED-OFF` or `PARTIAL`) reads the same spec.
- The stop guard and the approval guard need nothing (F19). The approval guard gains no leak check
  either: `--local-leaks` runs in the script and the skills only ([question 7](#decisions)).

**Pointers stay honest: `docs-pointer-check`.**

- **A tracked doc never points at a file git ignores** (new, blocking, in every mode). A link, or
  with `--code-spans` a backticked path, whose target exists but is ignored (`git check-ignore`) is
  a finding: `points to a file git ignores, so it exists only on this machine`, or, when the target
  is under `docs.localDir`, `points into the local docs folder`. Today both pass (F11). A target
  that is untracked but not ignored still passes, since it is about to be committed with the change.
- **Nothing committed or published names a local doc** (new, blocking, when `docs.localDir` is
  set). `--local-leaks <base>` scans three things for a local doc's file name, its id, or the
  folder's path: the lines the branch adds in tracked files of any type (`git diff <merge-base>`),
  the branch's commit messages (`git log <merge-base>..HEAD`), and, with `--body-file <path>`, a PR
  body before it is sent. `pre-push-gates` runs it with the other docs checks, and
  `zethus-pr-description` runs it on the body file before the PR approval is asked.
- **The local docs' own pointers.** The git listing never reaches the excluded folder (F10), so the
  check also walks `docs.localDir` directly. A local spec's links to its ADRs and to repo files are
  all checked, since the folder is inside the repo.

**PR descriptions.** In local mode, `zethus-pr-description` and `templates/pr.md` don't link or
name the spec or an ADR (F17). The body says the spec is kept locally
([question 8](#decisions)), then carries what a reviewer needs from it, inline: the problem in two or three lines, which phase this is, each decision this
PR relies on as its one-sentence decision with the options it beat, and any gate ruling as its full
row. A decision that binds the team must reach them in something they can read (F22), and in local
mode that is the PR body. Stories from `spec-to-stories` cite the spec by title, not by path (F23).

**Session-start hook.** When `docs.localDir` is set, the announcement gains one line after the
config order: where specs and ADRs go and which config set it; that no tracked file, commit message
or PR body links or names them; and that `git clean -ffdx` (or `-fdx`, until Phase 3 makes the
folder its own repo) and removing a worktree that holds the folder delete them. If `git check-ignore` says
the folder is not ignored, the line says so and names the exclude file. A repo on the default gets
the same text as today (F18).

**Agent, working agreement and docs rules.**

- The agent file has 189 characters left (F20). It gains only `docs.localDir` in *Config you read*
  (about 16 characters). The rule goes in the working agreement (*Docs stay in sync* and *Pull
  requests*), the long form in `zethus-conduct`, and the per-stage steps in the skills that run them.
- The docs rules file gains one bullet: a tracked file never links to a local-only doc.
- `write-spec-full`, `write-spec-minimum`, `write-adr` and `zethus-setup-repo` say "under the docs
  folder" where they name `docs/specs` and `docs/adr` (F24).
- The README's config table and the example config gain the key, next to `docs.pointerIgnore`
  (F25), and the README's config-chain prose notes the second most-personal-first key.

### What it costs

- **Code:** one resolver, used by five scripts; one small new script; two new `docs-pointer-check`
  rules; one hook line. All stdlib, through the `git()` helper the scripts already share.
- **Runtime:** `--local-leaks` reads one diff and one log per push. An estimate, not measured:
  well under a second on a normal branch.
- **Process:** in local mode, the team's only copy of a decision is the PR body. That is the
  intended trade, and the cost is that the body has to be complete.

### What it does not stop

- `git clean -ffdx`, or deleting the clone, removes the local docs. Phase 3's own repo
  ([question 5](#decisions)) makes the ordinary `git clean -fdx` safe, not those.
- A person pasting a local path into a commit by hand, outside Zethus, is caught only if it reaches
  a line `--local-leaks` scans before the push.
- A spec on one machine is not on another. Local means local.
- In `pr-later`, a pushed backup branch doesn't carry the *As built* evidence (F16); that stays in
  the local folder until the PR opens.

## Phases

Phase -1 is dropped: the untouched base is green ([below](#pre-existing-gate-failures)). Every
phase logs what it builds, in the script's run log.

| Phase | What | Behaviour change | Gated on | Verified by |
|---|---|---|---|---|
| 0, merged (PR #102) | A new script in `zethus/scripts/`, `docs-location.py`, report-only, with its run log (`~/.copilot/zethus/logs/docs-location.log`): the folder `docs.localDir` would give in this checkout and, in a linked worktree, in the main checkout; which config set it; whether git ignores it; whether it is a git repo of its own; and every tracked file that names a spec or ADR path today (what `--local-leaks` would flag). Because question 2 chose the main checkout: a manual probe, recorded here, of whether the agent's `read` and `edit` tools reach that folder from a linked worktree on each surface Ceryce uses | **None**: nothing else reads `docs.localDir` yet | Sign-off of this spec | Its unit tests; the probe table |
| 1, merged (PR #103) | The resolver (`docs_root()` in `_common.py`: most personal first, the main checkout's untracked config in a linked worktree, a usage error for a path outside the repo) and the pointer guards: the ignored-target rule, `--local-leaks` with `--body-file`, and walking `docs.localDir`. No writer uses the resolver yet | The ignored-target rule can newly fail a repo whose tracked doc links to an ignored file. Nothing else changes for a repo without the key | Phase 0 pushed | `test_zethus_local_docs.py` (below); `run-local-gates` green |
| 2, in review (PR #105) | Writers and readers on the resolver: `new-spec` and `new-adr` (with the `check-ignore` refusal and the Mnemosyne pointer), `docs-location.py --exclude`, `run-local-gates` waivers, `gate-remediation-check`, `baseline-gates scope`; the session-start line; `zethus-pr-description`, `pr.md`, `implement-phase`, `pre-push-gates`, `spec-to-stories`, `zethus-setup-repo`, the agent's config list, the working agreement, `zethus-conduct`, the docs rules, the README, the example config | Local docs work end to end. A repo without the key is unchanged, which the tests pin | Phase 1 pushed | The test plan below; a fixture run with the key set leaves `git status` clean |
| 3, in review (PR #106) | The folder as its own git repo, no remote (question 5). `docs-location.py --exclude` also runs `git init` there; `new-spec` and `new-adr` commit what they write; `implement-phase` commits the folder at each phase's end | Local docs keep history and survive `git clean -fdx` | Phase 2 pushed | Its tests, including F8's probe as a test |

When a phase is pushed, mark it `in review (PR #n)` here, and `merged (PR #n)` once its PR merges.

### Phase 0 probe: do the agent's tools reach the main checkout's folder?

From a linked worktree, can the agent's `read` and `edit` tools open and change a file in the main
checkout's `docs.localDir` folder without a prompt? [Question 2](#decisions) depends on the answer.

| Surface | Result | Evidence |
|---|---|---|
| The surfaces Ceryce uses | **Passed:** the tools reach the folder | Ceryce's word, 2026-12-29: she had tested it before this build. Question 2's ruling, the main checkout's folder, stands |
| Copilot CLI 1.0.129 on Windows, on the machine that ran this build | Reached it only where the path was already allowed. That means under the system temp folder (read and edit, no prompt), or with `--add-dir <main checkout>` (edit, no prompt). Elsewhere, with every tool allowed and no path allowed, the read was refused for want of an interactive answer. In an interactive session that refusal is a permission prompt, which was not run here. A worktree nested inside the main checkout behaved the same way | A scratch repo with the folder excluded, `copilot -p … --allow-all-tools --deny-tool shell`, six runs on 2026-12-29 |

The design is unchanged: a linked worktree uses the main checkout's folder. On the CLI, approve
that path when asked, or start the session with `--add-dir` naming the main checkout.

### As built

- **Phase 0.** The probe is recorded on Ceryce's word, with the CLI measurement beside it (above).
- **Phase 0.** `docs-location.py` reads the key with a small reader of its own: `identity`'s
  candidate order, plus the main checkout's untracked config in a linked worktree. The shared
  resolver, `docs_root()`, is Phase 1's, and Phase 1 replaces that reader with it.
- **Phase 1.** That reader is gone: `docs-location.py` asks `docs_root()`, and a value outside the
  repo is now its usage error (exit 2) rather than a line in the report.
- **Phase 1.** The most-personal-first order moved into `_common.py` as
  `personal_config_candidates()`, which takes the main checkout as an option.
  `_identity.identity_config_candidates` now calls it without that option, so `identity` keeps
  its order and never reads the main checkout's config. One copy of the order, as Design asks.
- **Phase 1.** A value naming the repo root itself (`.`, or `docs/..`) is refused too: a folder
  that is the whole repo can't be excluded from it.
- **Phase 1.** `--local-leaks` matches an id on its own only when it has a hyphen. A one-word slug
  such as `retry` is ordinary prose, and matching it would fail most branches, so only `retry.md` or
  the folder's path names that spec. An ADR's date-keyed id always has a hyphen. The ADR index,
  `README.md`, is never a needle. The folder's path is not matched where it only begins a longer
  name, so `.copilot/zethus.config.json` is not a leak of `.copilot/zethus`.
- **Phase 1.** `--body-file` is accepted only with `--local-leaks BASE`, since both scan for the same
  names.
- **Phase 1.** From a linked worktree, a local doc's pointers resolve against the main checkout,
  where the folder is, and its findings are shown as `main checkout <path>`.
- **Phase 1.** Where git can't say which files it ignores (no git, not a work tree), the
  ignored-target rule is skipped and the summary says so in one line, rather than passing silently.
- **Phase 1.** CI on Linux found that `C:/abs` slipped through the refusal there, because it is
  not an absolute path on Linux. A Windows drive or share is now refused on every OS, since one
  config can be read on both.
- **Phase 2.** `--dir` on `new-spec` and `new-adr` is read like `spec.dir` and `adr.dir`: relative to
  the local folder when the key is set.
- **Phase 2.** The writers name what they wrote as `created <path> (local, not tracked)`, and from
  a linked worktree as `main checkout <path>`. The ADR index line reads the same way.
- **Phase 2.** `docs-location.py --exclude` appends the anchored, directory-only line
  `/<docs.localDir>/`. It adds nothing when git already ignores the folder (`.copilot/` from the
  README's recipe covers `.copilot/zethus`), and asks git again after writing, failing if a
  negating pattern still un-ignores it.
- **Phase 2.** A value the resolver refuses is a usage error (exit 2) in every script that asks it,
  `run-local-gates` included. The session-start hook is fail-open, so there it is one line telling
  the agent the value was refused, never an exception.
- **Phase 2.** The leak scan is step 6 of `pre-push-gates`, after the gate run. The PR skill runs it
  on the body file before asking to open the PR.
- **Phase 2.** `baseline-gates scope`'s log says the spec directory is exempt from nothing in local
  mode. Without the key its log line is unchanged.
- **Phase 3.** `new-spec` and `new-adr` also make the folder its own repo on their first write if
  it isn't one yet, not only `--exclude`. Where `.copilot/` was already excluded by the README's
  recipe, nothing ever asks for `--exclude`, and the folder would otherwise never get history.
- **Phase 3.** The phase-end commit is `docs-location.py --commit "<message>"` (everything in the
  folder). `implement-phase` step 6 runs it, and with nothing new it says so and exits 0.
- **Phase 3.** The commits use the person's git identity. Where git has none, they use `Zethus`
  with an empty email instead of failing. The repo has no remote, so nothing published carries it.
- **Phase 3.** A commit that can't be made (a signing key that isn't available, say) is reported
  in one line, and the doc stays written, because history is a backup, not a gate. `--commit` is
  the exception: there a failed commit is exit 2, since committing is its whole job.
- **Phase 3, noticed.** `git clean -fdx` still deletes the per-repo `.copilot/zethus.config.json`
  that sits beside the folder: it is ignored and untracked, and it is not inside the folder's repo.
  The specs and ADRs survive, but `docs.localDir` reads as unset until that file is written again,
  and in the meantime `new-spec` would write to the committed tree. Not changed here, because the
  config's path is the kit's, not this spec's.
- **Phase 0.** The tracked lines it lists come from `git grep` for `<spec.dir>/` and `<adr.dir>/`.
  That is an upper bound on what `--local-leaks` will flag, since that check reads only the lines a
  branch adds and looks for the names of docs that are actually local.
- **Every phase.** The spec is not signed off. The build started on Ceryce's standing rule that a
  spec whose questions are all ruled starts its build once it merges, so the status stays `DRAFT`.

## Pre-existing gate failures

None — no gate this spec's phases touch fails on the untouched base. On `b04960d`, before any edit:
`python scripts/check_identifiers.py`, `python zethus/scripts/docs-pointer-check.py zethus`,
`python scripts/check_zethus_agent_budget.py` (a warning, 189 characters left, not a failure: F20)
and the `tests.test_zethus` and `tests.test_copilot_plugins` modules. The full CI suite was not
run, because it takes longer than this job's tool timeout. The implementer runs
`baseline-gates.py survey` at their own Stage 0.

## Gate remediation

None — no phase remediates anything a local gate checks. Phase 2's edit to the agent file has to
stay inside the budget check (F20); that is a constraint on the phase, not a remediation.

## Test plan

The tests go in a new module under `tests/`, `test_zethus_local_docs.py`.

| Phase | Test | Level | Proves |
|---|---|---|---|
| 0 | `docs-location.py` in a temp repo: with the key unset, set and ignored, set and not ignored, and in a linked worktree; it reports the folder, the config that set it and the ignore state, and lists a tracked file that names `docs/specs/x.md` | unit | The report is right, and it writes nothing (`git status` unchanged) |
| 1 | Precedence: a committed value and a personal one give the personal one, with the override reported; unset gives committed docs | unit | Most personal first (question 1) |
| 1 | A linked worktree with no config of its own reads the main checkout's untracked config | unit | F9 is closed: a worktree never falls back to committing specs |
| 1 | An absolute `docs.localDir`, or one with `..` that leaves the repo, exits 2 and writes nothing | unit | The folder is always in the repo |
| 1 | A tracked doc linking to an excluded file fails, with the ignored reason; the same link to an untracked, not-ignored file passes | unit | F11 is closed, and new docs in the same change still pass |
| 1 | `--local-leaks`: an added line, a commit message and a body file that name a local spec's file name, id or folder path each fail; the same text with nothing local passes | unit | Nothing committed or published names a local doc |
| 2 | With the key set and ignored, `new-spec` and `new-adr` write under the folder, put the ADR index there, and leave `git status` clean | integration | The headline: zero tracked files |
| 2 | With the key set but not ignored, `new-spec` and `new-adr` write nothing and exit 2, naming the exclude file; after `docs-location.py --exclude` they succeed | integration | Zethus never writes a local doc git would commit |
| 2 | Without the key, `new-spec` and `new-adr` write the same paths and bytes as today | integration | Nothing changes for a repo that doesn't opt in |
| 2 | `run-local-gates` honours a `push-red` waiver found only locally, and says it is local; `gate-remediation-check` finds a live local spec | integration | F12 and F13 are closed |
| 2 | `baseline-gates scope` with the key set flags a changed tracked `docs/specs/` file | unit | F14: a committed spec is no longer exempt in local mode |
| 2 | The session-start text is unchanged without the key and gains the one line with it | unit | F18 |
| 2 | The Mnemosyne candidate pointer is `local:…` | unit | F21 |
| 2 | The agent file stays under budget, and names `docs.localDir` | unit (existing budget test, plus a pin) | F20 |
| 3 | A local spec survives `git clean -fdx` once the folder is its own repo, and each script write is a commit there | integration | F8, and history |

**Mutation check:** drop the `check-ignore` call from the pointer check, and the excluded-link test
must fail. Read the key first-found instead of most personal first, and the precedence test must
fail. Drop the main-checkout lookup, and the linked-worktree test must fail.

## Rollout and rollback

- Unset by default, so a repo opts in by setting the key. Each phase reverts as one PR.
- Reverting Phase 2 with docs in the folder leaves them on disk, untouched. Zethus then writes to
  the repo again and doesn't read the folder. Nothing in Zethus deletes the folder, ever.
- A repo switching to local mid-change keeps its committed specs where they are. New ones go to the
  folder, and readers read both (question 9).

## Before and after

| Headline metric | Baseline (n, window) | Target | After (n, window) |
|---|---|---|---|
| Tracked files Zethus adds for one specced change with one ADR, in a repo set to keep docs local | 3 (spec, ADR, ADR index), by reading F1 and F2 | 0 | 0: `git status` is empty after `new-spec` and `new-adr` with the key set, in `Phase2Writers.test_with_the_key_set_and_ignored_nothing_tracked_is_added` (n = 1 fixture repo per run, every CI run from Phase 2 on) |

## Out of scope

- **Item 2 of the ask:** already built as `pr-later`, and confirmed to leave no gap.
- **A folder outside the repo:** rejected in the decision above.
- **Stories, constitutions, rule ledgers, fixture manifests, session-review reports:** they have
  their own keys and readers, and the ask named specs and ADRs. Each can follow the same resolver
  later, one at a time.
- **Syncing local docs between machines, or a private remote:** local means one machine. The
  folder's own repo (question 5) has no remote, and covers history on that machine only.
- **Reading every key from the main checkout's config in a linked worktree:** this spec does it for
  `docs.localDir` only. Doing it for every key changes config resolution for everyone.
- **Moving docs already committed** into the folder, or back: a person's call, with git, on their own
  branch.
- **An approval-guard check on leaks:** the script and the skills run `--local-leaks` before every
  push and PR. A hook check is worth adding only if a leak gets past them ([question 7](#decisions)).

## Open questions

All ten are answered. Ceryce ruled on each, 2026-12-29, on a Telegram picker, and each time chose
the option the spec recommended. Each ruling, with its reason and its cost, is under
[Decisions](#decisions). The ADRs are written at sign-off.

1. **How is `docs.localDir` read?** Options: most personal first, like `identity` / first found,
   like every other key / most personal first, but a committed value wins if it is set.
   **DECIDED (2026-12-29, ADR at sign-off): most personal first, like `identity`.** · Decided by:
   Ceryce
2. **In a linked worktree, which folder?** Options: the main checkout's folder / the worktree's
   own. **DECIDED (2026-12-29, ADR at sign-off): the main checkout's folder.** · Decided by: Ceryce
3. **What value does the setup skill suggest?** Options: `.copilot/zethus` / `.zethus` / none, the
   person names it. **DECIDED (2026-12-29, ADR at sign-off): `.copilot/zethus`.** · Decided by:
   Ceryce
4. **Who adds the exclude line?** Options: the agent runs `docs-location.py --exclude` itself and
   says so / it asks first, with the question tool / the person adds it. **DECIDED (2026-12-29,
   ADR at sign-off): the agent adds it itself and says so.** · Decided by: Ceryce
5. **Is the folder a git repo of its own?** Options: yes, no remote, committed at each script write
   and each phase's end / a plain folder. **DECIDED (2026-12-29, ADR at sign-off): yes, its own git
   repo with no remote.** · Decided by: Ceryce
6. **One key for both, or one per kind?** Options: one `docs.localDir` for specs and ADRs /
   separate keys. **DECIDED (2026-12-29, ADR at sign-off): one key for both.** · Decided by: Ceryce
7. **Should the approval guard also refuse a push or PR that names a local doc?** Options: script
   and skills only / also in the hook. **DECIDED (2026-12-29, ADR at sign-off): script and skills
   only.** · Decided by: Ceryce
8. **What does a PR body say about a local spec?** Options: "kept locally" plus the inline summary
   / nothing about the spec / the whole spec pasted in. **DECIDED (2026-12-29, ADR at sign-off):
   that it is kept locally, plus the inline summary.** · Decided by: Ceryce
9. **A repo with committed specs switches to local: what do readers read?** Options: both the
   folder and the tracked `spec.dir` / only the folder. **DECIDED (2026-12-29, ADR at sign-off):
   readers read both; writers write only to the folder.** · Decided by: Ceryce
10. **Does a phase commit carry anything about its local spec?** Options: nothing / a one-line
    "spec kept locally" in the commit body. **DECIDED (2026-12-29, ADR at sign-off): nothing.**
    · Decided by: Ceryce

## Decisions

- **Local docs live in a git-excluded folder inside the repo, whose path is a setting in
  `zethus.config.json`.** Ceryce's ruling, 2026-12-29, paraphrased. The user-level folder per
  repo is the rejected alternative. Excluded through `.git/info/exclude`, never a committed
  `.gitignore`. This repo commits its own docs, so the ADR is written as a record beside this spec
  at sign-off, together with the ten rulings below.
- **Item 2 needs no new work.** Ceryce confirmed, 2026-12-29, that `pr-later` already covers it.

The rulings on the [open questions](#open-questions), all given by Ceryce on 2026-12-29 on a
Telegram picker. Each reason is the one the spec gave for the option she chose.

1. **`docs.localDir` is read most personal first, like `identity`.** Because the ask's case is a
   repo whose committed config the person doesn't control, and first-found would read that
   committed file alone (F4). The cost: a person can keep docs local on a team that wants them
   committed. The announcement makes that visible but doesn't stop it.
2. **A linked worktree uses the main checkout's folder.** Because Zethus puts each task in a
   short-lived worktree, removing it deletes its folder (F7), and the ADR record must outlive the
   task. The cost: from a linked worktree, that folder is outside the workspace. Phase 0 checks
   that the agent's tools reach it without a prompt at each step. If they don't, the worktree uses
   its own folder and Zethus warns before the task ends.
3. **The setup skill suggests `.copilot/zethus`.** Because `.copilot/` is already excluded for the
   per-repo config (F5), so one exclude line covers both, and it keeps Zethus's local files in one
   place.
4. **Zethus adds the exclude line itself and says so,** by running `docs-location.py --exclude`.
   Because it changes one local file no one else sees, deleting a line undoes it, and asking would
   build a wall of work the agent can do ([why](do-the-work-yourself.md)).
5. **The folder is its own git repo, with no remote,** committed at each script write and at each
   phase's end (Phase 3). Because the chosen folder is lost to the ordinary `git clean -fdx` (F7)
   and keeps no history, and a nested repo fixes both (F8) with the `git()` helper the scripts
   already use. The cost: one more commit step per phase, in a repo that is never pushed, so it
   needs no approval.
6. **One key, `docs.localDir`, covers specs and ADRs.** Because the ask names both and gives no
   case for splitting them. Separate keys can come later without a rewrite.
7. **Leak checks stay in the script and the skills; the approval guard gains none.** Because the
   hook is already the most delicate part of the plugin, and `--local-leaks` runs before every push
   and PR. A hook check is added only if a leak gets through.
8. **A PR body says the spec is kept locally, and carries an inline summary.** That summary is the
   problem, the phase, each decision the PR relies on, and any gate ruling. Because the reviewer
   needs the decisions and rulings, not the research tables, and the PR is the only shared record
   (F22).
9. **After a switch to local docs, readers read both the folder and the tracked `spec.dir`;
   writers write only to the folder.** Because a committed, signed-off spec's `push-red` waiver
   still applies, and losing it would block a push the person allowed (F12).
10. **A phase's commits carry nothing about its local spec.** Because the commit message already
    says what changed and why, and a pointer to a file nobody can open tells a reviewer nothing.

## Docs updated in this change

Phase 0 added the README's `docs-location.py` row. Phase 1 extended the `docs-pointer-check.py`
row and the config-chain prose. Phase 2 updated the README's config table and local-docs paragraph,
the example config, the agent's config list (both copies), the working agreement, `zethus-conduct`
(*Local docs*), the docs rules, `zethus-pr-description`, `templates/pr.md`, `implement-phase`,
`pre-push-gates`, `spec-to-stories`, `templates/story.md`, `zethus-setup-repo`, `write-spec-full`,
`write-spec-minimum` and `write-adr`, and the docstrings of every script it changed.

## Self-check

The core of this is not "be careful not to link local docs". One resolver decides where docs are
for every reader and writer. A write that git would commit is refused. A blocking check fails any
committed line, commit message or PR body that names a local doc. The PR body is where the team's
copy of a decision lives, and `--local-leaks` checks it before it is sent.
