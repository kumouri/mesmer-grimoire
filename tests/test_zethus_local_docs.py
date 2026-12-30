"""Tests for keeping specs and ADRs local (`docs.localDir`), zethus/docs/local-docs.md.

Phase 0: `docs-location.py`, the report-only script. Phase 1: the resolver (`_common.docs_root`)
and the pointer guards in `docs-pointer-check.py` (the ignored-target rule, `--local-leaks` with
`--body-file`, and walking the local folder). Phase 2: the writers (`new-spec`, `new-adr`) and
readers (`run-local-gates`, `gate-remediation-check`, `baseline-gates scope`) on the resolver,
`docs-location.py --exclude`, the session-start line and the agent's config list. Phase 3: the
local folder as its own git repo (`--exclude` inits it, each write is a commit, `--commit` at a
phase's end, and F8: it survives `git clean -fdx`). Every test runs in a throwaway git repo under a
throwaway home, so no developer's own config, git identity or forge account is read.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import types
import unittest
import unittest.mock
from pathlib import Path

from tests.test_zethus import (
    KIT, adr_mod, gates_mod, git_identity, isolate_home, load, py, run, spec_mod,
)

location = load(KIT / "scripts" / "docs-location.py")
remediation = load(KIT / "scripts" / "gate-remediation-check.py")
hook = load(KIT / "com.github.copilot" / "hooks" / "session_start.py")
pointers = load(KIT / "scripts" / "docs-pointer-check.py")
common = sys.modules["_common"]
identity = sys.modules["_identity"]

GIT_ID = ["-c", "user.name=alice", "-c", "user.email=alice@example.com",
          "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false"]


def git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(["git", *GIT_ID, *args], cwd=cwd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {proc.stderr}")
    return proc.stdout


class LocalDocsRepo(unittest.TestCase):
    """A main checkout at ``<tmp>/main`` with one commit whose README names a spec path."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        isolate_home(self, self.tmp / "_home")
        self.repo = self.tmp / "main"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "develop")
        self.write("README.md", "# Repo\n\nSee docs/specs/retry.md for the plan.\n")
        git(self.repo, "add", "README.md")
        git(self.repo, "commit", "-q", "-m", "init")

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, rel: str, text: str, root: Path | None = None) -> Path:
        path = (root or self.repo) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def config(self, value, where: str = ".copilot/zethus.config.json",
               root: Path | None = None) -> None:
        self.write(where, json.dumps({"docs": {"localDir": value}}), root)

    def exclude(self, line: str, root: Path | None = None) -> None:
        path = Path(git(root or self.repo, "rev-parse", "--git-path", "info/exclude").strip())
        path = path if path.is_absolute() else (root or self.repo) / path
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")

    def status(self, root: Path | None = None) -> str:
        return git(root or self.repo, "status", "--porcelain", "--untracked-files=all")

    def worktree(self) -> Path:
        wt = self.tmp / "wt"
        git(self.repo, "worktree", "add", "-q", str(wt), "-b", "feature/x")
        return wt

    def report(self, root: Path | None = None, *extra: str) -> dict:
        code, out = run(location, "--repo", str(root or self.repo), "--json", "--log", "off",
                        *extra)
        self.assertEqual(code, 0, out)
        return json.loads(out)


