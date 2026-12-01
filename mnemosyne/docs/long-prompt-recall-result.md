# Result — narrowing recall's query on long prompts

<!-- doc-pointers: point-in-time -->

Scored against [`long-prompt-recall-prereg.md`](long-prompt-recall-prereg.md) as registered at
commit `d67b8e5`, with amendments A1 (`298cde1`) and A2 (`88c166c`), each committed before the
number it affects.

## The answer

**No arm satisfied the registered win condition, so the default does not change.** 0.6.0's
`full` scope and `capped` keyword count remain what recall ships with.

The narrowing works exactly as designed — on long prompts it cuts the digest from 6.00 injected
pairs per prompt to 0.68, a ninefold reduction, with the character budget honoured and
unexplained injections still at zero. It buys **no precision**. Every arm's precision sits
between 5.2 % and 8.0 %, and not one differs from the control at even p < 0.25. Load and signal
fell together, in the same proportion, so the only thing narrowing bought was a smaller digest
with proportionally fewer relevant lessons in it.

That is what the yield guardrail was registered to catch, and it caught it.

## 1. Load — the primary endpoint, exact over all 1,279 prompts

No sampling and no judging: every injected pair of every arm.

| Arm | pooled | short | mid | long | fires on | unexplained |
| --- | --- | --- | --- | --- | --- | --- |
| **A0** control (0.6.0) | 4.758 | 3.100 | 5.822 | 6.000 | 91.9 % | 0 |
| **A1** edges + capped | 4.736 | 3.100 | 5.751 | 5.988 | 91.9 % | 0 |
| **A2** ask + capped | 4.729 | 3.100 | 5.745 | 5.972 | 91.9 % | 0 |
| **A3** full + coverage | 1.876 | 0.140 | 0.594 | 5.005 | 44.0 % | 0 |
| **A4** full + capped + floor 1.5 | 3.189 | 0.860 | 3.308 | 5.986 | 73.5 % | 0 |
| **A5** ask + coverage | **0.396** | 0.140 | 0.443 | **0.676** | 21.6 % | 0 |
| **A6** ask + coverage + tuned floor | 0.396 | 0.140 | 0.443 | 0.676 | 21.6 % | 0 |

**Narrowing alone does almost nothing to load, and that is the first real finding.** A1 and A2
move the pooled figure by less than half a percent. The reason is mechanical: the capped keyword
count pegs at 4 against a 600-character query just as readily as against a 2,000-character one,
because 600 characters of a request still share four content words with most lessons. Shrinking
the query does not help while the measure counting it saturates.

What narrowing *does* do is cut the axis channel hard — pairs carrying an axis reason fall from
1,318 to 422 — confirming the registration's §1 claim that `extract_context` harvesting
vocabulary from the whole prompt was the larger of the two saturation effects. It just turns out
that cutting it does not reduce the digest, because the keyword cap refills it.

**The two mechanisms are complementary, and only together do they move load.** Coverage alone
(A3) takes the pooled figure to 1.876 but leaves long prompts at 5.005, because coverage is a
ratio that still rises with query length — more slowly than a count that pegs, but it rises.
Narrowing holds the query short so the ratio stays low; the combination (A5) reaches 0.676 on
long prompts. That interaction is why the combination arm was registered, and it is the one
prediction of the hypothesis that held.

**A6 turned out to be A5.** Its floor is set by the rule fixed in the harness before it ran — the
smallest half-point floor holding A5's long-prompt load at or under 3.0 — and because A5 already
sat at 0.676 that rule returned the default 0.5. The two arms inject identical 506-pair sets. A
`min_score` floor is simply unnecessary once the other two changes land, which is the cheapest
possible version of that finding.

## 2. Precision — flat everywhere

250 pairs drawn per arm (amendment A2), half long and half short-and-mid, 1,312 distinct pairs
labelled once each by 22 arm-blind judges on the frozen rubric. **All 1,312 came back labelled.**

