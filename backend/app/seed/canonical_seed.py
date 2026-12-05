"""Deterministic canonical seeder for MEDISIGHT AI (Facility A/B/C x Medicine X/Y/Z + 60d history)."""

import math
import sqlite3
from datetime import date, timedelta
from typing import Optional

from app.auth import hash_password, utc_now_iso


def seed_database(conn: sqlite3.Connection, ref_date: Optional[date] = None) -> date:
    """Wipe and deterministically seed all master data, canonical batches, routes, and 60d history."""
    today = ref_date or date.today()
    today_iso = today.isoformat()

    # Clear tables in FK-safe order
    for tbl in [
        "audit_logs", "decision_explanations", "risk_assessments", "forecast_results",
        "simulation_events", "idempotency_events", "handoff_events",
        "disposal_events", "disposal_approvals", "quarantine_holds", "quarantine_records",
        "transfer_batch_allocations", "transfer_proposals", "purchase_orders",
        "transportation_routes", "consumption_history", "inventory_batches",
        "storage_conversion_configs", "medicines", "facility_storage_capacities",
        "facilities", "suppliers", "localization_config", "sessions", "users",
    ]:
        conn.execute(f"DELETE FROM {tbl}")

    conn.execute(
        "INSERT INTO localization_config (id, currency_code, currency_symbol, date_format) VALUES (1, 'INR', '₹', 'YYYY-MM-DD')"
    )

    # Demo Users (one per RBAC role)
    demo_users = [
        ("USR-ADMIN", "admin_regional", "admin123", "REGIONAL_ADMIN", None),
        ("USR-ADMIN-2", "admin_backup", "admin123", "REGIONAL_ADMIN", None),
        ("USR-LOG-1", "logistics_op", "log123", "LOGISTICS_OPERATOR", None),
        ("USR-PHARM-A", "pharmacist_a", "pharm123", "PHARMACY_OFFICER", "FAC-A"),
        ("USR-AUDITOR", "auditor_1", "audit123", "AUDITOR", None),
        ("USR-SYSTEM", "system_engine", "sys123", "SYSTEM", None),
    ]
    for uid, uname, pwd, role, fac_id in demo_users:
        pw_hash, salt = hash_password(pwd, salt_hex="00112233445566778899aabbccddeeff")
        conn.execute(
            "INSERT INTO users (id, username, password_hash, password_salt, role, facility_id, is_active) VALUES (?, ?, ?, ?, ?, ?, 1)",
            (uid, uname, pw_hash, salt, role, fac_id),
        )

    # Suppliers
    suppliers = [
        ("SUP-1", "MedCore Pharma India", 7, 0.96, 10),
        ("SUP-2", "BioCold Biologics", 10, 0.92, 10),
    ]
    conn.executemany(
        "INSERT INTO suppliers (id, name, base_lead_time_days, reliability_score, min_order_quanta) VALUES (?, ?, ?, ?, ?)",
        suppliers,
    )

    # Facilities (Mumbai - Thane - Pune corridor for realistic Leaflet Digital Twin)
    facilities = [
        ("FAC-A", "Facility A — Metro General Hospital", "District Hospital", 19.0760, 72.8777, "Asia/Kolkata", 1, 5, 1),
        ("FAC-B", "Facility B — Regional Medical Hub", "Regional Hub", 19.2183, 72.9781, "Asia/Kolkata", 1, 5, 1),
        ("FAC-C", "Facility C — Community Health Center", "Primary Health Center", 18.5204, 73.8567, "Asia/Kolkata", 1, 5, 1),
    ]
    conn.executemany(
        "INSERT INTO facilities (id, name, facility_type, latitude, longitude, timezone, has_cold_chain, safety_stock_days, is_active) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        facilities,
    )

    # Facility storage capacities (AMBIENT, COLD_CHAIN, CONTROLLED in mL)
    capacities = []
    for fid in ("FAC-A", "FAC-B", "FAC-C"):
        capacities.extend([
            (f"CAP-{fid}-AMB", fid, "AMBIENT", 500_000, 1, 0),
            (f"CAP-{fid}-COLD", fid, "COLD_CHAIN", 200_000, 1, 0),
            (f"CAP-{fid}-CTRL", fid, "CONTROLLED", 150_000, 1, 0),
        ])
    conn.executemany(
        """
        INSERT INTO facility_storage_capacities
        (id, facility_id, storage_class, max_capacity_ml, quarantine_shares_main_capacity, quarantine_max_capacity_ml)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        capacities,
    )

    # Medicines (X, Y, Z)
    medicines = [
        ("MED-X", "Medicine X (Ceftriaxone 1g Vial)", "Antibiotic", 450.0, "COLD_CHAIN", "INDIVISIBLE", "1", "vials", 5, 7, 2.5, "SUP-1"),
        ("MED-Y", "Medicine Y (Insulin Glargine Pen)", "Endocrine", 820.0, "COLD_CHAIN", "INDIVISIBLE", "1", "pens", 5, 10, 2.2, "SUP-2"),
        ("MED-Z", "Medicine Z (ORS + Zinc Pack)", "Electrolyte", 85.0, "AMBIENT", "INDIVISIBLE", "1", "packs", 10, 14, 1.5, "SUP-1"),
    ]
    conn.executemany(
        """
        INSERT INTO medicines
        (id, name, category, unit_cost_inr, storage_requirement, granularity_type, medicine_quantum, quantity_unit, pack_size_quanta, min_usable_shelf_life_days, clinical_criticality_weight, primary_supplier_id)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        medicines,
    )

    # Versioned storage conversion configs
    conversions = [
        ("CONV-X-COLD-V1", "MED-X", "PKG-VIAL-TRAY", "COLD_CHAIN", 1, "1", 180, (today - timedelta(days=90)).isoformat()),
        ("CONV-X-CTRL-V1", "MED-X", "PKG-VAULT-BIN", "CONTROLLED", 1, "1", 220, (today - timedelta(days=90)).isoformat()),
        ("CONV-Y-COLD-V1", "MED-Y", "PKG-PEN-BOX", "COLD_CHAIN", 1, "1", 150, (today - timedelta(days=90)).isoformat()),
        ("CONV-Z-AMB-V1", "MED-Z", "PKG-CARTON", "AMBIENT", 1, "1", 250, (today - timedelta(days=90)).isoformat()),
    ]
    conn.executemany(
        """
        INSERT INTO storage_conversion_configs
        (id, medicine_id, packaging_config_id, storage_class, version, medicine_quantum, storage_volume_per_quantum_ml, effective_from)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        conversions,
    )

    # Canonical Inventory Batches:
    # Med X: Fac A = 5, Fac B = 100 (B1: 40 exp +18d, B2: 60 exp +120d), Fac C = 20
    # Med Y: Fac A = 80, Fac B = 10, Fac C = 15
    # Med Z: Fac A = 20, Fac B = 15, Fac C = 120
    batches = [
        ("BAT-A-X1", "FAC-A", "MED-X", None, "COLD_CHAIN", "CONV-X-COLD-V1", 1, 180, 5, (today - timedelta(days=30)).isoformat(), (today + timedelta(days=60)).isoformat(), "ACTIVE"),
        ("BAT-B-X1", "FAC-B", "MED-X", None, "COLD_CHAIN", "CONV-X-COLD-V1", 1, 180, 40, (today - timedelta(days=160)).isoformat(), (today + timedelta(days=18)).isoformat(), "NEAR_EXPIRY"),
        ("BAT-B-X2", "FAC-B", "MED-X", None, "COLD_CHAIN", "CONV-X-COLD-V1", 1, 180, 60, (today - timedelta(days=20)).isoformat(), (today + timedelta(days=120)).isoformat(), "ACTIVE"),
        ("BAT-C-X1", "FAC-C", "MED-X", None, "COLD_CHAIN", "CONV-X-COLD-V1", 1, 180, 20, (today - timedelta(days=25)).isoformat(), (today + timedelta(days=75)).isoformat(), "ACTIVE"),

        ("BAT-A-Y1", "FAC-A", "MED-Y", None, "COLD_CHAIN", "CONV-Y-COLD-V1", 1, 150, 80, (today - timedelta(days=15)).isoformat(), (today + timedelta(days=90)).isoformat(), "ACTIVE"),
        ("BAT-B-Y1", "FAC-B", "MED-Y", None, "COLD_CHAIN", "CONV-Y-COLD-V1", 1, 150, 10, (today - timedelta(days=20)).isoformat(), (today + timedelta(days=50)).isoformat(), "ACTIVE"),
        ("BAT-C-Y1", "FAC-C", "MED-Y", None, "COLD_CHAIN", "CONV-Y-COLD-V1", 1, 150, 15, (today - timedelta(days=20)).isoformat(), (today + timedelta(days=55)).isoformat(), "ACTIVE"),

        ("BAT-A-Z1", "FAC-A", "MED-Z", None, "AMBIENT", "CONV-Z-AMB-V1", 1, 250, 20, (today - timedelta(days=30)).isoformat(), (today + timedelta(days=150)).isoformat(), "ACTIVE"),
        ("BAT-B-Z1", "FAC-B", "MED-Z", None, "AMBIENT", "CONV-Z-AMB-V1", 1, 250, 15, (today - timedelta(days=30)).isoformat(), (today + timedelta(days=140)).isoformat(), "ACTIVE"),
        ("BAT-C-Z1", "FAC-C", "MED-Z", None, "AMBIENT", "CONV-Z-AMB-V1", 1, 250, 120, (today - timedelta(days=40)).isoformat(), (today + timedelta(days=22)).isoformat(), "NEAR_EXPIRY"),
    ]
    conn.executemany(
        """
        INSERT INTO inventory_batches
        (id, facility_id, medicine_id, parent_batch_id, storage_class, conversion_config_id, conversion_version, storage_volume_per_quantum_ml, on_hand_quanta, manufacturing_date, expiry_date, batch_status)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        batches,
    )

    # Sync initial used_vol_ml on facility_storage_capacities from batches
    conn.execute(
        """
        UPDATE facility_storage_capacities
        SET used_vol_ml = COALESCE((
            SELECT SUM(on_hand_quanta * storage_volume_per_quantum_ml)
            FROM inventory_batches b
            WHERE b.facility_id = facility_storage_capacities.facility_id
              AND b.storage_class = facility_storage_capacities.storage_class
        ), 0)
        """
    )

    # Transportation Routes (bidirectional)
    routes = [
        ("RTE-B-A", "FAC-B", "FAC-A", 24.5, 1, 18.0, 450.0, 4.0, 120, 1, 1),
        ("RTE-A-B", "FAC-A", "FAC-B", 24.5, 1, 18.0, 450.0, 4.0, 120, 1, 1),
        ("RTE-B-C", "FAC-B", "FAC-C", 158.0, 2, 32.0, 900.0, 6.0, 100, 1, 1),
        ("RTE-C-B", "FAC-C", "FAC-B", 158.0, 2, 32.0, 900.0, 6.0, 100, 1, 1),
        ("RTE-A-C", "FAC-A", "FAC-C", 148.0, 2, 30.0, 850.0, 5.0, 100, 1, 1),
        ("RTE-C-A", "FAC-C", "FAC-A", 148.0, 2, 30.0, 850.0, 5.0, 100, 1, 1),
    ]
    conn.executemany(
        """
        INSERT INTO transportation_routes
        (id, origin_facility_id, destination_facility_id, distance_km, transit_time_days, cost_per_quantum_inr, fixed_dispatch_cost_inr, handling_cost_per_quantum_inr, max_capacity_quanta, supports_cold_chain, is_available)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        routes,
    )

    # 60 days of deterministic consumption history (with realistic weekday/weekend modulation)
    # Target average rates:
    # MED-X: FAC-A ~1.25/d (~4d cover for 5 units), FAC-B ~1.50/d (B1 40u -> 13 expiry-excess), FAC-C ~2.0/d (10d cover)
    # MED-Y: FAC-A ~1.8/d, FAC-B ~2.2/d (~4.5d cover), FAC-C ~1.6/d
    # MED-Z: FAC-A ~2.5/d, FAC-B ~2.0/d, FAC-C ~2.0/d (120u -> expiry exposure on 22d batch)
    base_rates = {
        ("FAC-A", "MED-X"): 1.25,
        ("FAC-B", "MED-X"): 1.50,
        ("FAC-C", "MED-X"): 2.00,
        ("FAC-A", "MED-Y"): 1.80,
        ("FAC-B", "MED-Y"): 2.20,
        ("FAC-C", "MED-Y"): 1.60,
        ("FAC-A", "MED-Z"): 2.50,
        ("FAC-B", "MED-Z"): 2.00,
        ("FAC-C", "MED-Z"): 2.00,
    }
    history_rows = []
    for (fid, mid), rate in base_rates.items():
        for offset in range(60, 0, -1):
            d = today - timedelta(days=offset)
            dow = d.weekday()
            # Deterministic weekday/weekend factor (mean ~1.0)
            factor = 0.85 if dow >= 5 else 1.06
            wave = 1.0 + 0.12 * math.sin((60 - offset) * 0.45 + hash(fid + mid) % 5)
            qty = round(max(0.0, rate * factor * wave), 2)
            history_rows.append((fid, mid, d.isoformat(), qty, "NONE", 0))

    conn.executemany(
        """
        INSERT INTO consumption_history (facility_id, medicine_id, date, quantity_consumed, stockout_censor_type, is_simulated_spike)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        history_rows,
    )

    # Initial audit log
    conn.execute(
        """
        INSERT INTO audit_logs (id, timestamp, actor_id, actor_role, action_type, entity_type, entity_id, previous_state, new_state, details_json)
        VALUES (?, ?, 'USR-SYSTEM', 'SYSTEM', 'SEED_DATABASE', 'SYSTEM', 'CANONICAL', NULL, 'SEEDED', ?)
        """,
        ("AUD-SEED-001", utc_now_iso(), f'{{"ref_date":"{today_iso}","facilities":3,"medicines":3,"history_days":60}}'),
    )
    return today
