"""Integration & lifecycle tests for RBAC, concurrency, partial receipts, returns, expiry, redirection, and disposal."""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.database import get_connection, immediate_tx, init_db
from app.engines.orchestrator import run_full_pipeline
from app.main import app
from app.seed.canonical_seed import seed_database
from app.services.return_expiry_service import (
    collect_return,
    confirm_return_arrival,
    expire_return_approved_stock,
    revoke_disposal_approval,
)
from app.services.transfer_lifecycle import (
    approve_disposal,
    approve_return,
    approve_transfer,
    dispatch_transfer,
    execute_disposal,
    receive_transfer,
    redirect_return_to_alternate,
)


@pytest.fixture()
def client(tmp_path):
    db_file = str(tmp_path / "test_medisight.db")
    settings.db_path = db_file
    init_db(db_file)
    conn = get_connection(db_file)
    with immediate_tx(conn):
        today = seed_database(conn)
        run_full_pipeline(conn, ref_date=today, replace_pending=True)
    conn.close()
    with TestClient(app) as c:
        yield c


def _auth_header(client: TestClient, role: str) -> dict:
    res = client.post("/api/v1/auth/demo-switch", json={"role": role})
    assert res.status_code == 200
    return {"Authorization": f"Bearer {res.json()['token']}"}


def test_api_overview_and_canonical_scenario(client: TestClient):
    res = client.get("/api/v1/dashboard/overview")
    assert res.status_code == 200
    data = res.json()
    assert data["kpis"]["total_facilities"] == 3
    assert data["kpis"]["medicines_monitored"] == 3
    assert data["kpis"]["pending_transfer_proposals"] >= 1

    props = client.get("/api/v1/redistribution/proposals").json()["proposals"]
    med_x_prop = next(p for p in props if p["medicine_id"] == "MED-X" and p["recipient_facility_id"] == "FAC-A")
    assert med_x_prop["donor_facility_id"] == "FAC-B"
    assert med_x_prop["proposed_quanta"] <= 82


def test_rbac_blocks_unauthorized_and_spoofed_headers(client: TestClient):
    props = client.get("/api/v1/redistribution/proposals").json()["proposals"]
    pid = props[0]["id"]

    # Missing Bearer token -> 401 even with spoofed X-Actor-Role
    r_no_auth = client.post(f"/api/v1/redistribution/proposals/{pid}/approve", headers={"X-Actor-Role": "REGIONAL_ADMIN"})
    assert r_no_auth.status_code == 401

    # LOGISTICS_OPERATOR cannot approve -> 403
    log_hdr = _auth_header(client, "LOGISTICS_OPERATOR")
    r_forbid = client.post(f"/api/v1/redistribution/proposals/{pid}/approve", headers=log_hdr)
    assert r_forbid.status_code == 403


