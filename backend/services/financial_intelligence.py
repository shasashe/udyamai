"""Deterministic calculations used to ground AI financial explanations."""

from __future__ import annotations

import json
import math
import re
from typing import Any

from backend.services.business_intelligence import (
    calculate_component_increase,
    calculate_break_even,
    calculate_cash_flow,
    calculate_component_aware_financials,
    calculate_profit_loss,
    calculate_selling_price,
    calculate_startup_budget,
    calculate_unit_economics,
    detect_business_industry,
)
from backend.services.financial_context import extract_financial_facts
from backend.services.response_provenance import (
    AMOUNT_IN_WORDS_RE,
    PERCENT_STEP_RE,
    _rupees,
    amounts_in,
    explains_price_process,
    is_recall_question,
    remove_unsupported_amounts,
    restates_founder_budget,
    states_budget_as_cost,
    unmarked_amounts_in,
)


FINANCIAL_INTENTS = {
    "unit_economics": re.compile(r"\bunit economics|contribution|cac|customer acquisition\b|प्रति इकाई|योगदान|ग्राहक अर्जन लागत", re.I),
    "startup_budget": re.compile(r"\bstartup budget|startup capital|initial investment|working capital|setup cost\b|शुरुआती बजट|प्रारंभिक निवेश|कार्यशील पूंजी", re.I),
    "product_costing": re.compile(r"\bproduct costing|product cost|cost per unit|unit cost|batch cost|production cost\b|उत्पादन लागत|प्रति इकाई लागत|कच्चा माल", re.I),
    "selling_price": re.compile(r"\bselling price|markup|target margin|price per unit\b|बिक्री मूल्य|मार्कअप|लाभ मार्जिन", re.I),
    "profit_loss": re.compile(
        r"\bprofit(?:able|ability)?|loss|p\s*&\s*l|operating profit|financial performance|"
        r"business finances|understand my finances|calculate my finances\b|"
        r"लाभ|नुकसान|मुनाफ़ा|मुनाफा",
        re.I,
    ),
    "break_even": re.compile(r"\bbreak[- ]?even|breakeven\b|ब्रेक.?ईवन", re.I),
    "cash_flow": re.compile(r"\bcash flow|cash position|opening cash|closing cash\b|नकदी प्रवाह|नकदी स्थिति", re.I),
    "scenarios": re.compile(r"\bscenario|conservative|optimistic\b|परिदृश्य", re.I),
    "raw_material_change": re.compile(
        r"\braw material\b.{0,60}\b(?:increase|increases|change|changed|rise|rises|cost)\b|"
        r"\b(?:increase|increases|rise|rises)\b.{0,60}\braw material\b|"
        r"कच्चा माल.{0,40}(?:बढ़|महँगा|महंगा|लागत)",
        re.I,
    ),
}

GENERAL_FINANCIAL_CALCULATION_REQUEST = re.compile(
    r"\b(?:calculate|compute|work\s+out|figure\s+out|run\s+the\s+numbers|do\s+the\s+math)\b|"
    r"\b(?:run|do)\s+(?:the|these|my)\s+numbers\b|"
    r"\bhow\s+much\s+(?:will|would|do)\s+i\s+(?:earn|make)\b|"
    r"गणना\s+(?:करें|करो|कीजिए)|कितना\s+(?:कमाऊँ|कमाऊंगा|कमाऊँगी)",
    re.I,
)


def _number(value: Any, label: str, *, required: bool = False) -> float | None:
    if value is None or value == "":
        if required:
            raise ValueError(f"{label} is required.")
        return None
    try:
        number = float(str(value).replace(",", ""))
    except (TypeError, ValueError) as error:
        raise ValueError(f"{label} must be a number.") from error
    if not math.isfinite(number) or number < 0:
        raise ValueError(f"{label} must be a finite non-negative number.")
    return number


def _reported_price_cost_update(question: str) -> tuple[float, float] | None:
    text = question or ""
    price_update = re.search(
        r"\b(?:selling\s+price|price\s+per\s+order)"
        r"(?:\s+per\s+order)?\s*(?:(?:is|are|now|to)\s*|[:=]\s*)?"
        r"(?:₹|INR|Rs\.?)?\s*([0-9][0-9,]*(?:\.\d+)?)",
        text,
        re.I,
    )
    cost_update = re.search(
        r"\b(?:total\s+(?:variable\s+)?cost|cost\s+per\s+order|cost\s+per\s+unit)"
        r"\s*(?:(?:is|are|now|to)\s*|[:=]\s*)?"
        r"(?:₹|INR|Rs\.?)?\s*([0-9][0-9,]*(?:\.\d+)?)",
        text,
        re.I,
    )
    asks_for_pricing = re.search(
        r"\b(?:what\s+(?:should|would)|calculate|recommend|suggest|set|determine|"
        r"work\s+out|find)\b.{0,60}\b(?:selling\s+price|price\s+per\s+order)\b|"
        r"\b(?:selling\s+price|price\s+per\s+order)\b.{0,40}\b"
        r"(?:should|recommend|calculate|suggest|set|determine)\b",
        text,
        re.I,
    )
    if price_update and cost_update and not asks_for_pricing:
        return (
            float(price_update.group(1).replace(",", "")),
            float(cost_update.group(1).replace(",", "")),
        )
    return None


def extract_conversation_financial_facts(text: str) -> dict[str, float]:
    """Extract the latest explicitly labelled core finance values from conversation."""
    amount = r"(?:₹|INR|Rs\.?)?\s*([0-9][0-9,]*(?:\.\d+)?)"
    patterns = {
        "units": re.compile(
            r"(?:(?<!per )\borders?\s*[:=]\s*|\b(?:want\s+to\s+)?complete(?:d)?\s+|"
            r"\b(?:have|had|made|received|fulfilled|sold|completed)\s+)"
            + amount + r"(?:\s+(?:[\w-]+\s+)?(?:orders?|units)\b)?",
            re.I,
        ),
        "sellingPrice": re.compile(
            r"\b(?:selling\s+price|price(?:\s+per\s+order)?|charge|charging)"
            r"(?:\s+per\s+order)?\s*(?:(?:is|are)(?:\s+now)?|of|to|[:=])?\s*"
            + amount + r"(?:\s+(?:per\s+order|each))?",
            re.I,
        ),
        "variableCostPerUnit": re.compile(
            r"\b(?:total\s+(?:variable\s+)?cost|variable\s+cost|unit\s+cost)"
            r"(?:\s+per\s+(?:order|unit))?\s*(?:(?:is|are)(?:\s+now)?|of|to|[:=])?\s*"
            + amount + r"(?:\s+per\s+(?:order|unit))?",
            re.I,
        ),
        "fixedCosts": re.compile(
            r"\b(?:fixed\s+(?:monthly\s+)?(?:costs?|expenses?)|"
            r"monthly\s+(?:fixed\s+)?(?:costs?|expenses?))"
            r"\s*(?:(?:is|are|of|to)|[:=])?\s*" + amount,
            re.I,
        ),
    }
    extracted: dict[str, float] = {}
    source = text or ""
    for key, pattern in patterns.items():
        matches = list(pattern.finditer(source))
        if matches:
            extracted[key] = float(matches[-1].group(1).replace(",", ""))
    return extracted




def _explicitly_declines_profit_or_sales_calculation(question: str) -> bool:
    """Detect instructions that mention profit/sales only to exclude projections."""
    text = question or ""
    patterns = (
        r"\b(?:do\s+not|don't|dont|never|not)\s+"
        r"(?:calculate|compute|project|forecast|estimate|work\s+out)\s+"
        r"(?:(?:any|the|my|our)\s+)?"
        r"(?:(?:future|projected|estimated)\s+)?"
        r"(?:profit|profits|sales|revenue)\b",
        r"\b(?:without|no\s+need\s+to)\s+"
        r"(?:calculating|calculate|projecting|forecasting|estimating)\s+"
        r"(?:(?:any|the|my|our)\s+)?"
        r"(?:(?:future|projected|estimated)\s+)?"
        r"(?:profit|profits|sales|revenue)\b",
        r"\b(?:don't|do\s+not|not)\s+(?:need|want)\s+"
        r"(?:any\s+)?(?:profit|sales|revenue)\s+"
        r"(?:calculation|calculations|projection|projections|forecast|forecasts)\b",
    )
    return any(re.search(pattern, text, re.I) for pattern in patterns)


def detect_financial_intents(question: str) -> list[str]:
    intents = [name for name, pattern in FINANCIAL_INTENTS.items() if pattern.search(question)]
    # A negative instruction such as "do not calculate projected profit"
    # mentions profit but is not a request for a profit/loss calculation.
    if _explicitly_declines_profit_or_sales_calculation(question):
        intents = [intent for intent in intents if intent != "profit_loss"]
    # "Explain how to price it without assuming a profit margin" is not a profit/loss request.
    if explains_price_process(question) and not re.search(
        r"\b(?:profit(?!\s+margins?\b)|loss|p\s*&\s*l)", question, re.I
    ):
        intents = [intent for intent in intents if intent != "profit_loss"]
    if "selling_price" in intents and not _requests_new_selling_price(question):
        intents.remove("selling_price")
    if _reported_price_cost_update(question):
        intents = [intent for intent in intents if intent != "selling_price"]
        if not intents:
            intents.append("price_cost_update")
    return intents


def _requests_new_selling_price(question: str) -> bool:
    return bool(re.search(
        r"\b(?:calculate|recommend|suggest|set|determine|work\s+out|find|price)\s+"
        r"(?:(?:my|our|a|an|the|appropriate|right|best|new)\s+){0,2}"
        r"(?:selling\s+price|price\s+per\s+(?:unit|order))\b|"
        r"\b(?:selling\s+price|price\s+per\s+(?:unit|order))\b.{0,40}\b"
        r"(?:should|would|could|recommend|calculate|suggest|set|determine)\b|"
        r"\bwhat\s+(?:markup|target\s+margin)\s+(?:should|would|could)\b|"
        r"\b(?:calculate|recommend|suggest|set|determine|work\s+out|find)\s+"
        r"(?:(?:my|our|a|an|the)\s+)?(?:markup|target\s+margin)\b",
        question or "",
        re.I,
    ))


def _saved_selling_price_records(question: str) -> list[dict[str, Any]]:
    """Return every saved record in the message, in the order the message lists them."""
    if not re.search(
        r"\bsaved (?:calculation )?records?\b|\brecord summary\b|रिकॉर्ड सार",
        question or "",
        re.I,
    ):
        return []

    records = []
    # The first record often follows "Record summary:" on the same line.
    for match in re.finditer(r"\bsellingPrice(?: \(([^)\n]*)\))?:\s*(?=\{)", question):
        try:
            summary, _ = json.JSONDecoder().raw_decode(question, match.end())
        except ValueError:
            continue
        inputs = summary.get("inputs")
        results = summary.get("results")
        if not isinstance(inputs, dict) or not isinstance(results, dict):
            continue
        records.append({
            "saved_at": (match.group(1) or "").strip(),
            "inputs": inputs,
            "results": results,
        })
    return records


def unread_saved_records_note(question: str, explained: int, language: str | None) -> str:
    """Name a real gap: records listed in the full message that could not be explained."""
    listed = len(re.findall(r"\bsellingPrice(?: \([^)\n]*\))?:", question or ""))
    unread = listed - explained
    if unread <= 0:
        return ""
    if language == "hi":
        return f"\n\nध्यान दें: {unread} Selling Price रिकॉर्ड अधूरा मिला, इसलिए उसे ऊपर नहीं समझाया गया है।"
    return (
        f"\n\nNote: {unread} Selling Price record{'s' if unread > 1 else ''} arrived incomplete, "
        f"so {'they are' if unread > 1 else 'it is'} not explained above."
    )


