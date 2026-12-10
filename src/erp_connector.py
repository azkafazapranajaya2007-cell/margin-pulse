"""
Cross-Repo ERP Connector (Bidirectional Closed-Loop):
  1. Upstream:   procure-match (SQLite) -> margin-pulse (Cost Sync + Adaptive Volatility)
  2. Feedback:   finflow-ledger (JSON)  -> margin-pulse (Dynamic Liquidity Working Capital)
  3. Downstream: margin-pulse (Portfolio) -> finflow-ledger (Idempotent Ledger Posting)
Zero-dependency synchronization engine using Python 3 Standard Library.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
import json
import math
from pathlib import Path
import sqlite3
from typing import List, Optional, Tuple

from src.autonomous import PortfolioOptimizationResult


@dataclass(frozen=True)
class SyncChangeRecord:
    sku_code: str
    component_name: str
    source_id: str
    resolution_tier: str
    old_cost_idr: Decimal
    new_cost_idr: Decimal
    delta_idr: Decimal
    delta_pct: Decimal


@dataclass(frozen=True)
class LedgerSyncRecord:
    tx_id: str
    tx_type: str
    bucket: str
    category: str
    amount: Decimal
    status: str  # CREATED | SKIPPED_IDEMPOTENT


@dataclass(frozen=True)
class LiquiditySnapshot:
    total_income: Decimal
    total_outflow: Decimal
    net_cashflow: Decimal
    growth_bucket_allocated: Decimal
    authorized_working_capital: Decimal


def _round_idr(val: float) -> Decimal:
    return Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def fetch_available_working_capital(
    finflow_db_path: Path,
    safety_buffer_pct: Decimal = Decimal("0.10"),
) -> LiquiditySnapshot:
    """
    Membaca kondisi likuiditas riil dari finflow-ledger (JSON) untuk menentukan batas
    anggaran modal kerja produksi secara otonom tanpa input manual.
    """
    if not finflow_db_path.exists():
        return LiquiditySnapshot(
            total_income=Decimal("0.00"),
            total_outflow=Decimal("0.00"),
            net_cashflow=Decimal("0.00"),
            growth_bucket_allocated=Decimal("0.00"),
            authorized_working_capital=Decimal("0.00"),
        )

    data = json.loads(finflow_db_path.read_text(encoding="utf-8"))
    transactions = data.get("transactions", [])
    rules = data.get("allocation_rules", {"needs": 50.0, "savings": 30.0, "growth": 20.0})

    total_income = sum(
        (Decimal(str(t["amount"])) for t in transactions if t.get("tx_type") == "INCOME"),
        Decimal("0.00"),
    )
    total_outflow = sum(
        (
            Decimal(str(t["amount"]))
            for t in transactions
            if t.get("tx_type") in ("EXPENSE", "ALLOCATION")
        ),
        Decimal("0.00"),
    )
    growth_allocated = sum(
        (
            Decimal(str(t["amount"]))
            for t in transactions
            if t.get("tx_type") == "ALLOCATION" and t.get("bucket") == "growth"
        ),
        Decimal("0.00"),
    )

    net_cashflow = total_income - total_outflow
    # Modal kerja yang diizinkan = saldo bersih dikurangi buffer likuiditas, atau porsi growth rule dari pemasukan
    growth_ratio = Decimal(str(rules.get("growth", 20.0))) / Decimal("100")
    rule_based_cap = total_income * growth_ratio
    candidate_cap = max(net_cashflow, rule_based_cap, Decimal("0.00"))
    authorized = (candidate_cap * (Decimal("1.00") - safety_buffer_pct)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )

    return LiquiditySnapshot(
        total_income=total_income.quantize(Decimal("0.01")),
        total_outflow=total_outflow.quantize(Decimal("0.01")),
        net_cashflow=net_cashflow.quantize(Decimal("0.01")),
        growth_bucket_allocated=growth_allocated.quantize(Decimal("0.01")),
        authorized_working_capital=authorized,
    )


def calibrate_cost_volatility(
    procure_match_db_path: Path,
    fallback_vol: float = 0.06,
    min_vol: float = 0.03,
    max_vol: float = 0.25,
) -> Tuple[float, int]:
    """
    Mengkalibrasi parameter volatilitas biaya Monte Carlo (cost_std_pct) secara otomatis
    dari standar deviasi historis price_variance_pct pada audit_results procure-match.
    Mengembalikan tuple (calibrated_volatility, sample_count).
    """
    if not procure_match_db_path.exists():
        return fallback_vol, 0

    pm_uri = f"file:{procure_match_db_path.resolve()}?mode=ro"
    pm_conn = sqlite3.connect(pm_uri, uri=True)
    try:
        rows = pm_conn.execute(
            "SELECT price_variance_pct FROM audit_results WHERE price_variance_pct IS NOT NULL;"
        ).fetchall()
        variances = [abs(float(r[0])) / 100.0 for r in rows if r[0] is not None]
        if len(variances) < 2:
            return fallback_vol, len(variances)

        mean_v = sum(variances) / len(variances)
        variance_sq = sum((v - mean_v) ** 2 for v in variances) / (len(variances) - 1)
        std_dev = math.sqrt(variance_sq)
        # Gabungkan rata-rata deviasi absolut dan sebaran standar deviasi supplier
        empirical_vol = max(mean_v, std_dev)
        clamped = round(min(max(empirical_vol, min_vol), max_vol), 4)
        return clamped, len(variances)
    except sqlite3.OperationalError:
        return fallback_vol, 0
    finally:
        pm_conn.close()


def _lookup_procure_match_price(
    pm_conn: sqlite3.Connection, source_id: str
) -> Optional[Tuple[Decimal, str]]:
    row = pm_conn.execute(
        """
        SELECT billed_unit_price * fx_rate_to_base AS effective_idr, invoice_number, status
        FROM audit_results
        WHERE (invoice_number = ? OR po_number = ?)
          AND UPPER(COALESCE(override_status, status)) IN ('MATCHED', 'APPROVED', 'PASS')
        ORDER BY evaluated_at DESC
        LIMIT 1;
        """,
        (source_id, source_id),
    ).fetchone()
    if row and row["effective_idr"] is not None:
        return _round_idr(float(row["effective_idr"])), f"AUDIT_3WAY ({row['invoice_number']})"

    row = pm_conn.execute(
        """
        SELECT pli.unit_price * po.fx_rate_to_base AS effective_idr, pli.po_number
        FROM po_line_items pli
        JOIN purchase_orders po ON pli.po_number = po.po_number
        WHERE pli.item_code = ?
        ORDER BY po.created_at DESC
        LIMIT 1;
        """,
        (source_id,),
    ).fetchone()
    if row and row["effective_idr"] is not None:
        return _round_idr(float(row["effective_idr"])), f"PO_LINE_ITEM ({row['po_number']})"

    row = pm_conn.execute(
        """
        SELECT unit_price * fx_rate_to_base AS effective_idr, po_number
        FROM purchase_orders
        WHERE po_number = ? OR item_code = ?
        ORDER BY created_at DESC
        LIMIT 1;
        """,
        (source_id, source_id),
    ).fetchone()
    if row and row["effective_idr"] is not None:
        return _round_idr(float(row["effective_idr"])), f"PO_HEADER ({row['po_number']})"

    return None


def sync_costs_from_procure_match(
    mp_conn: sqlite3.Connection,
    procure_match_db_path: Path,
) -> List[SyncChangeRecord]:
    if not procure_match_db_path.exists():
        raise FileNotFoundError(f"Database procure-match tidak ditemukan di: {procure_match_db_path}")

    pm_uri = f"file:{procure_match_db_path.resolve()}?mode=ro"
    pm_conn = sqlite3.connect(pm_uri, uri=True)
    pm_conn.row_factory = sqlite3.Row

    changes: List[SyncChangeRecord] = []
    try:
        targets = mp_conn.execute(
            """
            SELECT id, sku_code, component_name, unit_cost_idr, source_id
            FROM cost_components
            WHERE LOWER(TRIM(source_module)) = 'procure-match'
              AND TRIM(COALESCE(source_id, '')) != '';
            """
        ).fetchall()

        for item in targets:
            source_id = item["source_id"].strip()
            resolved = _lookup_procure_match_price(pm_conn, source_id)
            if resolved is None:
                continue

            new_cost, tier = resolved
            old_cost = Decimal(str(item["unit_cost_idr"])).quantize(Decimal("0.01"))
            delta = new_cost - old_cost
            delta_pct = (
                ((delta / old_cost) * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                if old_cost > 0
                else Decimal("0.00")
            )

            mp_conn.execute(
                "UPDATE cost_components SET unit_cost_idr = ? WHERE id = ?;",
                (int(new_cost.to_integral_value(rounding=ROUND_HALF_UP)), item["id"]),
            )
            changes.append(
                SyncChangeRecord(
                    sku_code=item["sku_code"],
                    component_name=item["component_name"],
                    source_id=source_id,
                    resolution_tier=tier,
                    old_cost_idr=old_cost,
                    new_cost_idr=new_cost,
                    delta_idr=delta,
                    delta_pct=delta_pct,
                )
            )
        mp_conn.commit()
        return changes
    finally:
        pm_conn.close()


def push_portfolio_to_finflow(
    opt_result: PortfolioOptimizationResult,
    finflow_db_path: Path,
    period_tag: Optional[str] = None,
) -> List[LedgerSyncRecord]:
    finflow_db_path.parent.mkdir(parents=True, exist_ok=True)
    if finflow_db_path.exists():
        data = json.loads(finflow_db_path.read_text(encoding="utf-8"))
    else:
        data = {
            "allocation_rules": {"needs": 50.0, "savings": 30.0, "growth": 20.0},
            "transactions": [],
        }

    transactions: list[dict] = data.setdefault("transactions", [])
    today_str = datetime.now().strftime("%Y-%m-%d")
    period = period_tag or datetime.now().strftime("%Y-%m")
    existing_notes = {str(t.get("note", "")) for t in transactions}

    def _next_tx_id() -> str:
        if not transactions:
            return "TX-001"
        max_num = max(
            int(str(t["id"]).split("-")[1])
            for t in transactions
            if "-" in str(t.get("id", "")) and str(t["id"]).split("-")[1].isdigit()
        )
        return f"TX-{max_num + 1:03d}"

    records: List[LedgerSyncRecord] = []

    for alloc in opt_result.allocations:
        if alloc.allocated_units <= 0 or alloc.working_capital_used <= 0:
            continue

        cap_tag = f"[MP-CAP:{period}:{alloc.sku}]"
        cap_category = f"Production Working Capital ({alloc.sku})"
        if any(cap_tag in note for note in existing_notes):
            records.append(
                LedgerSyncRecord(
                    tx_id="-",
                    tx_type="ALLOCATION",
                    bucket="growth",
                    category=cap_category,
                    amount=alloc.working_capital_used,
                    status="SKIPPED_IDEMPOTENT",
                )
            )
        else:
            tx_id = _next_tx_id()
            transactions.append(
                {
                    "id": tx_id,
                    "date": today_str,
                    "tx_type": "ALLOCATION",
                    "bucket": "growth",
                    "category": cap_category,
                    "amount": float(alloc.working_capital_used),
                    "note": f"{cap_tag} {alloc.allocated_units} units | {alloc.decision_note}",
                }
            )
            existing_notes.add(cap_tag)
            records.append(
                LedgerSyncRecord(
                    tx_id=tx_id,
                    tx_type="ALLOCATION",
                    bucket="growth",
                    category=cap_category,
                    amount=alloc.working_capital_used,
                    status="CREATED",
                )
            )

        if alloc.expected_net_profit > 0:
            prof_tag = f"[MP-PROFIT:{period}:{alloc.sku}]"
            prof_category = f"Projected Net Operating Profit ({alloc.sku})"
            if any(prof_tag in note for note in existing_notes):
                records.append(
                    LedgerSyncRecord(
                        tx_id="-",
                        tx_type="INCOME",
                        bucket="savings",
                        category=prof_category,
                        amount=alloc.expected_net_profit,
                        status="SKIPPED_IDEMPOTENT",
                    )
                )
            else:
                tx_id = _next_tx_id()
                transactions.append(
                    {
                        "id": tx_id,
                        "date": today_str,
                        "tx_type": "INCOME",
                        "bucket": "savings",
                        "category": prof_category,
                        "amount": float(alloc.expected_net_profit),
                        "note": f"{prof_tag} Autonomous profit forecast ({alloc.allocated_units} units)",
                    }
                )
                existing_notes.add(prof_tag)
                records.append(
                    LedgerSyncRecord(
                        tx_id=tx_id,
                        tx_type="INCOME",
                        bucket="savings",
                        category=prof_category,
                        amount=alloc.expected_net_profit,
                        status="CREATED",
                    )
                )

    finflow_db_path.write_text(json.dumps(data, indent=4), encoding="utf-8")
    return records
