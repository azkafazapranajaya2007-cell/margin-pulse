"""
Autonomous Risk & Decision Engine for margin-pulse (v2.0).
Zero-dependency implementation using Python 3 Standard Library.
"""

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
import random
import statistics
from typing import List


@dataclass(frozen=True)
class VolatilityProfile:
    price_std_pct: float = 0.03      # Volatilitas harga jual (±3%)
    cost_std_pct: float = 0.06       # Volatilitas biaya bahan baku (±6%)
    volume_std_pct: float = 0.15     # Volatilitas permintaan pasar (±15%)
    iterations: int = 10_000
    seed: int = 42


@dataclass(frozen=True)
class MonteCarloResult:
    sku: str
    iterations: int
    mean_profit: Decimal
    median_profit: Decimal
    var_95_profit: Decimal           # 5th percentile (95% confidence floor)
    best_case_p95_profit: Decimal    # 95th percentile
    loss_probability_pct: Decimal
    autonomous_zone: str             # GREEN | YELLOW | RED
    recommended_action: str
    suggested_min_price: Decimal


def _to_idr(value: float) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def run_monte_carlo_par(
    sku: str,
    base_price: Decimal,
    base_variable_cost: Decimal,
    fixed_cost_allocation: Decimal,
    expected_units: int,
    profile: VolatilityProfile = VolatilityProfile(),
) -> MonteCarloResult:
    """
    Menjalankan simulasi Monte Carlo untuk mengukur Profit-at-Risk (PaR)
    dan menentukan tindakan otonom berbasis Bounded Autonomy.
    """
    rng = random.Random(profile.seed)

    p_base = float(base_price)
    c_base = float(base_variable_cost)
    f_cost = float(fixed_cost_allocation)
    u_base = float(expected_units)

    simulated_profits: List[float] = []
    loss_count = 0

    for _ in range(profile.iterations):
        # Sampling distribusi normal dengan batas bawah realistis (> 0)
        sim_price = max(p_base * 0.5, rng.gauss(p_base, p_base * profile.price_std_pct))
        sim_cost = max(c_base * 0.5, rng.gauss(c_base, c_base * profile.cost_std_pct))
        sim_units = max(0.0, rng.gauss(u_base, u_base * profile.volume_std_pct))

        net_profit = ((sim_price - sim_cost) * sim_units) - f_cost
        simulated_profits.append(net_profit)
        if net_profit < 0:
            loss_count += 1

    simulated_profits.sort()
    mean_val = statistics.mean(simulated_profits)
    median_val = statistics.median(simulated_profits)

    # Kuantil persentil ke-5 (VaR 95%) dan persentil ke-95
    idx_p05 = max(0, int(0.05 * profile.iterations) - 1)
    idx_p95 = min(profile.iterations - 1, int(0.95 * profile.iterations))
    var_95_val = simulated_profits[idx_p05]
    p95_val = simulated_profits[idx_p95]

    loss_prob = (loss_count / profile.iterations) * 100.0

    # --- BOUNDED AUTONOMY POLICY ENGINE ---
    # Hitung harga aman untuk skenario terburuk (buffer kenaikan biaya 2 sigma)
    worst_case_unit_cost = c_base * (1.0 + (2.0 * profile.cost_std_pct))
    worst_case_units = max(1.0, u_base * (1.0 - (1.5 * profile.volume_std_pct)))
    safe_floor_price = worst_case_unit_cost + (f_cost / worst_case_units)

    if loss_prob <= 5.0 and var_95_val > 0:
        zone = "GREEN [AUTO_EXECUTE]"
        action = "Margin stabil. Izinkan kapasitas produksi penuh & kampanye diskon normal."
    elif loss_prob <= 20.0:
        zone = "YELLOW [AUTO_GUARDRAIL]"
        action = (
            f"Risiko moderat ({loss_prob:.1f}% peluang rugi). "
            f"Otomatis blokir promo diskon & kunci batas bawah harga di Rp {safe_floor_price:,.2f}."
        )
    else:
        zone = "RED [APPROVAL_GATE]"
        action = (
            f"PERINGATAN KRITIS ({loss_prob:.1f}% peluang rugi). "
            f"Tahan ekspansi stok & ajukan persetujuan re-pricing minimal ke Rp {safe_floor_price:,.2f}."
        )

    return MonteCarloResult(
        sku=sku,
        iterations=profile.iterations,
        mean_profit=_to_idr(mean_val),
        median_profit=_to_idr(median_val),
        var_95_profit=_to_idr(var_95_val),
        best_case_p95_profit=_to_idr(p95_val),
        loss_probability_pct=_to_idr(loss_prob),
        autonomous_zone=zone,
        recommended_action=action,
        suggested_min_price=_to_idr(safe_floor_price),
    )
