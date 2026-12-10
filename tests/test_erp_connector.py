import sqlite3
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from src.db import get_connection, init_db
from src.erp_connector import sync_costs_from_procure_match


class TestErpConnector(unittest.TestCase):
    def test_sync_from_approved_audit_result(self) -> None:
        base_dir = Path(__file__).resolve().parent.parent
        schema_path = base_dir / "db" / "schema.sql"

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            mp_db = tmp_path / "mp.db"
            pm_db = tmp_path / "pm.db"

            # Setup mock procure-match DB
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
                    status TEXT, override_status TEXT, evaluated_at TEXT
                );
                INSERT INTO audit_results VALUES
                    (1, 'INV-OK', 'PO-1', 12500.0, 1.0, 'APPROVED', NULL, '2026-12-10T10:00:00'),
                    (2, 'INV-HOLD', 'PO-2', 99000.0, 1.0, 'HOLD_PRICE_VARIANCE', NULL, '2026-12-10T11:00:00');
                """
            )
            pm_conn.commit()
            pm_conn.close()

            # Setup margin-pulse DB
            mp_conn = get_connection(mp_db)
            init_db(mp_conn, schema_path)
            mp_conn.execute(
                "INSERT INTO products VALUES ('SKU-T1', 'Test SKU', 30000, 1000000, 100, '');"
            )
            mp_conn.execute(
                "INSERT INTO cost_components (sku_code, component_name, cost_type, unit_cost_idr, source_module, source_id) "
                "VALUES ('SKU-T1', 'Raw Material', 'material', 8000, 'procure-match', 'INV-OK');"
            )
            mp_conn.execute(
                "INSERT INTO cost_components (sku_code, component_name, cost_type, unit_cost_idr, source_module, source_id) "
                "VALUES ('SKU-T1', 'Blocked Material', 'material', 5000, 'procure-match', 'INV-HOLD');"
            )
            mp_conn.commit()

            changes = sync_costs_from_procure_match(mp_conn, pm_db)
            self.assertEqual(len(changes), 1)
            self.assertEqual(changes[0].new_cost_idr, Decimal("12500.00"))
            self.assertEqual(changes[0].delta_pct, Decimal("56.25"))
            mp_conn.close()


if __name__ == "__main__":
    unittest.main()
