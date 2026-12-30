"""Read a spec's *Gate remediation* section: the plan's answer about gates it leaves red.

A local gate (SonarQube, a linter, a type check, anything in ``gates.steps``) must be green before a
phase pushes. A plan that schedules a *later* phase to remediate something a gate checks would
otherwise leave phase 0 unable to push. So the spec carries a ``## Gate remediation`` section, and
the person signs it off with the plan, choosing one ruling per gate:

* ``push-red``        push with that gate red, because its remediation is scheduled (the only
                      ruling that waives a red gate; ``run-local-gates`` honours it)
* ``limited-phase-0`` phase 0 makes the gate pass with the smallest remediation that does
* ``reorder``         the phases were reordered so the gate passes from phase 0 on
* ``other: <text>``   an equivalent the plan names; it waives nothing, the gate still has to pass

The section is either ``None — …`` (no phase remediates anything a gate checks) or a table::

    | Gate | Remediation phase | Ruling | Approved |
    |---|---|---|---|
    | sonarqube | Phase 2 | push-red | yes — Ceryce, 2026-11-05 |

``Approved`` is ``PENDING`` until the person answers, then ``yes`` plus who and when.

**Phase -1** (``docs/phase-minus-one.md``) adds a sibling section, ``## Pre-existing gate
failures``: what already failed on the untouched base, from ``baseline-gates.py survey``. It is
``None — …`` or a table of ``Gate | File | Rule | Phase -1``, where the last cell is ``fix`` (Phase
-1 fixes it) or ``ask`` (it can't be fixed safely; its gate has a Gate remediation row above, with
*Remediation phase* ``Phase -1``, asked at sign-off). The Phases table's Phase -1 row is not a
phase that leaves a gate for later, so :func:`remediation_phase_rows` skips it. Stdlib only.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

RULINGS = ("push-red", "limited-phase-0", "reorder", "other")
ACTIVE_STATUSES = ("SIGNED-OFF", "PARTIAL")
SECTION_RE = re.compile(r"^##\s+Gate remediation\s*$", re.IGNORECASE | re.MULTILINE)
PRE_EXISTING_HEADING = "Pre-existing gate failures"
PRE_EXISTING_RE = re.compile(r"^##\s+Pre-existing gate failures\s*$", re.IGNORECASE | re.MULTILINE)
PRE_EXISTING_ACTIONS = ("fix", "ask")
PHASE_MINUS_ONE_RE = re.compile(r"^(?:phase\s*)?[-−–]\s*1$", re.IGNORECASE)
STATUS_RE = re.compile(r"\*\*Status:\*\*\s*`?([A-Za-z-]+)")
# A phase row that reads like remediation of something a gate checks.
REMEDIATION_RE = re.compile(
    r"(?i)\bremediat\w*|\b(?:clear|fix|resolve|address)\w*\s+(?:the\s+|all\s+|remaining\s+)?"
    r"(?:\w+\s+)?(?:findings|issues|violations|warnings|smells|hotspots)\b")


@dataclass
class Ruling:
    gate: str
    phase: str
    kind: str          # one of RULINGS, or "" when unreadable
    detail: str        # text after "other:" (or the raw cell when unreadable)
    approved: bool
    spec: str          # spec path as given
    local: bool = False  # from a spec under docs.localDir, which no reviewer can open

    @property
    def waives(self) -> bool:
        return self.kind == "push-red" and self.approved


def status_of(text: str) -> str:
    m = STATUS_RE.search(text)
    return m.group(1).upper() if m else ""


def section(text: str, heading: str) -> str:
    """The body under ``## heading`` up to the next ``##``; ``""`` if the heading is absent."""
    m = re.search(rf"^##\s+{re.escape(heading)}\s*$", text, re.IGNORECASE | re.MULTILINE)
    if not m:
        return ""
    rest = text[m.end():]
    nxt = re.search(r"^##\s", rest, re.MULTILINE)
    return rest[:nxt.start()] if nxt else rest


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def parse_kind(cell: str) -> tuple[str, str]:
    cell = cell.strip().strip("`").strip()
    low = cell.lower()
    for kind in RULINGS:
        if low == kind or low.startswith(kind + ":"):
            return kind, cell[len(kind):].lstrip(": ").strip()
    return "", cell


