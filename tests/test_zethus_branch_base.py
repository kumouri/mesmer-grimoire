"""Two skills set up Zethus's per-repo choices: a whole config for a new repo, and one branch's
parent and update type. These tests pin the helper script behind the second and the skills' rules.

Ceryce's request, 2026-12-24 (paraphrased): a skill to set up a new repo that picks out each option
in the Zethus config, and a skill to set a branch's parent and its update type.

``zethus/scripts/set-branch-base.py`` edits ``branchModel.bases`` and ``branchModel.updates``. What
has to hold:

- **The edit is surgical.** Only the member it was asked about changes: key order, one-line objects,
  indentation, line endings and a missing final newline all survive; a missing key is inserted
  beside its sibling; the result is the config the resolver reads.
- **A clash is found before it is written.** A tie refuses (nothing written); a shadow is warned.
- **It edits the file the scripts read**, never creates one unasked, never writes on ``--dry-run``,
  never writes an invalid result.
- **The skills** exist, ask with the question tool, and say what the helper and the checks are.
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
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
KIT = REPO / "zethus"
SCRIPT = KIT / "scripts" / "set-branch-base.py"
EXAMPLE = KIT / "zethus.config.example.json"
SETUP = KIT / "skills" / "zethus-setup-repo" / "SKILL.md"
BRANCH = KIT / "skills" / "zethus-branch-base" / "SKILL.md"


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


sbb = load("zethus_set_branch_base_under_test", SCRIPT)
BF = sbb._load_base_freshness()


class Cli(unittest.TestCase):
    """Runs the script in a temp repo, with no real user-level config or run log in the way."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "repo"
        self.root.mkdir()
        self.home = Path(self._tmp.name) / "home"
        self.home.mkdir()
        common = sys.modules["_common"]
        patch = mock.patch.object(common, "user_home", lambda: self.home)
        patch.start()
        self.addCleanup(patch.stop)
        env = mock.patch.dict(os.environ, {"ZETHUS_CONFIG": ""})
        env.start()
        self.addCleanup(env.stop)

    def config(self, text: str, where: str = ".github/zethus.config.json", newline: str | None = None
               ) -> Path:
        path = self.root / where
        path.parent.mkdir(parents=True, exist_ok=True)
        data = text.encode("utf-8")
        if newline:
            data = data.replace(b"\n", newline.encode())
        path.write_bytes(data)
        return path

    def run_cli(self, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = sbb.main(["--repo", str(self.root), "--log", "off", *args])
            except SystemExit as exc:                  # argparse's own usage error
                code = exc.code
        return code, out.getvalue(), err.getvalue()


EXAMPLE_TEXT = EXAMPLE.read_text(encoding="utf-8")


class SurgicalEdit(Cli):
    def test_only_the_two_maps_change_in_the_shipped_example(self):
        path = self.config(EXAMPLE_TEXT)
        code, out, err = self.run_cli("--branch", "search/*", "--base", "epic/search",
                                      "--update", "merge")
        self.assertEqual(code, 0, err)
        new = path.read_text(encoding="utf-8")
        old_lines, new_lines = EXAMPLE_TEXT.splitlines(), new.splitlines()
        self.assertEqual(len(old_lines), len(new_lines))
        changed = [(a, b) for a, b in zip(old_lines, new_lines) if a != b]
        self.assertEqual([b.strip() for _, b in changed],
                         ['"bases": { "search/*": "epic/search" },',
                          '"updates": { "search/*": "merge" },'])
        self.assertEqual(json.loads(new)["branchModel"]["bases"], {"search/*": "epic/search"})

    def test_the_result_is_what_the_resolver_reads(self):
        self.config(EXAMPLE_TEXT)
        self.run_cli("--branch", "search/*", "--base", "epic/search", "--update", "rebase")
        config = json.loads((self.root / ".github/zethus.config.json").read_text(encoding="utf-8"))
        self.assertEqual(BF.match_base("search/ranking", BF.bases_map(config))[0], "epic/search")
        self.assertEqual(BF.update_for(config, "search/ranking")[0], "rebase")
        self.assertEqual(BF.update_for(config, "feature/other")[0], "merge")

    def test_key_order_and_one_line_objects_survive(self):
        text = ('{\n  "gates": { "steps": [ { "name": "t", "command": "make" } ] },\n'
                '  "branchModel": { "update": "merge", "base": "main", "style": "rebase" },\n'
                '  "_note": "keep"\n}\n')
        path = self.config(text)
        code, _out, err = self.run_cli("--branch", "epic/a", "--base", "main")
        self.assertEqual(code, 0, err)
        new = path.read_text(encoding="utf-8")
        self.assertTrue(new.startswith('{\n  "gates": { "steps": [ { "name": "t", "command": "make" } ] },\n'))
        self.assertTrue(new.endswith('"_note": "keep"\n}\n'))
        parsed = json.loads(new)
        self.assertEqual(list(parsed), ["gates", "branchModel", "_note"])
        self.assertEqual(list(parsed["branchModel"]), ["update", "base", "bases", "style"])
        self.assertIn('"base": "main", "bases": { "epic/a": "main" }, "style"', new)

    def test_a_missing_updates_key_goes_after_update(self):
        path = self.config('{\n  "branchModel": {\n    "base": "develop",\n    "update": "merge",\n'
                           '    "maxBehind": 0\n  }\n}\n')
        self.run_cli("--branch", "spike/*", "--update", "rebase")
        parsed = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(list(parsed["branchModel"]), ["base", "update", "updates", "maxBehind"])
        self.assertEqual(parsed["branchModel"]["updates"], {"spike/*": "rebase"})

    def test_a_missing_branch_model_is_added_at_the_end(self):
        path = self.config('{\n  "spec": { "dir": "docs/specs" }\n}\n')
        code, _o, err = self.run_cli("--branch", "epic/a", "--base", "develop", "--update", "merge")
        self.assertEqual(code, 0, err)
        new = path.read_text(encoding="utf-8")
        parsed = json.loads(new)
        self.assertEqual(list(parsed), ["spec", "branchModel"])
        self.assertEqual(parsed["branchModel"], {"bases": {"epic/a": "develop"},
                                                 "updates": {"epic/a": "merge"}})
        self.assertTrue(new.startswith('{\n  "spec": { "dir": "docs/specs" },\n  "branchModel"'))

    def test_an_empty_object_and_an_empty_branch_model(self):
        for text in ("{}\n", '{\n  "branchModel": {}\n}\n'):
            with self.subTest(text=text):
                path = self.config(text)
                code, _o, err = self.run_cli("--branch", "epic/a", "--base", "develop")
                self.assertEqual(code, 0, err)
                self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["branchModel"],
                                 {"bases": {"epic/a": "develop"}})

    def test_crlf_and_a_missing_final_newline_are_kept(self):
        text = '{\n  "branchModel": {\n    "base": "develop",\n    "bases": {}\n  }\n}'
        path = self.config(text, newline="\r\n")
        code, _o, err = self.run_cli("--branch", "epic/a", "--base", "develop")
        self.assertEqual(code, 0, err)
        raw = path.read_bytes()
        self.assertFalse(raw.endswith(b"\n"))
        self.assertNotIn(b"\n", raw.replace(b"\r\n", b""))
        self.assertEqual(json.loads(raw.decode("utf-8"))["branchModel"]["bases"],
                         {"epic/a": "develop"})

    def test_a_changed_entry_keeps_its_place_and_a_new_one_goes_last(self):
        path = self.config('{\n  "branchModel": {\n    "base": "develop",\n    "bases": {\n'
                           '      "b/*": "x",\n      "a/*": "y"\n    }\n  }\n}\n')
        self.run_cli("--branch", "b/*", "--base", "z")
        self.run_cli("--branch", "c/*", "--base", "w")
        bases = json.loads(path.read_text(encoding="utf-8"))["branchModel"]["bases"]
        self.assertEqual(list(bases.items()), [("b/*", "z"), ("a/*", "y"), ("c/*", "w")])
        self.assertIn('    "bases": {\n      "b/*": "z",', path.read_text(encoding="utf-8"))

    def test_unset_removes_the_entry_and_an_empty_map_stays_as_braces(self):
        path = self.config('{\n  "branchModel": {\n    "bases": { "a/*": "develop" },\n'
                           '    "updates": { "a/*": "rebase", "b/*": "merge" }\n  }\n}\n')
        code, _o, err = self.run_cli("--branch", "a/*", "--unset", "both")
        self.assertEqual(code, 0, err)
        model = json.loads(path.read_text(encoding="utf-8"))["branchModel"]
        self.assertEqual(model, {"bases": {}, "updates": {"b/*": "merge"}})
        self.assertIn('"bases": {},', path.read_text(encoding="utf-8"))

    def test_a_long_map_goes_multiline(self):
        path = self.config('{\n  "branchModel": {\n    "bases": {}\n  }\n}\n')
        for i in range(6):
            self.run_cli("--branch", f"long-lived-feature-family-{i}/*", "--base", f"epic/number-{i}")
        new = path.read_text(encoding="utf-8")
        self.assertIn('"bases": {\n', new)
        self.assertEqual(len(json.loads(new)["branchModel"]["bases"]), 6)

    def test_the_same_entry_twice_is_no_change(self):
        path = self.config(EXAMPLE_TEXT)
        self.run_cli("--branch", "search/*", "--base", "epic/search")
        once = path.read_bytes()
        code, out, _e = self.run_cli("--branch", "search/*", "--base", "epic/search")
        self.assertEqual(code, 0)
        self.assertIn("no change", out)
        self.assertEqual(path.read_bytes(), once)


