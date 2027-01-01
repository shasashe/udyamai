import math
import unittest

from backend.services.business_intelligence import (
    calculate_unit_economics,
    calculate_selling_price,
    calculate_break_even,
    calculate_profit_loss,
    calculate_cash_flow,
    calculate_startup_budget,
    calculate_component_aware_financials,
    detect_financial_calculator,
)


class FinancialCalculationTests(unittest.TestCase):
    def test_unit_costing(self):
        result = calculate_unit_economics(
            material_cost=5000,
            labour_cost=2000,
            packaging_cost=500,
            transport_cost=500,
            overhead_cost=1000,
            units_produced=100,
        )
        self.assertEqual(result["total_batch_cost"], 9000)
        self.assertEqual(result["cost_per_unit"], 90)

    def test_startup_budget_includes_marketing_and_transport_once(self):
        result = calculate_startup_budget({
            "available_budget": 75000,
            "equipment": 15000,
            "tools": 8000,
            "raw_materials": 12000,
            "packaging": 5000,
            "registration": 3000,
            "rent_deposit": 10000,
            "marketing": 7000,
            "transport": 2000,
            "technology": 8000,
            "other": 5000,
            "working_capital": 10000,
        })
        self.assertEqual(result["one_time_costs"], 75000)
        self.assertEqual(result["initial_investment"], 75000)
        self.assertEqual(result["total_projected"], 85000)
        self.assertEqual(result["remaining_budget"], -10000)

    def test_negative_startup_profit_loss_and_cash_inputs_are_rejected(self):
        with self.assertRaises(ValueError):
            calculate_startup_budget({"equipment": -1})

        with self.assertRaises(ValueError):
            calculate_profit_loss(
                units_sold=1,
                selling_price=10,
                cost_per_unit=5,
                operating_expenses={"rent": -1},
            )

        with self.assertRaises(ValueError):
            calculate_cash_flow(
                opening_cash=0,
                inflows={"sales": -1},
                outflows={},
            )

    def test_target_margin_selling_price(self):
        result = calculate_selling_price(90, "margin", target_margin_percent=25)
        self.assertEqual(result["selling_price"], 120)
        self.assertEqual(result["profit_per_unit"], 30)
        self.assertEqual(result["gross_margin_percent"], 25)

    def test_markup_selling_price(self):
        result = calculate_selling_price(90, "markup", markup_percent=33.333333)
        self.assertEqual(result["selling_price"], 120)

    def test_break_even(self):
        result = calculate_break_even(3600, 300, 200)
        self.assertEqual(result["contribution_per_unit"], 100)
        self.assertEqual(result["break_even_units"], 36)
        self.assertEqual(result["break_even_revenue"], 10800)

    def test_tailoring_break_even_uses_contribution_and_rounds_up_orders(self):
        result = calculate_break_even(500, 1200, 850)
        self.assertEqual(result["contribution_per_unit"], 350)
        self.assertEqual(result["break_even_units"], 2)
        self.assertEqual(result["break_even_revenue"], 2400)

        updated = calculate_break_even(500, 1300, 950)
        self.assertEqual(updated["contribution_per_unit"], 350)
        self.assertEqual(updated["break_even_units"], 2)
        self.assertEqual(updated["break_even_revenue"], 2600)

    def test_profit_loss(self):
        result = calculate_profit_loss(
            units_sold=100,
            selling_price=120,
            cost_per_unit=90,
            operating_expenses={"fixed": 1000},
        )
        self.assertEqual(result["revenue"], 12000)
        self.assertEqual(result["variable_costs"], 9000)
        self.assertEqual(result["total_costs"], 10000)
        self.assertEqual(result["gross_profit"], 3000)
        self.assertEqual(result["operating_profit"], 2000)

    def test_cash_flow(self):
        result = calculate_cash_flow(
            opening_cash=5000,
            inflows={"sales": 8000},
            outflows={"expenses": 6000},
        )
        self.assertEqual(result["net_cash_flow"], 2000)
        self.assertEqual(result["closing_cash"], 7000)

    def test_zero_quantity(self):
        with self.assertRaises(ValueError):
            calculate_unit_economics(5000, 2000, 500, 500, 1000, 0)

    def test_negative_inputs(self):
        with self.assertRaises(ValueError):
            calculate_unit_economics(-1, 0, 0, 0, 0, 10)

        with self.assertRaises(ValueError):
            calculate_break_even(-100, 300, 200)

    def test_invalid_margin(self):
        with self.assertRaises(ValueError):
            calculate_selling_price(90, "margin", target_margin_percent=100)

    def test_selling_below_variable_cost(self):
        with self.assertRaises(ValueError):
            calculate_break_even(3600, 100, 200)

    def test_zero_contribution(self):
        with self.assertRaises(ValueError):
            calculate_break_even(3600, 200, 200)

    def test_basic_component_arithmetic(self):
        result = calculate_component_aware_financials(
            raw_material=60, packaging=10, labour=15, transport=5,
            selling_price=150, monthly_sales=100, fixed_expenses=1500,
        )
        self.assertEqual(result["variable_cost"], 90)
        self.assertEqual(result["contribution_before_cac"], 60)
        self.assertEqual(result["contribution_margin_percent"], 40)
        self.assertEqual(result["revenue"], 15000)
        self.assertEqual(result["operating_profit"], 4500)
        self.assertEqual(result["break_even_units_excluding_cac"], 25)

    def test_raw_material_increase_only(self):
        result = calculate_component_aware_financials(
            raw_material=60, packaging=10, labour=15, transport=5,
            selling_price=150, monthly_sales=100, fixed_expenses=1500,
            raw_material_increase_percent=20,
        )
        self.assertEqual(result["raw_material_cost"], 72)
        self.assertEqual(result["variable_cost"], 102)
        self.assertEqual(result["contribution_before_cac"], 48)
        self.assertEqual(result["contribution_margin_percent"], 32)
        self.assertEqual(result["operating_profit"], 3300)
        self.assertEqual(result["break_even_units_excluding_cac"], 32)

    def test_customer_acquisition_cost(self):
        result = calculate_component_aware_financials(
            raw_material=200, packaging=0, labour=0, transport=0,
            selling_price=300, monthly_sales=100, fixed_expenses=3600,
            customer_acquisition_cost=10,
        )
        self.assertEqual(result["contribution_before_cac"], 100)
        self.assertEqual(result["contribution_after_cac"], 90)
        self.assertEqual(result["break_even_units_excluding_cac"], 36)
        self.assertEqual(result["break_even_units_including_cac"], 40)
        self.assertEqual(result["monthly_contribution_after_cac"], 9000)
        self.assertEqual(result["operating_profit"], 5400)

    def test_customer_acquisition_cost_with_multiple_units_per_customer(self):
        result = calculate_component_aware_financials(
            raw_material=200, packaging=0, labour=0, transport=0,
            selling_price=300, monthly_sales=100, fixed_expenses=3600,
            customer_acquisition_cost=10, units_per_customer=2,
        )
        self.assertEqual(result["contribution_after_cac"], 95)
        self.assertEqual(result["customer_acquisition_cost_per_unit"], 5)
        self.assertEqual(result["monthly_customer_acquisition_cost"], 500)
        self.assertEqual(result["break_even_units_including_cac"], 38)
        self.assertEqual(result["operating_profit"], 5900)

    def test_financial_calculator_routing(self):
        routes = {
            "Calculate my break-even": "money-breakeven",
            "Calculate cost per unit": "money-price",
            "How should I calculate the selling price": "money-sellprice",
            "Show my monthly cash flow": "money-cash",
        }
        for text, route in routes.items():
            detected = detect_financial_calculator(text)
            self.assertIsNotNone(detected)
            self.assertEqual(detected["route"], route)


if __name__ == "__main__":
    unittest.main()
