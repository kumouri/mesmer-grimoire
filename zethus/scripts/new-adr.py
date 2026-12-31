#!/usr/bin/env python3
"""Create a new Architecture Decision Record from ``templates/adr.md`` and index it.

    python .github/zethus/scripts/new-adr.py "Use the outbox pattern for order events" \\
        --body-file <scratch>/adr-body.md --source "spec §4, question 2" \\
        --enforced-where "scripts/outbox.py publish()"

writes ``docs/adr/2026-01-15-use-the-outbox-pattern-for-order-events.md``, whole, and adds a row to
``docs/adr/README.md`` (created if missing).

**One call, whole, never edited afterwards** (``docs/check-cost.md`` §4, Phase 4). With
``--body-file`` the agent composes every section from *Decision* to *Revisit when* in one scratch
file, outside the repo, made with one create (or ``-`` for stdin), and the header rows the
template used to leave for it come from flags: ``--source`` and ``--enforced-where``, beside
``--deciders``, ``--status``, ``--question-class`` and ``--option``. The template's note to the
author is dropped, since nobody edits the file to delete it. Without ``--body-file`` it writes the
template with only the header filled, as before; the write-adr skill no longer uses that form.

**Validated before anything is written.** The body must have every ``##`` heading of the template
in the template's order, once each, and start at the first one. No section may be empty or still
hold a line of the template's guidance text or an unfilled ``…`` cell. The options table has
exactly one row marked ``**Chosen**``. No ``{{…}}`` placeholder is left. ``--source`` and
``--enforced-where`` are given and are not stand-ins. Each failure is a problem with a fixed code
(``PROBLEMS``); every problem is named at once, and the run exits 2 having written nothing, so the
ADR path stays free and the fix is to re-create the body file whole and run the same command.

**Never a half-written file.** The record is written to a temporary file beside it, then moved
into place only if its name is still free (no rename over an existing ADR, ever). The index and,
for ``--supersedes``, the old record are replaced whole the same way. The index row, then the
capture candidate, follow the record in that order. A failure before the record is in place
leaves no ADR file and exits 1; a failure after says which step failed, and the record on disk is
whole.

**A superseding ADR in the same call.** ``--supersedes <id>`` names an ADR in the same directory.
The new record's *Supersedes* row links it; the old record's *Superseded by* row links the new one
and its *Status* row becomes ``Superseded``, with no other byte of it changed; its index row's
status changes too. An id that doesn't exist, or a record already superseded, is a problem like any
other, found before anything is written.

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
so on first write if it isn't yet), and the record, its index row and a superseded record are
committed there. Unset, nothing changes.

**The run log.** ``~/.copilot/zethus/logs/new-adr.log`` unless ``$ZETHUS_NEW_ADR_LOG`` names
another (``off`` turns it off): the common start line (``_common.RunLog.start``) with ``body=``
(``file``, ``stdin`` or ``none``) and ``supersedes=``, the id, the identity resolution's steps and
source (never its values), each step's milliseconds (identity, the write, the capture candidate,
the local docs commit), a refusal's problem codes (``new-adr: refused: <codes>``, never the
body's text), and ``exit <code> in <seconds>s``. Before ``docs/check-cost.md`` Phase 0 these lines
went to ``identity.log``; ``check-cost.py`` reads both.

Exit codes: 0 created · 1 a write failed (nothing written, or the record whole and the step that
failed named) · 2 usage error or refused body (bad date, empty title, file already exists, nobody
to name as the decider, a body that fails validation, a local docs folder git doesn't ignore or
that is outside the repo).
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import (  # noqa: E402
    UsageError, DocsRoot, cfg, check_date, commit_local, docs_root, ensure_local_repo, fill,
    find_repo_root, load_config, read_template, rel, require_ignored, run_log_path, slugify, today,
    where_line,
)
from _identity import AGENT, RunLog, is_placeholder, require  # noqa: E402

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

# A refused body's problems, by fixed code: the code goes in the log, so check-cost.py can count
# refusals by the problem named without any of the body's text leaving it.
PROBLEMS = {
    "text-before-heading": "text before the first heading",
    "missing-heading": "a heading of the template is missing",
    "duplicate-heading": "a heading appears more than once",
    "heading-order": "the headings are not in the template's order",
    "empty-section": "a section is empty",
    "guidance-left": "a section still holds the template's guidance text",
    "unfilled-cell": "a table cell is still `…`",
    "chosen-count": "the options table does not have exactly one **Chosen** row",
    "placeholder": "a {{…}} placeholder is left",
    "no-source": "--source is missing or a stand-in",
    "no-enforced-where": "--enforced-where is missing or a stand-in",
    "template-row": "the template has no row for a flag's value",
    "supersedes": "--supersedes names no ADR that can be superseded",
}
CHOSEN = "**Chosen**"
NOTE_END = "Delete this note."
PLACEHOLDER_RE = re.compile(r"\{\{[^{}]*\}\}")
FENCE_RE = re.compile(r"^\s*(```|~~~)")
SEPARATOR_RE = re.compile(r"^\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")
ADR_ID_RE = re.compile(r"^\d{4}-\d{2}-\d{2}-[a-z0-9][a-z0-9-]*$")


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


def index_row(adr_id: str, title: str, status: str, date: str) -> str:
    return f"| [{adr_id}]({adr_id}.md) | {_cell(title)} | {status} | {date} |\n"


def index_text(index: Path, row: str, superseded: str | None = None) -> tuple[str, bool]:
    """The whole index with ``row`` appended and, with ``superseded``, that id's row set to
    ``Superseded``; and whether that row was found. Nothing is written here."""
    existing = INDEX_HEADER
    if index.exists():
        with open(index, encoding="utf-8", newline="") as fh:
            existing = fh.read()
    found = False
    if superseded:
        lines = existing.splitlines(keepends=True)
        link = f"[{superseded}]({superseded}.md)"
        for i, line in enumerate(lines):
            body = line.rstrip("\r\n")
            if link not in body or not body.lstrip().startswith("|"):
                continue
            cells = re.split(r"(?<!\\)\|", body)
            if len(cells) >= 5:
                cells[-3] = " Superseded "
                lines[i] = "|".join(cells) + line[len(body):]
                found = True
                break
        existing = "".join(lines)
    if existing and not existing.endswith("\n"):
        existing += "\n"
    return existing + row, found


def append_index(index: Path, adr_id: str, title: str, status: str, date: str) -> None:
    """Add one row, replacing the index whole (kept for callers that add a row on its own)."""
    text, _ = index_text(index, index_row(adr_id, title, status, date))
    replace_whole(index, text)


# --------------------------------------------------------------------------- whole-file writes


def _emit(fh, text: str) -> None:
    """The one write of a temporary file's text (a seam for the crash tests)."""
    fh.write(text)


