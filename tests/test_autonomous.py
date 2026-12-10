import unittest
from decimal import Decimal

from src.autonomous import (
    PortfolioSkuInput,
    VolatilityProfile,
    optimize_production_portfolio,
    run_monte_carlo_par,
)


class TestAutonomousEngine(unittest.TestCase):
    def test_monte_carlo_green_zone(self) -> None:
        res = run_monte_carlo_par(
            sku="SKU-SAFE",
            base_price=Decimal("50000"),
            base_variable_cost=Decimal("20000"),
            fixed_cost_allocation=Decimal("1000000"),
            expected_units=200,
            profile=VolatilityProfile(iterations=2000, seed=42),
        )
        self.assertIn("GREEN", res.autonomous_zone)
        self.assertLessEqual(res.loss_probability_pct, Decimal("5.00"))
        self.assertGreater(res.var_95_profit, Decimal("0.00"))

    def test_monte_carlo_red_zone(self) -> None:
        res = run_monte_carlo_par(
            sku="SKU-LOSS",
            base_price=Decimal("18000"),
            base_variable_cost=Decimal("15000"),
            fixed_cost_allocation=Decimal("4500000"),
            expected_units=500,
            profile=VolatilityProfile(iterations=2000, seed=42),
        )
        self.assertIn("RED", res.autonomous_zone)
        self.assertGreater(res.loss_probability_pct, Decimal("20.00"))
        self.assertGreater(res.suggested_min_price, Decimal("18000"))

    def test_portfolio_optimizer_blocks_red_sku(self) -> None:
        items = [
            PortfolioSkuInput(
                sku="SKU-RED",
                name="Produk Bocor",
                selling_price=Decimal("18000"),
                unit_variable_cost=Decimal("15000"),
                fixed_cost=Decimal("4500000"),
                max_demand_units=500,
                autonomous_zone="RED [APPROVAL_GATE]",
            ),
            PortfolioSkuInput(
                sku="SKU-GREEN",
                name="Produk Sehat",
                selling_price=Decimal("32000"),
                unit_variable_cost=Decimal("14000"),
                fixed_cost=Decimal("3000000"),
                max_demand_units=350,
                autonomous_zone="GREEN [AUTO_EXECUTE]",
            ),
        ]

        opt = optimize_production_portfolio(items, working_capital_budget=Decimal("5000000"))
        alloc_by_sku = {a.sku: a for a in opt.allocations}

        self.assertEqual(alloc_by_sku["SKU-RED"].allocated_units, 0)
        self.assertEqual(alloc_by_sku["SKU-RED"].working_capital_used, Decimal("0.00"))
        self.assertEqual(alloc_by_sku["SKU-GREEN"].allocated_units, 350)
        self.assertEqual(opt.budget_used, Decimal("4900000.00"))
        self.assertEqual(opt.budget_remaining, Decimal("100000.00"))


if __name__ == "__main__":
    unittest.main()
