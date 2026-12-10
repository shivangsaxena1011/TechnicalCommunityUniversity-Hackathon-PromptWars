"""MEDISIGHT AI FastAPI Application."""

from __future__ import annotations

import json
import secrets
from contextlib import asynccontextmanager
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from app.auth import create_session, log_audit, require_permission, resolve_actor, revoke_session, utc_now_iso, verify_password
from app.config import settings
from app.database import get_connection, immediate_tx, init_db
from app.engines.impact import compute_impact_comparison
from app.engines.orchestrator import run_full_pipeline
from app.seed.canonical_seed import seed_database
from app.services.return_expiry_service import (
    collect_return,
    confirm_return_arrival,
    expire_return_approved_stock,
    revoke_disposal_approval,
)
from app.services.transfer_lifecycle import (
    approve_disposal,
    approve_transfer,
    dispatch_transfer,
    execute_disposal,
    receive_transfer,
    redirect_return_to_alternate,
    reject_or_cancel_transfer,
)


def get_db():
    conn = get_connection(settings.db_path)
    try:
        yield conn
    finally:
        conn.close()


def current_actor(authorization: Optional[str] = Header(default=None), conn=Depends(get_db)) -> Dict[str, str]:
    return resolve_actor(conn, authorization)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db(settings.db_path)
    conn = get_connection(settings.db_path)
    try:
        cnt = conn.execute("SELECT COUNT(*) FROM facilities").fetchone()[0]
        if cnt == 0:
            with immediate_tx(conn):
                today = seed_database(conn)
                run_full_pipeline(conn, ref_date=today, replace_pending=True)
    finally:
        conn.close()
    yield


app = FastAPI(title="MEDISIGHT AI", version="4.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
    response.headers["X-Permitted-Cross-Domain-Policies"] = "none"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "img-src 'self' data: https://*.tile.openstreetmap.org; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; "
        "frame-ancestors 'none'; base-uri 'self'"
    )
    if request.url.path.startswith("/api/v1/auth/"):
        response.headers["Cache-Control"] = "no-store"
    return response


# --- DTOs ---
class LoginReq(BaseModel):
    username: str = Field(..., min_length=1, max_length=100)
    password: str = Field(..., min_length=1, max_length=200)


class DemoSwitchReq(BaseModel):
    role: str = Field(..., min_length=1, max_length=50)


class ConfigPatchReq(BaseModel):
    currency_code: Optional[str] = Field(default=None, min_length=1, max_length=10)
    currency_symbol: Optional[str] = Field(default=None, min_length=1, max_length=5)
    date_format: Optional[str] = Field(default=None, min_length=4, max_length=20)


class RejectCancelReq(BaseModel):
    reason: str = Field(default="Operational adjustment", min_length=1, max_length=500)


class ReceiveReq(BaseModel):
    event_id: str = Field(..., min_length=1, max_length=128)
    received_good_quanta: int = Field(..., ge=0)
    discrepancy_quanta: int = Field(default=0, ge=0)
    may_still_arrive: bool = True


class SimulationEventReq(BaseModel):
    event_type: str = Field(..., min_length=1, max_length=64)  # DEMAND_SPIKE | SUPPLIER_DELAY | FACILITY_OUTAGE | BATCH_EXPIRY_ACCELERATION | MULTI_FACILITY_SHORTAGE | ROUTE_DISRUPTION
    target_id: Optional[str] = Field(default=None, max_length=64)
    magnitude: Optional[float] = Field(default=None, gt=0, le=1000)


class DisposalApproveReq(BaseModel):
    quarantine_record_id: str = Field(..., min_length=1, max_length=64)
    approved_quanta: int = Field(..., gt=0)
    disposal_reason: str = Field(..., min_length=1, max_length=500)
    disposal_method: str = Field(..., min_length=1, max_length=128)
    permitted_executor_role: str = Field(default="LOGISTICS_OPERATOR", min_length=1, max_length=50)


class DisposalExecuteReq(BaseModel):
    event_id: str = Field(..., min_length=1, max_length=128)
    approval_id: str = Field(..., min_length=1, max_length=64)
    quarantine_record_id: str = Field(..., min_length=1, max_length=64)
    disposed_quanta: int = Field(..., gt=0)
    disposal_certificate_ref: str = Field(..., min_length=1, max_length=128)