def _saved_selling_price_context(records: list[dict[str, Any]]) -> dict[str, Any] | None:
    interpreted = []
    for record in records:
        inputs = record["inputs"]
        results = record["results"]
        cost = _number(results.get("costPerUnit"), "Cost per unit")
        if cost is None:
            cost = _number(inputs.get("costPerUnit"), "Cost per unit")
        selling_price = _number(results.get("sellingPrice"), "Selling price")
        profit = _number(results.get("profitPerUnit"), "Profit per unit")
        markup = _number(results.get("markupPercent"), "Markup percent")
        margin = _number(results.get("marginPercent"), "Gross margin")

        if cost is None or selling_price is None or profit is None:
            continue
        interpreted.append({
            "saved_at": record.get("saved_at", ""),
            "cost_per_unit": cost,
            "selling_price": selling_price,
            "profit_per_unit": profit,
            "markup_percent": markup,
            "margin_percent": margin,
            "method": inputs.get("method") if isinstance(inputs.get("method"), str) else None,
            "current_price": (
                _number(inputs.get("currentPrice"), "Current selling price")
                if inputs.get("currentPrice") not in (None, "")
                else None
            ),
            "target_margin": (
                _number(inputs.get("targetMargin"), "Target margin")
                if inputs.get("targetMargin") not in (None, "")
                else None
            ),
        })
    if not interpreted:
        return None
    return {
        "calculation_status": "authoritative_saved_record_interpretation",
        "inputs_status": "saved calculator inputs and results",
        "results": {"saved_selling_price_records": interpreted},
    }


def calculate_unit_economics_context(inputs: dict[str, Any]) -> dict[str, Any]:
    price = _number(inputs.get("price"), "Selling price", required=True)
    variable = _number(inputs.get("vc"), "Variable cost", required=True)
    fixed = _number(inputs.get("fixed"), "Monthly fixed costs")
    units = _number(inputs.get("units"), "Monthly units sold")
    cac = _number(inputs.get("cac"), "CAC") or 0
    units_per_customer = _number(
        inputs.get("unitsPerCustomer", 1),
        "Units purchased per customer",
        required=True,
    )
    if units_per_customer <= 0:
        raise ValueError("Units purchased per customer must be greater than zero.")

    contribution_before_cac = price - variable
    cac_per_unit = cac / units_per_customer
    contribution_after_cac = contribution_before_cac - cac_per_unit
    customers_per_month = units / units_per_customer if units is not None else None
    result: dict[str, Any] = {
        "selling_price_per_unit": round(price, 2),
        "variable_cost_per_unit": round(variable, 2),
        "cac_per_customer": round(cac, 2),
        "cac_provided": inputs.get("cac") not in (None, ""),
        "units_purchased_per_customer": round(units_per_customer, 2),
        "cac_per_unit": round(cac_per_unit, 2),
        "contribution_before_cac_per_unit": round(contribution_before_cac, 2),
        "contribution_after_cac_per_unit": round(contribution_after_cac, 2),
        "contribution_margin_percent": (
            round(contribution_before_cac / price * 100, 2) if price > 0 else None
        ),
        "break_even_units_excluding_cac": (
            math.ceil(fixed / contribution_before_cac)
            if fixed is not None and contribution_before_cac > 0 else None
        ),
        "break_even_units_including_cac": (
            math.ceil(fixed / contribution_after_cac)
            if fixed is not None and contribution_after_cac > 0 else None
        ),
    }
    if units is not None:
        acquisition_cost = cac * customers_per_month
        contribution = contribution_before_cac * units
        result.update({
            "monthly_units_sold": round(units, 2),
            "estimated_customers_per_month": round(customers_per_month, 2),
            "monthly_customer_acquisition_cost": round(acquisition_cost, 2),
            "monthly_contribution_before_cac": round(contribution, 2),
            "monthly_operating_profit_after_cac": (
                round(contribution - (fixed or 0) - acquisition_cost, 2)
            ),
        })
    return result


def calculate_scenarios(scenarios: dict[str, Any]) -> dict[str, Any]:
    results = {}
    for name in ("conservative", "expected", "optimistic"):
        scenario = scenarios.get(name)
        if not isinstance(scenario, dict):
            continue
        units = _number(scenario.get("units"), f"{name} units", required=True)
        price = _number(scenario.get("price"), f"{name} selling price", required=True)
        cost = _number(scenario.get("costPerUnit"), f"{name} cost per unit", required=True)
        fixed = _number(scenario.get("fixedCosts"), f"{name} fixed costs", required=True)
        revenue = units * price
        contribution_per_unit = price - cost
        results[name] = {
            "units": units,
            "selling_price": price,
            "cost_per_unit": cost,
            "fixed_costs": fixed,
            "revenue": round(revenue, 2),
            "contribution_per_unit": round(contribution_per_unit, 2),
            "operating_profit": round(units * contribution_per_unit - fixed, 2),
            "break_even_units": (
                math.ceil(fixed / contribution_per_unit)
                if contribution_per_unit > 0 else None
            ),
        }
    if not results:
        raise ValueError("At least one scenario is required.")
    return results


def calculate_multi_month_cash_flow(
    opening_cash: Any,
    months: list[dict[str, Any]],
) -> dict[str, Any]:
    cash = _number(opening_cash, "Opening cash", required=True)
    results = []
    for index, month in enumerate(months, start=1):
        if not isinstance(month, dict):
            raise ValueError(f"Month {index} must be an object.")
        inflows = month.get("inflows") or {}
        outflows = month.get("outflows") or {}
        if not isinstance(inflows, dict) or not isinstance(outflows, dict):
            raise ValueError(f"Month {index} inflows and outflows must be objects.")
        inflow_total = sum(_number(value, "Cash inflow") or 0 for value in inflows.values())
        outflow_total = sum(_number(value, "Cash outflow") or 0 for value in outflows.values())
        opening = cash
        net = inflow_total - outflow_total
        cash = opening + net
        results.append({
            "month": month.get("month", index),
            "opening_cash": round(opening, 2),
            "total_inflows": round(inflow_total, 2),
            "total_outflows": round(outflow_total, 2),
            "net_cash_flow": round(net, 2),
            "closing_cash": round(cash, 2),
            "deficit": cash < 0,
        })
    return {
        "opening_cash": round(float(opening_cash), 2),
        "months": results,
        "closing_cash": round(cash, 2),
        "deficit_months": [item["month"] for item in results if item["deficit"]],
    }


def _filled(values: dict[str, Any], names: tuple[str, ...]) -> bool:
    return all(values.get(name) not in (None, "") for name in names)


def _first_value(*values: Any) -> Any:
    return next((value for value in values if value not in (None, "")), None)


def _financial_fact_value(
    facts: dict[str, dict[str, Any]],
    key: str,
    *,
    allow_estimate: bool = False,
) -> Any:
    fact = facts.get(key)
    if not isinstance(fact, dict) or fact.get("ambiguous"):
        return None
    if fact.get("provenance") == "Estimate" and not allow_estimate:
        return None
    return fact.get("value")


def _calculated_unit_cost(
    facts: dict[str, dict[str, Any]],
    production_inputs: dict[str, Any] | None = None,
) -> tuple[float | None, list[str]]:
    """Calculate known component costs with the existing unit-cost engine."""
    production = production_inputs or {}
    component_keys = (
        "materialCost", "labourCost", "packagingCost", "transportCost", "utilitiesCost"
    )
    components: dict[str, float] = {}
    missing: list[str] = []
    quantity = _first_value(
        production.get("units"),
        _financial_fact_value(facts, "batchQuantity"),
    )
    for key in component_keys:
        value = _financial_fact_value(facts, key)
        fact = facts.get(key) or {}
        fact_basis = fact.get("basis", fact.get("unitBasis"))
        if value is None or fact_basis not in {"unit", "batch"}:
            missing.append(key)
            continue
        amount = _number(value, key) or 0
        if fact_basis == "unit" and quantity not in (None, ""):
            amount *= _number(quantity, "Batch quantity", required=True)
        elif fact_basis == "batch" and quantity in (None, ""):
            missing.append("batch quantity")
            continue
        components[key] = amount

    if not components:
        return None, list(dict.fromkeys(missing))
    if "batch quantity" in missing:
        return None, list(dict.fromkeys(missing))
    units = _number(quantity, "Batch quantity") if quantity not in (None, "") else 1
    result = calculate_unit_economics(
        material_cost=components.get("materialCost", 0),
        labour_cost=components.get("labourCost", 0),
        packaging_cost=components.get("packagingCost", 0),
        transport_cost=components.get("transportCost", 0),
        overhead_cost=components.get("utilitiesCost", 0),
        units_produced=int(units),
    )
    return result["cost_per_unit"], list(dict.fromkeys(missing))


def _calculated_fixed_expenses(
    facts: dict[str, dict[str, Any]],
    *,
    requested_period: str | None = None,
) -> tuple[float | None, bool, list[str]]:
    direct = _financial_fact_value(facts, "fixedCosts")
    if direct is not None:
        fact = facts.get("fixedCosts") or {}
        period = fact.get("period")
        if requested_period and period and period != requested_period:
            return None, False, ["fixed costs for the same reporting period"]
        return _number(direct, "Fixed costs"), False, []

    expense_keys = ("rent", "salaries", "marketingCost", "utilitiesCost", "transportCost", "otherExpenses")
    known: dict[str, float] = {}
    periods: set[str] = set()
    for key in expense_keys:
        value = _financial_fact_value(facts, key)
        if value is None:
            continue
        fact = facts.get(key) or {}
        period = fact.get("period") or (
            fact.get("basis") if fact.get("basis") in {"month", "week", "day", "year"} else None
        )
        if requested_period and period and period != requested_period:
            continue
        if period:
            periods.add(period)
        known[key] = _number(value, key) or 0
    if len(periods) > 1:
        return None, True, ["expenses stated for one consistent reporting period"]
    if not known:
        return None, True, list(expense_keys)
    return round(sum(known.values()), 2), True, [
        key for key in expense_keys if key not in known
    ]


