
import re
import sqlite3
import math
from pathlib import Path
from typing import Optional


# ---------------------------------------------------------
# DATABASE
# ---------------------------------------------------------

DB_PATH = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "udyamai_prices.db"
)


# ---------------------------------------------------------
# BUSINESS INDUSTRY CLASSIFICATION
# ---------------------------------------------------------

INDUSTRY_KEYWORDS = {
    "agriculture": [
        "farming", "farmer", "agriculture", "crop",
        "cultivation", "harvesting", "seeds", "fertilizer"
    ],

    "food_processing": [
        "food processing", "makhana", "fox nut",
        "foxnut", "pickle", "papad", "spices",
        "flour", "bakery", "snacks", "dairy",
        "packaged food", "food manufacturing"
    ],

    "textile_and_tailoring": [
        "tailoring", "tailor", "clothing", "garment",
        "textile", "fabric", "boutique", "embroidery",
        "weaving", "handloom", "fashion"
    ],

    "handicrafts": [
        "handicraft", "handmade", "artisan",
        "pottery", "terracotta", "handicraft products",
        "craft", "woodwork", "traditional art"
    ],

    "retail_and_trading": [
        "retail", "shop", "grocery", "kirana",
        "trading", "reselling", "wholesale",
        "distributor", "store", "inventory"
    ],

    "beauty_and_personal_care": [
        "salon", "beauty parlour", "beauty parlor",
        "cosmetics", "skincare", "makeup",
        "personal care", "spa"
    ],

    "services": [
        "consultancy", "consulting", "tuition",
        "coaching", "repair", "cleaning",
        "digital services", "freelancing",
        "professional services"
    ],

    "manufacturing": [
        "manufacturing", "factory", "production",
        "machinery", "industrial", "assembly"
    ],

    "technology": [
        "software", "technology", "IT services",
        "app development", "web development",
        "electronics", "digital product"
    ]
}


INDUSTRY_LABELS = {
    "agriculture": "Agriculture",
    "food_processing": "Food processing",
    "textile_and_tailoring": "Textiles and tailoring",
    "handicrafts": "Handicrafts and traditional products",
    "retail_and_trading": "Retail and trading",
    "beauty_and_personal_care": "Beauty and personal care",
    "services": "Services",
    "manufacturing": "Manufacturing",
    "technology": "Technology",
    "general": "General or not yet classified"
}


def detect_business_industry(text: str) -> dict:
    """
    Identify a likely business industry from the founder's
    description. This is a suggestion, not a verified fact.
    """

    text = (text or "").lower()

    matches = []

    for industry, keywords in INDUSTRY_KEYWORDS.items():
        matched_keywords = [
            keyword for keyword in keywords
            if keyword in text
        ]

        if matched_keywords:
            matches.append({
                "industry": industry,
                "label": INDUSTRY_LABELS[industry],
                "matched_keywords": matched_keywords,
                "match_count": len(matched_keywords)
            })

    if not matches:
        return {
            "industry": "general",
            "label": INDUSTRY_LABELS["general"],
            "classification_status": "needs_confirmation"
        }

    matches.sort(
        key=lambda item: item["match_count"],
        reverse=True
    )

    best = matches[0]

    return {
        "industry": best["industry"],
        "label": best["label"],
        "classification_status": "keyword_based_suggestion",
        "matched_keywords": best["matched_keywords"],
        "other_possible_industries": [
            item["industry"] for item in matches[1:]
        ]
    }


# ---------------------------------------------------------
# BUSINESS QUESTION CLASSIFICATION
# ---------------------------------------------------------

QUESTION_INTENTS = {
    "market_price": [
        "price", "rate", "cost of raw material",
        "wholesale", "retail price", "supplier quote",
        "supplier quotation", "mandi", "buying price",
        "purchase price"
    ],

    "costing": [
        "production cost", "manufacturing cost",
        "cost per unit", "unit cost", "total cost",
        "cost breakdown", "expenses"
    ],

    "pricing_strategy": [
        "selling price", "how much should i charge",
        "price my product", "profit margin",
        "pricing strategy", "markup"
    ],

    "profitability": [
        "profit", "loss", "break even",
        "break-even", "margin", "revenue",
        "cash flow", "profitability"
    ],

    "market_research": [
        "demand", "competitor", "competition",
        "target customer", "market size",
        "customer research", "market research"
    ],

    "sourcing": [
        "source", "sourcing", "supplier",
        "raw material", "where can i buy",
        "procurement", "wholesaler"
    ],

    "business_planning": [
        "business plan", "start a business",
        "business idea", "startup", "start-up",
        "feasibility", "business model"
    ]
}


