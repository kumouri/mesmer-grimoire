#!/usr/bin/env python3
"""Check that a spec states, prominently and answerably, any gate its plan leaves for a later phase.

The rule this serves: every local gate (SonarQube, lint, a type check, anything in ``gates.steps``)
is green before a phase pushes. A plan that schedules a remediation phase for what a gate checks
would leave phase 0 unable to push, so that fact must sit in the plan the person signs, in a
``## Gate remediation`` section, with the person's ruling recorded where a later phase and a later
session can read it. ``run-local-gates`` reads the same section. Prose alone didn't make a plan
state this, so this check does.

    python <kit root>/scripts/gate-remediation-check.py docs/specs/my-change.md
    python <kit root>/scripts/gate-remediation-check.py            # every live spec in spec.dir

With ``docs.localDir`` set (``docs/local-docs.md``), "every live spec" means both places: the specs
under the local folder and those still in the tracked ``spec.dir``, since readers read both.

It fails (exit 1) when:

* a spec has no ``## Gate remediation`` section (``None — …`` is a complete answer);
* the section says ``None`` but a Phases row reads like remediation of what a gate checks;
* a table row has an unreadable ruling, or ``other`` with no text;
* the spec is ``SIGNED-OFF`` / ``PARTIAL`` / ``BUILT`` and a row is still ``PENDING``, or names a
  gate that is not one of the repo's gates (when the gates can be listed);
* Phase -1's ``## Pre-existing gate failures`` section (``docs/phase-minus-one.md``) is missing
  from a ``DRAFT`` spec, is neither ``None — …`` nor a table, has a row that is not ``fix`` or
  ``ask``, has an ``ask`` row whose gate has no Gate remediation row with *Remediation phase*
  ``Phase -1``, or has ``fix`` rows with no Phase -1 row in *Phases*. A spec past ``DRAFT`` may
  predate the section, so its absence there is not a problem.

A ``DRAFT`` spec may carry ``PENDING`` rows: that is the question waiting for the person.
``MEMO`` specs build nothing and are skipped. Exit codes: 0 fine · 1 problems · 2 usage error.

The run log is ``~/.copilot/zethus/logs/gate-remediation-check.log`` unless ``--log`` or
``$ZETHUS_GATE_REMEDIATION_LOG`` names another (``off`` turns it off): the common start line, the
spec count, how the gate list was resolved (from config, discovered, or reused from the listing or
gate run that just resolved it: ``run-local-gates``' resolver), how many had problems, and
``exit <code> in <seconds>s``.
"""
from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _gate_rulings as gr  # noqa: E402
from _common import (RunLog, UsageError, cfg, docs_root, find_repo_root, load_config,  # noqa: E402
                     logged, rel, run_log_path, scrubbed)

LOG_ENV = "ZETHUS_GATE_REMEDIATION_LOG"
LOG_NAME = "gate-remediation-check.log"


def gate_names(repo: Path, config: dict, config_path: Path | None = None,
               log=None) -> set[str] | None:
    """The repo's gate names, or ``None`` if they can't be listed (then names aren't checked).

    Listed by ``run-local-gates``' own resolver, so a discovered list the listing or the gate run
    just resolved is reused rather than discovered again (``docs/check-cost.md`` §5.2)."""
    try:
        path = Path(__file__).resolve().parent / "run-local-gates.py"
        spec = importlib.util.spec_from_file_location("run_local_gates", path)
        mod = importlib.util.module_from_spec(spec)
        # Registered before it runs: its dataclass looks its module up while being defined, and
        # without this the import failed every time and the gate names were never checked.
        sys.modules.setdefault("run_local_gates", mod)
        spec.loader.exec_module(mod)
        gates = mod.resolve_gates(repo, config, config_path, log,
                                  getattr(log, "run_id", "-")).gates
        return {g.name.lower() for g in gates} or None
    except Exception:
        return None


def check_spec(text: str, names: set[str] | None) -> list[str]:
    status = gr.status_of(text)
    if status == "MEMO":
        return []
    problems: list[str] = []
    rows, has_section, says_none = gr.parse(text)
    if not has_section:
        return ["no `## Gate remediation` section: add it, with `None — …` if no phase remediates "
                "anything a local gate checks"]
    remediation = gr.remediation_phase_rows(text)
    if says_none and remediation:
        problems.append("the section says None, but a phase reads like gate remediation: "
                        + remediation[0][:100])
    if not says_none and not rows:
        problems.append("the section is neither `None — …` nor a table with a row")
    settled = status != "DRAFT" and status != ""
    for r in rows:
        if not r.kind:
            problems.append(f"{r.gate}: ruling `{r.detail}` is not one of {', '.join(gr.RULINGS)}")
        elif r.kind == "other" and not r.detail:
            problems.append(f"{r.gate}: ruling `other` must name the equivalent, as `other: <what>`")
        if settled and not r.approved:
            problems.append(f"{r.gate}: spec is {status} but the ruling is not approved "
                            "(`yes — who, when`)")
        if names is not None and r.gate.lower() not in names:
            problems.append(f"{r.gate}: not one of this repo's gates ({', '.join(sorted(names))})")
    return problems + check_pre_existing(text, status, rows)


