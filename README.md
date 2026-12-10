# Margin-Pulse — Autonomous Unit Economics & Closed-Loop ERP Engine (v3.0)

[![Architecture diagram](https://gitdiagram.com/diagram-badge.svg)](https://gitdiagram.com/azkafazapranajaya2007-cell/margin-pulse?utm_source=readme&utm_medium=badge)

**Margin-Pulse** is a self-healing unit economics analytics engine, stochastic risk simulator, autonomous portfolio optimizer, and bidirectional closed-loop ERP orchestrator built purely with the **Python 3 Standard Library** and **SQLite** (*zero external dependencies*).

Designed to bridge procurement verification (`procure-match`) and cashflow ledger management (`finflow-ledger`), it features empirical volatility calibration, real-time liquidity feedback, bounded auto-repricing guardrails, and an event-driven watchdog daemon.

---

## System Architecture

[![Architecture diagram of azkafazapranajaya2007-cell/margin-pulse](https://gitdiagram.com/azkafazapranajaya2007-cell/margin-pulse/diagram.png)](https://gitdiagram.com/azkafazapranajaya2007-cell/margin-pulse?utm_source=readme&utm_medium=picture)

---

## Core Capabilities

1. **Deterministic Unit Economics, Target Solver, & 2D Sensitivity Matrix**
   Computes contribution margins, BEP volumes, target profit price floors, Margin of Safety (`MoS%`), and 2D price-vs-COGS matrices using accounting-grade `Decimal` arithmetic (`ROUND_HALF_UP`).
2. **Monte Carlo Profit-at-Risk & Adaptive Volatility Calibration**
   Calibrates cost volatility automatically from empirical supplier price variances (`price_variance_pct`) in `procure-match`, then executes 10,000 stochastic simulations to derive `VaR 95%`, loss probability, and safe minimum price floors.
3. **Self-Healing Guardrails & Human-in-the-Loop Approval Queue (`--self-heal`)**
   * `GREEN [AUTO_EXECUTE]`: Authorizes full production capacity and normal pricing.
   * `YELLOW [AUTO_GUARDRAIL]`: Automatically adjusts selling price toward the safe floor within a strict `+8%` guardrail cap (`AUTO_EXECUTED`) and logs the action in `autonomous_actions`.
   * `RED [APPROVAL_GATE]`: Halts stock expansion, freezes price changes, and queues an escalation ticket (`PENDING_APPROVAL`) for management sign-off.
4. **Bidirectional Closed-Loop ERP Pipeline (`--closed-loop`)**
   * **Upstream (`procure-match` $\rightarrow$ `margin-pulse`):** Synchronizes verified unit costs from 3-way matched invoices (`audit_results`) and POs.
   * **Liquidity Feedback (`finflow-ledger` $\rightarrow$ `margin-pulse`):** Reads real net cashflow and bucket rules from `finflow_db.json` to authorize working capital limits automatically without manual budget inputs.
   * **Downstream (`margin-pulse` $\rightarrow$ `finflow-ledger`):** Posts approved working capital commitments (`ALLOCATION`) and positive net profit forecasts (`INCOME`) idempotently.
5. **Event-Driven Watchdog Daemon (`--watch`)**
   Continuously monitors file fingerprints across `procure_match.db` and `finflow_db.json`, triggering full closed-loop re-optimization whenever upstream procurement or downstream cashflow states change.

---

## Usage Guide

```bash
# 1. Standard scenario simulation & CSV export
python -m src.cli --export-csv

# 2. Target profit & price floor solver (e.g., IDR 5,000,000/month)
python -m src.cli --target-profit 5000000

# 3. 2D price vs. COGS sensitivity matrix
python -m src.cli --sensitivity SKU-001 --export-csv

# 4. Autonomous Monte Carlo PaR with Self-Healing Guardrails
python -m src.cli --autopilot --self-heal

# 5. Bidirectional Closed-Loop ERP Pipeline (auto-calibrated volatility & dynamic liquidity budget)
python -m src.cli --closed-loop

# 6. Event-Driven Watchdog Daemon (continuous autonomous monitoring)
python -m src.cli --watch

# 7. Run all automated unit tests
python -m unittest discover -s tests -v
```

---

## License

Released for educational purposes, information systems engineering research, and enterprise software development portfolios.
