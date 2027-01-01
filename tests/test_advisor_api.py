import json
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import requests
from fastapi.testclient import TestClient

from backend import main
from backend.services import auth, founder_context


class MockOllamaResponse:
    def __init__(self, content="Grounded answer", done=True, done_reason="stop"):
        self.content = content
        self.done = done
        self.done_reason = done_reason

    def raise_for_status(self):
        return None

    def json(self):
        return {
            "message": {"content": self.content},
            "done": self.done,
            "done_reason": self.done_reason,
        }


class AdvisorApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "advisor.sqlite3"
        self.ollama_error = None
        self.ollama_content = "Grounded answer"
        self.ollama_payloads = []
        self.patches = [
            patch.object(auth, "MEMORY_DB", self.db_path),
            patch.object(
                main,
                "is_guest_session_unavailable",
                side_effect=lambda session: founder_context.is_guest_session_unavailable(
                    session, self.db_path
                ),
            ),
            patch.object(
                main,
                "invalidate_guest_session",
                side_effect=lambda session: founder_context.invalidate_guest_session(
                    session, self.db_path
                ),
            ),
            patch.object(
                main,
                "reserve_guest_answer",
                side_effect=lambda session, request_id: founder_context.reserve_guest_answer(
                    session, request_id, self.db_path
                ),
            ),
            patch.object(
                main,
                "complete_guest_answer",
                side_effect=lambda session, request_id: founder_context.complete_guest_answer(
                    session, request_id, self.db_path
                ),
            ),
            patch.object(
                main,
                "release_guest_answer",
                side_effect=lambda session, request_id: founder_context.release_guest_answer(
                    session, request_id, self.db_path
                ),
            ),
            patch.object(
                main,
                "get_active_business_id",
                side_effect=lambda session: founder_context.get_active_business_id(
                    session, self.db_path
                ),
            ),
            patch.object(
                main,
                "get_guest_answer_count",
                side_effect=lambda session: founder_context.get_guest_answer_count(
                    session, self.db_path
                ),
            ),
            patch.object(
                main,
                "save_profile",
                side_effect=lambda session, profile, business: founder_context.save_profile(
                    session, profile, business, self.db_path
                ),
            ),
            patch.object(
                main,
                "load_founder_context",
                side_effect=lambda session, business, recent_limit=8: founder_context.load_founder_context(
                    session,
                    business,
                    recent_limit=recent_limit,
                    db_path=self.db_path,
                ),
            ),
            patch.object(
                main,
                "save_conversation",
                side_effect=lambda session, business, messages, question: founder_context.save_conversation(
                    session, business, messages, question, self.db_path
                ),
            ),
            patch("backend.main.requests.post", side_effect=self.mock_ollama),
        ]
        for item in self.patches:
            item.start()
        self.client = TestClient(main.app)

    def tearDown(self):
        self.client.close()
        for item in reversed(self.patches):
            item.stop()
        self.temp_dir.cleanup()

    def mock_ollama(self, *_args, **_kwargs):
        if self.ollama_error:
            raise self.ollama_error
        self.ollama_payloads.append(_kwargs.get("json", {}))
        return MockOllamaResponse(self.ollama_content)

    def ask(self, client=None):
        client = client or self.client
        return client.post(
            "/api/ai/chat",
            json={
                "messages": [{"role": "user", "content": "What should I do next?"}],
                "user_question": "What should I do next?",
            },
        )

    def ask_chat(self, content, founder_profile=None, client=None):
        client = client or self.client
        return client.post("/api/ai/chat", json={
            "messages": [{"role": "user", "content": content}],
            "user_question": content,
            "founder_profile": founder_profile or {},
        })

    def repeat_limit_error(self):
        response = requests.Response()
        response.status_code = 500
        response._content = (
            b'{"error":"prediction aborted, token repeat limit reached"}'
        )
        return requests.HTTPError("Ollama generation failed", response=response)

    def test_only_successful_responses_consume_guest_answers(self):
        self.ollama_error = requests.ConnectionError("offline")
        failed = self.ask()
        self.assertEqual(failed.status_code, 502)
        self.assertEqual(self.client.get("/api/ai/usage").json()["guest_answers_used"], 0)

        self.ollama_error = None
        self.ollama_content = ""
        empty = self.ask()
        self.assertEqual(empty.status_code, 502)
        self.assertEqual(self.client.get("/api/ai/usage").json()["guest_answers_used"], 0)

        self.ollama_content = "Grounded answer"
        success = self.ask()
        self.assertEqual(success.status_code, 200)
        self.assertEqual(success.json()["guest_answers_used"], 1)
        self.assertEqual(success.json()["guest_answers_remaining"], 19)
        self.assertNotIn("format", self.ollama_payloads[-1])
        self.assertEqual(
            self.ollama_payloads[-1]["messages"][0]["content"],
            main.SYSTEM_PROMPT,
        )

    def test_plan_retries_ollama_token_repeat_failure_once(self):
        ollama_reply = '{"recommendation":"investigate_before_investing"}'
        with patch(
            "backend.main.requests.post",
            side_effect=[
                self.repeat_limit_error(),
                MockOllamaResponse(ollama_reply),
            ],
        ) as post:
            response = self.client.post("/api/ai/chat", json={
                "messages": [{
                    "role": "user",
                    "content": "Generate a structured Plan assessment.",
                }],
                "user_question": "Generate a structured Plan assessment.",
                "stateless_workflow": True,
            })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["reply"], ollama_reply)
        self.assertEqual(post.call_count, 2)
        retry_payload = post.call_args_list[1].kwargs["json"]
        self.assertEqual(retry_payload["format"], "json")
        self.assertEqual(retry_payload["options"]["temperature"], 0.35)
        self.assertEqual(retry_payload["options"]["repeat_penalty"], 1.15)
        self.assertIn(
            "previous generation repeated content",
            retry_payload["messages"][-1]["content"],
        )

    def test_chat_does_not_use_plan_repeat_recovery(self):
        with patch(
            "backend.main.requests.post",
            side_effect=[self.repeat_limit_error()],
        ) as post:
            response = self.ask()

        self.assertEqual(response.status_code, 502)
        self.assertEqual(post.call_count, 1)

    def test_plan_retries_truncated_ollama_response_with_more_output_budget(self):
        ollama_reply = '{"recommendation":"investigate_before_investing"}'
        with patch(
            "backend.main.requests.post",
            side_effect=[
                MockOllamaResponse("partial JSON", done=False, done_reason="length"),
                MockOllamaResponse(ollama_reply),
            ],
        ) as post:
            response = self.client.post("/api/ai/chat", json={
                "messages": [{
                    "role": "user",
                    "content": "Generate a structured Plan assessment.",
                }],
                "user_question": "Generate a structured Plan assessment.",
                "response_tokens": 2400,
                "stateless_workflow": True,
            })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["reply"], ollama_reply)
        self.assertEqual(post.call_count, 2)
        retry_payload = post.call_args_list[1].kwargs["json"]
        self.assertEqual(retry_payload["options"]["num_predict"], 3200)
        self.assertIn("previous response was cut off", retry_payload["messages"][-1]["content"])

    def test_repeated_plan_token_loop_returns_clear_error_without_third_call(self):
        with patch(
            "backend.main.requests.post",
            side_effect=[
                self.repeat_limit_error(),
                self.repeat_limit_error(),
            ],
        ) as post:
            response = self.client.post("/api/ai/chat", json={
                "messages": [{
                    "role": "user",
                    "content": "Generate a structured Plan assessment.",
                }],
                "user_question": "Generate a structured Plan assessment.",
                "stateless_workflow": True,
            })

        self.assertEqual(response.status_code, 502)
        self.assertIn("Gemma repeated content", response.json()["detail"])
        self.assertEqual(post.call_count, 2)

    def test_stateless_plan_generation_uses_bounded_gemma_budget_without_saving_chat_or_profile(self):
        with (
            patch.object(main, "save_profile") as save_profile,
            patch.object(main, "save_conversation") as save_conversation,
            patch.object(
                main,
                "build_context_package",
                side_effect=AssertionError("Plan workflow must not reuse conversation context."),
            ),
        ):
            response = self.client.post("/api/ai/chat", json={
                "messages": [{"role": "user", "content": "Generate a structured plan."}],
                "user_question": "Generate a structured plan.",
                "founder_profile": {
                    "preferred_language": "en",
                    "business_idea": "spice mixes",
                    "location": "Patna",
                },
                "response_tokens": 4200,
                "stateless_workflow": True,
                "plan_workflow": "idea",
                "plan_financial_inputs": {
                    "budget": "5000",
                    "startup_cost": "3000",
                    "working_capital": "1000",
                    "price": "120",
                    "variable_cost": "50",
                    "monthly_fixed": "1400",
                    "monthly_units": "40",
                },
            })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            self.ollama_payloads[-1]["options"]["num_predict"],
            4200,
        )
        idea_schema = self.ollama_payloads[-1]["format"]
        self.assertIsInstance(idea_schema, dict)
        self.assertIn("experiments", idea_schema["required"])
        self.assertIn("unknowns", idea_schema["required"])
        self.assertFalse(idea_schema["additionalProperties"])
        plan_system_prompt = self.ollama_payloads[-1]["messages"][0]["content"]
        self.assertIn("complete valid JSON object", plan_system_prompt)
        self.assertNotIn("under 220 words", plan_system_prompt)
        context = self.ollama_payloads[-1]["messages"][1]["content"]
        self.assertIn('"contribution_before_cac_per_unit": 70.0', context)
        self.assertIn('"break_even_units_excluding_cac": 20', context)
        self.assertIn('"total_projected": 4000.0', context)
        save_profile.assert_not_called()
        save_conversation.assert_not_called()

    def test_stateless_json_mentioning_schemes_is_returned_unchanged(self):
        self.ollama_content = json.dumps({
            "summary": "Founder-provided: samples tasted. Registration is mandatory for food. It may cost ₹20 lakh.",
            "next_steps": ["Get Udyam registration.", "Ask about a grant or subsidy."],
        }, ensure_ascii=False)
        question = "For government scheme guidance, return only valid JSON."
        for workflow in ("funding", "businessPlan", None):
            with self.subTest(workflow=workflow), \
                 patch.object(main, "match_schemes") as match_schemes:
                response = self.client.post("/api/ai/chat", json={
                    "messages": [{"role": "user", "content": question}],
                    "user_question": question,
                    "stateless_workflow": True,
                    "plan_workflow": workflow,
                })
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["reply"], self.ollama_content)
                match_schemes.assert_not_called()

    def test_chat_rejects_response_budget_above_safe_limit(self):
        response = self.client.post("/api/ai/chat", json={
            "messages": [{"role": "user", "content": "Generate a plan."}],
            "user_question": "Generate a plan.",
            "response_tokens": 5001,
        })

        self.assertEqual(response.status_code, 422)

    def test_plan_accepts_zero_at_cost_and_below_cost_prices_without_break_even(self):
        for price, contribution in (("0", -90.0), ("90", 0.0), ("60", -30.0)):
            with self.subTest(price=price):
                results = main._calculate_plan_financial_results({
                    "price": price,
                    "variable_cost": "90",
                    "monthly_fixed": "1500",
                    "monthly_units": "100",
                    "conservative_units": "50",
                    "optimistic_units": "150",
                })
                self.assertNotIn("breakEven", results)
                self.assertEqual(
                    results["unitEconomics"]["contribution_before_cac_per_unit"],
                    contribution,
                )
                self.assertIsNone(results["unitEconomics"]["break_even_units_excluding_cac"])
                self.assertEqual(
                    results["monthlyProfitLoss"]["operating_profit"],
                    contribution * 100 - 1500,
                )
        above_cost = main._calculate_plan_financial_results({
            "price": "150", "variable_cost": "90", "monthly_fixed": "1500",
            "monthly_units": "100",
        })
        self.assertEqual(above_cost["breakEven"]["break_even_units"], 25)

    def test_plan_request_keeps_an_unrelated_saved_business_out_of_the_prompt(self):
        profile = {
            "name": "Asha",
            "business_idea": "Digital Products",
            "industry": "Digital Products",
            "target_customers": "Startups needing logos",
            "equipment": "MacBook",
            "location": "Bengaluru",
            "budget": "75000",
        }
        body = {
            "messages": [{"role": "user", "content": "Plan for homemade mango pickle in Jaipur."}],
            "stateless_workflow": True,
            "founder_profile": profile,
        }
        response = self.client.post("/api/ai/chat", json={
            **body, "plan_workflow": "businessPlan", "plan_action": "generate",
        })
        self.assertEqual(response.status_code, 200)
        prompt = json.dumps(self.ollama_payloads[-1]["messages"], ensure_ascii=False)
        self.assertIn("mango pickle", prompt)
        for unrelated in ("Digital Products", "logos", "MacBook", "Bengaluru", "75000"):
            self.assertNotIn(unrelated, prompt)

        # The GST checker sends no Plan workflow, so its request is unchanged.
        self.client.post("/api/ai/chat", json=body)
        self.assertIn("Digital Products", self.ollama_payloads[-1]["messages"][1]["content"])
        self.assertEqual(self.ollama_payloads[-1]["format"], "json")

    def test_mandi_price_records_never_enter_a_plan_request(self):
        record = "AGMARKNET DATABASE RECORDS RETRIEVED: Mango, Alappuzha Market"
        body = {
            "messages": [{"role": "user", "content": "Plan for mango and lemon pickles in Jaipur."}],
            "stateless_workflow": True,
        }
        with patch.object(main, "build_market_context", return_value=record):
            for workflow, action in (
                ("idea", "assessment"), ("businessPlan", "generate"),
                ("funding", "assessment"), ("pitch", "concisePitch"),
            ):
                with self.subTest(workflow=workflow, action=action):
                    self.client.post("/api/ai/chat", json={
                        **body, "plan_workflow": workflow, "plan_action": action,
                    })
                    self.assertNotIn(
                        "AGMARKNET", json.dumps(self.ollama_payloads[-1]["messages"])
                    )
            # Other requests keep their existing behaviour.
            self.client.post("/api/ai/chat", json=body)
            self.assertIn("AGMARKNET", json.dumps(self.ollama_payloads[-1]["messages"]))

    def test_each_plan_workflow_accepts_only_its_own_action(self):
        sent = len(self.ollama_payloads)
        for workflow, action in (
            ("funding", "concisePitch"), ("funding", "detailedPitch"), ("pitch", "detailedPitch"),
            ("pitch", "assessment"), ("businessPlan", "concisePitch"),
        ):
            response = self.client.post("/api/ai/chat", json={
                "messages": [{"role": "user", "content": "Plan"}], "stateless_workflow": True,
                "plan_workflow": workflow, "plan_action": action,
            })
            self.assertEqual(response.status_code, 422, (workflow, action))
        self.assertEqual(len(self.ollama_payloads), sent)

    def test_plan_output_formats_require_every_section_in_order(self):
        data_js = (Path(main.__file__).parents[1] / "frontend/js/data.js").read_text()
        ai_js = (Path(main.__file__).parents[1] / "frontend/js/ai.js").read_text()
        sections = json.loads(re.search(r"const SEC15=(\[[^;]+\]);", data_js).group(1))
        self.assertEqual(len(sections), 15)
        self.assertEqual(list(main.PLAN_BUSINESS_SECTIONS), sections)
        for name in ("PLAN_PITCH_SECTIONS", "PLAN_FUNDING_AREAS"):
            listed = json.loads(re.search(rf"const {name} = (\[[^;]+\]);", ai_js).group(1))
            self.assertEqual(list(getattr(main, name)), listed)

        plan_format = main._plan_output_format("businessPlan", "generate")
        self.assertEqual(plan_format["required"], sections)
        self.assertFalse(plan_format["additionalProperties"])
        funding = main._plan_output_format("funding", "assessment")
        self.assertEqual(
            funding["properties"]["areas"]["required"], list(main.PLAN_FUNDING_AREAS)
        )
        pitch = main._plan_output_format("pitch", "concisePitch")
        self.assertEqual(pitch["required"], list(main.PLAN_PITCH_SECTIONS))
        self.assertEqual(main._plan_output_format(None, None), "json")

    def test_plan_text_fields_block_runaway_quotes_and_placeholders(self):
        pattern = main._plan_text(5, 200)["pattern"]
        self.assertRegex("Talk to local buyers in Jaipur first.", pattern)
        self.assertRegex("पहले जयपुर के ग्राहकों से बात करें।", pattern)
        self.assertRegex("Sell at ₹150 (about 40% margin) – then review.", pattern)
        for unsafe in (
            "The \u201chomemade\u201d taste matters.",
            "[Your data] Sell to families.",
            "First line\nsecond line.",
            "Earn \u20b1\u2003\u2003\u2003 each month.",
            "Two  spaces repeat here.",
        ):
            self.assertNotRegex(unsafe, pattern)

    def test_plan_financial_inputs_use_existing_deterministic_calculation_endpoints(self):
        unit = self.client.post("/api/business/financial-calculate", json={
            "calculation": "unit_economics",
            "inputs": {
                "price": "120",
                "vc": "50",
                "fixed": "1400",
                "units": "40",
                "unitsPerCustomer": "1",
            },
        })
        self.assertEqual(unit.status_code, 200)
        unit_result = unit.json()["result"]
        self.assertEqual(unit_result["contribution_before_cac_per_unit"], 70)
        self.assertEqual(unit_result["contribution_margin_percent"], 58.33)
        self.assertEqual(unit_result["break_even_units_excluding_cac"], 20)
        self.assertEqual(unit_result["monthly_operating_profit_after_cac"], 1400)

        startup = self.client.post("/api/business/financial-calculate", json={
            "calculation": "startup",
            "inputs": {
                "available_budget": "5000",
                "other": "3000",
            },
        })
        self.assertEqual(startup.status_code, 200)
        self.assertEqual(startup.json()["result"]["total_projected"], 3000)
        self.assertEqual(startup.json()["result"]["remaining_budget"], 2000)

        scenarios = self.client.post("/api/business/financial-calculate", json={
            "calculation": "scenario_comparison",
            "inputs": {
                "scenarios": {
                    "conservative": {"units": 20, "price": 120, "costPerUnit": 50, "fixedCosts": 1400},
                    "expected": {"units": 40, "price": 120, "costPerUnit": 50, "fixedCosts": 1400},
                    "optimistic": {"units": 60, "price": 120, "costPerUnit": 50, "fixedCosts": 1400},
                },
            },
        })
        self.assertEqual(scenarios.status_code, 200)
        self.assertEqual(
            scenarios.json()["result"]["expected"]["operating_profit"],
            1400,
        )

    def test_chat_calculates_complete_finances_and_retains_them_for_followup(self):
        founder_figures = (
            "I'm starting a home-based tailoring business in Patna. "
            "I expect 10 orders per month at ₹1,300 per order. "
            "Labour costs ₹800 per order, transport costs ₹150 per order, "
            "and monthly fixed expenses are ₹500."
        )
        acknowledgement = self.client.post("/api/ai/chat", json={
            "messages": [{"role": "user", "content": founder_figures}],
            "user_question": founder_figures,
            "financial_context_text": "",
        })
        self.assertEqual(acknowledgement.status_code, 200)
        self.assertTrue(acknowledgement.json()["deterministic_financial_context_used"])
        self.assertIn("Revenue: ₹13,000.00", acknowledgement.json()["reply"])
        self.assertIn("Known total costs: ₹10,000.00", acknowledgement.json()["reply"])
        self.assertIn("Operating profit: ₹3,000.00", acknowledgement.json()["reply"])

        question = (
            "Calculate my revenue, total costs, operating profit, profit margin "
            "and break-even orders using my current selling price."
        )
        response = self.client.post("/api/ai/chat", json={
            "messages": [
                {"role": "user", "content": founder_figures},
                {"role": "assistant", "content": acknowledgement.json()["reply"]},
                {"role": "user", "content": question},
            ],
            "user_question": question,
            "financial_context_text": founder_figures,
        })
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["deterministic_financial_context_used"])
        reply = response.json()["reply"]
        for expected in (
            "Revenue: ₹13,000.00",
            "Variable costs: ₹9,500.00",
            "Known total costs: ₹10,000.00",
            "Operating profit: ₹3,000.00",
            "Operating profit margin: 23.08%",
            "Break-even orders: 2",
        ):
            self.assertIn(expected, reply)

    def test_guest_without_name_is_not_addressed_by_a_model_generated_name(self):
        self.ollama_content = "Okay, Aditi! Starting a home-based business is practical."
        response = self.ask_chat(
            "For example, Aditi is starting a tailoring business in Patna.",
            {"name": ""},
        )
        self.assertEqual(response.status_code, 200)
        reply = response.json()["reply"]
        self.assertNotIn("Aditi", reply)
        self.assertIn("Okay!", reply)

        self.ollama_content = "नमस्ते, अदिति! आपका कारोबार शुरू करना अच्छा कदम है।"
        hindi = self.ask_chat("मैं पटना में कारोबार शुरू कर रही हूँ।", {"name": ""})
        self.assertEqual(hindi.status_code, 200)
        self.assertNotIn("अदिति", hindi.json()["reply"])
        self.assertIn("नमस्ते!", hindi.json()["reply"])

    def test_explicit_founder_name_is_preserved_but_blank_and_null_names_are_not(self):
        self.ollama_content = "Okay, Aditi! I can help with the tailoring plan."
        named = self.ask_chat(
            "I am starting a tailoring business.",
            {"name": "Aditi"},
        )
        self.assertEqual(named.status_code, 200)
        self.assertIn("Okay, Aditi!", named.json()["reply"])

        # A guest's name is not remembered by the server between requests.
        without_name = self.ask_chat(
            "Can you help me plan the next step?",
            {},
        )
        self.assertEqual(without_name.status_code, 200)
        self.assertNotIn("Aditi", without_name.json()["reply"])

        for name in ("", None):
            unnamed = self.ask_chat(
                "I am starting a tailoring business.",
                {"name": name},
            )
            self.assertEqual(unnamed.status_code, 200)
            self.assertNotIn("Aditi", unnamed.json()["reply"])

    def test_verified_name_from_another_guest_session_is_not_reused(self):
        self.ollama_content = "Hello, Aditi! Let us plan your business."
        named_client = TestClient(main.app)
        unnamed_client = TestClient(main.app)
        try:
            named = self.ask_chat(
                "I am Aditi and I am starting a tailoring business.",
                {"name": "Aditi"},
                named_client,
            )
            self.assertEqual(named.status_code, 200)

            same_session_unnamed = self.ask_chat(
                "I am starting a tailoring business.",
                {"name": ""},
                named_client,
            )
            self.assertEqual(same_session_unnamed.status_code, 200)
            self.assertNotIn("Aditi", same_session_unnamed.json()["reply"])

            unnamed = self.ask_chat(
                "I am starting a tailoring business.",
                {"name": ""},
                unnamed_client,
            )
            self.assertEqual(unnamed.status_code, 200)
            self.assertNotIn("Aditi", unnamed.json()["reply"])
            self.assertIn("Hello!", unnamed.json()["reply"])
        finally:
            named_client.close()
            unnamed_client.close()

    def test_financial_calculation_endpoint_rejects_blank_forms_but_accepts_explicit_zero(self):
        for calculation, inputs in (
            ("startup", {}),
            ("profit_loss", {}),
            ("break_even", {}),
            ("cash_flow", {"opening_cash": 0, "inflows": {}, "outflows": {}}),
        ):
            response = self.client.post(
                "/api/business/financial-calculate",
                json={"calculation": calculation, "inputs": inputs},
            )
            self.assertEqual(response.status_code, 400, calculation)

        startup = self.client.post(
            "/api/business/financial-calculate",
            json={"calculation": "startup", "inputs": {"equipment": 0}},
        )
        self.assertEqual(startup.status_code, 200)
        self.assertEqual(startup.json()["result"]["initial_investment"], 0)

        pnl = self.client.post(
            "/api/business/financial-calculate",
            json={
                "calculation": "profit_loss",
                "inputs": {"units_sold": 0, "selling_price": 0, "cost_per_unit": 0},
            },
        )
        self.assertEqual(pnl.status_code, 200)
        self.assertEqual(pnl.json()["result"]["revenue"], 0)

        cash_flow = self.client.post(
            "/api/business/financial-calculate",
            json={
                "calculation": "cash_flow",
                "inputs": {"opening_cash": 0, "inflows": {"sales": 0}, "outflows": {}},
            },
        )
        self.assertEqual(cash_flow.status_code, 200)
        self.assertEqual(cash_flow.json()["result"]["closing_cash"], 0)

    def test_guest_cap_is_enforced_server_side(self):
        for _ in range(20):
            self.assertEqual(self.ask().status_code, 200)

        blocked = self.ask()
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(blocked.json()["detail"]["guest_answers_used"], 20)
        self.assertEqual(self.client.get("/api/ai/usage").json()["guest_answers_remaining"], 0)

    def test_guest_sessions_are_isolated(self):
        other_client = TestClient(main.app)
        try:
            self.assertEqual(self.ask().json()["guest_answers_used"], 1)
            self.assertEqual(self.ask(other_client).json()["guest_answers_used"], 1)
            self.assertEqual(self.client.get("/api/ai/usage").json()["guest_answers_used"], 1)
            self.assertEqual(other_client.get("/api/ai/usage").json()["guest_answers_used"], 1)
        finally:
            other_client.close()

    def test_authenticated_chat_uses_account_history_and_bypasses_guest_cap(self):
        usage = self.client.get("/api/ai/usage")
        guest_token = usage.cookies[main.SESSION_COOKIE_NAME]
        guest_id = founder_context.session_key(guest_token)
        for _ in range(20):
            founder_context.consume_guest_answer(guest_id, self.db_path)

        registered = self.client.post(
            "/api/auth/register",
            json={
                "email": "maya@example.in",
                "password": "secure-maya-password",
            },
        )
        self.assertEqual(registered.status_code, 201)
        account_scope = founder_context.account_session_id(
            registered.json()["user"]["id"]
        )
        founder_context.save_profile(
            account_scope,
            {
                "name": "Maya",
                "industry": "tailoring",
                "business_idea": "handmade bags",
            },
            db_path=self.db_path,
        )
        saved_finances = (
            "I sell 20 handmade bags every month for ₹600 each. "
            "Material costs ₹180 per bag, labour is ₹70 per bag and rent is ₹2,000 monthly."
        )
        founder_context.save_conversation(
            account_scope,
            "default",
            [{"role": "user", "content": saved_finances}],
            saved_finances,
            db_path=self.db_path,
        )
        self.assertEqual(
            registered.json()["claimed_guest_answers_used"],
            0,
        )
        self.assertFalse(
            self.client.get("/api/ai/usage").json()["guest_limit_applies"]
        )

        reply = self.ask_chat("Calculate my profit.", client=self.client)
        self.assertEqual(reply.status_code, 200)
        self.assertTrue(reply.json()["authenticated"])
        self.assertFalse(reply.json()["guest_limit_applies"])
        self.assertEqual(reply.json()["claimed_guest_answers_used"], 0)
        self.assertTrue(reply.json()["deterministic_financial_context_used"])
        self.assertIn("Revenue: ₹12,000.00", reply.json()["reply"])
        self.assertIn(
            "Operating profit before other unreported expenses: ₹5,000.00",
            reply.json()["reply"],
        )
        account_context = founder_context.load_founder_context(
            account_scope,
            "default",
            recent_limit=20,
            db_path=self.db_path,
        )
        self.assertIn(
            saved_finances,
            [item["content"] for item in account_context["recent_conversation"]],
        )
        self.assertIn(
            "Calculate my profit.",
            [item["content"] for item in account_context["recent_conversation"]],
        )
        self.assertEqual(
            founder_context.get_guest_answer_count(account_scope, self.db_path),
            0,
        )

        other_client = TestClient(main.app)
        try:
            other_register = other_client.post(
                "/api/auth/register",
                json={
                    "email": "another@example.in",
                    "password": "secure-other-password",
                },
            )
            self.assertEqual(other_register.status_code, 201)
            self.assertEqual(
                self.ask_chat("What business am I starting?", client=other_client).status_code,
                200,
            )
            other_context_payload = str(self.ollama_payloads[-1]["messages"])
            self.assertNotIn("Maya", other_context_payload)
            self.assertNotIn("handmade bags", other_context_payload)
        finally:
            other_client.close()

    def test_authenticated_chat_preserves_migrated_profile_conflicts(self):
        registered = self.client.post(
            "/api/auth/register",
            json={
                "email": "conflict-owner@example.in",
                "password": "secure-conflict-password",
            },
        )
        self.assertEqual(registered.status_code, 201)
        account_id = registered.json()["user"]["id"]
        account_scope = founder_context.account_session_id(account_id)
        founder_context.save_profile(
            account_scope,
            {"business_idea": "account-confirmed pickle business"},
            db_path=self.db_path,
        )

        guest_id = founder_context.session_key(founder_context.new_session_token())
        guest_business_idea = "stale guest tailoring business"
        founder_context.save_profile(
            guest_id,
            {"business_idea": guest_business_idea},
            db_path=self.db_path,
        )
        financial_history = (
            "I sell 50 jars per month at ₹120 per jar. Ingredients cost ₹35 per jar. "
            "Packaging costs ₹10 per jar. Monthly fixed expenses are ₹800."
        )
        founder_context.save_conversation(
            guest_id,
            "default",
            [{"role": "user", "content": financial_history}],
            financial_history,
            db_path=self.db_path,
        )
        founder_context.claim_guest_session(guest_id, account_id, self.db_path)

        stale_profile = {"business_idea": guest_business_idea}
        ordinary = self.ask_chat(
            "What should I do next?",
            stale_profile,
            self.client,
        )
        self.assertEqual(ordinary.status_code, 200)
        context_message = self.ollama_payloads[-1]["messages"][1]["content"]
        context_json = context_message.split(
            "RELEVANT FOUNDER AND RETRIEVED CONTEXT (JSON):\n",
            1,
        )[1].split("\nBACKEND-APPROVED SCHEME RECOMMENDATIONS:", 1)[0]
        context_payload = json.loads(context_json)
        self.assertEqual(
            context_payload["founder_profile"]["business_idea"]["value"],
            "account-confirmed pickle business",
        )
        self.assertEqual(
            context_payload["founder_fact_conflicts"][0]["guest_value"],
            guest_business_idea,
        )
        prompt = str(self.ollama_payloads[-1]["messages"])
        self.assertIn("unresolved historical values", prompt)

        financial = self.ask_chat(
            "Calculate my revenue, total costs, operating profit, profit margin and break-even orders.",
            stale_profile,
            self.client,
        )
        self.assertEqual(financial.status_code, 200)
        self.assertTrue(financial.json()["deterministic_financial_context_used"])
        for expected in (
            "Revenue: ₹6,000.00",
            "Known total costs: ₹3,050.00",
            "Operating profit: ₹2,950.00",
        ):
            self.assertIn(expected, financial.json()["reply"])

        context = founder_context.load_founder_context(
            account_scope,
            "default",
            recent_limit=20,
            db_path=self.db_path,
        )
        self.assertEqual(
            context["facts"]["business_idea"]["value"],
            "account-confirmed pickle business",
        )
        self.assertEqual(len(context["fact_conflicts"]), 1)
        self.assertEqual(
            context["fact_conflicts"][0]["guest_value"],
            guest_business_idea,
        )
        self.assertIsNone(context["fact_conflicts"][0].get("resolved_at"))

    def test_large_scheme_evidence_is_bounded_and_sent_once(self):
        matches = [
            {
                "scheme": {"scheme_name": f"Scheme {index}"},
                "eligibility_classification": "potentially_relevant_eligibility_unverified",
                "recommendation_suitable": True,
                "evidence": [
                    {"passage": f"P{index}{part} " + "x" * 2500, "page_number": part}
                    for part in range(3)
                ],
            }
            for index in range(3)
        ]
        package = {
            "scheme_evidence": matches,
            "supported_scheme_recommendations": matches,
            "intents": ["government_schemes"],
        }
        compact = main.compact_scheme_prompt_context(package)
        text = json.dumps(compact)
        self.assertLess(len(text), 8000)
        self.assertEqual(text.count("P00 "), 1)
        self.assertEqual(
            compact["supported_scheme_recommendations"],
            ["Scheme 0", "Scheme 1", "Scheme 2"],
        )
        self.assertEqual(compact["scheme_evidence"][2]["evidence"][1]["page_number"], 1)
        self.assertGreater(len(matches[0]["evidence"][0]["passage"]), 2500)

    def test_final_api_rejects_unapproved_scheme_recommendation(self):
        mock_matches = [{
            "scheme": {
                "scheme_name": "Startup India",
                "ministry": None,
                "application_status": "historical_reference",
                "application_url": None,
                "official_source_url": None,
            },
            "eligibility_classification": "insufficient_information",
            "recommendation_suitable": False,
            "relevance_score": 0.81,
            "source_records": [],
            "evidence": [],
        }]
        self.ollama_content = "Recommend Startup India for this founder."
        with patch.object(main, "detect_intents", return_value=["government_schemes"]), \
             patch.object(main, "get_index_status", return_value={
                 "indexed_documents": 1,
                 "collection": "central_government_schemes_v2",
                 "embedding_model": "bge-m3:latest",
                 "embedding_model_digest": "test-digest",
             }), \
             patch.object(main, "match_schemes", return_value=mock_matches):
            response = self.client.post("/api/ai/chat", json={
                "messages": [{"role": "user", "content": "What scheme should I use?"}],
                "user_question": "What scheme should I use?",
                "founder_profile": {
                    "location": "Patna",
                    "industry": "tailoring",
                    "business_stage": "idea",
                    "budget": "8000",
                },
            })
        self.assertEqual(response.status_code, 200)
        reply = response.json()["reply"]
        self.assertIn("could not confirm a matching government scheme", reply)
        self.assertEqual(response.json()["approved_scheme_recommendations"], [])

    def test_final_api_rejects_malformed_url_and_stale_status(self):
        approved_match = {
            "scheme": {
                "scheme_name": "Example Support Scheme",
                "ministry": "Example Ministry",
                "application_status": "historical_reference",
                "application_url": "https://example.gov.in/apply",
                "official_source_url": None,
            },
            "eligibility_classification": "potentially_relevant_eligibility_unverified",
            "recommendation_suitable": True,
            "relevance_score": 0.80,
            "source_records": [{"source_document": "example.pdf", "source_page_numbers": [1]}],
            "evidence": [{"source_document": "example.pdf", "page_number": 1, "passage": "Eligibility evidence"}],
        }
        self.ollama_content = (
            "Applications are currently open as of October 26, 2023. "
            "Apply at https://udyamregistration.gov.in/wrong{{link}}"
        )
        with patch.object(main, "detect_intents", return_value=["government_schemes"]), \
             patch.object(main, "get_index_status", return_value={
                 "indexed_documents": 1,
                 "collection": "central_government_schemes_v2",
                 "embedding_model": "bge-m3:latest",
                 "embedding_model_digest": "test-digest",
             }), \
             patch.object(main, "match_schemes", return_value=[approved_match]):
            response = self.client.post("/api/ai/chat", json={
                "messages": [{"role": "user", "content": "Are applications open?"}],
                "user_question": "Are applications open?",
            })
        self.assertEqual(response.status_code, 200)
        reply = response.json()["reply"]
        self.assertIn("could not confirm a matching government scheme", reply)
        self.assertNotIn("October 26, 2023", reply)
        self.assertNotIn("udyamregistration.gov.in", reply)

    def test_ai_chat_replaces_wrong_financial_answer_with_backend_results(self):
        self.ollama_content = (
            "[Founder-provided] Contribution is ₹4,000 and operating profit is ₹3,500. "
            "The contribution margin is ₹3,500."
        )
        response = self.client.post("/api/ai/chat", json={
            "messages": [{
                "role": "user",
                "content": (
                    "I receive 10 orders at ₹1,200 each. I pay ₹800 per order to a tailor "
                    "and spend ₹50 transport per order. My fixed costs are ₹500. "
                    "Calculate my financial performance."
                ),
            }],
            "user_question": (
                "I receive 10 orders at ₹1,200 each. I pay ₹800 per order to a tailor "
                "and spend ₹50 transport per order. My fixed costs are ₹500. "
                "Calculate my financial performance."
            ),
        })
        self.assertEqual(response.status_code, 200)
        reply = response.json()["reply"]
        self.assertIn("₹12,000", reply)
        self.assertIn("₹8,500", reply)
        self.assertIn("₹3,500", reply)
        self.assertIn("₹3,000", reply)
        self.assertIn("29.17%", reply)
        self.assertIn("Break-even orders: 2", reply)
        self.assertIn("**Inputs [Founder-provided]**", reply)
        self.assertIn("**Results [Calculated]**", reply)
        self.assertIn("Contribution margin: 29.17%", reply)
        self.assertIn("Orders: 10\n", reply)
        self.assertIn("Selling price per order: ₹1,200.00\n", reply)
        self.assertIn("Tailor payment per order: ₹800.00\n", reply)
        self.assertIn("Transport per order: ₹50.00\n", reply)
        self.assertIn("Fixed costs: ₹500.00\n", reply)
        self.assertEqual(reply.count("[Founder-provided]"), 1)
        self.assertEqual(reply.count("[Calculated]"), 1)
        self.assertLess(reply.index("Is fabric included"), reply.index("**Inputs"))
        self.assertNotIn("Contribution margin: ₹3,500", reply)
        self.assertNotIn("₹3,500 [Estimate]", reply)
        self.assertNotIn("[Founder-provided] Contribution", reply)

    def test_ai_chat_uses_conversation_instead_of_legacy_calculator_payload(self):
        self.ollama_content = (
            "Contribution is ₹400 per order, total contribution is ₹4,000, "
            "operating profit is ₹3,500, and contribution margin is ₹4,000."
        )
        question = (
            "Calculate my financial performance:\n"
            "Orders: 10\n"
            "Selling price per order: ₹1,200\n"
            "Labour cost per order: ₹800\n"
            "Transport cost per order: ₹50\n"
            "Fixed monthly expenses: ₹500"
        )
        response = self.client.post("/api/ai/chat", json={
            "messages": [{"role": "user", "content": question}],
            "user_question": question,
            "financial_inputs": {
                "profitLoss": {
                    "unitsSold": "1",
                    "sellingPrice": "999",
                    "costPerUnit": "1",
                    "other": "0",
                },
            },
        })

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["deterministic_financial_context_used"])
        reply = payload["reply"]
        for expected_line in (
            "Orders: 10\n",
            "Selling price per order: ₹1,200.00\n",
            "Tailor payment per order: ₹800.00\n",
            "Transport per order: ₹50.00\n",
            "Fixed costs: ₹500.00\n",
            "Revenue: ₹12,000.00\n",
            "Tailor payments: ₹8,000.00\n",
            "Transport: ₹500.00\n",
            "Total variable costs: ₹8,500.00\n",
            "Contribution per order: ₹350.00\n",
            "Total contribution: ₹3,500.00\n",
            "Operating profit: ₹3,000.00\n",
            "Contribution margin: 29.17%\n",
            "Break-even orders: 2",
        ):
            self.assertIn(expected_line, reply)
        self.assertIn("**Inputs [Founder-provided]**", reply)
        self.assertIn("**Results [Calculated]**", reply)
        self.assertEqual(reply.count("[Founder-provided]"), 1)
        self.assertEqual(reply.count("[Calculated]"), 1)
        self.assertNotIn("Contribution per order: ₹400", reply)
        self.assertNotIn("Total contribution: ₹4,000", reply)
        self.assertNotIn("Contribution margin: ₹4,000", reply)

    def test_ai_chat_generic_calculation_followup_uses_prior_conversation_finances(self):
        self.ollama_content = "I’ve noted your figures."
        earlier_sales = "I sell 20 handmade bags every month for ₹600 each."
        earlier_costs = (
            "Material costs ₹180 per bag, labour is ₹70 per bag and rent is ₹2,000 monthly."
        )
        question = "Can you calculate this now?"
        response = self.client.post("/api/ai/chat", json={
            "messages": [
                {"role": "user", "content": earlier_sales},
                {"role": "assistant", "content": "I’ve noted your sales details."},
                {"role": "user", "content": earlier_costs},
                {"role": "assistant", "content": "I’ve noted your cost details."},
                {"role": "user", "content": question},
            ],
            "user_question": question,
            "financial_context_text": f"{earlier_sales}\n{earlier_costs}",
        })

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["deterministic_financial_context_used"])
        self.assertIn("Revenue: ₹12,000.00", payload["reply"])
        self.assertIn("Variable costs: ₹5,000.00", payload["reply"])
        self.assertIn(
            "Operating profit before other unreported expenses: ₹5,000.00",
            payload["reply"],
        )
        self.assertIn("Break-even orders: 6", payload["reply"])

    def test_ai_chat_new_business_does_not_conflict_with_previous_business_figures(self):
        self.ollama_content = "I’ve noted your figures."
        prior_messages = [
            "Orders: 10. Original selling price per order: ₹1,200. "
            "Original variable cost per order: ₹850.",
            "Actually, my updated selling price per order is ₹1,300 and updated total "
            "variable cost per order is ₹950.",
            "Compare my earlier selling price and cost with the updated figures.",
            "I am starting a home-based tailoring business in Patna.",
        ]
        question = (
            "I am starting a small homemade pickle business in Patna. "
            "I expect to sell 50 jars per month at ₹120 per jar. "
            "Ingredients cost ₹35 per jar. Packaging costs ₹10 per jar. "
            "Monthly fixed expenses are ₹800. Calculate my financial projections."
        )
        response = self.client.post("/api/ai/chat", json={
            "messages": [
                *[{"role": "user", "content": message} for message in prior_messages],
                {"role": "user", "content": question},
            ],
            "user_question": question,
            "financial_context_text": "\n".join(prior_messages),
            "founder_profile": {
                "industry": "textile_and_tailoring",
                "business_idea": "home-based tailoring",
            },
        })

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["deterministic_financial_context_used"])
        self.assertNotIn("conflicting sales quantity", payload["reply"])
        self.assertIn("Contribution per order: ₹75.00", payload["reply"])
        self.assertIn("Revenue: ₹6,000.00", payload["reply"])
        self.assertIn("Variable costs: ₹2,250.00", payload["reply"])
        self.assertIn("Operating profit: ₹2,950.00", payload["reply"])
        self.assertIn("Break-even orders: 11", payload["reply"])
        self.assertIn("Break-even revenue: ₹1,320.00", payload["reply"])

    def test_ai_chat_uses_gemma_interpretation_and_backend_owned_figures(self):
        question = (
            "I receive 10 orders at ₹1,200 each. I pay ₹800 per order to a tailor "
            "and spend ₹50 transport per order. My fixed costs are ₹500. "
            "Calculate my financial performance."
        )
        self.ollama_content = (
            "Based on the costs you shared, the orders show a positive operating result so far."
        )
        captured = {}

        def capture_ollama(*_args, **kwargs):
            captured["messages"] = kwargs["json"]["messages"]
            return MockOllamaResponse(self.ollama_content)

        with patch("backend.main.requests.post", side_effect=capture_ollama):
            response = self.client.post("/api/ai/chat", json={
                "messages": [{"role": "user", "content": question}],
                "user_question": question,
                "founder_profile": {
                    "industry": "tailoring",
                    "business_stage": "operating",
                    "location": "Patna",
                },
            })

        self.assertEqual(response.status_code, 200)
        prompt = "\n".join(message["content"] for message in captured["messages"])
        self.assertIn('"total_variable_cost": 8500.0', prompt)
        self.assertIn("Do not recalculate", prompt)
        reply = response.json()["reply"]
        self.assertTrue(reply.startswith(self.ollama_content))
        self.assertIn("Fabric or other material costs were not provided separately", reply)
        self.assertIn("track actual material, rework and payment costs", reply)
        self.assertIn("Is fabric included in the ₹800 tailor payment", reply)
        self.assertIn("**Results [Calculated]**", reply)
        self.assertIn("Total contribution: ₹3,500.00", reply)
        self.assertIn("Contribution margin: 29.17%", reply)

    def test_ai_chat_returns_deterministic_explanation_when_gemma_fails(self):
        self.ollama_error = requests.ConnectionError("Ollama unavailable")
        question = (
            "I receive 10 orders at ₹1,200 each. I pay ₹800 per order to a tailor "
            "and spend ₹50 transport per order. My fixed costs are ₹500. "
            "Calculate my financial performance."
        )
        response = self.client.post("/api/ai/chat", json={
            "messages": [{"role": "user", "content": question}],
            "user_question": question,
        })

        self.assertEqual(response.status_code, 200)
        reply = response.json()["reply"]
        self.assertIn("positive operating result so far", reply)
        self.assertIn("**Inputs [Founder-provided]**", reply)
        self.assertIn("**Results [Calculated]**", reply)
        self.assertIn("Total variable costs: ₹8,500.00", reply)
        self.assertIn("Contribution margin: 29.17%", reply)
        self.assertIn("Is fabric included", reply)

    def test_ai_chat_keeps_hindi_explanation_and_deterministic_figures(self):
        question = (
            "कृपया मेरा लाभ बताइए:\n"
            "Orders: 10\n"
            "Selling price per order: ₹1,200\n"
            "Labour cost per order: ₹800\n"
            "Transport cost per order: ₹50\n"
            "Fixed monthly expenses: ₹500"
        )
        self.ollama_content = "आपके बताए खर्चों पर अभी कारोबार में सकारात्मक परिचालन परिणाम दिखता है।"
        response = self.client.post("/api/ai/chat", json={
            "messages": [{"role": "user", "content": question}],
            "user_question": question,
        })
        self.assertEqual(response.status_code, 200)
        reply = response.json()["reply"]
        self.assertIn(self.ollama_content, reply)
        self.assertIn("**आपके दिए इनपुट [Founder-provided]**", reply)
        self.assertIn("**परिणाम [Calculated]**", reply)
        self.assertIn("राजस्व: ₹12,000.00\n", reply)
        self.assertIn("ऑर्डर: 10\n", reply)
        self.assertEqual(reply.count("[Founder-provided]"), 1)
        self.assertEqual(reply.count("[Calculated]"), 1)
        self.assertIn("योगदान मार्जिन: 29.17%", reply)

    def test_comparison_repeatedly_uses_founder_history_without_inventing_values(self):
        question = "Compare my earlier selling price and cost with the updated figures."
        self.ollama_content = "The earlier selling price was ₹1,000 and cost was ₹750."
        request = {
            "messages": [
                {"role": "user", "content": (
                    "I completed 10 orders. My selling price was ₹1,200 per order "
                    "and my total variable cost was ₹850 per order."
                )},
                {"role": "user", "content": (
                    "Actually, my selling price is now ₹1,300 per order and "
                    "my total variable cost is ₹950 per order."
                )},
                {"role": "user", "content": question},
            ],
            "user_question": question,
        }
        replies = []
        for _ in range(2):
            response = self.client.post("/api/ai/chat", json=request)
            self.assertEqual(response.status_code, 200)
            replies.append(response.json()["reply"])
        self.assertEqual(replies[0], replies[1])
        self.assertIn("Earlier selling price: ₹1,200.00", replies[0])
        self.assertIn("Earlier cost per order: ₹850.00", replies[0])
        self.assertIn("Earlier profit per order: ₹350.00", replies[0])
        self.assertIn("Earlier profit margin: 29.17%", replies[0])
        self.assertIn("Updated profit margin: 26.92%", replies[0])
        self.assertNotIn("₹1,000", replies[0])
        self.assertNotIn("₹750", replies[0])

    def test_price_and_total_cost_update_does_not_report_cost_as_selling_price(self):
        question = (
            "What was my profit and margin? I completed 10 orders. My selling price per order "
            "is ₹1,300, total cost per order is ₹950 and fixed monthly costs are ₹500."
        )
        self.ollama_content = "I have recorded your updated figures."
        response = self.client.post("/api/ai/chat", json={
            "messages": [{"role": "user", "content": question}],
            "user_question": question,
        })
        self.assertEqual(response.status_code, 200)
        reply = response.json()["reply"]
        self.assertNotIn("Selling price calculation", reply)
        self.assertIn("Selling price per order: ₹1,300.00", reply)
        self.assertIn("Total cost per order: ₹950.00", reply)
        self.assertIn("Profit per order: ₹350.00", reply)
        self.assertIn("Profit margin per order: 26.92%", reply)

    def test_ai_chat_calculates_profitability_from_conversation_over_stale_calculator_values(self):
        question = (
            "I want to complete 10 tailoring orders. Selling price is ₹1,300 per order, "
            "total variable cost is ₹950 per order and fixed monthly expenses are ₹500. "
            "Is this profitable?"
        )
        self.ollama_content = (
            "The positive result suggests checking that every variable expense is included "
            "before increasing order volume."
        )
        response = self.client.post("/api/ai/chat", json={
            "messages": [{"role": "user", "content": question}],
            "user_question": question,
        })
        self.assertEqual(response.status_code, 200)
        reply = response.json()["reply"]
        for expected in (
            "Revenue: ₹13,000.00",
            "Variable costs: ₹9,500.00",
            "Contribution: ₹3,500.00",
            "Contribution per order: ₹350.00",
            "Contribution margin: 26.92%",
            "Operating expenses: ₹500.00",
            "Operating profit: ₹3,000.00",
            "Operating profit margin: 23.08%",
            "Break-even orders: 2",
            "Break-even revenue: ₹2,600.00",
        ):
            self.assertIn(expected, reply)
        self.assertIn("The positive result suggests checking", reply)
        self.assertNotIn("customer acquisition cost", reply)

    def test_ai_chat_labelled_per_order_cost_does_not_replace_order_count(self):
        question = (
            "Orders: 10\n"
            "Selling price per order: ₹1,300\n"
            "Total variable cost per order: ₹950\n"
            "Fixed costs: ₹500\n"
            "Is this profitable?"
        )
        self.ollama_content = "The contribution supports reviewing your true operating costs."
        response = self.client.post("/api/ai/chat", json={
            "messages": [{"role": "user", "content": question}],
            "user_question": question,
        })
        self.assertEqual(response.status_code, 200)
        reply = response.json()["reply"]
        self.assertIn("Revenue: ₹13,000.00", reply)
        self.assertIn("Variable costs: ₹9,500.00", reply)
        self.assertIn("Operating profit: ₹3,000.00", reply)
        self.assertIn("Break-even revenue: ₹2,600.00", reply)

    def test_ai_chat_extracts_natural_order_and_charge_phrasing(self):
        question = (
            "I have 10 orders this month. I charge ₹1,300 per order, "
            "variable cost per order is ₹950 and fixed monthly expenses are ₹500. "
            "Is this profitable?"
        )
        self.ollama_content = "The contribution supports careful growth planning."
        response = self.client.post("/api/ai/chat", json={
            "messages": [{"role": "user", "content": question}],
            "user_question": question,
        })
        self.assertEqual(response.status_code, 200)
        reply = response.json()["reply"]
        self.assertNotIn("Calculated result unavailable", reply)
        self.assertIn("Revenue: ₹13,000.00", reply)
        self.assertIn("Operating profit: ₹3,000.00", reply)
        self.assertIn("Break-even revenue: ₹2,600.00", reply)

    def test_ai_chat_uses_latest_founder_history_when_financial_inputs_are_absent(self):
        question = "Is my business profitable?"
        self.ollama_content = "The current figures support careful growth planning."
        response = self.client.post("/api/ai/chat", json={
            "messages": [
                {"role": "user", "content": (
                    "I sell 10 orders for ₹1,200 each. The variable cost is ₹850 per order "
                    "and fixed monthly costs are ₹500."
                )},
                {"role": "user", "content": question},
            ],
            "user_question": question,
        })
        self.assertEqual(response.status_code, 200)
        reply = response.json()["reply"]
        self.assertNotIn("Calculated result unavailable", reply)
        self.assertIn("Revenue: ₹12,000.00", reply)
        self.assertIn("Operating profit: ₹3,000.00", reply)
        self.assertIn("Break-even revenue: ₹2,400.00", reply)

    def test_ai_chat_extracts_finances_from_prior_founder_message(self):
        founder_message = (
            "I run a home-based tailoring business in Patna. I completed 10 orders this month. "
            "My selling price is ₹1,200 per order. I pay the tailor ₹800 per order and "
            "transport costs ₹50 per order. My fixed monthly expenses are ₹500. I have not "
            "separately calculated fabric and other material costs yet. My starting budget is "
            "₹8,000, and I want to keep ₹4,000 as savings."
        )
        question = "Calculate my profit and break-even from those figures."
        self.ollama_content = "I calculate 0.59 break-even orders using fixed costs divided by variable costs."
        response = self.client.post("/api/ai/chat", json={
            "messages": [
                {"role": "user", "content": founder_message},
                {"role": "assistant", "content": "I have noted your business details."},
                {"role": "user", "content": question},
            ],
            "user_question": question,
        })

        self.assertEqual(response.status_code, 200)
        reply = response.json()["reply"]
        self.assertNotIn("Calculated result unavailable", reply)
        for expected in (
            "Orders: 10",
            "Selling price per order: ₹1,200.00",
            "Tailor payment per order: ₹800.00",
            "Transport per order: ₹50.00",
            "Fixed costs: ₹500.00",
            "Revenue: ₹12,000.00",
            "Total variable costs: ₹8,500.00",
            "Contribution per order: ₹350.00",
            "Operating profit: ₹3,000.00",
            "Contribution margin: 29.17%",
            "Break-even orders: 2",
        ):
            self.assertIn(expected, reply)

    def test_structured_context_prevents_ai_and_calculator_input_mismatch(self):
        question = "Calculate my current profit and break-even."
        response = self.client.post("/api/ai/chat", json={
            "messages": [
                {"role": "user", "content": (
                    "I completed 10 orders. Selling price ₹1,200 per order. "
                    "Tailor payment ₹800 per order. Transport ₹50 per order. "
                    "Fixed monthly costs ₹500."
                )},
                {"role": "user", "content": question},
            ],
            "user_question": question,
        })
        self.assertEqual(response.status_code, 200)
        reply = response.json()["reply"]
        self.assertNotIn("Calculated result unavailable", reply)
        for expected in (
            "Selling price per order: ₹1,200.00",
            "Transport per order: ₹50.00",
            "Revenue: ₹12,000.00",
            "Total variable costs: ₹8,500.00",
            "Contribution per order: ₹350.00",
            "Contribution margin: 29.17%",
            "Operating profit: ₹3,000.00",
            "Break-even orders: 2",
        ):
            self.assertIn(expected, reply)

    def test_general_advice_remains_available_without_scheme_evidence(self):
        self.ollama_content = "Use made-to-order orders and verify local sewing-machine prices."
        with patch.object(main, "detect_intents", return_value=["government_schemes"]), \
             patch.object(main, "get_index_status", return_value={
                 "indexed_documents": 1,
                 "collection": "central_government_schemes_v2",
                 "embedding_model": "bge-m3:latest",
                 "embedding_model_digest": "test-digest",
             }), \
             patch.object(main, "match_schemes", return_value=[]):
            response = self.client.post("/api/ai/chat", json={
                "messages": [{"role": "user", "content": "I want to start tailoring. Suggest a plan."}],
                "user_question": "I want to start tailoring. Suggest a plan.",
            })
        self.assertEqual(response.status_code, 200)
        self.assertIn("made-to-order", response.json()["reply"])
        self.assertEqual(response.json()["scheme_evidence_count"], 0)

    def test_dashboard_explains_both_saved_records_and_ignores_model_figures(self):
        record = (
            'sellingPrice (26 Dec 2026, 5:04 pm): {{"inputs":{{"costPerUnit":"{0}","currentPrice":"","method":"markup",'
            '"markup":"30","targetMargin":""}},"results":{{"valid":true,"method":"markup","costPerUnit":{0},'
            '"sellingPrice":{1},"profitPerUnit":{2},"markupPercent":30,"marginPercent":23.08}}}}'
        )
        question = (
            "Please explain these exact saved Selling Price calculation records as per-unit projections, not actual "
            "revenue or profit. Use only the record summary below. Do not assume a product category or ask for units "
            "sold. Record summary: " + record.format(13000, 16900, 3900) + "\n" + record.format(10000, 13000, 3000)
        )
        self.ollama_content = "Record 1 costs ₹10,000 and sells for ₹13,000. How many units did you sell?"
        reply = self.ask_chat(question).json()["reply"]
        first, rest = reply.split("**Record 2**")
        second = rest.split("**Comparison**")[0]
        for value in ("₹13,000", "₹16,900", "₹3,900"):
            self.assertIn(value, first)
        for value in ("₹10,000", "₹13,000", "₹3,000"):
            self.assertIn(value, second)
        self.assertNotIn("₹10,000", first)
        self.assertNotIn("₹16,900", second)
        self.assertNotIn("How many units", reply)

    def dashboard_message(self, *records, other_records=""):
        line = (
            'sellingPrice (26 Dec 2026, 5:04 pm): {{"inputs":{{"costPerUnit":"{0}","currentPrice":"","method":"markup",'
            '"markup":"30","targetMargin":""}},"results":{{"valid":true,"method":"markup","costPerUnit":{0},'
            '"sellingPrice":{1},"profitPerUnit":{2},"markupPercent":30,"marginPercent":23.08}}}}'
        )
        return (
            "Please explain these exact saved Selling Price calculation records as per-unit projections. "
            "Record summary: " + other_records + "\n".join(line.format(*record) for record in records)
        )

    def test_long_dashboard_message_is_not_reported_as_shortened(self):
        other = "".join(
            f'cashFlow (1 Jan 2027, 5:0{i} pm): {{"inputs":{{"openingCash":"77777","notes":"{"x" * 900}"}},'
            '"results":{"valid":true,"closingCash":77777}}\n' for i in range(8)
        )
        question = self.dashboard_message((13000, 16900, 3900), (10000, 13000, 3000), other_records=other)
        sent = len(self.ollama_payloads)
        reply = self.ask_chat(question).json()["reply"]
        # Gemma's copy really was shortened, but the records were read in full.
        self.assertIn("omitted", self.ollama_payloads[sent]["messages"][-1]["content"])
        self.assertNotRegex(reply, r"very long|shorter message|incomplete")
        for value in ("₹16,900", "₹3,900", "₹13,000", "₹3,000", "**Record 2**", "**Comparison**"):
            self.assertIn(value, reply)
        self.assertNotIn("77,777", reply)
        self.assertNotIn("₹0", reply)

    def test_only_a_record_that_really_arrived_incomplete_is_reported(self):
        whole = self.dashboard_message((13000, 16900, 3900), (10000, 13000, 3000))
        reply = self.ask_chat(whole[:-60]).json()["reply"]
        self.assertIn("1 Selling Price record arrived incomplete", reply)
        self.assertIn("₹16,900", reply)
        self.assertNotIn("**Record 2**", reply)
        # A message over the 12,000 character limit loses its last record: that is a real gap too.
        filler = 'cashFlow (1 Jan 2027, 5:02 pm): {"notes":"' + "x" * 11300 + '"}\n'
        long_message = self.dashboard_message((13000, 16900, 3900), (10000, 13000, 3000), other_records=filler)
        self.assertGreater(len(long_message), 12000)
        reply = self.ask_chat(long_message).json()["reply"]
        self.assertIn("1 Selling Price record arrived incomplete", reply)

    def test_new_food_business_answer_gets_safety_and_missing_figures_notes(self):
        self.ollama_content = "1. **Ask buyers:** Talk to ten people.\n\n2. **Quotes:** Spend ₹4,000. Ask two suppliers."
        reply = self.ask_chat(
            "My starting budget is ₹10,000. I want to start a homemade pickle business. Suggest two first steps."
        ).json()["reply"]
        self.assertIn("**2. Quotes:** Ask two suppliers.", reply)
        self.assertNotIn("4,000", reply)
        for text in ("official FSSAI website", "food-grade", "Still needed before any cost or profit projection"):
            self.assertEqual(reply.count(text), 1, text)
        self.ollama_content = "Use a label with your name."
        self.assertNotIn("FSSAI", self.ask_chat("How should I label my pickle jars?").json()["reply"])
        self.assertNotIn("FSSAI", self.ask_chat("I want to start a tailoring business. Where do I begin?").json()["reply"])

    def test_idea_evaluation_gets_its_sections_and_a_checked_four_week_plan(self):
        self.ollama_content = (
            "**Potential customers:**\nFamilies who eat pickle.\n**Checking demand:**\nAsk a few people.\n"
            "**Operations:**\nStart with 20-30 jars per batch.\n**Costs:**\nGet quotes.\n**Risks:**\nSpoilage.\n"
            "**Food safety and compliance:**\nFSSAI registration involves an inspection.\n"
            "**Your first 30 days:**\n1. Week 1-2: Register with FSSAI."
        )
        question = (
            "I am planning to start a homemade mango and lemon pickle business in Jaipur with a budget of ₹10,000. "
            "Help me evaluate this business idea, with first steps for the first 30 days."
        )
        reply = self.ask_chat(question).json()["reply"]
        sent = self.ollama_payloads[-1]["messages"][-1]["content"]
        self.assertTrue(sent.startswith(question))
        self.assertIn("**Week 4:**", sent)
        self.assertNotIn("20-30", reply)
        self.assertNotIn("involves an inspection", reply)
        self.assertEqual(re.findall(r"^\*\*Week (\d):\*\*", reply, re.M), ["1", "2", "3", "4"])
        # The assessment covers these itself, so the general notes are not added again.
        self.assertNotIn("Still needed before any cost", reply)
        self.assertNotIn("Before you sell food:", reply)

    def test_start_question_reaches_gemma_with_its_outline_and_others_do_not(self):
        question = "I want to start a homemade pickle business. Suggest three first steps."
        self.ask_chat(question)
        sent = self.ollama_payloads[-1]["messages"][-1]
        self.assertEqual(sent["role"], "user")
        self.assertTrue(sent["content"].startswith(question))
        self.assertIn("potential customers", sent["content"])
        self.ask_chat("How should I label my pickle jars?")
        self.assertEqual(self.ollama_payloads[-1]["messages"][-1]["content"], "How should I label my pickle jars?")

    def test_spoken_hindi_question_gets_hindi_rules_and_one_hindi_retry(self):
        question = (
            "main Jaipur mein 10000 ke budget se achar ka vyavsay shuru karna chahti hun mujhe teen kadam bataiye "
            "jawab Hindi mein dijiye"
        )
        sent = len(self.ollama_payloads)
        self.ollama_content = "Here are three steps. Ingredients cost about ₹3,000."
        reply = self.ask_chat(question).json()["reply"]
        payloads = self.ollama_payloads[sent:]
        self.assertEqual(len(payloads), 2)
        rules = payloads[1]["messages"][-3]["content"]
        self.assertIn("Hindi in Devanagari", rules)
        self.assertIn("exactly 3 numbered points", rules)
        self.assertIn("completely in Hindi", payloads[1]["messages"][-2]["content"])
        self.assertNotIn("3,000", reply)

    def test_business_advice_with_founder_budget_is_not_replaced_by_financial_guard(self):
        question = (
            "I want to start a homemade mango pickle business from home in Jaipur, Rajasthan. "
            "I am a first-time entrepreneur with a budget of ₹10,000. Help me understand how "
            "to start, what I should do first, and what important costs I need to consider."
        )
        self.ollama_content = (
            "Begin by checking the recipe and packaging with likely customers before scaling. "
            "Keep the founder-provided ₹10,000 as a spending cap and verify each cost before buying."
        )
        response = self.ask_chat(question)
        self.assertEqual(response.status_code, 200)
        reply = response.json()["reply"]
        self.assertIn("checking the recipe", reply)
        self.assertIn("₹10,000", reply)
        self.assertNotIn("No deterministic calculation result is available", reply)

    def test_mixed_startup_advice_and_incomplete_break_even_keeps_advice(self):
        question = (
            "I want to start a homemade mango pickle business in Jaipur with ₹10,000. "
            "Help me start and calculate break-even."
        )
        self.ollama_content = (
            "First, ask potential customers about their current pickle options and test a small batch."
        )
        response = self.ask_chat(question)
        self.assertEqual(response.status_code, 200)
        reply = response.json()["reply"]
        self.assertIn("ask potential customers", reply)
        self.assertIn("Calculated result unavailable", reply)
        self.assertIn("please provide or confirm:", reply)

    def test_explicit_second_business_gets_separate_context(self):
        profile = {
            "name": "Founder",
            "preferred_language": "en",
            "location": "Patna",
            "industry": "tailoring",
            "business_idea": "custom dresses",
            "budget": "8000",
        }
        with patch.object(main, "get_active_business_id", return_value="default"):
            business_id, scoped_profile = main._resolve_business_context(
                "session-a",
                "default",
                "I am starting a new food processing business.",
                profile,
            )
        self.assertEqual(business_id, "topic:food_processing")
        self.assertNotIn("industry", scoped_profile)
        self.assertEqual(scoped_profile["location"], "Patna")
        self.assertEqual(scoped_profile["budget"], "8000")

        with patch.object(
            main,
            "get_active_business_id",
            return_value="topic:food_processing",
        ):
            active_id, active_profile = main._resolve_business_context(
                "session-a",
                "default",
                "How can I find more customers?",
                profile,
            )
        self.assertEqual(active_id, "topic:food_processing")
        self.assertNotIn("business_idea", active_profile)


    # The answer must have room inside Gemma's 8,192-token window.
    def long_history(self):
        return [
            {"role": role, "content": f"{role} message {index}: tailoring orders. " * 60}
            for index in range(6)
            for role in ("user", "assistant")
        ]

    def scheme_matches(self):
        return [
            {
                "scheme": {"scheme_name": f"Scheme {index}", "ministry": "Ministry"},
                "eligibility_classification": "potentially_relevant",
                "relevance_score": 0.8,
                "evidence": [
                    {"document_name": f"doc{index}.pdf", "page_number": page,
                     "passage": "Support for small food processing units. " * 60}
                    for page in range(1, 5)
                ],
            }
            for index in range(3)
        ]

    def post_chat(self, question, history=None, **extra):
        return self.client.post("/api/ai/chat", json={
            "messages": [*(history or []), {"role": "user", "content": question}],
            **extra,
        })

    def prompt_tokens(self, index=-1):
        return main.estimate_prompt_tokens(self.ollama_payloads[index]["messages"])

    def scripted(self, *replies):
        replies = list(replies)

        def respond(*_args, **kwargs):
            self.ollama_payloads.append(json.loads(json.dumps(kwargs["json"])))
            content, reason = replies.pop(0)
            response = MockOllamaResponse(content)
            data = {**response.json(), "done": True, "done_reason": reason}
            response.json = lambda: data
            return response
        return patch("backend.main.requests.post", side_effect=respond)

    def test_large_scheme_and_history_context_leaves_room_for_the_answer(self):
        with patch.object(main, "match_schemes", return_value=self.scheme_matches()), \
                patch.object(main, "get_index_status", return_value={
                    "indexed_documents": 6, "collection": "c",
                    "embedding_model": "e", "embedding_model_digest": "d"}):
            response = self.post_chat(
                "Which government schemes can help my food processing business?",
                self.long_history(),
                founder_profile={key: "detail " * 140 for key in (
                    "skills", "equipment", "target_customers", "goal")},
            )
        self.assertEqual(response.status_code, 200)
        payload = self.ollama_payloads[-1]
        self.assertLessEqual(
            self.prompt_tokens() + 1500, main.CHAT_CONTEXT_TOKENS
        )
        context = payload["messages"][1]["content"]
        for index in range(3):
            self.assertIn(f"doc{index}.pdf", context)
        self.assertIn("BACKEND-APPROVED SCHEME RECOMMENDATIONS", context)
        self.assertIn("Do not recommend any scheme not in this approved list", context)
        self.assertEqual(payload["messages"][0]["content"], main.SYSTEM_PROMPT)

    def test_short_chat_prompt_is_not_trimmed(self):
        context = {"relevant_history": {
            "recent_conversation": [{"role": "user", "content": "I sell pickle."}],
            "extractive_summary": {"text": "Pickle business"}}}
        self.assertIs(main.fit_chat_context(context, lambda _package: True), context)
        self.assertEqual(self.post_chat("How can I find customers?").status_code, 200)
        self.assertEqual(
            self.ollama_payloads[-1]["messages"][-1]["content"], "How can I find customers?"
        )

    def test_trimming_removes_old_history_first_and_never_changes_the_original(self):
        context = {
            "founder_profile": {"budget": "50000"},
            "financial_results": {"results": {"profit": 10}},
            "business_intelligence": {"industry": "food"},
            "relevant_history": {
                "recent_conversation": [
                    {"role": "user", "content": f"m{index} " * 300} for index in range(6)],
                "extractive_summary": {"text": "old"}},
            "scheme_evidence": self.scheme_matches(),
        }
        original = json.dumps(context)
        calls = []
        first = main.fit_chat_context(context, lambda package: calls.append(1) or len(calls) > 1)
        self.assertIsNone(first["relevant_history"]["extractive_summary"])
        self.assertEqual(first["scheme_evidence"], context["scheme_evidence"])
        smallest = main.fit_chat_context(context, lambda _package: False)
        self.assertEqual(smallest["relevant_history"]["recent_conversation"], [])
        self.assertEqual(smallest["founder_profile"], {"budget": "50000"})
        self.assertEqual(smallest["financial_results"], {"results": {"profit": 10}})
        self.assertEqual(
            [match["scheme"]["scheme_name"] for match in smallest["scheme_evidence"]],
            ["Scheme 0", "Scheme 1", "Scheme 2"],
        )
        self.assertEqual(json.dumps(context), original)

    WILLING_QUESTION = (
        "How can I decide whether customers in Jaipur will be willing to pay my proposed price "
        "for homemade mango and lemon pickle?"
    )

    def test_own_price_question_sends_no_mandi_records(self):
        record = "AGMARKNET DATABASE RECORDS RETRIEVED: Mango, Alappuzha Market"
        with patch.object(main, "build_market_context", return_value=record):
            for question in ("How do I price my product?", self.WILLING_QUESTION):
                self.assertEqual(self.post_chat(question).status_code, 200)
                self.assertNotIn("Alappuzha", json.dumps(self.ollama_payloads[-1]["messages"]))
            # A real mandi question still gets the records, once.
            self.post_chat("What is the price of mango?")
            self.assertEqual(
                json.dumps(self.ollama_payloads[-1]["messages"]).count("Alappuzha"), 1
            )

    def test_pricing_explanation_never_runs_the_standalone_calculator(self):
        explanation = "**1. Cost per jar:** Divide the batch cost by the jars fit for sale."
        for question in (
            "How can I calculate the cost of making each jar of mango and lemon pickle and decide a "
            "suitable selling price? Explain the calculation process without assuming any costs, "
            "quantities or profit margins that I have not provided.",
            "How do I calculate the cost per jar?",
            "Explain how to set my selling price and the markup.",
        ):
            with self.subTest(question=question), self.scripted((explanation, "stop")):
                reply = self.post_chat(question).json()["reply"]
                self.assertIn("Divide the batch cost by the jars fit for sale.", reply)
                for unrelated in ("unavailable", "units sold", "verified calculation"):
                    self.assertNotIn(unrelated, reply)
                sent = json.dumps(self.ollama_payloads[-1]["messages"], ensure_ascii=False)
                self.assertIn("Markup and profit margin: they are not the same", sent)
                for formula in (
                    "= total batch cost ÷ number of saleable", "Markup % = (profit per",
                    "Profit margin % = (profit per", "÷ selling price) × 100",
                ):
                    self.assertEqual(reply.count(formula), 1, formula)
                self.assertNotIn('"profit_loss"', sent)

    def test_requests_for_a_result_still_use_the_calculator(self):
        with self.scripted(("Here it is.", "stop"), ("Here it is.", "stop")):
            missing = self.post_chat("Calculate my projected profit.").json()["reply"]
            self.assertIn("units sold, selling price, cost per unit", missing)
            worked = self.post_chat(
                "Calculate my profit. I sold 100 units, selling price is ₹100 and variable cost is ₹60."
            ).json()["reply"]
            self.assertIn("₹4,000", worked)

    def test_prompt_refused_as_too_long_is_retried_smaller(self):
        refused = main.requests.Response()
        refused.status_code = 400
        refused._content = (
            b'{"error":"the prompt is longer than the context length currently available to the model"}'
        )
        prompts = []

        def respond(*_args, **kwargs):
            prompts.append(json.loads(json.dumps(kwargs["json"]["messages"])))
            return refused if len(prompts) == 1 else MockOllamaResponse("Talk to buyers first.")
        with patch("backend.main.requests.post", side_effect=respond):
            with self.assertLogs("backend.main", "WARNING") as logs:
                response = self.post_chat("I sew blouses and want steady orders. " * 400)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Talk to buyers first.", response.json()["reply"])
        self.assertLess(
            main.estimate_prompt_tokens(prompts[1]), main.estimate_prompt_tokens(prompts[0]) * 0.8
        )
        self.assertIn("longer than the context", logs.output[0])

        # Any other refusal is still reported, without a second request.
        prompts.clear()
        refused._content = b'{"error":"invalid options"}'
        with patch("backend.main.requests.post", side_effect=lambda *_a, **k: prompts.append(1) or refused):
            self.assertEqual(self.post_chat("How can I find customers?").status_code, 502)
        self.assertEqual(len(prompts), 1)

    def test_very_long_question_is_shortened_openly(self):
        question = "START " + "I sew blouses and want steady orders. " * 300 + " END"
        response = self.post_chat(question)
        self.assertEqual(response.status_code, 200)
        sent = self.ollama_payloads[-1]["messages"][-1]["content"]
        self.assertTrue(sent.startswith("START") and sent.endswith("END"))
        self.assertIn("omitted", sent)
        self.assertLessEqual(self.prompt_tokens() + 1500, main.CHAT_CONTEXT_TOKENS)
        self.assertIn("your message was very long", response.json()["reply"])

    def test_long_hindi_question_leaves_room(self):
        response = self.post_chat("मैं घर से सिलाई का काम करती हूँ और ग्राहक बढ़ाना चाहती हूँ। " * 200)
        self.assertEqual(response.status_code, 200)
        self.assertLessEqual(self.prompt_tokens() + 1500, main.CHAT_CONTEXT_TOKENS)
        self.assertIn("आपका संदेश बहुत लंबा था", response.json()["reply"])

    def test_cut_off_chat_answer_is_retried_once_and_counts_once(self):
        with self.scripted(("Partial answer that", "length"), ("A complete answer.", "stop")):
            response = self.post_chat("How can I find customers?")
        self.assertEqual(response.status_code, 200)
        self.assertIn("A complete answer.", response.json()["reply"])
        self.assertNotIn("Partial", response.json()["reply"])
        self.assertEqual(response.json()["guest_answers_used"], 1)
        self.assertEqual(len(self.ollama_payloads), 2)
        retry = self.ollama_payloads[1]["messages"]
        self.assertEqual(retry[0]["content"], main.SYSTEM_PROMPT)
        self.assertEqual(retry[-1]["content"], "How can I find customers?")
        self.assertLess(
            len(retry[1]["content"]), len(self.ollama_payloads[0]["messages"][1]["content"]) + 1
        )

    def test_chat_cut_off_twice_fails_honestly_without_using_a_guest_answer(self):
        with self.scripted(("Partial", "length"), ("Partial", "length")):
            response = self.post_chat("How can I find customers?")
        self.assertEqual(response.status_code, 502)
        self.assertEqual(len(self.ollama_payloads), 2)
        self.assertEqual(self.client.get("/api/ai/usage").json()["guest_answers_used"], 0)

    def test_cut_off_plan_answer_keeps_its_existing_retry(self):
        with self.scripted(("{", "length"), ("{}", "stop")):
            response = self.post_chat("Plan", stateless_workflow=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("JSON object from the beginning",
                      self.ollama_payloads[1]["messages"][-1]["content"])


    def ask_with_profile(self, question):
        return self.client.post("/api/ai/chat", json={
            "messages": [{"role": "user", "content": question}],
            "founder_profile": {
                "name": "Asha", "location": "Patna", "budget": "20000",
                "business_idea": "Homemade mango pickle in small jars",
            },
        })

    def test_chat_keeps_the_founders_budget_and_city_when_asked_to_recall_them(self):
        self.ollama_content = (
            "Okay, let’s confirm. You stated your initial budget was ₹20,000 and you are "
            "based in Patna. [Founder-provided]"
        )
        reply = self.ask_with_profile("What was the budget and city I told you about?").json()["reply"]
        self.assertIn("₹20,000", reply)
        self.assertIn("Patna", reply)

    def test_chat_does_not_present_invented_places_suppliers_or_labels_as_facts(self):
        self.ollama_content = (
            "Buy mangoes from the Sadat Patel Market. [Verified] AGMARKNET records show wholesale "
            "prices fluctuate seasonally. Buy jars from a local supplier – Patel Glassware. "
            "Start with a small batch."
        )
        reply = self.ask_with_profile("How should I source materials for my pickle?").json()["reply"]
        for invented in ("Sadat", "Glassware", "[Verified]", "AGMARKNET"):
            self.assertNotIn(invented, reply)
        self.assertIn("Start with a small batch.", reply)


if __name__ == "__main__":
    unittest.main()
