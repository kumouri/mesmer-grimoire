#!/usr/bin/env python3
"""Check that Markdown pointers resolve, and list docs a change may have made stale.

Three jobs, one pass over the repo's Markdown:

**1. Pointers must resolve (blocking).** Every relative link — ``[text](path)``, ``![img](path)``
and ``[ref]: path`` definitions — must name a file or directory that exists, *with that exact
case* (a link that works on a case-insensitive laptop and 404s on the Linux CI box and on GitHub
is still broken), and must not escape the repository. URLs, ``#anchors``, and links inside fenced
code blocks or inline code are not checked. ``--code-spans`` also checks backticked
``path/like/this.ext`` tokens; it is off by default because prose code spans are often example
paths, and a check that cries wolf gets switched off.

**A tracked doc never points at a file git ignores (blocking, in every mode).** A target that
exists but that ``git check-ignore`` reports is a finding: it exists only on this machine, so the
link breaks on every other clone and in CI. Under ``docs.localDir`` it reads "points into the local
docs folder". A target that is untracked but not ignored still passes: it is about to be committed
with the change. The rule is asked of a doc git itself doesn't ignore; a local doc linking to its
own ADRs is fine. When git can't answer (no git, not a work tree) the rule is skipped, and the
summary says so.

**Local docs: their own pointers, and leaks (``docs/local-docs.md``).** With ``docs.localDir`` set
(read by ``_common.docs_root``, most personal first), the default scan also walks that folder,
which the git listing never reaches, so a local spec's links to its ADRs and to repo files are
checked too. ``--local-leaks BASE`` (blocking) scans three things for a local doc's file name, its
id or the folder's path: the lines the branch adds in tracked files of any type (``git diff`` from
the merge-base with ``BASE``, so uncommitted edits count), the branch's commit messages
(``git log <merge-base>..HEAD``), and, with ``--body-file PATH``, a PR body before it is sent. An
id is the file name without ``.md``, and is matched on its own only when it has a hyphen (an ADR's
date-keyed id always does): a one-word slug such as ``retry`` is ordinary prose, so only
``retry.md`` or the folder's path names it. The ADR index, ``README.md``, is never a needle.
Without ``docs.localDir`` nothing is local, and ``--local-leaks`` says so and passes.

**2. Docs that describe changed code (report-only).** With ``--sync-base REF``, every entry in
the config's ``docSync.map`` (``{"doc": ..., "describes": [globs]}``) whose described paths
changed since the merge-base with ``REF``, but
whose doc did not, is listed as REVIEW. That is a prompt to re-read the doc, not proof it is wrong,
so it never changes the exit code. If ``REF`` can't be resolved the section says so — "no answer",
never a guess.

**The run log.** ``~/.copilot/zethus/logs/docs-pointer-check.log`` unless ``--log`` or
``$ZETHUS_DOCS_POINTER_LOG`` names another (``off`` turns it off): the common start line with the
mode, the file and pointer counts, the verdict's counts and ``exit <code> in <seconds>s``. No
finding's text, so no path outside the repo.

Exit codes: 0 every pointer resolves (and no leak) · 1 at least one broken pointer or leak ·
2 usage error (including a ``BASE`` with no merge-base, or a ``docs.localDir`` outside the repo).
"""
from __future__ import annotations

import argparse
import fnmatch
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import (  # noqa: E402
    DocsRoot, RunLog, UsageError, cfg, docs_root, find_repo_root, git, ignored_paths, load_config,
    logged, rel, run_log_path, scrubbed,
)

LOG_ENV = "ZETHUS_DOCS_POINTER_LOG"
LOG_NAME = "docs-pointer-check.log"