class Phase0Report(LocalDocsRepo):
    def test_unset_means_committed_and_lists_tracked_spec_paths(self):
        before = self.status()
        got = self.report()
        self.assertEqual((got["value"], got["local"], got["folders"]), ("", False, []))
        self.assertFalse(got["linked_worktree"])
        self.assertEqual(got["named_total"], 1)
        self.assertTrue(got["named"][0].startswith("README.md:3: "), got["named"])
        self.assertEqual(self.status(), before)

    def test_set_and_ignored(self):
        self.exclude(".copilot/")
        self.config(".copilot/zethus")
        got = self.report()
        self.assertTrue(got["local"])
        self.assertEqual(got["source"], ".copilot/zethus.config.json")
        (here,) = got["folders"]
        self.assertEqual((here["path"], here["exists"], here["ignored"], here["own_repo"]),
                         (".copilot/zethus", False, True, False))
        self.assertRegex(here["ignored_by"], r"^info/exclude:\d+: \.copilot/$")
        self.assertEqual(self.status(), "")
        self.assertFalse((self.repo / ".copilot" / "zethus").exists(), "the report wrote a folder")

    def test_set_and_not_ignored(self):
        self.config(".zethus-docs", ".github/zethus.config.json")
        git(self.repo, "add", ".github/zethus.config.json")
        git(self.repo, "commit", "-q", "-m", "config")
        got = self.report()
        (here,) = got["folders"]
        self.assertIs(here["ignored"], False)
        code, out = run(location, "--repo", str(self.repo), "--log", "off")
        self.assertEqual(code, 0, out)
        self.assertIn("NOT ignored by git: a file written there would be committed", out)

    def test_own_repo_is_reported(self):
        self.exclude(".copilot/")
        self.config(".copilot/zethus")
        git(self.repo, "init", "-q", str(self.repo / ".copilot" / "zethus"))
        (here,) = self.report()["folders"]
        self.assertTrue(here["own_repo"])
        self.assertTrue(here["exists"])

    def test_most_personal_first_reports_the_override(self):
        self.exclude(".copilot/")
        self.config(".zethus-team", ".github/zethus.config.json")
        self.config(".copilot/zethus")
        got = self.report()
        self.assertEqual((got["value"], got["source"]), (".copilot/zethus",
                                                         ".copilot/zethus.config.json"))
        self.assertEqual(got["overridden"], [".github/zethus.config.json = '.zethus-team'"])

    def test_a_path_outside_the_repo_is_a_usage_error(self):
        for value in ("../elsewhere", "docs/../../elsewhere", str(self.tmp / "abs"), "/abs", "."):
            with self.subTest(value=value):
                self.config(value)
                code, out = run(location, "--repo", str(self.repo), "--log", "off")
                self.assertEqual(code, 2, out)
                self.assertIn("docs.localDir", out)
                self.assertFalse((self.tmp / "abs").exists())

    def test_a_dotdot_that_stays_inside_is_not_refused(self):
        self.exclude(".copilot/")
        self.config("docs/../.copilot/zethus")
        got = self.report()
        self.assertTrue(got["local"])
        self.assertEqual(got["value"], ".copilot/zethus")

    def test_linked_worktree_reads_the_main_checkouts_untracked_config(self):
        self.exclude(".copilot/")
        self.config(".copilot/zethus")
        wt = self.worktree()
        got = self.report(wt)
        self.assertTrue(got["linked_worktree"])
        self.assertEqual(got["source"], "main checkout .copilot/zethus.config.json")
        here, main = got["folders"]
        self.assertEqual((here["checkout"], main["checkout"]), ("this checkout", "main checkout"))
        self.assertTrue(here["ignored"] and main["ignored"], got["folders"])
        self.assertEqual(self.status(wt), "")

    def test_the_worktrees_own_config_beats_the_main_checkouts(self):
        self.exclude(".copilot/")
        self.config(".copilot/zethus")
        wt = self.worktree()
        self.config(".copilot/zethus-wt", root=wt)
        got = self.report(wt)
        self.assertEqual((got["value"], got["source"]), (".copilot/zethus-wt",
                                                         ".copilot/zethus.config.json"))
        self.assertEqual(got["overridden"],
                         ["main checkout .copilot/zethus.config.json = '.copilot/zethus'"])

    def test_text_report_names_the_folders_and_where_docs_would_go(self):
        self.exclude(".copilot/")
        self.config(".copilot/zethus")
        code, out = run(location, "--repo", str(self.repo), "--log", "off")
        self.assertEqual(code, 0, out)
        self.assertIn("docs.localDir: '.copilot/zethus', from .copilot/zethus.config.json", out)
        self.assertIn("specs go to .copilot/zethus/docs/specs/, ADRs to "
                      ".copilot/zethus/docs/adr/", out)
        self.assertIn("tracked lines naming docs/specs/ or docs/adr/ today: 1", out)

    def test_run_log_records_the_choice_and_writes_nothing_else(self):
        self.exclude(".copilot/")
        self.config(".copilot/zethus")
        log = self.tmp / "logs" / "docs-location.log"
        code, out = run(location, "--repo", str(self.repo), "--log", str(log))
        self.assertEqual(code, 0, out)
        text = log.read_text(encoding="utf-8")
        self.assertIn("docs.localDir = '.copilot/zethus' from .copilot/zethus.config.json", text)
        self.assertIn("nothing written", text)
        self.assertEqual(self.status(), "")

    def test_bad_config_is_a_usage_error(self):
        code, out = run(location, "--repo", str(self.repo), "--config", "missing.json",
                        "--log", "off")
        self.assertEqual(code, 2, out)