def check_pre_existing(text: str, status: str, rulings: list[gr.Ruling]) -> list[str]:
    """Phase -1's section (docs/phase-minus-one.md): what failed on the untouched base, and what
    Phase -1 does about each. A spec already past DRAFT may predate the section; one being written
    must carry it."""
    rows, has_section, says_none = gr.parse_pre_existing(text)
    if not has_section:
        if status == "DRAFT":
            return ["no `## Pre-existing gate failures` section: run `baseline-gates.py survey` on the "
                    "untouched base and paste its table, or write `None — …` if every gate was green"]
        return []
    problems: list[str] = []
    if not says_none and not rows:
        problems.append("Pre-existing gate failures is neither `None — …` nor a table with a row")
    asked_gates = {r.gate.lower() for r in rulings if gr.names_phase_minus_one(r.phase)}
    for row in rows:
        label = f"{row.gate} {row.file}".strip()
        if row.action not in gr.PRE_EXISTING_ACTIONS:
            problems.append(f"{label}: Phase -1 cell `{row.action}` is not `fix` or `ask`")
        elif row.action == "ask" and row.gate.lower() not in asked_gates:
            problems.append(f"{label}: an `ask` row needs a Gate remediation row for {row.gate} with "
                            "Remediation phase `Phase -1`, put to the person at sign-off")
    if any(r.action == "fix" for r in rows) and not gr.has_phase_minus_one(text):
        problems.append("Pre-existing gate failures has `fix` rows but Phases has no Phase -1 row: "
                        "Phase -1 fixes them before Phase 0")
    return problems


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="gate-remediation-check", description=__doc__.split("\n\n")[0])
    p.add_argument("specs", nargs="*", help="spec files (default: every spec in spec.dir)")
    p.add_argument("--repo", help="repository root (default: nearest .git ancestor of cwd)")
    p.add_argument("--config", help="config file")
    p.add_argument("--log", help=f"run log path, or 'off' (default: ${LOG_ENV}, else "
                                 f"~/.copilot/zethus/logs/{LOG_NAME})")
    args = p.parse_args(argv)
    log = RunLog(run_log_path(args.log, LOG_ENV, LOG_NAME))
    return logged("gate-remediation-check", log, Path(args.repo) if args.repo else None,
                  lambda: _main(args, log), mode="given" if args.specs else "every-live-spec")


def _main(args, log: RunLog) -> int:
    try:
        repo = Path(args.repo).resolve() if args.repo else find_repo_root()
        config, config_path = load_config(repo, args.config)
        files = [Path(s) if Path(s).is_absolute() else Path.cwd() / s for s in args.specs]
        where = docs_root(repo, args.config)
        if not files:
            folders = [repo / cfg(config, "spec.dir", "docs/specs")]
            if where.local:
                folders.append(where.spec_dir(config))
            live = ("DRAFT", "SIGNED-OFF", "PARTIAL")   # a BUILT or MEMO spec has nothing left to decide
            files = [f for folder in folders if folder.is_dir() for f in sorted(folder.rglob("*.md"))
                     if gr.status_of(f.read_text(encoding="utf-8", errors="replace")).startswith(live)]
        log(f"  inputs: {len(files)} spec(s)" + (", local docs folder read too" if where.local else ""))
        if not files:
            log("  verdict: no specs found")
            print("gate-remediation-check: no specs found")
            return 0
        names = gate_names(repo, config, config_path, log)
        bad = 0
        for f in files:
            if not f.is_file():
                raise UsageError(f"no such file: {f}")
            problems = check_spec(f.read_text(encoding="utf-8", errors="replace"), names)
            label = where.show(f) if where.local else rel(f.resolve(), repo)
            if problems:
                bad += 1
                print(f"FAIL {label}")
                for item in problems:
                    print(f"  - {item}")
            else:
                print(f"ok   {label}")
        log(f"  verdict: {bad} of {len(files)} spec(s) with problems")
        return 1 if bad else 0
    except UsageError as exc:
        log(f"  usage error: {scrubbed(str(exc), Path(args.repo) if args.repo else Path.cwd())}")
        print(f"gate-remediation-check: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
