"""Phase 0 of zethus/docs/check-cost.md: every log says what a run cost, and check-cost.py reads it.

What is pinned here, one class per row of the spec's Phase 0 test plan:

- every script's run log has the common start line (repo, worktree, head, branch, session) and an
  ``exit <code> in <seconds>s`` line, with millisecond stamps;
- both hooks' rows carry ``ts`` to the millisecond, ``ms`` and ``run``, and approval_guard's two
  rows share ``run``;
- a ``new-adr`` subprocess under the suite leaves the real home's logs alone (F12);
- no log line holds a path outside the repo, an email address or a config value;
- ``check-cost.py`` over a fixture in the pre-Phase-0 format gives Table A, as the spec prints it.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from tests import LOG_DIR, LOG_VARS

REPO = Path(__file__).resolve().parent.parent
KIT = REPO / "zethus"
SCRIPTS = KIT / "scripts"
HOOKS = KIT / "com.github.copilot" / "hooks"
SPEC = KIT / "docs" / "check-cost.md"

STAMP_MS = r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}"
RUN_ID_MS = r"\d{8}T\d{6}\.\d{3}-\d+"
SESSION = "sess-abc123def456-tail"
SENTINEL_NAME = "Quillon Sentinel-Person"
SENTINEL_EMAIL = "quillon.sentinel@example.com"
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def load_check_cost():
    spec = importlib.util.spec_from_file_location("check_cost_under_test", SCRIPTS / "check-cost.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def git(cwd: Path, *args: str, env: dict | None = None) -> None:
    subprocess.run(["git", "-C", str(cwd), "-c", "user.name=T", "-c", "user.email=t@t", *args],
                   check=True, capture_output=True, stdin=subprocess.DEVNULL, env=env)


class Sandbox:
    """A throwaway home and repo with a sentinel identity and email, and one log folder."""

    def __init__(self, root: Path):
        self.root = root
        self.home = root / "home"
        self.repo = root / "repo"
        self.logs = root / "logs"
        for d in (self.home, self.repo, self.logs):
            d.mkdir(parents=True)
        (self.home / ".gitconfig").write_text(f"[user]\n\temail = {SENTINEL_EMAIL}\n",
                                              encoding="utf-8")
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("ZETHUS_", "MNEMOSYNE"))}
        self.env.update(HOME=str(self.home), USERPROFILE=str(self.home), GIT_CONFIG_NOSYSTEM="1",
                        GIT_CONFIG_GLOBAL=str(self.home / ".gitconfig"), ZETHUS_IDENTITY_FORGE="off",
                        COPILOT_AGENT_SESSION_ID=SESSION)
        self.env.update({var: str(self.logs / name) for var, name in LOG_VARS.items()})
        git(self.repo, "init", "-q", "-b", "feature/x", env=self.env)
        (self.repo / "README.md").write_text("# Sandbox\n\nSee [the docs](docs).\n", encoding="utf-8")
        (self.repo / "docs").mkdir()
        (self.repo / "docs" / "keep.md").write_text("kept\n", encoding="utf-8")
        git(self.repo, "add", "-A", env=self.env)
        git(self.repo, "commit", "-q", "-m", "init", env=self.env)
        cfg = {"identity": {"name": SENTINEL_NAME},
               "gates": {"steps": [{"name": "ok", "command": [sys.executable, "-c", "pass"]}]}}
        (self.repo / ".copilot").mkdir()
        (self.repo / ".copilot" / "zethus.config.json").write_text(json.dumps(cfg), encoding="utf-8")

    def run(self, argv: list[str], stdin: str = "") -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, *argv], cwd=self.repo, env=self.env, input=stdin,
                              capture_output=True, text=True, encoding="utf-8", errors="replace")

    def script(self, name: str, *args: str) -> subprocess.CompletedProcess:
        return self.run([str(SCRIPTS / name), *args])


# Each script, with arguments that make it run to an ordinary end in the sandbox.
RUNS = [
    ("base-freshness.py", "base-freshness", ["--no-fetch", "--base", "main"]),
    ("baseline-gates.py", "baseline-gates", ["survey"]),
    ("run-local-gates.py", "run-local-gates", []),
    ("docs-pointer-check.py", "docs-pointer-check", []),
    ("gate-remediation-check.py", "gate-remediation-check", []),
    ("overseer-gate.py", "overseer-gate", ["constitution", "--constitution", "missing.md"]),
    ("new-adr.py", "new-adr", ["Use the sandbox"]),
    ("new-spec.py", "new-spec", ["minimum", "Measure the sandbox"]),
    ("docs-location.py", "docs-location", []),
    ("identity.py", "identity.py", []),
    ("set-branch-base.py", "set-branch-base", ["--branch", "a/*", "--base", "develop", "--dry-run"]),
    ("check-cost.py", "check-cost", []),
]
LOG_OF = {"base-freshness": "base-freshness.log", "baseline-gates": "baseline-gates.log",
          "run-local-gates": "run-local-gates.log", "docs-pointer-check": "docs-pointer-check.log",
          "gate-remediation-check": "gate-remediation-check.log", "overseer-gate": "overseer-gate.log",
          "new-adr": "new-adr.log", "new-spec": "new-spec.log", "docs-location": "docs-location.log",
          "identity.py": "identity.log", "set-branch-base": "set-branch-base.log",
          "check-cost": "check-cost.log"}


class ScriptLogShape(unittest.TestCase):
    """Every script's log: a common start line, an exit line with its duration, ms stamps."""

    @classmethod
    def setUpClass(cls):
        cls._td = tempfile.TemporaryDirectory()
        cls.box = Sandbox(Path(cls._td.name))
        cls.results = {label: cls.box.script(name, *args) for name, label, args in RUNS}
        # A usage error naming a path in the home folder: the message reaches the log scrubbed.
        cls.refused = cls.box.script("gate-remediation-check.py", "--log",
                                     str(cls.box.logs / "refused.log"),
                                     str(cls.box.home / "private" / "nope.md"))

    @classmethod
    def tearDownClass(cls):
        cls._td.cleanup()

    def lines(self, label: str) -> list[str]:
        return (self.box.logs / LOG_OF[label]).read_text(encoding="utf-8").splitlines()

    def test_no_script_crashed(self):
        for label, proc in self.results.items():
            with self.subTest(label):
                self.assertIn(proc.returncode, (0, 1, 2, 3), proc.stdout + proc.stderr)
                self.assertNotIn("Traceback", proc.stderr)

    def test_start_line_carries_the_identifiers(self):
        for label in self.results:
            with self.subTest(label):
                start = [ln for ln in self.lines(label) if f"] {label}: start " in ln]
                self.assertEqual(len(start), 1, self.lines(label))
                for key in ("repo", "worktree", "head", "branch", "session"):
                    self.assertRegex(start[0], rf" {key}=\S+")
                self.assertIn(" branch=feature/x", start[0])
                self.assertIn(f" session={SESSION[:12]} ", start[0] + " ")
                self.assertRegex(start[0], r" head=[0-9a-f]{12}\b")
                self.assertRegex(start[0], r" repo=[0-9a-f]{12} worktree=[0-9a-f]{12}\b")

    def test_exit_line_has_a_duration(self):
        for label, proc in self.results.items():
            with self.subTest(label):
                exits = [ln for ln in self.lines(label)
                         if re.search(rf"\] {re.escape(label)}: exit ", ln)]
                self.assertEqual(len(exits), 1, self.lines(label))
                self.assertRegex(exits[0], rf": exit {proc.returncode} in \d+\.\d{{3}}s$")

    def test_every_line_is_stamped_to_the_millisecond(self):
        for label in self.results:
            with self.subTest(label):
                for line in self.lines(label):
                    if line.startswith(" ") or line.startswith("Traceback"):
                        continue
                    self.assertRegex(line, rf"^{STAMP_MS} \[{RUN_ID_MS}\] ")

    def test_gate_signature_and_gate_exit_are_logged(self):
        for label in ("run-local-gates", "baseline-gates"):
            with self.subTest(label):
                text = "\n".join(self.lines(label))
                self.assertRegex(text, r"gates: signature [0-9a-f]{12} \(1 gate")
                self.assertRegex(text, r"gate ok: PASS in \d+\.\d{3}s exit 0")

    def test_new_adr_and_new_spec_time_their_steps(self):
        for label in ("new-adr", "new-spec"):
            with self.subTest(label):
                text = "\n".join(self.lines(label))
                self.assertRegex(text, r"step identity: \d+\.\d ms")
                self.assertRegex(text, r"step write: \d+\.\d ms")
                self.assertIn(f"{label}: wrote ", text)
                self.assertIn("identity: ", text)
        self.assertRegex("\n".join(self.lines("new-adr")), r"step capture candidate: \d+\.\d ms")

    def test_no_line_holds_a_host_path_an_email_or_a_config_value(self):
        roots = {str(self.box.root), self.box.root.as_posix(), str(self.box.root.resolve()),
                 self.box.root.resolve().as_posix(), str(Path(sys.executable).parent)}
        for path in sorted(self.box.logs.iterdir()):
            text = path.read_text(encoding="utf-8")
            with self.subTest(path.name):
                for root in roots:
                    self.assertNotIn(root, text)
                self.assertNotIn(SENTINEL_NAME, text)
                self.assertEqual(EMAIL_RE.findall(text), [])

    def test_a_usage_error_naming_a_home_path_is_scrubbed_in_the_log(self):
        self.assertEqual(self.refused.returncode, 2, self.refused.stderr)
        text = (self.box.logs / "refused.log").read_text(encoding="utf-8")
        self.assertIn("usage error: no such file: ~", text)
        self.assertIn("nope.md", text)
        self.assertNotIn(str(self.box.home), text)
        self.assertNotIn(self.box.home.as_posix(), text)

    def test_check_cost_reads_the_new_format_exactly(self):
        cc = load_check_cost()
        rows, _ = cc.measure(self.box.logs)
        by = {r.check: r for r in rows}
        for label in ("base-freshness", "baseline-gates", "run-local-gates", "docs-pointer-check",
                      "gate-remediation-check", "overseer-gate", "docs-location"):
            with self.subTest(label):
                self.assertEqual(by[label].runs, 1)
                self.assertFalse(by[label].approximate)
                self.assertIsNotNone(by[label].total_min)
        self.assertEqual((by["new-adr"].runs, by["new-spec"].runs), (1, 1))
        self.assertIsNotNone(by["new-adr"].total_min)
        self.assertEqual(by["baseline-gates"].matchable, 1)