def _advisor_financial_facts(
    financial_inputs: dict[str, Any],
    financial_history: dict[str, Any],
    conversation_text: str,
) -> dict[str, dict[str, Any]]:
    """Resolve current structured inputs, saved facts, then latest conversation facts."""
    facts: dict[str, dict[str, Any]] = {}
    saved_facts = financial_history.get("facts") or {}
    if isinstance(saved_facts, dict):
        history_aliases = {
            "equipment": "equipmentCost",
            "tools": "toolsCost",
            "registrations": "registrationCost",
            "technology": "technologyCost",
            "marketing": "marketingCost",
            "currentPrice": "sellingPrice",
        }
        for key, fact in saved_facts.items():
            if isinstance(fact, dict) and fact.get("value") not in (None, ""):
                facts[history_aliases.get(key, key)] = dict(fact)

    legacy_history = {
        "units": "units",
        "sellingPrice": "sellingPrice",
        "variableCostPerUnit": "variableCostPerUnit",
        "fixedCosts": "fixedCosts",
    }
    for history_key, fact_key in legacy_history.items():
        current = financial_history.get(history_key)
        if isinstance(current, dict) and current.get("current") not in (None, ""):
            facts.setdefault(fact_key, {
                "value": current["current"],
                "provenance": current.get("provenance", "Founder-provided"),
                "source": "Saved financial history",
                "confidence": 0.8,
            })

    input_paths = {
        "units": (
            ("advisor", "units"), ("profitLoss", "unitsSold"),
            ("unit_economics", "units"),
        ),
        "batchQuantity": (("production", "units"),),
        "sellingPrice": (
            ("advisor", "sellingPrice"), ("profitLoss", "sellingPrice"),
            ("breakeven", "sellingPrice"), ("unit_economics", "price"),
            ("selling", "currentPrice"),
        ),
        "labourCost": (("advisor", "labourCost"), ("advisor", "tailorCostPerOrder")),
        "transportCost": (("advisor", "transportPerOrder"),),
        "variableCostPerUnit": (
            ("advisor", "variableCostPerUnit"), ("profitLoss", "costPerUnit"),
            ("breakeven", "variableCost"), ("unit_economics", "vc"),
            ("selling", "costPerUnit"),
        ),
        "fixedCosts": (
            ("advisor", "fixedCosts"), ("breakeven", "fixedCosts"),
            ("unit_economics", "fixed"),
        ),
        "materialCost": (("production", "rawMaterial"),),
        "labourCost": (("production", "labour"),),
        "packagingCost": (("production", "packaging"),),
        "transportCost": (("production", "transport"),),
        "utilitiesCost": (("production", "utilities"),),
        "rent": (("profitLoss", "rent"), ("cashFlow", "rent")),
        "salaries": (("profitLoss", "salaries"), ("cashFlow", "labour")),
        "marketingCost": (("profitLoss", "marketing"), ("cashFlow", "marketing")),
        "otherExpenses": (("profitLoss", "other"), ("cashFlow", "otherExpenses")),
        "availableBudget": (("startup", "availableBudget"),),
        "equipmentCost": (("startup", "equipment"),),
        "toolsCost": (("startup", "tools"),),
        "initialMaterials": (("startup", "rawMaterials"),),
        "startupPackaging": (("startup", "packaging"),),
        "registrationCost": (("startup", "registrations"),),
        "rentDeposit": (("startup", "rentDeposit"),),
        "technologyCost": (("startup", "technology"),),
        "workingCapital": (("startup", "workingCapital"),),
        "openingCash": (("cashFlow", "openingCash"),),
        "salesReceipts": (("cashFlow", "salesReceipts"),),
        "otherIncome": (("cashFlow", "otherIncome"),),
        "ownerInvestment": (("cashFlow", "ownerInvestment"),),
        "loansReceived": (("cashFlow", "loansReceived"),),
        "markup": (("selling", "markup"),),
        "targetMargin": (("selling", "targetMargin"),),
    }
    for key, paths in input_paths.items():
        for container, field in paths:
            value = (financial_inputs.get(container) or {}).get(field)
            if value not in (None, ""):
                facts[key] = {
                    "value": value,
                    "provenance": "Founder-provided",
                    "source": "Structured financial input",
                    "confidence": 1.0,
                    "basis": (
                        "unit" if container == "advisor" and key in {
                            "labourCost", "transportCost"
                        }
                        else "batch" if container == "production" and key != "batchQuantity"
                        else "month" if container in {"profitLoss", "cashFlow"}
                        else None
                    ),
                    "period": "month" if container in {"profitLoss", "cashFlow"} else None,
                }
                break

    conversation_facts = extract_financial_facts(conversation_text)
    facts.update(conversation_facts)
    return facts


def financial_history_from_conversation(text: str) -> dict[str, Any]:
    facts = extract_financial_facts(text)
    history: dict[str, Any] = {"facts": facts}
    for key in ("units", "sellingPrice", "variableCostPerUnit", "fixedCosts"):
        fact = facts.get(key)
        if not isinstance(fact, dict) or fact.get("ambiguous"):
            continue
        history[key] = {
            "current": fact["value"],
            "provenance": fact.get("provenance", "Founder-provided"),
            "history": fact.get("history", []),
        }
    history["_founder_values"] = [
        str(fact["value"])
        for fact in facts.values()
        if isinstance(fact, dict)
        and fact.get("provenance") == "Founder-provided"
        and not fact.get("ambiguous")
        and re.fullmatch(r"\d[\d,]*(?:\.\d+)?", str(fact.get("value", "")))
    ]
    return history


def scope_financial_context_to_industry(
    prior_context: str,
    current_question: str,
    industry: str,
) -> str:
    """Keep financial facts within the active business-topic segment."""
    target = (industry or "").strip().casefold()
    if not target or target == "general":
        return prior_context or ""

    entries = [
        (line, True) for line in (prior_context or "").splitlines()
    ] + [
        (line, False) for line in (current_question or "").splitlines()
    ]
    active_industry = None
    pending_unassigned: list[str] = []
    scoped: list[str] = []
    saw_industry = False
    saw_industry_other = False
    found_target = False

    for line, is_prior in entries:
        detected = detect_business_industry(line).get("industry", "general")
        if detected != "general":
            saw_industry = True
            if detected == target:
                if active_industry != target:
                    scoped = pending_unassigned if not saw_industry_other else []
                active_industry = target
                found_target = True
                if is_prior:
                    scoped.append(line)
            else:
                active_industry = detected
                scoped = []
                pending_unassigned = []
                saw_industry_other = True
            continue

        if active_industry == target:
            if is_prior:
                scoped.append(line)
        elif active_industry is None:
            pending_unassigned.append(line)

    if not saw_industry:
        return prior_context or ""
    return "\n".join(scoped) if found_target else ""


def extract_tailoring_performance_inputs(question: str) -> dict[str, Any] | None:
    """Extract explicitly labelled per-order facts without matching across clauses."""
    text = question or ""
    amount = r"([0-9][0-9,]*(?:\.\d+)?)"
    patterns = {
        "units": re.compile(
            r"(?:completed|receive|receives|received|fulfilled|sold|orders?|units sold)"
            r"\s*(?:this month\s*)?(?:[:=]|is|are)?\s*" + amount + r"\b",
            re.I,
        ),
        "selling_price": re.compile(
            r"(?:selling\s+price|price\s+per\s+order)"
            r"(?:\s+per\s+order)?\s*(?:(?:is|are)(?:\s+now)?|of|:|=)?"
            r"\s*(?:₹|INR|Rs\.?)?\s*" + amount + r"\b",
            re.I,
        ),
        "tailor_cost_per_order": re.compile(
            r"(?:pay(?:ment)?(?:\s+(?:the\s+)?tailor)?|"
            r"tailor(?:\s+(?:payment|cost))?|labou?r(?:\s+cost)?)"
            r"\s*(?:per\s+order\s*)?(?:(?:is|of|:|=)|₹)?\s*"
            r"(?:₹|INR|Rs\.?)?\s*" + amount + r"\b",
            re.I,
        ),
        "transport_per_order": re.compile(
            r"(?:transport(?:ation)?|delivery)(?:\s+costs?)?"
            r"\s*(?:per\s+order\s*)?(?:(?:is|are|of|:|=)|₹)?\s*"
            r"(?:₹|INR|Rs\.?)?\s*" + amount + r"\b",
            re.I,
        ),
        "fixed_costs": re.compile(
            r"(?:fixed\s+(?:monthly\s+)?(?:costs?|expenses?)|"
            r"monthly\s+(?:fixed\s+)?(?:costs?|expenses?))"
            r"\s*(?:(?:are|is|of|:|=)|₹)?\s*(?:₹|INR|Rs\.?)?\s*"
            + amount + r"\b",
            re.I,
        ),
        "variable_cost_per_order": re.compile(
            r"(?:total\s+(?:variable\s+)?cost|variable\s+cost|unit\s+cost)"
            r"\s*(?:per\s+order|per\s+unit)?\s*"
            r"(?:(?:is|are)(?:\s+now)?|of|:|=)\s*"
            r"(?:₹|INR|Rs\.?)?\s*" + amount + r"\b",
            re.I,
        ),
    }
    extracted: dict[str, float] = {}
    # Keep every number attached to its own labelled clause; never let a nearby
    # currency amount for another cost become this field's value.
    for clause in re.split(r"[\n;]+|(?<=[!?])\s+|(?<=\.)\s+(?=[A-Z₹])", text):
        for key, pattern in patterns.items():
            matches = list(pattern.finditer(clause))
            if matches:
                extracted[key] = float(matches[-1].group(1).replace(",", ""))
        if "selling_price" not in extracted or not patterns["selling_price"].search(clause):
            match = re.search(
                r"(?:orders?|units)\s+at\s+(?:₹|INR|Rs\.?)?\s*"
                + amount + r"\s+each\b",
                clause,
                re.I,
            )
            if match:
                extracted["selling_price"] = float(match.group(1).replace(",", ""))
        if not patterns["tailor_cost_per_order"].search(clause):
            match = re.search(
                r"(?:pay|paid)\s+(?:₹|INR|Rs\.?)?\s*" + amount
                + r"\s+per\s+order\s+to\s+(?:the\s+)?tailor\b",
                clause,
                re.I,
            )
            if match:
                extracted["tailor_cost_per_order"] = float(
                    match.group(1).replace(",", "")
                )
        if not patterns["transport_per_order"].search(clause):
            match = re.search(
                r"(?:₹|INR|Rs\.?)?\s*" + amount
                + r"\s+(?:for\s+)?transport(?:ation)?\s+per\s+order\b",
                clause,
                re.I,
            )
            if match:
                extracted["transport_per_order"] = float(
                    match.group(1).replace(",", "")
                )
    required = set(patterns) - {"variable_cost_per_order"}
    if not required.issubset(extracted):
        return None
    return extracted