def parse(text: str, spec: str = "") -> tuple[list[Ruling], bool, bool]:
    """``(rulings, has_section, says_none)`` for a spec's text."""
    body = section(text, "Gate remediation")
    if not SECTION_RE.search(text):
        return [], False, False
    rows: list[Ruling] = []
    header_seen = False
    for line in body.splitlines():
        if not line.strip().startswith("|"):
            continue
        cells = _cells(line)
        if not header_seen:
            header_seen = True       # header row
            continue
        if all(set(c) <= set("-: ") for c in cells):
            continue                 # separator row
        if len(cells) < 4 or not cells[0] or cells[0] == "…":
            continue                 # template placeholder or malformed
        kind, detail = parse_kind(cells[2])
        rows.append(Ruling(cells[0].strip("`").strip(), cells[1], kind, detail,
                           cells[3].lower().startswith("yes"), spec))
    first = next((ln.strip() for ln in body.splitlines() if ln.strip() and not ln.lstrip().startswith(">")), "")
    return rows, True, first.lower().startswith("none")


def is_phase_minus_one_row(line: str) -> bool:
    """A Phases row for Phase -1: its first cell is ``-1`` or ``Phase -1``."""
    cells = _cells(line)
    return bool(cells) and bool(PHASE_MINUS_ONE_RE.match(cells[0].strip("*` ")))


def names_phase_minus_one(cell: str) -> bool:
    """A *Remediation phase* cell that names Phase -1."""
    return bool(re.search(r"(?:^|phase\s*)[-−–]\s*1\b", cell.strip("*` "), re.IGNORECASE))


def has_phase_minus_one(text: str) -> bool:
    return any(line.strip().startswith("|") and is_phase_minus_one_row(line)
               for line in section(text, "Phases").splitlines())


def remediation_phase_rows(text: str) -> list[str]:
    """Phase-table rows that read like remediation of what a gate checks.

    Phase -1 is skipped: it fixes what already failed on the base, before Phase 0, so it leaves no
    gate red for a later phase.
    """
    out = []
    for line in section(text, "Phases").splitlines():
        if (line.strip().startswith("|") and REMEDIATION_RE.search(line)
                and not set(line) <= set("|-: ") and not is_phase_minus_one_row(line)):
            out.append(line.strip())
    return out


@dataclass
class PreExisting:
    gate: str
    file: str
    rule: str
    action: str        # "fix", "ask", or the raw cell when unreadable


def parse_pre_existing(text: str) -> tuple[list[PreExisting], bool, bool]:
    """``(rows, has_section, says_none)`` for the spec's Pre-existing gate failures section."""
    if not PRE_EXISTING_RE.search(text):
        return [], False, False
    body = section(text, PRE_EXISTING_HEADING)
    rows: list[PreExisting] = []
    header_seen = False
    for line in body.splitlines():
        if not line.strip().startswith("|"):
            continue
        cells = _cells(line)
        if not header_seen:
            header_seen = True
            continue
        if all(set(c) <= set("-: ") for c in cells):
            continue
        if len(cells) < 4 or not cells[0] or cells[0] == "…":
            continue
        rows.append(PreExisting(cells[0].strip("`").strip(), cells[1].strip("`").strip(),
                                cells[2], cells[3].strip("`").strip().lower()))
    first = next((ln.strip() for ln in body.splitlines()
                  if ln.strip() and not ln.lstrip().startswith(">")), "")
    return rows, True, first.lower().startswith("none")


def active_rulings(repo: Path, spec_dir: str, local_dir: Path | None = None,
                   show=None) -> dict[str, Ruling]:
    """Rulings from every signed-off (or partly built) spec, keyed by lower-cased gate name.

    ``local_dir`` is the spec folder under ``docs.localDir`` (``_common.docs_root``), read as well
    as the tracked ``<repo>/<spec_dir>``: the union, so a committed spec's waiver still applies
    after a repo switches to local docs (``docs/local-docs.md``, question 9). A ruling from there is
    marked ``local`` and labelled with ``show(path)``. A waiver wins over a non-waiving ruling for
    the same gate only if it is approved; the first approved ``push-red`` found is kept, else the
    last ruling seen.
    """
    found: dict[str, Ruling] = {}
    folders = [(repo / spec_dir, False)]
    if local_dir is not None:
        folders.append((local_dir, True))
    for folder, local in folders:
        if not folder.is_dir():
            continue
        for path in sorted(folder.rglob("*.md")):
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if not status_of(text).startswith(ACTIVE_STATUSES):
                continue
            if local:
                label = show(path) if show else path.as_posix()
            else:
                label = path.relative_to(repo).as_posix()
            rows, _, _ = parse(text, label)
            for r in rows:
                r.local = local
                key = r.gate.lower()
                if key not in found or (r.waives and not found[key].waives):
                    found[key] = r
    return found
