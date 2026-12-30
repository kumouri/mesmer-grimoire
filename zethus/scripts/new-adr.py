#!/usr/bin/env python3
"""Create a new Architecture Decision Record from ``templates/adr.md`` and index it.

    python .github/zethus/scripts/new-adr.py "Use the outbox pattern for order events"

writes ``docs/adr/2026-01-15-use-the-outbox-pattern-for-order-events.md`` and adds a row to
``docs/adr/README.md`` (created if missing).

**Why the id is date-keyed, not a counter.** ``ADR-0042`` style numbering collides the moment two
branches each add "the next" ADR; a ``YYYY-MM-DD-slug`` id cannot, so parallel work never
renumbers anything at merge time.

**Why an index row.** A decision made in chat, a meeting or a PR thread binds nothing until it is
written down somewhere tracked. The index is the one place a reader can see every decision, and
the row is created in the same step as the record so the two never disagree.

**What a repeated answer is.** ``--question-class`` names the kind of question this decision answers
(for example ``merge strategy``) and ``--option`` the option it chose (``merge commits``); both go on
the record. When the Mnemosyne package is installed they also go on the capture candidate, so the
same answer given in three ADRs is one standard candidate even where the wording differs, and
``--spec`` (a spec or ticket id; else a ticket key in the branch name, else the branch) says which
piece of work each answer belongs to: the same answer three times in one spec is still one context
(docs/lessons-capture-spec.md section 4.4). ``--config-key`` and ``--config-value`` name the config
key the answer maps to, so a standard can propose it as a default. None of the five is required.

**Who decided.** ``Deciders`` is the person Zethus works for, resolved by ``_identity.py`` (config
``identity.*``, then ``git config user.name``, then the forge account), unless ``--deciders`` names
someone else, as they write their name. The ``Recorded by`` row names the agent that wrote the
text, which is never a decider. If nobody can be resolved, or ``--deciders`` is a placeholder such
as ``TBD``, it writes nothing and exits 2: the agent asks the person and re-runs.

Config (optional; the first Zethus config found, see ``_common.py``): ``adr.dir`` (default ``docs/adr``),
``adr.template`` (default this kit's ``templates/adr.md``).

**Local docs.** With ``docs.localDir`` set (read most personal first, by ``_common.docs_root``),
``adr.dir`` and ``--dir`` are relative to that git-excluded folder, and the index goes with the
records; in a linked worktree the folder is the main checkout's (``docs/local-docs.md``). Before
writing, git is asked whether it ignores the record and the index: if not, nothing is written and
it exits 2, naming the exclude file and the line to add (``docs-location.py --exclude`` adds it).
The record is then not "somewhere tracked": in local mode the team's copy of the decision is the
PR body, which states it inline. The capture candidate's pointer is marked local,
``local:docs/adr/<id>.md`` (relative to the folder), so a lesson promoted to a shared store never
names a file other clones don't have. The folder is a git repo of its own, with no remote (made
so on first write if it isn't yet), and the record and its index row are committed there. Unset,
nothing changes.

**The run log.** ``~/.copilot/zethus/logs/new-adr.log`` unless ``$ZETHUS_NEW_ADR_LOG`` names
another (``off`` turns it off): the common start line (``_common.RunLog.start``), the id, the
identity resolution's steps and source (never its values), each step's milliseconds (identity, the
write, the capture candidate, the local docs commit), and ``exit <code> in <seconds>s``. Before
``docs/check-cost.md`` Phase 0 these lines went to ``identity.log``; ``check-cost.py`` reads both.

Exit codes: 0 created · 2 usage error (bad date, empty title, file already exists, nobody to name
as the decider, a local docs folder git doesn't ignore or that is outside the repo).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import (  # noqa: E402
    UsageError, DocsRoot, cfg, check_date, commit_local, docs_root, ensure_local_repo, fill,
    find_repo_root, load_config, read_template, rel, require_ignored, run_log_path, slugify, today,
    where_line, write_new,
)
from _identity import AGENT, RunLog, require  # noqa: E402

LOG_ENV = "ZETHUS_NEW_ADR_LOG"
LOG_NAME = "new-adr.log"

STATUSES = ("Proposed", "Accepted", "Rejected", "Deprecated", "Superseded")
INDEX_HEADER = (
    "# Architecture decision records\n\n"
    "One row per decision, newest last. Each record is the source of truth; this table is the\n"
    "index. Rows are added by `new-adr.py`; update a row when its record's status changes.\n\n"
    "| ID | Title | Status | Date |\n"
    "|---|---|---|---|\n"
)


def local_history(where, paths, message, log) -> list[str]:
    """Phase 3 of docs/local-docs.md: the local folder is its own git repo, and each write is a
    commit there. Returns the lines to print; none in committed mode."""
    made = ensure_local_repo(where, log)
    lines = [made] if made and not made.startswith("the local docs folder is already") else []
    done = commit_local(where, paths, message, log)
    return lines + ([done] if done else [])


def capture_pointer(where: DocsRoot, repo: Path, path: Path) -> str:
    """The record's pointer for Mnemosyne: repo-relative, or ``local:<path in the folder>``."""
    if not where.local:
        return rel(path, repo)
    return "local:" + Path(path).resolve().relative_to(where.root.resolve()).as_posix()


