"""Normalize founder-provided financial facts from conversation text."""

from __future__ import annotations

import re
from typing import Any


ADVISOR_CALCULATOR_INPUTS = {
    "unit_economics": {
        "required": ("sellingPrice", "variableCostPerUnit"),
        "optional": ("units", "fixedCosts", "cac", "unitsPerCustomer"),
    },
    "product_costing": {
        "required": ("batchQuantity", "at least one cost component with a known basis"),
        "optional": ("materialCost", "labourCost", "packagingCost", "transportCost", "utilitiesCost", "sellingPrice"),
    },
    "selling_price": {
        "required": ("variableCostPerUnit", "markup or targetMargin"),
        "optional": ("selling method"),
    },
    "profit_loss": {
        "required": ("units", "sellingPrice", "variableCostPerUnit"),
        "optional": ("fixedCosts or itemized operating expenses for the same period"),
    },
    "break_even": {
        "required": ("sellingPrice", "variableCostPerUnit", "fixedCosts"),
        "optional": ("CAC only when explicitly supplied"),
    },
    "cash_flow": {
        "required": ("at least one confirmed inflow or outflow"),
        "optional": ("openingCash", "dated or month-specific inflows and outflows"),
    },
    "scenarios": {
        "required": ("units, price, variable cost, and fixed costs for each scenario"),
        "optional": (),
    },
    "startup_budget": {
        "required": ("at least one categorized startup cost"),
        "optional": ("availableBudget and other categorized setup costs"),
    },
}

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_AMOUNT = re.compile(
    r"(?P<number>(?:\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d+)?)"
    r"\s*(?P<scale>thousand|lakh|lac|crore|हज़ार|हजार|लाख|करोड़|करोड|k)?",
    re.I,
)
_CORRECTION = re.compile(
    r"\b(?:actually|instead|now|updated|update|changed|correction|new(?:ly)?)\b|"
    r"दरअसल|अब|बदल|सुधार",
    re.I,
)

