"""CI coverage for the Zethus Copilot process kit.

Covers the core stdlib scripts (run-local-gates, new-adr, new-spec, docs-pointer-check,
base-freshness; identity has its own file, test_zethus_identity.py), the installer, and the kit's own contract: every skill's frontmatter is valid for Copilot, the minimum
spec stays a strict subset of the full one, and the kit's Markdown has no broken pointers.

Each script is loaded from its file (the names are hyphenated, so they aren't importable modules)
and driven through ``main(argv)`` against a throwaway temp repo.
"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
KIT = REPO / "zethus"
AGENT = "com.github.copilot/agents/zethus.agent.md"
DOCS_RULE = "com.github.copilot/rules/zethus-docs.instructions.md"
SCRIPTS = KIT / "scripts"

REQUIRED_SKILLS = {
    "research-existing-code", "write-spec-full", "write-spec-minimum", "write-adr",
    "fresh-eyes-investigation", "implement-phase", "test-plan", "pre-push-gates",
    "zethus-pr-description", "docs-sync-check", "zethus-conduct", "run-one-off",
}


def load(path: Path):
    name = "zethus_" + path.stem.replace("-", "_")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module          # dataclasses resolve annotations through sys.modules
    spec.loader.exec_module(module)
    return module


gates_mod = load(SCRIPTS / "run-local-gates.py")
adr_mod = load(SCRIPTS / "new-adr.py")
spec_mod = load(SCRIPTS / "new-spec.py")
pointer_mod = load(SCRIPTS / "docs-pointer-check.py")
fresh_mod = load(SCRIPTS / "base-freshness.py")
install_mod = load(KIT / "install.py")


def run(module, *argv: str) -> tuple[int, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = module.main(list(argv))
    return code, out.getvalue() + err.getvalue()


def py(code: str) -> list[str]:
    return [sys.executable, "-c", code]


def frontmatter(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not m:
        return {}
    fields = {}
    for line in m.group(1).splitlines():
        key, sep, value = line.partition(":")
        if sep and not line.startswith(" "):
            fields[key.strip()] = value.strip().strip('"')
    return fields


def headings(path: Path) -> list[str]:
    return [ln[3:].strip() for ln in path.read_text(encoding="utf-8").splitlines()
            if ln.startswith("## ")]


def isolate_home(test: unittest.TestCase, home: Path) -> None:
    """Point ``Path.home()`` at ``home`` and clear ``$ZETHUS_CONFIG``, so a developer's own
    ``~/.copilot/zethus/config.json`` can never leak into a test. Git's global config moves with
    ``HOME``, and the identity resolver's forge step (``gh api user``) is off, so no test reads the
    developer's own name or makes a network call."""
    env = {"HOME": str(home), "USERPROFILE": str(home),
           "LOCALAPPDATA": str(home / "AppData" / "Local"),
           "ZETHUS_IDENTITY_FORGE": "off"}
    patcher = mock.patch.dict(os.environ, env)
    patcher.start()
    test.addCleanup(patcher.stop)
    os.environ.pop("ZETHUS_CONFIG", None)       # restored by the patcher on cleanup


class TempRepo(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self._tmp.name)
        isolate_home(self, self.repo / "_home")

    def tearDown(self):
        self._tmp.cleanup()

    def config(self, data: dict, where: str = ".github/zethus.config.json") -> None:
        path = self.repo / where
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")

    def write(self, rel: str, text: str = "") -> Path:
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path


class RunLocalGates(TempRepo):
    def gates(self, *argv):
        return run(gates_mod, "--repo", str(self.repo), *argv)

    def test_all_pass_is_full_green(self):
        self.config({"gates": {"steps": [{"name": "a", "command": py("pass")},
                                         {"name": "b", "command": py("pass")}]}})
        code, out = self.gates()
        self.assertEqual(code, 0, out)
        self.assertIn("| a | PASS |", out)
        self.assertIn("GREEN — every gate ran and passed", out)

    def test_failure_is_red_and_shows_output_tail(self):
        self.config({"gates": {"steps": [
            {"name": "ok", "command": py("pass")},
            {"name": "broken", "command": py("print('boom-marker'); raise SystemExit(3)")},
        ]}})
        code, out = self.gates()
        self.assertEqual(code, 1, out)
        self.assertIn("| broken | FAIL |", out)
        self.assertIn("exit 3", out)
        self.assertIn("RED — fix before pushing: broken", out)
        self.assertIn("boom-marker", out)

    def test_missing_tool_is_skip_not_green(self):
        self.config({"gates": {"steps": [
            {"name": "ok", "command": py("pass")},
            {"name": "ghost", "command": "zethus-no-such-tool-xyz --check"},
        ]}})
        code, out = self.gates()
        self.assertEqual(code, 3, out)
        self.assertIn("| ghost | SKIP |", out)
        self.assertIn("NOT checked: ghost", out)
        self.assertNotIn("every gate ran", out)

    def test_expected_nonzero_exit_passes(self):
        self.config({"gates": {"steps": [
            {"name": "grep-none", "command": py("raise SystemExit(1)"), "exitCode": 1}]}})
        code, out = self.gates()
        self.assertEqual(code, 0, out)
        self.assertIn("exit 1 (expected)", out)

    def test_amphion_config_is_read_and_prose_checks_are_manual(self):
        self.config({"gates": {"test": py("pass"), "mandatedChecks": [
            {"name": "no-todo", "command": "git grep TODO", "expect": "0 hits"}]}},
            where=".claude/amphion.config.json")
        code, out = self.gates()
        self.assertEqual(code, 3, out)
        self.assertIn(".claude/amphion.config.json", out)
        self.assertIn("| test | PASS |", out)
        self.assertIn("| no-todo | MANUAL |", out)
        self.assertIn("expect: 0 hits", out)

    def test_zethus_config_wins_over_amphion(self):
        self.config({"gates": {"steps": [{"name": "mine", "command": py("pass")}]}})
        self.config({"gates": {"test": py("raise SystemExit(1)")}}, where=".claude/amphion.config.json")
        code, out = self.gates()
        self.assertEqual(code, 0, out)
        self.assertIn("| mine | PASS |", out)

    def test_no_gates_is_not_green(self):
        code, out = self.gates()
        self.assertEqual(code, 2)
        self.assertIn("no gates found", out)

    def test_only_selects_and_says_partial(self):
        self.config({"gates": {"steps": [{"name": "a", "command": py("pass")},
                                         {"name": "b", "command": py("raise SystemExit(1)")}]}})
        code, out = self.gates("--only", "a")
        self.assertEqual(code, 0, out)
        self.assertIn("not a full run", out)
        self.assertNotIn("| b |", out)

    def test_only_unknown_gate_is_usage_error(self):
        self.config({"gates": {"steps": [{"name": "a", "command": py("pass")}]}})
        code, out = self.gates("--only", "nope")
        self.assertEqual(code, 2)
        self.assertIn("unknown gate", out)

    def test_invalid_config_is_usage_error(self):
        self.write(".github/zethus.config.json", "{not json")
        code, out = self.gates()
        self.assertEqual(code, 2)
        self.assertIn("not valid JSON", out)

    def test_discovers_package_json_scripts_with_lockfile_manager(self):
        self.write("package.json", json.dumps({"scripts": {"test": "x", "lint": "y", "dev": "z"}}))
        self.write("yarn.lock")
        code, out = self.gates("--list")
        self.assertEqual(code, 0, out)
        names = [ln.split("\t")[0] for ln in out.strip().splitlines()]
        self.assertEqual(names, ["lint", "test"])
        self.assertIn("yarn run lint", out)

    def test_discovers_python_unittest_or_pytest(self):
        self.write("tests/test_x.py", "")
        _, out = self.gates("--list")
        self.assertIn("python -m unittest", out)
        self.assertNotIn(sys.executable, out, "interpreter path would leak into pasted tables")
        self.write("pyproject.toml", "[tool.pytest.ini_options]\n")
        _, out = self.gates("--list")
        self.assertIn("pytest", out)
        self.assertNotIn("unittest", out)

    def test_header_reports_tree_state(self):
        self.config({"gates": {"steps": [{"name": "a", "command": py("pass")}]}})
        _, out = self.gates()
        first = out.splitlines()[0]
        self.assertTrue("not a git work tree" in first or "working tree" in first, first)


def git_identity(home: Path, name: str) -> None:
    """Give the throwaway home a global git ``user.name``: step 2 of the identity resolver."""
    home.mkdir(parents=True, exist_ok=True)
    (home / ".gitconfig").write_text(f"[user]\n\tname = {name}\n", encoding="utf-8")


