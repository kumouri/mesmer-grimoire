#!/usr/bin/env python3
"""One-use outbound approvals from question-tool results; see docs/outbound-approval.md.

Only a successful question result can mint an approval. Bind it to the session,
checkout, exact tool arguments, HEAD, refs, remote configuration and working diff.
No subprocess uses a shell. This is a process guard, not a sandbox against an agent
deliberately changing hooks or hiding shell code.

It refuses only what it can read: an approval it recorded that is now stale or no
longer matches the call, a picker answer that held, and any unapproved call in a
session whose host has already delivered a readable answer. When it cannot read an
answer at all (no question tool in the session, a result shape it doesn't know, no
result delivered, broken hook input) a refusal would be a wall the person cannot
open from where they are. It then lets the call through, says once that this host
is chat-approval only, and the agent's prose rule applies: ask in chat, proceed only
on the person's explicit yes.

Answers it can read: a picker label as plain text (``Push``, ``Hold``, optionally with
`` (Recommended)``); VS Code's ``vscode_askQuestions`` JSON (``{"answers": {header:
{"selected": [...], "freeText": ..., "skipped": ...}}}``, read from VS Code's own source);
and a chat reply. For a chat reply, the agent's last message carries exactly one
``ZETHUS_APPROVAL:`` line and the person's next prompt (``userPromptSubmitted``) answers
it: a plain yes mints the same bound, one-use approval, a hold refuses, and anything
else is unreadable. That needs the host to give the hook the agent's last message (a
transcript path or a last-message field); without one, nothing is minted.

What it holds: a push, a force push, a PR creation and a rebase, ``git pull --rebase`` included
(:func:`pull_rebases`: it rewrites the branch and drops its merges from the base). A plain ``git merge`` into
the checked-out branch is none of these, and is never held, whatever a branch name or message in it
says (:func:`base_merge`): it is how Zethus brings a stale branch up to date, by default, and it
rewrites and publishes nothing. ``--continue`` and ``--abort`` go through the same way. The push
that follows is an ordinary push, held as every push is.

What counts as a push is read from the command a shell call runs, at its command positions
(:func:`shell_label`), never from a quoted body or a description: a Jira or Confluence write, or a
commit message, that only mentions ``git push`` is not held. Non-shell tools are held only for PR
creation, by tool name.

The checkout is the one the call names: the tool's cwd argument, else ``git -C <repo>`` or one
leading ``Set-Location <repo>;`` / ``cd <repo>;`` / ``cd <repo> &&``, resolved against the event
cwd. That cwd may be a workspace folder holding several repositories and not itself a checkout
(IntelliJ workspaces), and some shell tools take no cwd at all, so the command must be able to
carry it; every git call the hook makes runs in that named checkout.

Every event is logged first, one JSON line, flushed per line, to
``~/.copilot/zethus/logs/approval-guard.log`` (``$ZETHUS_APPROVAL_GUARD_LOG`` moves it,
``off`` stops it): mode, hook event name, top-level keys, tool name, argument and result
keys with clipped, redacted values, then the decision. It exists to capture what each
host really sends, so stricter checks are built on real payloads rather than guesses. Both
rows carry ``ts`` to the millisecond and ``run``, one id per invocation, so they join; the
decision row also carries ``ms``, the handler's time (docs/check-cost.md §3).

Off switch: ``ZETHUS_APPROVAL_GUARD=off`` in the host's environment, or an empty file at
``~/.copilot/zethus/approval-guard.off``. Either makes every call go through (still
logged) until it is removed.

Modes (the one argument): ``pre`` (preToolUse), ``post`` (postToolUse), ``prompt``
(userPromptSubmitted).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

# The question tools as hook payloads and agent tool lists name them: ``ask_user`` (Copilot CLI),
# ``vscode_askQuestions`` (VS Code's tool id; ``vscode/askQuestions`` is its tools-list reference,
# both from microsoft/vscode askQuestionsTool.ts), ``ask_questions`` (the Copilot language server
# that IntelliJ runs maps it to ``ask_user``), ``AskUserQuestion`` (Claude Code) and
# ``request_user_input`` (Codex). The agent's ``tools:`` list names every one of them.
QUESTIONS = {"ask_user", "AskUserQuestion", "vscode/askQuestions", "vscode_askQuestions",
             "ask_questions", "request_user_input"}
SHELLS = {"bash", "powershell", "Bash", "run_in_terminal", "terminal",
          "execute", "exec_command", "shell", "run_shell_command"}
# Shell text is split into commands at these characters (outside quotes); a command's first word
# decides what it is. Wrappers and keywords before it are skipped; INNER_FLAGS introduce a nested
# command (``bash -c "..."``, ``powershell -Command ...``, ``cmd /c ...``).
OPERATOR_CHARS = frozenset(";()<>|&`")
WRAPPERS = {"env", "command", "exec", "sudo", "time", "nohup", "call", "xargs"}
KEYWORDS = {"then", "do", "else", "elif", "if", "while", "until", "{", "}", "!"}
SHELL_HOSTS = {"bash", "sh", "zsh", "pwsh", "powershell", "cmd"}
INNER_FLAGS = {"-c", "-lc", "-command", "/c", "/k"}
GIT_VALUE_FLAGS = {"-c", "--git-dir", "--work-tree", "--namespace"}
ASSIGN_RE = re.compile(r"[a-z_][a-z0-9_]*=")
MARKER = "ZETHUS_APPROVAL:"
TTL = 900
LABELS = ("Push", "Force push", "Open PR", "Rebase", "Hold")
LOG_ENV = "ZETHUS_APPROVAL_GUARD_LOG"
OFF_ENV = "ZETHUS_APPROVAL_GUARD"
CLIP = 300           # characters kept of each logged value
MAX_REPLY = 280      # a longer prompt is a new instruction, not an answer to the proposal
# A chat reply approves when it is short and plainly says yes or names the action.
AFFIRM_RE = re.compile(r"\b(?:yes|yep|yeah|yup|y|approved?|go ahead|go for it|do it|proceed"
                       r"|ok(?:ay)?|sure|confirm(?:ed)?|lgtm|ship it)\b")
ACTION_RE = {"Push": r"\bpush\b", "Force push": r"\bforce\b", "Rebase": r"\brebase\b",
             "Open PR": r"\b(?:open|pr|pull request)\b"}
HOLD_RE = re.compile(r"\b(?:no|nope|hold|stop|cancel|abort|never|dont|do not|don't)\b"
                     r"|\bnot available to respond\b")
HESITATE_RE = re.compile(r"n't\b|\b(?:not|wait|later|instead|but|first|unless|until|before"
                         r"|after|if|revise|change|hmm|maybe)\b")
# Values under these keys are never logged, whatever they hold.
SECRET_KEY_RE = re.compile(r"token|secret|password|passwd|credential|authorization|api_?key|cookie", re.I)
SECRET_RES = (
    (re.compile(r"(://)[^/\s:@]+:[^/\s@]+@"), r"\1***@"),
    (re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|xox[abprs]-[A-Za-z0-9-]{10,}"
                r"|sk-[A-Za-z0-9_-]{16,}|AKIA[0-9A-Z]{16}|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_.-]{10,})"), "***"),
    (re.compile(r"(?i)\b(bearer|basic|token)\s+[A-Za-z0-9._~+/=-]{8,}"), r"\1 ***"),
    (re.compile(r"(?i)\b(token|password|passwd|secret|api[_-]?key|authorization)(\s*[=:]\s*)\S+"), r"\1\2***"),
)
CHAT_ONLY = ("Zethus: this host is chat-approval only (no question-tool answer the approval hook "
             "can read), so the hook let this through. Ask in chat first, showing the same evidence "
             "the question would, and proceed only on the person's explicit yes.")


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def fields(event: dict) -> tuple[str, dict]:
    name = event.get("toolName", event.get("tool_name", ""))
    args = event.get("toolArgs", event.get("tool_input", {}))
    if isinstance(args, str):
        args = json.loads(args)
    if not isinstance(args, dict):
        raise ValueError("tool arguments must be an object")
    return str(name), args


def action(name: str, args: dict) -> str:
    if re.search(r"(?:create.*pull_request|pull_request.*create)", name, re.I):
        return "Open PR"
    if name not in SHELLS:
        return ""
    if base_merge(args):
        return ""
    return strongest({shell_label(text) for text in run_texts(args)})


def run_texts(args: dict) -> list[str]:
    """The strings a shell call runs: every string argument except the ones that only describe or
    place the call (``NOT_RUN``). Hosts put the command in ``command``, ``script``, ``commands`` or
    ``input``; an unknown key stays in, so a new host's field cannot hide a push."""
    texts = []
    for key, value in args.items():
        if key in NOT_RUN:
            continue
        for item in (value if isinstance(value, list) else [value]):
            if isinstance(item, str):
                texts.append(item)
    return texts


