"""Merging the base in is a first-class way to update a branch, per branch, beside rebasing.

Ceryce's request, 2026-12-24 (paraphrased; ``zethus/docs/base-freshness-cadence.md``, amendment of
that date): long-running branches, and branches other branches are built on (a teammate's
included), should take their base by merge rather than by rebase, so nothing built on them has to
be rebased in turn. Merge must be a first-class choice of how a branch is brought up to date, with
rebase still fully supported. These tests pin:

- **The setting, per branch.** ``branchModel.updates`` maps a branch name or glob to ``"merge"`` or
  ``"rebase"``, resolved like ``branchModel.bases``; else ``branchModel.update``; else ``"merge"``.
  ``--base-for`` and the report name the setting that chose it.
- **A stacked child stays valid** when its parent merges the parent's own base in: the child is
  only behind, with no ``onto``, ``RETARGET`` or rewrite, merges the parent in, and pushes plainly,
  its diff and commit list still only its own.
- **Merge never force-pushes.** A shared branch whose pushed copy holds commits pushed from
  elsewhere is told to merge them in, in either mode; a branch rewritten here under ``"merge"`` is
  the person's decision, not a planned force push.
- **Merge commits in history.** The ``ahead`` line counts them; under ``"rebase"`` the STALE plan
  warns that a rebase drops them and names what is built on the branch.
- **The guard** holds ``git pull --rebase`` as a rebase, and still lets ``git merge`` through.
- **The docs** carry the setting and the amendment.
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
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
KIT = REPO / "zethus"
RECORD = KIT / "docs" / "base-freshness-cadence.md"
AMENDMENT = "## Amendment, 2026-12-24: merge or rebase, per branch, and merge by default"


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod                     # a dataclass looks its module up while it is built
    spec.loader.exec_module(mod)
    return mod


fresh = load("base_freshness_first_class", KIT / "scripts" / "base-freshness.py")
approval = load("approval_guard_first_class",
                KIT / "com.github.copilot" / "hooks" / "approval_guard.py")


def flat(path: Path) -> str:
    return re.sub(r"\s+", " ", path.read_text(encoding="utf-8"))


class UpdateSetting(unittest.TestCase):
    """``update_for``: the most specific setting wins, and merge is the default."""

    def test_merge_is_the_default_for_every_branch(self):
        for branch in ("feature/x", "epic/search", "search/ranking", ""):
            with self.subTest(branch=branch):
                mode, why = fresh.update_for({}, branch)
                self.assertEqual(mode, "merge")
                self.assertIn("the default", why)

    def test_the_repository_setting_applies_when_no_entry_matches(self):
        config = {"branchModel": {"update": "rebase", "updates": {"epic/*": "merge"}}}
        self.assertEqual(fresh.update_for(config, "feature/x"), ("rebase", "branchModel.update"))

    def test_an_entry_beats_the_repository_setting(self):
        config = {"branchModel": {"update": "rebase", "updates": {"epic/*": "merge"}}}
        self.assertEqual(fresh.update_for(config, "epic/search"),
                         ("merge", "branchModel.updates['epic/*'] (glob)"))

    def test_an_exact_name_beats_a_glob_and_the_more_specific_glob_wins(self):
        updates = {"*": "rebase", "epic/*": "merge", "epic/solo": "rebase"}
        config = {"branchModel": {"updates": updates}}
        self.assertEqual(fresh.update_for(config, "epic/solo")[0], "rebase")
        self.assertEqual(fresh.update_for(config, "epic/search")[0], "merge")
        self.assertEqual(fresh.update_for(config, "fix/typo")[0], "rebase")

    def test_a_tie_between_different_values_is_a_usage_error(self):
        config = {"branchModel": {"updates": {"a/*": "merge", "*/b": "rebase"}}}
        with self.assertRaises(fresh.UsageError) as caught:
            fresh.update_for(config, "a/b")
        self.assertIn("branchModel.updates", str(caught.exception))

    def test_a_bad_value_or_shape_is_a_usage_error(self):
        for updates in ({"x": "squash"}, {"x": True}, {"": "merge"}, ["merge"]):
            with self.subTest(updates=updates):
                with self.assertRaises(fresh.UsageError):
                    fresh.branch_model({"branchModel": {"updates": updates}})

    def test_bases_still_resolve_as_before(self):
        bases = {"epic/search": "develop", "search/*": "epic/search"}
        self.assertEqual(fresh.match_base("search/x", bases),
                         ("epic/search", "branchModel.bases['search/*'] (glob)"))
        self.assertIsNone(fresh.match_base("epic/search", {"epic/*": "epic/search"}),
                          "a branch is never its own base")


class Remote(unittest.TestCase):
    """A bare origin with ``develop``; ``seed``, a teammate's clone; ``work``, this checkout."""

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

    def branch(self, name: str, start: str, file: str) -> None:
        """Cut ``name`` from ``start`` in ``work``, commit ``file`` on it and push it."""
        self.git(self.work, "checkout", "-q", "-b", name, start)
        self.commit(self.work, file, f"{file}\n", f"{name}: add {file}")
        self.git(self.work, "push", "-q", "-u", "origin", name)

    def land(self, n: int = 1, on: str = "develop") -> None:
        """Someone else pushes ``n`` commits to ``on``."""
        self.git(self.seed, "fetch", "-q", "origin")
        self.git(self.seed, "checkout", "-q", "-B", on, f"origin/{on}")
        for i in range(n):
            self.commit(self.seed, f"theirs-{i}-{os.urandom(3).hex()}.txt", "theirs\n", f"theirs {i}")
        self.git(self.seed, "push", "-q", "origin", f"HEAD:{on}")

    def config(self, branch_model: dict) -> None:
        path = self.work / ".github" / "zethus.config.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"branchModel": branch_model}), encoding="utf-8")
        exclude = self.work / ".git" / "info" / "exclude"
        if ".github/" not in exclude.read_text(encoding="utf-8"):
            with open(exclude, "a", encoding="utf-8") as fh:
                fh.write(".github/\n")

    def check(self, *argv: str) -> tuple[int, str]:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            code = fresh.main(["--repo", str(self.work), "--log", "off", *argv])
        return code, buf.getvalue()

    def rev(self, ref: str) -> str:
        return self.git(self.work, "rev-parse", ref).stdout.strip()

    def plain_push(self, name: str) -> None:
        push = self.git(self.work, "push", "-q", "origin", name, ok=False)
        self.assertEqual(push.returncode, 0, "a plain push, no force: " + push.stderr)


