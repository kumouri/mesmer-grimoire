"""The approval hook's readable answers, its event log and its off switch.

Ceryce's report, 2026-12-08 (paraphrased): in an IDE host, the Zethus agent could never satisfy its
own approval hook. Its ``tools:`` list left out the host's question tool, and even where a question
tool ran, the hook could not read the answer. These tests pin the second layer: the question tools
the agent lists, the VS Code answer shape (from VS Code's own source), a typed yes in chat answering
a proposal, a log of what each host really sends, and a switch to turn the guard off without
editing the plugin. The no-wall rule itself is in ``tests/test_zethus_approval.py``.
"""
import importlib.util
import json
import os
import re
import subprocess
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "zethus"
SPEC = importlib.util.spec_from_file_location(
    "zethus_approval_paths", KIT / "com.github.copilot/hooks/approval_guard.py")
guard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guard)
AGENTS = (KIT / "com.github.copilot/agents/zethus.agent.md", KIT / "agents/zethus.agent.md")


def tools_of(path: Path) -> list:
    line = next(x for x in path.read_text(encoding="utf-8").splitlines() if x.startswith("tools:"))
    return json.loads(line.split(":", 1)[1])


class Repo(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name)
        self.git("init", "-q")
        self.git("-c", "user.name=alice", "-c", "user.email=alice@example.com",
                 "commit", "--allow-empty", "-qm", "initial")
        branch = self.git("symbolic-ref", "--short", "HEAD").stdout.decode().strip()
        self.git("update-ref", "refs/remotes/origin/" + branch, "HEAD")
        self.base = {"sessionId": uuid.uuid4().hex, "cwd": str(self.repo)}
        self.addCleanup(lambda: guard.state_path(self.base).unlink(missing_ok=True))
        self.addCleanup(lambda: guard.host_path(self.base).unlink(missing_ok=True))

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, capture_output=True, check=True)

    def event(self, command="git rebase origin/develop"):
        return dict(self.base, toolName="powershell", toolArgs={"command": command})

    def decision(self, event):
        return guard.handle(event, "pre").get("permissionDecision")


class QuestionToolsAreListed(unittest.TestCase):
    def test_the_agent_lists_every_question_tool_the_hook_reads(self):
        """A profile that strips the question tool makes its own approval hook unsatisfiable."""
        for path in AGENTS:
            tools = tools_of(path)
            for name in sorted(guard.QUESTIONS):
                self.assertIn(name, tools, f"{path.relative_to(ROOT)} lacks question tool {name}")
            for needed in ("execute", "read", "edit", "search", "todo", "agent", "read_powershell"):
                self.assertIn(needed, tools, f"{path.relative_to(ROOT)} lacks {needed}")

    def test_host_names_from_their_sources(self):
        for name in ("ask_user", "vscode_askQuestions", "vscode/askQuestions", "ask_questions"):
            self.assertIn(name, guard.QUESTIONS)


