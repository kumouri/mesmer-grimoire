"""check-cost Phase 5: one fetch per checkpoint, one gate list, an input fingerprint.

``zethus/docs/check-cost.md`` §5 and question 6. Three fixes for work a measurement found done
twice inside one push, none of which changes a verdict, an exit code or which gates run:

- **5.3** every gate line, and the survey, carries a fingerprint of the gate's inputs;
- **5.2** one resolver for the gate list, its discovered list reused while nothing it reads changed;
- **5.1** a lookup that follows a checkpoint (``--reuse-fetch``) reuses that checkpoint's fetch, and
  a checkpoint always makes its own.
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
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
KIT = ROOT / "zethus"
SCRIPTS = KIT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import _gate_inputs as gi  # noqa: E402
from _common import worktree_file  # noqa: E402


def load(path: Path):
    name = "overlap_" + path.stem.replace("-", "_")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module          # dataclasses resolve annotations through sys.modules
    spec.loader.exec_module(module)
    return module


fresh = load(SCRIPTS / "base-freshness.py")
gates_mod = load(SCRIPTS / "run-local-gates.py")
baseline = load(SCRIPTS / "baseline-gates.py")
remediation = load(SCRIPTS / "gate-remediation-check.py")
cost = load(SCRIPTS / "check-cost.py")

INPUT_RE = re.compile(r" input=([0-9a-f]{12}) ")
HAS_GIT = shutil.which("git") is not None


def run(module, *argv: str) -> tuple[int, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = module.main(list(argv))
    return code, out.getvalue() + err.getvalue()


class Lines(list):
    """A log that keeps its lines: the ``log`` callable the resolver takes."""

    run_id = "test-run"

    def __call__(self, message: str) -> None:
        self.append(message)


class Temp(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        home = self.base / "_home"
        env = {"HOME": str(home), "USERPROFILE": str(home), "ZETHUS_IDENTITY_FORGE": "off"}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("ZETHUS_CONFIG", None)
        os.environ.pop("ZETHUS_GATE_LIST_REUSE", None)
        gates_mod._RESOLVED.clear()
        self.logs = self.base / "_logs"
        self.logs.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def git(self, where: Path, *args: str) -> str:
        return subprocess.run(["git", "-C", str(where), "-c", "user.name=t",
                               "-c", "user.email=t@example.com", *args],
                              check=True, capture_output=True, text=True).stdout.strip()

    def commit_all(self, where: Path, message: str) -> None:
        self.git(where, "add", "-A")
        self.git(where, "commit", "-q", "-m", message)

    def log_lines(self, name: str) -> list[str]:
        path = self.logs / name
        return path.read_text(encoding="utf-8").splitlines() if path.is_file() else []


# --------------------------------------------------------------------------- 5.3 fingerprint


@unittest.skipUnless(HAS_GIT, "git not installed")
class Fingerprint(Temp):
    """Ruling 3: every gate line, and the survey, carries its inputs' fingerprint."""

    def setUp(self):
        super().setUp()
        self.repo = self.base / "repo"
        self.repo.mkdir()
        self.git(self.repo, "init", "-q", "-b", "main")
        (self.repo / "a.txt").write_text("one\n", encoding="utf-8")
        self.set_gates(["import sys", "pass"])
        self.commit_all(self.repo, "init")

    def set_gates(self, codes: list[str], extra: str = "") -> None:
        steps = [{"name": f"g{i}", "command": [sys.executable, "-c", code]}
                 for i, code in enumerate(codes)]
        path = self.repo / ".github" / "zethus.config.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"gates": {"steps": steps}}) + extra, encoding="utf-8")

    def gates_run(self) -> list[str]:
        log = self.logs / "run-local-gates.log"
        code, out = run(gates_mod, "--repo", str(self.repo), "--log", str(log))
        self.assertEqual(code, 0, out)
        lines = log.read_text(encoding="utf-8").splitlines()
        run_id = re.search(r"\[([^\]]+)\]", lines[-1]).group(1)
        return [ln for ln in lines if f"[{run_id}]" in ln]

    def inputs_of(self, lines: list[str]) -> list[str]:
        return [INPUT_RE.search(ln).group(1) for ln in lines if re.search(r"  gate g\d: ", ln)]

    def test_every_gate_line_ends_with_its_input_and_the_run_has_one_inputs_line(self):
        lines = self.gates_run()
        gate_lines = [ln for ln in lines if re.search(r"  gate g\d: ", ln)]
        self.assertEqual(len(gate_lines), 2, lines)
        for line in gate_lines:
            self.assertRegex(line, r"gate g\d: PASS in [\d.]+s exit 0 input=[0-9a-f]{12} `")
        inputs = [ln for ln in lines if "  inputs: " in ln]
        self.assertEqual(len(inputs), 1, lines)
        self.assertRegex(inputs[0], r"inputs: tree=[0-9a-f]{12} untracked=0:\w+ config=[0-9a-f]{12} "
                                    r"python=\d+\.\d+")
        self.assertNotEqual(*self.inputs_of(lines), "two gates, two commands, two inputs")

    def test_it_is_stable_when_nothing_changed(self):
        self.assertEqual(self.inputs_of(self.gates_run()), self.inputs_of(self.gates_run()))

    def test_a_tracked_edit_or_a_new_untracked_file_changes_it(self):
        before = self.inputs_of(self.gates_run())
        (self.repo / "a.txt").write_text("two\n", encoding="utf-8")
        edited = self.inputs_of(self.gates_run())
        self.assertTrue(all(a != b for a, b in zip(before, edited)), "a tracked edit")
        (self.repo / "new.txt").write_text("x\n", encoding="utf-8")
        untracked = self.inputs_of(self.gates_run())
        self.assertTrue(all(a != b for a, b in zip(edited, untracked)), "a new untracked file")
        (self.repo / "a.txt").write_text("one\n", encoding="utf-8")
        (self.repo / "new.txt").unlink()
        self.assertEqual(self.inputs_of(self.gates_run()), before, "back as it was, same input")

    def test_config_bytes_and_argv_change_it(self):
        before = self.inputs_of(self.gates_run())
        self.set_gates(["import sys", "pass"], extra="\n")         # same gates, other bytes
        self.assertTrue(all(a != b for a, b in zip(before, self.inputs_of(self.gates_run()))))
        gate = gates_mod.Gate("g", [sys.executable, "-c", "pass"], "config")
        other = gates_mod.Gate("g", [sys.executable, "-c", "pass", "x"], "config")
        parts = gi.RunInputs("t", 0, "u", "c", "3")
        self.assertNotEqual(parts.fingerprint(gate, None, sys.executable),
                            parts.fingerprint(other, None, sys.executable), "argv")
        self.assertNotEqual(parts.fingerprint(gate, None, sys.executable),
                            parts.fingerprint(gate, 30.0, sys.executable), "timeout")

    def test_a_newer_tool_changes_it(self):
        tool = self.base / "tool.cmd"
        tool.write_text("x", encoding="utf-8")
        gate = gates_mod.Gate("g", ["tool"], "config")
        parts = gi.RunInputs("t", 0, "u", "c", "3")
        first = parts.fingerprint(gate, None, str(tool))
        self.assertEqual(first, parts.fingerprint(gate, None, str(tool)))
        stat = tool.stat()
        os.utime(tool, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
        self.assertNotEqual(first, parts.fingerprint(gate, None, str(tool)), "a newer mtime")
        self.assertNotEqual(first, parts.fingerprint(gate, None, None), "a tool now missing")

    def test_the_path_of_a_tool_is_never_shown(self):
        lines = self.gates_run()
        inputs = next(ln for ln in lines if "  inputs: " in ln)
        self.assertNotIn(str(Path(sys.executable).parent), inputs)

    def test_the_survey_logs_and_records_each_gates_input(self):
        log, record = self.logs / "baseline-gates.log", self.base / "record.json"
        code, out = run(baseline, "--repo", str(self.repo), "--log", str(log), "--record",
                        str(record), "survey")
        self.assertEqual(code, 0, out)
        lines = log.read_text(encoding="utf-8").splitlines()
        results = [ln for ln in lines if re.search(r"  gate g\d: PASS in ", ln)]
        self.assertEqual(len(results), 2, lines)
        logged = [re.search(r" input=([0-9a-f]{12})$", ln).group(1) for ln in results]
        data = json.loads(record.read_text(encoding="utf-8"))
        self.assertEqual([g["input"] for g in data["gates"]], logged)
        self.assertEqual(set(data["inputs"]), {"tree", "untracked", "untrackedHash", "config",
                                               "python"})
        self.assertEqual(len([ln for ln in lines if "  inputs: " in ln]), 1)
        self.assertEqual(logged, self.inputs_of(self.gates_run()),
                         "a survey and a gate run on the same clean tree: the same inputs")


# --------------------------------------------------------------------------- 5.2 gate list


@unittest.skipUnless(HAS_GIT, "git not installed")
class GateList(Temp):
    """Ruling 2: one resolved list per checkpoint, never stale when config or build files change."""

    def setUp(self):
        super().setUp()
        self.repo = self.base / "repo"
        self.repo.mkdir()
        self.git(self.repo, "init", "-q", "-b", "main")
        self.package({"lint": "x", "test": "x"})

    def package(self, scripts: dict) -> None:
        (self.repo / "package.json").write_text(json.dumps({"scripts": scripts}), encoding="utf-8")

    def resolve(self, config: dict | None = None, path: Path | None = None):
        log = Lines()
        got = gates_mod.resolve_gates(self.repo, config or {}, path, log, "run-1")
        return got, log

    def test_a_second_resolution_reuses_the_list_in_one_process_and_across_runs(self):
        first, _ = self.resolve()
        self.assertEqual(first.how, "discovered")
        self.assertTrue(worktree_file(self.repo, gates_mod.LIST_NAME).is_file())
        again, log = self.resolve()
        self.assertEqual(again.how, "reused")
        self.assertIn("this run's own resolution", log[0])
        gates_mod._RESOLVED.clear()                      # a new process: only the stored list
        stored, log = self.resolve()
        self.assertEqual(stored.how, "reused")
        self.assertIn("reused from run run-1", log[0])
        self.assertEqual([g.name for g in stored.gates], [g.name for g in first.gates])
        self.assertEqual([g.argv for g in stored.gates], [g.argv for g in first.gates])
        self.assertIsNot(stored.gates[0], first.gates[0], "a run's results are never shared")

    def test_a_build_file_change_is_a_miss_and_the_new_gate_is_listed(self):
        self.resolve()
        self.package({"lint": "x", "test": "x", "build": "x"})
        got, log = self.resolve()
        self.assertEqual(got.how, "discovered")
        self.assertIn("build", [g.name for g in got.gates])
        self.assertIn("key changed: package.json", log[0])
        (self.repo / "pom.xml").write_text("<project/>", encoding="utf-8")
        got, log = self.resolve()
        self.assertIn("maven verify", [g.name for g in got.gates], "a newly required gate")
        self.assertIn("pom.xml", log[0])

    def test_a_config_change_is_a_miss(self):
        self.resolve()
        path = self.repo / ".copilot" / "zethus.config.json"
        path.parent.mkdir()
        path.write_text(json.dumps({"spec": {"dir": "x"}}), encoding="utf-8")
        got, log = self.resolve({"spec": {"dir": "x"}}, path)
        self.assertEqual(got.how, "discovered")
        self.assertIn("config", log[0])
        path.write_text(json.dumps({"gates": {"steps": [{"name": "only", "command": "x"}]}}),
                        encoding="utf-8")
        got, log = self.resolve(json.loads(path.read_text(encoding="utf-8")), path)
        self.assertEqual((got.how, [g.name for g in got.gates]), ("config", ["only"]),
                         "a list from config is the config, read every run")

    def test_a_stored_list_older_than_the_window_is_a_miss(self):
        self.resolve()
        path = worktree_file(self.repo, gates_mod.LIST_NAME)
        entry = json.loads(path.read_text(encoding="utf-8"))
        entry["time"] -= 61 * 60
        path.write_text(json.dumps(entry), encoding="utf-8")
        gates_mod._RESOLVED.clear()
        got, log = self.resolve()
        self.assertEqual(got.how, "discovered")
        self.assertIn("older than 60 min", log[0])

    def test_reuse_off_discovers_every_time_and_stores_nothing(self):
        with mock.patch.dict(os.environ, {"ZETHUS_GATE_LIST_REUSE": "off"}):
            self.assertEqual(self.resolve()[0].how, "discovered")
            self.assertEqual(self.resolve()[0].how, "discovered")
        self.assertFalse(worktree_file(self.repo, gates_mod.LIST_NAME).exists())

    def test_a_list_from_config_is_never_stored(self):
        got, log = self.resolve({"gates": {"steps": [{"name": "a", "command": "x"}]}})
        self.assertEqual(got.how, "config")
        self.assertIn("list from config", log[0])
        self.assertFalse(worktree_file(self.repo, gates_mod.LIST_NAME).exists())

    def test_the_listing_the_remediation_check_and_the_survey_share_one_resolution(self):
        """F32's three resolutions: the listing discovers, the other two reuse its list."""
        (self.repo / "package.json").unlink()
        tests = self.repo / "tests"
        tests.mkdir()
        (tests / "__init__.py").write_text("", encoding="utf-8")
        (tests / "test_ok.py").write_text("import unittest\n\n\nclass T(unittest.TestCase):\n"
                                          "    def test_ok(self):\n        pass\n",
                                          encoding="utf-8")
        self.commit_all(self.repo, "init")
        listing = self.logs / "run-local-gates.log"
        code, out = run(gates_mod, "--repo", str(self.repo), "--list", "--log", str(listing))
        self.assertEqual(code, 0, out)
        self.assertTrue(any("gates: list discovered" in ln for ln in self.log_lines(listing.name)))
        gates_mod._RESOLVED.clear()

        log = Lines()
        names = remediation.gate_names(self.repo, {}, None, log)
        self.assertEqual(names, {"unittest"})
        self.assertTrue(any("gates: list reused from run" in ln for ln in log), log)

        survey = self.logs / "baseline-gates.log"
        code, out = run(baseline, "--repo", str(self.repo), "--log", str(survey), "--record",
                        str(self.base / "record.json"), "survey")
        self.assertEqual(code, 0, out)
        self.assertTrue(any("gates: list reused" in ln for ln in self.log_lines(survey.name)))


# --------------------------------------------------------------------------- 5.1 fetch


@unittest.skipUnless(HAS_GIT, "git not installed")
class FetchReuse(Temp):
    """Ruling 1: no fetch twice at one checkpoint; a checkpoint always fetches its own."""

    def setUp(self):
        super().setUp()
        self.origin = self.base / "_origin.git"
        self.seed = self.base / "_seed"
        self.work = self.base / "work"
        self.git(self.base, "init", "-q", "--bare", "-b", "main", str(self.origin))
        self.git(self.base, "clone", "-q", str(self.origin), str(self.seed))
        (self.seed / "a.txt").write_text("init\n", encoding="utf-8")
        self.commit_all(self.seed, "init")
        self.git(self.seed, "push", "-q", "origin", "HEAD:main", "HEAD:develop")
        self.git(self.base, "clone", "-q", str(self.origin), str(self.work))
        self.git(self.work, "checkout", "-q", "-b", "feature/x", "origin/develop")
        (self.work / "mine.txt").write_text("mine\n", encoding="utf-8")
        self.commit_all(self.work, "my change")
        self.log = self.logs / "base-freshness.log"
        self.record = worktree_file(self.work, fresh.CHECKPOINT_NAME)

    def check(self, *argv: str) -> tuple[int, str]:
        return run(fresh, "--repo", str(self.work), "--log", str(self.log), *argv)

    def land_on_base(self, n: int = 1, branch: str = "develop") -> None:
        self.git(self.seed, "fetch", "-q", "origin")
        self.git(self.seed, "checkout", "-q", "-B", branch, f"origin/{branch}")
        for i in range(n):
            (self.seed / f"theirs-{os.urandom(3).hex()}.txt").write_text(f"{i}\n", encoding="utf-8")
            self.commit_all(self.seed, f"theirs {i}")
        self.git(self.seed, "push", "-q", "origin", branch)

    def fetch_lines(self) -> list[str]:
        return [ln.split("] ", 1)[1].strip() for ln in self.log_lines(self.log.name)
                if re.search(r"\]   fetch ", ln)]

    def test_a_lookup_after_a_checkpoint_makes_no_fetch(self):
        self.assertEqual(self.check()[0], 0)
        self.assertTrue(self.record.is_file(), "the checkpoint leaves its fetch behind")
        self.land_on_base(1)                       # lands after the checkpoint's fetch
        code, out = self.check("--merge-base-only", "--reuse-fetch")
        self.assertEqual(code, 0, out)
        self.assertIn("(0 commit(s) behind", out, "no fetch: the new commit is not seen")
        self.assertIn("reused from this checkpoint's run", out)
        self.assertEqual(self.fetch_lines()[-1].split(" (")[0],
                         "fetch origin: reused from checkpoint run "
                         + json.loads(self.record.read_text(encoding="utf-8"))["runId"])
        self.assertEqual(sum(ln == "fetch origin: ok" for ln in self.fetch_lines()), 1,
                         "one fetch at this checkpoint")
        code, out = self.check("--merge-base-only")
        self.assertIn("(1 commit(s) behind", out, "a lookup without the flag fetches, as before")

    def test_a_reused_lookup_asks_the_remote_nothing(self):
        """With the remote gone, a flagged lookup still answers: no fetch, and no ls-remote for a
        parent the checkpoint already asked about."""
        self.git(self.work, "push", "-q", "origin", "origin/develop:refs/heads/epic/x")
        self.git(self.work, "fetch", "-q", "origin")
        path = self.work / ".copilot" / "zethus.config.json"
        path.parent.mkdir()
        path.write_text(json.dumps({"branchModel": {"bases": {"feature/*": "epic/x"}}}),
                        encoding="utf-8")
        with open(self.work / self.git(self.work, "rev-parse", "--git-path", "info/exclude"),
                  "a", encoding="utf-8") as fh:
            fh.write(".copilot/\n")
        self.assertEqual(self.check()[0], 0)
        parents = json.loads(self.record.read_text(encoding="utf-8"))["parents"]
        self.assertEqual(parents, {"epic/x": True})
        self.git(self.work, "remote", "set-url", "origin", str(self.base / "_gone.git"))
        for argv in (("--base-for", "feature/y"), ("--merge-base-only",)):
            code, out = self.check(*argv, "--reuse-fetch")
            self.assertEqual(code, 0, out)
            self.assertNotIn("could not fetch", out)
            self.assertIn("origin/epic/x", out)
            self.assertIn("reused from this checkpoint's run", out)
        text = self.log.read_text(encoding="utf-8")
        self.assertIn("ls-remote origin epic/x not asked again", text)
        self.assertNotIn("gave no answer", text)

    def test_every_checkpoint_run_fetches_even_with_a_record(self):
        self.assertEqual(self.check()[0], 0)
        self.land_on_base(1)
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("STALE — 1 commit(s) behind", out, "pre-push's fetch sees what Stage 0's missed")
        self.assertEqual(sum(ln == "fetch origin: ok" for ln in self.fetch_lines()), 2)

    def test_reuse_fetch_on_a_checkpoint_is_a_usage_error(self):
        for argv in ((), ("--as-is",)):
            code, out = self.check(*argv, "--reuse-fetch")
            self.assertEqual(code, 2, out)
            self.assertIn("A checkpoint always fetches", out)

    def test_an_old_record_or_another_remote_means_a_fetch(self):
        self.assertEqual(self.check()[0], 0)
        data = json.loads(self.record.read_text(encoding="utf-8"))
        data["time"] -= 61 * 60
        self.record.write_text(json.dumps(data), encoding="utf-8")
        self.land_on_base(1)
        code, out = self.check("--merge-base-only", "--reuse-fetch")
        self.assertIn("(1 commit(s) behind", out)
        self.assertNotIn("reused from this checkpoint", out)
        self.assertIn("not reused (the checkpoint's fetch is older than 60 min)",
                      self.log.read_text(encoding="utf-8"))

        self.assertEqual(self.check()[0], 1)        # a fresh checkpoint, for origin
        self.git(self.work, "remote", "add", "upstream", str(self.origin))
        code, out = self.check("--merge-base-only", "--reuse-fetch", "--remote", "upstream")
        self.assertEqual(code, 0, out)
        self.assertNotIn("reused from this checkpoint", out)
        self.assertIn("not reused (the checkpoint fetched 'origin', not 'upstream')",
                      self.log.read_text(encoding="utf-8"))

    def test_a_checkpoint_whose_fetch_fails_leaves_nothing_to_reuse(self):
        self.assertEqual(self.check()[0], 0)
        self.git(self.work, "remote", "set-url", "origin", str(self.base / "_gone.git"))
        self.assertEqual(self.check()[0], 3)
        self.assertFalse(self.record.exists(), "a failed checkpoint removes the last one's fetch")
        code, out = self.check("--merge-base-only", "--reuse-fetch")
        self.assertEqual(code, 0, out)
        self.assertIn("could not fetch", out, "it fetched, since there was nothing to reuse")
        self.assertIn("not reused (no checkpoint fetch recorded", self.log.read_text(encoding="utf-8"))

    def test_a_checkpoint_with_no_fetch_leaves_nothing_to_reuse(self):
        self.assertEqual(self.check()[0], 0)
        self.assertEqual(self.check("--no-fetch")[0], 0)
        self.assertFalse(self.record.exists())

    def test_as_is_is_a_checkpoint_too(self):
        self.assertEqual(self.check("--as-is")[0], 0)
        self.assertTrue(self.record.is_file())

    def test_lookups_never_write_the_record(self):
        self.assertEqual(self.check("--merge-base-only")[0], 0)
        self.assertEqual(self.check("--base-for", "feature/y")[0], 0)
        self.assertFalse(self.record.exists(), "only a checkpoint is a checkpoint")


class SkillsSayIt(unittest.TestCase):
    """Only the step that follows a checkpoint passes ``--reuse-fetch``."""

    def test_the_pr_description_lookups_reuse_the_pre_push_fetch(self):
        text = (KIT / "skills/zethus-pr-description/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("base-freshness.py --base-for <branch> --reuse-fetch", text)
        self.assertIn("base-freshness.py --merge-base-only --reuse-fetch", text)

    def test_a_lookup_between_checkpoints_does_not(self):
        for skill in ("research-existing-code", "implement-phase", "zethus-conduct"):
            text = (KIT / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
            self.assertNotIn("--reuse-fetch", text, skill)


# --------------------------------------------------------------------------- check-cost


class CheckCostCountsTheOverlap(unittest.TestCase):
    """How to re-measure, step 6: the next measurement can count all three."""

    def test_overlap_counts_from_fixture_logs(self):
        with tempfile.TemporaryDirectory() as tmp:
            logs = Path(tmp)
            t = "2027-01-05T10:00:00.000"
            (logs / "base-freshness.log").write_text("\n".join([
                f"{t} [r1] base-freshness: start mode=gate repo=a",
                f"{t} [r1]   fetch origin: ok",
                f"{t} [r2] base-freshness: start mode=--merge-base-only repo=a",
                f"{t} [r2]   fetch origin: reused from checkpoint run r1 (12s old)",
                f"{t} [r3] base-freshness: start mode=--base-for repo=a",
                f"{t} [r3]   fetch origin: not reused (no checkpoint fetch recorded); fetching",
                f"{t} [r3]   fetch origin failed: could not read",
                f"{t} [r4] base-freshness: start mode=--as-is repo=a",
                f"{t} [r4]   fetch origin: ok",
            ]) + "\n", encoding="utf-8")
            (logs / "run-local-gates.log").write_text("\n".join([
                "2027-01-05T10:01:00.000 [g1]   gates: list discovered (key abc; no stored list)",
                "2027-01-05T10:01:00.000 [g1]   gate unit: PASS in 60.000s exit 0 "
                "input=aaaaaaaaaaaa `x`",
                "2027-01-05T10:01:00.000 [g1]   gate lint: FAIL in 6.000s exit 1 "
                "input=bbbbbbbbbbbb `y`",
                "2027-01-05T10:02:00.000 [g2]   gates: list reused from run g1 (60s old, key abc)",
                "2027-01-05T10:02:00.000 [g2]   gate unit: PASS in 30.000s exit 0 "
                "input=aaaaaaaaaaaa `x`",
                "2027-01-05T10:02:00.000 [g2]   gate lint: PASS in 6.000s exit 0 "
                "input=bbbbbbbbbbbb `y`",
                "2026-12-01T10:00:00 [old]   gate unit: PASS in 1.000s exit 0 `x`",
            ]) + "\n", encoding="utf-8")
            (logs / "baseline-gates.log").write_text(
                "2027-01-05T09:00:00.000 [b1]   gates: list from config .github/zethus.config.json\n"
                "2027-01-05T09:00:00.000 [b1]   gate unit: run `x` (config)\n", encoding="utf-8")
            (logs / "gate-remediation-check.log").write_text(
                "2027-01-05T10:01:30.000 [c1]   gates: list reused from run g1 (30s old, key abc)\n",
                encoding="utf-8")
            o = cost.overlap(logs, None)
            self.assertEqual(o["fetches"], {"checkpoint": {"made": 2, "failed": 0},
                                            "lookup": {"made": 1, "failed": 1}, "reused": 1})
            self.assertEqual(o["lists"], {"from config": 1, "discovered": 1, "reused": 2})
            same = o["same_input"]
            self.assertEqual((same["with"], same["without"], same["repeats"], same["after_pass"]),
                             (4, 1, 2, 1), "lint's rerun followed a FAIL, unit's a PASS")
            self.assertAlmostEqual(same["repeat_min"], 0.6)
            self.assertAlmostEqual(same["after_pass_min"], 0.5)
            text = "\n".join(cost.render_overlap(o))
            self.assertIn("Gate overlap (Phase 5):", text)
            self.assertIn("1 lookup(s) reused a checkpoint's fetch", text)
            rows, extra = cost.measure(logs)
            self.assertIn("overlap", extra)
            self.assertIn("Gate overlap (Phase 5):", cost.render(rows, extra, None))


if __name__ == "__main__":
    unittest.main()
