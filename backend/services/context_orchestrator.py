"""Routes advisor questions to only the relevant profile, evidence, and calculators."""

from __future__ import annotations

import re
from typing import Any

from backend.services.business_intelligence import (
    build_business_intelligence_context,
    detect_business_industry,
)
from backend.services.financial_context import extract_financial_facts
from backend.services.financial_intelligence import calculate_advisor_financial_context
from backend.services.response_provenance import explains_price_process


INTENT_PATTERNS = {
    "idea_generation": re.compile(r"\b(?:business idea|ideas to start|what business|start a business)\b|व्यवसाय का विचार|कारोबार शुरू", re.I),
    "idea_validation": re.compile(r"\b(?:validate|test|feasible|viability|idea evaluation)\b|विचार.*(?:परख|जाँच)", re.I),
    "business_planning": re.compile(r"\b(?:business plan|action plan|launch plan|business model)\b|व्यवसाय योजना|बिज़नेस प्लान", re.I),
    "market_research": re.compile(r"\b(?:market research|market size|customer demand|competitors?)\b|बाज़ार शोध|ग्राहक मांग", re.I),
    "market_price": re.compile(r"\b(?:price|rate|mandi|wholesale|market price|AGMARKNET)\b|मंडी|बाज़ार भाव|कीमत", re.I),
    "sourcing": re.compile(r"\b(?:supplier|sourcing|procure|raw material|where to buy)\b|आपूर्तिकर्ता|कच्चा माल|कहाँ से खरीद", re.I),
    "costing": re.compile(r"\b(?:cost|costing|unit economics|cost per unit|raw material)\b|लागत|खर्च", re.I),
    "pricing": re.compile(r"\b(?:selling price|markup|target margin|price my product)\b|बिक्री मूल्य|कीमत तय", re.I),
    "profitability": re.compile(
        r"\b(?:profit|profitable|profitability|loss|contribution|financial performance|"
        r"business finances|understand my finances|calculate my finances|calculate)\b|"
        r"लाभ|नुकसान|मुनाफ़ा",
        re.I,
    ),
    "break_even": re.compile(r"\b(?:break[- ]?even|breakeven)\b|ब्रेक.?ईवन", re.I),
    "cash_flow": re.compile(r"\b(?:cash flow|cash position|working capital)\b|नकदी प्रवाह|कार्यशील पूंजी", re.I),
    "government_schemes": re.compile(
        r"(?<!colour )(?<!color )\bschemes?\b|"
        r"\b(?:yojanas?|subsid(?:y|ies)|grants?|credit guarantees?|PMFME|CGTMSE|"
        r"Startup India|MUDRA|PMEGP)\b|"
        r"\b(?:government|govt\.?|sarkari|collateral[- ]free|subsidi[sz]ed)\s+(?:[\w-]+\s+){0,2}"
        r"(?:loans?|funding|funds?|finance|financial (?:help|support|assistance))\b|"
        r"सरकारी\s*(?:योजना|ऋण|लोन|मदद|सहायता)|मुद्रा\s*(?:योजना|ऋण|लोन)|सब्सिडी|अनुदान",
        re.I,
    ),
    "registration": re.compile(r"\b(?:udyam|msme registration|company registration|register my business)\b|उद्यम पंजीकरण|रजिस्ट्रेशन", re.I),
    "compliance": re.compile(r"\b(?:gst|fssai|licen[cs]e|compliance|tax registration)\b|अनुपालन|लाइसेंस|जीएसटी", re.I),
    "marketing": re.compile(r"\b(?:marketing|promotion|brand awareness|social media)\b|विपणन|प्रचार", re.I),
    "customer_acquisition": re.compile(r"\b(?:customer acquisition|cac|find customers|first customers)\b|ग्राहक कैसे पाएँ", re.I),
    "growth_strategy": re.compile(r"\b(?:grow|growth|scale|expand|increase sales)\b|बढ़ाएँ|विस्तार", re.I),
    "scenario_comparison": re.compile(r"\b(?:scenario|conservative|optimistic|compare outcomes)\b|परिदृश्य", re.I),
}