def _write_temp(target: Path, text: str) -> Path:
    """``text`` in a new temporary file beside ``target``; removed again if writing it fails."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    tmp = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            _emit(fh, text)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return tmp


def place_new(target: Path, text: str) -> None:
    """Write ``target`` whole, only if its name is free: never a partial file, never a rename over
    an existing one. Raises :class:`FileExistsError` when the name was taken meanwhile."""
    tmp = _write_temp(target, text)
    try:
        if os.name == "nt":
            os.rename(tmp, target)              # Windows refuses to rename over a file
            return
        try:
            os.link(tmp, target)                # atomic, and fails if the name is taken
        except FileExistsError:
            raise
        except OSError:                         # a filesystem without hard links
            if target.exists():
                raise FileExistsError(str(target)) from None
            os.rename(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def replace_whole(target: Path, text: str) -> None:
    """Replace ``target`` (or create it) with ``text`` in one rename: a reader sees the old file or
    the new one, never half of either."""
    tmp = _write_temp(target, text)
    try:
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


# --------------------------------------------------------------------------- the body


def _lines_outside_fences(text: str):
    """(index, line) for each line not inside a fenced code block."""
    fenced = False
    for i, line in enumerate(text.split("\n")):
        if FENCE_RE.match(line):
            fenced = not fenced
            continue
        if not fenced:
            yield i, line


def sections(text: str) -> tuple[str, list[tuple[str, str]]]:
    """``text`` split at its ``## `` headings: what precedes the first, and (heading, content)."""
    lines = text.split("\n")
    starts = [(i, line[3:].strip()) for i, line in _lines_outside_fences(text)
              if line.startswith("## ")]
    if not starts:
        return text, []
    pre = "\n".join(lines[:starts[0][0]])
    out = []
    for n, (i, heading) in enumerate(starts):
        end = starts[n + 1][0] if n + 1 < len(starts) else len(lines)
        out.append((heading, "\n".join(lines[i + 1:end])))
    return pre, out


def _norm(line: str) -> str:
    return " ".join(line.split())


