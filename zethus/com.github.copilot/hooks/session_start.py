#!/usr/bin/env python3
"""Zethus plugin ``sessionStart`` hook: put the working agreement in front of the model.

Plugins can't ship always-on instructions (the Copilot CLI doesn't load a plugin's ``rules/``), so
this prints ``copilot-instructions.md`` as ``additionalContext``, with ``<kit root>`` filled in and
a closing note saying where the kit's scripts and templates live. Nothing expands a variable inside
a skill's text, so that note is how a skill finds them. A last section says who the session is
working for, from ``scripts/_identity.py`` (config, then ``git config user.name``), so every doc
the agent writes names that person rather than a placeholder. The hook skips the forge step: it
has 10 seconds and must not wait on the network. When nothing is found it says so, and the agent
runs ``identity.py`` (which also asks the forge) and then asks the person once. The JSON carries both shapes: the bare key
is what the Copilot CLI read, ``hookSpecificOutput`` is what VS Code documents.

When ``docs.localDir`` is set (``docs/local-docs.md``), one more paragraph follows the config order:
where specs and ADRs go and which config set it, that nothing tracked or published may name them,
what deletes them, and, if git doesn't ignore the folder, the command that fixes it. A repo without
the key gets exactly the text it got before.

An install.py copy already delivers all of this, so the hook steps aside rather than say it twice:

- a repo with the kit in ``.github/zethus/`` has its own instructions and skills: print nothing;
- a user-mode copy in ``~/.copilot`` has loaded the agreement and shadows this plugin's skills:
  print only an instruction to offer to remove it, and to run the removal on a picked yes.

Fail-open: any error prints nothing and exits 0, so it can never break a session.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def working_for(cwd: str) -> str:
    """Who the session works for, resolved offline; fail-open to the "not resolved" note."""
    script = f"{ROOT.as_posix()}/scripts/identity.py"
    try:
        sys.path.insert(0, str(ROOT / "scripts"))
        from _common import find_repo_root
        from _identity import AGENT, RunLog, log_path, resolve
        log = RunLog(log_path())
        try:
            log("session_start hook: resolving who the session works for (forge off)")
            found = resolve(find_repo_root(Path(cwd) if cwd else None), forge=False, log=log)
        finally:
            log.close()
    except Exception:
        found = None
    if found is not None and found.resolved:
        return (f"Working for: **{found.display}** (source: {found.source}). Write that name, as "
                "written, wherever a spec, ADR, PR body or gate ruling records who asked for, "
                f"approved or decided something. You are recorded apart, as {AGENT}, only as the "
                "text's author: never the approver or decider.")
    return ("Working for: not resolved from config or git. At Stage 0 run "
            f"`python {script}`, which also asks the forge account; if it still finds no one, ask "
            "the person once, with the question tool, for the name to record, and offer to save "
            "it with `--save --name`. Never write a placeholder such as TBD or Requester.")


def local_docs(cwd: str) -> str:
    """The local-docs paragraph, or ``""`` when ``docs.localDir`` is unset. Fail-open to ``""``."""
    root = ROOT.as_posix()
    try:
        sys.path.insert(0, str(ROOT / "scripts"))
        from _common import (UsageError, docs_root, exclude_file, exclude_line, find_repo_root,
                             ignored_paths, rel)
        repo = find_repo_root(Path(cwd) if cwd else None)
        try:
            where = docs_root(repo)
        except UsageError as exc:
            return (f"Local docs: {exc}. Until it is fixed, new-spec.py and new-adr.py refuse to "
                    "write; say so to the person and ask which folder they meant.")
        if not where.local:
            return ""
        probe = f"{where.value}/zethus-check-ignore-probe.md"
        ignored = ignored_paths(where.checkout, [probe])
        text = (f"Specs and ADRs are local: they go under `{where.show(where.root)}` "
                f"(docs.localDir, from {where.source}"
                + (f"; it overrides {', '.join(where.overridden)}" if where.overridden else "")
                + "). No tracked file, commit message or PR body links to or names them: run "
                f"`python {root}/scripts/docs-pointer-check.py --local-leaks <base>` before every "
                "push and PR, and state in the PR body what a reviewer needs from the spec. "
                + ("It is a git repo of its own, so `git clean -fdx` leaves it; `git clean -ffdx`, "
                   "and removing the worktree or clone that holds it, delete it."
                   if (where.root / ".git").exists() else
                   "`git clean -ffdx`, `git clean -fdx`, and removing a worktree that holds the "
                   f"folder, delete them, until `python {root}/scripts/docs-location.py --exclude` "
                   "makes it a git repo of its own."))
        if ignored is not None and probe not in ignored:
            text += (f" The folder is NOT ignored by git yet: run `python {root}/scripts/"
                     f"docs-location.py --exclude` yourself before writing a spec or ADR (it adds "
                     f"`{exclude_line(where)}` to "
                     f"`{rel(exclude_file(where.checkout), where.checkout)}`), and say so in one line.")
        return text
    except Exception:
        return ""


def repo_has_kit(cwd: str) -> bool:
    """The session's folder, or a parent up to its git root, holds a repo-mode install."""
    if not cwd:
        return False
    here = Path(cwd).resolve()
    for folder in (here, *here.parents):
        if (folder / ".github" / "zethus" / "scripts" / "run-local-gates.py").is_file():
            return True
        if (folder / ".git").exists():
            return False
    return False


def user_copy() -> bool:
    return (Path.home() / ".copilot" / "instructions" / "zethus.instructions.md").is_file()


def version() -> str:
    """The installed plugin's version, so a stale install is visible in the session."""
    try:
        return str(json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))["version"])
    except Exception:
        return "unknown"


def agreement(cwd: str = "") -> str:
    root = ROOT.as_posix()
    text = (ROOT / "copilot-instructions.md").read_text(encoding="utf-8")
    text = text.replace("<kit root>", root).replace("`.github/skills/`", f"`{root}/skills/`")
    return (f"{text}\n\n## Where the Zethus kit is\n\n"
            f"Zethus kit root: `{root}`. Plugin version: {version()}. Scripts: `{root}/scripts/`. Templates: `{root}/templates/`. "
            "Wherever a skill or the agent writes `<kit root>`, use this path. Config is the first "
            "found of `.github/zethus.config.json`, `$ZETHUS_CONFIG`, `.copilot/zethus.config.json`, "
            "`.claude/amphion.config.json` and `~/.copilot/zethus/config.json`."
            + (f"\n\n{docs}" if (docs := local_docs(cwd)) else "")
            + f"\n\n## Who you are working for\n\n{working_for(cwd)}")


def context(event: dict) -> str:
    if repo_has_kit(str(event.get("cwd") or "")):
        return ""
    if user_copy():
        return ("Zethus is installed twice: this plugin, and a user-mode copy in ~/.copilot whose "
                "skills shadow the plugin's. Once this session, offer to remove the copy yourself, "
                "with the question tool: 'Remove the copy (Recommended)' runs "
                f"python {ROOT.as_posix()}/install.py --user --migrate-to-plugin, and 'Keep both' "
                "changes nothing. It deletes files outside the repo, so only a picked yes runs it; "
                "on yes, run it, report what it removed, and carry on.")
    return agreement(str(event.get("cwd") or ""))


def main() -> int:
    try:
        event = json.loads(sys.stdin.read() or "{}")
        text = context(event if isinstance(event, dict) else {})
    except Exception:
        return 0
    if text:
        print(json.dumps({"additionalContext": text,
                          "hookSpecificOutput": {"hookEventName": "SessionStart",
                                                 "additionalContext": text}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