FINANCIAL_INTENTS = {
    "costing", "pricing", "profitability", "break_even", "cash_flow",
    "scenario_comparison", "startup_budget", "customer_acquisition",
    "unit_economics", "product_costing", "selling_price", "profit_loss", "scenarios",
}


# Total retrieved passage text that fits the model context with the system prompt.
SCHEME_PROMPT_PASSAGE_CHARS = 5000

# "Loans for women entrepreneurs" asks what support exists; "interest on my
# business loan" does not. Only the first kind should search scheme documents.
FUNDING_SUPPORT_PATTERN = re.compile(
    r"\b(?:loans?|funding|financial (?:help|support|assistance))\s+"
    r"(?:(?:is|are)\s+)?(?:available\s+)?(?:for|to (?:start|open|launch|set up|grow|expand))\s+"
    r"(?:[\w-]+\s+){0,4}(?:business(?:es)?|shop|bakery|start-?ups?|enterprises?|"
    r"entrepreneurs?|founders?|msmes?|self[- ]help groups?|shgs?|women)\b",
    re.I,
)
UNRELATED_LOAN_PATTERN = re.compile(
    r"\b(?:interest|emis?|repay(?:ing|ments?)?|instal?lments?|calculate|record|"
    r"cash flow|(?:personal|home|car|gold|education|student) loans?)\b",
    re.I,
)


SCHEME_FOLLOWUP_PATTERN = re.compile(
    r"\b(?:am i eligible|eligible for|eligibility|application|applications open|"
    r"apply|how do i apply|documents required|required documents|benefits? will|"
    r"bihar scheme|state scheme|which scheme is best|scheme is best)\b|"
    r"क्या.*पात्र|आवेदन.*खुल|कैसे.*आवेदन|आवेदन.*क्या चाहिए|बिहार.*योजना",
    re.I,
)


def detect_intents(question: str, conversation_context: str = "") -> list[str]:
    text = " ".join(part for part in (question or "", conversation_context or "") if part)
    intents = [name for name, pattern in INTENT_PATTERNS.items() if pattern.search(question)]
    if (
        "government_schemes" not in intents
        and FUNDING_SUPPORT_PATTERN.search(question)
        and not UNRELATED_LOAN_PATTERN.search(question)
    ):
        intents.append("government_schemes")
    # A short scheme follow-up is scheme-related only if recent conversation
    # actually establishes a scheme discussion. It must not infer this from
    # unrelated history.
    if SCHEME_FOLLOWUP_PATTERN.search(question) and re.search(
        r"(?i)\b(?:schemes?|yojanas?|योजना|subsid(?:y|ies)|grants?|PMFME|CGTMSE|"
        r"Startup India|MUDRA|PMEGP)\b",
        conversation_context,
    ):
        intents.append("government_schemes")
    if re.search(r"\b(?:startup budget|initial investment|startup capital)\b", question, re.I):
        intents.append("startup_budget")
    return list(dict.fromkeys(intents or ["general_advice"]))


def _value(facts: dict[str, Any], key: str) -> Any:
    record = facts.get(key)
    if isinstance(record, dict):
        return record.get("value")
    return None


def _is_topic_switch(question: str, founder_context: dict[str, Any]) -> dict[str, Any]:
    facts = founder_context.get("facts") or {}
    saved_industry = _value(facts, "industry")
    if not saved_industry:
        return {"detected": False}
    current = detect_business_industry(question)
    saved = detect_business_industry(str(saved_industry))
    current_industry = current.get("industry", "general")
    saved_key = saved.get("industry", "general")
    confident_topic = (
        current_industry != "general"
        and current.get("classification_status") != "needs_confirmation"
    )
    switched = confident_topic and current_industry != saved_key
    return {
        "detected": switched,
        "current_industry": current_industry if confident_topic else None,
        "saved_industry": saved_key,
        "note": (
            "The question appears to concern a different industry. "
            "Unrelated business facts and history were excluded."
            if switched else None
        ),
    }