| Arm | precision@injected | 95 % CI | short+mid | long | vs A0 |
| --- | --- | --- | --- | --- | --- |
| **A0** control | 20/250 = 8.0 % | 5.2–12.0 | 4.8 % | 11.2 % | — |
| **A1** edges + capped | 20/250 = 8.0 % | 5.2–12.0 | 4.0 % | 12.0 % | p = 1.00 |
| **A2** ask + capped | 13/250 = 5.2 % | 3.1–8.7 | 1.6 % | 8.8 % | p = 0.28 |
| **A3** full + coverage | 17/250 = 6.8 % | 4.3–10.6 | 6.4 % | 7.2 % | p = 0.73 |
| **A4** full + capped + floor | 15/250 = 6.0 % | 3.7–9.7 | 2.4 % | 9.6 % | p = 0.48 |
| **A5** ask + coverage | 20/250 = 8.0 % | 5.2–12.0 | 6.4 % | 9.6 % | p = 1.00 |

Not one arm separates from the control. A5 throws away **92 %** of the digest and lands on
precisely the control's precision, to the pair.

## 3. Yield — the guardrail, and why nothing ships

Exact load times that arm's sampled precision: the estimated relevant and irrelevant lessons a
prompt actually receives.

| Arm | pairs/prompt | precision | **yield** | noise | yield 95 % CI | guardrail |
| --- | --- | --- | --- | --- | --- | --- |
| **A0** control | 4.758 | 8.0 % | **0.381** | 4.377 | 0.249–0.573 | — |
| **A1** edges + capped | 4.736 | 8.0 % | 0.379 | 4.357 | 0.248–0.570 | pass |
| **A2** ask + capped | 4.729 | 5.2 % | 0.246 | 4.483 | 0.145–0.411 | pass |
| **A3** full + coverage | 1.876 | 6.8 % | 0.128 | 1.748 | 0.080–0.199 | **fail** |
| **A4** full + capped + floor | 3.189 | 6.0 % | 0.191 | 2.998 | 0.117–0.308 | **fail** |
| **A5** ask + coverage | 0.396 | 8.0 % | **0.032** | 0.364 | 0.021–0.048 | **fail** |

So the four conditions resolve as:

| Arm | load ≤ 4.0 | yield held | short not worse | reasons | **win** |
| --- | --- | --- | --- | --- | --- |
| A0 | fail | — | pass | pass | no |
| A1 | fail | pass | pass | pass | no |
| A2 | fail | pass | pass | pass | no |
| A3 | fail | fail | pass | pass | no |
| A4 | fail | fail | pass | pass | no |
| A5 | **pass** | fail | pass | pass | **no** |
| A6 | **pass** | fail | pass | pass | **no** |

Exactly one arm clears the load bar and it is the one that loses the most signal. Every arm that
holds its yield leaves long-prompt load within 0.5 % of the control's 6.00.

**The conclusion does not depend on where the load bar was set.** A3's 5.005 would fail a bar of
4.0, 4.5 or 5.0 — but it fails the yield guardrail outright, its interval (0.080–0.199) sitting
entirely below the control's 0.381. There is no threshold at which some arm both shortens the
long-prompt digest and keeps the relevant lessons in it.

## 4. Why: the scorer has almost no relevance signal to concentrate

The arms behaved like samplers rather than filters, which only happens when the ranking being
filtered on is close to uninformative. Three exploratory checks on the labels already collected —
**post-hoc, so hypotheses rather than results** — say that is the case, and two of them **correct
findings from the 0.6.0 study**.

**(a) The score barely ranks, and after narrowing it does not rank at all.** On the control,
precision by score quintile runs 2.0 %, 2.0 %, 12.0 %, 10.0 %, 14.0 % — bottom against top is
p = 0.059, a real but weak gradient over a 2-to-14 % range. On A5 the same quintiles give 6.0 %,
6.0 %, 14.0 %, 6.0 %, 8.0 %, bottom against top **p = 1.00**. Narrowing compresses the surviving
pairs into a narrow score band (mostly 3.00–3.19, single tag hits of equal weight), and inside
that band the score distinguishes nothing. That is the mechanism behind §2: A5 selects a
subpopulation whose internal ranking is flat and whose base rate happens to equal the whole
population's.

