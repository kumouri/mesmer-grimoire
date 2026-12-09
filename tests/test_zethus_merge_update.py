"""A stale branch is brought up to date by a merge from its base, and the person can skip that.

Ceryce's request, 2026-12-09 (paraphrased; ``zethus/docs/base-freshness-cadence.md``, amendment of
that date): Zethus should update a branch that is behind its base by merging the base in, never by
rebasing, unless the config explicitly says to rebase; and when she says to skip the update for
something quick, it should work on the branch as it stands. These tests pin both:

- **Merge by default.** A stale, published branch is updated with ``git merge origin/<base>``:
  nothing it had is rewritten, and a plain push (no force) publishes it. A config that says
  ``style: "rebase"`` (or ``"pr-later"``) and nothing about updating merges too. Only
  ``branchModel.update: "rebase"`` rebases, and it still does.
- **No approval for the merge.** The approval hook lets ``git merge`` into the working branch, and
  its ``--continue`` and ``--abort``, through in every command form its other tests cover, in a
  session whose answers it can read, where an unapproved push is refused. A push, a rebase, a PR
  creation and a merge chained to a push are still held, and the pass-through never matches a PR
  merge (``gh pr merge``), whose wall is the agent's rule that a person merges.
- **The skip.** ``base-freshness --as-is`` reports how far behind the branch is, in one line, and
  exits 0, at Stage 0 and at the pre-push checkpoint, even when the fetch fails. The agent files
  and skills say so, no refusal row remains, and the stop guard neither refuses nor reminds against
  a branch the person said to leave as it stands.
- **Diffs after a merge.** ``baseline-gates.py scope`` doesn't count the base's files as Phase -1's.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
KIT = REPO / "zethus"
CANONICAL = KIT / "com.github.copilot" / "agents" / "zethus.agent.md"
MIRROR = KIT / "agents" / "zethus.agent.md"
AGREEMENT = KIT / "copilot-instructions.md"
GATES = KIT / "skills" / "pre-push-gates" / "SKILL.md"
RECORD = KIT / "docs" / "base-freshness-cadence.md"
AMENDMENT = "## Amendment, 2026-12-09: merge the base in, and skip the update when asked"


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod                     # a dataclass looks its module up while it is built
    spec.loader.exec_module(mod)
    return mod


fresh = load("base_freshness_merge_update", KIT / "scripts" / "base-freshness.py")
approval = load("approval_guard_merge_update", KIT / "com.github.copilot" / "hooks" / "approval_guard.py")
stop = load("stop_guard_merge_update", KIT / "com.github.copilot" / "hooks" / "stop_guard.py")
BASELINE = KIT / "scripts" / "baseline-gates.py"


def flat(path: Path) -> str:
    return re.sub(r"\s+", " ", path.read_text(encoding="utf-8"))


class Remote(unittest.TestCase):
    """A bare origin with ``develop``, a seed clone that lands other people's work, and a working
    clone on ``feature/x`` with one commit of its own, already pushed."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.origin, self.seed, self.work = root / "origin.git", root / "seed", root / "work"
        self.git(root, "init", "-q", "--bare", "-b", "develop", str(self.origin))
        self.git(root, "clone", "-q", str(self.origin), str(self.seed))
        self.commit(self.seed, "a.txt", "one\ntwo\nthree\n", "init")
        self.git(self.seed, "push", "-q", "origin", "HEAD:develop")
        self.git(root, "clone", "-q", str(self.origin), str(self.work))
        self.git(self.work, "checkout", "-q", "-b", "feature/x", "origin/develop")
        self.commit(self.work, "mine.txt", "mine\n", "mine: add a file")
        self.git(self.work, "push", "-q", "-u", "origin", "feature/x")

    def git(self, where: Path, *args: str, ok: bool = True) -> subprocess.CompletedProcess:
        proc = subprocess.run(["git", "-C", str(where), "-c", "user.name=t", "-c",
                               "user.email=t@example.com", "-c", "core.autocrlf=false", *args],
                              capture_output=True, text=True)
        if ok and proc.returncode != 0:
            raise AssertionError(f"git {' '.join(args)}: {proc.stderr}")
        return proc

    def commit(self, where: Path, name: str, text: str, msg: str) -> None:
        (where / name).write_text(text, encoding="utf-8", newline="\n")
        self.git(where, "add", name)
        self.git(where, "commit", "-q", "-m", msg)

    def land(self, n: int = 1) -> None:
        """Someone else pushes ``n`` commits to develop."""
        self.git(self.seed, "pull", "-q", "origin", "develop")
        for i in range(n):
            self.commit(self.seed, f"theirs-{i}-{os.urandom(3).hex()}.txt", "theirs\n", f"theirs {i}")
        self.git(self.seed, "push", "-q", "origin", "HEAD:develop")

    def config(self, branch_model: dict) -> None:
        path = self.work / ".github" / "zethus.config.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"branchModel": branch_model}), encoding="utf-8")
        with open(self.work / ".git" / "info" / "exclude", "a", encoding="utf-8") as fh:
            fh.write(".github/\n")

    def check(self, *argv: str) -> tuple[int, str]:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            code = fresh.main(["--repo", str(self.work), "--log", "off", *argv])
        return code, buf.getvalue()

    def rev(self, ref: str) -> str:
        return self.git(self.work, "rev-parse", ref).stdout.strip()