def norm(word: str) -> str:
    return re.sub(r"[\\`'\"]", "", word).lower()


def shell_label(text: str, depth: int = 0) -> str:
    """The outbound action a shell text runs, read at command positions only.

    The text is split into shell words (quotes kept, so a quoted body is one word) and into
    commands at ``;``, ``&&``, ``||``, ``|``, ``(``, ``)`` and backticks. Only a command's first word
    decides what it is, so ``jira comment --body "run git push later"`` runs no push, while
    ``bash -c "git push"``, ``cmd /c``, ``Invoke-Expression`` and wrappers such as ``env`` or
    ``sudo`` are read as the command they run. Text that cannot be split into words is read by
    :func:`loose_label`, the old whole-text match, so an unreadable form is held, not passed.
    """
    if depth > 4:
        return loose_label(text)
    # A newline is read both as a command break and as a space, so a push cannot hide behind
    # either reading ("git\npush" and "cd x\ngit push" are both held).
    readings = {text.replace("\r", ";").replace("\n", ";"), text.replace("\r", " ").replace("\n", " ")}
    labels = {split_label(reading, depth) for reading in readings}
    return strongest(labels)


def strongest(labels: set[str]) -> str:
    return next((label for label in ("Force push", "Push", "Open PR", "Rebase") if label in labels), "")