class WhichFile(Cli):
    def test_it_edits_the_first_config_the_scripts_read(self):
        shared = self.config('{ "branchModel": { "base": "develop" } }\n')
        mine = self.config('{ "branchModel": { "base": "main" } }\n', ".copilot/zethus.config.json")
        code, out, err = self.run_cli("--branch", "a/*", "--base", "develop")
        self.assertEqual(code, 0, err)
        self.assertIn("a/*", shared.read_text(encoding="utf-8"))
        self.assertNotIn("a/*", mine.read_text(encoding="utf-8"))
        self.assertIn(".github/zethus.config.json", out)

    def test_explicit_config_wins(self):
        self.config('{ "branchModel": { "base": "develop" } }\n')
        mine = self.config('{ "branchModel": { "base": "main" } }\n', ".copilot/zethus.config.json")
        code, _o, err = self.run_cli("--config", str(mine), "--branch", "a/*", "--base", "main")
        self.assertEqual(code, 0, err)
        self.assertIn("a/*", mine.read_text(encoding="utf-8"))

    def test_no_config_is_refused_unless_create(self):
        code, _o, err = self.run_cli("--branch", "a/*", "--base", "develop")
        self.assertEqual(code, 2)
        self.assertIn("zethus-setup-repo", err)
        self.assertFalse((self.root / ".github").exists())
        code, _o, err = self.run_cli("--branch", "a/*", "--base", "develop", "--create")
        self.assertEqual(code, 0, err)
        made = json.loads((self.root / ".github/zethus.config.json").read_text(encoding="utf-8"))
        self.assertEqual(made, {"branchModel": {"bases": {"a/*": "develop"}}})

    def test_create_at_an_explicit_path(self):
        target = self.root / ".copilot" / "zethus.config.json"
        code, _o, err = self.run_cli("--config", str(target), "--branch", "a", "--update", "rebase",
                                     "--create")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(target.read_text(encoding="utf-8")),
                         {"branchModel": {"updates": {"a": "rebase"}}})

    def test_dry_run_writes_nothing_and_shows_the_diff(self):
        path = self.config(EXAMPLE_TEXT)
        before = path.read_bytes()
        code, out, _e = self.run_cli("--branch", "search/*", "--base", "epic/search", "--dry-run")
        self.assertEqual(code, 0)
        self.assertEqual(path.read_bytes(), before)
        self.assertIn('+    "bases": { "search/*": "epic/search" },', out)
        self.assertIn("nothing written", out)

    def test_it_reports_whether_git_tracks_the_file(self):
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        path = self.config('{ "branchModel": { "base": "develop" } }\n')
        _c, out, _e = self.run_cli("--branch", "a/*", "--base", "develop", "--dry-run")
        self.assertIn("not tracked by git", out)
        subprocess.run(["git", "-C", str(self.root), "add", str(path)], check=True)
        _c, out, _e = self.run_cli("--branch", "a/*", "--base", "develop", "--dry-run")
        self.assertIn("tracked by git: a change to land", out)

    def test_a_config_that_is_not_json_is_a_usage_error_and_untouched(self):
        path = self.config("{ not json")
        code, _o, err = self.run_cli("--branch", "a/*", "--base", "develop")
        self.assertEqual(code, 2)
        self.assertIn("not valid JSON", err)
        self.assertEqual(path.read_text(encoding="utf-8"), "{ not json")

    def test_a_missing_parent_branch_is_a_warning(self):
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        self.config('{ "branchModel": { "base": "develop" } }\n')
        code, out, err = self.run_cli("--branch", "a/*", "--base", "epic/none", "--dry-run")
        self.assertEqual(code, 0, err)
        self.assertIn("origin/epic/none does not exist", out)


