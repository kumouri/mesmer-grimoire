#!/usr/bin/env python3
"""Phase -1: survey the untouched base's gates, and check that Phase -1's fix stays a fix.

The rule this serves: the person's change starts from green. Before any planned change, every
local gate runs on the untouched base, and whatever already fails is fixed in Phase -1, in its own
branch and PR (or its own commit series), before Phase 0. See ``docs/phase-minus-one.md``.

    python <kit root>/scripts/baseline-gates.py survey      # Stage 0, before any edit
    python <kit root>/scripts/baseline-gates.py survey --fresh          # run it even if cached
    python <kit root>/scripts/baseline-gates.py survey --cache-clear    # delete the clone's cache
    python <kit root>/scripts/baseline-gates.py scope       # Phase -1, before its push

``survey`` runs every gate ``run-local-gates --list`` shows, with the same discovery and the same
runner, on a working tree with no tracked changes (it refuses one that has them: that is not an
untouched base). The verdict for each gate is its exit code. For a failed gate it then reads the
output for findings, each a gate, a tracked file and a rule: checkstyle, ruff and flake8, ESLint
(unix, compact and stylish), javac and ``git diff --check`` shapes. A failure it can't place is
recorded once with file ``—`` and its exit code, so nothing is dropped.

- All green: one line, Phase -1 has nothing to do. Exit 0.
- Anything red: a table to paste into the spec's ``## Pre-existing gate failures`` section, each
  row marked ``fix`` (change it to ``ask`` only for a failure that can't be fixed safely), then the
  failed gates' output tails. Exit 1.
- Nothing red but a gate skipped or manual: not a full survey. Exit 3.

The survey's record goes to ``zethus/baseline-gates.json`` under the worktree's git directory
(``git rev-parse --git-path``), so it is never committed and each worktree keeps its own;
``--record`` names another path.

**The survey cache** (``docs/check-cost.md`` §1, Ceryce's rulings of 2026-12-30). A survey whose
every key part matches a stored result is not run again: the ``HEAD`` commit, the untracked files'
names and sizes, the gate list and timeout (``gate_signature``), the config file's bytes, each
gate's executable (path, size and mtime) and the Python version, and the hashes of this script and
``run-local-gates.py``. The key is ``_gate_inputs.survey_key``, the same parts as the input
fingerprint. Results live in ``zethus/baseline-cache/<key>.json`` under the clone's **common** git
directory, so every worktree of the clone shares them, and are reused for 24 hours
(``baselineGates.cacheHours``); older ones are deleted by the next survey. Green and red results
are stored, an incomplete one (exit 3) never is. A hit prints ``CACHED, not re-run`` with the run
it came from and its age, gives the spec's ``None —`` sentence its cached form (``… (cached result
of run <id>).``), exits with the stored code, and writes the stored record here marked
``"cached": true`` with ``sourceRun``. A gate whose ``gates.steps`` entry has ``"cache": false``
runs fresh on a hit, and only it does. ``--fresh`` skips the lookup and replaces the entry;
``$ZETHUS_BASELINE_CACHE=off`` or ``baselineGates.cache: false`` turns the cache off;
``--cache-clear`` deletes every entry for the clone and runs no gate. ``run-local-gates`` never
reads the cache: the gates before a push always run (``run-once-per-phase.md``, addendum).

``scope`` reads that record and the change since the surveyed commit (committed, staged, unstaged
and untracked). When the branch has merged its base in since then (how Zethus brings a stale
branch up to date), only the branch's own changes count: its first-parent commits and each merge's
own resolutions, never the files the base brought in. It fails (exit 1) when Phase -1 touched a file no finding names, other than the
spec directory and files named with ``--also`` (with ``docs.localDir`` set the spec is local, so
the tracked spec directory is not exempt: ``docs/local-docs.md``), or when a file whose findings are all layout rules
(line endings, trailing whitespace, tabs, a final newline, indentation) changed in more than
whitespace. It lists each finding as changed or untouched, and adds that to the record. The gate
run at Stage 6 is what proves them fixed.

**The run log.** Logging is this script's first deliverable: each run writes the config it
started with, the tree state and commit, each gate's command, result, time and exit, every
finding, the record written, the scope decision for each file and finding, the verdict and exit
code, and the full traceback of anything unexpected, one flushed line at a time with the run's
id. The gate list comes from ``run-local-gates``' own resolver, so a discovered list is reused while
nothing it reads has changed, and every gate's result line, like the record, carries its input
fingerprint (``input=``): the tree, untracked files, config, command and toolchain, the same parts
the survey cache's key uses (``docs/check-cost.md`` §5.2, §5.3; ``_gate_inputs.py``). The cache
logs ``cache: key <key>``, then ``cache: hit from run <id>``, ``cache: miss (<the parts that
differed from the newest entry for this commit, or why>)``, ``cache: bypassed (--fresh)`` or
``cache: off (<why>)``, and ``cache: stored``. A hit logs each gate as ``cached <status>``, never as
a run, and its verdict as ``verdict: CACHED from run <id>: …``, so ``check-cost.py`` counts it as a
cached hit, not as a run of the gates or a catch.
The log is ``~/.copilot/zethus/logs/baseline-gates.log`` unless ``--log`` or
``$ZETHUS_BASELINE_LOG`` names another; ``off`` turns it off. It holds gate names, paths in the
repo and commit ids, nothing personal.

Exit codes: 0 green (survey) or in scope (scope), or the cache cleared · 1 pre-existing failures
(survey) or out of scope (scope) · 2 usage error (not a git repo, tracked changes, no gates, no
record, a cache setting that isn't valid) · 3 nothing failed but the survey is incomplete. A cached
survey exits as the survey it came from did.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import importlib.util
import json
import os
import re
import sys
import time
import traceback
from dataclasses import asdict, dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import (RunLog, UsageError, cfg, docs_root, find_repo_root, git, git_dirs,  # noqa: E402
                     load_config, read_json, rel, run_log_path, shown_argv, write_json_atomic)
from _gate_inputs import file_hash, survey_key, toolchain_part  # noqa: E402

LOG_ENV = "ZETHUS_BASELINE_LOG"
LOG_NAME = "baseline-gates.log"
RECORD_NAME = "zethus/baseline-gates.json"
CACHE_DIR = "zethus/baseline-cache"       # under the clone's common git dir: shared, never committed
CACHE_ENV = "ZETHUS_BASELINE_CACHE"       # "off": no lookup and no store
CACHE_HOURS = 24                          # baselineGates.cacheHours's default
CACHE_VERSION = 1
NO_FILE = "—"
MAX_RULE = 80

# A path with an extension, optionally absolute (a leading slash or a Windows drive letter), then an
# optional line: ``a/b.java:12``, ``/abs/b.java:[12,5]``, ``b.py(12)``.
LOC_RE = re.compile(r"(?P<path>(?:[A-Za-z]:)?[\\/]?(?:[\w.@~+-]+[\\/])*[\w@~+-][\w.@~+-]*\.[A-Za-z0-9]+)"
                    r"(?:(?::\[?|\()(?P<line>\d+))?")
STYLISH_RE = re.compile(r"^\s+(?P<line>\d+):\d+\s+(?:error|warning)\s+(?P<msg>.*?)\s{2,}(?P<rule>\S+)\s*$")
RULE_PATTERNS = (
    re.compile(r"\[(?P<rule>[A-Za-z][\w.-]*)\]\s*$"),                 # checkstyle: ... [RegexpMultiline]
    re.compile(r"\((?:[\w-]+)\)\s+(?P<rule>[A-Z]\w+):"),              # maven checkstyle: (regexp) RegexpMultiline:
    re.compile(r"\((?P<rule>[a-z@][\w/@.-]*)\)\s*$"),                 # eslint compact: ... (no-unused-vars)
    re.compile(r"^[\s:,\]\d]*(?P<rule>[A-Z]{1,4}\d{2,5})\b"),          # ruff / flake8: E501
    re.compile(r"\b(?P<rule>[A-Z][a-z]+(?:[A-Z][a-z0-9]*)+):"),        # CamelCaseRule:
)
NOISE_RE = re.compile(r"^\s*\[(?:INFO|DEBUG)\]")
SEVERITY_RE = re.compile(r"^[\s:,\]\[\d]*(?:\[?(?:error|warn(?:ing)?|fatal)\]?\s*[:-]?\s*)?", re.I)
LAYOUT_RE = re.compile(r"(?i)crlf|line.?ending|\beol\b|newline|new line|whitespace|trailing"
                       r"|\btab\b|tabs\b|tabcharacter\b|indent")


@dataclass
class Finding:
    gate: str
    file: str
    rule: str
    line: int | None = None
    count: int = 1
    text: str = ""

    @property
    def layout(self) -> bool:
        return bool(LAYOUT_RE.search(self.rule) or LAYOUT_RE.search(self.text))


def _load_gates_module():
    path = Path(__file__).resolve().parent / "run-local-gates.py"
    name = "run_local_gates_for_baseline"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod      # a dataclass needs its module registered while it is defined
    spec.loader.exec_module(mod)
    return mod


def tracked_files(repo: Path) -> set[str]:
    proc = git(repo, "ls-files", "-z")
    if proc is None or proc.returncode != 0:
        return set()
    return {p for p in proc.stdout.split("\0") if p}


def _repo_relative(raw: str, repo: Path) -> str:
    raw = raw.replace("\\", "/")
    path = Path(raw)
    if path.is_absolute() or re.match(r"^[A-Za-z]:/", raw):
        try:
            return Path(raw).resolve().relative_to(repo.resolve()).as_posix()
        except (ValueError, OSError):
            return ""
    return raw[2:] if raw.startswith("./") else raw


def _rule_of(rest: str) -> str:
    for rx in RULE_PATTERNS:
        m = rx.search(rest)
        if m:
            return m.group("rule")
    text = SEVERITY_RE.sub("", rest).strip(" :-")
    return (text[:MAX_RULE].rstrip() + "…") if len(text) > MAX_RULE else (text or "see output")


def extract(gate_name: str, output: str, repo: Path, tracked: set[str]) -> list[Finding]:
    """Findings in a failed gate's output: one per (file, rule), counted, tracked files only."""
    found: dict[tuple[str, str], Finding] = {}
    current = ""   # ESLint's stylish format names the file on a line of its own
    for line in output.splitlines():
        if not line.strip() or NOISE_RE.match(line):
            continue
        stylish = STYLISH_RE.match(line)
        if stylish and current:
            key = (current, stylish.group("rule"))
            hit = found.get(key)
            if hit:
                hit.count += 1
            else:
                found[key] = Finding(gate_name, current, stylish.group("rule"),
                                     int(stylish.group("line")), 1, stylish.group("msg")[:MAX_RULE])
            continue
        whole = _repo_relative(line.strip(), repo)
        if whole in tracked:
            current = whole
            continue
        for m in LOC_RE.finditer(line):
            path = _repo_relative(m.group("path"), repo)
            if path not in tracked:
                continue
            rest = line[m.end():]
            rule = _rule_of(rest)
            key = (path, rule)
            hit = found.get(key)
            if hit:
                hit.count += 1
            else:
                found[key] = Finding(gate_name, path, rule,
                                     int(m.group("line")) if m.group("line") else None, 1,
                                     SEVERITY_RE.sub("", rest).strip(" :-")[:MAX_RULE])
            break
    return list(found.values())