def _record_capture_candidate(repo: Path, adr_id: str, pointer: str, **decision: str | None) -> None:
    """Best-effort: record an S1 (ADR) lessons-capture candidate, if the ``mnemosyne`` package is
    installed. Zethus stays stdlib-only and fail-open — this does nothing when the package is
    absent (docs/lessons-capture-spec.md §4.7, channel 1). Pointers only, never the ADR text."""
    try:
        from mnemosyne import candidates as cap
    except Exception:
        return
    try:
        cap.record_adr(repo, adr_id, pointer, **decision)
    except Exception:
        pass


def _cell(text: str) -> str:
    return text.replace("|", "\\|")


def append_index(index: Path, adr_id: str, title: str, status: str, date: str) -> None:
    if not index.exists():
        index.parent.mkdir(parents=True, exist_ok=True)
        with open(index, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(INDEX_HEADER)
    existing = index.read_text(encoding="utf-8")
    row = f"| [{adr_id}]({adr_id}.md) | {_cell(title)} | {status} | {date} |\n"
    with open(index, "a", encoding="utf-8", newline="\n") as fh:
        if existing and not existing.endswith("\n"):
            fh.write("\n")
        fh.write(row)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="new-adr", description="Create a new ADR and index it.")
    p.add_argument("title", help="the decision, as a short title")
    p.add_argument("--status", default="Proposed", choices=STATUSES)
    p.add_argument("--date", help="YYYY-MM-DD (default: today)")
    p.add_argument("--dir", help="ADR directory (default: adr.dir or docs/adr; relative to "
                                 "docs.localDir when that is set)")
    p.add_argument("--template", help="template path (default: adr.template or the kit's adr.md)")
    p.add_argument("--deciders", help="who decided, as they write their names (default: the "
                                      "person Zethus works for, from identity.py)")
    p.add_argument("--question-class", help="the kind of question this answers, e.g. 'merge strategy'")
    p.add_argument("--option", help="the option this decision chose, e.g. 'merge commits'")
    p.add_argument("--spec", help="the spec or ticket this belongs to (default: a ticket key in the "
                                  "branch name, else the branch)")
    p.add_argument("--config-key", help="the config key the answer maps to, e.g. branchModel.maxBehind")
    p.add_argument("--config-value", help="that key's value, as JSON")
    p.add_argument("--no-index", action="store_true", help="don't add a row to <dir>/README.md")
    p.add_argument("--repo", help="repository root (default: nearest .git ancestor of cwd)")
    p.add_argument("--config", help="config file")
    args = p.parse_args(argv)
    log = RunLog(run_log_path(None, LOG_ENV, LOG_NAME))
    log.start("new-adr", Path(args.repo) if args.repo else None, status=args.status,
              deciders="given" if args.deciders is not None else "resolved",
              index="no" if args.no_index else "yes")
    code = 2
    try:
        code = _main(args, log)
        return code
    finally:
        log.exit("new-adr", code)
        log.close()


def _main(args, log: RunLog) -> int:
    try:
        repo = Path(args.repo).resolve() if args.repo else find_repo_root()
        config, _ = load_config(repo, args.config)
        title = args.title.strip()
        date = check_date(args.date) if args.date else today()
        adr_id = f"{date}-{slugify(title)}"
        where = docs_root(repo, args.config, log)
        adr_dir = where.adr_dir(config, args.dir)
        template = read_template("adr.md", args.template or cfg(config, "adr.template"), repo)
        path = adr_dir / f"{adr_id}.md"
        if path.exists():
            raise UsageError(f"refusing to overwrite existing file: {path.name}")
        require_ignored(where, path)
        if not args.no_index:
            require_ignored(where, adr_dir / "README.md")
        log(f"new-adr: {adr_id}{' (local, not tracked)' if where.local else ''}")
        with log.step("identity"):
            deciders, source = require(args.deciders, "who decided", repo, config=args.config,
                                       log=log)
        log(f"  identity: from {source}")
        with log.step("write"):
            write_new(path, fill(template, {
                "id": adr_id, "title": title, "date": date, "status": args.status,
                "deciders": deciders, "recordedBy": AGENT,
                "questionClass": (args.question_class or "").strip() or "—",
                "chosenOption": (args.option or "").strip() or "—",
            }))
            log(f"new-adr: wrote {where_line(where, path)}")
            if not args.no_index:
                append_index(adr_dir / "README.md", adr_id, title, args.status, date)
        with log.step("capture candidate"):
            _record_capture_candidate(repo, adr_id, capture_pointer(where, repo, path),
                                      spec=args.spec, question_class=args.question_class,
                                      option=args.option, config_key=args.config_key,
                                      config_value=args.config_value)
        print(f"created {where_line(where, path)}")
        print(f"deciders: {deciders} ({source})")
        if not args.no_index:
            print(f"indexed in {where_line(where, adr_dir / 'README.md')}")
        written = [path] + ([] if args.no_index else [adr_dir / "README.md"])
        lines: list[str] = []
        if where.local:
            with log.step("local docs commit"):
                lines = local_history(where, written, f"adr: {adr_id} ({args.status}), by new-adr",
                                      log)
        for line in lines:
            print(line)
        return 0
    except UsageError as exc:
        log(f"new-adr: usage error: {exc}")
        print(f"new-adr: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
