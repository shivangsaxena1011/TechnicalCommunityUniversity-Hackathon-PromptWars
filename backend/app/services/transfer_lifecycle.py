"""Transactional transfer, return, redirection, expiry, and quarantine disposal lifecycle service."""

from __future__ import annotations

import json
import secrets
import sqlite3
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status

from app.auth import canonical_payload_sha256, log_audit, require_permission, utc_now_iso
from app.database import immediate_tx


def facility_today(conn: sqlite3.Connection, facility_id: str, override_date: Optional[date] = None) -> date:
    if override_date is not None:
        return override_date
    row = conn.execute("SELECT timezone FROM facilities WHERE id = ?", (facility_id,)).fetchone()
    tz_name = row["timezone"] if row else "Asia/Kolkata"
    return datetime.now(ZoneInfo(tz_name)).date()


def check_or_record_idempotency(
    conn: sqlite3.Connection,
    event_id: str,
    operation_type: str,
    canonical_payload: Dict[str, Any],
) -> tuple[str, Optional[Dict[str, Any]]]:
    """Return (payload_sha256, cached_response_dict_or_None). Raises 409 on payload mismatch, 503 on incomplete."""
    p_hash = canonical_payload_sha256(canonical_payload)
    existing = conn.execute(
        "SELECT payload_sha256, response_json FROM idempotency_events WHERE event_id = ?",
        (event_id,),
    ).fetchone()
    if existing:
        if existing["payload_sha256"] != p_hash:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="IDEMPOTENCY_PAYLOAD_MISMATCH: event_id already used with different payload",
            )
        if existing["response_json"] is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="IDEMPOTENCY_RECORD_INCOMPLETE_RETRY",
            )
        return p_hash, json.loads(existing["response_json"])
    return p_hash, None


