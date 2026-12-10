"""
Autonomous Risk, Self-Healing Guardrail Execution, & Portfolio Allocation Engine
Zero-dependency implementation using Python 3 Standard Library.
"""

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
import math
import random
import sqlite3
from statistics import median
from typing import List, Sequence


@dataclass(frozen=True)
class VolatilityProfile:
    price_std_pct: float = 0.03
    cost_std_pct: float = 0.06
    demand_std_pct: float = 0.12
    iterations: int = 10_000
    seed: int = 42


@dataclass(frozen=True)
class MonteCarloResult:
    sku: str
    mean_profit: Decimal
    median_profit: Decimal
    var_95_profit: Decimal
    loss_probability_pct: Decimal
    suggested_min_price: Decimal
    autonomous_zone: str
    recommended_action: str


@dataclass(frozen=True)
class SelfHealingDecision:
    sku: str
    autonomous_zone: str
    action_type: str
    execution_status: str  # NO_ACTION | AUTO_EXECUTED | PENDING_APPROVAL
    old_price_idr: int
    proposed_price_idr: int
    applied_price_idr: int
    rationale: str


@dataclass(frozen=True)
class PortfolioSkuInput:
    sku: str
    name: str
    selling_price: Decimal
    unit_variable_cost: Decimal
    fixed_cost: Decimal
    max_demand_units: int
    autonomous_zone: str


@dataclass(frozen=True)
class PortfolioAllocationItem:
    sku: str
    name: str
    allocated_units: int
    max_demand_units: int
    working_capital_used: Decimal
    expected_net_profit: Decimal
    decision_note: str


@dataclass(frozen=True)
class PortfolioOptimizationResult:
    budget_limit: Decimal
    budget_used: Decimal
    budget_remaining: Decimal
    total_net_profit: Decimal
    allocations: List[PortfolioAllocationItem]


def _q2(val: float) -> Decimal:
    return Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def run_monte_carlo_par(
    sku: str,
    base_price: Decimal,
    base_variable_cost: Decimal,
    fixed_cost_allocation: Decimal,
    expected_units: int,
    profile: VolatilityProfile = VolatilityProfile(),
) -> MonteCarloResult:
    rng = random.Random(profile.seed)
    p0 = float(base_price)
    vc0 = float(base_variable_cost)
    fc = float(fixed_cost_allocation)
    u0 = float(expected_units)

    profits: list[float] = []
    loss_count = 0

    for _ in range(profile.iterations):
        sim_price = max(0.0, rng.gauss(p0, p0 * profile.price_std_pct))
        sim_vc = max(0.0, rng.gauss(vc0, vc0 * profile.cost_std_pct))
        sim_units = max(0.0, rng.gauss(u0, u0 * profile.demand_std_pct))

        net_profit = (sim_price - sim_vc) * sim_units - fc
        profits.append(net_profit)
        if net_profit < 0:
            loss_count += 1

    profits.sort()
    n = len(profits)
    var_index = max(0, int(math.floor(0.05 * n)) - 1)
    var_95 = profits[var_index]
    mean_p = sum(profits) / n
    med_p = median(profits)
    loss_prob = (loss_count / n) * 100.0

    stressed_vc = vc0 * (1.0 + 1.645 * profile.cost_std_pct)
    stressed_units = max(1.0, u0 * (1.0 - 1.645 * profile.demand_std_pct))
    safe_min_price = stressed_vc + (fc / stressed_units)

    if loss_prob <= 5.0 and var_95 > 0:
        zone = "GREEN [AUTO_EXECUTE]"
        action = "Margin stabil. Izinkan kapasitas produksi penuh & kampanye diskon normal."
    elif loss_prob <= 25.0:
        zone = "YELLOW [AUTO_GUARDRAIL]"
        action = (
            f"Risiko moderat (peluang rugi {loss_prob:.1f}%). "
            f"Auto-blokir promo diskon & kunci price floor minimal Rp {safe_min_price:,.2f}."
        )
    else:
        zone = "RED [APPROVAL_GATE]"
        action = (
            f"PERINGATAN KRITIS ({loss_prob:.1f}% peluang rugi). "
            f"Tahan ekspansi stok & ajukan persetujuan re-pricing minimal ke Rp {safe_min_price:,.2f}."
        )

    return MonteCarloResult(
        sku=sku,
        mean_profit=_q2(mean_p),
        median_profit=_q2(med_p),
        var_95_profit=_q2(var_95),
        loss_probability_pct=_q2(loss_prob),
        suggested_min_price=_q2(safe_min_price),
        autonomous_zone=zone,
        recommended_action=action,
    )


