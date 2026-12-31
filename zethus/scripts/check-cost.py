#!/usr/bin/env python3
"""What each check cost: read every Zethus log and print Table A. Report-only; it changes nothing.

    python <kit root>/scripts/check-cost.py                  # every log line
    python <kit root>/scripts/check-cost.py --since 2027-01-15
    python <kit root>/scripts/check-cost.py --overhead       # what logging itself costs

This is ``docs/check-cost.md``'s *How to re-measure*, step 1, in one command. One row per check
and guard: runs, total minutes, catches, repeats on the same commit, cached hits, minutes per
catch, and the raw line count beside the run count, so the result compares with a measurement
that counted either way.

**What a run is, and a catch.** The counting rules are the first measurement's, so the before
numbers can be recomputed from the logs rather than quoted:

- a script run is a run id with a ``<script>: start`` line; a ``new-adr`` or ``new-spec`` run is a
  ``wrote`` line (the only line both log formats share), and its catch is that write;
- an ``approval_guard`` run is a row with a ``decision`` key (it writes two rows per run, F8); a
  catch is ``deny`` or ``ask``;
- a ``stop_guard`` run is a row; a catch is a ``refuse`` or ``remind`` verdict;
- ``base-freshness``'s catch is a ``STALE`` verdict, ``baseline-gates``'s a ``RED`` one; for
  ``run-local-gates``, ``docs-pointer-check``, ``gate-remediation-check`` and ``overseer-gate`` it
  is exit 1, a finding. ``docs-location`` has none.

**Durations.** A line written after Phase 0 has milliseconds, and a run ends ``exit <code> in
<seconds>s``; a hook row has ``ms``. Those are exact. An older run has whole-second stamps: its
duration is its first to last line, shown with ``~``. A run with no start line, or a hook row with
no ``ms``, has no duration: ``unavailable``, never zero.

**Repeats.** ``baseline-gates`` survey runs are grouped by commit and gate signature (older lines:
the commit from ``tree: clean … at`` and the gate commands); runs without both are not matchable,
and the footnote counts them. A later cache (Phase 3) logs ``cache: hit`` lines, counted as cached
hits. Other scripts' runs are grouped by mode and commit where the start line has a commit.

**ADR runs** are split into ``--deciders`` given explicitly, the test suite's fingerprint (F13),
and resolved.

**Where it reads.** ``--logs`` (default ``~/.copilot/zethus/logs``): each script's own log, and
``identity.log`` for ``new-adr`` and ``new-spec`` lines written before they had their own. It
prints counts only; no line's text leaves the logs.

**``--overhead``** runs the Phase 0 benchmark: each hook and one script, ``--runs`` times
(default 50) with logging on and as many off, interleaved, in a throwaway home and repo; it prints
the median wall time per run and the median added by logging, against the 2 ms budget. Timing is
noisy, so this is a report, never a gate.

**Its own run log** is ``~/.copilot/zethus/logs/check-cost.log`` unless ``--log`` or
``$ZETHUS_CHECK_COST_LOG`` names another (``off`` turns it off): the common start line with the
mode and window, the run count per check, and ``exit <code> in <seconds>s``. It is not one of the
logs it reads.

Stdlib only. Exit codes: 0 report printed · 2 usage error.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import statistics
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import (RunLog, UsageError, check_date, logged, run_identifiers,  # noqa: E402
                     run_log_path, scrubbed, user_home)

LOG_ENV = "ZETHUS_CHECK_COST_LOG"
LOG_NAME = "check-cost.log"
KIT = Path(__file__).resolve().parent.parent
HOOKS = KIT / "com.github.copilot" / "hooks"
BUDGET_MS = 2.0

LINE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?) \[([^\]]+)\] (.*)$")
START_RE = re.compile(r"^([\w.-]+): start\b(.*)$")
EXIT_RE = re.compile(r"^([\w.-]+): exit (\S+)(?: in ([\d.]+)s)?$")
KV_RE = re.compile(r"\b([\w-]+)=(\S+)")
TREE_RE = re.compile(r"^\s+tree: clean .* at (\S+) on ")
GATE_CMD_RE = re.compile(r"^\s+gate (.+?): run `(.*)` \(")
SIGNATURE_RE = re.compile(r"^\s+gates: signature (\w+)")

# (check, log file, catch rule). Order is Table A's.
SCRIPTS = [
    ("base-freshness", "base-freshness.log", lambda msgs, code: any(
        m.lstrip().startswith("verdict: STALE") for m in msgs)),
    ("baseline-gates", "baseline-gates.log", lambda msgs, code: any(
        m.lstrip().startswith("verdict: RED") for m in msgs)),
    ("docs-location", "docs-location.log", lambda msgs, code: False),
]
WRITERS = [("new-spec", "new-spec.log"), ("new-adr", "new-adr.log")]
LATER = [("run-local-gates", "run-local-gates.log"),
         ("docs-pointer-check", "docs-pointer-check.log"),
         ("gate-remediation-check", "gate-remediation-check.log"),
         ("overseer-gate", "overseer-gate.log")]


@dataclass
class Run:
    first: str = ""
    last: str = ""
    msgs: list[str] = field(default_factory=list)


@dataclass
class Row:
    check: str
    observable: bool = True
    runs: int = 0
    raw_lines: int = 0
    exact_ms: float = 0.0          # summed from exit lines or ms fields
    approx_s: float = 0.0          # summed from whole-second first-to-last spans
    approx_runs: int = 0           # runs timed that way (an exact 0.000s run is still exact)
    timed: int = 0                 # runs with any duration
    catches: int = 0
    catch_label: str = ""
    repeats: int | None = None
    matchable: int = 0
    cached: int | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def total_min(self) -> float | None:
        return None if not self.timed else (self.exact_ms / 1000 + self.approx_s) / 60

    @property
    def approximate(self) -> bool:
        return self.approx_runs > 0


def _stamp(text: str) -> _dt.datetime:
    return _dt.datetime.fromisoformat(text)


def read_runs(path: Path, since: str | None) -> tuple[dict[str, Run], int]:
    """The run-log lines of ``path``, grouped by run id; and the count of lines read."""
    runs: dict[str, Run] = {}
    if not path.is_file():
        return runs, 0
    count = 0
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            m = LINE_RE.match(line.rstrip("\n"))
            if not m:
                continue                       # a traceback's continuation lines
            ts, run_id, msg = m.groups()
            if since and ts[:10] < since:
                continue
            count += 1
            run = runs.setdefault(run_id, Run(first=ts))
            run.last = ts
            run.msgs.append(msg)
    return runs, count


def read_rows(path: Path, since: str | None) -> list[dict]:
    rows = []
    if not path.is_file():
        return rows
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and not (since and str(row.get("ts", ""))[:10] < since):
                rows.append(row)
    return rows


def _duration(row: Row, run: Run, exit_secs: str | None, started: bool) -> None:
    if exit_secs is not None:
        row.exact_ms += float(exit_secs) * 1000
        row.timed += 1
    elif started:
        span = (_stamp(run.last) - _stamp(run.first)).total_seconds()
        row.approx_s += span
        row.approx_runs += 1
        row.timed += 1


def script_row(name: str, path: Path, since: str | None, catch) -> Row:
    row = Row(name, observable=path.is_file())
    runs, row.raw_lines = read_runs(path, since)
    keys: dict[tuple, int] = {}
    cached = 0
    for run in runs.values():
        start = next((START_RE.match(m) for m in run.msgs if START_RE.match(m)
                      and START_RE.match(m).group(1) == name), None)
        if start is None:
            continue
        row.runs += 1
        fields = dict(KV_RE.findall(start.group(2)))
        exit_m = next((EXIT_RE.match(m) for m in run.msgs if EXIT_RE.match(m)), None)
        code = exit_m.group(2) if exit_m else None
        _duration(row, run, exit_m.group(3) if exit_m else None, True)
        if catch(run.msgs, code):
            row.catches += 1
        cached += sum(1 for m in run.msgs if m.lstrip().startswith("cache: hit"))
        key = repeat_key(name, fields, run.msgs)
        if key is not None:
            row.matchable += 1
            keys[key] = keys.get(key, 0) + 1
    if row.matchable:
        row.repeats = sum(n - 1 for n in keys.values())
    if name == "baseline-gates":
        row.cached = cached
    return row


def repeat_key(name: str, fields: dict, msgs: list[str]) -> tuple | None:
    """What makes two runs the same run on the same commit, or ``None`` when it can't be told."""
    if name == "baseline-gates":
        if fields.get("mode", "survey") != "survey" and "mode" in fields:
            return None
        head = next((TREE_RE.match(m).group(1) for m in msgs if TREE_RE.match(m)), None)
        if head is None and fields.get("head", "-") != "-":
            head = fields["head"]
        sig = next((SIGNATURE_RE.match(m).group(1) for m in msgs if SIGNATURE_RE.match(m)), None)
        gates = sorted(GATE_CMD_RE.match(m).groups() for m in msgs if GATE_CMD_RE.match(m))
        if not head or head == "?" or not (sig or gates):
            return None
        return (head[:12], sig or tuple(gates))
    head = fields.get("head", "-")
    if head == "-":
        return None
    sig = next((SIGNATURE_RE.match(m).group(1) for m in msgs if SIGNATURE_RE.match(m)), "")
    return (fields.get("mode", ""), head, sig)