_ALIASES: dict[str, str] = {
    "sellingPrice": (
        r"\b(?:selling\s+price(?:\s+per\s+(?:unit|order|piece))?|"
        r"(?<!purchase\s)(?<!buying\s)price\s+per\s+(?:unit|order|piece)|"
        r"charge(?:\s+per\s+(?:unit|order|piece))?)\b|"
        r"बिक्री मूल्य|बेचने का मूल्य"
    ),
    "purchasePrice": r"\b(?:purchase|buying)\s+price\b|खरीद मूल्य",
    "variableCostPerUnit": (
        r"\b(?:total\s+variable\s+cost|variable\s+cost|unit\s+cost|"
        r"cost\s+to\s+make(?:\s+one)?(?:\s+(?:unit|order|piece))?|"
        r"cost\s+per\s+(?:unit|order|piece))\b|"
        r"कुल परिवर्तनीय लागत|प्रति इकाई लागत|इकाई लागत"
    ),
    "materialCost": (
        r"\b(?:raw\s+material|materials?|fabric|ingredients?)(?:\s+cost)?\b|"
        r"कच्च[ेा]\s+माल(?:\s+की\s+लागत)?|सामग्री|कपड़ा|कपड़ा|सामान"
    ),
    "labourCost": (
        r"\b(?:labou?r|wages?|worker\s+pay|tailor\s+payment)(?:\s+cost)?\b|"
        r"मजदूरी|मज़दूरी|श्रम लागत|कारीगर का भुगतान"
    ),
    "packagingCost": r"\bpackaging(?:\s+cost)?\b|पैकिंग|पैकेजिंग",
    "transportCost": r"\b(?:transport|transportation|delivery|shipping)(?:\s+cost)?\b|परिवहन|ढुलाई",
    "utilitiesCost": r"\b(?:utilities|electricity|fuel)(?:\s+cost)?\b|बिजली खर्च|ईंधन खर्च",
    "fixedCosts": (
        r"\b(?:fixed\s+(?:monthly\s+)?(?:costs?|expenses?)|"
        r"monthly\s+(?:fixed\s+)?(?:costs?|expenses?))\b|"
        r"मासिक निश्चित खर्च|मासिक स्थायी खर्च|निश्चित खर्च|स्थायी खर्च"
    ),
    "rent": r"\b(?:rent|lease)\b|किराया",
    "salaries": r"\b(?:salaries|salary|payroll)\b|वेतन",
    "marketingCost": r"\bmarketing(?:\s+expenses?)?\b|विपणन खर्च",
    "otherExpenses": r"\bother\s+(?:operating\s+)?expenses?\b|अन्य खर्च",
    "units": (
        r"\b(?:orders?|units?\s+sold|bags?\s+sold|sales\s+volume|"
        r"quantity\s+sold)\b|ऑर्डर|आदेश|इकाइयाँ|इकाइयां|मात्रा"
    ),
    "batchQuantity": (
        r"\b(?:batch\s+(?:of|quantity|size)|units?\s+(?:produced|per\s+batch)|"
        r"production\s+quantity)\b|बैच की मात्रा|उत्पादन मात्रा"
    ),
    "availableBudget": (
        r"\b(?:available\s+budget|startup\s+budget|starting\s+budget|"
        r"startup\s+capital|available\s+capital)\b|उपलब्ध बजट|शुरुआती बजट"
    ),
    "equipmentCost": r"\b(?:equipment|machinery|machine)(?:\s+cost)?\b|मशीन की लागत|उपकरण लागत",
    "toolsCost": r"\btools?(?:\s+cost)?\b|औज़ार|औजार",
    "technologyCost": r"\b(?:technology|software)(?:\s+cost)?\b|तकनीक की लागत",
    "initialMaterials": r"\b(?:initial|startup|starting)\s+materials?\b|शुरुआती सामग्री",
    "startupPackaging": r"\b(?:initial|startup|starting)\s+packaging\b|शुरुआती पैकिंग",
    "registrationCost": r"\b(?:registration|licen[cs]e|permit)(?:\s+cost)?\b|पंजीकरण शुल्क",
    "rentDeposit": r"\b(?:rent\s+deposit|security\s+deposit)\b|किराया जमा",
    "workingCapital": r"\bworking\s+capital\b|कार्यशील पूंजी|कार्यशील पूँजी",
    "setupCosts": r"\b(?:setup|set-up)\s+costs?\b|स्थापना लागत",
    "openingCash": r"\bopening\s+(?:cash|balance)\b|शुरुआती नकद|प्रारंभिक शेष",
    "salesReceipts": r"\b(?:sales\s+receipts|cash\s+received|cash\s+inflows)\b|बिक्री से प्राप्त नकद",
    "otherIncome": r"\bother\s+income\b|अन्य आय",
    "ownerInvestment": r"\bowner(?:'s)?\s+investment\b|मालिक का निवेश",
    "loansReceived": r"\b(?:loans?\s+received|funding\s+received)\b|प्राप्त ऋण",
    "markup": r"\bmarkup\b|मार्कअप",
    "targetMargin": r"\b(?:target\s+)?(?:profit\s+)?margin\b|लाभ मार्जिन",
    "discountPercent": r"\bdiscount\b|छूट",
    "taxPercent": r"\b(?:tax|GST)\b|कर",
}

_STARTUP_LABELS = {
    "availableBudget", "equipmentCost", "toolsCost", "initialMaterials",
    "startupPackaging", "registrationCost", "rentDeposit", "workingCapital", "setupCosts",
    "technologyCost",
}


def _amount_value(match: re.Match[str]) -> float:
    number = match.groupdict().get("number") or match.groupdict().get("amount")
    value = float(number.replace(",", "").translate(_DEVANAGARI_DIGITS))
    scale = (match.group("scale") or "").casefold()
    if scale in {"thousand", "k", "हज़ार", "हजार"}:
        value *= 1_000
    elif scale in {"lakh", "lac", "लाख"}:
        value *= 100_000
    elif scale in {"crore", "करोड़", "करोड"}:
        value *= 10_000_000
    return value


def _amounts_near(text: str, position: int) -> list[tuple[int, float]]:
    candidates: list[tuple[int, float]] = []
    after = text[position : position + 48]
    before = text[max(0, position - 48) : position]
    for match in _AMOUNT.finditer(after):
        prefix = after[: match.start()]
        if len(prefix.strip()) > 22 or re.search(r"\d\s*$", prefix):
            continue
        candidates.append((position + match.start(), _amount_value(match)))
        break
    for match in _AMOUNT.finditer(before):
        suffix = before[match.end() :]
        if len(suffix.strip()) > 22 or re.search(r"\d\s*$", suffix):
            continue
        candidates.append((max(0, position - len(before)) + match.start(), _amount_value(match)))
    return candidates