def calculate_advisor_financial_context(
    financial_inputs: dict[str, Any],
    question: str,
    financial_history: dict[str, Any] | None = None,
    financial_context_text: str = "",
) -> dict[str, Any] | None:
    # Records pasted into an earlier message answer that message, not this one.
    saved_record_context = _saved_selling_price_context(
        _saved_selling_price_records(question)
    )
    if saved_record_context:
        return saved_record_context

    intents = detect_financial_intents(question)
    history = financial_history or {}
    is_comparison = bool(
        re.search(r"\b(?:compare|comparison|earlier|previous|before and after)\b", question, re.I)
    )
    if is_comparison and history:
        comparison = _calculate_financial_comparison(history)
        if comparison:
            return {
                "intent": ["financial_comparison"],
                "calculation_status": "deterministic_backend_calculation",
                "inputs_status": "founder-provided current and historical values",
                "results": {"financial_comparison": comparison},
            }
    conversation_text = "\n".join(part for part in (financial_context_text, question) if part)
    conversation_inputs = extract_conversation_financial_facts(conversation_text)
    resolved_facts = _advisor_financial_facts(financial_inputs, history, conversation_text)
    if (
        not intents
        and not _explicitly_declines_profit_or_sales_calculation(question)
        and GENERAL_FINANCIAL_CALCULATION_REQUEST.search(question)
        and not re.search(
            r"\b(?:gst|tax|government scheme|subsidy|grant|loan|interest|"
            r"startup budget|cash flow|break[- ]?even|unit economics|"
            r"product costing|selling price|markup|target margin|scenario|market|"
            r"customer|marketing|business plan|registration|compliance)\b",
            question,
            re.I,
        )
        and any(
            _financial_fact_value(resolved_facts, key) not in (None, "")
            for key in ("units", "sellingPrice")
        )
    ):
        intents = ["profit_loss"]
    if not intents:
        latest_facts = extract_financial_facts(question)
        has_current_financial_input = any(
            key in latest_facts
            and isinstance(latest_facts[key], dict)
            and latest_facts[key].get("provenance") == "Founder-provided"
            and not latest_facts[key].get("ambiguous")
            for key in (
                "units", "sellingPrice", "variableCostPerUnit", "labourCost",
                "transportCost", "fixedCosts", "rent", "salaries",
            )
        )
        if has_current_financial_input:
            period = (resolved_facts.get("units") or {}).get("period")
            variable_cost = _financial_fact_value(
                resolved_facts, "variableCostPerUnit"
            )
            if variable_cost is None:
                variable_cost, _ = _calculated_unit_cost(resolved_facts)
            fixed_costs, _, _ = _calculated_fixed_expenses(
                resolved_facts, requested_period=period
            )
            if all(value not in (None, "") for value in (
                _financial_fact_value(resolved_facts, "units"),
                _financial_fact_value(resolved_facts, "sellingPrice"),
                variable_cost,
                fixed_costs,
            )):
                intents = ["profit_loss", "break_even"]
        if not intents:
            return None

    selected: dict[str, Any] = {}
    extracted_current_cost_inputs: dict[str, float] = {}
    required_fact_keys = {
        "unit_economics": ("sellingPrice", "variableCostPerUnit"),
        "product_costing": (
            "batchQuantity", "materialCost", "labourCost", "packagingCost",
            "transportCost", "utilitiesCost",
        ),
        "selling_price": ("variableCostPerUnit", "markup", "targetMargin"),
        "profit_loss": (
            "units", "sellingPrice", "variableCostPerUnit", "fixedCosts",
            "rent", "salaries", "marketingCost", "otherExpenses",
        ),
        "break_even": ("sellingPrice", "variableCostPerUnit", "fixedCosts", "rent"),
        "cash_flow": (
            "openingCash", "salesReceipts", "otherIncome", "ownerInvestment", "loansReceived",
            "rent", "salaries", "marketingCost", "otherExpenses", "materialCost", "labourCost",
        ),
        "scenarios": ("scenarios",),
        "startup_budget": (
            "availableBudget", "equipmentCost", "toolsCost", "initialMaterials",
            "startupPackaging", "registrationCost", "rentDeposit", "workingCapital",
            "setupCosts", "technologyCost",
        ),
    }
    ambiguous_keys = list(dict.fromkeys(
        key
        for intent in intents
        for key in required_fact_keys.get(intent, ())
        if isinstance(resolved_facts.get(key), dict)
        and resolved_facts[key].get("ambiguous")
    ))
    if ambiguous_keys:
        labels = {
            "units": "sales quantity",
            "sellingPrice": "selling price",
            "variableCostPerUnit": "variable cost per unit",
            "fixedCosts": "fixed costs",
            "batchQuantity": "batch quantity",
            "materialCost": "material cost",
            "labourCost": "labour cost",
            "packagingCost": "packaging cost",
            "transportCost": "transport cost",
            "availableBudget": "available budget",
        }
        return {
            "intent": intents,
            "calculation_status": "needs_clarification",
            "missing_inputs": [
                f"conflicting {labels.get(key, key)} values; please confirm the current value"
                for key in ambiguous_keys
            ],
        }
    price_cost_update = _reported_price_cost_update(question)
    if price_cost_update:
        price, cost = price_cost_update
        per_order_result = calculate_profit_loss(
            units_sold=1,
            selling_price=price,
            cost_per_unit=cost,
            operating_expenses={},
        )
        selected["per_order_financials"] = {
            "selling_price": price,
            "total_cost": cost,
            "profit": per_order_result["operating_profit"],
            "profit_margin_percent": per_order_result["profit_margin_percent"],
        }

    structured_advisor_inputs = financial_inputs.get("advisor") or {}
    history_inputs = {
        "units": _first_value(
            (history.get("units") or {}).get("current")
            if isinstance(history.get("units"), dict) else None
        ),
        "sellingPrice": _first_value(
            (history.get("sellingPrice") or {}).get("current")
            if isinstance(history.get("sellingPrice"), dict) else None
        ),
        "variableCostPerUnit": _first_value(
            (history.get("variableCostPerUnit") or {}).get("current")
            if isinstance(history.get("variableCostPerUnit"), dict) else None
        ),
        "fixedCosts": _first_value(
            (history.get("fixedCosts") or {}).get("current")
            if isinstance(history.get("fixedCosts"), dict) else None
        ),
    }
    structured_advisor_present = bool(structured_advisor_inputs)
    advisor_inputs = {
        **history_inputs,
        **structured_advisor_inputs,
        **conversation_inputs,
    }
    for key in ("units", "sellingPrice", "variableCostPerUnit", "fixedCosts"):
        value = _financial_fact_value(resolved_facts, key)
        if value is not None:
            advisor_inputs[key] = value
    component_variable_cost, missing_variable_components = _calculated_unit_cost(
        resolved_facts,
        financial_inputs.get("production"),
    )
    variable_cost_from_components = _financial_fact_value(
        resolved_facts, "variableCostPerUnit"
    ) is None
    if advisor_inputs.get("variableCostPerUnit") in (None, "") and component_variable_cost is not None:
        advisor_inputs["variableCostPerUnit"] = component_variable_cost
    variable_cost_is_partial = variable_cost_from_components and bool(missing_variable_components)
    if structured_advisor_present:
        tailoring_inputs = {
            "units": advisor_inputs.get("units"),
            "selling_price": advisor_inputs.get("sellingPrice"),
            "tailor_cost_per_order": advisor_inputs.get("tailorCostPerOrder"),
            "transport_per_order": advisor_inputs.get("transportPerOrder"),
            "fixed_costs": advisor_inputs.get("fixedCosts"),
        }
        complete_advisor = all(
            value not in (None, "") for value in tailoring_inputs.values()
        )
        components_match_total = (
            complete_advisor
            and abs(
                float(tailoring_inputs["tailor_cost_per_order"])
                + float(tailoring_inputs["transport_per_order"])
                - float(advisor_inputs.get("variableCostPerUnit", 0))
            ) < 0.005
        )
        tailoring_inputs = (
            {key: float(value) for key, value in tailoring_inputs.items()}
            if components_match_total else None
        )
    else:
        tailoring_inputs = extract_tailoring_performance_inputs(
            "\n".join(part for part in (financial_context_text, question) if part)
        )
        if tailoring_inputs and tailoring_inputs.get("variable_cost_per_order") is not None:
            component_total = (
                tailoring_inputs["tailor_cost_per_order"]
                + tailoring_inputs["transport_per_order"]
            )
            explicit_total = tailoring_inputs["variable_cost_per_order"]
            if abs(component_total - explicit_total) > 0.005:
                extracted_current_cost_inputs = {
                    "units": tailoring_inputs["units"],
                    "sellingPrice": tailoring_inputs["selling_price"],
                    "costPerUnit": explicit_total,
                    "fixedCosts": tailoring_inputs["fixed_costs"],
                }
                tailoring_inputs = None
    if tailoring_inputs:
        tailoring_result = calculate_component_aware_financials(
            raw_material=0,
            packaging=0,
            labour=tailoring_inputs["tailor_cost_per_order"],
            transport=tailoring_inputs["transport_per_order"],
            selling_price=tailoring_inputs["selling_price"],
            monthly_sales=tailoring_inputs["units"],
            fixed_expenses=tailoring_inputs["fixed_costs"],
        )
        tailoring_result["founder_provided_inputs"] = tailoring_inputs
        selected["tailoring_performance"] = tailoring_result

    unit_values = financial_inputs.get("unit_economics") or {}
    if "unit_economics" in intents or (
        "break_even" in intents and _filled(unit_values, ("price", "vc"))
    ):
        derived_fixed, fixed_is_partial, missing_fixed_categories = _calculated_fixed_expenses(
            resolved_facts,
            requested_period=(resolved_facts.get("units") or {}).get("period"),
        )
        values = {
            **unit_values,
            "price": _first_value(advisor_inputs.get("sellingPrice"), unit_values.get("price")),
            "vc": _first_value(advisor_inputs.get("variableCostPerUnit"), unit_values.get("vc")),
            "fixed": _first_value(
                advisor_inputs.get("fixedCosts"), unit_values.get("fixed"), derived_fixed
            ),
            "units": _first_value(advisor_inputs.get("units"), unit_values.get("units")),
        }
        if _filled(values, ("price", "vc")):
            selected["unit_economics"] = calculate_unit_economics_context(values)
            selected["unit_economics"]["cost_is_partial"] = variable_cost_is_partial
            selected["unit_economics"]["missing_cost_components"] = (
                missing_variable_components if variable_cost_is_partial else []
            )
            if fixed_is_partial:
                selected["unit_economics"]["fixed_costs_partial"] = True
                selected["unit_economics"]["missing_fixed_cost_categories"] = missing_fixed_categories
        else:
            selected["unit_economics"] = {
                "missing_inputs": ["selling price per unit", "variable cost per unit"]
            }

    if "startup_budget" in intents:
        values = financial_inputs.get("startup") or {}
        startup_fields = {
            "available_budget": ("availableBudget", "availableBudget"),
            "equipment": ("equipment", "equipmentCost"),
            "tools": ("tools", "toolsCost"),
            "raw_materials": ("rawMaterials", "initialMaterials"),
            "packaging": ("packaging", "startupPackaging"),
            "registration": ("registrations", "registrationCost"),
            "rent_deposit": ("rentDeposit", "rentDeposit"),
            "marketing": ("marketing", "marketingCost"),
            "transport": ("transport", "transportCost"),
            "technology": ("technology", "technologyCost"),
            "other": ("other", "setupCosts"),
            "working_capital": ("workingCapital", "workingCapital"),
        }
        startup_values = {}
        supplied_fields = set()
        for destination, (input_key, fact_key) in startup_fields.items():
            resolved_startup_fact = _financial_fact_value(resolved_facts, fact_key)
            if (
                destination == "raw_materials"
                and resolved_startup_fact is None
                and (resolved_facts.get("materialCost") or {}).get("basis") == "startup"
            ):
                resolved_startup_fact = _financial_fact_value(resolved_facts, "materialCost")
            value = _first_value(
                resolved_startup_fact,
                values.get(input_key),
            )
            if value not in (None, ""):
                startup_values[destination] = _number(value, destination) or 0
                supplied_fields.add(destination)
        if supplied_fields - {"available_budget"}:
            result = calculate_startup_budget(startup_values)
            missing_startup_fields = [
                key for key in startup_fields
                if key not in supplied_fields
            ]
            result["input_completeness"] = (
                "complete" if not missing_startup_fields else "known_items_only"
            )
            result["missing_startup_fields"] = missing_startup_fields
            if missing_startup_fields:
                result["total_projected"] = None
                result["remaining_budget"] = None
                result["utilisation_percent"] = None
                result["over_budget"] = None
            if "available_budget" not in supplied_fields:
                result["available_budget"] = None
            selected["startup_budget"] = result
        else:
            selected["startup_budget"] = {
                "missing_inputs": ["at least one startup cost item"]
                + (["available budget"] if "available_budget" not in supplied_fields else [])
            }

    if "product_costing" in intents or "raw_material_change" in intents:
        values = financial_inputs.get("production") or {}
        quantity = _first_value(
            _financial_fact_value(resolved_facts, "batchQuantity"),
            values.get("units"),
        )
        component_field_map = {
            "materialCost": "rawMaterial",
            "labourCost": "labour",
            "packagingCost": "packaging",
            "transportCost": "transport",
            "utilitiesCost": "utilities",
        }
        batch_costs: dict[str, float] = {}
        missing_cost_fields = []
        provided_cost_fields = 0
        quantity_number = _number(quantity, "Batch quantity") if quantity not in (None, "") else None
        for fact_key, field in component_field_map.items():
            record = resolved_facts.get(fact_key) or {}
            fact_value = _financial_fact_value(resolved_facts, fact_key)
            raw_value = values.get(field)
            if fact_value is None and raw_value not in (None, ""):
                fact_value = raw_value
                record = {"basis": "batch"}
            if fact_value is None:
                missing_cost_fields.append(field)
                continue
            basis = record.get("basis", record.get("unitBasis"))
            amount = _number(fact_value, field, required=True)
            if basis == "unit":
                if quantity_number is None:
                    missing_cost_fields.append("batch quantity")
                    continue
                amount *= quantity_number
            elif basis != "batch":
                missing_cost_fields.append(f"{field} unit or batch basis")
                continue
            batch_costs[field] = amount
            provided_cost_fields += 1

        if provided_cost_fields and quantity_number is not None and quantity_number > 0:
            increase = 0.0
            if "raw_material_change" in intents:
                match = re.search(r"(\d+(?:\.\d+)?)\s*%", question)
                if match:
                    increase = float(match.group(1))
            if increase:
                material = calculate_component_increase(
                    batch_costs.get("rawMaterial", 0), increase
                )
                overhead = (
                    float(values.get("rentAllocation", 0) or 0)
                    + float(values.get("otherOverhead", 0) or 0)
                )
                total_batch = calculate_unit_economics(
                    material_cost=material,
                    labour_cost=batch_costs.get("labour", 0),
                    packaging_cost=batch_costs.get("packaging", 0),
                    transport_cost=batch_costs.get("transport", 0),
                    overhead_cost=batch_costs.get("utilities", 0) + overhead,
                    units_produced=int(quantity_number),
                )["total_batch_cost"]
                selected["product_costing"] = {
                    "raw_material_before_increase": batch_costs.get("rawMaterial", 0),
                    "raw_material_increase_percent": increase,
                    "raw_material_after_increase": material,
                    "other_cost_components_unchanged": {
                        "labour": batch_costs.get("labour", 0),
                        "packaging": batch_costs.get("packaging", 0),
                        "transport": batch_costs.get("transport", 0),
                        "utilities": batch_costs.get("utilities", 0),
                        "rent_allocation": float(values.get("rentAllocation", 0) or 0),
                        "other_overhead": float(values.get("otherOverhead", 0) or 0),
                    },
                    "new_batch_cost": total_batch,
                    "new_cost_per_unit": round(total_batch / quantity_number, 2),
                    "units_produced": quantity_number,
                }
            else:
                selected["product_costing"] = calculate_unit_economics(
                    material_cost=batch_costs.get("rawMaterial", 0),
                    labour_cost=batch_costs.get("labour", 0),
                    packaging_cost=batch_costs.get("packaging", 0),
                    transport_cost=batch_costs.get("transport", 0),
                    overhead_cost=(
                        batch_costs.get("utilities", 0)
                        + float(values.get("rentAllocation", 0) or 0)
                        + float(values.get("otherOverhead", 0) or 0)
                    ),
                    units_produced=int(quantity_number),
                    selling_price_per_unit=(
                        float(values["sellingPrice"])
                        if values.get("sellingPrice") not in ("", None) else None
                    ),
                )
            selected["product_costing"]["cost_is_partial"] = bool(missing_cost_fields)
            selected["product_costing"]["missing_cost_components"] = missing_cost_fields
        else:
            selected["product_costing"] = {
                "missing_inputs": list(dict.fromkeys(
                    (["batch quantity"] if quantity_number is None else [])
                    + (["at least one cost component with a per-unit or batch basis"]
                       if not provided_cost_fields else missing_cost_fields)
                ))
            }

    if "selling_price" in intents:
        values = financial_inputs.get("selling") or {}
        known_cost = _first_value(
            advisor_inputs.get("variableCostPerUnit"),
            values.get("costPerUnit"),
            component_variable_cost,
        )
        markup = _first_value(
            _financial_fact_value(resolved_facts, "markup"), values.get("markup")
        )
        target_margin = _first_value(
            _financial_fact_value(resolved_facts, "targetMargin"),
            values.get("targetMargin"),
        )
        method = values.get("method")
        if target_margin not in (None, "") and markup in (None, ""):
            method = "margin"
        elif markup not in (None, "") and target_margin in (None, ""):
            method = "markup"
        if (
            known_cost not in ("", None)
            and ((method == "markup" and markup not in ("", None))
                 or (method == "margin" and target_margin not in ("", None)))
        ):
            selected["selling_price"] = calculate_selling_price(
                cost_per_unit=known_cost,
                method=method,
                markup_percent=markup if markup not in (None, "") else 0,
                target_margin_percent=target_margin if target_margin not in (None, "") else 0,
            )
            quality = financial_inputs.get("data_quality") or {}
            selected["selling_price"]["cost_is_partial"] = bool(
                quality.get("cost_is_partial") or variable_cost_is_partial
            )
            selected["selling_price"]["missing_cost_components"] = (
                quality.get("missing_cost_components") or (
                    missing_variable_components if variable_cost_is_partial else []
                )
            )
        elif (
            advisor_inputs.get("sellingPrice") not in (None, "")
            and advisor_inputs.get("variableCostPerUnit") not in (None, "")
            and not _requests_new_selling_price(question)
        ):
            # A mention of the current price is not itself a request to price a product.
            pass
        else:
            selected["selling_price"] = {
                "missing_inputs": [
                    missing for missing, is_present in (
                        ("cost per unit", known_cost not in (None, "")),
                        ("a confirmed markup percentage or target margin", (
                            method == "markup" and markup not in (None, "")
                        ) or (
                            method == "margin" and target_margin not in (None, "")
                        )),
                    ) if not is_present
                ]
            }

    if "profit_loss" in intents:
        values = financial_inputs.get("profitLoss") or {}
        values = {
            **values,
            "unitsSold": _first_value(
                advisor_inputs.get("units"), values.get("unitsSold"),
                extracted_current_cost_inputs.get("units"),
            ),
            "sellingPrice": _first_value(
                advisor_inputs.get("sellingPrice"), values.get("sellingPrice"),
                extracted_current_cost_inputs.get("sellingPrice"),
            ),
            "costPerUnit": _first_value(
                advisor_inputs.get("variableCostPerUnit"), values.get("costPerUnit"),
                extracted_current_cost_inputs.get("costPerUnit"),
            ),
            "other": _first_value(
                advisor_inputs.get("fixedCosts"), values.get("other"),
                extracted_current_cost_inputs.get("fixedCosts"),
            ),
        }
        if _filled(values, ("unitsSold", "sellingPrice", "costPerUnit")):
            period = (resolved_facts.get("units") or {}).get("period")
            fixed_expense_total, fixed_expenses_partial, missing_expense_categories = (
                _calculated_fixed_expenses(resolved_facts, requested_period=period)
            )
            expenses = {}
            if fixed_expense_total is not None:
                expenses["other"] = fixed_expense_total
            else:
                for key in ("rent", "salaries", "utilities", "marketing", "transport", "other"):
                    raw_value = values.get(key)
                    if raw_value not in (None, ""):
                        expenses[key] = raw_value
            selected["profit_loss"] = calculate_profit_loss(
                units_sold=values["unitsSold"],
                selling_price=values["sellingPrice"],
                cost_per_unit=values["costPerUnit"],
                operating_expenses=expenses,
            )
            selected["profit_loss"]["operating_expenses_provided"] = bool(expenses)
            selected["profit_loss"]["operating_expenses_partial"] = fixed_expenses_partial
            selected["profit_loss"]["missing_expense_categories"] = missing_expense_categories
            selected["profit_loss"]["cost_is_partial"] = variable_cost_is_partial
        else:
            selected["profit_loss"] = {
                "missing_inputs": [
                    label for key, label in (
                        ("unitsSold", "units sold"),
                        ("sellingPrice", "selling price"),
                        ("costPerUnit", "cost per unit"),
                    )
                    if values.get(key) in (None, "")
                ]
            }

    derived_fixed_for_period, fixed_expenses_partial, missing_expense_categories = (
        _calculated_fixed_expenses(
            resolved_facts,
            requested_period=(resolved_facts.get("units") or {}).get("period"),
        )
    )
    has_core_conversation_finances = (
        _filled(advisor_inputs, ("units", "sellingPrice", "variableCostPerUnit"))
        and derived_fixed_for_period is not None
    )
    if "break_even" in intents or (
        "profit_loss" in intents and has_core_conversation_finances
    ):
        values = financial_inputs.get("breakeven") or {}
        values = {
            **values,
            "fixedCosts": _first_value(
                advisor_inputs.get("fixedCosts"), values.get("fixedCosts"),
                extracted_current_cost_inputs.get("fixedCosts"), derived_fixed_for_period,
            ),
            "sellingPrice": _first_value(
                advisor_inputs.get("sellingPrice"), values.get("sellingPrice"),
                extracted_current_cost_inputs.get("sellingPrice"),
            ),
            "variableCost": _first_value(
                advisor_inputs.get("variableCostPerUnit"), values.get("variableCost"),
                extracted_current_cost_inputs.get("costPerUnit"),
            ),
        }
        if _filled(values, ("fixedCosts", "sellingPrice", "variableCost")):
            selected["break_even_excluding_cac"] = calculate_break_even(
                fixed_costs=values["fixedCosts"],
                selling_price=values["sellingPrice"],
                variable_cost=values["variableCost"],
            )
            selected["break_even_excluding_cac"]["fixed_costs_partial"] = fixed_expenses_partial
            selected["break_even_excluding_cac"]["missing_fixed_cost_categories"] = (
                missing_expense_categories
            )
        else:
            selected["break_even_excluding_cac"] = {
                "missing_inputs": [
                    label for key, label in (
                        ("fixedCosts", "fixed costs"),
                        ("sellingPrice", "selling price"),
                        ("variableCost", "variable cost per unit"),
                    )
                    if values.get(key) in (None, "")
                ]
            }

    if "cash_flow" in intents:
        values = financial_inputs.get("cashFlow") or {}
        cash_fact_fields = {
            "openingCash": "openingCash",
            "salesReceipts": "salesReceipts",
            "otherIncome": "otherIncome",
            "ownerInvestment": "ownerInvestment",
            "loansReceived": "loansReceived",
            "rawMaterials": "initialMaterials",
            "labour": "labourCost",
            "rent": "rent",
            "utilities": "utilitiesCost",
            "marketing": "marketingCost",
            "transport": "transportCost",
            "loanRepayments": "loanRepayments",
            "otherExpenses": "otherExpenses",
        }
        values = dict(values)
        for field, fact_key in cash_fact_fields.items():
            fact_value = _financial_fact_value(resolved_facts, fact_key)
            fact = resolved_facts.get(fact_key) or {}
            if fact_value is not None and (
                not fact.get("period")
                or fact.get("period") == "month"
            ):
                values[field] = fact_value
        cash_fields = (
            "openingCash", "salesReceipts", "otherIncome", "ownerInvestment", "loansReceived",
            "rawMaterials", "labour", "rent", "utilities", "marketing", "transport",
            "loanRepayments", "otherExpenses",
        )
        extra_months = values.get("months") or []
        has_values = any(values.get(key) not in (None, "") for key in cash_fields)
        has_extra_values = bool(extra_months) and any(
            month.get("month")
            or any((month.get("inflows") or {}).values())
            or any((month.get("outflows") or {}).values())
            for month in extra_months
            if isinstance(month, dict)
        )
        if has_values or has_extra_values:
            opening_cash_provided = values.get("openingCash") not in (None, "")
            if extra_months:
                first_month = {
                    "month": "Month 1",
                    "inflows": {
                        key: values[key] for key in (
                            "salesReceipts", "otherIncome", "ownerInvestment", "loansReceived"
                        ) if values.get(key) not in (None, "")
                    },
                    "outflows": {
                        key: values[key] for key in (
                            "rawMaterials", "labour", "rent", "utilities", "marketing",
                            "transport", "loanRepayments", "otherExpenses",
                        ) if values.get(key) not in (None, "")
                    },
                }
                selected["cash_flow"] = calculate_multi_month_cash_flow(
                    opening_cash=values.get("openingCash", 0) or 0,
                    months=[first_month, *extra_months],
                )
            else:
                selected["cash_flow"] = calculate_cash_flow(
                    opening_cash=values.get("openingCash", 0) or 0,
                    inflows={
                        key: values[key]
                        for key in (
                            "salesReceipts", "otherIncome", "ownerInvestment", "loansReceived"
                        ) if values.get(key) not in (None, "")
                    },
                    outflows={
                        key: values[key]
                        for key in (
                            "rawMaterials", "labour", "rent", "utilities", "marketing",
                            "transport", "loanRepayments", "otherExpenses",
                        ) if values.get(key) not in (None, "")
                    },
                )
            selected["cash_flow"]["opening_cash_provided"] = opening_cash_provided
            selected["cash_flow"]["costs_may_be_incomplete"] = bool(
                (financial_inputs.get("data_quality") or {}).get("cost_is_partial")
            )
            selected["cash_flow"]["missing_inflow_categories"] = [
                key for key in ("salesReceipts", "otherIncome", "ownerInvestment", "loansReceived")
                if values.get(key) in (None, "")
            ]
            selected["cash_flow"]["missing_outflow_categories"] = [
                key for key in (
                    "rawMaterials", "labour", "rent", "utilities", "marketing",
                    "transport", "loanRepayments", "otherExpenses",
                ) if values.get(key) in (None, "")
            ]
            selected["cash_flow"]["cash_flow_partial"] = bool(
                selected["cash_flow"]["missing_inflow_categories"]
                or selected["cash_flow"]["missing_outflow_categories"]
            )
        else:
            selected["cash_flow"] = {
                "missing_inputs": ["at least one confirmed cash inflow or outflow"]
            }

    if "scenarios" in intents:
        values = financial_inputs.get("scenarios") or resolved_facts.get("scenarios") or {}
        tiers = ("conservative", "expected", "optimistic")
        complete = all(
            isinstance(values.get(tier), dict)
            and _filled(values[tier], ("units", "price", "costPerUnit", "fixedCosts"))
            for tier in tiers
        )
        if complete:
            selected["scenario_comparison"] = calculate_scenarios(values)
        else:
            selected["scenario_comparison"] = {
                "missing_inputs": [
                    "conservative, expected, and optimistic units, selling prices, and variable costs"
                ]
            }

    if not selected:
        missing_by_intent = {
            "startup_budget": ["available budget or startup cost details"],
            "product_costing": ["batch quantity and cost components"],
            "selling_price": ["cost per unit"],
            "profit_loss": ["units sold", "selling price", "cost per unit"],
            "break_even": ["fixed costs", "selling price", "variable cost per unit"],
            "cash_flow": ["cash inflow or outflow details"],
        }
        return {
            "intent": intents,
            "missing_inputs": list(dict.fromkeys(
                item for intent in intents
                for item in missing_by_intent.get(intent, [])
            )) or ["Relevant calculator values are not available."],
        }
    missing_results = [
        result
        for result in selected.values()
        if isinstance(result, dict) and result.get("missing_inputs")
    ]
    response = {
        "intent": intents,
        "calculation_status": "deterministic_backend_calculation",
        "inputs_status": "calculator inputs; confirm values before making decisions",
        "results": selected,
    }
    if missing_results and len(missing_results) == len(selected):
        response["missing_inputs"] = list(dict.fromkeys(
            item for result in missing_results for item in result["missing_inputs"]
        ))
    return response


