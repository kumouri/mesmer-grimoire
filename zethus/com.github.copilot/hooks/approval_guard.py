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
"""
from __future__ import annotations

import hashlib
import json
import re
import shlex
import subprocess
import sys
import tempfile
import time
from pathlib import Path

QUESTIONS = {"ask_user", "AskUserQuestion", "vscode/askQuestions", "request_user_input"}
SHELLS = {"bash", "powershell", "Bash", "run_in_terminal", "terminal",
          "execute", "exec_command", "shell", "run_shell_command"}
MARKER = "ZETHUS_APPROVAL:"
TTL = 900
LABELS = ("Push", "Force push", "Open PR", "Rebase", "Hold")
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
    # Search the entire payload, not just command: hosts use command, script,
    # commands and input. Quotes, escapes and global git options cannot hide push.
    payload = json.dumps(args).replace(r"\n", " ").replace(r"\r", " ")
    text = re.sub(r"[\\`'\"]", "", payload).lower()
    if re.search(r"\bgit(?:\.exe)?\b.*\bpush\b", text):
        return "Force push" if re.search(r"--force|--mirror|(?:\s|\")-[a-z]*f|\+[^\s]", text) else "Push"
    if re.search(r"\bgh(?:\.exe)?\b.*\bpr\b.*\bcreate\b", text):
        return "Open PR"
    if re.search(r"\bgit(?:\.exe)?\b.*\brebase\b", text):
        return "Rebase"
    return ""


def snapshot(event: dict, name: str, args: dict) -> str:
    base = Path(event["cwd"]).resolve()
    cwd = str((base / str(args.get("cwd", args.get("workdir", ".")))).resolve())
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


def outcome(success: bool, answer: str, label: str) -> str:
    """``approved``, ``refused`` (another picker label, such as Hold) or ``unrecognised``."""
    text = answer.strip()
    if text.endswith(" (Recommended)"):
        text = text[:-len(" (Recommended)")]
    if not success or text not in LABELS:
        return "unrecognised"
    return "approved" if text == label else "refused"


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
    # Deliberately conservative, even inside quotes: use a body file for PR text.
    if re.search(r"[;|&\n\r`$<>]", command):
        return False
    if re.search(r"(?:\s-C(?:\s|\S)|--(?:git-dir|work-tree)(?:=|\s))", command):
        return False  # make the intended checkout the tool's cwd instead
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
    words = shlex.split(str(args.get("command", args.get("script", ""))))
    if len(words) != 3 or words[1] != "rebase" or words[2].startswith("-"):
        return False
    cwd = Path(event["cwd"]) / str(args.get("cwd", args.get("workdir", ".")))
    branch = subprocess.run(["git", "symbolic-ref", "--quiet", "--short", "HEAD"],
                            cwd=cwd, capture_output=True, timeout=2, check=True).stdout.strip()
    refs = subprocess.run(["git", "for-each-ref", "--format=%(refname)", "refs/remotes"],
                          cwd=cwd, capture_output=True, timeout=2, check=True).stdout.splitlines()
    return not any(ref.endswith(b"/" + branch) for ref in refs)


def handle(event: dict, mode: str) -> dict:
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
            record = json.loads(path.read_text(encoding="utf-8"))
            result = event.get("toolResult", event.get("tool_result", {}))
            answer = result.get("textResultForLlm", result.get("text_result_for_llm", ""))
            success = result.get("resultType", result.get("result_type")) == "success"
            # Accept the picker label, optionally with its recommendation suffix.
            # An unknown result format never grants permission; it is not a refusal either.
            verdict = outcome(success, str(answer), label) if record["question"] == digest(args) \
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
        return {"permissionDecision": "deny", "permissionDecisionReason":
                "Zethus: split this into one literal git/gh invocation per approval. "
                "Wrappers, shell expansion and compound outbound commands cannot be approved. "
                "Force pushes require git push --force-with-lease=refs/heads/BRANCH:OLD_SHA "
                "REMOTE HEAD:refs/heads/BRANCH so a changed remote tip is refused by git."}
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
        return deny("Zethus: ask with the question tool before this exact action; this session's "
                    "question answers reach the hook. " + EVIDENCE)
    return chat_only(event)


EVIDENCE = ("Include branch, remote, commits and gates for a push; title, base and no merge for a "
            "PR; remote commits replaced for a force push; published branches rewritten for a "
            "rebase. Embed ZETHUS_APPROVAL: followed by the exact toolName/toolArgs JSON in the "
            "question. See docs/outbound-approval.md. One answer covers one invocation.")


def deny(reason: str) -> dict:
    return {"permissionDecision": "deny", "permissionDecisionReason": reason}


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else "pre"
    try:
        event = json.load(sys.stdin)
        output = handle(event, mode)
    except Exception as exc:
        # It cannot read this event, so it cannot verify anything: never a wall.
        log(f"{type(exc).__name__}; cannot verify, default permissions apply")
        output = {}
    if output:
        print(json.dumps(output))
    log(f"{mode} {output.get('permissionDecision', 'default permissions')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
