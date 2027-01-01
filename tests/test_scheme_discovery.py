"""Scheme discovery on the real indexed pages.

Only the query embeddings need Ollama. Retrieval scores are replaced here so the page
reading, matching and answer checks run anywhere; LiveSchemeRetrievalTests uses the real
ChromaDB collection and BGE-M3 and is skipped when Ollama is not running.
"""

import re
import unittest
from datetime import date
from unittest.mock import patch

import requests

from backend.services import scheme_ingestion, scheme_matcher
from backend.services.context_orchestrator import compact_scheme_prompt_context
from backend.services.scheme_answer import (
    check_scheme_explanation,
    scheme_answer_outline,
    scheme_facts_block,
)
from backend.services.scheme_matcher import match_schemes, validate_scheme_response
from backend.services.scheme_profiles import documented_end, scheme_profiles


def ollama_running():
    try:
        return scheme_ingestion._ollama_model_available()
    except requests.RequestException:
        return False


def indexed_pages():
    pages = {}
    for chunk in scheme_ingestion.list_scheme_chunks():
        key = (chunk["source_document"], chunk["page_number"])
        pages[key] = pages.get(key, "") + " " + chunk["content"]
    return {key: re.sub(r"[\s•]+", "", text) for key, text in pages.items()}


def every_page(score):
    """Retrieval that finds every scheme page equally, so only the matching rules decide."""
    return [
        {"relevance_score": score, "passage": "", "metadata": {
            "source_document": document, "page_number": page}}
        for profile in scheme_profiles().values() for document, page in profile["pages"]
    ]


def names(matches):
    return [match["scheme"]["scheme_name"] for match in matches]


def has(matches, text):
    return any(text in name for name in names(matches))


class SchemeMatchingRulesTests(unittest.TestCase):
    def search(self, sector, state="Rajasthan", who="", score=0.6, **options):
        with patch.object(scheme_matcher, "search_scheme_evidence", return_value=every_page(score)):
            return match_schemes(
                " ".join(part for part in (sector, state, who) if part),
                {"location": state, "industry": sector, "business_type": sector, "founder_category": who},
                6, **options,
            )

    def test_women_food_founder_gets_pmfme_first(self):
        matches = self.search("Food", who="Women Founder", include_ended=True)
        self.assertIn("(PMFME)", names(matches)[0])
        self.assertTrue(has(matches, "PMEGP"))
        self.assertTrue(has(matches, "Stand-Up India"))

    def test_everyday_food_words_mean_food_processing(self):
        for words in ("Pickle making", "Homemade food products", "Food manufacturing",
                      "Micro food enterprise", "अचार"):
            with self.subTest(words=words):
                self.assertIn("(PMFME)", names(self.search(words))[0])

    def test_unrelated_sectors_do_not_get_food_or_general_schemes(self):
        for sector in ("Deep sea oil drilling", "Aerospace components", "qwerty asdfgh"):
            with self.subTest(sector=sector):
                self.assertFalse(has(self.search(sector, who="Women Founder"), "PMFME"))
                self.assertFalse(has(self.search(sector, who="Women Founder"), "Mudra"))

    def test_food_founder_does_not_get_technology_or_other_sector_schemes(self):
        for name in names(self.search("Food", who="Women Founder", include_ended=True)):
            self.assertNotRegex(name, r"Quantum|Biotech|Space|Defence|Livestock|Artisans|Startup India")

    def test_weak_retrieval_returns_nothing(self):
        self.assertEqual(self.search("Food", who="Women Founder", score=0.4), [])

    def test_no_scheme_is_listed_twice(self):
        for sector in ("Food", "Handicraft", "Tailoring"):
            found = names(self.search(sector, who="woman, SHG member", include_ended=True))
            self.assertEqual(len(found), len(set(found)))

    def test_missing_founder_information_is_reported(self):
        self.assertEqual(
            self.search("Food", state="")[0]["missing_founder_information"],
            ["business stage", "state or city"],
        )
        self.assertEqual(self.search("Food", who="new business")[0]["missing_founder_information"], [])

    def test_ended_scheme_is_flagged_last_and_kept_out_of_chat(self):
        matches = self.search("Food", who="Women Founder", include_ended=True)
        self.assertEqual(matches[-1]["documented_end"], "March 2025")
        self.assertFalse(has(self.search("Food", who="Women Founder"), "Stand-Up India"))

    def test_eligibility_is_never_confirmed(self):
        for match in self.search("Food", who="Women Founder", include_ended=True):
            self.assertEqual(
                match["eligibility_classification"], "potentially_relevant_eligibility_unverified"
            )
            self.assertTrue(match["needs_confirmation"])
            self.assertIsNone(match["scheme"]["application_url"])


class SchemeFactTests(unittest.TestCase):
    def test_every_fact_is_a_quotation_from_its_cited_page(self):
        pages = indexed_pages()
        checked = 0
        for profile in scheme_profiles().values():
            for field in ("supports", "eligibility", "benefits", "conditions",
                          "application_process", "period_note"):
                for item in profile[field]:
                    page = pages[(item["source_document"], item["page_number"])]
                    for part in re.split(r"\.$", item["text"])[:1]:
                        self.assertIn(re.sub(r"[\s•]+", "", part), page, profile["name"])
                        checked += 1
        self.assertGreater(checked, 300)

    def test_pmfme_keeps_its_ministry_conditions_and_period(self):
        profile = scheme_profiles()["PMFME"]
        self.assertEqual(profile["ministry"], "Ministry of Food Processing Industries (MoFPI)")
        self.assertIn("new units", profile["conditions"][0]["text"].casefold())
        self.assertEqual(profile["conditions"][0]["page_number"], 6)
        self.assertIn("2020-21 to 2024-25", profile["period_note"][0]["text"])

    def test_past_end_date_is_read_from_the_document(self):
        self.assertEqual(documented_end("was valid/ operational till March 2025."), "March 2025")
        self.assertIsNone(documented_end("valid till March 2025", date(2025, 3, 2)))
        self.assertIsNone(documented_end("Loans are available."))