FENCE_RE = re.compile(r"^\s{0,3}(```|~~~)")
INLINE_CODE_RE = re.compile(r"(`+)(.+?)\1")
LINK_RE = re.compile(r"!?\[(?:[^\]\\]|\\.)*\]\(\s*<?([^)\s>]+)>?(?:\s+(?:\"[^\"]*\"|'[^']*'))?\s*\)")
REFDEF_RE = re.compile(r"^\s{0,3}\[[^\]]+\]:\s*<?(\S+?)>?(?:\s|$)")
SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.\-]*:")
CODE_PATH_RE = re.compile(r"^(?:\.{0,2}/)?[\w.\-]+(?:/[\w.\-]+)+/?(?::\d+(?:-\d+)?)?$")
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build"}
IGNORED_REASON = "points to a file git ignores, so it exists only on this machine"
LOCAL_REASON = "points into the local docs folder"
HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


@dataclass
class Finding:
    file: str
    line: int
    target: str
    reason: str


def markdown_files(repo: Path, explicit: list[str]) -> list[Path]:
    if explicit:
        files: list[Path] = []
        for item in explicit:
            path = (repo / item) if not Path(item).is_absolute() else Path(item)
            if path.is_dir():
                files.extend(sorted(p for p in path.rglob("*.md") if not SKIP_DIRS & set(p.parts)))
            elif path.is_file():
                files.append(path)
            else:
                raise UsageError(f"no such file or directory: {item}")
        return files
    proc = git(repo, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "*.md")
    if proc is not None and proc.returncode == 0:
        return sorted(repo / p for p in proc.stdout.split("\0") if p and (repo / p).is_file())
    return sorted(p for p in repo.rglob("*.md")
                  if not SKIP_DIRS & set(p.relative_to(repo).parts))


def exists_exact(path: Path, repo: Path) -> str | None:
    """``None`` when ``path`` exists inside ``repo`` with exact case; else the reason it doesn't."""
    # normpath, not resolve(): on a case-insensitive filesystem resolve() rewrites the path to the
    # on-disk case, which would hide exactly the mismatch this check exists to catch.
    root = Path(os.path.normpath(os.path.abspath(repo)))
    try:
        parts = Path(os.path.normpath(os.path.abspath(path))).relative_to(root).parts
    except ValueError:
        return "points outside the repository"
    current = root
    for part in parts:
        try:
            names = os.listdir(current)
        except OSError:
            return "does not exist"
        if part not in names:
            if part.lower() in (n.lower() for n in names):
                return "case mismatch (breaks on case-sensitive filesystems)"
            return "does not exist"
        current = current / part
    return None


def _target_path(raw: str, md_file: Path, repo: Path) -> Path | None:
    if SCHEME_RE.match(raw) or raw.startswith(("#", "//")) or "{{" in raw or "${" in raw:
        return None
    target = unquote(raw.split("#", 1)[0].split("?", 1)[0])
    if not target:
        return None
    return (repo / target.lstrip("/")) if target.startswith("/") else (md_file.parent / target)


def scan_file(md_file: Path, repo: Path, code_spans: bool,
              resolved: list[tuple[Finding, Path]] | None = None) -> tuple[list[Finding], int]:
    """Broken pointers in ``md_file``. Each pointer that does resolve is appended to ``resolved``
    (when given) with its target, for the ignored-target rule to ask git about."""
    findings: list[Finding] = []
    resolved = resolved if resolved is not None else []
    checked = 0
    in_fence = None
    shown = rel(md_file, repo)
    text = md_file.read_text(encoding="utf-8", errors="replace")
    for lineno, line in enumerate(text.splitlines(), 1):
        fence = FENCE_RE.match(line)
        if fence:
            marker = fence.group(1)
            if in_fence is None:
                in_fence = marker
            elif marker == in_fence:
                in_fence = None
            continue
        if in_fence:
            continue
        spans = [m.group(2).strip() for m in INLINE_CODE_RE.finditer(line)]
        prose = INLINE_CODE_RE.sub(" ", line)
        targets = [m.group(1) for m in LINK_RE.finditer(prose)]
        ref = REFDEF_RE.match(prose)
        if ref:
            targets.append(ref.group(1))
        for raw in targets:
            path = _target_path(raw, md_file, repo)
            if path is None:
                continue
            checked += 1
            reason = exists_exact(path, repo)
            if reason:
                findings.append(Finding(shown, lineno, raw, reason))
            else:
                resolved.append((Finding(shown, lineno, raw, ""), path))
        if code_spans:
            for span in spans:
                looks_like_file = "." in span.rsplit("/", 1)[-1] or span.endswith("/")
                if not CODE_PATH_RE.match(span) or not looks_like_file:
                    continue
                target = re.sub(r":\d+(?:-\d+)?$", "", span)
                checked += 1
                candidates = [repo / target.lstrip("/"), md_file.parent / target]
                hits = [c for c in candidates if not exists_exact(c, repo)]
                if not hits:
                    findings.append(Finding(shown, lineno, f"`{span}`", "code-span path does not exist"))
                else:
                    resolved.append((Finding(shown, lineno, f"`{span}`", ""), hits[0]))
    return findings, checked


