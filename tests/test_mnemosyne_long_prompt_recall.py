"""Long-prompt recall: narrowing the query to its ask, and an overlap measure that cannot
saturate.

0.6.0 made recall rank on content words rather than grammar, which halved the digest on short
prompts. It changed nothing on long ones, because the defect there is not in the scorer but in
its input: the prompt hook recalls against the user's whole message, and `build_recall_context`
feeds that one string both to the free-text bump and to `extract_context`. A brief of a couple
of thousand characters shares four content words with nearly every lesson — so every lesson hits
the keyword cap and the overlap ranks nothing, which is the pre-0.6.0 function-word failure
arriving by a different route — and it names enough controlled vocabulary to fire the tags axis
for lessons it has nothing to do with.

The classes below pin, in order:

- **narrowing leaves short prompts alone.** The whole guard against over-correcting: every mode
  is the identity below the character budget, so no short prompt can recall differently.
- **`ask` finds the request in a brief** whose bulk is context, evidence, tables and code.
- **narrowing reaches the axes too.** Scoping only the free-text query would leave vocabulary
  harvesting from the whole prompt, which the measurement found to be the larger effect.
- **`coverage` cannot saturate.** Adding unrelated text to a query must not raise a lesson's
  score, which is exactly what the capped count does until it pegs.
- **a relevant lesson is still recalled** from a short prompt under every mode and both keyword
  modes — asserted per combination rather than once.
- **the defaults are 0.6.0.** A config naming none of the new keys scores identically.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MNEMOSYNE_SRC = REPO / "mnemosyne" / "src"
if str(MNEMOSYNE_SRC) not in sys.path:
    sys.path.insert(0, str(MNEMOSYNE_SRC))

import mnemosyne as mn  # noqa: E402
from mnemosyne import core  # noqa: E402
from mnemosyne.config import KEYWORD_MODES, QUERY_SCOPES, Config, ConfigError  # noqa: E402
from mnemosyne.config import load_named_example  # noqa: E402

SCOPES = QUERY_SCOPES
NARROWING = tuple(s for s in QUERY_SCOPES if s != "full")

# A brief shaped like the ones the measurement was run on: a one-line ask, then far more
# context, evidence, a table, a file list, a fenced query and a quote, then the real task list.
# Entirely synthetic.
BRIEF = """Fix the charge endpoint so a retry cannot bill a customer twice.

## Where it stands (read the incident review first)
The billing service grew a retry wrapper in March. It was added to survive a flaky downstream
and it does that well, but the charge endpoint was never made idempotent, so a retry sent after
a timeout can post the same charge a second time. It happened twice in November and both times
a customer found it before we did.

| date | charges | duplicates |
| --- | --- | --- |
| 2026-11-04 | 18,220 | 2 |
| 2026-11-19 | 19,004 | 1 |

Prior work:
- services/billing/retry.py
- docs/incident-2026-11-04.md

The dashboard query that found them:

```sql
SELECT customer_id, amount, COUNT(*) FROM charges GROUP BY 1, 2 HAVING COUNT(*) > 1;
```

> The review concluded the retry wrapper is correct and the endpoint is wrong.

## Do
1. Add an idempotency key to the charge endpoint, taken from the request.
2. Make the retry wrapper send the same key on every attempt.
3. Write a test that replays a timed-out charge and asserts a single row.