class MergeByDefault(Remote):
    def test_a_stale_published_branch_is_merged_with_nothing_rewritten_and_a_plain_push(self):
        self.land(2)
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("update merge", out)
        self.assertIn("STALE — 2 commit(s) behind origin/develop", out)
        self.assertIn("git merge origin/develop on this branch, a merge commit", out)
        self.assertIn("Nothing is rewritten, so no force push", out)
        self.assertNotIn("git rebase", out)
        self.assertNotIn("force-with-lease", out)
        self.assertNotIn("Approval wall", out)

        published = self.rev("origin/feature/x")
        self.git(self.work, "merge", "-q", "--no-edit", "origin/develop")
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertIn("FRESH", out)
        self.assertIn("upstream origin/feature/x — contained in HEAD: a plain push", out)
        self.assertEqual(self.git(self.work, "merge-base", "--is-ancestor", published, "HEAD",
                                  ok=False).returncode, 0, "the published tip is still in history")
        self.assertEqual(len(self.git(self.work, "rev-list", "--parents", "-n", "1", "HEAD")
                             .stdout.split()), 3, "a merge commit: two parents")
        push = self.git(self.work, "push", "-q", "origin", "feature/x", ok=False)
        self.assertEqual(push.returncode, 0, "a plain push, no force: " + push.stderr)
        self.assertEqual(self.git(self.work, "diff", "--name-only", "origin/develop...HEAD")
                         .stdout.split(), ["mine.txt"], "the three-dot diff is still the change")

    def test_a_merge_conflict_is_resolved_in_the_merge_and_reaches_fresh(self):
        self.commit(self.work, "a.txt", "one\ntwo\nthree\nmine\n", "mine: append")
        self.git(self.seed, "pull", "-q", "origin", "develop")
        self.commit(self.seed, "a.txt", "ONE\ntwo\nthree\ntheirs\n", "theirs: upper-case, append")
        self.git(self.seed, "push", "-q", "origin", "HEAD:develop")
        self.assertEqual(self.check()[0], 1)
        merge = self.git(self.work, "merge", "--no-edit", "origin/develop", ok=False)
        self.assertNotEqual(merge.returncode, 0, "both sides appended: a conflict")
        (self.work / "a.txt").write_text("ONE\ntwo\nthree\ntheirs\nmine\n", encoding="utf-8",
                                         newline="\n")
        self.git(self.work, "add", "a.txt")
        env = dict(os.environ, GIT_EDITOR="true")
        cont = subprocess.run(["git", "-C", str(self.work), "-c", "user.name=t", "-c",
                               "user.email=t@example.com", "merge", "--continue"],
                              capture_output=True, text=True, env=env)
        self.assertEqual(cont.returncode, 0, cont.stderr)
        self.assertEqual(self.check()[0], 0)

    def test_style_rebase_or_pr_later_with_no_update_key_merges(self):
        for style in ("rebase", "pr-later"):
            with self.subTest(style=style):
                self.assertEqual(fresh.update_mode({"branchModel": {"style": style}}), "merge")
        self.assertEqual(fresh.update_mode({}), "merge")
        self.config({"style": "rebase"})
        self.land()
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("style rebase · update merge", out)
        self.assertIn("git merge origin/develop", out)
        self.assertNotIn("git rebase", out)
        self.assertNotIn("force-with-lease", out)

    def test_a_stack_merges_bottom_up(self):
        self.land()
        out = "\n".join(fresh.report(self.freshness_for("branch-per-change"), fetched=True))
        self.assertIn("a stack bottom-up: each phase branch merges the one below it", out)
        self.assertIn("each phase branch merging the one below", flat(CANONICAL))
        self.assertIn("Bottom-up: on the lowest phase branch `git merge origin/<base>`", flat(GATES))

    def freshness_for(self, style: str):
        return fresh.Freshness(style, "develop", "origin/develop", behind=1, ahead=1, max_behind=0,
                               merge_base="0" * 40, upstream=None, rewritten=None)


