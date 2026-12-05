"""Transparent 0-100 Supply Chain Risk Scoring Engine."""

from __future__ import annotations

from dataclasses import dataclass

from app.config import settings


@dataclass
class RiskAssessmentOutput:
    facility_id: str
    medicine_id: str
    overall_score: float
    risk_category: str
    days_remaining_score: float
    deficit_score: float
    lead_time_score: float
    volatility_score: float
    history_score: float
    recommended_action: str


def compute_risk_score(
    facility_id: str,
    medicine_id: str,
    usable_quanta: int,
    predicted_daily_demand: float,
    days_remaining: float,
    safety_stock_days: int,
    lead_time_days: int,
    demand_std_dev: float,
    cv_wape: float | None,
    historical_breach_days: int,
) -> RiskAssessmentOutput:
    w = settings.risk_weights

    # 1. Days remaining (35%)
    s_days = 100.0 * max(0.0, min(1.0, 1.0 - (days_remaining / 14.0)))
    # 2. Safety-stock deficit (20%)
    safety_units = predicted_daily_demand * safety_stock_days
    if safety_units > 0:
        s_def = 100.0 * max(0.0, min(1.0, (safety_units - usable_quanta) / safety_units))
    else:
        s_def = 0.0 if usable_quanta > 0 else 50.0
    # 3. Lead-time exposure (20%)
    if predicted_daily_demand > 0:
        s_lead = 100.0 * min(1.0, lead_time_days / max(0.5, days_remaining))
    else:
        s_lead = 0.0
    # 4. Volatility & forecast uncertainty (15%)
    cv = (demand_std_dev / predicted_daily_demand) if predicted_daily_demand > 0 else 0.0
    wape_val = cv_wape if cv_wape is not None else 0.25
    s_vol = 100.0 * min(1.0, (cv + wape_val) / 1.0)
    # 5. Historical stockout/low-stock breaches (10%)
    s_hist = 100.0 * min(1.0, historical_breach_days / 10.0)

    overall = round(
        w.days_remaining * s_days
        + w.safety_deficit * s_def
        + w.lead_time_exposure * s_lead
        + w.demand_volatility * s_vol
        + w.historical_breaches * s_hist,
        2,
    )

    if overall >= 75.0:
        cat = "CRITICAL"
        action = "Trigger immediate redistribution & emergency procurement"
    elif overall >= 50.0:
        cat = "HIGH"
        action = "Prioritize inbound transfer or planned reorder"
    elif overall >= 25.0:
        cat = "MODERATE"
        action = "Monitor daily burn rate & batch expiry"
    else:
        cat = "LOW"
        action = "Maintain routine FEFO monitoring"

    return RiskAssessmentOutput(
        facility_id=facility_id,
        medicine_id=medicine_id,
        overall_score=overall,
        risk_category=cat,
        days_remaining_score=round(s_days, 2),
        deficit_score=round(s_def, 2),
        lead_time_score=round(s_lead, 2),
        volatility_score=round(s_vol, 2),
        history_score=round(s_hist, 2),
        recommended_action=action,
    )
