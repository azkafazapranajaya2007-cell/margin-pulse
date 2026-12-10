import argparse
import csv
from decimal import Decimal
import hashlib
from pathlib import Path
import time

from src.autonomous import (
    PortfolioSkuInput,
    VolatilityProfile,
    enforce_self_healing_guardrails,
    optimize_production_portfolio,
    run_monte_carlo_par,
)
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
from src.erp_connector import (
    calibrate_cost_volatility,
    fetch_available_working_capital,
    push_portfolio_to_finflow,
    sync_costs_from_procure_match,
)


def _bootstrap_db(base_dir: Path, seed_samples: bool = True):
    db_path = base_dir / "data" / "margin_pulse.db"
    schema_path = base_dir / "db" / "schema.sql"
    samples_dir = base_dir / "data" / "samples"
    conn = get_connection(db_path)
    init_db(conn, schema_path)
    if seed_samples:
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


def _print_autopilot_report(conn, sku_filter: str | None, iterations: int, cost_vol: float):
    items = fetch_products_and_costs(conn)
    if sku_filter:
        items = [(p, c) for p, c in items if p.sku_code == sku_filter]
        if not items:
            raise SystemExit(f"SKU '{sku_filter}' tidak ditemukan di database.")

    profile = VolatilityProfile(cost_std_pct=cost_vol, iterations=iterations)
    mc_list = []

    print(f"\nAUTONOMOUS MONTE CARLO PROFIT-AT-RISK ({iterations:,} iterasi | Volatilitas Biaya ±{cost_vol*100:.1f}%)")
    print("=" * 96)
    for product, costs in items:
        unit_vc = sum(costs, Decimal("0"))
        fixed_cost = product.fixed_cost_monthly_idr

        mc = run_monte_carlo_par(
            sku=product.sku_code,
            base_price=product.selling_price_idr,
            base_variable_cost=unit_vc,
            fixed_cost_allocation=fixed_cost,
            expected_units=int(product.planned_units_monthly),
            profile=profile,
        )
        mc_list.append(mc)
        print(f"[{mc.sku}] {product.name}")
        print(f"  Status Otonom   : {mc.autonomous_zone}")
        print(f"  Mean Profit     : Rp {float(mc.mean_profit):>12,.0f} | Median Profit : Rp {float(mc.median_profit):>12,.0f}")
        print(f"  VaR 95% (Floor) : Rp {float(mc.var_95_profit):>12,.0f} | Peluang Rugi  : {float(mc.loss_probability_pct):>5.2f}%")
        print(f"  Price Floor Aman: Rp {float(mc.suggested_min_price):>12,.0f}")
        print(f"  Tindakan Sistem : {mc.recommended_action}")
        print("-" * 96)
    return mc_list


def run_autopilot_cli(
    base_dir: Path,
    sku_filter: str | None = None,
    iterations: int = 10_000,
    cost_vol: float = 0.06,
    self_heal: bool = False,
) -> None:
    conn = _bootstrap_db(base_dir)
    try:
        mc_list = _print_autopilot_report(conn, sku_filter, iterations, cost_vol)
        if self_heal:
            decisions = enforce_self_healing_guardrails(conn, mc_list)
            print("\nSELF-HEALING BOUNDED AUTONOMY EXECUTION LOG:")
            for d in decisions:
                print(
                    f"  -> [{d.execution_status:<16}] {d.sku}: Rp {d.old_price_idr:,} -> "
                    f"Rp {d.applied_price_idr:,} | {d.rationale}"
                )
    finally:
        conn.close()


