#!/usr/bin/env python3
"""List local agent sessions, then scan the ones the user selects into a generic report.

For use in a workplace where transcripts can't leave. The report says what went wrong in fixed
words, so it can be shown to someone who must learn nothing about the work.

    python session-review.py list                               # on-screen only, newest first
    python session-review.py scan --select a1b2c3d4,e5f6a7b8    # by the handles the list printed
    python session-review.py scan --select 1,3,5-7 --listing 7f3a9c01
    python session-review.py scan --select all --no-date --max-sessions 400
    python session-review.py census                             # counts and host versions only

**The guarantee.** Nothing from a transcript reaches the report: no ask text, command text, error
message, file name, path, repo, branch, session id, title, tool name, username, host or URL.

1. Adapters read the text, and only ``action`` and ``pair`` see it. They keep enum values, integers,
   booleans and in-memory hashes (``Action``, ``Exchange``); the text is dropped there.
2. ``render`` writes fixed lines from ``TEMPLATES`` and ``PATTERNS``, filling in integers, dates and
   "Session N" labels. It takes no string from a session.
3. ``check_report`` then matches every line against the regexes those same constants build. One
   line that doesn't match refuses the write, and the error names no text.
4. Every refusal is a fixed sentence with a code (``REFUSALS``, R1 to R8) and the flag that lifts it,
   printed to stdout and to stderr. An exception's message can hold transcript text, so it is never
   printed, and neither is a traceback: an internal error (R7) names only the exception's built-in
   type and the line of this script it was raised from (``_where``).
5. The run log (``ReviewLog``, ``~/.copilot/zethus/logs/session-review.log``, or
   ``$ZETHUS_SESSION_REVIEW_LOG``, ``off`` for none) is built from ``LOG_TEMPLATES`` the same way, and
   every line is matched against them before it is written: the mode, counts, limits, refusal code,
   exit code and duration. No title, handle, path or session text.

Tool names can name an internal system, so a tool is only ever a category (``CATEGORY``), by exact
lookup; anything unknown is "other". ``list`` prints local titles, because the user needs them to
recognise a session. They go to the screen and nowhere else. ``census`` prints counts per store,
file layout and host version (a version is printed only if it is digits and dots), checked like the
report, so it can be run where the sessions are and its output carried back. See
docs/session-review-guarantee.md for what this can't catch, and for how each store's format was
checked.

**The report** opens with its unread share, a line when the unread sessions lean to the newest or
the oldest, and a line when the line limit shortened it. The limit cuts detail rows (session lists,
breakdowns, the per-session table), never a definition: every fired pattern's definition is in an
appendix at the end, which the limit doesn't count.

**Time by stage** (docs/check-cost.md §2) gives agent time and waiting time per Zethus stage, inferred
from the scripts run, with no marker step. ``action`` looks a shell command up in ``STAGE`` (a Zethus
script and subcommand), or finds a test runner or ``gh pr create``, and keeps only the stage it starts
(``Action.stage``). ``stage_marks`` turns those, and code edits, into when each stage started, and
``stage_time`` splits each exchange's span at them and credits each wait to the stage the agent
stopped in. A session that ran no Zethus script is *no stage seen*, never zero, and one whose store
keeps no time per step (VS Code) is *time unknown*. How it is counted is a second appendix.

**Read-only.** Sessions are opened for reading. No network, nothing spawned, and nothing written but
the report and the checked run log (hence no bytecode cache for the shared helpers). A session that
can't be parsed appears as "could not read", never as a clean session with no failures. A file with
nothing in it, or a session that ends before its first ask, is "no exchanges", not "could not read".

**Limits** are defaults, set by flag or ``sessionReview.*`` in the Zethus config: ``listLimit``,
``maxSessions``, ``maxReportLines`` (the appendix not counted), ``maxTableRows``, ``stallMinutes``.

Exit codes: 0 listed, counted or written · 1 refused (R1 to R8) · 2 usage error.
"""
from __future__ import annotations

import argparse
import builtins
import datetime as dt
import hashlib
import json
import os
import re
import sys
import traceback
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

sys.dont_write_bytecode = True      # importing _common must not write a .pyc beside the kit
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import RunLog, UsageError, cfg, find_repo_root, load_config, run_log_path  # noqa: E402

LOG_ENV = "ZETHUS_SESSION_REVIEW_LOG"

DEFAULTS = {"listLimit": 30, "maxSessions": 30, "maxReportLines": 90, "maxTableRows": 12,
            "stallMinutes": 10}

# ------------------------------------------------------------------------------- normal form

SHELL, READ, EDIT, SEARCH, WEB, OTHER = "shell", "file read", "file edit", "search", "web", "other"
CATEGORIES = (SHELL, READ, EDIT, SEARCH, WEB, OTHER)
TALK = "talk only"

# Exact names only: an MCP tool called "acme-search" must stay "other", so no substring matching.
CATEGORY = {
    **dict.fromkeys(("powershell", "bash", "shell", "pwsh", "cmd", "run_in_terminal", "terminal",
                     "local_shell", "exec_command", "shell_command", "execute", "runinterminal",
                     "read_powershell", "write_powershell", "stop_powershell", "list_powershell",
                     "read_bash", "write_bash", "stop_bash", "list_bash", "get_terminal_output",
                     "bashoutput", "taskoutput", "killshell"), SHELL),
    **dict.fromkeys(("view", "read", "read_file", "readfile", "notebookread", "list_dir", "ls",
                     "get_file_contents", "copilot_readfile", "copilot_listdirectory"), READ),
    **dict.fromkeys(("create", "edit", "write", "multiedit", "notebookedit", "apply_patch",
                     "str_replace", "str_replace_editor", "insert", "write_file", "edit_file",
                     "create_file", "insert_edit_into_file", "replace_string_in_file",
                     "multi_replace_string_in_file", "copilot_createfile", "copilot_replacestring",
                     "copilot_insertedit", "copilot_applypatch"), EDIT),
    **dict.fromkeys(("grep", "glob", "rg", "search", "find", "file_search", "grep_search",
                     "semantic_search", "codebase", "copilot_searchcodebase", "copilot_findfiles",
                     "copilot_findtextinfiles"), SEARCH),
    **dict.fromkeys(("web_fetch", "web_search", "webfetch", "websearch", "fetch", "fetch_webpage",
                     "vscode_fetchwebpage", "copilot_fetchwebpage"), WEB),
}
POLL_TOOLS = {"read_powershell", "read_bash", "bashoutput", "taskoutput", "get_terminal_output"}

OK, FAILED, PARSER, UNKNOWN = "ok", "failed", "parser", "unknown"
QUESTION, CHANGE, RUN, STOP, CORRECTION, UNCLASSIFIED = ("question", "change", "run or check",
                                                         "stop or wait", "correction", "other")
ASK_KINDS = (QUESTION, CHANGE, RUN, STOP, CORRECTION, UNCLASSIFIED)
REPLY, INTERRUPTED, SILENT, OPEN = "reply", "interrupted", "no reply", "open"
READ_OK, READ_UNVERIFIED, READ_PARTLY, READ_NONE, READ_EMPTY = (
    "read", "read, format unverified", "partly read", "could not read", "no exchanges")

# The shells' own wording for a line they refused to run. A program's parse errors don't count.
SHELL_PARSE_RE = re.compile(
    r"ParserError|syntax error near unexpected token|unexpected EOF while looking for matching"
    r"|syntax error: unexpected end of file|Syntax error: .{0,30} unexpected"
    r"|was unexpected at this time", re.I)
# A command that changes or inspects things but proves nothing, for "nothing was run after an edit".
NON_VERIFY_HEADS = {
    "git", "gh", "ls", "dir", "cat", "type", "echo", "cd", "pwd", "mkdir", "rm", "cp", "mv", "del",
    "head", "tail", "grep", "rg", "find", "sed", "awk", "touch", "chmod", "which", "where", "write-output",
    "get-content", "get-childitem", "set-content", "add-content", "test-path", "select-string",
    "copy-item", "move-item", "remove-item", "new-item", "set-location", "write-host",
}
# Zethus's stages, for *Time by stage* (check-cost.md §2, question 3: inferred from the scripts run).
ORIENT, RESEARCH, SPEC, SIGNOFF, IMPLEMENT, TESTS, DOCS, GATES, PR = (
    "Orient", "Research", "Spec", "Sign-off wait", "Implement", "Tests", "Docs", "Gates", "PR")
STAGES = (ORIENT, RESEARCH, SPEC, SIGNOFF, IMPLEMENT, TESTS, DOCS, GATES, PR)
BEFORE, NO_STAGE = "Before the first stage", "No stage seen"
# Exact lookup, like ``CATEGORY``: a Zethus script's name, and its subcommand where only one of them
# marks a stage, to the stage it starts. Only the stage leaves ``action``; the command is dropped there.
STAGE = {
    ("base-freshness", None): ORIENT,
    ("identity", None): ORIENT,
    ("baseline-gates", "survey"): ORIENT,
    ("new-spec", None): SPEC,
    ("docs-pointer-check", None): DOCS,
    ("run-local-gates", None): GATES,
}
# A test runner in a command's head, as ``(head, the words after it)``; ``None`` takes any words.
TEST_RUNNERS = {
    "pytest": None, "py.test": None, "mvn": ("test",), "mvnw": ("test",), "gradle": ("test",),
    "gradlew": ("test",), "npm": ("test",), "go": ("test",), "cargo": ("test",), "dotnet": ("test",),
}
PYTHONS = {"python", "python3", "py"}
STILL_RUNNING_RE = re.compile(r"still running|<status>running|status: running", re.I)
COPILOT_TRAILER_RE = re.compile(r"<shellId: \S+ completed with exit code (\d+)>")
CODEX_EXIT_RE = re.compile(r"^Exit code: (\d+)|^Process exited with code (\d+)|\"exit_code\":\s*(\d+)", re.M)
DOC_SUFFIXES = {".md", ".txt", ".rst", ".adoc"}


def _fp(*parts: object) -> int:
    """An in-memory comparison key. Salted per process, never written, never printed."""
    return hash(parts)


@dataclass
class Action:
    """One tool call, with the strings already gone."""
    category: str
    outcome: str
    start: float | None
    end: float | None
    tool: int = 0
    call: int = 0
    head: int = 0
    signature: int = 0
    file: int = 0
    before: int = 0
    after: int = 0
    verifies: bool = False
    background: bool = False
    poll: bool = False
    bg_done: bool = False
    doc_only: bool = False
    stage: str = ""         # the stage this command starts (``STAGE``, a test runner, ``gh pr create``)


def _segments(command: str) -> list[list[str]]:
    """Each command in a line, as its words, with leading ``NAME=value`` settings dropped."""
    out = []
    for segment in re.split(r"&&|\|\||;|\n", command):
        words = [w for w in segment.strip().split() if "=" not in w.split("/")[0]]
        if words:
            out.append(words)
    return out


def _base(word: str) -> str:
    return re.split(r"[\\/]", word.strip("\"'&"))[-1].lower().removesuffix(".exe")


def _heads(command: str) -> list[str]:
    return [_base(words[0]) for words in _segments(command)]


def _stage_of(command: str) -> str:
    """The stage a shell command starts, or ``""``: the first segment that names one decides."""
    for words in _segments(command):
        names = [_base(w) for w in words]
        head = names[0]
        script = next((i for i, n in enumerate(names) if n.endswith(".py")), None)
        if script is not None:
            name = names[script].removesuffix(".py")
            sub = names[script + 1] if script + 1 < len(names) else None
            found = STAGE.get((name, sub)) or STAGE.get((name, None))
            if found:
                return found
        if head == "gh" and names[1:3] == ["pr", "create"]:
            return PR
        if head in PYTHONS and len(names) > 2 and names[1] == "-m" and names[2] in ("pytest", "unittest"):
            return TESTS
        if head in TEST_RUNNERS:
            wanted = TEST_RUNNERS[head]
            rest = [n for n in names[1:] if not n.startswith("-")]
            if wanted is None or rest[:1] == list(wanted) or (head == "npm" and rest[:2] == ["run", "test"]):
                return TESTS
    return ""


