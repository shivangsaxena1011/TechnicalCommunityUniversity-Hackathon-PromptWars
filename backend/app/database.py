"""SQLite database connection, transaction helpers, and 14+ entity schema initialization."""

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 5000;

CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    password_salt TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('REGIONAL_ADMIN','LOGISTICS_OPERATOR','PHARMACY_OFFICER','AUDITOR','SYSTEM')),
    facility_id TEXT,
    is_active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    role TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    revoked_at TEXT
);

CREATE TABLE IF NOT EXISTS localization_config (
    id INTEGER PRIMARY KEY CHECK(id = 1),
    currency_code TEXT NOT NULL DEFAULT 'INR',
    currency_symbol TEXT NOT NULL DEFAULT '₹',
    date_format TEXT NOT NULL DEFAULT 'YYYY-MM-DD'
);

CREATE TABLE IF NOT EXISTS suppliers (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    base_lead_time_days INTEGER NOT NULL CHECK(base_lead_time_days >= 1),
    reliability_score REAL NOT NULL DEFAULT 0.95,
    min_order_quanta INTEGER NOT NULL DEFAULT 10 CHECK(min_order_quanta >= 1)
);

CREATE TABLE IF NOT EXISTS facilities (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    facility_type TEXT NOT NULL,
    latitude REAL NOT NULL,
    longitude REAL NOT NULL,
    timezone TEXT NOT NULL DEFAULT 'Asia/Kolkata',
    has_cold_chain INTEGER NOT NULL DEFAULT 1,
    safety_stock_days INTEGER NOT NULL DEFAULT 5,
    is_active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS facility_storage_capacities (
    id TEXT PRIMARY KEY,
    facility_id TEXT NOT NULL REFERENCES facilities(id),
    storage_class TEXT NOT NULL CHECK(storage_class IN ('AMBIENT','COLD_CHAIN','CONTROLLED')),
    max_capacity_ml INTEGER NOT NULL CHECK(max_capacity_ml > 0),
    used_vol_ml INTEGER NOT NULL DEFAULT 0 CHECK(used_vol_ml >= 0),
    quarantine_used_vol_ml INTEGER NOT NULL DEFAULT 0 CHECK(quarantine_used_vol_ml >= 0),
    quarantine_shares_main_capacity INTEGER NOT NULL DEFAULT 1,
    quarantine_max_capacity_ml INTEGER NOT NULL DEFAULT 0 CHECK(quarantine_max_capacity_ml >= 0),
    approved_reserved_vol_ml INTEGER NOT NULL DEFAULT 0 CHECK(approved_reserved_vol_ml >= 0),
    in_transit_reserved_vol_ml INTEGER NOT NULL DEFAULT 0 CHECK(in_transit_reserved_vol_ml >= 0),
    donor_approved_return_reserved_vol_ml INTEGER NOT NULL DEFAULT 0 CHECK(donor_approved_return_reserved_vol_ml >= 0),
    donor_in_transit_return_reserved_vol_ml INTEGER NOT NULL DEFAULT 0 CHECK(donor_in_transit_return_reserved_vol_ml >= 0),
    quarantine_contingency_reserved_vol_ml INTEGER NOT NULL DEFAULT 0 CHECK(quarantine_contingency_reserved_vol_ml >= 0),
    UNIQUE(facility_id, storage_class)
);

CREATE TABLE IF NOT EXISTS medicines (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    unit_cost_inr REAL NOT NULL CHECK(unit_cost_inr >= 0),
    storage_requirement TEXT NOT NULL CHECK(storage_requirement IN ('AMBIENT','COLD_CHAIN','CONTROLLED')),
    granularity_type TEXT NOT NULL CHECK(granularity_type IN ('INDIVISIBLE','DIVISIBLE')),
    medicine_quantum TEXT NOT NULL DEFAULT '1',
    quantity_unit TEXT NOT NULL DEFAULT 'vials',
    pack_size_quanta INTEGER NOT NULL DEFAULT 1 CHECK(pack_size_quanta >= 1),
    min_usable_shelf_life_days INTEGER NOT NULL DEFAULT 7,
    clinical_criticality_weight REAL NOT NULL DEFAULT 1.0,
    primary_supplier_id TEXT NOT NULL REFERENCES suppliers(id)
);

CREATE TABLE IF NOT EXISTS storage_conversion_configs (
    id TEXT PRIMARY KEY,
    medicine_id TEXT NOT NULL REFERENCES medicines(id),
    packaging_config_id TEXT NOT NULL,
    storage_class TEXT NOT NULL CHECK(storage_class IN ('AMBIENT','COLD_CHAIN','CONTROLLED')),
    version INTEGER NOT NULL DEFAULT 1,
    medicine_quantum TEXT NOT NULL,
    storage_volume_per_quantum_ml INTEGER NOT NULL CHECK(storage_volume_per_quantum_ml > 0),
    effective_from TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    UNIQUE(medicine_id, packaging_config_id, storage_class, version)
);

CREATE TABLE IF NOT EXISTS inventory_batches (
    id TEXT PRIMARY KEY,
    facility_id TEXT NOT NULL REFERENCES facilities(id),
    medicine_id TEXT NOT NULL REFERENCES medicines(id),
    parent_batch_id TEXT REFERENCES inventory_batches(id),
    storage_class TEXT NOT NULL CHECK(storage_class IN ('AMBIENT','COLD_CHAIN','CONTROLLED')),
    conversion_config_id TEXT NOT NULL REFERENCES storage_conversion_configs(id),
    conversion_version INTEGER NOT NULL,
    storage_volume_per_quantum_ml INTEGER NOT NULL CHECK(storage_volume_per_quantum_ml > 0),
    on_hand_quanta INTEGER NOT NULL CHECK(on_hand_quanta >= 0),
    reserved_outbound_quanta INTEGER NOT NULL DEFAULT 0 CHECK(reserved_outbound_quanta >= 0),
    return_approved_stock_quanta INTEGER NOT NULL DEFAULT 0 CHECK(return_approved_stock_quanta >= 0),
    manufacturing_date TEXT NOT NULL,
    expiry_date TEXT NOT NULL,
    batch_status TEXT NOT NULL CHECK(batch_status IN ('ACTIVE','NEAR_EXPIRY','EXPIRED','DEPLETED')),
    CHECK(reserved_outbound_quanta + return_approved_stock_quanta <= on_hand_quanta)
);

CREATE TABLE IF NOT EXISTS consumption_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    facility_id TEXT NOT NULL REFERENCES facilities(id),
    medicine_id TEXT NOT NULL REFERENCES medicines(id),
    date TEXT NOT NULL,
    quantity_consumed REAL NOT NULL CHECK(quantity_consumed >= 0),
    stockout_censor_type TEXT NOT NULL DEFAULT 'NONE' CHECK(stockout_censor_type IN ('NONE','FULL_STOCKOUT','PARTIAL_STOCKOUT')),
    is_simulated_spike INTEGER NOT NULL DEFAULT 0,
    UNIQUE(facility_id, medicine_id, date)
);

