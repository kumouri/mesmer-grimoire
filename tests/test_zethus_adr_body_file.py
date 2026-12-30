"""Phase 4 of zethus/docs/check-cost.md: an ADR is written whole, in one new-adr call.

One class per row of the spec's Phase 4 test plan:

- a complete body file writes an ADR whose sections, header rows and index row match it, in one
  run;
- a body missing a heading, with an empty or untouched section, with zero or two **Chosen** rows,
  or a run without --source or --enforced-where, exits 2, names each problem, and leaves no ADR
  file and no index row, and the retry is the same command;
- a failure injected while writing the temporary file leaves no ADR file, and an existing ADR path
  is still refused (F11);
- --supersedes sets the old record's Superseded by and status and both index rows, with no other
  change to the old file;
- the write-adr skill tells the agent to compose the whole body and run new-adr --body-file once;

and, for the re-measure that judges it, check-cost.py counts body-file writes, refusals by problem,
and the edits on each ADR file after new-adr wrote it.
"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from tests import LOG_DIR

REPO = Path(__file__).resolve().parent.parent
KIT = REPO / "zethus"
SCRIPTS = KIT / "scripts"
SKILL = KIT / "skills" / "write-adr" / "SKILL.md"
DATE = "2026-01-15"
ADR_ID = f"{DATE}-use-the-outbox-pattern"


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


adr_mod = load(SCRIPTS / "new-adr.py", "zethus_adr_body_new_adr")
cost_mod = load(SCRIPTS / "check-cost.py", "zethus_adr_body_check_cost")

SECTIONS = {
    "Decision": "Publish order events through the transactional outbox; never from the request "
                "handler.",
    "Context": "Orders are lost when the broker is down (spec F3, `orders/handler.py:40`).",
    "Options considered": (
        "| Option | What it means | What it costs | |\n"
        "|---|---|---|---|\n"
        "| A — outbox | write the event in the order's transaction | a relay process | **Chosen** |\n"
        "| B — publish in the handler | send it straight to the broker | lost events | |\n"
        "| C — do nothing | keep losing events | support tickets | |"),
    "Consequences": "- **Easier:** no lost events.\n- **Harder:** a relay to run.\n"
                    "- **New obligations:** the relay's lag is monitored.",
    "Why not the others": "- B loses events whenever the broker is down.\n"
                          "- C is the incident we are fixing.",
    "Revisit when": "The broker offers transactional publishes.",
}


def body(sections: dict | None = None, order: list[str] | None = None) -> str:
    sections = SECTIONS if sections is None else sections
    names = order or list(sections)
    return "\n\n".join(f"## {name}\n\n{sections[name]}" for name in names) + "\n"


def isolate_home(test: unittest.TestCase, home: Path) -> None:
    env = {"HOME": str(home), "USERPROFILE": str(home),
           "LOCALAPPDATA": str(home / "AppData" / "Local"), "ZETHUS_IDENTITY_FORGE": "off"}
    patcher = mock.patch.dict(os.environ, env)
    patcher.start()
    test.addCleanup(patcher.stop)
    os.environ.pop("ZETHUS_CONFIG", None)


class AdrCase(unittest.TestCase):
    """A throwaway repo, and a scratch folder outside it for body files."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.repo, self.scratch = root / "repo", root / "scratch"
        self.repo.mkdir()
        self.scratch.mkdir()
        isolate_home(self, root / "home")
        self.log_path = Path(LOG_DIR) / f"new-adr-{self.id().rsplit('.', 1)[-1]}.log"
        patcher = mock.patch.dict(os.environ, {"ZETHUS_NEW_ADR_LOG": str(self.log_path)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.adr_dir = self.repo / "docs" / "adr"
        self.index = self.adr_dir / "README.md"

    def tearDown(self):
        self._tmp.cleanup()

    def body_file(self, text: str, name: str = "adr-body.md") -> Path:
        path = self.scratch / name
        path.write_text(text, encoding="utf-8")
        return path

    def run_adr(self, *argv: str) -> tuple[int, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = adr_mod.main(["--repo", str(self.repo), *argv])
        return code, out.getvalue() + err.getvalue()

    def write(self, text: str | None = None, *extra: str, title="Use the outbox pattern",
              source="spec §4, question 2", enforced="orders/outbox.py publish()") -> tuple[int, str]:
        path = self.body_file(body() if text is None else text)
        argv = [title, "--date", DATE, "--deciders", "Alex Example", "--body-file", str(path)]
        if source is not None:
            argv += ["--source", source]
        if enforced is not None:
            argv += ["--enforced-where", enforced]
        return self.run_adr(*argv, *extra)

    def files(self) -> list[str]:
        return sorted(p.name for p in self.adr_dir.iterdir()) if self.adr_dir.exists() else []

    def logged(self) -> str:
        return self.log_path.read_text(encoding="utf-8") if self.log_path.exists() else ""


class OneCallWritesTheWholeRecord(AdrCase):

    def test_a_complete_body_writes_the_record_its_rows_and_its_index_row(self):
        code, out = self.write(None, "--status", "Accepted", "--question-class", "event delivery",
                               "--option", "outbox")
        self.assertEqual(code, 0, out)
        text = (self.adr_dir / f"{ADR_ID}.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith(f"# {ADR_ID}: Use the outbox pattern\n"))
        for row in ("| Status | Accepted |", "| Date | 2026-01-15 |", "| Deciders | Alex Example |",
                    "| Recorded by | Zethus (AI agent) |", "| Question class | event delivery |",
                    "| Chosen option | outbox |", "| Source | spec §4, question 2 |",
                    "| Enforced where | orders/outbox.py publish() |", "| Supersedes | — |",
                    "| Superseded by | — |"):
            self.assertIn(row, text)
        # Every section is the body's, byte for byte, after the header.
        self.assertTrue(text.endswith(body()), text)
        self.assertNotIn("{{", text)
        self.assertNotIn("Delete this note", text, "nobody edits the file to delete the note")
        self.assertNotIn("the spec section, ticket, PR or meeting", text)
        index = self.index.read_text(encoding="utf-8")
        self.assertIn(f"| [{ADR_ID}]({ADR_ID}.md) | Use the outbox pattern | Accepted | {DATE} |",
                      index)
        self.assertEqual(self.files(), [f"{ADR_ID}.md", "README.md"], "no temporary file left")
        self.assertIn(f"created docs/adr/{ADR_ID}.md", out)

    def test_the_body_can_come_from_stdin(self):
        stdin = mock.Mock()
        stdin.buffer = io.BytesIO(body().replace("\n", "\r\n").encode("utf-8-sig"))
        with mock.patch.object(sys, "stdin", stdin):
            code, out = self.run_adr("Use the outbox pattern", "--date", DATE, "--deciders", "A",
                                     "--body-file", "-", "--source", "chat", "--enforced-where",
                                     "convention only")
        self.assertEqual(code, 0, out)
        text = (self.adr_dir / f"{ADR_ID}.md").read_text(encoding="utf-8")
        self.assertTrue(text.endswith(body()), "CRLF and a BOM are normalised")
        self.assertIn("body=stdin", self.logged())

    def test_the_log_says_body_file_and_times_the_write(self):
        self.assertEqual(self.write()[0], 0)
        log = self.logged()
        self.assertRegex(log, r"new-adr: start .*\bbody=file\b.*\bsupersedes=no\b")
        self.assertIn(f"new-adr: wrote docs/adr/{ADR_ID}.md", log)
        self.assertRegex(log, r"step write: [\d.]+ ms")

    def test_without_body_file_the_template_is_written_as_before(self):
        code, out = self.run_adr("Use the outbox pattern", "--date", DATE, "--deciders", "A")
        self.assertEqual(code, 0, out)
        text = (self.adr_dir / f"{ADR_ID}.md").read_text(encoding="utf-8")
        template = (KIT / "templates" / "adr.md").read_text(encoding="utf-8")
        self.assertIn("Delete this note.", text)
        self.assertTrue(text.endswith(template.split("\n## Decision", 1)[1]))
        self.assertIn("body=none", self.logged())


class ARefusalWritesNothing(AdrCase):

    def assertRefused(self, result, *needles: str):
        code, out = result
        self.assertEqual(code, 2, out)
        self.assertIn("refused, and nothing was written", out)
        for needle in needles:
            self.assertIn(needle, out)
        self.assertEqual(self.files(), [], "no ADR file, no index, no temporary file")

    def test_a_missing_heading(self):
        sections = dict(SECTIONS)
        del sections["Context"]
        self.assertRefused(self.write(body(sections)), "missing heading `## Context`")

    def test_an_empty_section(self):
        self.assertRefused(self.write(body(dict(SECTIONS, Consequences=""))),
                           "section `## Consequences` is empty")

    def test_an_untouched_section(self):
        template = (KIT / "templates" / "adr.md").read_text(encoding="utf-8")
        context = template.split("## Context\n", 1)[1].split("\n## ", 1)[0].strip()
        self.assertRefused(self.write(body(dict(SECTIONS, Context=context))),
                           "section `## Context` still holds the template's guidance text")

    def test_an_unfilled_cell(self):
        options = SECTIONS["Options considered"].replace("| a relay process |", "| … |")
        self.assertRefused(self.write(body(dict(SECTIONS, **{"Options considered": options}))),
                           "section `## Options considered` has a table cell still `…`")

    def test_zero_chosen_rows(self):
        options = SECTIONS["Options considered"].replace("**Chosen**", "")
        self.assertRefused(self.write(body(dict(SECTIONS, **{"Options considered": options}))),
                           "has 0 rows marked **Chosen**; exactly one must be")

    def test_two_chosen_rows(self):
        options = SECTIONS["Options considered"].replace("| lost events | |",
                                                         "| lost events | **Chosen** |")
        self.assertRefused(self.write(body(dict(SECTIONS, **{"Options considered": options}))),
                           "has 2 rows marked **Chosen**; exactly one must be")

    def test_no_source_and_no_enforced_where(self):
        self.assertRefused(self.write(source=None), "--source is missing")
        self.assertRefused(self.write(enforced=None), "--enforced-where is missing")
        self.assertRefused(self.write(source="TBD", enforced="…"), "--source is missing",
                           "--enforced-where is missing")

    def test_headings_out_of_order_a_placeholder_and_text_before_the_first(self):
        order = ["Context", "Decision", *list(SECTIONS)[2:]]
        self.assertRefused(self.write(body(order=order)), "the headings are out of order")
        self.assertRefused(self.write(body(dict(SECTIONS, Decision="Use {{thing}}."))),
                           "placeholder left in the body: {{thing}}")
        self.assertRefused(self.write("# My ADR\n\n" + body()),
                           "the body has text before `## Decision`")

    def test_every_problem_is_named_at_once_and_logged_by_code_only(self):
        sections = dict(SECTIONS, Consequences="")
        del sections["Revisit when"]
        sections["Options considered"] = SECTIONS["Options considered"].replace("**Chosen**", "")
        sections["Decision"] = "SECRET-BODY-TEXT decision."
        code, out = self.write(body(sections), source=None)
        self.assertEqual(code, 2)
        self.assertIn("(4 problems)", out)
        for needle in ("missing heading `## Revisit when`", "`## Consequences` is empty",
                       "0 rows marked **Chosen**", "--source is missing"):
            self.assertIn(needle, out)
        log = self.logged()
        self.assertIn("new-adr: refused: chosen-count, empty-section, missing-heading, no-source",
                      log)
        self.assertNotIn("SECRET-BODY-TEXT", log)
        self.assertRegex(log, r"new-adr: exit 2 in [\d.]+s")

    def test_the_retry_is_the_same_command(self):
        path = self.body_file(body(dict(SECTIONS, Context="")))
        argv = ["Use the outbox pattern", "--date", DATE, "--deciders", "A", "--body-file",
                str(path), "--source", "chat", "--enforced-where", "convention only"]
        self.assertEqual(self.run_adr(*argv)[0], 2)
        self.assertEqual(self.files(), [])
        path.unlink()                                   # re-created whole, never edited
        self.body_file(body())
        code, out = self.run_adr(*argv)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.files(), [f"{ADR_ID}.md", "README.md"])

    def test_an_existing_index_is_left_unchanged(self):
        self.assertEqual(self.write(title="First decision")[0], 0)
        before = self.index.read_bytes()
        self.assertEqual(self.write(body(dict(SECTIONS, Context="")))[0], 2)
        self.assertEqual(self.index.read_bytes(), before)
        self.assertFalse((self.adr_dir / f"{ADR_ID}.md").exists())


class NeverAPartialFile(AdrCase):

    def test_a_failure_while_writing_the_temporary_file_leaves_no_adr(self):
        def half_then_fail(fh, text):
            fh.write(text[: len(text) // 2])
            raise OSError(28, "No space left on device")

        with mock.patch.object(adr_mod, "_emit", half_then_fail):
            code, out = self.write()
        self.assertEqual(code, 1, out)
        self.assertIn("Nothing was written, so run the same command again", out)
        self.assertFalse((self.adr_dir / f"{ADR_ID}.md").exists())
        self.assertFalse(self.index.exists(), "the index row follows the record, never precedes it")
        self.assertEqual(self.files(), [], "the temporary file is removed too")
        self.assertIn("new-adr: write failed at the record: OSError", self.logged())
        self.assertEqual(self.write()[0], 0, "the same command then succeeds")

    def test_an_existing_adr_path_is_still_refused(self):
        self.adr_dir.mkdir(parents=True)
        existing = self.adr_dir / f"{ADR_ID}.md"
        existing.write_text("hand written", encoding="utf-8")
        code, out = self.write()
        self.assertEqual(code, 2)
        self.assertIn("refusing to overwrite existing file", out)
        self.assertEqual(existing.read_text(encoding="utf-8"), "hand written")

    def test_a_name_taken_after_the_check_is_never_renamed_over(self):
        target = self.scratch / "taken.md"
        target.write_text("first", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            adr_mod.place_new(target, "second")
        self.assertEqual(target.read_text(encoding="utf-8"), "first")
        self.assertEqual(sorted(p.name for p in self.scratch.iterdir()), ["taken.md"])

    def test_a_failure_after_the_record_names_the_step_and_leaves_it_whole(self):
        real = adr_mod.replace_whole

        def index_fails(target, text):
            if target.name == "README.md":
                raise OSError(13, "Permission denied")
            return real(target, text)

        with mock.patch.object(adr_mod, "replace_whole", index_fails):
            code, out = self.write()
        self.assertEqual(code, 1, out)
        self.assertIn("is written whole, but the index row failed", out)
        text = (self.adr_dir / f"{ADR_ID}.md").read_text(encoding="utf-8")
        self.assertTrue(text.endswith(body()))


class SupersedingInTheSameCall(AdrCase):
    OLD = f"{DATE}-publish-from-the-handler"

    def setUp(self):
        super().setUp()
        code, out = self.write(None, "--status", "Accepted", title="Publish from the handler")
        self.assertEqual(code, 0, out)
        self.old = self.adr_dir / f"{self.OLD}.md"

    def test_the_old_record_and_both_index_rows_change_and_nothing_else(self):
        before = self.old.read_text(encoding="utf-8").split("\n")
        code, out = self.write(None, "--supersedes", self.OLD, "--status", "Accepted")
        self.assertEqual(code, 0, out)
        after = self.old.read_text(encoding="utf-8").split("\n")
        changed = [(a, b) for a, b in zip(before, after) if a != b]
        self.assertEqual(len(before), len(after))
        self.assertEqual(changed, [("| Status | Accepted |", "| Status | Superseded |"),
                                   ("| Superseded by | — |",
                                    f"| Superseded by | [{ADR_ID}]({ADR_ID}.md) |")])
        new = (self.adr_dir / f"{ADR_ID}.md").read_text(encoding="utf-8")
        self.assertIn(f"| Supersedes | [{self.OLD}]({self.OLD}.md) |", new)
        index = self.index.read_text(encoding="utf-8")
        self.assertIn(f"| [{self.OLD}]({self.OLD}.md) | Publish from the handler | Superseded | "
                      f"{DATE} |", index)
        self.assertIn(f"| [{ADR_ID}]({ADR_ID}.md) | Use the outbox pattern | Accepted | {DATE} |",
                      index)
        self.assertIn(f"superseded docs/adr/{self.OLD}.md", out)
        self.assertRegex(self.logged(), r"supersedes=yes")

    def test_a_crlf_old_record_keeps_every_other_byte(self):
        raw = self.old.read_bytes().replace(b"\n", b"\r\n")
        self.old.write_bytes(raw)
        self.assertEqual(self.write(None, "--supersedes", f"{self.OLD}.md")[0], 0)
        after = self.old.read_bytes()
        self.assertEqual(after.count(b"\r\n"), raw.count(b"\r\n"))
        self.assertNotIn(b"\n", after.replace(b"\r\n", b""), "no bare LF introduced")
        self.assertIn(b"| Status | Superseded |\r\n", after)

    def test_an_unknown_or_already_superseded_id_is_refused_before_writing(self):
        code, out = self.write(None, "--supersedes", f"{DATE}-no-such-thing")
        self.assertEqual(code, 2)
        self.assertIn("no such ADR", out)
        self.assertFalse((self.adr_dir / f"{ADR_ID}.md").exists())
        self.assertEqual(self.write(None, "--supersedes", self.OLD)[0], 0)
        before = self.old.read_bytes()
        code, out = self.write(None, "--supersedes", self.OLD, title="A third decision")
        self.assertEqual(code, 2)
        self.assertIn(f"it is already superseded by [{ADR_ID}]({ADR_ID}.md)", out)
        self.assertEqual(self.old.read_bytes(), before)
        self.assertFalse((self.adr_dir / f"{DATE}-a-third-decision.md").exists())


class TheSkillSaysOneCall(unittest.TestCase):

    def test_compose_the_whole_body_and_run_new_adr_body_file_once(self):
        text = " ".join(SKILL.read_text(encoding="utf-8").split())
        self.assertIn("Compose the entire record first, then run `new-adr.py --body-file` once", text)
        self.assertIn("never edit it afterwards", text)
        self.assertIn("Never create the record from the bare template and then fill its sections "
                      "in with edits", text)
        self.assertIn("--supersedes <old id>", text)
        self.assertIn("creating a new body file whole, rather than editing the old one", text)
        procedure = text.split("## Procedure", 1)[1].split("## Changing a decision", 1)[0]
        steps = re.findall(r"(?:^| )(\d)\. \*\*", procedure)
        self.assertEqual(steps, ["1", "2", "3", "4"], "the old steps 2 to 7 are one composed body")
        for gone in ("2. **Decision.**", "6. **Enforced where.**", "fill in its `Supersedes`"):
            self.assertNotIn(gone, text)


class CheckCostCountsTheAdrRows(unittest.TestCase):
    """The re-measure's ADR rows, from logs in the Phase 4 format."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.logs = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def adr_log(self) -> None:
        lines = []
        for n, (body_kind, minute) in enumerate((("file", 0), ("none", 1))):
            run = f"[20270101T09{minute:02d}00.000-{n}]"
            adr = "a-body" if body_kind == "file" else "b-template"
            lines += [f"2027-01-01T09:{minute:02d}:00.000 {run} new-adr: start status=Proposed "
                      f"repo=abc worktree=abc head=- branch=- session=- deciders=resolved "
                      f"index=yes body={body_kind} supersedes=no",
                      f"2027-01-01T09:{minute:02d}:00.100 {run} new-adr: wrote docs/adr/2027-01-01-{adr}.md",
                      f"2027-01-01T09:{minute:02d}:00.200 {run} new-adr: exit 0 in 0.200s"]
        run = "[20270101T090200.000-9]"
        lines += [f"2027-01-01T09:02:00.000 {run} new-adr: start status=Proposed repo=a worktree=a "
                  "head=- branch=- session=- deciders=resolved index=yes body=file supersedes=no",
                  f"2027-01-01T09:02:00.010 {run} new-adr: refused: chosen-count, missing-heading",
                  f"2027-01-01T09:02:00.020 {run} new-adr: exit 2 in 0.020s"]
        (self.logs / "new-adr.log").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def guard_log(self, rows: list[dict]) -> None:
        with open(self.logs / "approval-guard.log", "w", encoding="utf-8") as fh:
            for row in rows:
                fh.write(json.dumps(row) + "\n")

    @staticmethod
    def call(ts: str, tool: str, args: dict, result: dict | None, session="s1") -> list[dict]:
        rows = [{"ts": f"2027-01-01T{ts}.000", "run": ts, "mode": "pre", "hook": "preToolUse",
                 "session": session, "tool": tool, "args": args},
                {"ts": f"2027-01-01T{ts}.000", "run": ts, "mode": "pre", "decision": "default"}]
        if result is not None:
            rows.append({"ts": f"2027-01-01T{ts}.500", "run": ts + "p", "mode": "post",
                         "hook": "postToolUse", "session": session, "tool": tool,
                         "result": result})
        return rows

    def test_body_split_refusals_and_edits_per_adr(self):
        self.adr_log()
        tpl = "docs/adr/2027-01-01-b-template.md"
        ok = {"resultType": "success", "textResultForLlm": "edited"}
        bad = {"resultType": "failure", "textResultForLlm": "no match"}
        self.guard_log(
            self.call("08:59:00", "edit", {"path": tpl, "old_str": "x"}, bad)       # before: no
            + self.call("09:05:00", "edit", {"path": tpl, "old_str": "x"}, bad)
            + self.call("09:06:00", "edit", {"path": tpl, "old_str": "x"}, ok)       # a retry
            + self.call("09:07:00", "create", {"path": tpl, "file_text": "all"}, ok)  # overwrite
            + self.call("09:08:00", "powershell", {"command": f"git apply fix.patch # {tpl}"},
                        {"resultType": "success",
                         "textResultForLlm": "error\n<shellId: 3 completed with exit code 1>"})
            + self.call("09:09:00", "edit", {"path": "docs/adr/README.md",
                                             "new_str": "2027-01-01-b-template.md"}, ok)  # index
            + self.call("09:10:00", "view", {"path": tpl}, ok))                      # a read
        rows, extra = cost_mod.measure(self.logs)
        split = extra["new-adr"]
        self.assertEqual((split["body"], split["template"], split["refused"]), (1, 1, 1))
        self.assertEqual(split["problems"], {"chosen-count": 1, "missing-heading": 1})
        files = extra["adr-edits"]["files"]
        with_body = next(f for f in files if f["body"])
        without = next(f for f in files if not f["body"])
        self.assertEqual((with_body["edits"], with_body["patches"]), (0, 0))
        self.assertEqual({k: without[k] for k in ("edits", "failed", "retried", "overwrites",
                                                   "patches", "failed_patches", "unknown")},
                         {"edits": 3, "failed": 1, "retried": 1, "overwrites": 1, "patches": 1,
                          "failed_patches": 1, "unknown": 0})
        self.assertAlmostEqual(without["wall_s"], 2.0)
        text = cost_mod.render(rows, extra, None)
        self.assertIn("1 written whole with --body-file, 1 without.", text)
        self.assertIn("new-adr refusals: 1: chosen-count 1, missing-heading 1.", text)
        self.assertIn("| with --body-file | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0.0 |", text)
        self.assertIn("| without | 1 | 1 | 3 | 1 | 1 | 1 | 1 | 2.0 |", text)
        self.assertNotIn("b-template", text, "no file name is printed")
        self.assertNotIn("b-template", json.dumps(extra), "nor put in --json")

    def test_a_silent_result_is_unknown_never_zero(self):
        self.adr_log()
        self.guard_log(self.call("09:05:00", "edit", {"path": "docs/adr/2027-01-01-a-body.md"},
                                 {"textResultForLlm": "done"}))
        rows, extra = cost_mod.measure(self.logs)
        text = cost_mod.render(rows, extra, None)
        self.assertIn("| with --body-file | 1 | 1 | 1 | unknown (1 silent) | unknown (1 silent) |",
                      text)

    def test_no_approval_log_is_not_observable(self):
        self.adr_log()
        rows, extra = cost_mod.measure(self.logs)
        self.assertIsNone(extra["adr-edits"])
        self.assertIn("ADR edits after new-adr wrote them: not observable",
                      cost_mod.render(rows, extra, None))


if __name__ == "__main__":
    unittest.main()
