"""Recall selectivity: the four measured ways recall could rank the wrong lessons, and the
regression that it still ranks the right one.

Each class reproduces one failure a measurement of the shipped engine found, by driving the
scorer the way the prompt hook drives it — a bare query, no explicit axes, no stage. The
pre-fix behaviours these pin are:

- **function words tied everything.** The query bump counted any token overlap, so a lesson
  earned the full cap for sharing "and the to it" with a prompt and nearly every lesson tied at
  the ceiling. Over a week of real prompts, every single injection came from that bump and none
  from any axis.
- **a mass tie broke on the lowest id.** With the ceiling flooded, the digest was in practice
  "the lowest-id lessons", regardless of what the prompt was about.
- **the newest lesson was the least reachable.** `reflect` hands out the next id, so a lesson
  captured today sorted last in the tied block — a capture pipeline writing to a store that
  recall could not see.
- **the tags axis was dark from the hook.** A `from: vocab` axis extracts the prompt side from
  a fixed vocabulary, so a store whose tags are all outside that list could never match on its
  documented "primary recall signal", however carefully its lessons were tagged.

The last class is the guard against over-correcting: a genuinely relevant lesson must still be
recalled, and must still come first.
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
from mnemosyne.config import load_named_example  # noqa: E402


def lesson(lid, title, text, *, tags=(), confidence="high", created="2026-01-01",
           updated=None, category="mistake"):
    return {
        "id": lid, "title": title, "lesson": text, "category": category,
        "memory_type": "procedural", "confidence": confidence, "status": "active",
        "created": created, "updated": updated or created,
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

    def store(self, lessons):
        path = self.repo / "memory" / "lessons.jsonl"
        path.write_text("".join(json.dumps(l) + "\n" for l in lessons), encoding="utf-8")

    def recall(self, prompt, **kw):
        """Recall exactly the way the prompt hook does it — `mn.recall(prompt)`, a query and
        nothing else: no explicit axes, no stage.

        Deliberately the public API rather than `core.recall`, because its signature is the same
        before and after this change. That is what lets each test below fail *behaviourally*
        against the pre-fix engine (wrong lessons, wrong order) instead of failing on an
        unknown keyword argument, which would prove nothing about recall."""
        return mn.recall(prompt, repo=self.repo, config=self.cfg, **kw)

    def ids(self, ranked):
        return [r["id"] for r in ranked]

    def why(self, ranked, i=0):
        return ranked[i]["matched"]

    def score_of(self, ranked, i=0):
        return ranked[i]["score"]


class FunctionWordsEarnNothing(RecallWorld):
    """Sharing English function words with a prompt is not a reason to recall a lesson."""

    # Deliberately topic-free overlap: every shared token is a function word.
    OFF_TOPIC = lesson(
        "L-0001", "Snapshot the VM before it is resized",
        "It is the snapshot that has to be taken first, and it has to be done before the resize.",
        tags=["hyper-v", "snapshot"])

    def test_a_lesson_sharing_only_function_words_scores_zero(self):
        prompt = "It is the one that has to be done, and it has to be done before the rest."
        sc, why = core.score(self.cfg, self.OFF_TOPIC,
                             core.build_recall_context(self.cfg, query=prompt))
        self.assertEqual(why, [], "no axis or keyword should have matched")
        self.assertEqual(sc, 0.0, f"function-word overlap still scored {sc}")

    def test_content_tokens_drops_function_words_and_keeps_topic_words(self):
        toks = core.content_tokens(self.cfg, "It is the webhook that has to be replayed, and so it was.")
        self.assertIn("webhook", toks)
        self.assertIn("replayed", toks)
        for stop in ("it", "is", "the", "that", "has", "to", "be", "and", "so", "was"):
            self.assertNotIn(stop, toks, f"{stop!r} survived the free-text stoplist")

    def test_a_configs_own_stopwords_are_dropped_too(self):
        # software-eng lists SQL/API/JSON as ALLCAPS stopwords; they are noise in free text too.
        toks = core.content_tokens(self.cfg, "the API returned JSON from the SQL ledger")
        self.assertEqual(toks, {"returned", "ledger"})

    def test_nothing_is_injected_when_no_lesson_has_real_signal(self):
        """An empty digest is a valid answer."""
        self.store([self.OFF_TOPIC,
                    lesson("L-0002", "Quote the Windows path",
                           "A trailing backslash eats the closing quote.", tags=["powershell"])])
        ranked = self.recall("It has to be done, and it is the one that was not.")
        self.assertEqual(self.ids(ranked), [], "lessons were injected with no signal at all")

    def test_an_untriggered_lesson_no_longer_rides_in_on_the_old_floor(self):
        """The old scorer gave any lesson with an empty trigger a flat 0.5 'always worth a
        glance' floor, which put unrelated lessons in front of every prompt."""
        untriggered = lesson("L-0003", "Prefer a merge commit", "Merge, never squash.", tags=[])
        untriggered["trigger"] = {}
        self.store([untriggered])
        self.assertEqual(self.ids(self.recall("resize the disk image")), [])
        # ...but it is still reachable when the prompt is actually about it.
        self.assertEqual(self.ids(self.recall("should I squash or merge this branch")), ["L-0003"])