def test_full_lifecycle_partial_receipt_return_expiry_redirect_and_disposal(client: TestClient):
    admin_hdr = _auth_header(client, "REGIONAL_ADMIN")
    log_hdr = _auth_header(client, "LOGISTICS_OPERATOR")

    props = client.get("/api/v1/redistribution/proposals").json()["proposals"]
    med_x = next(p for p in props if p["medicine_id"] == "MED-X" and p["recipient_facility_id"] == "FAC-A")
    pid = med_x["id"]
    qty = med_x["proposed_quanta"]

    # 1. Approve & duplicate approval -> 409
    r_app = client.post(f"/api/v1/redistribution/proposals/{pid}/approve", headers=admin_hdr)
    assert r_app.status_code == 200
    r_dup = client.post(f"/api/v1/redistribution/proposals/{pid}/approve", headers=admin_hdr)
    assert r_dup.status_code == 409

    # 2. Dispatch retains recipient committed_inbound_vol
    r_disp = client.post(f"/api/v1/redistribution/proposals/{pid}/dispatch", headers=log_hdr)
    assert r_disp.status_code == 200
    assert r_disp.json()["dispatched_quanta"] == qty

    # 3. Partial receipt (half now, half still in transit) + delayed arrival
    part1 = max(1, qty // 2)
    part2 = qty - part1
    r_rcv1 = client.post(
        f"/api/v1/redistribution/proposals/{pid}/receive",
        json={"event_id": "ev-rcv-1", "received_good_quanta": part1, "discrepancy_quanta": 0, "may_still_arrive": True},
        headers=log_hdr,
    )
    assert r_rcv1.status_code == 200
    assert r_rcv1.json()["status"] == "PARTIAL_RECEIVED"
    assert r_rcv1.json()["in_transit_to_recipient_quanta"] == part2

    # Idempotent replay
    r_rcv1_dup = client.post(
        f"/api/v1/redistribution/proposals/{pid}/receive",
        json={"event_id": "ev-rcv-1", "received_good_quanta": part1, "discrepancy_quanta": 0, "may_still_arrive": True},
        headers=log_hdr,
    )
    assert r_rcv1_dup.status_code == 200
    assert r_rcv1_dup.json()["received_good_quanta"] == part1

    # Conflicting idempotency replay -> 409
    r_rcv1_bad = client.post(
        f"/api/v1/redistribution/proposals/{pid}/receive",
        json={"event_id": "ev-rcv-1", "received_good_quanta": part1 + 1, "discrepancy_quanta": 0, "may_still_arrive": True},
        headers=log_hdr,
    )
    assert r_rcv1_bad.status_code == 409

    # Delayed arrival of remaining
    if part2 > 0:
        r_rcv2 = client.post(
            f"/api/v1/redistribution/proposals/{pid}/receive",
            json={"event_id": "ev-rcv-2", "received_good_quanta": part2, "discrepancy_quanta": 0, "may_still_arrive": True},
            headers=log_hdr,
        )
        assert r_rcv2.status_code == 200
        assert r_rcv2.json()["status"] == "RECEIVED"


def test_simulation_event_and_reset(client: TestClient):
    admin_hdr = _auth_header(client, "REGIONAL_ADMIN")
    r_sim = client.post("/api/v1/simulation/event", json={"event_type": "DEMAND_SPIKE", "target_id": "FAC-A", "magnitude": 1.4}, headers=admin_hdr)
    assert r_sim.status_code == 200
    assert r_sim.json()["event_type"] == "DEMAND_SPIKE"

    r_rst = client.post("/api/v1/simulation/reset", headers=admin_hdr)
    assert r_rst.status_code == 200
    assert r_rst.json()["status"] == "reset_complete"


def test_return_expiry_redirection_and_two_person_disposal(tmp_path):
    """Direct service-layer verification of return reservation, expiry, redirection, and 2-person disposal."""
    db_file = str(tmp_path / "svc_test.db")
    init_db(db_file)
    conn = get_connection(db_file)
    with immediate_tx(conn):
        today = seed_database(conn, ref_date=date(2026, 12, 6))
        run_full_pipeline(conn, ref_date=today, replace_pending=True)

    admin = {"actor_id": "USR-ADMIN", "actor_role": "REGIONAL_ADMIN"}
    log_op = {"actor_id": "USR-LOG-1", "actor_role": "LOGISTICS_OPERATOR"}

    # Create and receive a 20-unit transfer from FAC-B to FAC-A
    prop = conn.execute("SELECT id FROM transfer_proposals WHERE medicine_id='MED-X' AND recipient_facility_id='FAC-A' LIMIT 1").fetchone()
    pid = prop["id"]
    approve_transfer(conn, pid, admin, ref_date=today)
    dispatch_transfer(conn, pid, log_op, ref_date=today)
    p_row = conn.execute("SELECT dispatched_quanta FROM transfer_proposals WHERE id=?", (pid,)).fetchone()
    d_q = p_row["dispatched_quanta"]
    receive_transfer(conn, pid, "ev-s-1", d_q, 0, True, log_op, ref_date=today + timedelta(days=1))

    # Find received batch at FAC-A
    rec_b = conn.execute("SELECT * FROM inventory_batches WHERE facility_id='FAC-A' AND medicine_id='MED-X' AND parent_batch_id IS NOT NULL LIMIT 1").fetchone()
    ret_q = min(10, rec_b["on_hand_quanta"])
    approve_return(conn, pid, [{"batch_id": rec_b["id"], "quanta": ret_q}], (today + timedelta(days=2)).isoformat(), admin, ref_date=today + timedelta(days=1))

    # Verify ATP reduced by ret_q
    rec_b_after = conn.execute("SELECT * FROM inventory_batches WHERE id=?", (rec_b["id"],)).fetchone()
    assert rec_b_after["return_approved_stock_quanta"] == ret_q

    # Expire 4 units of return-approved stock into quarantine
    exp_res = expire_return_approved_stock(conn, pid, rec_b["id"], 4, "ev-exp-1", admin)
    qr_id = exp_res["quarantine_record_id"]

    # Collect remaining ret_q - 4 and redirect to FAC-C (CONTROLLED vault 220 mL)
    rem_ret = ret_q - 4
    if rem_ret > 0:
        collect_return(conn, pid, [{"batch_id": rec_b["id"], "quanta": rem_ret}], log_op, ref_date=today + timedelta(days=2))
        redir = redirect_return_to_alternate(conn, pid, "ev-redir-1", rem_ret, "FAC-C", "CONTROLLED", "SCAN-C-1", admin, ref_date=today + timedelta(days=2))
        assert redir["parent_leg"]["cancelled_quanta"] == rem_ret
        assert redir["child_leg"]["in_transit_to_recipient_quanta"] == rem_ret

    # Two-person disposal: Admin approves 4, Admin CANNOT execute (403), Logistics executes 3 -> 1 left
    dapp = approve_disposal(conn, qr_id, 4, "EXPIRED_STOCK", "INCINERATION", "LOGISTICS_OPERATOR", admin)
    with pytest.raises(Exception):
        execute_disposal(conn, "ev-d-fail", dapp["approval_id"], qr_id, 3, "CERT-1", admin)
    d_ok = execute_disposal(conn, "ev-d-ok", dapp["approval_id"], qr_id, 3, "CERT-1", log_op)
    assert d_ok["quarantine_record"]["remaining_quanta"] == 1
    assert d_ok["approval"]["remaining_approved_quanta"] == 1
    conn.close()


def test_security_headers_input_validation_and_session_revocation(client: TestClient):
    # Security headers on health and auth endpoints
    r_health = client.get("/api/v1/health")
    assert r_health.status_code == 200
    assert r_health.headers.get("x-content-type-options") == "nosniff"
    assert r_health.headers.get("x-frame-options") == "DENY"
    assert r_health.headers.get("referrer-policy") == "strict-origin-when-cross-origin"

    r_auth = client.post("/api/v1/auth/demo-switch", json={"role": "AUDITOR"})
    assert r_auth.status_code == 200
    assert r_auth.headers.get("cache-control") == "no-store"
    aud_hdr = {"Authorization": f"Bearer {r_auth.json()['token']}"}

    # Audit logs require authentication
    assert client.get("/api/v1/audit-logs").status_code == 401
    assert client.get("/api/v1/audit-logs", headers=aud_hdr).status_code == 200

    # Logout revokes session token
    assert client.post("/api/v1/auth/logout", headers=aud_hdr).status_code == 200
    assert client.get("/api/v1/audit-logs", headers=aud_hdr).status_code == 401

    # Pydantic bounds reject negative or zero invalid quantities
    admin_hdr = _auth_header(client, "REGIONAL_ADMIN")
    props = client.get("/api/v1/redistribution/proposals").json()["proposals"]
    pid = props[0]["id"]
    r_neg = client.post(
        f"/api/v1/redistribution/proposals/{pid}/receive",
        json={"event_id": "ev-neg", "received_good_quanta": -5, "discrepancy_quanta": 0},
        headers=admin_hdr,
    )
    assert r_neg.status_code == 422

    r_zero_disp = client.post(
        "/api/v1/quarantine/disposals/approve",
        json={
            "quarantine_record_id": "QR-1",
            "approved_quanta": 0,
            "disposal_reason": "EXPIRED",
            "disposal_method": "INCINERATION",
        },
        headers=admin_hdr,
    )
    assert r_zero_disp.status_code == 422


def test_login_endpoint_valid_and_invalid_credentials(client: TestClient):
    r_ok = client.post("/api/v1/auth/login", json={"username": "admin_regional", "password": "admin123"})
    assert r_ok.status_code == 200
    body = r_ok.json()
    assert body["role"] == "REGIONAL_ADMIN"
    assert body["username"] == "admin_regional"
    assert len(body["token"]) > 10

    r_bad = client.post("/api/v1/auth/login", json={"username": "admin_regional", "password": "wrong"})
    assert r_bad.status_code == 401


def test_csp_header_and_unique_user_salts(client: TestClient):
    r_health = client.get("/api/v1/health")
    assert r_health.status_code == 200
    assert "default-src 'self'" in r_health.headers.get("content-security-policy", "")
    assert r_health.headers.get("x-permitted-cross-domain-policies") == "none"

    conn = get_connection(settings.db_path)
    salts = [row["password_salt"] for row in conn.execute("SELECT password_salt FROM users").fetchall()]
    conn.close()
    assert len(salts) >= 5
    assert len(set(salts)) == len(salts)
