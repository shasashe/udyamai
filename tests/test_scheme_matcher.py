import unittest
from unittest.mock import patch

from backend.services.scheme_matcher import (
    enforce_scheme_citations,
    evaluate_scheme_match,
    get_approved_scheme_recommendations,
    get_safe_application_url,
    match_schemes,
    validate_scheme_response,
)
from backend.services.context_orchestrator import detect_intents


def scheme_record(scheme_id, document, date, status):
    return {
        "scheme_id": scheme_id,
        "scheme_name": "Example Micro Enterprise Scheme",
        "ministry": None,
        "implementing_agency": None,
        "target_beneficiaries": None,
        "applicable_industries": None,
        "target_business_stage": None,
        "eligibility_conditions": None,
        "exclusions": None,
        "assistance_type": None,
        "benefit_details": None,
        "required_documents": None,
        "application_process": None,
        "application_url": None,
        "official_source_url": None,
        "document_publication_date": date,
        "validity_start": None,
        "validity_end": None,
        "application_status": status,
        "last_verified_date": None,
        "source_document": document,
        "source_page_numbers": [2],
    }


def evidence(scheme_id, document, page, score, passage):
    return {
        "chunk_id": f"{document}-{page}",
        "passage": passage,
        "metadata": {
            "scheme_id": scheme_id,
            "scheme_name": "Example Micro Enterprise Scheme",
            "source_document": document,
            "page_number": page,
        },
        "relevance_score": score,
    }