Never widen the transaction, and do not change the retry backoff.
"""


def lesson(lid, title, text, *, tags=(), confidence="high", created="2026-01-01",
           category="mistake"):
    return {
        "id": lid, "title": title, "lesson": text, "category": category,
        "memory_type": "procedural", "confidence": confidence, "status": "active",
        "created": created, "updated": created,
        "trigger": {"tags": list(tags)}, "review": "local", "uses": 0,
    }


class RecallWorld(unittest.TestCase):
    """A throwaway memory repo (no git needed — recall only reads the JSONL)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = Path(self._tmp.name)
        (self.repo / "memory").mkdir()
        self.cfg = load_named_example("software-eng")

    def configured(self, **recall):
        """The software-eng example with these `recall` keys overridden."""
        doc = load_named_example("software-eng").as_dict()
        doc["recall"] = {**(doc.get("recall") or {}), **recall}
        return Config(doc, source="<test>")

    def store(self, lessons):
        (self.repo / "memory" / "lessons.jsonl").write_text(
            "".join(json.dumps(l) + "\n" for l in lessons), encoding="utf-8")

    def recall(self, prompt, cfg=None, **kw):
        """Recall the way the prompt hook does: a bare query, no axes, no stage."""
        return mn.recall(prompt, repo=self.repo, config=cfg or self.cfg, **kw)

    def ids(self, ranked):
        return [r["id"] for r in ranked]


class NarrowingLeavesShortPromptsAlone(RecallWorld):
    """The guard against over-correcting. Narrowing is the identity below the budget, so a short
    prompt cannot recall differently however the scope is configured."""

    SHORT = "the retry double-charged a customer; add an idempotency key to the charge endpoint"

    def test_every_scope_returns_a_short_prompt_unchanged(self):
        cfg = self.configured(query_chars=600)
        for scope in SCOPES:
            with self.subTest(scope=scope):
                self.assertEqual(core.narrow_query(cfg, self.SHORT, scope=scope), self.SHORT)

    def test_a_prompt_exactly_at_the_budget_is_unchanged(self):
        cfg = self.configured(query_chars=64)
        text = "x" * 64
        for scope in SCOPES:
            with self.subTest(scope=scope):
                self.assertEqual(core.narrow_query(cfg, text, scope=scope), text)

    def test_an_empty_prompt_stays_empty_and_none_survives(self):
        cfg = self.configured(query_chars=10)
        for scope in SCOPES:
            with self.subTest(scope=scope):
                self.assertEqual(core.narrow_query(cfg, "", scope=scope), "")
                self.assertEqual(core.narrow_query(cfg, None, scope=scope), "")

    def test_narrowing_is_deterministic_and_idempotent(self):
        cfg = self.configured(query_chars=400)
        for scope in NARROWING:
            with self.subTest(scope=scope):
                once = core.narrow_query(cfg, BRIEF, scope=scope)
                self.assertEqual(once, core.narrow_query(cfg, BRIEF, scope=scope),
                                 "same input gave two different narrowings")
                # Narrowing an already-narrowed prompt must not keep eating it.
                self.assertEqual(once, core.narrow_query(cfg, once, scope=scope))

    def test_narrowing_never_empties_a_non_empty_prompt(self):
        cfg = self.configured(query_chars=80)
        for scope in NARROWING:
            for text in (BRIEF, "| a | b |\n| - | - |\n" * 40, "word " * 200,
                         "```\ncode\n```\n" * 30):
                with self.subTest(scope=scope, text=text[:20]):
                    self.assertTrue(core.narrow_query(cfg, text, scope=scope).strip(),
                                    "narrowing returned nothing to recall against")

    def test_narrowing_respects_the_budget(self):
        for budget in (100, 300, 600):
            cfg = self.configured(query_chars=budget)
            for scope in NARROWING:
                with self.subTest(scope=scope, budget=budget):
                    out = core.narrow_query(cfg, BRIEF, scope=scope)
                    self.assertLessEqual(len(out), budget + 2,
                                         f"{scope} overran its {budget}-char budget")