class Clashes(Cli):
    def test_a_tie_is_refused_and_nothing_is_written(self):
        path = self.config('{ "branchModel": { "bases": { "x*": "develop" } } }\n')
        before = path.read_bytes()
        code, _o, err = self.run_cli("--branch", "*y", "--base", "epic/other")
        self.assertEqual(code, 2)
        self.assertIn("equally", err)
        self.assertEqual(path.read_bytes(), before)

    def test_a_tie_with_the_same_value_is_not_a_clash(self):
        self.config('{ "branchModel": { "bases": { "x*": "develop" } } }\n')
        code, _o, err = self.run_cli("--branch", "*y", "--base", "develop")
        self.assertEqual(code, 0, err)

    def test_a_tie_in_the_updates_map_is_refused_too(self):
        self.config('{ "branchModel": { "updates": { "x*": "merge" } } }\n')
        code, _o, err = self.run_cli("--branch", "*y", "--update", "rebase")
        self.assertEqual(code, 2)
        self.assertIn("equally", err)

    def test_an_exact_entry_that_hides_a_glob_is_warned_and_written(self):
        path = self.config('{ "branchModel": { "bases": { "search/*": "epic/search" } } }\n')
        code, out, err = self.run_cli("--branch", "search/ranking", "--base", "develop")
        self.assertEqual(code, 0, err)
        self.assertIn("shadows 'search/*'", out)
        self.assertIn("search/ranking", path.read_text(encoding="utf-8"))

    def test_a_glob_that_a_more_specific_entry_beats_is_warned(self):
        self.config('{ "branchModel": { "bases": { "search/ranking": "develop" } } }\n')
        code, out, err = self.run_cli("--branch", "search/*", "--base", "epic/search")
        self.assertEqual(code, 0, err)
        self.assertIn("shadowed by 'search/ranking'", out)

    def test_a_more_specific_glob_shadows_a_broader_one(self):
        self.config('{ "branchModel": { "updates": { "*": "merge" } } }\n')
        code, out, err = self.run_cli("--branch", "spike/*", "--update", "rebase")
        self.assertEqual(code, 0, err)
        self.assertIn("shadows '*'", out)

    def test_an_entry_clear_of_the_rest_raises_no_warning(self):
        self.config('{ "branchModel": { "bases": { "search/*": "epic/search" } } }\n')
        code, out, _e = self.run_cli("--branch", "docs/*", "--base", "develop")
        self.assertEqual(code, 0)
        self.assertNotIn("warning", out)

    def test_bad_input_is_refused(self):
        self.config('{ "branchModel": { "base": "develop", "bases": { "a": "b" } } }\n')
        cases = {
            "a glob as a base": ("--branch", "x", "--base", "epic/*"),
            "its own base": ("--branch", "x", "--base", "x"),
            "the default base as a key": ("--branch", "develop", "--base", "epic/x"),
            "a cycle": ("--branch", "b", "--base", "a"),
            "nothing to set": ("--branch", "x"),
            "contradiction": ("--branch", "x", "--base", "y", "--unset", "base"),
        }
        for what, args in cases.items():
            with self.subTest(what):
                code, _o, err = self.run_cli(*args)
                self.assertEqual(code, 2, err)
        code, _o, _e = self.run_cli("--branch", "x", "--update", "squash")
        self.assertEqual(code, 2)                      # argparse's own refusal

    def test_the_default_base_comes_from_the_config(self):
        self.config('{ "branchModel": { "base": "main" } }\n')
        code, _o, err = self.run_cli("--branch", "main", "--base", "epic/x")
        self.assertEqual(code, 2)
        self.assertIn("default base", err)