def enforce_self_healing_guardrails(
    conn: sqlite3.Connection,
    mc_results: Sequence[MonteCarloResult],
    max_auto_price_hike_pct: Decimal = Decimal("0.08"),
) -> List[SelfHealingDecision]:
    """
    Mengeksekusi pagar otonom (Bounded Autonomy):
      - GREEN: Tidak perlu intervensi harga (NO_ACTION).
      - YELLOW: Auto-reprice menuju suggested_min_price dibatasi guardrail maksimal +8%
                dan langsung memperbarui selling_price_idr di database (AUTO_EXECUTED).
      - RED: Menahan perubahan harga sepihak dan memasukkan tiket ke antrean persetujuan
             manusia (PENDING_APPROVAL).
    """
    decisions: List[SelfHealingDecision] = []

    for mc in mc_results:
        row = conn.execute(
            "SELECT selling_price_idr FROM products WHERE sku_code = ?;",
            (mc.sku,),
        ).fetchone()
        if not row:
            continue

        old_price = int(row[0])
        target_floor = int(mc.suggested_min_price.to_integral_value(rounding=ROUND_HALF_UP))

        if mc.autonomous_zone.startswith("GREEN"):
            decision = SelfHealingDecision(
                sku=mc.sku,
                autonomous_zone=mc.autonomous_zone,
                action_type="NONE",
                execution_status="NO_ACTION",
                old_price_idr=old_price,
                proposed_price_idr=old_price,
                applied_price_idr=old_price,
                rationale="Margin sehat dalam batas aman; tidak diperlukan penyesuaian harga.",
            )
        elif mc.autonomous_zone.startswith("YELLOW"):
            max_allowed = int(
                (Decimal(old_price) * (Decimal("1.00") + max_auto_price_hike_pct)).to_integral_value(
                    rounding=ROUND_HALF_UP
                )
            )
            new_price = max(old_price, min(target_floor, max_allowed))
            conn.execute(
                "UPDATE products SET selling_price_idr = ? WHERE sku_code = ?;",
                (new_price, mc.sku),
            )
            decision = SelfHealingDecision(
                sku=mc.sku,
                autonomous_zone=mc.autonomous_zone,
                action_type="BOUNDED_AUTO_REPRICE",
                execution_status="AUTO_EXECUTED",
                old_price_idr=old_price,
                proposed_price_idr=target_floor,
                applied_price_idr=new_price,
                rationale=(
                    f"Auto-guardrail menaikkan harga dari Rp {old_price:,} ke Rp {new_price:,} "
                    f"(batas guardrail +{float(max_auto_price_hike_pct)*100:.0f}%)."
                ),
            )
        else:
            decision = SelfHealingDecision(
                sku=mc.sku,
                autonomous_zone=mc.autonomous_zone,
                action_type="ESCALATE_REPRICING",
                execution_status="PENDING_APPROVAL",
                old_price_idr=old_price,
                proposed_price_idr=target_floor,
                applied_price_idr=old_price,
                rationale=(
                    f"Kritis (peluang rugi {mc.loss_probability_pct}%). Harga ditahan di Rp {old_price:,}; "
                    f"butuh persetujuan manajemen untuk naik ke Rp {target_floor:,}."
                ),
            )

        conn.execute(
            """
            INSERT INTO autonomous_actions (
                sku_code, autonomous_zone, action_type, execution_status,
                old_price_idr, proposed_price_idr, applied_price_idr, rationale
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                decision.sku,
                decision.autonomous_zone,
                decision.action_type,
                decision.execution_status,
                decision.old_price_idr,
                decision.proposed_price_idr,
                decision.applied_price_idr,
                decision.rationale,
            ),
        )
        decisions.append(decision)

    conn.commit()
    return decisions


def optimize_production_portfolio(
    skus: Sequence[PortfolioSkuInput],
    working_capital_budget: Decimal,
) -> PortfolioOptimizationResult:
    remaining_budget = working_capital_budget
    allocations_map: dict[str, PortfolioAllocationItem] = {}

    eligible: list[tuple[Decimal, PortfolioSkuInput]] = []
    for item in skus:
        cm_unit = item.selling_price - item.unit_variable_cost
        if item.autonomous_zone.startswith("RED"):
            allocations_map[item.sku] = PortfolioAllocationItem(
                sku=item.sku,
                name=item.name,
                allocated_units=0,
                max_demand_units=item.max_demand_units,
                working_capital_used=Decimal("0.00"),
                expected_net_profit=-item.fixed_cost.quantize(Decimal("0.01")),
                decision_note="DITAHAN (Zona RED / Margin Negatif - Cegah Pembakaran Kas)",
            )
        elif cm_unit <= 0 or item.unit_variable_cost <= 0:
            allocations_map[item.sku] = PortfolioAllocationItem(
                sku=item.sku,
                name=item.name,
                allocated_units=0,
                max_demand_units=item.max_demand_units,
                working_capital_used=Decimal("0.00"),
                expected_net_profit=-item.fixed_cost.quantize(Decimal("0.01")),
                decision_note="DITAHAN (Contribution Margin <= 0)",
            )
        else:
            ro_wc = cm_unit / item.unit_variable_cost
            eligible.append((ro_wc, item))

    eligible.sort(key=lambda pair: pair[0], reverse=True)

    for ro_wc, item in eligible:
        max_affordable = int(remaining_budget // item.unit_variable_cost)
        alloc_units = max(0, min(item.max_demand_units, max_affordable))
        cap_used = (item.unit_variable_cost * Decimal(alloc_units)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        cm_total = (item.selling_price - item.unit_variable_cost) * Decimal(alloc_units)
        net_profit = (cm_total - item.fixed_cost).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        remaining_budget -= cap_used

        if alloc_units == item.max_demand_units:
            note = f"OPTIMAL PENUH ({alloc_units}/{item.max_demand_units} unit | ROI Modal {float(ro_wc)*100:.1f}%)"
        elif alloc_units > 0:
            note = f"OPTIMAL PARSIAL ({alloc_units}/{item.max_demand_units} unit - Terbatas Anggaran Kas)"
        else:
            note = "TIDAK TERALOKASI (Anggaran Modal Kerja Habis)"

        allocations_map[item.sku] = PortfolioAllocationItem(
            sku=item.sku,
            name=item.name,
            allocated_units=alloc_units,
            max_demand_units=item.max_demand_units,
            working_capital_used=cap_used,
            expected_net_profit=net_profit,
            decision_note=note,
        )

    ordered_allocations = [allocations_map[s.sku] for s in skus]
    budget_used = (working_capital_budget - remaining_budget).quantize(Decimal("0.01"))
    total_profit = sum((a.expected_net_profit for a in ordered_allocations), Decimal("0.00")).quantize(
        Decimal("0.01")
    )

    return PortfolioOptimizationResult(
        budget_limit=working_capital_budget.quantize(Decimal("0.01")),
        budget_used=budget_used,
        budget_remaining=remaining_budget.quantize(Decimal("0.01")),
        total_net_profit=total_profit,
        allocations=ordered_allocations,
    )
