"""Return collection, EOD return-approved expiry, return arrival QC split, and disposal revocation services."""

from __future__ import annotations

import secrets
import sqlite3
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from fastapi import HTTPException, status

from app.auth import log_audit, require_permission, utc_now_iso
from app.database import immediate_tx
from app.services.transfer_lifecycle import (
    _assert_conservation,
    _check_capacity_available,
    _save_idempotency,
    check_or_record_idempotency,
    facility_today,
)


def collect_return(
    conn: sqlite3.Connection,
    proposal_id: str,
    batch_slices: List[Dict[str, int]],
    actor: Dict[str, str],
    ref_date: Optional[date] = None,
) -> Dict[str, Any]:
    """Collect approved return stock from recipient, revalidating expiry gate on actual collection date."""
    require_permission(actor, "COLLECT_RETURN")
    with immediate_tx(conn):
        p = conn.execute("SELECT * FROM transfer_proposals WHERE id = ?", (proposal_id,)).fetchone()
        if not p or p["status"] != "RETURN_APPROVED":
            raise HTTPException(status_code=409, detail="Proposal must be in RETURN_APPROVED status")
        med = conn.execute("SELECT * FROM medicines WHERE id = ?", (p["medicine_id"],)).fetchone()
        today = facility_today(conn, p["recipient_facility_id"], ref_date)

        total_col = sum(s["quanta"] for s in batch_slices)
        if total_col <= 0:
            raise HTTPException(status_code=422, detail="Collection quanta must be > 0")

        total_vol = 0
        for s in batch_slices:
            b = conn.execute("SELECT * FROM inventory_batches WHERE id = ? AND facility_id = ?", (s["batch_id"], p["recipient_facility_id"])).fetchone()
            if not b or b["return_approved_stock_quanta"] < s["quanta"]:
                raise HTTPException(status_code=409, detail=f"Insufficient return_approved_stock_quanta in {s['batch_id']}")
            exp_d = date.fromisoformat(b["expiry_date"])
            if today > exp_d or (exp_d - today).days < p["transit_time_days"] + med["min_usable_shelf_life_days"] - 1:
                raise HTTPException(status_code=409, detail="COLLECTION_PAST_LATEST_PERMISSIBLE_DATE: batch expired or fails transit shelf-life gate")
            total_vol += s["quanta"] * b["storage_volume_per_quantum_ml"]

        for s in batch_slices:
            conn.execute(
                "UPDATE inventory_batches SET on_hand_quanta = on_hand_quanta - ?, return_approved_stock_quanta = return_approved_stock_quanta - ? WHERE id = ?",
                (s["quanta"], s["quanta"], s["batch_id"]),
            )
        conn.execute(
            "UPDATE facility_storage_capacities SET used_vol_ml = MAX(0, used_vol_ml - ?) WHERE facility_id = ? AND storage_class = ?",
            (total_vol, p["recipient_facility_id"], p["storage_class"]),
        )
        conn.execute(
            """
            UPDATE facility_storage_capacities
            SET donor_approved_return_reserved_vol_ml = MAX(0, donor_approved_return_reserved_vol_ml - ?),
                donor_in_transit_return_reserved_vol_ml = donor_in_transit_return_reserved_vol_ml + ?
            WHERE facility_id = ? AND storage_class = ?
            """,
            (total_vol, total_vol, p["donor_facility_id"], p["storage_class"]),
        )
        conn.execute(
            """
            UPDATE transfer_proposals
            SET received_good_quanta = received_good_quanta - ?,
                in_transit_return_quanta = in_transit_return_quanta + ?,
                status = 'IN_RETURN_TRANSIT', version = version + 1, updated_at = ?
            WHERE id = ?
            """,
            (total_col, total_col, utc_now_iso(), proposal_id),
        )
        updated = conn.execute("SELECT * FROM transfer_proposals WHERE id = ?", (proposal_id,)).fetchone()
        _assert_conservation(updated)
        log_audit(conn, actor["actor_id"], actor["actor_role"], "COLLECT_RETURN", "TRANSFER", proposal_id, "RETURN_APPROVED", "IN_RETURN_TRANSIT", {"quanta": total_col})
        return dict(updated)


