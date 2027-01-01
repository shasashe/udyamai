import re
import unittest

from backend.services.financial_intelligence import validate_financial_response
from backend.services.response_provenance import (
    add_food_safety_note,
    add_missing_cost_note,
    answer_format_rules,
    is_start_question,
    answer_language,
    check_reply_provenance,
    complete_recall_answer,
    founder_facts,
    is_recall_question,
    keep_requested_count,
    show_step_numbers,
    requested_count,
    start_advice_outline,
    tidy_hindi_answer,
)

PROFILE = {
    "budget": "20000",
    "location": "Patna",
    "business_idea": "Homemade mango pickle in small jars",
}
RECALL = "What was the budget and city I told you about?"


def answer(reply, question, profile=PROFILE, messages=None, evidence="", prices=False, results=None):
    """Run a model reply through the same checks as the chat endpoint."""
    messages = [*(messages or []), question]
    told = founder_facts(profile, messages)
    founder_text = "\n".join([*messages, *profile.values()])
    reply = check_reply_provenance(reply, founder_text, evidence, prices)
    reply = validate_financial_response(
        reply, results, question=question, founder_budget=told["budget"]
    )
    if is_recall_question(question):
        reply = complete_recall_answer(reply, question, told)
    return reply


class ObservedFailureTests(unittest.TestCase):
    """The two answers seen in the live conversation on 1 January 2027."""

    def test_invented_market_supplier_and_verified_price_claim_are_removed(self):
        reply = answer(
            "**2. Sourcing (Estimated Cost: ₹8,000 - ₹12,000)**\n"
            "*   **Mangoes:** We’ll source fresh mangoes directly from local vendors in Patna – "
            "primarily from the Sadat Patel Market. [Verified] AGMARKNET records show wholesale "
            "prices fluctuate seasonally. We’ll aim to negotiate a bulk rate with vendors.\n"
            "*   **Spices:** Sourcing spices in bulk from Sadat Patel Market will be cheaper than "
            "retail stores.\n"
            "*   **Jars:** Initially, we’ll purchase 250ml glass jars in bulk from a local supplier "
            "– Patel Glassware. [Estimate] Cost per jar: ₹10-₹15.",
            "Give me a detailed business plan for my pickle business covering sourcing.",
        )
        for invented in ("Sadat", "Patel", "Glassware", "[Verified]", "AGMARKNET"):
            self.assertNotIn(invented, reply)
        self.assertIn("local vendors in Patna", reply)
        self.assertIn("primarily from a local market", reply)
        self.assertIn("negotiate a bulk rate", reply)
        self.assertIn("names I could not confirm", reply)
        self.assertNotIn("₹", reply)

    def test_recalled_budget_and_city_are_kept(self):
        reply = answer(
            "Okay, let’s confirm. You stated your initial budget was ₹20,000 and you are "
            "based in Patna. [Founder-provided]",
            RECALL,
        )
        self.assertIn("₹20,000", reply)
        self.assertIn("Patna", reply)
        self.assertIn("[Founder-provided]", reply)
        self.assertNotIn("calculat", reply)