def _calculate_financial_comparison(history: dict[str, Any]) -> dict[str, Any] | None:
    def values_for(key: str) -> tuple[float | None, list[float]]:
        fact = history.get(key)
        if not isinstance(fact, dict):
            return None, []
        current = _number(fact.get("current"), key)
        previous = [
            parsed for item in fact.get("history", [])
            if isinstance(item, dict)
            and (parsed := _number(item.get("value"), key)) is not None
        ]
        return current, previous

    current_price, prior_prices = values_for("sellingPrice")
    current_cost, prior_costs = values_for("variableCostPerUnit")
    if current_price is None or current_cost is None or not prior_prices or not prior_costs:
        return None
    earlier_price, earlier_cost = prior_prices[-1], prior_costs[-1]
    return {
        "earlier": {
            "selling_price": earlier_price,
            "cost_per_order": earlier_cost,
            "profit_per_order": round(earlier_price - earlier_cost, 2),
            "profit_margin_percent": round(
                (earlier_price - earlier_cost) / earlier_price * 100, 2
            ) if earlier_price else None,
        },
        "current": {
            "selling_price": current_price,
            "cost_per_order": current_cost,
            "profit_per_order": round(current_price - current_cost, 2),
            "profit_margin_percent": round(
                (current_price - current_cost) / current_price * 100, 2
            ) if current_price else None,
        },
    }