def detect_financial_calculator(text: str) -> dict:
    """Return a calculator route for explicit financial calculation intent."""
    lower = (text or "").lower()

    if any(term in lower for term in (
        "break-even", "break even", "breakeven", "recover fixed costs"
    )):
        return {"route": "money-breakeven", "name": "Break-even", "intent": "break_even"}
    if any(term in lower for term in (
        "cash flow", "cash position", "opening cash", "closing cash", "cash deficit"
    )):
        return {"route": "money-cash", "name": "Cash Flow", "intent": "cash_flow"}
    if any(term in lower for term in (
        "scenario", "conservative", "optimistic", "scenario comparison"
    )):
        return {"route": "money-scenarios", "name": "Scenario Comparison", "intent": "scenario"}
    if any(term in lower for term in (
        "customer acquisition cost", "contribution margin", "contribution per unit", "cac"
    )):
        return {"route": "money-numbers", "name": "Unit Economics", "intent": "unit_economics"}
    if any(term in lower for term in (
        "profit and loss", "p&l", "operating profit", "net profit", "calculate profit", "calculate loss"
    )):
        return {"route": "money-profit", "name": "Profit & Loss", "intent": "profit_loss"}
    if any(term in lower for term in (
        "selling price", "markup", "target margin", "price per unit"
    )):
        return {"route": "money-sellprice", "name": "Selling Price", "intent": "selling_price"}
    if any(term in lower for term in (
        "cost per unit", "unit costing", "product costing", "batch cost", "variable cost"
    )):
        return {"route": "money-price", "name": "Product Costing", "intent": "product_costing"}
    if any(term in lower for term in (
        "startup budget", "initial investment", "startup capital", "working capital", "set-up cost", "setup cost"
    )):
        return {"route": "money-startup", "name": "Startup Budget", "intent": "startup_budget"}

    return None


def detect_question_intents(text: str) -> list:
    text = (text or "").lower()

    detected = []

    for intent, keywords in QUESTION_INTENTS.items():
        if any(keyword in text for keyword in keywords):
            detected.append(intent)

    if any(term in text for term in (
        "budget", "₹", "rs", "inr", "startup cost", "low capital"
    )):
        detected.append("budgeted_startup")

    if any(term in text for term in (
        "do not own", "don't own", "no machine", "no equipment",
        "skills", "skill", "workspace", "from home", "home-based"
    )):
        detected.append("resource_constraints")

    detected = list(dict.fromkeys(detected))
    return detected or ["general_advice"]


# ---------------------------------------------------------
# RECORDED LOCAL PRICE SEARCH
# ---------------------------------------------------------

def search_recorded_local_prices(
    product_name: str,
    location: Optional[str] = None,
    limit: int = 20
) -> list:
    """
    Search founder-entered, supplier-quoted and published
    prices from local_prices.

    These records are not automatically treated as verified
    market prices. Their source_type is retained.
    """

    if not product_name or not product_name.strip():
        return []

    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row

    query = """
        SELECT *
        FROM local_prices
        WHERE LOWER(product_name) LIKE LOWER(?)
    """

    params = [f"%{product_name.strip()}%"]

    if location:
        query += """
            AND LOWER(location) LIKE LOWER(?)
        """
        params.append(f"%{location.strip()}%")

    query += """
        ORDER BY recorded_date DESC, id DESC
        LIMIT ?
    """

    params.append(limit)

    try:
        records = connection.execute(
            query, params
        ).fetchall()

        return [dict(record) for record in records]

    except sqlite3.Error:
        return []

    finally:
        connection.close()


# ---------------------------------------------------------
# DATA SOURCE ROUTING
# ---------------------------------------------------------