def split_label(text: str, depth: int) -> str:
    lexer = shlex.shlex(text, posix=False, punctuation_chars="".join(sorted(OPERATOR_CHARS)))
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        tokens = list(lexer)
    except ValueError:
        return loose_label(text)
    segments: list[list[str]] = [[]]
    for token in tokens:
        if set(token) <= OPERATOR_CHARS:
            segments.append([])
        else:
            segments[-1].append(token)
    return strongest({segment_label(words, depth) for words in segments if words})


def segment_label(raw: list[str], depth: int) -> str:
    words = [norm(w) for w in raw]
    i, wrapped = 0, False
    while i < len(words):
        if ASSIGN_RE.match(words[i]) or words[i] in WRAPPERS or words[i] in KEYWORDS:
            wrapped, i = True, i + 1
        elif wrapped and words[i].startswith("-"):
            i += 1
        else:
            break
    if i >= len(words):
        return ""
    # The command's name, whether bare, a path to git.exe or quoted.
    head = re.sub(r"\.exe$", "", re.split(r"[\\/]", strip_quotes(raw[i]))[-1].lower())
    rest, raw_rest = words[i + 1:], raw[i + 1:]
    if head == "git":
        return git_label(rest)
    if head == "gh":
        return gh_label(rest)
    if head in ("iex", "invoke-expression"):
        return shell_label(strip_quotes(" ".join(raw_rest)), depth + 1)
    if head in SHELL_HOSTS:
        for j, word in enumerate(rest):
            if word in INNER_FLAGS:
                return shell_label(strip_quotes(" ".join(raw_rest[j + 1:])), depth + 1)
    return ""


def git_label(args: list[str]) -> str:
    i = 0
    while i < len(args) and args[i].startswith("-"):
        i += 2 if args[i] in GIT_VALUE_FLAGS else 1  # global options before the subcommand
    if i >= len(args):
        return ""
    sub, rest = args[i], args[i + 1:]
    if sub == "push":
        forced = any(a.startswith(("--force", "+")) or a == "--mirror" or re.fullmatch(r"-[a-z]*f[a-z]*", a)
                     for a in rest)
        return "Force push" if forced else "Push"
    if sub == "pull":
        return "Rebase" if pull_rebases(rest) else ""
    return "Rebase" if sub == "rebase" else ""


def pull_rebases(args: list[str]) -> bool:
    """A ``git pull`` that says to rebase (``--rebase``, ``-r``, ``--rebase=<anything but false>``).

    It rewrites the branch's own commits onto the remote copy, like a rebase, and drops the merge
    commits that brought the base in, replaying the base's commits as copies on a shared branch. So
    it is held as a rebase. ``--no-rebase``, ``--ff-only`` and a plain ``git pull`` are not read
    as one: a bare pull follows ``pull.rebase`` in git config, which this hook does not read, and the
    kit brings a teammate's pushes in with ``git merge <upstream>`` instead (``base-freshness``)."""
    rebases = False
    for arg in args:
        if arg in ("--rebase", "-r") or (arg.startswith("--rebase=") and arg != "--rebase=false"):
            rebases = True
        elif arg in ("--no-rebase", "--rebase=false"):
            rebases = False
    return rebases


def gh_label(args: list[str]) -> str:
    i = 0
    while i < len(args) and args[i].startswith("-"):
        i += 2 if args[i] in ("-r", "--repo") else 1
    return "Open PR" if args[i:i + 2] == ["pr", "create"] else ""


def strip_quotes(text: str) -> str:
    text = text.strip()
    return text[1:-1] if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'" else text


