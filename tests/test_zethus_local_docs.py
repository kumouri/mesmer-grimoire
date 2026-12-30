"""Tests for keeping specs and ADRs local (`docs.localDir`), zethus/docs/local-docs.md.

Phase 0: `docs-location.py`, the report-only script. Every test runs in a throwaway git repo
under a throwaway home, so no developer's own config, git identity or forge account is read.
"""
from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_zethus import KIT, isolate_home, load, run

location = load(KIT / "scripts" / "docs-location.py")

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

    def test_a_path_outside_the_repo_is_reported_as_refused(self):
        for value in ("../elsewhere", "docs/../../elsewhere", str(self.tmp / "abs"), "/abs"):
            with self.subTest(value=value):
                self.config(value)
                got = self.report()
                self.assertFalse(got["local"])
                self.assertTrue(got["refused"], got)
                self.assertEqual(got["folders"], [])

    def test_a_dotdot_that_stays_inside_is_not_refused(self):
        self.config("docs/../.copilot/zethus")
        self.assertEqual(self.report()["refused"], "")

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
        self.assertIn("specs would go to .copilot/zethus/docs/specs/, ADRs to "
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


if __name__ == "__main__":
    unittest.main()
