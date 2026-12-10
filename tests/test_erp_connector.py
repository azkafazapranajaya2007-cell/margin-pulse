import json
import sqlite3
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from src.autonomous import (
    MonteCarloResult,
    PortfolioAllocationItem,
    PortfolioOptimizationResult,
    enforce_self_healing_guardrails,
)
from src.db import get_connection, init_db
from src.erp_connector import (
    calibrate_cost_volatility,
    fetch_available_working_capital,
    push_portfolio_to_finflow,
    sync_costs_from_procure_match,
)


class TestErpConnectorAndSelfHealing(unittest.TestCase):
    def test_sync_and_volatility_calibration(self) -> None:
        base_dir = Path(__file__).resolve().parent.parent
        schema_path = base_dir / "db" / "schema.sql"

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            mp_db = tmp_path / "mp.db"
            pm_db = tmp_path / "pm.db"

            pm_conn = sqlite3.connect(str(pm_db))
            pm_conn.executescript(
                """
                CREATE TABLE purchase_orders (
                    po_number TEXT PRIMARY KEY, item_code TEXT, unit_price REAL,
                    fx_rate_to_base REAL DEFAULT 1.0, created_at TEXT
                );
                CREATE TABLE po_line_items (
                    id INTEGER PRIMARY KEY, po_number TEXT, item_code TEXT, unit_price REAL
                );
                CREATE TABLE audit_results (
                    id INTEGER PRIMARY KEY, invoice_number TEXT, po_number TEXT,
                    billed_unit_price REAL, fx_rate_to_base REAL DEFAULT 1.0,
                    price_variance_pct REAL DEFAULT 0.0,
                    status TEXT, override_status TEXT, evaluated_at TEXT
                );
                INSERT INTO audit_results VALUES
                    (1, 'INV-OK', 'PO-1', 12500.0, 1.0, 4.0, 'APPROVED', NULL, '2026-12-10T10:00:00'),
                    (2, 'INV-HOLD', 'PO-2', 99000.0, 1.0, 12.0, 'HOLD_PRICE_VARIANCE', NULL, '2026-12-10T11:00:00');
                """
            )
            pm_conn.commit()
            pm_conn.close()

            cal_vol, count = calibrate_cost_volatility(pm_db)
            self.assertEqual(count, 2)
            self.assertGreaterEqual(cal_vol, 0.03)

            mp_conn = get_connection(mp_db)
            init_db(mp_conn, schema_path)
            mp_conn.execute(
                "INSERT INTO products VALUES ('SKU-T1', 'Test SKU', 30000, 1000000, 100, '');"
            )
            mp_conn.execute(
                "INSERT INTO cost_components (sku_code, component_name, cost_type, unit_cost_idr, source_module, source_id) "
                "VALUES ('SKU-T1', 'Raw Material', 'material', 8000, 'procure-match', 'INV-OK');"
            )
            mp_conn.commit()

            changes = sync_costs_from_procure_match(mp_conn, pm_db)
            self.assertEqual(len(changes), 1)
            self.assertEqual(changes[0].new_cost_idr, Decimal("12500.00"))
            mp_conn.close()

    def test_bidirectional_liquidity_and_idempotent_posting(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            finflow_db = Path(tmp) / "finflow_db.json"
            finflow_db.write_text(
                json.dumps(
                    {
                        "allocation_rules": {"needs": 50.0, "savings": 30.0, "growth": 20.0},
                        "transactions": [
                            {"id": "TX-001", "tx_type": "INCOME", "bucket": "growth", "amount": 2000000.0},
                            {"id": "TX-002", "tx_type": "EXPENSE", "bucket": "needs", "amount": 1000000.0},
                        ],
                    }
                ),
                encoding="utf-8",
            )

            snap = fetch_available_working_capital(finflow_db)
            self.assertEqual(snap.net_cashflow, Decimal("1000000.00"))
            self.assertEqual(snap.authorized_working_capital, Decimal("900000.00"))

            opt = PortfolioOptimizationResult(
                budget_limit=snap.authorized_working_capital,
                budget_used=Decimal("900000.00"),
                budget_remaining=Decimal("0.00"),
                total_net_profit=Decimal("500000.00"),
                allocations=[
                    PortfolioAllocationItem(
                        sku="SKU-002",
                        name="EcoBit Flour",
                        allocated_units=60,
                        max_demand_units=350,
                        working_capital_used=Decimal("900000.00"),
                        expected_net_profit=Decimal("500000.00"),
                        decision_note="OPTIMAL PARSIAL",
                    )
                ],
            )

            first = push_portfolio_to_finflow(opt, finflow_db, period_tag="2026-12")
            self.assertTrue(all(r.status == "CREATED" for r in first))
            second = push_portfolio_to_finflow(opt, finflow_db, period_tag="2026-12")
            self.assertTrue(all(r.status == "SKIPPED_IDEMPOTENT" for r in second))

    def test_self_healing_yellow_auto_reprice_and_red_queue(self) -> None:
        base_dir = Path(__file__).resolve().parent.parent
        schema_path = base_dir / "db" / "schema.sql"

        with tempfile.TemporaryDirectory() as tmp:
            mp_conn = get_connection(Path(tmp) / "mp.db")
            init_db(mp_conn, schema_path)
            mp_conn.execute("INSERT INTO products VALUES ('SKU-Y', 'Yellow SKU', 20000, 500000, 100, '');")
            mp_conn.execute("INSERT INTO products VALUES ('SKU-R', 'Red SKU', 18000, 4500000, 500, '');")
            mp_conn.commit()

            decisions = enforce_self_healing_guardrails(
                mp_conn,
                [
                    MonteCarloResult(
                        sku="SKU-Y",
                        mean_profit=Decimal("100000"),
                        median_profit=Decimal("95000"),
                        var_95_profit=Decimal("-50000"),
                        loss_probability_pct=Decimal("14.00"),
                        suggested_min_price=Decimal("23000.00"),
                        autonomous_zone="YELLOW [AUTO_GUARDRAIL]",
                        recommended_action="Guardrail",
                    ),
                    MonteCarloResult(
                        sku="SKU-R",
                        mean_profit=Decimal("-750000"),
                        median_profit=Decimal("-770000"),
                        var_95_profit=Decimal("-1800000"),
                        loss_probability_pct=Decimal("85.00"),
                        suggested_min_price=Decimal("23500.00"),
                        autonomous_zone="RED [APPROVAL_GATE]",
                        recommended_action="Approval",
                    ),
                ],
            )

            self.assertEqual(decisions[0].execution_status, "AUTO_EXECUTED")
            # 20,000 + 8% guardrail cap = 21,600
            self.assertEqual(decisions[0].applied_price_idr, 21600)
            self.assertEqual(decisions[1].execution_status, "PENDING_APPROVAL")
            self.assertEqual(decisions[1].applied_price_idr, 18000)
            mp_conn.close()


if __name__ == "__main__":
    unittest.main()
