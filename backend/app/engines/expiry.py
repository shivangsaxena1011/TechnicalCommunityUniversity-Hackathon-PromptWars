"""FEFO batch depletion, unified replenishment expiry simulation, and disjoint partition engine."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Dict, List


@dataclass
class UnifiedLot:
    lot_id: str
    facility_id: str
    medicine_id: str
    arrival_day: int        # 0 for existing on-hand batches; >=1 for confirmed incoming lots
    expiry_day: int         # integer days from today (usable through expiry_day inclusive)
    free_quanta: int        # available_to_promise_quanta (or confirmed incoming quanta)
    storage_class: str
    conversion_config_id: str
    conversion_version: int
    storage_volume_per_quantum_ml: int
    unit_cost_inr: float


@dataclass
class BatchExpiryReport:
    batch_id: str
    facility_id: str
    medicine_id: str
    free_quanta: int
    days_to_expiry: int
    consumed_before_expiry_quanta: int   # C_b
    expiry_excess_quanta: int            # W_b^exp = free_quanta - C_b
    financial_exposure_inr: float
    expiry_risk_category: str            # EXPIRED | CRITICAL | HIGH | MODERATE | LOW
    is_redistribution_eligible: bool


def sort_lots_fefo(lots: List[UnifiedLot]) -> List[UnifiedLot]:
    """Deterministic FEFO ordering: (expiry_day ASC, arrival_day ASC, lot_id ASC)."""
    return sorted(lots, key=lambda b: (b.expiry_day, b.arrival_day, b.lot_id))


def simulate_pre_transfer_fefo(
    lots: List[UnifiedLot],
    d_phys_schedule: List[int],
    horizon: int,
) -> Dict[str, any]:
    """
    Simulate unified FEFO depletion over [1..horizon] and up to max expiry_day
    to produce exact disjoint partition (C_b, W_b^exp) and pre-transfer trajectory.
    """
    ordered = sort_lots_fefo([l for l in lots if l.expiry_day >= 1 and l.free_quanta > 0])
    max_exp = max((l.expiry_day for l in ordered), default=0)
    sim_days = max(horizon, max_exp)

    # Extend d_phys_schedule if max_exp > len(d_phys_schedule) using mean rate
    ext_d = list(d_phys_schedule)
    if sim_days > len(ext_d):
        avg_d = int(round(sum(d_phys_schedule) / max(1, len(d_phys_schedule))))
        ext_d.extend([avg_d] * (sim_days - len(ext_d)))

    rem = {l.lot_id: l.free_quanta for l in ordered}
    consumed = {l.lot_id: 0 for l in ordered}
    expired = {l.lot_id: 0 for l in ordered}
    d_served_pre: List[int] = []
    i_usable_pre: List[int] = []

    for t in range(1, sim_days + 1):
        demand_left = ext_d[t - 1]
        served_t = 0
        for l in ordered:
            if l.arrival_day <= t <= l.expiry_day and rem[l.lot_id] > 0 and demand_left > 0:
                take = min(rem[l.lot_id], demand_left)
                rem[l.lot_id] -= take
                consumed[l.lot_id] += take
                demand_left -= take
                served_t += take
        # End-of-day expiry write-off for lots with expiry_day == t
        for l in ordered:
            if l.expiry_day == t and rem[l.lot_id] > 0:
                expired[l.lot_id] += rem[l.lot_id]
                rem[l.lot_id] = 0
        # Closing usable inventory at end of day t (only arrived, unexpired lots)
        closing_t = sum(rem[l.lot_id] for l in ordered if l.arrival_day <= t < l.expiry_day)
        if t <= horizon:
            d_served_pre.append(served_t)
            i_usable_pre.append(closing_t)

    return {
        "consumed": consumed,
        "expired": expired,
        "d_served_pre": d_served_pre,
        "i_usable_pre": i_usable_pre,
    }


def classify_expiry_risk(days_to_expiry: int) -> str:
    if days_to_expiry <= 0:
        return "EXPIRED"
    if days_to_expiry <= 7:
        return "CRITICAL"
    if days_to_expiry <= 30:
        return "HIGH"
    if days_to_expiry <= 60:
        return "MODERATE"
    return "LOW"


def analyze_facility_medicine_expiry(
    lots: List[UnifiedLot],
    d_phys_schedule: List[int],
    min_usable_shelf_life_days: int,
    min_route_transit_days: int,
    horizon: int = 14,
) -> List[BatchExpiryReport]:
    """Produce per-batch FEFO expiry exposure reports (distinguishing confirmed expired vs forecasted exposure)."""
    reports: List[BatchExpiryReport] = []
    # Separate already-expired lots (expiry_day <= 0)
    valid_lots = [l for l in lots if l.expiry_day >= 1 and l.arrival_day == 0]
    expired_lots = [l for l in lots if l.expiry_day <= 0 and l.arrival_day == 0]

    sim = simulate_pre_transfer_fefo([l for l in lots if l.expiry_day >= 1], d_phys_schedule, horizon)

    for l in expired_lots:
        reports.append(
            BatchExpiryReport(
                batch_id=l.lot_id,
                facility_id=l.facility_id,
                medicine_id=l.medicine_id,
                free_quanta=l.free_quanta,
                days_to_expiry=l.expiry_day,
                consumed_before_expiry_quanta=0,
                expiry_excess_quanta=l.free_quanta,
                financial_exposure_inr=round(l.free_quanta * l.unit_cost_inr, 2),
                expiry_risk_category="EXPIRED",
                is_redistribution_eligible=False,
            )
        )

    for l in sort_lots_fefo(valid_lots):
        c_b = sim["consumed"].get(l.lot_id, 0)
        w_exp = sim["expired"].get(l.lot_id, max(0, l.free_quanta - c_b))
        eligible = (
            l.free_quanta > 0
            and l.expiry_day >= min_route_transit_days + min_usable_shelf_life_days
        )
        reports.append(
            BatchExpiryReport(
                batch_id=l.lot_id,
                facility_id=l.facility_id,
                medicine_id=l.medicine_id,
                free_quanta=l.free_quanta,
                days_to_expiry=l.expiry_day,
                consumed_before_expiry_quanta=c_b,
                expiry_excess_quanta=w_exp,
                financial_exposure_inr=round(w_exp * l.unit_cost_inr, 2),
                expiry_risk_category=classify_expiry_risk(l.expiry_day),
                is_redistribution_eligible=eligible,
            )
        )
    return reports
