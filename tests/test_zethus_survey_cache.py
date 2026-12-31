"""The Stage 0 survey cache: ``zethus/docs/check-cost.md`` §1, Phase 3 (questions 1 and 2).

Ceryce ruled on 2026-12-30 to cache ``baseline-gates.py survey`` only, for 24 hours by default
(``baselineGates.cacheHours``), with a per-gate ``"cache": false``. A survey whose whole key matches
a stored result is reported as CACHED with the run it came from, and runs no gate. ``--fresh``,
``$ZETHUS_BASELINE_CACHE=off`` and ``baselineGates.cache: false`` bypass it, and ``run-local-gates``
never reads it (``run-once-per-phase.md``, addendum 2026-12-30). These tests are the spec's Phase 3
Test plan rows, plus ``check-cost.py`` counting the hits and misses.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
KIT = REPO / "zethus"
SCRIPTS = KIT / "scripts"
BASELINE = SCRIPTS / "baseline-gates.py"
GATES = SCRIPTS / "run-local-gates.py"
CHECK_COST = SCRIPTS / "check-cost.py"

# A gate that appends one character to a file outside the repo each time it runs, so a test can
# count runs without leaving an untracked file in the tree (which would change the key).
COUNT = ("import pathlib, sys; p = pathlib.Path(sys.argv[1]); "
         "p.write_text((p.read_text() if p.exists() else '') + 'x')")
RED = "import sys; print('src/app.py:3: E501 line too long'); sys.exit(1)"


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def git(where: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(where), "-c", "user.name=t", "-c", "user.email=t@example.com",
                           "-c", "commit.gpgsign=false", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


class Box(unittest.TestCase):
    """A throwaway clone with counted gates, and a survey run as a subprocess."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.root = self.base / "repo"
        self.root.mkdir()
        self.logs = self.base / "logs"
        self.logs.mkdir()
        self.log = self.logs / "baseline-gates.log"
        self.bin = self.base / "bin"
        self.bin.mkdir()
        git(self.root, "init", "-q", "-b", "develop")
        git(self.root, "config", "core.autocrlf", "false")
        (self.root / "README.md").write_text("base\n", encoding="utf-8")
        self.env = {k: v for k, v in os.environ.items()
                    if k not in ("ZETHUS_BASELINE_CACHE", "ZETHUS_CONFIG", "ZETHUS_GATE_LIST_REUSE")}
        self.env["ZETHUS_BASELINE_LOG"] = str(self.log)
        self.env["ZETHUS_RUN_LOCAL_GATES_LOG"] = str(self.logs / "run-local-gates.log")
        self.config(self.steps())
        self.commit("base")

    # -- the repo

    def counter(self, name: str) -> Path:
        return self.base / f"ran-{name}.txt"

    def runs(self, name: str) -> int:
        path = self.counter(name)
        return len(path.read_text()) if path.exists() else 0

    def step(self, name: str, **extra) -> dict:
        return {"name": name, "command": [sys.executable, "-c", COUNT, str(self.counter(name))], **extra}

    def steps(self, *more: dict) -> list[dict]:
        return [self.step("lint"), self.step("unit"), *more]

    def config(self, steps: list[dict], **keys) -> None:
        (self.root / ".github").mkdir(exist_ok=True)
        (self.root / ".github" / "zethus.config.json").write_text(
            json.dumps({"gates": {"steps": steps}, **keys}), encoding="utf-8")

    def commit(self, message: str) -> None:
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", message)

    def cache_dir(self, where: Path | None = None) -> Path:
        common = Path(git(where or self.root, "rev-parse", "--git-common-dir"))
        common = common if common.is_absolute() else (where or self.root) / common
        return common / "zethus" / "baseline-cache"

    def entries(self) -> list[Path]:
        folder = self.cache_dir()
        return sorted(folder.glob("*.json")) if folder.is_dir() else []

    def record(self, where: Path | None = None) -> dict:
        path = Path(git(where or self.root, "rev-parse", "--git-path", "zethus/baseline-gates.json"))
        path = path if path.is_absolute() else (where or self.root) / path
        return json.loads(path.read_text(encoding="utf-8"))

    # -- running

    def survey(self, *args: str, where: Path | None = None, env: dict | None = None) -> tuple[int, str]:
        r = subprocess.run([sys.executable, str(BASELINE), "--repo", str(where or self.root), "survey", *args],
                           capture_output=True, text=True, encoding="utf-8", env=env or self.env)
        return r.returncode, r.stdout + r.stderr

    def gates(self) -> tuple[int, str]:
        r = subprocess.run([sys.executable, str(GATES), "--repo", str(self.root)],
                           capture_output=True, text=True, encoding="utf-8", env=self.env)
        return r.returncode, r.stdout + r.stderr

    def runs_of_log(self) -> list[list[str]]:
        """The survey log's lines, one list per run, in order."""
        runs: dict[str, list[str]] = {}
        for line in self.log.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^\S+ \[([^\]]+)\] (.*)$", line)
            if m:
                runs.setdefault(m.group(1), []).append(m.group(2))
        return list(runs.values())

    def last_run(self) -> list[str]:
        return self.runs_of_log()[-1]

    def miss(self) -> str:
        line = next(m for m in self.last_run() if m.strip().startswith("cache: miss"))
        return line.strip()