class AskFindsTheRequest(RecallWorld):
    """`ask` keeps the request and drops the surrounding brief."""

    def setUp(self):
        super().setUp()
        self.cfg = self.configured(query_chars=600, query_scope="ask")
        self.out = core.narrow_query(self.cfg, BRIEF)

    def test_it_keeps_the_opening_ask_and_the_task_list(self):
        self.assertIn("Fix the charge endpoint", self.out)
        self.assertIn("idempotency key", self.out)
        self.assertIn("replays a timed-out charge", self.out)

    def test_it_drops_the_context_the_evidence_and_the_code(self):
        self.assertNotIn("grew a retry wrapper in March", self.out)   # context prose
        self.assertNotIn("18,220", self.out)                          # table row
        self.assertNotIn("SELECT", self.out)                          # fenced code
        self.assertNotIn("The review concluded", self.out)            # block quote
        self.assertNotIn("docs/incident", self.out)                   # bare path list

    def test_it_keeps_a_trailing_constraint(self):
        """A prohibition at the end of a brief is part of the ask, not context."""
        self.assertIn("Never widen the transaction", self.out)

    def test_evidence_only_text_falls_back_rather_than_returning_nothing(self):
        """No block looks like a request, so `ask` defers to `edges` instead of emptying."""
        evidence = "| a | b |\n| - | - |\n" + "".join(f"| {i} | {i * 2} |\n" for i in range(200))
        out = core.narrow_query(self.cfg, evidence)
        self.assertTrue(out.strip())
        self.assertLessEqual(len(out), 602)

    def test_a_question_is_an_ask(self):
        brief = ("Background on the ledger.\n\n" + "Context prose about the importer. " * 40
                 + "\n\nWhich of the two importers writes the ledger row?\n")
        out = core.narrow_query(self.cfg, brief)
        self.assertIn("Which of the two importers", out)


class NarrowingReachesTheAxesToo(RecallWorld):
    """Scoping only the free-text query would leave `extract_context` harvesting vocabulary from
    the whole prompt — the larger of the two saturation effects on a long prompt."""

    def test_a_vocabulary_term_buried_in_dropped_context_does_not_reach_the_tags_axis(self):
        # "pagination" is in the software-eng vocabulary and appears only in the brief's context.
        brief = ("Fix the charge endpoint so a retry cannot bill twice.\n\n"
                 + "The importer also does pagination over the ledger. " * 30
                 + "\n\nAdd an idempotency key to the charge endpoint.\n")
        wide = core.build_recall_context(self.configured(query_scope="full"), query=brief)
        narrow = core.build_recall_context(
            self.configured(query_scope="ask", query_chars=300), query=brief)
        self.assertIn("pagination", wide.get("tags") or [],
                      "precondition: the full prompt does extract the buried term")
        self.assertNotIn("pagination", narrow.get("tags") or [],
                         "narrowing did not reach axis extraction")

    def test_the_context_query_is_the_narrowed_text(self):
        ctx = core.build_recall_context(
            self.configured(query_scope="ask", query_chars=400), query=BRIEF)
        self.assertLessEqual(len(ctx["query"]), 402)
        self.assertNotIn("18,220", ctx["query"])