class HookRows(unittest.TestCase):
    """Both hooks: ts to the millisecond, ms, and run; approval_guard's two rows join on run."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.box = Sandbox(Path(self._td.name))

    def rows(self, name: str) -> list[dict]:
        return [json.loads(ln) for ln in (self.box.logs / name).read_text(encoding="utf-8")
                .splitlines()]

    def test_approval_guard_rows_share_run_and_time_the_decision(self):
        event = {"hookEventName": "preToolUse", "sessionId": "s-1", "toolName": "view",
                 "toolArgs": {"path": "README.md"}, "cwd": str(self.box.repo)}
        for _ in range(2):
            proc = self.box.run([str(HOOKS / "approval_guard.py"), "pre"], json.dumps(event))
            self.assertEqual(proc.returncode, 0, proc.stderr)
        rows = self.rows("approval-guard.log")
        self.assertEqual(len(rows), 4)
        for row in rows:
            self.assertRegex(row["ts"], rf"^{STAMP_MS}$")
            self.assertRegex(row["run"], rf"^{RUN_ID_MS}$")
        self.assertEqual(rows[0]["run"], rows[1]["run"])
        self.assertNotEqual(rows[1]["run"], rows[2]["run"])
        self.assertNotIn("ms", rows[0])
        self.assertIn("decision", rows[1])
        self.assertIsInstance(rows[1]["ms"], (int, float))
        self.assertGreaterEqual(rows[1]["ms"], 0)

    def test_an_unparseable_event_is_still_one_timed_row(self):
        self.box.run([str(HOOKS / "approval_guard.py"), "pre"], "not json")
        (row,) = self.rows("approval-guard.log")
        self.assertEqual(row["event"], "unparseable")
        self.assertIn("ms", row)
        self.assertRegex(row["run"], rf"^{RUN_ID_MS}$")

    def test_stop_guard_row_has_ts_ms_and_run(self):
        event = {"hookEventName": "userPromptSubmitted", "sessionId": "s-2", "prompt": "go on"}
        for mode in ("prompt", "stop"):
            proc = self.box.run([str(HOOKS / "stop_guard.py"), mode], json.dumps(event))
            self.assertEqual(proc.returncode, 0, proc.stderr)
        rows = self.rows("stop-guard.log")
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertRegex(row["ts"], rf"^{STAMP_MS}$")
            self.assertRegex(row["run"], rf"^{RUN_ID_MS}$")
            self.assertIsInstance(row["ms"], (int, float))
        self.assertNotEqual(rows[0]["run"], rows[1]["run"])


class TestsLeaveTheRealLogsAlone(unittest.TestCase):
    """F12: the suite once appended 81 new-adr runs per run to the real identity.log."""

    def test_every_log_variable_in_the_kit_is_redirected(self):
        found = set()
        for path in KIT.rglob("*.py"):
            found |= set(re.findall(r"ZETHUS_[A-Z_]+_LOG\b", path.read_text(encoding="utf-8")))
        self.assertTrue(found)
        self.assertEqual(sorted(found - set(LOG_VARS)), [])
        for var in LOG_VARS:
            self.assertTrue(os.environ.get(var, "").startswith(LOG_DIR), var)

    def test_a_new_adr_subprocess_writes_nothing_to_the_real_home(self):
        real = Path.home() / ".copilot" / "zethus" / "logs"
        title = f"Guard test {uuid.uuid4().hex}"
        slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
        with tempfile.TemporaryDirectory() as tmp:
            git(Path(tmp), "init", "-q")
            env = {k: v for k, v in os.environ.items() if not k.startswith("MNEMOSYNE")}
            proc = subprocess.run([sys.executable, str(SCRIPTS / "new-adr.py"), title,
                                   "--deciders", "A Tester"], cwd=tmp, env=env,
                                  capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        for name in ("identity.log", "new-adr.log"):
            path = real / name
            if path.is_file():
                self.assertNotIn(slug, path.read_text(encoding="utf-8", errors="replace"), name)
        self.assertIn(slug, Path(os.environ["ZETHUS_NEW_ADR_LOG"]).read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- Table A, recomputed


def table_a() -> dict[str, list[str]]:
    """Table A's rows as the spec prints them: check -> cells."""
    text = SPEC.read_text(encoding="utf-8")
    block = text.split("**Table A, per-check cost**", 1)[1].split("\n\n", 2)[1]
    rows = {}
    for line in block.splitlines()[2:]:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        rows[cells[0]] = cells
    return rows


