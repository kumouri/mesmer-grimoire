---
name: zethus-branch-base
description: "Set one branch's parent (branchModel.bases) and how it is brought up to date (branchModel.updates, merge or rebase) in the Zethus config. Takes an exact branch name or a glob, shows what resolves for the branch before and after with base-freshness.py --base-for, warns when the new entry ties with or hides another glob, and recommends merge unless the branch is unshared or the repo-wide setting says otherwise. Use when asked to set, change or remove a branch's base, its parent, or whether it merges or rebases."
---

# Set a branch's parent and update type

> `<kit root>` is the folder holding Zethus's `scripts/` and `templates/`: the path announced at session start, else two folders above this skill's folder.

Two settings decide how a branch is kept current, and both are keyed by a branch name or a glob
([per-branch bases](../../docs/per-branch-bases.md)):

- `branchModel.bases`: the branch's **parent**, the branch it is measured against and its PR
  targets. A parent has a parent of its own, up to `branchModel.base`, so `search/ranking →
  epic/search → develop`.
- `branchModel.updates`: **how** a stale branch is brought up to date, `"merge"` or `"rebase"`. A
  branch no entry matches uses `branchModel.update`, the repo-wide setting, and with neither it
  merges ([why merge is the default](../../docs/base-freshness-cadence.md#amendment-2026-12-24-merge-or-rebase-per-branch-and-merge-by-default)).

Both resolve the same way: an exact name beats any glob, the glob with the most literal characters
beats the rest, and two equally specific entries that disagree are an error for the branch they
match. [`set-branch-base.py`](../../scripts/set-branch-base.py) makes the edit, so the JSON stays
valid, every other byte stays, and a clash is found before it is written. For the whole config of a
new repo, use [zethus-setup-repo](../zethus-setup-repo/SKILL.md).

It edits the config and stops. It doesn't commit or push; a committed config is a tracked change
that lands like any other.

## Procedure

### 1. Know what is being set

Get three things, asking only for what the request leaves out:

- **The branch:** an exact name (`epic/search`) or a glob (`search/*`). A glob is for a family of
  branches; say so if the person named one branch and a glob would also catch others.
- **Its parent**, if it changes. One branch, never a glob. A branch cut from the integration branch
  needs no entry at all: with none, its parent is `branchModel.base`.
- **Its update type**, if it changes.

Pick an **example branch** to show results for: the real branch if the name is exact; for a glob, a
real remote branch it matches (`git branch -r`), else a concrete name built from it (`search/x`),
and say which.

### 2. Show what resolves now

```bash
python <kit root>/scripts/base-freshness.py --base-for <example branch>
```

It prints the parent the branch gets and why, the chain, and the `update` line (the setting that
applied). Show it as it is. It never gates, so a stale branch or a failed fetch doesn't stop it.

### 3. Decide the update type

**Recommend `merge`.** It is the default for every branch: merging the base in rewrites nothing,
needs no force push, and leaves every branch built on this one valid, a teammate's included, where
a rebase makes each of them rebase in turn. Offer `rebase` as the other option, and recommend it
instead only when one of these holds, and say which in the option's description:

- **The branch is unshared.** No remote branch other than its own copy holds its tip
  (`git branch -r --contains <tip>`), no `branchModel.bases` entry names it as a parent, and no
  one else pushes to it. A glob is never unshared: it covers branches that don't exist yet.
- **The repo-wide setting says so.** `branchModel.update` is `"rebase"` here, or the repo forbids
  merge commits on branches. The recommendation follows the repo, and says it does.

A rebase asks before it rewrites a published branch, and again before each force push, so say that
beside the option.

### 4. Ask, with the question tool

Ask the way [the kit always asks](../../docs/ask-with-the-question-tool.md): the harness's question
tool, **one call** for the open points together (the parent and the update type are two questions
in one call), the recommendation first and marked **(Recommended)**, a description of what each
choice means and costs, no option preselected. Prose only for a truly open point, such as a parent
no existing branch suggests. With no question tool, ask a short numbered list. A dismissed picker,
or no answer, means make no change.

Offer as the parent options the branches that exist and fit (`git branch -r`, and the long-lived
ones already in `branchModel.bases`); the integration branch is the usual recommendation, and a
parent that doesn't exist yet is a free-text answer, with the warning in step 5.

### 5. Preview the edit

```bash
python <kit root>/scripts/set-branch-base.py --branch "<name or glob>" --base <parent> --update <merge|rebase> --dry-run
```

Pass only the options being set; `--unset base`, `--unset update` or `--unset both` removes an
entry. It names the file it would edit (the first config the scripts read, and whether git tracks
it), shows the example branch before and after, and the diff. Read its warnings aloud, each one,
before going on:

| Output | Meaning | What you do |
|---|---|---|
| `tie: …` and exit 2 | Two entries are equally specific for some branch and disagree, so the resolver would fail for it. Nothing is written | Add an exact entry for the branch, or make one glob more specific, then run it again. Offer the choices with the question tool |
| `shadows <entry>` | The new entry now decides branches another entry used to | Say which branches, and ask whether that is intended |
| `shadowed by <entry>` | A more specific entry still beats the new one for some branches it matches, so the new entry doesn't apply to them | Say which, and ask whether to change that entry instead |
| `<remote>/<parent> does not exist` | The parent isn't in this clone | Fetch, or create the parent first; until it exists `base-freshness` errors for branches this entry matches |
| a cycle, a glob as a base, the branch as its own base, the default base as a key | Refused, exit 2 | Fix the input; the message says which |

The probes are example names built from the patterns, so a clean preview is a strong hint, not a
proof for every branch name; the check in step 7 is the answer for a real one.

### 6. Write it

Once the person has settled any warning, run the same command without `--dry-run`. With no config
at all it refuses unless `--create` is passed; a repo with no config wants
[zethus-setup-repo](../zethus-setup-repo/SKILL.md) first, and `--create` is for when the person
asks for just this one entry. The script changes only the entry in
`branchModel.bases` or `branchModel.updates` (inserting the key beside `base` or `update` if it was
missing) and writes nothing if the result wouldn't be valid.

### 7. Show what resolves now, again

```bash
python <kit root>/scripts/base-freshness.py --base-for <example branch>
```

Show it beside step 2's output: the parent, the chain and the `update` line, before and after. If
the `update` line or the base isn't what the person asked for, the edit isn't done: find out why (a
more specific entry, an exact name, a different config file shadowing this one) and fix it.

### 8. Report

Say which file changed and whether git tracks it (a tracked file is a change to take through the
normal procedure), what the entry is, what resolved before and after, every warning raised and
what the person decided about it, and what wasn't checked (branches the example didn't cover).
