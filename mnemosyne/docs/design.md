# Mnemosyne — design

## Problem

An agent (or a team) is good at not wasting effort on what the current materials already answer.
It is **bad at not repeating itself across runs**. Every run starts cold: a gap hit last week (an
unspecified idempotency contract, a state transition nobody pinned, a soft-delete that looked like
a hard delete) is re-discovered the hard way, and a decision already settled (the house
persistence pattern, the audit-on-PII rule) is re-debated. The agent has no memory of its own
mistakes or the team's accumulated rulings.

## Goal

Give the agent a **reflexion memory**: durable *lessons* it **recalls** at the start of a task and
**applies**, plus a **reflect-and-capture** step that turns feedback (a review catch, a broken
assumption, an implementation landmine) into a lesson so the same miss never happens twice. It
must distribute to everyone using it, **announce itself** (no silent memory), and stay small and
portable — stdlib only, git for storage and distribution.

## The Reflexion loop

This implements [Reflexion (Shinn et al., 2023)](https://arxiv.org/abs/2303.11366): an agent that
improves not by retraining but by **verbally reflecting on feedback and storing those reflections
in an episodic buffer it consults on the next attempt**.

| Reflexion component | Here |
|---|---|
| **Actor** (produces a trajectory) | a stage's run → its artifact |
| **Evaluator** (scores it) | downstream reality: a reviewer, a test, the next stage |
| **Self-reflection** (verbal lesson from feedback) | `mnemosyne reflect` — "what should we have done?" |
| **Episodic memory buffer** | the git store (`memory/lessons.jsonl`) |
| **Recall on next trial** | `mnemosyne recall --stage` at the start of each stage |

Modern agent-memory practice frames the same store along three axes — **episodic** (a reflection
tied to a specific past event), **semantic** (a consolidated standing fact/decision), and
**procedural** (a rule that changes how the work is run). A lesson carries both a topical
`category` (mistake / decision / convention / security / architecture / process) and a
`memory_type` along that axis.

A lesson also carries a lifecycle **stage** — orthogonal to both — so the loop learns across a
whole `intake → plan → implement → review` trail rather than only at the front. `recall --stage
plan` boosts planning lessons; a lesson captured downstream defaults to recalling in *its* stage
**and** the front stage, so the build feeds the next round of work. `source.stage` records where a
lesson was learned; `trigger.stages` controls where it fires (empty = everywhere).

## Domain-agnostic by construction: config-driven axes

Nothing about a specific pipeline is hardcoded. A `mnemosyne.config.json` defines:

- the **lifecycle stages** and which one is the "front" stage lessons feed back into;
- the **recall axes** — the dimensions a lesson's `trigger` is scored on — each with a `weight`
  and a `match` strategy: `set` (case-insensitive overlap, e.g. tags, components), `glob`
  (bidirectional fnmatch, e.g. service names), or `glob_scalar` (a scalar context value vs a list
  of patterns, e.g. an HTTP endpoint vs `POST *`);
- a **controlled vocabulary**, used to auto-extract `from: vocab` axis values from a free-text
  brief or prompt (widened at recall time by the store's own tags — see
  [Recall algorithm](#recall-algorithm)), and **stopwords**, the ALLCAPS acronyms an `allcaps`
  extractor ignores and which are also dropped from free-text scoring;
- the **enums** (categories, memory types, confidence multipliers) and **thresholds** (dedup,
  prune age, active cap).

The engine's scorer loops over `config.axes`; adding a `components` axis to the config gives you
`--components` on the CLI and a scored `trigger.components` with no code change. Two example
configs ship: a minimal `default` (tags + stages + free-text) and `software-eng` (tags,
components, work-types, source-systems, services, endpoint-patterns).

## The core decision: git, not a new service

The store and the distribution channel are the **same git repo**, chosen over standing up a
dedicated service.

| | **Git (chosen)** | Dedicated service |
|---|---|---|
| New infra | none | a service, its store, its on-call |
| Distribution | native (`git pull`) | every client calls an endpoint |
| Review / audit of new lessons | native (PR + `CODEOWNERS`) | build a review path |
| Recall quality | lexical + metadata (great for procedural/semantic rules) | can add vector recall |
| Operational cost | ~zero | real |

Two findings make git-first principled rather than a workaround. Hybrid retrieval — embedding
similarity *plus* metadata filters — is what real agents need, and structured key lookup already
works well for procedural rules and profiles; our lessons are exactly procedural/semantic rules
with strong metadata, so lexical+metadata recall fits the data. And file-based memory is
competitive in practice (Letta's filesystem memory scored 74% on LoCoMo, beating several
specialized memory libraries). Files in git are the right default, with a clean upgrade path
(the MCP server, or a vector index) if recall ever outgrows them.

## Architecture

**Two tiers, then N.** A captured lesson lands in the **local** tier (`memory/local.jsonl`,
gitignored) instantly — zero friction. It shapes only *your* work until you **promote** it:
`mnemosyne promote` proposes it for the **shared** tier (`memory/lessons.jsonl`, committed) through
a review PR. A reviewer approves before it becomes team-wide, so one bad lesson can't silently
poison everyone — the cost of a wrong shared lesson is high (it steers every future run), so it
gets a human gate. Agent proposes, human disposes.

**Merging the review PR is the approval.** There is no separate approve step. The lesson on the
review branch already carries `review.state: approved`; it takes effect when the PR merges into the
default branch. Until then the local original is **kept**, marked `proposed` with
`source.exported_to`, so it keeps steering your work and keeps its id. The next `sync` sees the
merged copy on the default branch and in the working tree, and retires the local original (status
`retired`, reason recorded, record kept).

Staging lives in the engine (`core.stage_review_pr`), not in any one surface, so the CLI, the MCP
`promote` tool and `mn.promote()` behave identically. It never touches a working tree: it builds
the review branch with git plumbing from the default branch (`origin/HEAD`, else `HEAD`) plus
exactly the promoted lesson, with `LESSONS.md` rendered to match. So nothing else that happens to
be uncommitted rides along, you stay on your branch, and a store's cached clone stays on its
default branch, where `sync` can see the merge. It returns the step left to run by hand (push, open
the PR); with `push` set it pushes too. Without `origin`, the branch is still committed locally and every surface reports that a remote
is needed before a PR can exist; no push is attempted or suggested.
Nothing in the engine opens or merges the PR. A memory repo
outside git has no review to wait for, so there `promote` moves the lesson straight into the shared
tier as `proposed`.

**Ids are never reused.** A new id is allocated above every id in the local tier, the working
tree's shared tier and the shared tier as committed on `HEAD`, the remote default branches and
every local or remote `reflexion/*` review branch. If a promoted lesson's id turns out to be taken
on a committed branch anyway (a teammate's lesson you hadn't fetched), the shared copy gets a fresh
id and records `source.exported_from`. When ids do collide, the reviewed shared record wins in
every view, and `validate` reports the collision rather than letting the local lesson vanish.

**Nothing leaves the local tier unscrubbed.** `promote`, `export` and `capture --shared` pass every
outgoing lesson through `core.scrub_lesson`. The author is `$MNEMOSYNE_AUTHOR`, else the memory repo’s git `user.name`, then
`GIT_AUTHOR_NAME`, else `unknown`,
never the OS login. Absolute anchor paths become repo-relative or are dropped, and home-directory,
drive, UNC and WSL paths in free text become `<path>`. A clean scrub is not clearance to publish;
the review PR stays the gate.

**Broader tiers (federation).** Beyond its own local+shared tiers, a repo can federate with
additional **stores** — separate mnemosyne memory repos declared in `config.stores`, each a broader
shared tier (e.g. `team`, `enterprise`). A store is addressed by a git **url** (mnemosyne clones it
into a cache — `$MNEMOSYNE_CACHE`, else `~/.mnemosyne/stores` — and `sync` pulls it), or a **path**
to an existing repo. Each store carries a distinct id **prefix** (e.g. `T`/`E`), which is what lets
federated lessons share one id space without ever colliding. `recall` reads the union of primary +
every store **already on disk**. It never touches the network: it never clones or pulls, and a store
that isn't fetched yet, or can't be read, is skipped with a note, never a failure. `sync` is the
network path: it clones missing stores and pulls the rest. (`export`, being a write, may also clone
the one store it writes to.) `promote --to <tier>` (or `export`) commits chosen local lessons *up*
to a store, scrubbed, under new store-prefixed ids on one review branch in *that* store's repo.
The local originals are kept and marked until the store's PR merges; the next `sync` then retires
them, leaving the store copies authoritative. A store that isn't a git repo has no PR to merge, so
`export` writes into it as `proposed` and `sync` retires an original only once its copy reads
`approved`. Usage tracking always writes to the primary gitignored sidecar; stores are read-only for
usage. A store may declare `scope: "external"` when people beyond the project read it; a promotion
to one drops the spec id, repo, anchors and reflection text, and keeps only the context hashes.

**Source of truth = the JSONL.** `memory/lessons.jsonl` is authoritative; `memory/LESSONS.md` is a
**generated** human view, regenerated on every write and committed so PR diffs are readable.
Lessons are authored **only through the engine** — never hand-edited — which keeps ids, stamps,
dedup, supersession, and the rendered view consistent. `mnemosyne validate` enforces the schema
and spine consistency.

**Crash-safe writes.** Every rewrite of a store file (`lessons.jsonl`, `local.jsonl`, the usage
sidecar, `LESSONS.md`) goes through `core.atomic_write_text`: write a temp file in the same
directory, `fsync` it, then `os.replace` it over the original (and, on POSIX, `fsync` the directory
so the rename itself survives a power cut). `os.replace` is atomic within one filesystem, so a
process killed mid-save leaves either the old file or the new one, never a truncated store. On
Windows a concurrent reader briefly holding the file open blocks the swap, so the replace retries a
few times.

**Serialised writers.** Atomicity alone does not stop a lost update: two processes that each read
the store, add a lesson and swap the file in would leave only the second one's lesson. So every
read-modify-write of a repo's store files (capture/reflect, promote, export, prune `--apply`,
sync's retire-on-merge, the usage bump, rendering `LESSONS.md` and validate's render-and-restore)
runs under `core.store_lock(repo)`, which holds the read, the change and the atomic write as one
step. It is an OS lock on `memory/.store.lock` (`fcntl.flock` on POSIX, `msvcrt.locking` on
Windows; stdlib only), not "the lockfile exists", so the kernel releases it when its holder exits
or crashes: a dead holder never wedges the store and there is no stale-lock cleanup to race over.
The lockfile is never deleted and is gitignored; it records the last holder's pid for diagnostics.
The lock is re-entrant within a process, and `export` (which writes the primary repo and a store
repo) takes both locks in sorted path order so two exports can't deadlock each other. A writer
waits at most `MNEMOSYNE_LOCK_TIMEOUT` seconds (default 10), then fails with `LockTimeout` (CLI
exit 4) naming the lock and its last holder. The usage bump is best-effort, so a recall that can't
get the lock skips the bump rather than failing. Reads take no lock: the atomic swap means a reader
always sees one whole version of each file.

**Thin by design.** The agent never reads the store. It runs one command and relays the one-line
result. All scanning, ranking, writing, git work, and validation live in the engine, keeping the
per-run token cost near zero.

## Recall algorithm

`recall` takes context — extracted from a brief (`--from-brief`) or given explicitly per axis —
and scores every active lesson by weighted overlap against its `trigger`: each axis contributes
`weight × matches`, a `--stage` match adds `stage_weight`, and free-text query keywords found in
the title/lesson/tags add a small capped bump. The sum is scaled by **confidence** (high 1.0 /
medium 0.85 / low 0.6). Top-N above a minimum score are returned, each with its **matched
reasons** shown, and the output capped to a character **budget** so the paste stays small.
Deliberately transparent and debuggable — no opaque similarity score. How much of a long prompt
becomes the query, and how the free-text bump counts, are themselves configurable — see
[How much of a long prompt is scored against](#how-much-of-a-long-prompt-is-scored-against).

### Three rules that keep a lexical scorer selective

A weighted-overlap scorer is cheap and legible, and it has three failure modes that are only
visible once a real store meets real prompts. Each is handled here rather than left to config,
because no config value could reach them.

**Only topical words earn the free-text bump.** The query bump tokenizes through
`core.content_tokens`, which drops English function words (`core.FREE_TEXT_STOPWORDS`) and the
config's own acronym `stopwords`. Without that filter the bump counted any token overlap, so a
lesson earned the full cap for sharing *"and the to it"* with a prompt — which nearly every
lesson does. Measured against a real 16-lesson store over a week of prompts, **every** injection
came from that bump and **none** from any axis: the scorer was ranking on grammar.

**Nothing is injected without a reason, and an empty digest is a valid answer.** A lesson
matching no axis, no stage and no topical keyword scores zero and is not returned. There is no
"always worth a glance" floor for an untriggered lesson: a flat floor applied to every prompt
equally, which is another way of saying it carried no information, and it put unrelated lessons
in front of every turn. `render_digest` already renders the empty case as *"no reflexion lessons
matched this context"*, which is a better answer than six wrong lessons.

**Ties break on the strength of the match, never on an id.** Ranking is
`(-score, -axis_score, -keywords, recency, -confidence, id)` — the total, then how much of it came
from deliberate axis/stage signal, then how much topical overlap, then the most recently updated
lesson, then confidence, with the id only as a determinism backstop. Sorting a tie by ascending id
alone had a structural consequence: `reflect` allocates the *next* id, so **the newest lesson
sorted last in any tied block** and a lesson captured today was the least likely to be recalled.
A capture pipeline feeding a recall engine that cannot see its newest entries is writing to
nowhere.

### How much of a long prompt is scored against

The prompt-submit hook recalls against the user's whole message, and `build_recall_context` feeds
that one string both to the free-text bump and to `extract_context`. A brief of a couple of
thousand characters saturates both: it shares four content words with nearly every lesson, so
every lesson pegs the keyword cap, and it names enough controlled vocabulary to fire the tags
axis for lessons it has nothing to do with. The 0.6.0 fixes above halved the digest on short
prompts and left long ones untouched at 6.00 injected pairs per prompt.

Two mechanisms exist to address that, and **both default to off**, because they were measured and
neither helped:

- `recall.query_scope` (`full` / `edges` / `ask`) narrows the text recall scores against — the
  query *and* the axis extraction — once a prompt exceeds `recall.query_chars` (600). Below the
  budget every mode is the identity, so a short prompt cannot score differently. See
  `narrow_query` in `src/mnemosyne/core.py`.
- `recall.keyword_mode` (`capped` / `coverage`) chooses how topical overlap becomes points.
  `capped` counts matching content words up to 4; `coverage` scores the IDF-weighted share of the
  lesson that the query covers, scaled to the same range, which cannot saturate with query
  length.

**The measured outcome, and why the defaults are what they are:** narrowing plus coverage cuts
the long-prompt digest ninefold, and buys no precision at all — every arm scored between 5.2 %
and 8.0 %, none separable from the control — so it trades relevant lessons away in the same
proportion as irrelevant ones. The full numbers, the registration they were scored against, and
what the data points at instead are in
[`long-prompt-recall-result.md`](long-prompt-recall-result.md). Two of its findings correct
claims made from the smaller 0.6.0 sample: the axis channel is nearly twice as precise as the
keyword channel (not useless), and long prompts are the *best* precision band, not the worst.

### The prompt side of a `from: vocab` axis

A `from: vocab` axis (typically `tags` — what the reflexion-memory skill tells authors is the
primary recall signal) extracts the *prompt* side by matching it against a controlled
vocabulary. Matched against `config.vocab` alone, a tag outside that list could never fire however
well it was chosen, so a store whose domain differs from its config's vocabulary has its strongest
axis permanently dark — while the bundled example corpus, written *to* the vocabulary,
demonstrates perfectly. Measured on a real store: 1 of its 59 tags appeared in `config.vocab`,
against 14 of 16 for the demo corpus.

A second, quieter defect sat under this one: vocabulary entries were matched as bare
**substrings**, so a short entry fired inside unrelated words — `esp` on *"especially"*, `rea` on
*"area"*, `git` on *"legitimate"*, `nav` on *"navigate"*. A vocabulary of long compound nouns hides
that; a real store's tags expose it at once, and harvesting tags without fixing it would have
traded one noise source for another. `core.vocab_hit` matches on word boundaries, and still accepts
a hyphenated entry's spaced form (`hyper-v` from *"hyper v"*).

`core.store_vocab` therefore widens the vocabulary with **every tag the store's own active lessons
actually use**. Given a repo, `build_recall_context` uses it, so a well-tagged lesson is reachable
from a bare prompt and not only from an explicit `--tags`. This is self-maintaining: a new lesson's
tags join the vocabulary when it is written, with no config edit. Extending `config.vocab` by hand
achieves the same thing for terms known up front, and the two compose — the harvest is a superset.
Passing no repo leaves extraction on `config.vocab` exactly as before, so a caller supplying axes
explicitly is unaffected.

## Hygiene — keeping signal above noise

A reflexion store's failure mode is the opposite of forgetting: it **accretes**. Five mechanisms
keep signal above noise.

1. **Don't bank missing-deliverable / transient failures.** Reflecting on "the build produced no
   output" or "a re-run fixed it" is a *process retry*, not a lesson. A guard refuses these
   (exit 3 / `LowValueError`) unless forced; a genuine domain failure (a trigger that didn't fire)
   is not matched and saves normally.
2. **Dedup by reinforcement.** On capture, the engine finds the best same-category near-duplicate
   (title+lesson Jaccard blended with tag Jaccard, plus a gated shorter-text containment score) and, at/above the threshold, **reinforces** it
   — bumping a counter (and eventually confidence) instead of adding a record.
   The containment path requires the same category, at least two shared tags, three shared
   non-tag key terms, reciprocal title support (two terms each), and 35% shorter-text coverage. Its score is 55% square-root text
   containment + 25% tag containment + 20% text Jaccard; the larger of this and the original
   score is used. It handles elaborated restatements without embeddings, a network call or a
   changed threshold. This remains lexical: shared words do not prove equivalent advice.
   Recall adds a one-line `possible duplicate?` hint for the nearest same-category active pair
   involving a recalled lesson between 75% of the reinforce threshold and that threshold.
   The hint never writes or blocks; normal recall usage tracking is unchanged.
3. **Track real usage without churning the store.** `recall` writes usage to a **gitignored
   sidecar** (`memory/usage.local.json`); prune/stats merge it with the authored baseline. Reads
   never produce noisy diffs that would fight the PR gate.
4. **Collapse at recall.** Even with dedup, seeds and edits can leave near-identical twins; recall
   drops the lower-scored one so a digest never spends its budget twice.
5. **Prune and cap.** `prune` retires — never deletes — aged, never-recalled, low/medium-confidence
   lessons and enforces an active cap (retiring lowest-value lessons over it; high-confidence and
   ever-recalled lessons are protected). Dry-run by default; `--apply` writes `status=retired` + a
   reason, keeping the record for audit.

## Transparency contract

Every command prints a quotable line the surfaces relay verbatim:

- **recall** → `RECALL: N reflexion lesson(s) applied … (L-…, L-…). Source: …` — the user sees what
  prior knowledge is steering the work and can veto any of it.
- **capture / reflect** → `SAVED: L-00NN captured to LOCAL reflexion memory — "…"` + the promote hint.
- **promote** → `PROMOTED: L-00NN committed alone on review branch reflexion/L-00NN …`.

Memory is never applied behind the user's back, and never shared unreviewed.

## Capture candidates (shadow mode)

Deciding what is worth a lesson is split by what can be done deterministically
([lessons-capture spec](../../docs/lessons-capture-spec.md) §4.2). Hooks detect cheap, explainable
**signals** and append **candidates** to a spool; the agent judges them later, at a checkpoint. No
hook parses a transcript or calls a model.

The spool lives in `memory/.capture/`, a directory whose own `.gitignore` is `*`, so it can't be
committed even from a memory repo scaffolded before it existed. Writes are single appends with no
store lock, so a hook never waits on a save. Concurrent hooks lose no line: Windows appends through
a handle where the kernel picks the offset, and POSIX adds a short lock on a sidecar file for
filesystems where `O_APPEND` isn't atomic. If that lock stays busy the line is written anyway and
marked, so `mnemosyne doctor` can count it. A candidate carries pointers rather than text, and a
credential shape anywhere in it drops it whole. Every hook run appends one decision line, which is
what `mnemosyne doctor` reads. The detection lives in `mnemosyne.candidates`, and the plugin's
`mnemosyne_hook.py` only feeds it the event.

The `stop` and `session-start` hooks have to count pending and untriaged candidates, which means
folding the spool, and that grows with it: a whole read took about 0.3 s at 13,000 lines. They
read it through an index beside the spool (`index.bin`) holding the slim rows folded so far and the
byte offset they end at, so a run parses only what was appended since. It is a cache and never the
source of truth: if it is missing, damaged or no longer matches the spool, the hook reads the
spool whole and writes a new one, and any error in the indexed read falls back the same way, so
the hook stays fail-open. It takes no lock. The spec's §4.7 ("Spool read cost") has the rules and
the measured result.

A host that reads two hook files runs the bridge twice for one event, and the installer can't
prevent that: it can't know which repos commit their own copy. So the engine claims each event
with an exclusive marker in `memory/.capture/fired/`, keyed on the session and the event's
normalized content, and the second run logs `duplicate` and stops. A marker expires after a few
seconds, so a real repeat counts again. The claim fails open, because a double-fire costs a noisy
line and a lost event costs a signal. The module docstring has the details.

The detectors are tightened shapes, not bare keywords (`mnemosyne.detect`): an S4 or S5 needs an
imperative clause, and neither fires inside a brief; an S6 skips watchdog kills, navigation,
heredoc and quoting retries and an unchanged re-run. Each candidate carries the detector
generation that wrote it, so an older one never counts towards a signal's measured precision.

S4 and S5 instruction candidates have a separate guard: an exact normalized full instruction line
already in the repo's own standing files is skipped, and other lines are claimed once per repo
path and host-provided session id. Missing session ids fail open. Hash-only markers persist under
the spool's instructions folder; no candidate history is scanned or deleted. The decision is
`duplicate-instruction`, so candidate suppression does not trigger the bridge's event-duplicate
early return or change repeated-question recall.

By default it runs in **shadow mode**: candidates and decisions are recorded, but nothing becomes a
lesson and nothing is asked. `candidate label` and `candidate stats` turn that into each signal's
count and precision. In **active** mode (opt-in) a triage checkpoint auto-stores the two script
signals and asks about the rest in one batched set, but only for signals that have earned it: a
signal that guesses at words or retries (S4, S5, S6, S12) asks once its own labelled candidates are
at least half worth a lesson, and until then it stays in shadow. That is the design's answer to the
shadow data: noise is not asked about, and each signal's status is visible in `mnemosyne doctor`.

**Standards (Phase 3).** A lesson that recurs across different work is a standard candidate
([spec §4.4](../../docs/lessons-capture-spec.md#44-recurrence-the-same-answer-in-different-situations)).
Every capture and reinforce appends a context fingerprint to the lesson: a salted hash of the repo's
identity plus the spec or ticket id (else the branch), never the names themselves, so a shared tier
can count distinct contexts without learning them. A decision lesson also carries its question class
and chosen option, and a repeat of that pair reinforces it whatever the wording. Three occurrences
across two contexts inside 180 days raise one `S7` candidate per lesson, which triage asks as
"promote to standard?", with one option per tier the federation reaches. Promotion is the ordinary
review-PR promote or export with the copy shaped as a standard; a config default is a proposal,
printed and never written. It is active-mode only, and the code is `mnemosyne.standards`.

## Governance

Lessons are **superseded, never silently deleted** (`--supersede` marks the old one and links the
replacement), so the history of what was learned — and later corrected — stays auditable. When the
memory lives in its own git repo, use `docs/lesson-review-checklist.md` as the pull-request
template and `CODEOWNERS` to route shared-store changes to the right reviewers.

## Packaging

One engine, three delivery layers (see the [README](../README.md)):

- **CLI / library** — `mnemosyne …` or `import mnemosyne`; the stdlib foundation.
- **Claude Code plugin** — a skill + hooks (recall on prompt, sync on session start, lessons capture
  in shadow mode) + `/recall`, `/reflect`, `/promote` commands.
- **MCP server** — the same operations as MCP tools for any MCP client.

## References

- Shinn et al., *Reflexion: Language Agents with Verbal Reinforcement Learning*, NeurIPS 2023 — <https://arxiv.org/abs/2303.11366>
- *Types of AI Agent Memory (episodic/semantic/procedural)* — <https://atlan.com/know/types-of-ai-agent-memory/>
- *What Is AI Agent Memory?* (hybrid retrieval) — <https://www.ibm.com/think/topics/ai-agent-memory>
- *7 Steps to Mastering Memory in Agentic AI* (Letta filesystem / LoCoMo) — <https://machinelearningmastery.com/7-steps-to-mastering-memory-in-agentic-ai-systems/>