def format_tailoring_performance(
    result: dict[str, Any],
    interpretation: str = "",
    language: str = "en",
) -> str:
    """Combine a safe conversational interpretation with backend-owned results."""
    units = int(round(float(result.get("units", 0))))
    tailor_total = float(result.get("tailor_labour_cost_per_order", 0)) * units
    transport_total = float(result.get("transport_cost_per_order", 0)) * units
    inputs = result.get("founder_provided_inputs") or {}
    revenue = float(result["revenue"])
    total_contribution = float(result["monthly_contribution"])
    contribution_margin = (
        total_contribution / revenue * 100 if revenue else 0
    )
    is_hindi = language == "hi"
    opening = interpretation.strip()
    if not opening:
        opening = (
            "आपके दिए खर्चों के आधार पर अभी कारोबार में सकारात्मक परिचालन लाभ दिखता है।"
            if is_hindi else
            "Based on the costs you shared, the business shows a positive operating result so far."
        )
    cost_note = (
        "कपड़े या अन्य सामग्री की लागत अलग से नहीं बताई गई है, इसलिए यह पूरा लाभ नहीं माना जा सकता।"
        if is_hindi else
        "Fabric or other material costs were not provided separately, so this is not a complete profit picture."
    )
    next_step = (
        "अगले ऑर्डर बढ़ाने से पहले हर ऑर्डर की सामग्री, दोबारा काम और भुगतान की वास्तविक लागत लिखें।"
        if is_hindi else
        "Before increasing order volume, track actual material, rework and payment costs for each order."
    )
    followup = (
        "क्या ₹800 में कपड़ा भी शामिल है, या कपड़े का खर्च अलग है?"
        if is_hindi else
        "Is fabric included in the ₹800 tailor payment, or is it a separate cost?"
    )
    labels = (
        {
            "inputs": "आपके दिए इनपुट [Founder-provided]",
            "orders": "ऑर्डर",
            "price": "प्रति ऑर्डर बिक्री मूल्य",
            "tailor": "प्रति ऑर्डर दर्ज़ी का भुगतान",
            "transport": "प्रति ऑर्डर परिवहन",
            "fixed": "निश्चित खर्च",
            "results": "परिणाम [Calculated]",
            "revenue": "राजस्व",
            "tailor_total": "दर्ज़ी का कुल भुगतान",
            "transport_total": "कुल परिवहन खर्च",
            "variable": "कुल परिवर्तनीय खर्च",
            "contribution_unit": "प्रति ऑर्डर योगदान",
            "contribution_total": "कुल योगदान",
            "profit": "परिचालन लाभ",
            "margin": "योगदान मार्जिन",
            "breakeven": "ब्रेक-ईवन ऑर्डर",
        } if is_hindi else {
            "inputs": "Inputs [Founder-provided]",
            "orders": "Orders",
            "price": "Selling price per order",
            "tailor": "Tailor payment per order",
            "transport": "Transport per order",
            "fixed": "Fixed costs",
            "results": "Results [Calculated]",
            "revenue": "Revenue",
            "tailor_total": "Tailor payments",
            "transport_total": "Transport",
            "variable": "Total variable costs",
            "contribution_unit": "Contribution per order",
            "contribution_total": "Total contribution",
            "profit": "Operating profit",
            "margin": "Contribution margin",
            "breakeven": "Break-even orders",
        }
    )
    return (
        f"{opening}\n\n"
        f"{cost_note} {next_step} {followup}\n\n"
        f"**{labels['inputs']}**\n"
        f"- {labels['orders']}: {inputs.get('units', units):g}\n"
        f"- {labels['price']}: ₹{float(inputs.get('selling_price', result['selling_price'])):,.2f}\n"
        f"- {labels['tailor']}: ₹{float(inputs.get('tailor_cost_per_order', result['tailor_labour_cost_per_order'])):,.2f}\n"
        f"- {labels['transport']}: ₹{float(inputs.get('transport_per_order', result['transport_cost_per_order'])):,.2f}\n"
        f"- {labels['fixed']}: ₹{float(inputs.get('fixed_costs', 0)):,.2f}\n\n"
        f"**{labels['results']}**\n"
        f"- {labels['revenue']}: ₹{revenue:,.2f}\n"
        f"- {labels['tailor_total']}: ₹{tailor_total:,.2f}\n"
        f"- {labels['transport_total']}: ₹{transport_total:,.2f}\n"
        f"- {labels['variable']}: ₹{result.get('total_variable_cost', result['variable_cost'] * float(result.get('units', 0))):,.2f}\n"
        f"- {labels['contribution_unit']}: ₹{result['contribution_before_cac']:,.2f}\n"
        f"- {labels['contribution_total']}: ₹{total_contribution:,.2f}\n"
        f"- {labels['profit']}: ₹{result['operating_profit']:,.2f}\n"
        f"- {labels['margin']}: {contribution_margin:,.2f}%\n"
        f"- {labels['breakeven']}: {result['break_even_units_excluding_cac']}"
    )