class VsCodeAnswers(Repo):
    def ask(self, event, answer, tool="vscode_askQuestions", shape="toolResult"):
        proposed = {k: event[k] for k in ("toolName", "toolArgs")}
        question = dict(self.base, toolName=tool, toolArgs={"questions": [{
            "header": "Rebase", "question": "Rebase it? " + guard.MARKER + json.dumps(proposed),
            "options": [{"label": "Rebase", "recommended": True}, {"label": "Hold"}]}]})
        guard.handle(question, "pre")
        text = json.dumps({"answers": {"Rebase": answer}})
        if shape == "toolResult":
            question["toolResult"] = {"resultType": "success", "textResultForLlm": text}
        else:
            question["tool_response"] = text
        guard.handle(question, "post")

    def test_a_pick_approves_and_is_used_once(self):
        event = self.event()
        self.ask(event, {"selected": ["Rebase"], "freeText": None, "skipped": False})
        self.assertIsNone(self.decision(event))
        self.assertEqual(self.decision(event), "deny", "used once; the host's answers are readable now")

    def test_hold_dismissal_and_autopilot_refuse(self):
        event = self.event()
        autopilot = ("The user is not available to respond and will review your work later. "
                     "Work autonomously and make good decisions.")
        for answer in ({"selected": ["Hold"], "freeText": None, "skipped": False},
                       {"selected": [], "freeText": None, "skipped": True},
                       {"selected": [], "freeText": autopilot, "skipped": False}):
            with self.subTest(answer=answer):
                self.ask(event, answer)
                self.assertEqual(self.decision(event), "deny")

    def test_typed_yes_approves_and_local_harness_shape_reads(self):
        event = self.event()
        self.ask(event, {"selected": [], "freeText": "yes, rebase it", "skipped": False})
        self.assertIsNone(self.decision(event))
        self.ask(event, {"selected": ["Rebase (Recommended)"], "freeText": None, "skipped": False},
                 shape="tool_response")
        self.assertIsNone(self.decision(event))

    def test_intellij_tool_name_is_read(self):
        event = self.event()
        guard.note_host(self.base, readable=True)
        self.ask(event, {"selected": ["Hold"], "freeText": None, "skipped": False}, tool="ask_questions")
        self.assertEqual(self.decision(event), "deny")

    def test_a_stale_pick_is_refused(self):
        event = self.event()
        self.ask(event, {"selected": ["Rebase"], "freeText": None, "skipped": False})
        self.git("-c", "user.name=alice", "-c", "user.email=alice@example.com",
                 "commit", "--allow-empty", "-qm", "moved")
        self.assertEqual(self.decision(event), "deny")


class ChatReplies(Repo):
    def proposal(self, event):
        line = guard.MARKER + " " + json.dumps({k: event[k] for k in ("toolName", "toolArgs")})
        return ("Stage 0 · Research\nRebase feature/example onto origin/develop, rewriting 2 published "
                "commits.\n" + line)

    def reply(self, event, prompt, message=None):
        guard.handle(dict(self.base, prompt=prompt,
                          lastAssistantMessage=self.proposal(event) if message is None else message), "prompt")

    def test_a_typed_yes_mints_a_bound_one_use_approval(self):
        event = self.event()
        self.reply(event, "Yes, go ahead")
        self.assertIsNone(self.decision(event))
        self.assertEqual(self.decision(event), "deny", "used once; chat answers are readable here")

    def test_hold_refuses(self):
        event = self.event()
        for prompt in ("no", "hold it", "don't rebase yet"):
            with self.subTest(prompt=prompt):
                self.reply(event, prompt)
                self.assertEqual(self.decision(event), "deny")

    def test_a_stale_or_mismatched_chat_approval_is_refused(self):
        event = self.event()
        self.reply(event, "rebase")
        (self.repo / "new.txt").write_text("changed")
        self.assertEqual(self.decision(event), "deny")
        self.reply(event, "yes")
        self.assertEqual(self.decision(self.event("git rebase origin/main")), "deny")
        self.reply(event, "yes")
        with patch.object(guard.time, "time", return_value=guard.time.time() + guard.TTL + 1):
            self.assertEqual(self.decision(event), "deny")

    def test_an_unclear_reply_is_never_a_wall(self):
        guard.note_host(self.base, readable=True)
        event = self.event()
        self.reply(event, "sounds reasonable, but squash the fixups first")
        self.assertIsNone(self.decision(event))

    def test_a_question_back_answers_nothing(self):
        guard.note_host(self.base, readable=True)
        event = self.event()
        self.reply(event, "which commits does it rewrite?")
        self.assertEqual(self.decision(event), "deny")

    def test_no_message_or_two_proposals_mint_nothing(self):
        event = self.event()
        other = self.event("git push origin HEAD:refs/heads/feature/example")
        self.reply(event, "yes", message="")
        self.reply(event, "yes", message=self.proposal(event) + "\n" + self.proposal(other))
        self.assertFalse(guard.state_path(self.base).exists())
        output = guard.handle(event, "pre")
        self.assertNotIn("permissionDecision", output, "nothing readable arrived: chat-approval only")

    def test_readable_session_refusal_hands_over_the_marker_line(self):
        guard.note_host(self.base, readable=True)
        reason = guard.handle(self.event(), "pre")["permissionDecisionReason"]
        self.assertIn(guard.MARKER, reason)
        self.assertIn("in chat", reason)
        self.assertNotRegex(reason, re.compile(r"use a (?:different |new )?session", re.I))