class PerBranchSetting(Remote):
    def test_one_repository_merges_one_branch_and_rebases_another(self):
        self.config({"update": "rebase", "updates": {"epic/*": "merge"}})
        self.branch("epic/search", "origin/develop", "e.txt")
        self.branch("feature/x", "origin/develop", "x.txt")
        self.land()

        code, out = self.check()                       # on feature/x: the repository's rebase
        self.assertEqual(code, 1, out)
        self.assertIn("update   rebase, from branchModel.update", out)
        self.assertIn("rebase onto origin/develop", out)
        self.assertIn("Approval wall (branchModel.update is \"rebase\")", out)

        self.git(self.work, "checkout", "-q", "epic/search")
        code, out = self.check()                       # on epic/search: its own entry, merge
        self.assertEqual(code, 1, out)
        self.assertIn("update merge", out)
        self.assertIn("update   merge, from branchModel.updates['epic/*'] (glob)", out)
        self.assertIn("git merge origin/develop on this branch", out)
        self.assertNotIn("git rebase", out)
        self.assertNotIn("force-with-lease", out)

    def test_an_entry_that_says_rebase_names_itself_in_the_approval_wall(self):
        self.config({"updates": {"feature/x": "rebase"}})
        self.branch("feature/x", "origin/develop", "x.txt")
        self.land()
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("Approval wall (branchModel.updates['feature/x'] is \"rebase\")", out)

    def test_base_for_names_how_a_new_branch_will_be_updated(self):
        self.config({"updates": {"spike/*": "rebase"}})
        code, out = self.check("--base-for", "spike/try")
        self.assertEqual(code, 0, out)
        self.assertIn("update   rebase, from branchModel.updates['spike/*'] (glob)", out)
        code, out = self.check("--base-for", "epic/search")
        self.assertIn("update   merge, from the default", out)