class TiesDoNotBreakOnTheLowestId(RecallWorld):
    """A tie breaks on the strength of the match, then recency, then confidence — never on an id
    alone."""

    def test_a_stronger_axis_match_outranks_a_lower_id(self):
        keyword_only = lesson("L-0001", "The ledger cutover", "Run the cutover in one window.",
                              tags=["unrelated-tag"])
        axis_match = lesson("L-0009", "Pin the idempotency key",
                            "Decide the cutover key at intake.", tags=["idempotency"])
        self.store([keyword_only, axis_match])
        ranked = self.recall("the idempotency of the cutover")
        self.assertEqual(self.ids(ranked)[0], "L-0009",
                         "an axis match lost to a keyword-only match with a lower id")
        self.assertTrue(any(w.startswith("tags:") for w in self.why(ranked)))

    def test_an_equal_match_breaks_on_recency_not_the_id(self):
        # Distinct categories, so the near-duplicate collapse (a separate mechanism) leaves both
        # in the digest and only the tie-break decides their order.
        low = lesson("L-0001", "Replay guard, older", "Guard the replay path.",
                     tags=["replay"], created="2026-01-01", category="mistake")
        high = lesson("L-0009", "Replay guard, newer", "Guard the replay path.",
                      tags=["replay"], created="2026-06-01", category="convention")
        self.store([low, high])
        ranked = self.recall("guard the replay path")
        self.assertEqual(self.ids(ranked)[0], "L-0009", "the older lesson won on its lower id")
        self.assertEqual(self.score_of(ranked, 0), self.score_of(ranked, 1),
                         "the two should be score-tied, so only the tie-break ordered them")

    def test_confidence_breaks_a_tie_once_recency_is_equal(self):
        same_day = "2026-06-01"
        weak = lesson("L-0001", "Replay guard A", "Guard the replay path.", tags=["replay"],
                      created=same_day, confidence="medium")
        strong = lesson("L-0009", "Replay guard B", "Guard the replay path.", tags=["replay"],
                        created=same_day, confidence="high")
        self.store([weak, strong])
        # Confidence also scales the score, so this pins the resulting order.
        self.assertEqual(self.ids(self.recall("guard the replay path"))[0], "L-0009")

    def test_a_missing_date_sorts_last_rather_than_raising(self):
        undated = lesson("L-0001", "Replay guard, undated", "Guard the replay path.",
                         tags=["replay"], category="mistake")
        undated.pop("created")
        undated.pop("updated")
        dated = lesson("L-0009", "Replay guard, dated", "Guard the replay path.",
                       tags=["replay"], created="2026-06-01", category="convention")
        self.store([undated, dated])
        self.assertEqual(self.ids(self.recall("guard the replay path")), ["L-0009", "L-0001"])


class TheNewestLessonIsReachable(RecallWorld):
    """`reflect` hands out the next id, so the newest lesson must not sort last."""

    # A natural prompt: enough function words that the old bump hit its cap against anything.
    PROMPT = "I need to route this message to the right topic, and it has to be the one that was for it."

    # Sixteen older lessons on unrelated topics. Each shares four-plus function words with the
    # prompt and nothing topical, so under the old scorer all sixteen pinned the ceiling; their
    # topic words are all distinct, so the near-duplicate collapse does not thin them out. That
    # is the corpus shape that made the seventeenth lesson unreachable.
    SUBJECTS = ("vhdx", "ghidra", "taskkill", "sendinput", "thumbnail", "firmware", "decompiler",
                "snapshot", "checkpoint", "registry", "scheduler", "clipboard", "keystroke",
                "watchdog", "installer", "bootloader")

    def corpus_plus_todays_lesson(self):
        older = [lesson(f"L-{i:04d}", f"Note on the {subj}",
                        f"It has to be done, and it is the {subj} that was not the one for it.",
                        tags=[subj], created="2026-01-01")
                 for i, subj in enumerate(self.SUBJECTS, start=1)]
        todays = lesson("L-0017", "Name the topic from the client, not the message",
                        "A message naming the client is routed on its own topic.",
                        tags=["topic", "routing"], created="2026-11-30")
        return older, todays

    def test_the_older_lessons_pinned_the_ceiling_on_function_words_alone(self):
        """The precondition of the failure, pinned so the test below cannot pass vacuously."""
        older, _ = self.corpus_plus_todays_lesson()
        ctx = core.build_recall_context(self.cfg, query=self.PROMPT)
        raw_overlap = core._tokens(self.PROMPT) & core._tokens(older[0]["lesson"])
        self.assertGreaterEqual(len(raw_overlap), 4,
                                "fixture no longer reproduces a ceiling tie on function words")
        self.assertEqual(core.score(self.cfg, older[0], ctx)[0], 0.0,
                         "an unrelated lesson still scores on this prompt")

    def test_a_lesson_added_today_is_recalled_for_its_own_topic(self):
        older, todays = self.corpus_plus_todays_lesson()
        self.store(older + [todays])
        ranked = self.recall(self.PROMPT)
        self.assertIn("L-0017", self.ids(ranked),
                      "the newest lesson was crowded out by sixteen lower-id ones")
        self.assertEqual(self.ids(ranked)[0], "L-0017",
                         "the newest, best-matching lesson did not come first")

    def test_the_same_corpus_without_the_new_lesson_does_not_pretend_to_match_it(self):
        older, _ = self.corpus_plus_todays_lesson()
        self.store(older)
        self.assertEqual(self.ids(self.recall(self.PROMPT)), [],
                         "sixteen unrelated lessons were injected for a routing prompt")