def writer_row(name: str, logs: Path, since: str | None) -> tuple[Row, dict[str, int]]:
    """``new-adr`` / ``new-spec``: its own log (Phase 0 on) and ``identity.log`` (before)."""
    row = Row(name, catch_label="writes")
    split = {"given": 0, "resolved": 0}
    own, ident = logs / f"{name}.log", logs / "identity.log"
    row.observable = own.is_file() or ident.is_file()
    for path in (own, ident):
        runs, _ = read_runs(path, since)
        for run in runs.values():
            mine = [m for m in run.msgs if m.startswith(f"{name}:")]
            row.raw_lines += sum(1 for m in mine
                                 if not START_RE.match(m) and not EXIT_RE.match(m))
            wrote = sum(1 for m in mine if m.startswith(f"{name}: wrote "))
            if not wrote:
                continue
            row.runs += wrote
            row.catches += wrote
            exit_m = next((EXIT_RE.match(m) for m in mine if EXIT_RE.match(m)), None)
            if exit_m and exit_m.group(3) is not None:
                _duration(row, run, exit_m.group(3), True)
            given = any(m.endswith(": given explicitly; resolution not needed") for m in run.msgs) \
                or any(START_RE.match(m) and "deciders=given" in m for m in mine)
            split["given" if given else "resolved"] += wrote
    return row, split