class StackedChildStaysValid(Remote):
    """``search/ranking`` is built on ``epic/search``, which is built on ``develop``."""

    CHAIN = {"epic/search": "develop", "search/*": "epic/search"}

    def setUp(self):
        super().setUp()
        self.config({"bases": self.CHAIN})
        self.branch("epic/search", "origin/develop", "epic.txt")
        self.branch("search/ranking", "origin/epic/search", "ranking.txt")
        self.child_fork = self.rev("origin/epic/search")
        self.land(2)                                   # develop moves

    def test_the_parent_merges_its_base_and_the_child_only_has_to_merge_the_parent(self):
        self.git(self.work, "checkout", "-q", "epic/search")
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("git merge origin/develop on this branch", out)
        self.git(self.work, "merge", "-q", "--no-edit", "origin/develop")
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertIn("upstream origin/epic/search — contained in HEAD: a plain push", out)
        self.assertIn("(1 of them merge commits", out)
        self.plain_push("epic/search")

        # The child: nothing it was built on was rewritten, so it is merely behind its parent.
        self.git(self.work, "checkout", "-q", "search/ranking")
        self.assertEqual(self.git(self.work, "merge-base", "--is-ancestor", self.child_fork,
                                  "origin/epic/search", ok=False).returncode, 0,
                         "the commit the child forked from is still in its parent")
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("STALE — 3 commit(s) behind origin/epic/search", out,
                      "develop's two commits and the parent's merge commit")
        self.assertIn("git merge origin/epic/search on this branch", out)
        for absent in ("onto ", "RETARGET", "rewritten since", "parent   ", "git rebase",
                       "force-with-lease", "pushed from elsewhere"):
            self.assertNotIn(absent, out)

        self.git(self.work, "merge", "-q", "--no-edit", "origin/epic/search")
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertIn("FRESH", out)
        self.assertIn("upstream origin/search/ranking — contained in HEAD: a plain push", out)
        self.assertIn("ahead    2 commit(s) of your own (1 of them merge commits", out)
        self.plain_push("search/ranking")
        self.assertEqual(self.git(self.work, "diff", "--name-only", "origin/epic/search...HEAD")
                         .stdout.split(), ["ranking.txt"], "the child's diff is still its own")
        self.assertEqual(len(self.git(self.work, "log", "--no-merges", "--format=%H",
                                      "origin/epic/search..HEAD").stdout.split()), 1,
                         "and so is its commit list, without the merges")

    def test_a_child_left_behind_still_merges_cleanly_and_sees_the_parent_line(self):
        """Before the parent is updated, the child is fresh and the parent line says why not."""
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertIn("parent   origin/epic/search is 2 commit(s) behind its base origin/develop",
                      out)

    def test_under_rebase_the_parent_is_told_what_is_built_on_it(self):
        self.config({"bases": self.CHAIN, "updates": {"epic/*": "rebase"}})
        self.git(self.work, "checkout", "-q", "epic/search")
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("built on branchModel.bases['search/*'], origin/search/ranking", out)
        self.assertIn("recommend a merge this time", out)


class SharedBranch(Remote):
    """``feature/x`` is pushed, and a teammate pushes to it too."""

    def setUp(self):
        super().setUp()
        self.branch("feature/x", "origin/develop", "mine.txt")
        self.git(self.seed, "fetch", "-q", "origin")
        self.git(self.seed, "checkout", "-q", "-b", "feature/x", "origin/feature/x")
        self.commit(self.seed, "teammate.txt", "theirs\n", "teammate: add a file")
        self.git(self.seed, "push", "-q", "origin", "feature/x")
        self.commit(self.work, "mine2.txt", "more\n", "mine: another")

    def test_a_teammates_push_is_merged_in_never_pushed_over(self):
        for mode in ("merge", "rebase"):
            with self.subTest(update=mode):
                self.config({"update": mode})
                code, out = self.check()
                self.assertEqual(code, 0, out)
                line = next(ln for ln in out.splitlines() if ln.startswith("  upstream"))
                self.assertIn("has 1 commit(s) pushed from elsewhere that HEAD lacks", line)
                self.assertIn("git merge origin/feature/x", line)
                self.assertNotIn("force-with-lease", line)
        self.git(self.work, "merge", "-q", "--no-edit", "origin/feature/x")
        code, out = self.check()
        self.assertIn("contained in HEAD: a plain push", out)
        self.plain_push("feature/x")


