PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS products (
    sku_code TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    selling_price_idr INTEGER NOT NULL CHECK (selling_price_idr > 0),
    fixed_cost_monthly_idr INTEGER NOT NULL CHECK (fixed_cost_monthly_idr >= 0),
    planned_units_monthly INTEGER NOT NULL CHECK (planned_units_monthly > 0),
    source_ref TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS cost_components (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sku_code TEXT NOT NULL,
    component_name TEXT NOT NULL,
    cost_type TEXT NOT NULL CHECK (cost_type IN ('material', 'packaging', 'direct_labor', 'channel_fee')),
    unit_cost_idr INTEGER NOT NULL CHECK (unit_cost_idr >= 0),
    source_module TEXT DEFAULT 'manual',
    source_id TEXT DEFAULT '',
    FOREIGN KEY (sku_code) REFERENCES products(sku_code) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS scenarios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sku_code TEXT NOT NULL,
    scenario_name TEXT NOT NULL CHECK (scenario_name IN ('conservative', 'base', 'optimistic')),
    price_delta_pct REAL NOT NULL DEFAULT 0.0,
    variable_cost_delta_pct REAL NOT NULL DEFAULT 0.0,
    volume_delta_pct REAL NOT NULL DEFAULT 0.0,
    UNIQUE(sku_code, scenario_name),
    FOREIGN KEY (sku_code) REFERENCES products(sku_code) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS simulation_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sku_code TEXT NOT NULL,
    scenario_name TEXT NOT NULL,
    effective_price_idr NUMERIC NOT NULL,
    unit_variable_cost_idr NUMERIC NOT NULL,
    contribution_margin_idr NUMERIC NOT NULL,
    contribution_margin_pct NUMERIC NOT NULL,
    gross_profit_monthly_idr NUMERIC NOT NULL,
    net_operating_profit_idr NUMERIC NOT NULL,
    break_even_units INTEGER,
    simulated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (sku_code) REFERENCES products(sku_code) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS autonomous_actions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sku_code TEXT NOT NULL,
    autonomous_zone TEXT NOT NULL,
    action_type TEXT NOT NULL,
    execution_status TEXT NOT NULL,
    old_price_idr INTEGER NOT NULL,
    proposed_price_idr INTEGER NOT NULL,
    applied_price_idr INTEGER NOT NULL,
    rationale TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (sku_code) REFERENCES products(sku_code) ON DELETE CASCADE
);