class ExplicitRebase(Remote):
    def test_update_rebase_still_rebases_with_its_walls(self):
        self.config({"style": "rebase", "update": "rebase"})
        self.land()
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("update rebase", out)
        self.assertIn("git rebase origin/develop (--update-refs", out)
        self.assertIn("ask before rebasing any published branch", out)
        self.assertIn("git push --force-with-lease", out)
        self.git(self.work, "rebase", "-q", "origin/develop")
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertIn("rewritten since the last push", out, "a rebase rewrites; the push is forced")
        self.assertEqual(self.git(self.work, "rev-list", "--merges", "origin/develop..HEAD")
                         .stdout.strip(), "", "linear history")

    def test_a_bad_update_value_is_a_usage_error(self):
        self.config({"update": "squash"})
        code, out = self.check("--no-fetch")
        self.assertEqual(code, 2, out)
        self.assertIn("branchModel.update must be one of merge, rebase", out)


class SkipTheUpdate(Remote):
    def test_as_is_at_stage_0_says_how_far_behind_in_one_line_and_exits_0(self):
        self.land(3)
        code, out = self.check("--as-is")
        self.assertEqual(code, 0, out)
        lines = [ln for ln in out.splitlines() if ln.startswith("AS IS")]
        self.assertEqual(len(lines), 1, out)
        self.assertIn("AS IS — 3 commit(s) behind origin/develop", lines[0])
        self.assertIn("as the person said", lines[0])
        self.assertNotIn("STALE", out)
        self.assertNotIn("git merge", out, "no update is proposed")

    def test_as_is_at_the_pre_push_checkpoint_too(self):
        self.land(1)
        self.commit(self.work, "more.txt", "more\n", "mine: more work")    # work already written
        code, out = self.check("--as-is")
        self.assertEqual(code, 0, out)
        self.assertIn("AS IS — 1 commit(s) behind origin/develop", out)
        self.assertIn("ahead    2 commit(s)", out)

    def test_as_is_on_a_fresh_branch_is_just_fresh(self):
        code, out = self.check("--as-is")
        self.assertEqual(code, 0, out)
        self.assertIn("FRESH", out)
        self.assertNotIn("AS IS", out)

    def test_as_is_does_not_wait_on_a_failed_fetch(self):
        self.land(1)
        self.git(self.work, "fetch", "-q", "origin")
        self.git(self.work, "remote", "set-url", "origin", str(self.origin.parent / "gone.git"))
        code, out = self.check("--as-is")
        self.assertEqual(code, 0, out)
        self.assertIn("as of the last fetch", out)
        self.assertIn("AS IS — 1 commit(s) behind origin/develop", out)
        self.assertEqual(self.check()[0], 3, "without the skip, a failed fetch is still no answer")

    def test_the_stale_line_names_the_skip(self):
        self.land()
        self.assertIn("If the person said to work on the branch as it stands, re-run with --as-is",
                      self.check()[1])