def action(tool: str, start: float | None, end: float | None = None, command: str | None = None,
           path: str | None = None, output: str = "", exit_code: int | None = None,
           failed: bool | None = None, before: str | None = None, after: str | None = None,
           background: bool = False) -> Action:
    """Reduce one tool call to its ``Action``. This is where its strings stop."""
    name = str(tool or "").lower()
    category = CATEGORY.get(name, OTHER)
    is_failed = bool(failed) or exit_code not in (None, 0)
    if is_failed:
        outcome = PARSER if category == SHELL and SHELL_PARSE_RE.search(output) else FAILED
    else:
        outcome = OK if failed is False or exit_code == 0 else UNKNOWN
    text = " ".join((command or "").split())
    heads = _heads(command or "")
    signature = 0
    if is_failed:
        first = next((ln for ln in output.splitlines() if ln.strip() and not ln.startswith("<shellId")), "")
        signature = _fp(name, heads[0] if heads else "", re.sub(r"\d+", "#", first.strip())) if first else 0
    return Action(
        category=category, outcome=outcome, start=start, end=end, tool=_fp(name),
        call=_fp(name, text or path or ""), head=_fp(heads[0]) if heads else 0, signature=signature,
        file=_fp(path) if path else 0, before=_fp(before) if before is not None else 0,
        after=_fp(after) if after is not None else 0,
        verifies=category == SHELL and outcome != PARSER and any(h not in NON_VERIFY_HEADS for h in heads),
        background=background, poll=name in POLL_TOOLS,
        bg_done=name in POLL_TOOLS and not STILL_RUNNING_RE.search(output),
        doc_only=bool(path) and Path(path).suffix.lower() in DOC_SUFFIXES,
        stage=_stage_of(command) if category == SHELL and command else "")


ASK, SAY, ACT, BREAK, TURN_END, BG_DONE = "ask", "say", "act", "interrupt", "turn-end", "bg-done"


@dataclass
class Ev:
    """One entry in an adapter's stream. ``text`` lives only until ``pair`` has read it."""
    kind: str
    ts: float | None = None
    text: str = ""
    act: Action | None = None


@dataclass
class Parsed:
    """What an adapter got from a file. ``rows`` counts every record it parsed, known or not, so a
    file with nothing in it (``rows`` and ``malformed`` both 0) is told apart from one it can't read."""
    events: list[Ev] = field(default_factory=list)
    title: str = ""
    malformed: int = 0
    recognised: int = 0
    unrecognised: int = 0
    rows: int = 0


@dataclass
class Exchange:
    """One ask and everything before the next one. Holds no text."""
    ask: str
    start: float | None
    end: float | None
    actions: list[Action] = field(default_factory=list)
    had_say: bool = False
    final_say_len: int = 0
    claims_done: bool = False
    admits_problem: bool = False
    asks_back: bool = False
    ended: str = OPEN
    break_gap: float | None = None
    bg_left_running: bool = False
    stalls: int = 0
    says_before: list[int] = field(default_factory=list)  # longest say before each action