def _explicit_alternative(
    text: str,
    position: int,
    amount_match: re.Match[str] | None,
) -> tuple[int, float] | None:
    if amount_match is None:
        return None
    tail = text[position + amount_match.end() :]
    connector = re.match(r"\s*(?:or|या)\s*", tail, re.I)
    if connector is None:
        return None
    alternative = tail[connector.end() :]
    currency = re.match(r"\s*(?:₹\s*|INR\s*|Rs\.?\s*)", alternative, re.I)
    offset = currency.end() if currency else 0
    match = _AMOUNT.match(alternative, offset)
    if match is None:
        return None
    return (
        position + amount_match.end() + connector.end() + offset,
        _amount_value(match),
    )


def _basis(clause: str, key: str) -> tuple[str | None, str | None]:
    text = clause.casefold()
    if re.search(r"\b(?:startup|starting|initial|setup|one[- ]time)\b|शुरुआती|प्रारंभिक", text):
        return "startup", "one_time"
    periods = (
        (r"\b(?:monthly|per month|each month|every month)\b|मासिक|हर महीने", "month"),
        (r"\b(?:weekly|per week|each week|every week)\b|साप्ताहिक|हर सप्ताह", "week"),
        (r"\b(?:daily|per day|each day|every day)\b|दैनिक|हर दिन", "day"),
        (r"\b(?:annual(?:ly)?|yearly|per year|each year)\b|वार्षिक|हर साल", "year"),
    )
    period = next((name for pattern, name in periods if re.search(pattern, text)), None)
    if key == "units":
        return "unit", period
    if key == "batchQuantity":
        return "batch", period
    if key in _STARTUP_LABELS:
        return "startup", period or "one_time"
    if key in {"fixedCosts", "markup", "targetMargin", "discountPercent", "taxPercent"}:
        return None, period
    if re.search(
        r"\b(?:per|each)\s+(?!(?:month|week|day|year)\b)[\w-]+|"
        r"/(?!month\b|week\b|day\b|year\b)[\w-]+|प्रति(?!\s*(?:माह|महीने|सप्ताह|दिन|साल))\s*\S+",
        text,
    ):
        return "unit", period
    if re.search(r"\b(?:batch|total)\b|बैच", text):
        return "batch", period
    return None, period


def _sentence_clauses(line: str) -> list[str]:
    return [
        part.strip()
        for part in re.split(r"(?<=[.!?])\s+(?=[A-Z₹अ-ह])|;", line)
        if part.strip()
    ]


