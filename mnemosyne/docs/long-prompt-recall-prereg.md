# Pre-registration — narrowing recall's query on long prompts

<!-- doc-pointers: point-in-time -->

**Registered 2026-12-01, before any arm was scored.** The arms, the corpus, the metrics and the
win condition below are frozen as of this commit. Any later change is an amendment, recorded in
§8 with its reason, and committed *before* the number it affects. The result is written to
[`long-prompt-recall-result.md`](long-prompt-recall-result.md), which quotes this file's commit.

## 1. The defect being measured

Mnemosyne 0.6.0 fixed *what* recall ranks on: the free-text bump no longer pays for sharing
function words, a lesson with no signal at all is no longer injected, and a mass tie no longer
breaks on ascending lesson id. On a 120-pair replay that halved the digest on short prompts
(5.74 to 2.96 injected pairs per prompt).

**It changed nothing on long prompts: 6.00 pairs per prompt before and after.** The cause is not
the scorer but its input. The prompt-submit hook calls `recall()` with the *entire* prompt as the
query, and `build_recall_context` uses that one string twice:

- as the free-text query, whose content tokens earn the bump
  `query_weight * min(overlap, 4)`; and
- as the text `extract_context` scans for axis values (tags, components, services, and so on).

Both saturate as the prompt grows. A 2,000-character brief contains enough content words that
*every* lesson reaches the cap of 4, so the bump stops discriminating exactly the way function
words used to; and it names enough vocabulary terms that the tags axis fires for many unrelated
lessons. In the 0.6.0 replay, 135 of 167 axis hits came from the 45 longest prompts, and pairs
carrying a tag reason were judged relevant 0 times in 19.

**The hypothesis: a long brief is not a query.** Narrowing the text recall scores against — and
making the overlap measure insensitive to its length — should cut the long-prompt digest without
costing relevant recall on short prompts.

## 2. Arms

Every arm is the same engine at this commit plus a config. No arm calls a model, and every
mechanism is deterministic and single-pass over the prompt.

| Arm | Narrowing (query scope) | Keyword bump | Minimum score |
| --- | --- | --- | --- |
| **A0** control, 0.6.0 as shipped | full | capped count | 0.5 |
| **A1** edges | edges | capped count | 0.5 |
| **A2** ask | ask | capped count | 0.5 |
| **A3** normalized only | full | coverage | 0.5 |
| **A4** floor only | full | capped count | 1.5 |
| **A5** ask + normalized | ask | coverage | 0.5 |
| **A6** ask + normalized + floor | ask | coverage | tuned on A5 |

**Query scope** selects the text used for *both* the query and axis extraction. Narrowing only
the query would leave the tags axis saturating, which §1 shows is the larger of the two effects.
Every mode is a no-op when the prompt is already within the character budget (default 600), so by
construction **no arm can change behaviour on a short prompt** through narrowing alone.

- **full** — the whole prompt. Today's behaviour.
- **edges** — the first and last half-budget of characters, snapped outward to line boundaries.
  The cheapest possible hypothesis about where an ask sits: at one end or the other.
- **ask** — segment the prompt on blank lines, drop evidence-shaped segments (fenced code, table
  rows, block quotes, bare paths or URLs), score the rest for ask-ness (imperative opening,
  second-person directive, a question mark, proximity to either end, a heading naming a request),
  and keep the highest-scoring segments until the budget fills. Falls back to **edges** when no
  segment scores above zero.

**Keyword bump.** *Capped count* is today's `min(overlap, 4)`. *Coverage* replaces it with the
share of the lesson's own informative content that the query covers: tokens are weighted by
inverse document frequency across the active store, and the overlap's weight is divided by the
lesson's total weight, then scaled by the same maximum of 4. It is bounded in `[0, 4]`
independently of how long the query is, so the minimum score and the axis weights keep their
current meaning, and a mass tie at the cap becomes impossible.