def get_relevant_data_sources(industry: str) -> list:
    """
    Identify which data sources are relevant to an industry.
    This does not claim that every source is already connected.
    """

    sources = {
        "agriculture": [
            "AGMARKNET agricultural wholesale records",
            "Founder-provided supplier quotations",
            "Published agricultural market information"
        ],

        "food_processing": [
            "AGMARKNET records for relevant agricultural inputs",
            "Founder-provided supplier quotations",
            "Packaging and processing cost records"
        ],

        "textile_and_tailoring": [
            "Founder-provided fabric and accessory quotations",
            "Recorded supplier prices",
            "Labour and operating cost inputs"
        ],

        "handicrafts": [
            "Founder-provided raw material quotations",
            "Recorded supplier prices",
            "Artisan labour and production costs"
        ],

        "retail_and_trading": [
            "Recorded purchase prices",
            "Founder-provided supplier quotations",
            "Inventory and operating cost inputs"
        ],

        "beauty_and_personal_care": [
            "Equipment and product supplier quotations",
            "Recorded purchase prices",
            "Rent and service operating costs"
        ],

        "services": [
            "Founder-provided operating expenses",
            "Equipment and software costs",
            "Labour and service delivery costs"
        ],

        "manufacturing": [
            "Raw material supplier quotations",
            "Machinery and equipment costs",
            "Labour, utilities and production costs"
        ],

        "technology": [
            "Software and infrastructure costs",
            "Equipment costs",
            "Labour and customer acquisition costs"
        ],

        "general": [
            "Founder-provided business information",
            "Recorded supplier quotations",
            "Relevant published information"
        ]
    }

    return sources.get(
        industry,
        sources["general"]
    )


# ---------------------------------------------------------
# UNIVERSAL BUSINESS COST CALCULATOR
# ---------------------------------------------------------

def calculate_unit_economics(
    material_cost: float,
    labour_cost: float = 0,
    packaging_cost: float = 0,
    transport_cost: float = 0,
    overhead_cost: float = 0,
    units_produced: int = 1,
    selling_price_per_unit: Optional[float] = None
) -> dict:
    """
    Calculate unit economics using founder-provided figures.

    All costs must refer to the same production batch.
    """

    costs = {
        "material_cost": material_cost,
        "labour_cost": labour_cost,
        "packaging_cost": packaging_cost,
        "transport_cost": transport_cost,
        "overhead_cost": overhead_cost
    }

    for name, value in costs.items():
        if value < 0:
            raise ValueError(
                f"{name} cannot be negative."
            )

    if units_produced <= 0:
        raise ValueError(
            "Units produced must be greater than zero."
        )

    total_cost = sum(costs.values())

    cost_per_unit = total_cost / units_produced

    result = {
        "currency": "INR",
        "units_produced": units_produced,
        "cost_breakdown": costs,
        "total_batch_cost": round(total_cost, 2),
        "cost_per_unit": round(cost_per_unit, 2),
        "calculation_status": "calculated_from_user_inputs"
    }

    if selling_price_per_unit is not None:

        if selling_price_per_unit < 0:
            raise ValueError(
                "Selling price cannot be negative."
            )

        contribution = (
            selling_price_per_unit - cost_per_unit
        )

        margin = (
            contribution / selling_price_per_unit * 100
            if selling_price_per_unit > 0 else None
        )

        result.update({
            "selling_price_per_unit": round(
                selling_price_per_unit, 2
            ),
            "profit_or_loss_per_unit": round(
                contribution, 2
            ),
            "gross_margin_percent": (
                round(margin, 2)
                if margin is not None else None
            )
        })

    return result


# ---------------------------------------------------------
# UNIVERSAL BUSINESS INTELLIGENCE CONTEXT
# ---------------------------------------------------------

def calculate_component_increase(original_cost: float, increase_percent: float) -> float:
    cost = float(original_cost)
    increase = float(increase_percent)
    if cost < 0 or increase < 0:
        raise ValueError("Cost and percentage increase cannot be negative.")
    return round(cost * (1 + increase / 100), 2)