def _find_clause_facts(clause: str) -> list[tuple[str, dict[str, Any]]]:
    text = clause.translate(_DEVANAGARI_DIGITS)
    candidates: list[tuple[str, dict[str, Any]]] = []
    hypothetical = bool(re.search(
        r"\b(?:what if|suppose|hypothetical|estimate|estimated|assuming|if i|if we)\b|"
        r"अगर|मान लीजिए|अनुमान",
        text,
        re.I,
    ))

    quantity_patterns = (
        ("units", re.compile(
            r"(?P<amount>\d[\d,]*(?:\.\d+)?)"
            r"(?:\s+(?:or|या)\s+(?P<alternate>\d[\d,]*(?:\.\d+)?))?\s+"
            r"orders?\b"
            r"(?P<period>.{0,18}\b(?:monthly|weekly|daily|per\s+month|per\s+week|every\s+month|every\s+week)\b)?",
            re.I,
        )),
        ("units", re.compile(
            r"\b(?:i\s+)?(?:sell|sold|complete|completed|receive|received|fulfil(?:l)?|fulfilled)\s+"
            r"(?P<amount>\d[\d,]*(?:\.\d+)?)"
            r"(?:\s+(?:or|या)\s+(?P<alternate>\d[\d,]*(?:\.\d+)?))?\s+"
            r"(?:(?:[\w-]+\s+){0,3})"
            r"(?!(?:each|every|per|monthly|weekly|daily|month|week|day|year)\b)[\w-]+\b"
            r"(?P<period>.{0,18}\b(?:monthly|weekly|daily|per\s+month|per\s+week|every\s+month|every\s+week)\b)?",
            re.I,
        )),
        ("units", re.compile(
            r"(?P<amount>\d[\d,]*(?:\.\d+)?)"
            r"(?:\s+(?:or|या)\s+(?P<alternate>\d[\d,]*(?:\.\d+)?))?\s+"
            r"(?:(?:[\w-]+\s+){0,3})"
            r"(?!(?:each|every|per|monthly|weekly|daily|month|week|day|year)\b)[\w-]+\s+sold\b"
            r"(?P<period>.{0,18}\b(?:monthly|weekly|daily|per\s+month|per\s+week|every\s+month|every\s+week)\b)?",
            re.I,
        )),
        ("batchQuantity", re.compile(
            r"\b(?:i\s+)?(?:make|made|produce|produced|manufacture|manufactured|prepare|prepared)\s+"
            r"(?P<amount>\d[\d,]*(?:\.\d+)?)"
            r"(?:\s+(?:or|या)\s+(?P<alternate>\d[\d,]*(?:\.\d+)?))?"
            r"(?P<period>.{0,18}\b(?:monthly|weekly|daily|per\s+month|per\s+week|every\s+month|every\s+week)\b)?",
            re.I,
        )),
        ("batchQuantity", re.compile(
            r"\b(?:batch\s+(?:of|quantity|size)|production\s+quantity)\s*[:=]?\s*"
            r"(?P<amount>\d[\d,]*(?:\.\d+)?)\b",
            re.I,
        )),
    )
    for key, pattern in quantity_patterns:
        for match in pattern.finditer(text):
            fact_key = key
            if key == "units" and re.search(
                r"\b(?:make|made|produce|produced|manufacture|manufactured|prepare|prepared)\s*$",
                text[max(0, match.start() - 24) : match.start()],
                re.I,
            ):
                fact_key = "batchQuantity"
            basis, period = _basis(clause, fact_key)
            if match.groupdict().get("period"):
                period = "month" if re.search(r"month|monthly", match.group("period"), re.I) else "week"
            for amount_key in ("amount", "alternate"):
                amount_text = match.groupdict().get(amount_key)
                if amount_text is None:
                    continue
                candidates.append((fact_key, {
                    "value": float(amount_text.replace(",", "")),
                    "basis": basis,
                    "period": period,
                    "provenance": "Estimate" if hypothetical else "Founder-provided",
                    "source": "Conversation",
                    "confidence": 0.6 if hypothetical else 0.9,
                    "unit": "count",
                    "ambiguous": False,
                }))

    for key, alias in _ALIASES.items():
        for label in re.finditer(alias, text, re.I):
            prefix = text[max(0, label.start() - 14) : label.start()]
            if key == "variableCostPerUnit" and re.search(
                r"\b(?:material|raw\s+material|labou?r|packaging|transport|shipping|"
                r"utilities|electricity|wages?|salaries)\s*$",
                prefix,
                re.I,
            ):
                continue
            if key == "units" and re.search(r"(?:\bper|\beach|प्रति)\s*$", prefix, re.I):
                continue
            if key == "units" and re.search(r"\d[\d,]*\s+(?:[\w-]+\s+)?$", prefix):
                continue
            # Do not interpret the count in "I sell 20 bags ..." as a price.
            if key == "sellingPrice" and re.search(
                r"\b(?:i\s+)?sell\s+\d[\d,]*\s+", text[max(0, label.start() - 12) : label.start()],
                re.I,
            ):
                continue
            matches = _amounts_near(text, label.end())
            if not matches:
                matches = _amounts_near(text, label.start())
            if not matches:
                continue
            position, amount = min(matches, key=lambda item: abs(item[0] - label.end()))
            amount_match = _AMOUNT.match(text[position:])
            if (
                key not in {"markup", "targetMargin", "discountPercent", "taxPercent"}
                and amount_match
                and text[position + amount_match.end() :].lstrip().startswith("%")
            ):
                continue
            # A bare rate, item price, discount or tax is not a selling price.
            if key == "sellingPrice" and re.search(
                r"\b(?:purchase|buying)\s*$", text[max(0, label.start() - 16) : label.start()], re.I
            ):
                continue
            amount_end = position + (amount_match.end() if amount_match else 0)
            amounts = [(position, amount)]
            alternative = _explicit_alternative(text, position, amount_match)
            if alternative:
                amounts.append(alternative)
            if amount_match and amount_match.group("scale"):
                amount = _amount_value(amount_match)
            basis_scope = text[
                max(0, min(position, label.start()) - 8) :
                min(len(text), max(amount_end, label.end()) + 22)
            ]
            basis, period = _basis(basis_scope, key)
            if (
                basis is None
                and key in {"materialCost", "labourCost", "packagingCost", "transportCost", "utilitiesCost"}
                and re.search(r"\bbatch\b|बैच", text, re.I)
            ):
                basis = "batch"
            if (
                basis is None
                and key in {"materialCost", "labourCost", "packagingCost", "transportCost", "utilitiesCost"}
                and re.search(r"\b(?:startup|starting|initial|setup|set-up)\b|शुरुआती|प्रारंभिक", text, re.I)
            ):
                basis, period = "startup", "one_time"
            if basis == "unit":
                period = None
            if key in {"markup", "targetMargin", "discountPercent", "taxPercent"}:
                basis = "percent"
                period = None
            for candidate_position, candidate_amount in amounts:
                candidate_match = _AMOUNT.match(text[candidate_position:])
                candidate_scope = text[
                    max(0, min(candidate_position, label.start()) - 8) :
                    min(
                        len(text),
                        max(
                            candidate_position + (candidate_match.end() if candidate_match else 0),
                            label.end(),
                        ) + 22,
                    )
                ]
                candidate_basis, candidate_period = _basis(candidate_scope, key)
                if candidate_basis is None:
                    candidate_basis, candidate_period = basis, period
                if candidate_basis == "unit":
                    candidate_period = None
                if key in {"markup", "targetMargin", "discountPercent", "taxPercent"}:
                    candidate_basis = "percent"
                    candidate_period = None
                candidates.append((key, {
                    "value": candidate_amount,
                    "basis": candidate_basis,
                    "period": candidate_period,
                    "provenance": "Estimate" if hypothetical else "Founder-provided",
                    "source": "Conversation",
                    "confidence": 0.6 if hypothetical else 0.85,
                    "unit": "percent" if key in {"markup", "targetMargin", "discountPercent", "taxPercent"} else "INR",
                    "ambiguous": False,
                }))
            break

    labour_payment = re.search(
        r"\b(?:pay|paid|paying)\s+(?:(?:₹|INR|Rs\.?)\s*)?"
        r"(?P<number>\d[\d,]*(?:\.\d+)?)\s*(?P<scale>thousand|lakh|lac|crore|k)?"
        r"\s*(?:per\s+(?:unit|order|piece|job))?\s+to\s+(?:a\s+|the\s+)?"
        r"(?:tailor|worker|labou?rer|employee)\b",
        text,
        re.I,
    )
    if labour_payment:
        candidates.append(("labourCost", {
            "value": _amount_value(labour_payment),
            "basis": "unit",
            "period": None,
            "provenance": "Estimate" if hypothetical else "Founder-provided",
            "source": "Conversation",
            "confidence": 0.85,
            "unit": "INR",
            "ambiguous": False,
        }))

    # "I sell 20 bags ... for ₹600 each" is a common conversational price form.
    if re.search(r"\b(?:sell|sold|selling|charge|charging)\b", text, re.I):
        price_match = re.search(
            r"\bfor\s+(?:(?:₹|INR|Rs\.?)\s*)?"
            r"(?P<amount>\d[\d,]*(?:\.\d+)?)\s*"
            r"(?P<scale>thousand|lakh|lac|crore|k)?"
            r"(?:\s+(?:or|या)\s+(?:(?:₹|INR|Rs\.?)\s*)?"
            r"(?P<alternate>\d[\d,]*(?:\.\d+)?)\s*"
            r"(?P<alternate_scale>thousand|lakh|lac|crore|k)?)?"
            r"\s*(?:each|per\s+\w+)\b",
            text,
            re.I,
        )
        if price_match:
            basis_scope = text[max(0, price_match.start() - 10) : price_match.end() + 10]
            basis, period = _basis(basis_scope, "sellingPrice")
            for amount_key, scale_key in (("amount", "scale"), ("alternate", "alternate_scale")):
                if not price_match.groupdict().get(amount_key):
                    continue
                value = float(price_match.group(amount_key).replace(",", ""))
                scale = (price_match.group(scale_key) or "").casefold()
                if scale in {"thousand", "k"}:
                    value *= 1_000
                elif scale in {"lakh", "lac"}:
                    value *= 100_000
                elif scale == "crore":
                    value *= 10_000_000
                candidates.append(("sellingPrice", {
                    "value": value,
                    "basis": basis or "unit",
                    "period": period,
                    "provenance": "Estimate" if hypothetical else "Founder-provided",
                    "source": "Conversation",
                    "confidence": 0.85,
                    "unit": "INR",
                    "ambiguous": False,
                }))
        else:
            at_price_match = re.search(
                r"\b(?:sell|sold|selling|charge|charging|"
                r"expect\s+to\s+sell|plan\s+to\s+sell)\b"
                r".{0,60}?\bat\s+(?:(?:₹|INR|Rs\.?)\s*)?"
                r"(?P<number>\d[\d,]*(?:\.\d+)?)\s*"
                r"(?P<scale>thousand|lakh|lac|crore|k)?\s*"
                r"(?:per\s+[\w-]+|each)\b",
                text,
                re.I,
            )
            if at_price_match:
                basis_scope = text[
                    max(0, at_price_match.start() - 10) : at_price_match.end() + 10
                ]
                basis, period = _basis(basis_scope, "sellingPrice")
                candidates.append(("sellingPrice", {
                    "value": _amount_value(at_price_match),
                    "basis": basis or "unit",
                    "period": period,
                    "provenance": "Estimate" if hypothetical else "Founder-provided",
                    "source": "Conversation",
                    "confidence": 0.85 if not hypothetical else 0.6,
                    "unit": "INR",
                    "ambiguous": False,
                }))
    order_price_match = re.search(
        r"\b\d[\d,]*(?:\.\d+)?\s+(?:orders?|units?)\b"
        r".{0,30}?\bat\s+(?:(?:₹|INR|Rs\.?)\s*)?"
        r"(?P<number>\d[\d,]*(?:\.\d+)?)\s*"
        r"(?P<scale>thousand|lakh|lac|crore|k)?\s*"
        r"(?:per\s+(?:order|unit|piece)|each)\b",
        text,
        re.I,
    )
    if order_price_match:
        basis, period = _basis(text, "sellingPrice")
        candidates.append(("sellingPrice", {
            "value": _amount_value(order_price_match),
            "basis": basis or "unit",
            "period": period,
            "provenance": "Estimate" if hypothetical else "Founder-provided",
            "source": "Conversation",
            "confidence": 0.85 if not hypothetical else 0.6,
            "unit": "INR",
            "ambiguous": False,
        }))
    return candidates


