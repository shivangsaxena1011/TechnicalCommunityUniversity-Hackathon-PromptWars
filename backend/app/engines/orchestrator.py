"""Full intelligence pipeline orchestrator keeping forecasts, FEFO, MILP, risk, procurement, and decisions in sync."""

from __future__ import annotations

import json
import secrets
import sqlite3
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional

from app.auth import utc_now_iso
from app.engines.decision_intel import build_transfer_explanation
from app.engines.expiry import UnifiedLot, analyze_facility_medicine_expiry
from app.engines.forecasting import ForecastOutput, run_forecast_for_pair
from app.engines.impact import ImpactComparisonOutput, compute_impact_comparison
from app.engines.procurement import ProcurementRecommendationOutput, compute_procurement_recommendation
from app.engines.redistribution import (
    FacilityOptProfile,
    OptimizationResult,
    RouteOptProfile,
    optimize_medicine_redistribution,
)
from app.engines.risk_scoring import compute_risk_score


def run_full_pipeline(conn: sqlite3.Connection, ref_date: Optional[date] = None, replace_pending: bool = True) -> Dict[str, Any]:
    """Execute the complete intelligence pipeline from current SQLite state."""
    today = ref_date or date.today()
    today_iso = today.isoformat()

    facilities = [dict(r) for r in conn.execute("SELECT * FROM facilities ORDER BY id").fetchall()]
    medicines = [dict(r) for r in conn.execute("SELECT * FROM medicines ORDER BY id").fetchall()]
    suppliers = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM suppliers").fetchall()}
    routes_raw = [dict(r) for r in conn.execute("SELECT * FROM transportation_routes").fetchall()]
    caps = {
        (r["facility_id"], r["storage_class"]): dict(r)
        for r in conn.execute("SELECT * FROM facility_storage_capacities").fetchall()
    }
    batches_raw = [dict(r) for r in conn.execute("SELECT * FROM inventory_batches").fetchall()]
    pos_raw = [dict(r) for r in conn.execute("SELECT * FROM purchase_orders WHERE status = 'CONFIRMED'").fetchall()]
    transfers_raw = [dict(r) for r in conn.execute("SELECT * FROM transfer_proposals").fetchall()]

    # Clear derived tables
    conn.execute("DELETE FROM forecast_results")
    conn.execute("DELETE FROM risk_assessments")
    conn.execute("DELETE FROM purchase_orders WHERE status = 'RECOMMENDED'")

    if replace_pending:
        pending_ids = [
            r["id"] for r in conn.execute("SELECT id FROM transfer_proposals WHERE status = 'PENDING'").fetchall()
        ]
        if pending_ids:
            placeholders = ",".join("?" * len(pending_ids))
            conn.execute(f"DELETE FROM transfer_batch_allocations WHERE transfer_id IN ({placeholders})", pending_ids)
            conn.execute(f"DELETE FROM decision_explanations WHERE entity_id IN ({placeholders})", pending_ids)
            conn.execute(f"DELETE FROM transfer_proposals WHERE id IN ({placeholders})", pending_ids)

    forecasts: Dict[tuple[str, str], ForecastOutput] = {}
    expiry_reports: Dict[tuple[str, str], List[Any]] = {}
    lots_by_pair: Dict[tuple[str, str], List[UnifiedLot]] = {}
    usable_by_pair: Dict[tuple[str, str], int] = {}

    for f in facilities:
        fid = f["id"]
        for m in medicines:
            mid = m["id"]
            # Usable on-hand ATP quanta (excluding expired, reserved_outbound, return_approved)
            pair_batches = [
                b for b in batches_raw
                if b["facility_id"] == fid and b["medicine_id"] == mid and b["batch_status"] != "EXPIRED"
            ]
            usable_q = 0
            pair_lots: List[UnifiedLot] = []
            for b in pair_batches:
                exp_d = date.fromisoformat(b["expiry_date"])
                days_left = (exp_d - today).days
                atp = max(0, b["on_hand_quanta"] - b["reserved_outbound_quanta"] - b["return_approved_stock_quanta"])
                if days_left >= 1 and atp > 0:
                    usable_q += atp
                pair_lots.append(
                    UnifiedLot(
                        lot_id=b["id"],
                        facility_id=fid,
                        medicine_id=mid,
                        arrival_day=0,
                        expiry_day=days_left,
                        free_quanta=atp,
                        storage_class=b["storage_class"],
                        conversion_config_id=b["conversion_config_id"],
                        conversion_version=b["conversion_version"],
                        storage_volume_per_quantum_ml=b["storage_volume_per_quantum_ml"],
                        unit_cost_inr=m["unit_cost_inr"],
                    )
                )
            # Add confirmed incoming POs as replenishment lots using active storage conversion
            conv_row = conn.execute(
                "SELECT id, version, storage_volume_per_quantum_ml FROM storage_conversion_configs WHERE medicine_id=? AND storage_class=? AND is_active=1 ORDER BY version DESC LIMIT 1",
                (mid, m["storage_requirement"]),
            ).fetchone()
            po_conv_id = conv_row["id"] if conv_row else "PO-REPL"
            po_conv_ver = conv_row["version"] if conv_row else 1
            po_vol_ml = conv_row["storage_volume_per_quantum_ml"] if conv_row else 180
            for po in pos_raw:
                if po["facility_id"] == fid and po["medicine_id"] == mid:
                    arr_d = max(1, (date.fromisoformat(po["expected_delivery_date"]) - today).days)
                    exp_d = max(arr_d + 1, (date.fromisoformat(po["expiry_date"]) - today).days)
                    pair_lots.append(
                        UnifiedLot(
                            lot_id=po["id"],
                            facility_id=fid,
                            medicine_id=mid,
                            arrival_day=arr_d,
                            expiry_day=exp_d,
                            free_quanta=po["quantity_quanta"],
                            storage_class=m["storage_requirement"],
                            conversion_config_id=po_conv_id,
                            conversion_version=po_conv_ver,
                            storage_volume_per_quantum_ml=po_vol_ml,
                            unit_cost_inr=m["unit_cost_inr"],
                        )
                    )

            lots_by_pair[(fid, mid)] = pair_lots
            usable_by_pair[(fid, mid)] = usable_q

            hist = conn.execute(
                "SELECT date, quantity_consumed, stockout_censor_type FROM consumption_history WHERE facility_id=? AND medicine_id=? ORDER BY date ASC",
                (fid, mid),
            ).fetchall()
            h_dates = [date.fromisoformat(r["date"]) for r in hist]
            h_qty = [float(r["quantity_consumed"]) for r in hist]
            h_censor = [r["stockout_censor_type"] for r in hist]

            fc = run_forecast_for_pair(
                facility_id=fid,
                medicine_id=mid,
                dates=h_dates,
                raw_quantities=h_qty,
                censor_types=h_censor,
                usable_quanta=usable_q,
                safety_stock_days=f["safety_stock_days"],
                quantum_decimal=Decimal(m["medicine_quantum"]),
                today=today,
                horizon=14,
            )
            forecasts[(fid, mid)] = fc

            conn.execute(
                """
                INSERT INTO forecast_results
                (id, facility_id, medicine_id, selected_model, demand_pattern, predicted_daily_demand, residual_std_dev,
                 days_remaining, estimated_stockout_date, safety_stock_breach_date, stockout_prob_3d, stockout_prob_7d, stockout_prob_14d,
                 risk_class, cv_mae, cv_wape, cv_bias, holdout_mae, holdout_wape, holdout_bias, baseline_wape, validation_method, ridge_eligibility, trajectory_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"FC-{fid}-{mid}", fid, mid, fc.selected_model, fc.demand_pattern, fc.predicted_daily_demand,
                    fc.residual_std_dev, fc.days_remaining, fc.estimated_stockout_date, fc.safety_stock_breach_date,
                    fc.stockout_prob_3d, fc.stockout_prob_7d, fc.stockout_prob_14d, fc.risk_class,
                    fc.cv_mae, fc.cv_wape, fc.cv_bias, fc.holdout_mae, fc.holdout_wape, fc.holdout_bias,
                    fc.baseline_wape, fc.validation_method, fc.ridge_eligibility, json.dumps(fc.trajectory),
                ),
            )

            # Expiry analysis
            min_transit = min((r["transit_time_days"] for r in routes_raw if r["origin_facility_id"] == fid and r["is_available"]), default=1)
            exp_rep = analyze_facility_medicine_expiry(
                pair_lots, fc.d_phys_schedule, m["min_usable_shelf_life_days"], min_transit, horizon=14
            )
            expiry_reports[(fid, mid)] = exp_rep

            # Risk scoring
            sup = suppliers[m["primary_supplier_id"]]
            breach_days = sum(1 for c in h_censor if c != "NONE")
            ra = compute_risk_score(
                facility_id=fid,
                medicine_id=mid,
                usable_quanta=usable_q,
                predicted_daily_demand=fc.predicted_daily_demand,
                days_remaining=fc.days_remaining,
                safety_stock_days=f["safety_stock_days"],
                lead_time_days=sup["base_lead_time_days"],
                demand_std_dev=fc.residual_std_dev,
                cv_wape=fc.cv_wape,
                historical_breach_days=breach_days,
            )
            conn.execute(
                """
                INSERT INTO risk_assessments
                (id, facility_id, medicine_id, overall_score, risk_category, days_remaining_score, deficit_score, lead_time_score, volatility_score, history_score, recommended_action)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"RSK-{fid}-{mid}", fid, mid, ra.overall_score, ra.risk_category,
                    ra.days_remaining_score, ra.deficit_score, ra.lead_time_score,
                    ra.volatility_score, ra.history_score, ra.recommended_action,
                ),
            )

    # 3. MILP Redistribution Optimization per medicine
    route_profiles = [
        RouteOptProfile(
            route_id=r["id"],
            origin_facility_id=r["origin_facility_id"],
            destination_facility_id=r["destination_facility_id"],
            transit_time_days=r["transit_time_days"],
            cost_per_quantum_inr=r["cost_per_quantum_inr"],
            fixed_dispatch_cost_inr=r["fixed_dispatch_cost_inr"],
            handling_cost_per_quantum_inr=r["handling_cost_per_quantum_inr"],
            max_capacity_quanta=r["max_capacity_quanta"],
            supports_cold_chain=bool(r["supports_cold_chain"]),
            is_available=bool(r["is_available"]),
        )
        for r in routes_raw
    ]

    all_opt_results: List[OptimizationResult] = []
    if replace_pending:
        for m in medicines:
            mid = m["id"]
            sup = suppliers[m["primary_supplier_id"]]
            fac_profiles: Dict[str, FacilityOptProfile] = {}
            for f in facilities:
                fid = f["id"]
                fc = forecasts[(fid, mid)]
                cap = caps[(fid, m["storage_requirement"])]
                q_used = cap["quarantine_used_vol_ml"] if cap["quarantine_shares_main_capacity"] else 0
                committed = (
                    cap["used_vol_ml"]
                    + q_used
                    + cap["approved_reserved_vol_ml"]
                    + cap["in_transit_reserved_vol_ml"]
                    + cap["donor_approved_return_reserved_vol_ml"]
                    + cap["donor_in_transit_return_reserved_vol_ml"]
                )
                rem_cap = max(0, cap["max_capacity_ml"] - committed)
                # Target deficit: cover 10 days (safety + buffer) if currently <= 7 days
                target_10d = sum(fc.d_phys_schedule[:10])
                usable_q = usable_by_pair[(fid, mid)]
                approved_in = sum(
                    t["proposed_quanta"] if t["status"] == "APPROVED" else t["in_transit_to_recipient_quanta"]
                    for t in transfers_raw
                    if t["recipient_facility_id"] == fid and t["medicine_id"] == mid and t["status"] in ("APPROVED", "IN_TRANSIT", "PARTIAL_RECEIVED")
                )
                deficit = max(0, target_10d - (usable_q + approved_in)) if fc.days_remaining <= 7.0 else 0

                fac_profiles[fid] = FacilityOptProfile(
                    facility_id=fid,
                    is_active=bool(f["is_active"]),
                    has_cold_chain=bool(f["has_cold_chain"]),
                    safety_stock_days=f["safety_stock_days"],
                    lead_time_days=sup["base_lead_time_days"],
                    remaining_capacity_ml=rem_cap,
                    d_phys_schedule=fc.d_phys_schedule,
                    days_remaining=fc.days_remaining,
                    target_deficit_quanta=deficit,
                    lots=lots_by_pair[(fid, mid)],
                )

            opt_res = optimize_medicine_redistribution(
                medicine_id=mid,
                storage_requirement=m["storage_requirement"],
                clinical_criticality_weight=m["clinical_criticality_weight"],
                min_usable_shelf_life_days=m["min_usable_shelf_life_days"],
                facilities=fac_profiles,
                routes=route_profiles,
                horizon=14,
            )
            all_opt_results.append(opt_res)

            for rec in opt_res.recommendations:
                pid = f"TRP-{secrets.token_hex(4).upper()}"
                ship_id = f"SHP-{secrets.token_hex(4).upper()}"
                now_iso = utc_now_iso()
                arr_iso = (today + timedelta(days=rec.transit_time_days)).isoformat()
                conn.execute(
                    """
                    INSERT INTO transfer_proposals
                    (id, root_shipment_id, medicine_id, donor_facility_id, recipient_facility_id, storage_class,
                     proposed_quanta, expiry_excess_quanta, surplus_quanta, transit_time_days, transport_cost_inr,
                     handling_cost_inr, expected_arrival_date, status, solver_status, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING', ?, ?, ?)
                    """,
                    (
                        pid, ship_id, mid, rec.donor_facility_id, rec.recipient_facility_id, rec.storage_class,
                        rec.total_quanta, rec.expiry_excess_quanta, rec.surplus_quanta, rec.transit_time_days,
                        rec.transport_cost_inr, rec.handling_cost_inr, arr_iso, rec.solver_status, now_iso, now_iso,
                    ),
                )
                for ba in rec.batch_allocations:
                    exp_iso = (today + timedelta(days=ba["expiry_day"])).isoformat()
                    conn.execute(
                        """
                        INSERT INTO transfer_batch_allocations
                        (id, transfer_id, batch_id, allocated_quanta, conversion_config_id, conversion_version,
                         storage_volume_per_quantum_ml, expiry_date)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            f"TBA-{secrets.token_hex(4).upper()}", pid, ba["batch_id"], ba["allocated_quanta"],
                            ba["conversion_config_id"], ba["conversion_version"], ba["storage_volume_per_quantum_ml"],
                            exp_iso,
                        ),
                    )

                expl = build_transfer_explanation(
                    proposal_id=pid,
                    medicine_id=mid,
                    medicine_name=m["name"],
                    donor_id=rec.donor_facility_id,
                    recipient_id=rec.recipient_facility_id,
                    total_quanta=rec.total_quanta,
                    expiry_excess_quanta=rec.expiry_excess_quanta,
                    surplus_quanta=rec.surplus_quanta,
                    transit_days=rec.transit_time_days,
                    transport_cost_inr=rec.transport_cost_inr,
                    handling_cost_inr=rec.handling_cost_inr,
                    unit_cost_inr=m["unit_cost_inr"],
                    recipient_days_rem=forecasts[(rec.recipient_facility_id, mid)].days_remaining,
                    recipient_daily_demand=forecasts[(rec.recipient_facility_id, mid)].predicted_daily_demand,
                    selected_model=forecasts[(rec.recipient_facility_id, mid)].selected_model,
                    cv_wape=forecasts[(rec.recipient_facility_id, mid)].cv_wape,
                    donor_days_rem=forecasts[(rec.donor_facility_id, mid)].days_remaining,
                    infeasible_reasons=opt_res.infeasible_reasons,
                )
                conn.execute(
                    """
                    INSERT INTO decision_explanations
                    (id, entity_type, entity_id, summary, what_happening, why_happening, evidence_json,
                     why_selected, alternatives_rejected_json, expected_impact_json, uncertainty_notes, decision_trace_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        expl["id"], expl["entity_type"], expl["entity_id"], expl["summary"],
                        expl["what_happening"], expl["why_happening"], expl["evidence_json"],
                        expl["why_selected"], expl["alternatives_rejected_json"], expl["expected_impact_json"],
                        expl["uncertainty_notes"], expl["decision_trace_json"],
                    ),
                )

    # 4. Procurement planning (excluding PENDING transfers from guaranteed supply)
    current_transfers = [dict(r) for r in conn.execute("SELECT * FROM transfer_proposals").fetchall()]
    proc_recs: List[ProcurementRecommendationOutput] = []
    for f in facilities:
        fid = f["id"]
        for m in medicines:
            mid = m["id"]
            fc = forecasts[(fid, mid)]
            sup = suppliers[m["primary_supplier_id"]]
            conf_po = sum(
                po["quantity_quanta"] for po in pos_raw if po["facility_id"] == fid and po["medicine_id"] == mid
            )
            appr_in = sum(
                t["proposed_quanta"] if t["status"] == "APPROVED" else t["in_transit_to_recipient_quanta"]
                for t in current_transfers
                if t["recipient_facility_id"] == fid and t["medicine_id"] == mid and t["status"] in ("APPROVED", "IN_TRANSIT", "PARTIAL_RECEIVED")
            )
            pend_in = sum(
                t["proposed_quanta"]
                for t in current_transfers
                if t["recipient_facility_id"] == fid and t["medicine_id"] == mid and t["status"] == "PENDING"
            )
            pr = compute_procurement_recommendation(
                facility_id=fid,
                medicine_id=mid,
                supplier_id=sup["id"],
                usable_on_hand_quanta=usable_by_pair[(fid, mid)],
                confirmed_incoming_po_quanta=conf_po,
                approved_inbound_transfer_quanta=appr_in,
                pending_potential_transfer_quanta=pend_in,
                predicted_daily_demand=fc.predicted_daily_demand,
                residual_std_dev=fc.residual_std_dev,
                safety_stock_days=f["safety_stock_days"],
                lead_time_days=sup["base_lead_time_days"],
                min_order_quanta=sup["min_order_quanta"],
                pack_size_quanta=m["pack_size_quanta"],
                unit_cost_inr=m["unit_cost_inr"],
                today=today,
            )
            proc_recs.append(pr)
            if pr.recommended_order_quanta > 0:
                conn.execute(
                    """
                    INSERT INTO purchase_orders
                    (id, facility_id, medicine_id, supplier_id, quantity_quanta, estimated_cost_inr,
                     order_date, expected_delivery_date, expiry_date, priority, status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'RECOMMENDED')
                    """,
                    (
                        f"PO-REC-{fid}-{mid}", fid, mid, sup["id"], pr.recommended_order_quanta,
                        pr.estimated_cost_inr, today_iso, pr.expected_delivery_date,
                        (today + timedelta(days=180)).isoformat(), pr.priority,
                    ),
                )

    return {
        "forecasts_count": len(forecasts),
        "proposals_count": len(current_transfers),
        "procurement_count": len([p for p in proc_recs if p.recommended_order_quanta > 0]),
    }