**(b) The axis channel is nearly twice as precise as the keyword channel — correcting the prior
study.** Pooled over all 1,500 arm-pair observations, pairs carrying an axis or stage reason are
52/540 = **9.6 %** (7.4–12.4) relevant against 53/960 = **5.5 %** (4.2–7.2) for keyword-only
ones. The 0.6.0 study reported tag-reason pairs at **0 of 19** and read that as the tags axis
firing uselessly. At 540 observations instead of 19, the opposite holds: the axis channel is the
*better* signal, and the earlier figure was small-sample noise.

**(c) Long prompts are not the low-precision regime — mid-length ones are.** Pooled by length:
long 73/750 = **9.7 %**, short 25/293 = **8.5 %**, mid 7/457 = **1.5 %**. The 0.6.0 study saw
long at 0.0 % and short at 7.7 % on 45 long prompts, and concluded long prompts were where
relevance collapsed. They are not; they carry more load because a long brief genuinely touches
more topics, and their precision is the highest of the three bands. The weak band is the middle
one, which no arm here was designed around.

**(d) There is no operating point with a good yield.** Requiring an axis reason — a cheap
mechanism this registration did not cover — would put the control at 1.03 pairs per prompt and
13.0 % precision: yield 0.134, noise 0.897. Better noise than the control's 4.377, but a third of
its yield. Across every point measured, pushing noise down pushes yield down with it. **The
ceiling is about 0.4 relevant lessons per prompt, and reaching it costs about 4.4 irrelevant
ones.** That ceiling is a property of a 16-lesson store and this scorer, not of the query's
length.

## 5. What this means for the next change

The long-prompt digest is not a query-scoping problem. Scoping the query is now measured, works
mechanically, and does not help — so the next attempt should not be a better narrower.

The data points at **the quality of the axis channel**, not the quantity of text. Axis hits are
the better signal (§4b) yet A5's axis hits are *less* precise than the control's (8.5 % against
13.0 %): narrowing kept the channel's volume while degrading its matches, leaving marginal
single-tag hits once the context that produced the stronger matches was dropped. A mechanism that
weighted *which* tag matched, or demanded more than one, would be acting on the signal that
measurably exists.

Two things are worth measuring before any of that:

- **Whether 16 lessons can support a digest of six at all.** With `recall.top` at 6 and 16 active
  lessons, a prompt is shown over a third of the store. Six slots invite six injections whether
  or not six lessons are relevant, and §4d's ceiling may be that arithmetic rather than the
  scorer.
- **Whether precision is the right target.** Every number here says the digest is 90 %-plus
  noise at every setting, and the 0.6.0 study found the cost of that noise is words rather than
  errors. Whether a six-lesson digest at 8 % precision is worse than no digest is a question
  about the host, not the scorer, and it has not been asked.

## 6. What shipped

**The default is unchanged.** `recall.query_scope` defaults to `full`, `recall.keyword_mode` to
`capped`, and a config naming neither scores exactly as 0.6.0 did — asserted by test, including
against the bundled default config. Both mechanisms, and the character budget, are available as
config keys and are documented as **measured and rejected**, not recommended: they are retained
so these numbers can be regenerated, since a measurement nobody can re-run is a claim rather
than evidence.

The instrument reproduces the prior study exactly on its own window — 4.335 pairs per prompt
against its published 4.34, 2.958 against 2.96 short, 6.000 against 6.00 long, zero unexplained
injections — which is what establishes that arm A0 *is* 0.6.0.

The live memory store was never written: every arm ran against a temp copy with usage bumping
off, and no lesson was added, edited, promoted or retired. No prompt text appears anywhere in
this repository.
