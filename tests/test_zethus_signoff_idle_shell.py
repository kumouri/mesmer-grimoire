"""A sign-off stop with nothing running is a stop, and a real background command is still a wait.

Ceryce's report, 2026-12-08 (paraphrased): after a rebase and a freshness check, a Copilot session
ended its turn at Stage 1 to wait for her sign-off, with no command running. The stop guard refused
it as a background wait ("a command running in the background is not a stop"), and the agent went
listing shell sessions instead of answering her. The guard had judged "background" from the reply's
words alone, and read the sign-off only off ASCII words on the ``Why:`` line. Transcript rows follow
the Copilot CLI's ``events.jsonl`` (1.0.110-1).
"""
from __future__ import annotations

import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
GUARD = REPO / "zethus" / "com.github.copilot" / "hooks" / "stop_guard.py"

spec = importlib.util.spec_from_file_location("stop_guard_signoff_idle", GUARD)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)

# The model's non-breaking hyphen (U+2011), as GPT models write "sign-off".
NB = "‑"
SIGNOFF = ("Stage 1 · Research — complete\n\n"
           "Facts table written. The branch was rebased; base-freshness ran in shellId: 3 and "
           "reported FRESH.\n\n"
           "Stopped at: Stage 1 · Research — facts table ready\n"
           "Next: Stage 2 · Spec\n"
           f"Why: Stage 1 ends at your sign{NB}off on the facts table")
SIGNOFF_ON_STOPPED_LINE = ("Stage 1 · Research — complete\n\n"
                           "The freshness check ran in a background shell and finished: FRESH.\n\n"
                           "Stopped at: Stage 1 · Research — sign-off requested\n"
                           "Next: Stage 2 · Spec\n"
                           "Why: the facts table decides what the spec covers")
WAITING = ("Stage 3 · Implement — Phase 0, step 2 of 4\n\n"
           "The build is running in the background.\n\n"
           "Stopped at: Stage 3 · Implement — step 2 of 4\n"
           "Next: Stage 3 · Implement — step 3, run the tests\n"
           "Why: waiting for the background build to finish")
PROGRESS = ("Stage 3 · Implement — Phase 0 committed\n\n"
            "The build ran in a background shell (shellId: 5) and passed.\n\n"
            "Stopped at: Stage 3 · Implement — Phase 0 committed\n"
            "Next: Phase 1\n"
            "Why: phase 0 is committed and green")


def shell(call: str, sid: str, content: str) -> list[dict]:
    return [{"type": "tool.execution_start",
             "data": {"toolCallId": call, "toolName": "powershell",
                      "arguments": {"command": "git status", "mode": "sync", "initial_wait": 30}}},
            {"type": "tool.execution_complete",
             "data": {"toolCallId": call, "success": True,
                      "result": {"content": content, "structuredContent": {"shellId": sid}}}}]


FINISHED = [*shell("c1", "2", "Successfully rebased.\n<shellId: 2 completed with exit code 0>"),
            *shell("c2", "3", "FRESH\n<shellId: 3 completed with exit code 0>")]
LATE_FINISH = [*shell("c3", "5", "<command with shellId: 5 is still running after 30 seconds. You will be "
                                 "automatically notified when it completes.>"),
               {"type": "system.notification",
                "data": {"content": "<system_notification>\nShell command \"Build\" (shellId: 5) has "
                                    "completed successfully.\n</system_notification>",
                         "kind": {"type": "shell_completed", "shellId": "5", "exitCode": 0}}}]
STILL_RUNNING = shell("c4", "7", "<command with shellId: 7 is still running after 30 seconds. You will be "
                                 "automatically notified when it completes.>")


class SignOffWithAnIdleShell(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.sid = f"s{os.getpid()}-{id(self)}"
        counter = guard.refusals_file({"sessionId": self.sid})
        counter.unlink(missing_ok=True)
        self.addCleanup(counter.unlink, missing_ok=True)

    def event(self, reply: str, shells: list[dict]) -> dict:
        rows = [{"type": "user.message", "data": {"content": "go"}}, *shells,
                {"type": "assistant.message", "data": {"content": reply}}]
        path = Path(self.tmp.name) / "events.jsonl"
        path.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
        return {"sessionId": self.sid, "transcriptPath": str(path)}

    def test_the_reported_stop_is_let_through(self):
        """The case reported: sign-off with a non-breaking hyphen, every shell finished."""
        ev = self.event(SIGNOFF, FINISHED)
        self.assertEqual(guard.shell_states(ev), (True, set()))
        self.assertEqual(guard.refuse(ev, guard.last_reply(ev)), "")
        self.assertEqual(guard.remind(ev), "")

    def test_a_sign_off_named_on_the_stopped_at_line_is_a_stop(self):
        ev = self.event(SIGNOFF_ON_STOPPED_LINE, FINISHED)
        self.assertTrue(guard.stop_rule(SIGNOFF_ON_STOPPED_LINE).startswith("sign-off:"))
        self.assertEqual(guard.refuse(ev, SIGNOFF_ON_STOPPED_LINE), "")

    def test_a_shell_that_finished_after_the_wait_is_not_running(self):
        ev = self.event(SIGNOFF, LATE_FINISH)
        self.assertEqual(guard.shell_states(ev), (True, set()))
        self.assertEqual(guard.refuse(ev, SIGNOFF), "")

    def test_a_sign_off_stop_is_let_through_even_while_a_shell_runs(self):
        """A real wall is a stop whatever runs beside it."""
        ev = self.event(SIGNOFF, STILL_RUNNING)
        self.assertEqual(guard.refuse(ev, SIGNOFF), "")

    def test_a_real_background_command_is_still_refused(self):
        ev = self.event(WAITING, STILL_RUNNING)
        self.assertEqual(guard.shell_states(ev), (True, {"7"}))
        out = json.loads(guard.refuse(ev, WAITING))
        self.assertEqual(out["decision"], "block")
        self.assertIn("a command running in the background is not a stop", out["reason"])
        self.assertIn("resume the wait", json.loads(guard.remind(ev))["additionalContext"])

    def test_background_words_with_nothing_running_are_not_a_background_wait(self):
        """A progress point that mentions a finished shell is refused as a progress point."""
        ev = self.event(PROGRESS, LATE_FINISH)
        out = json.loads(guard.refuse(ev, PROGRESS))
        self.assertIn("progress point", out["reason"])
        self.assertNotIn("background", out["reason"])
        self.assertNotIn("resume the wait", json.loads(guard.remind(ev))["additionalContext"])

    def test_a_progress_point_is_still_refused_however_it_is_typed(self):
        reply = PROGRESS.replace("-", NB)
        self.assertFalse(guard.is_real_stop(guard.normalise(reply)))
        self.assertTrue(guard.refuse(self.event(reply, FINISHED), reply))


if __name__ == "__main__":
    unittest.main()