def extract_financial_facts(text: str) -> dict[str, dict[str, Any]]:
    """Return latest normalized facts with source, confidence, units and ambiguity."""
    latest: dict[str, dict[str, Any]] = {}
    for line in (text or "").splitlines():
        line_candidates: dict[str, list[dict[str, Any]]] = {}
        line_scenarios: dict[str, dict[str, Any]] = {}
        for clause in _sentence_clauses(line):
            clause_facts = _find_clause_facts(clause)
            for key, fact in clause_facts:
                line_candidates.setdefault(key, []).append(fact)
            tier_match = re.search(
                r"\b(conservative|expected|optimistic|best[- ]case|worst[- ]case)\b",
                clause,
                re.I,
            )
            if tier_match:
                tier = tier_match.group(1).casefold().replace("-", "_").replace(" ", "_")
                tier = {"best_case": "optimistic", "worst_case": "conservative"}.get(tier, tier)
                for key, fact in clause_facts:
                    scenario_key = {
                        "units": "units",
                        "sellingPrice": "price",
                        "variableCostPerUnit": "costPerUnit",
                        "fixedCosts": "fixedCosts",
                    }.get(key)
                    if scenario_key and not fact.get("ambiguous"):
                        line_scenarios.setdefault(tier, {})[scenario_key] = fact["value"]
        correction = bool(_CORRECTION.search(line))
        for key, facts in line_candidates.items():
            values = {fact["value"] for fact in facts}
            current = dict(facts[-1])
            if len(values) > 1:
                current["ambiguous"] = True
                current["confidence"] = 0.0
                current["conflicting_values"] = sorted(values)
            if current.get("provenance") == "Estimate":
                latest.setdefault("estimates", {})[key] = current
                continue
            previous = latest.get(key)
            if previous and current.get("basis") is None:
                current["basis"] = previous.get("basis")
            if previous and current.get("period") is None:
                current["period"] = previous.get("period")
            if previous and current["value"] != previous["value"] and correction:
                current["history"] = [
                    *previous.get("history", []),
                    {key_name: previous.get(key_name) for key_name in (
                        "value", "provenance", "source", "basis", "period"
                    )},
                ][-10:]
            elif previous and not correction and (
                current["value"] != previous["value"] or previous.get("ambiguous")
            ):
                current["ambiguous"] = True
                current["confidence"] = 0.0
                current["conflicting_values"] = list(dict.fromkeys([
                    *previous.get("conflicting_values", []),
                    previous["value"],
                    *values,
                ]))
            latest[key] = current
        if line_scenarios:
            previous_scenarios = latest.get("scenarios") or {}
            latest["scenarios"] = {
                **previous_scenarios,
                **line_scenarios,
            }
    return latest