def run_erp_sync_cli(
    base_dir: Path,
    erp_db_path: Path,
    iterations: int = 10_000,
    cost_vol: float | None = None,
) -> None:
    conn = _bootstrap_db(base_dir, seed_samples=True)
    try:
        cal_vol, sample_n = calibrate_cost_volatility(erp_db_path, fallback_vol=0.06)
        effective_vol = cost_vol if cost_vol is not None else cal_vol

        changes = sync_costs_from_procure_match(conn, erp_db_path)
        print(f"\nCROSS-REPO ERP SYNC: procure-match ({erp_db_path}) -> margin-pulse")
        print(f"Adaptive Volatility Calibration: ±{effective_vol*100:.2f}% (dari {sample_n} catatan audit supplier)")
        print("=" * 96)
        if not changes:
            print("Tidak ada komponen dengan source_module='procure-match' yang cocok dengan PO/Invoice di procure-match.")
        else:
            print(f"{'SKU':<8} {'Komponen':<24} {'Source ID':<14} {'Tier':<22} {'Lama':>10} {'Baru':>10} {'Delta%':>8}")
            print("-" * 96)
            for ch in changes:
                print(
                    f"{ch.sku_code:<8} {ch.component_name[:23]:<24} {ch.source_id:<14} "
                    f"{ch.resolution_tier:<22} {float(ch.old_cost_idr):>10,.0f} "
                    f"{float(ch.new_cost_idr):>10,.0f} {float(ch.delta_pct):>+7.1f}%"
                )
        _print_autopilot_report(conn, None, iterations, effective_vol)
    finally:
        conn.close()


def _execute_portfolio_optimization(conn, budget: Decimal, iterations: int, cost_vol: float):
    profile = VolatilityProfile(cost_std_pct=cost_vol, iterations=iterations)
    portfolio_inputs: list[PortfolioSkuInput] = []
    mc_results = []

    for product, costs in fetch_products_and_costs(conn):
        unit_vc = sum(costs, Decimal("0"))
        mc = run_monte_carlo_par(
            sku=product.sku_code,
            base_price=product.selling_price_idr,
            base_variable_cost=unit_vc,
            fixed_cost_allocation=product.fixed_cost_monthly_idr,
            expected_units=int(product.planned_units_monthly),
            profile=profile,
        )
        mc_results.append(mc)
        portfolio_inputs.append(
            PortfolioSkuInput(
                sku=product.sku_code,
                name=product.name,
                selling_price=product.selling_price_idr,
                unit_variable_cost=unit_vc,
                fixed_cost=product.fixed_cost_monthly_idr,
                max_demand_units=int(product.planned_units_monthly),
                autonomous_zone=mc.autonomous_zone,
            )
        )

    opt = optimize_production_portfolio(portfolio_inputs, budget)
    print(f"\nAUTONOMOUS PORTFOLIO OPTIMIZER | Anggaran Modal Kerja: Rp {float(opt.budget_limit):,.0f}")
    print("=" * 96)
    for a in opt.allocations:
        print(f"[{a.sku}] {a.name}")
        print(f"  Alokasi Produksi : {a.allocated_units:,} / {a.max_demand_units:,} unit")
        print(f"  Modal Terpakai   : Rp {float(a.working_capital_used):>12,.0f} | Laba Bersih Proyeksi : Rp {float(a.expected_net_profit):>12,.0f}")
        print(f"  Keputusan Mesin  : {a.decision_note}")
        print("-" * 96)
    print(f"Total Modal Terpakai : Rp {float(opt.budget_used):,.0f} (Sisa Kas: Rp {float(opt.budget_remaining):,.0f})")
    print(f"Total Laba Portofolio: Rp {float(opt.total_net_profit):,.0f} / bulan")
    return opt, mc_results


def run_optimizer_cli(base_dir: Path, budget: Decimal, cost_vol: float = 0.06) -> None:
    conn = _bootstrap_db(base_dir)
    try:
        _execute_portfolio_optimization(conn, budget, iterations=10_000, cost_vol=cost_vol)
    finally:
        conn.close()