class RequestedAnswerTests(unittest.TestCase):
    """Language, length and figures asked for in the browser tests on 1 January 2027."""

    SPOKEN = (
        "main Jaipur mein 10000 ke budget se ghar per Aam aur Nimbu Ka Achar banane ka Chhota vyavsay Shuru karna "
        "chahti hun mujhe shuruaat ke liye teen sabse Jaruri Kadam bataiye jawab Hindi mein dijiye aur kharch ya "
        "kamai se Aise Aakhri mat bataiye jo maine Nahin Diye Hain"
    )
    TYPED = (
        "मैं जयपुर में ₹10,000 के बजट से घर पर आम और नींबू का अचार बनाने का छोटा व्यवसाय शुरू करना चाहती हूँ। "
        "मुझे शुरुआत के लिए तीन सबसे ज़रूरी कदम बताइए। जवाब हिंदी में दीजिए और खर्च या कमाई के ऐसे आंकड़े मत "
        "बताइए जो मैंने नहीं दिए हैं।"
    )

    def test_answer_language_follows_the_request_not_the_script(self):
        for question, expected in (
            (self.SPOKEN, "hi"), (self.TYPED, "hi"),
            ("How do I price pickles? Please answer in Hindi.", "hi"),
            ("मुझे तीन कदम बताइए। जवाब अंग्रेज़ी में दीजिए।", "en"),
            ("mujhe achar ka business shuru karna hai kaise karu", "hi"),
            ("I want to sell achar in Jaipur. What should I do first?", None),
            ("Should I print my labels in Hindi or English?", None),
        ):
            self.assertEqual(answer_language(question), expected, question)

    def test_three_steps_are_recognised_in_each_form(self):
        for question in (self.SPOKEN, self.TYPED, "Give me three practical steps.", "Tell me 3 steps"):
            self.assertEqual(requested_count(question), 3, question)
            self.assertIn("exactly 3 numbered points", answer_format_rules(question, "hi"))
        self.assertIsNone(requested_count("I have ₹3 steps away from 300 shops"))
        self.assertIsNone(requested_count("How do I start?"))

    def test_spoken_budget_is_understood(self):
        self.assertEqual(founder_facts({}, [self.SPOKEN])["budget"], 10000)
        self.assertEqual(founder_facts({}, [self.TYPED])["budget"], 10000)

    def test_invented_figures_from_the_spoken_question_are_removed(self):
        reply = tidy_hindi_answer(answer(
            "**2. सामग्री की व्यवस्था (Equipment & Raw Material Arrangement):**\n"
            "*   **सामग्री:** कम मात्रा में खरीदकर परीक्षण करें।\n"
            "*   [Estimated] - सामग्री की लागत लगभग ₹3,000-₹4,000 हो सकती है।\n\n"
            "₹10,000 के बजट में से पहले छोटा परीक्षण करें।\n"
            "**कुल अनुमानित शुरुआती लागत:** ₹8,500 - ₹13,000 (यह सिर्फ एक अनुमान है)।\n"
            "आपकी कुल लागत ₹10,000 होगी।",
            self.SPOKEN, profile={"budget": "10000"},
        ))
        for invented in ("3,000", "4,000", "8,500", "13,000", "Estimated", "Equipment", "कुल लागत"):
            self.assertNotIn(invented, reply)
        self.assertIn("**2. सामग्री की व्यवस्था:**\n*   **सामग्री:** कम मात्रा", reply)
        self.assertIn("₹10,000 के बजट में से", reply)

    def test_cost_tables_and_empty_headings_go_with_their_invented_figures(self):
        reply = answer(
            "**1. Customers:**\n* Ask five neighbours.\n\n**7. Costs (Estimated):**\n"
            "| Category | Estimated Cost (₹) |\n| --- | --- |\n| Jars | 2,500 – 3,500 |\n"
            "| **Total** | **5,000 - 7,500** |\n\n**8. Risks:**\n* Fruit may spoil.",
            "Help me evaluate this pickle idea.",
        )
        self.assertEqual(
            reply, "**1. Customers:**\n* Ask five neighbours.\n\n**8. Risks:**\n* Fruit may spoil."
        )

    def test_only_the_requested_number_of_points_is_kept(self):
        points = (
            "शुरुआत के लिए:\n\n1. **पहला:** पूछें।\n    *   पड़ोसियों से।\n\n2. **दूसरा:** बनाएँ।\n\n"
            "3. **तीसरा:**\n\n    *   पैक करें।\n    *   लेबल लगाएँ।"
        )
        extra = "\n\n**अतिरिक्त बातें:**\n\n*   **पंजीकरण:** कुछ शुल्क देना होगा।\n\nबेझिझक पूछें!"
        self.assertEqual(keep_requested_count(points + extra, 3), points)
        self.assertEqual(keep_requested_count(points + "\n4. **चौथा:** और।", 3), points)
        self.assertEqual(keep_requested_count(points + extra, None), points + extra)
        self.assertEqual(keep_requested_count("No list here.\n\nMore.", 3), "No list here.\n\nMore.")

    def test_figures_the_founder_typed_in_roman_hindi_are_kept(self):
        reply = answer(
            "आपकी लागत ₹60 है और बिक्री मूल्य ₹100 है। बाज़ार में दाम ₹250 है।",
            "mere achar ki lagat 60 rupaye hai aur main 100 rupaye mein bechti hun, hindi mein bataiye",
        )
        self.assertIn("₹60", reply)
        self.assertIn("₹100", reply)
        self.assertNotIn("250", reply)

    def test_amounts_without_a_rupee_sign_are_removed_too(self):
        reply = answer(
            "पहले छोटा परीक्षण करें। सामग्री की लागत लगभग 3000-4000 हो सकती है। जार में पाँच हज़ार रुपये लगेंगे। "
            "लागत जानने के लिए 250 ग्राम का नमूना बनाएँ।",
            self.SPOKEN, profile={"budget": "10000"},
        )
        self.assertNotRegex(reply, "3000|हज़ार")
        self.assertIn("250 ग्राम", reply)
        self.assertIn("पहले छोटा परीक्षण", reply)

    def test_step_headings_keep_their_numbers_in_the_chat(self):
        self.assertEqual(
            show_step_numbers("1. **पहला:** बात।\n   * उप-बात\n## 2. **दूसरा:**\n3. सादा"),
            "**1. पहला:** बात।\n   * उप-बात\n**2. दूसरा:**\n**3.** सादा",
        )

    def test_a_step_keeps_its_heading_when_its_first_sentence_is_removed(self):
        # The answer seen in the browser on 1 January 2027 showed steps 1 and 3 only.
        reply = show_step_numbers(answer(
            "1.  **Ask people:** Talk to neighbours.\n\n2.  **Sourcing & Packaging:** Spend ₹3,000 on supplies. Get "
            "quotes for jars.\n\n3.  **Pilot:** Sell a small batch.",
            "My starting budget is ₹10,000. Suggest three practical first steps.",
        ))
        self.assertIn("**2. Sourcing & Packaging:** Get quotes for jars.", reply)
        self.assertNotIn("3,000", reply)
        self.assertEqual(re.findall(r"^\*\*(\d)", reply, re.M), ["1", "2", "3"])

    def test_steps_are_always_numbered_in_sequence(self):
        for given in ("1. **A:** x\n\n3. **B:** y\n\n4. z", "1. **A:** x\n\n2. **B:** y\n\n2. z"):
            self.assertEqual(show_step_numbers(given), "**1. A:** x\n\n**2. B:** y\n\n**3.** z")
        self.assertEqual(show_step_numbers("1. a\n\n**Next**\n1. b"), "**1.** a\n\n**Next**\n**1.** b")
        self.assertEqual(show_step_numbers("Grow 2.5 kg. In 2027. ok"), "Grow 2.5 kg. In 2027. ok")

    def test_start_rules_apply_to_new_businesses_and_mention_food_only_for_food(self):
        self.assertTrue(is_start_question("I want to start a homemade pickle business"))
        self.assertTrue(is_start_question("मुझे अचार का काम शुरू करना है"))
        self.assertFalse(is_start_question("How do I price my jars?"))
        for language, container, quotes in (("en", "food-grade", "quotations"), ("hi", "फ़ूड-ग्रेड", "कोटेशन")):
            food = start_advice_outline("x", language, food=True)
            other = start_advice_outline("x", language, food=False)
            self.assertIn(container, food)
            self.assertNotIn(container, other)
            for outline in (food, other):
                self.assertIn(quotes, outline)
                self.assertNotRegex(outline, r"₹|\d{2,}")
        self.assertNotIn("KNOWN AND UNKNOWN", answer_format_rules("x", None, food=True))

    def test_last_step_keeps_text_written_below_its_heading(self):
        steps = "**1. A:**\n\nOne.\n\n**2. B:**\n\nTwo.\n\n**3. C:**\n\nThree."
        self.assertEqual(keep_requested_count(steps + "\n\nGood luck!", 3), steps)
        self.assertEqual(keep_requested_count(steps + "\n\n**4. D:** Four.", 3), steps)

    def test_notes_do_not_repeat_what_the_steps_already_say(self):
        covered = "फ़ूड-ग्रेड डिब्बे लें। असली कोटेशन लें और थोड़ी मात्रा से बिक्री शुरू करें।"
        safety = add_food_safety_note(covered, True)
        self.assertEqual(safety.count("फ़ूड-ग्रेड"), 1)
        self.assertIn("FSSAI की सरकारी वेबसाइट", safety)
        self.assertIn("फ़ूड-ग्रेड", add_food_safety_note("स्वाद जाँचें।", True))
        self.assertIn("अभी पता नहीं है", add_missing_cost_note(covered, True, start_advice=True))
        self.assertIn("ये जानकारी चाहिए", add_missing_cost_note("कोटेशन लें।", True, start_advice=True))

    def test_packaging_heading_with_an_ampersand_is_not_a_supplier(self):
        text = "**Secure Packaging & Pilot Sales:** Get quotations first."
        self.assertEqual(check_reply_provenance(text, "", "", False), text)

    def test_budget_in_a_hindi_answer_keeps_its_rupee_sign(self):
        self.assertEqual(tidy_hindi_answer("10,000 के बजट में और ₹10,000 के बजट से"), "₹10,000 के बजट में और ₹10,000 के बजट से")

    def test_layout_of_a_clean_answer_is_not_changed(self):
        text = "1. **Ask people:** Talk to neighbours. Note what they say.\n2. **Make a small batch:** Keep it simple."
        self.assertEqual(answer(text, "How do I start?"), text)


