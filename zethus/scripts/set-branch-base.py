#!/usr/bin/env python3
"""Set one branch's parent and its update type in the Zethus config, without disturbing the file.

``branchModel.bases`` maps a branch name or glob to the branch's parent (its base), and
``branchModel.updates`` maps one to how a stale branch is brought up to date, ``"merge"`` or
``"rebase"`` (``docs/per-branch-bases.md``, ``docs/base-freshness-cadence.md``). Editing those by
hand means finding the right config file (the first one ``base-freshness.py`` would read), keeping
the JSON valid, and noticing that the new entry now ties with, or hides, another glob. This script
does the three, and changes **only** the two maps it was asked about:

    python set-branch-base.py --branch "search/*" --base epic/search --update merge
    python set-branch-base.py --branch epic/search --base develop --dry-run
    python set-branch-base.py --branch "spike/*" --update rebase
    python set-branch-base.py --branch "search/*" --unset both

**The edit is surgical.** The file is edited as text, not parsed and re-serialised, so every other
byte stays: key order, comments-as-keys (``_readme``), indentation, one-line objects such as the
``gates.steps`` entries, line endings and the final newline. Only the member it
touches changes, and a missing ``bases`` / ``updates`` key (or ``branchModel``) is inserted beside
its sibling (``bases`` after ``base``, ``updates`` after ``update``). The result is re-parsed and
compared with what was intended before anything is written; a mismatch writes nothing.

**Which file.** The one the other scripts read: ``--config``, else the first of
``.github/zethus.config.json``, ``$ZETHUS_CONFIG``, ``.copilot/zethus.config.json``,
``.claude/amphion.config.json`` and ``~/.copilot/zethus/config.json`` that exists (the first file
found wins whole, so editing another would change nothing). With none, nothing is written unless
``--create`` says to start ``.github/zethus.config.json`` (or the ``--config`` path) with just the
``branchModel`` it needs. The report names the file, and says whether git tracks it, because a
tracked file is a change to land like any other.

**What it checks, with the resolver ``base-freshness.py`` itself uses** (``match_base``,
``update_for``, ``chain_for``): the entry is well formed (a base is one branch, never a glob; a
branch is not its own base; the default base is never a key; no cycle); and it probes the branches
the new pattern could match and every other entry in the same map, before and after:

- **tie**: two entries equally specific for some branch, with different values. The resolver turns
  that into a usage error for the branch, so this refuses (exit 2) and writes nothing. Add an exact
  entry, or make one glob more specific.
- **shadows**: the new entry now decides a branch another entry decided before (an exact name
  beats a glob, a glob with more literal characters beats one with fewer). Warned, written.
- **shadowed**: another entry still beats the new one for some branch it matches. Warned, written.

The probes are example names built from the patterns, so the check is a strong hint and not a proof
for every branch name; ``base-freshness.py --base-for <branch>`` is the answer for a real one.

**Run log.** Every run writes the config it started with, the entry, each probe and what it
resolved to before and after, the warnings, the diff's size and the exit code, to
``~/.copilot/zethus/logs/set-branch-base.log`` (``--log``, ``$ZETHUS_SET_BRANCH_BASE_LOG``,
``off``). Branch names, nothing personal.

Exit codes: 0 done (or ``--dry-run``: shown, nothing written) · 2 usage error: bad input, a tie, a
cycle, no config and no ``--create``, a config that isn't valid JSON, an edit that would not have
changed only what was asked.
"""
from __future__ import annotations

import argparse
import copy
import difflib
import fnmatch
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import traceback
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import (RunLog, UsageError, cfg, find_repo_root, load_config, rel,  # noqa: E402
                     run_log_path)

LOG_ENV = "ZETHUS_SET_BRANCH_BASE_LOG"
LOG_NAME = "set-branch-base.log"
NEW_CONFIG = Path(".github") / "zethus.config.json"
INLINE_LIMIT = 100                       # a short map stays on its key's line, up to this width
_GLOB = re.compile(r"\[[^\]]*\]|[*?]")


