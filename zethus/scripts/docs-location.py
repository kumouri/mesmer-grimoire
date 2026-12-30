#!/usr/bin/env python3
"""Report where Zethus's specs and ADRs live with ``docs.localDir``, and what that touches.

    python <kit root>/scripts/docs-location.py
    python <kit root>/scripts/docs-location.py --json

**Report only:** it writes nothing in the repo. Part of [keep specs and ADRs local](../docs/local-docs.md).
The value comes from ``_common.docs_root``, the resolver every reader of specs and ADRs shares
(``docs-pointer-check`` reads it to walk the folder and to check for leaks). It says:

- **Which checkout this is:** the main checkout, or a linked worktree and its main checkout. A
  linked worktree uses the main checkout's folder, so one store outlives every worktree.
- **The value and who set it.** ``docs.localDir`` is read from every config, most personal first,
  like ``identity``: ``--config``, ``$ZETHUS_CONFIG``, ``.copilot/zethus.config.json``, then, in a
  linked worktree only, the main checkout's untracked ``.copilot/zethus.config.json``, then
  ``~/.copilot/zethus/config.json``, ``.github/zethus.config.json`` and
  ``.claude/amphion.config.json``. The first file that sets the key wins; every other file that
  sets it is listed as overridden. Unset or ``""`` means specs and ADRs stay committed, under
  ``spec.dir`` and ``adr.dir`` at the repo root.
- **The folder** that value names, in this checkout and in the main checkout. A value that is
  absolute, or climbs out of the repo with ``..``, is a usage error (exit 2): the folder is always
  inside the repo.
- **Whether git ignores it** (``git check-ignore`` on a path inside it, so a folder that doesn't
  exist yet is answered too), with the exclude line that does it.
- **Whether it is a git repo of its own** (it holds ``.git``).
- **Where specs and ADRs go** under it: ``spec.dir`` and ``adr.dir`` (default ``docs/specs`` and
  ``docs/adr``), read relative to the folder.
- **Every tracked line that names a spec or ADR path today** (``git grep`` for ``<spec.dir>/``
  and ``<adr.dir>/``): the pointers that would name a local doc once the docs move.

The run log is ``~/.copilot/zethus/logs/docs-location.log`` unless ``--log`` or
``$ZETHUS_DOCS_LOCATION_LOG`` names another; ``off`` turns it off. It records the checkout, each
config that sets the key (never anything else in it), the winner and the ignore answer, one
flushed line each.

Exit codes: 0 report printed · 2 usage error (no repo at ``--repo``, an unreadable ``--config``,
a ``docs.localDir`` outside the repo).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import (  # noqa: E402
    LOCAL_DOCS_KEY, DocsRoot, RunLog, UsageError, cfg, docs_root, find_repo_root, git,
    load_config, main_checkout, rel, run_log_path,
)

LOG_ENV = "ZETHUS_DOCS_LOCATION_LOG"
KEY = LOCAL_DOCS_KEY
SHOWN_LINES = 50          # tracked lines listed before "+N more"


@dataclass
class Folder:
    checkout: str             # which checkout's folder: "this checkout" or "main checkout"
    path: str                 # as shown: repo-relative, or ~/-relative for another checkout
    exists: bool
    ignored: bool | None      # None: git could not say
    ignored_by: str           # the exclude line that ignores it, as `file:line: pattern`
    own_repo: bool


@dataclass
class Report:
    checkout: str
    linked_worktree: bool
    main_checkout: str
    value: str
    source: str
    local: bool = False
    overridden: list[str] = field(default_factory=list)
    spec_dir: str = "docs/specs"
    adr_dir: str = "docs/adr"
    folders: list[Folder] = field(default_factory=list)
    named: list[str] = field(default_factory=list)
    named_total: int = 0


def ignore_state(checkout: Path, folder_rel: str) -> tuple[bool | None, str]:
    """Ask git whether a path inside the folder is ignored. A path inside, not the folder
    itself, so a directory-only pattern (``/.copilot/zethus/``) answers before the folder exists."""
    probe = f"{folder_rel.rstrip('/')}/zethus-check-ignore-probe.md"
    proc = git(checkout, "check-ignore", "-v", "--", probe)
    if proc is None:
        return None, "git is not available"
    if proc.returncode == 0:
        return True, proc.stdout.split("\t", 1)[0].strip()
    if proc.returncode == 1:
        return False, ""
    return None, (proc.stderr.strip().splitlines() or ["git check-ignore failed"])[0]


def exclude_source(checkout: Path, source: str) -> str:
    """``check-ignore -v``'s ``<file>:<line>:<pattern>`` with the file shown short: a Windows
    drive's colon is part of the file, so the line and pattern are split off the right."""
    match = re.match(r"^(.*):(\d+):(.*)$", source)
    if not match:
        return source
    name, line, pattern = match.groups()
    shown = name.replace("\\", "/")
    if shown.endswith("info/exclude"):
        shown = "info/exclude"
    elif not Path(name).is_absolute():
        shown = rel(checkout / name, checkout)
    return f"{shown}:{line}: {pattern}"


def folder(checkout: Path, value: str, label: str, shown_from: Path) -> Folder:
    path = checkout / value
    ignored, by = ignore_state(checkout, value)
    if ignored and by:
        by = exclude_source(checkout, by)
    return Folder(label, rel(path, shown_from), path.is_dir(), ignored, by,
                  (path / ".git").exists())


