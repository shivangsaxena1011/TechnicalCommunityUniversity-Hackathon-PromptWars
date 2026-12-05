"""Adaptive 4-tier forecasting engine with leak-free rolling-origin CV, SBA, RidgeCV guard, and bootstrap."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from sklearn.linear_model import RidgeCV

from app.config import settings


@dataclass
class ForecastOutput:
    facility_id: str
    medicine_id: str
    selected_model: str
    demand_pattern: str
    predicted_daily_demand: float
    residual_std_dev: float
    days_remaining: float
    estimated_stockout_date: Optional[str]
    safety_stock_breach_date: Optional[str]
    stockout_prob_3d: float
    stockout_prob_7d: float
    stockout_prob_14d: float
    risk_class: str
    cv_mae: Optional[float]
    cv_wape: Optional[float]
    cv_bias: Optional[float]
    holdout_mae: Optional[float]
    holdout_wape: Optional[float]
    holdout_bias: Optional[float]
    baseline_wape: Optional[float]
    validation_method: str
    ridge_eligibility: str
    daily_forecast: List[float]
    d_phys_schedule: List[int]
    trajectory: List[Dict[str, Any]]


def _compute_metrics(actuals: np.ndarray, preds: np.ndarray) -> Tuple[Optional[float], Optional[float], Optional[float]]:
    """Compute MAE, WAPE (with zero-total guard), and Bias on non-NaN actuals."""
    mask = ~np.isnan(actuals)
    if not np.any(mask):
        return None, None, None
    y = actuals[mask]
    yhat = np.maximum(0.0, preds[mask])
    mae = float(np.mean(np.abs(y - yhat)))
    sum_y = float(np.sum(y))
    sum_yhat = float(np.sum(yhat))
    if sum_y == 0.0:
        wape = 0.0 if sum_yhat == 0.0 else None
        bias = 0.0 if sum_yhat == 0.0 else None
    else:
        wape = float(np.sum(np.abs(y - yhat)) / sum_y)
        bias = float(np.sum(yhat - y) / sum_y)
    return round(mae, 4), (round(wape, 4) if wape is not None else None), (round(bias, 4) if bias is not None else None)


def _predict_ma(train_vals: np.ndarray, dates: List[date], horizon: int, window: int = 14) -> np.ndarray:
    valid = train_vals[~np.isnan(train_vals)]
    val = float(np.mean(valid[-window:])) if len(valid) > 0 else 0.0
    return np.full(horizon, max(0.0, val), dtype=float)


def _predict_ewma(train_vals: np.ndarray, dates: List[date], horizon: int, alpha: float = 0.30) -> np.ndarray:
    valid = train_vals[~np.isnan(train_vals)]
    if len(valid) == 0:
        return np.zeros(horizon, dtype=float)
    level = float(valid[0])
    for v in train_vals[1:]:
        if not np.isnan(v):
            level = alpha * float(v) + (1.0 - alpha) * level
    return np.full(horizon, max(0.0, level), dtype=float)


def _predict_holt_dow(train_vals: np.ndarray, dates: List[date], horizon: int) -> np.ndarray:
    """Damped Holt level+trend with day-of-week seasonal indices."""
    alpha, beta, phi = 0.35, 0.15, 0.85
    valid_idx = np.where(~np.isnan(train_vals))[0]
    if len(valid_idx) == 0:
        return np.zeros(horizon, dtype=float)

    # Compute DoW indices from uncensored observations
    overall_mean = float(np.mean(train_vals[valid_idx]))
    dow_factors = np.ones(7, dtype=float)
    if overall_mean > 0:
        for dow in range(7):
            vals = [float(train_vals[i]) for i in valid_idx if dates[i].weekday() == dow]
            if vals:
                dow_factors[dow] = max(0.2, min(2.5, float(np.mean(vals)) / overall_mean))
        dow_factors /= float(np.mean(dow_factors))

    level = float(train_vals[valid_idx[0]]) / dow_factors[dates[valid_idx[0]].weekday()]
    trend = 0.0
    for idx in range(1, len(train_vals)):
        v = train_vals[idx]
        if np.isnan(v):
            continue
        deseason = float(v) / dow_factors[dates[idx].weekday()]
        prev_level = level
        level = alpha * deseason + (1.0 - alpha) * (level + phi * trend)
        trend = beta * (level - prev_level) + (1.0 - beta) * phi * trend

    last_date = dates[-1]
    out = np.zeros(horizon, dtype=float)
    for h in range(1, horizon + 1):
        d = last_date + timedelta(days=h)
        damp_sum = sum(phi ** j for j in range(1, h + 1))
        base = max(0.0, level + damp_sum * trend)
        out[h - 1] = max(0.0, base * dow_factors[d.weekday()])
    return out


def _predict_sba(train_vals: np.ndarray, alpha: float = 0.25) -> Tuple[float, str]:
    """Syntetos-Boylan Approximation with exact uncensored interval counting."""
    uncensored_days = [(idx, float(v)) for idx, v in enumerate(train_vals) if not np.isnan(v)]
    nonzero_events: List[Tuple[int, float]] = []
    uncensored_since_last = 0
    for _, v in uncensored_days:
        uncensored_since_last += 1
        if v > 0.0:
            nonzero_events.append((uncensored_since_last, v))
            uncensored_since_last = 0

    if len(nonzero_events) < 2:
        vals = [v for _, v in uncensored_days]
        fallback = float(np.mean(vals)) if vals else 0.0
        return max(0.0, fallback), "LOW_CONFIDENCE_SPARSE"

    p1, z1 = nonzero_events[0]
    p2, z2 = nonzero_events[1]
    z_hat = (z1 + z2) / 2.0
    p_hat = (p1 + p2) / 2.0
    for pk, zk in nonzero_events[2:]:
        z_hat = alpha * zk + (1.0 - alpha) * z_hat
        p_hat = alpha * pk + (1.0 - alpha) * p_hat

    rate = (1.0 - alpha / 2.0) * (z_hat / max(1.0, p_hat))
    return max(0.0, float(rate)), "SBA_INITIALIZED"


def count_valid_ridge_rows(vals: np.ndarray, start_idx: int, end_idx: int) -> List[int]:
    """Return calendar indices t in [max(7, start_idx), end_idx] passing all censoring & lag rules."""
    valid_rows: List[int] = []
    for t in range(max(7, start_idx), end_idx + 1):
        if np.isnan(vals[t]) or np.isnan(vals[t - 1]) or np.isnan(vals[t - 7]):
            continue
        win = vals[t - 7 : t]
        if int(np.sum(~np.isnan(win))) < 5:
            continue
        valid_rows.append(t)
    return valid_rows


def _build_ridge_features(vals: np.ndarray, dates: List[date], t: int) -> List[float]:
    win = vals[t - 7 : t]
    win_valid = win[~np.isnan(win)]
    r_mean = float(np.mean(win_valid))
    r_std = float(np.std(win_valid)) if len(win_valid) > 1 else 0.0
    is_wknd = 1.0 if dates[t].weekday() >= 5 else 0.0
    return [float(vals[t - 1]), float(vals[t - 7]), r_mean, r_std, is_wknd, float(t) / 100.0]


def _fit_predict_ridge(vals: np.ndarray, dates: List[date], train_end: int, horizon: int) -> Optional[np.ndarray]:
    valid_rows = count_valid_ridge_rows(vals, 7, train_end)
    if len(valid_rows) < settings.ridge_min_fold_rows:
        return None
    X = np.array([_build_ridge_features(vals, dates, t) for t in valid_rows], dtype=float)
    y = np.array([float(vals[t]) for t in valid_rows], dtype=float)
    model = RidgeCV(alphas=[1.0, 10.0, 50.0, 100.0])
    model.fit(X, y)

    # Iterative multi-step forecast
    ext_vals = list(vals[: train_end + 1])
    ext_dates = list(dates[: train_end + 1])
    preds = np.zeros(horizon, dtype=float)
    for h in range(1, horizon + 1):
        t = train_end + h
        d = dates[train_end] + timedelta(days=h)
        ext_dates.append(d)
        ext_vals.append(np.nan)
        win = np.array(ext_vals[t - 7 : t], dtype=float)
        win_valid = win[~np.isnan(win)]
        r_mean = float(np.mean(win_valid)) if len(win_valid) > 0 else 0.0
        r_std = float(np.std(win_valid)) if len(win_valid) > 1 else 0.0
        l1 = float(ext_vals[t - 1]) if not np.isnan(ext_vals[t - 1]) else r_mean
        l7 = float(ext_vals[t - 7]) if not np.isnan(ext_vals[t - 7]) else r_mean
        feat = np.array([[l1, l7, r_mean, r_std, 1.0 if d.weekday() >= 5 else 0.0, float(t) / 100.0]])
        pred = max(0.0, float(model.predict(feat)[0]))
        ext_vals[t] = pred
        preds[h - 1] = pred
    return preds


def cumulative_ceiling_schedule(daily_forecast: List[float], quantum_decimal: Decimal) -> List[int]:
    """Convert continuous daily forecast into integer quanta schedule via cumulative-ceiling."""
    q = float(quantum_decimal)
    c_exp = 0.0
    c_phys_prev = 0
    schedule: List[int] = []
    for d in daily_forecast:
        c_exp += max(0.0, d)
        c_phys = int(math.ceil((c_exp - 1e-12) / q))
        schedule.append(max(0, c_phys - c_phys_prev))
        c_phys_prev = c_phys
    return schedule


def run_forecast_for_pair(
    facility_id: str,
    medicine_id: str,
    dates: List[date],
    raw_quantities: List[float],
    censor_types: List[str],
    usable_quanta: int,
    safety_stock_days: int,
    quantum_decimal: Decimal,
    today: date,
    horizon: int = 14,
) -> ForecastOutput:
    """Run leak-free rolling-origin CV, final 7d holdout, model selection, and bootstrap uncertainty."""
    T = len(dates)
    vals = np.array(
        [np.nan if c != "NONE" else float(q) for q, c in zip(raw_quantities, censor_types)],
        dtype=float,
    )
    uncensored = vals[~np.isnan(vals)]
    n_uncensored = len(uncensored)
    usable_phys = float(Decimal(usable_quanta) * quantum_decimal)

    # Pattern classification
    if n_uncensored < 14:
        pattern = "INSUFFICIENT_DATA"
    elif float(np.sum(uncensored)) == 0.0:
        pattern = "DORMANT"
    elif float(np.mean(uncensored == 0.0)) >= 0.30:
        pattern = "INTERMITTENT"
    else:
        pattern = "REGULAR"

    # Dormant / Insufficient special handling
    if pattern == "DORMANT":
        risk_cls = "HIGH" if usable_quanta == 0 else "MODERATE"
        daily_fc = [0.0] * horizon
        traj = [
            {
                "day": h,
                "date": (today + timedelta(days=h)).isoformat(),
                "predicted_stock": usable_phys,
                "p10_stock": usable_phys,
                "p90_stock": usable_phys,
                "daily_demand": 0.0,
                "d_phys_quanta": 0,
            }
            for h in range(1, horizon + 1)
        ]
        return ForecastOutput(
            facility_id=facility_id,
            medicine_id=medicine_id,
            selected_model="DORMANT_ZERO_DEMAND",
            demand_pattern="DORMANT",
            predicted_daily_demand=0.0,
            residual_std_dev=0.0,
            days_remaining=999.0 if usable_quanta > 0 else 0.0,
            estimated_stockout_date=today.isoformat() if usable_quanta == 0 else None,
            safety_stock_breach_date=today.isoformat() if usable_quanta == 0 else None,
            stockout_prob_3d=1.0 if usable_quanta == 0 else 0.0,
            stockout_prob_7d=1.0 if usable_quanta == 0 else 0.0,
            stockout_prob_14d=1.0 if usable_quanta == 0 else 0.0,
            risk_class=risk_cls,
            cv_mae=0.0,
            cv_wape=0.0,
            cv_bias=0.0,
            holdout_mae=0.0,
            holdout_wape=0.0,
            holdout_bias=0.0,
            baseline_wape=0.0,
            validation_method="DORMANT_GUARD",
            ridge_eligibility="INELIGIBLE_DORMANT",
            daily_forecast=daily_fc,
            d_phys_schedule=[0] * horizon,
            trajectory=traj,
        )

    # Candidate selection
    ridge_status = "INELIGIBLE_HISTORY_LT_80D"
    cv_residuals: List[float] = []
    selected_model = "EWMA"
    cv_mae = cv_wape = cv_bias = baseline_wape = None
    holdout_mae = holdout_wape = holdout_bias = None
    validation_method = "FALLBACK_SHORT_HISTORY"

    if pattern == "INTERMITTENT":
        sba_rate, sba_tag = _predict_sba(vals, alpha=settings.sba_alpha)
        selected_model = f"SBA ({sba_tag})"
        validation_method = "SBA_INTERMITTENT"
        daily_fc = [sba_rate] * horizon
        # Residuals from uncensored deviations
        cv_residuals = [float(v - sba_rate) for v in uncensored[-30:]]
    elif T >= 35:
        # Strict isolation: final 7 days [T-7, T-1] untouched during CV
        holdout_start = T - settings.holdout_days
        cv_end = holdout_start - 1  # T - 8 (index T-1 is last day; 0-indexed: T-7 is start of holdout)
        # 3 expanding folds inside [0, holdout_start - 1]
        folds = [
            (holdout_start - 21, holdout_start - 15),
            (holdout_start - 14, holdout_start - 8),
            (holdout_start - 7, holdout_start - 1),
        ]
        # Verify fold-level RidgeCV eligibility
        if T >= settings.ridge_min_days:
            min_valid = min(len(count_valid_ridge_rows(vals, 7, f_start - 1)) for f_start, _ in folds)
            if min_valid >= settings.ridge_min_fold_rows:
                ridge_status = "ELIGIBLE"
            else:
                ridge_status = "INELIGIBLE_FOLD_ROWS"

        candidates = ["MA_14", "EWMA", "HOLT_DOW"]
        if ridge_status == "ELIGIBLE":
            candidates.append("RIDGE_CV")

        model_scores: Dict[str, Dict[str, Any]] = {}
        for mname in candidates:
            maes, wapes, biases, resids = [], [], [], []
            ok = True
            for f_start, f_end in folds:
                tr_end = f_start - 1
                if tr_end < 7:
                    ok = False
                    break
                f_len = f_end - f_start + 1
                tr_vals = vals[: f_start]
                tr_dates = dates[: f_start]
                if mname == "MA_14":
                    preds = _predict_ma(tr_vals, tr_dates, f_len)
                elif mname == "EWMA":
                    preds = _predict_ewma(tr_vals, tr_dates, f_len, settings.ewma_alpha)
                elif mname == "HOLT_DOW":
                    preds = _predict_holt_dow(tr_vals, tr_dates, f_len)
                else:
                    preds = _fit_predict_ridge(vals, dates, tr_end, f_len)
                    if preds is None:
                        ok = False
                        break
                act = vals[f_start : f_end + 1]
                m_mae, m_wape, m_bias = _compute_metrics(act, preds)
                if m_mae is not None:
                    maes.append(m_mae)
                if m_wape is not None:
                    wapes.append(m_wape)
                if m_bias is not None:
                    biases.append(m_bias)
                for a_val, p_val in zip(act, preds):
                    if not np.isnan(a_val):
                        resids.append(float(a_val - p_val))
            if ok and maes:
                model_scores[mname] = {
                    "mae": round(float(np.mean(maes)), 4),
                    "wape": round(float(np.mean(wapes)), 4) if len(wapes) == len(folds) else None,
                    "bias": round(float(np.mean(biases)), 4) if biases else None,
                    "resids": resids,
                }

        validation_method = "3_FOLD_ROLLING_ORIGIN_PLUS_7D_HOLDOUT"
        baseline_wape = model_scores.get("MA_14", {}).get("wape")
        # Select lowest CV WAPE (fallback to MAE if WAPE is None); Ridge needs >=2% improvement
        simpler = {k: v for k, v in model_scores.items() if k != "RIDGE_CV"}
        best_simple = min(
            simpler.keys(),
            key=lambda k: (simpler[k]["wape"] if simpler[k]["wape"] is not None else simpler[k]["mae"]),
        )
        selected_model = best_simple
        if "RIDGE_CV" in model_scores:
            r_score = model_scores["RIDGE_CV"]["wape"]
            s_score = simpler[best_simple]["wape"]
            if r_score is not None and s_score is not None and s_score > 0 and (s_score - r_score) / s_score >= 0.02:
                selected_model = "RIDGE_CV"

        sel = model_scores[selected_model]
        cv_mae, cv_wape, cv_bias = sel["mae"], sel["wape"], sel["bias"]
        cv_residuals = sel["resids"]

        # Final untouched 7-day chronological holdout evaluation
        tr_vals_h = vals[:holdout_start]
        tr_dates_h = dates[:holdout_start]
        if selected_model == "MA_14":
            h_preds = _predict_ma(tr_vals_h, tr_dates_h, settings.holdout_days)
        elif selected_model == "EWMA":
            h_preds = _predict_ewma(tr_vals_h, tr_dates_h, settings.holdout_days, settings.ewma_alpha)
        elif selected_model == "HOLT_DOW":
            h_preds = _predict_holt_dow(tr_vals_h, tr_dates_h, settings.holdout_days)
        else:
            h_preds = _fit_predict_ridge(vals, dates, holdout_start - 1, settings.holdout_days)
            if h_preds is None:
                h_preds = _predict_ewma(tr_vals_h, tr_dates_h, settings.holdout_days, settings.ewma_alpha)
        holdout_mae, holdout_wape, holdout_bias = _compute_metrics(vals[holdout_start:], h_preds)

        # Final forward 14-day forecast using full history
        if selected_model == "MA_14":
            daily_fc = _predict_ma(vals, dates, horizon).tolist()
        elif selected_model == "EWMA":
            daily_fc = _predict_ewma(vals, dates, horizon, settings.ewma_alpha).tolist()
        elif selected_model == "HOLT_DOW":
            daily_fc = _predict_holt_dow(vals, dates, horizon).tolist()
        else:
            rp = _fit_predict_ridge(vals, dates, T - 1, horizon)
            daily_fc = rp.tolist() if rp is not None else _predict_ewma(vals, dates, horizon, settings.ewma_alpha).tolist()
    else:
        selected_model = "EWMA" if n_uncensored >= 7 else "MA_FALLBACK"
        daily_fc = _predict_ewma(vals, dates, horizon, settings.ewma_alpha).tolist()
        mean_val = float(np.mean(daily_fc)) if daily_fc else 0.0
        cv_residuals = [float(v - mean_val) for v in uncensored]

    pred_daily = round(float(np.mean(daily_fc)), 4) if daily_fc else 0.0
    resid_arr = np.array(cv_residuals, dtype=float) if cv_residuals else np.array([0.0])
    resid_std = round(float(np.std(resid_arr)), 4)

    # Quantum-aligned physical schedule (v3.6/v3.7)
    d_phys_schedule = cumulative_ceiling_schedule(daily_fc, quantum_decimal)

    # Non-negative empirical residual bootstrap (B=500) with identical cumulative-ceiling alignment
    rng = np.random.default_rng(settings.bootstrap_seed)
    B = settings.bootstrap_paths
    use_bootstrap = len(cv_residuals) >= 20
    sim_paths = np.zeros((B, horizon), dtype=float)
    q_float = float(quantum_decimal)

    for b_idx in range(B):
        c_exp = 0.0
        c_phys_prev = 0
        cum_demand = 0.0
        for h in range(horizon):
            if use_bootstrap:
                eps = float(rng.choice(resid_arr))
                d_draw = max(0.0, daily_fc[h] + eps)
            else:
                # Wide fallback +-50% uniform for insufficient data
                d_draw = max(0.0, daily_fc[h] * float(rng.uniform(0.5, 1.5)))
            c_exp += d_draw
            c_phys = int(math.ceil((c_exp - 1e-12) / q_float))
            d_phys_draw = float(max(0, c_phys - c_phys_prev)) * q_float
            c_phys_prev = c_phys
            cum_demand += d_phys_draw
            sim_paths[b_idx, h] = usable_phys - cum_demand

    prob_3d = round(float(np.mean(sim_paths[:, min(2, horizon - 1)] <= 0.0)), 4)
    prob_7d = round(float(np.mean(sim_paths[:, min(6, horizon - 1)] <= 0.0)), 4)
    prob_14d = round(float(np.mean(sim_paths[:, horizon - 1] <= 0.0)), 4)

    # Deterministic days remaining & dates
    days_rem = round(usable_phys / pred_daily, 2) if pred_daily > 0 else 999.0
    safety_phys = pred_daily * safety_stock_days
    est_stockout_date = None
    breach_date = None
    running_stock = usable_phys
    trajectory: List[Dict[str, Any]] = []
    for h in range(1, horizon + 1):
        running_stock = max(0.0, running_stock - float(d_phys_schedule[h - 1]) * q_float)
        d_iso = (today + timedelta(days=h)).isoformat()
        if est_stockout_date is None and running_stock <= 0.0:
            est_stockout_date = d_iso
        if breach_date is None and running_stock <= safety_phys:
            breach_date = d_iso
        p10 = max(0.0, float(np.percentile(sim_paths[:, h - 1], 10)))
        p90 = max(0.0, float(np.percentile(sim_paths[:, h - 1], 90)))
        trajectory.append({
            "day": h,
            "date": d_iso,
            "predicted_stock": round(running_stock, 2),
            "p10_stock": round(p10, 2),
            "p90_stock": round(p90, 2),
            "daily_demand": round(daily_fc[h - 1], 2),
            "d_phys_quanta": d_phys_schedule[h - 1],
        })

    if usable_quanta == 0 or days_rem <= 3.0:
        risk_cls = "CRITICAL"
    elif days_rem <= 7.0:
        risk_cls = "HIGH"
    elif days_rem <= 14.0:
        risk_cls = "MODERATE"
    else:
        risk_cls = "HEALTHY"

    return ForecastOutput(
        facility_id=facility_id,
        medicine_id=medicine_id,
        selected_model=selected_model,
        demand_pattern=pattern,
        predicted_daily_demand=pred_daily,
        residual_std_dev=resid_std,
        days_remaining=days_rem,
        estimated_stockout_date=est_stockout_date,
        safety_stock_breach_date=breach_date,
        stockout_prob_3d=prob_3d,
        stockout_prob_7d=prob_7d,
        stockout_prob_14d=prob_14d,
        risk_class=risk_cls,
        cv_mae=cv_mae,
        cv_wape=cv_wape,
        cv_bias=cv_bias,
        holdout_mae=holdout_mae,
        holdout_wape=holdout_wape,
        holdout_bias=holdout_bias,
        baseline_wape=baseline_wape,
        validation_method=validation_method,
        ridge_eligibility=ridge_status,
        daily_forecast=[round(x, 4) for x in daily_fc],
        d_phys_schedule=d_phys_schedule,
        trajectory=trajectory,
    )
