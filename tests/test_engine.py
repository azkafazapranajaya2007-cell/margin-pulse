from decimal import Decimal
import unittest

from src.engine import (
    ProductInput,
    ScenarioInput,
    calculate_unit_economics,
    generate_sensitivity_matrix,
    solve_target_economics,
)


class TestMarginPulseEngine(unittest.TestCase):
    def setUp(self) -> None:
        self.sample_product = ProductInput(
            sku_code="SKU-001",
            name="EcoBit Flour 1kg",
            selling_price_idr=Decimal("25000"),
            fixed_cost_monthly_idr=Decimal("3000000"),
            planned_units_monthly=Decimal("500"),
        )
        self.sample_costs = [Decimal("8000"), Decimal("2000")]  # Total VC = 10,000

    def test_baseline_unit_economics(self) -> None:
        scen = ScenarioInput(sku_code="SKU-001", scenario_name="Baseline")
        out = calculate_unit_economics(self.sample_product, self.sample_costs, scen)

        self.assertEqual(out.effective_price_idr, Decimal("25000.00"))
        self.assertEqual(out.unit_variable_cost_idr, Decimal("10000.00"))
        self.assertEqual(out.contribution_margin_idr, Decimal("15000.00"))
        self.assertEqual(out.contribution_margin_pct, Decimal("60.00"))
        self.assertEqual(out.gross_profit_monthly_idr, Decimal("7500000.00"))
        self.assertEqual(out.net_operating_profit_idr, Decimal("4500000.00"))
        self.assertEqual(out.break_even_units, 200)

    def test_negative_contribution_margin_returns_none_bep(self) -> None:
        scen = ScenarioInput(
            sku_code="SKU-001",
            scenario_name="PriceCrash",
            price_delta_pct=Decimal("-70"),  # Harga jadi 7,500 < VC 10,000
        )
        out = calculate_unit_economics(self.sample_product, self.sample_costs, scen)

        self.assertEqual(out.contribution_margin_idr, Decimal("-2500.00"))
        self.assertIsNone(out.break_even_units)

    def test_target_economics_solver(self) -> None:
        target = solve_target_economics(
            self.sample_product,
            self.sample_costs,
            target_profit_idr=Decimal("6000000"),
        )
        # (FC 3,000,000 + Target 6,000,000) / CM 15,000 = 600 unit
        self.assertEqual(target.break_even_units, 200)
        self.assertEqual(target.required_units_for_target, 600)
        # Floor BEP = 10,000 + (3,000,000 / 500) = 16,000
        self.assertEqual(target.break_even_price_floor_idr, Decimal("16000.00"))
        # Floor Target = 10,000 + (9,000,000 / 500) = 28,000
        self.assertEqual(target.target_price_floor_idr, Decimal("28000.00"))
        # MoS = (500 - 200) / 500 * 100 = 60.00%
        self.assertEqual(target.margin_of_safety_pct, Decimal("60.00"))

    def test_sensitivity_matrix_dimensions_and_center(self) -> None:
        p_steps, v_steps, matrix = generate_sensitivity_matrix(
            self.sample_product,
            self.sample_costs,
            price_deltas=(-10, 0, 10),
            vc_deltas=(-5, 0, 5),
        )
        self.assertEqual(len(p_steps), 3)
        self.assertEqual(len(v_steps), 3)
        self.assertEqual(len(matrix), 3)
        self.assertEqual(len(matrix[0]), 3)
        # Titik tengah (0% harga, 0% VC) harus sama dengan baseline laba 4,500,000
        self.assertEqual(matrix[1][1].net_operating_profit_idr, Decimal("4500000.00"))


if __name__ == "__main__":
    unittest.main()