def run_closed_loop_cli(
    base_dir: Path,
    erp_db_path: Path,
    finflow_db_path: Path,
    budget_override: Decimal | None = None,
    iterations: int = 10_000,
    cost_vol: float | None = None,
    self_heal: bool = True,
) -> None:
    conn = _bootstrap_db(base_dir, seed_samples=True)
    try:
        print("\n" + "#" * 96)
        print("TRUE CLOSED-LOOP AUTONOMOUS ERP: procure-match <-> margin-pulse <-> finflow-ledger")
        print("#" * 96)

        # Stage 1: Upstream Cost Sync + Adaptive Volatility Calibration
        cal_vol, sample_n = calibrate_cost_volatility(erp_db_path, fallback_vol=0.06)
        effective_vol = cost_vol if cost_vol is not None else cal_vol
        changes = sync_costs_from_procure_match(conn, erp_db_path)
        print(f"\n[STAGE 1/4] UPSTREAM PROCUREMENT SYNC & ADAPTIVE VOLATILITY ({erp_db_path.name})")
        print(f"  -> Kalibrasi Volatilitas Empiris: ±{effective_vol*100:.2f}% (berdasarkan {sample_n} catatan audit)")
        if not changes:
            print("  -> Tidak ada pembaruan harga baru yang cocok di procure-match (menggunakan baseline).")
        else:
            for ch in changes:
                print(
                    f"  -> {ch.sku_code} | {ch.component_name}: Rp {float(ch.old_cost_idr):,.0f} -> "
                    f"Rp {float(ch.new_cost_idr):,.0f} ({float(ch.delta_pct):+.1f}%) via {ch.resolution_tier}"
                )

        # Stage 2: Dynamic Liquidity Feedback from finflow-ledger
        liq = fetch_available_working_capital(finflow_db_path)
        if budget_override is not None:
            active_budget = budget_override
            budget_source = "MANUAL_OVERRIDE (--budget)"
        else:
            active_budget = liq.authorized_working_capital
            budget_source = "AUTONOMOUS_LIQUIDITY_FEEDBACK (finflow-ledger)"

        print(f"\n[STAGE 2/4] BIDIRECTIONAL LIQUIDITY FEEDBACK ({finflow_db_path.name})")
        print(
            f"  -> Net Cashflow Riil: Rp {float(liq.net_cashflow):,.0f} | "
            f"Otorisasi Modal Kerja: Rp {float(active_budget):,.0f} [{budget_source}]"
        )

        # Stage 3: Monte Carlo PaR, Self-Healing Guardrails, & Portfolio Optimization
        print("\n[STAGE 3/4] MONTE CARLO PAR, SELF-HEALING GUARDRAILS, & PORTFOLIO OPTIMIZER")
        opt, mc_results = _execute_portfolio_optimization(
            conn, active_budget, iterations=iterations, cost_vol=effective_vol
        )
        if self_heal:
            decisions = enforce_self_healing_guardrails(conn, mc_results)
            print("\n  [SELF-HEALING & APPROVAL QUEUE]")
            for d in decisions:
                print(
                    f"  -> [{d.execution_status:<16}] {d.sku}: Rp {d.old_price_idr:,} -> "
                    f"Rp {d.applied_price_idr:,} | {d.rationale}"
                )

        # Stage 4: Downstream FinFlow Ledger Posting
        print(f"\n[STAGE 4/4] DOWNSTREAM CASHFLOW LEDGER POSTING ({finflow_db_path})")
        ledger_records = push_portfolio_to_finflow(opt, finflow_db_path)
        if not ledger_records:
            print("  -> Tidak ada alokasi produksi yang disetujui untuk dicatat ke finflow-ledger.")
        else:
            for rec in ledger_records:
                print(
                    f"  -> [{rec.status}] {rec.tx_id:<6} | {rec.tx_type:<10} | bucket={rec.bucket:<7} | "
                    f"Rp {float(rec.amount):>12,.0f} | {rec.category}"
                )
        print("\n" + "#" * 96 + "\n")
    finally:
        conn.close()


def _fingerprint_files(paths: list[Path]) -> str:
    h = hashlib.sha256()
    for p in paths:
        if p.exists():
            stat = p.stat()
            h.update(f"{p}:{stat.st_mtime_ns}:{stat.st_size}".encode("utf-8"))
        else:
            h.update(f"{p}:MISSING".encode("utf-8"))
    return h.hexdigest()