class Phase1Resolver(LocalDocsRepo):
    def root(self, repo: Path | None = None):
        return common.docs_root(repo or self.repo)

    def test_unset_gives_committed_docs_at_the_repo_root(self):
        got = self.root()
        self.assertFalse(got.local)
        self.assertEqual(got.root, self.repo)
        self.assertEqual(got.spec_dir({}), self.repo / "docs" / "specs")
        self.assertEqual(got.adr_dir({"adr": {"dir": "records"}}),
                         self.repo / "records")

    def test_personal_beats_committed_and_the_override_is_reported(self):
        self.config(".zethus-team", ".github/zethus.config.json")
        self.config(".copilot/zethus")
        got = self.root()
        self.assertTrue(got.local)
        self.assertEqual((got.value, got.source), (".copilot/zethus", ".copilot/zethus.config.json"))
        self.assertEqual(got.root, self.repo / ".copilot" / "zethus")
        self.assertEqual(got.overridden, [".github/zethus.config.json = '.zethus-team'"])
        self.assertIn("overrides .github/zethus.config.json", got.describe())

    def test_user_level_beats_committed(self):
        self.config(".zethus-team", ".github/zethus.config.json")
        self.config(".zethus-mine", "_home/.copilot/zethus/config.json", root=self.tmp)
        got = self.root()
        self.assertEqual((got.value, got.source), (".zethus-mine", "~/.copilot/zethus/config.json"))

    def test_a_personal_empty_value_keeps_docs_committed(self):
        self.config(".zethus-team", ".github/zethus.config.json")
        self.config("")
        self.assertFalse(self.root().local)

    def test_spec_and_adr_dirs_are_read_relative_to_the_folder(self):
        self.config(".copilot/zethus")
        got = self.root()
        config = {"spec": {"dir": "specs"}}
        self.assertEqual(got.spec_dir(config), self.repo / ".copilot" / "zethus" / "specs")
        self.assertEqual(got.adr_dir(config), self.repo / ".copilot" / "zethus" / "docs" / "adr")

    def test_linked_worktree_with_no_config_reads_the_main_checkouts(self):
        self.exclude(".copilot/")
        self.config(".copilot/zethus")
        wt = self.worktree()
        got = self.root(wt)
        self.assertTrue(got.local)
        self.assertEqual(got.source, "main checkout .copilot/zethus.config.json")
        self.assertEqual(got.checkout.resolve(), self.repo.resolve())
        self.assertEqual(got.root.resolve(), (self.repo / ".copilot" / "zethus").resolve())
        self.assertEqual(got.show(got.root), "main checkout .copilot/zethus")

    def test_the_main_checkouts_config_is_read_for_this_key_only(self):
        self.write(".copilot/zethus.config.json",
                   json.dumps({"docs": {"localDir": ".copilot/zethus"}, "identity": {"name": "Main"}}))
        wt = self.worktree()
        paths = identity.identity_config_candidates(wt)
        self.assertNotIn(self.repo / ".copilot" / "zethus.config.json", paths)

    def test_identity_keeps_its_order(self):
        env = self.tmp / "env.json"
        with unittest.mock.patch.dict("os.environ", {"ZETHUS_CONFIG": str(env)}):
            got = identity.identity_config_candidates(self.repo, "given.json")
        home = self.tmp / "_home" / ".copilot" / "zethus" / "config.json"
        self.assertEqual(got, [self.repo / "given.json", env,
                               self.repo / ".copilot" / "zethus.config.json", home,
                               self.repo / ".github" / "zethus.config.json",
                               self.repo / ".claude" / "amphion.config.json"])

    def test_outside_the_repo_is_a_usage_error_and_writes_nothing(self):
        self.exclude(".copilot/")
        before = self.status()
        for value in ("../out", "a/../../out", "/abs", str(self.tmp / "abs"), "C:/abs"):
            with self.subTest(value=value):
                self.config(value)
                with self.assertRaises(common.UsageError):
                    self.root()
                code, out = run(pointers, "--repo", str(self.repo))
                self.assertEqual(code, 2, out)
                self.assertIn("is a folder inside the repo", out)
        self.assertEqual(self.status(), before)
        self.assertFalse((self.tmp / "out").exists() or (self.tmp / "abs").exists())

    def test_windows_drives_and_shares_are_refused_on_every_os(self):
        for value in ("C:/abs", "c:docs", "D:\\notes", "\\\\host\\share\\x", "//host/share"):
            with self.subTest(value=value):
                self.assertTrue(common.local_dir_refusal(value), value)
        for value in (".copilot/zethus", "docs/local", "notes/../kept"):
            with self.subTest(value=value):
                self.assertEqual(common.local_dir_refusal(value), "", value)

    def test_the_choice_is_logged(self):
        self.config(".copilot/zethus")
        lines: list[str] = []
        common.docs_root(self.repo, log=lines.append)
        self.assertTrue(any("local .copilot/zethus from .copilot/zethus.config.json" in ln
                            for ln in lines), lines)


class Phase1Pointers(LocalDocsRepo):
    def check(self, *args: str) -> tuple[int, str]:
        return run(pointers, "--repo", str(self.repo), *args)

    def test_a_tracked_doc_linking_to_an_ignored_file_fails(self):
        self.exclude("notes/")
        self.write("notes/mine.md", "# mine\n")
        self.write("guide.md", "See [my notes](notes/mine.md).\n")
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("guide.md:1: broken pointer -> notes/mine.md (points to a file git "
                      "ignores, so it exists only on this machine)", out)

    def test_the_same_link_to_an_untracked_file_not_ignored_passes(self):
        self.write("notes/mine.md", "# mine\n")
        self.write("guide.md", "See [my notes](notes/mine.md).\n")
        code, out = self.check()
        self.assertEqual(code, 0, out)

    def test_a_backticked_ignored_path_fails_with_code_spans(self):
        self.exclude("notes/")
        self.write("notes/mine.md", "# mine\n")
        self.write("guide.md", "See `notes/mine.md` for more.\n")
        self.assertEqual(self.check()[0], 0)
        code, out = self.check("--code-spans")
        self.assertEqual(code, 1, out)
        self.assertIn("points to a file git ignores", out)

    def test_a_link_into_the_local_folder_names_it(self):
        self.exclude(".copilot/")
        self.config(".copilot/zethus")
        self.write(".copilot/zethus/docs/specs/retry.md", "# Retry\n")
        self.write("guide.md", "Plan: [spec](.copilot/zethus/docs/specs/retry.md).\n")
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("(points into the local docs folder)", out)

    def test_the_local_folder_is_walked_and_its_own_links_checked(self):
        self.exclude(".copilot/")
        self.config(".copilot/zethus")
        self.write(".copilot/zethus/docs/adr/2026-01-15-use-outbox.md", "# ADR\n")
        self.write(".copilot/zethus/docs/specs/retry.md",
                   "[adr](../adr/2026-01-15-use-outbox.md), [code](../../../../README.md), "
                   "[gone](../adr/missing.md)\n")
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn(".copilot/zethus/docs/specs/retry.md:1: broken pointer -> "
                      "../adr/missing.md (does not exist)", out)
        self.assertNotIn("ignores", out)                  # local to local is fine
        self.assertNotIn("use-outbox.md (", out)
        self.assertIn("3 Markdown file(s)", out)          # README and the 2 local docs

    def test_the_local_folder_is_walked_from_a_linked_worktree(self):
        self.exclude(".copilot/")
        self.config(".copilot/zethus")
        self.write(".copilot/zethus/docs/specs/retry.md", "[gone](../adr/missing.md)\n")
        wt = self.worktree()
        code, out = run(pointers, "--repo", str(wt))
        self.assertEqual(code, 1, out)
        self.assertIn("main checkout .copilot/zethus/docs/specs/retry.md:1: broken pointer -> "
                      "../adr/missing.md (does not exist)", out)

    def test_without_the_key_the_output_is_as_before(self):
        self.write("guide.md", "See [readme](README.md).\n")
        code, out = self.check()
        self.assertEqual((code, out), (0, "2 Markdown file(s), 1 pointer(s) checked, 0 broken\n"))