def _guidance(content: str) -> set[str]:
    """A template section's lines that are guidance, not structure: what a filled section must no
    longer contain. A table's header and separator rows are structure, and are kept."""
    lines = [ln for ln in content.split("\n") if ln.strip()]
    out = set()
    for i, line in enumerate(lines):
        if SEPARATOR_RE.match(line):
            continue
        if line.lstrip().startswith("|") and i + 1 < len(lines) and SEPARATOR_RE.match(lines[i + 1]):
            continue                            # a table header
        out.add(_norm(line))
    return out


def _table_rows(content: str) -> list[list[str]]:
    """The cells of every table body row in ``content`` (header and separator rows left out)."""
    rows, lines = [], content.split("\n")
    for i, line in enumerate(lines):
        if not line.lstrip().startswith("|") or SEPARATOR_RE.match(line):
            continue
        if i + 1 < len(lines) and SEPARATOR_RE.match(lines[i + 1]):
            continue
        cells = [c.strip() for c in re.split(r"(?<!\\)\|", line.strip())]
        rows.append(cells[1:-1] if len(cells) > 2 else cells)
    return rows


def body_problems(body: str, template: str) -> list[tuple[str, str]]:
    """Every way ``body`` falls short of the template's sections, as (code, message). Empty when
    the body can be written as it is."""
    _, wanted = sections(template)
    heads = [h for h, _ in wanted]
    pre, got = sections(body)
    problems: list[tuple[str, str]] = []
    if pre.strip():
        problems.append(("text-before-heading",
                         f"the body has text before `## {heads[0] if heads else '…'}`: it starts at "
                         "the first section, and the title and header rows come from flags"))
    names = [h for h, _ in got]
    for h in heads:
        if h not in names:
            problems.append(("missing-heading", f"missing heading `## {h}`"))
        elif names.count(h) > 1:
            problems.append(("duplicate-heading", f"`## {h}` appears {names.count(h)} times"))
    present = [h for h in names if h in heads]
    if len(set(present)) == len(present) and present != [h for h in heads if h in present]:
        problems.append(("heading-order", "the headings are out of order; the template's order is "
                         + ", ".join(f"`## {h}`" for h in heads)))
    template_content = dict(wanted)
    for heading, content in got:
        if heading not in template_content:
            continue
        if not content.strip():
            problems.append(("empty-section", f"section `## {heading}` is empty"))
            continue
        guidance = _guidance(template_content[heading])
        if any(_norm(ln) in guidance for ln in content.split("\n") if ln.strip()):
            problems.append(("guidance-left",
                             f"section `## {heading}` still holds the template's guidance text"))
        elif any(c in ("…", "...") for row in _table_rows(content) for c in row):
            problems.append(("unfilled-cell", f"section `## {heading}` has a table cell still `…`"))
    chosen_section = next((h for h, c in wanted if CHOSEN in c), None)
    if chosen_section and chosen_section in names:
        content = dict(got)[chosen_section]
        count = sum(1 for row in _table_rows(content) if any(CHOSEN in c for c in row))
        if count != 1:
            problems.append(("chosen-count", f"`## {chosen_section}` has {count} rows marked "
                             f"{CHOSEN}; exactly one must be"))
    left = sorted(set(PLACEHOLDER_RE.findall(body)))
    if left:
        problems.append(("placeholder", "placeholder left in the body: " + ", ".join(left)))
    return problems


def read_body(value: str) -> str:
    """The body file's text (``-``: stdin), as UTF-8 with LF newlines and no BOM."""
    try:
        raw = sys.stdin.buffer.read() if value == "-" else Path(value).expanduser().read_bytes()
    except OSError as exc:
        raise UsageError(f"--body-file {Path(value).name}: {exc.strerror or exc}") from exc
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise UsageError(f"--body-file {'(stdin)' if value == '-' else Path(value).name}: not "
                         "UTF-8 text") from exc
    return text.replace("\r\n", "\n").replace("\r", "\n")


ROW_RE = r"^(\|[ \t]*{field}[ \t]*\|)[^\r\n]*(?=\r?$)"


def has_row(text: str, field: str) -> bool:
    return re.search(ROW_RE.format(field=re.escape(field)), text, re.M) is not None


def set_row(text: str, field: str, value: str) -> str:
    """The first ``| <field> | … |`` row's value set to ``value``; nothing else changes."""
    pattern = re.compile(ROW_RE.format(field=re.escape(field)), re.M)
    return pattern.sub(lambda m: f"{m.group(1)} {_cell(value)} |", text, count=1)


def row_value(text: str, field: str) -> str | None:
    m = re.search(r"^\|[ \t]*" + re.escape(field) + r"[ \t]*\|([^\r\n]*)\|[ \t]*\r?$", text, re.M)
    return m.group(1).strip() if m else None


