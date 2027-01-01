import unittest

from backend.services.business_intelligence import calculate_component_aware_financials
from backend.services.financial_intelligence import (
    calculate_advisor_financial_context,
    calculate_multi_month_cash_flow,
    calculate_scenarios,
    calculate_unit_economics_context,
    detect_financial_intents,
    extract_conversation_financial_facts,
    financial_history_from_conversation,
    scope_financial_context_to_industry,
    validate_financial_response,
)


class FinancialIntelligenceTests(unittest.TestCase):
    def test_saved_selling_price_records_are_authoritative_without_units_or_invention(self):
        question = (
            "Please explain these saved calculation records as projections. "
            "Record summary:\n"
            'sellingPrice (2026-12-31): {"inputs":{"costPerUnit":"100","currentPrice":"","method":"markup","markup":"30","targetMargin":""},"results":{"valid":true,"costPerUnit":100,"sellingPrice":130,"profitPerUnit":30,"markupPercent":30,"marginPercent":23.08}}\n'
            'sellingPrice (2026-12-30): {"inputs":{"costPerUnit":"200","currentPrice":"","method":"markup","markup":"30","targetMargin":""},"results":{"valid":true,"costPerUnit":200,"sellingPrice":260,"profitPerUnit":60,"markupPercent":30,"marginPercent":23.08}}'
        )
        context = calculate_advisor_financial_context({}, question)
        reply = validate_financial_response(
            "A natural explanation",
            context,
            question=question,
        )
        self.assertIn("Saved Selling Price records", reply)
        self.assertIn("Left blank (not supplied, not zero): current selling price; target margin", reply)
        self.assertIn("per-unit projections", reply)
        self.assertIn("not actual sales, revenue or realised profit", reply)
        self.assertNotIn("units sold", reply)
        self.assertNotIn("digital", reply.casefold())
        self.assertNotIn("Calculated result unavailable", reply)
        self.assertIn("₹130", reply)
        self.assertIn("₹260", reply)

    # The message the dashboard sent in the browser test on 1 January 2027.
    BROWSER_RECORDS = (
        'sellingPrice (26 Dec 2026, 5:04 pm): {"inputs":{"costPerUnit":"13000","currentPrice":"","method":"markup","markup":"30","targetMargin":""},"results":{"valid":true,"method":"markup","costPerUnit":13000,"sellingPrice":16900,"profitPerUnit":3900,"markupPercent":30,"marginPercent":23.08}}\n'
        'sellingPrice (26 Dec 2026, 5:04 pm): {"inputs":{"costPerUnit":"10000","currentPrice":"","method":"markup","markup":"30","targetMargin":""},"results":{"valid":true,"method":"markup","costPerUnit":10000,"sellingPrice":13000,"profitPerUnit":3000,"markupPercent":30,"marginPercent":23.08}}'
    )

    def test_both_browser_records_keep_their_own_figures_and_order(self):
        for opening, language in (
            ("Please explain these exact saved Selling Price calculation records as per-unit projections, "
             "not actual revenue or profit. Record summary: ", None),
            ("इन सटीक सेव किए Selling Price कैलकुलेशन रिकॉर्ड को समझाएँ। रिकॉर्ड सार: ", "hi"),
        ):
            question = opening + self.BROWSER_RECORDS
            context = calculate_advisor_financial_context({}, question)
            reply = validate_financial_response("Gemma text ₹99", context, question=question, language=language)
            first, second = ("**रिकॉर्ड 1**", "**रिकॉर्ड 2**") if language else ("**Record 1**", "**Record 2**")
            comparison = "**तुलना**" if language else "**Comparison**"
            one = reply[reply.index(first):reply.index(second)]
            two = reply[reply.index(second):reply.index(comparison)]
            for text, own, other in (
                (one, ("₹13,000", "₹16,900", "₹3,900", "23.08%", "30%", "26 Dec 2026, 5:04 pm"), ("₹10,000", "₹3,000")),
                (two, ("₹10,000", "₹13,000", "₹3,000", "23.08%", "30%", "26 Dec 2026, 5:04 pm"), ("₹16,900", "₹3,900")),
            ):
                for value in own:
                    self.assertIn(value, text)
                for value in other:
                    self.assertNotIn(value, text)
            self.assertNotIn("₹99", reply)
            self.assertNotIn("₹0", reply)
            for wording in (
                ("प्रति इकाई अनुमानित लाभ ₹3,900", "दर्ज लागत में नहीं जुड़े", "खाली छोड़ा (नहीं बताया, शून्य नहीं)", "₹900")
                if language else
                ("projected profit per unit ₹3,900", "excludes any applicable costs not included in that recorded cost",
                 "Left blank (not supplied, not zero)", "projected profit per unit is ₹900 higher")
            ):
                self.assertIn(wording, reply)
            self.assertNotRegex(reply, r"(?i)units sold|pickle|digital")

    def test_records_from_an_earlier_message_are_not_mixed_into_this_one(self):
        earlier = "Record summary: " + self.BROWSER_RECORDS
        question = "Record summary: " + self.BROWSER_RECORDS.split("\n")[1]
        context = calculate_advisor_financial_context({}, question, financial_context_text=earlier)
        self.assertEqual(len(context["results"]["saved_selling_price_records"]), 1)
        follow_up = calculate_advisor_financial_context(
            {}, "How do I find customers for my pickles?", financial_context_text=earlier
        )
        self.assertNotIn("saved_selling_price_records", (follow_up or {}).get("results", {}))

    def test_conversation_history_extracts_sold_price_and_keeps_prior_corrected_value(self):
        history = financial_history_from_conversation(
            "I sell 20 handmade bags every month for ₹600 each.\n"
            "Material costs ₹180 per bag, labour is ₹70 per bag and rent is ₹2,000 monthly.\n"
            "Actually, I now sell 30 bags."
        )
        self.assertEqual(history["facts"]["sellingPrice"]["value"], 600)
        self.assertEqual(history["facts"]["units"]["value"], 30)
        self.assertEqual(history["facts"]["units"]["history"][-1]["value"], 20)
        self.assertEqual(history["units"]["current"], 30)
        self.assertEqual(history["units"]["history"][-1]["value"], 20)
        self.assertIn("600.0", history["_founder_values"])
        self.assertNotIn("5000", history["_founder_values"])

    def test_ambiguous_conversational_prices_are_not_resolved_by_history_builder(self):
        history = financial_history_from_conversation(
            "I sell 20 bags for ₹600 or ₹700 each."
        )
        self.assertTrue(history["facts"]["sellingPrice"]["ambiguous"])
        self.assertNotIn("sellingPrice", history)

    def test_production_quantity_is_not_mistaken_for_sales_quantity(self):
        history = financial_history_from_conversation(
            "I make 10 handmade bags per batch and sell 20 bags each month."
        )
        self.assertEqual(history["facts"]["batchQuantity"]["value"], 10)
        self.assertEqual(history["facts"]["units"]["value"], 20)
        self.assertFalse(history["facts"]["units"]["ambiguous"])

        weekly_history = financial_history_from_conversation(
            "We produce 100 jars each week and sold 80 jars last week."
        )
        self.assertEqual(weekly_history["facts"]["batchQuantity"]["value"], 100)
        self.assertEqual(weekly_history["facts"]["units"]["value"], 80)
        self.assertFalse(weekly_history["facts"]["units"]["ambiguous"])

        production_only = financial_history_from_conversation(
            "I manufacture 12 candles per batch."
        )
        self.assertEqual(production_only["facts"]["batchQuantity"]["value"], 12)
        self.assertNotIn("units", production_only["facts"])

        customer_count = financial_history_from_conversation(
            "I serve 40 customers and sell 25 candles each month."
        )
        self.assertEqual(customer_count["facts"]["units"]["value"], 25)
        self.assertFalse(customer_count["facts"]["units"]["ambiguous"])

        conflicting_sales = financial_history_from_conversation(
            "I sell 20 bags monthly. I sell 15 bags monthly."
        )
        self.assertTrue(conflicting_sales["facts"]["units"]["ambiguous"])

    def test_conversation_facts_combine_across_messages_without_calculator_state(self):
        conversation = (
            "I sell 20 handmade bags every month for ₹600 each.\n"
            "Material costs ₹180 per bag, labour is ₹70 per bag and rent is ₹2,000 monthly.\n"
            "Calculate my profit."
        )
        history = financial_history_from_conversation(conversation)
        context = calculate_advisor_financial_context(
            {},
            "Calculate my profit.",
            financial_history=history,
            financial_context_text=conversation,
        )
        result = context["results"]["profit_loss"]
        self.assertEqual(result["revenue"], 12000)
        self.assertEqual(result["variable_costs"], 5000)
        self.assertEqual(result["operating_profit"], 5000)

    def test_generic_followup_calculation_uses_retained_sales_and_cost_facts(self):
        conversation = (
            "I sell 20 handmade bags every month for ₹600 each.\n"
            "Material costs ₹180 per bag, labour is ₹70 per bag and rent is ₹2,000 monthly."
        )
        question = "Can you calculate this now?"
        history = financial_history_from_conversation(conversation)
        context = calculate_advisor_financial_context(
            {},
            question,
            financial_history=history,
            financial_context_text=conversation,
        )

        self.assertEqual(context["results"]["profit_loss"]["revenue"], 12000)
        self.assertEqual(context["results"]["profit_loss"]["variable_costs"], 5000)
        self.assertEqual(context["results"]["profit_loss"]["operating_profit"], 5000)
        self.assertEqual(context["results"]["break_even_excluding_cac"]["break_even_units"], 6)
        reply = validate_financial_response("I’ve noted your figures.", context, question)
        self.assertIn("Revenue: ₹12,000.00", reply)
        self.assertIn("Operating profit before other unreported expenses: ₹5,000.00", reply)
        self.assertIn("Break-even orders: 6", reply)

    def test_generic_calculation_does_not_map_a_gst_question_to_profit_loss(self):
        conversation = (
            "I sell 20 handmade bags every month for ₹600 each. "
            "Material costs ₹180 per bag, labour is ₹70 per bag and rent is ₹2,000 monthly."
        )
        history = financial_history_from_conversation(conversation)
        context = calculate_advisor_financial_context(
            {},
            "Can you calculate GST now?",
            financial_history=history,
            financial_context_text=conversation,
        )
        self.assertIsNone(context)

    def test_new_business_financial_facts_are_isolated_from_prior_industry(self):
        prior = (
            "Orders: 10. Original selling price per order: ₹1,200. "
            "Original variable cost per order: ₹850.\n"
            "Actually, my updated selling price per order is ₹1,300 and updated total "
            "variable cost per order is ₹950.\n"
            "I am starting a home-based tailoring business in Patna."
        )
        question = (
            "I am starting a small homemade pickle business in Patna. "
            "I expect to sell 50 jars per month at ₹120 per jar. "
            "Ingredients cost ₹35 per jar. Packaging costs ₹10 per jar. "
            "Monthly fixed expenses are ₹800. Calculate my financial projections."
        )
        scoped_prior = scope_financial_context_to_industry(
            prior,
            question,
            "food_processing",
        )
        history = financial_history_from_conversation(
            f"{scoped_prior}\n{question}"
        )

        self.assertEqual(history["facts"]["units"]["value"], 50)
        self.assertFalse(history["facts"]["units"]["ambiguous"])
        self.assertEqual(history["facts"]["sellingPrice"]["value"], 120)
        context = calculate_advisor_financial_context(
            {},
            question,
            financial_history=history,
            financial_context_text=scoped_prior,
        )
        self.assertEqual(context["results"]["profit_loss"]["revenue"], 6000)
        self.assertEqual(context["results"]["profit_loss"]["variable_costs"], 2250)
        self.assertEqual(context["results"]["profit_loss"]["operating_profit"], 2950)
        self.assertEqual(
            context["results"]["break_even_excluding_cac"]["break_even_units"],
            11,
        )

        multi_message_prior = "\n".join([
            *prior.splitlines(),
            "I am starting a small homemade pickle business in Patna.",
            "I expect to sell 50 jars per month at ₹120 per jar.",
            "Ingredients cost ₹35 per jar. Packaging costs ₹10 per jar.",
            "Monthly fixed expenses are ₹800.",
        ])
        followup = "Calculate my financial projections."
        scoped_prior = scope_financial_context_to_industry(
            multi_message_prior,
            followup,
            "food_processing",
        )
        followup_history = financial_history_from_conversation(
            f"{scoped_prior}\n{followup}"
        )
        followup_context = calculate_advisor_financial_context(
            {},
            followup,
            financial_history=followup_history,
            financial_context_text=scoped_prior,
        )
        self.assertFalse(followup_history["facts"]["units"]["ambiguous"])
        self.assertEqual(
            followup_context["results"]["profit_loss"]["revenue"],
            6000,
        )

    def test_customer_acquisition_cost_uses_units_per_customer(self):
        result = calculate_unit_economics_context({
            "price": "300",
            "vc": "200",
            "cac": "12",
            "unitsPerCustomer": "3",
            "fixed": "3600",
            "units": "90",
        })
        self.assertEqual(result["cac_per_unit"], 4)
        self.assertEqual(result["contribution_before_cac_per_unit"], 100)
        self.assertEqual(result["contribution_after_cac_per_unit"], 96)
        self.assertEqual(result["contribution_margin_percent"], 33.33)
        self.assertEqual(result["break_even_units_excluding_cac"], 36)
        self.assertEqual(result["break_even_units_including_cac"], 38)
        self.assertEqual(result["monthly_customer_acquisition_cost"], 360)
        self.assertEqual(result["monthly_operating_profit_after_cac"], 5040)

    def test_advisor_break_even_uses_latest_mapped_inputs(self):
        result = calculate_advisor_financial_context(
            {
                "breakeven": {
                    "fixedCosts": "500",
                    "sellingPrice": "1300",
                    "variableCost": "950",
                }
            },
            "Calculate my break-even.",
        )
        calculation = result["results"]["break_even_excluding_cac"]
        self.assertEqual(calculation["contribution_per_unit"], 350)
        self.assertEqual(calculation["break_even_units"], 2)

    def test_advisor_break_even_refreshes_stale_fields_from_latest_advisor_facts(self):
        context = calculate_advisor_financial_context(
            {
                "advisor": {
                    "units": "10",
                    "sellingPrice": "1300",
                    "variableCostPerUnit": "950",
                    "fixedCosts": "500",
                },
                "breakeven": {
                    "fixedCosts": "500",
                    "sellingPrice": "1200",
                    "variableCost": "950",
                },
            },
            "Calculate my break-even.",
        )
        calculation = context["results"]["break_even_excluding_cac"]
        self.assertEqual(calculation["selling_price"], 1300)
        self.assertEqual(calculation["variable_cost"], 950)
        self.assertEqual(calculation["contribution_per_unit"], 350)
        self.assertEqual(calculation["contribution_margin_percent"], 26.92)
        self.assertEqual(calculation["break_even_units"], 2)
        self.assertEqual(calculation["break_even_revenue"], 2600)
        self.assertEqual(calculation["break_even_revenue"], 2600)

    def test_profitability_question_extracts_latest_conversation_facts_and_returns_pnl_and_breakeven(self):
        question = (
            "I want to complete 10 tailoring orders. Selling price is ₹1,300 per order, "
            "total variable cost is ₹950 per order and fixed monthly expenses are ₹500. "
            "Is this profitable?"
        )
        self.assertEqual(extract_conversation_financial_facts(question), {
            "units": 10,
            "sellingPrice": 1300,
            "variableCostPerUnit": 950,
            "fixedCosts": 500,
        })
        result = calculate_advisor_financial_context(
            {
                "advisor": {
                    "units": "10",
                    "sellingPrice": "1200",
                    "variableCostPerUnit": "950",
                    "fixedCosts": "500",
                },
                "profitLoss": {
                    "unitsSold": "10",
                    "sellingPrice": "1200",
                    "costPerUnit": "950",
                    "other": "500",
                },
            },
            question,
        )
        reply = validate_financial_response("The business seems profitable.", result, question)
        self.assertIn("Revenue: ₹13,000.00", reply)
        self.assertIn("Variable costs: ₹9,500.00", reply)
        self.assertIn("Contribution: ₹3,500.00", reply)
        self.assertIn("Contribution per order: ₹350.00", reply)
        self.assertIn("Contribution margin: 26.92%", reply)
        self.assertIn("Operating expenses: ₹500.00", reply)
        self.assertIn("Operating profit: ₹3,000.00", reply)
        self.assertIn("Operating profit margin: 23.08%", reply)
        self.assertIn("Break-even orders: 2", reply)
        self.assertIn("Break-even revenue: ₹2,600.00", reply)
        self.assertNotIn("customer acquisition cost", reply)

    def test_labelled_per_order_cost_is_not_misread_as_units_sold(self):
        question = (
            "Orders: 10\n"
            "Selling price per order: ₹1,300\n"
            "Total variable cost per order: ₹950\n"
            "Fixed costs: ₹500\n"
            "Is this profitable?"
        )
        self.assertEqual(extract_conversation_financial_facts(question), {
            "units": 10,
            "sellingPrice": 1300,
            "variableCostPerUnit": 950,
            "fixedCosts": 500,
        })
        result = calculate_advisor_financial_context(
            {},
            question,
            financial_context_text=question,
        )
        reply = validate_financial_response("The figures show a positive result.", result, question)
        self.assertIn("Revenue: ₹13,000.00", reply)
        self.assertIn("Operating profit: ₹3,000.00", reply)
        self.assertIn("Break-even revenue: ₹2,600.00", reply)

    def test_natural_order_and_charge_phrasing_supplies_pnl_values(self):
        question = (
            "I have 10 orders this month. I charge ₹1,300 per order, "
            "variable cost per order is ₹950 and fixed monthly expenses are ₹500. "
            "Is this profitable?"
        )
        self.assertEqual(extract_conversation_financial_facts(question), {
            "units": 10,
            "sellingPrice": 1300,
            "variableCostPerUnit": 950,
            "fixedCosts": 500,
        })
        result = calculate_advisor_financial_context(
            {},
            question,
            financial_context_text=question,
        )
        reply = validate_financial_response("The figures look positive.", result, question)
        self.assertNotIn("Calculated result unavailable", reply)
        self.assertIn("Revenue: ₹13,000.00", reply)
        self.assertIn("Operating profit: ₹3,000.00", reply)

    def test_latest_founder_financial_history_recovers_missing_current_context_payload(self):
        question = "Is my business profitable?"
        history = {
            "units": {"current": "10", "history": []},
            "sellingPrice": {"current": "1300", "history": [{"value": "1200"}]},
            "variableCostPerUnit": {"current": "950", "history": [{"value": "850"}]},
            "fixedCosts": {"current": "500", "history": []},
        }
        result = calculate_advisor_financial_context(
            {},
            question,
            financial_history=history,
        )
        reply = validate_financial_response("The figures look positive.", result, question)
        self.assertNotIn("Calculated result unavailable", reply)
        self.assertIn("Revenue: ₹13,000.00", reply)
        self.assertIn("Operating profit: ₹3,000.00", reply)
        self.assertIn("Break-even revenue: ₹2,600.00", reply)

    def test_financial_explanation_keeps_number_free_suggestions_without_model_arithmetic(self):
        context = calculate_advisor_financial_context(
            {
                "advisor": {
                    "units": "10",
                    "sellingPrice": "1300",
                    "variableCostPerUnit": "950",
                    "fixedCosts": "500",
                }
            },
            "Is this profitable?",
        )
        reply = validate_financial_response(
            "Revenue is ₹13,000. Review actual variable expenses before increasing order volume.",
            context,
            "Is this profitable?",
        )
        self.assertIn("Review actual variable expenses before increasing order volume.", reply)
        self.assertNotIn("Revenue is ₹13,000.", reply)

    def test_model_financial_arithmetic_is_removed_without_deterministic_results(self):
        reply = validate_financial_response(
            "Monthly revenue is ₹12,000 (20 × ₹600), calculated.",
            None,
            question="I sell 20 bags for ₹600 each.",
            founder_values=["20", "600"],
        )
        self.assertIn("No deterministic calculation result is available", reply)
        self.assertNotIn("₹12,000", reply)
        self.assertNotIn("₹600", reply)

    def test_general_business_advice_can_repeat_founder_budget(self):
        question = (
            "I want to start a homemade pickle business from home in Jaipur "
            "with a budget of ₹10,000. What should I do first?"
        )
        reply = (
            "Start by speaking with likely local customers and testing a small batch. "
            "Keep the ₹10,000 budget as a spending limit and confirm costs before buying."
        )
        validated = validate_financial_response(
            reply, None, question, founder_values=["10000"]
        )
        self.assertIn("testing a small batch", validated)
        self.assertIn("₹10,000 budget as a spending limit", validated)
        self.assertNotIn("No deterministic calculation result", validated)

    def test_general_advice_filters_an_unsupported_amount_not_the_whole_answer(self):
        question = "I have a ₹10,000 budget. How should I begin?"
        reply = (
            "First, ask potential customers what they currently use. "
            "A ₹5,000 trial should be enough to prove demand. "
            "Confirm any costs before committing the available budget."
        )
        validated = validate_financial_response(
            reply, None, question, founder_values=["10000"]
        )
        self.assertIn("ask potential customers", validated)
        self.assertIn("Confirm any costs", validated)
        self.assertNotIn("₹5,000", validated)
        self.assertNotIn("No deterministic calculation result", validated)

    def test_mixed_advice_and_calculation_keeps_advice_and_requests_missing_inputs(self):
        question = (
            "Help me start a homemade pickle business and calculate break-even "
            "with my ₹10,000 budget."
        )
        context = calculate_advisor_financial_context({}, question)
        reply = "Begin by validating the recipe and customer interest with a small pilot."
        validated = validate_financial_response(
            reply, context, question, founder_values=["10000"]
        )
        self.assertIn("validating the recipe", validated)
        self.assertIn("Calculated result unavailable", validated)
        self.assertIn("please provide or confirm:", validated)

    def test_hindi_mixed_advice_and_calculation_keeps_both_parts_clear(self):
        question = "मेरा अचार का व्यवसाय कैसे शुरू करूँ और ब्रेक-ईवन निकालें?"
        context = calculate_advisor_financial_context({}, question)
        validated = validate_financial_response(
            "पहले संभावित ग्राहकों से बात करके छोटी मात्रा में मांग जाँचें।",
            context,
            question,
        )
        self.assertIn("संभावित ग्राहकों से बात", validated)
        self.assertIn("गणना परिणाम उपलब्ध नहीं", validated)

    def test_model_provenance_labels_are_not_retained_as_deterministic_provenance(self):
        context = calculate_advisor_financial_context(
            {
                "profitLoss": {
                    "unitsSold": "10",
                    "sellingPrice": "1300",
                    "costPerUnit": "950",
                    "other": "500",
                }
            },
            "Is this profitable?",
        )
        reply = validate_financial_response(
            "The results look encouraging. [Calculated from estimates]",
            context,
            "Is this profitable?",
        )
        self.assertNotIn("[Calculated from estimates]", reply)
        self.assertIn("Revenue:", reply)

    def test_financial_results_keep_safe_guidance_when_model_arithmetic_is_filtered(self):
        context = calculate_advisor_financial_context(
            {
                "profitLoss": {
                    "unitsSold": "10",
                    "sellingPrice": "1300",
                    "costPerUnit": "950",
                    "other": "500",
                }
            },
            "Is this profitable?",
        )
        reply = validate_financial_response("The profit is ₹3,000.", context)
        self.assertIn("positive operating result", reply)
        self.assertIn("Keep tracking actual costs and demand", reply)
        self.assertIn("Revenue:", reply)

    def test_advisor_profit_loss_uses_updated_cost_and_preserves_fixed_expense(self):
        result = calculate_advisor_financial_context(
            {
                "profitLoss": {
                    "unitsSold": "10",
                    "sellingPrice": "1300",
                    "costPerUnit": "950",
                    "other": "500",
                }
            },
            "Prepare my profit and loss.",
        )
        calculation = result["results"]["profit_loss"]
        self.assertEqual(calculation["revenue"], 13000)
        self.assertEqual(calculation["variable_costs"], 9500)
        self.assertEqual(calculation["operating_profit"], 3000)

    def test_financial_performance_without_inputs_reports_specific_missing_values(self):
        context = calculate_advisor_financial_context(
            {},
            "Calculate my financial performance.",
        )
        reply = validate_financial_response("The profit is positive.", context)
        self.assertIn("units sold", reply)
        self.assertIn("selling price", reply)
        self.assertIn("cost per unit", reply)
        self.assertNotIn("Relevant calculator values are not available", reply)

    def test_break_even_response_uses_backend_contribution_formula(self):
        context = calculate_advisor_financial_context(
            {"breakeven": {
                "fixedCosts": "500",
                "sellingPrice": "1200",
                "variableCost": "850",
            }},
            "Calculate my break-even.",
        )
        reply = validate_financial_response(
            "Break-even is 0.59 orders because 500 divided by 850.",
            context,
        )
        self.assertIn("Contribution per order: ₹350.00", reply)
        self.assertIn("Break-even orders: 2", reply)
        self.assertIn("Break-even revenue: ₹2,400.00", reply)
        self.assertNotIn("0.59", reply)

    def test_historical_comparison_uses_only_actual_previous_values(self):
        history = {
            "sellingPrice": {
                "current": "1300",
                "history": [{"value": "1200", "provenance": "Founder-provided"}],
            },
            "variableCostPerUnit": {
                "current": "950",
                "history": [{"value": "850", "provenance": "Calculated"}],
            },
        }
        context = calculate_advisor_financial_context(
            {},
            "Compare my earlier figures with the updated numbers.",
            financial_history=history,
        )
        reply = validate_financial_response("The old price was ₹1,000.", context)
        self.assertIn("Earlier selling price: ₹1,200.00", reply)
        self.assertIn("Earlier cost per order: ₹850.00", reply)
        self.assertIn("Earlier profit per order: ₹350.00", reply)
        self.assertIn("Earlier profit margin: 29.17%", reply)
        self.assertIn("Updated profit margin: 26.92%", reply)
        self.assertNotIn("₹1,000", reply)
        self.assertIsNone(calculate_advisor_financial_context(
            {},
            "Compare earlier and updated figures.",
        ))

    def test_invented_budget_amounts_are_not_shown_with_any_label(self):
        context = {
            "results": {"startup_budget": {"available_budget": 8000}},
        }
        reply = validate_financial_response(
            "Suggested budget allocation: materials ₹3,000 [Founder-provided]\n"
            "Total: ₹6,000 [Founder-provided]",
            context,
            founder_values=["8000"],
        )
        self.assertNotIn("3,000", reply)
        self.assertNotIn("6,000", reply)

    def test_partial_selling_price_and_unknown_cash_balance_are_qualified(self):
        selling_context = calculate_advisor_financial_context(
            {"selling": {
                "costPerUnit": "850",
                "method": "markup",
                "markup": "30",
            }, "data_quality": {
                "cost_is_partial": True,
                "missing_cost_components": ["materialCost"],
            }},
            "Calculate my selling price.",
        )
        selling_reply = validate_financial_response(
            "Your reliable final price should be ₹1,105.",
            selling_context,
        )
        self.assertIn("Provisional selling price from known costs only", selling_reply)
        self.assertIn("₹1,105.00", selling_reply)
        self.assertIn("Material/fabric costs have not been provided", selling_reply)
        self.assertNotIn("reliable final price", selling_reply)

        cash_context = calculate_advisor_financial_context(
            {"cashFlow": {
                "openingCash": "",
                "salesReceipts": "13000",
                "labour": "8000",
                "transport": "500",
                "otherExpenses": "500",
            }, "data_quality": {"cost_is_partial": True}},
            "Show my cash flow.",
        )
        cash_reply = validate_financial_response(
            "Closing cash is ₹4,000.",
            cash_context,
        )
        self.assertIn("Cash inflows: ₹13,000.00", cash_reply)
        self.assertIn("Opening cash was not provided", cash_reply)
        self.assertIn("Some product costs are not yet included", cash_reply)
        self.assertNotIn("Closing cash: ₹4,000", cash_reply)

    def test_scenario_advice_does_not_calculate_missing_tiers_from_defaults(self):
        result = calculate_advisor_financial_context(
            {
                "scenarios": {
                    "expected": {
                        "units": "10",
                        "price": "1300",
                        "costPerUnit": "950",
                        "fixedCosts": "500",
                    }
                }
            },
            "Compare scenarios.",
        )
        comparison = result["results"]["scenario_comparison"]
        self.assertIn("missing_inputs", comparison)
        self.assertNotIn("conservative", comparison)

    def test_raw_material_change_leaves_other_components_unchanged(self):
        result = calculate_advisor_financial_context(
            {
                "production": {
                    "rawMaterial": "60",
                    "packaging": "10",
                    "labour": "15",
                    "transport": "5",
                    "utilities": "0",
                    "rentAllocation": "0",
                    "otherOverhead": "0",
                    "units": "100",
                }
            },
            "Raw material cost increases by 20%",
        )
        calculation = result["results"]["product_costing"]
        self.assertEqual(calculation["raw_material_after_increase"], 72)
        self.assertEqual(calculation["other_cost_components_unchanged"]["packaging"], 10)
        self.assertEqual(calculation["new_batch_cost"], 102)
        self.assertEqual(calculation["new_cost_per_unit"], 1.02)

    def test_scenario_comparison_calculates_each_case(self):
        result = calculate_scenarios({
            "conservative": {
                "units": "70", "price": "90", "costPerUnit": "60", "fixedCosts": "1000"
            },
            "expected": {
                "units": "100", "price": "120", "costPerUnit": "75", "fixedCosts": "1000"
            },
        })
        self.assertEqual(result["conservative"]["revenue"], 6300)
        self.assertEqual(result["conservative"]["operating_profit"], 1100)
        self.assertEqual(result["expected"]["operating_profit"], 3500)

    def test_multi_month_cash_flow_carries_closing_balance_forward(self):
        result = calculate_multi_month_cash_flow(
            100,
            [
                {"month": "April", "inflows": {"sales": 200}, "outflows": {"costs": 350}},
                {"month": "May", "inflows": {"sales": 100}, "outflows": {"costs": 10}},
            ],
        )
        self.assertEqual(result["months"][0]["closing_cash"], -50)
        self.assertEqual(result["months"][1]["opening_cash"], -50)
        self.assertEqual(result["closing_cash"], 40)
        self.assertEqual(result["deficit_months"], ["April"])

    def test_advisor_context_uses_multi_month_cash_flow_inputs(self):
        context = calculate_advisor_financial_context(
            {
                "cashFlow": {
                    "openingCash": "100",
                    "salesReceipts": "200",
                    "rawMaterials": "350",
                    "months": [{
                        "month": "May",
                        "inflows": {"salesReceipts": "100"},
                        "outflows": {"otherExpenses": "10"},
                    }],
                }
            },
            "Show my multi-month cash flow",
        )
        result = context["results"]["cash_flow"]
        self.assertEqual(result["months"][0]["closing_cash"], -50)
        self.assertEqual(result["months"][1]["opening_cash"], -50)
        self.assertEqual(result["closing_cash"], 40)

    def test_invalid_units_per_customer_are_rejected(self):
        with self.assertRaises(ValueError):
            calculate_unit_economics_context({
                "price": 300,
                "vc": 200,
                "unitsPerCustomer": 0,
            })

    def test_all_eight_calculator_intents_are_callable_by_advisor_context(self):
        intents = detect_financial_intents(
            "Calculate unit economics, product cost, calculate a selling price, "
            "profit, break-even, cash flow, scenarios and startup budget"
        )
        for name in (
            "unit_economics", "product_costing", "selling_price", "profit_loss",
            "break_even", "cash_flow", "scenarios", "startup_budget",
        ):
            self.assertIn(name, intents)

    def test_missing_calculator_inputs_are_not_invented(self):
        context = calculate_advisor_financial_context({}, "Calculate the break-even")
        self.assertIn("missing_inputs", context)

    def test_exact_tailoring_order_performance_matches_required_results(self):
        result = calculate_component_aware_financials(
            raw_material=0,
            packaging=0,
            labour=800,
            transport=50,
            selling_price=1200,
            monthly_sales=10,
            fixed_expenses=500,
        )
        self.assertEqual(result["revenue"], 12000)
        self.assertEqual(result["tailor_labour_cost_per_order"], 800)
        self.assertEqual(result["transport_cost_per_order"], 50)
        self.assertEqual(result["variable_cost"], 850)
        self.assertEqual(result["total_variable_cost"], 8500)
        self.assertEqual(result["contribution_before_cac"], 350)
        self.assertEqual(result["monthly_contribution"], 3500)
        self.assertEqual(result["operating_profit"], 3000)
        self.assertEqual(result["contribution_margin_percent"], 29.17)
        self.assertEqual(result["break_even_units_excluding_cac"], 2)

    def test_tailoring_values_are_extracted_from_conversation_and_latest_price_wins(self):
        founder_message = (
            "I run a home-based tailoring business in Patna. I completed 10 orders this month. "
            "My selling price is ₹1,200 per order. I pay the tailor ₹800 per order and "
            "transport costs ₹50 per order. My fixed monthly expenses are ₹500. I have not "
            "separately calculated fabric and other material costs yet."
        )
        updated_message = "My selling price is now ₹1,300 per order."
        question = "Help me understand my business finances."
        context = calculate_advisor_financial_context(
            {},
            question,
            financial_context_text=f"{founder_message}\n{updated_message}",
        )
        result = context["results"]["tailoring_performance"]
        self.assertEqual(result["founder_provided_inputs"]["units"], 10)
        self.assertEqual(result["founder_provided_inputs"]["selling_price"], 1300)
        self.assertEqual(result["founder_provided_inputs"]["tailor_cost_per_order"], 800)
        self.assertEqual(result["founder_provided_inputs"]["transport_per_order"], 50)
        self.assertEqual(result["founder_provided_inputs"]["fixed_costs"], 500)
        self.assertEqual(result["variable_cost"], 850)
        self.assertEqual(result["revenue"], 13000)
        self.assertEqual(result["operating_profit"], 4000)

    def test_structured_shared_inputs_override_ambiguous_conversation_amounts(self):
        context = calculate_advisor_financial_context(
            {
                "advisor": {
                    "units": "10",
                    "sellingPrice": "1200",
                    "tailorCostPerOrder": "800",
                    "transportPerOrder": "50",
                    "variableCostPerUnit": "850",
                    "fixedCosts": "500",
                },
                "profitLoss": {
                    "unitsSold": "10",
                    "sellingPrice": "1200",
                    "costPerUnit": "850",
                    "other": "500",
                },
                "breakeven": {
                    "fixedCosts": "500",
                    "sellingPrice": "1200",
                    "variableCost": "850",
                },
            },
            "Help me understand my business finances.",
            financial_context_text=(
                "Original selling price ₹1,200. Tailor payment ₹800. "
                "Transport ₹50. Fixed monthly costs ₹500. "
                "A later unrelated note mentions ₹4 and ₹500."
            ),
        )
        result = context["results"]["tailoring_performance"]
        self.assertEqual(float(result["founder_provided_inputs"]["selling_price"]), 1200)
        self.assertEqual(result["founder_provided_inputs"]["transport_per_order"], 50)
        self.assertEqual(result["revenue"], 12000)
        self.assertEqual(result["total_variable_cost"], 8500)
        self.assertEqual(result["contribution_before_cac"], 350)
        self.assertEqual(result["operating_profit"], 3000)
        self.assertEqual(result["break_even_units_excluding_cac"], 2)

    def test_updating_values_does_not_trigger_unsolicited_historical_comparison(self):
        context = calculate_advisor_financial_context(
            {
                "profitLoss": {
                    "unitsSold": "10",
                    "sellingPrice": "1300",
                    "costPerUnit": "950",
                    "other": "500",
                }
            },
            "I updated my figures. Please calculate my financial performance.",
            financial_history={
                "sellingPrice": {
                    "current": "1300",
                    "history": [{"value": "1200"}],
                },
                "variableCostPerUnit": {
                    "current": "950",
                    "history": [{"value": "850"}],
                },
            },
        )
        self.assertNotIn("financial_comparison", context["results"])
        self.assertEqual(context["results"]["profit_loss"]["revenue"], 13000)
        self.assertEqual(context["results"]["profit_loss"]["operating_profit"], 3000)

    def test_price_and_cost_update_is_reported_as_profit_not_new_price_advice(self):
        question = (
            "My updated figures are selling price per order ₹1,300 "
            "and total cost per order ₹950."
        )
        self.assertIn("price_cost_update", detect_financial_intents(question))
        self.assertNotIn("selling_price", detect_financial_intents(question))
        context = calculate_advisor_financial_context(
            {
                "selling": {"costPerUnit": "950", "method": "markup", "markup": "0"},
                "advisor": {
                    "units": "10",
                    "sellingPrice": "1300",
                    "variableCostPerUnit": "950",
                    "fixedCosts": "500",
                },
            },
            question,
        )
        reply = validate_financial_response("The figures look good.", context, question)
        self.assertNotIn("Selling price calculation", reply)
        self.assertIn("Selling price per order: ₹1,300.00", reply)
        self.assertIn("Total cost per order: ₹950.00", reply)
        self.assertIn("Profit per order: ₹350.00", reply)
        self.assertIn("Profit margin per order: 26.92%", reply)

    def test_explicit_request_for_selling_price_still_calculates_a_price(self):
        question = "What selling price should I use if my total cost per order is ₹950?"
        self.assertIn("selling_price", detect_financial_intents(question))

    def test_complete_conversational_figures_are_calculated_without_a_calculator_prompt(self):
        statement = (
            "I'm starting a home-based tailoring business in Patna.\n"
            "I expect 10 orders per month at ₹1,300 per order.\n"
            "Labour costs ₹800 per order, transport costs ₹150 per order, "
            "and monthly fixed expenses are ₹500."
        )
        self.assertNotIn("selling_price", detect_financial_intents(statement))
        history = financial_history_from_conversation(statement)
        self.assertEqual(history["facts"]["sellingPrice"]["value"], 1300)
        context = calculate_advisor_financial_context(
            {},
            statement,
            financial_history=history,
        )
        self.assertEqual(context["intent"], ["profit_loss", "break_even"])
        self.assertEqual(context["results"]["profit_loss"]["revenue"], 13000)
        self.assertEqual(context["results"]["profit_loss"]["total_costs"], 10000)
        self.assertEqual(context["results"]["profit_loss"]["operating_profit"], 3000)
        self.assertEqual(
            context["results"]["break_even_excluding_cac"]["break_even_units"], 2
        )

    def test_requested_profit_and_break_even_are_not_blocked_by_price_mention(self):
        statement = (
            "I have 10 orders per month. Selling price is ₹1,300 per order. "
            "Labour is ₹800 per order. Transport is ₹150 per order. "
            "Fixed expenses are ₹500 per month."
        )
        question = (
            "Calculate my revenue, total costs, operating profit, profit margin "
            "and break-even orders using my current selling price."
        )
        history = financial_history_from_conversation(statement)
        context = calculate_advisor_financial_context(
            {},
            question,
            financial_history=history,
            financial_context_text=statement,
        )
        self.assertNotIn("selling_price", context["intent"])
        self.assertEqual(context["results"]["profit_loss"]["revenue"], 13000)
        self.assertEqual(context["results"]["profit_loss"]["variable_costs"], 9500)
        self.assertEqual(context["results"]["profit_loss"]["total_costs"], 10000)
        self.assertEqual(context["results"]["profit_loss"]["operating_profit"], 3000)
        self.assertEqual(context["results"]["profit_loss"]["profit_margin_percent"], 23.08)
        self.assertEqual(context["results"]["break_even_excluding_cac"]["break_even_units"], 2)
        reply = validate_financial_response("I’ll explain the results.", context, question)
        self.assertIn("Revenue: ₹13,000.00", reply)
        self.assertIn("Operating profit: ₹3,000.00", reply)
        self.assertIn("Break-even orders: 2", reply)

    def test_advisor_facts_ground_unit_economics_without_false_selling_price_requirement(self):
        question = "Show my unit economics and profit margin using my selling price and costs."
        context = calculate_advisor_financial_context(
            {
                "advisor": {
                    "units": "10",
                    "sellingPrice": "1300",
                    "variableCostPerUnit": "950",
                    "fixedCosts": "500",
                }
            },
            question,
        )
        reply = validate_financial_response("Here are your figures.", context, question)
        self.assertNotIn("missing_inputs", context)
        self.assertNotIn("Calculated result unavailable", reply)
        self.assertIn("Contribution per unit: ₹350.00", reply)
        self.assertNotIn("customer acquisition cost", reply)

    def test_hindi_financial_intents_are_routed(self):
        intents = detect_financial_intents("मेरा ब्रेक-ईवन और नकदी प्रवाह बताइए")
        self.assertIn("break_even", intents)
        self.assertIn("cash_flow", intents)


if __name__ == "__main__":
    unittest.main()
