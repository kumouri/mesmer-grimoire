"""A wall only the person (or an admin) can open is a stop, not a progress point.

Ceryce's report, 2026-11-30 (paraphrased): a Zethus turn reached a repository read it had no
permission for. It said so plainly and closed with a correct block -- stopped at Stage 7, next
action named, ``Why:`` saying both configured endpoints deny access with HTTP 403. The stop guard
refused it as a progress point and pushed the agent on, so the agent retried the one thing it had
just shown it could not fix.

Root cause: :func:`stop_guard.is_real_stop` accepted a ``Why:`` only when it contained one of
``WALLS`` (sign-off, approval, decision, question, citation, conflict, fetch, refusal, stuck,
merge...). "deny access with HTTP 403" contains none of them. ``HUMAN_ONLY_RE`` and the auth-refusal
words inside ``FETCH_CAUSE_RE`` already described exactly that wall, but were only consulted to
judge a hand-off or the cause of a failed fetch, never to recognise a stop.

The fix reuses those two patterns through :func:`stop_guard.names_human_only_wall`. These tests pin
the new case and every refusal that has to keep working, so widening what counts as a wall doesn't
re-open a door an earlier fix closed.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
KIT = REPO / "zethus"
GUARD = KIT / "com.github.copilot" / "hooks" / "stop_guard.py"
CANONICAL = KIT / "com.github.copilot" / "agents" / "zethus.agent.md"
MIRROR = KIT / "agents" / "zethus.agent.md"
RECORD = KIT / "docs" / "never-stop-silently.md"


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


guard = load("stop_guard_access_wall", GUARD)

STOP = ("Stage {stage} · {name} — step 1 of 2: {step}\n\n{extra}\n"
        "Stopped at: Stage {stage} · {name} — step 1\nNext: {next}\nWhy: {why}")


def reply(why: str, stage: int = 6, extra: str = "", name: str = "Gates") -> str:
    return STOP.format(stage=stage, name=name, step="local gates", next="Stage 7 · PR",
                       why=why, extra=extra)


# The reported turn, with generic names: a read permission only an admin can grant.
REPORTED = ("Stage 7 · PR — step 2 of 3: publish the phase branch\n\n"
            "I retried with a clean package cache and both endpoints answered the same way.\n\n"
            "Stopped at: Stage 7 · PR — waiting on <artifact repository> read access\n"
            "Next: Retry clean-cache resolution, then rerun freshness and gates and push.\n"
            "Why: Both configured prerelease endpoints deny access with HTTP 403.\n")


class GuardCase(unittest.TestCase):
    def setUp(self):
        self.sid = f"accesswall{os.getpid()}-{id(self)}"
        counter = guard.refusals_file({"sessionId": self.sid})
        counter.unlink(missing_ok=True)
        self.addCleanup(counter.unlink, missing_ok=True)

    def refuse(self, text: str) -> str:
        """``refuse`` with a fresh counter, so the two-refusal cap can't mask a result."""
        guard.refusals_file({"sessionId": self.sid}).unlink(missing_ok=True)
        return guard.refuse({"sessionId": self.sid}, text)