def _load_base_freshness():
    """The resolver itself, so a warning here is the verdict ``base-freshness.py`` would reach."""
    path = Path(__file__).resolve().parent / "base-freshness.py"
    spec = importlib.util.spec_from_file_location("zethus_base_freshness", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod                    # a dataclass looks its module up as it is built
    spec.loader.exec_module(mod)
    return mod


# --------------------------------------------------------------------------- the text edit ----

@dataclass
class Member:
    key: str
    key_start: int
    val_start: int
    val_end: int


def _ws(t: str, i: int) -> int:
    while i < len(t) and t[i] in " \t\r\n":
        i += 1
    return i


def _string_end(t: str, i: int) -> int:
    """Index just past the string that starts at ``t[i]``."""
    i += 1
    while i < len(t):
        if t[i] == "\\":
            i += 2
        elif t[i] == '"':
            return i + 1
        else:
            i += 1
    raise UsageError("the config ends inside a string")


def _value_end(t: str, i: int) -> int:
    """Index just past the JSON value that starts at ``t[i]``."""
    if t[i] == '"':
        return _string_end(t, i)
    if t[i] in "{[":
        depth = 0
        while i < len(t):
            if t[i] == '"':
                i = _string_end(t, i)
                continue
            if t[i] in "{[":
                depth += 1
            elif t[i] in "}]":
                depth -= 1
                if depth == 0:
                    return i + 1
            i += 1
        raise UsageError("the config ends inside an object or array")
    while i < len(t) and t[i] not in ",}] \t\r\n":
        i += 1
    return i


def _members(t: str, start: int) -> tuple[list[Member], int]:
    """The members of the object opening at ``t[start]``, and the index of its closing brace."""
    out: list[Member] = []
    i = _ws(t, start + 1)
    while i < len(t) and t[i] != "}":
        key_end = _string_end(t, i)
        key = json.loads(t[i:key_end])
        colon = _ws(t, key_end)
        val = _ws(t, colon + 1)
        end = _value_end(t, val)
        out.append(Member(key, i, val, end))
        i = _ws(t, end)
        if i < len(t) and t[i] == ",":
            i = _ws(t, i + 1)
    return out, i


def _root(t: str) -> int:
    i = _ws(t, 0)
    if i >= len(t) or t[i] != "{":
        raise UsageError("the config must hold a JSON object")
    return i


def _last(members: list[Member], key: str) -> Member | None:
    """The member a JSON parser would use for ``key``: the last one with that name."""
    hits = [m for m in members if m.key == key]
    return hits[-1] if hits else None


def _line_indent(t: str, pos: int) -> str:
    start = t.rfind("\n", 0, pos) + 1
    m = re.match(r"[ \t]*", t[start:pos])
    return m.group(0) if m else ""


def _render_map(entries: dict[str, str], indent: str, unit: str, nl: str, key: str,
                multiline: bool) -> str:
    """``entries`` as a JSON object. ``indent`` is the indent of the line holding its key."""
    if not entries:
        return "{}"
    pairs = [f"{json.dumps(k, ensure_ascii=False)}: {json.dumps(v, ensure_ascii=False)}"
             for k, v in entries.items()]
    inline = "{ " + ", ".join(pairs) + " }"
    if not multiline and len(indent) + len(key) + 4 + len(inline) <= INLINE_LIMIT:
        return inline
    inner = indent + unit
    return "{" + nl + (("," + nl).join(inner + p for p in pairs)) + nl + indent + "}"


def _unit(t: str, members: list[Member], parent_indent: str) -> str:
    """One level of this file's indentation, read from the first member of an object."""
    for m in members:
        here = _line_indent(t, m.key_start)
        if "\n" in t[:m.key_start] and here.startswith(parent_indent) and len(here) > len(parent_indent):
            return here[len(parent_indent):]
    return "  "


def _insert_member(t: str, obj_start: int, members: list[Member], close: int, new_key: str,
                   rendered: str, after: tuple[str, ...], nl: str, unit: str,
                   parent_indent: str) -> str:
    """Insert ``"new_key": rendered`` into the object: beside the first of ``after`` present,
    else last. Nothing else in the text moves."""
    multiline = "\n" in t[obj_start:close]
    member = f"{json.dumps(new_key)}: {rendered}"
    if not members:
        if multiline or "\n" in t:
            inner = parent_indent + unit
            return t[:obj_start] + "{" + nl + inner + member + nl + parent_indent + "}" + t[close + 1:]
        return t[:obj_start] + "{ " + member + " }" + t[close + 1:]
    anchor = next((m for k in after if (m := _last(members, k))), members[-1])
    if multiline:
        indent = _line_indent(t, members[0].key_start)
        sep = "," + nl + indent
    else:
        sep = ", "
    return t[:anchor.val_end] + sep + member + t[anchor.val_end:]


def edit_text(text: str, section: str, entries: dict[str, str]) -> str:
    """``text`` with ``branchModel.<section>`` (``bases`` or ``updates``) set to ``entries``.

    Only that member's text changes; a missing member or ``branchModel`` is inserted beside its
    sibling. Raises ``UsageError`` for a config this cannot edit safely."""
    nl = "\r\n" if "\r\n" in text else "\n"
    after = {"bases": ("base",), "updates": ("update", "bases", "base")}[section]
    root = _root(text)
    root_members, root_close = _members(text, root)
    unit = _unit(text, root_members, "")
    bm = _last(root_members, "branchModel")
    if bm is None:
        rendered_section = _render_map(entries, unit * 2, unit, nl, section, multiline=False)
        body = "{" + nl + unit * 2 + f"{json.dumps(section)}: {rendered_section}" + nl + unit + "}"
        return _insert_member(text, root, root_members, root_close, "branchModel", body,
                              (), nl, unit, "")
    if text[bm.val_start] != "{":
        raise UsageError("branchModel in the config is not an object, so it can't be edited safely")
    members, close = _members(text, bm.val_start)
    parent_indent = _line_indent(text, bm.key_start)
    unit = _unit(text, members, parent_indent) if members else unit
    current = _last(members, section)
    if current is not None:
        if text[current.val_start] != "{":
            raise UsageError(f"branchModel.{section} in the config is not an object")
        indent = _line_indent(text, current.key_start)
        was_multiline = "\n" in text[current.val_start:current.val_end]
        rendered = _render_map(entries, indent, unit, nl, section, multiline=was_multiline)
        return text[:current.val_start] + rendered + text[current.val_end:]
    indent = _line_indent(text, members[0].key_start) if members and "\n" in text[bm.val_start:close] \
        else parent_indent + unit
    rendered = _render_map(entries, indent, unit, nl, section, multiline=False)
    return _insert_member(text, bm.val_start, members, close, section, rendered, after, nl, unit,
                          parent_indent)


# ------------------------------------------------------------------------------ the checks ----

def samples(pattern: str) -> list[str]:
    """Concrete branch names the pattern matches: the name itself, or the glob filled in."""
    if not _GLOB.search(pattern):
        return [pattern]
    out: list[str] = []
    for fill in ("x", "x/y", "a1"):
        def one(m: re.Match) -> str:
            tok = m.group(0)
            if tok == "*":
                return fill
            if tok == "?":
                return "x"
            body = tok[1:-1]
            return "x" if body[:1] in ("!", "^") or not body else body[0]
        name = _GLOB.sub(one, pattern)
        if fnmatch.fnmatchcase(name, pattern) and name not in out:
            out.append(name)
    return out


def _resolve(bf, key: str, table: dict[str, str], branch: str):
    """``(value, why)``, ``None``, or the ``UsageError`` (a tie) the resolver raises."""
    try:
        return bf._match(branch, table, key, lambda _m: None, skip_self=(key == "bases"))
    except UsageError as exc:
        return exc


def _describe(hit) -> str:
    if isinstance(hit, UsageError):
        return "an error (a tie)"
    if hit is None:
        return "no entry (the repo-wide setting)"
    return f"{hit[0]!r} from {hit[1].split(' (')[0]}"


def analyse(bf, section: str, before: dict[str, str], after: dict[str, str], pattern: str
            ) -> tuple[list[str], list[str]]:
    """``(ties, warnings)`` for the entry ``pattern``, by probing example branch names."""
    probes: list[str] = []
    for name in [pattern, *before]:
        for s in samples(name):
            if s not in probes:
                probes.append(s)
    ties: list[str] = []
    notes: list[str] = []
    seen: set[tuple[str, str]] = set()
    for probe in probes:
        matches_new = fnmatch.fnmatchcase(probe, pattern)
        was, now = _resolve(bf, section, before, probe), _resolve(bf, section, after, probe)
        if isinstance(now, UsageError):
            if isinstance(was, UsageError):
                continue                                # already a tie before this change
            msg = f"tie: {now}"
            if msg not in ties:
                ties.append(msg)
            continue
        if not matches_new:
            continue
        won = now is not None and now[1].startswith(f"branchModel.{section}[{pattern!r}]")
        if won and not isinstance(was, UsageError) and was is not None and was[0] != now[0]:
            other = was[1].split("] (")[0].split("[", 1)[1]
            if (probe, other) not in seen:
                seen.add((probe, other))
                notes.append(f"shadows {other}: for a branch like {probe!r} that entry gave "
                             f"{was[0]!r}; now {now[0]!r}")
        elif not won and now is not None:
            other = now[1].split("] (")[0].split("[", 1)[1]
            if (probe, other) not in seen:
                seen.add((probe, other))
                notes.append(f"shadowed by {other}: for a branch like {probe!r} that more "
                             f"specific entry still gives {now[0]!r}, so {pattern!r} does not apply")
    return ties, notes


def validate_entry(bf, config: dict, pattern: str, base: str | None, repo: Path, remote: str,
                   after_bases: dict[str, str]) -> list[str]:
    """Raise ``UsageError`` for an entry the resolver would reject; return soft warnings."""
    if not pattern.strip():
        raise UsageError("--branch is empty: name a branch or a glob")
    warnings: list[str] = []
    if base is None:
        return warnings
    if _GLOB.search(base):
        raise UsageError(f"--base {base!r} is a glob: a base is one branch")
    if base == pattern:
        raise UsageError(f"{pattern!r} can't be its own base")
    configured = cfg(config, "branchModel.base")
    try:
        default = bf.resolve_base(repo, remote, configured)
    except UsageError:
        default = configured or "develop"
    if pattern == default:
        raise UsageError(f"{pattern!r} is the default base (branchModel.base), the top of every "
                         "chain: change branchModel.base instead of giving it a parent")
    probe = samples(pattern)[0]
    bf.chain_for(probe, default, "the default base", after_bases)       # a cycle raises here
    try:
        ref = subprocess.run(["git", "-C", str(repo), "rev-parse", "--verify", "--quiet",
                              f"refs/remotes/{remote}/{base}"], capture_output=True, text=True)
    except OSError:
        return warnings                             # no git to ask: nothing to warn about
    if ref.returncode != 0 and (repo / ".git").exists():
        warnings.append(f"{remote}/{base} does not exist in this clone (fetch, or create the "
                        "parent first): until it does, base-freshness reports an error for "
                        "branches this entry matches")
    return warnings


# ---------------------------------------------------------------------------------- the run ----

def _tracked(repo: Path, path: Path) -> bool | None:
    try:
        proc = subprocess.run(["git", "-C", str(repo), "ls-files", "--error-unmatch", str(path)],
                              capture_output=True, text=True)
    except OSError:
        return None
    return proc.returncode == 0


def _write(path: Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(text.encode("utf-8"))
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _read(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


def _expected(config: dict, section: str, entries: dict[str, str]) -> dict:
    out = copy.deepcopy(config)
    model = out.setdefault("branchModel", {})
    model[section] = dict(entries)
    return out


def _order_kept(old: dict, new: dict) -> bool:
    """Every key the old object had is still there, in the same relative order."""
    keys = [k for k in new if k in old]
    return keys == list(old)


def plan_edit(bf, text: str, config: dict, section: str, pattern: str, value: str | None
              ) -> tuple[str, dict[str, str], dict[str, str]]:
    """``(new_text, before, after)`` for one map: set ``pattern`` to ``value``, or drop it."""
    table = (bf.bases_map if section == "bases" else bf.updates_map)(config)
    after = dict(table)
    if value is None:
        after.pop(pattern, None)
    else:
        after[pattern] = value
    new_text = edit_text(text, section, after)
    try:
        parsed = json.loads(new_text)
    except json.JSONDecodeError as exc:
        raise UsageError(f"the edit would have made the config invalid JSON ({exc}); nothing "
                         "was written") from exc
    if parsed != _expected(config, section, after) or not _order_kept(
            config, parsed) or not _order_kept(config.get("branchModel", {}),
                                               parsed.get("branchModel", {})):
        raise UsageError("the edit would have changed more than branchModel."
                         f"{section}; nothing was written. Edit the file by hand")
    return new_text, table, after


def run(args, log: RunLog) -> int:
    bf = _load_base_freshness()
    repo = Path(args.repo).resolve() if args.repo else find_repo_root()
    pattern = args.branch.strip()
    if args.base is None and args.update is None and not args.unset:
        raise UsageError("nothing to set: pass --base, --update or --unset")
    if args.unset and (args.base is not None if args.unset in ("base", "both") else False):
        raise UsageError("--unset base and --base contradict each other")
    if args.unset and (args.update is not None if args.unset in ("update", "both") else False):
        raise UsageError("--unset update and --update contradict each other")
    log.start("set-branch-base", repo, pattern=repr(pattern), base=repr(args.base),
              update=repr(args.update), unset=repr(args.unset), **{"dry-run": args.dry_run})

    config, path = load_config(repo, args.config) if not (
        args.config and args.create and not _abs(repo, args.config).is_file()) else ({}, None)
    created = False
    if path is None:
        if not args.create:
            raise UsageError("no Zethus config found, so there is nothing to edit. Run the "
                             "zethus-setup-repo skill to write one, or pass --create to start "
                             f"{NEW_CONFIG.as_posix()} (or the --config path) with this entry")
        path = _abs(repo, args.config) if args.config else repo / NEW_CONFIG
        text, config, created = "{\n}\n", {}, True
    else:
        text = _read(path)
    log(f"  config: {rel(path, repo)}{' (new)' if created else ''}")
    bf.branch_model(config)                          # a bad config is reported, not edited around

    base = None if args.unset in ("base", "both") else args.base
    update = None if args.unset in ("update", "both") else args.update
    if update is not None and update not in bf.UPDATES:
        raise UsageError(f"--update must be one of {', '.join(bf.UPDATES)}; got {update!r}")

    new_text, ties, notes = text, [], []
    jobs = []
    if args.base is not None or args.unset in ("base", "both"):
        jobs.append(("bases", base))
    if args.update is not None or args.unset in ("update", "both"):
        jobs.append(("updates", update))
    for section, value in jobs:
        cur = json.loads(new_text) if new_text.strip() else {}
        new_text, before, after = plan_edit(bf, new_text, cur, section, pattern, value)
        if section == "bases":
            notes += validate_entry(bf, cur, pattern, value, repo, args.remote, after)
        if value is not None:
            t, n = analyse(bf, section, before, after, pattern)
            ties += t
            notes += [f"{section}: {x}" for x in n]
        log(f"  {section}: {pattern!r} -> {value!r}; ties={len(ties)} notes={len(notes)}")
    if ties:
        raise UsageError("; ".join(ties) + " Nothing was written.")

    final = json.loads(new_text)
    bf.branch_model(final)
    example = args.example or samples(pattern)[0]
    print(f"config: {rel(path, repo)}" + (" (would be created)" if created else "")
          + (_tracking(repo, path, created)))
    print(f"entry:  {pattern!r}" + (f"  base {base!r}" if base else "")
          + (f"  update {update!r}" if update else "")
          + ("  (removed)" if args.unset else ""))
    for label, conf in (("before", config), ("after", final)):
        print(f"{label}:  {example!r} → base {_base_of(bf, conf, example)}, "
              f"update {bf.update_for(conf, example)[0]} "
              f"({bf.update_for(conf, example)[1].split(' (')[0]})")
    for line in notes:
        print(f"warning: {line}")
    diff = list(difflib.unified_diff(text.splitlines(), new_text.splitlines(), "before", "after",
                                     lineterm="", n=2))
    if text == new_text:
        print("no change: the config already says this.")
    else:
        print("\n".join(diff))
    log(f"  diff {len(diff)} line(s); warnings={len(notes)}")
    if args.dry_run or text == new_text:
        print("dry run: nothing written." if args.dry_run else "nothing written.")
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    _write(path, new_text)
    print(f"wrote {rel(path, repo)}. Check it with: base-freshness.py --base-for {example}")
    log(f"  wrote {path}")
    return 0


def _abs(repo: Path, value: str) -> Path:
    p = Path(value)
    return p if p.is_absolute() else repo / p


def _base_of(bf, config: dict, branch: str) -> str:
    hit = bf.match_base(branch, bf.bases_map(config))
    return f"{hit[0]!r} from {hit[1].split(' (')[0]}" if hit else "the default base"


def _tracking(repo: Path, path: Path, created: bool) -> str:
    if created:
        return ""
    tracked = _tracked(repo, path)
    if tracked is None:
        return ""
    return ", tracked by git: a change to land like any other" if tracked else ", not tracked by git"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="set-branch-base", description=(__doc__ or "").split("\n\n")[0])
    p.add_argument("--repo", help="repository root (default: nearest .git ancestor of cwd)")
    p.add_argument("--config", help="config file to edit (default: the first one the scripts read)")
    p.add_argument("--remote", default="origin", help="remote holding the bases (default: origin)")
    p.add_argument("--branch", required=True, help="a branch name or glob, e.g. epic/search or "
                                                   "'search/*'")
    p.add_argument("--base", help="its parent: one branch, never a glob")
    p.add_argument("--update", choices=("merge", "rebase"),
                   help="how it is brought up to date: merge (the default) or rebase")
    p.add_argument("--unset", choices=("base", "update", "both"),
                   help="remove this branch's entry from branchModel.bases, .updates, or both")
    p.add_argument("--example", help="a real branch name to show before and after "
                                     "(default: one built from the pattern)")
    p.add_argument("--dry-run", action="store_true", help="show the diff; write nothing")
    p.add_argument("--create", action="store_true",
                   help="start a config if there is none (default: refuse)")
    p.add_argument("--log", help=f"run log path, or 'off' (default: ${LOG_ENV}, else "
                                 f"~/.copilot/zethus/logs/{LOG_NAME})")
    args = p.parse_args(argv)
    log = RunLog(run_log_path(args.log, LOG_ENV, LOG_NAME))
    try:
        code = run(args, log)
    except UsageError as exc:
        print(f"set-branch-base: {exc}", file=sys.stderr)
        log(f"set-branch-base: usage error: {exc}")
        code = 2
    except Exception:
        log("set-branch-base: unexpected error\n" + traceback.format_exc().rstrip())
        log.exit("set-branch-base", "crash")
        log.close()
        raise
    log.exit("set-branch-base", code)
    log.close()
    return code


if __name__ == "__main__":
    sys.exit(main())