class AHitIsAHit(Box):
    """Same key: the second survey is a hit, runs no gate, and says CACHED."""

    def test_a_green_survey_is_reused_and_labelled(self):
        code, first = self.survey()
        self.assertEqual(code, 0, first)
        self.assertNotIn("CACHED", first)
        self.assertEqual((self.runs("lint"), self.runs("unit")), (1, 1))
        source = self.record()["runId"]
        code, out = self.survey()
        self.assertEqual(code, 0, out)
        self.assertEqual((self.runs("lint"), self.runs("unit")), (1, 1), "a hit runs no gate")
        lines = [ln for ln in out.splitlines() if ln.strip()]
        self.assertEqual(len(lines), 1, out)
        self.assertIn("Phase -1: nothing to remediate — CACHED, not re-run: all 2 gate(s) were green", out)
        self.assertIn(f"by run {source}", out)
        self.assertIn("`--fresh` re-runs it", out)
        self.assertRegex(out, r"`None — every local gate was green on the untouched base \(\w{7}\), "
                              r"surveyed \d{4}-\d\d-\d\d \(cached result of run " + re.escape(source) + r"\)\.`")
        record = self.record()
        self.assertTrue(record["cached"])
        self.assertEqual(record["sourceRun"], source)
        self.assertNotEqual(record["runId"], source)
        log = self.last_run()
        self.assertTrue(any(m.strip().startswith(f"cache: hit from run {source}") for m in log), log)
        self.assertTrue(any(m.strip().startswith("cache: key ") for m in log))
        self.assertFalse(any(re.match(r"\s+gate \w+: (PASS|FAIL) in ", m) for m in log),
                         "a hit logs no gate execution, so check-cost counts none")
        self.assertTrue(any("verdict: CACHED from run" in m for m in log))

    def test_a_red_survey_is_reused_with_its_table_and_exit_code(self):
        self.config(self.steps({"name": "ruff", "command": [sys.executable, "-c", RED]}))
        (self.root / "src").mkdir()
        (self.root / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")
        self.commit("red")
        code, first = self.survey()
        self.assertEqual(code, 1, first)
        code, out = self.survey()
        self.assertEqual(code, 1, out)
        self.assertEqual(self.runs("lint"), 1)
        self.assertTrue(out.startswith("baseline-gates — CACHED, not re-run: survey of the untouched base"), out)
        self.assertIn("| ruff | `src/app.py` | E501 | fix |", out)
        self.assertIn("--- ruff (last 1 lines) ---", out, "the failed gate's output tail comes back too")
        self.assertEqual(self.record()["findings"][0]["file"], "src/app.py")
        self.assertTrue(any("verdict: CACHED from run" in m and "RED" in m for m in self.last_run()))
        self.assertFalse(any(m.strip().startswith("verdict: RED") for m in self.last_run()),
                         "a reused red is not a new catch")

    def test_scope_still_reads_a_cached_record(self):
        self.survey()
        self.survey()
        r = subprocess.run([sys.executable, str(BASELINE), "--repo", str(self.root), "scope"],
                           capture_output=True, text=True, encoding="utf-8", env=self.env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class EachPartMisses(Box):
    """The key catches what the measurement said a commit-only key would miss."""

    def setUp(self):
        super().setUp()
        code, out = self.survey()
        self.assertEqual(code, 0, out)

    def assert_miss(self, *parts: str) -> None:
        before = self.runs("lint")
        code, out = self.survey()
        self.assertEqual(self.runs("lint"), before + 1, out)
        self.assertNotIn("CACHED", out)
        why = self.miss()
        for part in parts:
            self.assertIn(part, why)

    def test_a_new_commit(self):
        (self.root / "README.md").write_text("changed\n", encoding="utf-8")
        self.commit("next")
        # Another commit: no entry is for it, so the miss says so rather than naming a part.
        self.assert_miss("no entry for this commit")

    def test_an_untracked_file(self):
        (self.root / "notes.txt").write_text("scratch\n", encoding="utf-8")
        self.assert_miss("key changed: untracked")

    def test_a_gates_argv(self):
        steps = self.steps()
        steps[1]["command"].append("--verbose")
        self.config(steps)
        git(self.root, "commit", "-q", "-am", "argv")
        code, out = self.survey()
        self.assertNotIn("CACHED", out)
        # A config edit is a commit here, so the parts are compared with the base commit's entry.
        self.assertIn("no entry for this commit", self.miss())

    def test_a_gates_argv_and_the_config_bytes_name_their_parts(self):
        """With the commit unchanged (a config outside the tree), the miss names each part."""
        personal = self.base / "personal.json"
        steps = self.steps()
        steps[1]["command"].append("--verbose")
        personal.write_text(json.dumps({"gates": {"steps": steps}}), encoding="utf-8")
        env = dict(self.env, ZETHUS_CONFIG=str(personal))
        (self.root / ".github" / "zethus.config.json").unlink()
        git(self.root, "commit", "-q", "-am", "config moves out of the tree")
        self.assertEqual(self.survey(env=env)[0], 0)
        # Same commit, the argv changed again: the gates and the config part both differ.
        steps[1]["command"].append("--again")
        personal.write_text(json.dumps({"gates": {"steps": steps}}), encoding="utf-8")
        before = self.runs("unit")
        self.survey(env=env)
        self.assertEqual(self.runs("unit"), before + 1)
        why = self.miss()
        self.assertIn("gates", why)
        self.assertIn("config", why)
        # Only the config's bytes: a key outside gates.* is a miss on config alone.
        personal.write_text(json.dumps({"gates": {"steps": steps}, "spec": {"dir": "x"}}), encoding="utf-8")
        self.survey(env=env)
        self.assertEqual(self.miss(), "cache: miss (key changed: config)")

    def test_a_tools_mtime(self):
        name = "fakelint"
        tool = self.bin / (name + (".cmd" if os.name == "nt" else ""))
        tool.write_text("@exit /b 0\r\n" if os.name == "nt" else "#!/bin/sh\nexit 0\n", encoding="utf-8")
        tool.chmod(0o755)
        self.env["PATH"] = str(self.bin) + os.pathsep + self.env.get("PATH", "")
        self.config(self.steps({"name": "fake", "command": [name]}))
        self.commit("a tool on PATH")
        self.assertEqual(self.survey()[0], 0)
        self.assertEqual(self.survey()[1].count("CACHED"), 1)
        later = time.time() + 120
        os.utime(tool, (later, later))
        self.assert_miss("key changed: toolchain fake")

    def test_a_changed_script_is_a_miss(self):
        mod = load("baseline_gates_cache_t", BASELINE)
        entry = json.loads(self.entries()[0].read_text(encoding="utf-8"))
        self.assertTrue(set(entry["parts"]) >= {"head", "tree", "untracked", "gates", "config", "python",
                                                "toolchain lint", "toolchain unit", "baseline-gates.py",
                                                "run-local-gates.py"}, entry["parts"])
        _, why = mod.lookup([dict(entry, key="other", parts=dict(entry["parts"], **{"baseline-gates.py": "0"}))],
                            set(), entry["key"], entry["parts"], 24)
        self.assertEqual(why, "key changed: baseline-gates.py")


class AlwaysBypassable(Box):
    """``--fresh``, the variable, the config switch and a gate's ``"cache": false`` each run it."""

    def setUp(self):
        super().setUp()
        self.assertEqual(self.survey()[0], 0)

    def test_fresh_runs_every_gate_and_replaces_the_entry(self):
        old = json.loads(self.entries()[0].read_text(encoding="utf-8"))["runId"]
        code, out = self.survey("--fresh")
        self.assertEqual(code, 0, out)
        self.assertNotIn("CACHED", out)
        self.assertEqual(self.runs("lint"), 2)
        self.assertIn("cache: bypassed (--fresh)", "\n".join(self.last_run()))
        entries = self.entries()
        self.assertEqual(len(entries), 1)
        self.assertNotEqual(json.loads(entries[0].read_text(encoding="utf-8"))["runId"], old)

    def test_the_variable_turns_it_off(self):
        env = dict(self.env, ZETHUS_BASELINE_CACHE="off")
        for _ in range(2):
            self.assertNotIn("CACHED", self.survey(env=env)[1])
        self.assertEqual(self.runs("lint"), 3)
        self.assertIn("cache: off (ZETHUS_BASELINE_CACHE=off)", "\n".join(self.last_run()))

    def test_the_config_switch_turns_it_off(self):
        self.config(self.steps(), baselineGates={"cache": False})
        self.commit("cache off")
        for _ in range(2):
            self.assertNotIn("CACHED", self.survey()[1])
        self.assertEqual(self.runs("lint"), 3)
        self.assertIn("cache: off (baselineGates.cache false)", "\n".join(self.last_run()))

    def test_a_gate_with_cache_false_always_runs_and_the_rest_still_hit(self):
        self.config(self.steps(self.step("snapshot", cache=False)))
        self.commit("a gate that pulls moving dependencies")
        self.assertEqual(self.survey()[0], 0)
        self.assertEqual((self.runs("lint"), self.runs("snapshot")), (2, 1))
        code, out = self.survey()
        self.assertEqual(code, 0, out)
        self.assertEqual((self.runs("lint"), self.runs("unit"), self.runs("snapshot")), (2, 2, 2))
        self.assertIn("CACHED, not re-run", out)
        self.assertIn('`snapshot` has `"cache": false` and ran fresh', out)
        self.assertIn("snapshot run fresh).`", out)
        gates = {g["name"]: g for g in self.record()["gates"]}
        self.assertTrue(gates["snapshot"].get("fresh"))
        self.assertNotIn("fresh", gates["lint"])

    def test_a_cache_flag_that_is_not_a_boolean_is_a_usage_error(self):
        self.config(self.steps(self.step("snapshot", cache="no")))
        self.commit("bad flag")
        code, out = self.survey()
        self.assertEqual(code, 2, out)
        self.assertIn("gates.steps[2].cache must be true or false", out)


class Bounds(Box):
    """An exit-3 survey is never reused, and an entry past the cache age is a miss and deleted."""

    def test_an_incomplete_survey_is_never_reused(self):
        self.config(self.steps({"name": "sonar", "command": "no-such-tool-zz scan"}))
        self.commit("a gate with no toolchain")
        for _ in range(2):
            code, out = self.survey()
            self.assertEqual(code, 3, out)
            self.assertNotIn("CACHED", out)
        self.assertEqual(self.runs("lint"), 2)
        self.assertEqual(self.entries(), [])
        self.assertIn("cache: not stored (an incomplete survey, exit 3, is never reused)",
                      "\n".join(self.last_run()))

    def age_entry(self, hours: float) -> Path:
        path = self.entries()[0]
        entry = json.loads(path.read_text(encoding="utf-8"))
        entry["time"] -= hours * 3600
        path.write_text(json.dumps(entry), encoding="utf-8")
        return path

    def test_an_entry_older_than_24_hours_is_a_miss_and_deleted(self):
        self.survey()
        old = self.age_entry(25)
        self.survey()
        self.assertEqual(self.runs("lint"), 2)
        self.assertEqual(self.miss(), "cache: miss (older than 24 h)")
        self.assertTrue(any("cache: deleted 1 entry older than 24 h" in m for m in self.last_run()))
        self.assertTrue(old.exists(), "the run that missed stored its own result under the same key")
        self.assertEqual(len(self.entries()), 1)

    def test_cache_hours_sets_the_age(self):
        self.config(self.steps(), baselineGates={"cacheHours": 1})
        self.commit("one hour")
        self.survey()
        self.age_entry(0.5)
        self.assertIn("CACHED", self.survey()[1])
        self.age_entry(1)
        self.survey()
        self.assertEqual(self.miss(), "cache: miss (older than 1 h)")

    def test_a_cache_age_that_is_not_a_positive_number_is_a_usage_error(self):
        for bad in (0, -1, "24", True):
            with self.subTest(bad):
                self.config(self.steps(), baselineGates={"cacheHours": bad})
                # The config is checked before the tree, so the tracked edit is not what refuses it.
                code, out = self.survey()
                git(self.root, "checkout", "-q", "--", ".")
                self.assertEqual(code, 2, out)
                self.assertIn("baselineGates.cacheHours must be a number of hours above 0", out)

    def test_cache_clear_deletes_every_entry_and_runs_nothing(self):
        self.survey()
        (self.root / "notes.txt").write_text("x\n", encoding="utf-8")
        self.survey()
        self.assertEqual(len(self.entries()), 2)
        code, out = self.survey("--cache-clear")
        self.assertEqual(code, 0, out)
        self.assertIn("cleared 2 cached survey(s)", out)
        self.assertEqual(self.entries(), [])
        self.assertEqual(self.runs("lint"), 2)
        self.assertIn("cache: cleared 2 entries", "\n".join(self.last_run()))


class TwoWorktrees(Box):
    """The commonest repeat (F2): two worktrees cut from one base commit share one cache."""

    def test_the_second_worktree_hits(self):
        self.assertEqual(self.survey()[0], 0)
        second = self.base / "second"
        git(self.root, "worktree", "add", "-q", "-b", "feature/other", str(second))
        self.addCleanup(git, self.root, "worktree", "remove", "--force", str(second))
        code, out = self.survey(where=second)
        self.assertEqual(code, 0, out)
        self.assertIn("CACHED, not re-run", out)
        self.assertEqual(self.runs("lint"), 1)
        # One folder, compared as a file: Windows may name the temp dir by its 8.3 short form.
        self.assertTrue(os.path.samefile(self.cache_dir(second), self.cache_dir()))
        record = self.record(second)
        self.assertEqual(record["branch"], "feature/other")
        self.assertTrue(record["cached"])


class StageSixNeverReadsIt(Box):
    """``run-local-gates`` never reads the cache: Stage 6 stays a real run."""

    def test_run_local_gates_runs_every_gate_after_a_cached_survey(self):
        self.survey()
        self.assertIn("CACHED", self.survey()[1])
        for n in (2, 3):
            code, out = self.gates()
            self.assertEqual(code, 0, out)
            self.assertEqual((self.runs("lint"), self.runs("unit")), (n, n))
            self.assertNotIn("CACHED", out)

    def test_its_source_has_no_cache(self):
        text = GATES.read_text(encoding="utf-8")
        for word in ("baseline-cache", "BASELINE_CACHE", "survey_key", "cacheHours"):
            self.assertNotIn(word, text)


class CheckCostShowsHitsAndMisses(Box):
    def test_hits_misses_and_fresh_repeats_are_counted(self):
        self.survey()                                    # miss: no entry
        self.survey()                                    # hit
        (self.root / "notes.txt").write_text("x\n", encoding="utf-8")
        self.survey()                                    # miss: untracked
        self.survey("--fresh")                           # bypassed: a fresh repeat on one key
        cc = load("check_cost_survey_cache", CHECK_COST)
        rows, extra = cc.measure(self.logs)
        c = extra["survey-cache"]
        self.assertEqual((c["fresh"], c["fresh_repeats"], c["hits"], c["misses"], c["bypassed"]),
                         (3, 1, 1, 2, 1))
        self.assertEqual(c["missed"], {"no entry for this commit": 1, "untracked": 1})
        bg = next(r for r in rows if r.check == "baseline-gates")
        self.assertEqual((bg.runs, bg.cached, bg.repeats, bg.catches), (4, 1, 1, 0))
        text = cc.render(rows, extra, None)
        self.assertIn("Survey cache (Phase 3)", text)
        self.assertIn("- cached hits 1, run no gate;", text)
        self.assertIn("by the part that missed: no entry for this commit 1, untracked 1", text)
        self.assertIn("bypassed with --fresh 1", text)
        self.assertIn("The 1 cached hit(s) ran no gate, so none is a repeat.", text)

    def test_a_cached_red_is_not_a_catch(self):
        self.config(self.steps({"name": "red", "command": [sys.executable, "-c", RED]}))
        self.commit("red")
        self.survey()
        self.survey()
        cc = load("check_cost_survey_cache_red", CHECK_COST)
        rows, _ = cc.measure(self.logs)
        bg = next(r for r in rows if r.check == "baseline-gates")
        self.assertEqual((bg.runs, bg.catches, bg.cached), (2, 1, 1))


class TheSentenceAndTheRecord(unittest.TestCase):
    """The cached form of the ``None —`` sentence is accepted where the spec is written, and the
    addendum says where the ruling is enforced."""

    CACHED = "cached result of run"

    def test_spec_skills_and_templates_accept_the_cached_sentence(self):
        for rel in ("skills/write-spec-full/SKILL.md", "skills/write-spec-minimum/SKILL.md",
                    "templates/spec-full.md", "templates/spec-minimum.md"):
            with self.subTest(rel):
                text = (KIT / rel).read_text(encoding="utf-8")
                self.assertIn(self.CACHED, text)
                self.assertIn("CACHED", text)

    def test_the_remediation_check_accepts_the_cached_sentence(self):
        check = load("gate_remediation_cache_t", SCRIPTS / "gate-remediation-check.py")
        text = ("# A\n\n## Pre-existing gate failures\n\n"
                "None — every local gate was green on the untouched base (abc1234), surveyed "
                "2026-12-30 (cached result of run 20261230T110215.123-4242).\n\n"
                "## Gate remediation\n\nNone — no phase remediates anything a local gate checks.\n")
        self.assertEqual(check.check_pre_existing(text, "DRAFT", []), [])

    def test_the_addendum_names_where_it_is_enforced(self):
        text = (KIT / "docs" / "run-once-per-phase.md").read_text(encoding="utf-8")
        addendum = text.split("## Addendum, 2026-12-30", 1)[1].split("\n## ", 1)[0]
        self.assertNotIn("Not built yet", addendum)
        self.assertIn("**Enforced where.**", addendum)
        for name in ("baseline-gates.py", "_gate_inputs.py", "run-local-gates.py",
                     "tests/test_zethus_survey_cache.py"):
            self.assertIn(name, addendum)


if __name__ == "__main__":
    unittest.main()