class CoverageCannotSaturate(RecallWorld):
    """The capped count pegs at 4 and stops ranking. A coverage ratio cannot."""

    # Lesson bodies are the length real ones are (the live store's run 47-108 words). That
    # matters here and is not padding: a 15-word lesson has so few content words that sharing
    # four of them genuinely *is* most of it, so the capped count only looks reasonable on a
    # fixture no real store resembles.
    LESSONS = [
        lesson("L-0001", "Pin the idempotency key for every charge",
               "A retried charge must carry the same idempotency key as the attempt before it, "
               "or the ledger double-posts on replay and the customer is billed a second time. "
               "Decide the key during intake, derive it from the request rather than generating "
               "one per attempt, and make the endpoint reject a second body under a key it has "
               "already settled. A replay test belongs beside it: time the first attempt out, "
               "send the second, and assert a single ledger row.",
               tags=["idempotency", "replay"]),
        lesson("L-0002", "Snapshot the VM before resizing its disk",
               "Take a snapshot before any resize, because a failed resize cannot be undone and "
               "the guest will not boot afterwards. Check the volume has headroom for the "
               "snapshot first, expand the partition inside the guest only once the host "
               "reports the disk larger, and keep the snapshot until the guest has booted "
               "cleanly twice. Deleting it early has cost a rebuild more than once.",
               tags=["hyper-v", "snapshot"]),
    ]

    def setUp(self):
        super().setUp()
        self.store(self.LESSONS)
        self.idf = core.content_idf(self.cfg, self.LESSONS)

    def points(self, cfg, lesson_doc, query):
        ctx = core.build_recall_context(cfg, query=query)
        ctx["idf"] = self.idf
        return core.score_parts(cfg, lesson_doc, ctx)

    def keyword_points(self, cfg, lesson_doc, query):
        """Just the free-text component, isolated from the axis channel.

        The saturation claim is about the keyword bump specifically; a lesson's axis hits are a
        separate signal and would mask the comparison."""
        tags = (lesson_doc.get("trigger") or {}).get("tags") or []
        hay = core.content_tokens(cfg, " ".join(
            [lesson_doc["title"], lesson_doc["lesson"], " ".join(tags)]))
        q = core.content_tokens(cfg, core.narrow_query(cfg, query))
        kw = (q & hay) - {t.lower() for t in tags}
        if not kw:
            return 0.0
        return core._keyword_points(cfg, kw, hay, tags, {"idf": self.idf})

    def test_coverage_is_bounded_by_the_capped_modes_maximum(self):
        cfg = self.configured(keyword_mode="coverage")
        for query in (BRIEF, "idempotency key replay charge ledger double-posts retried same",
                      "x", "word " * 500):
            with self.subTest(query=query[:24]):
                parts = self.points(cfg, self.LESSONS[0], query)
                self.assertGreaterEqual(parts["score"], 0.0)
                self.assertLessEqual(parts["score"], core.KEYWORD_MAX * cfg.query_weight
                                     + cfg.stage_weight + 3 * 12,
                                     "a score left its documented range")

    def test_the_keyword_part_alone_never_exceeds_four(self):
        cfg = self.configured(keyword_mode="coverage")
        hay = core.content_tokens(cfg, self.LESSONS[0]["title"] + " " + self.LESSONS[0]["lesson"])
        ctx = {"query": "", "idf": self.idf}
        self.assertLessEqual(
            core._keyword_points(cfg, hay, hay, self.LESSONS[0]["trigger"]["tags"], ctx),
            core.KEYWORD_MAX + 1e-9, "full coverage scored above the maximum")

    def test_coverage_is_monotone_in_the_overlap(self):
        cfg = self.configured(keyword_mode="coverage")
        small = self.points(cfg, self.LESSONS[0], "idempotency")["score"]
        bigger = self.points(cfg, self.LESSONS[0], "idempotency key replay ledger")["score"]
        self.assertGreater(bigger, small, "covering more of the lesson did not score higher")

    def test_padding_a_query_with_unrelated_words_does_not_raise_the_score(self):
        """The defect, stated as a test. Under the capped count, lengthening a query keeps
        finding fresh overlap until every lesson pegs at 4."""
        cfg = self.configured(keyword_mode="coverage")
        base = "idempotency"
        padded = base + " " + " ".join(
            "snapshot resize disk volume thumbnail launcher focus recorder scheduled".split() * 9)
        self.assertLessEqual(self.points(cfg, self.LESSONS[0], padded)["score"],
                             self.points(cfg, self.LESSONS[0], base)["score"] + 1e-9,
                             "unrelated padding raised a lesson's coverage")

    def test_an_off_topic_lesson_does_not_tie_with_the_on_topic_one_on_a_long_prompt(self):
        """The ranking consequence: on a brief long enough to mention everything, the capped
        count gives both lessons the same keyword points; coverage separates them."""
        # The brief is about billing. It mentions the VM lesson's subject exactly once, in
        # passing, the way a long brief mentions everything once.
        brief = BRIEF + "\n\nUnrelated: the staging guest still needs its disk resized.\n"
        capped = self.configured(keyword_mode="capped")
        on_capped = self.keyword_points(capped, self.LESSONS[0], brief)
        off_capped = self.keyword_points(capped, self.LESSONS[1], brief)
        self.assertEqual(
            (on_capped, off_capped), (float(core.KEYWORD_MAX), float(core.KEYWORD_MAX)),
            "precondition: both lessons are meant to peg the capped count on a long brief")

        cov = self.configured(keyword_mode="coverage")
        on_cov = self.keyword_points(cov, self.LESSONS[0], brief)
        off_cov = self.keyword_points(cov, self.LESSONS[1], brief)
        self.assertGreater(on_cov, off_cov, "coverage failed to separate them")
        self.assertLess(off_cov, 1.0,
                        "a lesson mentioned once in passing still scored most of the maximum")

    def test_idf_rates_a_shared_token_below_a_distinctive_one(self):
        shared = [lesson("L-0001", "Charge retry", "Every charge must log.", tags=["a"]),
                  lesson("L-0002", "Charge refund", "Every charge must log.", tags=["b"]),
                  lesson("L-0003", "Idempotency", "A replay needs a key.", tags=["c"])]
        idf = core.content_idf(self.cfg, shared)
        self.assertLess(idf["charge"], idf["replay"],
                        "a token in most lessons should discriminate less than a rare one")

    def test_a_retired_lesson_does_not_shape_the_idf(self):
        retired = dict(self.LESSONS[1], status="retired")
        self.assertEqual(core.content_idf(self.cfg, [self.LESSONS[0], retired]),
                         core.content_idf(self.cfg, [self.LESSONS[0]]))