class SchemeMatcherTests(unittest.TestCase):
    @patch("backend.services.scheme_matcher.list_scheme_metadata")
    @patch("backend.services.scheme_matcher.search_scheme_evidence")
    def test_merges_sources_and_never_claims_eligibility(self, search, metadata):
        search.return_value = [
            evidence(
                "new", "June-2026.pdf", 7, 0.81,
                "Eligibility criteria: Existing micro enterprises. Subsidy details follow.",
            ),
            evidence(
                "old", "historical.pdf", 3, 0.72,
                "Grant support under the scheme. Who can apply: small businesses.",
            ),
        ]
        metadata.return_value = [
            scheme_record("new", "June-2026.pdf", "June 2026", "status_under_review"),
            scheme_record("old", "historical.pdf", None, "historical_reference"),
        ]

        result = match_schemes(
            "Can my food business apply?",
            {"industry": "food_processing"},
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["eligibility_classification"], "insufficient_information")
        self.assertEqual(result[0]["scheme"]["document_publication_date"], "June 2026")
        self.assertEqual(len(result[0]["source_records"]), 2)
        self.assertIn("subsidy", result[0]["assistance_types_evidence"])
        self.assertIn("June-2026.pdf", result[0]["evidence"][0]["source_document"])

    @patch("backend.services.scheme_matcher.list_scheme_metadata", return_value=[])
    @patch("backend.services.scheme_matcher.search_scheme_evidence", return_value=[])
    def test_no_evidence_returns_no_scheme_match(self, _search, _metadata):
        self.assertEqual(match_schemes("unknown scheme", {}), [])

    @patch("backend.services.scheme_matcher.list_scheme_metadata")
    @patch("backend.services.scheme_matcher.search_scheme_evidence")
    def test_low_relevance_results_are_not_recommended(self, search, metadata):
        search.return_value = [
            evidence("low", "irrelevant.pdf", 1, 0.40, "Unrelated content.")
        ]
        metadata.return_value = [
            scheme_record("low", "irrelevant.pdf", None, "status_under_review")
        ]
        self.assertEqual(match_schemes("unrelated query", {}), [])

    def test_model_citation_is_corrected_to_retrieved_document_page(self):
        matches = [{
            "evidence": [
                {"source_document": "PMFME.pdf", "page_number": 7},
                {"source_document": "STARTUP_SCHEMES.pdf", "page_number": 92},
            ]
        }]
        result = enforce_scheme_citations(
            "Eligibility is listed in STARTUP_SCHEMES.pdf, Page 7.",
            matches,
        )
        self.assertIn("PMFME.pdf, PDF page 7", result)
        self.assertIn("STARTUP_SCHEMES.pdf, PDF page 92", result)
        self.assertNotIn("STARTUP_SCHEMES.pdf, Page 7", result)

    def test_potential_eligibility_is_distinguished_from_confirmed_eligibility(self):
        record = scheme_record("potential", "scheme.pdf", None, "status_unknown")
        record["eligibility_conditions"] = "Micro enterprises may apply"
        record["applicable_industries"] = ["food processing"]
        result = evaluate_scheme_match(
            record,
            [{"passage": "Eligibility: micro enterprises may apply."}],
            {"industry": "food_processing", "business_stage": "starting", "location": "Bihar"},
            0.75,
        )
        self.assertEqual(result["eligibility_classification"], "potentially_relevant_eligibility_unverified")
        self.assertTrue(result["recommendation_suitable"])

    def test_documented_exclusion_prevents_recommendation(self):
        record = scheme_record("excluded", "scheme.pdf", None, "status_unknown")
        record["eligibility_conditions"] = "Only existing micro enterprises"
        record["exclusions"] = "Existing business only"
        result = evaluate_scheme_match(
            record,
            [{"passage": "Eligibility: existing micro enterprises only."}],
            {"industry": "food_processing", "business_stage": "idea", "location": "Bihar"},
            0.75,
        )
        self.assertEqual(result["eligibility_classification"], "not_eligible_based_on_documented_conditions")
        self.assertFalse(result["recommendation_suitable"])

    def test_missing_founder_stage_or_location_requests_clarification(self):
        record = scheme_record("missing", "scheme.pdf", None, "status_unknown")
        record["applicable_industries"] = ["tailoring"]
        record["eligibility_conditions"] = "Small tailoring businesses"
        result = evaluate_scheme_match(
            record,
            [{"passage": "Eligibility: small tailoring businesses. Benefits: training support."}],
            {"industry": "tailoring", "business_stage": ""},
            0.70,
        )
        self.assertIn("business stage", result["missing_founder_information"])
        self.assertIn("state or city", result["missing_founder_information"])

    def test_historical_status_is_not_current_availability(self):
        record = scheme_record("historical", "historical.pdf", "2019", "historical_reference")
        record["applicable_industries"] = ["food processing"]
        result = evaluate_scheme_match(
            record,
            [{"passage": "The scheme accepted applications in 2019."}],
            {"industry": "food_processing", "business_stage": "existing", "location": "Bihar"},
            0.75,
        )
        self.assertIn(result["eligibility_classification"], (
            "potentially_relevant_eligibility_unverified", "insufficient_information"
        ))

    def test_follow_up_question_uses_existing_scheme_context(self):
        intents = detect_intents("Am I eligible?", "We discussed PMFME scheme eligibility.")
        self.assertIn("government_schemes", intents)

    def test_unrelated_follow_up_does_not_trigger_scheme_retrieval(self):
        intents = detect_intents("How should I price my product?", "We discussed the weather.")
        self.assertNotIn("government_schemes", intents)

    def test_udyam_registration_is_not_approved_as_financial_assistance(self):
        match = {
            "scheme": {"scheme_name": "Udyam Registration"},
            "recommendation_suitable": True,
            "eligibility_classification": "potentially_relevant_eligibility_unverified",
        }
        self.assertEqual(get_approved_scheme_recommendations([match]), [])

    def test_validator_rejects_unsupported_claims_and_unapproved_schemes(self):
        match = {
            "scheme": {"scheme_name": "Example Support Scheme"},
            "recommendation_suitable": False,
            "eligibility_classification": "insufficient_information",
        }
        cleaned, valid = validate_scheme_response(
            "PMKVY provides grants and ₹500 training costs. Startup India gives tax benefits.",
            [match],
        )
        self.assertFalse(valid)
        self.assertIn("could not confirm a matching government scheme", cleaned)

    def test_validator_rejects_malformed_and_placeholder_urls(self):
        record = {"application_url": "https://example.gov.in/apply"}
        self.assertIsNone(get_safe_application_url(record))
        self.assertIsNone(get_safe_application_url({"application_url": "not-a-url"}))
        self.assertIsNone(get_safe_application_url({"application_url": "https://gov.in/{placeholder}"}))

    def test_validator_rejects_fabricated_founder_provenance_labels(self):
        match = {
            "scheme": {"scheme_name": "Example Support Scheme"},
            "recommendation_suitable": True,
            "eligibility_classification": "potentially_relevant_eligibility_unverified",
        }
        cleaned, valid = validate_scheme_response(
            "[Founder-provided] The founder has a bank account. [Confirmed] It is mandatory.",
            [match],
        )
        self.assertFalse(valid)
        self.assertIn("could not confirm a matching government scheme", cleaned)

    def test_hindi_and_english_scheme_queries_match_intent(self):
        self.assertIn("government_schemes", detect_intents("Which government scheme is available?"))
        self.assertIn("government_schemes", detect_intents("बिहार में सरकारी योजना बताइए"))

    def test_scheme_intent_covers_plurals_yojana_and_funding_support(self):
        for question in (
            "Which government schemes can help my pickle business?",
            "Any subsidies or grants for women?",
            "Is there any yojana for me?",
            "Can I get a government loan?",
            "Are there loans for women entrepreneurs?",
            "Is funding available for a small business?",
            "मुझे सरकारी लोन चाहिए",
        ):
            with self.subTest(question=question):
                self.assertIn("government_schemes", detect_intents(question))

    def test_unrelated_loan_and_planning_questions_are_not_scheme_requests(self):
        for question in (
            "How do I calculate interest on a loan for my business?",
            "How do I record a loan repayment in cash flow?",
            "Should I take a personal loan for my shop?",
            "My brother gave me a loan. How do I price my product?",
            "Suggest a colour scheme for my shop",
            "मेरी व्यवसाय योजना बनाइए",
        ):
            with self.subTest(question=question):
                self.assertNotIn("government_schemes", detect_intents(question))

    def test_idea_stage_is_only_excluded_by_explicit_existing_only_wording(self):
        record = scheme_record("idea", "scheme.pdf", None, "status_unknown")
        record["applicable_industries"] = ["food processing"]
        founder = {"industry": "food_processing", "business_stage": "idea", "location": "Bihar"}
        for passage, expected in (
            ("Eligibility: new or existing micro enterprises.", "potentially_relevant_eligibility_unverified"),
            ("Eligibility: not only existing units but new ones.", "potentially_relevant_eligibility_unverified"),
            ("Eligibility: only existing units may apply.", "not_eligible_based_on_documented_conditions"),
            ("Eligibility: micro units. New units are not eligible.", "not_eligible_based_on_documented_conditions"),
        ):
            with self.subTest(passage=passage):
                result = evaluate_scheme_match(record, [{"passage": passage}], founder, 0.75)
                self.assertEqual(result["eligibility_classification"], expected)

    def test_scheme_fallback_is_encouraging_without_claiming_eligibility(self):
        cleaned, valid = validate_scheme_response("Apply for the PMEGP grant.", [])
        self.assertFalse(valid)
        self.assertIn("does not mean there is no support", cleaned)
        self.assertIn("have not verified eligibility", cleaned)
        self.assertNotIn("PMEGP", cleaned)

    def approved_match(self):
        return {
            "scheme": {
                "scheme_name": "PMFME",
                "official_source_url": "https://pmfme.mofpi.gov.in/",
            },
            "recommendation_suitable": True,
            "eligibility_classification": "potentially_relevant_eligibility_unverified",
        }

    def test_unverified_urls_are_removed_without_losing_the_supported_answer(self):
        cleaned, valid = validate_scheme_response(
            "PMFME may support food processing units (PMFME.pdf, Page 7).\n"
            "- Apply on the [PMFME portal](https://mfpe.gov.in/) after checking eligibility.\n"
            "- See https://fake.gov.in/apply?id=1. Or [https://x.in/a](https://x.in/a), "
            "www.pmfme-apply.com or pmfme-help.gov.in/form.\n"
            "- Verified: https://pmfme.mofpi.gov.in/ and "
            "[official site](https://pmfme.mofpi.gov.in/).",
            [self.approved_match()],
        )
        self.assertTrue(valid)
        for invented in ("mfpe.gov.in", "fake.gov.in", "x.in/a", "pmfme-apply", "pmfme-help"):
            self.assertNotIn(invented, cleaned)
        self.assertIn("PMFME may support food processing units (PMFME.pdf, Page 7).", cleaned)
        self.assertIn("Apply on the PMFME portal after checking eligibility.", cleaned)
        self.assertIn("Verified: https://pmfme.mofpi.gov.in/ and", cleaned)
        self.assertIn("[official site](https://pmfme.mofpi.gov.in/).", cleaned)

    def test_removing_urls_does_not_weaken_other_scheme_safeguards(self):
        for reply in (
            "PMFME applications are currently open at https://fake.gov.in/.",
            "PMFME helps. [Confirmed] See https://fake.gov.in/.",
        ):
            with self.subTest(reply=reply):
                cleaned, valid = validate_scheme_response(reply, [self.approved_match()])
                self.assertFalse(valid)
                self.assertIn("could not confirm a matching government scheme", cleaned)

    def test_ambiguous_wrong_page_citation_is_marked_unverified(self):
        matches = [{
            "evidence": [
                {"source_document": "PMFME.pdf", "page_number": 7},
                {"source_document": "MSMES.pdf", "page_number": 7},
            ]
        }]
        result = enforce_scheme_citations(
            "See STARTUP_SCHEMES.pdf, Page 7.",
            matches,
        )
        self.assertIn("[citation not present in retrieved evidence]", result)


if __name__ == "__main__":
    unittest.main()