class Samples(unittest.TestCase):
    def test_samples_match_their_own_pattern(self):
        import fnmatch
        for pattern in ("epic/search", "search/*", "*", "a?c", "r[xy]/*", "x*y", "[!a]b"):
            names = sbb.samples(pattern)
            self.assertTrue(names, pattern)
            for name in names:
                self.assertTrue(fnmatch.fnmatchcase(name, pattern), (pattern, name))

    def test_a_plain_name_is_its_own_sample(self):
        self.assertEqual(sbb.samples("epic/search"), ["epic/search"])


class RunLog(Cli):
    def test_the_run_is_logged(self):
        self.config(EXAMPLE_TEXT)
        log = Path(self._tmp.name) / "log" / "sbb.log"
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            sbb.main(["--repo", str(self.root), "--log", str(log), "--branch", "a/*", "--base",
                      "develop", "--dry-run"])
        text = log.read_text(encoding="utf-8")
        for expected in ("start repo=", "config: .github/zethus.config.json", "bases: 'a/*'",
                         "exit 0"):
            self.assertIn(expected, text)


class Skills(unittest.TestCase):
    def read(self, path: Path) -> str:
        return re.sub(r"\s+", " ", path.read_text(encoding="utf-8"))

    def test_both_exist_with_frontmatter(self):
        for path, name in ((SETUP, "zethus-setup-repo"), (BRANCH, "zethus-branch-base")):
            head = path.read_text(encoding="utf-8").split("---")[1]
            self.assertIn(f"name: {name}", head)
            self.assertEqual(path.parent.name, name)

    def test_both_ask_with_the_question_tool_and_never_in_prose(self):
        for path in (SETUP, BRANCH):
            text = self.read(path)
            for phrase in ("question tool", "(Recommended)", "ask-with-the-question-tool.md",
                           "no option preselected" if path == BRANCH else "no option is preselected"):
                self.assertIn(phrase, text, f"{path.parent.name}: {phrase}")

    def test_setup_decides_every_option_and_never_overwrites_silently(self):
        text = self.read(SETUP)
        self.assertIn("one row per option", text)
        self.assertIn("a one-line reason", text)
        self.assertIn("never overwrites one silently", text)
        self.assertIn("git diff --no-index", text)
        self.assertIn("Keep the existing file", text)
        self.assertIn("A dismissed picker, or no answer, means no change", text.replace("**", ""))
        self.assertIn("Never write `identity`", text)
        self.assertIn("What this skill always asks", text)

    def test_setup_covers_every_top_level_option_in_the_example(self):
        text = SETUP.read_text(encoding="utf-8")
        example = json.loads(EXAMPLE_TEXT)
        for block in example:
            if block.startswith("_"):
                continue
            self.assertIn(block, text, f"the setup skill never mentions {block}")
        for key in example["branchModel"]:
            self.assertIn(f"branchModel.{key}", text, key)

    def test_setup_validates_with_the_kits_own_scripts(self):
        text = SETUP.read_text(encoding="utf-8")
        for command in ("run-local-gates.py --list --config", "base-freshness.py --base-for",
                        "jenkins-url.py --config"):
            self.assertIn(command, text)

    def test_branch_base_shows_before_and_after_with_base_for(self):
        text = BRANCH.read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r"base-freshness\.py --base-for <example branch>", text)), 2)
        for phrase in ("scripts/set-branch-base.py", "--dry-run", "tie:", "shadows", "shadowed by",
                       "Recommend `merge`", "unshared", "repo-wide"):
            self.assertIn(phrase, text, phrase)

    def test_the_skills_name_the_same_resolution_rules_as_the_record(self):
        text = self.read(BRANCH)
        self.assertIn("an exact name beats any glob", text)
        self.assertIn("the glob with the most literal characters beats the rest", text)
        self.assertIn("amendment-2026-12-24-merge-or-rebase-per-branch-and-merge-by-default", text)

    def test_the_readme_lists_both_skills_and_the_script(self):
        readme = (KIT / "README.md").read_text(encoding="utf-8")
        for needle in ("skills/zethus-setup-repo", "skills/zethus-branch-base",
                       "scripts/set-branch-base.py"):
            self.assertIn(needle, readme)


if __name__ == "__main__":
    unittest.main()