def drop_note(header: str) -> str:
    """The header without the template's blockquote note to the author, which ends "Delete this
    note.": a record written whole has nobody to delete it."""
    blocks = re.split(r"(\n[ \t]*\n)", header)
    kept = [b for b in blocks if not (b.lstrip().startswith(">") and NOTE_END in b)]
    return re.sub(r"\n{3,}", "\n\n", "".join(kept))


def one_line(value: str | None) -> str:
    return " ".join((value or "").split())


def compose(template: str, body: str) -> str:
    """The template's header (everything before its first ``##``) and the body, whole."""
    pre, _ = sections(template)
    return drop_note(pre).rstrip("\n") + "\n\n" + body.strip("\n") + "\n"


# --------------------------------------------------------------------------- main


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="new-adr", description="Create a new ADR and index it.")
    p.add_argument("title", help="the decision, as a short title")
    p.add_argument("--body-file", metavar="MD",
                   help="every section from Decision to Revisit when, composed whole in one new "
                        "scratch file outside the repo ('-' for stdin); validated before anything "
                        "is written")
    p.add_argument("--source", help="where this was decided: the spec section, ticket, PR or "
                                    "meeting (required with --body-file)")
    p.add_argument("--enforced-where", help="what enforces it: a file and symbol, a CI check, a "
                                            "branch rule, or 'convention only' (required with "
                                            "--body-file)")
    p.add_argument("--supersedes", metavar="ID", help="the id of the ADR this one replaces; its "
                                                      "status and Superseded by are set in the same "
                                                      "call")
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
    body_kind = "none" if args.body_file is None else ("stdin" if args.body_file == "-" else "file")
    log.start("new-adr", Path(args.repo) if args.repo else None, status=args.status,
              deciders="given" if args.deciders is not None else "resolved",
              index="no" if args.no_index else "yes", body=body_kind,
              supersedes="yes" if args.supersedes else "no")
    code = 2
    try:
        code = _main(args, log)
        return code
    finally:
        log.exit("new-adr", code)
        log.close()


def _supersede_problems(old: Path, old_id: str, new_id: str) -> tuple[list[tuple[str, str]], str]:
    """Why ``old`` can't be superseded, and its text when it can (read with its own newlines)."""
    if old_id == new_id:
        return [("supersedes", "--supersedes names this ADR itself")], ""
    if not ADR_ID_RE.match(old_id):
        return [("supersedes", f"--supersedes {old_id!r} is not an ADR id (YYYY-MM-DD-slug)")], ""
    if not old.is_file():
        return [("supersedes", f"--supersedes {old_id}: no such ADR ({old.name} is not in the "
                               "ADR directory)")], ""
    with open(old, encoding="utf-8", newline="") as fh:
        text = fh.read()
    problems = []
    for field in ("Status", "Superseded by"):
        if not has_row(text, field):
            problems.append(("supersedes", f"--supersedes {old_id}: it has no `{field}` row to set"))
    by = row_value(text, "Superseded by")
    if by not in (None, "", "—", "-"):
        problems.append(("supersedes", f"--supersedes {old_id}: it is already superseded by {by}"))
    elif (row_value(text, "Status") or "").lower() == "superseded":
        problems.append(("supersedes", f"--supersedes {old_id}: its status is already Superseded"))
    return problems, text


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
        index = adr_dir / "README.md"
        if path.exists():
            raise UsageError(f"refusing to overwrite existing file: {path.name}")
        require_ignored(where, path)
        if not args.no_index:
            require_ignored(where, index)
        log(f"new-adr: {adr_id}{' (local, not tracked)' if where.local else ''}")

        source, enforced = one_line(args.source), one_line(args.enforced_where)
        old_id = (args.supersedes or "").strip().removesuffix(".md") or None
        old = adr_dir / f"{old_id}.md" if old_id else None
        problems: list[tuple[str, str]] = []
        body = None
        if args.body_file is not None:
            body = read_body(args.body_file)
            problems += body_problems(body, template)
            if is_placeholder(source):
                problems.append(("no-source", "--source is missing: name the spec section, "
                                 "ticket, PR or meeting where this was decided"))
            if is_placeholder(enforced):
                problems.append(("no-enforced-where", "--enforced-where is missing: name a file "
                                 "and symbol, a CI check or a branch rule, or write "
                                 "\"convention only\""))
        rows = [("Source", source), ("Enforced where", enforced),
                ("Supersedes", f"[{old_id}]({old_id}.md)" if old_id else "")]
        for field, value in rows:
            if value and not has_row(template, field):
                problems.append(("template-row", f"the template has no `{field}` row for its "
                                                 "flag's value"))
        old_text = ""
        if old is not None:
            found, old_text = _supersede_problems(old, old_id, adr_id)
            problems += found
            if not found:
                require_ignored(where, old)
        if problems:
            return refuse(problems, log)

        with log.step("identity"):
            deciders, source_of = require(args.deciders, "who decided", repo, config=args.config,
                                          log=log)
        log(f"  identity: from {source_of}")
        text = fill(template if body is None else compose(template, body), {
            "id": adr_id, "title": title, "date": date, "status": args.status,
            "deciders": deciders, "recordedBy": AGENT,
            "questionClass": (args.question_class or "").strip() or "—",
            "chosenOption": (args.option or "").strip() or "—",
        })
        for field, value in rows:
            if value:
                text = set_row(text, field, value)
        if body is not None:
            left = sorted(set(PLACEHOLDER_RE.findall(text)))
            if left:          # a custom template's own placeholder, which no flag fills
                return refuse([("placeholder", "placeholder the template leaves and no flag "
                                               "fills: " + ", ".join(left))], log)
        return _write(args, log, where, repo, adr_dir, path, index, text, adr_id, title, date,
                      deciders, source_of, old, old_id, old_text)
    except UsageError as exc:
        log(f"new-adr: usage error: {exc}")
        print(f"new-adr: {exc}", file=sys.stderr)
        return 2