class Phase1LocalLeaks(LocalDocsRepo):
    def setUp(self):
        super().setUp()
        self.exclude(".copilot/")
        self.config(".copilot/zethus")
        self.write(".copilot/zethus/docs/specs/retry-webhooks.md", "# Retry webhooks\n")
        self.write(".copilot/zethus/docs/specs/retry.md", "# Retry\n")
        self.write(".copilot/zethus/docs/adr/2026-01-15-use-outbox.md", "# ADR\n")
        self.write(".copilot/zethus/docs/adr/README.md", "# index\n")
        git(self.repo, "checkout", "-q", "-b", "feature/x")

    def leaks(self, *extra: str) -> tuple[int, str]:
        return run(pointers, "--repo", str(self.repo), "--local-leaks", "develop", *extra)

    def commit(self, rel: str, text: str, message: str = "change") -> None:
        self.write(rel, text)
        git(self.repo, "add", rel)
        git(self.repo, "commit", "-q", "-m", message)

    def test_clean_branch_passes(self):
        self.commit("src/app.txt", "retry the call; see .copilot/zethus.config.json\n",
                    "feat: retry failed calls")
        body = self.write("body.md", "Retry failed calls. The spec is kept locally.\n", self.tmp)
        code, out = self.leaks("--body-file", str(body))
        self.assertEqual(code, 0, out)
        self.assertIn("local leaks (merge-base ", out)
        self.assertTrue(out.rstrip().endswith(": 0"), out)

    def test_an_added_line_naming_a_spec_file_fails(self):
        self.commit("src/app.txt", "line one\n// per retry-webhooks.md\n")
        code, out = self.leaks()
        self.assertEqual(code, 1, out)
        self.assertIn("leak: src/app.txt:2: an added line names 'retry-webhooks.md' (local: "
                      ".copilot/zethus/docs/specs/retry-webhooks.md)", out)

    def test_an_uncommitted_added_line_counts(self):
        self.write("README.md", "# Repo\n\nSee docs/specs/retry.md for the plan.\nretry.md\n")
        code, out = self.leaks()
        self.assertEqual(code, 1, out)
        self.assertIn("README.md:4: an added line names 'retry.md'", out)

    def test_an_adr_id_and_the_folder_path_fail(self):
        self.commit("notes.txt", "decided in 2026-01-15-use-outbox\nkept in .copilot/zethus/docs\n")
        code, out = self.leaks()
        self.assertEqual(code, 1, out)
        self.assertIn("notes.txt:1: an added line names '2026-01-15-use-outbox'", out)
        self.assertIn("notes.txt:2: an added line names '.copilot/zethus'", out)

    def test_a_commit_message_fails(self):
        self.commit("src/app.txt", "x\n", "feat: outbox\n\nPer 2026-01-15-use-outbox.")
        code, out = self.leaks()
        self.assertEqual(code, 1, out)
        self.assertRegex(out, r"leak: commit [0-9a-f]{10}: its message names "
                              r"'2026-01-15-use-outbox'")

    def test_a_body_file_fails(self):
        body = self.write("body.md", "## What\n\nSee retry-webhooks for the plan.\n", self.tmp)
        code, out = self.leaks("--body-file", str(body))
        self.assertEqual(code, 1, out)
        self.assertIn("leak: body body.md:3: names 'retry-webhooks'", out)

    def test_a_one_word_slug_and_the_index_are_not_needles(self):
        self.commit("src/app.txt", "retry the call\nsee README.md\n")
        self.assertEqual(self.leaks()[0], 0)

    def test_a_removed_line_is_not_a_leak(self):
        self.commit("src/app.txt", "per retry.md\n")
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "merge", "-q", "--no-ff", "-m", "merge", "feature/x")
        git(self.repo, "checkout", "-q", "-b", "feature/y")
        self.commit("src/app.txt", "per the plan\n")
        self.assertEqual(self.leaks()[0], 0)

    def test_without_the_key_there_is_nothing_to_check(self):
        self.config("")
        self.commit("src/app.txt", "per retry-webhooks.md\n")
        code, out = self.leaks()
        self.assertEqual(code, 0, out)
        self.assertIn("docs.localDir is not set, so no doc is local; nothing to check", out)

    def test_an_unknown_base_is_a_usage_error(self):
        code, out = run(pointers, "--repo", str(self.repo), "--local-leaks", "nope")
        self.assertEqual(code, 2, out)

    def test_body_file_needs_local_leaks(self):
        with self.assertRaises(SystemExit) as raised, \
                unittest.mock.patch("sys.stderr"):
            run(pointers, "--repo", str(self.repo), "--body-file", "x.md")
        self.assertEqual(raised.exception.code, 2)


