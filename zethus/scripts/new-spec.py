#!/usr/bin/env python3
"""Create a new spec from the full or minimum template.

    python .github/zethus/scripts/new-spec.py full "Retry failed webhook deliveries"
    python .github/zethus/scripts/new-spec.py minimum "Trim the audit log" --owner "Payments team"

writes ``docs/specs/<slug>.md`` with status ``DRAFT``.

**Who.** ``Owner`` (who signs it off) and ``Requested by`` default to the person Zethus works for,
resolved by ``_identity.py`` (config ``identity.*``, then ``git config user.name``, then the forge
account); ``--owner`` and ``--requester`` name someone else, as they write their name. ``Written
by`` names the agent, which is never the owner or the approver, and ``Signed off`` reads
``not yet`` until a person signs it off. If nobody can be resolved, or a flag is a placeholder such
as ``TBD``, it writes nothing and exits 2: the agent asks the person and re-runs.

**Full or minimum?** Use ``minimum`` when the change is one PR, the facts fit in a short table, and
there is at most one open decision. Use ``full`` when there is more than one phase, a measurement
behind the ask, or anything a reviewer will want to argue with. When in doubt, start minimum —
the minimum template's headings are a strict subset of the full one's, so promoting it later is
additive, never a rewrite.

Config (optional; the first Zethus config found, see ``_common.py``): ``spec.dir`` (default ``docs/specs``),
``spec.templates.full`` / ``spec.templates.minimum`` (default this kit's templates).

**Local docs.** With ``docs.localDir`` set (read most personal first, by ``_common.docs_root``),
``spec.dir`` and ``--dir`` are relative to that git-excluded folder, not the repo root, and in a
linked worktree the folder is the main checkout's (``docs/local-docs.md``). Before writing, git is
asked whether it ignores the file: if not, nothing is written and it exits 2, naming the exclude
file and the line to add (``docs-location.py --exclude`` adds it). The output then reads
``created .copilot/zethus/docs/specs/<slug>.md (local, not tracked)``. The folder is a git repo of
its own, with no remote (made so on first write if it isn't yet), and the new spec is committed
there, so local docs keep history and survive ``git clean -fdx``. Unset, nothing changes.

Exit codes: 0 created · 2 usage error (bad kind or date, empty title, file already exists, nobody
to name as the owner, a local docs folder git doesn't ignore or that is outside the repo).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import (  # noqa: E402
    UsageError, cfg, check_date, commit_local, docs_root, ensure_local_repo, fill, find_repo_root,
    load_config, read_template, require_ignored, slugify, today, where_line, write_new,
)
from _identity import AGENT, RunLog, log_path, require  # noqa: E402

KINDS = {"full": "spec-full.md", "minimum": "spec-minimum.md"}


def local_history(where, paths, message, log) -> list[str]:
    """Phase 3 of docs/local-docs.md: the local folder is its own git repo, and each write is a
    commit there. Returns the lines to print; none in committed mode."""
    made = ensure_local_repo(where, log)
    lines = [made] if made and not made.startswith("the local docs folder is already") else []
    done = commit_local(where, paths, message, log)
    return lines + ([done] if done else [])


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="new-spec", description="Create a new spec from a template.")
    p.add_argument("kind", choices=sorted(KINDS), help="which template")
    p.add_argument("title", help="what the spec is for, as a short title")
    p.add_argument("--owner", help="who signs the spec off, as they write it (default: the "
                                   "person Zethus works for, from identity.py)")
    p.add_argument("--requester", help="who asked for it, as they write it (default: as --owner "
                                       "would resolve)")
    p.add_argument("--date", help="YYYY-MM-DD (default: today)")
    p.add_argument("--dir", help="spec directory (default: spec.dir or docs/specs; relative to "
                                 "docs.localDir when that is set)")
    p.add_argument("--template", help="template path (overrides the kind's default)")
    p.add_argument("--repo", help="repository root (default: nearest .git ancestor of cwd)")
    p.add_argument("--config", help="config file")
    args = p.parse_args(argv)
    log = RunLog(log_path())
    try:
        repo = Path(args.repo).resolve() if args.repo else find_repo_root()
        config, _ = load_config(repo, args.config)
        title = args.title.strip()
        date = check_date(args.date) if args.date else today()
        where = docs_root(repo, args.config, log)
        spec_dir = where.spec_dir(config, args.dir)
        override = args.template or cfg(config, f"spec.templates.{args.kind}")
        template = read_template(KINDS[args.kind], override, repo)
        path = spec_dir / f"{slugify(title)}.md"
        if path.exists():
            raise UsageError(f"refusing to overwrite existing file: {path.name}")
        require_ignored(where, path)
        log(f"new-spec: {where_line(where, path)} ({args.kind})")
        owner, owner_from = require(args.owner, "who owns this spec", repo, config=args.config,
                                    log=log)
        if args.requester is None and args.owner is None:
            requester, requester_from = owner, owner_from
        else:
            requester, requester_from = require(args.requester, "who asked for it", repo,
                                                config=args.config, log=log)
        write_new(path, fill(template, {
            "title": title, "date": date, "owner": owner, "requester": requester,
            "writtenBy": AGENT, "signedOff": "not yet", "status": "DRAFT",
        }))
        log(f"new-spec: wrote {where_line(where, path)}")
        print(f"created {where_line(where, path)} ({args.kind}, DRAFT)")
        print(f"owner: {owner} ({owner_from}); requested by: {requester} ({requester_from})")
        for line in local_history(where, [path], f"spec: {path.stem} ({args.kind}, DRAFT), by new-spec",
                                  log):
            print(line)
        return 0
    except UsageError as exc:
        log(f"new-spec: usage error: {exc}")
        print(f"new-spec: {exc}", file=sys.stderr)
        return 2
    finally:
        log.close()


if __name__ == "__main__":
    sys.exit(main())