def named_lines(repo: Path, needles: list[str]) -> tuple[list[str], int]:
    args = ["grep", "-n", "-I", "-F"]
    for needle in needles:
        args += ["-e", needle]
    proc = git(repo, *args)
    if proc is None or proc.returncode not in (0, 1):
        return [], 0
    lines = []
    for line in proc.stdout.splitlines():
        name, lineno, text = (line.split(":", 2) + ["", ""])[:3]
        lines.append(f"{name}:{lineno}: {text.strip()[:120]}")
    return lines, len(lines)


def build(repo: Path, explicit: str | None, log: RunLog) -> Report:
    config, _ = load_config(repo, explicit)
    main = main_checkout(repo)
    log(f"docs-location: checkout {'linked worktree' if main else 'main checkout'}"
        + (f", main checkout {rel(main, repo)}" if main else ""))
    where: DocsRoot = docs_root(repo, explicit, log)
    spec_dir = str(cfg(config, "spec.dir", "docs/specs")).strip("/") or "docs/specs"
    adr_dir = str(cfg(config, "adr.dir", "docs/adr")).strip("/") or "docs/adr"
    report = Report(checkout=repo.name, linked_worktree=main is not None,
                    main_checkout=rel(main, repo) if main else "", value=where.value,
                    source=where.source, local=where.local, overridden=where.overridden,
                    spec_dir=spec_dir, adr_dir=adr_dir)
    if where.local:
        report.folders.append(folder(repo, where.value, "this checkout", repo))
        if main is not None:
            report.folders.append(folder(main, where.value, "main checkout", repo))
    log("docs-location: " + "".join(f"{f.checkout} {f.path}: ignored={f.ignored} "
                                     f"own_repo={f.own_repo}; " for f in report.folders)
        + f"{KEY} = {where.value!r} from {where.source or 'no config'}")
    report.named, report.named_total = named_lines(repo, [f"{spec_dir}/", f"{adr_dir}/"])
    log(f"docs-location: {report.named_total} tracked line(s) name {spec_dir}/ or {adr_dir}/")
    return report


def render(r: Report) -> str:
    out = ["docs location (report only)"]
    if r.linked_worktree:
        out.append(f"checkout: a linked worktree; its main checkout is {r.main_checkout}")
    else:
        out.append("checkout: the main checkout")
    if not r.local:
        out.append(f"{KEY}: not set{' (empty in ' + r.source + ')' if r.source else ''}. Specs "
                   f"and ADRs are committed, under {r.spec_dir}/ and {r.adr_dir}/ at the repo root")
    else:
        out.append(f"{KEY}: {r.value!r}, from {r.source}")
    for line in r.overridden:
        out.append(f"  overridden: {line} (a more personal config wins)")
    for f in r.folders:
        state = ("ignored by git" + (f" ({f.ignored_by})" if f.ignored_by else "")
                 if f.ignored else "NOT ignored by git: a file written there would be committed"
                 if f.ignored is False else f"ignore state unknown ({f.ignored_by})")
        out.append(f"folder, {f.checkout}: {f.path}{'' if f.exists else ' (does not exist yet)'}"
                   f"; {state}; {'its own git repo' if f.own_repo else 'not a git repo of its own'}")
    if r.local:
        where = r.folders[-1].path
        out.append(f"specs go to {where}/{r.spec_dir}/, ADRs to {where}/{r.adr_dir}/")
        if r.linked_worktree:
            out.append("in a linked worktree, the main checkout's folder is the one used")
    out.append(f"tracked lines naming {r.spec_dir}/ or {r.adr_dir}/ today: {r.named_total}")
    out += [f"  {line}" for line in r.named[:SHOWN_LINES]]
    if r.named_total > SHOWN_LINES:
        out.append(f"  +{r.named_total - SHOWN_LINES} more")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="docs-location",
                                description="Report where docs.localDir puts specs and ADRs.")
    p.add_argument("--repo", help="repository root (default: nearest .git ancestor of cwd)")
    p.add_argument("--config", help="config file (read first, like identity)")
    p.add_argument("--json", action="store_true", help="print the report as JSON")
    p.add_argument("--log", help=f"run log path, or 'off' (default: ${LOG_ENV}, else "
                                 "~/.copilot/zethus/logs/docs-location.log)")
    args = p.parse_args(argv)
    log = RunLog(run_log_path(args.log, LOG_ENV, "docs-location.log"))
    try:
        repo = Path(args.repo).resolve() if args.repo else find_repo_root()
        if not repo.is_dir():
            raise UsageError(f"no such directory: {args.repo}")
        log(f"docs-location: start (report only), repo {repo.name}")
        report = build(repo, args.config, log)
        print(json.dumps(asdict(report), indent=2) if args.json else render(report))
        if log.error:
            print(f"docs-location: {log.error}", file=sys.stderr)
        log("docs-location: done, nothing written")
        return 0
    except UsageError as exc:
        log(f"docs-location: usage error: {exc}")
        print(f"docs-location: {exc}", file=sys.stderr)
        return 2
    finally:
        log.close()


if __name__ == "__main__":
    sys.exit(main())