SIGNED_SPEC = ("# Change\n\n**Status:** SIGNED-OFF · **Owner:** alice\n\n## Phases\n\n"
               "| Phase | What | Behaviour change | Verified by |\n|---|---|---|---|\n"
               "| 0 | Add the test | None | x |\n| 1 | Remediate the lint findings | Fix | y |\n\n"
               "## Pre-existing gate failures\n\nNone — green base.\n\n"
               "## Gate remediation\n\n| Gate | Remediation phase | Ruling | Approved |\n"
               "|---|---|---|---|\n| lint | Phase 1 | push-red | yes — alice, 2026-01-01 |\n\n"
               "## Test plan\n\nt\n")


class Phase2Writers(LocalDocsRepo):
    def setUp(self):
        super().setUp()
        git_identity(self.tmp / "_home", "alice")

    def local(self):
        self.exclude(".copilot/")
        self.config(".copilot/zethus")

    def test_with_the_key_set_and_ignored_nothing_tracked_is_added(self):
        self.local()
        code, out = run(spec_mod, "full", "Retry webhooks", "--repo", str(self.repo),
                        "--owner", "alice", "--date", "2026-01-15")
        self.assertEqual(code, 0, out)
        self.assertIn("created .copilot/zethus/docs/specs/retry-webhooks.md (local, not tracked) "
                      "(full, DRAFT)", out)
        code, out = run(adr_mod, "Use the outbox", "--repo", str(self.repo), "--deciders", "alice",
                        "--date", "2026-01-15")
        self.assertEqual(code, 0, out)
        self.assertIn("created .copilot/zethus/docs/adr/2026-01-15-use-the-outbox.md (local, not "
                      "tracked)", out)
        self.assertIn("indexed in .copilot/zethus/docs/adr/README.md (local, not tracked)", out)
        folder = self.repo / ".copilot" / "zethus" / "docs"
        self.assertTrue((folder / "specs" / "retry-webhooks.md").is_file())
        self.assertTrue((folder / "adr" / "README.md").is_file())
        self.assertFalse((self.repo / "docs").exists())
        self.assertEqual(self.status(), "")                     # the headline: zero tracked files

    def test_spec_dir_and_dir_are_relative_to_the_folder(self):
        self.local()
        code, out = run(spec_mod, "minimum", "Trim", "--repo", str(self.repo), "--owner", "alice",
                        "--dir", "plans")
        self.assertEqual(code, 0, out)
        self.assertTrue((self.repo / ".copilot" / "zethus" / "plans" / "trim.md").is_file())

    def test_not_ignored_writes_nothing_until_exclude(self):
        self.config(".zethus-docs", ".github/zethus.config.json")
        for module, args in ((spec_mod, ["full", "Retry webhooks", "--owner", "alice"]),
                             (adr_mod, ["Use the outbox", "--deciders", "alice"])):
            code, out = run(module, *args, "--repo", str(self.repo))
            self.assertEqual(code, 2, out)
            self.assertIn("would be seen by git", out)
            self.assertIn("Add the line /.zethus-docs/ to .git/info/exclude", out)
            self.assertIn("docs-location.py --exclude", out)
        self.assertFalse((self.repo / ".zethus-docs").exists())
        code, out = run(location, "--repo", str(self.repo), "--exclude", "--log", "off")
        self.assertEqual(code, 0, out)
        self.assertIn("added /.zethus-docs/ to .git/info/exclude", out)
        exclude = (self.repo / ".git" / "info" / "exclude").read_text(encoding="utf-8")
        self.assertEqual(exclude.count("/.zethus-docs/"), 1)
        code, out = run(location, "--repo", str(self.repo), "--exclude", "--log", "off")
        self.assertEqual(code, 0, out)
        self.assertIn("already ignored by git", out)
        self.assertEqual((self.repo / ".git" / "info" / "exclude").read_text(encoding="utf-8"),
                         exclude)
        for module, args in ((spec_mod, ["full", "Retry webhooks", "--owner", "alice"]),
                             (adr_mod, ["Use the outbox", "--deciders", "alice"])):
            code, out = run(module, *args, "--repo", str(self.repo))
            self.assertEqual(code, 0, out)
        self.assertEqual(self.status(), "?? .github/zethus.config.json\n")

    def test_exclude_without_the_key_is_a_usage_error(self):
        code, out = run(location, "--repo", str(self.repo), "--exclude", "--log", "off")
        self.assertEqual(code, 2, out)
        self.assertIn("no local docs folder to exclude", out)

    def test_exclude_from_a_linked_worktree_writes_the_shared_exclude_file(self):
        self.config(".zethus-docs")
        wt = self.worktree()
        code, out = run(location, "--repo", str(wt), "--exclude", "--log", "off")
        self.assertEqual(code, 0, out)
        self.assertIn("/.zethus-docs/", (self.repo / ".git" / "info" / "exclude").read_text(
            encoding="utf-8"))
        code, out = run(spec_mod, "full", "Retry", "--repo", str(wt), "--owner", "alice")
        self.assertEqual(code, 0, out)
        self.assertIn("created main checkout .zethus-docs/docs/specs/retry.md (local, not tracked)",
                      out)
        self.assertTrue((self.repo / ".zethus-docs" / "docs" / "specs" / "retry.md").is_file())
        self.assertEqual(self.status(wt), "")

    def test_without_the_key_the_paths_output_and_bytes_are_as_before(self):
        code, out = run(spec_mod, "full", "Retry webhooks", "--repo", str(self.repo),
                        "--owner", "alice", "--date", "2026-01-15")
        self.assertEqual(code, 0, out)
        self.assertEqual(out.splitlines()[0], "created docs/specs/retry-webhooks.md (full, DRAFT)")
        committed = (self.repo / "docs" / "specs" / "retry-webhooks.md").read_bytes()
        code, out = run(adr_mod, "Use the outbox", "--repo", str(self.repo), "--deciders", "alice",
                        "--date", "2026-01-15")
        self.assertEqual(code, 0, out)
        self.assertEqual(out.splitlines()[0], "created docs/adr/2026-01-15-use-the-outbox.md")
        self.assertEqual(out.splitlines()[-1], "indexed in docs/adr/README.md")
        adr_committed = (self.repo / "docs" / "adr" / "2026-01-15-use-the-outbox.md").read_bytes()
        self.local()                                   # the same files, written locally
        run(spec_mod, "full", "Retry webhooks", "--repo", str(self.repo), "--owner", "alice",
            "--date", "2026-01-15")
        run(adr_mod, "Use the outbox", "--repo", str(self.repo), "--deciders", "alice",
            "--date", "2026-01-15")
        folder = self.repo / ".copilot" / "zethus" / "docs"
        self.assertEqual((folder / "specs" / "retry-webhooks.md").read_bytes(), committed)
        self.assertEqual((folder / "adr" / "2026-01-15-use-the-outbox.md").read_bytes(),
                         adr_committed)

    def test_the_mnemosyne_pointer_is_marked_local(self):
        seen = []
        fake = types.ModuleType("mnemosyne.candidates")
        fake.record_adr = lambda repo, adr_id, pointer, **kw: seen.append(pointer)
        package = types.ModuleType("mnemosyne")
        package.candidates = fake
        with unittest.mock.patch.dict(sys.modules, {"mnemosyne": package,
                                                    "mnemosyne.candidates": fake}):
            run(adr_mod, "Committed one", "--repo", str(self.repo), "--deciders", "alice",
                "--date", "2026-01-15")
            self.local()
            run(adr_mod, "Local one", "--repo", str(self.repo), "--deciders", "alice",
                "--date", "2026-01-15")
        self.assertEqual(seen, ["docs/adr/2026-01-15-committed-one.md",
                                "local:docs/adr/2026-01-15-local-one.md"])