class TheTagsAxisFiresFromAPlainPrompt(RecallWorld):
    """The documented "primary recall signal" must be reachable from a bare prompt, not only
    from an explicit `--tags`."""

    TAGGED = lesson("L-0001", "Take the thumbnail through the host API",
                    "Ask the host for the frame rather than scraping the window.",
                    tags=["hyper-v", "thumbnail"])

    # The same lesson filed with a high id, behind six unrelated lower-id lessons that share
    # only function words with the prompt. Tagged for the prompt's actual subject and nothing
    # else: if the tags axis is dark, the only thing left to rank it on is function words, and
    # six lower ids beat it.
    WELL_TAGGED = lesson("L-0009", "Take the thumbnail through the host API",
                         "Ask the host for the frame rather than scraping a window.",
                         tags=["hyper-v", "thumbnail"], created="2026-11-30")
    PROMPT = "Could you take a thumbnail of the Hyper-V machine, if it is the one that was started?"

    def noise(self):
        return [lesson(f"L-{i:04d}", f"Unrelated note {i}",
                       f"It is the one that was not done, and it has to be the {subj}.",
                       tags=[subj], created="2026-01-01")
                for i, subj in enumerate(("ledger", "invoice", "payroll", "shipment",
                                          "contract", "forecast"), start=1)]

    def test_a_well_tagged_lesson_outranks_lower_id_noise_from_a_bare_prompt(self):
        """The failure this class is named for, end to end through the hook's own call."""
        self.store(self.noise() + [self.WELL_TAGGED])
        ranked = self.recall(self.PROMPT)
        self.assertIn("L-0009", self.ids(ranked),
                      "the correctly tagged lesson lost to six lower-id unrelated ones")
        self.assertEqual(self.ids(ranked)[0], "L-0009",
                         f"the tags axis did not decide the ranking: {ranked}")
        self.assertTrue(any(w.startswith("tags:") for w in self.why(ranked)),
                        f"it ranked first, but not on the tags axis: {self.why(ranked)}")

    def test_the_noise_is_not_injected_alongside_it(self):
        self.store(self.noise() + [self.WELL_TAGGED])
        self.assertEqual(self.ids(self.recall(self.PROMPT)), ["L-0009"])

    def test_a_tag_outside_cfg_vocab_is_harvested_from_the_store(self):
        self.store([self.TAGGED])
        self.assertNotIn("hyper-v", [v.lower() for v in self.cfg.vocab],
                         "fixture assumes this tag is off the shipped vocabulary")
        ctx = core.build_recall_context(self.cfg, query="grab a Hyper-V thumbnail", repo=self.repo)
        self.assertIn("hyper-v", [t.lower() for t in ctx.get("tags") or []],
                      "the store's own tag was not extractable from the prompt")
        ranked = self.recall("grab a Hyper-V thumbnail")
        self.assertEqual(self.ids(ranked), ["L-0001"])
        self.assertTrue(any(w.startswith("tags:") for w in self.why(ranked)),
                        f"scored, but not on the tags axis: {self.why(ranked)}")

    def test_without_a_repo_the_vocabulary_is_still_just_cfg_vocab(self):
        """The harvest is opt-in per call, so a caller that passes no repo is unchanged."""
        ctx = core.build_recall_context(self.cfg, query="grab a Hyper-V thumbnail")
        self.assertEqual(ctx.get("tags"), [])

    def test_store_vocab_keeps_cfg_vocab_and_adds_active_tags_only(self):
        retired = lesson("L-0002", "Retired", "No longer true.", tags=["retired-only-tag"])
        retired["status"] = "retired"
        vocab = core.store_vocab(self.cfg, [self.TAGGED, retired])
        self.assertTrue(set(self.cfg.vocab).issubset(set(vocab)))
        self.assertIn("hyper-v", vocab)
        self.assertNotIn("retired-only-tag", vocab)

    def test_a_short_tag_does_not_match_inside_an_unrelated_word(self):
        """Why the matcher is word-boundary and not substring.

        The damage scales with the vocabulary: short entries match inside unrelated words, which
        a vocabulary of long compound nouns hides and a real store's tags expose immediately.
        Harvesting tags without this would trade one noise source for another."""
        for entry, decoy in (("esp", "respond especially to it"),
                             ("rea", "the area of the screen"),
                             ("git", "a legitimate request"),
                             ("nav", "navigate to the dialog"),
                             ("vm", "the vmware appliance")):
            self.assertFalse(core.vocab_hit(entry, decoy),
                             f"{entry!r} matched inside {decoy!r}")

    def test_the_same_tags_still_match_as_whole_words(self):
        for entry, text in (("esp", "mount the esp partition"),
                            ("rea", "run rea over the binary"),
                            ("git", "use git to commit"),
                            ("vm", "check the vm")):
            self.assertTrue(core.vocab_hit(entry, text), f"{entry!r} missed in {text!r}")

    def test_a_hyphenated_tag_also_matches_its_spaced_form(self):
        self.assertTrue(core.vocab_hit("hyper-v", "enable hyper v on the host"))
        self.assertTrue(core.vocab_hit("hyper-v", "the hyper-v host"))
        self.assertFalse(core.vocab_hit("hyper-v", "a hypervisor"))

    def test_a_short_tag_harvested_from_the_store_does_not_fire_on_a_decoy(self):
        """End to end: the boundary rule holds through the harvest, not just in the helper."""
        tagged = lesson("L-0001", "Mount the ESP by volume GUID",
                        "Address the partition by its volume GUID path.", tags=["esp", "rea"])
        self.store([tagged])
        self.assertEqual(self.ids(self.recall("respond especially to the area of the screen")), [])
        self.assertEqual(self.ids(self.recall("mount the esp partition")), ["L-0001"])

    def test_an_unreadable_store_falls_back_instead_of_failing_recall(self):
        ctx = core.build_recall_context(self.cfg, query="grab a Hyper-V thumbnail",
                                        repo=self.repo / "does-not-exist")
        self.assertEqual(ctx["query"], "grab a Hyper-V thumbnail")