CREATE TABLE IF NOT EXISTS transportation_routes (
    id TEXT PRIMARY KEY,
    origin_facility_id TEXT NOT NULL REFERENCES facilities(id),
    destination_facility_id TEXT NOT NULL REFERENCES facilities(id),
    distance_km REAL NOT NULL,
    transit_time_days INTEGER NOT NULL CHECK(transit_time_days >= 1),
    cost_per_quantum_inr REAL NOT NULL,
    fixed_dispatch_cost_inr REAL NOT NULL,
    handling_cost_per_quantum_inr REAL NOT NULL DEFAULT 0.0,
    max_capacity_quanta INTEGER NOT NULL,
    supports_cold_chain INTEGER NOT NULL DEFAULT 1,
    is_available INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS purchase_orders (
    id TEXT PRIMARY KEY,
    facility_id TEXT NOT NULL REFERENCES facilities(id),
    medicine_id TEXT NOT NULL REFERENCES medicines(id),
    supplier_id TEXT NOT NULL REFERENCES suppliers(id),
    quantity_quanta INTEGER NOT NULL CHECK(quantity_quanta >= 0),
    estimated_cost_inr REAL NOT NULL,
    order_date TEXT NOT NULL,
    expected_delivery_date TEXT NOT NULL,
    expiry_date TEXT NOT NULL,
    priority TEXT NOT NULL CHECK(priority IN ('IMMEDIATE','PLANNED','REDISTRIBUTION_FIRST','NONE')),
    status TEXT NOT NULL CHECK(status IN ('RECOMMENDED','CONFIRMED','DELAYED','DELIVERED'))
);

CREATE TABLE IF NOT EXISTS transfer_proposals (
    id TEXT PRIMARY KEY,
    root_shipment_id TEXT NOT NULL,
    parent_transfer_id TEXT REFERENCES transfer_proposals(id),
    redirect_child_leg_id TEXT REFERENCES transfer_proposals(id),
    handoff_event_id TEXT,
    medicine_id TEXT NOT NULL REFERENCES medicines(id),
    donor_facility_id TEXT NOT NULL REFERENCES facilities(id),
    recipient_facility_id TEXT NOT NULL REFERENCES facilities(id),
    storage_class TEXT NOT NULL CHECK(storage_class IN ('AMBIENT','COLD_CHAIN','CONTROLLED')),
    proposed_quanta INTEGER NOT NULL CHECK(proposed_quanta > 0),
    dispatched_quanta INTEGER NOT NULL DEFAULT 0 CHECK(dispatched_quanta >= 0),
    received_good_quanta INTEGER NOT NULL DEFAULT 0 CHECK(received_good_quanta >= 0),
    in_transit_to_recipient_quanta INTEGER NOT NULL DEFAULT 0 CHECK(in_transit_to_recipient_quanta >= 0),
    in_transit_return_quanta INTEGER NOT NULL DEFAULT 0 CHECK(in_transit_return_quanta >= 0),
    returned_accepted_quanta INTEGER NOT NULL DEFAULT 0 CHECK(returned_accepted_quanta >= 0),
    returned_rejected_quanta INTEGER NOT NULL DEFAULT 0 CHECK(returned_rejected_quanta >= 0),
    confirmed_lost_quanta INTEGER NOT NULL DEFAULT 0 CHECK(confirmed_lost_quanta >= 0),
    cancelled_quanta INTEGER NOT NULL DEFAULT 0 CHECK(cancelled_quanta >= 0),
    unresolved_discrepancy_quanta INTEGER NOT NULL DEFAULT 0 CHECK(unresolved_discrepancy_quanta >= 0),
    discrepancy_may_still_arrive INTEGER NOT NULL DEFAULT 0,
    cancellation_mode TEXT NOT NULL DEFAULT 'NONE' CHECK(cancellation_mode IN ('NONE','PRE_DISPATCH_CANCEL','REDIRECTED')),
    expiry_excess_quanta INTEGER NOT NULL DEFAULT 0,
    surplus_quanta INTEGER NOT NULL DEFAULT 0,
    transit_time_days INTEGER NOT NULL,
    transport_cost_inr REAL NOT NULL DEFAULT 0.0,
    handling_cost_inr REAL NOT NULL DEFAULT 0.0,
    planned_collection_date TEXT,
    latest_permissible_collection_date TEXT,
    expected_arrival_date TEXT,
    status TEXT NOT NULL CHECK(status IN (
        'PENDING','APPROVED','IN_TRANSIT','PARTIAL_RECEIVED','RECEIVED',
        'RETURN_APPROVED','IN_RETURN_TRANSIT','FAILED','REJECTED','CANCELLED','RECONCILED'
    )),
    solver_status TEXT NOT NULL DEFAULT 'LEXICOGRAPHIC_OPTIMAL',
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(parent_transfer_id, handoff_event_id)
);

CREATE TABLE IF NOT EXISTS transfer_batch_allocations (
    id TEXT PRIMARY KEY,
    transfer_id TEXT NOT NULL REFERENCES transfer_proposals(id),
    batch_id TEXT NOT NULL REFERENCES inventory_batches(id),
    allocated_quanta INTEGER NOT NULL CHECK(allocated_quanta > 0),
    return_approved_quanta INTEGER NOT NULL DEFAULT 0 CHECK(return_approved_quanta >= 0),
    conversion_config_id TEXT NOT NULL,
    conversion_version INTEGER NOT NULL,
    storage_volume_per_quantum_ml INTEGER NOT NULL CHECK(storage_volume_per_quantum_ml > 0),
    dest_conversion_config_id TEXT,
    dest_storage_volume_per_quantum_ml INTEGER,
    expiry_date TEXT NOT NULL,
    latest_permissible_collection_date TEXT
);

CREATE TABLE IF NOT EXISTS quarantine_records (
    id TEXT PRIMARY KEY,
    facility_id TEXT NOT NULL REFERENCES facilities(id),
    medicine_id TEXT NOT NULL REFERENCES medicines(id),
    storage_class TEXT NOT NULL CHECK(storage_class IN ('AMBIENT','COLD_CHAIN','CONTROLLED')),
    source_batch_id TEXT NOT NULL REFERENCES inventory_batches(id),
    source_transfer_id TEXT REFERENCES transfer_proposals(id),
    conversion_config_id TEXT NOT NULL,
    conversion_version INTEGER NOT NULL,
    storage_volume_per_quantum_ml INTEGER NOT NULL CHECK(storage_volume_per_quantum_ml > 0),
    reason TEXT NOT NULL,
    initial_quanta INTEGER NOT NULL CHECK(initial_quanta > 0),
    disposed_quanta INTEGER NOT NULL DEFAULT 0 CHECK(disposed_quanta >= 0),
    remaining_quanta INTEGER NOT NULL CHECK(remaining_quanta >= 0),
    status TEXT NOT NULL CHECK(status IN ('AWAITING_DISPOSAL','PARTIALLY_DISPOSED','DISPOSED')),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS quarantine_holds (
    id TEXT PRIMARY KEY,
    facility_id TEXT NOT NULL REFERENCES facilities(id),
    medicine_id TEXT NOT NULL REFERENCES medicines(id),
    storage_class TEXT NOT NULL,
    source_transfer_id TEXT NOT NULL REFERENCES transfer_proposals(id),
    source_batch_id TEXT NOT NULL,
    held_quanta INTEGER NOT NULL CHECK(held_quanta > 0),
    volume_ml INTEGER NOT NULL CHECK(volume_ml > 0),
    status TEXT NOT NULL CHECK(status IN ('AWAITING_QUARANTINE_SPACE','ADMITTED')),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS disposal_approvals (
    approval_id TEXT PRIMARY KEY,
    quarantine_record_id TEXT NOT NULL REFERENCES quarantine_records(id),
    approved_quanta INTEGER NOT NULL CHECK(approved_quanta > 0),
    remaining_approved_quanta INTEGER NOT NULL CHECK(remaining_approved_quanta >= 0),
    disposal_reason TEXT NOT NULL CHECK(disposal_reason IN ('QC_REJECTED_RETURN','EXPIRED_STOCK','DAMAGED_IN_TRANSIT')),
    disposal_method TEXT NOT NULL CHECK(disposal_method IN ('INCINERATION','AUTOCLAVE','LICENSED_VENDOR_DESTRUCTION')),
    facility_id TEXT NOT NULL REFERENCES facilities(id),
    storage_class TEXT NOT NULL,
    authorizer_actor_id TEXT NOT NULL REFERENCES users(id),
    authorizer_role TEXT NOT NULL,
    permitted_executor_id TEXT REFERENCES users(id),
    permitted_executor_role TEXT NOT NULL CHECK(permitted_executor_role IN ('LOGISTICS_OPERATOR','PHARMACY_OFFICER')),
    approved_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('ACTIVE','PARTIALLY_EXECUTED','CONSUMED','REVOKED','EXPIRED')),
    revoked_by_id TEXT,
    revoked_at TEXT,
    revocation_reason TEXT
);

CREATE TABLE IF NOT EXISTS disposal_events (
    event_id TEXT PRIMARY KEY,
    approval_id TEXT NOT NULL REFERENCES disposal_approvals(approval_id),
    quarantine_record_id TEXT NOT NULL REFERENCES quarantine_records(id),
    source_batch_id TEXT NOT NULL,
    source_transfer_id TEXT,
    disposed_quanta INTEGER NOT NULL CHECK(disposed_quanta > 0),
    authorized_actor_id TEXT NOT NULL,
    authorized_actor_role TEXT NOT NULL,
    executed_by_actor_id TEXT NOT NULL,
    disposal_reason TEXT NOT NULL,
    disposal_method TEXT NOT NULL,
    disposal_certificate_ref TEXT NOT NULL,
    event_timestamp TEXT NOT NULL,
    facility_id TEXT NOT NULL,
    storage_class TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS handoff_events (
    handoff_event_id TEXT PRIMARY KEY,
    parent_transfer_id TEXT NOT NULL REFERENCES transfer_proposals(id),
    child_transfer_id TEXT NOT NULL REFERENCES transfer_proposals(id),
    payload_sha256 TEXT NOT NULL,
    response_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS idempotency_events (
    event_id TEXT PRIMARY KEY,
    operation_type TEXT NOT NULL,
    payload_sha256 TEXT NOT NULL,
    response_json TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS simulation_events (
    id TEXT PRIMARY KEY,
    event_type TEXT NOT NULL,
    target_id TEXT,
    parameters_json TEXT NOT NULL,
    applied_at TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS forecast_results (
    id TEXT PRIMARY KEY,
    facility_id TEXT NOT NULL,
    medicine_id TEXT NOT NULL,
    selected_model TEXT NOT NULL,
    demand_pattern TEXT NOT NULL,
    predicted_daily_demand REAL NOT NULL,
    residual_std_dev REAL NOT NULL,
    days_remaining REAL NOT NULL,
    estimated_stockout_date TEXT,
    safety_stock_breach_date TEXT,
    stockout_prob_3d REAL NOT NULL,
    stockout_prob_7d REAL NOT NULL,
    stockout_prob_14d REAL NOT NULL,
    risk_class TEXT NOT NULL,
    cv_mae REAL,
    cv_wape REAL,
    cv_bias REAL,
    holdout_mae REAL,
    holdout_wape REAL,
    holdout_bias REAL,
    baseline_wape REAL,
    validation_method TEXT NOT NULL,
    ridge_eligibility TEXT NOT NULL,
    trajectory_json TEXT NOT NULL,
    UNIQUE(facility_id, medicine_id)
);

CREATE TABLE IF NOT EXISTS risk_assessments (
    id TEXT PRIMARY KEY,
    facility_id TEXT NOT NULL,
    medicine_id TEXT NOT NULL,
    overall_score REAL NOT NULL,
    risk_category TEXT NOT NULL,
    days_remaining_score REAL NOT NULL,
    deficit_score REAL NOT NULL,
    lead_time_score REAL NOT NULL,
    volatility_score REAL NOT NULL,
    history_score REAL NOT NULL,
    recommended_action TEXT NOT NULL,
    UNIQUE(facility_id, medicine_id)
);

CREATE TABLE IF NOT EXISTS decision_explanations (
    id TEXT PRIMARY KEY,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    summary TEXT NOT NULL,
    what_happening TEXT NOT NULL,
    why_happening TEXT NOT NULL,
    evidence_json TEXT NOT NULL,
    why_selected TEXT NOT NULL,
    alternatives_rejected_json TEXT NOT NULL,
    expected_impact_json TEXT NOT NULL,
    uncertainty_notes TEXT NOT NULL,
    decision_trace_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id TEXT PRIMARY KEY,
    timestamp TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    actor_role TEXT NOT NULL,
    action_type TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    previous_state TEXT,
    new_state TEXT,
    details_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_batches_fac_med ON inventory_batches(facility_id, medicine_id);
CREATE INDEX IF NOT EXISTS idx_batches_expiry ON inventory_batches(expiry_date);
CREATE INDEX IF NOT EXISTS idx_consumption_fac_med_date ON consumption_history(facility_id, medicine_id, date);
CREATE INDEX IF NOT EXISTS idx_proposals_status ON transfer_proposals(status, created_at);
CREATE INDEX IF NOT EXISTS idx_batch_alloc_transfer ON transfer_batch_allocations(transfer_id);
CREATE INDEX IF NOT EXISTS idx_audit_timestamp ON audit_logs(timestamp DESC);
"""


def get_connection(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, check_same_thread=False, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


def init_db(db_path: str) -> None:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = get_connection(db_path)
    try:
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = NORMAL;")
        conn.executescript(SCHEMA_SQL)
    finally:
        conn.close()


@contextmanager
def immediate_tx(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Execute a serialized BEGIN IMMEDIATE transaction with automatic rollback on error."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
