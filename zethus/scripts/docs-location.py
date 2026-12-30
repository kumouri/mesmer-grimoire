#!/usr/bin/env python3
"""Report where Zethus's specs and ADRs would live with ``docs.localDir``, and what that touches.

    python <kit root>/scripts/docs-location.py
    python <kit root>/scripts/docs-location.py --json

**Report only.** Phase 0 of [keep specs and ADRs local](../docs/local-docs.md): nothing else in the
kit reads ``docs.localDir`` yet, and this script writes nothing in the repo. It says:

- **Which checkout this is:** the main checkout, or a linked worktree and its main checkout. A
  linked worktree uses the main checkout's folder, so one store outlives every worktree.
- **The value and who set it.** ``docs.localDir`` is read from every config, most personal first,
  like ``identity`` (``_identity.identity_config_candidates``): ``--config``, ``$ZETHUS_CONFIG``,
  ``.copilot/zethus.config.json``, then, in a linked worktree only, the main checkout's untracked
  ``.copilot/zethus.config.json``, then ``~/.copilot/zethus/config.json``,
  ``.github/zethus.config.json`` and ``.claude/amphion.config.json``. The first file that sets the
  key wins; every other file that sets it is listed as overridden. Unset or ``""`` means specs
  and ADRs stay committed, under ``spec.dir`` and ``adr.dir`` at the repo root.
- **The folder** that value names, in this checkout and in the main checkout. A value that is
  absolute, or climbs out of the repo with ``..``, is reported as refused: the folder is always
  inside the repo.
- **Whether git ignores it** (``git check-ignore`` on a path inside it, so a folder that doesn't
  exist yet is answered too), with the exclude line that does it.
- **Whether it is a git repo of its own** (it holds ``.git``).
- **Where specs and ADRs would go** under it: ``spec.dir`` and ``adr.dir`` (default
  ``docs/specs`` and ``docs/adr``), read relative to the folder.
- **Every tracked line that names a spec or ADR path today** (``git grep`` for ``<spec.dir>/``
  and ``<adr.dir>/``): the pointers that would name a local doc once the docs move.

The run log is ``~/.copilot/zethus/logs/docs-location.log`` unless ``--log`` or
``$ZETHUS_DOCS_LOCATION_LOG`` names another; ``off`` turns it off. It records the checkout, each
config looked at (whether it sets the key, never anything else in it), the winner and the ignore
answer, one flushed line each.

Exit codes: 0 report printed · 2 usage error (no repo at ``--repo``, an unreadable ``--config``).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import (  # noqa: E402
    RunLog, UsageError, cfg, find_repo_root, git, load_config, rel, run_log_path,
)
from _identity import identity_config_candidates  # noqa: E402

LOG_ENV = "ZETHUS_DOCS_LOCATION_LOG"
KEY = "docs.localDir"
SHOWN_LINES = 50          # tracked lines listed before "+N more"


@dataclass
class Folder:
    checkout: str             # which checkout's folder: "this checkout" or "main checkout"
    path: str                 # as shown: repo-relative, or ~/-relative for another checkout
    exists: bool
    ignored: bool | None      # None: git could not say
    ignored_by: str           # the exclude line that ignores it, as `file:line:pattern`
    own_repo: bool


@dataclass
class Report:
    checkout: str
    linked_worktree: bool
    main_checkout: str
    value: str
    source: str
    overridden: list[str] = field(default_factory=list)
    refused: str = ""
    spec_dir: str = "docs/specs"
    adr_dir: str = "docs/adr"
    folders: list[Folder] = field(default_factory=list)
    named: list[str] = field(default_factory=list)
    named_total: int = 0

    @property
    def local(self) -> bool:
        return bool(self.value) and not self.refused


def main_checkout(repo: Path) -> Path | None:
    """The main checkout's root when ``repo`` is a linked worktree; else ``None``.

    A linked worktree's ``--git-dir`` is ``<common>/worktrees/<name>``, apart from
    ``--git-common-dir``. The main checkout is the common dir's parent when that dir is ``.git``;
    a bare or separate git dir has no main working tree to name, so that is ``None`` too.
    """
    proc = git(repo, "rev-parse", "--git-dir", "--git-common-dir")
    if proc is None or proc.returncode != 0:
        return None
    lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
    if len(lines) != 2:
        return None
    git_dir, common = ((Path(p) if Path(p).is_absolute() else repo / p).resolve() for p in lines)
    if git_dir == common or common.name != ".git":
        return None
    return common.parent


def config_candidates(repo: Path, explicit: str | None, main: Path | None) -> list[Path]:
    """``identity``'s order, most personal first, with the main checkout's untracked config
    after this checkout's own when this is a linked worktree."""
    paths = identity_config_candidates(repo, explicit)
    if main is not None:
        own = repo / ".copilot" / "zethus.config.json"
        at = paths.index(own) + 1 if own in paths else 0
        paths.insert(at, main / ".copilot" / "zethus.config.json")
    return paths


