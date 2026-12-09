from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
import math
from typing import Iterable, Optional


def _dec(val: int | float | str | Decimal) -> Decimal:
    return Decimal(str(val))


def _money(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _pct(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class ProductInput:
    sku_code: str
    name: str
    selling_price_idr: Decimal
    fixed_cost_monthly_idr: Decimal
    planned_units_monthly: Decimal
    source_ref: str = ""


@dataclass(frozen=True)
class ScenarioInput:
    sku_code: str
    scenario_name: str
    price_delta_pct: Decimal = Decimal("0")
    variable_cost_delta_pct: Decimal = Decimal("0")
    fixed_cost_delta_pct: Decimal = Decimal("0")
    volume_delta_pct: Decimal = Decimal("0")


@dataclass(frozen=True)
class SimulationOutput:
    sku_code: str
    scenario_name: str
    effective_price_idr: Decimal
    unit_variable_cost_idr: Decimal
    contribution_margin_idr: Decimal
    contribution_margin_pct: Decimal
    gross_profit_monthly_idr: Decimal
    net_operating_profit_idr: Decimal
    break_even_units: Optional[int]


@dataclass(frozen=True)
class TargetAnalysisOutput:
    sku_code: str
    target_profit_idr: Decimal
    current_cm_unit_idr: Decimal
    break_even_units: Optional[int]
    required_units_for_target: Optional[int]
    break_even_price_floor_idr: Optional[Decimal]
    target_price_floor_idr: Optional[Decimal]
    margin_of_safety_pct: Optional[Decimal]


def calculate_unit_economics(
    product: ProductInput,
    base_unit_variable_costs: Iterable[int | float | str | Decimal],
    scenario: ScenarioInput,
) -> SimulationOutput:
    hundred = Decimal("100")
    base_vc = sum((_dec(c) for c in base_unit_variable_costs), Decimal("0"))
    if base_vc < 0:
        raise ValueError("Biaya variabel tidak boleh negatif.")

    eff_price = _money(
        max(
            Decimal("0"),
            _dec(product.selling_price_idr) * (Decimal("1") + _dec(scenario.price_delta_pct) / hundred),
        )
    )
    unit_vc = _money(
        max(
            Decimal("0"),
            base_vc * (Decimal("1") + _dec(scenario.variable_cost_delta_pct) / hundred),
        )
    )
    eff_fc = _money(
        max(
            Decimal("0"),
            _dec(product.fixed_cost_monthly_idr) * (Decimal("1") + _dec(scenario.fixed_cost_delta_pct) / hundred),
        )
    )
    eff_units = max(
        Decimal("0"),
        _dec(product.planned_units_monthly) * (Decimal("1") + _dec(scenario.volume_delta_pct) / hundred),
    )

    cm_unit = _money(eff_price - unit_vc)
    cm_pct = _pct((cm_unit / eff_price) * hundred) if eff_price > 0 else Decimal("0.00")
    gp_month = _money(cm_unit * eff_units)
    np_month = _money(gp_month - eff_fc)
    bep_units = math.ceil(eff_fc / cm_unit) if cm_unit > 0 else None

    return SimulationOutput(
        sku_code=product.sku_code,
        scenario_name=scenario.scenario_name,
        effective_price_idr=eff_price,
        unit_variable_cost_idr=unit_vc,
        contribution_margin_idr=cm_unit,
        contribution_margin_pct=cm_pct,
        gross_profit_monthly_idr=gp_month,
        net_operating_profit_idr=np_month,
        break_even_units=bep_units,
    )


def solve_target_economics(
    product: ProductInput,
    base_unit_variable_costs: Iterable[int | float | str | Decimal],
    target_profit_idr: int | float | str | Decimal = Decimal("0"),
) -> TargetAnalysisOutput:
    base_vc = sum((_dec(c) for c in base_unit_variable_costs), Decimal("0"))
    if base_vc < 0:
        raise ValueError("Biaya variabel tidak boleh negatif.")

    price = _dec(product.selling_price_idr)
    fc = _dec(product.fixed_cost_monthly_idr)
    planned_units = _dec(product.planned_units_monthly)
    target = _dec(target_profit_idr)

    cm_unit = _money(price - base_vc)
    bep_units = math.ceil(fc / cm_unit) if cm_unit > 0 else None
    req_units = math.ceil((fc + target) / cm_unit) if cm_unit > 0 and (fc + target) >= 0 else None

    bep_price = _money(base_vc + (fc / planned_units)) if planned_units > 0 else None
    target_price = _money(base_vc + ((fc + target) / planned_units)) if planned_units > 0 else None

    if bep_units is not None and planned_units > 0:
        mos = _pct(((planned_units - Decimal(bep_units)) / planned_units) * Decimal("100"))
    else:
        mos = None

    return TargetAnalysisOutput(
        sku_code=product.sku_code,
        target_profit_idr=_money(target),
        current_cm_unit_idr=cm_unit,
        break_even_units=bep_units,
        required_units_for_target=req_units,
        break_even_price_floor_idr=bep_price,
        target_price_floor_idr=target_price,
        margin_of_safety_pct=mos,
    )


def generate_sensitivity_matrix(
    product: ProductInput,
    base_unit_variable_costs: Iterable[int | float | str | Decimal],
    price_deltas: Iterable[int | float | str | Decimal] = (-10, -5, 0, 5, 10),
    vc_deltas: Iterable[int | float | str | Decimal] = (-5, 0, 5, 10, 15),
) -> tuple[list[Decimal], list[Decimal], list[list[SimulationOutput]]]:
    p_steps = [_dec(p) for p in price_deltas]
    v_steps = [_dec(v) for v in vc_deltas]
    cost_tuple = tuple(_dec(c) for c in base_unit_variable_costs)

    matrix: list[list[SimulationOutput]] = []
    for v_delta in v_steps:
        row: list[SimulationOutput] = []
        for p_delta in p_steps:
            scen = ScenarioInput(
                sku_code=product.sku_code,
                scenario_name=f"P{p_delta:+}%/VC{v_delta:+}%",
                price_delta_pct=p_delta,
                variable_cost_delta_pct=v_delta,
            )
            row.append(calculate_unit_economics(product, cost_tuple, scen))
        matrix.append(row)

    return p_steps, v_steps, matrix