class Phase2Readers(LocalDocsRepo):
    def setUp(self):
        super().setUp()
        self.exclude(".copilot/")
        self.write(".github/zethus.config.json", json.dumps({"gates": {"steps": [
            {"name": "lint", "command": py("import sys; sys.exit(1)")},
            {"name": "test", "command": py("pass")}]}}))

    def test_a_waiver_found_only_locally_is_honoured_and_said_to_be_local(self):
        self.write(".copilot/zethus/docs/specs/change.md", SIGNED_SPEC)
        code, out = run(gates_mod, "--repo", str(self.repo))
        self.assertEqual(code, 1, out)                       # no key: the folder is not read
        self.config(".copilot/zethus")
        code, out = run(gates_mod, "--repo", str(self.repo))
        self.assertEqual(code, 4, out)
        self.assertIn("red allowed by the plan (.copilot/zethus/docs/specs/change.md, a local "
                      "spec: state this ruling in full in the PR body)", out)

    def test_a_committed_waiver_still_applies_after_the_switch(self):
        self.write("docs/specs/change.md", SIGNED_SPEC)
        self.config(".copilot/zethus")
        code, out = run(gates_mod, "--repo", str(self.repo))
        self.assertEqual(code, 4, out)
        self.assertIn("red allowed by the plan (docs/specs/change.md)", out)

    def test_gate_remediation_check_finds_live_specs_in_both_places(self):
        self.write(".copilot/zethus/docs/specs/local.md", SIGNED_SPEC)
        self.write("docs/specs/committed.md", SIGNED_SPEC)
        self.config(".copilot/zethus")
        code, out = run(remediation, "--repo", str(self.repo))
        self.assertIn(".copilot/zethus/docs/specs/local.md", out)
        self.assertIn("docs/specs/committed.md", out)
        self.config("")
        code, out = run(remediation, "--repo", str(self.repo))
        self.assertNotIn(".copilot/zethus/docs/specs/local.md", out)