def _save_idempotency(
    conn: sqlite3.Connection, event_id: str, operation_type: str, p_hash: str, resp: Dict[str, Any]
) -> None:
    conn.execute(
        """
        INSERT INTO idempotency_events (event_id, operation_type, payload_sha256, response_json, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (event_id, operation_type, p_hash, json.dumps(resp), utc_now_iso()),
    )


def _check_capacity_available(cap: sqlite3.Row, add_ml: int) -> None:
    if cap["quarantine_shares_main_capacity"]:
        committed = (
            cap["used_vol_ml"]
            + cap["quarantine_used_vol_ml"]
            + cap["approved_reserved_vol_ml"]
            + cap["in_transit_reserved_vol_ml"]
            + cap["donor_approved_return_reserved_vol_ml"]
            + cap["donor_in_transit_return_reserved_vol_ml"]
        )
    else:
        committed = (
            cap["used_vol_ml"]
            + cap["approved_reserved_vol_ml"]
            + cap["in_transit_reserved_vol_ml"]
            + cap["donor_approved_return_reserved_vol_ml"]
            + cap["donor_in_transit_return_reserved_vol_ml"]
        )
    if committed + add_ml > cap["max_capacity_ml"]:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"STORAGE_CAPACITY_EXCEEDED: committed={committed} + add={add_ml} > max={cap['max_capacity_ml']}",
        )


def _assert_conservation(p: sqlite3.Row) -> None:
    total = (
        p["received_good_quanta"]
        + p["in_transit_to_recipient_quanta"]
        + p["in_transit_return_quanta"]
        + p["returned_accepted_quanta"]
        + p["returned_rejected_quanta"]
        + p["confirmed_lost_quanta"]
        + p["cancelled_quanta"]
        + p["unresolved_discrepancy_quanta"]
    )
    if total != p["dispatched_quanta"]:
        raise RuntimeError(f"Conservation violated on {p['id']}: sum={total} != dispatched={p['dispatched_quanta']}")


def approve_transfer(
    conn: sqlite3.Connection,
    proposal_id: str,
    actor: Dict[str, str],
    ref_date: Optional[date] = None,
) -> Dict[str, Any]:
    require_permission(actor, "APPROVE_TRANSFER")
    with immediate_tx(conn):
        p = conn.execute("SELECT * FROM transfer_proposals WHERE id = ?", (proposal_id,)).fetchone()
        if not p:
            raise HTTPException(status_code=404, detail="Proposal not found")
        if p["status"] != "PENDING":
            raise HTTPException(status_code=409, detail=f"Cannot approve proposal in status '{p['status']}'")

        allocs = conn.execute("SELECT * FROM transfer_batch_allocations WHERE transfer_id = ?", (proposal_id,)).fetchall()
        med = conn.execute("SELECT * FROM medicines WHERE id = ?", (p["medicine_id"],)).fetchone()
        today = facility_today(conn, p["donor_facility_id"], ref_date)

        total_vol_ml = 0
        for a in allocs:
            b = conn.execute("SELECT * FROM inventory_batches WHERE id = ?", (a["batch_id"],)).fetchone()
            atp = b["on_hand_quanta"] - b["reserved_outbound_quanta"] - b["return_approved_stock_quanta"]
            if atp < a["allocated_quanta"]:
                raise HTTPException(status_code=409, detail=f"Insufficient ATP stock in batch {b['id']}")
            exp_d = date.fromisoformat(b["expiry_date"])
            if today + timedelta(days=p["transit_time_days"]) > exp_d - timedelta(days=med["min_usable_shelf_life_days"] - 1):
                raise HTTPException(status_code=409, detail=f"Batch {b['id']} fails shelf-life gate")
            total_vol_ml += a["allocated_quanta"] * a["storage_volume_per_quantum_ml"]

        recip_cap = conn.execute(
            "SELECT * FROM facility_storage_capacities WHERE facility_id = ? AND storage_class = ?",
            (p["recipient_facility_id"], p["storage_class"]),
        ).fetchone()
        _check_capacity_available(recip_cap, total_vol_ml)

        for a in allocs:
            conn.execute(
                "UPDATE inventory_batches SET reserved_outbound_quanta = reserved_outbound_quanta + ? WHERE id = ?",
                (a["allocated_quanta"], a["batch_id"]),
            )
        conn.execute(
            "UPDATE facility_storage_capacities SET approved_reserved_vol_ml = approved_reserved_vol_ml + ? WHERE id = ?",
            (total_vol_ml, recip_cap["id"]),
        )
        res = conn.execute(
            "UPDATE transfer_proposals SET status = 'APPROVED', version = version + 1, updated_at = ? WHERE id = ? AND version = ? AND status = 'PENDING'",
            (utc_now_iso(), proposal_id, p["version"]),
        )
        if res.rowcount != 1:
            raise HTTPException(status_code=409, detail="Concurrent modification conflict")
        log_audit(conn, actor["actor_id"], actor["actor_role"], "APPROVE_TRANSFER", "TRANSFER", proposal_id, "PENDING", "APPROVED", {"vol_ml": total_vol_ml})
        return dict(conn.execute("SELECT * FROM transfer_proposals WHERE id = ?", (proposal_id,)).fetchone())


def reject_or_cancel_transfer(
    conn: sqlite3.Connection,
    proposal_id: str,
    action: str,  # REJECT | CANCEL
    reason: str,
    actor: Dict[str, str],
) -> Dict[str, Any]:
    perm = "REJECT_TRANSFER" if action == "REJECT" else "CANCEL_TRANSFER"
    require_permission(actor, perm)
    with immediate_tx(conn):
        p = conn.execute("SELECT * FROM transfer_proposals WHERE id = ?", (proposal_id,)).fetchone()
        if not p:
            raise HTTPException(status_code=404, detail="Proposal not found")
        if action == "REJECT" and p["status"] != "PENDING":
            raise HTTPException(status_code=409, detail="Only PENDING proposals can be rejected")
        if action == "CANCEL" and p["status"] not in ("PENDING", "APPROVED"):
            raise HTTPException(status_code=409, detail="Only PENDING or APPROVED proposals can be pre-dispatch cancelled")

        new_st = "REJECTED" if action == "REJECT" else "CANCELLED"
        if p["status"] == "APPROVED":
            allocs = conn.execute("SELECT * FROM transfer_batch_allocations WHERE transfer_id = ?", (proposal_id,)).fetchall()
            rel_vol = sum(a["allocated_quanta"] * a["storage_volume_per_quantum_ml"] for a in allocs)
            for a in allocs:
                conn.execute(
                    "UPDATE inventory_batches SET reserved_outbound_quanta = reserved_outbound_quanta - ? WHERE id = ?",
                    (a["allocated_quanta"], a["batch_id"]),
                )
            conn.execute(
                "UPDATE facility_storage_capacities SET approved_reserved_vol_ml = approved_reserved_vol_ml - ? WHERE facility_id = ? AND storage_class = ?",
                (rel_vol, p["recipient_facility_id"], p["storage_class"]),
            )

        conn.execute(
            "UPDATE transfer_proposals SET status = ?, cancellation_mode = ?, version = version + 1, updated_at = ? WHERE id = ? AND version = ?",
            (new_st, "PRE_DISPATCH_CANCEL" if new_st == "CANCELLED" else "NONE", utc_now_iso(), proposal_id, p["version"]),
        )
        log_audit(conn, actor["actor_id"], actor["actor_role"], f"{action}_TRANSFER", "TRANSFER", proposal_id, p["status"], new_st, {"reason": reason})
        return dict(conn.execute("SELECT * FROM transfer_proposals WHERE id = ?", (proposal_id,)).fetchone())


def dispatch_transfer(
    conn: sqlite3.Connection,
    proposal_id: str,
    actor: Dict[str, str],
    ref_date: Optional[date] = None,
) -> Dict[str, Any]:
    require_permission(actor, "DISPATCH_TRANSFER")
    with immediate_tx(conn):
        p = conn.execute("SELECT * FROM transfer_proposals WHERE id = ?", (proposal_id,)).fetchone()
        if not p:
            raise HTTPException(status_code=404, detail="Proposal not found")
        if p["status"] != "APPROVED":
            raise HTTPException(status_code=409, detail=f"Cannot dispatch proposal in status '{p['status']}'")
        today = facility_today(conn, p["donor_facility_id"], ref_date)
        med = conn.execute("SELECT * FROM medicines WHERE id = ?", (p["medicine_id"],)).fetchone()
        allocs = conn.execute("SELECT * FROM transfer_batch_allocations WHERE transfer_id = ?", (proposal_id,)).fetchall()

        total_vol = 0
        for a in allocs:
            b = conn.execute("SELECT * FROM inventory_batches WHERE id = ?", (a["batch_id"],)).fetchone()
            exp_d = date.fromisoformat(b["expiry_date"])
            if today > exp_d or today + timedelta(days=p["transit_time_days"]) > exp_d - timedelta(days=med["min_usable_shelf_life_days"] - 1):
                raise HTTPException(status_code=409, detail=f"Batch {b['id']} expired or fails transit shelf-life gate at dispatch")
            total_vol += a["allocated_quanta"] * a["storage_volume_per_quantum_ml"]

        for a in allocs:
            conn.execute(
                "UPDATE inventory_batches SET on_hand_quanta = on_hand_quanta - ?, reserved_outbound_quanta = reserved_outbound_quanta - ? WHERE id = ?",
                (a["allocated_quanta"], a["allocated_quanta"], a["batch_id"]),
            )
        # Donor used_vol decreases; Recipient moves approved_reserved -> in_transit_reserved (0 net change)
        conn.execute(
            "UPDATE facility_storage_capacities SET used_vol_ml = used_vol_ml - ? WHERE facility_id = ? AND storage_class = ?",
            (total_vol, p["donor_facility_id"], p["storage_class"]),
        )
        conn.execute(
            """
            UPDATE facility_storage_capacities
            SET approved_reserved_vol_ml = approved_reserved_vol_ml - ?,
                in_transit_reserved_vol_ml = in_transit_reserved_vol_ml + ?
            WHERE facility_id = ? AND storage_class = ?
            """,
            (total_vol, total_vol, p["recipient_facility_id"], p["storage_class"]),
        )
        arr_iso = (today + timedelta(days=p["transit_time_days"])).isoformat()
        conn.execute(
            """
            UPDATE transfer_proposals
            SET status = 'IN_TRANSIT', dispatched_quanta = ?, in_transit_to_recipient_quanta = ?,
                expected_arrival_date = ?, version = version + 1, updated_at = ?
            WHERE id = ? AND version = ?
            """,
            (p["proposed_quanta"], p["proposed_quanta"], arr_iso, utc_now_iso(), proposal_id, p["version"]),
        )
        updated = conn.execute("SELECT * FROM transfer_proposals WHERE id = ?", (proposal_id,)).fetchone()
        _assert_conservation(updated)
        log_audit(conn, actor["actor_id"], actor["actor_role"], "DISPATCH_TRANSFER", "TRANSFER", proposal_id, "APPROVED", "IN_TRANSIT", {"dispatched": p["proposed_quanta"]})
        return dict(updated)


def receive_transfer(
    conn: sqlite3.Connection,
    proposal_id: str,
    event_id: str,
    received_good_quanta: int,
    discrepancy_quanta: int,
    may_still_arrive: bool,
    actor: Dict[str, str],
    ref_date: Optional[date] = None,
) -> Dict[str, Any]:
    require_permission(actor, "RECEIVE_TRANSFER")
    payload = {
        "proposal_id": proposal_id,
        "received_good_quanta": received_good_quanta,
        "discrepancy_quanta": discrepancy_quanta,
        "may_still_arrive": may_still_arrive,
    }
    with immediate_tx(conn):
        p_hash, cached = check_or_record_idempotency(conn, event_id, "RECEIVE_TRANSFER", payload)
        if cached is not None:
            return cached

        p = conn.execute("SELECT * FROM transfer_proposals WHERE id = ?", (proposal_id,)).fetchone()
        if not p:
            raise HTTPException(status_code=404, detail="Proposal not found")
        if p["status"] not in ("IN_TRANSIT", "PARTIAL_RECEIVED"):
            raise HTTPException(status_code=409, detail=f"Cannot receive proposal in status '{p['status']}'")
        if received_good_quanta < 0 or discrepancy_quanta < 0 or (received_good_quanta + discrepancy_quanta) == 0:
            raise HTTPException(status_code=422, detail="Invalid receipt quantities")
        if received_good_quanta + discrepancy_quanta > p["in_transit_to_recipient_quanta"]:
            raise HTTPException(status_code=409, detail="Receipt + discrepancy exceeds in_transit_to_recipient_quanta")

        today = facility_today(conn, p["recipient_facility_id"], ref_date)
        allocs = conn.execute("SELECT * FROM transfer_batch_allocations WHERE transfer_id = ?", (proposal_id,)).fetchall()
        v_q = allocs[0]["dest_storage_volume_per_quantum_ml"] or allocs[0]["storage_volume_per_quantum_ml"]

        # Check if batch expired in transit
        expired_in_transit = any(date.fromisoformat(a["expiry_date"]) < today for a in allocs)
        recip_cap = conn.execute(
            "SELECT * FROM facility_storage_capacities WHERE facility_id = ? AND storage_class = ?",
            (p["recipient_facility_id"], p["storage_class"]),
        ).fetchone()

        good_accepted = 0 if expired_in_transit else received_good_quanta
        expired_rej = received_good_quanta if expired_in_transit else 0
        total_processed = received_good_quanta + discrepancy_quanta

        # Release in_transit_reserved_vol for received_good (and discrepancy only if may_still_arrive==False)
        rel_vol = received_good_quanta * v_q
        if not may_still_arrive:
            rel_vol += discrepancy_quanta * v_q

        if expired_rej > 0:
            exp_vol = expired_rej * v_q
            if not recip_cap["quarantine_shares_main_capacity"] and (
                recip_cap["quarantine_used_vol_ml"] + exp_vol > recip_cap["quarantine_max_capacity_ml"]
            ):
                # Put into QUARANTINE_HOLD_PENDING_SPACE (never usable!)
                conn.execute(
                    """
                    INSERT INTO quarantine_holds
                    (id, facility_id, medicine_id, storage_class, source_transfer_id, source_batch_id, held_quanta, volume_ml, status, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'AWAITING_QUARANTINE_SPACE', ?)
                    """,
                    (f"QH-{secrets.token_hex(4).upper()}", p["recipient_facility_id"], p["medicine_id"], p["storage_class"], proposal_id, allocs[0]["batch_id"], expired_rej, exp_vol, utc_now_iso()),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO quarantine_records
                    (id, facility_id, medicine_id, storage_class, source_batch_id, source_transfer_id,
                     conversion_config_id, conversion_version, storage_volume_per_quantum_ml, reason,
                     initial_quanta, disposed_quanta, remaining_quanta, status, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'EXPIRED_IN_TRANSIT', ?, 0, ?, 'AWAITING_DISPOSAL', ?)
                    """,
                    (
                        f"QR-{secrets.token_hex(4).upper()}", p["recipient_facility_id"], p["medicine_id"], p["storage_class"],
                        allocs[0]["batch_id"], proposal_id, allocs[0]["conversion_config_id"], allocs[0]["conversion_version"],
                        v_q, expired_rej, expired_rej, utc_now_iso(),
                    ),
                )
                conn.execute(
                    "UPDATE facility_storage_capacities SET quarantine_used_vol_ml = quarantine_used_vol_ml + ? WHERE id = ?",
                    (exp_vol, recip_cap["id"]),
                )

        if good_accepted > 0:
            # Distribute good_accepted across allocated batches in FEFO order preserving each batch's expiry & conversion
            rem_good = good_accepted
            for a in allocs:
                if rem_good <= 0:
                    break
                take_q = min(rem_good, a["allocated_quanta"])
                rem_good -= take_q
                a_vq = a["dest_storage_volume_per_quantum_ml"] or a["storage_volume_per_quantum_ml"]
                src_b = conn.execute("SELECT * FROM inventory_batches WHERE id = ?", (a["batch_id"],)).fetchone()
                conn.execute(
                    """
                    INSERT INTO inventory_batches
                    (id, facility_id, medicine_id, parent_batch_id, storage_class, conversion_config_id, conversion_version,
                     storage_volume_per_quantum_ml, on_hand_quanta, manufacturing_date, expiry_date, batch_status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE')
                    """,
                    (
                        f"BAT-RCV-{secrets.token_hex(4).upper()}", p["recipient_facility_id"], p["medicine_id"],
                        src_b["id"], p["storage_class"], a["conversion_config_id"], a["conversion_version"],
                        a_vq, take_q, src_b["manufacturing_date"], src_b["expiry_date"],
                    ),
                )
                conn.execute(
                    "UPDATE facility_storage_capacities SET used_vol_ml = used_vol_ml + ? WHERE id = ?",
                    (take_q * a_vq, recip_cap["id"]),
                )

        conn.execute(
            "UPDATE facility_storage_capacities SET in_transit_reserved_vol_ml = MAX(0, in_transit_reserved_vol_ml - ?) WHERE id = ?",
            (rel_vol, recip_cap["id"]),
        )

        new_in_transit = p["in_transit_to_recipient_quanta"] - total_processed
        new_recv = p["received_good_quanta"] + good_accepted
        new_disc = p["unresolved_discrepancy_quanta"] + discrepancy_quanta
        new_lost = p["confirmed_lost_quanta"] + expired_rej
        new_status = "RECEIVED" if (new_in_transit == 0 and new_disc == 0) else "PARTIAL_RECEIVED"

        conn.execute(
            """
            UPDATE transfer_proposals
            SET received_good_quanta = ?, in_transit_to_recipient_quanta = ?, unresolved_discrepancy_quanta = ?,
                confirmed_lost_quanta = ?, discrepancy_may_still_arrive = ?, status = ?, version = version + 1, updated_at = ?
            WHERE id = ? AND version = ?
            """,
            (new_recv, new_in_transit, new_disc, new_lost, 1 if may_still_arrive else 0, new_status, utc_now_iso(), proposal_id, p["version"]),
        )
        updated = conn.execute("SELECT * FROM transfer_proposals WHERE id = ?", (proposal_id,)).fetchone()
        _assert_conservation(updated)
        resp = dict(updated)
        _save_idempotency(conn, event_id, "RECEIVE_TRANSFER", p_hash, resp)
        log_audit(conn, actor["actor_id"], actor["actor_role"], "RECEIVE_TRANSFER", "TRANSFER", proposal_id, p["status"], new_status, payload)
        return resp