def build_context_package(
    question: str,
    founder_context: dict[str, Any],
    profile: dict[str, Any],
    financial_inputs: dict[str, Any] | None = None,
    scheme_matches: list[dict[str, Any]] | None = None,
    market_evidence: str | None = None,
    market_product: str | None = None,
    financial_history: dict[str, Any] | None = None,
    financial_context_text: str = "",
) -> dict[str, Any]:
    intents = detect_intents(question)
    topic_switch = _is_topic_switch(question, founder_context)
    business_facts = founder_context.get("facts") or {}
    recent = founder_context.get("recent_conversation") or []
    summary = founder_context.get("extractive_summary")
    if topic_switch["detected"]:
        business_facts = {
            key: value
            for key, value in business_facts.items()
            if key in {
                "name", "preferred_language", "location", "city", "state",
                "budget", "business_stage", "skills", "equipment",
                "target_customers", "goal",
            }
        }
        recent = []
        summary = None
    else:
        current_industry = topic_switch.get("current_industry")
        if not current_industry:
            current_industry = topic_switch.get("saved_industry")
        if not current_industry or current_industry == "general":
            current_industry = next(
                (
                    detected
                    for item in reversed(recent)
                    if (detected := detect_business_industry(
                        item.get("content", "")
                    ).get("industry", "general")) != "general"
                ),
                "general",
            )
        relevant_messages = []
        unrelated_topics = False
        for item in recent:
            if item.get("role") != "user":
                continue
            message_industry = detect_business_industry(item.get("content", "")).get(
                "industry", "general"
            )
            if message_industry in {"general", current_industry}:
                relevant_messages.append(item)
            else:
                unrelated_topics = True
        recent = relevant_messages
        if unrelated_topics:
            summary = None

    profile_context = {
        key: value
        for key, value in business_facts.items()
        if key in {
            "name", "preferred_language", "location", "city", "state", "business_idea", "industry",
            "business_stage", "budget", "skills", "equipment", "target_customers", "goal",
        }
    }

    business_intelligence = None
    if any(intent in intents for intent in (
        "idea_generation", "idea_validation", "business_planning", "market_research",
        "market_price", "sourcing", "marketing", "customer_acquisition", "growth_strategy",
        "general_advice",
    )):
        business_intelligence = build_business_intelligence_context(
            founder_message=question,
            business_description=(
                ""
                if topic_switch["detected"]
                else " ".join(
                    str(profile.get(key) or "")
                    for key in ("business", "business_type", "industry", "stage", "goal")
                )
            ),
            location=str(profile.get("location") or ""),
            product_name=market_product,
        )

    financial = None
    has_comparison_history = bool(financial_history) and bool(
        re.search(r"\b(?:compare|comparison|earlier|previous|before and after)\b", question, re.I)
    )
    current_financial_facts = extract_financial_facts(question)
    has_current_financial_fact = any(
        key in current_financial_facts
        for key in (
            "units", "sellingPrice", "variableCostPerUnit", "materialCost",
            "labourCost", "transportCost", "fixedCosts", "rent", "salaries",
        )
    )
    if (
        any(intent in intents for intent in FINANCIAL_INTENTS)
        or has_comparison_history
        or has_current_financial_fact
        or re.search(
            r"\bsaved (?:calculation )?records?\b|\brecord summary\b",
            question,
            re.I,
        )
    ):
        financial = calculate_advisor_financial_context(
            financial_inputs or {},
            question,
            financial_history=financial_history or {},
            financial_context_text=financial_context_text,
        )
        if explains_price_process(question) and not any(
            isinstance(result, dict) and not result.get("missing_inputs")
            for result in ((financial or {}).get("results") or {}).values()
        ):
            # The founder wants the method explained; no figures exist to calculate with yet.
            financial = None

    relevant_history = {
        "recent_conversation": recent[-6:],
        "extractive_summary": summary,
    }
    if not any(intent in intents for intent in (
        "idea_generation", "idea_validation", "business_planning", "market_research",
        "sourcing", "marketing", "customer_acquisition", "growth_strategy",
        "government_schemes", "registration", "compliance",
    )):
        relevant_history = {"recent_conversation": [], "extractive_summary": None}

    suitable_matches = []
    for match in (scheme_matches or []):
        name = str((match.get("scheme") or {}).get("scheme_name") or "").casefold()
        if "udyam registration" in name:
            continue
        if (
            match.get("recommendation_suitable") is True
            and match.get("eligibility_classification") in {
                "eligible_supported_by_evidence",
                "potentially_relevant_eligibility_unverified",
            }
        ):
            suitable_matches.append(match)
    result: dict[str, Any] = {
        "intents": intents,
        "founder_profile": profile_context,
        "founder_fact_conflicts": founder_context.get("fact_conflicts") or [],
        "unavailable_founder_facts": founder_context.get("unavailable_facts") or [],
        "business_intelligence": business_intelligence,
        "relevant_history": relevant_history,
        "topic_switch": topic_switch,
        "financial_results": financial,
        "scheme_evidence": scheme_matches or [],
        "supported_scheme_recommendations": suitable_matches,
        "scheme_abstention_required": bool("government_schemes" in intents and not suitable_matches),
        "scheme_state_coverage": (
            "The current indexed scheme collection is central-government-focused. "
            "Do not claim that Bihar or other state schemes were found unless an exact "
            "retrieved source is present."
            if "government_schemes" in intents else None
        ),
        "market_evidence": market_evidence if "market_price" in intents else None,
        "data_policy": {
            "unknowns_remain_unknown": True,
            "eligibility_not_guaranteed": True,
            "historical_prices_not_live": True,
        },
    }
    return result