def ignored_findings(resolved: list[tuple[Finding, Path]], sources: list[Path], repo: Path,
                     where: DocsRoot) -> list[Finding] | None:
    """The ignored-target rule over every resolved pointer, in one ``git check-ignore`` call.
    ``None`` when git can't answer. A pointer from a doc git ignores (a local doc) is not asked."""
    def key(path: Path) -> str | None:
        try:
            return Path(os.path.normpath(os.path.abspath(path))).relative_to(
                Path(os.path.normpath(os.path.abspath(repo)))).as_posix()
        except ValueError:
            return None
    by_file = {rel(src, repo): key(src) for src in sources}
    asked = sorted({k for k in (key(t) for _, t in resolved) if k} | {k for k in by_file.values() if k})
    ignored = ignored_paths(repo, asked)
    if ignored is None:
        return None
    local_root = key(where.root) if where.local else None
    out = []
    for f, target in resolved:
        tkey = key(target)
        if not tkey or tkey not in ignored or by_file.get(f.file) in ignored:
            continue
        under_local = local_root is not None and (tkey == local_root
                                                  or tkey.startswith(local_root + "/"))
        out.append(Finding(f.file, f.line, f.target, LOCAL_REASON if under_local else IGNORED_REASON))
    return out


def local_markdown(where: DocsRoot) -> list[Path]:
    """Every Markdown file under the local docs folder, which the git listing never reaches."""
    if not where.local or not where.root.is_dir():
        return []
    return sorted(p for p in where.root.rglob("*.md")
                  if not SKIP_DIRS & set(p.relative_to(where.root).parts))


@dataclass
class Needle:
    text: str
    doc: str               # the local doc it names, as shown, or the folder
    pattern: re.Pattern


def leak_needles(where: DocsRoot) -> list[Needle]:
    """What would name a local doc: each one's file name and hyphenated id, and the folder."""
    needles: dict[str, Needle] = {}

    def add(text: str, doc: str, tail: str) -> None:
        if text and text not in needles:
            needles[text] = Needle(text, doc, re.compile(
                r"(?<![\w-])" + re.escape(text) + tail))
    # The folder's path: not when it only starts a longer name (.copilot/zethus.config.json).
    add(where.value, where.show(where.root), r"(?![\w-]|\.\w)")
    for path in local_markdown(where):
        if path.name.lower() == "readme.md":
            continue
        shown = where.show(path)
        add(path.name, shown, r"(?![\w-])")
        if "-" in path.stem:
            add(path.stem, shown, r"(?![\w-])")
    return list(needles.values())


def _hits(text: str, needles: list[Needle]) -> list[Needle]:
    return [n for n in needles if n.pattern.search(text)]