def run_watchdog_daemon(
    base_dir: Path,
    erp_db_path: Path,
    finflow_db_path: Path,
    poll_interval_sec: float = 2.0,
    max_cycles: int = 0,
) -> None:
    """
    Event-driven Watchdog Daemon: memantau perubahan state pada procure_match.db
    dan finflow_db.json, lalu otomatis memicu closed-loop pipeline setiap kali ada perubahan.
    """
    print(f"Starting Autonomous ERP Watchdog Daemon (interval={poll_interval_sec}s)... Tekan Ctrl+C untuk berhenti.")
    watched = [erp_db_path, finflow_db_path]
    last_fp = ""
    cycles = 0

    try:
        while True:
            current_fp = _fingerprint_files(watched)
            if current_fp != last_fp:
                run_closed_loop_cli(base_dir, erp_db_path, finflow_db_path)
                # Perbarui fingerprint setelah pipeline selesai menulis ke finflow_db.json
                last_fp = _fingerprint_files(watched)
                cycles += 1
                if max_cycles > 0 and cycles >= max_cycles:
                    break
            time.sleep(poll_interval_sec)
    except KeyboardInterrupt:
        print("\nAutonomous ERP Watchdog Daemon dihentikan dengan aman.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Margin Pulse Autonomous Unit Economics CLI")
    parser.add_argument("--export-csv", action="store_true", help="Export hasil ke data/exports/")
    parser.add_argument("--sensitivity", metavar="SKU_CODE", help="Tampilkan matriks sensitivitas harga vs COGS")
    parser.add_argument("--target-profit", type=str, help="Hitung unit & harga minimal untuk target laba bulanan (IDR)")
    parser.add_argument("--autopilot", action="store_true", help="Jalankan simulasi Monte Carlo PaR & Bounded Autonomy")
    parser.add_argument("--self-heal", action="store_true", help="Aktifkan auto-repricing pada zona YELLOW & tiket approval zona RED")
    parser.add_argument("--optimize-budget", type=str, help="Optimalkan alokasi produksi berdasarkan batas modal kerja (IDR)")
    parser.add_argument("--sync-erp", action="store_true", help="Sinkronkan biaya aktual dari procure-match lalu jalankan autopilot")
    parser.add_argument("--closed-loop", action="store_true", help="Jalankan siklus penuh bidirectional: procure-match <-> margin-pulse <-> finflow-ledger")
    parser.add_argument("--watch", action="store_true", help="Jalankan Event-Driven Watchdog Daemon secara kontinu")
    parser.add_argument("--watch-cycles", type=int, default=0, help="Batas siklus watchdog (0 = tanpa batas hingga Ctrl+C)")
    parser.add_argument("--budget", type=str, default=None, help="Override manual anggaran modal kerja (jika kosong, baca otomatis dari finflow-ledger)")
    parser.add_argument("--erp-db", type=str, default=str(Path.home() / "procure-match" / "procure_match.db"), help="Path ke database SQLite procure-match")
    parser.add_argument("--finflow-db", type=str, default=str(Path.home() / "finflow-ledger" / "data" / "finflow_db.json"), help="Path ke database JSON finflow-ledger")
    parser.add_argument("--sku", type=str, help="Filter kode SKU tertentu untuk mode --autopilot")
    parser.add_argument("--iterations", type=int, default=10_000, help="Jumlah iterasi Monte Carlo (default: 10000)")
    parser.add_argument("--cost-vol", type=float, default=None, help="Override volatilitas biaya variabel (jika kosong, kalibrasi otomatis dari procure-match)")
    args = parser.parse_args()

    base_dir = Path(__file__).resolve().parent.parent
    erp_db = Path(args.erp_db)
    finflow_db = Path(args.finflow_db)

    if args.watch:
        run_watchdog_daemon(
            base_dir,
            erp_db_path=erp_db,
            finflow_db_path=finflow_db,
            max_cycles=args.watch_cycles,
        )
        return

    if args.closed_loop:
        run_closed_loop_cli(
            base_dir,
            erp_db_path=erp_db,
            finflow_db_path=finflow_db,
            budget_override=Decimal(args.budget) if args.budget is not None else None,
            iterations=args.iterations,
            cost_vol=args.cost_vol,
            self_heal=True,
        )
        return

    if args.sync_erp:
        run_erp_sync_cli(
            base_dir,
            erp_db_path=erp_db,
            iterations=args.iterations,
            cost_vol=args.cost_vol,
        )
        return

    if args.optimize_budget is not None:
        run_optimizer_cli(
            base_dir,
            Decimal(args.optimize_budget),
            cost_vol=args.cost_vol if args.cost_vol is not None else 0.06,
        )
        return

    if args.autopilot:
        run_autopilot_cli(
            base_dir,
            sku_filter=args.sku.strip() if args.sku else None,
            iterations=args.iterations,
            cost_vol=args.cost_vol if args.cost_vol is not None else 0.06,
            self_heal=args.self_heal,
        )
        return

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
