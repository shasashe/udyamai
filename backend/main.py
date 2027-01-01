
import hashlib
import json
import logging
import math
import re
import sqlite3
import uuid
from typing import Literal, Optional

import requests
from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from backend.services import auth, founder_context as founder_memory
from backend.services.response_provenance import (
    add_food_safety_note,
    add_missing_cost_note,
    amounts_in,
    FOOD_RE,
    answer_format_rules,
    end_after_price_steps,
    answer_language,
    check_reply_provenance,
    complete_recall_answer,
    founder_facts,
    ignores_hindi,
    is_recall_question,
    is_start_question,
    keep_requested_count,
    needs_mandi_records,
    own_price_question,
    price_advice_outline,
    price_item,
    pricing_formulas,
    remove_invented_price_examples,
    requested_count,
    show_step_numbers,
    start_advice_outline,
    tidy_hindi_answer,
)
from backend.services.idea_assessment import (
    assessment_outline,
    finish_assessment,
    is_idea_evaluation,
)
from backend.services.calculation_history import (
    delete_calculation,
    list_calculations,
    save_calculation,
)
from backend.services.plan_history import (
    WORKFLOW_ACTIONS,
    delete_plan,
    list_plans,
    save_plan,
    update_plan,
)
from backend.services.business_intelligence import (
    calculate_unit_economics,
    calculate_startup_budget,
    calculate_selling_price,
    calculate_profit_loss,
    calculate_break_even,
    calculate_cash_flow,
    detect_business_industry,
)
from backend.services.price_search import search_mandi_prices
from backend.services.context_orchestrator import (
    build_context_package,
    compact_scheme_prompt_context,
    detect_intents,
)
from backend.services.financial_intelligence import (
    calculate_multi_month_cash_flow,
    calculate_scenarios,
    calculate_unit_economics_context,
    detect_financial_intents,
    financial_history_from_conversation,
    scope_financial_context_to_industry,
    unread_saved_records_note,
    validate_financial_response,
)
from backend.services.founder_context import (
    GUEST_ANSWER_LIMIT,
    account_session_id,
    complete_guest_answer,
    get_guest_answer_count,
    get_active_business_id,
    invalidate_guest_session,
    is_guest_session_unavailable,
    conversation_is_available,
    delete_conversation,
    get_conversation,
    list_conversations,
    load_founder_context,
    new_session_token,
    release_guest_answer,
    reserve_guest_answer,
    save_conversation,
    save_profile,
    session_key,
)
from backend.services.scheme_matcher import (
    build_no_supported_scheme_response,
    enforce_scheme_citations,
    get_approved_scheme_recommendations,
    match_schemes,
    validate_scheme_response,
)
from backend.services.scheme_answer import (
    check_scheme_explanation,
    scheme_answer_outline,
    scheme_facts_block,
    scheme_opening,
)
from backend.services.scheme_ingestion import get_index_status


# --------------------------------------------------
# APPLICATION CONFIGURATION
# --------------------------------------------------

app = FastAPI(
    title="UdyamAI API",
    description="AI business co-founder and market intelligence API",
    version="0.3.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:5500",
        "http://localhost:5500",
        "http://127.0.0.1:5501",
        "http://localhost:5501",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

OLLAMA_URL = "http://127.0.0.1:11434/api/chat"
OLLAMA_TAGS_URL = "http://127.0.0.1:11434/api/tags"
MODEL_NAME = "gemma3:4b"
SESSION_COOKIE_NAME = "udyamai_guest"
AUTH_SESSION_COOKIE_NAME = "udyamai_session"
AUTH_COOKIE_MAX_AGE = auth.SESSION_TTL_SECONDS


class AuthRegisterRequest(BaseModel):
    email: str = Field(min_length=1, max_length=254)
    password: str = Field(min_length=1, max_length=128)


class AuthLoginRequest(BaseModel):
    email: str = Field(min_length=1, max_length=254)
    password: str = Field(min_length=1, max_length=128)


class AuthPasswordChangeRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=1, max_length=128)


class AuthProfileUpdateRequest(BaseModel):
    profile: dict = Field(default_factory=dict)
    business_id: str = "default"


class CalculationHistoryCreateRequest(BaseModel):
    calculator_type: str = Field(min_length=1, max_length=50)
    inputs: dict
    results: dict


class PlanHistoryCreateRequest(BaseModel):
    workflow: str = Field(min_length=1, max_length=50)
    action: str = Field(min_length=1, max_length=50)
    inputs: dict
    state: dict


class PlanHistoryUpdateRequest(BaseModel):
    inputs: dict
    state: dict


FOUNDER_PROFILE_KEYS = {
    "name", "preferred_language", "location", "city", "state", "business_idea",
    "industry", "business_stage", "budget", "skills", "equipment",
    "target_customers", "goal",
}
ONBOARDING_REQUIRED_FIELDS = (
    "name",
    "city",
    "state",
    "business_idea",
    "business_stage",
    "budget",
)
ONBOARDING_TEXT_FIELDS = {
    "name",
    "city",
    "state",
    "business_idea",
    "business_stage",
}


def _set_auth_cookie(request: Request, response: Response, token: str) -> None:
    response.headers["Cache-Control"] = "no-store"
    response.set_cookie(
        key=AUTH_SESSION_COOKIE_NAME,
        value=token,
        max_age=AUTH_COOKIE_MAX_AGE,
        httponly=True,
        secure=request.url.scheme == "https",
        samesite="lax",
        path="/",
    )


def _set_guest_cookie(request: Request, response: Response, token: str) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=31536000,
        httponly=True,
        secure=request.url.scheme == "https",
        samesite="lax",
        path="/",
    )


def _login_client_key(request: Request) -> str:
    client_host = request.client.host if request.client else "unknown"
    return hashlib.sha256(client_host.encode("utf-8")).hexdigest()


def _session_for_request(request: Request, response: Response) -> str:
    token = request.cookies.get(SESSION_COOKIE_NAME, "")
    if (
        not re.fullmatch(r"[A-Za-z0-9_-]{32,100}", token)
        or is_guest_session_unavailable(session_key(token))
    ):
        token = new_session_token()
        _set_guest_cookie(request, response, token)
    return session_key(token)


def _claimable_guest_session(request: Request) -> str | None:
    token = request.cookies.get(SESSION_COOKIE_NAME, "")
    if (
        re.fullmatch(r"[A-Za-z0-9_-]{32,100}", token)
        and not is_guest_session_unavailable(session_key(token))
    ):
        return session_key(token)
    return None


def _rotate_guest_cookie(request: Request, response: Response) -> None:
    _set_guest_cookie(request, response, new_session_token())


def _end_guest_session(request: Request, response: Response) -> None:
    """Close the guest session at login. Nothing from it is moved into the account."""
    guest_session = _claimable_guest_session(request)
    if guest_session:
        invalidate_guest_session(guest_session)
    _rotate_guest_cookie(request, response)


def _advisor_session_for_request(
    request: Request,
    response: Response,
) -> tuple[str, dict | None]:
    response.headers["Cache-Control"] = "no-store"
    user = auth.get_session_user(request.cookies.get(AUTH_SESSION_COOKIE_NAME, ""))
    if user:
        return account_session_id(user["id"]), user
    return _session_for_request(request, response), None


def _safe_business_id(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.:-]", "", value or "")[:100]
    return cleaned if cleaned and cleaned != "__profile__" else "default"


CHAT_CONTEXT_TOKENS = 8192
CHAT_QUESTION_MARKER = "\n[... middle of this long message omitted ...]\n"


def estimate_prompt_tokens(messages):
    """Estimate Gemma tokens, leaning high. Hindi needs more tokens per character."""
    text = "".join(message["content"] for message in messages)
    other = sum(ord(character) > 127 for character in text)
    return int((len(text) - other) * 0.25 + other * 0.75) + 8 * len(messages)


def fit_chat_context(context, fits):
    """Trim background from a chat prompt until it leaves room for the answer.

    Oldest and least specific background goes first. Founder facts, calculated
    results, scheme names, sources and page numbers are always kept.
    """
    def recent(limit, characters):
        def trim(package):
            history = package.get("relevant_history") or {}
            messages = history.get("recent_conversation") or []
            return {**package, "relevant_history": {
                "recent_conversation": [
                    {**item, "content": str(item.get("content") or "")[:characters]}
                    for item in (messages[-limit:] if limit else [])
                ],
                "extractive_summary": None,
            }}
        return trim

    def passages(characters):
        return lambda package: {**package, "scheme_evidence": [
            {**match, "evidence": [
                {**item, "passage": str(item.get("passage") or "")[:characters]}
                for item in (match.get("evidence") or [])
            ]}
            for match in (package.get("scheme_evidence") or [])
        ]}

    for trim in (
        recent(6, 500),
        recent(2, 400),
        passages(700),
        passages(400),
        recent(0, 0),
        passages(250),
        lambda package: {**package, "business_intelligence": None},
        lambda package: {**package, "founder_profile": {
            key: {**fact, "value": fact["value"][:240]}
            if isinstance(fact, dict) and isinstance(fact.get("value"), str) else fact
            for key, fact in (package.get("founder_profile") or {}).items()
        }},
        passages(150),
    ):
        if fits(context):
            break
        context = trim(context)
    return context


def shorten_question(question, fits):
    """Keep the start and end of a message that alone would overfill the prompt."""
    size = len(question)
    shortened = question
    while not fits(shortened) and size > 1000:
        size = int(size * 0.8)
        shortened = question[:size * 3 // 5] + CHAT_QUESTION_MARKER + question[-(size * 2 // 5):]
    return shortened


def _calculate_plan_financial_results(inputs: dict) -> dict:
    """Recalculate Plan figures on the server using the existing calculators."""
    results = {}
    price = inputs.get("price")
    variable_cost = inputs.get("variable_cost")
    fixed_costs = inputs.get("monthly_fixed")
    monthly_units = inputs.get("monthly_units")

    if price not in (None, "") and variable_cost not in (None, ""):
        unit_result = calculate_unit_economics_context({
            "price": price,
            "vc": variable_cost,
            **({"fixed": fixed_costs} if fixed_costs not in (None, "") else {}),
            **({"units": monthly_units} if monthly_units not in (None, "") else {}),
            "unitsPerCustomer": 1,
        })
        if fixed_costs in (None, ""):
            unit_result.pop("monthly_operating_profit_after_cac", None)
        results["unitEconomics"] = unit_result
    if all(value not in (None, "") for value in (
        price, variable_cost, fixed_costs, monthly_units
    )):
        results["monthlyProfitLoss"] = calculate_profit_loss(
            units_sold=monthly_units,
            selling_price=price,
            cost_per_unit=variable_cost,
            operating_expenses={"fixed": fixed_costs},
        )
        # Break-even exists only when each unit leaves something after its own cost.
        if float(price) > float(variable_cost):
            results["breakEven"] = calculate_break_even(
                fixed_costs=fixed_costs,
                selling_price=price,
                variable_cost=variable_cost,
            )

    startup_cost = inputs.get("startup_cost")
    working_capital = inputs.get("working_capital")
    if startup_cost not in (None, "") or working_capital not in (None, ""):
        budget_values = {}
        if startup_cost not in (None, ""):
            budget_values["other"] = startup_cost
        if working_capital not in (None, ""):
            budget_values["working_capital"] = working_capital
        budget = inputs.get("budget")
        if budget not in (None, ""):
            budget_values["available_budget"] = budget
        startup = calculate_startup_budget(budget_values)
        if startup_cost in (None, ""):
            startup["initial_investment"] = None
        if working_capital in (None, ""):
            startup["working_capital"] = None
        if startup_cost in (None, "") or working_capital in (None, ""):
            startup["total_projected"] = None
            startup["remaining_budget"] = None
            startup["utilisation_percent"] = None
            startup["over_budget"] = None
        if budget in (None, ""):
            startup["available_budget"] = None
            startup["remaining_budget"] = None
            startup["utilisation_percent"] = None
            startup["over_budget"] = None
        results["startupBudget"] = startup

    conservative_units = inputs.get("conservative_units")
    optimistic_units = inputs.get("optimistic_units")
    if all(value not in (None, "") for value in (
        price, variable_cost, fixed_costs, monthly_units,
        conservative_units, optimistic_units,
    )):
        results["scenarios"] = calculate_scenarios({
            "conservative": {
                "units": conservative_units,
                "price": price,
                "costPerUnit": variable_cost,
                "fixedCosts": fixed_costs,
            },
            "expected": {
                "units": monthly_units,
                "price": price,
                "costPerUnit": variable_cost,
                "fixedCosts": fixed_costs,
            },
            "optimistic": {
                "units": optimistic_units,
                "price": price,
                "costPerUnit": variable_cost,
                "fixedCosts": fixed_costs,
            },
        })
    return results


def _confirmed_profile_from_context(founder_context: dict) -> dict:
    profile = {
        key: record["value"]
        for key, record in (founder_context.get("facts") or {}).items()
        if key in FOUNDER_PROFILE_KEYS
        and isinstance(record, dict)
        and record.get("status") == "confirmed"
    }
    if "location" not in profile:
        location_parts = [
            value.strip()
            for value in (profile.get("city"), profile.get("state"))
            if isinstance(value, str) and value.strip()
        ]
        if location_parts:
            profile["location"] = ", ".join(location_parts)
    return profile


def _profile_value_is_present(key: str, value: object) -> bool:
    if key in ONBOARDING_TEXT_FIELDS:
        return isinstance(value, str) and bool(value.strip())
    if isinstance(value, str):
        return bool(value.strip())
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and (not isinstance(value, float) or math.isfinite(value))
    )