def loose_label(text: str) -> str:
    """The whole-text match, used only for shell text no word split can read: any ``git`` before a
    ``push`` (quotes and backslashes removed), so an unreadable form is held rather than passed."""
    flat = re.sub(r"[\\`'\"]", "", text).lower()
    if re.search(r"\bgit(?:\.exe)?\b.*\bpush\b", flat):
        return "Force push" if re.search(r"--force|--mirror|(?:\s|\")-[a-z]*f|\+[^\s]", flat) else "Push"
    if re.search(r"\bgh(?:\.exe)?\b.*\bpr\b.*\bcreate\b", flat):
        return "Open PR"
    if re.search(r"\bgit(?:\.exe)?\b.*\brebase\b", flat) or re.search(
            r"\bgit(?:\.exe)?\b.*\bpull\b.*\s-r\b", flat):
        return "Rebase"
    return ""


# The checkout a call names for itself. The shell tool has no cwd argument in some hosts and an
# IntelliJ workspace session's cwd is the workspace root, not a checkout, so the command carries it:
# ``git -C <repo> ...`` or one leading ``Set-Location <repo>;`` / ``cd <repo>;`` / ``cd <repo> &&``.
_PATH = r"""(?:"([^"\r\n]+)"|'([^'\r\n]+)'|([^\s"';|&`$<>]+))"""
CD_RE = re.compile(r"^\s*(?:set-location(?:[ \t]+-(?:literal)?path)?|cd)[ \t]+" + _PATH
                   + r"[ \t]*(?:;|&&)[ \t]*(\S.*)$", re.I | re.S)
DASH_C_RE = re.compile(r"^(\s*git(?:\.exe)?)[ \t]+-C[ \t]+" + _PATH + r"([ \t]+\S.*)$", re.I | re.S)
OVERRIDE_RE = re.compile(r"(?:\s-C(?:\s|\S)|--(?:git-dir|work-tree)(?:=|\s))")
DYNAMIC_RE = re.compile(r"[;|&\n\r`$<>]")


def split_checkout(command: str) -> tuple[str, str] | None:
    """``(checkout path or "", the one bare git/gh command)``, or ``None`` when unreadable.

    At most one checkout prefix (a ``cd``/``Set-Location`` or one ``git -C``), never both.
    """
    path, rest = "", command
    match = CD_RE.match(command)
    if match:
        path, rest = next(g for g in match.groups()[:3] if g is not None), match[4]
    match = DASH_C_RE.match(rest)
    if match:
        if path:
            return None
        path, rest = next(g for g in match.groups()[1:4] if g is not None), match[1] + match[5]
    if any(c in path for c in "`$\r\n"):
        return None
    return path, rest.strip()


def checkout(event: dict, args: dict) -> Path:
    """The call's checkout: the tool's cwd argument, then the path the command names, both
    relative to the event cwd (which may be a workspace folder that is not itself a checkout)."""
    base = Path(event["cwd"]) / str(args.get("cwd", args.get("workdir", ".")))
    command = args.get("command", args.get("script"))
    parsed = split_checkout(command) if isinstance(command, str) else None
    return (base / parsed[0]).resolve() if parsed and parsed[0] else base.resolve()


def base_merge(args: dict) -> bool:
    """One literal ``git merge ...`` into the checked-out branch: not an outbound action.

    Bringing a branch up to date merges ``origin/<base>`` (or, in a stack, the branch below) into
    it, and ``--continue``/``--abort`` finish or undo that. A merge rewrites nothing and publishes
    nothing, so it needs no approval, whatever a branch name or message in it says ("push",
    "rebase"). Merging into the base reaches anyone only through a push to the base, and that push
    is still held; a PR merge (``gh pr merge``) is not a ``git merge`` and is untouched here. Only
    the plain form counts: one checkout prefix at most, no second command, no shell expansion, and
    nothing else in the payload that would itself be held.
    """
    command = args.get("command", args.get("script"))
    if not isinstance(command, str):
        return False
    parsed = split_checkout(command)
    if parsed is None:
        return False
    rest = parsed[1]
    if DYNAMIC_RE.search(rest) or OVERRIDE_RE.search(rest):
        return False
    try:
        words = shlex.split(rest)
    except ValueError:
        return False
    if len(words) < 2 or not re.fullmatch(r"git(?:\.exe)?", words[0], re.I) or words[1] != "merge":
        return False
    others = {k: v for k, v in args.items() if k not in ("command", "script") and k not in NOT_RUN}
    return not others or not action("bash", others)


# Shell-tool arguments that describe or place the call and are never run, in the hosts the log has
# seen or documents: a description that says "before the push" must not hold a merge.
NOT_RUN = {"description", "explanation", "goal", "title", "cwd", "workdir", "timeout", "mode",
           "initial_wait", "detach", "isBackground", "is_background", "sessionId", "shellId", "delay"}


def bare_command(args: dict) -> str:
    command = args.get("command", args.get("script"))
    parsed = split_checkout(command) if isinstance(command, str) else None
    return parsed[1] if parsed else str(command or "")