def record_path(repo: Path, explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()
    proc = git(repo, "rev-parse", "--git-path", RECORD_NAME)
    if proc is None or proc.returncode != 0 or not proc.stdout.strip():
        raise UsageError("not a git work tree: the survey record lives beside the git metadata")
    path = Path(proc.stdout.strip())
    return path if path.is_absolute() else (repo / path).resolve()


def _cell(text: str) -> str:
    return str(text).replace("|", "\\|")


def spec_rows(findings: list[Finding]) -> list[str]:
    rows = ["| Gate | File | Rule | Phase -1 |", "|---|---|---|---|"]
    for f in findings:
        where = NO_FILE if f.file == NO_FILE else f"`{_cell(f.file)}`"
        times = f" (×{f.count})" if f.count > 1 else ""
        rows.append(f"| {_cell(f.gate)} | {where} | {_cell(f.rule)}{times} | fix |")
    return rows


# --------------------------------------------------------------------------- the survey cache
#
# docs/check-cost.md §1: a survey whose every key part matches a stored result, younger than the
# cache age, is reused and reported as CACHED, never as a run. Only the Stage 0 survey reads it;
# run-local-gates and Stage 6 never do (run-once-per-phase.md, addendum 2026-12-30).


@dataclass
class CachePolicy:
    """What this survey does with the cache: ``lookup`` a stored result, ``store`` its own."""
    lookup: bool
    store: bool
    hours: float
    why: str = ""          # why there is no lookup: ``--fresh``, the variable or the config


def cache_policy(args, config: dict) -> CachePolicy:
    hours = cfg(config, "baselineGates.cacheHours", CACHE_HOURS)
    if isinstance(hours, bool) or not isinstance(hours, (int, float)) or not hours > 0:
        raise UsageError("baselineGates.cacheHours must be a number of hours above 0 (default "
                         f"{CACHE_HOURS})")
    on = cfg(config, "baselineGates.cache", True)
    if not isinstance(on, bool):
        raise UsageError("baselineGates.cache must be true or false")
    if os.environ.get(CACHE_ENV, "").strip().lower() == "off":
        return CachePolicy(False, False, hours, f"{CACHE_ENV}=off")
    if not on:
        return CachePolicy(False, False, hours, "baselineGates.cache false")
    if getattr(args, "fresh", False):
        return CachePolicy(False, True, hours, "--fresh")
    return CachePolicy(True, True, hours)


def cache_folder(repo: Path) -> Path | None:
    """``<common git dir>/zethus/baseline-cache``: one folder for every worktree of the clone, never
    committed, gone with the clone. ``None`` outside a work tree."""
    dirs = git_dirs(repo)
    return Path(dirs[2]) / CACHE_DIR if dirs else None


def _entries(folder: Path | None) -> list[tuple[Path, dict | None]]:
    if folder is None or not folder.is_dir():
        return []
    return [(p, read_json(p)) for p in sorted(folder.glob("*.json"))]


def _drop(path: Path) -> bool:
    try:
        path.unlink()
        return True
    except OSError:
        return False


def sweep(folder: Path | None, hours: float, now: float) -> tuple[list[dict], set[str], int]:
    """The live entries; the keys of those deleted for age; and how many were deleted, an
    unreadable or older-format entry included. An entry older than the cache age goes here, on the
    next survey that uses the cache."""
    live, old, gone = [], set(), 0
    for path, entry in _entries(folder):
        try:
            age = now - float(entry.get("time", "")) if entry else None
        except (TypeError, ValueError):
            age = None
        if entry is None or entry.get("version") != CACHE_VERSION or age is None \
                or not 0 <= age <= hours * 3600:
            if entry is not None and age is not None:
                old.add(path.stem)
            gone += _drop(path)
            continue
        live.append(entry)
    return live, old, gone


def lookup(live: list[dict], old: set[str], key: str, parts: dict,
           hours: float) -> tuple[dict | None, str]:
    """The entry for ``key``, or ``None`` and why not: the part of the key that differed from the
    newest entry for the same commit, so "why did it re-run?" has an answer."""
    for entry in live:
        if entry.get("key") == key:
            if entry.get("exit") == 3:
                return None, "the stored survey was incomplete (exit 3 is never reused)"
            if isinstance(entry.get("record"), dict):
                return entry, ""
            return None, "the stored entry is unreadable"
    if key in old:
        return None, f"older than {hours:g} h"
    same = [e for e in live if (e.get("parts") or {}).get("head") == parts["head"]]
    if not same:
        return None, "no entry for this commit"
    newest = max(same, key=lambda e: float(e.get("time", 0)))
    was = newest.get("parts") or {}
    changed = [k for k in dict.fromkeys([*parts, *was]) if was.get(k) != parts.get(k)]
    return None, "key changed: " + (", ".join(changed) or "unknown part")


def store(folder: Path | None, key: str, parts: dict, record: dict, tails: list[list[str]],
          code: int) -> bool:
    """One JSON file per key, through a temporary file and a rename (``write_json_atomic``), so
    two surveys at once can't tear one."""
    if folder is None:
        return False
    return write_json_atomic(folder / f"{key}.json", {
        "version": CACHE_VERSION, "key": key, "parts": parts, "runId": record["runId"],
        "time": time.time(), "finished": _dt.datetime.now().isoformat(timespec="seconds"),
        "exit": code, "record": record, "tails": tails})


def clear_cache(repo: Path, log: RunLog) -> int:
    """``survey --cache-clear``: delete every entry for the clone, and run nothing."""
    folder = cache_folder(repo)
    if folder is None:
        raise UsageError("not a git work tree: the survey cache lives beside the git metadata")
    gone = sum(_drop(p) for p, _entry in _entries(folder))
    log(f"  cache: cleared {gone} entr{'y' if gone == 1 else 'ies'}")
    print(f"baseline-gates: cleared {gone} cached survey(s) for this clone. The next survey runs "
          "every gate.")
    return 0


# --------------------------------------------------------------------------- survey


def _run_one(g, input_id: str, mod, repo: Path, args, tracked: set[str], log: RunLog) -> list[Finding]:
    """Run one gate, log its result line with its input, and return its findings."""
    log(f"  gate {g.name}: run `{shown_argv(g.argv, repo)}` ({g.source})")
    mod.run_gate(g, repo, args.timeout)
    secs = f"{g.seconds:.3f}s" if g.seconds is not None else "-"
    code = g.returncode if g.returncode is not None else "-"
    log(f"  gate {g.name}: {g.status} in {secs} exit {code} input={input_id}"
        + (f" ({g.note})" if g.note else ""))
    if g.status != "FAIL":
        return []
    mine = extract(g.name, g.output, repo, tracked)
    if not mine:
        mine = [Finding(g.name, NO_FILE, g.note or "failed", None, 1, "see the gate's output")]
        log(f"  gate {g.name}: no file or rule found in {len(g.output.splitlines())} output "
            "line(s); recorded as one gate-level failure")
    for f in mine:
        log(f"  finding: {f.gate} | {f.file}" + (f":{f.line}" if f.line else "")
            + f" | {f.rule} (x{f.count})" + (" [layout]" if f.layout else ""))
    return mine


def _gate_row(g, input_id: str) -> dict:
    return {"name": g.name, "command": g.display, "status": g.status,
            "seconds": round(g.seconds, 1) if g.seconds is not None else None, "note": g.note,
            "input": input_id}


def _tail(g, mod) -> list[str]:
    return g.output.rstrip().splitlines()[-mod.TAIL_LINES:] if g.status == "FAIL" else []


def _exit_of(rows: list[dict]) -> int:
    if any(r["status"] == "FAIL" for r in rows):
        return 1
    return 3 if any(r["status"] in ("SKIP", "MANUAL") for r in rows) else 0


def survey(args, log: RunLog) -> int:
    repo = Path(args.repo).resolve() if args.repo else find_repo_root()
    config, config_path = load_config(repo, args.config)
    log(f"  config: {rel(config_path, repo) if config_path else 'none (repository evidence only)'}")
    policy = cache_policy(args, config)
    if args.cache_clear:
        return clear_cache(repo, log)
    status = git(repo, "status", "--porcelain")
    if status is None or status.returncode != 0:
        raise UsageError("not a git work tree: Phase -1 surveys a commit, and needs git to name it")
    lines = [ln for ln in status.stdout.splitlines() if ln.strip()]
    changed = [ln for ln in lines if not ln.startswith("??")]
    untracked = len(lines) - len(changed)
    if changed:
        log(f"  refused: {len(changed)} tracked change(s): {', '.join(ln[3:] for ln in changed[:10])}")
        raise UsageError(f"not an untouched base: {len(changed)} tracked file(s) changed. Phase -1 "
                         "surveys the base before any edit: run it right after the branch is cut or "
                         "brought up to date, or stash the change first (git stash push)")
    head = (git(repo, "rev-parse", "HEAD").stdout or "").strip()
    branch = (git(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout or "").strip()
    log(f"  tree: clean ({untracked} untracked) at {head[:12] or '?'} on {branch or '?'}")

    mod = _load_gates_module()
    resolved = mod.resolve_gates(repo, config, config_path, log, log.run_id)
    gates = resolved.gates
    source = resolved.source if resolved.how != "config" or config_path else ""
    log(f"  gates from: {source}: {', '.join(g.name for g in gates) or 'none'}")
    if not gates:
        print("baseline-gates: no gates found, so there is nothing to survey. Configure gates.steps from "
              "the CI config (pre-push-gates, step 1) and re-run. No gates is not a green base.")
        return 2
    signature = mod.gate_signature(gates, args.timeout)
    log(f"  gates: signature {signature} ({len(gates)} gate(s))")

    tracked = tracked_files(repo)
    inputs = mod.RunInputs.read(repo, config_path)        # docs/check-cost.md §5.3
    log("  " + inputs.line())
    exes = [mod.resolve(g.argv[0], repo) for g in gates]
    input_ids = [inputs.fingerprint(g, args.timeout, exe) for g, exe in zip(gates, exes)]
    key, parts = survey_key(inputs, head, signature,
                            [(g.name, toolchain_part(exe)) for g, exe in zip(gates, exes)],
                            {"baseline-gates.py": file_hash(Path(__file__)),
                             "run-local-gates.py": file_hash(mod.__file__)})
    log(f"  cache: key {key}")
    folder = cache_folder(repo)
    cacheable = any(g.cache for g in gates)
    entry = None
    if policy.store and cacheable:
        live, old, gone = sweep(folder, policy.hours, time.time())
        if gone:
            log(f"  cache: deleted {gone} entr{'y' if gone == 1 else 'ies'} older than "
                f"{policy.hours:g} h or unreadable")
    if not policy.lookup:
        log(f"  cache: {'bypassed' if policy.why == '--fresh' else 'off'} ({policy.why})")
    elif not cacheable:
        log('  cache: off (every gate has "cache": false)')
    else:
        entry, why = lookup(live, old, key, parts, policy.hours)
        if entry is None:
            log(f"  cache: miss ({why})")
    if entry is not None:
        return cached_survey(entry, key, gates, input_ids, mod, repo, args, tracked, branch,
                             source, log)

    findings: list[Finding] = []
    for g, input_id in zip(gates, input_ids):
        findings += _run_one(g, input_id, mod, repo, args, tracked, log)
    rows = [_gate_row(g, i) for g, i in zip(gates, input_ids)]
    record = {
        "version": 1, "runId": log.run_id, "date": _dt.datetime.now().isoformat(timespec="seconds"),
        "head": head, "branch": branch, "untracked": untracked, "gatesFrom": source,
        "inputs": {"tree": inputs.tree, "untracked": inputs.untracked,
                   "untrackedHash": inputs.untracked_hash, "config": inputs.config,
                   "python": inputs.python},
        "gates": rows, "findings": [asdict(f) for f in findings], "cacheKey": key,
    }
    _write_record(record, findings, repo, args, log)
    code = _exit_of(rows)
    tails = [_tail(g, mod) for g in gates]
    if policy.store and cacheable:
        if code == 3:
            if folder is not None and _drop(folder / f"{key}.json"):
                log(f"  cache: deleted the entry for key {key[:12]}")
            log("  cache: not stored (an incomplete survey, exit 3, is never reused)")
        elif store(folder, key, parts, record, tails, code):
            log(f"  cache: stored key {key[:12]} (exit {code})")
        else:
            log("  cache: not stored (the cache folder could not be written)")
    print(render(record, tails, mod))
    log(_verdict_line(record, code))
    return code


def _write_record(record: dict, findings: list, repo: Path, args, log: RunLog) -> None:
    path = record_path(repo, args.record)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        log(f"  record: wrote {len(findings)} finding(s) to {rel(path, repo)}"
            + (" (cached: true)" if record.get("cached") else ""))
    except OSError as exc:
        log(f"  record: not written ({exc.strerror or exc})")
        print(f"baseline-gates: the record was not written ({exc.strerror or exc}); scope can't run "
              "without it", file=sys.stderr)


def _verdict_line(record: dict, code: int) -> str:
    rows = record["gates"]
    failed = sum(1 for r in rows if r["status"] == "FAIL")
    unchecked = sum(1 for r in rows if r["status"] in ("SKIP", "MANUAL"))
    cached = f"CACHED from run {record['sourceRun']}: " if record.get("cached") else ""
    # A cached verdict is never "verdict: RED": check-cost counts that as a catch, and a reused
    # red catches nothing new.
    if code == 0:
        return f"  verdict: {cached}GREEN, {len(rows)} gate(s); Phase -1 is a no-op"
    return (f"  verdict: {cached}{'RED' if failed else 'INCOMPLETE'}: {failed} failed, "
            f"{unchecked} not checked")


def cached_survey(entry: dict, key: str, gates: list, input_ids: list[str], mod, repo: Path, args,
                  tracked: set[str], branch: str, source: str, log: RunLog) -> int:
    """A hit: the stored record, re-reported as CACHED with the run it came from, and the same
    exit code. A gate with ``"cache": false`` still runs, and its fresh result replaces the stored
    one; every other gate is not run."""
    src = entry["record"]
    age = max(0.0, time.time() - float(entry.get("time", 0)))
    fresh = [g for g in gates if not g.cache]
    log(f"  cache: hit from run {entry.get('runId', '?')} ({age:.0f}s old, key {key[:12]})"
        + (f"; run fresh: {', '.join(g.name for g in fresh)} (cache false)" if fresh else ""))
    stored_rows = list(src.get("gates") or [])
    if len(stored_rows) != len(gates):            # the key pins the list; a mismatch is a bad entry
        raise UsageError("the cached survey does not match this gate list: run `baseline-gates.py "
                         "survey --cache-clear`, then survey again")
    stored_tails = list(entry.get("tails") or [[] for _ in gates])
    fresh_names = {g.name for g in fresh}
    findings = [f for f in src.get("findings", []) if f.get("gate") not in fresh_names]
    rows, tails = [], []
    for i, (g, input_id) in enumerate(zip(gates, input_ids)):
        if g.cache:
            row = dict(stored_rows[i], input=input_id)
            log(f"  gate {g.name}: cached {row['status']} from run {entry.get('runId', '?')} "
                f"input={input_id}")
            rows.append(row)
            tails.append(stored_tails[i] if i < len(stored_tails) else [])
            continue
        findings += [asdict(f) for f in _run_one(g, input_id, mod, repo, args, tracked, log)]
        rows.append(dict(_gate_row(g, input_id), fresh=True))
        tails.append(_tail(g, mod))
    record = dict(src, runId=log.run_id, branch=branch, gatesFrom=source, gates=rows,
                  findings=findings, cached=True, sourceRun=entry.get("runId", "?"),
                  cacheKey=key, cachedAt=_dt.datetime.now().isoformat(timespec="seconds"),
                  surveyed=src.get("date", ""), ageMinutes=round(age / 60))
    _write_record(record, findings, repo, args, log)
    code = _exit_of(rows)
    print(render(record, tails, mod))
    log(_verdict_line(record, code))
    return code


def render(record: dict, tails: list[list[str]], mod) -> str:
    """The survey's output, fresh or cached. A cached one says so on its first line, with the run
    it came from, so it is never taken for a run."""
    rows = record["gates"]
    findings = [Finding(**{k: v for k, v in f.items() if k in Finding.__dataclass_fields__})
                for f in record.get("findings", [])]
    short = (record.get("head") or "")[:7] or "HEAD"
    failed = [r for r in rows if r["status"] == "FAIL"]
    unchecked = [r for r in rows if r["status"] in ("SKIP", "MANUAL")]
    cached = record.get("cached")
    fresh = [r["name"] for r in rows if r.get("fresh")]
    if cached:
        when = str(record.get("surveyed", "")).replace("T", " ")[:16]
        origin = (f"surveyed {when} by run {record['sourceRun']} (key {record['cacheKey'][:12]}, "
                  f"{record.get('ageMinutes', 0)} min old)")
        also = (f"; {', '.join(f'`{n}`' for n in fresh)} has `\"cache\": false` and ran fresh"
                if fresh else "")
    if not failed and not unchecked:
        if not cached:
            return (f"Phase -1: nothing to remediate — all {len(rows)} gate(s) green on the untouched "
                    f"base ({short}); write `None — every local gate is green on the untouched base "
                    f"({short}).` in the spec's Pre-existing gate failures section, and start Phase 0.")
        day = str(record.get("surveyed", ""))[:10]
        ran = f"; {', '.join(fresh)} run fresh" if fresh else ""
        return (f"Phase -1: nothing to remediate — CACHED, not re-run: all {len(rows)} gate(s) were "
                f"green on the untouched base ({short}), {origin}{also}. Write `None — every local "
                f"gate was green on the untouched base ({short}), surveyed {day} (cached result of "
                f"run {record['sourceRun']}{ran}).` in the spec's Pre-existing gate failures "
                "section, and start Phase 0. `--fresh` re-runs it.")
    branch = record.get("branch") or "HEAD"
    untracked = record.get("untracked") or 0
    if cached:
        head_line = (f"baseline-gates — CACHED, not re-run: survey of the untouched base {short} on "
                     f"{branch}, {origin}{also}. `--fresh` re-runs it.")
    else:
        head_line = f"baseline-gates — survey of the untouched base {short} on {branch}"
    out = [head_line + (f" ({untracked} untracked file(s) present)" if untracked else ""),
           f"Gates from: {record.get('gatesFrom', '')}", ""]
    for r in rows:
        secs = f"{r['seconds']:.1f}s" if r.get("seconds") is not None else "–"
        out.append(f"- {r['name']}: {r['status']} ({secs})" + (f" — {r['note']}" if r.get("note") else "")
                   + (" (ran fresh: cache false)" if cached and r.get("fresh") else ""))
    if failed:
        out += ["", f"Pre-existing gate failures ({len(findings)} finding(s) in {len(failed)} gate(s)); "
                    "paste into the spec's `## Pre-existing gate failures` section:", "",
                *spec_rows(findings), ""]
        out.append("Phase -1 fixes each `fix` row before Phase 0, in its own branch and PR (rebase, "
                   "pr-later: its own commit series), as small as turns the gates green, never mixed "
                   "with the planned change. Change a row to `ask` only for a failure that can't be "
                   "fixed safely (a failing test whose fix needs a decision, a gate needing a "
                   "credential): give it a Gate remediation row, Remediation phase `Phase -1`, and ask "
                   "it once, at sign-off.")
    if unchecked:
        out.append("")
        out.append("Not a full survey: " + ", ".join(f"{r['name']} ({r['status']})" for r in unchecked)
                   + ". For a SKIP, install the missing toolchain and re-run; for a MANUAL gate, judge "
                     "its output against its expect.")
    for r, tail in zip(rows, tails):
        if r["status"] == "FAIL" and tail:
            out += ["", f"--- {r['name']} (last {len(tail)} lines) ---", *tail]
    return "\n".join(out)


# --------------------------------------------------------------------------- scope


def _merged_base_in(repo: Path, since: str) -> bool:
    """The branch merged something in (its base, by default) after the surveyed commit.

    Then a plain diff from ``since`` would count every file the base changed as Phase -1's. What is
    Phase -1's is its own commits on the first-parent line, each merge's own resolutions (``--cc``),
    and the uncommitted work."""
    proc = git(repo, "rev-list", "--first-parent", "--merges", f"{since}..HEAD")
    return proc is not None and proc.returncode == 0 and bool(proc.stdout.strip())


def _changed_files(repo: Path, since: str) -> set[str]:
    out: set[str] = set()
    if _merged_base_in(repo, since):
        own = git(repo, "log", "--first-parent", "--cc", "--name-only", "--format=", f"{since}..HEAD")
        if own is None or own.returncode != 0:
            raise UsageError(f"can't list this branch's own changes since {since[:12]}: "
                             f"{(own.stderr if own else 'git missing').strip()}")
        out.update(p for p in own.stdout.splitlines() if p.strip())
        diff = git(repo, "diff", "--name-only", "HEAD")
    else:
        diff = git(repo, "diff", "--name-only", since)
    if diff is None or diff.returncode != 0:
        raise UsageError(f"can't diff against {since[:12]}: {(diff.stderr if diff else 'git missing').strip()}")
    out.update(p for p in diff.stdout.splitlines() if p.strip())
    new = git(repo, "ls-files", "--others", "--exclude-standard")
    if new is not None and new.returncode == 0:
        out.update(p for p in new.stdout.splitlines() if p.strip())
    return out


_LAYOUT = ("--ignore-all-space", "--ignore-blank-lines", "--ignore-cr-at-eol")


def _beyond_whitespace(repo: Path, since: str, path: str) -> bool:
    if _merged_base_in(repo, since):
        # Only this branch's own changes to the file, not what its base brought in.
        procs = [git(repo, "log", "--first-parent", "--cc", "-p", "--format=", *_LAYOUT,
                     f"{since}..HEAD", "--", path),
                 git(repo, "diff", *_LAYOUT, "HEAD", "--", path)]
    else:
        procs = [git(repo, "diff", *_LAYOUT, since, "--", path)]
    if any(proc is None or proc.returncode != 0 for proc in procs):
        return True
    return any(ln.startswith("@@") for proc in procs for ln in proc.stdout.splitlines())


def scope(args, log: RunLog) -> int:
    repo = Path(args.repo).resolve() if args.repo else find_repo_root()
    config, _ = load_config(repo, args.config)
    path = record_path(repo, args.record)
    if not path.is_file():
        raise UsageError(f"no survey record at {rel(path, repo)}: run `baseline-gates.py survey` on the "
                         "untouched base first")
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise UsageError(f"the survey record {rel(path, repo)} is unreadable: {exc}") from exc
    since = args.since or record.get("head") or ""
    if not since:
        raise UsageError("the record names no surveyed commit; pass --since")
    findings = [Finding(**{k: v for k, v in f.items() if k in Finding.__dataclass_fields__})
                for f in record.get("findings", [])]
    # Committed docs: the spec rides with the phase, so a change under spec.dir is in scope. With
    # docs.localDir set the spec is in the excluded folder, and a tracked change under spec.dir is
    # a file no finding names (docs/local-docs.md, F14).
    local = docs_root(repo, args.config).local
    spec_dir = "" if local else str(cfg(config, "spec.dir", "docs/specs")).strip("/") + "/"
    also = {re.sub(r"^\./", "", a.replace("\\", "/")) for a in (args.also or [])}
    log(f"  scope: since {since[:12]} (survey run {record.get('runId', '?')}), {len(findings)} "
        f"finding(s), spec dir {spec_dir or '- (docs.localDir: specs are local)'}, also "
        f"{sorted(also) or '-'}")
    changed = _changed_files(repo, since)
    named = {f.file for f in findings if f.file != NO_FILE}
    problems: list[str] = []
    for p in sorted(changed):
        if p in named:
            why = "named by a finding"
        elif spec_dir and p.startswith(spec_dir):
            why = "the spec directory"
        elif p in also:
            why = "named with --also"
        else:
            why = ""
            problems.append(f"{p}: no finding names it. Phase -1 is only the fix; the planned change "
                            "goes in Phase 0. If the fix truly needs this file, pass --also and list "
                            "it under As built")
        log(f"  file {p}: {'in scope, ' + why if why else 'OUT OF SCOPE'}")
    for p in sorted(named & changed):
        mine = [f for f in findings if f.file == p]
        if mine and all(f.layout for f in mine) and _beyond_whitespace(repo, since, p):
            problems.append(f"{p}: its findings are layout rules ({', '.join(sorted({f.rule for f in mine}))}), "
                            "but it changed in more than whitespace. Keep the layout fix alone")
            log(f"  file {p}: layout-only findings, but the diff is more than whitespace")
    report = []
    for f in findings:
        state = ("gate-level" if f.file == NO_FILE else "changed" if f.file in changed else "untouched")
        report.append({"gate": f.gate, "file": f.file, "rule": f.rule, "state": state})
        log(f"  finding {f.gate} | {f.file} | {f.rule}: {state}")
    record["scope"] = {"runId": log.run_id, "since": since, "changed": sorted(changed),
                       "findings": report, "problems": problems}
    try:
        path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        log(f"  record: scope not saved ({exc.strerror or exc})")

    out = [f"baseline-gates — Phase -1 scope since {since[:7]}: {len(changed)} file(s) changed", "",
           "| Gate | File | Rule | Phase -1 changed it |", "|---|---|---|---|"]
    for r in report:
        where = NO_FILE if r["file"] == NO_FILE else f"`{_cell(r['file'])}`"
        out.append(f"| {_cell(r['gate'])} | {where} | {_cell(r['rule'])} | {r['state']} |")
    if problems:
        out += ["", "OUT OF SCOPE — Phase -1 holds the fix alone:", *(f"- {p}" for p in problems)]
    else:
        out += ["", "IN SCOPE — every changed file is a finding's, the spec's or named with --also. "
                    "The Stage 6 gate run proves the findings fixed; a finding still untouched is an "
                    "`ask` row, or not yet fixed."]
    print("\n".join(out))
    log(f"  verdict: {'OUT OF SCOPE' if problems else 'IN SCOPE'} ({len(problems)} problem(s))")
    return 1 if problems else 0


# --------------------------------------------------------------------------- cli


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="baseline-gates", description=__doc__.split("\n\n")[0])
    p.add_argument("--repo", help="repository root (default: nearest .git ancestor of cwd)")
    p.add_argument("--config", help="config file")
    p.add_argument("--record", help=f"survey record path (default: the git directory's {RECORD_NAME})")
    p.add_argument("--log", help=f"run log path, or 'off' (default: ${LOG_ENV}, else "
                                 f"~/.copilot/zethus/logs/{LOG_NAME})")
    sub = p.add_subparsers(dest="mode", required=True)
    s = sub.add_parser("survey", help="run every gate on the untouched base and record each failure")
    s.add_argument("--timeout", type=float, default=None, help="per-gate timeout in seconds")
    s.add_argument("--fresh", action="store_true",
                   help="run every gate even if a cached survey matches, and replace the cached one")
    s.add_argument("--cache-clear", action="store_true",
                   help="delete every cached survey for this clone, and run nothing")
    c = sub.add_parser("scope", help="check Phase -1 changed only what its findings name")
    c.add_argument("--since", help="the surveyed commit (default: the record's)")
    c.add_argument("--also", action="append", metavar="PATH",
                   help="a file the fix truly needs that no finding names (repeatable)")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    log = RunLog(run_log_path(args.log, LOG_ENV, LOG_NAME))
    extra = {}
    if args.mode == "survey":
        extra["cache"] = ("clear" if args.cache_clear else "fresh" if args.fresh else
                          "off" if os.environ.get(CACHE_ENV, "").strip().lower() == "off" else "on")
    log.start("baseline-gates", Path(args.repo) if args.repo else None, mode=args.mode,
              config="given" if args.config else "(resolved)",
              record="given" if args.record else "(git dir)", **extra)
    try:
        code = survey(args, log) if args.mode == "survey" else scope(args, log)
    except UsageError as exc:
        log(f"  usage error: {exc}")
        log.exit("baseline-gates", 2)
        log.close()
        print(f"baseline-gates: {exc}", file=sys.stderr)
        return 2
    except Exception:
        log("baseline-gates: unexpected error\n" + traceback.format_exc().rstrip())
        log.exit("baseline-gates", "crash")
        log.close()
        raise
    log.exit("baseline-gates", code)
    log.close()
    return code


if __name__ == "__main__":
    sys.exit(main())