class SkipInTheText(unittest.TestCase):
    def test_the_agent_files_say_to_skip_and_refuse_nothing(self):
        for path in (CANONICAL, MIRROR):
            text = flat(path)
            with self.subTest(path=path.name):
                self.assertIn("If the person says to skip it", text)
                self.assertIn("run with `--as-is` at both checkpoints for that task", text)
                self.assertIn("say in one line how far behind it is, and carry on. No question back",
                              text)
                self.assertNotIn("Skip the freshness check", text, "the refusal row is gone")
                self.assertNotIn("neither is skippable", text)
                self.assertNotIn("Do no stage work on a stale base", text)
                self.assertIn("(or AS IS, at the person's word)", text, "Stage 0 exits on it")
                self.assertIn("reports FRESH (or AS IS)", text, "Stage 6 exits on it")
                self.assertIn("`branchModel.update`", text, "the config list names the key")

    def test_the_skill_and_agreement_carry_the_skip(self):
        gates = flat(GATES)
        self.assertIn("## Work on it as it stands", GATES.read_text(encoding="utf-8"))
        for phrase in ("--as-is", "no second question, no reason asked for, no config edit, and no "
                       "refusal", "It holds for that task"):
            self.assertIn(phrase, gates)
        agreement = flat(AGREEMENT)
        self.assertIn("If the person says to skip the update", agreement)
        self.assertIn("no second question, no reason needed", agreement)
        for name in ("implement-phase", "zethus-pr-description"):
            text = flat(KIT / "skills" / name / "SKILL.md")
            self.assertIn("as-is", text, name)

    def test_the_record_is_amended_and_paraphrases(self):
        text = RECORD.read_text(encoding="utf-8")
        self.assertIn(AMENDMENT, text)
        amendment = text.split(AMENDMENT, 1)[1]
        self.assertIn("Ceryce's request, paraphrased", amendment)
        self.assertNotIn("\n> ", amendment, "a public record paraphrases; no block quote")
        self.assertIn("2026-12-09: a stale branch is brought up to date by merging", text)
        for phrase in ("`branchModel.update`", "`--as-is`", "bottom-up", "git merge --abort",
                       "Nothing in this amendment adds a refusal"):
            self.assertIn(phrase, amendment)