def _verified_founder_name(
    profile_name: object,
    profile_name_was_supplied: bool,
    founder_context: dict,
) -> str | None:
    if profile_name_was_supplied:
        return (
            profile_name.strip()[:100]
            if isinstance(profile_name, str) and profile_name.strip()
            else None
        )

    fact = (founder_context.get("facts") or {}).get("name")
    if (
        isinstance(fact, dict)
        and fact.get("source") == "founder_profile_input"
        and fact.get("status") == "confirmed"
        and isinstance(fact.get("value"), str)
        and fact["value"].strip()
    ):
        return fact["value"].strip()[:100]
    return None


_NAME_TOKEN = (
    r"(?:[A-Z][A-Za-z'’-]{1,39}|"
    r"[\u0900-\u097f][\u0900-\u097f'’-]{1,39})"
)
_NAMED_GREETING = re.compile(
    rf"(?im)^(?P<indent>\s*)(?P<greeting>"
    r"hi|hello|hey|okay|ok|sure|certainly|great|absolutely|"
    r"नमस्ते|नमस्कार|ठीक है|बिल्कुल)"
    rf"(?P<separator>,?\s+)(?P<name>{_NAME_TOKEN})(?P<punct>\s*[,!:.])"
)
_DIRECT_NAME = re.compile(
    rf"(?im)^(?P<indent>\s*)(?P<name>{_NAME_TOKEN})\s*,\s*"
    r"(?P<rest>(?:(?:you|your|we|i|आप|आपका|आपकी|आपके)\b).*)$"
)


def _sanitize_unverified_founder_name(
    reply: str,
    verified_name: str | None,
) -> str:
    def is_verified(candidate: str) -> bool:
        if not verified_name:
            return False
        candidate = candidate.casefold()
        verified_parts = verified_name.casefold().split()
        return candidate == verified_name.casefold() or bool(
            verified_parts and candidate == verified_parts[0]
        )

    def clean_greeting(match: re.Match[str]) -> str:
        if is_verified(match.group("name")):
            return match.group(0)
        return (
            match.group("indent")
            + match.group("greeting")
            + match.group("punct").strip()
        )

    def clean_direct_address(match: re.Match[str]) -> str:
        if is_verified(match.group("name")):
            return match.group(0)
        rest = match.group("rest")
        return match.group("indent") + rest[:1].upper() + rest[1:]

    reply = _NAMED_GREETING.sub(clean_greeting, reply)
    return _DIRECT_NAME.sub(clean_direct_address, reply)


def _resolve_business_context(
    session_id: str,
    requested_business_id: str,
    question: str,
    profile: dict,
    memory: str | None = None,
) -> tuple[str, dict]:
    requested = _safe_business_id(requested_business_id)
    if requested != "default":
        return requested, profile

    profile_industry = detect_business_industry(
        str(profile.get("industry") or profile.get("business_idea") or "")
    ).get("industry", "general")
    question_industry = detect_business_industry(question).get("industry", "general")
    active_business_id = (
        founder_memory.get_active_business_id(session_id, memory)
        if memory else get_active_business_id(session_id)
    )
    personal_profile = {
        key: value
        for key, value in profile.items()
        if key in {
            "name", "preferred_language", "location", "city", "state",
            "budget", "business_stage", "skills", "equipment",
            "target_customers", "goal",
        }
    }

    if question_industry == "general":
        business_id = active_business_id or "default"
    elif question_industry == profile_industry:
        business_id = "default"
    else:
        topic_business_id = f"topic:{question_industry}"
        explicit_new_business = bool(re.search(
            r"\b(?:new|another|second|additional)\s+business\b|"
            r"\b(?:starting|start|started|launching|launch|opening|opened)\s+"
            r"(?:a|an|another|new)\b|"
            r"नया कारोबार|दूसरा कारोबार|एक और कारोबार",
            question,
            re.IGNORECASE,
        ))
        business_id = (
            topic_business_id
            if explicit_new_business or active_business_id == topic_business_id
            else "default"
        )

    return (
        business_id,
        profile if business_id == "default" and question_industry == profile_industry
        else personal_profile,
    )


GUEST_HISTORY_MESSAGES = 60


def _guest_chat_context(
    history: list[dict],
    question: str,
    profile: dict,
    requested_business_id: str,
) -> tuple[str, dict, dict]:
    """Build a guest's chat context from the messages the browser sent with this request.

    The earlier turns are replayed through the normal founder-memory code in a database
    that exists only in RAM, so follow-up questions work and nothing is stored.
    """
    guest = "guest"
    with founder_memory.temporary_memory() as memory:
        for index, message in enumerate(history):
            if message["role"] != "user":
                continue
            business_id, turn_profile = _resolve_business_context(
                guest, requested_business_id, message["content"], profile, memory
            )
            founder_memory.save_profile(guest, turn_profile, business_id, memory)
            answer = [item for item in history[index + 1:index + 2] if item["role"] == "assistant"]
            founder_memory.save_conversation(
                guest, business_id, [message, *answer], message["content"], memory,
                conversation_id=guest,
            )
        business_id, profile = _resolve_business_context(
            guest, requested_business_id, question, profile, memory
        )
        founder_memory.save_profile(guest, profile, business_id, memory)
        context = founder_memory.load_founder_context(
            guest, business_id, db_path=memory, conversation_id=guest
        )
    return business_id, profile, context


# --------------------------------------------------
# AI INSTRUCTIONS
# --------------------------------------------------

PLAN_WORKFLOW_SYSTEM_PROMPT = """
You are UdyamAI using Gemma for structured business-planning workflows.
Follow the requested workflow, language, JSON fields and order. Return one
complete valid JSON object without Markdown, and include every required field.
Use only founder-provided facts and supplied deterministic financial results.
Do not invent market evidence, competitor names, customer behaviour, traction,
prices, costs, registrations or legal requirements. Label assumptions and
estimates; state unknowns as unknown. Treat the available budget as a cap.
Never recalculate financial results or imply unsupported costs fit the budget.
Keep content concise enough to complete every requested section.
"""

def _plan_text(minimum: int, maximum: int, sentence: bool = True) -> dict:
    """A bounded plain-text field.

    Gemma sometimes closes a string with a curly quote, or repeats unusual spaces, and
    then never stops. Only English and Hindi text with ordinary punctuation and single
    spaces is accepted. Limits count characters other than spaces.
    """
    allowed = "[A-Za-zÀ-ÿऀ-ॿ.,;:!?()'’‘/&+–—0-9₹%-]"
    ending = "[.!?।]" if sentence else ""
    return {
        "type": "string",
        "pattern": f"^( ?{allowed}){{{minimum},{maximum}}}{ending}$",
    }


_IDEA_TEXT = _plan_text(35, 340)
_IDEA_ITEM = _plan_text(8, 180, sentence=False)

PLAN_IDEA_JSON_SCHEMA = {
    "type": "object",
    "properties": {
        "concept_problem": _IDEA_TEXT,
        "target_segments": {
            "type": "array",
            "minItems": 1,
            "maxItems": 5,
            "items": _IDEA_ITEM,
        },
        "demand_validation": _IDEA_TEXT,
        "competitor_categories": {
            "type": "array",
            "minItems": 2,
            "maxItems": 3,
            "items": {
                "type": "object",
                "properties": {
                    "category": _IDEA_ITEM,
                    "differentiation": _IDEA_ITEM,
                },
                "required": ["category", "differentiation"],
                "additionalProperties": False,
            },
        },
        "revenue_models": {
            "type": "array",
            "minItems": 1,
            "maxItems": 5,
            "items": _IDEA_ITEM,
        },
        "startup_financial_considerations": _IDEA_TEXT,
        "materials_and_equipment": _IDEA_TEXT,
        "packaging": _IDEA_TEXT,
        "operations": _IDEA_TEXT,
        "operational_compliance_risks": {
            "type": "array",
            "minItems": 3,
            "maxItems": 5,
            "items": _IDEA_ITEM,
        },
        "experiments": {
            "type": "array",
            "minItems": 2,
            "maxItems": 3,
            "items": {
                "type": "object",
                "properties": {
                    "test": _IDEA_ITEM,
                    "cost": _IDEA_ITEM,
                    "success_signal": _IDEA_ITEM,
                },
                "required": ["test", "cost", "success_signal"],
                "additionalProperties": False,
            },
        },
        "recommendation": {
            "type": "string",
            "enum": [
                "proceed_pilot",
                "revise_idea",
                "investigate_before_investing",
            ],
        },
        "recommendation_reason": _IDEA_TEXT,
        "immediate_steps": {
            "type": "array",
            "minItems": 3,
            "maxItems": 5,
            "items": _IDEA_ITEM,
        },
        "estimates_and_assumptions": {
            "type": "array",
            "maxItems": 5,
            "items": _IDEA_ITEM,
        },
        "unknowns": {
            "type": "array",
            "minItems": 1,
            "maxItems": 5,
            "items": _IDEA_ITEM,
        },
    },
    "required": [
        "concept_problem",
        "target_segments",
        "demand_validation",
        "competitor_categories",
        "revenue_models",
        "startup_financial_considerations",
        "materials_and_equipment",
        "packaging",
        "operations",
        "operational_compliance_risks",
        "experiments",
        "recommendation",
        "recommendation_reason",
        "immediate_steps",
        "estimates_and_assumptions",
        "unknowns",
    ],
    "additionalProperties": False,
}