def format_saved_selling_price_records(
    records: list[dict[str, Any]], language: str = "en"
) -> str:
    """Explain each saved record from its own figures, then compare them."""
    hindi = language == "hi"

    def say(english: str, translated: str) -> str:
        return translated if hindi else english

    def percent(value: float) -> str:
        return f"{value:.2f}".rstrip("0").rstrip(".") + "%"

    lines = [
        say("**Saved Selling Price records**", "**सेव किए गए बिक्री मूल्य रिकॉर्ड**"),
        say(
            "These are calculated per-unit projections, not actual sales, revenue or realised profit.",
            "ये प्रति इकाई के गणना किए गए अनुमान हैं। ये असली बिक्री, आय या कमाया हुआ लाभ नहीं हैं।",
        ),
    ]
    for index, record in enumerate(records, start=1):
        cost, price = record["cost_per_unit"], record["selling_price"]
        profit, markup = record["profit_per_unit"], record["markup_percent"]
        margin, target = record["margin_percent"], record["target_margin"]
        saved_at = f" ({record['saved_at']})" if record.get("saved_at") else ""
        entered = [say(f"cost per unit {_rupees(cost)}", f"प्रति इकाई लागत {_rupees(cost)}")]
        blank = []
        by_markup = record["method"] == "markup" and markup is not None
        if by_markup:
            entered.append(say(f"markup {percent(markup)}", f"मार्कअप {percent(markup)}"))
        if target is not None:
            entered.append(say(f"target margin {percent(target)}", f"लक्षित मार्जिन {percent(target)}"))
        else:
            blank.append(say("target margin", "लक्षित मार्जिन"))
        if record["current_price"] is not None:
            entered.append(say(
                f"current selling price {_rupees(record['current_price'])}",
                f"मौजूदा बिक्री मूल्य {_rupees(record['current_price'])}",
            ))
        else:
            blank.insert(0, say("current selling price", "मौजूदा बिक्री मूल्य"))
        calculated = [
            say(f"selling price {_rupees(price)}", f"बिक्री मूल्य {_rupees(price)}"),
            say(f"projected profit per unit {_rupees(profit)}", f"प्रति इकाई अनुमानित लाभ {_rupees(profit)}"),
        ]
        if margin is not None:
            calculated.append(say(f"gross margin {percent(margin)}", f"सकल मार्जिन {percent(margin)}"))
        lines.extend([
            "",
            say(f"**Record {index}**{saved_at}", f"**रिकॉर्ड {index}**{saved_at}"),
            say("- You entered: ", "- आपने भरा: ") + "; ".join(entered),
        ])
        if blank:
            lines.append(
                say("- Left blank (not supplied, not zero): ", "- खाली छोड़ा (नहीं बताया, शून्य नहीं): ")
                + "; ".join(blank)
            )
        lines.append(say("- Calculated: ", "- गणना: ") + "; ".join(calculated))
        if by_markup and abs(cost * markup / 100 - profit) < 1:
            lines.append(say(
                f"- How it works: a {percent(markup)} markup on {_rupees(cost)} adds {_rupees(profit)}, "
                f"which gives {_rupees(price)}.",
                f"- कैसे निकला: {_rupees(cost)} पर {percent(markup)} मार्कअप से {_rupees(profit)} जुड़ते हैं, "
                f"इसलिए मूल्य {_rupees(price)} बनता है।",
            ))

    if len(records) > 1:
        lines.extend(["", say("**Comparison**", "**तुलना**")])
        if len(records) == 2:
            first, second = records
            for key, english, translated in (
                ("cost_per_unit", "cost per unit", "प्रति इकाई लागत"),
                ("selling_price", "selling price", "बिक्री मूल्य"),
                ("profit_per_unit", "projected profit per unit", "प्रति इकाई अनुमानित लाभ"),
            ):
                gap = first[key] - second[key]
                lines.append(
                    say(f"- Both have the same {english}.", f"- दोनों में {translated} बराबर है।")
                    if not gap else say(
                        f"- Record 1's {english} is {_rupees(abs(gap))} {'higher' if gap > 0 else 'lower'} "
                        "than Record 2's.",
                        f"- रिकॉर्ड 1 में {translated} रिकॉर्ड 2 से {_rupees(abs(gap))} {'ज़्यादा' if gap > 0 else 'कम'} है।",
                    )
                )
        else:
            for key, english, translated in (
                ("selling_price", "selling price", "बिक्री मूल्य"),
                ("profit_per_unit", "projected profit per unit", "प्रति इकाई अनुमानित लाभ"),
            ):
                values = [record[key] for record in records]
                lines.append(say(
                    f"- The {english} ranges from {_rupees(min(values))} (Record {values.index(min(values)) + 1}) "
                    f"to {_rupees(max(values))} (Record {values.index(max(values)) + 1}).",
                    f"- {translated} {_rupees(min(values))} (रिकॉर्ड {values.index(min(values)) + 1}) से "
                    f"{_rupees(max(values))} (रिकॉर्ड {values.index(max(values)) + 1}) तक है।",
                ))
        markups = {record["markup_percent"] for record in records}
        margins = {record["margin_percent"] for record in records}
        if len(markups) == len(margins) == 1 and None not in markups | margins:
            lines.append(say(
                f"- The markup is {percent(*markups)} in each record, so the gross margin is also the same, {percent(*margins)}.",
                f"- हर रिकॉर्ड में मार्कअप {percent(*markups)} है, इसलिए सकल मार्जिन भी एक जैसा {percent(*margins)} है।",
            ))

    lines.extend([
        "",
        say("**What may not be included**", "**क्या शामिल नहीं हो सकता है**"),
        say(
            "- Each record stores one total cost per unit, not what it is made of. Check whether packaging, "
            "transport, labour, overheads or taxes apply to you and are already in it.",
            "- हर रिकॉर्ड में प्रति इकाई एक ही कुल लागत है, उसका ब्योरा नहीं। देखें कि पैकेजिंग, परिवहन, मज़दूरी, "
            "ऊपरी खर्च या कर आप पर लागू होते हैं या नहीं, और लागत में जुड़े हैं या नहीं।",
        ),
        say(
            "- Projected profit per unit is the calculated selling price minus the recorded cost per unit. It excludes "
            "any applicable costs not included in that recorded cost, so it may not be your net profit.",
            "- प्रति इकाई अनुमानित लाभ का मतलब है गणना किए गए बिक्री मूल्य में से दर्ज प्रति इकाई लागत घटाना। आप पर लागू "
            "जो खर्च उस दर्ज लागत में नहीं जुड़े हैं, वे इसमें शामिल नहीं हैं, इसलिए यह आपका शुद्ध लाभ नहीं भी हो सकता।",
        ),
        "",
        say("**Next steps**", "**अगले कदम**"),
        say(
            "1. Write down what makes up the cost per unit and check each part against a bill or quote.",
            "1. प्रति इकाई लागत किन चीज़ों से बनी है, यह लिखें और हर हिस्से को बिल या कोटेशन से मिलाएँ।",
        ),
        say(
            "2. If a cost that applies to you is missing, add it and save a new calculation.",
            "2. अगर आप पर लागू कोई खर्च छूटा है, तो उसे जोड़कर नई गणना सेव करें।",
        ),
        say(
            "3. Show the calculated price to a few likely customers and compare it with what they would really pay.",
            "3. गणना किया गया मूल्य कुछ संभावित ग्राहकों को बताएँ और देखें कि वे असल में कितना देने को तैयार हैं।",
        ),
    ])
    return "\n".join(lines)


