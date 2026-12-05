"""Intelligent Procurement Planning Engine with MOQ, pack-size rounding, and 4-stage transfer exclusion."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta

from app.config import settings


@dataclass
class ProcurementRecommendationOutput:
    facility_id: str
    medicine_id: str
    supplier_id: str
    usable_on_hand_quanta: int
    confirmed_incoming_po_quanta: int
    approved_inbound_transfer_quanta: int
    pending_potential_transfer_quanta: int
    net_guaranteed_supply_quanta: int
    lead_time_days: int
    lead_time_demand_quanta: int
    safety_stock_quanta: int
    reorder_point_quanta: int
    target_stock_quanta: int
    recommended_order_quanta: int
    estimated_cost_inr: float
    expected_delivery_date: str
    priority: str  # IMMEDIATE | REDISTRIBUTION_FIRST | PLANNED | NONE


def compute_procurement_recommendation(
    facility_id: str,
    medicine_id: str,
    supplier_id: str,
    usable_on_hand_quanta: int,
    confirmed_incoming_po_quanta: int,
    approved_inbound_transfer_quanta: int,
    pending_potential_transfer_quanta: int,
    predicted_daily_demand: float,
    residual_std_dev: float,
    safety_stock_days: int,
    lead_time_days: int,
    min_order_quanta: int,
    pack_size_quanta: int,
    unit_cost_inr: float,
    today: date,
) -> ProcurementRecommendationOutput:
    """
    Calculate ROP, Target Stock, and rounded Order Quantity.
    Crucial: PENDING transfer proposals are strictly excluded from net_guaranteed_supply_quanta.
    """
    lead_time_demand = int(math.ceil(predicted_daily_demand * lead_time_days))
    safety_stock = int(
        math.ceil(
            predicted_daily_demand * safety_stock_days
            + 1.645 * residual_std_dev * math.sqrt(max(1, lead_time_days))
        )
    )
    rop = lead_time_demand + safety_stock
    target_stock = int(
        math.ceil(predicted_daily_demand * (settings.target_coverage_days + lead_time_days))
    ) + safety_stock

    # Guaranteed supply excludes PENDING proposals
    net_guaranteed = usable_on_hand_quanta + confirmed_incoming_po_quanta + approved_inbound_transfer_quanta
    days_rem_guaranteed = (
        net_guaranteed / predicted_daily_demand if predicted_daily_demand > 0 else 999.0
    )

    raw_qty = max(0, target_stock - net_guaranteed)
    if raw_qty > 0 and predicted_daily_demand > 0:
        moq_applied = max(raw_qty, min_order_quanta)
        order_qty = int(math.ceil(moq_applied / pack_size_quanta)) * pack_size_quanta
    else:
        order_qty = 0

    if order_qty > 0 and days_rem_guaranteed <= lead_time_days:
        priority = "IMMEDIATE"
    elif (
        order_qty > 0
        and days_rem_guaranteed > lead_time_days
        and pending_potential_transfer_quanta > 0
        and (net_guaranteed + pending_potential_transfer_quanta) > rop
    ):
        priority = "REDISTRIBUTION_FIRST"
    elif order_qty > 0 and net_guaranteed <= rop:
        priority = "PLANNED"
    else:
        priority = "NONE"
        order_qty = 0

    return ProcurementRecommendationOutput(
        facility_id=facility_id,
        medicine_id=medicine_id,
        supplier_id=supplier_id,
        usable_on_hand_quanta=usable_on_hand_quanta,
        confirmed_incoming_po_quanta=confirmed_incoming_po_quanta,
        approved_inbound_transfer_quanta=approved_inbound_transfer_quanta,
        pending_potential_transfer_quanta=pending_potential_transfer_quanta,
        net_guaranteed_supply_quanta=net_guaranteed,
        lead_time_days=lead_time_days,
        lead_time_demand_quanta=lead_time_demand,
        safety_stock_quanta=safety_stock,
        reorder_point_quanta=rop,
        target_stock_quanta=target_stock,
        recommended_order_quanta=order_qty,
        estimated_cost_inr=round(order_qty * unit_cost_inr, 2),
        expected_delivery_date=(today + timedelta(days=lead_time_days)).isoformat(),
        priority=priority,
    )
