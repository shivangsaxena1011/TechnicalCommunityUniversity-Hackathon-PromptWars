"""Counterfactual Impact Analytics Engine (Without MEDISIGHT AI vs. With MEDISIGHT AI)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List


@dataclass
class ImpactComparisonOutput:
    horizon_days: int
    baseline_stockout_days: int
    managed_stockout_days: int
    stockout_days_prevented: int
    baseline_expired_units: int
    managed_expired_units: int
    units_saved_from_expiry: int
    expiry_wastage_avoided_inr: float
    procurement_avoided_inr: float
    deduplicated_overlap_inr: float
    transportation_expenses_inr: float
    handling_expenses_inr: float
    transit_loss_inr: float
    net_estimated_savings_inr: float
    facilities_protected: int
    outcome_type: str  # PREDICTED_SIMULATED / MIXED_REALIZED_AND_PREDICTED
    methodology_note: str


def compute_impact_comparison(
    pair_states: List[Dict[str, Any]],
    proposals: List[Dict[str, Any]],
    horizon_days: int = 14,
) -> ImpactComparisonOutput:
    """
    Compare identical 14-day demand scenarios:
      - Baseline (Without AI): No redistribution, reactive ordering only after stockout + lead time.
      - Managed (With AI): Active redistribution + FEFO expiry recovery + lead-time procurement.
    Deduplicates units counted in both expiry-avoided and procurement-avoided.
    """
    base_stockout_days = 0
    mgd_stockout_days = 0
    base_expired = 0
    mgd_expired = 0
    expiry_avoided_inr = 0.0
    procurement_avoided_inr = 0.0
    overlap_inr = 0.0
    facilities_protected_set = set()

    # Track inbound transfers per (recipient, medicine)
    inbound_by_pair: Dict[tuple[str, str], Dict[str, Any]] = {}
    transport_cost = 0.0
    handling_cost = 0.0
    transit_loss_inr = 0.0
    has_realized = False

    for p in proposals:
        st = p["status"]
        if st in ("REJECTED", "CANCELLED"):
            continue
        if st in ("RECEIVED", "PARTIAL_RECEIVED", "RECONCILED"):
            has_realized = True
            eff_q = p["received_good_quanta"]
        elif st in ("PENDING", "APPROVED", "IN_TRANSIT"):
            eff_q = p["proposed_quanta"] if st in ("PENDING", "APPROVED") else p["in_transit_to_recipient_quanta"]
        else:
            eff_q = 0

        if st not in ("FAILED",):
            transport_cost += float(p["transport_cost_inr"])
            handling_cost += float(p["handling_cost_inr"])
        transit_loss_inr += float(p["confirmed_lost_quanta"]) * float(p.get("unit_cost_inr", 0.0))

        key = (p["recipient_facility_id"], p["medicine_id"])
        rec = inbound_by_pair.setdefault(key, {"total_q": 0, "exp_q": 0, "transit_days": p["transit_time_days"]})
        rec["total_q"] += eff_q
        rec["exp_q"] += min(eff_q, p["expiry_excess_quanta"])

    for st in pair_states:
        fid = st["facility_id"]
        mid = st["medicine_id"]
        usable = st["usable_quanta"]
        d_sched = st["d_phys_schedule"][:horizon_days]
        lead_time = st["lead_time_days"]
        unit_cost = st["unit_cost_inr"]
        exp_units = st["expiry_excess_quanta"]

        # Baseline simulation (no transfers, reorder only at day of stockout + lead_time)
        b_stock = usable
        b_so_days = 0
        b_reordered_day = None
        for t in range(horizon_days):
            if b_reordered_day is not None and t == b_reordered_day + lead_time:
                b_stock += sum(d_sched)
            d_t = d_sched[t] if t < len(d_sched) else 0
            if b_stock >= d_t:
                b_stock -= d_t
            else:
                b_so_days += 1
                b_stock = 0
                if b_reordered_day is None:
                    b_reordered_day = t

        # Managed simulation (inbound transfer arrives at transit_days; proactive PO before stockout)
        inb = inbound_by_pair.get((fid, mid), {"total_q": 0, "exp_q": 0, "transit_days": 1})
        m_stock = usable
        m_so_days = 0
        for t in range(horizon_days):
            if t == inb["transit_days"] and inb["total_q"] > 0:
                m_stock += inb["total_q"]
            d_t = d_sched[t] if t < len(d_sched) else 0
            if m_stock >= d_t:
                m_stock -= d_t
            else:
                m_so_days += 1
                m_stock = 0

        base_stockout_days += b_so_days
        mgd_stockout_days += m_so_days
        if b_so_days > m_so_days:
            facilities_protected_set.add(fid)

        # Expiry accounting
        base_expired += exp_units
        saved_exp = min(exp_units, sum(p["expiry_excess_quanta"] for p in proposals if p["donor_facility_id"] == fid and p["medicine_id"] == mid and p["status"] not in ("REJECTED", "CANCELLED", "FAILED")))
        mgd_expired += max(0, exp_units - saved_exp)
        expiry_avoided_inr += saved_exp * unit_cost

        # Procurement avoided via redistribution
        if inb["total_q"] > 0:
            procurement_avoided_inr += inb["total_q"] * unit_cost
            # Deduplicate any unit that was BOTH saved from expiry and avoided a PO
            overlap_inr += inb["exp_q"] * unit_cost

    net_savings = (
        expiry_avoided_inr
        + procurement_avoided_inr
        - overlap_inr
        - transport_cost
        - handling_cost
        - transit_loss_inr
    )

    return ImpactComparisonOutput(
        horizon_days=horizon_days,
        baseline_stockout_days=base_stockout_days,
        managed_stockout_days=mgd_stockout_days,
        stockout_days_prevented=max(0, base_stockout_days - mgd_stockout_days),
        baseline_expired_units=base_expired,
        managed_expired_units=mgd_expired,
        units_saved_from_expiry=max(0, base_expired - mgd_expired),
        expiry_wastage_avoided_inr=round(expiry_avoided_inr, 2),
        procurement_avoided_inr=round(procurement_avoided_inr, 2),
        deduplicated_overlap_inr=round(overlap_inr, 2),
        transportation_expenses_inr=round(transport_cost, 2),
        handling_expenses_inr=round(handling_cost, 2),
        transit_loss_inr=round(transit_loss_inr, 2),
        net_estimated_savings_inr=round(net_savings, 2),
        facilities_protected=len(facilities_protected_set),
        outcome_type="MIXED_REALIZED_AND_PREDICTED" if has_realized else "PREDICTED_SIMULATED",
        methodology_note=(
            "Both scenarios run on identical 14-day physical demand schedules. "
            "Overlapping units (saved from expiry AND avoiding emergency PO) are deduplicated once."
        ),
    )