@dataclass(frozen=True)
class PortfolioSkuInput:
    sku: str
    name: str
    selling_price: Decimal
    unit_variable_cost: Decimal
    fixed_cost: Decimal
    max_demand_units: int
    autonomous_zone: str  # Hasil dari Monte Carlo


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


def optimize_production_portfolio(
    items: List[PortfolioSkuInput],
    working_capital_budget: Decimal,
) -> PortfolioOptimizationResult:
    """
    Mengoptimalkan alokasi unit produksi lintas SKU di bawah batas anggaran modal kerja
    dengan mematuhi pagar pembatas Bounded Autonomy (SKU zona RED ditahan).
    """
    remaining_budget = working_capital_budget
    allocations_map: dict[str, PortfolioAllocationItem] = {}

    # Urutkan kandidat berdasarkan efisiensi Contribution Margin per Rp biaya variabel
    eligible_items: List[tuple[float, PortfolioSkuInput]] = []
    for item in items:
        cm_unit = item.selling_price - item.unit_variable_cost
        if "RED" in item.autonomous_zone or cm_unit <= 0 or item.unit_variable_cost <= 0:
            net_loss = -item.fixed_cost
            allocations_map[item.sku] = PortfolioAllocationItem(
                sku=item.sku,
                name=item.name,
                allocated_units=0,
                max_demand_units=item.max_demand_units,
                working_capital_used=Decimal("0.00"),
                expected_net_profit=_to_idr(float(net_loss)),
                decision_note="DITAHAN (Zona RED / Margin Negatif - Cegah Pembakaran Kas)",
            )
        else:
            roi_ratio = float(cm_unit / item.unit_variable_cost)
            eligible_items.append((roi_ratio, item))

    eligible_items.sort(key=lambda x: x[0], reverse=True)

    for roi_ratio, item in eligible_items:
        affordable_units = int(remaining_budget // item.unit_variable_cost)
        allocated = min(item.max_demand_units, max(0, affordable_units))
        capital_used = item.unit_variable_cost * Decimal(allocated)
        remaining_budget -= capital_used

        gross_profit = (item.selling_price - item.unit_variable_cost) * Decimal(allocated)
        net_profit = gross_profit - item.fixed_cost

        note = (
            f"OPTIMAL PENUH ({allocated}/{item.max_demand_units} unit | ROI Modal {roi_ratio*100:.1f}%)"
            if allocated == item.max_demand_units
            else f"DIBATASI ANGGARAN ({allocated}/{item.max_demand_units} unit | ROI Modal {roi_ratio*100:.1f}%)"
        )
        allocations_map[item.sku] = PortfolioAllocationItem(
            sku=item.sku,
            name=item.name,
            allocated_units=allocated,
            max_demand_units=item.max_demand_units,
            working_capital_used=_to_idr(float(capital_used)),
            expected_net_profit=_to_idr(float(net_profit)),
            decision_note=note,
        )

    ordered_allocations = [allocations_map[i.sku] for i in items]
    total_profit = sum((a.expected_net_profit for a in ordered_allocations), Decimal("0.00"))
    budget_used = working_capital_budget - remaining_budget

    return PortfolioOptimizationResult(
        budget_limit=_to_idr(float(working_capital_budget)),
        budget_used=_to_idr(float(budget_used)),
        budget_remaining=_to_idr(float(remaining_budget)),
        total_net_profit=_to_idr(float(total_profit)),
        allocations=ordered_allocations,
    )