class Phase2Scope(unittest.TestCase):
    def setUp(self):
        from tests.test_zethus_phase_minus_one import FOO_LF, Repo, git as git_p1
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        isolate_home(self, Path(self._tmp.name) / "_home")
        self.repo = Repo(self)
        self.assertEqual(self.repo.baseline("survey")[0], 1)
        git_p1(self.repo.root, "switch", "-q", "-c", "phase-minus-1")
        (self.repo.root / "src" / "Foo.java").write_bytes(FOO_LF)
        spec = self.repo.root / "docs" / "specs" / "retry.md"
        spec.parent.mkdir(parents=True)
        spec.write_text("# Retry\n", encoding="utf-8")
        with open(self.repo.root / ".git" / "info" / "exclude", "a", encoding="utf-8") as fh:
            fh.write(".copilot/\n")

    def test_a_tracked_spec_dir_change_is_exempt_only_in_committed_mode(self):
        code, out = self.repo.baseline("scope")
        self.assertEqual(code, 0, out)
        config = self.repo.root / ".copilot" / "zethus.config.json"
        config.parent.mkdir()
        config.write_text(json.dumps({"docs": {"localDir": ".copilot/zethus"}}), encoding="utf-8")
        code, out = self.repo.baseline("scope")
        self.assertEqual(code, 1, out)
        self.assertIn("docs/specs/retry.md: no finding names it", out)


class Phase2SessionStart(LocalDocsRepo):
    def before(self, cwd: str) -> str:
        """The agreement as the hook built it before local docs, for the byte-for-byte pin."""
        root = hook.ROOT.as_posix()
        text = (hook.ROOT / "copilot-instructions.md").read_text(encoding="utf-8")
        text = text.replace("<kit root>", root).replace("`.github/skills/`", f"`{root}/skills/`")
        return (f"{text}\n\n## Where the Zethus kit is\n\n"
                f"Zethus kit root: `{root}`. Plugin version: {hook.version()}. Scripts: `{root}/scripts/`. Templates: `{root}/templates/`. "
                "Wherever a skill or the agent writes `<kit root>`, use this path. Config is the first "
                "found of `.github/zethus.config.json`, `$ZETHUS_CONFIG`, `.copilot/zethus.config.json`, "
                "`.claude/amphion.config.json` and `~/.copilot/zethus/config.json`."
                f"\n\n## Who you are working for\n\n{hook.working_for(cwd)}")

    def test_without_the_key_the_text_is_unchanged(self):
        self.assertEqual(hook.agreement(str(self.repo)), self.before(str(self.repo)))

    def test_with_the_key_it_gains_the_one_paragraph(self):
        self.config(".copilot/zethus")
        self.config(".zethus-team", ".github/zethus.config.json")
        text = hook.agreement(str(self.repo))
        self.assertIn("Specs and ADRs are local: they go under `.copilot/zethus` (docs.localDir, "
                      "from .copilot/zethus.config.json; it overrides .github/zethus.config.json = "
                      "'.zethus-team').", text)
        self.assertIn("--local-leaks <base>", text)
        self.assertIn("The folder is NOT ignored by git yet", text)
        self.assertIn("docs-location.py --exclude", text)
        self.exclude(".copilot/")
        text = hook.agreement(str(self.repo))
        self.assertNotIn("NOT ignored", text)
        head, _, rest = self.before(str(self.repo)).partition("\n\n## Who you are working for")
        self.assertTrue(text.startswith(head + "\n\nSpecs and ADRs are local"), text[-2000:])
        self.assertTrue(text.endswith("\n\n## Who you are working for" + rest))
        self.assertEqual(text.count("\n\n"), self.before(str(self.repo)).count("\n\n") + 1)

    def test_a_refused_value_is_said_not_raised(self):
        self.config("../outside")
        self.assertIn("Local docs: docs.localDir '../outside'", hook.agreement(str(self.repo)))


class Phase2AgentAndDocs(unittest.TestCase):
    def test_the_agent_names_the_key_in_both_copies(self):
        for path in (KIT / "com.github.copilot" / "agents" / "zethus.agent.md",
                     KIT / "agents" / "zethus.agent.md"):
            self.assertIn("`docs.localDir`", path.read_text(encoding="utf-8"), path)

    def test_the_example_config_has_the_key_unset(self):
        config = json.loads((KIT / "zethus.config.example.json").read_text(encoding="utf-8"))
        self.assertEqual(config["docs"]["localDir"], "")

    def test_the_rules_say_no_tracked_file_links_a_local_doc(self):
        rules = (KIT / "com.github.copilot" / "rules" / "zethus-docs.instructions.md").read_text(
            encoding="utf-8")
        self.assertIn("A tracked file never links to a local-only doc", rules)
        agreement = (KIT / "copilot-instructions.md").read_text(encoding="utf-8")
        self.assertIn("docs.localDir", agreement)