class NewAdr(TempRepo):
    def setUp(self):
        super().setUp()
        git_identity(self.repo / "_home", "Alex Example")

    def adr(self, *argv):
        return run(adr_mod, "--repo", str(self.repo), *argv)

    def test_creates_date_keyed_record_and_index(self):
        code, out = self.adr("Use the outbox pattern", "--date", "2026-01-15", "--deciders", "Team A")
        self.assertEqual(code, 0, out)
        path = self.repo / "docs/adr/2026-01-15-use-the-outbox-pattern.md"
        text = path.read_text(encoding="utf-8")
        self.assertIn("# 2026-01-15-use-the-outbox-pattern: Use the outbox pattern", text)
        self.assertIn("| Status | Proposed |", text)
        self.assertIn("| Deciders | Team A |", text)
        self.assertIn("| Recorded by | Zethus (AI agent) |", text)
        self.assertNotIn("{{", text)
        index = (self.repo / "docs/adr/README.md").read_text(encoding="utf-8")
        self.assertIn("| ID | Title | Status | Date |", index)
        self.assertIn("[2026-01-15-use-the-outbox-pattern](2026-01-15-use-the-outbox-pattern.md)", index)

    def test_second_record_appends_and_escapes_pipes(self):
        self.adr("First", "--date", "2026-01-15")
        self.adr("Pick A | B", "--date", "2026-01-16", "--status", "Accepted")
        index = (self.repo / "docs/adr/README.md").read_text(encoding="utf-8")
        self.assertEqual(index.count("| ID | Title |"), 1)
        self.assertIn("| Pick A \\| B | Accepted | 2026-01-16 |", index)

    def test_refuses_to_overwrite(self):
        self.adr("Same", "--date", "2026-01-15")
        path = self.repo / "docs/adr/2026-01-15-same.md"
        path.write_text("hand edited", encoding="utf-8")
        code, out = self.adr("Same", "--date", "2026-01-15")
        self.assertEqual(code, 2)
        self.assertIn("refusing to overwrite", out)
        self.assertEqual(path.read_text(encoding="utf-8"), "hand edited")

    def test_rejects_bad_date_and_empty_title(self):
        self.assertEqual(self.adr("X", "--date", "15/01/2026")[0], 2)
        self.assertEqual(self.adr("X", "--date", "2026-02-30")[0], 2)
        self.assertEqual(self.adr("!!!")[0], 2)
        self.assertFalse((self.repo / "docs").exists())

    def test_config_dir_and_no_index(self):
        self.config({"adr": {"dir": "decisions"}})
        code, _ = self.adr("Thing", "--date", "2026-01-15", "--no-index")
        self.assertEqual(code, 0)
        self.assertTrue((self.repo / "decisions/2026-01-15-thing.md").is_file())
        self.assertFalse((self.repo / "decisions/README.md").exists())


class NewSpec(TempRepo):
    def setUp(self):
        super().setUp()
        git_identity(self.repo / "_home", "Alex Example")

    def spec(self, *argv):
        return run(spec_mod, "--repo", str(self.repo), *argv)

    def test_full_and_minimum_are_created_as_draft(self):
        for kind in ("full", "minimum"):
            code, out = self.spec(kind, f"Retry webhooks {kind}", "--owner", "Payments",
                                  "--date", "2026-01-15")
            self.assertEqual(code, 0, out)
            text = (self.repo / f"docs/specs/retry-webhooks-{kind}.md").read_text(encoding="utf-8")
            self.assertIn(f"# Retry webhooks {kind}", text)
            self.assertIn("**Status:** DRAFT", text)
            self.assertIn("**Owner:** Payments", text)
            self.assertIn("**Requested by:** Alex Example", text)
            self.assertNotIn("{{", text)

    def test_refuses_to_overwrite(self):
        self.spec("minimum", "Thing")
        code, out = self.spec("full", "Thing")
        self.assertEqual(code, 2)
        self.assertIn("refusing to overwrite", out)

    def test_config_dir(self):
        self.config({"spec": {"dir": "design"}})
        self.assertEqual(self.spec("minimum", "Thing")[0], 0)
        self.assertTrue((self.repo / "design/thing.md").is_file())


class DocsPointerCheck(TempRepo):
    def check(self, *argv):
        return run(pointer_mod, "--repo", str(self.repo), *argv)

    def test_clean_links_pass(self):
        self.write("docs/guide.md", "# Guide\n")
        self.write("README.md", "See [the guide](docs/guide.md#setup), [site](https://example.com), "
                                "[top](#readme) and [dir](docs/).\n")
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertIn("0 broken", out)

    def test_broken_link_reported_with_line(self):
        self.write("README.md", "# T\n\nSee [gone](docs/missing.md).\n")
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("README.md:3: broken pointer -> docs/missing.md (does not exist)", out)

    def test_case_mismatch_is_broken(self):
        self.write("docs/Guide.md", "# Guide\n")
        self.write("README.md", "[g](docs/guide.md)\n")
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("case mismatch", out)

    def test_code_is_ignored(self):
        self.write("README.md", "```\n[x](nope.md)\n```\n\n`[y](nope2.md)`\n\n~~~md\n[z](n.md)\n~~~\n")
        code, out = self.check()
        self.assertEqual(code, 0, out)

    def test_reference_definitions_and_escape(self):
        self.write("sub/a.md", "[ref]: ../missing.md\n\n[out](../../outside.md)\n")
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("missing.md (does not exist)", out)
        self.assertIn("points outside the repository", out)

    def test_code_spans_opt_in(self):
        self.write("src/app.py", "")
        self.write("README.md", "Edit `src/app.py:10` not `src/gone.py`, e.g. `npm run lint`.\n")
        self.assertEqual(self.check()[0], 0)
        code, out = self.check("--code-spans")
        self.assertEqual(code, 1)
        self.assertIn("`src/gone.py`", out)
        self.assertNotIn("app.py", out.split("broken pointer")[-1].split("\n")[0])

    def test_ignore_glob(self):
        self.write("CHANGELOG.md", "[old](gone.md)\n")
        self.assertEqual(self.check("--ignore", "CHANGELOG.md")[0], 0)

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_sync_base_reports_stale_docs(self):
        def git(*args):
            subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=t",
                            "-c", "user.email=t@example.com", *args],
                           check=True, capture_output=True)
        git("init", "-q", "-b", "base")
        self.write("README.md", "# App\n")
        self.write("api/README.md", "# API\n")
        self.write("api/handler.py", "x = 1\n")
        self.write("cli/main.py", "y = 1\n")
        self.config({"docSync": {"map": [
            {"doc": "README.md", "describes": ["cli/*"]},
            {"doc": "api/README.md", "describes": ["api/*.py"]}]}})
        git("add", "-A")
        git("commit", "-q", "-m", "init")
        git("checkout", "-q", "-b", "work")
        self.write("api/handler.py", "x = 2\n")
        self.write("cli/main.py", "y = 2\n")
        self.write("README.md", "# App v2\n")
        code, out = self.check("--sync-base", "base")
        self.assertEqual(code, 0, out)
        self.assertIn("REVIEW   api/README.md — describes changed: api/handler.py", out)
        self.assertIn("UPDATED  README.md", out)

        code, out = self.check("--sync-base", "no-such-ref")
        self.assertEqual(code, 0)
        self.assertIn("docs sync: no answer", out)