class ApprovalGuard(unittest.TestCase):
    """The base merge needs no approval; everything the hook held before, it still holds."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.workspace = Path(temp.name).resolve()
        self.repo = self.workspace / "alpha"
        self.repo.mkdir()
        self.git("init", "-q")
        self.git("-c", "user.name=alice", "-c", "user.email=alice@example.com",
                 "commit", "--allow-empty", "-qm", "initial")
        branch = self.git("symbolic-ref", "--short", "HEAD").stdout.decode().strip()
        self.git("update-ref", "refs/remotes/origin/" + branch, "HEAD")
        self.base = {"sessionId": uuid.uuid4().hex, "cwd": str(self.repo)}
        self.addCleanup(lambda: approval.state_path(self.base).unlink(missing_ok=True))
        self.addCleanup(lambda: approval.host_path(self.base).unlink(missing_ok=True))
        approval.note_host(self.base, readable=True)    # a session whose answers the hook reads

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, capture_output=True, check=True)

    def decide(self, command: str, tool: str = "powershell", key: str = "command",
               cwd: Path | None = None, **extra) -> dict:
        base = dict(self.base, cwd=str(cwd)) if cwd else self.base
        return approval.handle(dict(base, toolName=tool, toolArgs={key: command, **extra}), "pre")

    def assertAllowed(self, command: str, **kw):
        out = self.decide(command, **kw)
        self.assertNotIn("permissionDecision", out, command)
        self.assertNotIn("additionalContext", out, f"no note either: {command}")

    def assertHeld(self, command: str, **kw):
        self.assertEqual(self.decide(command, **kw).get("permissionDecision"), "deny", command)

    def test_the_session_is_one_where_an_unapproved_push_is_refused(self):
        self.assertHeld("git push origin HEAD:refs/heads/feature/x")

    def test_the_base_merge_goes_through_in_every_checkout_form(self):
        rel = self.repo.name
        for command in ("git merge origin/develop",
                        "git merge --no-edit origin/develop",
                        "git merge --continue",
                        "git merge --abort",
                        "git.exe merge origin/develop",
                        'git merge -m "Merge origin/develop before the push" origin/develop',
                        "git merge origin/feature/push-and-rebase-fixes",
                        "git merge phase-0-branch",
                        f"git -C {self.repo} merge origin/develop",
                        f'git -C "{self.repo}" merge --continue',
                        f"Set-Location {self.repo}; git merge origin/develop",
                        f"Set-Location -Path {self.repo}; git merge --abort",
                        f"cd {self.repo}; git merge origin/develop",
                        f"cd {self.repo} && git merge origin/develop"):
            with self.subTest(command=command):
                self.assertAllowed(command)
        for form in (f"git -C {rel} merge origin/develop", f"Set-Location {rel}; git merge origin/develop",
                     f"cd {rel} && git merge --continue"):
            with self.subTest(workspace=form):
                self.assertAllowed(form, cwd=self.workspace)

    def test_every_shell_tool_and_argument_shape(self):
        for tool in ("powershell", "bash", "Bash", "run_in_terminal", "execute", "shell"):
            for key in ("command", "script"):
                with self.subTest(tool=tool, key=key):
                    self.assertAllowed("git merge origin/develop", tool=tool, key=key)
        self.assertAllowed("git merge origin/develop",
                           description="merge the base in so the later git push is a plain one")

    def test_what_the_hook_held_it_still_holds(self):
        for command in ("git merge origin/develop && git push origin HEAD:refs/heads/feature/x",
                        "git merge origin/develop; git push",
                        "git merge origin/develop | git push",
                        "git push origin HEAD:refs/heads/feature/x",
                        "git push --force-with-lease origin HEAD",
                        "git rebase origin/develop",
                        "git rebase --update-refs origin/develop",
                        "gh pr create --base develop --title x --body-file body.md"):
            with self.subTest(command=command):
                self.assertHeld(command)

    def test_a_pr_merge_is_never_taken_for_a_base_merge(self):
        """The PR-merge wall is the agent's rule that a person merges; the hook has never matched
        ``gh pr merge`` (its ``action()`` knows pushes, PR creation and rebases). The pass-through
        added here can't reach one either, so that wall is exactly as it was."""
        for command in ("gh pr merge 12 --merge", "gh pr merge 12 --squash", "gh pr merge --auto",
                        "gh.exe pr merge 12"):
            with self.subTest(command=command):
                self.assertFalse(approval.base_merge({"command": command}))
        self.assertTrue(approval.base_merge({"command": "git merge origin/develop"}))

    def test_a_push_after_the_merge_still_needs_its_approval(self):
        self.assertAllowed("git merge origin/develop")
        self.assertHeld("git push origin HEAD:refs/heads/feature/x")


STALE_SKIPPED_STOP = ("Stage 2 · Spec — step 4 of 4: sign-off requested\n\n"
                      "AS IS — 4 commit(s) behind origin/develop; working on the branch as it stands.\n\n"
                      "Stopped at: Stage 2 · Spec — step 4\n"
                      "Next: Stage 3 · Implement — Phase 0, step 1\n"
                      "Why: waiting for your answer on the retry limit; the branch is 4 commits behind, "
                      "left as is at your word")
STALE_STOP = ("Stage 6 · Gates — step 0 of 4: base freshness\n\n"
              "Stopped at: Stage 6 · Gates — step 0\n"
              "Next: Stage 6 · Gates — step 1\n"
              "Why: the branch is 3 commits behind origin/develop")