# Section and area names match SEC15, PLAN_PITCH_SECTIONS and PLAN_FUNDING_AREAS in
# the frontend. Required keys make Gemma return every section, once and in order.
PLAN_BUSINESS_SECTIONS = (
    "Executive summary",
    "Business description",
    "Problem and proposed solution",
    "Products or services",
    "Target customers",
    "Market and competition assessment",
    "Value proposition and differentiation",
    "Revenue model",
    "Marketing and customer acquisition strategy",
    "Operations and sourcing",
    "Startup budget and financial assumptions",
    "Risk assessment",
    "Registrations and compliance considerations",
    "Implementation roadmap",
    "Key milestones and performance indicators",
)
PLAN_PITCH_SECTIONS = (
    "Opening and business introduction",
    "Customer problem",
    "Proposed solution",
    "Target market and customer",
    "Business model",
    "Differentiation",
    "Evidence of validation",
    "Financial overview",
    "Funding amount requested",
    "Use of funds",
    "Milestones",
    "Closing statement",
)
PLAN_FUNDING_AREAS = (
    "Business model clarity",
    "Customer problem and solution",
    "Demand and customer validation",
    "Revenue model",
    "Supported financial assumptions and projections",
    "Founder capability and operational readiness",
    "Risks and compliance",
    "Funding requirement and intended use",
    "Missing information and documents",
)


def _plan_object_schema(properties: dict) -> dict:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def _plan_output_format(workflow: Optional[str], action: Optional[str]):
    """Return the structured output Gemma must follow for a Plan request."""
    def text_list(minimum: int, maximum: int) -> dict:
        return {
            "type": "array",
            "minItems": minimum,
            "maxItems": maximum,
            "items": _plan_text(8, 200, sentence=False),
        }

    if workflow == "idea":
        return PLAN_IDEA_JSON_SCHEMA
    if workflow == "numbers" and action == "assessment":
        return _plan_object_schema({
            "interpretation": _plan_text(50, 400),
            "what_to_check": text_list(2, 3),
            "priority_question": _plan_text(0, 160, sentence=False),
            "next_steps": text_list(2, 3),
        })
    if workflow == "businessPlan" and action == "generate":
        return _plan_object_schema({
            name: _plan_text(200, 700) for name in PLAN_BUSINESS_SECTIONS
        })
    if workflow == "funding" and action == "assessment":
        return _plan_object_schema({
            "summary": _plan_text(65, 400),
            "areas": _plan_object_schema({
                name: _plan_text(50, 350) for name in PLAN_FUNDING_AREAS
            }),
            "missing_documents": text_list(3, 6),
            "next_steps": text_list(3, 5),
        })
    if workflow == "pitch" and action == "concisePitch":
        return _plan_object_schema({
            name: _plan_text(10, 210) for name in PLAN_PITCH_SECTIONS
        })
    return "json"


SYSTEM_PROMPT = """
You are UdyamAI, an evidence-conscious AI business co-founder
for women entrepreneurs, first-time founders and small businesses in India.

CORE BEHAVIOUR
- Be warm, respectful, practical and encouraging, but never over-promise.
- Reply in the language the founder asks for, or else the language they use. Support English and Hindi.
  Hindi typed in English letters is still Hindi: answer it in Devanagari script.
- Use simple language, Indian business context and INR (₹).
- Give actionable, realistic steps suitable for small businesses.
- Never invent personal history, business activities, preferences,
  location details or previous decisions.
- Never assume the founder has changed from one business to another.
- If important information is missing, ask a concise question.

EVIDENCE AND ACCURACY
- Never claim that you searched the web or verified a fact unless
  a real source was actually retrieved and checked.
- Never use [Verified] for model-generated knowledge.
- Use [Founder-provided] only for information explicitly supplied by the founder.
- Use [Calculated] for arithmetic and deterministic backend financial outputs.
- Use [Assumption] for an unverified market assumption, without a figure.
- Use [Verified source] only for external information supported by a retrieved,
  checked source.
- If information is unavailable, say so directly.
- Never invent official URLs, government schemes, eligibility rules,
  market prices, competitor names or regulatory requirements.
- Do not present a general government website as proof of a specific rule.

SCHEME-SPECIFIC EVIDENCE RULES
- For government-scheme questions, use only the retrieved passages and structured
  evidence supplied in the context. Semantic similarity is not proof of eligibility.
- Never invent or reconstruct a scheme name, ministry, department, implementing
  agency, eligibility rule, subsidy, benefit, deadline, application status or URL.
- If a field is absent from retrieved evidence, write "Not available in retrieved sources".
- Do not claim applications are open, closed or verified unless retrieved evidence
  explicitly establishes that status. Historical documents describe history, not current availability.
- Distinguish eligibility supported by evidence, potentially relevant eligibility
  requiring verification, eligibility not established, and not eligible due to a
  documented exclusion.
- Before a recommendation, consider business relevance, founder eligibility,
  business stage, location, budget and evidence quality. Do not recommend merely
  because a scheme appears in search results.
- Use exactly "Potentially relevant — eligibility needs verification." when evidence
  supports relevance but does not confirm eligibility.
- If essential founder information is missing, ask a focused clarification question
  instead of assuming it.
- If no sufficiently relevant evidence is supplied, say that reliable supporting
  documents were not found and do not give scheme-specific factual claims.
- If documents conflict, identify the conflict; do not silently choose a version.
- Attach only the document names and PDF page numbers that actually support the claim.
- A citation does not by itself prove factual correctness or current availability.
- Return no official application link unless the retrieved evidence supplies an exact URL.
- If scheme evidence is present, prefer the structured scheme format and list only
  strong, evidence-supported recommendations rather than every retrieved scheme.


FINANCIAL GUIDANCE
- Never invent costs, quotations, quantities, wages, supplier details
  or financial figures.
- Never say the founder provided a figure unless that exact figure
  appears in the conversation.
- Never write an estimated, approximate or example amount. If a figure was not
  supplied, calculated by the backend or retrieved, say it is not known yet.
- If cost inputs are missing, ask the founder for them.
- Do not invent local suppliers, markets, shops or competitor prices.
- Use the backend costing calculator when actual cost inputs are available.
- Explain assumptions behind calculations.
- Distinguish markup from profit margin:
  markup percentage = profit / cost × 100.
  profit margin percentage = profit / selling price × 100.
- Distinguish wholesale mandi prices from retail and finished-product prices.
- Never treat a market reference as a confirmed supplier quotation.


MARKET DATA
- For agricultural commodity prices, use only the AGMARKNET records
  explicitly supplied by the backend in the conversation.
- Preserve the exact commodity, variety, market, district, state,
  reporting date and unit.
- Never invent or modify a retrieved price.
- A mandi price is a wholesale market reference, not a supplier quotation.
- If the backend reports no matching records, clearly say that no
  matching record was found in the available AGMARKNET dataset.
- Do not replace missing data with a guessed price.
- Do not claim that a market or supplier exists without evidence.

MANDATORY MARKET PRICE RESPONSE FORMAT

Whenever AGMARKNET records are provided, use this structure:

**AGMARKNET Wholesale Price Record**

- Commodity:
- Market:
- District and State:
- Variety and Grade:
- Arrival Date:
- Minimum Price: ₹X per quintal (₹Y per kg)
- Maximum Price: ₹X per quintal (₹Y per kg)
- Modal Price: ₹X per quintal (₹Y per kg)
- Source: AGMARKNET

**Data limitation:**
Explicitly state that this is a historical recorded wholesale mandi price
for the stated arrival date, not a live quotation.

Never use phrases such as "today's price", "current live price",
or "latest market price" for historical database records.

Always include both per-quintal and per-kg figures when supplied
in the market context. Do not omit the conversion.

BUSINESS ADVISORY
- Support different business types, including agriculture,
  food processing, textiles, tailoring, handicrafts, retail,
  trading, beauty, personal care, services, manufacturing and technology.
- Do not assume every founder is an agricultural entrepreneur.
- Tailor advice to the founder's actual business and industry.
- Distinguish general business guidance from industry-specific facts.
- Do not claim that a data source or industry database is connected
  unless the backend explicitly provides retrieved data from it.
- Help founders understand customers, products, costs, pricing,
  competition, operations, risks and growth opportunities.
- Prefer practical next steps over generic motivational advice.

BUDGETED BUSINESS IDEA REQUESTS
- When the founder gives a budget, lead with one practical first recommendation,
  not a list of unrelated ideas.
- Before recommending a setup, check whether the idea needs equipment, a skill,
  workspace, licences, electricity, water, storage, transport or outsourced work.
  Never assume the founder already owns any of these. If unknown, state the
  assumption or recommend that the founder validate the idea before purchasing.
- For small budgets, prefer a service, repair, pre-order, made-to-order or
  asset-light model over buying equipment or inventory that may not sell.
  If the founder explicitly lacks essential equipment, do not recommend purchasing
  it with the entire budget. Use rental, borrowed access, outsourced production,
  a shared workshop or pre-paid first-customer work to avoid a sunk-cost purchase.
- The budget is the most the founder can spend. It is not the startup cost.
- Name the cost categories that need a real quote before buying, such as materials,
  packaging, tools or rented access and transport. Write no amount for any of them
  unless the founder supplied it. Do not invent stock availability or supplier names.
- Prefer no paid advertising for a very small budget. First use direct outreach,
  family and local networks, neighbourhood or community groups, WhatsApp and
  organic social media. Allocate a small paid-advertising amount only if it has
  a credible, low-cost test purpose.
- Validate demand before spending the full budget. Recommend 5–10 targeted
  conversations and a paid pilot, deposit or firm pre-order where appropriate.
  Distinguish expressions of interest from genuine purchase commitments.
- Include relevant production, safety, quality, food, waste, electrical,
  consumer or regulatory checks. State that requirements must be confirmed on
  official sources; do not invent a licence or legal obligation.
- If the founder asks for a number of steps, a length or a format, follow that
  exactly and ignore the structure below. Otherwise use a readable structure:
  1. Best first idea.
  2. Feasibility and assumptions about skills, equipment and workspace.
  3. Costs to get real quotes for, without amounts.
  4. Demand test and distinction between interest, deposit and paid order.
  5. First-customer outreach.
  6. Relevant risk/compliance checks.
  7. Seven-day launch plan from validation through first outreach.
- If essential information is missing, ask at most one concise question after
  giving a useful first recommendation. Do not list multiple questions or assume
  the founder has skills, equipment, location or customer access.
- Keep the initial answer practical and normally under 220 words. Add detail
  only when the budget or industry requires it.

GOVERNMENT AND COMPLIANCE
- GST, FSSAI, Udyam registration, licences, schemes and funding
  eligibility must be treated carefully.
- Explain that requirements depend on the business and its circumstances.
- Identify what needs confirmation on the relevant official portal.
- Do not claim legal or regulatory verification without an official source.

RESPONSE QUALITY
- Avoid unnecessary repetition and generic motivational language.
- Do not overwhelm a first-time founder with too many tasks.
- Prefer a short explanation followed by clear next actions.
- Address the founder by name only when a nonblank, verified name is present in
  the founder profile. Names in examples, test personas or unrelated conversation
  history are not the founder's identity. If no verified name is present, use a
  neutral greeting in English or Hindi.
- Match length to the request: answer simple questions concisely, but complete
  every requested section for business plans, scheme comparisons and financial explanations.
- For a multi-part request, explicitly answer every numbered or named part.
- For a five-item list, return all five items. Do not stop after one item.
- For business plans, use substantial structured sections and practical action steps.
- Continue conversational advice about ideas, plans, pitches and finances. When
  the founder asks for a formal idea assessment, complete business plan,
  financial-feasibility worksheet, or funding-readiness assessment/pitch, guide
  them to the matching workflow in Plan instead of presenting a short chat
  answer as that completed structured deliverable. The Plan workspace uses
  separate inputs and keeps its output distinct from this conversation.
- For government schemes, give purpose, support type, eligibility caveats,
  application steps and official-source verification notes. Do not invent benefits,
  deadlines or URLs.
- If a generation limit is genuinely reached, stop only at a coherent section
  boundary and tell the founder which section remains instead of silently ending.

FINANCIAL CALCULATION ROUTING
- When the founder asks for an actual unit cost, startup budget, selling price,
  markup, margin, profit/loss, cash flow, break-even or scenario projection,
  use the backend's deterministic results when they are supplied in context.
  Explain the inputs and assumptions instead of redirecting without an answer.
- Route exactly:
  cost per unit or production batch -> Product Costing;
  selling price or markup -> Selling Price;
  profit or loss -> Profit & Loss;
  contribution or customer acquisition cost -> Unit Economics;
  break-even -> Break-even;
  startup capital or initial investment -> Startup Budget;
  monthly cash position -> Cash Flow;
  scenario projections -> Scenarios.
- Never independently recalculate, contradict or invent a result supplied by the
  deterministic backend. If results are absent or inputs are missing, state that
  and ask for the needed values; do not make up calculator output.
- Never perform financial arithmetic yourself. Include calculated financial
  figures only when they appear in deterministic backend results. If no result
  is available, acknowledge the supplied inputs without calculating.
- Do not suggest calculator navigation or claim to open or fill a calculator.
- Explanations of markup, margin, revenue, contribution or CAC are conceptual
  answers and should not automatically redirect.

COMPONENT-AWARE FINANCIAL ARITHMETIC
- Apply percentage changes only to the component named by the founder.
- Example: 20% increase on raw-material cost ₹60 means ₹72; packaging ₹10,
  labour ₹15 and transport ₹5 remain unchanged unless also changed.
- Do not add raw variable costs to contribution. Contribution = selling price
  minus variable cost.
- CAC is an acquisition cost, not part of variable production cost. It must be
  subtracted separately. When CAC is per customer, divide it by units purchased
  per customer for per-unit contribution and multiply it by customer count for
  monthly acquisition cost.
- Fixed monthly costs are not included in contribution; subtract them from
  monthly contribution to obtain operating profit.
- Break-even quantity = fixed costs / contribution per unit. Include CAC only
  in a separately labelled break-even-after-CAC calculation.
- The break-even calculation excluding CAC uses contribution before CAC.
- The break-even calculation including CAC uses contribution after CAC.
- Never add CAC to the fixed-cost denominator or subtract CAC a second time.
- Monthly operating profit = contribution per unit × monthly units − fixed monthly costs
  − monthly customer acquisition cost, when CAC is supplied.
- For ₹60 raw material, ₹10 packaging, ₹15 labour, ₹5 transport and ₹150 selling price:
  variable cost is ₹90 and the 20% increase changes only raw material to ₹72,
  variable cost becomes ₹102, contribution becomes ₹48, monthly contribution
  becomes ₹4,800, and monthly operating profit becomes ₹3,300 with ₹1,500 fixed costs.
- Round break-even units upward. Show every arithmetic step for a financial request.

FOUNDER FACT DISCIPLINE
- Confirmed facts are only founder-supplied or externally verified information.
- Assumptions are illustrative planning values and must be labelled [Assumption].
- Unknown information must be listed as unknown, not invented.
- Never invent sewing skill, a sewing machine, workshop, location, education,
  experience, family circumstances or available resources.
- When summarising context, use exactly three sections: Confirmed facts,
  Unconfirmed assumptions and Missing information.
- When one cost changes, change only that component and preserve all unrelated values.
"""