class TheReportedStop(GuardCase):
    def test_the_reported_turn_is_a_real_stop_and_is_let_through(self):
        self.assertTrue(guard.is_zethus_turn(REPORTED))
        self.assertTrue(guard.is_real_stop(REPORTED))
        self.assertEqual(self.refuse(REPORTED), "")

    def test_it_was_refused_as_a_progress_point_before_the_fix(self):
        """The regression itself: with ``WALLS`` alone, that ``Why:`` matches nothing."""
        reason = guard.why_of(REPORTED)
        self.assertFalse(any(w in reason for w in guard.WALLS))
        self.assertTrue(guard.names_human_only_wall(reason))

    def test_the_prompt_mode_fallback_adds_no_reminder_either(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "t.jsonl"
            path.write_text(json.dumps({"type": "assistant.message",
                                        "data": {"content": REPORTED}}), encoding="utf-8")
            self.assertEqual(guard.remind({"transcriptPath": str(path)}), "")


class WhatCountsAsOnlyTheirs(GuardCase):
    def test_a_why_naming_something_only_they_can_give_is_a_stop(self):
        for why in ("both configured prerelease endpoints deny access with HTTP 403",
                    "the artifact repository returns 403 for this read; an admin has to grant it",
                    "read access to the upstream repository is forbidden to this identity",
                    "the registry refuses the request as unauthorized",
                    "the API denied the read; the token has insufficient permissions",
                    "the package feed needs a credential this machine doesn't hold",
                    "the publish endpoint needs a token only you can mint",
                    "the service is behind SSO and this session has no sign-in",
                    "the build host needs network access through the VPN",
                    "the signing step needs the hardware key in your possession",
                    "401 from the metadata endpoint on both tries"):
            self.assertTrue(guard.names_human_only_wall(why.lower()), why)
            self.assertEqual(self.refuse(reply(why)), "", why)

    def test_a_progress_report_is_still_not_a_wall(self):
        for why in ("Phase 1 is committed and the local gates are green",
                    "the tests pass and the phase is complete",
                    "I finished Phase 0 and pushed it"):
            self.assertFalse(guard.names_human_only_wall(why.lower()), why)
            out = self.refuse(reply(why))
            self.assertIn("ended at a progress point", json.loads(out)["reason"], why)

    def test_the_new_wall_reuses_the_patterns_that_already_described_it(self):
        """No third list: the helper is the hand-off pattern and the auth-refusal words."""
        self.assertTrue(guard.HUMAN_ONLY_RE.search("waiting on read access"))
        self.assertTrue(guard.AUTH_REFUSAL_RE.search("the endpoint returns 403"))
        self.assertTrue(guard.FETCH_CAUSE_RE.search("403 forbidden"))
        self.assertTrue(guard.names_human_only_wall("403 forbidden"))


class EveryOldRefusalStillRefuses(GuardCase):
    def test_a_hand_off_of_work_the_agent_can_do(self):
        for why in ("waiting on you to run npm install, then I'll re-run the gates",
                    "please re-run the build on your machine",
                    "the person needs to regenerate the lockfile",
                    "over to you to fix the lint findings"):
            out = self.refuse(reply(why))
            self.assertTrue(out, why)
            self.assertIn("hands the person a job you can do with your own tools",
                          json.loads(out)["reason"], why)

    def test_a_bare_failed_fetch_that_names_no_cause(self):
        out = self.refuse(reply("base-freshness gave no answer: the fetch failed", stage=0))
        self.assertTrue(out)
        self.assertIn("a failed fetch is yours to diagnose", json.loads(out)["reason"])

    def test_a_stale_base_handed_back(self):
        out = self.refuse(reply("the branch is 12 commits behind origin/develop and needs a rebase",
                                stage=3))
        self.assertTrue(out)
        self.assertIn("a stale base is not a stop", json.loads(out)["reason"])

    def test_an_ask_about_a_pre_existing_gate_failure(self):
        out = self.refuse(reply("the quality gate was already red on the base",
                                stage=3,
                                extra="Checkstyle fails on 14 files that are pre-existing on the "
                                      "base and unrelated to this change. May I skip them?\n"))
        self.assertTrue(out)
        self.assertIn("already on the base is Phase -1's to fix", json.loads(out)["reason"])

    def test_an_ask_to_move_a_gate_fix_into_the_phase(self):
        out = self.refuse(reply("waiting for your decision on the gate findings",
                                stage=4,
                                extra="The quality gate reports 9 findings. Ok to move their "
                                      "remediation into this phase, or should I defer it?\n"))
        self.assertTrue(out)
        self.assertIn("don't ask leave to move a failing gate's remediation",
                      json.loads(out)["reason"])

    def test_a_done_stop_over_red_ci(self):
        out = self.refuse(reply("the goal is complete; no further phase", stage=7,
                                extra="PR #12 is open. CI is red on the lint job.\n"))
        self.assertTrue(out)
        self.assertIn("the change isn't done while CI is red", json.loads(out)["reason"])

    def test_a_background_wait_with_no_duration(self):
        out = self.refuse(reply("waiting on the background install to finish", stage=3))
        self.assertTrue(out)
        self.assertIn("running in the background is not a stop", json.loads(out)["reason"])
        self.assertEqual(self.refuse(reply("the install is still running in the background",
                                           stage=3,
                                           extra="I waited 30 minutes on its output read.\n")), "")

    def test_an_access_wall_does_not_excuse_those_asks(self):
        """A ``Why:`` naming access can't be used to smuggle a refused ask past the guard."""
        why = "the scanner also needs read access to the quality server"
        text = reply(why, stage=4,
                     extra="Sonar fails with 9 findings that were already red on the base and are "
                           "unrelated to this change. May I skip them for now?\n")
        self.assertTrue(guard.is_real_stop(text))      # the Why names a wall
        out = self.refuse(text)                        # and the ask is refused anyway
        self.assertTrue(out)
        self.assertIn("already on the base is Phase -1's to fix", json.loads(out)["reason"])


class TheWrittenRules(unittest.TestCase):
    def test_both_agent_copies_list_the_wall(self):
        for path in (CANONICAL, MIRROR):
            text = path.read_text(encoding="utf-8")
            self.assertIn("an admin can grant", text, path.name)
            self.assertIn("401/403", text, path.name)

    def test_the_mirror_is_generated_not_edited_by_hand(self):
        self.assertIn("Generated from com.github.copilot/agents/zethus.agent.md",
                      MIRROR.read_text(encoding="utf-8"))

    def test_the_decision_record_carries_the_recurrence(self):
        text = RECORD.read_text(encoding="utf-8")
        self.assertIn("2026-11-30", text)
        self.assertIn("names_human_only_wall", text)

    def test_the_hook_docstring_describes_the_new_wall(self):
        self.assertIn("names_human_only_wall", GUARD.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
