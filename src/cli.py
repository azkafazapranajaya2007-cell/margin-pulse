import argparse
import csv
from decimal import Decimal
from pathlib import Path

from src.db import (
    fetch_products_and_costs,
    fetch_scenarios_for_sku,
    get_connection,
    init_db,
    load_samples_from_csv,
    save_simulation_results,
)
from src.engine import (
    SimulationOutput,
    calculate_unit_economics,
    generate_sensitivity_matrix,
    solve_target_economics,
)


def _bootstrap_db(base_dir: Path):
    db_path = base_dir / "data" / "margin_pulse.db"
    schema_path = base_dir / "db" / "schema.sql"
    samples_dir = base_dir / "data" / "samples"
    conn = get_connection(db_path)
    init_db(conn, schema_path)
    load_samples_from_csv(conn, samples_dir)
    return conn


def run_simulation(base_dir: Path, export_csv: bool = False) -> list[SimulationOutput]:
    conn = _bootstrap_db(base_dir)
    try:
        all_results: list[SimulationOutput] = []
        for product, costs in fetch_products_and_costs(conn):
            for scenario in fetch_scenarios_for_sku(conn, product.sku_code):
                all_results.append(calculate_unit_economics(product, costs, scenario))

        save_simulation_results(conn, all_results)

        if export_csv:
            export_path = base_dir / "data" / "exports" / "simulation_results.csv"
            export_path.parent.mkdir(parents=True, exist_ok=True)
            with export_path.open("w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow([
                    "sku_code",
                    "scenario_name",
                    "effective_price_idr",
                    "unit_variable_cost_idr",
                    "contribution_margin_idr",
                    "contribution_margin_pct",
                    "gross_profit_monthly_idr",
                    "net_operating_profit_idr",
                    "break_even_units",
                ])
                for r in all_results:
                    writer.writerow([
                        r.sku_code,
                        r.scenario_name,
                        r.effective_price_idr,
                        r.unit_variable_cost_idr,
                        r.contribution_margin_idr,
                        r.contribution_margin_pct,
                        r.gross_profit_monthly_idr,
                        r.net_operating_profit_idr,
                        r.break_even_units if r.break_even_units is not None else "",
                    ])
        return all_results
    finally:
        conn.close()


def run_sensitivity_cli(base_dir: Path, sku_code: str, export_csv: bool = False) -> None:
    conn = _bootstrap_db(base_dir)
    try:
        catalog = dict((p.sku_code, (p, c)) for p, c in fetch_products_and_costs(conn))
        if sku_code not in catalog:
            available = ", ".join(catalog.keys()) or "(kosong)"
            raise SystemExit(f"SKU '{sku_code}' tidak ditemukan. SKU tersedia: {available}")

        product, costs = catalog[sku_code]
        p_steps, v_steps, matrix = generate_sensitivity_matrix(product, costs)

        print(f"\nMATRIKS SENSITIVITAS LABA BERSIH BULANAN (IDR) - {product.sku_code} ({product.name})")
        print(f"Baseline: Harga Rp {float(product.selling_price_idr):,.0f} | Volume {int(product.planned_units_monthly):,} unit/bln")
        header = f"{'VC \\ Harga':<12}" + "".join(f"{f'{p:+}%':>14}" for p in p_steps)
        print("-" * len(header))
        print(header)
        print("-" * len(header))

        for v_delta, row in zip(v_steps, matrix):
            cells = "".join(f"{float(cell.net_operating_profit_idr):>14,.0f}" for cell in row)
            print(f"{f'{v_delta:+}%':<12}{cells}")

        if export_csv:
            export_path = base_dir / "data" / "exports" / f"sensitivity_{sku_code.lower()}.csv"
            export_path.parent.mkdir(parents=True, exist_ok=True)
            with export_path.open("w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(["vc_delta_pct \\ price_delta_pct"] + [f"{p}%" for p in p_steps])
                for v_delta, row in zip(v_steps, matrix):
                    writer.writerow([f"{v_delta}%"] + [str(cell.net_operating_profit_idr) for cell in row])
            print(f"\nDiekspor ke: {export_path}")
    finally:
        conn.close()


def run_target_cli(base_dir: Path, target_profit: Decimal) -> None:
    conn = _bootstrap_db(base_dir)
    try:
        print(f"\nANALISIS TARGET LABA BERSIH: Rp {float(target_profit):,.0f} / bulan")
        print(f"{'SKU':<8} {'CM/Unit':>10} {'BEP Unit':>9} {'Target Unit':>12} {'Floor BEP':>12} {'Floor Target':>13} {'MoS%':>7}")
        print("-" * 77)
        for product, costs in fetch_products_and_costs(conn):
            res = solve_target_economics(product, costs, target_profit)
            bep_u = str(res.break_even_units) if res.break_even_units is not None else "N/A"
            tgt_u = str(res.required_units_for_target) if res.required_units_for_target is not None else "N/A"
            fl_bep = f"{float(res.break_even_price_floor_idr):,.0f}" if res.break_even_price_floor_idr is not None else "N/A"
            fl_tgt = f"{float(res.target_price_floor_idr):,.0f}" if res.target_price_floor_idr is not None else "N/A"
            mos_s = f"{float(res.margin_of_safety_pct):.1f}%" if res.margin_of_safety_pct is not None else "N/A"
            print(
                f"{res.sku_code:<8} {float(res.current_cm_unit_idr):>10,.0f} "
                f"{bep_u:>9} {tgt_u:>12} {fl_bep:>12} {fl_tgt:>13} {mos_s:>7}"
            )
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Margin Pulse Unit Economics CLI")
    parser.add_argument("--export-csv", action="store_true", help="Export hasil ke data/exports/")
    parser.add_argument("--sensitivity", metavar="SKU_CODE", help="Tampilkan matriks sensitivitas harga vs COGS")
    parser.add_argument("--target-profit", type=str, help="Hitung unit & harga minimal untuk target laba bulanan (IDR)")
    args = parser.parse_args()

    base_dir = Path(__file__).resolve().parent.parent

    if args.sensitivity:
        run_sensitivity_cli(base_dir, args.sensitivity.strip(), export_csv=args.export_csv)
        return

    if args.target_profit is not None:
        run_target_cli(base_dir, Decimal(args.target_profit))
        return

    results = run_simulation(base_dir, export_csv=args.export_csv)
    print(f"{'SKU':<8} {'Skenario':<12} {'CM/Unit':>10} {'CM%':>7} {'Laba/Bln':>13} {'BEP':>6}")
    print("-" * 62)
    for r in results:
        bep_str = str(r.break_even_units) if r.break_even_units is not None else "N/A"
        print(
            f"{r.sku_code:<8} {r.scenario_name:<12} "
            f"{float(r.contribution_margin_idr):>10,.0f} {float(r.contribution_margin_pct):>6.2f}% "
            f"{float(r.net_operating_profit_idr):>13,.0f} {bep_str:>6}"
        )


if __name__ == "__main__":
    main()
