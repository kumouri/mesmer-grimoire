"""The approval guard holds a real push, force push, PR creation or rebase, and nothing that only
mentions one: a Jira or Confluence write, or any other shell argument, whose text contains
``git push``. The guard reads each shell call at its command positions (see ``shell_label``).
"""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "zethus_approval_scope", ROOT / "zethus/com.github.copilot/hooks/approval_guard.py")
guard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guard)


def shell(command: str, **extra) -> dict:
    return {"toolName": "powershell", "toolArgs": {"command": command, **extra}}


class WritesThatOnlyMentionAPush(unittest.TestCase):
    def test_a_jira_or_confluence_body_that_names_a_push_is_not_held(self):
        bodies = [
            'jira comment add KEY --body "run git push later"',
            'jira issue comment KEY "Next step: git push the branch"',
            'confluence page create --space X --body "gh pr create is the next step"',
            'confluence page update 12 --body "after git rebase, git push"',
            "jira comment add KEY --body 'use git push --force-with-lease'",
            'curl -d "git push origin main" https://tracker.example/api',
            "echo 'git push' > notes.txt",
            'git commit -m "fix; git push later"',
            'git commit -m "explain: gh pr create"',
        ]
        for command in bodies:
            with self.subTest(command=command):
                event = shell(command)
                self.assertEqual(guard.action(event["toolName"], event["toolArgs"]), "")
                self.assertEqual(guard.handle(event, "pre"), {})

    def test_a_non_shell_tool_whose_argument_names_a_push_is_not_held(self):
        event = {"toolName": "mcp__jira__addComment",
                 "toolArgs": {"issueKey": "KEY", "body": "git push origin, then gh pr create"}}
        self.assertEqual(guard.action(event["toolName"], event["toolArgs"]), "")
        self.assertEqual(guard.handle(event, "pre"), {})

    def test_a_description_that_names_a_push_is_not_held(self):
        event = shell("git status", description="after the git push is approved")
        self.assertEqual(guard.action(event["toolName"], event["toolArgs"]), "")

    def test_a_push_inside_a_body_passed_to_a_wrapper_is_not_held(self):
        # The wrapper runs its own command; the quoted body is an argument, not a command.
        event = shell('jira comment add KEY --body "git push origin"')
        self.assertEqual(guard.action(event["toolName"], event["toolArgs"]), "")


class RealOutboundCallsAreStillHeld(unittest.TestCase):
    def label(self, command: str, **extra) -> str:
        event = shell(command, **extra)
        return guard.action(event["toolName"], event["toolArgs"])

    def test_plain_and_chained_pushes_are_held(self):
        cases = {
            "git push origin feature/x": "Push",
            "git -C alpha push origin HEAD": "Push",
            "cd alpha; git push": "Push",
            "cd alpha && git push origin main": "Push",
            "Set-Location -Path alpha; git push": "Push",
            "git status && git push": "Push",
            "echo ok; git push origin": "Push",
            "if ($true) { git push }": "Push",
            "if true; then git push; fi": "Push",
            "echo $(git push)": "Push",
            "env GIT_TRACE=1 git push": "Push",
            "git.exe push origin": "Push",
            '"git" push origin': "Push",
            r"C:\tools\git.exe push origin": "Push",
            '& "C:/tools/git.exe" push origin': "Push",
            "git\npush origin": "Push",
            "cd alpha\ngit push": "Push",
        }
        for command, want in cases.items():
            with self.subTest(command=command):
                self.assertEqual(self.label(command), want)

    def test_wrapped_pushes_are_held(self):
        cases = {
            'bash -c "git push origin x"': "Push",
            'powershell -Command "git push origin x"': "Push",
            "powershell -Command git push origin x": "Push",
            "cmd /c git push": "Push",
            "Invoke-Expression 'git push origin'": "Push",
            "sudo git push": "Push",
        }
        for command, want in cases.items():
            with self.subTest(command=command):
                self.assertEqual(self.label(command), want)

    def test_force_push_pr_creation_and_rebase_are_held_with_their_own_label(self):
        self.assertEqual(self.label("git push --force-with-lease=refs/heads/x:" + "0" * 40 + " origin HEAD"),
                         "Force push")
        self.assertEqual(self.label("git push origin +main"), "Force push")
        self.assertEqual(self.label("git push --mirror origin"), "Force push")
        self.assertEqual(self.label("gh pr create --base develop --title x"), "Open PR")
        self.assertEqual(self.label('gh --repo o/r pr create --title "x"'), "Open PR")
        self.assertEqual(self.label("git rebase origin/develop"), "Rebase")

    def test_a_push_hidden_in_a_nested_quote_is_still_held(self):
        self.assertEqual(self.label("bash -c \"echo hi && bash -c 'git push origin x'\""), "Push")

    def test_unreadable_quoting_falls_back_to_the_whole_text_match(self):
        # An unclosed quote cannot be split into words, so the old whole-text match decides.
        self.assertEqual(self.label('git "unclosed push origin'), "Push")
        self.assertEqual(self.label('jira comment "unclosed git push'), "Push")


if __name__ == "__main__":
    unittest.main()