def refuse(problems: list[tuple[str, str]], log: RunLog) -> int:
    codes = sorted({code for code, _ in problems})
    log(f"new-adr: refused: {', '.join(codes)}")
    lines = [f"new-adr: refused, and nothing was written ({len(problems)} problem"
             f"{'' if len(problems) == 1 else 's'}):"]
    lines += [f"  - {message}" for _, message in problems]
    lines.append("Re-create the body file whole with these fixed (one new file, not an edit), then "
                 "run the same command again. The ADR path is still free.")
    print("\n".join(lines), file=sys.stderr)
    return 2


def _write(args, log, where, repo, adr_dir, path, index, text, adr_id, title, date, deciders,
           source_of, old, old_id, old_text) -> int:
    step = "the record"
    try:
        with log.step("write"):
            try:
                place_new(path, text)
            except FileExistsError:
                raise UsageError(f"refusing to overwrite existing file: {path.name}") from None
            log(f"new-adr: wrote {where_line(where, path)}")
            if old is not None:
                step = f"marking {old_id} superseded"
                new_old = set_row(set_row(old_text, "Superseded by", f"[{adr_id}]({adr_id}.md)"),
                                  "Status", "Superseded")
                replace_whole(old, new_old)
                log(f"new-adr: superseded {where_line(where, old)}")
            found = False
            if not args.no_index:
                step = "the index row"
                new_index, found = index_text(index, index_row(adr_id, title, args.status, date),
                                              old_id)
                replace_whole(index, new_index)
    except UsageError:
        raise
    except Exception as exc:
        log(f"new-adr: write failed at {step}: {type(exc).__name__}")
        if step == "the record":
            print(f"new-adr: could not write the record ({type(exc).__name__}: {exc}). Nothing was "
                  "written, so run the same command again.", file=sys.stderr)
        else:
            print(f"new-adr: {where_line(where, path)} is written whole, but {step} failed "
                  f"({type(exc).__name__}: {exc}). Don't re-run: finish that one step, and nothing "
                  "else.", file=sys.stderr)
        return 1
    with log.step("capture candidate"):
        _record_capture_candidate(repo, adr_id, capture_pointer(where, repo, path),
                                  spec=args.spec, question_class=args.question_class,
                                  option=args.option, config_key=args.config_key,
                                  config_value=args.config_value)
    print(f"created {where_line(where, path)}")
    print(f"deciders: {deciders} ({source_of})")
    if old is not None:
        print(f"superseded {where_line(where, old)}: Status Superseded, Superseded by {adr_id}")
    if not args.no_index:
        print(f"indexed in {where_line(where, index)}")
        if old is not None and not found:
            print(f"note: the index had no row for {old_id}, so only the new row was added")
    written = [path] + ([old] if old is not None else []) + ([] if args.no_index else [index])
    lines: list[str] = []
    if where.local:
        with log.step("local docs commit"):
            lines = local_history(where, written, f"adr: {adr_id} ({args.status}), by new-adr", log)
    for line in lines:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