class OldFormatFixture:
    """Logs written the way the scripts and hooks wrote them at 641baec, before Phase 0, with
    Table A's counts. Whole-second stamps; run ids without milliseconds; hook rows without ms."""

    def __init__(self, logs: Path):
        self.logs = logs
        self.t = datetime(2026, 12, 1, 9, 0, 0)
        self.pid = 1000

    def _run_id(self) -> str:
        self.pid += 1
        return f"{self.t.strftime('%Y%m%dT%H%M%S')}-{self.pid}"

    @staticmethod
    def _s(t: datetime) -> str:
        return t.isoformat(timespec="seconds")

    def runlog(self, fh, lines: list[str], seconds: int) -> None:
        run = self._run_id()
        start = self.t
        for i, msg in enumerate(lines):
            at = start if i < len(lines) - 1 else start + timedelta(seconds=seconds)
            fh.write(f"{self._s(at)} [{run}] {msg}\n")
        self.t = start + timedelta(seconds=seconds + 60)

    @staticmethod
    def spread(total: int, n: int) -> list[int]:
        base, extra = divmod(total, n)
        return [base + (1 if i < extra else 0) for i in range(n)]

    def write(self) -> None:
        with open(self.logs / "base-freshness.log", "w", encoding="utf-8") as fh:
            for i, secs in enumerate(self.spread(1109, 210)):           # ~18.483 min
                verdict = "STALE" if i < 30 else "FRESH"
                self.runlog(fh, [
                    "base-freshness: start mode=gate remote=origin fetch=True base=- max-behind=-",
                    "  config: .github/zethus.config.json",
                    "  fetch origin: ok",
                    f"  verdict: {verdict} (3 behind origin/develop, allowed 0)",
                    f"base-freshness: exit {1 if verdict == 'STALE' else 0}"], secs)
        with open(self.logs / "baseline-gates.log", "w", encoding="utf-8") as fh:
            secs = iter(self.spread(22092, 72))                         # ~368.200 min
            for i in range(45):                    # matchable surveys: 35 keys, 10 repeats
                head = f"{(i % 35):012x}"
                red = i < 25
                self.runlog(fh, [
                    "baseline-gates: start mode=survey repo=(cwd) config=(resolved) record=(git dir)",
                    "  config: .github/zethus.config.json",
                    f"  tree: clean (0 untracked) at {head} on feature/x",
                    "  gates from: .github/zethus.config.json: test",
                    "  gate test: run `python -m unittest` (gates.steps)",
                    f"  gate test: {'FAIL' if red else 'PASS'} in 300.0s",
                    f"  verdict: {'RED: 1 failed, 0 not checked' if red else 'GREEN, 1 gate(s); Phase -1 is a no-op'}",
                    f"baseline-gates: exit {1 if red else 0}"], next(secs))
            for i in range(27):                    # scope runs and refusals: not matchable
                lines = (["baseline-gates: start mode=scope repo=(cwd) config=(resolved) record=(git dir)",
                          "  scope: since 000000000001 (survey run x), 0 finding(s)",
                          "  verdict: IN SCOPE (0 problem(s))", "baseline-gates: exit 0"] if i % 3 else
                         ["baseline-gates: start mode=survey repo=(cwd) config=(resolved) record=(git dir)",
                          "  refused: 1 tracked change(s): a.py", "  usage error: not an untouched base",
                          "baseline-gates: exit 2"])
                self.runlog(fh, lines, next(secs))
        with open(self.logs / "docs-location.log", "w", encoding="utf-8") as fh:
            self.runlog(fh, ["docs-location: start (report only), repo sandbox",
                             "docs root: committed (repo root)",
                             "docs-location: done, nothing written"], 2)  # ~0.033 min
        with open(self.logs / "identity.log", "w", encoding="utf-8") as fh:
            for i in range(25):
                self.runlog(fh, [f"new-spec: docs/specs/s{i}.md (full)",
                                 "identity: start repo=. forge=on config_candidates=[]",
                                 "1 config: no config holds identity.name or identity.handle",
                                 "2 git user.name: present",
                                 "identity: resolved from git config user.name (step 2)",
                                 f"new-spec: wrote docs/specs/s{i}.md"], 0)
            for i in range(2888):
                lines = [f"new-adr: 2026-12-01-decision-{i % 19}"]
                lines += (["who decided: given explicitly; resolution not needed"] if i % 2 else
                          ["identity: start repo=. forge=on config_candidates=[]",
                           "identity: resolved from git config user.name (step 2)"])
                lines.append(f"new-adr: wrote docs/adr/2026-12-01-decision-{i % 19}.md")
                self.runlog(fh, lines, 0)
        with open(self.logs / "stop-guard.log", "w", encoding="utf-8") as fh:
            for i in range(511):
                verdict = "refuse" if i < 3 else "remind" if i < 5 else "allow"
                fh.write(json.dumps({"ts": self._s(self.t), "mode": "stop", "session": "s",
                                     "verdict": verdict, "rule": "x", "stopped_at": "",
                                     "next": "", "why": ""}) + "\n")
        with open(self.logs / "approval-guard.log", "w", encoding="utf-8") as fh:
            for i in range(26541):
                decision = "deny" if i < 40 else "ask" if i < 73 else "default"
                fh.write(json.dumps({"ts": self._s(self.t), "mode": "pre", "hook": "preToolUse",
                                     "keys": ["toolName"], "session": "s", "tool": "view"}) + "\n")
                fh.write(json.dumps({"ts": self._s(self.t), "mode": "pre",
                                     "decision": decision}) + "\n")


