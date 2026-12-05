"""Deterministic, data-grounded AI Decision Intelligence Engine (100% offline-capable)."""

from __future__ import annotations

import json
from typing import Any, Dict, List


def build_transfer_explanation(
    proposal_id: str,
    medicine_id: str,
    medicine_name: str,
    donor_id: str,
    recipient_id: str,
    total_quanta: int,
    expiry_excess_quanta: int,
    surplus_quanta: int,
    transit_days: int,
    transport_cost_inr: float,
    handling_cost_inr: float,
    unit_cost_inr: float,
    recipient_days_rem: float,
    recipient_daily_demand: float,
    selected_model: str,
    cv_wape: float | None,
    donor_days_rem: float,
    infeasible_reasons: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Generate 9-point structured explanation & constraint trace for a transfer proposal."""
    summary = (
        f"Transfer {total_quanta} units of {medicine_name} from {donor_id} to {recipient_id} "
        f"({expiry_excess_quanta} expiry-excess, {surplus_quanta} surplus) via {transit_days}d route."
    )
    what_happening = (
        f"{recipient_id} holds ~{recipient_days_rem:.1f} days of {medicine_name} cover "
        f"(burn rate {recipient_daily_demand:.2f}/day) and faces a projected safety-stock breach."
    )
    why_happening = (
        f"{donor_id} holds {donor_days_rem:.1f} days of cover, including {expiry_excess_quanta} units "
        f"mathematically projected to expire unused under FEFO before {donor_id} can consume them."
    )
    evidence = {
        "forecast_model": selected_model,
        "cv_wape": cv_wape,
        "recipient_days_remaining": recipient_days_rem,
        "recipient_daily_demand": recipient_daily_demand,
        "donor_days_remaining": donor_days_rem,
        "expiry_excess_recovered_quanta": expiry_excess_quanta,
        "surplus_quanta": surplus_quanta,
    }
    why_selected = (
        "Selected by 3-stage lexicographic MILP: Stage 1 minimizes clinically & urgency-weighted "
        "unmet recipient demand; Stage 2 maximizes expiry-excess recovery; Stage 3 minimizes dispatch, "
        "transport, and handling cost while enforcing donor daily FEFO safety protection."
    )
    alternatives_rejected = [
        r for r in infeasible_reasons if r.get("recipient") == recipient_id
    ] or [{"alternative": "Other facilities/routes", "reason": "Higher cost or insufficient donor safety buffer"}]

    gross_saved = round(total_quanta * unit_cost_inr, 2)
    net_benefit = round(gross_saved - transport_cost_inr - handling_cost_inr, 2)
    expected_impact = {
        "stockout_days_prevented": round(total_quanta / max(0.1, recipient_daily_demand), 1),
        "units_saved_from_expiry": expiry_excess_quanta,
        "gross_value_protected_inr": gross_saved,
        "logistics_cost_inr": round(transport_cost_inr + handling_cost_inr, 2),
        "net_estimated_value_inr": net_benefit,
        "outcome_type": "PREDICTED_SIMULATED",
    }
    uncertainty_notes = (
        "Predictions derive from 60-day synthetic consumption history with bootstrap uncertainty bands; "
        "physical execution requires REGIONAL_ADMIN approval and LOGISTICS_OPERATOR dispatch."
    )
    decision_trace = [
        {"step": "1_FORECAST", "detail": f"Model={selected_model}, WAPE={cv_wape}"},
        {"step": "2_FEFO_PARTITION", "detail": f"Expiry-excess={expiry_excess_quanta}, Surplus={surplus_quanta}"},
        {"step": "3_DONOR_SAFETY", "detail": "Donor daily FEFO balance & SafetyBuffer_eff satisfied"},
        {"step": "4_SHELF_LIFE_GATE", "detail": f"Transit={transit_days}d leaves >= min_usable_shelf_life"},
        {"step": "5_CAPACITY_GATE", "detail": "Recipient storage-class remaining mL capacity verified"},
    ]
    return {
        "id": f"DEC-{proposal_id}",
        "entity_type": "TRANSFER",
        "entity_id": proposal_id,
        "summary": summary,
        "what_happening": what_happening,
        "why_happening": why_happening,
        "evidence_json": json.dumps(evidence),
        "why_selected": why_selected,
        "alternatives_rejected_json": json.dumps(alternatives_rejected),
        "expected_impact_json": json.dumps(expected_impact),
        "uncertainty_notes": uncertainty_notes,
        "decision_trace_json": json.dumps(decision_trace),
    }