def read_value(repo: Path, explicit: str | None, main: Path | None,
               log: RunLog) -> tuple[str, str, list[str]]:
    """``(value, source, overridden)``. A file that can't be read is logged and skipped."""
    main_own = main / ".copilot" / "zethus.config.json" if main is not None else None

    def shown(path: Path) -> str:
        return f"main checkout {rel(path, main)}" if path == main_own else rel(path, repo)

    found: list[tuple[str, str]] = []
    for path in config_candidates(repo, explicit, main):
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            log(f"  config {shown(path)}: unreadable, skipped ({type(exc).__name__})")
            continue
        value = cfg(data, KEY) if isinstance(data, dict) else None
        if value is None:
            log(f"  config {shown(path)}: {KEY} not set")
            continue
        text = value.strip() if isinstance(value, str) else ""
        if not isinstance(value, str):
            log(f"  config {shown(path)}: {KEY} is not a string, ignored")
            continue
        log(f"  config {shown(path)}: {KEY} = {text!r}")
        found.append((text, shown(path)))
    if not found:
        return "", "", []
    value, source = found[0]
    return value, source, [f"{where} = {v!r}" for v, where in found[1:]]


def refusal(value: str) -> str:
    """Why ``value`` can't name a folder in the repo, or ``""`` when it can."""
    if not value:
        return ""
    posix = value.replace("\\", "/")
    if PurePosixPath(posix).is_absolute() or Path(value).is_absolute() or Path(value).drive:
        return "an absolute path; docs.localDir is a folder inside the repo"
    depth = 0
    for part in PurePosixPath(posix).parts:
        depth += -1 if part == ".." else (0 if part == "." else 1)
        if depth < 0:
            return "climbs out of the repo with '..'; docs.localDir is a folder inside the repo"
    return ""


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
    value, source, overridden = read_value(repo, explicit, main, log)
    spec_dir = str(cfg(config, "spec.dir", "docs/specs")).strip("/") or "docs/specs"
    adr_dir = str(cfg(config, "adr.dir", "docs/adr")).strip("/") or "docs/adr"
    report = Report(checkout=repo.name,
                    linked_worktree=main is not None,
                    main_checkout=rel(main, repo) if main else "",
                    value=value, source=source, overridden=overridden,
                    refused=refusal(value), spec_dir=spec_dir, adr_dir=adr_dir)
    if report.local:
        report.folders.append(folder(repo, value, "this checkout", repo))
        if main is not None:
            report.folders.append(folder(main, value, "main checkout", repo))
    log(f"docs-location: {KEY} = {value!r} from {source or 'no config'}"
        + (f"; refused: {report.refused}" if report.refused else "")
        + "".join(f"; {f.checkout} {f.path}: ignored={f.ignored} own_repo={f.own_repo}"
                  for f in report.folders))
    report.named, report.named_total = named_lines(repo, [f"{spec_dir}/", f"{adr_dir}/"])
    log(f"docs-location: {report.named_total} tracked line(s) name {spec_dir}/ or {adr_dir}/")
    return report


def render(r: Report) -> str:
    out = ["docs location (report only: nothing else reads docs.localDir yet)"]
    if r.linked_worktree:
        out.append(f"checkout: a linked worktree; its main checkout is {r.main_checkout}")
    else:
        out.append("checkout: the main checkout")
    if not r.value:
        out.append(f"{KEY}: not set. Specs and ADRs are committed, under {r.spec_dir}/ and "
                   f"{r.adr_dir}/ at the repo root")
    else:
        out.append(f"{KEY}: {r.value!r}, from {r.source}")
        for line in r.overridden:
            out.append(f"  overridden: {line} (a more personal config wins)")
        if r.refused:
            out.append(f"  refused: {r.refused}. Specs and ADRs would stay committed")
    for f in r.folders:
        state = ("ignored by git" + (f" ({f.ignored_by})" if f.ignored_by else "")
                 if f.ignored else "NOT ignored by git: a file written there would be committed"
                 if f.ignored is False else f"ignore state unknown ({f.ignored_by})")
        out.append(f"folder, {f.checkout}: {f.path}{'' if f.exists else ' (does not exist yet)'}"
                   f"; {state}; {'its own git repo' if f.own_repo else 'not a git repo of its own'}")
    if r.local:
        where = r.folders[-1].path
        out.append(f"specs would go to {where}/{r.spec_dir}/, ADRs to {where}/{r.adr_dir}/")
        if r.linked_worktree:
            out.append("in a linked worktree, the main checkout's folder is the one used")
    out.append(f"tracked lines naming {r.spec_dir}/ or {r.adr_dir}/ today: {r.named_total}")
    out += [f"  {line}" for line in r.named[:SHOWN_LINES]]
    if r.named_total > SHOWN_LINES:
        out.append(f"  +{r.named_total - SHOWN_LINES} more")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="docs-location",
                                description="Report where docs.localDir would put specs and ADRs.")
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
        if args.json:
            data = asdict(report)
            data["local"] = report.local
            print(json.dumps(data, indent=2))
        else:
            print(render(report))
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