@unittest.skipUnless(shutil.which("git"), "git not installed")
class BaseFreshness(TempRepo):
    """A real bare "origin" and a clone of it, so fetch, rev-list and merge-base run for real."""

    def setUp(self):
        super().setUp()
        self.origin = self.repo / "_origin.git"
        self.seed = self.repo / "_seed"
        self.work = self.repo / "work"
        self.git(self.repo, "init", "-q", "--bare", "-b", "main", str(self.origin))
        self.git(self.repo, "clone", "-q", str(self.origin), str(self.seed))
        self.commit(self.seed, "a.txt", "init")
        self.git(self.seed, "push", "-q", "origin", "HEAD:main", "HEAD:develop")
        self.git(self.repo, "clone", "-q", str(self.origin), str(self.work))
        self.git(self.work, "checkout", "-q", "-b", "feature/x", "origin/develop")
        self.commit(self.work, "mine.txt", "my change")

    def git(self, where: Path, *args: str) -> str:
        return subprocess.run(["git", "-C", str(where), "-c", "user.name=t",
                               "-c", "user.email=t@example.com", *args],
                              check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, where: Path, name: str, text: str) -> None:
        (where / name).write_text(text + "\n", encoding="utf-8")
        self.git(where, "add", name)
        self.git(where, "commit", "-q", "-m", text)

    def land_on_base(self, n: int, branch: str = "develop") -> None:
        """Someone else merges ``n`` commits into the base on the remote."""
        self.git(self.seed, "fetch", "-q", "origin")
        self.git(self.seed, "checkout", "-q", "-B", branch, f"origin/{branch}")
        for i in range(n):
            self.commit(self.seed, f"theirs-{branch}-{i}-{os.urandom(3).hex()}.txt", f"theirs {i}")
        self.git(self.seed, "push", "-q", "origin", branch)

    def set_config(self, branch_model: dict) -> None:
        path = self.work / ".copilot/zethus.config.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"branchModel": branch_model}), encoding="utf-8")
        exclude = self.git(self.work, "rev-parse", "--git-path", "info/exclude")
        with open(self.work / exclude, "a", encoding="utf-8") as fh:
            fh.write(".copilot/\n")

    def check(self, *argv):
        return run(fresh_mod, "--repo", str(self.work), *argv)

    def test_fresh_branch_passes_and_names_the_merge_base(self):
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertIn("style branch-per-change · update merge · base origin/develop", out)
        self.assertIn("behind   0 commit(s)", out)
        self.assertIn("ahead    1 commit(s)", out)
        mb = self.git(self.work, "merge-base", "HEAD", "origin/develop")
        self.assertIn(f"diff base (merge-base) {mb[:12]}", out)
        self.assertIn("FRESH", out)

    def test_any_commit_behind_is_stale_by_default_and_the_fetch_finds_it(self):
        self.land_on_base(1)
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("STALE — 1 commit(s) behind origin/develop", out)
        self.assertIn("Bringing the branch up to date now, before any other work", out)
        self.assertIn("git merge origin/develop on this branch, a merge commit", out,
                      "a merge from the base, by default")
        self.assertIn("re-run base-freshness to confirm", out)
        self.assertIn("Nothing is rewritten, so no force push", out)
        self.assertNotIn("force-with-lease", out)
        self.assertNotIn("Approval wall", out, "a merge needs no approval of its own")

    def test_no_fetch_reports_the_last_fetch_and_says_so(self):
        self.land_on_base(2)
        code, out = self.check("--no-fetch")
        self.assertEqual(code, 0, out)
        self.assertIn("NOT fetched", out)

    def test_max_behind_is_the_threshold(self):
        self.land_on_base(2)
        self.set_config({"maxBehind": 2})
        self.assertEqual(self.check()[0], 0)
        self.land_on_base(1)
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("(allowed: 2)", out)
        self.assertEqual(self.check("--max-behind", "5")[0], 0, "the flag overrides config")

    def test_rebase_style_with_no_update_key_merges_and_pushes_plainly(self):
        """An install whose config says style "rebase", and nothing about updating, merges."""
        self.set_config({"style": "rebase"})
        self.git(self.work, "push", "-q", "-u", "origin", "feature/x")
        self.land_on_base(1)
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("style rebase · update merge", out)
        self.assertIn("git merge origin/develop on this branch", out)
        self.assertNotIn("git rebase", out)
        self.assertNotIn("force-with-lease", out)

        self.git(self.work, "merge", "-q", "--no-edit", "origin/develop")
        code, out = self.check()
        self.assertEqual(code, 0, out)
        new_base = self.git(self.work, "rev-parse", "origin/develop")
        self.assertIn(f"diff base (merge-base) {new_base[:12]}", out, "the base moved with it")
        self.assertIn("upstream origin/feature/x — contained in HEAD: a plain push", out,
                      "nothing was rewritten")

    def test_rebase_update_advice_and_rewritten_branch(self):
        self.set_config({"style": "rebase", "update": "rebase"})
        self.git(self.work, "push", "-q", "-u", "origin", "feature/x")
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertIn("style rebase", out)
        self.assertIn("upstream origin/feature/x — contained in HEAD", out)

        self.land_on_base(1)
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("git rebase origin/develop (--update-refs", out)
        self.assertIn("re-run the gates, then ask for force-push approval before git push --force-with-lease and say in the PR body "
                      "that it was rebased", out)

        self.git(self.work, "rebase", "-q", "origin/develop")
        code, out = self.check()
        self.assertEqual(code, 0, out)
        new_base = self.git(self.work, "rev-parse", "origin/develop")
        self.assertIn(f"diff base (merge-base) {new_base[:12]}", out, "the base moved with it")
        self.assertIn("rewritten since the last push", out)

    def test_base_resolution(self):
        self.set_config({"base": "main"})
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertIn("base origin/main", out)
        self.assertIn("base origin/develop", self.check("--base", "develop")[1])
        code, out = self.check("--base", "no-such-branch")
        self.assertEqual(code, 2)
        self.assertIn("origin/no-such-branch does not exist", out)

    def test_without_develop_the_remote_default_branch_is_the_base(self):
        self.git(self.work, "push", "-q", "origin", "--delete", "develop")
        self.git(self.work, "remote", "set-head", "origin", "main")
        code, out = self.check()
        self.assertIn("base origin/main", out)

    def test_bad_branch_model_is_a_usage_error(self):
        for bad in ({"style": "git-flow"}, {"maxBehind": -1}, {"maxBehind": "3"},
                    {"maxBehind": True}, {"update": "squash"}, {"update": True}):
            self.set_config(bad)
            code, out = self.check("--no-fetch")
            self.assertEqual(code, 2, (bad, out))
            self.assertIn("branchModel.", out)

    def test_failed_fetch_is_no_answer_not_fresh(self):
        self.git(self.work, "remote", "set-url", "origin", str(self.repo / "_gone.git"))
        code, out = self.check()
        self.assertEqual(code, 3, out)
        self.assertIn("NO ANSWER", out)
        self.assertNotIn("FRESH", out)

    def test_merge_base_only_prints_the_diff_base_and_never_gates(self):
        mb = self.git(self.work, "merge-base", "HEAD", "origin/develop")
        code, out = self.check("--merge-base-only")
        self.assertEqual(code, 0, out)
        self.assertIn(f"diff base (merge-base) {mb[:12]}", out)
        self.assertIn("base origin/develop", out)
        self.assertNotIn("FRESH", out)

        self.land_on_base(3)                        # three commits behind: stale for the gate
        self.assertEqual(self.check()[0], 1, "the gating form still stops")
        code, out = self.check("--merge-base-only")
        self.assertEqual(code, 0, f"the merge-base is never a gate: {out}")
        self.assertIn("no gate", out)
        self.assertNotIn("STALE", out)

    def test_merge_base_only_falls_back_to_the_last_fetch_instead_of_no_answer(self):
        self.git(self.work, "remote", "set-url", "origin", str(self.repo / "_gone.git"))
        self.assertEqual(self.check()[0], 3, "the gating form refuses to guess")
        code, out = self.check("--merge-base-only")
        self.assertEqual(code, 0, out)
        self.assertIn("could not fetch", out)
        self.assertIn("NOT fetched", out)
        self.assertIn("diff base (merge-base)", out)

    def test_merge_base_only_still_reports_a_usage_error(self):
        self.set_config({"maxBehind": -1})
        code, out = self.check("--merge-base-only", "--no-fetch")
        self.assertEqual(code, 2, out)
        self.assertIn("branchModel.", out)

    def test_not_a_git_repo_is_a_usage_error(self):
        plain = self.repo / "plain"
        plain.mkdir()
        code, out = run(fresh_mod, "--repo", str(plain), "--no-fetch")
        self.assertEqual(code, 2, out)
        self.assertIn("not a git repository", out)