class FounderFactTests(unittest.TestCase):
    def test_single_sentence_budget_answer_is_not_replaced(self):
        for question in (RECALL, "What is my budget?", "Can you remind me of my budget?"):
            reply = answer("Your budget is ₹20,000.", question)
            self.assertIn("₹20,000", reply)
            self.assertNotIn("No deterministic calculation", reply)

    def test_wrong_recalled_amount_is_removed_and_the_real_one_is_given(self):
        reply = answer("Your budget was ₹25,000 and you live in Delhi.", RECALL)
        self.assertNotIn("25,000", reply)
        self.assertNotIn("Delhi", reply)
        self.assertIn("budget ₹20,000", reply)
        self.assertIn("location Patna", reply)

    def test_a_later_message_replaces_the_saved_budget_and_city(self):
        reply = answer(
            "Your budget is ₹20,000 and you are in Patna.", RECALL,
            messages=["I have now moved to Bhagalpur and my budget is ₹50,000. Where do I start?"],
        )
        self.assertIn("₹50,000", reply)
        self.assertIn("Bhagalpur", reply)
        self.assertNotIn("₹20,000", reply)

    def test_missing_fact_is_reported_as_missing(self):
        reply = answer("Okay, let's confirm.", RECALL, profile={"location": "Patna"})
        self.assertIn("not told me this yet: budget", reply)
        self.assertNotIn("₹", reply)

    def test_hindi_recall(self):
        reply = answer("ठीक है।", "मैंने अपना बजट और शहर क्या बताया था?")
        self.assertIn("बजट ₹20,000", reply)
        self.assertIn("Patna", reply)

    def test_saved_budget_does_not_excuse_other_figures(self):
        question = "How should I begin?"
        for invented in (
            "Your profit will be ₹20,000 from this budget.",
            "Your monthly revenue will match your budget of ₹20,000.",
            "Jars will cost ₹20,000 of your budget.",
            "You can get a loan of ₹20,000 beyond your budget.",
            "Your budget of ₹20,000 needs another ₹7,000 for permits.",
            "A trial for ₹20,000 proves demand.",
        ):
            reply = answer(f"Talk to customers first. {invented}", question)
            self.assertIn("Talk to customers first.", reply)
            self.assertNotIn("₹", reply, invented)

    def test_planning_questions_are_not_treated_as_recall(self):
        for question in (
            "How much budget do I need to start?",
            "Is my budget enough for this business?",
            "Calculate my profit with the budget I told you",
            "How should I spend my budget?",
        ):
            self.assertFalse(is_recall_question(question), question)

    def test_calculation_requests_still_need_backend_results(self):
        reply = answer("Your profit is ₹5,000.", "Calculate my profit for this month")
        self.assertNotIn("5,000", reply)