def calculate_component_aware_financials(raw_material: float, packaging: float, labour: float,
                                        transport: float, selling_price: float,
                                        monthly_sales: float, fixed_expenses: float,
                                        raw_material_increase_percent: float = 0,
                                        customer_acquisition_cost: float = 0,
                                        units_per_customer: float = 1) -> dict:
    material = calculate_component_increase(raw_material, raw_material_increase_percent)
    packaging_cost = float(packaging)
    labour_cost = float(labour)
    transport_cost = float(transport)
    price = float(selling_price)
    sales = float(monthly_sales)
    fixed = float(fixed_expenses)
    cac = float(customer_acquisition_cost)
    units_per_buyer = float(units_per_customer)

    if min(packaging_cost, labour_cost, transport_cost, price, sales, fixed, cac) < 0:
        raise ValueError("Financial inputs cannot be negative.")
    if units_per_buyer <= 0:
        raise ValueError("Units purchased per customer must be greater than zero.")

    variable_cost = round(material + packaging_cost + labour_cost + transport_cost, 2)
    contribution_before_cac = round(price - variable_cost, 2)
    cac_per_unit = cac / units_per_buyer
    contribution_after_cac = round(contribution_before_cac - cac_per_unit, 2)

    if price <= 0:
        raise ValueError("Selling price must be greater than zero.")

    margin = round(contribution_before_cac / price * 100, 2)
    revenue = round(price * sales, 2)
    customers = sales / units_per_buyer
    monthly_cac = cac * customers
    monthly_contribution = round(contribution_before_cac * sales, 2)
    contribution_after_monthly_cac = round(monthly_contribution - monthly_cac, 2)
    operating_profit = round(contribution_after_monthly_cac - fixed, 2)

    fixed_break_even = math.ceil(fixed / contribution_before_cac) if contribution_before_cac > 0 else None
    cac_break_even = math.ceil(fixed / contribution_after_cac) if contribution_after_cac > 0 else None

    return {
        "raw_material_cost": material,
        "tailor_labour_cost_per_order": round(labour_cost, 2),
        "transport_cost_per_order": round(transport_cost, 2),
        "units": round(sales, 2),
        "variable_cost": variable_cost,
        "total_variable_cost": round(variable_cost * sales, 2),
        "tailor_payments_total": round(labour_cost * sales, 2),
        "transport_total": round(transport_cost * sales, 2),
        "selling_price": round(price, 2),
        "contribution_before_cac": contribution_before_cac,
        "contribution_after_cac": contribution_after_cac,
        "customer_acquisition_cost_per_customer": round(cac, 2),
        "units_purchased_per_customer": round(units_per_buyer, 2),
        "customer_acquisition_cost_per_unit": round(cac_per_unit, 2),
        "contribution_margin_percent": margin,
        "revenue": revenue,
        "monthly_contribution": monthly_contribution,
        "monthly_contribution_after_cac": contribution_after_monthly_cac,
        "estimated_customers_per_month": round(customers, 2),
        "monthly_customer_acquisition_cost": round(monthly_cac, 2),
        "operating_profit": operating_profit,
        "break_even_units_excluding_cac": fixed_break_even,
        "break_even_units_including_cac": cac_break_even
    }


def calculate_startup_budget(values: dict) -> dict:
    keys = ["equipment", "tools", "raw_materials", "packaging", "registration", "rent_deposit", "marketing", "transport", "technology", "other"]

    def amount(value, label):
        try:
            number = float(value or 0)
        except (TypeError, ValueError) as error:
            raise ValueError(f"{label} must be a number.") from error
        if not math.isfinite(number) or number < 0:
            raise ValueError(f"{label} must be a finite non-negative amount.")
        return number

    numeric = {key: amount(values.get(key), key.replace("_", " ")) for key in keys}
    available = amount(values.get("available_budget"), "Available budget")
    working_capital = amount(values.get("working_capital"), "Working capital")
    one_time = sum(numeric.values())
    total = round(one_time + working_capital, 2)
    return {
        "available_budget": available,
        "one_time_costs": round(one_time, 2),
        "working_capital": round(working_capital, 2),
        "initial_investment": round(one_time, 2),
        "total_projected": total,
        "remaining_budget": round(available - total, 2),
        "utilisation_percent": round(total / available * 100, 2) if available else None,
        "over_budget": available > 0 and total > available
    }


def calculate_selling_price(cost_per_unit: float, method: str, markup_percent: float = 0, target_margin_percent: float = 0) -> dict:
    cost = float(cost_per_unit)
    if cost <= 0:
        raise ValueError("Cost per unit must be greater than zero.")

    if method == "markup":
        markup = float(markup_percent)
        if markup < 0:
            raise ValueError("Markup cannot be negative.")
        price = cost * (1 + markup / 100)
        markup_applied = markup
    elif method == "margin":
        margin = float(target_margin_percent)
        if margin < 0 or margin >= 100:
            raise ValueError("Target margin must be at least 0 and below 100.")
        price = cost / (1 - margin / 100)
        markup_applied = ((price - cost) / cost * 100)
    else:
        raise ValueError("Pricing method must be markup or margin.")

    profit = price - cost
    actual_margin = profit / price * 100
    return {
        "cost_per_unit": round(cost, 2),
        "selling_price": round(price, 2),
        "profit_per_unit": round(profit, 2),
        "markup_percent": round(markup_applied, 2),
        "gross_margin_percent": round(actual_margin, 2)
    }