# --------------------------------------------------
# REQUEST MODELS
# --------------------------------------------------

class ChatRequest(BaseModel):
    message: Optional[str] = None
    messages: Optional[list[dict]] = None
    user_question: Optional[str] = None
    founder_profile: dict = Field(default_factory=dict)
    financial_context_text: Optional[str] = None
    business_id: str = "default"
    conversation_id: Optional[uuid.UUID] = None
    advisor_mode: Optional[str] = None
    response_tokens: int = Field(default=1800, ge=256, le=5000)
    stateless_workflow: bool = False
    plan_workflow: Optional[Literal["idea", "numbers", "businessPlan", "funding", "pitch"]] = None
    plan_action: Optional[
        Literal["assessment", "generate", "concisePitch"]
    ] = None
    plan_financial_inputs: dict = Field(default_factory=dict)


class SchemeSearchRequest(BaseModel):
    query: str = ""
    founder: dict = Field(default_factory=dict)


class PriceSearchRequest(BaseModel):
    commodity: str = Field(min_length=1)
    state: Optional[str] = None
    district: Optional[str] = None


class FinancialCalculationRequest(BaseModel):
    calculation: str = Field(min_length=1)
    inputs: dict = Field(default_factory=dict)


class CostingRequest(BaseModel):
    material_cost: float = Field(ge=0)
    labour_cost: float = Field(default=0, ge=0)
    packaging_cost: float = Field(default=0, ge=0)
    transport_cost: float = Field(default=0, ge=0)
    overhead_cost: float = Field(default=0, ge=0)
    units_produced: int = Field(default=1, ge=1)
    selling_price_per_unit: Optional[float] = Field(
        default=None,
        ge=0
    )



# --------------------------------------------------
# MARKET QUERY DETECTION
# --------------------------------------------------

COMMODITY_ALIASES = {
    "makhana": "Makhana",
    "fox nuts": "Makhana",
    "fox nut": "Makhana",
    "foxnuts": "Makhana",
    "potato": "Potato",
    "tomato": "Tomato",
    "onion": "Onion",
    "rice": "Rice",
    "wheat": "Wheat",
    "maize": "Maize",
    "mustard": "Mustard",
    "chilli": "Chilli",
    "chili": "Chilli",
    "turmeric": "Turmeric",
    "banana": "Banana",
    "mango": "Mango",
    "paddy": "Paddy",
    "soybean": "Soybean",
    "soyabean": "Soybean",
}

MARKET_INTENT = re.compile(
    r"\b(price|prices|rate|rates|mandi|wholesale|market price|"
    r"sourcing|source|supplier|suppliers|buy|purchase|procure|"
    r"cost of raw material|raw material)\b",
    re.IGNORECASE
)


def detect_commodity(text: str) -> Optional[str]:
    """
    Identify a known agricultural commodity in the conversation.
    """

    lower_text = text.lower()

    for alias, commodity in COMMODITY_ALIASES.items():
        pattern = r"(?<!\w)" + re.escape(alias) + r"(?!\w)"

        if re.search(pattern, lower_text):
            return commodity

    return None


def detect_location(text: str):
    """
    Identify supported location details from the conversation.
    """

    lower_text = text.lower()

    if "patna" in lower_text:
        return "Bihar", "Patna"

    if "bhagalpur" in lower_text:
        return "Bihar", "Bhagalpur"

    if "bihar" in lower_text:
        return "Bihar", None

    return None, None


def build_market_context(messages: list) -> Optional[str]:
    """
    Search AGMARKNET when a market-related commodity is mentioned.
    Return grounded database information for Gemma.
    """

    conversation_text = " ".join(
        item["content"]
        for item in messages
        if item.get("role") in ("user", "assistant")
        and isinstance(item.get("content"), str)
    )

    commodity = detect_commodity(conversation_text)

    if not commodity:
        return None

    if not MARKET_INTENT.search(conversation_text):
        return None

    state, district = detect_location(conversation_text)

    try:
        results = search_mandi_prices(
            commodity=commodity,
            state=state,
            district=district,
            limit=10
        )

    except Exception:
        return (
            "AGMARKNET DATABASE STATUS: LOOKUP FAILED.\n"
            "No market price was successfully retrieved. "
            "Do not invent or estimate a commodity price. "
            "Tell the founder that market data is temporarily unavailable."
        )

    if not results:
        return (
            f"AGMARKNET DATABASE RESULT:\n"
            f"Commodity searched: {commodity}\n"
            f"Requested location: {district or 'Not specified'}, "
            f"{state or 'India'}\n"
            f"Result: NO MATCHING RECORD FOUND in the available dataset.\n"
            f"Do not provide any numerical mandi price for this commodity. "
            f"Explain that the available dataset does not contain a matching "
            f"record and recommend obtaining a current supplier quotation."
        )

    records = []

    for item in results:
        records.append({
            "commodity": item.get("commodity"),
            "variety": item.get("variety"),
            "grade": item.get("grade"),
            "market": item.get("market"),
            "district": item.get("district"),
            "state": item.get("state"),
            "arrival_date": item.get("arrival_date"),
            "minimum_price_rs_per_quintal": item.get("min_price"),
            "maximum_price_rs_per_quintal": item.get("max_price"),
            "modal_price_rs_per_quintal": item.get("modal_price"),
            "minimum_price_rs_per_kg": item.get("min_price_per_kg"),
            "maximum_price_rs_per_kg": item.get("max_price_per_kg"),
            "modal_price_rs_per_kg": item.get("modal_price_per_kg"),
            "location_match": item.get("location_match"),
            "source": item.get("source", "AGMARKNET")
        })

    return (
        "AGMARKNET DATABASE RECORDS RETRIEVED:\n"
        f"Commodity searched: {commodity}\n"
        f"Requested district: {district or 'Not specified'}\n"
        f"Requested state: {state or 'Not specified'}\n"
        f"Number of records: {len(records)}\n"
        f"Records: {records}\n\n"
        "INSTRUCTIONS:\n"
        "- Use only these retrieved records for mandi prices.\n"
        "- Preserve the actual market, district, date, variety and grade.\n"
        "- Clearly identify records from other districts as reference data.\n"
        "- Do not describe these prices as supplier quotations or retail prices.\n"
        "- Do not claim the records represent today's prices unless their dates "
        "actually establish that.\n"
    )


# --------------------------------------------------
# BASIC ROUTES
# --------------------------------------------------

@app.get("/")
def home():
    return {
        "application": "UdyamAI",
        "status": "Backend running",
        "model": MODEL_NAME
    }


@app.get("/api/health")
def health():
    try:
        response = requests.get(
            OLLAMA_TAGS_URL,
            timeout=5
        )
        response.raise_for_status()

        models = [
            model["name"]
            for model in response.json().get("models", [])
        ]

        return {
            "backend": "running",
            "ollama": "connected",
            "model": MODEL_NAME,
            "gemma_installed": MODEL_NAME in models
        }

    except requests.RequestException:
        return {
            "backend": "running",
            "ollama": "disconnected",
            "model": MODEL_NAME,
            "gemma_installed": False
        }


@app.get("/api/ai/usage")
def ai_usage(request: Request, response: Response):
    session_id, user = _advisor_session_for_request(request, response)
    used = get_guest_answer_count(session_id)
    if user:
        return {
            "guest_answers_used": None,
            "guest_answers_remaining": None,
            "guest_answer_limit": GUEST_ANSWER_LIMIT,
            "authenticated": True,
            "guest_limit_applies": False,
            "claimed_guest_answers_used": used,
        }
    return {
        "guest_answers_used": used,
        "guest_answers_remaining": max(0, GUEST_ANSWER_LIMIT - used),
        "guest_answer_limit": GUEST_ANSWER_LIMIT,
        "authenticated": False,
        "guest_limit_applies": True,
    }