class OutsideClaimTests(unittest.TestCase):
    QUESTION = "Where can I buy jars and mangoes?"

    def test_names_the_founder_or_evidence_supplied_are_kept(self):
        reply = answer(
            "Compare rates at Maroofganj Mandi before buying.", self.QUESTION,
            messages=["I usually shop at Maroofganj Mandi."],
        )
        self.assertIn("Maroofganj Mandi", reply)
        reply = answer(
            "Compare rates at Bhagalpur Mandi.", self.QUESTION, evidence="Market: Bhagalpur",
        )
        self.assertIn("Bhagalpur Mandi", reply)

    def test_ordinary_headings_and_known_platforms_are_unchanged(self):
        text = (
            "**Local Markets:** Visit the Patna Market area.\n**Target Market:** Families.\n"
            "Try platforms such as WhatsApp and Instagram.\nVisit a Farmers Market.\n"
            "Ask suppliers like Wholesale Spice Stores near you.\n"
            "Shops: Approach nearby owners. Later, expand to markets like Delhi."
        )
        self.assertEqual(answer(text, self.QUESTION).split(), text.split())

    def test_invented_supplier_and_competitor_lists_are_removed(self):
        reply = answer(
            "Ask suppliers such as Gupta Traders and Verma Packaging. "
            "Study brands like Surya Swad and Annapurna Rasoi.",
            self.QUESTION,
        )
        for name in ("Gupta", "Verma", "Surya", "Annapurna"):
            self.assertNotIn(name, reply)
        self.assertIn("Ask suppliers", reply)

    def test_invented_price_record_is_removed_but_a_retrieved_one_is_kept(self):
        record = (
            "**AGMARKNET Wholesale Price Record**\n\n- Commodity: Wheat\n"
            "- Market: Delhi Atta Terminal\n- Modal Price: ₹26.50 per quintal (₹2.65 per kg)\n"
            "- Source: AGMARKNET\n\nSpeak to three buyers."
        )
        reply = check_reply_provenance(record, "", "", False)
        self.assertEqual(reply, "Speak to three buyers.")
        reply = check_reply_provenance(record, "", record, True)
        self.assertIn("₹26.50", reply)
        self.assertIn("Delhi Atta Terminal", reply)

    def test_labels_need_support(self):
        reply = check_reply_provenance(
            "Demand for pickle is high in Patna. [Verified]\nYou have two employees. [Founder-provided]",
            "I sell pickle in Patna", "", False,
        )
        self.assertNotIn("[", reply)
        kept = check_reply_provenance(
            "PMFME supports micro food processing enterprises. [Verified source]",
            "", "PMFME supports micro food processing enterprises", False,
        )
        self.assertIn("[Verified source]", kept)

    def test_topic_headings_are_not_mistaken_for_sellers(self):
        for text in (
            "*   **Secure Packaging:** Ensure pickles are securely packed.",
            "| Bulk Spices | Buy after the first test |",
        ):
            self.assertEqual(check_reply_provenance(text, "", "", False), text)
        reply = check_reply_provenance("Order the jars from Patel Packaging this week.", "", "", False)
        self.assertNotIn("Patel", reply)

    def test_nothing_is_left_behind_from_an_invented_price_record(self):
        reply = check_reply_provenance(
            "Right now, the AGMARKNET data shows that Patna Municipal Market is where you can find glass jars. "
            "The price range is between ₹1.80 and ₹2.50 per jar, with an average of ₹2.20. "
            "This is a historical record from July 15th, 2024, so it’s not a current live price.\n"
            "How many jars do you need?",
            "Which supplier in Patna should I buy glass jars from?", "", False,
            "Which supplier in Patna should I buy glass jars from?",
        )
        self.assertNotIn("historical record", reply)
        self.assertNotIn("Municipal", reply)
        self.assertIn("I do not have a confirmed price record", reply)
        self.assertIn("How many jars do you need?", reply)
        # A loan answer needs no remark about a price record it never asked for.
        reply = check_reply_provenance(
            "PMFME may be relevant. This is a historical record, not a live price.",
            "", "", False, "Are there loans for women entrepreneurs in food processing?",
        )
        self.assertEqual(reply, "PMFME may be relevant.")

    def test_removed_market_name_leaves_a_natural_sentence(self):
        reply = check_reply_provenance(
            "Buy from vendors in Patna's markets (e.g., Maurya Market). "
            "Approach local markets like Maurya Market for small sales.",
            "Patna", "", False,
        )
        self.assertTrue(reply.startswith(
            "Buy from vendors in Patna's markets. Approach local markets for small sales."
        ), reply)

    def test_label_with_extra_words_needs_support(self):
        reply = check_reply_provenance(
            "Source fresh mangoes from wholesalers. "
            "[Verified source: AGMARKNET – Mango Prices (Historical)].",
            "I sell pickle in Patna", "", False,
        )
        self.assertNotIn("Verified", reply)
        self.assertIn("Source fresh mangoes from wholesalers.", reply)

    def test_invented_street_is_removed_and_general_headings_stay(self):
        reply = check_reply_provenance(
            "**Small-Scale Glassware Manufacturers/Traders:** There are likely smaller workshops nearby. "
            "You could try contacting businesses in the Sadat Patel Marg area, which has a "
            "concentration of small manufacturing units.",
            "I live in Patna", "", False,
        )
        self.assertNotIn("Sadat", reply)
        self.assertIn("**Small-Scale Glassware Manufacturers/Traders:**", reply)
        told = "Keep selling near Boring Road."
        self.assertEqual(
            check_reply_provenance(told, "My stall is on Boring Road in Patna", "", False), told
        )

    def test_public_offices_and_scheme_names_are_kept(self):
        for text in (
            "Ask the District Industries Centre (DIC) in your district.",
            "National Small Industries Corporation (NSIC) supports small firms.",
            "Pradhan Mantri Formalisation of Micro Food Processing Enterprises Scheme",
            "*   **Implementing Agency:** Not available in retrieved sources.",
            "*   **Applicable Industries:** Food Processing",
            "Ministry of Micro, Small & Medium Enterprises",
        ):
            with self.subTest(text=text):
                self.assertEqual(check_reply_provenance(text, "I live in Patna", "", False), text)

    def test_founder_city_does_not_vouch_for_a_market(self):
        reply = check_reply_provenance(
            "1.  **Patna Wholesale Market (Muradpur):** This is the primary wholesale market in Patna. "
            "Visit and compare several vendors.",
            "Which supplier in Patna should I buy glass jars from?", "", False,
        )
        for invented in ("Patna Wholesale", "Muradpur", "primary wholesale market"):
            self.assertNotIn(invented, reply)
        self.assertIn("Visit and compare several vendors.", reply)
        for text in ("**Patna Market Research:** Ask ten families.", "Visit the Local Market first."):
            self.assertEqual(check_reply_provenance(text, "I live in Patna", "", False), text)
        told = "Sell at Patna Wholesale Market first."
        self.assertEqual(
            check_reply_provenance(told, "I have a stall at Patna Wholesale Market", "", False), told
        )

    def test_advice_to_check_prices_is_kept(self):
        text = "Check AGMARKNET for the mango price before you buy."
        self.assertEqual(answer(text, self.QUESTION), text)