class ARelevantLessonIsStillRecalled(RecallWorld):
    """The regression guard: selectivity must not become silence."""

    RELEVANT = lesson("L-0004", "Pin the idempotency contract at intake",
                      "Decide the idempotency key for a new POST before it is built.",
                      tags=["idempotency", "replay"])
    IRRELEVANT = lesson("L-0001", "Quote the Windows path",
                        "A trailing backslash inside quotes eats the closing quote.",
                        tags=["powershell"])

    def test_the_relevant_lesson_is_recalled_and_the_irrelevant_one_is_not(self):
        self.store([self.IRRELEVANT, self.RELEVANT])
        ranked = self.recall("adding a new POST endpoint — what about idempotency on replay?")
        self.assertEqual(self.ids(ranked), ["L-0004"],
                         "either the relevant lesson was dropped or the irrelevant one rode along")

    def test_it_is_recalled_on_the_tags_axis_with_a_reason_shown(self):
        self.store([self.RELEVANT])
        ranked = self.recall("idempotency on replay")
        self.assertTrue(any(w.startswith("tags:") for w in self.why(ranked)), self.why(ranked))
        self.assertGreater(self.score_of(ranked), self.cfg.recall_min_score)

    def test_an_explicit_tags_recall_still_works_unchanged(self):
        """The CLI path the skill documents as the strongest signal is untouched."""
        self.store([self.IRRELEVANT, self.RELEVANT])
        ranked = mn.recall(None, repo=self.repo, config=self.cfg, tags="idempotency")
        self.assertEqual([r["id"] for r in ranked], ["L-0004"])

    def test_the_digest_the_hook_injects_names_the_reason_it_matched(self):
        self.store([self.RELEVANT])
        text = mn.recall("idempotency on replay", repo=self.repo, config=self.cfg, as_text=True)
        self.assertIn("L-0004", text)
        self.assertIn("matched:", text)

    def test_the_hook_digest_is_empty_rather_than_padded_when_nothing_matches(self):
        self.store([self.IRRELEVANT])
        text = mn.recall("idempotency on replay", repo=self.repo, config=self.cfg, as_text=True)
        self.assertIn("no reflexion lessons matched", text)
        self.assertNotIn("L-0001", text)


if __name__ == "__main__":
    unittest.main()