def _scheme_facts_for_prompt(match: dict[str, Any]) -> dict[str, Any]:
    """Send Gemma one short, page-numbered list of quoted facts for a scheme.

    The full match repeats the same text for the Schemes page in several shapes.
    """
    facts = match.get("document_facts")
    if not facts:
        return match
    scheme = match.get("scheme") or {}
    fact_pages = {
        (item["source_document"], item["page_number"])
        for items in facts.values() for item in items
    }

    def quoted(field: str, limit: int) -> list[str]:
        return [
            f"{item['text'][:420]} ({item['source_document']}, Page {item['page_number']})"
            for item in facts.get(field, [])[:limit]
        ]

    summary = {
        "scheme_name": scheme.get("scheme_name"),
        "ministry": scheme.get("ministry"),
        "what_it_supports": quoted("supports", 2),
        "who_the_document_says_can_apply": quoted("eligibility", 10),
        "benefits_in_the_document": quoted("benefits", 6),
        "important_conditions": quoted("conditions", 3),
        "how_to_apply": quoted("application_process", 2) or "Not stated in the retrieved document",
        "required_documents": "No list of documents in the retrieved pages",
        "documented_period": quoted("documented_period", 1),
        "documented_end_date": match.get("documented_end"),
        "why_it_may_be_relevant": [note[0] for note in match.get("relevance_reasons", [])],
        "founder_must_confirm": [note[0] for note in match.get("needs_confirmation", [])],
        "official_page": scheme.get("official_source_url"),
    }
    return {
        "facts": {key: value for key, value in summary.items() if value},
        "scheme": {"scheme_name": scheme.get("scheme_name")},
        "evidence": [
            item for item in match.get("evidence") or []
            if (item.get("source_document"), item.get("page_number")) not in fact_pages
        ],
    }


def compact_scheme_prompt_context(context_package: dict[str, Any]) -> dict[str, Any]:
    """Copy the context for the prompt, sending each scheme passage once and bounded.

    Full passages for several schemes exceed the model context window, which makes
    Ollama reject the request. The original package and matches are left unchanged.
    """
    matches = context_package.get("scheme_evidence") or []
    if not matches:
        return context_package
    matches = [_scheme_facts_for_prompt(match) for match in matches]
    passage_count = sum(len(match.get("evidence") or []) for match in matches)
    passage_limit = SCHEME_PROMPT_PASSAGE_CHARS // max(1, passage_count)
    return {
        **context_package,
        "scheme_evidence": [
            {
                **match,
                "evidence": [
                    {**item, "passage": str(item.get("passage") or "")[:passage_limit]}
                    for item in (match.get("evidence") or [])
                ],
            }
            for match in matches
        ],
        "supported_scheme_recommendations": [
            (match.get("scheme") or {}).get("scheme_name")
            for match in (context_package.get("supported_scheme_recommendations") or [])
        ],
    }
