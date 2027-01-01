"""The chat answer to "evaluate my idea", using the pickle question that exposed the problems."""

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.services.idea_assessment import (  # noqa: E402
    assessment_outline,
    finish_assessment,
    is_idea_evaluation,
)
from backend.services.response_provenance import show_step_numbers  # noqa: E402

QUESTION = (
    "I am planning to start a homemade mango and lemon pickle business from home in Jaipur, Rajasthan. I am a "
    "first-time woman entrepreneur with an available starting budget of ₹10,000. I am at the idea stage and have not "
    "started selling yet.\n\nHelp me evaluate this business idea. Cover target customers, demand validation, "
    "differentiation, materials and equipment, packaging, operations, costs, risks, food safety and compliance, and "
    "practical first steps for the first 30 days.\n\nClearly distinguish confirmed information from assumptions. Do not "
    "invent market statistics, supplier prices, customer numbers or guaranteed sales."
)
# Headings as Gemma writes them, with the faults of the answer saved on 1 January 2027.
FAULTY = """**What you told me:**

* You have a starting budget of ₹10,000 and live in Jaipur.

**What I am assuming:**

* I am assuming you have a fully equipped kitchen.
* I am assuming you will sell directly to buyers at first.

**Potential customers:**

* Families who eat pickle with daily meals.
* There is strong demand for pickle in Jaipur.

**Checking demand:**

Speak to at least 5-10 people who eat pickle. Then speak to 200 customers. Ask whether they would buy it.

**Standing out:**

Use good ingredients (especially mangoes – Jaipur is known for them). Test a milder flavour with buyers.

**Materials and equipment:**

You already have the basic equipment. List the tools you need.

**Operations:**

Start with 20-30 jars per batch. Buy 5 kg of mangoes. Allocate a part of your budget to spices.

**Risks:**

* Spoilage: work cleanly. The pickle lasts 6 months.

**Food safety and compliance:**

You *must* register with FSSAI. It involves an online application and inspection. Keep surfaces clean.

**Your first 30 days:**

**10. Week 1-2:** Finalize your recipe and register with FSSAI.
**11. Week 3-4:** Produce 20-30 jars.

**To help me next:**

1. Do you have a kitchen?
2. What is your income target?
3. Are you familiar with the FSSAI registration process?
4. Who will deliver?
"""


def finish(reply=FAULTY, question=QUESTION, profile=None, language="en", food=True):
    return finish_assessment(reply, question, profile, language, food)


class AssessmentTests(unittest.TestCase):
    def test_only_requests_for_an_evaluation_use_this_path(self):
        for question in (QUESTION, "Please assess my tailoring business idea.", "Is this a good business idea?",
                         "मेरे अचार के विचार का मूल्यांकन कीजिए"):
            self.assertTrue(is_idea_evaluation(question), question)
        for question in ("How do I price my product?", "How can I validate my idea?", "Suggest three first steps.",
                         "I want to start a homemade pickle business.", "How should I test my recipe?"):
            self.assertFalse(is_idea_evaluation(question), question)

    def test_unsupported_claims_from_the_saved_answer_are_removed(self):
        reply = finish()
        for claim in ("known for", "strong demand", "20-30", "200", "5 kg", "6 months", "must", "equipped kitchen",
                      "already have the basic equipment", "Allocate", "income target?\n3"):
            self.assertNotIn(claim, reply)
        for kept in ("Families who eat pickle", "Test a milder flavour", "a few jars per batch", "List the tools",
                     "Keep surfaces clean", "₹10,000", "5-10 people (only a suggestion)", "sell directly to buyers"):
            self.assertIn(kept, reply)

    def test_compliance_wording_is_careful_and_appears_once(self):
        reply = finish()
        self.assertEqual(reply.count("depends on the nature and scale of your food business"), 1)
        self.assertIn("official FSSAI website (fssai.gov.in)", reply)
        self.assertIn("do not assume that an inspection is or is not", reply)
        self.assertNotIn("FSSAI", finish(food=False))

    def test_plan_is_four_separate_weeks_and_sections_are_in_sequence(self):
        reply = finish()
        self.assertEqual(re.findall(r"^\*\*Week (\d):\*\* \S", reply, re.M), ["1", "2", "3", "4"])
        self.assertEqual(re.findall(r"^\*\*(\d+)\. ", reply, re.M), [str(n) for n in range(1, 11)])
        own = FAULTY.replace("**10. Week 1-2:**", "**Week 1:** Meet buyers\n**Week 2:** Cook.\n**Week 3:**")
        own = own.replace("**11. Week 3-4:**", "**Week 4:**")
        self.assertIn("**Week 1:** Meet buyers.", finish(own))
        # The rules are always checked before the pilot, whatever Gemma wrote.
        self.assertEqual(reply.split("**Week 2:**")[0].count("Check the official FSSAI website"), 1)

    def test_known_assumed_unknown_and_advice_are_separate(self):
        reply = finish()
        order = [reply.index(f"**{title}**") for title in (
            "What you told me", "What I am assuming", "My practical recommendations", "1. Potential customers",
            "Still to be checked", "To help me next")]
        self.assertEqual(order, sorted(order))
        self.assertIn("not confirmed customers or proof of demand", reply)
        for needed in ("supplier quotes", "packaging costs", "transport costs", "one batch"):
            self.assertIn(needed, reply)
        self.assertLessEqual(reply.split("**To help me next**")[1].count("?"), 2)

    def test_what_the_founder_really_said_is_kept(self):
        said = QUESTION + " I make 20-30 jars per batch. I already have a kitchen."
        reply = finish(FAULTY.replace("I am assuming you have a fully equipped", "You have a"), said)
        self.assertIn("20-30 jars", reply)
        self.assertIn("You have a kitchen", reply)

    def test_answer_without_the_headings_still_gets_checked(self):
        reply = finish("Start with 20-30 jars per batch. Ask buyers what they like.")
        self.assertNotIn("20-30", reply)
        self.assertIn("Ask buyers what they like.", reply)
        self.assertIn("fssai.gov.in", reply)

    def test_hindi_answer_uses_hindi_headings_and_wording(self):
        reply = finish("अचार का विचार।\n" + "\n".join(
            f"**{title}:**\nठीक है।" for title in ("संभावित ग्राहक", "माँग की जाँच", "पैकेजिंग", "लागत", "जोखिम")), language="hi")
        self.assertEqual(re.findall(r"^\*\*सप्ताह (\d):\*\*", reply, re.M), ["1", "2", "3", "4"])
        self.assertNotRegex(reply, r"Week|Potential")

    def test_outline_has_no_figures_for_gemma_to_copy(self):
        for food in (True, False):
            self.assertNotRegex(assessment_outline("en", food), r"₹|\d+ ?(?:jars|customers|kg)")

    def test_weeks_below_a_numbered_section_are_not_numbered_as_sections(self):
        self.assertEqual(
            show_step_numbers("**1. First 30 Days:**\n1. **Week 1:** a\n2. **Week 2:** b\n**2. Next:** c"),
            "**1. First 30 Days:**\n**Week 1:** a\n**Week 2:** b\n**2. Next:** c",
        )


if __name__ == "__main__":
    unittest.main()
