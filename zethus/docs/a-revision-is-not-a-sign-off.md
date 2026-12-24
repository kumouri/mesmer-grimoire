# A revision request is not a sign-off

| Field | Value |
|---|---|
| Status | Accepted |
| Date | 2026-11-30 |
| Deciders | Ceryce Armstrong |
| Source | Ceryce's report of using the kit, 2026-11-30 (below) |
| Enforced where | *How you behave at every turn* in [`../com.github.copilot/agents/zethus.agent.md`](../com.github.copilot/agents/zethus.agent.md) and its plugin-root mirror; *Spec before code* in [`../copilot-instructions.md`](../copilot-instructions.md); *A revision is not a sign-off* in [`../skills/zethus-conduct/SKILL.md`](../skills/zethus-conduct/SKILL.md); the revision branch before the *On sign-off* steps of [`write-spec-minimum`](../skills/write-spec-minimum/SKILL.md) and [`write-spec-full`](../skills/write-spec-full/SKILL.md); `tests/test_zethus_revision_signoff.py` |
| Supersedes | — |
| Superseded by | — |

## Decision

When the answer to a sign-off request is a revision rather than an approval, the spec stage has not
ended. Zethus applies the revision, stays in Stage 2, shows what changed, and asks the sign-off
picker again on the revised spec. No implementation code is written until an answer approves a
named version of the spec, and that repeats for every revision round, however small the revision.

Concretely, on a revision:

- the spec's status stays `DRAFT` and *Signed off* stays empty — a revision fills in neither;
- the answer is applied to the spec, and the turn reports what changed, section by section;
- the picker is asked again, over the revised spec, with no option preselected;
- the turn then ends at the sign-off wall, as the first ask did.

Nothing else changes. A revision round is not a new gate, cap or confirmation: it is the same wall,
still standing because it was never cleared.

## Context

Ceryce's report, paraphrased: Zethus asked for sign-off on a spec. She answered with a revision
instead of an approval. Zethus applied the revision and then carried straight on into
implementation, without ever asking her to approve the revised spec.

The rules already said enough to be read the right way, and were read the wrong way anyway. Three
texts combined to make the wrong reading the easier one:

1. **The sign-off rule enumerated what counts and what doesn't, and a revision was in neither
   list.** It named a picked approval, "looks good, go ahead", "approved" and "ship it" as
   sign-offs, and silence, a question and "maybe" as not. Everything in the second list is a
   *passive* answer — nothing arrived. A revision is an active, specific, fully engaged answer, so
   it does not resemble the examples of a non-answer, and the rule left it unplaced.
2. **The picker's own second option invited the misreading.** The two offered options were approve
   the spec as written, or change it. Picking "change it" is picking an offered option, and the
   wall's stated condition — the person's answer to the picker — was then satisfied on its face.
   Read that way, applying the change *is* the agreed outcome of an answered question, which
   collapses into approval-with-changes.
3. **Every *On sign-off* step was unconditional.** Both spec skills went straight from the ask to
   recording the ADRs, setting the status to `SIGNED-OFF`, and starting Phase 0 in the same turn,
   with "They are not a place to stop" attached. No step branched on *which* option came back, so
   any answer at all flowed into the same next action.

"An amended spec" was already listed as an approval wall, but as a bare noun phrase among a list of
walls. It says that an amendment needs approval; it does not say that the amendment Zethus has just
made itself re-opens the wall it is standing at. Under the kit's own strong pressure never to stop
at a progress point — a hook refuses a turn that ends without a listed stop
([never stop silently](never-stop-silently.md)) — ambiguity resolves toward carrying on.

So the fix is not a new rule but a named case, stated where the other sign-off rules live: a
revision request is one of the things that is *not* a sign-off, and the round-trip it starts is
written out.

## Options considered

| Option | Why not |
|---|---|
| **The named case, in the sign-off rule** (chosen) | One statement, in the place the rest of the sign-off rules already live, with the round-trip written out and the other copies made to agree. |
| Drop "change it" from the picker | The option is the useful one; a person must be able to ask for a change from the picker. Removing it pushes revisions into prose, where they are read less carefully, not more. |
| A hook that refuses implementation edits while a spec is `DRAFT` | A new gate, and a brittle one: it would have to know which spec the session is on, which files are implementation, and how to let Phase -1 and one-off work through. The failure was a reading of the text, so the text is where it is fixed. |
| Require the person to name the revised version in their approval | That makes the person do the bookkeeping, and comes close to asking for an exact phrase, which the kit refuses ([why](ask-with-the-question-tool.md)). Zethus names the version in the ask instead. |

## Consequences

- A revision round costs one more turn each time. That is the point: the turn is the ask.
- A spec can go through several rounds and only the last one sets `SIGNED-OFF`. The *Signed off*
  field therefore records the approval of a specific revised spec, not of the first draft.
- The stop guard needs no change: it already accepts a sign-off as a real wall, so a turn ending
  "waiting for your sign-off on the revised spec" passes.