## 3. Corpus

The same instrument as the 0.6.0 replay, widened. Ceryce's prompts from the trailing seven days
ending 2026-12-01T06Z — **1,298 prompts**, of which 538 are short (under 500 characters), 328 mid
(500 to 1,499) and **432 long (1,500 and over)**. The 0.6.0 replay had 176 prompts and 45 long
ones, which is why it could not resolve a precision difference; the long stratum is 9.6 times
larger here.

The store is the live 16-lesson corpus and the live config, both **copied** to a temp directory
per arm and read with usage bumping off. No lesson is added, edited, promoted or retired, and no
live file is written. Prompt text is never committed: it exists only in the scratch harness's
output and in the blind judging batches.

## 4. Metrics

Reported for every arm, split **short / mid / long** and pooled.

1. **Load — pairs per prompt.** Injected (prompt, lesson) pairs divided by prompts. Exact:
   computed over all 1,298 prompts with no sampling and no judging. **This is the primary
   endpoint.**
2. **Precision at injected.** Share of injected pairs a blind judge calls relevant, with a Wilson
   95 % interval. Secondary, and sampled (§5).
3. **Yield and noise per prompt.** Pairs per prompt times precision, and times one minus
   precision — the estimated relevant and irrelevant lessons a prompt receives. **Yield is the
   guardrail:** an arm that cuts load by injecting nothing would win endpoint 1 and lose here.
4. **Unexplained injections.** Pairs whose only reason is the free-text bump. 0.6.0 took this to
   zero; no arm may reintroduce it.
5. **Any-hit rate.** Share of prompts receiving at least one judged-relevant lesson (a lower
   bound, since only sampled pairs are judged).

## 5. Judging

Relevance of a (prompt, lesson) pair does not depend on which arm injected it, so pairs are
judged **once across the union of all arms** and each arm's precision is computed over its own
injected pairs within the labelled set. This both removes judge drift between arms — the 0.6.0
replay's largest nuisance — and roughly halves the labels needed, because the arms overlap
heavily.

- Pool: the union of injected pairs over all seven arms, keyed by (prompt, lesson).
- Sample: **900 pairs**, stratified 450 long and 450 short-plus-mid, drawn with seed `20261201`
  so the draw is reproducible from this registration. Where an arm's share of the sample falls
  below 250 pairs, that arm's precision is reported with its interval and **no** significance
  claim.
- Batches of 60, shuffled, presented to arm-blind judges. A judge sees the pair id, the prompt
  (truncated to 2,000 characters) and one lesson — never the arm, the score, the match reasons or
  the other lessons for that prompt.
- Rubric: the frozen one from the 0.6.0 replay, verbatim, so the numbers are comparable.
- Significance: Fisher exact, two-sided, on precision; a paired comparison is not available
  because the arms inject different pair sets.

## 6. What counts as a win

An arm ships as the new default only if **all four** hold.

1. **Long-prompt load falls materially:** pairs per prompt on long prompts at or below **4.0**,
   against A0's 6.00 — at least a one-third cut.
2. **Yield is not lost:** estimated relevant lessons per prompt is not below A0's, pooled and in
   the long stratum, allowing for its interval. An arm that cuts noise by also cutting signal is
   not a win.
3. **Short prompts do not regress:** load no higher than A0's, and the §7 regression tests pass.
4. **No unexplained injections:** metric 4 stays at zero.

Precision is expected to rise, and will be reported with its interval either way. It is
deliberately **not** a win condition: §1's own evidence is that 120 pairs per arm could not
resolve 2.5 % from 6.7 %, and promising a significant precision gain is promising a result the
instrument may not be able to deliver even at this size.

**If no arm satisfies all four, nothing ships and this registration says so.** The honest outcome
of a measurement is sometimes that the shipped version is still the best one.

## 7. Regression tests (independent of the replay)

Unit tests, with synthetic prompts and a synthetic store, committed with the implementation:

- Every narrowing mode returns the prompt **unchanged** when it is within budget.
- Each mode is idempotent, deterministic, and never returns empty for a non-empty prompt.
- **ask** picks the request out of a long brief whose bulk is context, under its own headings.
- **coverage** is bounded by `[0, 4]`, is monotone in the overlap, and does not grow with query
  length alone.
- **A relevant lesson is still recalled from a short prompt** under every arm — the regression
  that matters, asserted per mode rather than once.
- Defaults are unchanged: a config that names none of the new keys behaves exactly as 0.6.0.

## 8. Amendments

Each entry states what changed, why, and that it was committed before the affected number was
computed.

### A1 — the corpus is 1,279 prompts, not 1,298

§3 registered "1,298 prompts, of which 538 short, 328 mid and 432 long". That count came from a
survey that filtered on the window's *start* only, so it also swept up the 19 prompts that
arrived after the window's stated end of 2026-12-01T06Z. The window itself — the trailing seven
days **ending** 2026-12-01T06Z — is what the replay implements, and on that window the corpus is
**1,279 prompts: 528 short, 325 mid, 426 long.**

Nothing about the design changes: the shortfall is 1.5 %, it falls in every stratum roughly in
proportion, and the long stratum is still 9.5 times the prior study's 45. The registered figure
was simply counted with the wrong bound.

Committed **before any arm's results were read.** The instrument check had run by this point and
is unaffected — it uses the prior study's own window and reproduced its published numbers
exactly (4.335 against 4.34 pairs per prompt pooled, 2.958 against 2.96 short, 6.00 against 6.00
long, zero unexplained injections), which is what establishes that arm A0 is 0.6.0.

### A2 — the judging sample is drawn per arm, not from the pooled union

§5 registered a single 900-pair draw from the union of all arms, stratified by prompt length.
The exact (unjudged) load results make that draw unusable, and the reason is the thing being
measured: the arms differ in load by more than tenfold, so their shares of a *pooled* draw differ
by the same factor. The union holds 7,026 distinct pairs, of which A0 contributes 6,085 and A5
just 506 — a proportional 900-pair draw would hand A5 about 65 labels, far under the 250 the
registration itself set as the floor for any claim.

**Replacing it:** draw **up to 250 pairs per arm**, stratified half long and half short-plus-mid
within that arm, seed `20261201`, then label the **union of those draws** — about 1,100 pairs,
because the arms overlap heavily (A5's pairs are a 99 % subset of A3's, and A4's are wholly
inside A0's). Each arm's precision is then estimated on a simple random sample of *its own*
injected pairs, which is exactly the quantity precision-at-injected is defined over, and shared
pairs are still labelled once. Nothing about the blinding, the rubric or the batch size changes.

**Why 250 is enough here, where the prior study needed 500.** Precision is not a win condition
(§6); it enters only through the yield guardrail, and the load differences it has to offset are
large multiples rather than percentage points. For A5 to preserve A0's yield its precision must
be about twelve times A0's; for A3, about two and a half times. Distinguishing "A5 is twelve
times more precise" from "it is not" is a far coarser question than separating 2.5 % from 6.7 %,
and 250 labels settle it comfortably.

**A6 is dropped from judging, having turned out to be A5.** Its floor is tuned by the rule fixed
in the harness — the smallest half-point floor holding A5's long-prompt load at or under 3.0 —
and because A5 already sits at 0.676, that rule returns the default 0.5. A6 and A5 inject
**identical** pair sets (verified, 506 pairs each), so A6 is reported as a null arm rather than
judged twice. That a floor turns out to be unnecessary once the other two changes land is itself
a finding, and it is the one §6's cheapest-mechanism preference would predict.

Committed **before any pair was sampled or judged**, and before any precision number existed.
The exact load numbers were known, which is unavoidable — they are what showed the registered
draw to be inadequate — but no relevance label had been collected.
