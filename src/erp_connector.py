"""
Cross-Repo ERP Connector:
  1. Upstream:   procure-match (SQLite) -> margin-pulse (SQLite)
  2. Downstream: margin-pulse (Portfolio Optimization) -> finflow-ledger (JSON Ledger)
Zero-dependency synchronization engine using Python 3 Standard Library.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
import json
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


def _round_idr(val: float) -> Decimal:
    return Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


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
    """
    Menyalurkan keputusan alokasi modal kerja & proyeksi laba bersih dari margin-pulse
    ke buku besar finflow-ledger secara idempoten (mencegah duplikasi transaksi pada periode yang sama).
    """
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

        # 1. Catat komitmen modal kerja produksi sebagai ALLOCATION (bucket: growth)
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

        # 2. Jika proyeksi laba bersih SKU positif, catat proyeksi arus kas masuk (INCOME -> savings)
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
