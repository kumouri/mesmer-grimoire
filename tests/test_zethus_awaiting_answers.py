"""A stop that waits on the person's answers, with the questions listed, is a stop.

Ceryce's report, 2026-12-03 (paraphrased, names invented): a Zethus research turn ended by listing
five numbered questions only she could answer -- which deliverable she wanted, whether two services
were already running and at which local URLs, whether the proposed request flow matched her intent,
whether it could create and keep synthetic records in a shared environment, and which approved auth
source to use. It closed with a block whose ``Stopped at:`` said it was awaiting her scope,
retention, endpoint and auth decisions, whose ``Next:`` began "Apply your answers", and whose
``Why:`` said the outstanding choices decide the shared-environment writes. The stop guard refused
it as a progress point and told the agent to "apply your answers" now.

Root cause: :func:`stop_guard.is_real_stop` judged the stop on the ``Why:`` line alone. "The
outstanding choices determine ..." names no word in ``WALLS`` ("choices" is not "decision", "answer"
or "question") and nothing only-the-person-can-give, and the ``Stopped at:`` line that did say what
was awaited was never read. The fix (:func:`stop_guard.awaits_persons_answers`) reads the
``Stopped at:`` and ``Next:`` lines for the person's answers or decisions as the blocker, and counts
it a stop only when the reply also lists the questions. These tests pin the reported shape, its
formatting variants, the near misses on both sides, and the run log that says which rule fired.
"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
KIT = REPO / "zethus"
GUARD = KIT / "com.github.copilot" / "hooks" / "stop_guard.py"
RECORD = KIT / "docs" / "never-stop-silently.md"


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


guard = load("stop_guard_awaiting_answers", GUARD)

QUESTIONS = (
    "1. Which deliverable do you want: a one-off smoke test, or persistent automation with a spec?\n"
    "2. Are service A and service B already running locally, and at which local URLs?\n"
    "3. Does the proposed flow (A takes the request, calls B, B writes the record) match your "
    "intent?\n"
    "4. May I create synthetic test records in the staging env, and keep them afterwards?\n"
    "5. Which approved auth source or environment variable should the calls use?\n")

STOPPED = "Stopped at: Research — awaiting scope, data-retention, endpoint, and auth decisions."
NEXT = ("Next: Apply your answers, then run the smoke test—or, if you want persistent automation, "
        "draft the minimum spec first.")
WHY = ("Why: The outstanding choices determine the staging-env writes and how both services are "
       "exercised.")


def turn(header: str = "Stage 1 · Research — step 3 of 3: map the request flow",
         body: str = QUESTIONS, stopped: str = STOPPED, nxt: str = NEXT, why: str = WHY) -> str:
    return (f"{header}\n\nI read both services' route tables and the shared client. Before I can "
            f"exercise the flow, I need five answers only you can give:\n\n{body}\n"
            f"{stopped}\n{nxt}\n{why}\n")


REPORTED = turn()


class GuardCase(unittest.TestCase):
    def setUp(self):
        self.sid = f"awaiting{os.getpid()}-{id(self)}"
        counter = guard.refusals_file({"sessionId": self.sid})
        counter.unlink(missing_ok=True)
        self.addCleanup(counter.unlink, missing_ok=True)

    def refuse(self, text: str) -> str:
        """``refuse`` with a fresh counter, so the two-refusal cap can't mask a result."""
        guard.refusals_file({"sessionId": self.sid}).unlink(missing_ok=True)
        return guard.refuse({"sessionId": self.sid}, text)

    def assertRefused(self, text: str, phrase: str, msg: str = "") -> None:
        out = self.refuse(text)
        self.assertTrue(out, msg or text)
        self.assertIn(phrase, json.loads(out)["reason"], msg or text)

    def remind(self, text: str) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "t.jsonl"
            path.write_text(json.dumps({"type": "assistant.message", "data": {"content": text}}),
                            encoding="utf-8")
            return guard.remind({"transcriptPath": str(path)})