def expire_return_approved_stock(
    conn: sqlite3.Connection,
    proposal_id: str,
    batch_id: str,
    expired_quanta: int,
    event_id: str,
    actor: Dict[str, str],
) -> Dict[str, Any]:
    """Atomically expire uncollected return-approved stock into quarantine and release donor reservation."""
    if actor["actor_role"] != "SYSTEM":
        require_permission(actor, "APPROVE_RETURN")
    payload = {"proposal_id": proposal_id, "batch_id": batch_id, "expired_quanta": expired_quanta}
    with immediate_tx(conn):
        p_hash, cached = check_or_record_idempotency(conn, event_id, "EXPIRE_RETURN_APPROVED_STOCK", payload)
        if cached is not None:
            return cached

        p = conn.execute("SELECT * FROM transfer_proposals WHERE id = ?", (proposal_id,)).fetchone()
        b = conn.execute("SELECT * FROM inventory_batches WHERE id = ?", (batch_id,)).fetchone()
        if not p or not b or b["return_approved_stock_quanta"] < expired_quanta or expired_quanta <= 0:
            raise HTTPException(status_code=409, detail="Invalid batch or insufficient return_approved_stock_quanta")

        v_q = b["storage_volume_per_quantum_ml"]
        exp_vol = expired_quanta * v_q
        conn.execute(
            "UPDATE inventory_batches SET on_hand_quanta = on_hand_quanta - ?, return_approved_stock_quanta = return_approved_stock_quanta - ?, batch_status = 'EXPIRED' WHERE id = ?",
            (expired_quanta, expired_quanta, batch_id),
        )
        conn.execute(
            "UPDATE facility_storage_capacities SET used_vol_ml = MAX(0, used_vol_ml - ?), quarantine_used_vol_ml = quarantine_used_vol_ml + ? WHERE facility_id = ? AND storage_class = ?",
            (exp_vol, exp_vol, b["facility_id"], b["storage_class"]),
        )
        conn.execute(
            "UPDATE facility_storage_capacities SET donor_approved_return_reserved_vol_ml = MAX(0, donor_approved_return_reserved_vol_ml - ?) WHERE facility_id = ? AND storage_class = ?",
            (exp_vol, p["donor_facility_id"], p["storage_class"]),
        )
        qr_id = f"QR-{secrets.token_hex(4).upper()}"
        conn.execute(
            """
            INSERT INTO quarantine_records
            (id, facility_id, medicine_id, storage_class, source_batch_id, source_transfer_id,
             conversion_config_id, conversion_version, storage_volume_per_quantum_ml, reason,
             initial_quanta, disposed_quanta, remaining_quanta, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'EXPIRED_WHILE_RETURN_APPROVED', ?, 0, ?, 'AWAITING_DISPOSAL', ?)
            """,
            (
                qr_id, b["facility_id"], b["medicine_id"], b["storage_class"], batch_id, proposal_id,
                b["conversion_config_id"], b["conversion_version"], v_q, expired_quanta, expired_quanta, utc_now_iso(),
            ),
        )
        resp = {
            "quarantine_record_id": qr_id,
            "expired_quanta": expired_quanta,
            "released_donor_vol_ml": exp_vol,
        }
        _save_idempotency(conn, event_id, "EXPIRE_RETURN_APPROVED_STOCK", p_hash, resp)
        log_audit(conn, actor["actor_id"], actor["actor_role"], "EXPIRE_RETURN_APPROVED_STOCK", "BATCH", batch_id, "RETURN_APPROVED", "EXPIRED", resp)
        return resp


