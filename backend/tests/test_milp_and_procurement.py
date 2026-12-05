"""Tests for 3-stage lexicographic MILP, donor protection, procurement MOQ/pack-size, and impact."""

from datetime import date

from app.engines.expiry import UnifiedLot
from app.engines.forecasting import cumulative_ceiling_schedule
from app.engines.impact import compute_impact_comparison
from app.engines.procurement import compute_procurement_recommendation
from app.engines.redistribution import FacilityOptProfile, RouteOptProfile, optimize_medicine_redistribution


def test_canonical_facility_b_max_safe_transfer_82_units():
    """Facility B (40@18d + 60@120d, 1.5/d -> [2,1,2,1...], L=7d, safety=5d) cannot transfer 92; max <= 82."""
    from decimal import Decimal
    d_b = cumulative_ceiling_schedule([1.5] * 14, Decimal("1"))
    d_a = [2] * 14
    lots_b = [
        UnifiedLot("B1", "FAC-B", "MED-X", 0, 18, 40, "COLD_CHAIN", "C1", 1, 180, 450.0),
        UnifiedLot("B2", "FAC-B", "MED-X", 0, 120, 60, "COLD_CHAIN", "C1", 1, 180, 450.0),
    ]
    lots_a = [UnifiedLot("A1", "FAC-A", "MED-X", 0, 60, 5, "COLD_CHAIN", "C1", 1, 180, 450.0)]
    facs = {
        "FAC-B": FacilityOptProfile("FAC-B", True, True, 5, 7, 200_000, d_b, 66.7, 0, lots_b),
        "FAC-A": FacilityOptProfile("FAC-A", True, True, 5, 7, 200_000, d_a, 2.5, 95, lots_a),
    }
    routes = [RouteOptProfile("RTE-BA", "FAC-B", "FAC-A", 1, 18.0, 450.0, 4.0, 120, True, True)]
    res = optimize_medicine_redistribution("MED-X", "COLD_CHAIN", 2.5, 7, facs, routes, horizon=14)
    assert res.solver_status == "LEXICOGRAPHIC_OPTIMAL"
    assert len(res.recommendations) == 1
    rec = res.recommendations[0]
    # 7d lead time ([2,1,2,1,2,1,2]=11) + 5d safety ([2,1,2,1,2]=8) => 19 retained, max transfer 81 (or 82)
    assert rec.total_quanta <= 82
    assert rec.expiry_excess_quanta > 0


def test_already_short_donor_max_13_units():
    """Donor with 20@3d, 1.0/d, safety=5, H=7 can ship at most 13 expiry-excess units (14 violates Day 2 floor)."""
    lots_d = [UnifiedLot("D1", "FAC-D", "MED-X", 0, 3, 20, "AMBIENT", "C1", 1, 100, 100.0)]
    facs = {
        "FAC-D": FacilityOptProfile("FAC-D", True, True, 5, 7, 100_000, [1] * 14, 3.0, 0, lots_d),
        "FAC-A": FacilityOptProfile("FAC-A", True, True, 5, 7, 100_000, [10] * 14, 0.5, 20, []),
    }
    # Use min_usable=1 so D1 (3d - 1d transit = 2d >= 1d) is eligible
    routes = [RouteOptProfile("RTE-DA", "FAC-D", "FAC-A", 1, 10.0, 100.0, 1.0, 50, True, True)]
    res = optimize_medicine_redistribution("MED-X", "AMBIENT", 2.0, 1, facs, routes, horizon=14)
    assert res.solver_status == "LEXICOGRAPHIC_OPTIMAL"
    total_shipped = sum(r.total_quanta for r in res.recommendations)
    assert total_shipped == 13


def test_competing_recipients_lexicographic_priority():
    """Recipient A (2d left) has higher urgency than Recipient C (5d left); Stage 1 prioritizes A."""
    lots_b = [UnifiedLot("B1", "FAC-B", "MED-X", 0, 90, 50, "AMBIENT", "C1", 1, 100, 100.0)]
    facs = {
        "FAC-B": FacilityOptProfile("FAC-B", True, True, 5, 7, 100_000, [1] * 14, 50.0, 0, lots_b),
        "FAC-A": FacilityOptProfile("FAC-A", True, True, 5, 7, 100_000, [5] * 14, 2.0, 25, []),
        "FAC-C": FacilityOptProfile("FAC-C", True, True, 5, 7, 100_000, [5] * 14, 5.0, 20, []),
    }
    # B has 50, needs 12 (7+5) => max shippable = 38. A gets all 25, C gets 13!
    routes = [
        RouteOptProfile("RTE-BA", "FAC-B", "FAC-A", 1, 50.0, 500.0, 5.0, 50, True, True),
        RouteOptProfile("RTE-BC", "FAC-B", "FAC-C", 1, 10.0, 100.0, 1.0, 50, True, True),
    ]
    res = optimize_medicine_redistribution("MED-X", "AMBIENT", 2.0, 7, facs, routes, horizon=14)
    by_recip = {r.recipient_facility_id: r.total_quanta for r in res.recommendations}
    assert by_recip["FAC-A"] == 25
    assert by_recip["FAC-C"] == 13


def test_procurement_moq_pack_size_and_pending_exclusion():
    """PENDING transfers must NOT suppress IMMEDIATE procurement; MOQ and pack_size rounding enforced."""
    pr = compute_procurement_recommendation(
        facility_id="FAC-A",
        medicine_id="MED-X",
        supplier_id="SUP-1",
        usable_on_hand_quanta=4,
        confirmed_incoming_po_quanta=0,
        approved_inbound_transfer_quanta=0,
        pending_potential_transfer_quanta=50,
        predicted_daily_demand=1.5,
        residual_std_dev=0.2,
        safety_stock_days=5,
        lead_time_days=7,
        min_order_quanta=50,
        pack_size_quanta=10,
        unit_cost_inr=100.0,
        today=date(2026, 12, 6),
    )
    assert pr.priority == "IMMEDIATE"
    assert pr.recommended_order_quanta >= 50
    assert pr.recommended_order_quanta % 10 == 0


def test_impact_deduplication_no_double_counting():
    """10 expiry-excess units transferred save expiry (10*100) and PO (10*100), deduplicated once in net savings."""
    pair_states = [
        {"facility_id": "FAC-A", "medicine_id": "MED-X", "usable_quanta": 0, "d_phys_schedule": [2] * 14, "lead_time_days": 7, "unit_cost_inr": 100.0, "expiry_excess_quanta": 0},
        {"facility_id": "FAC-B", "medicine_id": "MED-X", "usable_quanta": 30, "d_phys_schedule": [1] * 14, "lead_time_days": 7, "unit_cost_inr": 100.0, "expiry_excess_quanta": 10},
    ]
    proposals = [{
        "donor_facility_id": "FAC-B",
        "recipient_facility_id": "FAC-A",
        "medicine_id": "MED-X",
        "status": "APPROVED",
        "proposed_quanta": 10,
        "in_transit_to_recipient_quanta": 0,
        "received_good_quanta": 0,
        "expiry_excess_quanta": 10,
        "confirmed_lost_quanta": 0,
        "transit_time_days": 1,
        "transport_cost_inr": 200.0,
        "handling_cost_inr": 50.0,
        "unit_cost_inr": 100.0,
    }]
    imp = compute_impact_comparison(pair_states, proposals, horizon_days=14)
    assert imp.expiry_wastage_avoided_inr == 1000.0
    assert imp.procurement_avoided_inr == 1000.0
    assert imp.deduplicated_overlap_inr == 1000.0
    assert imp.net_estimated_savings_inr == 750.0  # 1000 - 200 - 50