def validate_financial_response(
    reply: str,
    financial_context: dict[str, Any] | None,
    question: str = "",
    founder_values: list[str] | None = None,
    founder_budget: float | None = None,
    language: str | None = None,
) -> str:
    """Use only a number-free AI interpretation; all figures come from backend output."""
    if not isinstance(financial_context, dict):
        financial_context = {}
    language = language or ("hi" if re.search(r"[\u0900-\u097f]", question) else "en")
    safe_reply = _preserve_advice_without_unverified_financial_claims(
        reply, question, founder_values or [], founder_budget
    )
    results = financial_context.get("results") or {}
    saved_records = results.get("saved_selling_price_records")
    if saved_records:
        return format_saved_selling_price_records(saved_records, language)

    tailoring = results.get("tailoring_performance") or {}
    if tailoring:
        interpretation = _safe_financial_interpretation(reply, tailoring)
        return format_tailoring_performance(tailoring, interpretation, language)

    comparison = results.get("financial_comparison")
    if comparison:
        earlier = comparison["earlier"]
        current = comparison["current"]
        return (
            "**Financial comparison [Calculated]**\n"
            f"- Earlier selling price: ₹{earlier['selling_price']:,.2f}\n"
            f"- Earlier cost per order: ₹{earlier['cost_per_order']:,.2f}\n"
            f"- Earlier profit per order: ₹{earlier['profit_per_order']:,.2f}\n"
            f"- Earlier profit margin: {earlier['profit_margin_percent']:.2f}%\n"
            f"- Updated selling price: ₹{current['selling_price']:,.2f}\n"
            f"- Updated cost per order: ₹{current['cost_per_order']:,.2f}\n"
            f"- Updated profit per order: ₹{current['profit_per_order']:,.2f}\n"
            f"- Updated profit margin: {current['profit_margin_percent']:.2f}%"
        )

    if (
        _explicitly_declines_profit_or_sales_calculation(question)
        and not detect_financial_intents(question)
    ):
        return safe_reply or (
            "मैं बिना राशि निकाले सलाह दे सकती हूँ; कोई भी लागत खर्च करने से पहले सत्यापित करें।"
            if language == "hi" else
            "I can discuss this qualitatively; verify any costs before committing."
        )

    requests_calculation = bool(
        GENERAL_FINANCIAL_CALCULATION_REQUEST.search(question or "")
        or detect_financial_intents(question)
    ) and not (explains_price_process(question) and not financial_context)
    if is_recall_question(question) and not (results and requests_calculation):
        # The founder asked what they told us, so there is nothing to calculate.
        return safe_reply
    if financial_context.get("missing_inputs"):
        return _financial_result_unavailable(
            safe_reply, financial_context["missing_inputs"], language
        )
    if not results:
        model_calculation_claim = bool(re.search(
            r"(?:₹|INR|Rs\.?|USD|\$)\s*\d[\d,]*(?:\.\d+)?|"
            r"\b\d[\d,]*(?:\.\d+)?\s*(?:×|x)\s*\d[\d,]*(?:\.\d+)?",
            reply,
            re.I,
        ))
        if safe_reply and (requests_calculation or safe_reply != reply):
            if requests_calculation:
                return _financial_result_unavailable(safe_reply, [], language)
            return safe_reply
        if (
            not requests_calculation
            and safe_reply
            and not re.search(r"\d\s*(?:×|x)\s*\d", reply, re.I)
        ):
            # Every amount left in the answer is one the founder gave.
            return reply
        if requests_calculation or model_calculation_claim:
            return _financial_result_unavailable("", [], language)
        return reply
    missing_result_inputs = list(dict.fromkeys(
        item
        for result in results.values()
        if isinstance(result, dict)
        for item in result.get("missing_inputs", [])
    ))
    if missing_result_inputs:
        return _financial_result_unavailable(
            safe_reply if requests_calculation else "",
            missing_result_inputs,
            language,
        )
    if "startup_budget" in results:
        reply = safe_reply

    fields = []
    per_order = results.get("per_order_financials")
    if per_order:
        fields.extend([
            ("Selling price per order", per_order["selling_price"], "money"),
            ("Total cost per order", per_order["total_cost"], "money"),
            ("Profit per order", per_order["profit"], "money"),
        ])
        if per_order.get("profit_margin_percent") is not None:
            fields.append(("Profit margin per order", per_order["profit_margin_percent"], "percent"))
    break_even = results.get("break_even_excluding_cac")
    if break_even:
        fields.extend([
            ("Contribution per order", break_even["contribution_per_unit"], "money"),
            ("Contribution margin", break_even["contribution_margin_percent"], "percent"),
            ("Break-even orders", break_even["break_even_units"], "count"),
            ("Break-even revenue", break_even["break_even_revenue"], "money"),
        ])
    profit_loss = results.get("profit_loss")
    if profit_loss:
        total_cost_label = (
            "Known total costs" if profit_loss.get("cost_is_partial") else "Total costs"
        )
        fields.extend([
            ("Revenue", profit_loss["revenue"], "money"),
            ("Variable costs", profit_loss["variable_costs"], "money"),
            (total_cost_label, profit_loss["total_costs"], "money"),
            ("Gross profit", profit_loss["gross_profit"], "money"),
            ("Contribution", profit_loss["gross_profit"], "money"),
        ])
        if profit_loss.get("operating_expenses_provided"):
            expense_label = (
                "Known operating expenses (partial)"
                if profit_loss.get("operating_expenses_partial")
                else "Operating expenses"
            )
            fields.extend([
                (expense_label, profit_loss["operating_expenses"], "money"),
                (
                    "Operating profit before other unreported expenses"
                    if profit_loss.get("operating_expenses_partial")
                    else "Operating profit",
                    profit_loss["operating_profit"],
                    "money",
                ),
            ])
        if profit_loss.get("operating_expenses_provided") and profit_loss.get("profit_margin_percent") is not None:
            fields.append(("Operating profit margin", profit_loss["profit_margin_percent"], "percent"))
    unit_economics = results.get("unit_economics")
    if unit_economics:
        fields.extend([
            ("Contribution per unit", unit_economics["contribution_before_cac_per_unit"], "money"),
        ])
        if unit_economics.get("cac_provided"):
            fields.append((
                "Contribution after customer acquisition cost",
                unit_economics["contribution_after_cac_per_unit"],
                "money",
            ))
    selling_price = results.get("selling_price")
    if selling_price:
        title = (
            "Provisional selling price from known costs only [Calculated]"
            if selling_price.get("cost_is_partial")
            else "Selling price calculation [Calculated]"
        )
        fields.extend([
            (title, selling_price["selling_price"], "money"),
            ("Known cost per unit", selling_price["cost_per_unit"], "money"),
            ("Profit per unit at this price", selling_price["profit_per_unit"], "money"),
            ("Gross margin", selling_price["gross_margin_percent"], "percent"),
        ])
    product_costing = results.get("product_costing")
    if product_costing:
        cost_per_unit = product_costing.get(
            "new_cost_per_unit", product_costing.get("cost_per_unit")
        )
        if cost_per_unit is not None:
            fields.append(("Calculated cost per unit", cost_per_unit, "money"))
        batch_cost = product_costing.get(
            "new_batch_cost", product_costing.get("total_batch_cost")
        )
        if batch_cost is not None:
            fields.append(("Calculated batch cost", batch_cost, "money"))
    startup_budget = results.get("startup_budget")
    if startup_budget and "initial_investment" in startup_budget:
        if startup_budget.get("available_budget") is not None:
            fields.append(("Available startup budget", startup_budget["available_budget"], "money"))
        if startup_budget.get("input_completeness") == "known_items_only":
            fields.append(("Known startup cost subtotal", startup_budget["initial_investment"], "money"))
        else:
            fields.extend([
                ("Initial investment", startup_budget["initial_investment"], "money"),
                ("Total projected startup amount", startup_budget["total_projected"], "money"),
                ("Remaining budget", startup_budget["remaining_budget"], "money"),
            ])
    cash_flow = results.get("cash_flow")
    if cash_flow:
        cash_period = (
            cash_flow["months"][0]
            if cash_flow.get("months")
            else cash_flow
        )
        fields.extend([
            ("Cash inflows", cash_period["total_inflows"], "money"),
            ("Cash outflows", cash_period["total_outflows"], "money"),
            ("Net cash flow", cash_period["net_cash_flow"], "money"),
        ])
    scenario_comparison = results.get("scenario_comparison")
    if scenario_comparison and scenario_comparison.get("missing_inputs"):
        missing = ", ".join(scenario_comparison["missing_inputs"])
        return (
            "**Scenario comparison unavailable**\n"
            f"Please provide or confirm: {missing}."
        )
    if scenario_comparison:
        for scenario_name, scenario_result in scenario_comparison.items():
            fields.append((
                f"{scenario_name.title()} scenario operating profit",
                scenario_result["operating_profit"],
                "money",
            ))
    if not fields:
        return reply

    summary = "\n".join(
        f"- {label}: {value:,.2f}%" if kind == "percent" else
        f"- {label}: {int(value)}" if kind == "count" else
        f"- {label}: ₹{value:,.2f}"
        for label, value, kind in fields
    )
    notes = []
    if selling_price and selling_price.get("cost_is_partial"):
        notes.append(
            "Material/fabric costs have not been provided. This is a partial unit cost, "
            "not a complete product cost. The final selling price may change after the "
            "missing costs are entered."
        )
    if cash_flow:
        if not cash_flow.get("opening_cash_provided"):
            notes.append(
                "Opening cash was not provided; closing cash is not established by this result."
            )
        if cash_flow.get("costs_may_be_incomplete"):
            notes.append("Some product costs are not yet included in the cash outflows.")
        if cash_flow.get("cash_flow_partial"):
            notes.append(
                "This net cash flow includes only the inflows and outflows provided; "
                "unreported cash movements are not included."
            )
    if profit_loss and profit_loss.get("cost_is_partial"):
        notes.append(
            "The variable cost is based only on the components provided; add any other "
            "per-unit costs before treating gross profit as complete."
        )
    if profit_loss and profit_loss.get("operating_expenses_partial"):
        notes.append(
            "Only the operating-expense categories provided are included; other unreported "
            "expenses may reduce the operating result."
        )
    if profit_loss and not profit_loss.get("operating_expenses_provided"):
        notes.append(
            "Operating expenses were not provided, so operating profit and its margin are unavailable."
        )
    if startup_budget and startup_budget.get("input_completeness") == "known_items_only":
        notes.append(
            "The startup subtotal includes only the listed categories; remaining budget and "
            "total project cost cannot be established until other startup categories are known."
        )
    if unit_economics and unit_economics.get("cost_is_partial"):
        notes.append(
            "Contribution uses only the variable-cost components provided; add other costs "
            "before treating it as complete."
        )
    if break_even and break_even.get("fixed_costs_partial"):
        notes.append(
            "Break-even uses only the fixed-cost categories provided; other recurring expenses "
            "may increase the break-even quantity."
        )
    suffix = f"\n\n{' '.join(notes)}" if notes else ""
    interpretation = (
        _safe_financial_interpretation(reply, profit_loss)
        if profit_loss else ""
    )
    if profit_loss and not interpretation:
        operating_profit = profit_loss["operating_profit"]
        interpretation = (
            "The supplied figures show a positive operating result. Keep tracking actual "
            "costs and demand before expanding; this calculation does not guarantee future sales."
            if operating_profit > 0 else
            "The supplied figures show an operating loss. Review the recorded costs and pricing "
            "before committing to expansion."
            if operating_profit < 0 else
            "The supplied figures show break-even operating results. Keep monitoring costs and "
            "sales before changing your plan."
        )
    opening = f"{interpretation}\n\n" if interpretation else ""
    return f"{opening}**Results [Calculated]**\n{summary}{suffix}"


def _financial_result_unavailable(
    advice: str, missing_inputs: list[str], language: str
) -> str:
    missing = ", ".join(str(value) for value in missing_inputs if value)
    if language == "hi":
        message = (
            f"**गणना परिणाम उपलब्ध नहीं**\nसही गणना के लिए कृपया यह जानकारी दें: {missing}."
            if missing else
            "आपके दिए आँकड़े नोट कर लिए हैं। अभी कोई सत्यापित गणना परिणाम उपलब्ध नहीं है, "
            "इसलिए मैंने कोई राशि या वित्तीय परिणाम नहीं निकाला है।"
        )
    else:
        message = (
            f"**Calculated result unavailable**\n"
            f"To calculate this accurately, please provide or confirm: {missing}."
            if missing else
            "I’ve noted your figures. No deterministic calculation result is available yet, "
            "so I haven’t calculated a financial amount."
        )
    return f"{advice.rstrip()}\n\n{message}" if advice.strip() else message


def _preserve_advice_without_unverified_financial_claims(
    reply: str,
    question: str,
    founder_values: list[str],
    founder_budget: float | None = None,
) -> str:
    """Keep the advice and its layout; drop every amount the founder did not supply.

    Calling an amount an estimate does not make it known, so labelled guesses go too.
    """
    known_values = set()
    for value in founder_values:
        try:
            known_values.add(round(float(str(value).replace(",", "")), 2))
        except (TypeError, ValueError):
            continue
    known_values.update(amounts_in(question))
    if founder_budget is not None and founder_budget in {
        round(float(number.replace(",", "")), 2)
        for number in re.findall(r"\d[\d,]*(?:\.\d+)?", question or "")
    }:
        known_values.add(founder_budget)

    arithmetic_pattern = re.compile(
        r"(?:\d[\d,]*(?:\.\d+)?\s*(?:×|x|[*÷/])\s*\d[\d,]*(?:\.\d+)?|"
        r"\b(?:calculated|equals?|totals?|profit|revenue|margin|break[- ]?even|"
        r"contribution|cash flow|लाभ|राजस्व|मुनाफ़ा|मुनाफा|मार्जिन|ब्रेक[- ]?ईवन)\b"
        r"[^\n]{0,48}\d)",
        re.I,
    )

    def unsupported(piece: str) -> bool:
        piece = PERCENT_STEP_RE.sub("", piece)
        if AMOUNT_IN_WORDS_RE.search(piece) and not AMOUNT_IN_WORDS_RE.search(question or ""):
            return True
        amounts = [*amounts_in(piece), *unmarked_amounts_in(piece)]
        if not amounts or restates_founder_budget(piece, founder_budget):
            return False
        if any(value not in known_values for value in amounts):
            return True
        if states_budget_as_cost(piece, founder_budget):
            return True
        return bool(arithmetic_pattern.search(piece)) and not known_values

    return remove_unsupported_amounts(reply, unsupported, known_values)


def _safe_financial_interpretation(reply: str, result: dict[str, Any]) -> str:
    interpretation = (reply or "").strip()
    unsafe = re.compile(
        r"\b(?:fabric|material)\s+(?:costs?\s+)?(?:are\s+)?included\b|"
        r"\ball costs are included\b|\bno risk\b|"
        r"\[(?:calculated(?: from estimates)?|founder-provided|estimate)\]",
        re.I,
    )
    sentences = re.split(r"(?<=[.!?])\s+|\n+", interpretation)
    interpretation = " ".join(
        sentence.strip(" -*")
        for sentence in sentences
        if sentence.strip()
        and not re.search(r"\d|₹|%", sentence)
        and not unsafe.search(sentence)
    )
    if not interpretation:
        return ""
    operating_profit = float(result.get("operating_profit", 0))
    describes_loss = bool(re.search(
        r"\b(?:loss|loss-making|unprofitable|negative operating result|operating at a loss)\b",
        interpretation,
        re.I,
    ))
    describes_profit = bool(re.search(
        r"\b(?:profitable|positive operating result|profit-making)\b",
        interpretation,
        re.I,
    ))
    return "" if (
        (operating_profit > 0 and describes_loss) or
        (operating_profit < 0 and describes_profit)
    ) else interpretation
