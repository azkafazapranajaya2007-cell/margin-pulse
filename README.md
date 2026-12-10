# Margin-Pulse — Autonomous Unit Economics & Margin Simulator (v2.0)

[![Architecture diagram](https://gitdiagram.com/diagram-badge.svg)](https://gitdiagram.com/azkafazapranajaya2007-cell/margin-pulse?utm_source=readme&utm_medium=badge)

**Margin-Pulse** is a unit economics analytics engine, stochastic risk simulator, and autonomous production portfolio optimizer built purely with the **Python 3 Standard Library** and **SQLite** (*zero external dependencies*).

Designed to support data-driven pricing strategies, variable cost (COGS) evaluations, Break-Even Point (BEP) modeling, **Monte Carlo Profit-at-Risk (PaR)** financial risk profiling, and multi-SKU working capital allocation under **Bounded Autonomy** guardrails.

---

## System Architecture

[![Architecture diagram of azkafazapranajaya2007-cell/margin-pulse](https://gitdiagram.com/azkafazapranajaya2007-cell/margin-pulse/diagram.png)](https://gitdiagram.com/azkafazapranajaya2007-cell/margin-pulse?utm_source=readme&utm_medium=picture)

---

## Key Features

1. **Multi-SKU Scenario Simulation (`--export-csv`)**
   Computes *Effective Price*, *Unit Variable Cost*, *Contribution Margin* (IDR & %), *Gross Profit*, *Net Operating Profit*, and *Break-Even Point (BEP)* across predefined scenarios (`conservative`, `base`, `optimistic`).
2. **Target Profit & Margin Floor Solver (`--target-profit`)**
   Performs reverse unit economics calculations to determine the minimum sales volume required to hit a monthly net profit target, minimum viable selling prices (*Break-Even Price Floor* & *Target Price Floor*), and *Margin of Safety (MoS%)*.
3. **2D Price-vs-Cost Sensitivity Matrix (`--sensitivity`)**
   Renders a two-dimensional sensitivity matrix mapping the simultaneous impact of selling price variations (-10% to +10%) and variable cost fluctuations (-5% to +15%) on monthly net operating profit per SKU.
4. **Autonomous Monte Carlo Profit-at-Risk & Bounded Autonomy (`--autopilot`)**
   Executes 10,000 stochastic simulations modeling price volatility, raw material cost fluctuations, and demand uncertainty to derive *Mean/Median Profit*, *95% Value-at-Risk (VaR 95%)*, and loss probability—automatically classifying each SKU into bounded autonomous control zones:
   * `GREEN [AUTO_EXECUTE]`: Healthy margins; full production capacity and standard promotional discounts authorized.
   * `YELLOW [AUTO_GUARDRAIL]`: Moderate downside risk; promotional discounts blocked and safe price floor enforced.
   * `RED [APPROVAL_GATE]`: Critical loss probability; inventory expansion halted and human-in-the-loop re-pricing approval triggered.
5. **Multi-Constraint Portfolio Optimizer (`--optimize-budget`)**
   Optimizes production unit allocation across multiple SKUs under a constrained working capital budget based on *Return on Working Capital*, strictly respecting Bounded Autonomy gates by blocking capital allocation to `RED`-zoned SKUs.
6. **Financial Precision & Relational Persistence**
   Uses `decimal.Decimal` with accounting-grade rounding (`ROUND_HALF_UP`) and relational SQLite storage automatically seeded from structured CSV files.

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
    │   └── cli.py                  # Command-line interface (CLI) and CSV report exporter
    ├── tests/
    │   ├── __init__.py
    │   ├── test_engine.py          # Automated unit test suite for the deterministic engine
    │   └── test_autonomous.py      # Automated unit test suite for Monte Carlo PaR & portfolio optimizer
    └── data/
        ├── samples/
        │   ├── products.csv        # Product master data, selling prices, fixed costs, and planned monthly volumes
        │   ├── cost_components.csv # Granular unit variable cost components per SKU
        │   └── scenarios.csv       # Price, cost, and volume delta parameters per scenario
        └── exports/                # Output directory for exported simulation and matrix CSV reports

---

## Usage Guide

Ensure **Python 3.10+** is installed on your system (no third-party packages required).

### 1. Run Standard Scenario Simulation

    python -m src.cli

To export simulation results to `data/exports/simulation_results.csv`:

    python -m src.cli --export-csv

### 2. Target Profit & Price Floor Analysis

Calculate minimum unit sales and price floors needed to achieve a specific monthly net profit target (e.g., IDR 5,000,000):

    python -m src.cli --target-profit 5000000

### 3. 2D Price vs. Variable Cost (COGS) Sensitivity Matrix

Display the price-and-cost sensitivity matrix for a specific SKU (e.g., `SKU-001`):

    python -m src.cli --sensitivity SKU-001

Add `--export-csv` to save the matrix to `data/exports/sensitivity_sku-001.csv`:

    python -m src.cli --sensitivity SKU-001 --export-csv

### 4. Autonomous Monte Carlo Profit-at-Risk (`--autopilot`)

Run 10,000 stochastic risk simulations and Bounded Autonomy evaluations across all SKUs (or filter with `--sku SKU-001`):

    python -m src.cli --autopilot --cost-vol 0.08 --iterations 10000

### 5. Multi-Constraint Portfolio Optimizer (`--optimize-budget`)

Determine optimal production allocation under a fixed working capital budget (e.g., IDR 5,000,000):

    python -m src.cli --optimize-budget 5000000

### 6. Run Automated Unit Tests

    python -m unittest discover -s tests -v

---

## Sample Analytics Output

### Deterministic Simulation Output

    SKU      Skenario        CM/Unit     CM%      Laba/Bln    BEP
    --------------------------------------------------------------
    SKU-001  conservative      5,340  31.23%    -2,455,500    885
    SKU-001  base              7,500  41.67%      -750,000    600
    SKU-001  optimistic        8,925  47.22%     1,080,000    479
    SKU-002  conservative     15,640  50.39%     1,776,600    202
    SKU-002  base             18,000  56.25%     3,300,000    167
    SKU-002  optimistic       21,680  62.73%     6,485,000    139

### Autonomous Portfolio Optimizer Output (`--optimize-budget 5000000`)

    AUTONOMOUS PORTFOLIO OPTIMIZER | Anggaran Modal Kerja: Rp 5,000,000
    ================================================================================================
    [SKU-001] Kopi Susu Gula Aren 250ml
      Alokasi Produksi : 0 / 500 unit
      Modal Terpakai   : Rp            0 | Laba Bersih Proyeksi : Rp   -4,500,000
      Keputusan Mesin  : DITAHAN (Zona RED / Margin Negatif - Cegah Pembakaran Kas)
    ------------------------------------------------------------------------------------------------
    [SKU-002] Tepung Kulit Kentang Gluten-Free 500g
      Alokasi Produksi : 350 / 350 unit
      Modal Terpakai   : Rp    4,900,000 | Laba Bersih Proyeksi : Rp    3,300,000
      Keputusan Mesin  : OPTIMAL PENUH (350/350 unit | ROI Modal 128.6%)
    ------------------------------------------------------------------------------------------------
    Total Modal Terpakai : Rp 4,900,000 (Sisa Kas: Rp 100,000)
    Total Laba Portofolio: Rp -1,200,000 / bulan

---

## ERP Architecture & Integration

The `products` and `cost_components` tables include `source_ref`, `source_module`, and `source_id` metadata columns designed for cross-module integration with procurement systems (such as `procure-match`) and cashflow ledgers (`finflow-ledger`), enabling actual unit costs from Purchase Orders or Vendor Invoices to be synchronized directly into margin simulations and autonomous risk evaluations.

---

## License

Released for educational purposes, information systems engineering research, and enterprise software development portfolios.