class SchemeAnswerTests(unittest.TestCase):
    def setUp(self):
        with patch.object(scheme_matcher, "search_scheme_evidence", return_value=every_page(0.6)):
            self.matches = match_schemes(
                "Which government schemes can help my pickle business?", {"location": "Jaipur"}, 3
            )
            self.named = match_schemes("Am I eligible for PMFME?", {}, 3)

    def test_named_scheme_is_answered_alone(self):
        self.assertEqual(len(self.named), 1)
        self.assertTrue(self.named[0]["asked_by_name"])
        self.assertIn("cannot be confirmed here", scheme_answer_outline("q", self.named, "en"))

    def test_promises_and_invented_figures_are_removed(self):
        reply = check_scheme_explanation(
            "**PMFME**: It supports food units. You are eligible for this scheme. You will receive a 50% grant.\n"
            "Check whether you are eligible with the district office. [PMFME.pdf, Page 7]\n"
            "1. Ask your bank.",
            self.named, "",
        )
        self.assertEqual(
            reply,
            "**PMFME**: It supports food units.\n"
            "Check whether you are eligible with the district office.\n1. Ask your bank.",
        )

    def test_garbled_hindi_scheme_heading_is_restored(self):
        reply = check_scheme_explanation(
            "**प्रadhan Mantri Micro Food (PMFME) Scheme**: यह योजना मदद करती है। आपकी negócio के लिए अच्छी है।",
            self.named, "",
        )
        self.assertEqual(reply, f"**{names(self.named)[0]}**: यह योजना मदद करती है।")

    def test_figures_in_the_document_stay_when_one_scheme_is_asked_about(self):
        kept = "The subsidy is 35% of the project cost, up to ₹10 lakh."
        self.assertEqual(check_scheme_explanation(kept, self.named, ""), kept)
        self.assertEqual(check_scheme_explanation("The subsidy is 45%.", self.named, ""), "")
        # With several schemes, Gemma can give one scheme's figure to another.
        self.assertEqual(check_scheme_explanation(kept, self.matches, ""), "")

    def test_facts_block_cites_pdf_and_page_and_states_gaps(self):
        block = scheme_facts_block(self.matches, "en")
        self.assertIn("(PMFME.pdf, PDF page 7)", block)
        self.assertIn("not a decision on your eligibility", block)
        self.assertIn("only for the district's One District One Product", block)
        self.assertNotRegex(block, r"(?i)currently (?:open|accepting)")
        self.assertIn("सरकारी दस्तावेज़", scheme_facts_block(self.matches, "hi"))

    def test_prompt_sends_each_fact_once(self):
        compact = compact_scheme_prompt_context({
            "scheme_evidence": self.matches, "supported_scheme_recommendations": self.matches,
        })
        text = str(compact["scheme_evidence"])
        self.assertEqual(text.count("credit-linked capital subsidy @35%"), 1)
        self.assertLess(len(text), 9000)

    def test_advice_to_confirm_is_not_treated_as_a_false_label(self):
        cleaned, valid = validate_scheme_response(
            "Your eligibility must be confirmed with the district office.", self.named
        )
        self.assertTrue(valid)
        self.assertIn("must be confirmed", cleaned)

    def test_advice_to_check_status_stays_but_a_status_claim_is_rejected(self):
        for reply, expected in (
            ("Check whether the scheme is currently accepting applications.", True),
            ("Ask if applications are currently open.", True),
            ("PMFME is currently accepting applications.", False),
            ("Check whether you fit. Applications are currently open.", False),
        ):
            with self.subTest(reply=reply):
                self.assertEqual(validate_scheme_response(reply, self.named)[1], expected)


@unittest.skipUnless(ollama_running(), "needs Ollama with bge-m3")
class LiveSchemeRetrievalTests(unittest.TestCase):
    def find(self, sector, who, state="Rajasthan"):
        return match_schemes(
            f"{sector} {state} {who}".strip(),
            {"location": state, "industry": sector, "business_type": sector, "founder_category": who},
            6, True,
        )

    def test_reported_search_and_new_micro_enterprise(self):
        for sector, who in (("Food", "Women Founder"), ("Food Processing", "New Micro Enterprise")):
            with self.subTest(sector=sector, who=who):
                matches = self.find(sector, who)
                self.assertIn("(PMFME)", names(matches)[0])
                self.assertTrue(has(matches, "PMEGP"))
                self.assertEqual(len(names(matches)), len(set(names(matches))))

    def test_unrelated_and_unsupported_searches_return_nothing(self):
        for sector in ("Deep sea oil drilling", "Underwater basket photography"):
            with self.subTest(sector=sector):
                self.assertEqual(self.find(sector, "Women Founder"), [])


if __name__ == "__main__":
    unittest.main()