class Installer(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.target = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def install(self, *argv):
        return run(install_mod, "--target", str(self.target), *argv)

    def test_installs_every_piece_to_its_copilot_location(self):
        code, out = self.install()
        self.assertEqual(code, 0, out)
        gh = self.target / ".github"
        self.assertTrue((gh / "copilot-instructions.md").is_file())
        self.assertTrue((gh / "agents/zethus.agent.md").is_file())
        self.assertTrue((gh / "instructions/docs.instructions.md").is_file())
        for skill in REQUIRED_SKILLS:
            self.assertTrue((gh / "skills" / skill / "SKILL.md").is_file(), skill)
        for tpl in ("spec-full.md", "spec-minimum.md", "adr.md", "pr.md"):
            self.assertTrue((gh / "zethus/templates" / tpl).is_file(), tpl)
        self.assertTrue((gh / "zethus/scripts/run-local-gates.py").is_file())
        self.assertTrue((gh / "zethus/scripts/base-freshness.py").is_file())
        self.assertTrue((gh / "zethus.config.json").is_file())

    def test_installed_scripts_find_installed_templates(self):
        self.install()
        saved_common, saved_path = sys.modules.pop("_common", None), list(sys.path)
        try:
            installed = load(self.target / ".github/zethus/scripts/new-spec.py")
            self.assertEqual(Path(sys.modules["_common"].TEMPLATES_DIR).resolve(),
                             (self.target / ".github/zethus/templates").resolve())
            isolate_home(self, self.target / "_home")
            code, out = run(installed, "--repo", str(self.target), "minimum", "Thing",
                            "--owner", "Alex Example", "--requester", "Alex Example")
        finally:
            sys.modules["_common"] = saved_common
            sys.path[:] = saved_path
        self.assertEqual(code, 0, out)
        self.assertTrue((self.target / "docs/specs/thing.md").is_file())

    def test_installs_the_example_fixture_manifests_beside_the_markdown_templates(self):
        code, out = self.install()
        self.assertEqual(code, 0, out)
        for name in sorted(p.name for p in (KIT / "templates").glob("*.json")):
            installed = self.target / ".github/zethus/templates" / name
            self.assertTrue(installed.is_file(), name)
            self.assertEqual(installed.read_bytes(), (KIT / "templates" / name).read_bytes(), name)

    def test_conflicts_write_nothing_without_force(self):
        self.install()
        agent = self.target / ".github/agents/zethus.agent.md"
        agent.write_text("local edit", encoding="utf-8")
        (self.target / ".github/skills/test-plan/SKILL.md").unlink()
        code, out = self.install()
        self.assertEqual(code, 1)
        self.assertIn(".github/agents/zethus.agent.md", out)
        self.assertEqual(agent.read_text(encoding="utf-8"), "local edit")
        self.assertFalse((self.target / ".github/skills/test-plan/SKILL.md").exists())

    def test_existing_repo_files_are_never_clobbered(self):
        gh = self.target / ".github"
        gh.mkdir()
        (gh / "copilot-instructions.md").write_text("repo rules", encoding="utf-8")
        (gh / "zethus.config.json").write_text("{}", encoding="utf-8")
        code, out = self.install("--force")
        self.assertEqual(code, 0, out)
        self.assertEqual((gh / "copilot-instructions.md").read_text(encoding="utf-8"), "repo rules")
        self.assertEqual((gh / "zethus.config.json").read_text(encoding="utf-8"), "{}")
        fallback = gh / "instructions/zethus.instructions.md"
        self.assertEqual(frontmatter(fallback).get("applyTo"), "**")

    def test_dry_run_writes_nothing(self):
        code, out = self.install("--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("dry run", out)
        self.assertFalse((self.target / ".github").exists())


class KitContract(unittest.TestCase):
    """What Copilot requires of the kit's files, per its customization docs (see zethus/README.md)."""

    def test_every_required_skill_exists_with_valid_frontmatter(self):
        # >=, not ==: the optional modernization extension (docs/modernization-shared.md) installs
        # further, pluggable skills alongside these twelve core ones. See test_zethus_modernization.py
        # for its own frontmatter and cross-link contract.
        found = {p.name for p in (KIT / "skills").iterdir() if p.is_dir()}
        self.assertTrue(REQUIRED_SKILLS <= found, REQUIRED_SKILLS - found)
        for name in found:
            fm = frontmatter(KIT / "skills" / name / "SKILL.md")
            self.assertEqual(fm.get("name"), name, f"{name}: name must match its directory")
            self.assertRegex(fm["name"], r"^[a-z0-9]+(-[a-z0-9]+)*$")
            self.assertLessEqual(len(fm["name"]), 64)
            self.assertTrue(fm.get("description"), f"{name}: description is required")
            self.assertLessEqual(len(fm["description"]), 1024, name)

    def test_agent_frontmatter(self):
        path = KIT / AGENT
        fm = frontmatter(path)
        self.assertTrue(fm.get("description"))
        self.assertEqual(fm.get("name"), "zethus")
        self.assertRegex(path.name, r"^[A-Za-z0-9._-]+$")
        self.assertLess(len(path.read_text(encoding="utf-8")), 30000)
        mirror = KIT / "agents" / path.name     # what IntelliJ reads; the header makes it longer
        self.assertLess(len(mirror.read_text(encoding="utf-8")), 30000, "the generated mirror too")
        tools = json.loads(fm["tools"])
        # The GitHub aliases, the CLI's background-shell reads, and every question tool the
        # approval hook reads (tests/test_zethus_approval.py pins that each one is listed).
        spec = importlib.util.spec_from_file_location(
            "zethus_approval_tools", KIT / "com.github.copilot/hooks/approval_guard.py")
        guard = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(guard)
        allowed = {"read", "search", "edit", "execute", "web", "todo", "agent",
                   "read_powershell", "read_bash"} | guard.QUESTIONS
        self.assertTrue(set(tools) <= allowed, set(tools) - allowed)

    def test_agent_links_every_skill(self):
        text = (KIT / AGENT).read_text(encoding="utf-8")
        for name in REQUIRED_SKILLS:
            self.assertIn(f"../../skills/{name}/SKILL.md", text)

    def test_path_instructions_have_apply_to(self):
        for path in (KIT / "com.github.copilot/rules").glob("*.instructions.md"):
            self.assertTrue(frontmatter(path).get("applyTo"), path.name)

    def test_minimum_spec_headings_are_a_strict_ordered_subset_of_full(self):
        full = headings(KIT / "templates/spec-full.md")
        minimum = headings(KIT / "templates/spec-minimum.md")
        self.assertTrue(set(minimum) < set(full), set(minimum) - set(full))
        self.assertEqual(minimum, [h for h in full if h in minimum], "same relative order")
        self.assertEqual(full[full.index("Phases") - 1], "Design")

    def test_pr_template_keeps_the_headings_other_stages_file_under(self):
        pr = headings(KIT / "templates/pr.md")
        for h in ("Evidence", "What was not checked", "Not in this PR (intentional)",
                  "Noticed but out of scope", "Decisions needed from the reviewer"):
            self.assertIn(h, pr)

    def test_example_config_is_valid_and_its_gates_parse(self):
        config = json.loads((KIT / "zethus.config.example.json").read_text(encoding="utf-8"))
        gates = gates_mod.gates_from_config(config)
        self.assertEqual([g.name for g in gates], ["lint", "typecheck", "test", "build"])

    def test_example_config_branch_model_is_valid_and_defaults_to_branch_per_change(self):
        config = json.loads((KIT / "zethus.config.example.json").read_text(encoding="utf-8"))
        self.assertEqual(fresh_mod.branch_model(config), ("branch-per-change", 0))
        self.assertEqual(fresh_mod.branch_model({}), ("branch-per-change", 0),
                         "no config keeps today's behaviour")

    def test_the_freshness_gate_runs_at_two_checkpoints_and_no_others(self):
        """Stage 0 and the pre-push gates: the two points where staleness costs something.

        It used to run at the start of all seven stages, and again inside four skills, each of
        which can stop the work for a rebase (``maxBehind`` defaults to 0) — see
        ``zethus/docs/base-freshness-cadence.md``. A third gating call is that cadence creeping
        back, so this test names the two files allowed to make one.
        """
        agent = (KIT / AGENT).read_text(encoding="utf-8")
        gates = (KIT / "skills/pre-push-gates/SKILL.md").read_text(encoding="utf-8")
        for text in (agent, gates):
            self.assertIn("python <kit root>/scripts/base-freshness.py", text)
        self.assertIn("## Check the base at two points, not at every stage", agent)
        self.assertIn("two freshness checkpoints", gates)

        # A gating call is the script without --merge-base-only on the same line.
        offenders = []
        for path in sorted((KIT / "skills").glob("*/SKILL.md")):
            if path.parent.name == "pre-push-gates":
                continue
            for line in path.read_text(encoding="utf-8").splitlines():
                if ("scripts/base-freshness.py" in line and "--merge-base-only" not in line
                        and "--base-for" not in line):
                    offenders.append(f"{path.parent.name}: {line.strip()[:80]}")
        self.assertEqual(offenders, [], "only Stage 0 (the agent file) and pre-push-gates may gate "
                                        "on freshness; a stage that needs the diff base uses "
                                        "--merge-base-only, and one that needs the base's name "
                                        "--base-for")

        readme = (KIT / "README.md").read_text(encoding="utf-8")
        for key in ("branchModel.style", "branchModel.maxBehind", "--merge-base-only"):
            self.assertIn(key, readme)
        instructions = (KIT / "copilot-instructions.md").read_text(encoding="utf-8")
        for rule in ("Stage 0", "--merge-base-only", "don't re-run it"):
            self.assertIn(rule, instructions)

    def test_docs_comes_before_gates_so_the_full_suite_runs_once(self):
        """Docs edits the tree, so a Gates stage before it meant a second full suite before the push.

        Ceryce's ruling, 2026-10-19 (``zethus/docs/run-once-per-phase.md``): Docs is Stage 5 and
        Gates Stage 6, immediately before the PR, and every stage map and cross-reference agrees.
        """
        agent = (KIT / AGENT).read_text(encoding="utf-8")
        table = agent.split("## The stages", 1)[1].split("\n\n", 2)[1]
        rows = [[c.strip() for c in line.strip("|").split("|")][:2]
                for line in table.splitlines()[2:]]
        self.assertEqual(rows, [["0", "Orient"], ["1", "Research"], ["2", "Spec"],
                                ["3", "Implement"], ["4", "Tests"], ["5", "Docs"],
                                ["6", "Gates"], ["7", "PR"]])
        self.assertIn("../skills/docs-sync-check/SKILL.md) | Every doc", agent)
        stage_map = "4 Tests · 5 Docs · 6 Gates · 7 PR"
        for doc in (AGENT, "README.md"):
            text = (KIT / doc).read_text(encoding="utf-8")
            self.assertIn(stage_map, text, doc)
            self.assertNotIn("5 Gates", text, doc)
        self.assertIn("**Stage 6 · Gates**, immediately before the push", agent)
        self.assertIn("Stages 1–5 and 7 don't run it", agent)
        readme = (KIT / "README.md").read_text(encoding="utf-8")
        self.assertLess(readme.index('"5 · Docs'), readme.index('"6 · Gates'))
        self.assertIn("after [docs-sync-check]",
                      (KIT / "skills/pre-push-gates/SKILL.md").read_text(encoding="utf-8"))
        self.assertIn("Next: [pre-push-gates]",
                      (KIT / "skills/docs-sync-check/SKILL.md").read_text(encoding="utf-8"))

    def test_the_phase_tests_run_once_before_the_gates(self):
        """Stage 3 exits on written-and-compiling; Stage 4 runs the tests once.

        The mutation check proves its restore with ``git diff --quiet`` rather than a re-run.
        Ceryce's ruling, 2026-10-19 (``zethus/docs/run-once-per-phase.md``).
        """
        agent = (KIT / AGENT).read_text(encoding="utf-8")
        self.assertIn("written and compiling", agent)
        self.assertIn("passes in one run", agent)
        implement = (KIT / "skills/implement-phase/SKILL.md").read_text(encoding="utf-8")
        done = implement.split("## Done when", 1)[1].split("\n## ", 1)[0]
        self.assertIn("compiles", done)
        self.assertNotIn("exist and pass", done)
        test_plan = (KIT / "skills/test-plan/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("Every planned test exists and passes, in one run", test_plan)
        self.assertIn("git diff --quiet -- <file>", test_plan)
        self.assertIn("confirm it fails", test_plan, "the mutation check itself stays")

    def test_only_a_new_phase_branch_and_the_checkpoints_fetch(self):
        """The PR stage reuses the pre-push fetch; the first phase reuses Stage 0's.

        Ceryce's ruling, 2026-10-19 (``zethus/docs/run-once-per-phase.md``).
        """
        pr = (KIT / "skills/zethus-pr-description/SKILL.md").read_text(encoding="utf-8")
        self.assertNotIn("Fetch first", pr)
        self.assertIn("Reuse the fetch and the merge-base", pr)
        implement = (KIT / "skills/implement-phase/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("If this phase needs a **new** branch", implement)
        self.assertIn("don't fetch again", implement)

    def test_the_next_phase_starts_on_push_not_on_merge(self):
        """A pushed phase unblocks the next one; a pushed phase is in review, never built.

        Ceryce's ruling, 2026-10-22 (``zethus/docs/phase-advance-on-push.md``): on a team that
        merges only when a whole feature is done, waiting for each phase's PR to merge blocks all
        work. Phases stack on the previous phase's pushed branch instead.
        """
        implement = (KIT / "skills/implement-phase/SKILL.md").read_text(encoding="utf-8")
        pre = implement.split("## Preconditions", 1)[1].split("\n## ", 1)[0]
        self.assertNotIn("has merged (in", pre, "the merge gate is gone")
        self.assertNotIn("once the previous phase's PR has merged), cut it", pre)
        self.assertIn("pushed to its PR**. Its PR does not have to be merged", pre)
        self.assertIn("git switch -c <this-phase> <previous-phase>", pre)
        self.assertIn("in review (PR #n)", implement)
        self.assertNotIn("Leave `BUILT` for when the last phase merges.", implement)

        agent = (KIT / AGENT).read_text(encoding="utf-8")
        model = agent.split("## Branch model", 1)[1].split("\n**Stuck branch.**", 1)[0]
        for rule in ("Phases are **stacked**", "pushed, not merged",
                     "each phase branch merging the one below", "pushed to the PR"):
            self.assertIn(rule, model)
        self.assertIn("Don't wait for the PR to merge", agent)
        self.assertNotIn("starts only once\n    the one before it is complete", agent)

        instructions = (KIT / "copilot-instructions.md").read_text(encoding="utf-8")
        self.assertNotIn("Each phase merges green on its own", instructions)
        self.assertIn("pushed to its PR, not\n  once it merges", instructions)
        self.assertIn("Never merge your own PR", instructions, "the merge rule itself stays")

        # Status words: in review is its own state; BUILT still waits for the last merge.
        for doc in (DOCS_RULE, "templates/spec-full.md",
                    "skills/write-spec-full/SKILL.md"):
            text = (KIT / doc).read_text(encoding="utf-8")
            self.assertIn("PARTIAL(merged: …; in review: …)", text, doc)
            self.assertNotIn("PARTIAL(what is built)", text, doc)
        self.assertNotIn("Each phase merges\ngreen on its own",
                         (KIT / "templates/spec-full.md").read_text(encoding="utf-8"))

        pr = (KIT / "skills/zethus-pr-description/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("origin/<previous-phase>...HEAD", pr)
        self.assertIn("**Don't merge it, even if you can.**", pr)
        self.assertIn("- **Stacked on:**", (KIT / "templates/pr.md").read_text(encoding="utf-8"))
        readme = (KIT / "README.md").read_text(encoding="utf-8")
        self.assertIn("| Next phase starts |", readme)
        self.assertIn("docs/phase-advance-on-push.md", readme)

    def test_the_visible_plan_is_a_rule_with_a_fallback_and_an_exit_condition(self):
        """The plan stays visible, updated per stage rather than per step.

        Ceryce's ruling, 2026-10-19 (``zethus/docs/plan-update-cadence.md``), relaxed the original
        "mark it done the moment it's done": the list is updated at stage entry and when the plan
        changes, and the header line names the current step in between.
        """
        agent = (KIT / AGENT).read_text(encoding="utf-8")
        self.assertIn('"todo"', frontmatter(KIT / AGENT)["tools"])
        self.assertNotIn("Mark it done the moment it's done", agent)
        for rule in ("## Keep the plan visible",
                     "One step is in progress at a time, or two or three when they are",
                     "Update the list at stage entry and when the plan changes, not at every step",
                     "The header line on every reply names what's in progress",
                     "When the plan changes, change the list in the same turn",
                     "A stage isn't exited with open steps",
                     "You have no todo-list tool",
                     "- [ ] ▶ ",
                     "plan.checklist",
                     "Start each reply with the current stage and step",
                     '"Skip the todo list, just do it"'):
            self.assertIn(rule, agent)
        config = json.loads((KIT / "zethus.config.example.json").read_text(encoding="utf-8"))
        self.assertEqual(config["plan"]["checklist"], "auto")
        readme = (KIT / "README.md").read_text(encoding="utf-8")
        self.assertIn("plan.checklist", readme)
        self.assertNotIn("ticked the moment it's done", readme)

    def test_commits_are_signed_before_the_trailer_block_alongside_the_trailer(self):
        agent = (KIT / AGENT).read_text(encoding="utf-8")
        conduct = (KIT / "skills/zethus-conduct/SKILL.md").read_text(encoding="utf-8")
        for rule in ("## Sign your commits", "commits.signature", "commits.aiTrailer",
                     "never instead of it", '`commits.signature: ""` means no signature line'):
            self.assertIn(rule, agent)
            self.assertIn(rule, conduct, "the long form says it too")
        self.assertIn("zethus-conduct/SKILL.md#sign-your-commits", agent, "the agent links the example")
        # The example commit moved to zethus-conduct, to keep the agent file under its budget
        # (docs/agent-file-budget.md): signature, then the trailer as the last paragraph.
        example = conduct.split("## Sign your commits", 1)[1].split("```text\n", 1)[1]
        lines = example.split("\n```", 1)[0].splitlines()
        sig, trailer = lines.index("— Zethus"), lines.index(
            "Co-authored-by: <the commits.aiTrailer value>")
        self.assertEqual(trailer, len(lines) - 1, "the trailer block stays last")
        self.assertEqual(lines[sig - 1:trailer], ["", "— Zethus", ""],
                         "the signature is its own paragraph, just before the trailer")
        config = json.loads((KIT / "zethus.config.example.json").read_text(encoding="utf-8"))
        self.assertEqual(config["commits"]["signature"], "— Zethus")
        self.assertIn("aiTrailer", config["commits"], "the signature never replaces the trailer")
        for doc in ("README.md", "copilot-instructions.md", "skills/implement-phase/SKILL.md",
                    "skills/zethus-pr-description/SKILL.md", "templates/pr.md"):
            self.assertIn("commits.signature", (KIT / doc).read_text(encoding="utf-8"), doc)

    def test_every_stage_hands_off_and_no_turn_ends_silently(self):
        """A passing check is not a stop; a turn ends only at a listed stop, and says why.

        Ceryce's report, 2026-11-01 (``zethus/docs/never-stop-silently.md``): after the post-sign-off
        doc checks the agent never started Phase 0 and never said it had stopped. *On sign-off* was
        the one stage-ending section with no next action.
        """
        stage_skills = ("research-existing-code", "write-spec-minimum", "write-spec-full",
                        "implement-phase", "test-plan", "docs-sync-check", "pre-push-gates",
                        "zethus-pr-description")
        for name in stage_skills:
            text = (KIT / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
            self.assertRegex(text, r"(?m)^## Next$|Next[,:]", f"{name}: names its next action")
        for name in ("write-spec-minimum", "write-spec-full"):
            text = (KIT / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
            after = text.split("n sign-off", 1)[1]
            self.assertIn("start Phase 0 with [implement-phase]", after, name)
            self.assertIn("They are not a place to stop", after, name)

        agent = (KIT / AGENT).read_text(encoding="utf-8")
        section = agent.split("## Hand off to the next stage, and never stop silently", 1)[1]
        section = section.split("\n## ", 1)[0]
        for rule in ("A check that passes is not a place to stop", "**in the same turn**",
                     "**After sign-off**", "You end a turn only at one of these points",
                     "Stopped at:", "Next:", "Why:"):
            self.assertIn(rule, section)
        self.assertIn("**End a turn only at a listed stop, and say so.**", agent)
        instructions = (KIT / "copilot-instructions.md").read_text(encoding="utf-8")
        self.assertIn("## Keep moving, and never stop silently", instructions)
        self.assertIn("A check that passes is not a stopping point", instructions)
        self.assertIn("docs/never-stop-silently.md", (KIT / "README.md").read_text(encoding="utf-8"))
        adr = (KIT / "docs/never-stop-silently.md").read_text(encoding="utf-8")
        # A public repo: the ADR paraphrases the report, quoting none of it.
        self.assertIn("Ceryce's report, paraphrased", adr)
        self.assertNotIn("verbatim", adr)
        self.assertNotIn("\n> ", adr, "no block quotes")

    def test_the_persons_questions_come_first(self):
        """A question mid-task becomes the task, answered fully before any offer to resume.

        Ceryce's report, 2026-11-01 (``zethus/docs/questions-come-first.md``): asked what had
        happened, the agent looked for the least-effort answer so it could get back to the task.
        """
        agent = (KIT / AGENT).read_text(encoding="utf-8")
        self.assertLess(agent.index("## The person's questions come first"),
                        agent.index("## Keep the plan visible"), "sits with the process rules")
        section = agent.split("## The person's questions come first", 1)[1].split("\n## ", 1)[0]
        for rule in ("**that question becomes\nthe current task.**", "same weight as the stages",
                     "your own behaviour", "**Answer fully, with real effort.**",
                     "Investigate if the answer needs it", "never to an answer",
                     "**Don't minimise.**", "**Then offer to resume, and wait.**"):
            self.assertIn(rule, section)
        instructions = (KIT / "copilot-instructions.md").read_text(encoding="utf-8")
        self.assertLess(instructions.index("## Questions come first"),
                        instructions.index("## Start from a fresh base"))
        for rule in ("**that question is the current\n  task.**", "your own behaviour",
                     "Don't shrink the answer", "offer to resume"):
            self.assertIn(rule, instructions)
        self.assertIn("docs/questions-come-first.md", (KIT / "README.md").read_text(encoding="utf-8"))
        adr = (KIT / "docs/questions-come-first.md").read_text(encoding="utf-8")
        # A public repo: the ADR paraphrases the report, quoting none of it.
        self.assertIn("Ceryce's report, paraphrased", adr)
        self.assertNotIn("verbatim", adr)
        self.assertNotIn("\n> ", adr, "no block quotes")

    def test_independent_work_runs_at_the_same_time(self):
        """The stages order exit conditions; they don't queue unrelated work.

        Ceryce's report and rulings, 2026-11-01 (``zethus/docs/independent-work-runs-concurrently.md``):
        the agent wouldn't start independent remote runs while unrelated local changes were
        pending.
        """
        def flat(text):
            return " ".join(text.replace("\n> ", " ").split())

        rules = ("Two or three independent tasks may run at once",
                 "the other's output or the files the other is changing",
                 "docs while the local gates run",
                 "read-only research while a build runs",
                 "The final gate run still happens last, on the exact tree that is pushed",
                 "Remote or long-running work starts as soon as the pending change doesn't touch "
                 "what that work runs",
                 "the deploy definition",
                 "which paths get copied into the image or onto the machines that run it",
                 "the changed helper is local-only (not in the image's COPY paths); the remote "
                 "job runs an unchanged image → starting the next runs.",
                 "ask once, with the question tool",
                 "re-judged with that tooling's final version before anyone relies on them, and "
                 "the run log says so",
                 "isn't affected",
                 "without re-litigating")
        agent = (KIT / AGENT).read_text(encoding="utf-8")
        section = agent.split("## Run independent work at the same time", 1)[1].split("\n## ", 1)[0]
        instructions = (KIT / "copilot-instructions.md").read_text(encoding="utf-8")
        hook = load(KIT / "com.github.copilot/hooks/session_start.py")
        conduct = (KIT / "skills/zethus-conduct/SKILL.md").read_text(encoding="utf-8")
        long_form = conduct.split("## Run independent work at the same time", 1)[1].split("\n## ", 1)[0]
        # The full wording, examples included: the long form, the agreement and the hook. The agent
        # file keeps each rule in short form and links the long form (docs/agent-file-budget.md).
        for name, text in (("zethus-conduct", long_form), ("agreement", instructions),
                           ("sessionStart", hook.agreement())):
            for rule in rules:
                self.assertIn(rule, flat(text).replace("Ask once", "ask once"), name)
        for rule in ("Two or three independent tasks may run at once",
                     "the other's output or the files the other is changing",
                     "The final gate run still happens last, on the exact tree that is pushed",
                     "Remote or long-running work starts as soon as the pending change doesn't touch "
                     "what that work runs",
                     "git status --short", "ask once, with the question tool", "Re-judge",
                     "isn't affected", "without re-litigating",
                     "zethus-conduct/SKILL.md#run-independent-work-at-the-same-time"):
            self.assertIn(rule, flat(section), f"agent: {rule}")
        self.assertIn("Name each one in the visible plan", flat(instructions))
        self.assertIn("named in the visible plan", flat(section))

        # The rule doesn't loosen what it sits beside.
        self.assertIn("The order binds exit conditions, not the clock", flat(agent))
        self.assertIn("sign-off still comes before code", flat(section))
        self.assertIn('"Do Phase 1 and 2 together"', agent, "phases stay one at a time")
        self.assertIn("Anything edited after the gates go green sends you back to stage 6", flat(agent))
        self.assertIn("A gate run that overlapped an edit can find a red, but it can't clear the push",
                      flat(section))
        self.assertIn("no check first, no second question", flat(section))

        # The lines that forced one thing at a time are gone or narrowed.
        plan = agent.split("## Keep the plan visible", 1)[1].split("\n## ", 1)[0]
        readme = (KIT / "README.md").read_text(encoding="utf-8")
        for name, text in (("agent", plan), ("README", readme)):
            self.assertNotIn("Exactly one step is in progress", flat(text), name)
            self.assertIn("One step is in progress at a time, or two or three", flat(text), name)
        self.assertNotIn("Run it last, after the docs are updated", flat(instructions))
        self.assertIn("The run that counts comes last", flat(instructions))

        for rule in ("Two or three independent tasks may run at once",
                     "Remote or long-running work starts as soon as the pending change doesn't "
                     "touch what that work runs",
                     "docs/independent-work-runs-concurrently.md"):
            self.assertIn(rule, flat(readme))
        self.assertLess(readme.index("Independent work doesn't wait in line"),
                        readme.index("### Seeing the plan"), "sits in the phase flow")

        skill = {name: flat((KIT / "skills" / name / "SKILL.md").read_text(encoding="utf-8"))
                 for name in ("implement-phase", "pre-push-gates", "docs-sync-check", "test-plan")}
        self.assertIn("Code in progress doesn't hold work that doesn't run it",
                      skill["implement-phase"])
        self.assertIn("The run that clears the push starts after the last edit",
                      skill["pre-push-gates"])
        self.assertIn("it finishes before the final run starts", skill["docs-sync-check"])
        self.assertIn("Nothing that reads that file runs alongside this check", skill["test-plan"])

        adr = flat((KIT / "docs/independent-work-runs-concurrently.md").read_text(encoding="utf-8"))
        # A public repo: the ADR paraphrases the report and rulings, quoting none of it.
        for line in ("wouldn't start independent remote runs while unrelated local changes were "
                     "pending",
                     "Independent local tasks, though, should get limited parallelism",
                     "The second ruling restores what the first set aside, so both halves are "
                     "built"):
            self.assertIn(line, adr)
        self.assertNotIn("verbatim", adr)
        self.assertNotIn("\n> ", (KIT / "docs/independent-work-runs-concurrently.md")
                         .read_text(encoding="utf-8"), "no block quotes")

    def test_kit_markdown_has_no_broken_pointers(self):
        code, out = run(pointer_mod, "--repo", str(REPO), "zethus")
        self.assertEqual(code, 0, out)


class FakeHome(unittest.TestCase):
    """A throwaway home directory: ``Path.home()`` reads USERPROFILE on Windows, HOME elsewhere."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.home = Path(self._tmp.name) / "home"
        self.home.mkdir()
        isolate_home(self, self.home)
        self.copilot = self.home / ".copilot"


class UserInstaller(FakeHome):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(install_mod, "PLATFORM", "linux")
        patcher.start()
        self.addCleanup(patcher.stop)

    def install(self, *argv):
        return run(install_mod, "--user", *argv)

    def manifest(self) -> dict:
        path = self.copilot / "zethus/install-manifest.json"
        return json.loads(path.read_text(encoding="utf-8"))["files"]

    def test_installs_every_piece_to_its_user_location(self):
        code, out = self.install()
        self.assertEqual(code, 0, out)
        c = self.copilot
        self.assertEqual(frontmatter(c / "instructions/zethus.instructions.md").get("applyTo"), "**")
        self.assertTrue((c / "instructions/zethus-docs.instructions.md").is_file())
        self.assertTrue((c / "agents/zethus.agent.md").is_file())
        for skill in REQUIRED_SKILLS:
            self.assertTrue((c / "skills" / skill / "SKILL.md").is_file(), skill)
        for tpl in ("spec-full.md", "spec-minimum.md", "adr.md", "pr.md"):
            self.assertTrue((c / "zethus/templates" / tpl).is_file(), tpl)
        self.assertTrue((c / "zethus/scripts/run-local-gates.py").is_file())
        self.assertTrue((c / "zethus/config.example.json").is_file())
        self.assertFalse((c / "zethus/config.json").exists(), "a user default would override discovery")
        written = {Path(k) for k in self.manifest()}
        on_disk = {p for p in c.rglob("*") if p.is_file() and p.name != "install-manifest.json"}
        self.assertEqual({p.resolve() for p in written}, {p.resolve() for p in on_disk})
        plan = [ln for ln in out.splitlines() if not ln.startswith("installed")]
        plan = " ".join(plan)
        for form in (str(self.home), self.home.as_posix()):
            self.assertNotIn(form, plan, "the plan shows ~/ paths, never the home directory")

    def test_installs_the_example_fixture_manifests_beside_the_markdown_templates(self):
        code, out = self.install()
        self.assertEqual(code, 0, out)
        for name in sorted(p.name for p in (KIT / "templates").glob("*.json")):
            installed = self.copilot / "zethus/templates" / name
            self.assertTrue(installed.is_file(), name)
            self.assertEqual(installed.read_bytes(), (KIT / "templates" / name).read_bytes(), name)

    def test_markdown_points_at_the_user_install_not_dot_github(self):
        self.install()
        zhome = (self.copilot / "zethus").as_posix()
        for md in self.copilot.rglob("*.md"):
            if "templates" in md.parts:
                continue
            text = md.read_text(encoding="utf-8")
            self.assertNotIn(".github/zethus/", text, md)
            self.assertNotIn("`.github/copilot-instructions.md`", text, md)
        gates_skill = (self.copilot / "skills/pre-push-gates/SKILL.md").read_text(encoding="utf-8")
        self.assertIn(f"python {zhome}/scripts/run-local-gates.py", gates_skill)
        self.assertIn(".copilot/zethus.config.json", gates_skill)
        for cited in re.findall(re.escape(zhome) + r"/scripts/[\w./-]+", gates_skill):
            self.assertTrue(Path(cited).is_file(), cited)

    def test_installed_scripts_find_installed_templates(self):
        self.install()
        saved_common, saved_path = sys.modules.pop("_common", None), list(sys.path)
        try:
            installed = load(self.copilot / "zethus/scripts/new-spec.py")
            self.assertEqual(Path(sys.modules["_common"].TEMPLATES_DIR).resolve(),
                             (self.copilot / "zethus/templates").resolve())
        finally:
            sys.modules["_common"] = saved_common
            sys.path[:] = saved_path

    def test_a_file_it_did_not_install_is_never_overwritten_even_with_force(self):
        mine = self.copilot / "skills/zethus-pr-description/SKILL.md"
        mine.parent.mkdir(parents=True)
        mine.write_text("my own skill", encoding="utf-8")
        code, out = self.install("--force")
        self.assertEqual(code, 1, out)
        self.assertIn("~/.copilot/skills/zethus-pr-description/SKILL.md", out)
        self.assertEqual(mine.read_text(encoding="utf-8"), "my own skill")
        self.assertFalse((self.copilot / "agents").exists(), "nothing written on a conflict")

    def test_edited_kit_file_needs_force_and_reinstall_is_idempotent(self):
        self.install()
        agent = self.copilot / "agents/zethus.agent.md"
        original = agent.read_bytes()
        code, out = self.install()
        self.assertEqual(code, 0, out)
        self.assertIn("same", out)
        agent.write_text("local edit", encoding="utf-8")
        code, out = self.install()
        self.assertEqual(code, 1, out)
        self.assertEqual(agent.read_text(encoding="utf-8"), "local edit")
        code, out = self.install("--force")
        self.assertEqual(code, 0, out)
        self.assertEqual(agent.read_bytes(), original)

    def test_unedited_old_version_is_updated(self):
        self.install()
        agent = self.copilot / "agents/zethus.agent.md"
        agent.write_text("an older kit release", encoding="utf-8")
        manifest = json.loads((self.copilot / "zethus/install-manifest.json").read_text(encoding="utf-8"))
        manifest["files"][agent.as_posix()] = install_mod.sha256(agent.read_bytes())
        (self.copilot / "zethus/install-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        code, out = self.install()
        self.assertEqual(code, 0, out)
        self.assertIn("update", out)
        self.assertNotEqual(agent.read_text(encoding="utf-8"), "an older kit release")

    def test_dry_run_writes_nothing(self):
        code, out = self.install("--dry-run")
        self.assertEqual(code, 0, out)
        self.assertIn("dry run", out)
        self.assertFalse(self.copilot.exists())

    def test_uninstall_removes_only_what_it_installed(self):
        own_agent = self.copilot / "agents/mine.agent.md"
        own_agent.parent.mkdir(parents=True)
        own_agent.write_text("mine", encoding="utf-8")
        self.install()
        extra = self.copilot / "skills/test-plan/notes.md"
        extra.write_text("my notes", encoding="utf-8")
        edited = self.copilot / "skills/write-adr/SKILL.md"
        edited.write_text("edited", encoding="utf-8")
        user_config = self.copilot / "zethus/config.json"
        user_config.write_text("{}", encoding="utf-8")

        code, out = self.install("--uninstall", "--dry-run")
        self.assertEqual(code, 0, out)
        self.assertTrue((self.copilot / "agents/zethus.agent.md").exists())

        code, out = self.install("--uninstall")
        self.assertEqual(code, 0, out)
        self.assertFalse((self.copilot / "agents/zethus.agent.md").exists())
        self.assertFalse((self.copilot / "skills/implement-phase").exists(), "empty skill dir pruned")
        self.assertFalse((self.copilot / "zethus/scripts").exists())
        self.assertFalse((self.copilot / "zethus/install-manifest.json").exists())
        self.assertEqual(own_agent.read_text(encoding="utf-8"), "mine")
        self.assertEqual(extra.read_text(encoding="utf-8"), "my notes")
        self.assertFalse((self.copilot / "skills/test-plan/SKILL.md").exists())
        self.assertEqual(edited.read_text(encoding="utf-8"), "edited")
        self.assertEqual(user_config.read_text(encoding="utf-8"), "{}")

        code, out = self.install("--uninstall")
        self.assertEqual(code, 1, out)

    def test_uninstall_needs_user_mode(self):
        with self.assertRaises(SystemExit) as ctx, redirect_stderr(io.StringIO()):
            install_mod.main(["--target", str(self.home), "--uninstall"])
        self.assertEqual(ctx.exception.code, 2)

    def test_jetbrains_gets_the_shared_user_folders_by_default(self):
        """Current JetBrains builds read ~/.copilot/instructions; the legacy file is opt-in."""
        for platform in ("win32", "darwin", "linux"):
            with self.subTest(platform=platform), mock.patch.object(install_mod, "PLATFORM", platform):
                code, out = self.install("--dry-run")
                self.assertEqual(code, 0, out)
                self.assertIn("~/.copilot/instructions/zethus.instructions.md", out)
                self.assertNotIn("global-copilot-instructions.md", out)
        with mock.patch.object(install_mod, "PLATFORM", "win32"):
            self.assertEqual(self.install()[0], 0)
            self.assertFalse((self.home / "AppData/Local/github-copilot").exists())
            self.assertTrue((self.copilot / "instructions/zethus.instructions.md").is_file())

    def test_jetbrains_legacy_global_instructions_on_windows(self):
        with mock.patch.object(install_mod, "PLATFORM", "win32"):
            jb = self.home / "AppData/Local/github-copilot/intellij/global-copilot-instructions.md"
            code, out = self.install("--jetbrains-legacy")
            self.assertEqual(code, 0, out)
            self.assertTrue(jb.is_file())
            self.assertNotIn(".github/zethus/", jb.read_text(encoding="utf-8"))
            self.assertEqual(self.install("--uninstall")[0], 0)
            self.assertFalse(jb.exists())
            jb.parent.mkdir(parents=True, exist_ok=True)
            jb.write_text("my global rules", encoding="utf-8")
            code, out = self.install("--jetbrains-legacy")
            self.assertEqual(code, 0, out)
            self.assertIn("keep", out)
            self.assertEqual(jb.read_text(encoding="utf-8"), "my global rules")

    def test_jetbrains_legacy_on_linux_is_said_plainly(self):
        code, out = self.install()
        self.assertEqual(code, 0, out)
        self.assertNotIn("JetBrains", out)
        code, out = self.install("--jetbrains-legacy")
        self.assertEqual(code, 0, out)
        self.assertIn("no location on Linux", out)

    def test_jetbrains_legacy_needs_user_mode(self):
        with self.assertRaises(SystemExit) as ctx, redirect_stderr(io.StringIO()):
            install_mod.main(["--target", str(self.home), "--jetbrains-legacy"])
        self.assertEqual(ctx.exception.code, 2)


class WithMnemosyne(FakeHome):
    """``--with-mnemosyne`` hands off to mnemosyne/install.py; without it nothing is delegated.
    That installer's own behaviour is covered in tests/test_mnemosyne_install.py."""

    def setUp(self):
        super().setUp()
        self.calls: list[list[str]] = []
        for patcher in (mock.patch.object(install_mod, "PLATFORM", "linux"),
                        mock.patch.object(install_mod, "run_mnemosyne", self.fake_mnemosyne)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.exit = 0

    def fake_mnemosyne(self, argv):
        self.calls.append(argv)
        return self.exit

    def test_without_the_flag_nothing_is_delegated(self):
        target = self.home / "repo"
        target.mkdir()
        for argv in (["--user", "--dry-run"], ["--user"], ["--user", "--uninstall"],
                     ["--target", str(target)]):
            run(install_mod, *argv)
        self.assertEqual(self.calls, [])

    def test_user_mode_passes_the_repo_and_dry_run(self):
        code, out = run(install_mod, "--user", "--with-mnemosyne", "--mnemosyne-repo", "~/mem", "--dry-run")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.calls, [["--user", "--repo", "~/mem", "--dry-run"]])

    def test_user_mode_passes_the_copilot_hooks_folder(self):
        code, out = run(install_mod, "--user", "--with-mnemosyne",
                        "--mnemosyne-copilot-hooks-dir", "~/my-hooks")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.calls, [["--user", "--copilot-hooks-dir", "~/my-hooks"]])

    def test_the_copilot_hooks_folder_needs_with_mnemosyne_and_an_install(self):
        for argv in (["--user", "--mnemosyne-copilot-hooks-dir", "x"],
                     ["--user", "--uninstall", "--with-mnemosyne", "--mnemosyne-copilot-hooks-dir", "x"]):
            with self.subTest(argv=argv), self.assertRaises(SystemExit) as ctx, \
                    redirect_stderr(io.StringIO()):
                install_mod.main(argv)
            self.assertEqual(ctx.exception.code, 2)

    def test_repo_mode_passes_the_target(self):
        target = self.home / "repo"
        target.mkdir()
        code, out = run(install_mod, "--target", str(target), "--with-mnemosyne")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.calls, [["--target", str(target)]])

    def test_uninstall_runs_both_even_when_zethus_has_nothing_to_remove(self):
        code, _ = run(install_mod, "--user", "--uninstall", "--with-mnemosyne")
        self.assertEqual(code, 1)                   # no Zethus manifest; the worse code wins
        self.assertEqual(self.calls, [["--user", "--uninstall"]])

    def test_a_refused_zethus_install_stops_before_mnemosyne(self):
        target = self.home / "repo"
        (target / ".github" / "agents").mkdir(parents=True)
        (target / ".github" / "agents" / "zethus.agent.md").write_text("mine", encoding="utf-8")
        code, _ = run(install_mod, "--target", str(target), "--with-mnemosyne")
        self.assertEqual(code, 1)
        self.assertEqual(self.calls, [])

    def test_a_failed_mnemosyne_step_fails_the_run(self):
        self.exit = 1
        self.assertEqual(run(install_mod, "--user", "--with-mnemosyne")[0], 1)

    def test_mnemosyne_repo_needs_the_flag(self):
        with self.assertRaises(SystemExit) as ctx, redirect_stderr(io.StringIO()):
            install_mod.main(["--user", "--mnemosyne-repo", "x"])
        self.assertEqual(ctx.exception.code, 2)

    def test_the_real_handoff_runs_mnemosynes_installer(self):
        """End to end through the real run_mnemosyne, with pip and claude faked on its side."""
        from tests.test_mnemosyne_install import FakeHost
        from tests.test_mnemosyne_install import mi as mnemosyne_install
        host = FakeHost()
        with mock.patch.object(install_mod, "run_mnemosyne", WithMnemosyne.real_run_mnemosyne), \
                mock.patch.dict(os.environ, {"SHELL": "/bin/bash"}), \
                mock.patch.object(mnemosyne_install, "PLATFORM", "linux"), \
                mock.patch.object(mnemosyne_install, "run", host.run), \
                mock.patch.object(mnemosyne_install, "which", host.which):
            os.environ.pop("MNEMOSYNE_REPO", None)
            code, out = run(install_mod, "--user", "--with-mnemosyne", "--dry-run")
        self.assertEqual(code, 0, out)
        self.assertIn("mnemosyne: install.py --user --dry-run", out)
        self.assertIn("create    ~/repos/mnemosyne-local", out)
        self.assertIn("create    ~/.copilot/hooks/mnemosyne.json", out)
        self.assertIn("create    ~/.copilot/hooks/mnemosyne_hook.py", out)
        self.assertEqual(out.count("dry run: nothing written"), 2)
        self.assertEqual(list(self.home.iterdir()), [])

    real_run_mnemosyne = staticmethod(install_mod.run_mnemosyne)


class ConfigResolution(FakeHome):
    def setUp(self):
        super().setUp()
        self.repo = Path(self._tmp.name) / "repo"
        (self.repo / ".git").mkdir(parents=True)

    def put(self, where: Path, name: str) -> None:
        where.parent.mkdir(parents=True, exist_ok=True)
        where.write_text(json.dumps({"gates": {"steps": [{"name": name, "command": py("pass")}]}}),
                         encoding="utf-8")

    def winner(self) -> str:
        config, _ = sys.modules["_common"].load_config(self.repo)
        return config["gates"]["steps"][0]["name"] if config else "discovery"

    def test_resolution_order(self):
        self.assertEqual(self.winner(), "discovery")
        self.put(self.copilot / "zethus/config.json", "user")
        self.assertEqual(self.winner(), "user")
        self.put(self.repo / ".claude/amphion.config.json", "amphion")
        self.assertEqual(self.winner(), "amphion")
        self.put(self.repo / ".copilot/zethus.config.json", "untracked")
        self.assertEqual(self.winner(), "untracked")
        self.put(self.repo / "elsewhere.json", "env")
        with mock.patch.dict(os.environ, {"ZETHUS_CONFIG": "elsewhere.json"}):
            self.assertEqual(self.winner(), "env")
            self.put(self.repo / ".github/zethus.config.json", "committed")
            self.assertEqual(self.winner(), "committed")

    def test_user_default_drives_gates_and_is_shown_without_the_home_path(self):
        self.put(self.copilot / "zethus/config.json", "user")
        code, out = run(gates_mod, "--repo", str(self.repo))
        self.assertEqual(code, 0, out)
        self.assertIn("Gates from: ~/.copilot/zethus/config.json", out)
        self.assertIn("| user | PASS |", out)


class WindowsCommandResolution(unittest.TestCase):
    """The Windows rules are exercised on every OS through ``resolve(windows=True)``."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.bin = self.root / "maven" / "bin"
        self.bin.mkdir(parents=True)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        patcher = mock.patch.dict(os.environ, {"PATHEXT": ".COM;.EXE;.BAT;.CMD"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def touch(self, path: Path) -> Path:
        path.write_text("", encoding="utf-8")
        return path

    def resolve(self, argv0: str):
        return gates_mod.resolve(argv0, self.repo, windows=True, path=str(self.bin))

    def test_bare_command_finds_the_cmd_wrapper_not_the_posix_script(self):
        self.touch(self.bin / "mvn")               # Maven's bin/ ships both
        cmd = self.touch(self.bin / "mvn.cmd")
        self.assertEqual(Path(self.resolve("mvn")), cmd)

    def test_bat_is_found_and_pathext_order_wins(self):
        bat = self.touch(self.bin / "tool.bat")
        self.assertEqual(Path(self.resolve("tool")), bat)
        exe = self.touch(self.bin / "tool.exe")
        self.assertEqual(Path(self.resolve("tool")), exe)

    def test_explicit_extension_is_taken_as_given(self):
        cmd = self.touch(self.bin / "mvn.cmd")
        self.assertEqual(Path(self.resolve("mvn.cmd")), cmd)

    def test_extensionless_only_is_not_runnable(self):
        self.touch(self.bin / "mvn")
        self.assertIsNone(self.resolve("mvn"))

    def test_repo_relative_wrapper_resolves_through_pathext(self):
        self.touch(self.repo / "mvnw")
        cmd = self.touch(self.repo / "mvnw.cmd")
        self.assertEqual(Path(self.resolve("./mvnw")), cmd)
        self.assertEqual(Path(self.resolve("./mvnw.cmd")), cmd)

    def test_posix_rules_are_unchanged(self):
        self.touch(self.repo / "mvnw")
        self.assertEqual(Path(gates_mod.resolve("./mvnw", self.repo, windows=False)), self.repo / "mvnw")

    def test_maven_discovery_prefers_the_wrapper(self):
        self.touch(self.repo / "pom.xml")
        gates, evidence = gates_mod.discover(self.repo)
        self.assertEqual(gates[0].argv, ["mvn", "-B", "verify"])
        wrapper = "mvnw.cmd" if os.name == "nt" else "mvnw"
        self.touch(self.repo / wrapper)
        gates, evidence = gates_mod.discover(self.repo)
        self.assertEqual(gates[0].argv, ["./" + wrapper, "-B", "verify"])
        self.assertIn("pom.xml + " + wrapper, evidence)
        self.assertEqual(gates[0].display, f"./{wrapper} -B verify", "no host path in the PR table")

    @unittest.skipUnless(os.name == "nt", "runs a real .cmd file")
    def test_configured_bare_command_runs_a_cmd_wrapper(self):
        (self.bin / "zethusgate.cmd").write_text("@exit /b 0\r\n", encoding="utf-8")
        (self.repo / ".github").mkdir()
        (self.repo / ".github/zethus.config.json").write_text(
            json.dumps({"gates": {"steps": [{"name": "mvn", "command": "zethusgate verify"}]}}),
            encoding="utf-8")
        with mock.patch.dict(os.environ, {"PATH": str(self.bin) + os.pathsep + os.environ["PATH"]}):
            code, out = run(gates_mod, "--repo", str(self.repo))
        self.assertEqual(code, 0, out)
        self.assertIn("| mvn | PASS |", out)


if __name__ == "__main__":
    unittest.main()