def snapshot(event: dict, name: str, args: dict) -> str:
    cwd = str(checkout(event, args))
    evidence = []
    for command in (("rev-parse", "HEAD"), ("symbolic-ref", "--quiet", "HEAD"), ("show-ref",),
                    ("config", "--list"), ("diff", "HEAD"),
                    ("status", "--porcelain=v1")):
        result = subprocess.run(["git", *command], cwd=cwd, capture_output=True,
                                timeout=2, check=False)
        if result.returncode and command[0] not in ("show-ref", "symbolic-ref"):
            raise ValueError("cannot establish git state")
        evidence.append(result.stdout.hex())
    # PR descriptions read from a file must not change after the question.
    command = str(args.get("command", args.get("script", "")))
    for match in re.finditer(r'--body-file(?:=|\s+)(?:"([^"]+)"|\x27([^\x27]+)\x27|(\S+))', command):
        path = Path(next(x for x in match.groups() if x is not None))
        evidence.append((Path(cwd) / path).read_bytes().hex())
    return digest([cwd, name, args, evidence])


def state_path(event: dict) -> Path:
    sid = event.get("sessionId", event.get("session_id"))
    if not sid or not event.get("cwd"):
        raise ValueError("session and cwd are required")
    key = digest([sid, str(Path(event["cwd"]).resolve())])
    return Path(tempfile.gettempdir()) / ("zethus-approval-" + key + ".json")


def host_path(event: dict) -> Path:
    """Per session: whether its host delivered a readable answer, and whether the note was given."""
    sid = event.get("sessionId", event.get("session_id"))
    if not sid:
        raise ValueError("session is required")
    return Path(tempfile.gettempdir()) / ("zethus-approval-host-" + digest([sid]) + ".json")


