"""A revision request is not a sign-off: the wall re-opens on the revised spec.

Ceryce's report, 2026-11-30 (``zethus/docs/a-revision-is-not-a-sign-off.md``): asked to sign off on
a spec, she answered with a revision instead of an approval. The kit applied the revision and went
straight on to implementation, never asking her to approve the revised spec.

The rules already named "an amended spec" as an approval wall. What they never said was that a
revision request *is not an approval*: the sign-off rule listed only passive answers (silence, a
question, "maybe") as non-sign-offs, and every *On sign-off* step ran unconditionally into Phase 0.
These tests hold the named case in every place sign-off is described, and hold the four steps of a
revision round in the long form.
"""
from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
KIT = REPO / "zethus"
AGENTS = ("com.github.copilot/agents/zethus.agent.md", "agents/zethus.agent.md")
DOC = "docs/a-revision-is-not-a-sign-off.md"


def read(relative: str) -> str:
    return (KIT / relative).read_text(encoding="utf-8")


def flat(text: str) -> str:
    """The text as one line, so an assertion doesn't depend on where a sentence wraps."""
    return " ".join(text.split())


class RevisionIsNotASignOffTests(unittest.TestCase):
    def test_the_agent_file_and_its_mirror_name_the_case(self):
        for name in AGENTS:
            agent = flat(read(name))
            with self.subTest(copy=name):
                self.assertIn("**A revision request re-opens the wall.**", agent)
                # The rule's own list of what does not count now names a revision, beside the
                # passive answers it used to list alone.
                self.assertIn('silence, a question, "maybe" and **a revision** don\'t', agent)
                self.assertIn("never an approval-with-changes", agent)
                self.assertIn("No implementation code until an approval names that revision", agent)
                self.assertIn("Every round, again", agent)
                self.assertIn("a-revision-is-not-a-sign-off.md", agent)

    def test_the_rule_sits_with_the_other_sign_off_rules(self):
        """Stated once, where the rest of the sign-off rules live, not in a section of its own."""
        agent = read(AGENTS[0])
        section = agent.split("## How you behave at every turn", 1)[1].split("\n## ", 1)[0]
        self.assertIn("**Only a sign-off counts as a sign-off.**", section)
        self.assertIn("**A revision request re-opens the wall.**", section)

    def test_the_working_agreement_agrees(self):
        instructions = flat(read("copilot-instructions.md"))
        self.assertIn("**A revision is not a sign-off.**", instructions)
        self.assertIn("nothing is approved-with-changes", instructions)
        self.assertIn("ask for sign-off again on the revised spec", instructions)
        self.assertIn("a-revision-is-not-a-sign-off.md", instructions)

    def test_the_conduct_skill_carries_the_four_steps_of_a_round(self):
        conduct = read("skills/zethus-conduct/SKILL.md")
        self.assertIn("## A revision is not a sign-off", conduct)
        section = flat(conduct.split("## A revision is not a sign-off", 1)[1].split("\n## ", 1)[0])
        self.assertIn("There is no approval-with-changes", section)
        for step in ("**Apply the revision**", "**Leave the status `DRAFT`**",
                     "**Say what changed**", "**Ask the sign-off picker again**"):
            self.assertIn(step, section, step)
        self.assertIn("waiting for your sign-off on the revised spec", section)
        self.assertIn("however small the revision", section)
        # Being the picker's own second option is the misreading the section has to close.
        self.assertIn('picking "change it" asks you for a new spec, not for code', section)
        # The wall list points at the long form rather than naming the amendment bare.
        walls = conduct.split("**(a) An approval wall**", 1)[1].split("\n- ", 1)[0]
        self.assertIn("#a-revision-is-not-a-sign-off", walls)

    def test_both_spec_skills_branch_before_their_on_sign_off_steps(self):
        """The *On sign-off* steps were unconditional; now a revision has its own branch first."""
        for name in ("write-spec-minimum", "write-spec-full"):
            text = read(f"skills/{name}/SKILL.md")
            with self.subTest(skill=name):
                before, after = text.split("## On sign-off" if name == "write-spec-full"
                                           else "On sign-off, record", 1)
                branch = flat(before)
                self.assertIn("approve the spec as written, or change it", branch)
                self.assertIn("revises the spec instead of approving it", branch)
                self.assertIn("there is no", branch)
                self.assertIn("approval-with-changes", branch)
                self.assertIn("leave the status `DRAFT`", branch)
                self.assertIn("*Signed off* empty", branch)
                self.assertIn("ask the picker again over the revised spec", branch)
                self.assertIn("a-revision-is-not-a-sign-off.md", branch)
                # The unconditional hand-off into Phase 0 still follows the approval, unchanged.
                self.assertIn("start Phase 0 with [implement-phase]", after, name)

    def test_the_full_spec_skill_lists_the_misreading_as_an_anti_pattern(self):
        anti = flat(read("skills/write-spec-full/SKILL.md").split("## Anti-patterns", 1)[1])
        self.assertIn("Reading a revision request as approval-with-changes", anti)

    def test_the_readme_says_what_a_revision_does(self):
        readme = flat(read("README.md"))
        self.assertIn("Only an approval ends the spec stage", readme)
        self.assertIn("asks for sign-off again on the revised spec", readme)
        self.assertIn("[a revision is not a sign-off](docs/a-revision-is-not-a-sign-off.md)", readme)

    def test_the_decision_record_paraphrases_the_report(self):
        doc = read(DOC)
        self.assertIn("| Status | Accepted |", doc)
        self.assertIn("Ceryce Armstrong", doc)
        self.assertIn("Ceryce's report, paraphrased", doc)
        self.assertIn("## Options considered", doc)
        self.assertIn("## Consequences", doc)
        # A public repo: the record describes the report, quoting none of it.
        self.assertNotIn("verbatim", doc)
        self.assertNotIn("\n> ", doc, "no block quotes")
        # It says where the rule is enforced, so the next edit knows every copy to keep in step.
        for place in ("zethus.agent.md", "copilot-instructions.md", "zethus-conduct",
                      "write-spec-minimum", "write-spec-full",
                      "tests/test_zethus_revision_signoff.py"):
            self.assertIn(place, doc, place)

    def test_no_new_gate_cap_or_confirmation_was_added(self):
        """The fix is the text of one wall, not a hook: the stop guard is untouched by it."""
        guard = read("com.github.copilot/hooks/stop_guard.py")
        self.assertNotIn("revision", guard.lower())

    def test_the_stop_guard_already_accepts_a_revised_spec_sign_off_stop(self):
        spec = importlib.util.spec_from_file_location(
            "revision_stop_guard", KIT / "com.github.copilot/hooks/stop_guard.py")
        stop = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(stop)
        event = {"sessionId": "revision", "cwd": str(REPO)}
        reply = ("Stage 2 · Spec — step 13 of 13: sign-off requested\n"
                 "Stopped at: Stage 2 · Spec — revision applied, sign-off requested again\n"
                 "Next: Stage 3 · Implement — Phase 0, once the revised spec is signed off\n"
                 "Why: waiting for your sign-off on the revised spec")
        self.assertEqual(stop.refuse(event, reply), "")
        self.assertEqual(stop.remind(dict(event, lastAssistantMessage=reply)), "")


if __name__ == "__main__":
    unittest.main()
