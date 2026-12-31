#!/usr/bin/env python3
"""Zethus plugin ``agentStop`` / ``userPromptSubmitted`` hook: refuse an end of turn that isn't a stop.

The agent file says a turn ends only at a listed stop (an approval wall, or a question it can't
answer with a citation), and that such a turn closes with a ``Stopped at / Next / Why`` block. A
finished phase, a commit or a green gate is progress, never a reason to end a turn, yet a model
read it as one anyway. Prose alone didn't hold, so this hook checks the one thing it can see.

What it reads: the session's transcript (``transcriptPath`` on stdin) or a last-message field if
the host sends one. It is a *Zethus turn* when the last assistant message opens with the agent's
header line (``Stage N · …`` or ``Answering your question``). It is a *real stop* when that message
ends with a ``Stopped at:`` line and a ``Why:`` line whose reason names a wall: sign-off, a
decision, an answer, a failed fetch, a merge or rebase conflict, a refusal, a stuck branch, a merge, or the
work being done. A ``Why:`` that names something only the person (or an admin) can give is a wall
too (:func:`names_human_only_wall`): access, a permission or grant, a credential or token, SSO, a
VPN or network access, or an auth refusal (401, 403, denied, forbidden). That last case is why the
test exists: a turn stopped at a repository read it had no permission for, said so, and the guard
read "deny access with HTTP 403" as a progress report and pushed the model back into retrying what
it had just shown it could not fix.

A stop that waits on the person's answers is real too, even when its ``Why:`` names no wall
(:func:`awaits_persons_answers`, :func:`questions_listed`): the ``Stopped at:`` or ``Next:`` line
names their answers or decisions as the blocker ("awaiting scope and auth decisions", "apply your
answers, then …"), and the reply lists the questions above the block. A turn ending on five numbered
questions with a ``Why:`` about "the outstanding choices" was refused as a progress point, and told
to "apply your answers" now. One that says it awaits answers but lists none is refused with a reason
that says to list them. :func:`stop_rule` names which stop matched. The block's labels are read
however they are dressed (indented, bulleted, quoted, bold with the colon inside or outside).

Every run appends one JSON line to ``~/.copilot/zethus/logs/stop-guard.log`` (``$ZETHUS_STOP_GUARD_LOG``
moves it, ``off`` turns it off): ``ts`` to the millisecond, ``run`` (one id per invocation),
``ms`` (the handler's time), mode, session, verdict, the rule that decided it, and the
``Stopped at:`` / ``Next:`` / ``Why:`` lines it read, so a disputed refusal says why it fired.

Modes (the one argument):

- ``stop``  (``agentStop``): a Zethus turn without a real stop is refused with
  ``{"decision": "block", "reason": …}``, which the Copilot CLI turns into a queued user message
  (checked on 1.0.88 and 1.0.106-2, see docs/lessons-capture-spec.md E2). The reason names the next
  action. After ``MAX_REFUSALS`` refusals in a session it lets the turn end, so it can never trap
  one.
- ``prompt`` (``userPromptSubmitted``): the fallback for a host whose stop event can't block. If
  the previous turn ended without a real stop, say so in ``additionalContext`` on the next prompt.
  A prompt that is the CLI's own shell-completion ``<system_notification>`` gets none: the turn it
  starts is the end of a wait, not a turn after a silent stop.

It also refuses a stop that asks leave to move a failing local gate's remediation into the current
phase (a Stage 3+ turn whose closing lines pair a gate or its tool with fix/remediation, a phase move
and a request for authorization). Every local gate is green before a phase pushes, whatever the plan
says, so there is nothing to ask: the fix is pulled forward. The planning stop (Stage 2) is exempt:
asking for that ruling there is the point. That is the one stop whose reason is allowed to be a wall
and is still refused, because the wall is not real.

A gate failure that was already on the base is not a question either (``docs/phase-minus-one.md``):
Phase -1 fixes it before Phase 0. A turn at any stage but Stage 2 whose closing lines pair a gate
with a failure, words saying it was already there (pre-existing, on the base, Phase -1, unrelated to
the change) and a request for leave (to fix it, or to skip it) is refused. Stage 2 is exempt, since
a failure Phase -1 can't fix safely is asked there, once; so is a ``Why:`` that names a real decision.

A stale base is not a wall either: the agent brings the branch up to date itself (a merge from the
base, by default) and carries on. A stop whose ``Why:`` is about the branch being stale, behind or
needing an update is refused with a reason that says to do it, unless that ``Why:`` names one of the
two walls a stale base can still hit: a failed fetch (no answer from ``base-freshness``) or a
conflict the spec and the diff can't settle. A sign-off or done stop that only mentions an update
already made is left alone, and so is one that says the branch was left as it stands: the person can
skip the update for a task (``SKIP_UPDATE_RE``), and then neither the stop nor the next prompt is
told to update it.

Nor is a job the agent can do with its own tools (``docs/do-the-work-yourself.md``). Three more
stops are refused for that reason:

- a ``Why:`` that waits on the person to *do* something (run, re-run, install, regenerate, format,
  fix, update, configure, check…), unless it also names what only the person can give: a
  credential or access, a sign-off, an approval, a merge, a decision;
- a ``Why:`` that names a failed fetch but not the cause left for the person (a credential, the
  network, a VPN…), since the agent retries and diagnoses a failed fetch itself first;
- a done stop whose closing lines report red or failing CI on the PR, which is the agent's to fix.

A turn that is legitimately waiting on a background command is not a turn that ended: the model is
inside a tool call (the output read), so this hook never sees it. What the hook can see is the report
after the wait bound ran out. That ends the turn at a real stop only if its ``Why:`` says the command is
still running in the background *and* the closing lines give how long was waited ("waited 30
minutes"). "Waiting on the background install" with no duration is the silent stop, and is refused
with a reason that says to block on the output read instead. That refusal needs a command still
running (:func:`background_running`): when the transcript shows shells and every one has finished,
words like "background" or a ``shellId`` in the closing lines don't make a wait, so a sign-off stop
that mentions the freshness check's shell is judged as the stop it is. A sign-off is read on the
``Stopped at:`` line as well as the ``Why:``, and the reply's typography (the non-breaking hyphen
GPT models write in "sign‑off", curly quotes) is folded to ASCII first (:func:`normalise`).

The exception is a command the *person* moved to the background. The Copilot CLI then tells the
model not to read it ("moved to background by the user … do NOT call any more tools for this
command"), so the read is shut and ending the turn is the only door left; its completion arrives as
a ``<system_notification>`` that starts the next turn by itself (probed on 1.0.110-1). Refusing that
stop left the model with neither door, and it spun in reasoning with no tool call. So while the
transcript shows a shell the person moved and no completion for it yet, any stop is let through
(:func:`person_moved_wait`), whatever the reply says: the harness asks for no reply about it.

Not known: the transcript's exact shape on every host. An unreadable or unrecognised transcript
means *allow*. Fail-open: any error prints nothing and exits 0.
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

MAX_REFUSALS = 2
LOG_ENV = "ZETHUS_STOP_GUARD_LOG"
LOG_CLIP = 300  # characters kept of each closing line in the run log

HEADER_RE = re.compile(r"^\s*(?:\*\*)?(?:Stage \d\b|Answering your question)", re.IGNORECASE)


def label_re(label: str, group: str) -> re.Pattern:
    """A closing-block line, however it is dressed: indented, bulleted, quoted, or bold with the
    colon inside or outside (``**Why:**``, ``**Why**:``, ``- Why:``, ``> Why:``)."""
    return re.compile(rf"^[ \t]*(?:>[ \t]*)?(?:[-*+][ \t]+)?(?:\*\*|__)?{label}(?:\*\*|__)?[ \t]*:"
                      rf"(?:\*\*|__)?[ \t]*(?P<{group}>(?:.*\S)?)[ \t]*$", re.IGNORECASE | re.MULTILINE)


STOPPED_RE = label_re("Stopped at", "stopped")
WHY_RE = label_re("Why", "why")
NEXT_RE = label_re("Next", "next")
# The reasons the agent file lists for ending a turn. A Why that only reports progress
# ("committed", "gates green", "phase done") names none of these.
STAGE_RE = re.compile(r"^\s*(?:\*\*)?Stage (\d)\b", re.IGNORECASE)
# A closing block asking leave to move a gate's remediation into the phase being pushed. All four
# kinds of word must appear, so a stop about anything else (a sign-off, a merge) is untouched.
GATE_ASK = (re.compile(r"\b(gates?|sonar\w*|lint\w*|quality)\b"),
            re.compile(r"\b(remediat\w*|fix(?:es|ing)?|findings?|issues?|violations?)\b"),
            re.compile(r"\b(phase 0|earlier phase|this phase|current phase|pull(?:ing|ed)? (?:it )?forward"
                       r"|mov(?:e|es|ed|ing))\b"),
            re.compile(r"\b(authori[sz]\w*|approv\w*|permission|may i|should i|ok to|okay to|go-ahead"
                       r"|go ahead)\b"))
# A closing block asking leave to fix (or skip) what already failed on the base: Phase -1's work,
# not a question (docs/phase-minus-one.md). Gate, failure, "already there" and an ask must all appear.
PRE_EXISTING_ASK = (re.compile(r"\b(gates?|sonar\w*|lint\w*|checkstyle|quality|build|tests?)\b"),
                    re.compile(r"\b(fail\w*|red|broken|findings?|issues?|violations?|errors?)\b"),
                    re.compile(r"(?:\bpre-?existing\b|\balready (?:fail\w*|red|broken|there)\b"
                               r"|\bon the (?:untouched |clean |current )?base\b|\bbaseline\b"
                               r"|\bphase -1\b|\bphase minus one\b"
                               r"|\b(?:unrelated|not related) to (?:this|my|the|your) change\b"
                               r"|\bnot (?:caused by|from|introduced by) (?:this|my|the) change\b)"),
                    re.compile(r"\b(authori[sz]\w*|approv\w*|permission|may i|should i|shall i|ok to"
                               r"|okay to|go-ahead|go ahead|want me to|would you like me to"
                               r"|do you want|leave (?:it|them) red|skip (?:it|them))\b"))
# A real decision a Phase -1 fix needs (which side of a failing test is right) is still a stop.
DECISION_WHY_RE = re.compile(r"\b(decision|decide|ruling|choose|choice|which (?:one|side|behaviou?r))\b")
# A background command that outlived the wait bound is a stop only with its duration on the page.
BACKGROUND_RE = re.compile(r"\b(in the background|background (?:command|job|shell|install|build|task)"
                           r"|shellid|read_powershell|read_bash)\b")
BACKGROUND_WHY_RE = re.compile(r"\b(?:still running|in the background|background)\b")
# The Copilot CLI's tool results for a shell the person took off the turn, and its shell ids.
PERSON_MOVED_RE = re.compile(r"moved to background by the user|after the user moved it off the main turn"
                             r"|read interrupted by user steering", re.IGNORECASE)
SHELL_ID_RE = re.compile(r"shellId:\s*([^\s>.,)]+)", re.IGNORECASE)
# The prompt the Copilot CLI submits by itself when a background shell finishes.
NOTIFICATION_RE = re.compile(r"<system_notification>[\s\S]*\bshellId\b", re.IGNORECASE)
WAITED_RE = re.compile(r"\bwaited\b[^.\n]{0,40}?\b\d+(?:\.\d+)?\s*"
                       r"(?:s|secs?|seconds?|m|mins?|minutes?|h|hrs?|hours?)\b")
# A Why about a stale base that hands the rebase back. Only a failed fetch or a conflict excuses it.
STALE_WHY_RE = re.compile(r"\b(stale (?:base|branch)|(?:base|branch) is stale|rebas\w*|commits? behind"
                          r"|behind (?:origin|the base|its base|the integration branch))\b")
STALE_WALL_RE = re.compile(r"\b(conflict\w*|hunks?|fetch\w*|no answer"
                           # a Why that only mentions a rebase already done, at another wall
                           r"|sign-?off|goal is complete|change is done|work is done|no further phase"
                           # or a branch the person said to leave as it stands
                           r"|as is|as it stands|not updat\w*|without updat\w*|skip\w*)\b")
# The person saying to skip the update for this task: "don't update the branch", "just do this
# quickly", "work on it as is". Their words are enough; nothing asks them why.
SKIP_UPDATE_RE = re.compile(
    r"\b(?:(?:do not|don't|dont|no need to|skip(?:ping)?(?: the)?)\s+(?:update|updating|merg\w*|rebas\w*"
    r"|sync\w*|refresh\w*|freshness)\b"
    r"|as is\b|as it stands\b|as-is\b|just do (?:this|it|that) quick\w*|quick(?:ly)? as is)",
    re.IGNORECASE)
# A Why that waits on the person to do work the agent has the tools for.
HANDOFF_WHY_RE = re.compile(
    r"\b(?:(?:for|on)\s+(?:you|the person|the user|them|someone)\s+to"
    r"|(?:you|the person|the user|someone)\s+(?:needs?|has|have|must|should|will need)\s+to"
    r"|please|over to you(?:\s+to)?|once you|after you|until you)\s+"
    r"(?:re-?run|run|install|re-?generate|regenerate|format|fix|update|rebase|resolve|configure"
    r"|set up|add|create|commit|push|check|verify|retry|restart|migrate|download|apply|enable"
    r"|edit|clean|build|test|paste)\b")
# What only the person can give. A hand-off that names one of these is a real wall.
HUMAN_ONLY_RE = re.compile(
    r"\b(?:credential\w*|tokens?|passwords?|secrets?|2fa|mfa|sso|sign(?:-| )?in|log(?:-| )?in|vpn"
    r"|prox(?:y|ies)|network access|access|permissions?|grant\w*|sign-?off|approv\w*|merg\w*"
    r"|decision|decide|ruling|choice|choose|physical\w*|hardware|device)\b")
# A Why about a failed fetch. Only one that names the cause left for the person is a stop.
FETCH_FAIL_RE = re.compile(r"\b(?:fetch(?:ing)? (?:failed|fails|error\w*)|failed to fetch"
                           r"|(?:could not|couldn't|can't|cannot) fetch|gave no answer|no answer)\b")
# An auth refusal: a read only the person (or an admin) can open, not something a retry gets past.
# Shared, so the cause of a failed fetch and a wall of its own stay one list instead of two.
AUTH_REFUSAL = (r"den(?:y|ies|ied|ying)|forbidden|unauthori[sz]ed|not authori[sz]ed|401|403"
                r"|insufficient (?:permissions?|privileges?|rights?)")
AUTH_REFUSAL_RE = re.compile(rf"\b(?:{AUTH_REFUSAL})\b")
FETCH_CAUSE_RE = re.compile(rf"\b(?:credential\w*|tokens?|auth\w*|passwords?|permissions?|access"
                            rf"|{AUTH_REFUSAL}|sso|2fa|mfa|vpn|prox(?:y|ies)|network"
                            r"|offline|unreachable|dns|host)\b")
# A done stop over red CI on the PR.
DONE_RE = re.compile(r"\b(?:goal is complete|change is done|work is done|no further phase)\b")
CI_RED_RE = re.compile(r"\b(?:ci|checks?|pipeline|workflow)\b[^.\n]{0,40}?\b(?:red|fail\w*|broken)\b"
                       r"|\b(?:red|failing|failed)\s+(?:ci|checks?|pipeline|workflow)\b")
WALLS = ("sign-off", "sign off", "signoff", "approval", "approve", "decision", "option", "answer",
         "question", "citation", "cite", "conflict", "fetch", "refus", "stuck", "merge",
         "waiting for your", "waiting on you", "change is done", "work is done", "goal is complete",
         "no further phase")
# The person's answers or decisions named as the blocker, read on the Stopped at: and Next: lines
# ("awaiting scope and auth decisions", "apply your answers", "once you answer"). Test results, CI
# and a build are not the person's to give, so "awaiting the test results" is not this.
AWAITS_ANSWERS_RE = re.compile(
    r"\b(?:await\w*|waiting (?:on|for)|pending|blocked on|until)\b[^.\n]{0,80}?"
    r"\b(?:answers?|decisions?|choices?|rulings?|confirmation|go-ahead|your input)\b"
    r"|\byour\s+(?:[\w-]+[ ,]+){0,5}?(?:answers?|decisions?|choices?|rulings?|confirmation|go-ahead"
    r"|repl(?:y|ies))\b"
    r"|\b(?:once|after|when|until) you(?:'ve| have)? (?:answer|decide|choose|confirm|reply|pick|rule)\w*\b",
    re.IGNORECASE)
# The questions themselves, listed before the closing block: a line asking one (a question mark at
# the end of a clause, not inside a URL), or a numbered list under a line that names questions or
# decisions ("Decisions needed from you:").
QUESTION_LINE_RE = re.compile(r"\?(?=[\s*_)\]]|$)")
NUMBERED_RE = re.compile(r"^[ \t]*(?:>[ \t]*)?(?:\*\*|__)?\d+[.)][ \t]+")
ASKS_HEADING_RE = re.compile(r"\b(?:questions?|decisions?|choices|need(?:ed)? from you|your input"
                             r"|for you to (?:answer|decide|confirm|choose))\b", re.IGNORECASE)
# A sign-off or approval wall, read on the Stopped at: line as well as the Why: ("Stopped at: Stage 1
# sign-off", "Why: the research needs your review before the spec").
SIGNOFF_RE = re.compile(r"\b(?:sign[- ]?off|approv\w*|your (?:explicit )?(?:review|ok|okay|go-ahead"
                        r"|confirmation))\b")
# Typography a model writes that the ASCII patterns above can't see: the non-breaking hyphen GPT models
# put in "sign‑off", other hyphens and dashes, curly quotes, and non-breaking spaces.
TYPOGRAPHY = str.maketrans({"‐": "-", "‑": "-", "‒": "-", "–": "-", "—": "-",
                            "−": "-", "­": "", "‘": "'", "’": "'", "“": '"',
                            "”": '"', " ": " ", " ": " ", " ": " ", " ": " "})
# A shell the transcript shows still running, and the results and calls that end one.
SHELL_RUNNING_RE = re.compile(r"shellId:\s*([^\s>.,)]+)\)?\s+(?:is\s+)?still running"
                              r"|(?:started|running) in (?:the )?background[^\n]{0,80}?shellId:\s*([^\s>.,)]+)"
                              r"|shellId:\s*([^\s>.,)]+)\)?\s+(?:was\s+)?(?:started|detached|moved) (?:in|to) "
                              r"(?:the )?background", re.IGNORECASE)
SHELL_ENDED_RE = re.compile(r"shellId:\s*([^\s>.,)]+)\)?\s+(?:has\s+)?(?:completed|exited|failed|stopped"
                            r"|was stopped|terminated|was killed|killed)", re.IGNORECASE)
STOP_SHELL_TOOLS = ("stop_powershell", "stop_bash")


def normalise(text: str) -> str:
    """``text`` with the typography in ``TYPOGRAPHY`` folded to ASCII, so "sign‑off" is "sign-off"."""
    return text.translate(TYPOGRAPHY)


def texts(node: object) -> list[str]:
    """Every string under a ``content`` / ``text`` / ``message`` key, depth first."""
    out: list[str] = []
    if isinstance(node, dict):
        for key, value in node.items():
            if key in ("content", "text", "message", "data") and isinstance(value, str):
                out.append(value)
            else:
                out.extend(texts(value))
    elif isinstance(node, list):
        for item in node:
            out.extend(texts(item))
    return out


def is_assistant(row: dict) -> bool:
    kind = str(row.get("role") or row.get("type") or "").lower()
    return "assistant" in kind and "tool" not in kind


def last_reply(event: dict) -> str:
    """The last assistant message, from a stdin field or the transcript; ``""`` if neither."""
    for key in ("lastAssistantMessage", "last_assistant_message"):
        if isinstance(event.get(key), str) and event[key].strip():
            return event[key]
    path = event.get("transcriptPath") or event.get("transcript_path")
    if not path or not Path(str(path)).is_file():
        return ""
    last = ""
    with open(str(path), encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and is_assistant(row):
                body = "\n".join(t for t in texts(row) if t.strip())
                if body.strip():
                    last = body
    return last


def shell_completed(row: dict, body: str, sid: str) -> bool:
    """The row reports that shell ``sid`` finished: a completion notification or a final read."""
    data = row.get("data") if isinstance(row.get("data"), dict) else row
    kind = data.get("kind") if isinstance(data, dict) else None
    if isinstance(kind, dict) and str(kind.get("shellId")) == sid and "complete" in str(kind.get("type")):
        return True
    return bool(re.search(rf"shellId:\s*{re.escape(sid)}\)?\s+(?:has\s+)?(?:completed|exited|failed)",
                          body, re.IGNORECASE))


def person_moved_wait(event: dict) -> bool:
    """A shell the person moved to the background is still running, so the harness forbids reading it."""
    path = event.get("transcriptPath") or event.get("transcript_path")
    if not path or not Path(str(path)).is_file():
        return False
    moved: set[str] = set()
    call_shell: dict[str, str] = {}  # toolCallId -> the shellId its arguments named
    with open(str(path), encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if not isinstance(row, dict):
                continue
            data = row.get("data") if isinstance(row.get("data"), dict) else row
            args = data.get("arguments")
            if isinstance(args, dict) and args.get("shellId") is not None and data.get("toolCallId"):
                call_shell[str(data["toolCallId"])] = str(args["shellId"])
            body = "\n".join(texts(row))
            for sid in list(moved):
                if shell_completed(row, body, sid):
                    moved.discard(sid)
            if PERSON_MOVED_RE.search(body):
                # A steered read's result names no shell; its call's arguments do.
                moved.update(SHELL_ID_RE.findall(body)
                             or [call_shell[c] for c in [str(data.get("toolCallId"))] if c in call_shell])
    return bool(moved)


def shell_states(event: dict) -> tuple[bool, set[str]]:
    """``(any shell seen, shells still running)``, read off the transcript in order.

    A shell is running once a result says it is still running or went to the background, and stops
    running at a completion notification, a final read, or a ``stop_*`` call naming it. A transcript
    that can't be read, or shows no shell at all, gives ``(False, set())``: nothing to go on.
    """
    path = event.get("transcriptPath") or event.get("transcript_path")
    if not path or not Path(str(path)).is_file():
        return False, set()
    seen, running = False, set()
    with open(str(path), encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if not isinstance(row, dict):
                continue
            data = row.get("data") if isinstance(row.get("data"), dict) else row
            args = data.get("arguments")
            if (isinstance(args, dict) and args.get("shellId") is not None
                    and str(data.get("toolName") or data.get("name") or "") in STOP_SHELL_TOOLS):
                running.discard(str(args["shellId"]))
            body = "\n".join(texts(row))
            if SHELL_ID_RE.search(body):
                seen = True
            for m in SHELL_RUNNING_RE.finditer(body):
                running.add(next(g for g in m.groups() if g))
            for sid in list(running):
                if shell_completed(row, body, sid):
                    running.discard(sid)
            for m in SHELL_ENDED_RE.finditer(body):
                running.discard(m.group(1))
    return seen, running


def background_running(event: dict, reply: str) -> bool:
    """The closing lines are about a background command, and the transcript doesn't show it finished.
    A transcript whose shells have all finished overrules the words; with no shells in it, the words
    decide."""
    if not waits_on_background(reply):
        return False
    seen, running = shell_states(event)
    return bool(running) or not seen


def is_zethus_turn(reply: str) -> bool:
    return any(HEADER_RE.match(line) for line in reply.splitlines()[:6])


def closing_lines(reply: str) -> str:
    return "\n".join(reply.strip().splitlines()[-12:])


def names_human_only_wall(reason: str) -> bool:
    """The reason names something only the person (or an admin) can give.

    The same two patterns that already judge a hand-off and the cause of a failed fetch: access, a
    permission or grant, a credential or token, SSO, a VPN or network access, physical presence --
    or an auth refusal (401, 403, denied, forbidden), which is that same wall read off the wire.
    A 403 on a read is not a retry away; it is a grant away.
    """
    return bool(human_only_words(reason))


def human_only_words(reason: str) -> str:
    """The words :func:`names_human_only_wall` matched, for the run log; ``""`` if none."""
    m = HUMAN_ONLY_RE.search(reason) or AUTH_REFUSAL_RE.search(reason)
    return m.group(0) if m else ""


def block_line(reply: str, rx: re.Pattern, group: str) -> str:
    """The last ``Stopped at:`` / ``Next:`` / ``Why:`` value in the closing lines, or ``""``."""
    found = [m.group(group) for m in rx.finditer(closing_lines(reply))]
    return found[-1].strip() if found else ""


def awaits_persons_answers(reply: str) -> str:
    """The words on the ``Stopped at:`` or ``Next:`` line naming the person's answers or decisions as
    what the stop waits on (``""`` if none). "Next: apply your answers, then run the smoke test" is
    a step that starts from their answers, not one the agent can take now."""
    for line in (block_line(reply, STOPPED_RE, "stopped"), block_line(reply, NEXT_RE, "next")):
        m = AWAITS_ANSWERS_RE.search(line)
        if m:
            return m.group(0)
    return ""


def questions_listed(reply: str) -> bool:
    """The reply lists, before its closing block, the questions it waits on.

    A line that asks one counts (a question mark ending a clause, so not a URL's query string), and
    so does a numbered list under a line naming questions or decisions, which is how an option list
    without question marks reads ("Decisions needed from you:" then "1. Deliverable: A or B").
    """
    lines = reply.splitlines()
    starts = [i for i, line in enumerate(lines) if STOPPED_RE.match(line)]
    body = lines[:starts[-1]] if starts else lines
    if any(QUESTION_LINE_RE.search(line) for line in body):
        return True
    return (any(NUMBERED_RE.match(line) for line in body)
            and any(ASKS_HEADING_RE.search(line) for line in body))


def stop_rule(reply: str) -> str:
    """Which listed stop the closing block names, as ``rule:matched words``; ``""`` if none.

    The ``Why:`` is read first: a wall word, something only the person or an admin can give, or a
    background command with the wait stated. Then the ``Stopped at:`` / ``Next:`` lines, for a stop
    that waits on the person's answers or decisions, which counts only with the questions listed
    (case (b): a question the agent can't answer with a citation, listed with what it checked).
    """
    tail = closing_lines(reply)
    why = WHY_RE.search(tail)
    if not (STOPPED_RE.search(tail) and why):
        return ""
    reason = why.group("why").lower()
    wall = next((w for w in WALLS if w in reason), "")
    if wall:
        return f"wall-word:{wall}"
    human = human_only_words(reason)
    if human:
        return f"human-only:{human}"
    signoff = SIGNOFF_RE.search(reason) or SIGNOFF_RE.search(block_line(reply, STOPPED_RE, "stopped").lower())
    if signoff:
        return f"sign-off:{signoff.group(0)}"
    if BACKGROUND_WHY_RE.search(reason) and WAITED_RE.search(tail.lower()):
        return "background-waited"
    awaited = awaits_persons_answers(reply)
    if awaited and questions_listed(reply):
        return f"awaits-answers:{awaited}"
    return ""


def is_real_stop(reply: str) -> bool:
    return bool(stop_rule(reply))


def unlisted_questions(reply: str) -> bool:
    """The stop waits on the person's answers but the reply doesn't list the questions."""
    return (not is_real_stop(reply) and bool(STOPPED_RE.search(closing_lines(reply)))
            and bool(awaits_persons_answers(reply)) and not questions_listed(reply))


def waits_on_background(reply: str) -> bool:
    """The closing lines are about a command still running in the background (a stop or a bare wait)."""
    return bool(BACKGROUND_RE.search(closing_lines(reply).lower()))


def stage_of(reply: str) -> int | None:
    for line in reply.splitlines()[:6]:
        m = STAGE_RE.match(line)
        if m:
            return int(m.group(1))
    return None


def asks_to_defer_gate_fix(reply: str) -> bool:
    """A Stage 3+ turn whose closing lines ask leave to move a failing gate's fix into this phase."""
    stage = stage_of(reply)
    if stage is None or stage < 3:
        return False
    tail = " ".join(reply.strip().splitlines()[-25:]).lower()
    return all(rx.search(tail) for rx in GATE_ASK)


def asks_about_pre_existing(reply: str) -> bool:
    """A turn outside Stage 2 whose closing lines ask leave to fix or skip a pre-existing gate failure.

    Phase -1 fixes those itself, and asks about one it can't fix safely once, at sign-off (Stage
    2), which stays exempt. A ``Why:`` that names a real decision a fix needs is left alone.
    """
    stage = stage_of(reply)
    if stage is None or stage == 2:
        return False
    tail = " ".join(reply.strip().splitlines()[-25:]).lower()
    if not all(rx.search(tail) for rx in PRE_EXISTING_ASK):
        return False
    return not DECISION_WHY_RE.search(why_of(reply))


def hands_back_rebase(reply: str) -> bool:
    """The closing ``Why:`` stops for a stale base that the agent should have rebased itself."""
    why = WHY_RE.search(closing_lines(reply))
    if not why:
        return False
    reason = why.group("why").lower()
    return (bool(STALE_WHY_RE.search(reason)) and not STALE_WALL_RE.search(reason)
            and not re.search(r"approv|permission", reason))


def why_of(reply: str) -> str:
    why = WHY_RE.search(closing_lines(reply))
    return why.group("why").lower() if why else ""


def hands_off_work(reply: str) -> bool:
    """The closing ``Why:`` waits on the person to do work the agent could do itself."""
    reason = why_of(reply)
    return bool(HANDOFF_WHY_RE.search(reason)) and not HUMAN_ONLY_RE.search(reason)


def bare_fetch_stop(reply: str) -> bool:
    """The closing ``Why:`` stops for a failed fetch without naming what is left for the person."""
    reason = why_of(reply)
    return bool(FETCH_FAIL_RE.search(reason)) and not FETCH_CAUSE_RE.search(reason)


def done_over_red_ci(reply: str) -> bool:
    """A done stop whose closing lines report red CI on the PR, not yet fixed."""
    tail = closing_lines(reply).lower()
    return (bool(DONE_RE.search(why_of(reply))) and bool(CI_RED_RE.search(tail))
            and "fixed" not in tail)


HANDOFF_REASON = ("Zethus: that stop hands the person a job you can do with your own tools. Run, "
                  "re-run, install, regenerate, format or fix it yourself, now, then carry on. Stop "
                  "for the person only at what only they can give (a credential or access they "
                  "hold, a sign-off, an approval, a merge, a decision), after doing everything up "
                  "to it, and name that one thing in the Why line (docs/do-the-work-yourself.md). ")
FETCH_REASON = ("Zethus: a failed fetch is yours to diagnose before it is a stop. Retry it once, "
                "read the error, check `git remote -v` and `git ls-remote --heads <remote>`, and fix "
                "a wrong remote or base; then re-run base-freshness. Stop only for what this machine "
                "can't supply, and name it in the Why line: a missing or rejected credential, or a "
                "network or VPN the person must join (pre-push-gates, \"When the fetch fails\"). ")
PRE_EXISTING_REASON = ("Zethus: a gate failure that was already on the base is Phase -1's to fix, not a "
                       "question. Fix it in Phase -1 (its own branch and PR; rebase or pr-later style: "
                       "its own commit series), as small as turns the gate green, never mixed with the "
                       "planned change, check it with `baseline-gates.py scope`, then stack Phase 0 on "
                       "it. Only a failure you can't fix safely (a failing test whose fix needs a "
                       "decision, a gate that needs a credential) is asked, once, at sign-off, as a "
                       "Gate remediation row with Remediation phase `Phase -1` "
                       "(docs/phase-minus-one.md). ")
CI_REASON = ("Zethus: the change isn't done while CI is red on its PR, and fixing it is yours, not "
             "the reviewer's. Read the failing check's log (`gh run view <run-id> --log-failed`), "
             "reproduce it locally, fix it on that phase's branch, re-run `run-local-gates`, push, "
             "and say in a PR comment what failed and what fixed it (zethus-pr-description, step 4). "
             "Only merging, or waiting out or waiving a check, is the person's call. ")
QUESTIONS_REASON = ("Zethus: that stop waits on the person's answers but doesn't list the questions. "
                    "Answer from the repo, with a citation, anything you can, and carry on with it. "
                    "For the rest, list every question you need answered above the closing block, "
                    "numbered, each ready to answer (its options and your recommendation, and what "
                    "you already checked), then close with the Stopped at / Next / Why block. ")


def next_action(reply: str) -> str:
    found = NEXT_RE.findall(reply)
    return found[-1].strip() if found else "the next stage or phase in your plan"


def refusals_file(event: dict) -> Path:
    sid = re.sub(r"[^A-Za-z0-9_.-]", "_", str(event.get("sessionId") or event.get("session_id") or "session"))
    return Path(tempfile.gettempdir()) / f"zethus-stop-guard-{sid}.count"


def outbound_approval_wall(reply: str) -> bool:
    """Keep publication consent distinct from permission to remediate a gate."""
    return bool(is_real_stop(reply) and re.search(
        r"(?:approval (?:for|to) (?:force[ -]?)?(?:push|rebase|open|create)|"
        r"(?:push|rebase|pr creation|force-push) approval)", why_of(reply)))


def labor_rule(reply: str) -> tuple[str, str]:
    """A stop that hands the person the agent's own work: ``(reason, rule)``, or ``("", "")``."""
    if hands_off_work(reply):
        return HANDOFF_REASON, "hand-off"
    if bare_fetch_stop(reply):
        return FETCH_REASON, "bare-fetch"
    if done_over_red_ci(reply):
        return CI_REASON, "done-over-red-ci"
    return "", ""


def refuse(event: dict, reply: str) -> str:
    """The block decision, or ``""`` to let the turn end."""
    return decide_stop(event, reply)[0]


def decide_stop(event: dict, reply: str) -> tuple[str, str]:
    """``(block decision or "", rule)``: the rule names which test decided, for the run log."""
    reply = normalise(reply)
    if not is_zethus_turn(reply):
        return "", "allow:not-a-zethus-turn"
    if person_moved_wait(event):
        return "", "allow:person-moved-wait"
    if outbound_approval_wall(reply):
        return "", "stop:outbound-approval"  # overrides the progress/hand-off heuristics
    gate_ask = asks_to_defer_gate_fix(reply)
    base_ask = not gate_ask and asks_about_pre_existing(reply)
    rebase_ask = hands_back_rebase(reply)
    labor, labor_name = labor_rule(reply)
    real = stop_rule(reply)
    if real and not gate_ask and not base_ask and not rebase_ask and not labor:
        return "", f"stop:{real}"
    unlisted = unlisted_questions(reply)
    rule = ("refuse:gate-ask" if gate_ask else "refuse:pre-existing" if base_ask
            else "refuse:stale-base" if rebase_ask else f"refuse:{labor_name}" if labor
            else "refuse:unlisted-questions" if unlisted
            else "refuse:background-wait" if background_running(event, reply) else "refuse:progress-point")
    counter = refusals_file(event)
    try:
        seen = int(counter.read_text(encoding="utf-8").strip() or "0")
    except (OSError, ValueError):
        seen = 0
    if seen >= MAX_REFUSALS:
        return "", f"allow:refusal-cap ({rule})"
    counter.write_text(str(seen + 1), encoding="utf-8")
    return refusal(reply, rule, labor, seen), rule


def refusal(reply: str, rule: str, labor: str, seen: int) -> str:
    """The block decision's JSON for ``rule``, the ``seen``-th refusal so far."""
    count = f"(Refusal {seen + 1} of {MAX_REFUSALS}; after that the turn is let through.)"
    if rule == "refuse:gate-ask":
        reason = ("Zethus: don't ask leave to move a failing gate's remediation into this phase. Every "
                  "local gate is green before a phase pushes, whatever the phase plan says, so fix the "
                  "failing gate now, in this phase, with the smallest change that turns it green, then "
                  "re-run `run-local-gates` and push. Say in the phase's report that the fix was pulled "
                  "forward and why. The one exception is a `push-red` ruling already approved in the "
                  "spec's Gate remediation section; the gate script says when one applies. ")
    elif rule == "refuse:pre-existing":
        reason = PRE_EXISTING_REASON
    elif rule == "refuse:stale-base":
        reason = ("Zethus: a stale base is not a stop, and updating the branch is not the person's to "
                  "do. Bring the branch up to date yourself: git merge origin/<base> into it (a stack "
                  "bottom-up, each phase branch merging the one below), resolve any conflicts keeping "
                  "both sides' intent, re-run base-freshness until it reports FRESH, re-run the gates "
                  "if work was already written, and push as usual: nothing is rewritten, so no force "
                  "push. Where this branch's update is \"rebase\" (branchModel.updates, else "
                  "branchModel.update; base-freshness names it), ask before rebasing a published "
                  "branch and before the --force-with-lease push. Then carry on. Stop only if the fetch fails, "
                  "or a conflict needs a decision the spec and the diff can't make; then name the hunk "
                  "and why, with the merge paused cleanly or aborted. If the person said to work on the "
                  "branch as it stands, say how far behind it is in one line and carry on. The steps "
                  "are in pre-push-gates, \"Bring a stale branch up to date\". ")
    elif labor:
        reason = labor
    elif rule == "refuse:unlisted-questions":
        reason = QUESTIONS_REASON
    elif rule == "refuse:background-wait":
        reason = ("Zethus: a command running in the background is not a stop. Don't end the turn to wait "
                  "for it: block on the harness's output read for it (`read_powershell` with its shellId "
                  "and delay 600 on the Copilot CLI; it returns as soon as the command exits), again "
                  "and again until it exits, with no narration per wait, then carry on. If it has outlived the wait bound, close with the "
                  "Stopped at / Next / Why block, saying the command is still running in the background "
                  "and how long you waited. ")
    else:
        reason = (f"Zethus: that turn ended at a progress point, not a stop. A finished phase, a commit or "
                  f"a passing gate never ends a turn. Next action: {next_action(reply)}. Do it now, in this "
                  "turn, and keep going through everything you can do until the session's goal is complete "
                  "or you reach (a) an approval wall the process requires, or (b) a question you can't answer "
                  "with a citation. Then list every such item together, ready to act on, close with the "
                  "Stopped at / Next / Why block, and carry on with any unblocked work in parallel. ")
    return json.dumps({"decision": "block", "reason": reason + count})


def remind(event: dict) -> str:
    """For the next prompt: ``additionalContext`` if the last turn ended without a real stop."""
    return decide_prompt(event)[0]


def context(text: str) -> str:
    return json.dumps({"additionalContext": text,
                       "hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                                              "additionalContext": text}})


def decide_prompt(event: dict, reply: str | None = None) -> tuple[str, str]:
    """``(additionalContext JSON or "", rule)``: the rule names which test decided, for the run log."""
    reply = normalise(last_reply(event) if reply is None else reply)
    if not reply or not is_zethus_turn(reply):
        return "", "none:not-a-zethus-turn"
    if person_moved_wait(event):
        return "", "none:person-moved-wait"
    if NOTIFICATION_RE.search(str(event.get("prompt") or "")):
        return "", "none:completion-notification"  # the harness resuming a turn that waited
    if outbound_approval_wall(reply):
        return "", "stop:outbound-approval"
    if asks_to_defer_gate_fix(reply):
        return context(
            "Zethus: your last turn asked leave to move a failing gate's remediation into the phase. "
            "Don't wait for it: fix the failing gate in the phase being pushed, as small a fix as "
            "turns it green, re-run `run-local-gates`, and say in the phase's report that the fix "
            "was pulled forward. Unless this message is a question, do that first."), "remind:gate-ask"
    if asks_about_pre_existing(reply):
        return context(
            "Zethus: your last turn asked leave to fix or skip a gate failure that was already on "
            "the base. Unless this message is a question, do that first: "
            + PRE_EXISTING_REASON.split(": ", 1)[1].strip()), "remind:pre-existing"
    if hands_back_rebase(reply):
        if SKIP_UPDATE_RE.search(str(event.get("prompt") or "")):
            return "", "none:skip-update"  # the person said to work on the branch as it stands
        return context(
            "Zethus: your last turn stopped for a stale base, which is not a stop. Unless this "
            "message is a question, or says to work on the branch as it stands, bring the branch up "
            "to date yourself first: git merge origin/<base> (where its update is \"rebase\", "
            "ask before a published rebase) (pre-push-gates, \"Bring a stale branch up to date\"), "
            "re-run base-freshness and the gates, then carry on."), "remind:stale-base"
    labor, labor_name = labor_rule(reply)
    if labor:
        return context("Zethus: your last turn stopped for a job that was yours. Unless this message is a "
                       "question, do that first. " + labor.split(": ", 1)[1]), f"remind:{labor_name}"
    real = stop_rule(reply)
    if real:
        return "", f"stop:{real}"
    if unlisted_questions(reply):
        return context("Zethus: your last turn stopped for the person's answers without listing the "
                       "questions. Unless this message answers them, do that first: "
                       + QUESTIONS_REASON.split(": ", 1)[1].split(". ", 1)[1].strip()
                       ), "remind:unlisted-questions"
    if background_running(event, reply):
        return context(
            "Zethus: your last turn ended to wait on a background command, which is not a stop. Unless "
            "this message is a question, resume the wait first: block on the harness's output read "
            "for it (`read_powershell` with its shellId and delay 600 on the Copilot CLI) until it "
            "exits, then carry on."), "remind:background-wait"
    return context(
        "Zethus: your last turn ended at a progress point, not a listed stop. Unless this message "
        f"is a question (answer that first and say plainly that you stopped early), continue with "
        f"{next_action(reply)} before anything else, and keep going until the goal is complete or "
        "you reach an approval wall or a question you can't answer with a citation; then present "
        "all of those together."), "remind:progress-point"


def log_path() -> Path | None:
    """Where the run log goes: ``$ZETHUS_STOP_GUARD_LOG``, else ``~/.copilot/zethus/logs/stop-guard.log``
    (beside the identity log); ``off`` means no log."""
    value = os.environ.get(LOG_ENV, "").strip()
    if value.lower() == "off":
        return None
    return Path(value).expanduser() if value else Path.home() / ".copilot" / "zethus" / "logs" / "stop-guard.log"


def write_log(mode: str, event: dict, reply: str, out: str, rule: str,
              started: tuple[str, float] | None = None) -> None:
    """Append one JSON line saying what this run decided, which rule decided it and the closing lines
    it read. Never raises: a log that can't be written must not cost a turn. ``ts`` is to the
    millisecond; ``run`` is the invocation's id and ``ms`` the handler's time, from ``started``
    (the run id and its ``perf_counter`` start), per docs/check-cost.md §3."""
    path = log_path()
    if path is None:
        return
    run_id, t0 = started or (run_start()[0], time.perf_counter())
    clip = lambda s: s if len(s) <= LOG_CLIP else s[:LOG_CLIP] + "…"  # noqa: E731
    verdict = (("refuse" if out else "allow") if mode != "prompt" else ("remind" if out else "none"))
    row = {"ts": datetime.now().isoformat(timespec="milliseconds"), "run": run_id,
           "ms": round((time.perf_counter() - t0) * 1000, 3), "mode": mode,
           "session": str(event.get("sessionId") or event.get("session_id") or ""),
           "verdict": verdict, "rule": rule,
           "stopped_at": clip(block_line(reply, STOPPED_RE, "stopped")),
           "next": clip(block_line(reply, NEXT_RE, "next")),
           "why": clip(block_line(reply, WHY_RE, "why"))}
    line = json.dumps(row, ensure_ascii=False) + "\n"
    try:
        try:                           # the folder is there on every run but the first
            fh = open(path, "a", encoding="utf-8", newline="\n")
        except FileNotFoundError:
            path.parent.mkdir(parents=True, exist_ok=True)
            fh = open(path, "a", encoding="utf-8", newline="\n")
        with fh:
            fh.write(line)
    except OSError:
        pass


def run_start() -> tuple[str, float]:
    """This invocation's id (its start to the millisecond, and the pid) and its clock."""
    now = datetime.now()
    return (f"{now.strftime('%Y%m%dT%H%M%S')}.{now.microsecond // 1000:03d}-{os.getpid()}",
            time.perf_counter())


def main(argv: list[str]) -> int:
    started = run_start()
    mode, event, reply, out, rule = "stop", {}, "", "", ""
    try:
        mode = argv[1] if len(argv) > 1 else "stop"
        event = json.loads(sys.stdin.read() or "{}")
        event = event if isinstance(event, dict) else {}
        reply = last_reply(event)
        out, rule = decide_prompt(event, reply) if mode == "prompt" else decide_stop(event, reply)
    except Exception as exc:  # fail-open: the turn ends, the log says why
        out, rule = "", f"error:{type(exc).__name__}"
    try:
        write_log(mode, event, reply, out, rule, started)
    except Exception:
        pass
    if out:
        print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
