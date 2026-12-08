"""Outbound approvals: exact calls, one-use consumption, refusals it can read, and no walls.

Ceryce's report, 2026-12-08 (paraphrased): with her typed approval, in an IDE host whose session
gave the agent no question tool, the hook refused a published-branch rebase anyway, so Stage 0
could never reach FRESH. A guardrail the person cannot satisfy from the session they are in is a
wall. The hook now refuses only what it can read and lets the rest through with one note.
"""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "zethus_approval", ROOT / "zethus/com.github.copilot/hooks/approval_guard.py")
guard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guard)


class ApprovalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name)
        self.git("init", "-q")
        self.git("-c", "user.name=alice", "-c", "user.email=alice@example.com",
                 "commit", "--allow-empty", "-qm", "initial")
        branch = self.git("symbolic-ref", "--short", "HEAD").stdout.decode().strip()
        self.remote_ref = "refs/remotes/origin/" + branch
        self.git("update-ref", self.remote_ref, "HEAD")
        self.base = {"sessionId": uuid.uuid4().hex, "cwd": str(self.repo)}
        self.addCleanup(lambda: guard.state_path(self.base).unlink(missing_ok=True))
        self.addCleanup(lambda: guard.host_path(self.base).unlink(missing_ok=True))

    def readable(self, base=None):
        """A session whose host has already delivered a picker answer the hook could read."""
        base = base or self.base
        guard.note_host(base, readable=True)
        self.addCleanup(lambda: guard.host_path(base).unlink(missing_ok=True))

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, capture_output=True, check=True)

    def event(self, command="git push origin HEAD:refs/heads/feature/example"):
        return dict(self.base, toolName="powershell", toolArgs={"command": command})

    def approve(self, event, answer=None, result_type="success"):
        proposed = {k: event[k] for k in ("toolName", "toolArgs")}
        question = dict(self.base, toolName="ask_user", toolArgs={
            "question": "Evidence and gates. " + guard.MARKER + json.dumps(proposed),
            "choices": [guard.action(event["toolName"], event["toolArgs"]), "Hold"]})
        self.assertEqual(guard.handle(question, "pre"), {})
        question["toolResult"] = {"resultType": result_type,
            "textResultForLlm": answer if answer is not None else guard.action(event["toolName"], event["toolArgs"])}
        self.assertEqual(guard.handle(question, "post"), {})

    def denied(self, event):
        self.assertEqual(guard.handle(event, "pre").get("permissionDecision"), "deny")

    def allowed(self, event):
        self.assertNotIn("permissionDecision", guard.handle(event, "pre"))

    def test_unapproved_variants_are_denied(self):
        self.readable()
        for command in ["git push", "git -C . push origin", 'git.exe push -f',
                        '& "C:/Users/alice/tools/git.exe" push origin', "git push --force-with-lease",
                        "git push origin +HEAD:main", "echo ok; git push origin", "git\npush origin",
                        "git push --mirror origin",
                        "gh --repo alice/example pr create --title example", '"gh" pr create',
                        "git rebase origin/develop"]:
            with self.subTest(command=command):
                self.denied(self.event(command))

    def test_one_answer_covers_one_push(self):
        event = self.event()
        self.approve(event)
        self.assertEqual(guard.handle(event, "pre"), {})
        self.denied(event)

    def test_one_question_cannot_cover_two_pushes(self):
        event = self.event("git push origin; git push other")
        self.approve(event)
        self.denied(event)

    def test_force_push_needs_force_answer(self):
        event = self.event("git push --force-with-lease=refs/heads/feature/example:" + "0" * 40
                           + " origin HEAD:refs/heads/feature/example")
        self.approve(event, "Push")
        self.denied(event)
        self.approve(event, "Force push")
        self.assertEqual(guard.handle(event, "pre"), {})

    def test_implicit_lease_and_plain_force_cannot_be_approved(self):
        for command in ("git push --force-with-lease origin HEAD:feature/example",
                        "git push --force origin HEAD:feature/example"):
            event = self.event(command)
            self.approve(event)
            self.denied(event)

    def test_approved_lease_does_not_overwrite_a_moved_remote(self):
        with tempfile.TemporaryDirectory() as folder:
            remote = Path(folder) / "origin.git"
            seed = Path(folder) / "seed"
            subprocess.run(["git", "init", "--bare", "-q", str(remote)], check=True)
            self.git("remote", "add", "origin", str(remote))
            self.git("push", "-q", "origin", "HEAD:refs/heads/feature/example")
            old = self.git("rev-parse", "HEAD").stdout.decode().strip()
            subprocess.run(["git", "clone", "-q", "-b", "feature/example", str(remote), str(seed)], check=True)
            subprocess.run(["git", "-c", "user.name=alice", "-c", "user.email=alice@example.com",
                            "commit", "--allow-empty", "-qm", "remote work"], cwd=seed, check=True)
            event = self.event("git push --force-with-lease=refs/heads/feature/example:" + old
                               + " origin HEAD:refs/heads/feature/example")
            self.approve(event)
            subprocess.run(["git", "push", "-q", "origin", "HEAD:refs/heads/feature/example"], cwd=seed, check=True)
            self.assertEqual(guard.handle(event, "pre"), {})
            pushed = subprocess.run(["git", "push", "--force-with-lease=refs/heads/feature/example:" + old,
                                     "origin", "HEAD:refs/heads/feature/example"], cwd=self.repo, capture_output=True)
            self.assertNotEqual(pushed.returncode, 0)
            actual = subprocess.check_output(["git", "--git-dir", str(remote), "rev-parse", "feature/example"])
            wanted = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=seed)
            self.assertEqual(actual, wanted)
            self.denied(event)

    def test_pr_and_rebase_need_their_own_answers(self):
        for command in ('gh pr create --base develop --title "Example"', 'git rebase origin/develop'):
            event = self.event(command)
            self.approve(event, "Push")
            self.denied(event)
            self.approve(event)
            self.assertEqual(guard.handle(event, "pre"), {})

    def test_simple_unpublished_rebase_needs_no_new_approval(self):
        self.readable()
        self.git("update-ref", "-d", self.remote_ref)
        self.assertEqual(guard.handle(self.event("git rebase origin/develop"), "pre"), {})
        self.denied(self.event("git rebase --update-refs origin/develop"))

    def test_changed_command_session_or_checkout_denied(self):
        original = self.event()
        self.readable(dict(self.base, sessionId="another"))
        for change in [{"toolArgs": {"command": "git push other HEAD:other"}},
                       {"sessionId": "another"}, {"cwd": str(self.repo / "other")}]:
            self.approve(original)
            self.denied(dict(original, **change))

    def test_changed_head_ref_remote_or_diff_denied(self):
        for change in (lambda: self.git("branch", "other"),
                       lambda: self.git("remote", "add", "origin", "https://example.com/repo"),
                       lambda: self.git("-c", "user.name=alice", "-c", "user.email=alice@example.com",
                                        "commit", "--allow-empty", "-qm", "next"),
                       lambda: (self.repo / "new.txt").write_text("new")):
            event = self.event()
            self.approve(event)
            change()
            self.denied(event)

    def test_body_file_change_invalidates_pr(self):
        body = self.repo / "body.md"
        body.write_text("first")
        event = self.event('gh pr create --base develop --title Example --body-file body.md')
        self.approve(event)
        body.write_text("changed")
        self.denied(event)

    def test_switching_branch_at_same_commit_invalidates_approval(self):
        self.git("branch", "other")
        event = self.event("git push")
        self.approve(event)
        self.git("checkout", "other")
        self.denied(event)

    def test_a_readable_hold_or_stale_approval_is_refused(self):
        event = self.event()
        for answer in ("Hold", "Hold (Recommended)", "Rebase"):
            self.approve(event, answer)
            self.denied(event)
        self.approve(event)
        with patch.object(guard.time, "time", return_value=guard.time.time() + guard.TTL + 1):
            self.denied(event)

    def test_an_unreadable_answer_lets_the_call_through_with_one_note(self):
        event = self.event("git rebase origin/develop")
        first = True
        for answer, kind in [("", "success"), ("Push", "failure"), ('{"answer":"Push"}', "success"),
                             ("yes, go ahead", "success")]:
            with self.subTest(answer=answer, kind=kind):
                self.approve(event, answer, kind)
                output = guard.handle(event, "pre")
                self.assertNotIn("permissionDecision", output)
                if first:
                    self.assertIn("chat-approval only", output["additionalContext"])
                    self.assertIn("explicit yes", output["hookSpecificOutput"]["additionalContext"])
                else:
                    self.assertEqual(output, {}, "the note is given once per session")
                first = False

    def test_no_question_tool_is_never_a_wall(self):
        """No question result ever reaches the hook: push, PR and published rebase all go through."""
        for command in ("git rebase origin/develop", "git push origin HEAD:refs/heads/feature/example",
                        'gh pr create --base develop --title "Example"'):
            with self.subTest(command=command):
                self.allowed(self.event(command))

    def test_a_host_with_readable_answers_still_needs_the_question(self):
        self.readable()
        self.denied(self.event())

    def test_an_unreadable_answer_is_allowed_even_where_answers_were_readable(self):
        self.readable()
        event = self.event()
        self.approve(event, "push it, thanks")  # free text this adapter can't read
        self.allowed(event)

    def test_unrelated_tools_and_forged_claim_do_not_approve(self):
        self.assertEqual(guard.handle(self.event("git status"), "pre"), {})
        self.assertEqual(guard.handle(dict(self.base, toolName="view", toolArgs={"path":"README.md"}), "pre"), {})
        self.assertEqual(guard.handle(dict(self.base, toolName="edit", toolArgs={"text":"git push origin"}), "pre"), {})
        self.assertEqual(guard.handle(dict(self.base, toolName="ask_user", toolArgs={"question":"Continue?"}), "post"), {})
        self.readable()
        self.denied(self.event())

    def test_snake_case_and_json_arguments(self):
        event = self.event()
        self.approve(event)
        snake = {"session_id": self.base["sessionId"], "cwd": self.base["cwd"],
                 "tool_name": event["toolName"], "tool_input": json.dumps(event["toolArgs"])}
        self.assertEqual(guard.handle(snake, "pre"), {})

    def test_broken_state_grants_nothing(self):
        self.readable()
        guard.state_path(self.base).write_text("broken")
        self.denied(self.event())

    def test_malformed_hook_input_is_not_a_wall(self):
        result = subprocess.run([sys.executable, str(ROOT / "zethus/com.github.copilot/hooks/approval_guard.py"), "pre"],
                                input="{broken", capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.strip(), "")
        self.assertNotIn("broken", result.stderr)

    def test_stale_published_branch_with_a_chat_yes_reaches_fresh(self):
        """The deadlock: Stage 0 needs FRESH, FRESH needs a rebase, the rebase needs approval.

        In a host with no question tool, the person's yes in chat is the approval. The hook lets the
        rebase and the leased force push through, and base-freshness then reports FRESH.
        """
        commit = ["-c", "user.name=alice", "-c", "user.email=alice@example.com", "commit", "--allow-empty", "-qm"]
        freshness = [sys.executable, str(ROOT / "zethus/scripts/base-freshness.py"), "--repo", str(self.repo),
                     "--base", "develop", "--log", "off"]
        with tempfile.TemporaryDirectory() as folder:
            remote, seed = Path(folder) / "origin.git", Path(folder) / "seed"
            subprocess.run(["git", "init", "--bare", "-q", str(remote)], check=True)
            self.git("update-ref", "-d", self.remote_ref)
            self.git("remote", "add", "origin", str(remote))
            self.git("push", "-q", "origin", "HEAD:refs/heads/develop")
            self.git("checkout", "-qb", "feature/example")
            self.git(*commit, "feature work")
            self.git("push", "-q", "-u", "origin", "feature/example")
            subprocess.run(["git", "clone", "-q", "-b", "develop", str(remote), str(seed)], check=True)
            subprocess.run(["git", *commit, "base moved"], cwd=seed, check=True)
            subprocess.run(["git", "push", "-q", "origin", "develop"], cwd=seed, check=True)
            stale = subprocess.run(freshness, capture_output=True, text=True)
            self.assertEqual(stale.returncode, 1, stale.stdout + stale.stderr)
            self.assertIn("STALE", stale.stdout)

            rebase = self.event("git rebase origin/develop")
            self.allowed(rebase)          # the person said yes in chat; no question tool to read
            self.git("-c", "user.name=alice", "-c", "user.email=alice@example.com", "rebase", "-q", "origin/develop")
            old = self.git("rev-parse", "origin/feature/example").stdout.decode().strip()
            push = self.event("git push --force-with-lease=refs/heads/feature/example:" + old
                              + " origin HEAD:refs/heads/feature/example")
            self.allowed(push)            # a second, separate yes in chat for the force push
            self.git("push", "-q", "--force-with-lease=refs/heads/feature/example:" + old,
                     "origin", "HEAD:refs/heads/feature/example")
            fresh = subprocess.run(freshness, capture_output=True, text=True)
            self.assertEqual(fresh.returncode, 0, fresh.stdout + fresh.stderr)
            self.assertIn("FRESH", fresh.stdout)

    def test_registration_in_both_layouts(self):
        for folder in ("com.github.copilot/hooks", "hooks"):
            hooks = json.loads((ROOT / "zethus" / folder / "hooks.json").read_text())["hooks"]
            for name in ("preToolUse", "postToolUse"):
                self.assertIn("approval_guard.py", hooks[name][0]["powershell"])

    def test_stop_guard_allows_real_approval_walls(self):
        spec = importlib.util.spec_from_file_location("approval_stop", ROOT / "zethus/com.github.copilot/hooks/stop_guard.py")
        stop = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(stop)
        for reason in ("waiting for approval to push", "waiting for force-push approval",
                       "waiting for the person's chat approval to rebase the published branch",
                       "waiting for approval to rebase the stale published branch", "waiting for PR creation approval",
                       "waiting for approval to push this phase after fixing the failing gate"):
            reply = "Stage 6 · Gates\nStopped at: approval wall\nNext: act after approval\nWhy: " + reason
            self.assertEqual(stop.refuse(self.base, reply), "")
            self.assertEqual(stop.remind(dict(self.base, lastAssistantMessage=reply)), "")


if __name__ == "__main__":
    unittest.main()