def hook_rows(logs: Path, since: str | None) -> list[Row]:
    stop = Row("stop_guard", catch_label="guard actions")
    path = logs / "stop-guard.log"
    stop.observable = path.is_file()
    rows = read_rows(path, since)
    stop.raw_lines = len(rows)
    for r in rows:
        stop.runs += 1
        stop.catches += r.get("verdict") in ("refuse", "remind")
        if isinstance(r.get("ms"), (int, float)):
            stop.exact_ms += r["ms"]
            stop.timed += 1
    approval = Row("approval_guard", catch_label="guard actions")
    path = logs / "approval-guard.log"
    approval.observable = path.is_file()
    rows = read_rows(path, since)
    approval.raw_lines = len(rows)
    for r in rows:
        if "decision" not in r:
            continue
        approval.runs += 1
        approval.catches += r.get("decision") in ("deny", "ask")
        if isinstance(r.get("ms"), (int, float)):
            approval.exact_ms += r["ms"]
            approval.timed += 1
    return [stop, approval]


def measure(logs: Path, since: str | None = None) -> tuple[list[Row], dict]:
    rows = [script_row(name, logs / log, since, catch) for name, log, catch in SCRIPTS]
    extra: dict = {}
    for name, _log in WRITERS:
        row, split = writer_row(name, logs, since)
        rows.append(row)
        extra[name] = split
    rows += hook_rows(logs, since)
    for name, log in LATER:
        rows.append(script_row(name, logs / log, since,
                               lambda msgs, code: code == "1"))
    return rows, extra


def _num(n: int) -> str:
    return f"{n:,}"


def _min(value: float | None, approx: bool) -> str:
    return "unavailable" if value is None else f"{'~' if approx else ''}{value:.3f}"


def cells(row: Row) -> list[str]:
    if not row.observable:
        return [row.check, "not observable in logs", "", "", "", "", "", ""]
    total = row.total_min
    catches = f"{_num(row.catches)} {row.catch_label}".strip()
    if row.repeats is None:
        repeats = "unavailable"
    elif row.check == "baseline-gates":
        repeats = f"{row.repeats} confirmed*"
    else:
        repeats = str(row.repeats)
    per = ("-" if total is None or not row.catches or row.catch_label == "writes"
           else _min(total / row.catches, row.approximate))
    return [row.check, _num(row.runs), _min(total, row.approximate), catches, repeats,
            "-" if row.cached is None else str(row.cached), per, _num(row.raw_lines)]