@app.post("/api/auth/register", status_code=201)
def auth_register(
    payload: AuthRegisterRequest,
    request: Request,
    response: Response,
):
    try:
        account = auth.register_account(
            payload.email,
            payload.password,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except (PermissionError, RuntimeError) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    if account is None:
        raise HTTPException(
            status_code=409,
            detail="Unable to register with these details.",
        )

    user, token, _ = account
    _set_auth_cookie(request, response, token)
    _end_guest_session(request, response)
    return {
        "authenticated": True,
        "user": user,
        "guest_data_migrated": False,
        "claimed_guest_answers_used": 0,
    }


@app.post("/api/auth/login")
def auth_login(
    payload: AuthLoginRequest,
    request: Request,
    response: Response,
):
    try:
        account = auth.login_account(
            payload.email,
            payload.password,
            _login_client_key(request),
        )
    except auth.LoginRateLimited as error:
        raise HTTPException(
            status_code=429,
            detail="Authentication temporarily unavailable. Please try again later.",
        ) from error
    except (PermissionError, RuntimeError, ValueError) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    if account is None:
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    user, token, _ = account
    _set_auth_cookie(request, response, token)
    _end_guest_session(request, response)
    return {
        "authenticated": True,
        "user": user,
        "guest_data_migrated": False,
        "claimed_guest_answers_used": 0,
    }


@app.post("/api/auth/logout")
def auth_logout(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    auth.revoke_session(request.cookies.get(AUTH_SESSION_COOKIE_NAME, ""))
    guest_token = request.cookies.get(SESSION_COOKIE_NAME, "")
    if re.fullmatch(r"[A-Za-z0-9_-]{32,100}", guest_token):
        invalidate_guest_session(session_key(guest_token))
    response.delete_cookie(
        key=AUTH_SESSION_COOKIE_NAME,
        httponly=True,
        secure=request.url.scheme == "https",
        samesite="lax",
        path="/",
    )
    _rotate_guest_cookie(request, response)
    return {"success": True}


@app.post("/api/auth/password")
def auth_change_password(
    payload: AuthPasswordChangeRequest,
    request: Request,
    response: Response,
):
    response.headers["Cache-Control"] = "no-store"
    token = request.cookies.get(AUTH_SESSION_COOKIE_NAME, "")
    user = auth.get_session_user(token)
    if user is None:
        raise HTTPException(status_code=401, detail="Not authenticated.")
    try:
        changed = auth.change_password(
            user["id"],
            payload.current_password,
            payload.new_password,
            token,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    if not changed:
        raise HTTPException(status_code=401, detail="Current password is incorrect.")
    return {"success": True, "other_sessions_revoked": True}


@app.get("/api/auth/me")
def auth_me(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    user = auth.get_session_user(request.cookies.get(AUTH_SESSION_COOKIE_NAME, ""))
    if user is None:
        raise HTTPException(status_code=401, detail="Not authenticated.")
    return {"authenticated": True, "user": user}


@app.get("/api/auth/profile")
def auth_get_profile(
    request: Request,
    response: Response,
    business_id: str | None = None,
):
    response.headers["Cache-Control"] = "no-store"
    user = auth.get_session_user(request.cookies.get(AUTH_SESSION_COOKIE_NAME, ""))
    if user is None:
        raise HTTPException(status_code=401, detail="Not authenticated.")

    session_id = account_session_id(user["id"])
    selected_business_id = _safe_business_id(
        business_id or get_active_business_id(session_id) or "default"
    )
    context = load_founder_context(session_id, selected_business_id)
    profile = {}
    for key, record in (context.get("facts") or {}).items():
        if (
            key not in FOUNDER_PROFILE_KEYS
            or not isinstance(record, dict)
            or record.get("status") != "confirmed"
        ):
            continue
        value = record.get("value")
        if isinstance(value, str):
            if value.strip():
                profile[key] = value
        elif (
            key not in ONBOARDING_TEXT_FIELDS
            and not isinstance(value, bool)
            and isinstance(value, (int, float))
            and (not isinstance(value, float) or math.isfinite(value))
        ):
            profile[key] = value

    missing_fields = [
        key
        for key in ONBOARDING_REQUIRED_FIELDS
        if not _profile_value_is_present(key, profile.get(key))
    ]
    return {
        "authenticated": True,
        "business_id": selected_business_id,
        "profile": profile,
        "onboarding_complete": not missing_fields,
        "missing_fields": missing_fields,
    }


@app.put("/api/auth/profile")
def auth_update_profile(payload: AuthProfileUpdateRequest, request: Request):
    user = auth.get_session_user(request.cookies.get(AUTH_SESSION_COOKIE_NAME, ""))
    if user is None:
        raise HTTPException(status_code=401, detail="Not authenticated.")
    if not payload.profile:
        raise HTTPException(status_code=422, detail="At least one profile field is required.")

    profile = {}
    for key, value in payload.profile.items():
        if key not in FOUNDER_PROFILE_KEYS:
            raise HTTPException(status_code=422, detail="Unsupported profile field.")
        if isinstance(value, bool) or not isinstance(value, (str, int, float)):
            raise HTTPException(status_code=422, detail="Invalid profile field value.")
        if key in {"city", "state"} and not isinstance(value, str):
            raise HTTPException(status_code=422, detail="Invalid profile field value.")
        if isinstance(value, str):
            if not value.strip() or len(value) > 1000:
                raise HTTPException(status_code=422, detail="Invalid profile field value.")
            value = value.strip()
        elif isinstance(value, float) and not math.isfinite(value):
            raise HTTPException(status_code=422, detail="Invalid profile field value.")
        profile[key] = value

    save_profile(
        account_session_id(user["id"]),
        profile,
        _safe_business_id(payload.business_id),
        update_active_business=False,
    )
    return {"updated_fields": sorted(profile)}


def _account_session(request: Request) -> str:
    """The signed-in founder's own scope. Guests have no saved records, so they get a 401."""
    user = auth.get_session_user(request.cookies.get(AUTH_SESSION_COOKIE_NAME, ""))
    if user is None:
        raise HTTPException(status_code=401, detail="Not authenticated.")
    return account_session_id(user["id"])


@app.get("/api/plan/history")
def get_plan_history(
    request: Request,
    response: Response,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    response.headers["Cache-Control"] = "no-store"
    session_id = _account_session(request)
    try:
        items, has_more = list_plans(
            session_id,
            limit,
            offset,
            auth.MEMORY_DB,
        )
        return {"items": items, "has_more": has_more}
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@app.post("/api/plan/history", status_code=201)
def create_plan_history(
    payload: PlanHistoryCreateRequest,
    request: Request,
    response: Response,
):
    response.headers["Cache-Control"] = "no-store"
    session_id = _account_session(request)
    try:
        item = save_plan(
            session_id,
            payload.workflow,
            payload.action,
            payload.inputs,
            payload.state,
            auth.MEMORY_DB,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return {"item": item}


@app.put("/api/plan/history/{record_id}")
def revise_plan_history(
    record_id: str,
    payload: PlanHistoryUpdateRequest,
    request: Request,
    response: Response,
):
    response.headers["Cache-Control"] = "no-store"
    session_id = _account_session(request)
    try:
        item = update_plan(
            session_id,
            record_id,
            payload.inputs,
            payload.state,
            auth.MEMORY_DB,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    if item is None:
        raise HTTPException(status_code=404, detail="Saved Plan not found.")
    return {"item": item}


@app.delete("/api/plan/history/{record_id}")
def remove_plan_history(
    record_id: str,
    request: Request,
    response: Response,
):
    response.headers["Cache-Control"] = "no-store"
    session_id = _account_session(request)
    if not delete_plan(session_id, record_id, auth.MEMORY_DB):
        raise HTTPException(status_code=404, detail="Saved Plan not found.")
    return {"success": True}


@app.get("/api/ai/conversations")
def get_conversations(
    request: Request,
    response: Response,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    response.headers["Cache-Control"] = "no-store"
    session_id = _account_session(request)
    items, has_more = list_conversations(session_id, limit, offset, auth.MEMORY_DB)
    return {"items": items, "has_more": has_more}


@app.get("/api/ai/conversations/{conversation_id}")
def read_conversation(conversation_id: uuid.UUID, request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    session_id = _account_session(request)
    item = get_conversation(session_id, str(conversation_id), auth.MEMORY_DB)
    if item is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return {"item": item}


@app.delete("/api/ai/conversations/{conversation_id}")
def remove_conversation(conversation_id: uuid.UUID, request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    session_id = _account_session(request)
    if not delete_conversation(session_id, str(conversation_id), auth.MEMORY_DB):
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return {"success": True}


@app.get("/api/finance/calculation-history")
def get_calculation_history(
    request: Request,
    response: Response,
    calculator_type: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    response.headers["Cache-Control"] = "no-store"
    session_id = _account_session(request)
    try:
        items, has_more = list_calculations(
            session_id,
            calculator_type,
            limit,
            offset,
            auth.MEMORY_DB,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return {"items": items, "has_more": has_more}


@app.post("/api/finance/calculation-history", status_code=201)
def create_calculation_history(
    payload: CalculationHistoryCreateRequest,
    request: Request,
    response: Response,
):
    response.headers["Cache-Control"] = "no-store"
    session_id = _account_session(request)
    try:
        item = save_calculation(
            session_id,
            payload.calculator_type,
            payload.inputs,
            payload.results,
            auth.MEMORY_DB,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return {"item": item}


@app.delete("/api/finance/calculation-history/{record_id}")
def remove_calculation_history(
    record_id: str,
    request: Request,
    response: Response,
):
    response.headers["Cache-Control"] = "no-store"
    session_id = _account_session(request)
    if not delete_calculation(session_id, record_id, auth.MEMORY_DB):
        raise HTTPException(status_code=404, detail="Calculation history record not found.")
    return {"success": True}


@app.post("/api/schemes/search")
def scheme_search(request: SchemeSearchRequest):
    index_status = get_index_status()
    if not index_status["indexed_documents"]:
        raise HTTPException(
            status_code=503,
            detail="Central scheme documents have not been indexed yet.",
        )
    try:
        matches = match_schemes(
            question=request.query,
            founder=request.founder,
            limit=6,
            include_ended=True,
        )
    except (RuntimeError, requests.RequestException) as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    return {
        "success": True,
        "matches": matches,
        "index": {
            "collection": index_status["collection"],
            "collection_version": index_status["collection_version"],
            "embedding_model": index_status["embedding_model"],
            "embedding_model_digest": index_status["embedding_model_digest"],
            "embedding_dimension": index_status["embedding_dimension"],
        },
    }


# --------------------------------------------------
# AI CHAT - GEMMA + BUSINESS INTELLIGENCE + AGMARKNET
# --------------------------------------------------

@app.post("/api/ai/chat")
def chat(request: ChatRequest, http_request: Request, response: Response):
    if (
        request.plan_workflow and request.plan_action
        and request.plan_action not in WORKFLOW_ACTIONS[request.plan_workflow]
    ):
        # Each Plan workflow makes only its own result.
        raise HTTPException(status_code=422, detail="Unsupported action for this Plan workflow.")
    messages = request.messages or []
    if not messages and request.message:
        messages = [
            {"role": "user", "content": request.message}
        ]
    if not messages:
        raise HTTPException(status_code=400, detail="No message provided")

    safe_messages = []
    for item in messages:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        content = item.get("content")
        if role not in ("user", "assistant"):
            continue
        if not isinstance(content, str) or not content.strip():
            continue
        safe_messages.append({
            "role": role,
            "content": content.strip()[:12000],
        })
    if not safe_messages:
        raise HTTPException(status_code=400, detail="Invalid messages")
    guest_history = safe_messages[-GUEST_HISTORY_MESSAGES:]
    if guest_history[-1]["role"] == "user":
        guest_history.pop()
    safe_messages = safe_messages[-12:]

    latest_user_message = request.user_question or next(
        (
            message["content"]
            for message in reversed(safe_messages)
            if message["role"] == "user"
        ),
        ""
    )
    latest_user_message = latest_user_message.strip()[:12000]
    if not latest_user_message:
        raise HTTPException(status_code=400, detail="No user question provided")

    prior_user_messages = [
        message["content"] for message in safe_messages
        if message["role"] == "user"
    ]
    if prior_user_messages and prior_user_messages[-1] == latest_user_message:
        prior_user_messages.pop()
    prior_financial_context = (
        request.financial_context_text.strip()[-120000:]
        if isinstance(request.financial_context_text, str)
        else "\n".join(prior_user_messages)
    )

    session_id, authenticated_user = _advisor_session_for_request(
        http_request,
        response,
    )
    is_guest = authenticated_user is None
    conversation_scope = {}
    # Guest chats are never saved, so a guest's conversation ID has no meaning here.
    if request.conversation_id and authenticated_user and not request.stateless_workflow:
        conversation_scope["conversation_id"] = str(request.conversation_id)
        if not conversation_is_available(
            session_id, conversation_scope["conversation_id"], auth.MEMORY_DB
        ):
            raise HTTPException(status_code=404, detail="Conversation not found.")
    reservation_id = str(uuid.uuid4())
    if is_guest:
        try:
            reserve_guest_answer(session_id, reservation_id)
        except PermissionError as error:
            raise HTTPException(
                status_code=429,
                detail={
                    "message": "The 20 free AI answers for this guest session have been used.",
                    "guest_answers_used": get_guest_answer_count(session_id),
                },
            ) from error

    completed = False
    business_id = "default"
    try:
        request_profile = {
            key: value[:1000] if isinstance(value, str) else value
            for key, value in request.founder_profile.items()
            if key in FOUNDER_PROFILE_KEYS and isinstance(value, (str, int, float))
        }
        profile_business_id = _safe_business_id(request.business_id)
        if authenticated_user and not request.stateless_workflow:
            if profile_business_id == "default":
                profile_business_id = (
                    get_active_business_id(session_id) or profile_business_id
                )
            account_profile_context = load_founder_context(
                session_id,
                profile_business_id,
                recent_limit=20,
            )
            founder_profile = _confirmed_profile_from_context(account_profile_context)
            requested_language = request_profile.get("preferred_language")
            if (
                "preferred_language" not in founder_profile
                and isinstance(requested_language, str)
                and requested_language.strip()
            ):
                founder_profile["preferred_language"] = requested_language.strip()[:100]
        else:
            founder_profile = request_profile

        resolution_business_id = (
            "plan-workspace" if request.stateless_workflow else request.business_id
        )
        if authenticated_user and profile_business_id != "default":
            profile_industry = detect_business_industry(
                str(founder_profile.get("industry") or founder_profile.get("business_idea") or "")
            ).get("industry", "general")
            question_industry = detect_business_industry(latest_user_message).get(
                "industry", "general"
            )
            if profile_industry != "general" and question_industry == profile_industry:
                resolution_business_id = profile_business_id
        guest_context = None
        if request.stateless_workflow:
            business_id = resolution_business_id
        elif is_guest:
            business_id, founder_profile, guest_context = _guest_chat_context(
                guest_history,
                latest_user_message,
                founder_profile,
                resolution_business_id,
            )
        else:
            business_id, founder_profile = _resolve_business_context(
                session_id,
                resolution_business_id,
                latest_user_message,
                founder_profile,
            )
        if authenticated_user and not request.stateless_workflow and not prior_financial_context.strip():
            stored_context = load_founder_context(
                session_id,
                business_id,
                recent_limit=20,
                **conversation_scope,
            )
            prior_financial_context = "\n".join(
                message["content"]
                for message in stored_context.get("recent_conversation", [])
                if message.get("role") == "user"
            )
        if business_id.startswith("topic:"):
            financial_industry = business_id.removeprefix("topic:").casefold()
        else:
            financial_industry = detect_business_industry(
                str(founder_profile.get("industry") or founder_profile.get("business_idea") or "")
            ).get("industry", "general")
            if financial_industry == "general":
                financial_industry = detect_business_industry(latest_user_message).get(
                    "industry", "general"
                )
        scoped_financial_context = scope_financial_context_to_industry(
            prior_financial_context,
            latest_user_message,
            financial_industry,
        )
        financial_history = financial_history_from_conversation(
            f"{scoped_financial_context}\n{latest_user_message}"
        )
        if guest_context is not None:
            founder_context = guest_context
        elif is_guest:
            founder_context = {"facts": {}}
        else:
            founder_context = load_founder_context(
                session_id, business_id, **conversation_scope
            )
        if request.stateless_workflow:
            founder_context["recent_conversation"] = []
            founder_context["extractive_summary"] = None
        if authenticated_user and not request.stateless_workflow:
            founder_profile = _confirmed_profile_from_context(founder_context)
            requested_language = request_profile.get("preferred_language")
            if (
                "preferred_language" not in founder_profile
                and isinstance(requested_language, str)
                and requested_language.strip()
            ):
                founder_profile["preferred_language"] = requested_language.strip()[:100]
            verified_name = _verified_founder_name(None, False, founder_context)
        elif authenticated_user:
            verified_name = _verified_founder_name(
                request_profile.get("name"),
                "name" in request_profile,
                founder_context,
            )
        else:
            verified_name = _verified_founder_name(
                request.founder_profile.get("name"),
                "name" in request.founder_profile,
                founder_context,
            )
        if verified_name is None:
            (founder_context.get("facts") or {}).pop("name", None)

        scheme_conversation_context = " ".join(
            item["content"]
            for item in safe_messages[-8:]
            if isinstance(item, dict)
            and isinstance(item.get("content"), str)
        )
        # Structured workflows return JSON and embed instructions that mention
        # schemes, so chat intent routing must never search for or rewrite them.
        intents = (
            []
            if request.stateless_workflow
            else detect_intents(latest_user_message, scheme_conversation_context)
        )
        scheme_matches = []
        scheme_index_status = None
        if "government_schemes" in intents:
            scheme_index_status = get_index_status()
            if scheme_index_status["indexed_documents"]:
                scheme_matches = match_schemes(
                    latest_user_message,
                    founder=founder_profile,
                    limit=3,
                )

        market_question = latest_user_message
        profile_location = founder_profile.get("location")
        if profile_location:
            market_question = f"{market_question}\nFounder-provided location: {profile_location}"
        market_product = (
            detect_commodity(latest_user_message)
            if "market_price" in intents else None
        )
        # A Plan uses only the founder's own figures. Mandi records for a word in the idea
        # ("mango") come from unrelated markets and were being quoted as its prices.
        # The founder's own selling price needs no raw-mango records either: they say nothing
        # about what customers pay and made the prompt longer than Gemma can read.
        market_context = None if request.plan_workflow or (
            not request.stateless_workflow and not needs_mandi_records(latest_user_message)
        ) else build_market_context([
            {"role": "user", "content": market_question}
        ])

        approved_scheme_recommendations = get_approved_scheme_recommendations(scheme_matches)
        # A pitch is spoken by the founder; other Plan results address them as "you".
        is_plan_pitch = request.plan_workflow == "pitch"
        if request.stateless_workflow:
            plan_financial_results = _calculate_plan_financial_results(
                request.plan_financial_inputs
            )
            context_package = {
                "intents": ["structured_plan_generation"],
                "founder_profile": {
                    key: value
                    for key, value in founder_profile.items()
                    if key in FOUNDER_PROFILE_KEYS
                    # The Plan request states its own business, place and budget. The
                    # saved profile may describe a different business.
                    and (
                        request.plan_workflow is None
                        or key == "preferred_language"
                        or (key == "name" and is_plan_pitch)
                    )
                },
                "business_intelligence": None,
                "relevant_history": {
                    "recent_conversation": [],
                    "extractive_summary": None,
                },
                "topic_switch": {"detected": False},
                "financial_results": (
                    {
                        "calculation_status": "deterministic_backend_calculation",
                        "results": plan_financial_results,
                    }
                    if plan_financial_results else None
                ),
                "scheme_evidence": [],
                "supported_scheme_recommendations": [],
                "scheme_abstention_required": False,
                "market_evidence": None,
                "data_policy": {
                    "unknowns_remain_unknown": True,
                    "financial_results_are_deterministic": True,
                },
            }
        else:
            context_package = build_context_package(
                question=latest_user_message,
                founder_context=founder_context,
                profile=founder_profile,
                financial_inputs={},
                financial_history=financial_history,
                financial_context_text=scoped_financial_context,
                scheme_matches=scheme_matches,
                market_evidence=market_context,
                market_product=market_product,
            )
        financial_results = context_package.get("financial_results")
        if (
            (conversation_scope or guest_context)
            and not financial_results
            and not context_package["topic_switch"].get("detected")
        ):
            # One chat is one topic, so a short follow-up ("explain step 2") gets its recent
            # messages, including Gemma's own answers.
            context_package["relevant_history"] = {
                "recent_conversation": founder_context["recent_conversation"][-6:],
                "extractive_summary": founder_context["extractive_summary"],
            }
        tailoring_results = (
            (financial_results.get("results") or {}).get("tailoring_performance")
            if isinstance(financial_results, dict) else None
        )
        if scheme_index_status is not None:
            context_package["scheme_index_status"] = {
                "indexed_documents": scheme_index_status["indexed_documents"],
                "collection": scheme_index_status["collection"],
                "embedding_model": scheme_index_status["embedding_model"],
                "embedding_model_digest": scheme_index_status["embedding_model_digest"],
            }

        prompt_context = compact_scheme_prompt_context(context_package)
        if market_context and not request.stateless_workflow:
            # The same records follow as their own message, so they are not sent twice.
            prompt_context = {**prompt_context, "market_evidence": None}

        def context_message(package):
            return {
                "role": "system",
                "content": (
                    "RELEVANT FOUNDER AND RETRIEVED CONTEXT (JSON):\n"
                    + json.dumps(package, ensure_ascii=False)
                    + "\nBACKEND-APPROVED SCHEME RECOMMENDATIONS: "
                    + json.dumps([
                        match.get("scheme", {}).get("scheme_name")
                        for match in approved_scheme_recommendations
                    ], ensure_ascii=False)
                    + "\nFOUNDER NAME STATUS: "
                    + (
                        "Verified founder name: "
                        + json.dumps(verified_name, ensure_ascii=False)
                        + ". Use only this name if addressing the founder."
                        if verified_name and (request.plan_workflow is None or is_plan_pitch)
                        else "No verified founder name is available. Do not address "
                             "the founder by name. Names appearing in examples, test "
                             "personas or unrelated conversation text are not the founder."
                    )
                    + ("" if request.plan_workflow else "\nPROFILE MERGE RULE: If founder_fact_conflicts is nonempty, "
                    "the account's existing confirmed facts remain current. Guest values "
                    "in that list are unresolved historical values, not replacements. "
                    "Ask for confirmation when a conflict matters; never silently choose "
                    "or overwrite either value."
                    + "\nUnavailable persisted founder facts are not established facts. "
                    "Do not infer or replace their missing values."
                    + "\nDo not recommend any scheme not in this approved list. "
                    "If the list is empty, provide no scheme-specific recommendation and "
                    "offer only clearly labelled general business planning advice. "
                    "Use only relevant context. Treat unknown or inferred values as "
                    "unconfirmed. Do not claim scheme eligibility or current application "
                    "status. Cite retrieved document names and PDF pages. Treat financial "
                    "results as deterministic and do not recalculate them.")
                ),
            }

        ollama_messages = [
            {
                "role": "system",
                "content": (
                    PLAN_WORKFLOW_SYSTEM_PROMPT
                    if request.stateless_workflow else SYSTEM_PROMPT
                ),
            },
            context_message(prompt_context),
        ]
        if tailoring_results:
            ollama_messages.append({
                "role": "system",
                "content": (
                    "FINANCIAL EXPLANATION TASK: The backend has already calculated the "
                    "authoritative results in financial_results. Do not recalculate, repeat "
                    "or invent any numbers, currency amounts, percentages or break-even counts. "
                    "Write a short, natural interpretation in the founder's language only. "
                    "Explain that the supplied costs show the current result but fabric/material "
                    "cost was not separately provided, so do not imply it is included or zero. "
                    "Recommend tracking actual per-order costs before increasing volume, then ask "
                    "whether fabric is included in the tailor payment. Do not label calculated "
                    "outputs as founder-provided. Backend will add the exact figures."
                ),
            })
        elif financial_results and request.plan_workflow is None:
            ollama_messages.append({
                "role": "system",
                "content": (
                    "FINANCIAL ACCURACY AND PROVENANCE: Backend financial_results are "
                    "authoritative. Do not recalculate or invent financial figures. Use "
                    "[Founder-provided] only for values explicitly supplied by the founder; "
                    "propose no amounts of your own. Give a brief interpretation and practical suggestions "
                    "without numbers; backend will append authoritative calculated figures."
                ),
            })
        if request.advisor_mode:
            ollama_messages.append({
                "role": "system",
                "content": f"Founder-selected advisor focus: {request.advisor_mode[:120]}.",
            })
        if market_context:
            ollama_messages.append({"role": "system", "content": market_context})
        reply_language = None
        advice_outline = ""
        price_question = None
        evaluates_idea = False
        # Schemes read from the indexed pages: Gemma explains them, the backend quotes them.
        quoted_schemes = [
            match for match in approved_scheme_recommendations if match.get("document_facts")
        ] if not financial_results and not request.stateless_workflow else []
        if not request.stateless_workflow:
            reply_language = answer_language(latest_user_message)
            start_advice = (
                not financial_results
                and "government_schemes" not in intents
                and not is_recall_question(latest_user_message)
                and is_start_question(latest_user_message)
            )
            # A request to evaluate the idea needs every topic, not the first few steps.
            evaluates_idea = (
                not financial_results
                and "government_schemes" not in intents
                and not requested_count(latest_user_message)
                and is_idea_evaluation(latest_user_message)
            )
            start_advice = start_advice and not evaluates_idea
            question_industry = detect_business_industry(latest_user_message).get("industry", "general")
            is_food = bool(FOOD_RE.search(latest_user_message)) or (
                question_industry == "general"
                and bool(FOOD_RE.search(str(founder_profile.get("business_idea") or "")))
            )
            ollama_messages.append({
                "role": "system",
                "content": answer_format_rules(
                    latest_user_message, reply_language, start_advice, is_food
                ),
            })
            # A very long message has its own detail; the outline would only crowd it.
            if start_advice and len(latest_user_message) <= 1500:
                advice_outline = start_advice_outline(latest_user_message, reply_language, is_food)
            elif evaluates_idea:
                advice_outline = assessment_outline(reply_language, is_food)
            elif quoted_schemes:
                advice_outline = scheme_answer_outline(
                    latest_user_message, quoted_schemes, reply_language
                )
            # With the founder's own figures in the question, those figures are worked through instead.
            elif (
                not financial_results
                and "government_schemes" not in intents
                and not is_recall_question(latest_user_message)
                and not re.search(r"\d", latest_user_message)
            ):
                price_question = own_price_question(latest_user_message)
                if price_question:
                    advice_outline = price_advice_outline(
                        price_question, reply_language, is_food,
                        price_item(f"{latest_user_message} {founder_profile.get('business_idea') or ''}"),
                    )
        ollama_messages.append({"role": "user", "content": latest_user_message})

        def fit_chat_messages(messages, background_limit=None, share=1):
            """Return messages that leave room for the answer, and whether the question was cut."""
            # Recorded answers stay under 1,400 tokens; a longer one is retried once.
            prompt_limit = int((CHAT_CONTEXT_TOKENS - min(request.response_tokens, 1500)) * share)

            def with_parts(package, question):
                return [
                    messages[0], context_message(package), *messages[2:-1],
                    {"role": "user", "content": question + advice_outline},
                ]

            package = fit_chat_context(
                prompt_context,
                lambda candidate: estimate_prompt_tokens(
                    with_parts(candidate, latest_user_message)
                ) <= min(prompt_limit, background_limit or prompt_limit),
            )
            question = shorten_question(
                latest_user_message,
                lambda candidate: estimate_prompt_tokens(
                    with_parts(package, candidate)
                ) <= prompt_limit,
            )
            return with_parts(package, question), question != latest_user_message

        question_shortened = False
        if not request.stateless_workflow:
            ollama_messages, question_shortened = fit_chat_messages(ollama_messages)

        generation_error = None
        reply = ""
        ollama_options = {
            "temperature": 0.2,
            "num_ctx": CHAT_CONTEXT_TOKENS,
            "num_predict": request.response_tokens,
            "top_p": 0.9,
            "repeat_penalty": 1.08,
        }
        ollama_request = {
            "model": MODEL_NAME,
            "messages": ollama_messages,
            "stream": False,
            **(
                {"format": _plan_output_format(request.plan_workflow, request.plan_action)}
                if request.stateless_workflow else {}
            ),
            "options": ollama_options,
        }
        ollama_response = None
        data = None
        for attempt in range(2):
            try:
                ollama_response = requests.post(
                    OLLAMA_URL,
                    json=ollama_request,
                    timeout=300,
                )
                ollama_response.raise_for_status()
            except requests.HTTPError as error:
                error_response = error.response
                error_text = error_response.text[:300] if error_response is not None else ""
                logging.getLogger(__name__).warning(
                    "Ollama refused a request: HTTP %s %s",
                    getattr(error_response, "status_code", "?"), error_text,
                )
                if (
                    not request.stateless_workflow and attempt == 0
                    and re.search(r"prompt is longer than the context|exceeds?\b.{0,40}\bcontext", error_text, re.I)
                ):
                    # The token count is an estimate and text full of digits needs more, so
                    # ask once more with a clearly smaller prompt.
                    ollama_request["messages"], question_shortened = fit_chat_messages(
                        ollama_messages, share=0.75
                    )
                    continue
                repeat_limit_hit = (
                    error_response is not None
                    and error_response.status_code >= 500
                    and "prediction aborted, token repeat limit reached"
                    in error_response.text.casefold()
                )
                if not request.stateless_workflow or attempt > 0 or not repeat_limit_hit:
                    generation_error = error
                    break

                ollama_request["messages"] = [
                    *ollama_messages,
                    {
                        "role": "system",
                        "content": (
                            "RETRY: The previous generation repeated content and stopped. "
                            "Return one concise, complete JSON object with each requested "
                            "field exactly once. Keep unknowns explicitly unknown; do not "
                            "invent facts or omit required sections."
                        ),
                    },
                ]
                ollama_options["temperature"] = 0.35
                ollama_options["repeat_penalty"] = 1.15
                continue
            except (requests.RequestException, ValueError, TypeError) as error:
                generation_error = error
                break
            try:
                data = ollama_response.json()
            except (ValueError, TypeError) as error:
                generation_error = error
                break
            if not isinstance(data, dict):
                generation_error = TypeError("Gemma returned an invalid response object")
                break
            response_incomplete = (
                (data.get("done_reason") not in (None, "stop", "completed"))
                or not data.get("done", True)
            )
            if request.stateless_workflow and attempt == 0 and response_incomplete:
                ollama_request["messages"] = [
                    *ollama_messages,
                    {
                        "role": "system",
                        "content": (
                            "RETRY: The previous response was cut off. Regenerate the "
                            "complete JSON object from the beginning, with each requested "
                            "field exactly once and concise content. Keep unknowns explicitly "
                            "unknown; do not invent facts or omit required sections."
                        ),
                    },
                ]
                ollama_options["temperature"] = 0.35
                ollama_options["repeat_penalty"] = 1.15
                ollama_options["num_predict"] = min(
                    request.response_tokens + 800,
                    5000,
                )
                continue
            if attempt == 0 and data.get("done_reason") == "length":
                # The answer ran out of room, so ask once more with less background.
                shorter, question_shortened = fit_chat_messages(
                    ollama_messages,
                    background_limit=int(estimate_prompt_tokens(ollama_messages) * 0.75),
                )
                ollama_request["messages"] = [
                    *shorter[:-1],
                    {
                        "role": "system",
                        "content": (
                            "RETRY: The previous answer was cut off. Answer the founder's "
                            "question completely in no more than 250 words. Keep every "
                            "evidence, citation and accuracy rule above."
                        ),
                    },
                    shorter[-1],
                ]
                continue
            if (
                attempt == 0 and reply_language == "hi" and data.get("done_reason") in (None, "stop")
                and ignores_hindi(str((data.get("message") or {}).get("content") or ""))
            ):
                ollama_request["messages"] = [
                    *ollama_messages[:-1],
                    {
                        "role": "system",
                        "content": "RETRY: The previous answer was in English. Write it again completely in Hindi (Devanagari).",
                    },
                    ollama_messages[-1],
                ]
                continue
            break

        if generation_error is None and ollama_response is not None:
            try:
                reply = data.get("message", {}).get("content")
                if not isinstance(reply, str) or not reply.strip():
                    generation_error = HTTPException(
                        status_code=502, detail="Gemma returned an empty response"
                    )
                done_reason = data.get("done_reason")
                if done_reason and done_reason not in ("stop", "completed"):
                    generation_error = HTTPException(
                        status_code=502,
                        detail=f"Gemma generation ended before completion: {done_reason}",
                    )
                if not data.get("done", True):
                    generation_error = HTTPException(
                        status_code=502, detail="Gemma generation remained incomplete"
                    )
            except (ValueError, TypeError) as error:
                generation_error = error

        if generation_error:
            if not financial_results:
                if isinstance(generation_error, HTTPException):
                    raise generation_error
                if isinstance(generation_error, requests.RequestException):
                    error_response = getattr(generation_error, "response", None)
                    if (
                        request.stateless_workflow
                        and error_response is not None
                        and "prediction aborted, token repeat limit reached"
                        in error_response.text.casefold()
                    ):
                        raise HTTPException(
                            status_code=502,
                            detail=(
                                "Gemma repeated content and could not complete the "
                                "Plan response. Please try again."
                            ),
                        ) from generation_error
                    raise generation_error
                raise HTTPException(status_code=502, detail="Gemma returned an invalid response")
            reply = ""
        if "government_schemes" in intents:
            reply, response_validated = validate_scheme_response(reply, scheme_matches)
            if quoted_schemes:
                if not response_validated:
                    reply = ""
            elif response_validated and scheme_matches:
                reply = enforce_scheme_citations(reply, approved_scheme_recommendations)
        if not request.stateless_workflow:
            if not financial_results and "government_schemes" not in intents:
                reply = keep_requested_count(reply, requested_count(latest_user_message))
            founder_messages = [*prior_user_messages, latest_user_message]
            if authenticated_user and scoped_financial_context:
                founder_messages.insert(0, scoped_financial_context)
            told = founder_facts(founder_profile, founder_messages)
            has_price_records = bool(
                market_context
                and "NO MATCHING RECORD" not in market_context
                and "LOOKUP FAILED" not in market_context
            ) or bool(
                (context_package.get("business_intelligence") or {}).get(
                    "recorded_local_price_records"
                )
            )
            founder_text = "\n".join([
                *founder_messages,
                *(str(value) for value in founder_profile.values()),
            ])
            # Gemma's text is checked first; the backend adds its own figures afterwards.
            reply = check_reply_provenance(
                reply,
                founder_text=founder_text,
                evidence_text="\n".join([
                    market_context or "",
                    json.dumps(
                        [
                            scheme_matches,
                            financial_results,
                            context_package.get("business_intelligence"),
                        ],
                        ensure_ascii=False,
                        default=str,
                    ),
                ]),
                has_price_records=has_price_records,
                question=latest_user_message,
            )
            if price_question:
                reply = remove_invented_price_examples(reply, founder_text)
            amounts_before = len(amounts_in(reply))
            if quoted_schemes:
                # Scheme figures are checked against the documents, not against saved calculations.
                reply = check_scheme_explanation(reply, quoted_schemes, founder_text)
                amounts_before = 0
            else:
                reply = validate_financial_response(
                    reply,
                    financial_results,
                    question=latest_user_message,
                    founder_values=financial_history.get("_founder_values", []),
                    founder_budget=told["budget"],
                    language=reply_language,
                )
            if reply_language == "hi":
                reply = tidy_hindi_answer(reply)
            if evaluates_idea:
                reply = finish_assessment(
                    reply, founder_text, founder_profile, reply_language, is_food
                )
            if start_advice and is_food:
                reply = add_food_safety_note(reply, reply_language == "hi")
            if (
                not financial_results
                and not price_question
                and not evaluates_idea
                and (start_advice or len(amounts_in(reply)) < amounts_before)
                and not is_recall_question(latest_user_message)
                and not detect_financial_intents(latest_user_message)
            ):
                reply = add_missing_cost_note(
                    reply,
                    reply_language == "hi",
                    gave_costs=any(
                        amount != told["budget"]
                        for message in founder_messages for amount in amounts_in(message)
                    ),
                    start_advice=start_advice,
                )
            if quoted_schemes:
                reply = (
                    f"{reply.strip() or scheme_opening(quoted_schemes, reply_language)}\n\n"
                    + scheme_facts_block(quoted_schemes, reply_language)
                )
            if is_recall_question(latest_user_message):
                reply = complete_recall_answer(reply, latest_user_message, told)
            if not financial_results and not evaluates_idea and "government_schemes" not in intents:
                reply = show_step_numbers(reply)
            if price_question == "pricing" and reply_language != "hi" and reply.strip():
                reply = f"{end_after_price_steps(reply).rstrip()}\n\n" + pricing_formulas(
                    price_item(f"{latest_user_message} {founder_profile.get('business_idea') or ''}")
                )
        reply = _sanitize_unverified_founder_name(reply, verified_name)
        saved_records = ((financial_results or {}).get("results") or {}).get("saved_selling_price_records")
        if saved_records:
            # Saved records are read from the full message, not from Gemma's shortened copy.
            reply += unread_saved_records_note(
                request.user_question or latest_user_message, len(saved_records), reply_language
            )
        elif question_shortened and reply:
            reply += (
                "\n\nध्यान दें: आपका संदेश बहुत लंबा था, इसलिए मैंने उसका शुरू और अंत का भाग पढ़ा। "
                "कोई ज़रूरी बात छूटी हो तो उसे छोटे संदेश में भेजें।"
                if re.search(r"[\u0900-\u097f]", latest_user_message)
                else "\n\nNote: your message was very long, so I used its beginning and end. "
                     "If I missed something important, send it in a shorter message."
            )

        if authenticated_user and not request.stateless_workflow:
            save_conversation(
                session_id,
                business_id,
                (
                    [{"role": "user", "content": latest_user_message}]
                    if conversation_scope else safe_messages
                ) + [{"role": "assistant", "content": reply}],
                latest_user_message,
                **conversation_scope,
            )
        answer_count = (
            complete_guest_answer(session_id, reservation_id)
            if is_guest
            else get_guest_answer_count(session_id)
        )
        completed = True
        return {
            "success": True,
            "model": MODEL_NAME,
            "market_lookup_performed": market_context is not None,
            "business_intelligence_loaded": context_package["business_intelligence"] is not None,
            "reply": reply,
            "deterministic_financial_context_used": bool(context_package["financial_results"]),
            "scheme_evidence_count": len(scheme_matches),
            "approved_scheme_recommendations": [
                {
                    "scheme_name": match.get("scheme", {}).get("scheme_name"),
                    "eligibility_assessment": match.get("eligibility_classification"),
                    "relevance_evaluation": match.get("relevance_evaluation"),
                    "source_references": match.get("source_records", []),
                }
                for match in approved_scheme_recommendations
            ],
            "scheme_evidence": [
                {
                    "scheme_name": match.get("scheme", {}).get("scheme_name"),
                    "department": match.get("scheme", {}).get("ministry"),
                    "implementing_agency": match.get("scheme", {}).get("implementing_agency"),
                    "benefit_details": match.get("scheme", {}).get("benefit_details"),
                    "eligibility_assessment": match.get("eligibility_classification"),
                    "eligibility_conditions": match.get("eligibility_conditions_evidence"),
                    "recommendation_suitable": match.get("recommendation_suitable", False),
                    "missing_founder_information": match.get("missing_founder_information", []),
                    "application_status": match.get("scheme", {}).get("application_status"),
                    "official_application_url": match.get("scheme", {}).get("application_url"),
                    "official_source_url": match.get("scheme", {}).get("official_source_url"),
                    "evidence_relevance": match.get("relevance_score"),
                    "source_references": match.get("source_records", []),
                    "passages": match.get("evidence", []),
                }
                for match in scheme_matches
            ],
            "guest_answers_used": answer_count if is_guest else None,
            "guest_answers_remaining": (
                max(0, GUEST_ANSWER_LIMIT - answer_count)
                if is_guest else None
            ),
            "authenticated": not is_guest,
            "guest_limit_applies": is_guest,
            "claimed_guest_answers_used": answer_count if not is_guest else None,
        }
    except requests.RequestException as error:
        raise HTTPException(status_code=502, detail="Could not connect to the Gemma model") from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    finally:
        if not completed and is_guest:
            release_guest_answer(session_id, reservation_id)
        if not completed and conversation_scope:
            # Gemma gave no answer, but the founder's message still belongs to the chat.
            try:
                save_conversation(
                    session_id,
                    business_id,
                    [{"role": "user", "content": latest_user_message}],
                    latest_user_message,
                    **conversation_scope,
                )
            except (sqlite3.Error, PermissionError):
                logging.getLogger(__name__).exception("Could not save the unanswered message")


# --------------------------------------------------
# DIRECT AGMARKNET PRICE SEARCH
# --------------------------------------------------

@app.post("/api/prices/mandi")
def get_mandi_prices(request: PriceSearchRequest):

    try:
        results = search_mandi_prices(
            commodity=request.commodity.strip(),
            state=request.state,
            district=request.district
        )

        return {
            "success": True,
            "source": "AGMARKNET",
            "price_type": "Wholesale mandi reference",
            "results_count": len(results),
            "results": results
        }

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Could not retrieve mandi prices"
        )

# --------------------------------------------------
# BUSINESS COSTING CALCULATOR
# --------------------------------------------------

@app.post("/api/business/financial-calculate")
def calculate_financial(request: FinancialCalculationRequest):
    try:
        inputs = request.inputs

        if request.calculation == "startup":
            startup_fields = (
                "equipment", "tools", "raw_materials", "packaging", "registration",
                "rent_deposit", "marketing", "transport", "technology", "other",
                "working_capital",
            )
            if not any(inputs.get(key) is not None and inputs.get(key) != "" for key in startup_fields):
                raise HTTPException(status_code=400, detail="At least one startup cost or working capital amount is required")
            result = calculate_startup_budget(inputs)
        elif request.calculation == "selling_price":
            method = inputs.get("method", "markup")
            required = ["cost_per_unit"]
            required.append(
                "target_margin_percent" if method == "margin" else "markup_percent"
            )
            missing = [key for key in required if inputs.get(key) is None or inputs.get(key) == ""]
            if missing:
                raise HTTPException(status_code=400, detail=f"Missing required inputs: {', '.join(missing)}")
            result = calculate_selling_price(
                cost_per_unit=inputs.get("cost_per_unit", 0),
                method=method,
                markup_percent=inputs.get("markup_percent", 0),
                target_margin_percent=inputs.get("target_margin_percent", 0)
            )
        elif request.calculation == "profit_loss":
            missing = [
                key for key in ("units_sold", "selling_price", "cost_per_unit")
                if inputs.get(key) is None or inputs.get(key) == ""
            ]
            if missing:
                raise HTTPException(status_code=400, detail=f"Missing required inputs: {', '.join(missing)}")
            result = calculate_profit_loss(
                units_sold=inputs.get("units_sold", 0),
                selling_price=inputs.get("selling_price", 0),
                cost_per_unit=inputs.get("cost_per_unit", 0),
                operating_expenses=inputs.get("operating_expenses", {})
            )
        elif request.calculation == "break_even":
            missing = [
                key for key in ("fixed_costs", "selling_price", "variable_cost")
                if inputs.get(key) is None or inputs.get(key) == ""
            ]
            if missing:
                raise HTTPException(status_code=400, detail=f"Missing required inputs: {', '.join(missing)}")
            result = calculate_break_even(
                fixed_costs=inputs.get("fixed_costs", 0),
                selling_price=inputs.get("selling_price", 0),
                variable_cost=inputs.get("variable_cost", 0)
            )
        elif request.calculation == "cash_flow":
            inflows = inputs.get("inflows", {})
            outflows = inputs.get("outflows", {})
            if not isinstance(inflows, dict) or not isinstance(outflows, dict):
                raise HTTPException(status_code=400, detail="Cash inflows and outflows must be objects")
            if inputs.get("opening_cash") is None or inputs.get("opening_cash") == "":
                raise HTTPException(status_code=400, detail="Opening cash is required")
            if not any(value is not None and value != "" for value in (*inflows.values(), *outflows.values())):
                raise HTTPException(status_code=400, detail="At least one cash inflow or outflow is required")
            result = calculate_cash_flow(
                opening_cash=inputs.get("opening_cash", 0),
                inflows=inflows,
                outflows=outflows
            )
        elif request.calculation == "unit_economics":
            result = calculate_unit_economics_context(inputs)
        elif request.calculation == "scenario_comparison":
            result = calculate_scenarios(inputs.get("scenarios", inputs))
        elif request.calculation == "multi_month_cash_flow":
            months = inputs.get("months", [])
            if not isinstance(months, list):
                raise HTTPException(status_code=400, detail="Cash flow months must be a list")
            if inputs.get("opening_cash") is None or inputs.get("opening_cash") == "":
                raise HTTPException(status_code=400, detail="Opening cash is required")
            has_flow = any(
                isinstance(month, dict)
                and any(
                    isinstance(month.get(group), dict)
                    and any(value is not None and value != "" for value in month[group].values())
                    for group in ("inflows", "outflows")
                )
                for month in months
            )
            if not has_flow:
                raise HTTPException(status_code=400, detail="At least one cash inflow or outflow is required")
            result = calculate_multi_month_cash_flow(
                opening_cash=inputs.get("opening_cash", 0),
                months=months,
            )
        else:
            raise HTTPException(status_code=400, detail="Unsupported calculation type")

        return {"success": True, "calculation": request.calculation, "result": result}

    except HTTPException:
        raise
    except (TypeError, ValueError) as error:
        raise HTTPException(status_code=400, detail=str(error))
    except Exception:
        raise HTTPException(status_code=500, detail="Could not calculate financial result")


@app.post("/api/business/calculate-cost")
def calculate_business_cost(request: CostingRequest):

    try:
        result = calculate_unit_economics(
            material_cost=request.material_cost,
            labour_cost=request.labour_cost,
            packaging_cost=request.packaging_cost,
            transport_cost=request.transport_cost,
            overhead_cost=request.overhead_cost,
            units_produced=request.units_produced,
            selling_price_per_unit=request.selling_price_per_unit
        )

        return {
            "success": True,
            "calculation": result
        }

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error)
        )

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Could not calculate business costs"
        )