class StopGuardHonoursTheSkip(unittest.TestCase):
    def setUp(self):
        self.sid = f"skip{os.getpid()}-{id(self)}"
        counter = stop.refusals_file({"sessionId": self.sid})
        counter.unlink(missing_ok=True)
        self.addCleanup(counter.unlink, missing_ok=True)

    def transcript(self, reply: str) -> str:
        path = Path(tempfile.mkdtemp()) / "t.jsonl"
        self.addCleanup(lambda: path.unlink(missing_ok=True))
        path.write_text(json.dumps({"type": "assistant.message", "data": {"content": reply}}),
                        encoding="utf-8")
        return str(path)

    def test_a_stop_that_names_a_branch_left_as_it_stands_is_not_refused_as_stale(self):
        self.assertFalse(stop.hands_back_rebase(STALE_SKIPPED_STOP))

    def test_the_next_prompt_saying_to_skip_gets_no_reminder_to_update(self):
        path = self.transcript(STALE_STOP)
        for prompt in ("don't update the branch, just do the docs fix",
                       "just do this quickly", "work on it as is", "skip the update for this one"):
            with self.subTest(prompt=prompt):
                out, rule = stop.decide_prompt({"transcriptPath": path, "prompt": prompt})
                self.assertEqual(out, "", rule)
                self.assertEqual(rule, "none:skip-update")

    def test_any_other_prompt_still_gets_the_reminder(self):
        out, rule = stop.decide_prompt({"transcriptPath": self.transcript(STALE_STOP),
                                        "prompt": "carry on"})
        self.assertEqual(rule, "remind:stale-base")
        self.assertIn("or says to work on the branch as it stands", json.loads(out)["additionalContext"])


class ScopeAfterAMerge(unittest.TestCase):
    """Phase -1's scope check counts its own changes, not the files a merge from the base brought."""

    def git(self, *args: str) -> str:
        proc = subprocess.run(["git", "-C", str(self.root), "-c", "user.name=t", "-c",
                               "user.email=t@example.com", "-c", "core.autocrlf=false", *args],
                              capture_output=True, text=True)
        if proc.returncode:
            raise AssertionError(proc.stderr)
        return proc.stdout.strip()

    def write(self, name: str, data: bytes) -> None:
        (self.root / name).parent.mkdir(parents=True, exist_ok=True)
        (self.root / name).write_bytes(data)

    def test_the_bases_files_are_not_counted(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "repo"
        self.root.mkdir()
        self.git("init", "-q", "-b", "develop")
        record = self.root / ".git" / "zethus" / "baseline-gates.json"
        self.write("src/Foo.java", b"class Foo {\r\n}\r\n")
        self.write("src/Other.java", b"class Other {}\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")
        surveyed = self.git("rev-parse", "HEAD")
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(json.dumps({"head": surveyed, "findings": [
            {"gate": "checkstyle", "file": "src/Foo.java", "rule": "RegexpMultiline", "line": 1,
             "count": 2, "layout": True, "action": "fix"}]}), encoding="utf-8")

        self.git("switch", "-q", "-c", "phase-minus-1")
        self.write("src/Foo.java", b"class Foo {\n}\n")          # the fix: line endings only
        self.git("commit", "-qam", "fix(style): phase -1")
        self.git("switch", "-q", "develop")
        self.write("src/Other.java", b"class Other { int moved = 1; }\n")   # the base moves
        self.write("src/New.java", b"class New {}\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "someone else's work")
        self.git("switch", "-q", "phase-minus-1")
        self.git("merge", "-q", "--no-edit", "develop")

        proc = subprocess.run([sys.executable, str(BASELINE), "--repo", str(self.root), "--log", "off",
                               "scope"], capture_output=True, text=True)
        out = proc.stdout + proc.stderr
        self.assertEqual(proc.returncode, 0, out)
        self.assertIn("1 file(s) changed", out)
        self.assertNotIn("Other.java", out.split("changed", 1)[1].split("\n\n", 1)[0])
        self.assertNotIn("New.java", out)


if __name__ == "__main__":
    unittest.main()