def local_leaks(repo: Path, base: str, body_file: str | None,
                where: DocsRoot) -> tuple[list[str], str]:
    """``(leaks, how)``: each leak as one printable line. Raises :class:`UsageError` when the
    merge-base can't be found, because an unscanned branch is not a clean one."""
    mb = git(repo, "merge-base", base, "HEAD")
    if mb is None:
        raise UsageError("--local-leaks needs git, and git is not available")
    if mb.returncode != 0:
        raise UsageError(f"--local-leaks: could not resolve a merge-base with {base!r}")
    sha = mb.stdout.strip()
    needles = leak_needles(where)
    leaks: list[str] = []
    diff = git(repo, "diff", "--unified=0", "--no-color", "--no-ext-diff", "--no-renames", sha)
    if diff is None or diff.returncode != 0:
        raise UsageError(f"--local-leaks: git diff {sha[:10]} failed")
    name, line = "", 0
    for raw in diff.stdout.splitlines():
        if raw.startswith("+++ "):
            name = raw[4:].strip()
            name = name[2:] if name.startswith("b/") else name
            continue
        hunk = HUNK_RE.match(raw)
        if hunk:
            line = int(hunk.group(1))
            continue
        if raw.startswith("+") and name and name != "/dev/null":
            for n in _hits(raw[1:], needles):
                leaks.append(f"{name}:{line}: an added line names {n.text!r} (local: {n.doc})")
            line += 1
    log = git(repo, "log", "--format=%H%x00%B%x1e", f"{sha}..HEAD")
    if log is None or log.returncode != 0:
        raise UsageError(f"--local-leaks: git log {sha[:10]}..HEAD failed")
    for entry in log.stdout.split("\x1e"):
        commit, _, message = entry.strip("\n").partition("\x00")
        for n in _hits(message, needles):
            leaks.append(f"commit {commit[:10]}: its message names {n.text!r} (local: {n.doc})")
    if body_file:
        path = Path(body_file)
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise UsageError(f"--body-file {body_file}: {exc.strerror or exc}") from exc
        for lineno, body_line in enumerate(text.splitlines(), 1):
            for n in _hits(body_line, needles):
                leaks.append(f"body {path.name}:{lineno}: names {n.text!r} (local: {n.doc})")
    how = (f"merge-base {sha[:10]} with {base}; {len(needles)} name(s) of local docs looked for"
           + ("; and the PR body" if body_file else ""))
    return leaks, how


def changed_since(repo: Path, base: str) -> tuple[set[str] | None, str]:
    mb = git(repo, "merge-base", base, "HEAD")
    if mb is None:
        return None, "git is not available"
    if mb.returncode != 0:
        return None, f"could not resolve a merge-base with {base!r}"
    sha = mb.stdout.strip()
    diff = git(repo, "diff", "--name-only", sha)          # committed + staged + unstaged
    untracked = git(repo, "ls-files", "--others", "--exclude-standard")
    names = set()
    for proc in (diff, untracked):
        if proc is not None and proc.returncode == 0:
            names.update(ln.strip() for ln in proc.stdout.splitlines() if ln.strip())
    return names, f"merge-base {sha[:10]} with {base}"


def sync_report(config: dict, changed: set[str]) -> list[str]:
    lines = []
    for entry in cfg(config, "docSync.map", []) or []:
        if not isinstance(entry, dict) or "doc" not in entry:
            continue
        doc = str(entry["doc"])
        globs = [str(g) for g in entry.get("describes", []) or []]
        hits = sorted(f for f in changed if any(fnmatch.fnmatchcase(f, g) for g in globs))
        if not hits:
            continue
        if doc in changed:
            lines.append(f"UPDATED  {doc} (describes {len(hits)} changed path(s); it changed too)")
        else:
            shown = ", ".join(hits[:5]) + (f", +{len(hits) - 5} more" if len(hits) > 5 else "")
            lines.append(f"REVIEW   {doc} — describes changed: {shown}")
    return lines


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="docs-pointer-check",
                                description="Check Markdown pointers resolve; list docs to review.")
    p.add_argument("paths", nargs="*", help="files/dirs to scan (default: all Markdown in the repo)")
    p.add_argument("--repo", help="repository root (default: nearest .git ancestor of cwd)")
    p.add_argument("--config", help="config file")
    p.add_argument("--ignore", action="append", default=[], metavar="GLOB",
                   help="skip Markdown files matching this repo-relative glob (repeatable)")
    p.add_argument("--code-spans", action="store_true", help="also check backticked paths")
    p.add_argument("--sync-base", metavar="REF", help="report docSync.map docs whose code changed "
                                                      "since the merge-base with REF")
    p.add_argument("--local-leaks", metavar="BASE", help="fail if the branch's added lines, its "
                   "commit messages or --body-file name a local doc (docs.localDir)")
    p.add_argument("--body-file", metavar="PATH", help="with --local-leaks: also scan this PR body")
    p.add_argument("--log", help=f"run log path, or 'off' (default: ${LOG_ENV}, else "
                                 f"~/.copilot/zethus/logs/{LOG_NAME})")
    args = p.parse_args(argv)
    if args.body_file and not args.local_leaks:
        p.error("--body-file needs --local-leaks BASE")
    log = RunLog(run_log_path(args.log, LOG_ENV, LOG_NAME))
    mode = ",".join(m for m, on in (("paths", args.paths), ("code-spans", args.code_spans),
                                    ("sync-base", args.sync_base), ("local-leaks", args.local_leaks),
                                    ("body-file", args.body_file)) if on) or "default"
    return logged("docs-pointer-check", log, Path(args.repo) if args.repo else None,
                  lambda: _main(args, log), mode=mode)