def render(rows: list[Row], extra: dict, since: str | None) -> str:
    out = [f"check-cost: Table A, from the logs{' since ' + since if since else ''}", "",
           "| Check | Runs | Total min | Real catches / changes | Repeats on same commit "
           "| Cached hits | Min per catch | Raw lines |",
           "|---|---|---|---|---|---|---|---|"]
    out += ["| " + " | ".join(cells(r)) + " |" for r in rows]
    bg = next(r for r in rows if r.check == "baseline-gates")
    if bg.repeats is not None:
        out += ["", f"*{bg.repeats} repeats among the {bg.matchable} baseline-gates runs whose "
                    f"commit and gate commands both matched; the other {bg.runs - bg.matchable} "
                    "runs lacked the identifiers to match."]
    adr = extra.get("new-adr", {})
    out += ["", f"new-adr writes: {_num(adr.get('given', 0))} with --deciders given explicitly "
                f"(the test suite's fingerprint), {_num(adr.get('resolved', 0))} resolved.",
            "~ marks whole-second stamps (lines from before Phase 0); unavailable means the log "
            "holds no duration for it, never zero."]
    return "\n".join(out)


# --------------------------------------------------------------------------- overhead


def _timed_run(argv: list[str], stdin: str, env: dict, cwd: Path) -> float:
    t0 = time.perf_counter()
    subprocess.run(argv, input=stdin, capture_output=True, text=True, env=env, cwd=cwd,
                   encoding="utf-8", errors="replace")
    return (time.perf_counter() - t0) * 1000


def overhead(runs: int) -> str:
    """The Phase 0 benchmark: median wall ms per run, logging on against off, interleaved."""
    with tempfile.TemporaryDirectory(prefix="check-cost-bench-") as tmp:
        root = Path(tmp)
        home, repo, logs = root / "home", root / "repo", root / "logs"
        for d in (home, repo / "docs" / "specs", logs):
            d.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(repo)], capture_output=True)
        base = {k: v for k, v in os.environ.items() if not k.startswith("ZETHUS_")}
        base.update(HOME=str(home), USERPROFILE=str(home), ZETHUS_IDENTITY_FORGE="off")
        event = json.dumps({"hookEventName": "preToolUse", "sessionId": "bench-session",
                            "toolName": "view", "toolArgs": {"path": "README.md"}, "cwd": str(repo)})
        prompt = json.dumps({"hookEventName": "userPromptSubmitted", "sessionId": "bench-session",
                             "prompt": "carry on", "cwd": str(repo)})
        cases = [
            ("approval_guard pre (hook)", [sys.executable, str(HOOKS / "approval_guard.py"), "pre"],
             event, "ZETHUS_APPROVAL_GUARD_LOG", "approval-guard.log"),
            ("stop_guard prompt (hook)", [sys.executable, str(HOOKS / "stop_guard.py"), "prompt"],
             prompt, "ZETHUS_STOP_GUARD_LOG", "stop-guard.log"),
            ("gate-remediation-check (script)",
             [sys.executable, str(Path(__file__).resolve().parent / "gate-remediation-check.py"),
              "--repo", str(repo)], "", "ZETHUS_GATE_REMEDIATION_LOG", "gate-remediation-check.log"),
        ]
        lines = [f"check-cost --overhead: {runs} runs each, logging on and off, interleaved "
                 f"(Python {sys.version.split()[0]}, {sys.platform}); budget {BUDGET_MS:g} ms "
                 "added per run", "",
                 "| Run | Median ms, log off | Median ms, log on | Added (median of pairs) | "
                 "Within budget |", "|---|---|---|---|---|"]
        for label, argv, stdin, var, name in cases:
            on_env = dict(base, **{var: str(logs / name)})
            off_env = dict(base, **{var: "off"})
            _timed_run(argv, stdin, off_env, repo)          # warm the file cache
            on, off = [], []
            for _ in range(runs):
                off.append(_timed_run(argv, stdin, off_env, repo))
                on.append(_timed_run(argv, stdin, on_env, repo))
            added = statistics.median(a - b for a, b in zip(on, off))
            q = statistics.quantiles(off, n=4) if len(off) > 1 else [0, 0, 0]
            noise = q[2] - q[0]
            judged = ("yes" if added <= BUDGET_MS else "no") if noise <= BUDGET_MS else \
                f"can't tell: a process start varies by {noise:.0f} ms (IQR)"
            lines.append(f"| {label} | {statistics.median(off):.1f} | {statistics.median(on):.1f} "
                         f"| {added:+.2f} | {judged} |")
        # The log's own cost, without a process start's noise: open, start, ten lines, exit. The
        # identifiers are read from the checkout it runs in, as a script's are, when there is one.
        where = Path.cwd() if run_identifiers(Path.cwd())["repo"] != "-" else repo
        on, off = [], []
        for _ in range(runs):
            for target, sink in ((logs / "inproc.log", on), (None, off)):
                t0 = time.perf_counter()
                log = RunLog(target)
                log.start("bench", where, mode="bench")
                for i in range(10):
                    log(f"  step {i}")
                log.exit("bench", 0)
                log.close()
                sink.append((time.perf_counter() - t0) * 1000)
        added = statistics.median(on) - statistics.median(off)
        lines.append(f"| RunLog in-process (start, 10 lines, exit; "
                     f"{'this checkout' if where != repo else 'a throwaway repo'}) | "
                     f"{statistics.median(off):.3f} "
                     f"| {statistics.median(on):.3f} | {added:+.3f} | "
                     f"{'yes' if added <= BUDGET_MS else 'no'} |")
        lines += _hook_rows_in_process(runs, logs, event)
    lines += ["", "A process start is most of a hook's cost, and logging adds little to it. Timing "
                  "is noisy: compare medians, and re-run before reading a small difference."]
    return "\n".join(lines)