# --- Auth Endpoints ---
@app.post("/api/v1/auth/login")
def login(req: LoginReq, conn=Depends(get_db)):
    row = conn.execute("SELECT * FROM users WHERE username = ? AND is_active = 1", (req.username,)).fetchone()
    if not row or not verify_password(req.password, row["password_hash"], row["password_salt"]):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    with immediate_tx(conn):
        tok = create_session(conn, row["id"], row["role"])
    return {"token": tok, "actor_id": row["id"], "role": row["role"], "username": row["username"]}


@app.post("/api/v1/auth/demo-switch")
def demo_switch(req: DemoSwitchReq, conn=Depends(get_db)):
    if not settings.demo_mode:
        raise HTTPException(status_code=403, detail="Demo role switching is disabled")
    row = conn.execute("SELECT * FROM users WHERE role = ? AND is_active = 1 LIMIT 1", (req.role,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"No active user for role {req.role}")
    with immediate_tx(conn):
        tok = create_session(conn, row["id"], row["role"])
    return {"token": tok, "actor_id": row["id"], "role": row["role"], "username": row["username"]}


@app.post("/api/v1/auth/logout")
def logout(actor=Depends(current_actor), conn=Depends(get_db)):
    with immediate_tx(conn):
        revoke_session(conn, actor["token"])
    return {"status": "revoked"}


# --- Health & Config ---
@app.get("/api/v1/health")
def health(conn=Depends(get_db)):
    ev_cnt = conn.execute("SELECT COUNT(*) FROM simulation_events WHERE is_active = 1").fetchone()[0]
    return {"status": "ok", "version": "4.1.0", "active_simulation_events": ev_cnt}


@app.get("/api/v1/config")
def get_config(conn=Depends(get_db)):
    row = conn.execute("SELECT * FROM localization_config WHERE id = 1").fetchone()
    return dict(row) if row else {"currency_code": "INR", "currency_symbol": "₹", "date_format": "YYYY-MM-DD"}


@app.patch("/api/v1/config")
def patch_config(req: ConfigPatchReq, actor=Depends(current_actor), conn=Depends(get_db)):
    require_permission(actor, "UPDATE_CONFIG")
    with immediate_tx(conn):
        cur = dict(conn.execute("SELECT * FROM localization_config WHERE id = 1").fetchone())
        cc = req.currency_code or cur["currency_code"]
        cs = req.currency_symbol or cur["currency_symbol"]
        df = req.date_format or cur["date_format"]
        conn.execute("UPDATE localization_config SET currency_code=?, currency_symbol=?, date_format=? WHERE id=1", (cc, cs, df))
        log_audit(conn, actor["actor_id"], actor["actor_role"], "UPDATE_CONFIG", "CONFIG", "1", None, None, {"currency_code": cc})
    return {"currency_code": cc, "currency_symbol": cs, "date_format": df}


# --- Dashboard & Intelligence Read APIs ---
@app.get("/api/v1/dashboard/overview")
def dashboard_overview(conn=Depends(get_db)):
    facilities = [dict(r) for r in conn.execute("SELECT * FROM facilities ORDER BY id").fetchall()]
    medicines = [dict(r) for r in conn.execute("SELECT * FROM medicines ORDER BY id").fetchall()]
    forecasts = [dict(r) for r in conn.execute("SELECT * FROM forecast_results").fetchall()]
    risks = [dict(r) for r in conn.execute("SELECT * FROM risk_assessments ORDER BY overall_score DESC").fetchall()]
    batches = [dict(r) for r in conn.execute("SELECT * FROM inventory_batches").fetchall()]
    pending_props = conn.execute("SELECT COUNT(*) FROM transfer_proposals WHERE status = 'PENDING'").fetchone()[0]
    imm_pos = conn.execute("SELECT COUNT(*) FROM purchase_orders WHERE status = 'RECOMMENDED' AND priority = 'IMMEDIATE'").fetchone()[0]

    today = date.today()
    expiry_risk_units = sum(
        max(0, b["on_hand_quanta"] - b["reserved_outbound_quanta"] - b["return_approved_stock_quanta"])
        for b in batches
        if b["batch_status"] != "EXPIRED" and (date.fromisoformat(b["expiry_date"]) - today).days <= 30
    )
    crit_alerts = sum(1 for f in forecasts if f["risk_class"] in ("CRITICAL", "HIGH"))

    forecast_map = {(x["facility_id"], x["medicine_id"]): x for x in forecasts}
    risk_map = {(x["facility_id"], x["medicine_id"]): x for x in risks}
    atp_map: Dict[tuple, int] = {}
    for b in batches:
        if b["batch_status"] != "EXPIRED":
            key = (b["facility_id"], b["medicine_id"])
            atp_map[key] = atp_map.get(key, 0) + max(0, b["on_hand_quanta"] - b["reserved_outbound_quanta"] - b["return_approved_stock_quanta"])

    matrix: List[Dict[str, Any]] = []
    for m in medicines:
        row_data: Dict[str, Any] = {"medicine_id": m["id"], "medicine_name": m["name"], "unit": m["quantity_unit"], "facilities": {}}
        for f in facilities:
            key = (f["id"], m["id"])
            atp = atp_map.get(key, 0)
            fc = forecast_map.get(key)
            rk = risk_map.get(key)
            row_data["facilities"][f["id"]] = {
                "facility_name": f["name"],
                "available_quanta": atp,
                "days_remaining": fc["days_remaining"] if fc else 0,
                "risk_class": fc["risk_class"] if fc else "UNKNOWN",
                "risk_score": rk["overall_score"] if rk else 0,
            }
        matrix.append(row_data)

    return {
        "kpis": {
            "total_facilities": len(facilities),
            "medicines_monitored": len(medicines),
            "critical_shortage_alerts": crit_alerts,
            "expiry_risk_units": expiry_risk_units,
            "pending_transfer_proposals": pending_props,
            "immediate_procurement_alerts": imm_pos,
        },
        "inventory_matrix": matrix,
        "top_risks": risks[:5],
    }


@app.get("/api/v1/inventory/batches")
def list_batches(facility_id: Optional[str] = None, medicine_id: Optional[str] = None, conn=Depends(get_db)):
    sql = """
        SELECT b.*, m.name AS medicine_name, m.quantity_unit, f.name AS facility_name
        FROM inventory_batches b
        JOIN medicines m ON m.id = b.medicine_id
        JOIN facilities f ON f.id = b.facility_id
        WHERE 1=1
    """
    params: List[Any] = []
    if facility_id:
        sql += " AND b.facility_id = ?"
        params.append(facility_id)
    if medicine_id:
        sql += " AND b.medicine_id = ?"
        params.append(medicine_id)
    sql += " ORDER BY b.expiry_date ASC"
    rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
    for r in rows:
        r["available_to_promise_quanta"] = max(0, r["on_hand_quanta"] - r["reserved_outbound_quanta"] - r["return_approved_stock_quanta"])
    caps = [dict(r) for r in conn.execute("SELECT * FROM facility_storage_capacities").fetchall()]
    return {"batches": rows, "storage_capacities": caps}


@app.get("/api/v1/forecasts")
def list_forecasts(conn=Depends(get_db)):
    rows = [dict(r) for r in conn.execute("SELECT * FROM forecast_results ORDER BY days_remaining ASC").fetchall()]
    for r in rows:
        r["trajectory"] = json.loads(r.pop("trajectory_json"))
    return {
        "forecasts": rows,
        "synthetic_data_disclaimer": "Holdout/CV metrics evaluate fit on synthetic 60-day history; they do not represent real-world clinical predictive accuracy.",
    }


@app.get("/api/v1/expiry/analysis")
def expiry_analysis(conn=Depends(get_db)):
    today = date.today()
    batches = [dict(r) for r in conn.execute(
        """
        SELECT b.*, m.name AS medicine_name, m.unit_cost_inr, f.name AS facility_name
        FROM inventory_batches b
        JOIN medicines m ON m.id = b.medicine_id
        JOIN facilities f ON f.id = b.facility_id
        ORDER BY b.expiry_date ASC
        """
    ).fetchall()]
    forecast_burn = {
        (r["facility_id"], r["medicine_id"]): r["predicted_daily_demand"]
        for r in conn.execute("SELECT facility_id, medicine_id, predicted_daily_demand FROM forecast_results").fetchall()
    }
    items = []
    for b in batches:
        days_left = (date.fromisoformat(b["expiry_date"]) - today).days
        burn = forecast_burn.get((b["facility_id"], b["medicine_id"]), 0.0)
        atp = max(0, b["on_hand_quanta"] - b["reserved_outbound_quanta"] - b["return_approved_stock_quanta"])
        est_use = int(burn * max(0, days_left))
        at_risk = max(0, atp - est_use)
        items.append({
            "batch_id": b["id"],
            "facility_id": b["facility_id"],
            "facility_name": b["facility_name"],
            "medicine_id": b["medicine_id"],
            "medicine_name": b["medicine_name"],
            "available_quanta": atp,
            "expiry_date": b["expiry_date"],
            "days_to_expiry": days_left,
            "units_at_risk": at_risk,
            "financial_exposure_inr": round(at_risk * b["unit_cost_inr"], 2),
            "status": "CONFIRMED_EXPIRED" if days_left <= 0 else ("CRITICAL" if days_left <= 7 else ("HIGH" if days_left <= 30 else "LOW")),
        })
    quarantine = [dict(r) for r in conn.execute("SELECT * FROM quarantine_records ORDER BY created_at DESC").fetchall()]
    return {"expiry_items": items, "quarantine_records": quarantine}


@app.get("/api/v1/risk/assessments")
def list_risks(conn=Depends(get_db)):
    rows = [dict(r) for r in conn.execute("SELECT * FROM risk_assessments ORDER BY overall_score DESC").fetchall()]
    return {"risk_assessments": rows}


@app.get("/api/v1/redistribution/proposals")
def list_proposals(conn=Depends(get_db)):
    props = [dict(r) for r in conn.execute("SELECT * FROM transfer_proposals ORDER BY created_at DESC").fetchall()]
    allocs_by_tid: Dict[str, List[Dict[str, Any]]] = {}
    for a in conn.execute("SELECT * FROM transfer_batch_allocations").fetchall():
        allocs_by_tid.setdefault(a["transfer_id"], []).append(dict(a))
    for p in props:
        p["batch_allocations"] = allocs_by_tid.get(p["id"], [])
    return {"proposals": props}


@app.post("/api/v1/redistribution/optimize")
def trigger_optimize(actor=Depends(current_actor), conn=Depends(get_db)):
    require_permission(actor, "OPTIMIZE")
    with immediate_tx(conn):
        res = run_full_pipeline(conn, replace_pending=True)
    return {"status": "optimized", **res}


@app.post("/api/v1/redistribution/proposals/{proposal_id}/approve")
def api_approve_transfer(proposal_id: str, actor=Depends(current_actor), conn=Depends(get_db)):
    return approve_transfer(conn, proposal_id, actor)


@app.post("/api/v1/redistribution/proposals/{proposal_id}/reject")
def api_reject_transfer(proposal_id: str, req: RejectCancelReq, actor=Depends(current_actor), conn=Depends(get_db)):
    return reject_or_cancel_transfer(conn, proposal_id, "REJECT", req.reason, actor)


@app.post("/api/v1/redistribution/proposals/{proposal_id}/cancel")
def api_cancel_transfer(proposal_id: str, req: RejectCancelReq, actor=Depends(current_actor), conn=Depends(get_db)):
    return reject_or_cancel_transfer(conn, proposal_id, "CANCEL", req.reason, actor)


@app.post("/api/v1/redistribution/proposals/{proposal_id}/dispatch")
def api_dispatch_transfer(proposal_id: str, actor=Depends(current_actor), conn=Depends(get_db)):
    return dispatch_transfer(conn, proposal_id, actor)


@app.post("/api/v1/redistribution/proposals/{proposal_id}/receive")
def api_receive_transfer(proposal_id: str, req: ReceiveReq, actor=Depends(current_actor), conn=Depends(get_db)):
    return receive_transfer(conn, proposal_id, req.event_id, req.received_good_quanta, req.discrepancy_quanta, req.may_still_arrive, actor)


@app.get("/api/v1/procurement/recommendations")
def list_procurement(conn=Depends(get_db)):
    pos = [dict(r) for r in conn.execute(
        """
        SELECT po.*, m.name AS medicine_name, f.name AS facility_name, s.name AS supplier_name, s.base_lead_time_days
        FROM purchase_orders po
        JOIN medicines m ON m.id = po.medicine_id
        JOIN facilities f ON f.id = po.facility_id
        JOIN suppliers s ON s.id = po.supplier_id
        ORDER BY CASE po.priority WHEN 'IMMEDIATE' THEN 1 WHEN 'REDISTRIBUTION_FIRST' THEN 2 WHEN 'PLANNED' THEN 3 ELSE 4 END
        """
    ).fetchall()]
    return {"recommendations": pos}


@app.get("/api/v1/decisions/traces")
def list_decisions(conn=Depends(get_db)):
    rows = [dict(r) for r in conn.execute("SELECT * FROM decision_explanations").fetchall()]
    for r in rows:
        r["evidence"] = json.loads(r.pop("evidence_json"))
        r["alternatives_rejected"] = json.loads(r.pop("alternatives_rejected_json"))
        r["expected_impact"] = json.loads(r.pop("expected_impact_json"))
        r["decision_trace"] = json.loads(r.pop("decision_trace_json"))
    return {"decisions": rows}


@app.get("/api/v1/impact/comparison")
def impact_comparison(conn=Depends(get_db)):
    forecasts = [dict(r) for r in conn.execute("SELECT * FROM forecast_results").fetchall()]
    medicines = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM medicines").fetchall()}
    suppliers = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM suppliers").fetchall()}
    batches = [dict(r) for r in conn.execute("SELECT * FROM inventory_batches").fetchall()]
    proposals = [dict(r) for r in conn.execute("SELECT * FROM transfer_proposals").fetchall()]
    for p in proposals:
        p["unit_cost_inr"] = medicines[p["medicine_id"]]["unit_cost_inr"]

    today = date.today()
    pair_states = []
    for fc in forecasts:
        fid, mid = fc["facility_id"], fc["medicine_id"]
        m = medicines[mid]
        sup = suppliers[m["primary_supplier_id"]]
        traj = json.loads(fc["trajectory_json"])
        d_sched = [t.get("d_phys_quanta", 0) for t in traj]
        usable = sum(
            max(0, b["on_hand_quanta"] - b["reserved_outbound_quanta"] - b["return_approved_stock_quanta"])
            for b in batches
            if b["facility_id"] == fid and b["medicine_id"] == mid and b["batch_status"] != "EXPIRED"
        )
        exp_units = sum(
            max(0, (b["on_hand_quanta"] - b["reserved_outbound_quanta"]) - int(fc["predicted_daily_demand"] * max(0, (date.fromisoformat(b["expiry_date"]) - today).days)))
            for b in batches
            if b["facility_id"] == fid and b["medicine_id"] == mid and b["batch_status"] != "EXPIRED"
        )
        pair_states.append({
            "facility_id": fid,
            "medicine_id": mid,
            "usable_quanta": usable,
            "d_phys_schedule": d_sched,
            "lead_time_days": sup["base_lead_time_days"],
            "unit_cost_inr": m["unit_cost_inr"],
            "expiry_excess_quanta": exp_units,
        })

    comp = compute_impact_comparison(pair_states, proposals, horizon_days=14)
    return comp.__dict__


@app.get("/api/v1/simulation/twin")
def digital_twin_state(conn=Depends(get_db)):
    facilities = [dict(r) for r in conn.execute("SELECT * FROM facilities").fetchall()]
    risks = [dict(r) for r in conn.execute("SELECT * FROM risk_assessments").fetchall()]
    batches = [dict(r) for r in conn.execute("SELECT * FROM inventory_batches").fetchall()]
    routes = [dict(r) for r in conn.execute("SELECT * FROM transportation_routes").fetchall()]
    proposals = [dict(r) for r in conn.execute("SELECT * FROM transfer_proposals WHERE status IN ('PENDING','APPROVED','IN_TRANSIT')").fetchall()]
    events = [dict(r) for r in conn.execute("SELECT * FROM simulation_events WHERE is_active = 1").fetchall()]

    for f in facilities:
        f_risks = [r for r in risks if r["facility_id"] == f["id"]]
        max_risk = max((r["overall_score"] for r in f_risks), default=0.0)
        f["max_risk_score"] = max_risk
        f["status_badge"] = "OFFLINE" if not f["is_active"] else ("CRITICAL" if max_risk >= 70 else ("WARNING" if max_risk >= 45 else "HEALTHY"))
        f["total_stock_quanta"] = sum(b["on_hand_quanta"] for b in batches if b["facility_id"] == f["id"])

    return {"facilities": facilities, "routes": routes, "active_transfers": proposals, "active_events": events}


@app.post("/api/v1/simulation/event")
def inject_simulation_event(req: SimulationEventReq, actor=Depends(current_actor), conn=Depends(get_db)):
    require_permission(actor, "SIMULATE")
    before = dashboard_overview(conn)
    with immediate_tx(conn):
        ev_id = f"SIM-{secrets.token_hex(4).upper()}"
        cutoff_14d = (date.today() - timedelta(days=14)).isoformat()
        if req.event_type == "DEMAND_SPIKE":
            mult = req.magnitude or 1.40
            if req.target_id:
                conn.execute("UPDATE consumption_history SET quantity_consumed = quantity_consumed * ?, is_simulated_spike = 1 WHERE facility_id = ? AND date >= ?", (mult, req.target_id, cutoff_14d))
            else:
                conn.execute("UPDATE consumption_history SET quantity_consumed = quantity_consumed * ?, is_simulated_spike = 1 WHERE date >= ?", (mult, cutoff_14d))
        elif req.event_type == "SUPPLIER_DELAY":
            add_days = int(req.magnitude or 7)
            conn.execute("UPDATE suppliers SET base_lead_time_days = base_lead_time_days + ?", (add_days,))
        elif req.event_type == "FACILITY_OUTAGE":
            fid = req.target_id or "FAC-C"
            conn.execute("UPDATE facilities SET is_active = 0 WHERE id = ?", (fid,))
        elif req.event_type == "BATCH_EXPIRY_ACCELERATION":
            days_pull = int(req.magnitude or 10)
            bid = req.target_id or "BAT-B-X1"
            b = conn.execute("SELECT expiry_date FROM inventory_batches WHERE id = ?", (bid,)).fetchone()
            if b:
                new_exp_dt = date.fromisoformat(b["expiry_date"]) - timedelta(days=days_pull)
                new_exp = new_exp_dt.isoformat()
                new_status = "EXPIRED" if new_exp_dt <= date.today() else "NEAR_EXPIRY"
                conn.execute("UPDATE inventory_batches SET expiry_date = ?, batch_status = ? WHERE id = ?", (new_exp, new_status, bid))
        elif req.event_type == "MULTI_FACILITY_SHORTAGE":
            conn.execute("UPDATE consumption_history SET quantity_consumed = quantity_consumed * 1.5, is_simulated_spike = 1 WHERE facility_id IN ('FAC-A', 'FAC-C') AND date >= ?", (cutoff_14d,))
        elif req.event_type == "ROUTE_DISRUPTION":
            rid = req.target_id or "RTE-B-A"
            conn.execute("UPDATE transportation_routes SET is_available = 0 WHERE id = ?", (rid,))
        else:
            raise HTTPException(status_code=422, detail=f"Unknown simulation event_type '{req.event_type}'")

        conn.execute(
            "INSERT INTO simulation_events (id, event_type, target_id, parameters_json, applied_at, is_active) VALUES (?, ?, ?, ?, ?, 1)",
            (ev_id, req.event_type, req.target_id, json.dumps({"magnitude": req.magnitude}), utc_now_iso()),
        )
        run_full_pipeline(conn, replace_pending=True)
        log_audit(conn, actor["actor_id"], actor["actor_role"], "SIMULATE_EVENT", "SIMULATION", ev_id, None, req.event_type, {"target": req.target_id})

    after = dashboard_overview(conn)
    return {"event_id": ev_id, "event_type": req.event_type, "before": before["kpis"], "after": after["kpis"]}


@app.post("/api/v1/simulation/reset")
def reset_simulation(actor=Depends(current_actor), conn=Depends(get_db)):
    require_permission(actor, "SIMULATE")
    with immediate_tx(conn):
        today = seed_database(conn)
        run_full_pipeline(conn, ref_date=today, replace_pending=True)
        # Re-issue token for current actor so session stays valid after reset!
        new_tok = create_session(conn, actor["actor_id"], actor["actor_role"])
    return {"status": "reset_complete", "new_token": new_tok}


@app.post("/api/v1/quarantine/disposals/approve")
def api_approve_disposal(req: DisposalApproveReq, actor=Depends(current_actor), conn=Depends(get_db)):
    return approve_disposal(conn, req.quarantine_record_id, req.approved_quanta, req.disposal_reason, req.disposal_method, req.permitted_executor_role, actor)


@app.post("/api/v1/quarantine/disposals/execute")
def api_execute_disposal(req: DisposalExecuteReq, actor=Depends(current_actor), conn=Depends(get_db)):
    return execute_disposal(conn, req.event_id, req.approval_id, req.quarantine_record_id, req.disposed_quanta, req.disposal_certificate_ref, actor)


@app.get("/api/v1/audit-logs")
def list_audit_logs(actor=Depends(current_actor), conn=Depends(get_db)):
    require_permission(actor, "VIEW")
    rows = [dict(r) for r in conn.execute("SELECT * FROM audit_logs ORDER BY timestamp DESC LIMIT 100").fetchall()]
    return {"audit_logs": rows}