def calculate_profit_loss(units_sold: float, selling_price: float, cost_per_unit: float, operating_expenses: dict) -> dict:
    units = float(units_sold)
    price = float(selling_price)
    unit_cost = float(cost_per_unit)
    if units < 0:
        raise ValueError("Units sold cannot be negative.")
    if price < 0 or unit_cost < 0:
        raise ValueError("Prices and costs cannot be negative.")
    if not isinstance(operating_expenses, dict):
        raise ValueError("Operating expenses must be an object.")

    revenue = units * price
    variable_cost = units * unit_cost
    gross_profit = revenue - variable_cost
    expenses = []
    for value in operating_expenses.values():
        try:
            expense = float(value or 0)
        except (TypeError, ValueError) as error:
            raise ValueError("Operating expenses must be numeric.") from error
        if not math.isfinite(expense) or expense < 0:
            raise ValueError("Operating expenses must be finite and non-negative.")
        expenses.append(expense)
    expense_total = sum(expenses)
    operating_profit = gross_profit - expense_total
    return {
        "revenue": round(revenue, 2),
        "variable_costs": round(variable_cost, 2),
        "gross_profit": round(gross_profit, 2),
        "operating_expenses": round(expense_total, 2),
        "total_costs": round(variable_cost + expense_total, 2),
        "operating_profit": round(operating_profit, 2),
        "profit_margin_percent": round(operating_profit / revenue * 100, 2) if revenue else None,
        "loss": operating_profit < 0
    }


def calculate_break_even(fixed_costs: float, selling_price: float, variable_cost: float) -> dict:
    fixed = float(fixed_costs)
    price = float(selling_price)
    variable = float(variable_cost)
    if fixed < 0 or variable < 0:
        raise ValueError("Costs cannot be negative.")
    if price <= 0:
        raise ValueError("Selling price must be greater than zero.")

    contribution = price - variable
    if contribution <= 0:
        raise ValueError("Contribution per unit must be greater than zero.")

    import math
    units = math.ceil(fixed / contribution)
    return {
        "fixed_costs": round(fixed, 2),
        "selling_price": round(price, 2),
        "variable_cost": round(variable, 2),
        "contribution_per_unit": round(contribution, 2),
        "contribution_margin_percent": round(contribution / price * 100, 2),
        "break_even_units": units,
        "break_even_revenue": round(units * price, 2)
    }


def calculate_cash_flow(opening_cash: float, inflows: dict, outflows: dict) -> dict:
    def amount(value, label):
        try:
            number = float(value or 0)
        except (TypeError, ValueError) as error:
            raise ValueError(f"{label} must be numeric.") from error
        if not math.isfinite(number) or number < 0:
            raise ValueError(f"{label} must be finite and non-negative.")
        return number

    if not isinstance(inflows, dict) or not isinstance(outflows, dict):
        raise ValueError("Cash inflows and outflows must be objects.")
    opening = amount(opening_cash, "Opening cash")
    inflow_total = sum(amount(value, "Cash inflow") for value in inflows.values())
    outflow_total = sum(amount(value, "Cash outflow") for value in outflows.values())
    net = inflow_total - outflow_total
    closing = opening + net
    return {
        "opening_cash": round(opening, 2),
        "total_inflows": round(inflow_total, 2),
        "total_outflows": round(outflow_total, 2),
        "net_cash_flow": round(net, 2),
        "closing_cash": round(closing, 2),
        "deficit": closing < 0
    }


def build_business_intelligence_context(
    founder_message: str,
    business_description: Optional[str] = None,
    location: Optional[str] = None,
    product_name: Optional[str] = None
) -> dict:
    """
    Build structured context for the AI advisor.

    Industry classification, intent detection and data-source
    routing are independent of any one business category.
    """

    combined_text = " ".join([
        founder_message or "",
        business_description or ""
    ])

    industry = detect_business_industry(combined_text)

    intents = detect_question_intents(founder_message)
    financial_calculator = detect_financial_calculator(founder_message)

    sources = get_relevant_data_sources(
        industry["industry"]
    )

    local_price_records = []

    if product_name and "market_price" in intents:
        local_price_records = search_recorded_local_prices(
            product_name=product_name,
            location=location
        )

    return {
        "industry": industry,
        "question_intents": intents,
        "financial_calculator_route": financial_calculator,
        "relevant_data_sources": sources,
        "recorded_local_price_records": local_price_records,
        "data_policy": {
            "never_invent_prices": True,
            "distinguish_historical_from_live": True,
            "distinguish_supplier_quotes_from_published_data": True,
            "label_estimates": True,
            "state_missing_information": True
        }
    }