def _load_hook(name: str):
    import importlib.util
    spec = importlib.util.spec_from_file_location(f"check_cost_{name}", HOOKS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _hook_rows_in_process(runs: int, logs: Path, event: str) -> list[str]:
    """Each hook's own log writes, in this process, without a process start's noise."""
    approval, stop = _load_hook("approval_guard"), _load_hook("stop_guard")
    parsed = json.loads(event)

    def approval_rows() -> None:
        approval.begin_run()
        approval.write_log(approval.event_row("pre", parsed))
        approval.write_log({"mode": "pre", "decision": "default"}, timed=True)

    def stop_row() -> None:
        stop.write_log("prompt", parsed, "", "", "none", stop.run_start())

    out = []
    for label, var, name, fn in (
            ("approval_guard rows in-process (event + decision)", "ZETHUS_APPROVAL_GUARD_LOG",
             "approval-guard.log", approval_rows),
            ("stop_guard row in-process", "ZETHUS_STOP_GUARD_LOG", "stop-guard.log", stop_row)):
        saved = os.environ.get(var)
        on, off = [], []
        try:
            for _ in range(runs):
                for value, sink in ((str(logs / name), on), ("off", off)):
                    os.environ[var] = value
                    t0 = time.perf_counter()
                    fn()
                    sink.append((time.perf_counter() - t0) * 1000)
        finally:
            if saved is None:
                os.environ.pop(var, None)
            else:
                os.environ[var] = saved
        added = statistics.median(on) - statistics.median(off)
        out.append(f"| {label} | {statistics.median(off):.3f} | {statistics.median(on):.3f} | "
                   f"{added:+.3f} | {'yes' if added <= BUDGET_MS else 'no'} |")
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="check-cost", description=__doc__.split("\n\n")[0])
    p.add_argument("--logs", help="the log folder (default: ~/.copilot/zethus/logs)")
    p.add_argument("--since", help="only lines on or after this date, YYYY-MM-DD")
    p.add_argument("--json", action="store_true", help="print the rows as JSON")
    p.add_argument("--overhead", action="store_true", help="run the logging-overhead benchmark")
    p.add_argument("--runs", type=int, default=50, help="with --overhead: runs per arm (default 50)")
    p.add_argument("--log", help=f"run log path, or 'off' (default: ${LOG_ENV}, else "
                                 f"~/.copilot/zethus/logs/{LOG_NAME})")
    args = p.parse_args(argv)
    log = RunLog(run_log_path(args.log, LOG_ENV, LOG_NAME))
    return logged("check-cost", log, None, lambda: _main(args, log),
                  mode="overhead" if args.overhead else "table", since=args.since or "-",
                  logs="given" if args.logs else "(home)")


def _main(args, log: RunLog) -> int:
    try:
        if args.overhead:
            if args.runs < 1:
                raise UsageError("--runs must be at least 1")
            text = overhead(args.runs)
            log(f"  overhead: {args.runs} run(s) per arm, "
                f"{sum(1 for ln in text.splitlines() if ln.endswith('| no |'))} over budget")
            print(text)
            return 0
        since = check_date(args.since) if args.since else None
        logs = Path(args.logs).expanduser() if args.logs else user_home() / "logs"
        if not logs.is_dir():
            raise UsageError(f"no log folder at {args.logs or '~/.copilot/zethus/logs'}")
        rows, extra = measure(logs, since)
        log("  rows: " + ", ".join(f"{r.check}={r.runs if r.observable else 'none'}" for r in rows))
        if args.json:
            print(json.dumps({"rows": [dict(vars(r), total_min=r.total_min) for r in rows],
                              "split": extra}, indent=2))
        else:
            print(render(rows, extra, since))
        return 0
    except UsageError as exc:
        log(f"  usage error: {scrubbed(str(exc))}")
        print(f"check-cost: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