class Phase3History(LocalDocsRepo):
    """The local folder as its own git repo, with no remote (question 5)."""

    def local(self):
        self.exclude(".copilot/")
        self.config(".copilot/zethus")

    @property
    def folder(self) -> Path:
        return self.repo / ".copilot" / "zethus"

    def spec(self, title: str = "Retry webhooks") -> tuple[int, str]:
        return run(spec_mod, "full", title, "--repo", str(self.repo), "--owner", "alice",
                   "--requester", "alice", "--date", "2026-01-15")

    def log(self) -> list[str]:
        return git(self.folder, "log", "--format=%s").splitlines()

    def test_exclude_makes_the_folder_a_repo_with_no_remote(self):
        self.config(".copilot/zethus")
        code, out = run(location, "--repo", str(self.repo), "--exclude", "--log", "off")
        self.assertEqual(code, 0, out)
        self.assertIn("made .copilot/zethus a git repo of its own, with no remote", out)
        self.assertTrue((self.folder / ".git").is_dir())
        self.assertEqual(git(self.folder, "remote").strip(), "")
        self.assertEqual(self.status(), "?? .copilot/zethus.config.json\n")   # only the folder
        code, out = run(location, "--repo", str(self.repo), "--exclude", "--log", "off")
        self.assertIn("already a git repo of its own", out)
        report = self.report()
        self.assertTrue(report["folders"][0]["own_repo"])

    def test_each_script_write_is_a_commit_there(self):
        self.local()
        code, out = self.spec()
        self.assertEqual(code, 0, out)
        self.assertIn("made .copilot/zethus a git repo of its own", out)   # first write inits
        self.assertRegex(out, r"committed in the local docs repo \([0-9a-f]+\)")
        code, out = run(adr_mod, "Use the outbox", "--repo", str(self.repo), "--deciders", "alice",
                        "--date", "2026-01-15")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.log(), ["adr: 2026-01-15-use-the-outbox (Proposed), by new-adr",
                                      "spec: retry-webhooks (full, DRAFT), by new-spec"])
        files = git(self.folder, "ls-files").split()
        self.assertEqual(sorted(files), ["docs/adr/2026-01-15-use-the-outbox.md",
                                         "docs/adr/README.md", "docs/specs/retry-webhooks.md"])
        self.assertEqual(self.status(), "")

    def test_a_local_spec_survives_git_clean_fdx(self):
        """F8: an excluded folder that is its own repo survives `git clean -fdx`, not `-ffdx`."""
        self.local()
        self.assertEqual(self.spec()[0], 0)
        spec = self.folder / "docs" / "specs" / "retry-webhooks.md"
        git(self.repo, "clean", "-fdx", "-q")
        self.assertTrue(spec.is_file(), "git clean -fdx deleted the local spec")
        self.assertEqual(len(self.log()), 1)
        git(self.repo, "clean", "-ffdx", "-q")
        self.assertFalse(spec.exists(), "-ffdx is documented as deleting it")

    def test_without_a_repo_git_clean_fdx_deletes_it(self):
        """F7, the reason for Phase 3: a plain excluded folder is lost to `git clean -fdx`."""
        self.local()
        spec = self.write(".copilot/zethus/docs/specs/plain.md", "# Plain\n")
        git(self.repo, "clean", "-fdx", "-q")
        self.assertFalse(spec.exists())

    def test_commit_records_a_phase_end(self):
        self.local()
        self.assertEqual(self.spec()[0], 0)
        spec = self.folder / "docs" / "specs" / "retry-webhooks.md"
        spec.write_text(spec.read_text(encoding="utf-8") + "\n- **Phase 0.** As built.\n",
                        encoding="utf-8")
        code, out = run(location, "--repo", str(self.repo), "--commit", "phase 0: report only",
                        "--log", "off")
        self.assertEqual(code, 0, out)
        self.assertRegex(out, r"committed in the local docs repo \([0-9a-f]+\)")
        self.assertEqual(self.log()[0], "phase 0: report only")
        code, out = run(location, "--repo", str(self.repo), "--commit", "phase 0 again",
                        "--log", "off")
        self.assertEqual(code, 0, out)
        self.assertIn("nothing new to commit", out)

    def test_commit_without_the_key_or_a_message_is_a_usage_error(self):
        code, out = run(location, "--repo", str(self.repo), "--commit", "x", "--log", "off")
        self.assertEqual(code, 2, out)
        self.local()
        code, out = run(location, "--repo", str(self.repo), "--commit", " ", "--log", "off")
        self.assertEqual(code, 2, out)

    def test_with_no_git_identity_the_commit_falls_back_to_zethus(self):
        self.local()
        self.assertEqual(self.spec()[0], 0)
        self.assertEqual(git(self.folder, "log", "--format=%an|%ae").strip(), "Zethus|")

    def test_committed_mode_makes_no_repo(self):
        code, out = self.spec()
        self.assertEqual(code, 0, out)
        self.assertNotIn("local docs repo", out)
        self.assertFalse((self.repo / "docs" / ".git").exists())

    def test_the_session_line_says_what_clean_deletes(self):
        self.local()
        self.assertIn("until `python", hook.agreement(str(self.repo)))
        run(location, "--repo", str(self.repo), "--exclude", "--log", "off")
        text = hook.agreement(str(self.repo))
        self.assertIn("It is a git repo of its own, so `git clean -fdx` leaves it", text)


if __name__ == "__main__":
    unittest.main()
