# Margin-Pulse — Autonomous Unit Economics & Closed-Loop ERP Simulator (v2.2)

[![Architecture diagram](https://gitdiagram.com/diagram-badge.svg)](https://gitdiagram.com/azkafazapranajaya2007-cell/margin-pulse?utm_source=readme&utm_medium=badge)

**Margin-Pulse** is a unit economics analytics engine, stochastic risk simulator, autonomous production portfolio optimizer, and closed-loop ERP connector built purely with the **Python 3 Standard Library** and **SQLite** (*zero external dependencies*).

Designed to bridge procurement verification (`procure-match`) and cashflow ledger management (`finflow-ledger`), it supports data-driven pricing strategies, Break-Even Point (BEP) modeling, **Monte Carlo Profit-at-Risk (PaR)** profiling, and multi-SKU working capital allocation under **Bounded Autonomy** guardrails.

---

## System Architecture

[![Architecture diagram of azkafazapranajaya2007-cell/margin-pulse](https://gitdiagram.com/azkafazapranajaya2007-cell/margin-pulse/diagram.png)](https://gitdiagram.com/azkafazapranajaya2007-cell/margin-pulse?utm_source=readme&utm_medium=picture)

---

## Key Features

1. **Multi-SKU Scenario Simulation (`--export-csv`)**
   Computes *Effective Price*, *Unit Variable Cost*, *Contribution Margin* (IDR & %), *Gross Profit*, *Net Operating Profit*, and *Break-Even Point (BEP)* across predefined scenarios (`conservative`, `base`, `optimistic`).
2. **Target Profit & Margin Floor Solver (`--target-profit`)**
   Performs reverse unit economics calculations to determine minimum unit sales required to hit a monthly net profit target, minimum viable selling prices (*Break-Even Price Floor* & *Target Price Floor*), and *Margin of Safety (MoS%)*.
3. **2D Price-vs-Cost Sensitivity Matrix (`--sensitivity`)**
   Renders a two-dimensional sensitivity matrix mapping the simultaneous impact of selling price variations (-10% to +10%) and variable cost fluctuations (-5% to +15%) on monthly net operating profit per SKU.
4. **Autonomous Monte Carlo Profit-at-Risk & Bounded Autonomy (`--autopilot`)**
   Executes 10,000 stochastic simulations modeling price volatility, raw material cost fluctuations, and demand uncertainty to derive *Mean/Median Profit*, *95% Value-at-Risk (VaR 95%)*, and loss probability—classifying each SKU into bounded control zones (`GREEN [AUTO_EXECUTE]`, `YELLOW [AUTO_GUARDRAIL]`, `RED [APPROVAL_GATE]`).
5. **Multi-Constraint Portfolio Optimizer (`--optimize-budget`)**
   Optimizes production unit allocation across multiple SKUs under a constrained working capital budget based on *Return on Working Capital*, blocking capital allocation to `RED`-zoned SKUs.
6. **Closed-Loop Cross-Repo ERP Connector (`--sync-erp` & `--closed-loop`)**
   * **Upstream (`procure-match` $\rightarrow$ `margin-pulse`):** Reads verified unit prices from 3-way matched invoices (`audit_results`) and Purchase Orders in SQLite (read-only), updates `cost_components`, and triggers immediate Monte Carlo re-evaluation.
   * **Downstream (`margin-pulse` $\rightarrow$ `finflow-ledger`):** Posts approved working capital allocations (`ALLOCATION`) and positive net profit forecasts (`INCOME`) into `finflow_db.json` with idempotency tags (`[MP-CAP:YYYY-MM:SKU]`) to prevent duplicate ledger entries.

---

## Directory Structure

    margin-pulse/
    ├── db/
    │   └── schema.sql              # Relational SQLite schema (products, cost_components, scenarios, results)
    ├── src/
    │   ├── __init__.py
    │   ├── db.py                   # SQLite connection, schema initialization, CSV seeding, and result persistence
    │   ├── engine.py               # Deterministic unit economics, target solver, and sensitivity matrix engine
    │   ├── autonomous.py           # Monte Carlo PaR simulator, Bounded Autonomy policy engine, & portfolio optimizer
    │   ├── erp_connector.py        # Cross-repo ERP connector (procure-match -> margin-pulse -> finflow-ledger)
    │   └── cli.py                  # Command-line interface (CLI) and CSV report exporter
    ├── tests/
    │   ├── __init__.py
    │   ├── test_engine.py          # Unit test suite for deterministic engine
    │   ├── test_autonomous.py      # Unit test suite for Monte Carlo PaR & portfolio optimizer
    │   └── test_erp_connector.py   # Unit test suite for upstream cost sync & idempotent ledger posting
    └── data/
        ├── samples/                # Master product, cost component, and scenario CSV datasets
        └── exports/                # Exported simulation and sensitivity matrix CSV reports

---

## Usage Guide

```bash
# 1. Standard scenario simulation & CSV export
python -m src.cli --export-csv

# 2. Target profit & price floor solver (e.g., IDR 5,000,000/month)
python -m src.cli --target-profit 5000000

# 3. 2D price vs. COGS sensitivity matrix
python -m src.cli --sensitivity SKU-001 --export-csv

# 4. Autonomous Monte Carlo Profit-at-Risk (10,000 iterations)
python -m src.cli --autopilot --cost-vol 0.08 --iterations 10000

# 5. Multi-constraint portfolio optimizer under working capital limit
python -m src.cli --optimize-budget 5000000

# 6. Upstream procurement cost sync + autonomous risk re-evaluation
python -m src.cli --sync-erp

# 7. Full closed-loop ERP pipeline (procure-match -> margin-pulse -> finflow-ledger)
python -m src.cli --closed-loop --budget 5000000

# 8. Run all automated unit tests
python -m unittest discover -s tests -v
```

---

## License

Released for educational purposes, information systems engineering research, and enterprise software development portfolios.