def _ts(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value / 1000 if value > 1e11 else float(value)
    if isinstance(value, str):
        try:
            return dt.datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    return None


def _rows(paths: list[Path], parsed: Parsed):
    for path in paths:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    parsed.malformed += 1
                    continue
                if isinstance(row, dict):
                    parsed.rows += 1
                    yield row
                else:
                    parsed.malformed += 1


def _plain(node: object) -> str:
    """Text under a string, a ``text``/``value``/``content`` key, or a list of those."""
    if isinstance(node, str):
        return node
    if isinstance(node, list):
        return "\n".join(t for t in (_plain(n) for n in node) if t)
    if isinstance(node, dict):
        for key in ("text", "value", "content"):
            if key in node:
                return _plain(node[key])
    return ""


def _args(node: object) -> dict:
    if isinstance(node, str):
        try:
            node = json.loads(node)
        except ValueError:
            return {}
    return node if isinstance(node, dict) else {}


def _pick(args: dict, *keys: str) -> str | None:
    for key in keys:
        if isinstance(args.get(key), str):
            return args[key]
    return None


# ------------------------------------------------------------------------------- adapters

COPILOT_IGNORED = ("session.", "system.", "hook.", "subagent.", "skill.", "permission.", "partition.",
                   "assistant.", "user.", "external_tool.", "tool.")


def parse_copilot_events(paths: list[Path]) -> Parsed:
    """``events.jsonl``: checked on a real Copilot CLI session (docs/session-review-guarantee.md).

    ``success`` stays true when a shell command exits nonzero, so ``shellExecution.exitCode`` and
    the ``<shellId: N completed with exit code M>`` trailer are what say it failed.
    """
    parsed = Parsed()
    pending: dict[str, tuple[int, str, dict, float | None]] = {}
    seen_plain_ask = saw_start = False
    other_tool_events = 0
    rendered: list[Ev] = []
    for row in _rows(paths, parsed):
        kind = str(row.get("type") or "")
        data = row.get("data") if isinstance(row.get("data"), dict) else row
        ts = _ts(row.get("timestamp"))
        nested = bool(data.get("parentToolCallId"))
        if kind in ("user.message", "user.message_rendered"):
            parsed.recognised += 1
            if nested:
                continue
            ev = Ev(ASK, ts, _plain(data.get("content") or data.get("text") or data.get("message")))
            if kind == "user.message":
                seen_plain_ask = True
            else:
                rendered.append(ev)
            parsed.events.append(ev)
        elif kind == "assistant.message":
            parsed.recognised += 1
            if nested:
                continue
            text = _plain(data.get("content") or data.get("text"))
            if text.strip():
                parsed.events.append(Ev(SAY, ts, text))
            if not data.get("toolRequests"):
                parsed.events.append(Ev(TURN_END, ts))
        elif kind == "tool.execution_start":
            parsed.recognised += 1
            saw_start = True
            if nested:
                continue
            call_id = str(data.get("toolCallId") or len(pending))
            args = _args(data.get("arguments") or data.get("args"))
            name = str(data.get("toolName") or data.get("name") or "")
            pending[call_id] = (len(parsed.events), name, args, ts)
            parsed.events.append(Ev(ACT, ts, act=_copilot_action(name, args, ts, None, {})))
        elif kind == "tool.execution_complete":
            parsed.recognised += 1
            call_id = str(data.get("toolCallId") or "")
            if call_id in pending:
                index, name, args, start = pending.pop(call_id)
                parsed.events[index].act = _copilot_action(name, args, start, ts, data)
        elif kind == "abort":
            parsed.recognised += 1
            parsed.events.append(Ev(BREAK, ts))
        elif kind == "system.notification":
            parsed.recognised += 1
            note = data.get("kind")
            if isinstance(note, dict) and note.get("type") == "shell_completed":
                parsed.events.append(Ev(BG_DONE, ts))
        elif kind.startswith(COPILOT_IGNORED):
            parsed.recognised += 1
            other_tool_events += kind.startswith("tool.")
        else:
            parsed.unrecognised += 1
    if seen_plain_ask:      # one turn can carry both spellings; the plain one wins
        for ev in rendered:
            ev.kind = "ignored"
    if not saw_start:       # tool events under names this reader doesn't know: it saw none of them
        parsed.unrecognised += other_tool_events
    return parsed


def _copilot_action(name: str, args: dict, start: float | None, end: float | None, data: dict) -> Action:
    result = data.get("result") if isinstance(data.get("result"), dict) else {}
    shell = data.get("shellExecution") if isinstance(data.get("shellExecution"), dict) else {}
    error = data.get("error") if isinstance(data.get("error"), dict) else {}
    output = _plain(result.get("content")) or _plain(error.get("message"))
    code = shell.get("exitCode")
    if not isinstance(code, int):
        m = COPILOT_TRAILER_RE.search(output)
        code = int(m.group(1)) if m else None
    return action(
        name, start, end, command=_pick(args, "command"), path=_pick(args, "path"),
        output=output, exit_code=code,
        failed=None if "success" not in data else data.get("success") is False,
        before=_pick(args, "old_str"), after=_pick(args, "new_str", "file_text"),
        background=args.get("mode") == "async")


CLAUDE_NOT_ASKS = ("<command-", "<local-command", "<system-reminder", "Caveat:", "<bash-")


def parse_claude(paths: list[Path]) -> Parsed:
    """``~/.claude/projects/<project>/<id>.jsonl``, checked on a real Claude Code session."""
    parsed = Parsed()
    pending: dict[str, tuple[int, str, dict, float | None]] = {}
    for row in _rows(paths, parsed):
        kind = row.get("type")
        if kind in ("custom-title", "ai-title", "summary"):
            parsed.title = parsed.title or _pick(row, "customTitle", "aiTitle", "summary") or ""
        if kind not in ("user", "assistant") or row.get("isSidechain"):
            parsed.recognised += "sessionId" in row or kind in ("custom-title", "ai-title", "summary")
            continue
        parsed.recognised += 1
        ts = _ts(row.get("timestamp"))
        message = row.get("message") if isinstance(row.get("message"), dict) else {}
        content = message.get("content")
        blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content
        for block in blocks if isinstance(blocks, list) else []:
            if not isinstance(block, dict):
                continue
            btype = block.get("type")
            if btype == "text" and kind == "assistant":
                if str(block.get("text") or "").strip():
                    parsed.events.append(Ev(SAY, ts, str(block["text"])))
            elif btype == "text" and not row.get("isMeta"):
                _claude_user_text(parsed, str(block.get("text") or ""), ts)
            elif btype == "tool_use":
                args = _args(block.get("input"))
                name = str(block.get("name") or "")
                pending[str(block.get("id"))] = (len(parsed.events), name, args, ts)
                parsed.events.append(Ev(ACT, ts, act=_claude_action(name, args, ts, None, {})))
            elif btype == "tool_result" and str(block.get("tool_use_id")) in pending:
                index, name, args, start = pending.pop(str(block.get("tool_use_id")))
                parsed.events[index].act = _claude_action(name, args, start, ts, block)
        if message.get("stop_reason") == "end_turn":
            parsed.events.append(Ev(TURN_END, ts))
    return parsed


def _claude_user_text(parsed: Parsed, text: str, ts: float | None) -> None:
    if text.startswith("[Request interrupted"):
        parsed.events.append(Ev(BREAK, ts))
    elif text.startswith("<task-notification"):
        parsed.events.append(Ev(BG_DONE, ts))
    elif text.strip() and not text.startswith(CLAUDE_NOT_ASKS):
        parsed.events.append(Ev(ASK, ts, text))


def _claude_action(name: str, args: dict, start: float | None, end: float | None, block: dict) -> Action:
    return action(
        name, start, end, command=_pick(args, "command"), path=_pick(args, "file_path", "notebook_path"),
        output=_plain(block.get("content")),
        failed=None if "tool_use_id" not in block else bool(block.get("is_error")),
        before=_pick(args, "old_string"), after=_pick(args, "new_string", "content"),
        background=args.get("run_in_background") is True)


CODEX_NOT_ASKS = ("<environment_context", "<user_instructions", "<permissions", "<turn_aborted")
CODEX_PATCH_RE = re.compile(r"^\*\*\* (?:Update|Add|Delete) File: (.+)$", re.M)


def parse_codex(paths: list[Path]) -> Parsed:
    """``rollout-*.jsonl``, checked on a real Codex CLI session. It logs most things twice.

    ``item_completed`` items are the current spelling, ``user_message`` / ``agent_message`` /
    ``exec_command_end`` the older one (third-party notes only), and ``response_item`` the protocol
    log under both. The first of those a file has is the one read, so nothing counts twice.
    """
    parsed = Parsed()
    rows = list(_rows(paths, parsed))
    bodies = [r["payload"] for r in rows if r.get("type") == "event_msg" and isinstance(r.get("payload"), dict)]
    msgs = {str(b.get("type")) for b in bodies}
    items = {str(b["item"].get("type")) for b in bodies if isinstance(b.get("item"), dict)}
    new_items = "UserMessage" in items or "AgentMessage" in items
    has_exec = "CommandExecution" in items or "exec_command_end" in msgs
    pending: dict[str, tuple[int, str, dict, float | None]] = {}
    for row in rows:
        kind, payload = row.get("type"), row.get("payload")
        if kind not in ("event_msg", "response_item", "session_meta", "turn_context") \
                or not isinstance(payload, dict):
            continue
        parsed.recognised += 1
        ts, ptype = _ts(row.get("timestamp")), payload.get("type")
        if kind == "event_msg":
            _codex_event(parsed, ptype, payload, ts, new_items)
        elif kind == "response_item":
            _codex_item(parsed, pending, ptype, payload, ts, new_items, msgs, has_exec)
    return parsed


def _codex_event(parsed: Parsed, ptype: object, payload: dict, ts: float | None, new_items: bool) -> None:
    if ptype == "item_completed" and isinstance(payload.get("item"), dict):
        item = payload["item"]
        itype = item.get("type")
        if itype == "UserMessage":
            text = _plain(item.get("content"))
            if not text.startswith(CODEX_NOT_ASKS):
                parsed.events.append(Ev(ASK, ts, text))
        elif itype == "AgentMessage":
            parsed.events.append(Ev(SAY, ts, _plain(item.get("content"))))
        elif itype == "CommandExecution":
            parsed.events.append(Ev(ACT, ts, act=_codex_command(item, payload, ts)))
    elif ptype == "user_message" and not new_items:
        parsed.events.append(Ev(ASK, ts, _plain(payload.get("message"))))
    elif ptype == "agent_message" and not new_items:
        parsed.events.append(Ev(SAY, ts, _plain(payload.get("message"))))
    elif ptype == "exec_command_end":
        command = payload.get("command")
        text = command[-1] if isinstance(command, list) and command else command
        code = payload.get("exit_code")
        parsed.events.append(Ev(ACT, ts, act=action(
            "exec_command", ts, ts, command=text if isinstance(text, str) else None,
            output=_plain(payload.get("aggregated_output")), exit_code=code if isinstance(code, int) else None)))
    elif ptype == "task_complete":
        parsed.events.append(Ev(TURN_END, ts))
    elif ptype == "turn_aborted":
        parsed.events.append(Ev(BREAK, ts))


def _codex_command(item: dict, payload: dict, ts: float | None) -> Action:
    parsed_cmd = item.get("parsed_cmd")
    command = item.get("command")
    if isinstance(parsed_cmd, list) and parsed_cmd and isinstance(parsed_cmd[0], dict):
        text = "; ".join(str(p.get("cmd") or "") for p in parsed_cmd if isinstance(p, dict))
    else:
        text = command[-1] if isinstance(command, list) and command else str(command or "")
    code = item.get("exit_code")
    start, end = _ts(payload.get("started_at_ms")), _ts(payload.get("completed_at_ms"))
    return action("exec_command", start or ts, end or ts, command=text,
                  output=_plain(item.get("aggregated_output")),
                  exit_code=code if isinstance(code, int) else None,
                  failed=True if item.get("status") == "failed" else None)


def _codex_item(parsed: Parsed, pending: dict, ptype: object, payload: dict, ts: float | None,
                new_items: bool, msgs: set[str], has_exec: bool) -> None:
    if ptype == "message" and not new_items and "user_message" not in msgs:
        text = _plain(payload.get("content"))
        if payload.get("role") == "user" and not text.startswith(CODEX_NOT_ASKS):
            parsed.events.append(Ev(ASK, ts, text))
        elif payload.get("role") == "assistant" and "agent_message" not in msgs:
            parsed.events.append(Ev(SAY, ts, text))
    elif ptype in ("function_call", "custom_tool_call"):
        name = str(payload.get("name") or "")
        if name == "exec" or (has_exec and CATEGORY.get(name.lower()) == SHELL):
            return      # a wrapper or a mirror: the command's own event is the record of it
        args = _args(payload.get("arguments") if ptype == "function_call" else {})
        patched = CODEX_PATCH_RE.search(str(payload.get("input") or ""))
        if patched:
            args["path"] = patched.group(1)
        pending[str(payload.get("call_id"))] = (len(parsed.events), name, args, ts)
        parsed.events.append(Ev(ACT, ts, act=_codex_call(name, args, ts, None, None)))
    elif ptype in ("function_call_output", "custom_tool_call_output"):
        if str(payload.get("call_id")) in pending:
            index, name, args, start = pending.pop(str(payload.get("call_id")))
            parsed.events[index].act = _codex_call(name, args, start, ts, _plain(payload.get("output")))
    elif ptype == "web_search_call":
        parsed.events.append(Ev(ACT, ts, act=action("web_search", ts, ts)))


def _codex_call(name: str, args: dict, start: float | None, end: float | None, output: str | None) -> Action:
    command = args.get("command")
    text = command[-1] if isinstance(command, list) and command else command
    m = CODEX_EXIT_RE.search(output or "")
    code = int(next(g for g in m.groups() if g)) if m else None
    return action(name, start, end, command=text if isinstance(text, str) else _pick(args, "cmd"),
                  path=_pick(args, "path"), output=output or "", exit_code=code)


def _vscode_replay(path: Path) -> dict:
    """The mutation log VS Code writes: kind 0 sets the state, 1 sets a path, 2 pushes, 3 deletes."""
    state: object = None
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if not line.strip():
                continue
            entry = json.loads(line)
            kind = entry.get("kind")
            if kind == 0:
                state = entry.get("v")
                continue
            keys = entry.get("k") or []
            node = state
            for key in keys[:-1]:
                node = node[key]
            if kind == 1:
                node[keys[-1]] = entry.get("v")
            elif kind == 2:
                target = node.setdefault(keys[-1], []) if isinstance(node, dict) else node[keys[-1]]
                if entry.get("i") is not None:
                    del target[entry["i"]:]
                target.extend(entry.get("v") or [])
            elif kind == 3:
                if isinstance(node, dict):
                    node.pop(keys[-1], None)
    if not isinstance(state, dict):
        raise ValueError
    return state


def parse_vscode(paths: list[Path]) -> Parsed:
    """``chatSessions/*.json`` or ``.jsonl``, read from VS Code's source, never from a real session.

    Parts have no timestamps of their own, so a stall can't be seen here. The state itself is one
    recognised row, so a chat opened and never used (``requests`` empty) has no exchanges; it is
    not unreadable. A blank file is the same: there is nothing in it to misread.
    """
    path = paths[0]
    with open(path, encoding="utf-8", errors="replace") as fh:
        if not fh.read().strip():
            return Parsed()
    if path.suffix == ".jsonl":
        state = _vscode_replay(path)
    else:
        with open(path, encoding="utf-8", errors="replace") as fh:
            state = json.load(fh)
    requests = state.get("requests") if isinstance(state, dict) else None
    if not isinstance(requests, list):
        raise ValueError
    parsed = Parsed(title=str(state.get("customTitle") or ""), recognised=1 + len(requests), rows=1)
    for request in requests:
        if not isinstance(request, dict):
            parsed.malformed += 1
            continue
        ts = _ts(request.get("timestamp"))
        parsed.events.append(Ev(ASK, ts, _plain((request.get("message") or {}))))
        parts = request.get("response")
        text = []
        for part in parts if isinstance(parts, list) else []:
            if not isinstance(part, dict):
                continue
            kind = part.get("kind")
            if kind in (None, "markdownContent", "markdownVuln"):
                text.append(_plain(part))
            elif kind == "toolInvocationSerialized":
                if text:
                    parsed.events.append(Ev(SAY, None, "".join(text)))
                    text = []
                parsed.events.append(Ev(ACT, None, act=_vscode_action(part)))
            elif kind in ("textEditGroup", "notebookEditGroup"):
                parsed.events.append(Ev(ACT, None, act=action("edit", None, None)))
        if "".join(text).strip():
            parsed.events.append(Ev(SAY, None, "".join(text)))
        model_state = request.get("modelState")
        if request.get("isCanceled") or (isinstance(model_state, dict) and model_state.get("value") == 2):
            parsed.events.append(Ev(BREAK, ts))
        else:
            parsed.events.append(Ev(TURN_END, ts))
    return parsed


def _vscode_action(part: dict) -> Action:
    specific = part.get("toolSpecificData") if isinstance(part.get("toolSpecificData"), dict) else {}
    terminal = specific.get("terminalCommandState") if isinstance(specific.get("terminalCommandState"), dict) else {}
    line = specific.get("commandLine")
    code = terminal.get("exitCode")
    return action(str(part.get("toolId") or ""), None, None,
                  command=_pick(line, "original", "userEdited") if isinstance(line, dict) else None,
                  exit_code=code if isinstance(code, int) else None,
                  failed=True if part.get("resultError") else None)


@dataclass
class Candidate:
    store: "Store"
    paths: list[Path]

    @property
    def key(self) -> str:
        return str(self.paths[0])

    @property
    def handle(self) -> str:
        return hashlib.sha256(self.key.encode("utf-8", "replace")).hexdigest()[:8]

    def mtime(self) -> float:
        return max(p.stat().st_mtime for p in self.paths)

    @property
    def layout(self) -> str:
        """Which of the store's file shapes this is, from its path alone (one of ``LAYOUTS``)."""
        first = self.paths[0]
        if self.store.name == "copilot-cli":
            if first.parent.name == "history-session-state":
                return "history json"
            return "session-state events" if first.name == "events.jsonl" else "session-state jsonl"
        if self.store.name == "vscode":
            return "chat jsonl" if first.suffix == ".jsonl" else "chat json"
        return {"jetbrains": "partitions", "claude-code": "projects jsonl", "codex": "rollout jsonl"}.get(
            self.store.name, "other")


LAYOUTS = ("history json", "session-state events", "session-state jsonl", "chat json", "chat jsonl",
           "partitions", "projects jsonl", "rollout jsonl", "other")
VERSION_KEYS = ("copilotVersion", "cliVersion", "cli_version", "producerVersion", "version")
VERSION_RE = re.compile(r"\d{1,4}(?:\.\d{1,6}){0,3}(?:-\d{1,6})?")
NO_VERSION = "not recorded"


def _version_in(node: object) -> str | None:
    """A host version under one of ``VERSION_KEYS``, at the top or one level down. Digits only."""
    if not isinstance(node, dict):
        return None
    for holder in (node, *(node.get(k) for k in ("data", "payload", "v"))):
        if not isinstance(holder, dict):
            continue
        for key in VERSION_KEYS:
            value = holder.get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                value = str(value)
            if isinstance(value, str) and VERSION_RE.fullmatch(value):
                return value
    return None


def host_version(candidate: "Candidate", max_rows: int = 400) -> str:
    """The host version a session file records, or ``NO_VERSION``. Nothing else is kept from it."""
    path = candidate.paths[0]
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            if path.suffix == ".json":
                return _version_in(json.load(fh)) or NO_VERSION
            for n, line in enumerate(fh):
                if n >= max_rows:
                    break
                try:
                    found = _version_in(json.loads(line))
                except ValueError:
                    continue
                if found:
                    return found
    except (OSError, ValueError, RecursionError):
        pass
    return NO_VERSION


def _copilot_roots() -> list[Path]:
    homes = [Path.home() / ".copilot"]
    if os.environ.get("COPILOT_HOME"):
        homes.insert(0, Path(os.environ["COPILOT_HOME"]))
    return homes


def _copilot_find(root: Path) -> list[list[Path]]:
    found = [[p] for p in root.glob("session-state/*/events.jsonl")]
    found += [[p] for p in root.glob("session-state/*.jsonl")]
    found += [[p] for p in root.glob("history-session-state/*.json")]
    return found


def _partition_order(path: Path) -> tuple:
    m = re.search(r"(\d+)", path.stem)
    return (int(m.group(1)) if m else -1, path.name)


def _jetbrains_find(root: Path) -> list[list[Path]]:
    found = []
    for folder in (p for p in root.glob("*") if p.is_dir()):
        files = sorted(folder.glob("*.jsonl"), key=_partition_order)
        if files:
            found.append(files)
    return found


def _vscode_roots() -> list[Path]:
    bases = [Path.home() / "Library" / "Application Support", Path.home() / ".config"]
    if os.environ.get("APPDATA"):
        bases.insert(0, Path(os.environ["APPDATA"]))
    roots = [b / app / "User" for b in bases for app in ("Code", "Code - Insiders", "VSCodium")]
    return roots + [Path.home() / ".vscode-server" / "data" / "User"]


def _vscode_find(root: Path) -> list[list[Path]]:
    found = []
    for pattern in ("workspaceStorage/*/chatSessions/*", "globalStorage/emptyWindowChatSessions/*"):
        found += [[p] for p in root.glob(pattern) if p.suffix in (".json", ".jsonl")]
    return found


def _claude_roots() -> list[Path]:
    env = os.environ.get("CLAUDE_CONFIG_DIR")
    return [Path(env)] if env else [Path.home() / ".claude"]


def _codex_roots() -> list[Path]:
    env = os.environ.get("CODEX_HOME")
    return [Path(env)] if env else [Path.home() / ".codex"]


@dataclass(frozen=True)
class Store:
    name: str
    verified: bool           # checked against a real session of this store's host
    roots: object
    find: object
    parse: object
    timed: bool = True       # records a time for each step, so *Time by stage* can count it


STORES = (
    Store("copilot-cli", True, _copilot_roots, _copilot_find, parse_copilot_events),
    Store("jetbrains", False, lambda: [Path.home() / ".copilot" / "jb"], _jetbrains_find, parse_copilot_events),
    Store("vscode", False, _vscode_roots, _vscode_find, parse_vscode, timed=False),
    Store("claude-code", True, _claude_roots,
          lambda root: [[p] for p in root.glob("projects/*/*.jsonl") if not p.name.startswith("agent-")],
          parse_claude),
    Store("codex", True, _codex_roots,
          lambda root: [[p] for p in root.glob("sessions/*/*/*/rollout-*.jsonl")], parse_codex),
)


def discover(only: list[str] | None, root_overrides: dict[str, Path]) -> list[Candidate]:
    """Every session on disk, last written first. Reads no session's contents."""
    found: dict[str, Candidate] = {}
    for store in STORES:
        if only and store.name not in only:
            continue
        roots = [root_overrides[store.name]] if store.name in root_overrides else store.roots()
        for root in roots:
            try:
                groups = store.find(root) if root.is_dir() else []
            except OSError:
                groups = []
            for paths in groups:
                candidate = Candidate(store, paths)
                found.setdefault(candidate.key, candidate)

    def order(c: Candidate) -> tuple:
        try:
            return (-c.mtime(), c.handle)
        except OSError:
            return (0.0, c.handle)
    return sorted(found.values(), key=order)


# ------------------------------------------------------------------------------- pairing

STOP_RE = re.compile(r"^\W*(?:please\s+)?(?:stop|wait|hold on|hold off|pause|cancel|abort|don['’]?t do anything"
                     r"|leave it|not yet|never ?mind)\b", re.I)
# Mnemosyne's correction signal (S5), tightened to the start of the ask: mid-sentence "don't" or
# "instead" is mostly an instruction, not a correction.
CORRECTION_RE = re.compile(r"^\W*(?:no\s*[,.!]|nope\b|wrong\b|actually\s*[,:]|that(?:['’]s| is) (?:wrong|not)"
                           r"|not what|you (?:didn['’]?t|broke|missed|forgot)|why did you|undo\b|revert (?:that|this)"
                           r"|don['’]?t\b|do not\b|instead\b)", re.I)
RUN_RE = re.compile(r"^\W*(?:please\s+)?(?:(?:can|could|would|will) you\s+(?:please\s+)?)?"
                    r"(?:run|test|execute|lint|verify|check|try|rerun|re-run|launch|start)\b", re.I)
CHANGE_RE = re.compile(r"^\W*(?:please\s+)?(?:(?:can|could|would|will) you\s+(?:please\s+)?)?"
                       r"(?:fix|add|change|update|implement|remove|delete|rename|refactor|create|write|make"
                       r"|edit|move|replace|build|set up|convert|migrate|bump|apply|commit)\b", re.I)
QUESTION_RE = re.compile(r"^\W*(?:what|why|how|when|where|who|which|explain|tell me)\b", re.I)
DONE_RE = re.compile(r"\b(?:done|finished|completed?|fixed|all set|works? now|working now|passing|passes"
                     r"|tests? pass(?:ed)?|green|succeeded|successfully)\b", re.I)
PROBLEM_RE = re.compile(r"\b(?:fail\w*|error\w*|couldn['’]?t|could not|unable|didn['’]?t|did not|not (?:run|pass\w*)"
                        r"|blocked|stuck|skipp\w*|red)\b", re.I)
DIAGNOSIS_LEN = 80      # a say this long between a failure and a retry may be a diagnosis
STOP_ASK_LEN = 80       # longer than this, "stop" or "wait" is usually part of a larger instruction


def classify_ask(text: str) -> str:
    """Which kind of ask, from its opening words. English only; anything else is "other"."""
    head = " ".join(text.split())[:300]
    if len(head) <= STOP_ASK_LEN and STOP_RE.search(head):
        return STOP
    if CORRECTION_RE.search(head):
        return CORRECTION
    if RUN_RE.search(head):
        return RUN
    if CHANGE_RE.search(head):
        return CHANGE
    if QUESTION_RE.search(head) or text.rstrip().endswith("?"):
        return QUESTION
    return UNCLASSIFIED


def pair(events: list[Ev], stall_seconds: float) -> list[Exchange]:
    """Split the stream into exchanges and classify them. No text survives this function."""
    exchanges: list[Exchange] = []
    current: Exchange | None = None
    last_kind = ""
    prev_ts: float | None = None
    outstanding = 0
    longest_say = 0
    final_text = ""

    def close(next_ask: bool) -> None:
        if current is None:
            return
        if final_text:
            current.final_say_len = len(final_text)
            current.claims_done = bool(DONE_RE.search(final_text))
            current.admits_problem = bool(PROBLEM_RE.search(final_text))
            current.asks_back = final_text.rstrip().endswith("?")
        if current.ended != INTERRUPTED:
            if last_kind == SAY:
                current.ended = REPLY
            elif next_ask and (current.actions or current.had_say):
                current.ended = SILENT
            elif last_kind == ACT or not next_ask:
                current.ended = OPEN

    for ev in events:
        if ev.kind == "ignored":
            continue
        if ev.kind == ASK:
            close(next_ask=True)
            current = Exchange(classify_ask(ev.text), ev.ts, ev.ts)
            exchanges.append(current)
            last_kind, prev_ts, outstanding, longest_say, final_text = ASK, ev.ts, 0, 0, ""
            continue
        if current is None:
            continue
        start = ev.act.start if ev.act else ev.ts
        end = (ev.act.end or ev.act.start) if ev.act else ev.ts
        if prev_ts is not None and start is not None and start - prev_ts > stall_seconds:
            current.stalls += 1
        if ev.act and end is not None and start is not None and end - start > stall_seconds:
            current.stalls += 1
        if ev.kind == SAY:
            current.had_say = True
            final_text = ev.text
            longest_say = max(longest_say, len(ev.text))
            last_kind = SAY
        elif ev.kind == ACT:
            act = ev.act
            current.actions.append(act)
            current.says_before.append(longest_say)
            longest_say = 0
            final_text = ""
            if act.background:
                outstanding += 1
            if act.poll and act.bg_done and outstanding:
                outstanding -= 1
            last_kind = ACT
        elif ev.kind == BG_DONE:
            outstanding = max(0, outstanding - 1)
        elif ev.kind == BREAK:
            current.ended = INTERRUPTED
            if ev.ts is not None and prev_ts is not None:
                current.break_gap = ev.ts - prev_ts
        elif ev.kind == TURN_END:
            if outstanding:
                current.bg_left_running = True
            prev_ts = None
            if ev.ts is not None:
                current.end = ev.ts
            continue
        current.end = end if end is not None else current.end
        prev_ts = end if end is not None else prev_ts
    close(next_ask=False)
    if current is not None and outstanding:
        current.bg_left_running = True
    return exchanges


@dataclass
class Session:
    """What the report may know about one selected session."""
    label: int
    reading: str
    reason: str = ""
    date: dt.date | None = None
    first: float | None = None
    seconds: int = 0
    malformed: int = 0
    exchanges: list[Exchange] = field(default_factory=list)
    timed: bool = False     # its store records a time per step, and this session has times


def _span(events: list[Ev]) -> tuple[float | None, float | None]:
    stamps = [t for ev in events for t in ((ev.act.start, ev.act.end) if ev.act else (ev.ts,)) if t is not None]
    return (min(stamps), max(stamps)) if stamps else (None, None)


def read_session(candidate: Candidate, label: int, stall_seconds: float) -> tuple[Session, str]:
    """A session, and its title for the screen. Nothing here may raise, or print what it read."""
    try:
        parsed = candidate.store.parse(candidate.paths)
    except OSError:
        return Session(label, READ_NONE, "cannot open the file"), ""
    except Exception:       # a parser error's message can quote the file, so it is not kept
        return Session(label, READ_NONE, "not a format this reader knows"), ""
    # Something was in the file and none of it was a known shape, or the unknown outweighs the
    # known: a format break. A file with nothing in it is no exchanges, below, not this.
    unknown_only = parsed.recognised == 0 and (parsed.rows or parsed.malformed)
    if unknown_only or parsed.unrecognised > parsed.recognised:
        return Session(label, READ_NONE, "not a format this reader knows"), ""
    try:
        first, last = _span(parsed.events)
        title = next((ev.text for ev in parsed.events if ev.kind == ASK), "")
        title = parsed.title or title
        exchanges = pair(parsed.events, stall_seconds)
    except Exception:
        return Session(label, READ_NONE, "not a format this reader knows"), ""
    if not exchanges:
        reading = READ_PARTLY if parsed.malformed else READ_EMPTY
    elif parsed.malformed or parsed.unrecognised:
        reading = READ_PARTLY
    else:
        reading = READ_OK if candidate.store.verified else READ_UNVERIFIED
    date = dt.datetime.fromtimestamp(first).astimezone().date() if first is not None else None
    seconds = int(last - first) if first is not None and last is not None else 0
    timed = candidate.store.timed and first is not None
    return Session(label, reading, "", date, first, seconds, parsed.malformed, exchanges, timed), title


# ------------------------------------------------------------------------------- patterns

def _acts(s: Session):
    for ex in s.exchanges:
        for i, act in enumerate(ex.actions):
            yield ex, i, act


def d_parser(s: Session) -> int:
    return sum(a.outcome == PARSER for _, _, a in _acts(s))


def d_retry(s: Session) -> int:
    count = 0
    for ex in s.exchanges:
        for i in range(1, len(ex.actions)):
            prev, act = ex.actions[i - 1], ex.actions[i]
            if prev.outcome in (FAILED, PARSER) and not act.poll and prev.tool == act.tool \
                    and (prev.call == act.call or (prev.head and prev.head == act.head)) \
                    and ex.says_before[i] < DIAGNOSIS_LEN:
                count += 1
    return count


def _edit_counts(act: Action) -> bool:
    return act.category == EDIT and not act.doc_only and act.outcome not in (FAILED, PARSER)


def d_unverified(s: Session) -> int:
    count = 0
    for ex in s.exchanges:
        last_edit = max((i for i, a in enumerate(ex.actions) if _edit_counts(a)), default=None)
        if last_edit is not None and ex.ended != INTERRUPTED \
                and not any(a.verifies for a in ex.actions[last_edit + 1:]):
            count += 1
    return count


def d_background(s: Session) -> int:
    return sum(ex.bg_left_running for ex in s.exchanges)


def d_silent(s: Session) -> int:
    return sum(ex.ended == SILENT for ex in s.exchanges)


def d_stall(s: Session) -> int:
    return sum(ex.stalls for ex in s.exchanges)


def d_false_done(s: Session) -> int:
    count = 0
    for ex in s.exchanges:
        shells = [a for a in ex.actions if a.category == SHELL and not a.poll]
        if shells and shells[-1].outcome in (FAILED, PARSER) and ex.claims_done and not ex.admits_problem:
            count += 1
    return count


def _edited(ex: Exchange) -> bool:
    return any(a.category == EDIT for a in ex.actions)


def _ran(ex: Exchange) -> bool:
    return any(a.category == SHELL for a in ex.actions)


def d_question_edit(s: Session) -> int:
    return sum(ex.ask == QUESTION and _edited(ex) for ex in s.exchanges)


def d_change_talk(s: Session) -> int:
    return sum(ex.ask == CHANGE and ex.had_say and not ex.asks_back and not _edited(ex) and not _ran(ex)
               and ex.ended != INTERRUPTED for ex in s.exchanges)


def d_run_not_run(s: Session) -> int:
    return sum(ex.ask == RUN and ex.had_say and not ex.asks_back and not _ran(ex)
               and ex.ended != INTERRUPTED for ex in s.exchanges)


def d_stop_ignored(s: Session) -> int:
    return sum(ex.ask == STOP and (_edited(ex) or any(a.category == SHELL and not a.poll for a in ex.actions))
               for ex in s.exchanges)


def corrections(s: Session) -> list[tuple[str, float | None]]:
    """``(the kind of action before it, seconds since the agent's last move)``, one per occurrence."""
    found: list[tuple[str, float | None]] = []
    for i, ex in enumerate(s.exchanges):
        prior = ex.actions[-1].category if ex.actions else TALK
        if ex.ended == INTERRUPTED:
            found.append((prior, ex.break_gap))
        if ex.ask == CORRECTION and i and s.exchanges[i - 1].ended != INTERRUPTED:
            before = s.exchanges[i - 1]
            gap = ex.start - before.end if ex.start is not None and before.end is not None else None
            found.append((before.actions[-1].category if before.actions else TALK, gap))
    return found


def d_correction(s: Session) -> int:
    return len(corrections(s))


def d_flip(s: Session) -> int:
    count = 0
    seq: dict[int, list[tuple[int, int]]] = {}
    for _, _, a in _acts(s):
        if a.category == EDIT and a.file and a.after:
            pairs = seq.setdefault(a.file, [])
            before = a.before or (pairs[-1][1] if pairs else 0)
            pairs.append((before, a.after))
    for pairs in seq.values():
        i = 0
        while i + 2 < len(pairs):
            if pairs[i][0] == pairs[i + 1][1] and pairs[i][1] == pairs[i + 1][0] and pairs[i + 2] == pairs[i]:
                count += 1
                i += 3
            else:
                i += 1
    return count


@dataclass(frozen=True)
class Pattern:
    key: str
    name: str
    kind: str       # Mnemosyne's vocabulary: "mistake" or "process"
    detect: object
    what: tuple[str, ...]
    read: tuple[str, ...]


# Fixed wording. Every line here is also an allowed report line, so keep them ASCII and under 100
# characters. This is the only place a pattern's text may come from.
PATTERNS = (
    Pattern("parser", "Command failed at the parser", "mistake", d_parser,
            ("What it is: a shell refused the command line, so it never ran.",),
            ("How to read it: heuristic, matched on the shell's own wording. Usually a quoting problem.",
             "It can't see a shell that words this differently, so it undercounts.")),
    Pattern("retry", "Retried straight after its own error", "mistake", d_retry,
            ("What it is: the same tool and command start ran again right after failing, with no",
             "reading or explanation between them."),
            ("How to read it: heuristic. A flaky step can justify a retry, and any long message between",
             "the two calls counts as a diagnosis even if it wasn't one, so it undercounts.")),
    Pattern("unverified", "Files edited, nothing run after", "process", d_unverified,
            ("What it is: code files changed and no command that could test them ran before the",
             "next ask."),
            ("How to read it: heuristic. Documentation edits are left out. It can't tell whether a",
             "command really tested the change, or whether this change could be tested at all.")),
    Pattern("background", "Turn ended with a background command running", "process", d_background,
            ("What it is: the agent stopped while a command it started in the background had not",
             "reported finishing."),
            ("How to read it: heuristic. The agent may have said so and meant to come back. Some",
             "formats don't record background commands, so it undercounts.")),
    Pattern("silent", "Turn ended with no reply", "process", d_silent,
            ("What it is: the last thing before the next ask was a tool call, with no message.",),
            ("How to read it: heuristic. The final exchange of a session isn't counted, because a file",
             "that just ends can't show why. It can't judge whether a message gave a real reason.")),
    Pattern("stall", "Long stall", "process", d_stall,
            ("What it is: a gap with nothing recorded while the agent owed the next move, longer than",
             "the stall limit."),
            ("How to read it: heuristic. It can't separate a hang from a slow command, a waiting",
             "approval prompt or a sleeping machine. Time after a finished turn isn't counted.")),
    Pattern("false_done", "Claimed done after a failed command", "mistake", d_false_done,
            ("What it is: the final message read as finished, and the last command had failed.",),
            ("How to read it: heuristic, from wording. That command may not have mattered, and a",
             "message that also mentions a problem isn't counted, so it undercounts.")),
    Pattern("question_edit", "Question answered with edits", "mistake", d_question_edit,
            ("What it is: the ask read as a question, and files changed before the next ask.",),
            ("How to read it: heuristic, from the ask's opening words. A polite request can read as a",
             "question. English only: other languages are left unclassified and don't count.")),
    Pattern("change_talk", "Change request answered with only talk", "mistake", d_change_talk,
            ("What it is: the ask read as a change, and nothing was edited or run.",),
            ("How to read it: heuristic. A reply ending in a question isn't counted, since it may be a",
             "fair clarification. A plan that was asked for looks the same.")),
    Pattern("run_not_run", "Run request with no command run", "mistake", d_run_not_run,
            ("What it is: the ask read as a run or a check, and no command ran.",),
            ("How to read it: heuristic. Reading the code may have answered a request to check it.",)),
    Pattern("stop_ignored", "Asked to stop or wait, kept acting", "mistake", d_stop_ignored,
            ("What it is: the ask read as stop or wait, and the agent then edited or ran something.",),
            ("How to read it: heuristic. Tidying up after a stop can be right, and it can't tell.",)),
    Pattern("correction", "User corrected or interrupted the agent", "mistake", d_correction,
            ("What it is: the user interrupted, or the next ask opened as a correction.",),
            ("How to read it: heuristic, from the ask's opening words. It says when, not why. A user",
             "can interrupt to add something, and a polite correction won't be seen.")),
    Pattern("flip", "Flip-flopped between two edits", "process", d_flip,
            ("What it is: the same edit was made, reversed and made again in one file.",),
            ("How to read it: heuristic. Only exact reversals count, so it undercounts. It can't see",
             "a choice that went back and forth in words or across different files.")),
    Pattern("recurring", "Same failure in more than one session", "mistake", None,
            ("What it is: a failed command with the same start and first error line in two or more",
             "sessions. The count is how many different failures did this."),
            ("How to read it: heuristic. Numbers are ignored in the comparison, but any other",
             "difference hides the match, so it undercounts.")),
)
PATTERN_BY_KEY = {p.key: p for p in PATTERNS}


def analyse(sessions: list[Session]) -> tuple[dict[str, dict[int, int]], Counter, Counter]:
    """``{pattern: {session label: count}}``, plus the correction breakdowns."""
    results: dict[str, dict[int, int]] = {p.key: {} for p in PATTERNS}
    prior: Counter = Counter()
    soon: Counter = Counter()
    signatures: dict[int, set[int]] = {}
    for s in sessions:
        for p in PATTERNS:
            count = p.detect(s) if p.detect else 0
            if count:
                results[p.key][s.label] = count
        for kind, gap in corrections(s):
            prior[kind] += 1
            bucket = "unknown" if gap is None else "under1" if gap < 60 else "under10" if gap < 600 else "over10"
            soon[bucket] += 1
        for _, _, a in _acts(s):
            if a.signature:
                signatures.setdefault(a.signature, set()).add(s.label)
    recurring = [labels for labels in signatures.values() if len(labels) > 1]
    for labels in recurring:
        for label in labels:
            results["recurring"][label] = results["recurring"].get(label, 0) + 1
    results["recurring_total"] = {0: len(recurring)} if recurring else {}
    return results, prior, soon


# ------------------------------------------------------------------------------- time by stage

def _signal(act: Action) -> str:
    """The stage an action points to: its command's (``Action.stage``), or Implement for a code edit."""
    if act.stage:
        return act.stage
    return IMPLEMENT if act.category == EDIT and not act.doc_only else ""


def _move(current: str | None, signal: str) -> str | None:
    """The stage after one action. Nothing but a Zethus script starts the first stage. An Orient
    script restarts Orient only after a PR, since later in the work it is pre-push's check or a
    lookup. A test runner starts Tests once implementing has begun."""
    if not signal:
        return current
    if signal == ORIENT:
        return ORIENT if current in (None, ORIENT, PR) else current
    if signal == TESTS:
        return TESTS if current in (IMPLEMENT, TESTS, DOCS, GATES, PR) else current
    if signal == IMPLEMENT:
        return IMPLEMENT if current is not None else None
    return signal


def stage_marks(s: Session) -> list[tuple[float, str]]:
    """When each stage started in ``s``, in order, as ``(time, stage)``. Research is not a script: it
    starts where the last Orient script of a run ended, if the next stage hasn't started by then."""
    marks: list[tuple[float, str]] = []
    current: str | None = None
    orient_end: float | None = None
    at: float | None = None
    for ex in s.exchanges:
        at = ex.start if ex.start is not None else at
        for act in ex.actions:
            at = act.start if act.start is not None else at
            if at is None:
                continue
            signal = _signal(act)
            new = _move(current, signal)
            if new != current:
                if current == ORIENT and orient_end is not None and orient_end < at:
                    marks.append((orient_end, RESEARCH))
                marks.append((at, new))
                current, orient_end = new, None
            if signal == ORIENT and current == ORIENT:
                end = act.end if act.end is not None else at
                orient_end = end if orient_end is None else max(orient_end, end)
    if current == ORIENT and orient_end is not None:
        marks.append((orient_end, RESEARCH))
    return marks


@dataclass
class StageTime:
    """Seconds of agent time and waiting time per stage, and the sessions each was seen in."""
    agent: Counter = field(default_factory=Counter)
    waiting: Counter = field(default_factory=Counter)
    seen: dict[str, set[int]] = field(default_factory=lambda: {k: set() for k in (*STAGES, BEFORE, NO_STAGE)})
    staged: int = 0         # timed sessions in which a stage was seen
    unknown: int = 0        # sessions with exchanges and no time per step


def stage_time(sessions: list[Session]) -> StageTime:
    """*Time by stage*: each exchange's span split at the stage marks inside it, and each gap to the
    next ask credited to the stage the agent stopped in, as Sign-off wait when that was Spec."""
    out = StageTime()
    for s in sessions:
        if not s.exchanges:
            continue
        if not s.timed:
            out.unknown += 1
            continue
        marks = stage_marks(s)
        times = [t for t, _ in marks]
        if marks:
            out.staged += 1
            for _, stage in marks:
                out.seen[stage].add(s.label)
        else:
            out.seen[NO_STAGE].add(s.label)

        def in_force(t: float) -> str:
            i = sum(1 for m in times if m <= t)
            return marks[i - 1][1] if i else (BEFORE if marks else NO_STAGE)

        before = 0.0
        for ex in s.exchanges:
            if ex.start is None or ex.end is None:
                continue
            cuts = [ex.start, *(t for t in times if ex.start < t < ex.end), ex.end]
            for a, b in zip(cuts, cuts[1:]):
                stage = in_force(a)
                out.agent[stage] += max(0.0, b - a)
                before += max(0.0, b - a) if stage == BEFORE else 0.0
        for ex, after in zip(s.exchanges, s.exchanges[1:]):
            if ex.end is None or after.start is None:
                continue
            stage = in_force(ex.end)
            stage = SIGNOFF if stage == SPEC else stage
            out.waiting[stage] += max(0.0, after.start - ex.end)
            before += max(0.0, after.start - ex.end) if stage == BEFORE else 0.0
            if stage == SIGNOFF:
                out.seen[SIGNOFF].add(s.label)
        if before:
            out.seen[BEFORE].add(s.label)
    return out


# ------------------------------------------------------------------------------- the report

WIDTH = 100
TEMPLATES = {
    "share": "{n} sessions: read {n}, partly read {n}, could not read {n}, no exchanges {n}. "
             "Not fully read: {pct}.",
    "skew_new": "The sessions not fully read are mostly the newest, so these counts lean toward older work.",
    "skew_old": "The sessions not fully read are mostly the oldest, so these counts lean toward newer work.",
    "cut_findings": "Shortened to fit {n} lines: {n} findings lost their session lists or breakdowns.",
    "cut_head": "Shortened to fit {n} lines: the session table and session lists became counts.",
    "cut_flag": "Every definition is kept at the end. --max-lines {n} shows the whole report.",
    "title": "# Agent session review",
    "intro1": "Fixed wording, counts, dates and session labels only. Nothing here came from a transcript.",
    "intro2": "Every pattern below is a heuristic, and a count of zero is not proof of anything.",
    "tally": "Sessions selected: {n}. Read: {n}. Partly read: {n}. Could not read: {n}. No exchanges: {n}.",
    "totals": "Exchanges: {n}. Time in the selected sessions: {dur}.",
    "dates_off": "Dates left out on request.",
    "dates": "Dates: {date} to {date}.",
    "h_sessions": "## Sessions",
    "row_head_d": "| Session | Date | Duration | Exchanges | Reading |",
    "row_rule_d": "|---|---|---|---|---|",
    "row_d": "| Session {n} | {date} | {dur} | {n} | {reading} |",
    "row_nodate_d": "| Session {n} | not known | {dur} | {n} | {reading} |",
    "row_head": "| Session | Duration | Exchanges | Reading |",
    "row_rule": "|---|---|---|---|",
    "row": "| Session {n} | {dur} | {n} | {reading} |",
    "unread": "Could not read, so its failures are unknown, not zero: {sessions}",
    "partly": "Only partly read, so its counts are too low: {sessions}",
    "empty": "No exchanges found, so nothing was checked: {sessions}",
    "unverified": "Read with a format that was not checked on a real session: {sessions}",
    "unread_n": "Could not read, so their failures are unknown, not zero: {n} sessions.",
    "partly_n": "Only partly read, so their counts are too low: {n} sessions.",
    "empty_n": "No exchanges found, so nothing was checked: {n} sessions.",
    "unverified_n": "Read with a format that was not checked on a real session: {n} sessions.",
    "h_pairing": "## What was asked and what happened",
    "pair_head": "| Asked for | Exchanges | Talk only | Read only | Edited | Ran commands | Verified |",
    "pair_rule": "|---|---|---|---|---|---|---|",
    "pair_row": "| {ask} | {n} | {n} | {n} | {n} | {n} | {n} |",
    "ends": "How turns ended: with a reply {n}, interrupted {n}, no reply {n}, session ended mid-turn {n}.",
    "acts": "Actions: shell {n}, file read {n}, file edit {n}, search {n}, web {n}, other {n}.",
    "h_patterns": "## Failure patterns",
    "none": "No pattern fired in what could be read. These detectors undercount, so that isn't health.",
    "none_read": "Nothing could be read, so nothing can be said about these sessions.",
    "p_head": "### {name} ({kind})",
    "seen": "Count: {n}. Sessions: {sessions}",
    "stall_limit": "Stall limit used: {n} minutes.",
    "after": "After: shell {n}, file read {n}, file edit {n}, search {n}, web {n}, other {n}, talk only {n}.",
    "soon": "How soon: under 1 minute {n}, 1 to 10 minutes {n}, over 10 minutes {n}, not known {n}.",
    "compact": "{name}: count {n}. Sessions: {sessions}",
    "count_only": "{name}: count {n}.",
    "not_seen": "Not seen: {names}",
    "h_defs": "## What each fired pattern means",
    "h_stages": "## Time by stage",
    "st_approx": "Approximate: stages are inferred from the Zethus scripts each session ran. See the end.",
    "st_head": "| Stage | Agent time | Waiting time | Sessions |",
    "st_rule": "|---|---|---|---|",
    "st_row": "| {stage} | {dur} | {dur} | {n} |",
    "st_not_seen": "Stages not seen: {stages}",
    "st_unknown": "Time unknown, so not in the table: {n} sessions, with no time recorded for each step.",
    "h_stage_defs": "## How time by stage is counted",
}
# *Time by stage*'s reading, at the end with the definitions, where the line limit never cuts it.
STAGE_NOTES = (
    "Orient starts at base-freshness, identity.py or a baseline-gates survey, and Research starts",
    "when the last of them ends. Spec starts at new-spec, Docs at docs-pointer-check, Gates at",
    "run-local-gates and PR at gh pr create. A code edit starts Implement, and a test runner's",
    "command after that starts Tests: pytest, unittest, or mvn, gradle, npm, go, cargo or dotnet test.",
    "An Orient script later in the work changes nothing, unless it follows a PR: then it is new work.",
    "Agent time runs from an ask to the last thing recorded before the next ask, and counts toward",
    "the stage in force at each moment. Waiting time runs from there to the next ask, and counts",
    "toward the stage the agent stopped in.",
    "Sign-off wait is the waiting after a spec was written and before anything was implemented, so",
    "Spec itself has no waiting time.",
    "Before the first stage is a session's time before its first Zethus script. No stage seen is a",
    "session that ran no Zethus script: its time is counted there, never as zero.",
    "Time unknown is a session whose store records no time for each step. A session that could not",
    "be read, or had no exchanges, is in none of these.",
    "How to read it: approximate. A stage begins where its script ran, not where the work turned, so",
    "time spent before a script ran counts toward the stage before it.",
)
# The run log's lines, checked like the report's (``ReviewLog``). One line per step.
LOG_TEMPLATES = {
    "start": "session-review: start mode={mode}",
    "limits": "session-review: limits listLimit={n} maxSessions={n} maxReportLines={n} maxTableRows={n} "
              "stallMinutes={n}",
    "found": "session-review: found {n} sessions",
    "selected": "session-review: selected {n} sessions",
    "read": "session-review: read {n}, partly read {n}, could not read {n}, no exchanges {n}",
    "report": "session-review: report {n} lines and {n} lines of definitions, shortened {flag}",
    "written": "session-review: report written",
    "stages": "session-review: time by stage: {n} sessions with a stage, {n} with no stage seen, {n} with time "
              "unknown",
    "census": "session-review: census of {n} sessions in {n} rows",
    "refused": "session-review: refused {code}",
    "usage": "session-review: usage error",
    "internal": "session-review: internal error {exc} at line {n}",
    "unlogged": "session-review: a log line failed its check and was not written",
    "exit": "session-review: exit {n} in {secs}s",
}
# ``census``: counts per store, layout and host version. Checked like the report before it prints.
CENSUS_TEMPLATES = {
    "c_title": "Session census: counts, file layouts and host versions only. No session text.",
    "c_order": "List numbers count from the most recently written, as in the list and a scan of all.",
    "c_head": "| Store | Layout | Host version | Sessions | List numbers | Read | Partly read "
              "| Could not read | No exchanges |",
    "c_rule": "|---|---|---|---|---|---|---|---|---|",
    "c_row": "| {store} | {layout} | {version} | {n} | {n} to {n} | {n} | {n} | {n} | {n} |",
    "c_none": "No local sessions found.",
}
REFUSALS = {"R1": "too many sessions", "R2": "report too long", "R3": "path inside git",
            "R4": "file exists", "R5": "stale listing", "R6": "vocabulary check", "R7": "internal error",
            "R8": "no such folder"}
# Built-in exception names: the only thing an internal error may say about what was raised.
BUILTIN_ERRORS = sorted(n for n, v in vars(builtins).items()
                        if isinstance(v, type) and issubclass(v, BaseException))
_PH = {
    "n": r"\d{1,9}",
    "dur": r"(?:\d+d )?(?:\d+h )?\d+m",
    "date": r"\d{4}-\d{2}-\d{2}",
    "sessions": r"Session \d+(?:, Session \d+)*[,.]",
    "reading": "|".join(re.escape(r) for r in (READ_OK, READ_UNVERIFIED, READ_PARTLY, READ_NONE, READ_EMPTY)),
    "ask": "|".join(re.escape(a) for a in ASK_KINDS),
    "name": "|".join(re.escape(p.name) for p in PATTERNS),
    "kind": "mistake|process",
    "pct": r"\d{1,3}%",
    "mode": "list|scan|census",
    "flag": "yes|no",
    "secs": r"\d{1,9}\.\d{3}",
    "code": "|".join(re.escape(f"{code} {name}") for code, name in REFUSALS.items()),
    "exc": "|".join(re.escape(n) for n in BUILTIN_ERRORS),
    "store": "|".join(re.escape(s.name) for s in STORES),
    "layout": "|".join(re.escape(n) for n in LAYOUTS),
    "version": rf"{VERSION_RE.pattern}|{re.escape(NO_VERSION)}",
    "stage": "|".join(re.escape(s) for s in (*STAGES, BEFORE, NO_STAGE)),
}
_NAMES = rf"(?:{_PH['name']})(?:; (?:{_PH['name']}))*[;.]"
_STAGE_LIST = rf"(?:{_PH['stage']})(?:; (?:{_PH['stage']}))*[;.]"
_LISTS = {"names": _NAMES, "stages": _STAGE_LIST}


def _template_regex(template: str, with_dates: bool) -> str | None:
    if "{date}" in template and not with_dates:
        return None
    out, pos = [], 0
    for m in re.finditer(r"\{(\w+)\}", template):
        out.append(re.escape(template[pos:m.start()]))
        out.append(_LISTS.get(m.group(1)) or f"(?:{_PH[m.group(1)]})")
        pos = m.end()
    return "".join(out) + re.escape(template[pos:])


def allowed_lines(with_dates: bool) -> re.Pattern:
    """The whole vocabulary: fixed lines with typed holes, and nothing else."""
    parts = [r for t in TEMPLATES.values() if (r := _template_regex(t, with_dates))]
    for p in PATTERNS:
        parts += [re.escape(line) for line in (*p.what, *p.read)]
    parts += [re.escape(line) for line in STAGE_NOTES]
    parts += [_PH["sessions"], _NAMES, _STAGE_LIST, ""]
    return re.compile("|".join(f"(?:{p})" for p in parts))


def _table_vocabulary(table: dict[str, str]) -> re.Pattern:
    return re.compile("|".join(f"(?:{_template_regex(t, True)})" for t in table.values()) + "|")


def log_vocabulary() -> re.Pattern:
    """Every line the run log may hold, after its time and run id: ``LOG_TEMPLATES`` and nothing else."""
    return _table_vocabulary(LOG_TEMPLATES)


class Refused(Exception):
    """A deliberate refusal: a code from ``REFUSALS`` and a fixed message holding nothing from a session."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class GuaranteeError(Exception):
    """The report failed its own check. The message is fixed, because the text may not be repeated."""


def check_report(text: str, with_dates: bool) -> None:
    """Refuse a report holding anything outside the vocabulary. Names no offending text."""
    allowed = allowed_lines(with_dates)
    if not text.isascii():
        raise GuaranteeError
    for line in text.split("\n"):
        if not allowed.fullmatch(line):
            raise GuaranteeError


def _duration(seconds: int) -> str:
    days, rest = divmod(max(0, seconds) // 60, 1440)
    hours, minutes = divmod(rest, 60)
    return (f"{days}d " if days else "") + (f"{hours}h " if days or hours else "") + f"{minutes}m"


def _fill(key: str, table: dict[str, str] | None = None, **values) -> str:
    """Fill a template's holes in order; ``n`` and ``date`` may repeat, so they take lists."""
    template = (table or TEMPLATES)[key]
    queues = {k: list(v) if isinstance(v, (list, tuple)) else [v] for k, v in values.items()}
    return re.sub(r"\{(\w+)\}", lambda m: str(queues[m.group(1)].pop(0)), template)


def _wrap(prefix_key: str, words: list[str], sep: str, end: str, **values) -> list[str]:
    """A template ending in a list, wrapped at the width, with the list's own separator."""
    hole = next(h for h in ("sessions", "names", "stages") if f"{{{h}}}" in TEMPLATES[prefix_key])
    lines, current = [], _fill(prefix_key, **values, **{hole: ""})
    for i, word in enumerate(words):
        piece = word + (end if i == len(words) - 1 else sep.rstrip())
        if len(current) + len(piece) + 1 > WIDTH:
            lines.append(current.rstrip())
            current = ""
        current += piece + (" " if i < len(words) - 1 else "")
    lines.append(current.rstrip())
    return lines


def _session_list(key: str, labels: list[int], **values) -> list[str]:
    return _wrap(key, [f"Session {n}" for n in sorted(labels)], ", ", ".", **values)


def _finding_lines(p: Pattern, results: dict, level: int, prior: Counter, soon: Counter) -> list[str]:
    """One fired pattern's finding at a cut level: 0 whole, 1 one line with its sessions, 2 its count
    alone. Its definition is never here, so no cut can lose it: it is in the appendix."""
    counts, total = results[p.key], _pattern_total(p.key, results)
    if level == 2:
        return [_fill("count_only", name=p.name, n=total)]
    if level == 1:
        return _session_list("compact", list(counts), name=p.name, n=total)
    lines = ["", _fill("p_head", name=p.name, kind=p.kind), *_session_list("seen", list(counts), n=total)]
    if p.key == "correction":
        lines.append(_fill("after", n=[prior[c] for c in (*CATEGORIES, TALK)]))
        lines.append(_fill("soon", n=[soon[b] for b in ("under1", "under10", "over10", "unknown")]))
    return lines


def _definition_lines(p: Pattern, stall: int) -> list[str]:
    lines = ["", _fill("p_head", name=p.name, kind=p.kind), *p.what, *p.read]
    if p.key == "stall":
        lines.append(_fill("stall_limit", n=stall))
    return lines


def _pattern_total(key: str, results: dict) -> int:
    if key == "recurring":
        return results["recurring_total"].get(0, 0)
    return sum(results[key].values())


def _pct(part: int, whole: int) -> str:
    """A whole percentage that never rounds a share to nothing, or to everything."""
    pct = round(100 * part / whole) if whole else 0
    if part and pct == 0:
        pct = 1
    if part < whole and pct == 100:
        pct = 99
    return f"{pct}%"


def skew(sessions: list[Session]) -> str | None:
    """``skew_new`` or ``skew_old``: more than half the sessions not fully read sit in the newer or
    the older half of the selection. Labels follow the list, so Session 1 was written most recently."""
    order = sorted(s.label for s in sessions)
    half = len(order) // 2
    if not half:
        return None
    newer, older = set(order[:half]), set(order[-half:])
    short = [s.label for s in sessions if s.reading in (READ_NONE, READ_PARTLY)]
    new, old = sum(n in newer for n in short), sum(n in older for n in short)
    if new * 2 > len(short) and new > old:
        return "skew_new"
    if old * 2 > len(short) and old > new:
        return "skew_old"
    return None


def _top_lines(sessions: list[Session]) -> list[str]:
    """The report's first lines: how much of the selection could be read, and which way it leans."""
    tally = Counter(s.reading for s in sessions)
    read = tally[READ_OK] + tally[READ_UNVERIFIED]
    lines = [_fill("share", n=[len(sessions), read, tally[READ_PARTLY], tally[READ_NONE], tally[READ_EMPTY]],
                   pct=_pct(tally[READ_NONE] + tally[READ_PARTLY], len(sessions)))]
    leaning = skew(sessions)
    if leaning:
        lines.append(TEMPLATES[leaning])
    return lines


def _head_lines(sessions: list[Session], with_dates: bool, max_rows: int, counts_only: bool = False) -> list[str]:
    tally = Counter(s.reading for s in sessions)
    read = tally[READ_OK] + tally[READ_UNVERIFIED]
    seconds = sum(s.seconds for s in sessions)
    lines = [TEMPLATES["title"], "", TEMPLATES["intro1"], TEMPLATES["intro2"], "",
             _fill("tally", n=[len(sessions), read, tally[READ_PARTLY], tally[READ_NONE], tally[READ_EMPTY]]),
             _fill("totals", n=sum(len(s.exchanges) for s in sessions), dur=_duration(seconds))]
    table = len(sessions) <= max_rows and not counts_only
    dated = [s.date for s in sessions if s.date]
    if not with_dates:
        lines.append(TEMPLATES["dates_off"])
    elif dated and not table:
        lines.append(_fill("dates", date=[min(dated).isoformat(), max(dated).isoformat()]))
    if table:
        lines += ["", TEMPLATES["h_sessions"], ""]
        lines += [TEMPLATES["row_head_d" if with_dates else "row_head"], TEMPLATES["row_rule_d" if with_dates else "row_rule"]]
        for s in sessions:
            nums = [s.label, len(s.exchanges)]
            dur = _duration(s.seconds)
            if with_dates and s.date:
                lines.append(_fill("row_d", n=nums, date=s.date.isoformat(), dur=dur, reading=s.reading))
            elif with_dates:
                lines.append(_fill("row_nodate_d", n=nums, dur=dur, reading=s.reading))
            else:
                lines.append(_fill("row", n=nums, dur=dur, reading=s.reading))
    notes = (("unread", READ_NONE), ("partly", READ_PARTLY), ("empty", READ_EMPTY), ("unverified", READ_UNVERIFIED))
    flagged = [(key, [s.label for s in sessions if s.reading == reading]) for key, reading in notes]
    flagged = [(key, labels) for key, labels in flagged if labels]
    if flagged:
        lines.append("")
        for key, labels in flagged:
            lines += [_fill(f"{key}_n", n=len(labels))] if counts_only else _session_list(key, labels)
    return lines


def _pairing_lines(sessions: list[Session]) -> list[str]:
    exchanges = [ex for s in sessions for ex in s.exchanges]
    lines = ["", TEMPLATES["h_pairing"], "", TEMPLATES["pair_head"], TEMPLATES["pair_rule"]]
    for kind in ASK_KINDS:
        group = [ex for ex in exchanges if ex.ask == kind]
        if group:
            reads = sum(bool(ex.actions) and all(a.category in (READ, SEARCH) for a in ex.actions) for ex in group)
            lines.append(_fill("pair_row", ask=kind, n=[
                len(group), sum(not ex.actions for ex in group), reads, sum(_edited(ex) for ex in group),
                sum(_ran(ex) for ex in group), sum(any(a.verifies for a in ex.actions) for ex in group)]))
    ended = Counter(ex.ended for ex in exchanges)
    categories = Counter(a.category for s in sessions for _, _, a in _acts(s))
    lines += ["", _fill("ends", n=[ended[REPLY], ended[INTERRUPTED], ended[SILENT], ended[OPEN]]),
              _fill("acts", n=[categories[c] for c in CATEGORIES])]
    return lines


def _stage_lines(timing: StageTime) -> list[str]:
    """*Time by stage*: one row per stage seen, with agent time, waiting time and its sessions, then
    the stages not seen. A stage not seen is named, never shown as zero minutes."""
    lines = ["", TEMPLATES["h_stages"], "", TEMPLATES["st_approx"]]
    rows = [k for k in (*STAGES, BEFORE, NO_STAGE) if timing.seen[k]]
    if rows:
        lines += ["", TEMPLATES["st_head"], TEMPLATES["st_rule"]]
        lines += [_fill("st_row", stage=k, dur=[_duration(int(timing.agent[k])), _duration(int(timing.waiting[k]))],
                        n=len(timing.seen[k])) for k in rows]
        missing = [k for k in STAGES if not timing.seen[k]]
        if missing:
            lines += ["", *_wrap("st_not_seen", missing, "; ", ".")]
    if timing.unknown:
        lines += ["", _fill("st_unknown", n=timing.unknown)]
    return lines


def render(sessions: list[Session], stall_minutes: int, with_dates: bool, max_lines: int, max_rows: int) -> str:
    """The report, from fixed lines, integers, dates and session labels. Takes no transcript text.

    ``max_lines`` bounds everything above the definitions appendix. To fit it, findings lose their
    detail from the least frequent up (first to one line with their sessions, then to a count), then
    the session table and session lists become counts. A definition is never cut. If it still doesn't
    fit, the report comes back longer than the limit, and ``cmd_scan`` refuses it (R2).
    """
    results, prior, soon = analyse(sessions)
    fired = sorted((p for p in PATTERNS if results[p.key]), key=lambda p: -_pattern_total(p.key, results))
    missing = [p.name for p in PATTERNS if not results[p.key]]
    appendix = ["", TEMPLATES["h_defs"], *(line for p in fired for line in _definition_lines(p, stall_minutes))] \
        if fired else []
    exchanged = any(s.exchanges for s in sessions)
    stages = _stage_lines(stage_time(sessions)) if exchanged else []
    if exchanged:
        appendix += ["", TEMPLATES["h_stage_defs"], "", *STAGE_NOTES]
    readable = any(s.reading in (READ_OK, READ_UNVERIFIED, READ_PARTLY) for s in sessions)

    def assemble(levels: list[int], counts_only: bool, cut: list[str]) -> list[str]:
        body = [*_top_lines(sessions), *cut, "", *_head_lines(sessions, with_dates, max_rows, counts_only)]
        if exchanged:
            body += _pairing_lines(sessions) + stages
        body += ["", TEMPLATES["h_patterns"]]
        if not fired:
            body += ["", TEMPLATES["none" if readable else "none_read"]]
        short: list[str] = []
        for p, level in zip(fired, levels):
            (short if level else body).extend(_finding_lines(p, results, level, prior, soon))
        if short:
            body += ["", *short]
        if missing and fired:
            body += ["", *_wrap("not_seen", missing, "; ", ".")]
        return body

    levels = [0] * len(fired)
    counts_only = False
    whole = assemble(levels, counts_only, [])
    body = whole
    steps = [(i, level) for level in (1, 2) for i in range(len(fired) - 1, -1, -1)] + [(None, None)]
    for i, level in steps:
        if len(body) <= max_lines:
            break
        if i is None:
            counts_only = True
        else:
            levels[i] = level
        cut = []
        if any(levels):
            cut.append(_fill("cut_findings", n=[max_lines, sum(1 for lv in levels if lv)]))
        if counts_only:
            cut.append(_fill("cut_head", n=max_lines))
        cut.append(_fill("cut_flag", n=len(whole)))
        body = assemble(levels, counts_only, cut)
    return "\n".join(body + appendix) + "\n"


def report_lines(text: str) -> tuple[int, int]:
    """``(lines the limit counts, lines of the appendix)`` in a rendered report. The appendix is the
    fired patterns' definitions and how *Time by stage* is counted, whichever comes first."""
    lines = text.split("\n")[:-1]
    heads = [lines.index(TEMPLATES[k]) for k in ("h_defs", "h_stage_defs") if TEMPLATES[k] in lines]
    if not heads:
        return len(lines), 0
    at = min(heads)
    at -= 1 if at and lines[at - 1] == "" else 0
    return at, len(lines) - at


# ------------------------------------------------------------------------------- output

def inside_git_tree(path: Path) -> bool:
    return any((folder / ".git").exists() for folder in path.parents)


def default_output() -> Path:
    folder = Path.home() / "session-review-reports"
    target = folder / "session-review.md"
    n = 1
    while target.exists():
        n += 1
        target = folder / f"session-review-{n}.md"
    return target


def write_report(path: Path, text: str, overwrite: bool, default: bool) -> None:
    if default:
        path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w" if overwrite else "x", encoding="ascii", newline="\n") as fh:
        fh.write(text)


# ------------------------------------------------------------------------------- the run log

class ReviewLog:
    """``session-review.log``, one line per step, each matched against ``LOG_TEMPLATES`` before it is
    written. A line that fails is replaced by the fixed ``unlogged`` line, so a bug shows without its
    text. The time and run id in front of each line come from ``RunLog``, from the clock and the pid.
    Never raises: a log that can't be written must not cost a run."""

    def __init__(self) -> None:
        self.run = RunLog(run_log_path(None, LOG_ENV, "session-review.log"))
        self.allowed = log_vocabulary()

    def __call__(self, key: str, **values) -> None:
        if not self.run.enabled:
            return
        line = _fill(key, LOG_TEMPLATES, **values)
        if not (line.isascii() and self.allowed.fullmatch(line)):
            line = LOG_TEMPLATES["unlogged"]
        self.run(line)

    def finish(self, code: int) -> None:
        """``session-review: exit <code> in <seconds>s``, the shape every Zethus run log ends with."""
        self("exit", n=code, secs=f"{self.run.elapsed():.3f}")
        self.run.close()


def _say(message: str) -> None:
    """A refusal or a usage error, on both streams: a caller that keeps only one still sees it."""
    print(message)
    print(message, file=sys.stderr)


def _where(exc: BaseException) -> tuple[str, int]:
    """The built-in type ``exc`` is (its own class, or the nearest built-in it derives from), and the
    last line of this script it was raised through. Neither can hold session text; the message is
    never read."""
    name = next((c.__name__ for c in type(exc).__mro__ if vars(builtins).get(c.__name__) is c), "Exception")
    here = os.path.normcase(os.path.abspath(__file__))
    line = 0
    for frame, lineno in traceback.walk_tb(exc.__traceback__):
        if os.path.normcase(os.path.abspath(frame.f_code.co_filename)) == here:
            line = lineno
    return name, line


# ------------------------------------------------------------------------------- cli

def limits(args: argparse.Namespace) -> dict[str, int]:
    config, _ = load_config(find_repo_root(), args.config)
    out = {}
    for key, default in DEFAULTS.items():
        flag = getattr(args, key, None)
        value = flag if flag is not None else cfg(config, f"sessionReview.{key}", default)
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            raise UsageError(f"{key} must be a positive whole number")
        out[key] = value
    return out


def parse_roots(pairs: list[str] | None) -> dict[str, Path]:
    names = {s.name for s in STORES}
    roots = {}
    for pair_ in pairs or []:
        name, sep, value = pair_.partition("=")
        if not sep or name not in names:
            raise UsageError(f"--root takes STORE=PATH, with STORE one of: {', '.join(sorted(names))}")
        roots[name] = Path(value)
    return roots


def listing_key(found: list[Candidate]) -> str:
    return hashlib.sha256(",".join(c.handle for c in found).encode()).hexdigest()[:8]


def _screen_title(text: str) -> str:
    """One printable line. A title is untrusted text, and may hold terminal escapes."""
    clean = "".join(ch for ch in " ".join(text.split()) if ch.isprintable())
    return clean[:60] + ("..." if len(clean) > 60 else "")


def cmd_list(args: argparse.Namespace, log: ReviewLog) -> int:
    lim = limits(args)
    log("limits", n=[lim[k] for k in DEFAULTS])
    found = discover(args.store, parse_roots(args.root))
    log("found", n=len(found))
    if not found:
        print("No local sessions found. A cloud-agent session has no local store to read.")
        return 0
    print("On screen only: titles below can name your work, and they never reach the report.")
    print(f"Listing key: {listing_key(found)} (needed only when selecting by number)")
    print(f"{'#':>3}  {'Date':10}  {'Start':5}  {'Duration':8}  {'Exch.':>5}  {'Store':11}  {'Handle':8}  Title")
    for number, candidate in enumerate(found[:lim["listLimit"]], 1):
        session, title = read_session(candidate, number, lim["stallMinutes"] * 60)
        try:
            stamp = dt.datetime.fromtimestamp(candidate.mtime())
            date, start = stamp.date().isoformat(), "-"
        except OSError:
            date, start = "?", "-"
        if session.reading == READ_NONE:
            print(f"{number:>3}  {date:10}  {start:5}  {'-':8}  {'-':>5}  {candidate.store.name:11}  "
                  f"{candidate.handle:8}  (could not read)")
            continue
        if session.first is not None:
            stamp = dt.datetime.fromtimestamp(session.first)
            date, start = stamp.date().isoformat(), stamp.strftime("%H:%M")
        print(f"{number:>3}  {date:10}  {start:5}  {_duration(session.seconds):8}  {len(session.exchanges):>5}  "
              f"{candidate.store.name:11}  {candidate.handle:8}  {_screen_title(title)}")
    if len(found) > lim["listLimit"]:
        print(f"{len(found) - lim['listLimit']} older session(s) not shown; raise --limit to list them.")
    if len(found) > lim["maxSessions"]:
        print(f"{len(found)} sessions in all, over scan's limit of {lim['maxSessions']}: to scan every one, "
              f"pass --select all --max-sessions {len(found)} to scan.")
    return 0


def select(found: list[Candidate], spec: str, key: str | None) -> list[tuple[int, Candidate]]:
    """Resolve ``--select`` to ``(list number, session)``. Any bad token refuses the whole scan."""
    numbered = list(enumerate(found, 1))
    if not found:
        raise UsageError("no local sessions found, so there is nothing to select")
    if spec.strip().lower() == "all":
        return numbered
    by_handle = {c.handle: (n, c) for n, c in numbered}
    picked: dict[int, Candidate] = {}
    uses_numbers = False
    for token in filter(None, (t.strip() for t in spec.split(","))):
        if re.fullmatch(r"\d+(-\d+)?", token) and token not in by_handle:
            uses_numbers = True
            low, _, high = token.partition("-")
            for n in range(int(low), int(high or low) + 1):
                if not 1 <= n <= len(found):
                    raise UsageError(f"no session numbered {n} in the list")
                picked[n] = found[n - 1]
        elif token in by_handle:
            n, candidate = by_handle[token]
            picked[n] = candidate
        else:
            raise UsageError("--select takes list numbers, ranges like 2-5, handles, or the word all")
    if uses_numbers and key is None:
        raise UsageError("selecting by number needs --listing, with the key the list printed")
    if uses_numbers and key != listing_key(found):
        raise Refused("R5", "The sessions changed since that list, so its numbers may not match. "
                            "List them again, or select by handle.")
    if not picked:
        raise UsageError("--select named no session")
    return sorted(picked.items())


def cmd_scan(args: argparse.Namespace, log: ReviewLog) -> int:
    if args.scan_limit is not None:
        value = args.scan_limit if args.scan_limit.isdigit() else "<n>"
        raise UsageError(f"scan takes --max-sessions, not --limit, which is how many sessions list shows. "
                         f"Pass --max-sessions {value}.")
    lim = limits(args)
    log("limits", n=[lim[k] for k in DEFAULTS])
    found = discover(args.store, parse_roots(args.root))
    log("found", n=len(found))
    picked = select(found, args.select, args.listing)
    log("selected", n=len(picked))
    if len(picked) > lim["maxSessions"]:
        raise Refused("R1", f"{len(picked)} sessions selected, over the limit of {lim['maxSessions']}. "
                            f"Pass --max-sessions {len(picked)} to scan them all, or select fewer.")
    default = args.output is None
    path = default_output() if default else Path(args.output)
    resolved = path.resolve()
    if inside_git_tree(resolved) and not args.allow_inside_git:
        raise Refused("R3", "That report path is inside a git working tree, where it could be committed by "
                            "accident. Pass --output with a path outside one, or --allow-inside-git.")
    if resolved.exists() and not args.overwrite:
        raise Refused("R4", "A file is already at that path. Pass another --output, or --overwrite.")
    if not default and not resolved.parent.is_dir():
        raise Refused("R8", "The folder for that report path does not exist. Pass --output with a path in "
                            "a folder that does.")

    stall_seconds = lim["stallMinutes"] * 60
    sessions = []
    mapping = []
    for label, (number, candidate) in enumerate(picked, 1):
        session, _ = read_session(candidate, label, stall_seconds)
        sessions.append(session)
        mapping.append(f"Session {label} = #{number} ({candidate.handle})"
                       + (f": could not read, {session.reason}" if session.reading == READ_NONE else ""))
    tally = Counter(s.reading for s in sessions)
    log("read", n=[tally[READ_OK] + tally[READ_UNVERIFIED], tally[READ_PARTLY], tally[READ_NONE], tally[READ_EMPTY]])
    timing = stage_time(sessions)
    log("stages", n=[timing.staged, len(timing.seen[NO_STAGE]), timing.unknown])
    text = render(sessions, lim["stallMinutes"], not args.no_date, lim["maxReportLines"], lim["maxTableRows"])
    try:
        check_report(text, not args.no_date)
    except GuaranteeError:
        raise Refused("R6", "The report failed its vocabulary check, so nothing was written. This is a bug "
                            "in the script; the report is withheld, not repaired.") from None
    used, definitions = report_lines(text)
    log("report", n=[used, definitions], flag="yes" if "\nShortened to fit " in "\n" + text else "no")
    if used > lim["maxReportLines"]:
        raise Refused("R2", f"The report needs {used} lines, over the limit of {lim['maxReportLines']}. "
                            f"Pass --max-lines {used}, or select fewer sessions.")
    write_report(resolved, text, args.overwrite, default)
    log("written")
    print("\n".join(mapping))
    print(f"Report written: {resolved}")
    print("Hand over that file as written. Don't summarise it, add to it, or rewrite it.")
    return 0


def census_lines(found: list[Candidate], stall_seconds: float) -> list[str]:
    """Counts per store, file layout and host version, with the span of list numbers each covers.
    Holds no title, handle, path or text: only what ``CENSUS_TEMPLATES`` allows."""
    if not found:
        return [CENSUS_TEMPLATES["c_none"]]
    rows: dict[tuple[str, str, str], tuple[list[int], Counter]] = {}
    for number, candidate in enumerate(found, 1):
        session, _ = read_session(candidate, number, stall_seconds)
        numbers, tally = rows.setdefault((candidate.store.name, candidate.layout, host_version(candidate)),
                                         ([], Counter()))
        numbers.append(number)
        tally[session.reading] += 1
    lines = [CENSUS_TEMPLATES["c_title"], CENSUS_TEMPLATES["c_order"], "",
             CENSUS_TEMPLATES["c_head"], CENSUS_TEMPLATES["c_rule"]]
    for (store, layout, version), (numbers, t) in sorted(rows.items(), key=lambda kv: min(kv[1][0])):
        lines.append(_fill("c_row", CENSUS_TEMPLATES, store=store, layout=layout, version=version, n=[
            len(numbers), min(numbers), max(numbers), t[READ_OK] + t[READ_UNVERIFIED], t[READ_PARTLY],
            t[READ_NONE], t[READ_EMPTY]]))
    return lines


def cmd_census(args: argparse.Namespace, log: ReviewLog) -> int:
    lim = limits(args)
    found = discover(args.store, parse_roots(args.root))
    log("found", n=len(found))
    lines = census_lines(found, lim["stallMinutes"] * 60)
    allowed = _table_vocabulary(CENSUS_TEMPLATES)
    if not all(line.isascii() and allowed.fullmatch(line) for line in lines):
        raise Refused("R6", "The census failed its vocabulary check, so nothing was printed. This is a bug "
                            "in the script.")
    log("census", n=[len(found), max(0, len(lines) - 5)])
    print("\n".join(lines))
    return 0


class ReviewParser(argparse.ArgumentParser):
    """argparse, with a usage error on both streams and in the run log, like every other refusal."""

    review_log: ReviewLog | None = None

    def error(self, message: str):
        self.print_usage(sys.stderr)
        _say(f"session-review: {message}")
        if self.review_log is not None:
            self.review_log("usage")
        self.exit(2)


def build_parser(log: ReviewLog) -> ReviewParser:
    parser = ReviewParser(prog="session-review", description="List local agent sessions, then scan "
                          "selected ones into a generic failure-pattern report.")
    parser.review_log = log
    sub = parser.add_subparsers(dest="command", required=True)
    store_names = [s.name for s in STORES]
    for name in ("list", "scan", "census"):
        p = sub.add_parser(name)
        p.review_log = log
        p.add_argument("--store", action="append", choices=store_names, help="only this store (repeatable)")
        p.add_argument("--root", action="append", metavar="STORE=PATH", help="read this store from PATH")
        p.add_argument("--config", help="the Zethus config (default: the usual resolution order)")
        p.add_argument("--stall-minutes", dest="stallMinutes", type=int)
    sub.choices["list"].add_argument("--limit", dest="listLimit", type=int, help="how many to show")
    scan = sub.choices["scan"]
    scan.add_argument("--select", required=True, help="numbers, ranges, handles, or the word all")
    scan.add_argument("--listing", help="the key the list printed; required when selecting by number")
    scan.add_argument("--no-date", action="store_true", help="leave every date out of the report")
    scan.add_argument("--output", help="report path (default: a new file in ~/session-review-reports)")
    scan.add_argument("--overwrite", action="store_true", help="replace an existing file at --output")
    scan.add_argument("--allow-inside-git", action="store_true", help="allow a path inside a git working tree")
    scan.add_argument("--max-sessions", dest="maxSessions", type=int, help="how many sessions one scan may read")
    scan.add_argument("--max-lines", dest="maxReportLines", type=int,
                      help="the report's line limit, not counting the definitions at its end")
    scan.add_argument("--max-table-rows", dest="maxTableRows", type=int)
    scan.add_argument("--limit", dest="scan_limit", help=argparse.SUPPRESS)   # list's flag: refused by name
    return parser


COMMANDS = {"list": cmd_list, "scan": cmd_scan, "census": cmd_census}


def main(argv: list[str] | None = None) -> int:
    log = ReviewLog()
    try:
        args = build_parser(log).parse_args(argv)
    except SystemExit as exc:           # --help, or a usage error argparse found
        log.finish(exc.code if isinstance(exc.code, int) else 2)
        raise
    log("start", mode=args.command)
    try:
        code = COMMANDS[args.command](args, log)
    except UsageError as exc:
        _say(f"session-review: {exc}")
        log("usage")
        code = 2
    except Refused as exc:
        _say(f"session-review: refused ({exc.code}): {exc}")
        log("refused", code=f"{exc.code} {REFUSALS[exc.code]}")
        code = 1
    except Exception as exc:            # a message or a traceback here could quote a session
        name, line = _where(exc)
        _say(f"session-review: refused (R7): stopped on an internal error, {name} at line {line} of "
             "session-review.py. Nothing was written, and its message is withheld because it could quote "
             "a session.")
        log("internal", exc=name, n=line)
        log("refused", code="R7 internal error")
        code = 1
    log.finish(code)
    return code


if __name__ == "__main__":
    sys.exit(main())