class ExactZeroIsExact(unittest.TestCase):
    """A run timed at 0.000s (a fast machine) is an exact zero, not a whole-second guess."""

    def test_a_zero_duration_run_is_not_approximate(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "overseer-gate.log"
            run = "[20261230T120000.000-1]"
            log.write_text(f"2026-12-30T12:00:00.000 {run} overseer-gate: start mode=x head=-\n"
                           f"2026-12-30T12:00:00.000 {run} overseer-gate: exit 0 in 0.000s\n",
                           encoding="utf-8")
            cc = load_check_cost()
            row = next(r for r in cc.measure(Path(tmp))[0] if r.check == "overseer-gate")
            self.assertEqual((row.runs, row.total_min, row.approximate), (1, 0.0, False))
            self.assertEqual(cc.cells(row)[2], "0.000")


class CheckCostReproducesTableA(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls._td = tempfile.TemporaryDirectory()
        cls.logs = Path(cls._td.name)
        OldFormatFixture(cls.logs).write()
        cls.cc = load_check_cost()
        cls.rows, cls.extra = cls.cc.measure(cls.logs)
        cls.text = cls.cc.render(cls.rows, cls.extra, None)

    @classmethod
    def tearDownClass(cls):
        cls._td.cleanup()

    def test_every_row_matches_the_spec(self):
        want = table_a()
        got = {r.check: self.cc.cells(r) for r in self.rows}
        for check in ("base-freshness", "baseline-gates", "docs-location", "new-spec", "new-adr",
                      "stop_guard", "approval_guard"):
            with self.subTest(check):
                w, g = want[check], got[check]
                # Spec: Check | Runs | Total min | Catches | Repeats | Min per catch
                # Ours: Check | Runs | Total min | Catches | Repeats | Cached | Min per catch | Raw
                self.assertEqual([g[1], g[2], g[3], g[4], g[6]], [w[1], w[2], w[3], w[4], w[5]])

    def test_the_unlogged_scripts_are_not_observable(self):
        unlogged = table_a()[next(k for k in table_a() if k.startswith("run-local-gates"))]
        self.assertEqual(unlogged[1], "not observable in logs")
        for check in ("run-local-gates", "docs-pointer-check", "gate-remediation-check",
                      "overseer-gate"):
            with self.subTest(check):
                row = next(r for r in self.rows if r.check == check)
                self.assertEqual(self.cc.cells(row)[1], "not observable in logs")

    def test_the_footnote_and_both_counts(self):
        self.assertIn("*10 repeats among the 45 baseline-gates runs whose commit and gate commands "
                      "both matched; the other 27 runs lacked the identifiers to match.", self.text)
        approval = next(r for r in self.rows if r.check == "approval_guard")
        self.assertEqual((approval.runs, approval.raw_lines), (26541, 53082))
        adr = next(r for r in self.rows if r.check == "new-adr")
        self.assertEqual((adr.runs, adr.raw_lines), (2888, 5776))
        split = self.extra["new-adr"]
        self.assertEqual((split["given"], split["resolved"]), (1444, 1444))
        # Before Phase 4 no run had --body-file, and nothing was refused for its body.
        self.assertEqual((split["body"], split["template"], split["refused"]), (0, 2888, 0))

    def test_since_drops_older_lines(self):
        rows, _ = self.cc.measure(self.logs, since="2099-01-01")
        self.assertTrue(all(r.runs == 0 for r in rows))

    def test_cli_prints_the_table(self):
        proc = subprocess.run([sys.executable, str(SCRIPTS / "check-cost.py"), "--logs",
                               str(self.logs)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("| baseline-gates | 72 | ~368.200 | 25 | 10 confirmed* | 0 | ~14.728 |",
                      proc.stdout)


class Overhead(unittest.TestCase):
    def test_overhead_runs_and_reports_each_case(self):
        out = load_check_cost().overhead(1)
        for label in ("approval_guard pre (hook)", "stop_guard prompt (hook)",
                      "gate-remediation-check (script)", "RunLog in-process"):
            self.assertIn(f"| {label}", out)


if __name__ == "__main__":
    unittest.main()