class TheReportedStop(GuardCase):
    def test_the_reported_turn_is_a_real_stop_and_is_let_through(self):
        self.assertTrue(guard.is_zethus_turn(REPORTED))
        self.assertTrue(guard.is_real_stop(REPORTED))
        self.assertEqual(self.refuse(REPORTED), "")

    def test_the_prompt_mode_fallback_adds_no_reminder_either(self):
        self.assertEqual(self.remind(REPORTED), "")

    def test_why_alone_names_no_wall_which_is_why_it_was_refused(self):
        """The regression itself: the ``Why:`` matches neither the wall words nor the human-only walls."""
        reason = guard.why_of(REPORTED)
        self.assertFalse(any(w in reason for w in guard.WALLS))
        self.assertFalse(guard.names_human_only_wall(reason))
        self.assertTrue(guard.awaits_persons_answers(REPORTED))
        self.assertTrue(guard.questions_listed(REPORTED))

    def test_the_rule_that_let_it_through_is_named(self):
        self.assertTrue(guard.stop_rule(REPORTED).startswith("awaits-answers"))

    def test_an_answering_your_question_header_too(self):
        text = turn(header="Answering your question — how service A reaches service B")
        self.assertEqual(self.refuse(text), "")


class FormattingDoesNotMatter(GuardCase):
    def test_bold_labels_colon_inside_or_outside(self):
        for fmt in ("**{k}:** {v}", "**{k}**: {v}", "__{k}:__ {v}"):
            lines = [fmt.format(k=k, v=v) for k, v in (
                ("Stopped at", STOPPED.split(": ", 1)[1]), ("Next", NEXT.split(": ", 1)[1]),
                ("Why", WHY.split(": ", 1)[1]))]
            text = turn(stopped=lines[0], nxt=lines[1], why=lines[2])
            self.assertEqual(self.refuse(text), "", fmt)

    def test_indented_bulleted_or_quoted_block(self):
        for prefix in ("  ", "- ", "* ", "> "):
            text = turn(stopped=prefix + STOPPED, nxt=prefix + NEXT, why=prefix + WHY)
            self.assertEqual(self.refuse(text), "", repr(prefix))

    def test_bulleted_or_bold_questions(self):
        for body in (QUESTIONS.replace("1. ", "- ").replace("2. ", "- "),
                     QUESTIONS.replace("1. ", "1) ").replace("2. ", "2) "),
                     "".join(f"**{line}**\n" for line in QUESTIONS.splitlines())):
            self.assertEqual(self.refuse(turn(body=body)), "", body)

    def test_a_numbered_decision_list_without_question_marks(self):
        body = ("Decisions needed from you:\n"
                "1. Deliverable: one-off smoke test, or persistent automation.\n"
                "2. Data retention: keep or delete the synthetic records in the staging env.\n")
        self.assertEqual(self.refuse(turn(body=body)), "")

    def test_other_ways_of_saying_it_waits_on_the_person(self):
        for stopped, nxt in (
                ("Stopped at: Research — waiting on your answers to the questions above",
                 "Next: run the smoke test"),
                ("Stopped at: Research — blocked on your choices for scope and retention",
                 "Next: run the smoke test"),
                ("Stopped at: Research — pending your decision on the auth source",
                 "Next: run the smoke test"),
                ("Stopped at: Stage 1 · Research — step 3 of 3",
                 "Next: once you answer, run the smoke test"),
                ("Stopped at: Stage 1 · Research — step 3 of 3",
                 "Next: apply your answers, then draft the minimum spec")):
            self.assertEqual(self.refuse(turn(stopped=stopped, nxt=nxt)), "", stopped + nxt)