def approve_return(
    conn: sqlite3.Connection,
    proposal_id: str,
    batch_slices: List[Dict[str, int]],  # [{"batch_id": ..., "quanta": ...}]
    planned_collection_date: str,
    actor: Dict[str, str],
    ref_date: Optional[date] = None,
) -> Dict[str, Any]:
    require_permission(actor, "APPROVE_RETURN")
    d_plan = date.fromisoformat(planned_collection_date)
    with immediate_tx(conn):
        p = conn.execute("SELECT * FROM transfer_proposals WHERE id = ?", (proposal_id,)).fetchone()
        if not p:
            raise HTTPException(status_code=404, detail="Proposal not found")
        med = conn.execute("SELECT * FROM medicines WHERE id = ?", (p["medicine_id"],)).fetchone()
        today = facility_today(conn, p["recipient_facility_id"], ref_date)
        if d_plan < today:
            raise HTTPException(status_code=422, detail="planned_collection_date cannot be in the past")

        total_ret = sum(s["quanta"] for s in batch_slices)
        if total_ret <= 0 or total_ret > p["received_good_quanta"]:
            raise HTTPException(status_code=409, detail="Return quantity exceeds received_good_quanta")

        total_vol = 0
        latest_dates: List[date] = []
        for s in batch_slices:
            b = conn.execute("SELECT * FROM inventory_batches WHERE id = ? AND facility_id = ?", (s["batch_id"], p["recipient_facility_id"])).fetchone()
            if not b:
                raise HTTPException(status_code=404, detail=f"Recipient batch {s['batch_id']} not found")
            atp = b["on_hand_quanta"] - b["reserved_outbound_quanta"] - b["return_approved_stock_quanta"]
            if atp < s["quanta"]:
                raise HTTPException(status_code=409, detail=f"INSUFFICIENT_AVAILABLE_STOCK in {b['id']}: ATP={atp} < {s['quanta']}")
            exp_d = date.fromisoformat(b["expiry_date"])
            d_latest = exp_d - timedelta(days=med["min_usable_shelf_life_days"] - 1 + p["transit_time_days"])
            if d_plan > d_latest:
                raise HTTPException(status_code=422, detail=f"Batch {b['id']} fails return expiry gate (planned={d_plan} > latest={d_latest})")
            latest_dates.append(d_latest)
            total_vol += s["quanta"] * b["storage_volume_per_quantum_ml"]

        donor_cap = conn.execute(
            "SELECT * FROM facility_storage_capacities WHERE facility_id = ? AND storage_class = ?",
            (p["donor_facility_id"], p["storage_class"]),
        ).fetchone()
        _check_capacity_available(donor_cap, total_vol)

        for s in batch_slices:
            conn.execute(
                "UPDATE inventory_batches SET return_approved_stock_quanta = return_approved_stock_quanta + ? WHERE id = ?",
                (s["quanta"], s["batch_id"]),
            )
        conn.execute(
            "UPDATE facility_storage_capacities SET donor_approved_return_reserved_vol_ml = donor_approved_return_reserved_vol_ml + ? WHERE id = ?",
            (total_vol, donor_cap["id"]),
        )
        overall_latest = min(latest_dates).isoformat()
        conn.execute(
            """
            UPDATE transfer_proposals
            SET planned_collection_date = ?, latest_permissible_collection_date = ?,
                status = 'RETURN_APPROVED', version = version + 1, updated_at = ?
            WHERE id = ?
            """,
            (planned_collection_date, overall_latest, utc_now_iso(), proposal_id),
        )
        log_audit(conn, actor["actor_id"], actor["actor_role"], "APPROVE_RETURN", "TRANSFER", proposal_id, p["status"], "RETURN_APPROVED", {"quanta": total_ret, "vol_ml": total_vol})
        return dict(conn.execute("SELECT * FROM transfer_proposals WHERE id = ?", (proposal_id,)).fetchone())