class PriceAdviceTests(unittest.TestCase):
    def test_own_price_questions_are_told_apart_from_mandi_questions(self):
        from backend.services.response_provenance import needs_mandi_records, own_price_question
        for question, kind in (
            ("How do I price my product?", "pricing"),
            ("What price should I charge for a jar of pickle?", "pricing"),
            ("How can I decide whether customers in Jaipur will be willing to pay my proposed price "
             "for homemade mango and lemon pickle?", "willing"),
            ("अपने अचार की कीमत कैसे तय करूँ?", "pricing"),
        ):
            with self.subTest(question=question):
                self.assertEqual(own_price_question(question), kind)
                self.assertFalse(needs_mandi_records(question))
        for question in (
            "What is the price of mango in Jaipur?", "What is the mandi rate for lemon?",
            "Will I have to pay GST on pickle?", "How is markup different from margin?",
            "Who can supply mango?",
        ):
            with self.subTest(question=question):
                self.assertIsNone(own_price_question(question))
                self.assertTrue(needs_mandi_records(question))
        self.assertTrue(needs_mandi_records("How do I price my pickle using the mandi price of mango?"))

    def test_percentage_formulas_survive_and_worked_guesses_do_not(self):
        from backend.services.financial_intelligence import validate_financial_response
        from backend.services.response_provenance import remove_invented_price_examples
        question = "Explain how to set my selling price without assuming any profit margins."
        for formula in (
            "Markup % = (profit per jar ÷ cost per jar) × 100",
            "Profit margin = profit per jar / selling price x 100%.",
        ):
            text = remove_invented_price_examples(formula, question)
            self.assertEqual(validate_financial_response(text, None, question=question), formula)
        for guess in ("Profit = ₹40 × 100 = ₹4,000.", "Packaging = ₹5 × 100 jars.", "Use a 100% markup."):
            text = remove_invented_price_examples("Count every cost. " + guess, question)
            reply = validate_financial_response(text, None, question=question)
            self.assertNotIn("100", reply)
            self.assertIn("Count every cost.", reply)

    def test_packaging_costs_heading_is_not_taken_for_a_company(self):
        from backend.services.response_provenance import check_reply_provenance
        check = lambda text: check_reply_provenance(text, "pickle", "", False)
        self.assertEqual(check("**2. Determine Packaging Costs:**"), "**2. Determine Packaging Costs:**")
        self.assertNotIn("Sharma", check("Buy jars from Sharma Packaging."))

    def test_second_summary_after_the_last_price_step_is_dropped(self):
        from backend.services.response_provenance import end_after_price_steps, price_item
        steps = "**5. Markup:** Compare profit.\n\n**6. Selling price:**\nStart above cost."
        extra = "\n\n---\n\n**Calculation Process**\n\n**1.** Divide the sum."
        self.assertEqual(end_after_price_steps(steps + extra), steps)
        self.assertEqual(end_after_price_steps(steps), steps)
        self.assertEqual(price_item("homemade lemon pickle"), "jar")
        self.assertEqual(price_item("custom cakes"), "unit")

    def test_only_questions_about_the_method_skip_the_calculator(self):
        from backend.services.response_provenance import explains_price_process
        for question in ("How do I calculate the cost per jar?", "Explain how to decide my selling price."):
            self.assertTrue(explains_price_process(question), question)
        for question in (
            "Calculate my projected profit.", "How do I find my profit and loss?",
            "Calculate the selling price: cost per unit is ₹60 and markup is 30%.",
            "Explain my saved selling price records.",
        ):
            self.assertFalse(explains_price_process(question), question)

    def test_invented_markups_batches_and_blanks_are_removed(self):
        from backend.services.response_provenance import remove_invented_price_examples
        reply = (
            "**1. Labour:** Count your own time. Assume 2 hours for a batch of 10 jars.\n"
            "* Jars: ₹[Unknown – Get Quotes] per jar\n"
            "**2. Markup:** A common range is 30-50%. Your price must be above your cost."
        )
        text = remove_invented_price_examples(reply, "How do I price my product?")
        for invented in ("2 hours", "10 jars", "30", "50%", "["):
            self.assertNotIn(invented, text)
        for kept in ("Count your own time.", "* Jars", "Your price must be above your cost."):
            self.assertIn(kept, text)
        own = "A 25% markup on your 40 jars is your own plan."
        self.assertEqual(remove_invented_price_examples(own, "I make 40 jars and want 25% markup"), own)


if __name__ == "__main__":
    unittest.main()