class NearMissesStillRefuse(GuardCase):
    def test_next_run_the_tests_with_nothing_awaited(self):
        text = turn(stopped="Stopped at: Stage 4 · Tests — step 2 of 3",
                    nxt="Next: run the tests", why="Why: the new cases are written")
        self.assertFalse(guard.is_real_stop(text))
        self.assertRefused(text, "Next action: run the tests")

    def test_questions_in_the_body_but_the_stop_awaits_nothing(self):
        """Questions the agent asked itself, then a progress-report closing block."""
        text = turn(stopped="Stopped at: Research — the facts table is written",
                    nxt="Next: run the smoke test", why="Why: research is complete")
        self.assertRefused(text, "ended at a progress point")

    def test_awaiting_something_that_is_not_the_persons_answer(self):
        for stopped in ("Stopped at: Stage 6 · Gates — awaiting the test results",
                        "Stopped at: Stage 7 · PR — awaiting CI on the pull request",
                        "Stopped at: Stage 3 · Implement — pending the build output"):
            text = turn(stopped=stopped, nxt="Next: run the smoke test",
                        why="Why: the run takes a while")
            self.assertFalse(guard.awaits_persons_answers(text), stopped)
            self.assertTrue(self.refuse(text), stopped)

    def test_next_that_applies_the_agents_own_work(self):
        text = turn(stopped="Stopped at: Research — step 3 of 3",
                    nxt="Next: Apply the fix, then run the smoke test",
                    why="Why: the outstanding choices determine the writes")
        self.assertFalse(guard.awaits_persons_answers(text))
        self.assertRefused(text, "ended at a progress point")

    def test_awaiting_answers_with_no_questions_listed(self):
        """The agent must list what it waits on; the refusal says so, not "apply your answers"."""
        text = ("Stage 1 · Research — step 3 of 3: map the request flow\n\n"
                "I read both services' route tables and the shared client.\n\n"
                f"{STOPPED}\n{NEXT}\n{WHY}\n")
        self.assertFalse(guard.questions_listed(text))
        self.assertFalse(guard.is_real_stop(text))
        self.assertRefused(text, "list every question")
        self.assertIn("list every question", json.loads(self.remind(text))["additionalContext"])

    def test_a_hand_off_of_work_is_still_refused(self):
        text = turn(why="Why: once you run the migration I can seed the records")
        self.assertRefused(text, "hands the person a job you can do with your own tools")

    def test_a_gate_fix_ask_is_still_refused(self):
        text = turn(header="Stage 4 · Tests — step 2 of 3: integration cases",
                    body="1. The lint gate reports 9 findings. Ok to move their fix into this "
                         "phase?\n",
                    stopped="Stopped at: Stage 4 — awaiting your decision on the lint findings",
                    why="Why: the outstanding choices decide the phase")
        self.assertRefused(text, "don't ask leave to move a failing gate's remediation")

    def test_a_stale_base_handed_back_is_still_refused(self):
        text = turn(header="Stage 3 · Implement — step 1 of 4",
                    why="Why: the branch is 12 commits behind origin/develop and needs a rebase")
        self.assertRefused(text, "a stale base is not a stop")


class TheRunLog(unittest.TestCase):
    """Log first: every hook run records which rule decided it and the lines it read."""

    def run_hook(self, mode: str, event: dict, log: str) -> str:
        buf = io.StringIO()
        with mock.patch.dict(os.environ, {"ZETHUS_STOP_GUARD_LOG": log}), \
                mock.patch.object(sys, "stdin", io.StringIO(json.dumps(event))), redirect_stdout(buf):
            self.assertEqual(guard.main(["stop_guard.py", mode]), 0)
        return buf.getvalue()

    def test_each_run_logs_its_verdict_rule_and_the_closing_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "logs" / "stop-guard.log"
            sid = f"runlog{os.getpid()}"
            self.addCleanup(guard.refusals_file({"sessionId": sid}).unlink, missing_ok=True)
            guard.refusals_file({"sessionId": sid}).unlink(missing_ok=True)
            self.assertEqual(self.run_hook("stop", {"sessionId": sid,
                                                    "lastAssistantMessage": REPORTED}, str(log)), "")
            progress = turn(stopped="Stopped at: Stage 4 · Tests", nxt="Next: run the tests",
                            why="Why: the cases are written")
            self.assertTrue(self.run_hook("stop", {"sessionId": sid,
                                                   "lastAssistantMessage": progress}, str(log)))
            self.run_hook("stop", {"sessionId": sid, "lastAssistantMessage": "hello"}, str(log))
            rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([r["verdict"] for r in rows], ["allow", "refuse", "allow"])
        self.assertTrue(rows[0]["rule"].startswith("stop:awaits-answers"), rows[0])
        self.assertIn("awaiting scope", rows[0]["stopped_at"])
        self.assertEqual(rows[1]["rule"], "refuse:progress-point")
        self.assertEqual(rows[1]["next"], "run the tests")
        self.assertEqual(rows[2]["rule"], "allow:not-a-zethus-turn")
        for row in rows:
            self.assertEqual(row["mode"], "stop")
            self.assertIn("ts", row)

    def test_off_writes_nothing_and_an_unwritable_path_never_breaks_the_hook(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.run_hook("prompt", {"prompt": "hi"}, "off")
            self.assertEqual(list(Path(tmp).iterdir()), [])
            blocker = Path(tmp) / "file"
            blocker.write_text("x", encoding="utf-8")
            self.assertEqual(self.run_hook("prompt", {"prompt": "hi"}, str(blocker / "sub" / "x.log")),
                             "")


class TheWrittenRecord(unittest.TestCase):
    def test_the_decision_record_carries_the_recurrence(self):
        text = RECORD.read_text(encoding="utf-8")
        self.assertIn("2026-12-03", text)
        self.assertIn("awaits_persons_answers", text)
        self.assertIn("ZETHUS_STOP_GUARD_LOG", text)


if __name__ == "__main__":
    unittest.main()