class RewrittenHere(Remote):
    def setUp(self):
        super().setUp()
        self.branch("feature/x", "origin/develop", "mine.txt")

    def test_under_merge_an_amend_is_the_persons_call_not_a_planned_force_push(self):
        self.commit(self.work, "mine.txt", "changed\n", "x")
        self.git(self.work, "reset", "-q", "--soft", "HEAD~2")
        self.git(self.work, "commit", "-q", "-m", "mine: squashed")
        code, out = self.check()
        line = next(ln for ln in out.splitlines() if ln.startswith("  upstream"))
        self.assertIn("though this branch updates by merge, which never rewrites", line)
        self.assertIn("Ask the person", line)
        self.assertNotIn("force-with-lease", out)
        self.assertNotIn("pushed from elsewhere", line, "the commit was this checkout's own")

    def test_a_reset_that_rewinds_the_branch_is_seen_as_a_rewrite(self):
        self.git(self.work, "reset", "-q", "--hard", "origin/develop")
        code, out = self.check()
        line = next(ln for ln in out.splitlines() if ln.startswith("  upstream"))
        self.assertIn("rewritten since the last push", line)
        self.assertNotIn("pushed from elsewhere", line)

    def test_under_rebase_the_rewrite_is_the_force_push_it_brings(self):
        self.config({"update": "rebase"})
        self.land()
        self.git(self.work, "fetch", "-q", "origin")
        self.git(self.work, "rebase", "-q", "origin/develop")
        code, out = self.check()
        self.assertIn("rewritten since the last push: ask for specific force-push approval", out)


class RebaseOverMerges(Remote):
    def test_a_rebase_is_warned_that_it_drops_the_merges_from_earlier_updates(self):
        self.branch("feature/x", "origin/develop", "mine.txt")
        self.land()
        self.git(self.work, "fetch", "-q", "origin")
        self.git(self.work, "merge", "-q", "--no-edit", "origin/develop")
        self.plain_push("feature/x")
        self.config({"update": "rebase"})
        self.land()
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("merges   this branch holds 1 merge commit(s), from earlier updates", out)
        self.assertIn("A rebase drops them", out)
        self.config({"update": "merge"})
        code, out = self.check()
        self.assertNotIn("merges   ", out, "a merge keeps them; nothing to warn about")
        self.assertNotIn("built on", out)


class GuardHoldsAPullThatRebases(unittest.TestCase):
    def label(self, command: str) -> str:
        return approval.action("bash", {"command": command})

    def test_pull_rebase_is_held_as_a_rebase(self):
        for command in ("git pull --rebase", "git pull -r origin feature/x",
                        "git pull --rebase=merges", "git -C repo pull --rebase",
                        "git pull --no-rebase --rebase"):
            with self.subTest(command=command):
                self.assertEqual(self.label(command), "Rebase")

    def test_a_pull_that_merges_and_a_merge_are_not_held(self):
        for command in ("git pull", "git pull --no-rebase", "git pull --ff-only",
                        "git pull --rebase=false", "git pull --rebase --no-rebase",
                        "git merge origin/feature/x", "git merge --no-edit origin/develop"):
            with self.subTest(command=command):
                self.assertEqual(self.label(command), "")


class DocsCarryTheSetting(unittest.TestCase):
    def test_the_decision_record_has_the_amendment_and_its_reasons(self):
        text = RECORD.read_text(encoding="utf-8")
        self.assertIn(AMENDMENT, text)
        body = re.sub(r"\s+", " ", text.split(AMENDMENT, 1)[1])
        for phrase in ("`branchModel.updates`", "built on", "teammate", "cascade",
                       "pushed from elsewhere", "`git pull --rebase`",
                       "tests/test_zethus_merge_first_class.py"):
            self.assertIn(phrase, body)

    def test_every_place_that_updates_a_branch_names_the_per_branch_setting(self):
        for rel in ("README.md", "copilot-instructions.md", "docs/per-branch-bases.md",
                    "skills/pre-push-gates/SKILL.md", "skills/implement-phase/SKILL.md",
                    "skills/zethus-conduct/SKILL.md", "com.github.copilot/agents/zethus.agent.md",
                    "agents/zethus.agent.md"):
            with self.subTest(doc=rel):
                self.assertIn("branchModel.updates", flat(KIT / rel))

    def test_pre_push_gates_covers_a_shared_branch_and_a_rebase_over_merges(self):
        text = flat(KIT / "skills" / "pre-push-gates" / "SKILL.md")
        for phrase in ("pushed from elsewhere", "`git pull --rebase`", "built on",
                       "drops them"):
            self.assertIn(phrase, text)

    def test_the_example_config_carries_the_key(self):
        config = json.loads((KIT / "zethus.config.example.json").read_text(encoding="utf-8"))
        self.assertIn("updates", config["branchModel"])
        self.assertEqual(fresh.updates_map(config), config["branchModel"]["updates"])


if __name__ == "__main__":
    unittest.main()