class RelevantLessonsStillArrive(RecallWorld):
    """The regression that matters, asserted for every scope and keyword mode."""

    RELEVANT = lesson("L-0001", "Pin the idempotency key for every charge",
                      "A retried charge must carry the same idempotency key, or the ledger "
                      "double-posts on replay.", tags=["idempotency", "replay"])
    OFF_TOPIC = [
        lesson("L-0002", "Snapshot the VM before resizing its disk",
               "Take a snapshot before any resize.", tags=["hyper-v", "snapshot"]),
        lesson("L-0003", "Log from the first line",
               "A run log written before the feature is what survives a crash.",
               tags=["logging", "debugging"]),
    ]

    def setUp(self):
        super().setUp()
        self.store([self.RELEVANT] + self.OFF_TOPIC)

    def combinations(self):
        for scope in SCOPES:
            for mode in KEYWORD_MODES:
                yield scope, mode, self.configured(query_scope=scope, keyword_mode=mode,
                                                   query_chars=600)

    def test_a_short_on_topic_prompt_still_recalls_the_relevant_lesson_first(self):
        prompt = "the retried charge double-posted to the ledger; pin an idempotency key"
        for scope, mode, cfg in self.combinations():
            with self.subTest(scope=scope, keyword_mode=mode):
                ranked = self.recall(prompt, cfg=cfg)
                self.assertTrue(ranked, "nothing was recalled for an on-topic prompt")
                self.assertEqual(ranked[0]["id"], "L-0001",
                                 f"relevant lesson was not first: {self.ids(ranked)}")

    def test_a_long_brief_still_recalls_the_relevant_lesson_first(self):
        for scope, mode, cfg in self.combinations():
            with self.subTest(scope=scope, keyword_mode=mode):
                ranked = self.recall(BRIEF, cfg=cfg)
                self.assertTrue(ranked, "a long brief recalled nothing at all")
                self.assertEqual(ranked[0]["id"], "L-0001",
                                 f"relevant lesson was not first: {self.ids(ranked)}")

    def test_no_injection_ever_lacks_a_reason(self):
        """0.6.0 took unexplained injections to zero; no mode here may reintroduce one."""
        for scope, mode, cfg in self.combinations():
            for prompt in (BRIEF, "pin an idempotency key", "snapshot the vm before a resize"):
                with self.subTest(scope=scope, keyword_mode=mode, prompt=prompt[:20]):
                    for r in self.recall(prompt, cfg=cfg):
                        why = [w for w in r["matched"]
                               if not w.startswith("possible duplicate?")]
                        self.assertTrue(why, f"{r['id']} was injected with no reason")

    def test_an_unrelated_prompt_still_recalls_nothing(self):
        for scope, mode, cfg in self.combinations():
            with self.subTest(scope=scope, keyword_mode=mode):
                self.assertEqual(self.recall("what time is dinner", cfg=cfg), [])