def redirect_return_to_alternate(
    conn: sqlite3.Connection,
    parent_proposal_id: str,
    handoff_event_id: str,
    quanta: int,
    alt_facility_id: str,
    alt_storage_class: str,
    physical_evidence_ref: str,
    actor: Dict[str, str],
    ref_date: Optional[date] = None,
) -> Dict[str, Any]:
    """Atomic 10-step parent-child redirection handoff preserving delta(P_parent) + delta(P_child) == 0."""
    require_permission(actor, "REDIRECT_TRANSFER")
    if not physical_evidence_ref.strip():
        raise HTTPException(status_code=422, detail="physical_evidence_ref is required")
    payload = {
        "parent_proposal_id": parent_proposal_id,
        "quanta": quanta,
        "alt_facility_id": alt_facility_id,
        "alt_storage_class": alt_storage_class,
        "physical_evidence_ref": physical_evidence_ref,
    }
    p_hash = canonical_payload_sha256(payload)
    with immediate_tx(conn):
        existing_h = conn.execute(
            "SELECT payload_sha256, response_json FROM handoff_events WHERE handoff_event_id = ?",
            (handoff_event_id,),
        ).fetchone()
        if existing_h:
            if existing_h["payload_sha256"] != p_hash:
                raise HTTPException(status_code=409, detail="IDEMPOTENCY_PAYLOAD_MISMATCH")
            return json.loads(existing_h["response_json"])

        p = conn.execute("SELECT * FROM transfer_proposals WHERE id = ?", (parent_proposal_id,)).fetchone()
        if not p or p["in_transit_return_quanta"] < quanta or quanta <= 0:
            raise HTTPException(status_code=409, detail="Insufficient in_transit_return_quanta for redirection")

        alt_fac = conn.execute("SELECT * FROM facilities WHERE id = ? AND is_active = 1", (alt_facility_id,)).fetchone()
        if not alt_fac or (alt_storage_class == "COLD_CHAIN" and not alt_fac["has_cold_chain"]):
            raise HTTPException(status_code=422, detail="INCOMPATIBLE_DESTINATION_STORAGE")

        dest_conv = conn.execute(
            "SELECT * FROM storage_conversion_configs WHERE medicine_id = ? AND storage_class = ? AND is_active = 1 ORDER BY version DESC LIMIT 1",
            (p["medicine_id"], alt_storage_class),
        ).fetchone()
        if not dest_conv:
            raise HTTPException(status_code=422, detail="No active conversion config for destination storage class")

        allocs = conn.execute("SELECT * FROM transfer_batch_allocations WHERE transfer_id = ?", (parent_proposal_id,)).fetchall()
        src_v_q = allocs[0]["storage_volume_per_quantum_ml"]
        dest_v_q = dest_conv["storage_volume_per_quantum_ml"]
        src_vol = quanta * src_v_q
        dest_vol = quanta * dest_v_q

        alt_cap = conn.execute(
            "SELECT * FROM facility_storage_capacities WHERE facility_id = ? AND storage_class = ?",
            (alt_facility_id, alt_storage_class),
        ).fetchone()
        _check_capacity_available(alt_cap, dest_vol)

        # Reserve destination FIRST, then release donor return reservation
        conn.execute(
            "UPDATE facility_storage_capacities SET in_transit_reserved_vol_ml = in_transit_reserved_vol_ml + ? WHERE id = ?",
            (dest_vol, alt_cap["id"]),
        )
        conn.execute(
            "UPDATE facility_storage_capacities SET donor_in_transit_return_reserved_vol_ml = MAX(0, donor_in_transit_return_reserved_vol_ml - ?) WHERE facility_id = ? AND storage_class = ?",
            (src_vol, p["donor_facility_id"], p["storage_class"]),
        )

        child_id = f"TRP-{secrets.token_hex(4).upper()}"
        now_iso = utc_now_iso()
        today = facility_today(conn, alt_facility_id, ref_date)
        conn.execute(
            """
            INSERT INTO transfer_proposals
            (id, root_shipment_id, parent_transfer_id, handoff_event_id, medicine_id, donor_facility_id, recipient_facility_id,
             storage_class, proposed_quanta, dispatched_quanta, in_transit_to_recipient_quanta, transit_time_days,
             expected_arrival_date, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, 'IN_TRANSIT', ?, ?)
            """,
            (
                child_id, p["root_shipment_id"], parent_proposal_id, handoff_event_id, p["medicine_id"],
                p["donor_facility_id"], alt_facility_id, alt_storage_class, quanta, quanta, quanta,
                (today + timedelta(days=1)).isoformat(), now_iso, now_iso,
            ),
        )
        conn.execute(
            """
            INSERT INTO transfer_batch_allocations
            (id, transfer_id, batch_id, allocated_quanta, conversion_config_id, conversion_version,
             storage_volume_per_quantum_ml, dest_conversion_config_id, dest_storage_volume_per_quantum_ml, expiry_date)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"TBA-{secrets.token_hex(4).upper()}", child_id, allocs[0]["batch_id"], quanta,
                dest_conv["id"], dest_conv["version"], dest_v_q, dest_conv["id"], dest_v_q, allocs[0]["expiry_date"],
            ),
        )
        conn.execute(
            """
            UPDATE transfer_proposals
            SET in_transit_return_quanta = in_transit_return_quanta - ?,
                cancelled_quanta = cancelled_quanta + ?,
                cancellation_mode = 'REDIRECTED',
                redirect_child_leg_id = ?,
                version = version + 1, updated_at = ?
            WHERE id = ?
            """,
            (quanta, quanta, child_id, now_iso, parent_proposal_id),
        )
        parent_row = conn.execute("SELECT * FROM transfer_proposals WHERE id = ?", (parent_proposal_id,)).fetchone()
        child_row = conn.execute("SELECT * FROM transfer_proposals WHERE id = ?", (child_id,)).fetchone()
        _assert_conservation(parent_row)
        _assert_conservation(child_row)

        resp = {"parent_leg": dict(parent_row), "child_leg": dict(child_row)}
        conn.execute(
            "INSERT INTO handoff_events (handoff_event_id, parent_transfer_id, child_transfer_id, payload_sha256, response_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (handoff_event_id, parent_proposal_id, child_id, p_hash, json.dumps(resp), now_iso),
        )
        log_audit(conn, actor["actor_id"], actor["actor_role"], "REDIRECT_TRANSFER", "TRANSFER", parent_proposal_id, "IN_RETURN_TRANSIT", "REDIRECTED", {"child_id": child_id, "quanta": quanta, "evidence": physical_evidence_ref})
        return resp


def approve_disposal(
    conn: sqlite3.Connection,
    quarantine_record_id: str,
    approved_quanta: int,
    disposal_reason: str,
    disposal_method: str,
    permitted_executor_role: str,
    actor: Dict[str, str],
) -> Dict[str, Any]:
    require_permission(actor, "APPROVE_DISPOSAL")
    with immediate_tx(conn):
        qr = conn.execute("SELECT * FROM quarantine_records WHERE id = ?", (quarantine_record_id,)).fetchone()
        if not qr or qr["remaining_quanta"] < approved_quanta or approved_quanta <= 0:
            raise HTTPException(status_code=409, detail="Invalid quarantine record or insufficient remaining_quanta")
        aid = f"DAPP-{secrets.token_hex(4).upper()}"
        now = datetime.now(timezone.utc)
        exp = now + timedelta(hours=48)
        conn.execute(
            """
            INSERT INTO disposal_approvals
            (approval_id, quarantine_record_id, approved_quanta, remaining_approved_quanta, disposal_reason, disposal_method,
             facility_id, storage_class, authorizer_actor_id, authorizer_role, permitted_executor_role, approved_at, expires_at, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE')
            """,
            (
                aid, quarantine_record_id, approved_quanta, approved_quanta, disposal_reason, disposal_method,
                qr["facility_id"], qr["storage_class"], actor["actor_id"], actor["actor_role"], permitted_executor_role,
                now.strftime("%Y-%m-%dT%H:%M:%SZ"), exp.strftime("%Y-%m-%dT%H:%M:%SZ"),
            ),
        )
        log_audit(conn, actor["actor_id"], actor["actor_role"], "APPROVE_DISPOSAL", "DISPOSAL_APPROVAL", aid, None, "ACTIVE", {"quanta": approved_quanta})
        return dict(conn.execute("SELECT * FROM disposal_approvals WHERE approval_id = ?", (aid,)).fetchone())


def execute_disposal(
    conn: sqlite3.Connection,
    event_id: str,
    approval_id: str,
    quarantine_record_id: str,
    disposed_quanta: int,
    disposal_certificate_ref: str,
    actor: Dict[str, str],
) -> Dict[str, Any]:
    require_permission(actor, "EXECUTE_DISPOSAL")
    cert = disposal_certificate_ref.strip()
    if len(cert) < 3:
        raise HTTPException(status_code=422, detail="disposal_certificate_ref is mandatory (min 3 chars)")
    payload = {
        "approval_id": approval_id,
        "quarantine_record_id": quarantine_record_id,
        "disposed_quanta": disposed_quanta,
        "disposal_certificate_ref": cert,
    }
    with immediate_tx(conn):
        p_hash, cached = check_or_record_idempotency(conn, event_id, "DISPOSE_QUARANTINE", payload)
        if cached is not None:
            return cached

        app_row = conn.execute("SELECT * FROM disposal_approvals WHERE approval_id = ?", (approval_id,)).fetchone()
        if not app_row:
            raise HTTPException(status_code=404, detail="Disposal approval not found")
        if app_row["status"] not in ("ACTIVE", "PARTIALLY_EXECUTED"):
            raise HTTPException(status_code=409, detail=f"Disposal approval is '{app_row['status']}'")
        if datetime.now(timezone.utc) > datetime.strptime(app_row["expires_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc):
            conn.execute("UPDATE disposal_approvals SET status = 'EXPIRED' WHERE approval_id = ?", (approval_id,))
            raise HTTPException(status_code=409, detail="Disposal approval has expired")
        if app_row["authorizer_actor_id"] == actor["actor_id"]:
            raise HTTPException(status_code=403, detail="Two-person integrity: executor cannot be the authorizer")
        if app_row["quarantine_record_id"] != quarantine_record_id:
            raise HTTPException(status_code=409, detail="Approval does not match quarantine_record_id")
        if disposed_quanta <= 0 or disposed_quanta > app_row["remaining_approved_quanta"]:
            raise HTTPException(status_code=409, detail="EXCEEDS_APPROVED_QUANTA")

        qr = conn.execute("SELECT * FROM quarantine_records WHERE id = ?", (quarantine_record_id,)).fetchone()
        if qr["remaining_quanta"] < disposed_quanta:
            raise HTTPException(status_code=409, detail="Exceeds quarantine remaining_quanta")

        rel_vol = disposed_quanta * qr["storage_volume_per_quantum_ml"]
        new_rem_qr = qr["remaining_quanta"] - disposed_quanta
        new_disp_qr = qr["disposed_quanta"] + disposed_quanta
        new_qr_st = "DISPOSED" if new_rem_qr == 0 else "PARTIALLY_DISPOSED"
        conn.execute(
            "UPDATE quarantine_records SET disposed_quanta = ?, remaining_quanta = ?, status = ? WHERE id = ?",
            (new_disp_qr, new_rem_qr, new_qr_st, quarantine_record_id),
        )
        conn.execute(
            "UPDATE facility_storage_capacities SET quarantine_used_vol_ml = MAX(0, quarantine_used_vol_ml - ?) WHERE facility_id = ? AND storage_class = ?",
            (rel_vol, qr["facility_id"], qr["storage_class"]),
        )
        new_rem_app = app_row["remaining_approved_quanta"] - disposed_quanta
        new_app_st = "CONSUMED" if new_rem_app == 0 else "PARTIALLY_EXECUTED"
        conn.execute(
            "UPDATE disposal_approvals SET remaining_approved_quanta = ?, status = ? WHERE approval_id = ?",
            (new_rem_app, new_app_st, approval_id),
        )
        now_iso = utc_now_iso()
        conn.execute(
            """
            INSERT INTO disposal_events
            (event_id, approval_id, quarantine_record_id, source_batch_id, source_transfer_id, disposed_quanta,
             authorized_actor_id, authorized_actor_role, executed_by_actor_id, disposal_reason, disposal_method,
             disposal_certificate_ref, event_timestamp, facility_id, storage_class)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event_id, approval_id, quarantine_record_id, qr["source_batch_id"], qr["source_transfer_id"],
                disposed_quanta, app_row["authorizer_actor_id"], app_row["authorizer_role"], actor["actor_id"],
                app_row["disposal_reason"], app_row["disposal_method"], cert, now_iso, qr["facility_id"], qr["storage_class"],
            ),
        )
        resp = {
            "event_id": event_id,
            "quarantine_record": dict(conn.execute("SELECT * FROM quarantine_records WHERE id = ?", (quarantine_record_id,)).fetchone()),
            "approval": dict(conn.execute("SELECT * FROM disposal_approvals WHERE approval_id = ?", (approval_id,)).fetchone()),
            "released_quarantine_vol_ml": rel_vol,
        }
        _save_idempotency(conn, event_id, "DISPOSE_QUARANTINE", p_hash, resp)
        log_audit(conn, actor["actor_id"], actor["actor_role"], "EXECUTE_DISPOSAL", "QUARANTINE", quarantine_record_id, qr["status"], new_qr_st, resp)
        return resp
