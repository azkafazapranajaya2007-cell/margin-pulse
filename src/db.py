import csv
from decimal import Decimal
from pathlib import Path
import sqlite3
from typing import Iterable

from src.engine import ProductInput, ScenarioInput, SimulationOutput


def get_connection(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(conn: sqlite3.Connection, schema_path: Path) -> None:
    conn.executescript(schema_path.read_text(encoding="utf-8"))
    conn.commit()


def load_samples_from_csv(conn: sqlite3.Connection, samples_dir: Path) -> None:
    with (samples_dir / "products.csv").open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            conn.execute(
                """
                INSERT OR REPLACE INTO products
                (sku_code, name, selling_price_idr, fixed_cost_monthly_idr, planned_units_monthly, source_ref)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    row["sku_code"].strip(),
                    row["name"].strip(),
                    int(row["selling_price_idr"]),
                    int(row["fixed_cost_monthly_idr"]),
                    int(row["planned_units_monthly"]),
                    row.get("source_ref", "").strip(),
                ),
            )

    conn.execute("DELETE FROM cost_components;")
    with (samples_dir / "cost_components.csv").open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            conn.execute(
                """
                INSERT INTO cost_components
                (sku_code, component_name, cost_type, unit_cost_idr, source_module, source_id)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    row["sku_code"].strip(),
                    row["component_name"].strip(),
                    row["cost_type"].strip(),
                    int(row["unit_cost_idr"]),
                    row.get("source_module", "").strip(),
                    row.get("source_id", "").strip(),
                ),
            )

    with (samples_dir / "scenarios.csv").open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            conn.execute(
                """
                INSERT OR REPLACE INTO scenarios
                (sku_code, scenario_name, price_delta_pct, variable_cost_delta_pct, fixed_cost_delta_pct, volume_delta_pct)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    row["sku_code"].strip(),
                    row["scenario_name"].strip(),
                    float(row["price_delta_pct"]),
                    float(row["variable_cost_delta_pct"]),
                    float(row["fixed_cost_delta_pct"]),
                    float(row["volume_delta_pct"]),
                ),
            )
    conn.commit()


def fetch_products_and_costs(conn: sqlite3.Connection) -> list[tuple[ProductInput, list[Decimal]]]:
    products = conn.execute("SELECT * FROM products ORDER BY sku_code;").fetchall()
    output: list[tuple[ProductInput, list[Decimal]]] = []
    for p in products:
        costs = conn.execute(
            "SELECT unit_cost_idr FROM cost_components WHERE sku_code = ? ORDER BY id;",
            (p["sku_code"],),
        ).fetchall()
        product_obj = ProductInput(
            sku_code=p["sku_code"],
            name=p["name"],
            selling_price_idr=Decimal(str(p["selling_price_idr"])),
            fixed_cost_monthly_idr=Decimal(str(p["fixed_cost_monthly_idr"])),
            planned_units_monthly=Decimal(str(p["planned_units_monthly"])),
            source_ref=p["source_ref"] or "",
        )
        cost_list = [Decimal(str(c["unit_cost_idr"])) for c in costs]
        output.append((product_obj, cost_list))
    return output


def fetch_scenarios_for_sku(conn: sqlite3.Connection, sku_code: str) -> list[ScenarioInput]:
    rows = conn.execute(
        "SELECT * FROM scenarios WHERE sku_code = ? ORDER BY id;",
        (sku_code,),
    ).fetchall()
    return [
        ScenarioInput(
            sku_code=r["sku_code"],
            scenario_name=r["scenario_name"],
            price_delta_pct=Decimal(str(r["price_delta_pct"])),
            variable_cost_delta_pct=Decimal(str(r["variable_cost_delta_pct"])),
            fixed_cost_delta_pct=Decimal(str(r["fixed_cost_delta_pct"])),
            volume_delta_pct=Decimal(str(r["volume_delta_pct"])),
        )
        for r in rows
    ]


def save_simulation_results(conn: sqlite3.Connection, results: Iterable[SimulationOutput]) -> None:
    conn.execute("DELETE FROM simulation_results;")
    for r in results:
        conn.execute(
            """
            INSERT INTO simulation_results
            (sku_code, scenario_name, effective_price_idr, unit_variable_cost_idr,
             contribution_margin_idr, contribution_margin_pct, gross_profit_monthly_idr,
             net_operating_profit_idr, break_even_units)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                r.sku_code,
                r.scenario_name,
                float(r.effective_price_idr),
                float(r.unit_variable_cost_idr),
                float(r.contribution_margin_idr),
                float(r.contribution_margin_pct),
                float(r.gross_profit_monthly_idr),
                float(r.net_operating_profit_idr),
                r.break_even_units,
            ),
        )
    conn.commit()