class DefaultsAreUnchanged(RecallWorld):
    """A config that names none of the new keys must behave exactly as 0.6.0 did."""

    LESSONS = [
        lesson("L-0001", "Pin the idempotency key for every charge",
               "A retried charge must carry the same key, or the ledger double-posts.",
               tags=["idempotency", "replay"]),
        lesson("L-0002", "Snapshot the VM before resizing", "Take a snapshot first.",
               tags=["hyper-v", "snapshot"]),
    ]

    def test_the_shipped_defaults_are_full_and_capped(self):
        cfg = load_named_example("software-eng")
        self.assertEqual(cfg.recall_query_scope, "full")
        self.assertEqual(cfg.recall_keyword_mode, "capped")
        self.assertEqual(cfg.recall_query_chars, 600)

    def test_a_config_without_the_keys_does_not_narrow(self):
        cfg = load_named_example("software-eng")
        self.assertEqual(core.narrow_query(cfg, BRIEF), BRIEF)

    def test_the_bundled_default_config_also_defaults_to_0_6_0_behaviour(self):
        from mnemosyne.config import load_config
        cfg = load_config(None, None)
        self.assertEqual(cfg.recall_query_scope, "full")
        self.assertEqual(cfg.recall_keyword_mode, "capped")

    def test_the_capped_count_is_still_the_capped_count(self):
        cfg = load_named_example("software-eng")
        ctx = {"query": "idempotency key replay ledger charge retried same double-posts"}
        parts = core.score_parts(cfg, self.LESSONS[0], ctx)
        kwpart = core._keyword_points(
            cfg, core.content_tokens(cfg, ctx["query"]),
            core.content_tokens(cfg, self.LESSONS[0]["title"] + " " + self.LESSONS[0]["lesson"]),
            self.LESSONS[0]["trigger"]["tags"], ctx)
        self.assertEqual(kwpart, float(core.KEYWORD_MAX),
                         "the default mode no longer caps a broad overlap at 4")
        self.assertGreater(parts["keywords"], 0)

    def test_round_tripping_a_config_preserves_the_new_keys(self):
        cfg = self.configured(query_scope="ask", keyword_mode="coverage", query_chars=321)
        again = Config(cfg.as_dict(), source="<round-trip>")
        self.assertEqual(again.recall_query_scope, "ask")
        self.assertEqual(again.recall_keyword_mode, "coverage")
        self.assertEqual(again.recall_query_chars, 321)


class BadConfigIsRejected(RecallWorld):
    """A typo in a recall key must fail loudly at load, not degrade recall silently."""

    def test_an_unknown_query_scope_is_an_error(self):
        with self.assertRaises(ConfigError) as caught:
            self.configured(query_scope="whole-prompt")
        self.assertIn("query_scope", str(caught.exception))

    def test_an_unknown_keyword_mode_is_an_error(self):
        with self.assertRaises(ConfigError) as caught:
            self.configured(keyword_mode="tfidf")
        self.assertIn("keyword_mode", str(caught.exception))

    def test_a_non_positive_budget_is_an_error(self):
        for bad in (0, -1):
            with self.subTest(query_chars=bad):
                with self.assertRaises(ConfigError):
                    self.configured(query_chars=bad)

    def test_the_scope_and_mode_names_are_case_insensitive(self):
        cfg = self.configured(query_scope="ASK", keyword_mode="Coverage")
        self.assertEqual(cfg.recall_query_scope, "ask")
        self.assertEqual(cfg.recall_keyword_mode, "coverage")


if __name__ == "__main__":
    unittest.main()