def host_state(event: dict) -> dict:
    try:
        data = json.loads(host_path(event).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def note_host(event: dict, **seen) -> None:
    host = host_state(event)
    if any(host.get(k) != v for k, v in seen.items()):
        host.update(seen)
        host_path(event).write_text(json.dumps(host), encoding="utf-8")


def bare(text: str) -> str:
    text = str(text).strip()
    return text[:-len(" (Recommended)")] if text.endswith(" (Recommended)") else text


def outcome(success: bool, answer: str, label: str) -> str:
    """``approved``, ``refused`` (another picker label, Hold, a dismissal) or ``unrecognised``.

    Plain text must be a picker label. VS Code's ``vscode_askQuestions`` answers JSON with one
    entry per question: ``skipped`` is a dismissal, ``selected`` the pick, ``freeText`` a typed
    answer, read like a chat reply. Autopilot runs answer that the user is not available to
    respond, which holds.
    """
    if not success:
        return "unrecognised"
    text = bare(answer)
    if text in LABELS:
        return "approved" if text == label else "refused"
    try:
        data = json.loads(text)
    except ValueError:
        return "unrecognised"
    answers = data.get("answers") if isinstance(data, dict) else None
    if not isinstance(answers, dict) or len(answers) != 1:
        return "unrecognised"
    entry = next(iter(answers.values()))
    if not isinstance(entry, dict):
        return "unrecognised"
    if entry.get("skipped") is True:
        return "refused"
    selected, free = entry.get("selected") or [], entry.get("freeText")
    if isinstance(selected, list) and len(selected) == 1 and not free:
        pick = bare(selected[0])
        return "approved" if pick == label else "refused" if pick in LABELS else "unrecognised"
    if not selected and isinstance(free, str) and free.strip():
        return reply(free, label) or "unrecognised"
    return "unrecognised"


def reply(prompt: str, label: str) -> str:
    """A typed answer to one proposal: ``approved``, ``refused``, ``unrecognised``, or ``""`` for a
    question back (no answer yet)."""
    text = " ".join(str(prompt).lower().replace("\u2019", "'").split())
    if "?" in text:
        return ""
    if HOLD_RE.search(text):
        return "refused"
    if (text and len(text) <= MAX_REPLY and not HESITATE_RE.search(text)
            and (AFFIRM_RE.search(text) or re.search(ACTION_RE[label], text))):
        return "approved"
    return "unrecognised"


def question_answer(event: dict) -> tuple[bool, str]:
    """``(success, answer text)`` from a question tool's post event, in either payload shape."""
    result = event.get("toolResult", event.get("tool_result"))
    if isinstance(result, dict):
        success = result.get("resultType", result.get("result_type")) == "success"
        return success, str(result.get("textResultForLlm", result.get("text_result_for_llm", "")))
    response = event.get("tool_response")  # VS Code's local harness: a string or an object
    if isinstance(response, str):
        return True, response
    if isinstance(response, dict):
        return True, json.dumps(response)
    return False, ""


def last_message(event: dict) -> str | None:
    """The agent's last message, the one the person is answering; ``None`` if unreadable."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        from stop_guard import last_reply
        return last_reply(event) or None
    except Exception:
        return None


def proposals(text: str) -> list[tuple[str, dict]]:
    """Every ``ZETHUS_APPROVAL:`` call in ``text`` that parses."""
    found = []
    for part in text.split(MARKER)[1:]:
        try:
            proposed, _ = json.JSONDecoder().raw_decode(part.lstrip())
            found.append(fields(proposed))
        except (ValueError, TypeError, AttributeError):
            continue
    return found


def handle_prompt(event: dict) -> dict:
    """The person's prompt, answering the one proposal in the agent's last message, if any."""
    note_host(event, prompts=True)
    message = last_message(event)
    found = proposals(message) if message else []
    if len(found) != 1:
        return {}
    name, args = found[0]
    label = action(name, args)
    if not label or not simple_call(name, args):
        return {}
    verdict = reply(str(event.get("prompt") or ""), label)
    if not verdict:
        return {}  # a question back: the agent answers it and asks again
    now = time.time()
    record = {"via": "chat", "label": label, "created": now, "outcome": verdict,
              "approved": verdict == "approved"}
    if verdict == "approved":
        record["fingerprint"] = snapshot(event, name, args)
    state_path(event).write_text(json.dumps(record), encoding="utf-8")
    if verdict != "unrecognised":
        note_host(event, readable=True)  # this host's chat answers reach the hook
    return {}


def chat_only(event: dict) -> dict:
    """Let the call through; say once per session that approval here is in chat."""
    log("chat-approval only: no readable answer; allowed")
    if host_state(event).get("noted"):
        return {}
    note_host(event, noted=True)
    return {"additionalContext": CHAT_ONLY,
            "hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": CHAT_ONLY}}


def log(text: str) -> None:
    # Never include arguments, paths or credentials in the diagnostic log.
    print(f"Zethus approval guard: {text}", file=sys.stderr)


def question_action(args: dict) -> tuple[str, dict]:
    # A single question contains the exact proposed tool call as a JSON object.
    # Work on actual strings so JSON escaping does not alter the embedded object.
    def strings(node):
        if isinstance(node, str):
            yield node
        elif isinstance(node, dict):
            for value in node.values():
                yield from strings(value)
        elif isinstance(node, list):
            for value in node:
                yield from strings(value)
    found = [s for s in strings(args) if MARKER in s]
    if len(found) != 1:
        raise ValueError("one approval question required")
    proposed, _ = json.JSONDecoder().raw_decode(found[0].split(MARKER, 1)[1].lstrip())
    return fields(proposed)


def simple_call(name: str, args: dict) -> bool:
    """One approval cannot cover multiple shell actions or dynamic shell code."""
    if name not in SHELLS:
        return True
    command = args.get("command", args.get("script"))
    if not isinstance(command, str):
        return False
    parsed = split_checkout(command)
    if parsed is None:
        return False
    command = parsed[1]  # the checkout prefix, if any, is bound by snapshot(), not checked here
    # Deliberately conservative, even inside quotes: use a body file for PR text.
    if DYNAMIC_RE.search(command):
        return False
    if OVERRIDE_RE.search(command):
        return False  # a second -C, or --git-dir/--work-tree: name the checkout once, in front
    if action(name, args) == "Force push":
        words = shlex.split(command)
        # Let the server enforce the very tip the person approved. Implicit
        # leases and plain force cannot preserve that approval if the remote moves.
        if len(words) != 5 or words[1] != "push":
            return False
        lease = re.fullmatch(r"--force-with-lease=(refs/heads/[^:]+):([0-9a-f]{40}|[0-9a-f]{64})", words[2])
        if not lease or words[4] != "HEAD:" + lease[1] or words[3].startswith("-"):
            return False
    return bool(re.match(r'^\s*(?:git|gh)(?:\.exe)?\s', command, re.I))


def unpublished_rebase(event: dict, name: str, args: dict) -> bool:
    """Only exempt the unambiguous current-branch form; never guess for stacks."""
    if action(name, args) != "Rebase":
        return False
    command = bare_command(args)
    if DYNAMIC_RE.search(command) or OVERRIDE_RE.search(command):
        return False
    words = shlex.split(command)
    if len(words) != 3 or words[1] != "rebase" or words[2].startswith("-"):
        return False
    cwd = checkout(event, args)
    branch = subprocess.run(["git", "symbolic-ref", "--quiet", "--short", "HEAD"],
                            cwd=cwd, capture_output=True, timeout=2, check=True).stdout.strip()
    refs = subprocess.run(["git", "for-each-ref", "--format=%(refname)", "refs/remotes"],
                          cwd=cwd, capture_output=True, timeout=2, check=True).stdout.splitlines()
    return not any(ref.endswith(b"/" + branch) for ref in refs)


def handle(event: dict, mode: str) -> dict:
    if mode == "prompt":
        return handle_prompt(event)
    name, args = fields(event)
    if name in QUESTIONS:
        try:
            proposed_name, proposed_args = question_action(args)
        except (ValueError, KeyError, TypeError):
            return {}
        label = action(proposed_name, proposed_args)
        if not label or not simple_call(proposed_name, proposed_args):
            return {}
        path = state_path(event)
        if mode == "pre":
            record = {"question": digest(args), "fingerprint": snapshot(event, proposed_name, proposed_args),
                      "label": label, "created": time.time(), "approved": False}
            path.write_text(json.dumps(record), encoding="utf-8")
        else:
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                # No pre event reached the hook: bind to the state as the answer arrives.
                record = {"question": digest(args), "fingerprint": snapshot(event, proposed_name, proposed_args),
                          "label": label, "created": time.time()}
            success, answer = question_answer(event)
            # An unknown result format never grants permission; it is not a refusal either.
            verdict = outcome(success, answer, label) if record.get("question") == digest(args) \
                else "unrecognised"
            record["approved"] = verdict == "approved"
            record["outcome"] = verdict
            path.write_text(json.dumps(record), encoding="utf-8")
            if verdict != "unrecognised":
                note_host(event, readable=True)  # this host's answers reach the hook
        return {}
    if mode != "pre" or not action(name, args):
        return {}
    if unpublished_rebase(event, name, args):
        return {}
    if not simple_call(name, args):
        return deny(SHAPES)
    path = state_path(event)
    record = {}
    try:
        # Atomic rename consumes once, even for simultaneous identical calls.
        consumed = path.with_suffix(".consumed")
        path.replace(consumed)
        record = json.loads(consumed.read_text(encoding="utf-8"))
        consumed.unlink()
    except (OSError, ValueError):
        record = {}
    if not isinstance(record, dict):
        record = {}
    if record.get("approved") is True:
        # A readable approval: only the exact, unchanged, fresh call may use it.
        try:
            if (0 <= time.time() - record["created"] <= TTL
                    and record["fingerprint"] == snapshot(event, name, args)):
                return {}  # normal host permissions still apply
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
            pass
        return deny("Zethus: the approval for this action is stale or no longer matches it (a "
                    "different command, HEAD, ref, remote, diff or checkout, or more than fifteen "
                    "minutes old). Ask again for this exact call.")
    if record.get("outcome") == "refused":
        return deny("Zethus: the person's answer held this action. Don't run it unless they "
                    "approve it in a new question.")
    if record.get("outcome") == "unrecognised":
        return chat_only(event)  # an answer arrived that it can't read: never a wall
    if host_state(event).get("readable"):
        line = MARKER + " " + json.dumps({"toolName": name, "toolArgs": args})
        return deny("Zethus: ask before this exact action; this session's answers reach the hook. "
                    "Ask with the question tool if this session has one; if not, ask in chat, "
                    "ending your message with the marker line below, and the person's yes in their "
                    "next message unlocks this one call. Never send them to another session. "
                    + EVIDENCE + " Marker line: " + line)
    return chat_only(event)


SHAPES = ("Zethus: one approval covers one literal git/gh invocation in one checkout. Accepted forms: "
          "the bare command (git push ..., gh pr create ...) run in the checkout; git -C <repo> "
          "<subcommand> ...; or one leading Set-Location <repo>; (also Set-Location -Path <repo>;, "
          "cd <repo>; or cd <repo> &&) before a single git or gh command. <repo> is a literal path, "
          "absolute or relative to the session folder. Pipes, $, backticks, redirection, "
          "--git-dir/--work-tree, a second checkout prefix and more than one command cannot be "
          "approved: split them. Force pushes require git push "
          "--force-with-lease=refs/heads/BRANCH:OLD_SHA REMOTE HEAD:refs/heads/BRANCH (with one "
          "of the prefixes above if needed) so a changed remote tip is refused by git.")
EVIDENCE = ("Include branch, remote, commits and gates for a push; title, base and no merge for a "
            "PR; remote commits replaced for a force push (a branch that updates by merge never "
            "needs one: offer git merge <upstream> first); published branches rewritten for a "
            "rebase. Embed ZETHUS_APPROVAL: followed by the exact toolName/toolArgs JSON in the "
            "question. See docs/outbound-approval.md. One answer covers one invocation.")


def deny(reason: str) -> dict:
    return {"permissionDecision": "deny", "permissionDecisionReason": reason}


def zethus_home() -> Path:
    return Path.home() / ".copilot" / "zethus"


def switched_off() -> str:
    """Why the guard is off (``env`` or ``file``), or ``""`` when it is on."""
    if os.environ.get(OFF_ENV, "").strip().lower() in ("off", "0", "false", "disabled"):
        return "env"
    return "file" if (zethus_home() / "approval-guard.off").exists() else ""


def log_path() -> Path | None:
    value = os.environ.get(LOG_ENV, "").strip()
    if value.lower() == "off":
        return None
    return Path(value).expanduser() if value else zethus_home() / "logs" / "approval-guard.log"


def redact(text: str) -> str:
    for pattern, replacement in SECRET_RES:
        text = pattern.sub(replacement, text)
    return text


def clip(value) -> str:
    text = value if isinstance(value, str) else json.dumps(value, default=str)
    text = redact(text)
    return text if len(text) <= CLIP else text[:CLIP] + "…"


def shape(value):
    """Keys with clipped, redacted values; secret-named keys are dropped to their name."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return clip(value)
    if isinstance(value, dict):
        return {str(k): ("***" if SECRET_KEY_RE.search(str(k)) else clip(v)) for k, v in value.items()}
    return clip(value)


_RUN = {"id": "", "t0": 0.0}


def begin_run() -> None:
    """Start one invocation's clock and id: its start to the millisecond and the pid. Both rows of a
    run carry ``run``, so they join (docs/check-cost.md §3)."""
    now = datetime.now()
    _RUN["id"] = f"{now.strftime('%Y%m%dT%H%M%S')}.{now.microsecond // 1000:03d}-{os.getpid()}"
    _RUN["t0"] = time.perf_counter()


def write_log(row: dict, timed: bool = False) -> None:
    """Append one line and flush it. Never raises: a log that can't be written costs nothing.
    Every row has ``ts`` to the millisecond and ``run``; a decision row (``timed``) also has
    ``ms``, the handler's time from the start of the run to the decision."""
    path = log_path()
    if path is None:
        return
    if not _RUN["id"]:
        begin_run()
    row = {"ts": datetime.now().isoformat(timespec="milliseconds"), "run": _RUN["id"], **row}
    if timed:
        row["ms"] = round((time.perf_counter() - _RUN["t0"]) * 1000, 3)
    line = json.dumps(row, ensure_ascii=False) + "\n"
    try:
        try:                           # the folder is there on every run but the first
            fh = open(path, "a", encoding="utf-8", newline="\n", buffering=1)
        except FileNotFoundError:
            path.parent.mkdir(parents=True, exist_ok=True)
            fh = open(path, "a", encoding="utf-8", newline="\n", buffering=1)
        with fh:
            fh.write(line)
    except OSError:
        pass


def event_row(mode: str, event) -> dict:
    if not isinstance(event, dict):
        return {"mode": mode, "event": "not an object"}
    row = {"mode": mode, "hook": event.get("hookEventName", event.get("hook_event_name", "")),
           "keys": sorted(map(str, event)),
           "session": str(event.get("sessionId", event.get("session_id", "")))[:12]}
    for key in ("toolName", "tool_name"):
        if key in event:
            row["tool"] = clip(event[key])
    for key in ("toolArgs", "tool_input"):
        if key in event:
            row["args"] = shape(event[key])
    for key in ("toolResult", "tool_result", "tool_response"):
        if key in event:
            row["result"] = shape(event[key])
    if "prompt" in event:
        row["prompt"] = clip(event["prompt"])
    return row


def run(raw: str, mode: str) -> dict:
    """Log the event first, then decide. Anything it cannot read leaves host permissions in charge."""
    begin_run()
    try:
        event = json.loads(raw)
    except ValueError:
        write_log({"mode": mode, "event": "unparseable", "decision": "default"}, timed=True)
        log("unparseable input; cannot verify, default permissions apply")
        return {}
    write_log(event_row(mode, event))
    off = switched_off()
    if off:
        write_log({"mode": mode, "decision": "off", "why": off}, timed=True)
        log(f"switched off ({off}); default permissions apply")
        return {}
    try:
        output = handle(event, mode)
    except Exception as exc:
        # It cannot read this event, so it cannot verify anything: never a wall.
        write_log({"mode": mode, "decision": "default", "error": type(exc).__name__}, timed=True)
        log(f"{type(exc).__name__}; cannot verify, default permissions apply")
        return {}
    decision = output.get("permissionDecision") or ("note" if output.get("additionalContext") else "default")
    write_log({"mode": mode, "decision": decision}, timed=True)
    return output


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else "pre"
    output = run(sys.stdin.read(), mode)
    if output:
        print(json.dumps(output))
    log(f"{mode} {output.get('permissionDecision', 'default permissions')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
