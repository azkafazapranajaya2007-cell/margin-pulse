"""
Cross-Repo ERP Connector: procure-match -> margin-pulse
Zero-dependency synchronization engine using Python 3 Standard Library.
"""

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
import sqlite3
from typing import List, Optional, Tuple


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


def _round_idr(val: float) -> Decimal:
    return Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _lookup_procure_match_price(
    pm_conn: sqlite3.Connection, source_id: str
) -> Optional[Tuple[Decimal, str]]:
    """
    Mencari harga satuan aktual (base currency IDR) dari database procure-match
    berdasarkan hierarki kepercayaan audit 3-way matching -> PO line items -> PO header.
    """
    # 1. Cek audit_results yang lolos (MATCHED / APPROVED) via invoice_number atau po_number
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

    # 2. Cek po_line_items berdasarkan item_code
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

    # 3. Cek purchase_orders header berdasarkan po_number atau item_code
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
    """
    Menyinkronkan komponen biaya di margin-pulse yang memiliki source_module='procure-match'
    dengan harga terverifikasi dari database SQLite procure-match.
    """
    if not procure_match_db_path.exists():
        raise FileNotFoundError(f"Database procure-match tidak ditemukan di: {procure_match_db_path}")

    # Buka database procure-match secara read-only agar aman dari lock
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