class EventLogAndSwitch(Repo):
    def setUp(self):
        super().setUp()
        self.log = self.repo / "approval.log"
        env = patch.dict(os.environ, {guard.LOG_ENV: str(self.log), guard.OFF_ENV: ""})
        env.start()
        self.addCleanup(env.stop)
        home = patch.object(guard, "zethus_home", return_value=self.repo / "home")
        home.start()
        self.addCleanup(home.stop)

    def rows(self):
        return [json.loads(x) for x in self.log.read_text(encoding="utf-8").splitlines()]

    def test_every_event_is_logged_first_with_keys_and_no_secrets(self):
        secret = "ghp_" + "a" * 36
        event = dict(self.base, hookEventName="PreToolUse", toolName="powershell",
                     toolArgs={"command": f"git push https://alice:{secret}@example.com/repo HEAD",
                               "token": "hunter2"})
        guard.run(json.dumps(event), "pre")
        question = dict(self.base, toolName="ask_user", toolArgs={"question": "Continue?"},
                        toolResult={"resultType": "success", "textResultForLlm": "Push"})
        guard.run(json.dumps(question), "post")
        guard.run(json.dumps(dict(self.base, prompt="yes")), "prompt")
        guard.run("{broken", "pre")
        rows = self.rows()
        text = self.log.read_text(encoding="utf-8")
        self.assertNotIn(secret, text)
        self.assertNotIn("hunter2", text)
        self.assertEqual(rows[0]["hook"], "PreToolUse")
        self.assertEqual(rows[0]["tool"], "powershell")
        self.assertEqual(sorted(rows[0]["args"]), ["command", "token"])
        self.assertIn("decision", rows[1])
        self.assertEqual(rows[2]["tool"], "ask_user")
        self.assertIn("textResultForLlm", rows[2]["result"])
        self.assertEqual(rows[4]["prompt"], "yes")
        self.assertEqual(rows[-1]["event"], "unparseable")

    def test_log_off(self):
        with patch.dict(os.environ, {guard.LOG_ENV: "off"}):
            guard.run(json.dumps(self.event()), "pre")
        self.assertFalse(self.log.exists())

    def test_off_switch_by_env_or_file(self):
        guard.note_host(self.base, readable=True)
        raw = json.dumps(self.event())
        self.assertEqual(guard.run(raw, "pre")["permissionDecision"], "deny")
        with patch.dict(os.environ, {guard.OFF_ENV: "off"}):
            self.assertEqual(guard.run(raw, "pre"), {})
        sentinel = self.repo / "home" / "approval-guard.off"
        sentinel.parent.mkdir(parents=True)
        sentinel.write_text("")
        self.assertEqual(guard.run(raw, "pre"), {})
        self.assertEqual(self.rows()[-1]["decision"], "off")
        sentinel.unlink()
        self.assertEqual(guard.run(raw, "pre")["permissionDecision"], "deny")


class Registration(unittest.TestCase):
    def test_prompt_event_reaches_the_approval_guard_in_both_layouts(self):
        for folder in ("com.github.copilot/hooks", "hooks"):
            hooks = json.loads((KIT / folder / "hooks.json").read_text(encoding="utf-8"))["hooks"]
            commands = [entry["powershell"] for entry in hooks["userPromptSubmitted"]]
            self.assertTrue(any("approval_guard.py\" prompt" in c for c in commands), folder)
            self.assertTrue(any("stop_guard.py\" prompt" in c for c in commands), folder)


if __name__ == "__main__":
    unittest.main()