def confirm_return_arrival(
    conn: sqlite3.Connection,
    proposal_id: str,
    event_id: str,
    accepted_quanta: int,
    rejected_quanta: int,
    actor: Dict[str, str],
) -> Dict[str, Any]:
    """Process physical return arrival at donor: QC-accepted restores donor usable stock; QC-rejected enters quarantine."""
    require_permission(actor, "CONFIRM_RETURN_ARRIVAL")
    arrived = accepted_quanta + rejected_quanta
    payload = {"proposal_id": proposal_id, "accepted_quanta": accepted_quanta, "rejected_quanta": rejected_quanta}
    with immediate_tx(conn):
        p_hash, cached = check_or_record_idempotency(conn, event_id, "CONFIRM_RETURN_ARRIVAL", payload)
        if cached is not None:
            return cached

        p = conn.execute("SELECT * FROM transfer_proposals WHERE id = ?", (proposal_id,)).fetchone()
        if not p or arrived <= 0 or arrived > p["in_transit_return_quanta"]:
            raise HTTPException(status_code=409, detail="Arrived return quanta exceeds in_transit_return_quanta")

        allocs = conn.execute("SELECT * FROM transfer_batch_allocations WHERE transfer_id = ?", (proposal_id,)).fetchall()
        v_q = allocs[0]["storage_volume_per_quantum_ml"]
        rel_vol = arrived * v_q
        acc_vol = accepted_quanta * v_q
        rej_vol = rejected_quanta * v_q

        conn.execute(
            "UPDATE facility_storage_capacities SET donor_in_transit_return_reserved_vol_ml = MAX(0, donor_in_transit_return_reserved_vol_ml - ?) WHERE facility_id = ? AND storage_class = ?",
            (rel_vol, p["donor_facility_id"], p["storage_class"]),
        )
        if accepted_quanta > 0:
            src_b = conn.execute("SELECT * FROM inventory_batches WHERE id = ?", (allocs[0]["batch_id"],)).fetchone()
            conn.execute(
                """
                INSERT INTO inventory_batches
                (id, facility_id, medicine_id, parent_batch_id, storage_class, conversion_config_id, conversion_version,
                 storage_volume_per_quantum_ml, on_hand_quanta, manufacturing_date, expiry_date, batch_status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE')
                """,
                (
                    f"BAT-RET-{secrets.token_hex(4).upper()}", p["donor_facility_id"], p["medicine_id"],
                    src_b["id"], p["storage_class"], allocs[0]["conversion_config_id"], allocs[0]["conversion_version"],
                    v_q, accepted_quanta, src_b["manufacturing_date"], src_b["expiry_date"],
                ),
            )
            conn.execute(
                "UPDATE facility_storage_capacities SET used_vol_ml = used_vol_ml + ? WHERE facility_id = ? AND storage_class = ?",
                (acc_vol, p["donor_facility_id"], p["storage_class"]),
            )
        if rejected_quanta > 0:
            conn.execute(
                """
                INSERT INTO quarantine_records
                (id, facility_id, medicine_id, storage_class, source_batch_id, source_transfer_id,
                 conversion_config_id, conversion_version, storage_volume_per_quantum_ml, reason,
                 initial_quanta, disposed_quanta, remaining_quanta, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'QC_REJECTED_RETURN', ?, 0, ?, 'AWAITING_DISPOSAL', ?)
                """,
                (
                    f"QR-{secrets.token_hex(4).upper()}", p["donor_facility_id"], p["medicine_id"], p["storage_class"],
                    allocs[0]["batch_id"], proposal_id, allocs[0]["conversion_config_id"], allocs[0]["conversion_version"],
                    v_q, rejected_quanta, rejected_quanta, utc_now_iso(),
                ),
            )
            conn.execute(
                "UPDATE facility_storage_capacities SET quarantine_used_vol_ml = quarantine_used_vol_ml + ? WHERE facility_id = ? AND storage_class = ?",
                (rej_vol, p["donor_facility_id"], p["storage_class"]),
            )

        new_in_ret = p["in_transit_return_quanta"] - arrived
        new_st = "RECONCILED" if new_in_ret == 0 and p["in_transit_to_recipient_quanta"] == 0 and p["unresolved_discrepancy_quanta"] == 0 else p["status"]
        conn.execute(
            """
            UPDATE transfer_proposals
            SET in_transit_return_quanta = ?, returned_accepted_quanta = returned_accepted_quanta + ?,
                returned_rejected_quanta = returned_rejected_quanta + ?, status = ?, version = version + 1, updated_at = ?
            WHERE id = ?
            """,
            (new_in_ret, accepted_quanta, rejected_quanta, new_st, utc_now_iso(), proposal_id),
        )
        updated = conn.execute("SELECT * FROM transfer_proposals WHERE id = ?", (proposal_id,)).fetchone()
        _assert_conservation(updated)
        resp = dict(updated)
        _save_idempotency(conn, event_id, "CONFIRM_RETURN_ARRIVAL", p_hash, resp)
        log_audit(conn, actor["actor_id"], actor["actor_role"], "CONFIRM_RETURN_ARRIVAL", "TRANSFER", proposal_id, p["status"], new_st, payload)
        return resp


def revoke_disposal_approval(
    conn: sqlite3.Connection,
    approval_id: str,
    reason: str,
    actor: Dict[str, str],
) -> Dict[str, Any]:
    require_permission(actor, "REVOKE_DISPOSAL")
    with immediate_tx(conn):
        app_row = conn.execute("SELECT * FROM disposal_approvals WHERE approval_id = ?", (approval_id,)).fetchone()
        if not app_row:
            raise HTTPException(status_code=404, detail="Disposal approval not found")
        if app_row["status"] in ("CONSUMED", "REVOKED", "EXPIRED"):
            raise HTTPException(status_code=409, detail=f"Cannot revoke approval in status '{app_row['status']}'")
        conn.execute(
            "UPDATE disposal_approvals SET status = 'REVOKED', revoked_by_id = ?, revoked_at = ?, revocation_reason = ? WHERE approval_id = ?",
            (actor["actor_id"], utc_now_iso(), reason, approval_id),
        )
        log_audit(conn, actor["actor_id"], actor["actor_role"], "REVOKE_DISPOSAL", "DISPOSAL_APPROVAL", approval_id, app_row["status"], "REVOKED", {"reason": reason})
        return dict(conn.execute("SELECT * FROM disposal_approvals WHERE approval_id = ?", (approval_id,)).fetchone())