def _main(args, log: RunLog) -> int:
    try:
        repo = Path(args.repo).resolve() if args.repo else find_repo_root()
        config, _ = load_config(repo, args.config)
        where = docs_root(repo, args.config)
        ignores = list(args.ignore) + list(cfg(config, "docs.pointerIgnore", []) or [])
        files = [f for f in markdown_files(repo, args.paths)
                 if not any(fnmatch.fnmatchcase(rel(f, repo), g) for g in ignores)]
        listed = set(files)
        local = [] if args.paths else [f for f in local_markdown(where) if f not in listed]
        findings: list[Finding] = []
        resolved: list[tuple[Finding, Path]] = []
        checked = 0
        for md in files:
            found, n = scan_file(md, repo, args.code_spans, resolved)
            findings.extend(found)
            checked += n
        for md in local:                       # pointers resolve from the folder's own checkout
            found, n = scan_file(md, where.checkout, args.code_spans)
            for f in found:
                f.file = where.show(md)
            findings.extend(found)
            checked += n
        ignored = ignored_findings(resolved, files, repo, where)
        findings.extend(ignored or [])
        log(f"  inputs: {len(files)} Markdown file(s), {len(local)} local, {checked} pointer(s)")
        for f in findings:
            print(f"{f.file}:{f.line}: broken pointer -> {f.target} ({f.reason})")
        print(f"{len(files) + len(local)} Markdown file(s), {checked} pointer(s) checked, "
              f"{len(findings)} broken")
        if ignored is None and resolved:
            print("ignored targets: not checked, git could not say which files it ignores")
        leaks: list[str] = []
        if args.local_leaks:
            print()
            if not where.local:
                print("local leaks: docs.localDir is not set, so no doc is local; nothing to check")
            else:
                leaks, how = local_leaks(repo, args.local_leaks, args.body_file, where)
                for line in leaks:
                    print(f"leak: {line}")
                print(f"local leaks ({how}): {len(leaks)}"
                      + (". Nothing committed or published may name a local doc: say what it "
                         "decided instead" if leaks else ""))
        if args.sync_base:
            changed, how = changed_since(repo, args.sync_base)
            print()
            if changed is None:
                print(f"docs sync: no answer — {how}")
            elif not cfg(config, "docSync.map"):
                print("docs sync: no docSync.map in config — nothing maps docs to code")
            else:
                report = sync_report(config, changed)
                print(f"docs sync ({how}, {len(changed)} changed path(s)) — report-only:")
                print("\n".join(report) if report else "no mapped doc describes a changed path")
        log(f"  verdict: {len(findings)} broken pointer(s), {len(leaks)} local leak(s)")
        return 1 if findings or leaks else 0
    except UsageError as exc:
        log(f"  usage error: {scrubbed(str(exc), Path(args.repo) if args.repo else Path.cwd())}")
        print(f"docs-pointer-check: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
