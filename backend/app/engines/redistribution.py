"""3-Stage Lexicographic MILP Redistribution Optimizer using scipy.optimize.milp (HiGHS)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp

from app.config import settings
from app.engines.expiry import UnifiedLot, simulate_pre_transfer_fefo, sort_lots_fefo


@dataclass
class FacilityOptProfile:
    facility_id: str
    is_active: bool
    has_cold_chain: bool
    safety_stock_days: int
    lead_time_days: int
    remaining_capacity_ml: int
    d_phys_schedule: List[int]
    days_remaining: float
    target_deficit_quanta: int
    lots: List[UnifiedLot]


@dataclass
class RouteOptProfile:
    route_id: str
    origin_facility_id: str
    destination_facility_id: str
    transit_time_days: int
    cost_per_quantum_inr: float
    fixed_dispatch_cost_inr: float
    handling_cost_per_quantum_inr: float
    max_capacity_quanta: int
    supports_cold_chain: bool
    is_available: bool


@dataclass
class TransferRecommendation:
    medicine_id: str
    donor_facility_id: str
    recipient_facility_id: str
    route_id: str
    storage_class: str
    transit_time_days: int
    transport_cost_inr: float
    handling_cost_inr: float
    batch_allocations: List[Dict[str, Any]]
    total_quanta: int
    expiry_excess_quanta: int
    surplus_quanta: int
    solver_status: str


@dataclass
class OptimizationResult:
    medicine_id: str
    solver_status: str
    recommendations: List[TransferRecommendation]
    unmet_deficits: Dict[str, int]
    infeasible_reasons: List[Dict[str, Any]] = field(default_factory=list)


def optimize_medicine_redistribution(
    medicine_id: str,
    storage_requirement: str,
    clinical_criticality_weight: float,
    min_usable_shelf_life_days: int,
    facilities: Dict[str, FacilityOptProfile],
    routes: List[RouteOptProfile],
    horizon: int = 14,
) -> OptimizationResult:
    """
    Solve the 3-stage lexicographic MILP for a single medicine:
      Stage 1: Minimize clinically & urgency-weighted unmet recipient demand.
      Stage 2: Maximize recovery of forecast expiry-excess inventory (locking Z1*).
      Stage 3: Minimize fixed dispatch + transport + handling costs (locking Z1*, Z2*).
    """
    recipients = [f for f in facilities.values() if f.is_active and f.target_deficit_quanta > 0]
    if not recipients:
        return OptimizationResult(
            medicine_id=medicine_id,
            solver_status="LEXICOGRAPHIC_OPTIMAL",
            recommendations=[],
            unmet_deficits={},
        )

    route_map: Dict[Tuple[str, str], RouteOptProfile] = {
        (r.origin_facility_id, r.destination_facility_id): r for r in routes
    }
    infeasible_reasons: List[Dict[str, Any]] = []

    # Precompute donor FEFO partitions and identify eligible (batch, recipient) arcs
    donor_pre: Dict[str, Dict[str, Any]] = {}
    donor_lots: Dict[str, List[UnifiedLot]] = {}
    arcs: List[Tuple[str, str, UnifiedLot, RouteOptProfile, int, int, int]] = []
    # Each arc: (donor_id, recip_id, lot, route, max_exp_q, max_sur_q, recip_cap_q)

    for f in facilities.values():
        if not f.is_active:
            continue
        ordered = sort_lots_fefo([l for l in f.lots if l.expiry_day >= 1 and l.free_quanta > 0])
        if not ordered:
            continue
        h_donor = min(horizon, max(1, f.lead_time_days))
        sim = simulate_pre_transfer_fefo(ordered, f.d_phys_schedule, h_donor)
        safety_buf = sum(f.d_phys_schedule[: f.safety_stock_days]) if f.safety_stock_days > 0 else 0
        is_short = any(
            sim["i_usable_pre"][t] < safety_buf or sim["d_served_pre"][t] < f.d_phys_schedule[t]
            for t in range(h_donor)
        )
        donor_lots[f.facility_id] = ordered
        donor_pre[f.facility_id] = {
            "h_donor": h_donor,
            "sim": sim,
            "safety_buf": safety_buf,
            "is_short": is_short,
        }

    for r in recipients:
        if storage_requirement == "COLD_CHAIN" and not r.has_cold_chain:
            infeasible_reasons.append({
                "recipient": r.facility_id,
                "reason": "Recipient lacks cold-chain storage capability.",
            })
            continue
        if r.remaining_capacity_ml <= 0:
            infeasible_reasons.append({
                "recipient": r.facility_id,
                "reason": f"Recipient {storage_requirement} storage capacity is full.",
            })
            continue

        for d_id, ordered in donor_lots.items():
            if d_id == r.facility_id:
                continue
            rte = route_map.get((d_id, r.facility_id))
            if not rte or not rte.is_available:
                infeasible_reasons.append({
                    "donor": d_id,
                    "recipient": r.facility_id,
                    "reason": "Transportation route unavailable or missing.",
                })
                continue
            if storage_requirement == "COLD_CHAIN" and not rte.supports_cold_chain:
                infeasible_reasons.append({
                    "donor": d_id,
                    "recipient": r.facility_id,
                    "reason": f"Route {rte.route_id} lacks cold-chain capability.",
                })
                continue

            d_info = donor_pre[d_id]
            sim = d_info["sim"]
            for lot in ordered:
                if lot.arrival_day > 0:
                    continue  # Cannot transfer unarrived replenishment lots
                if lot.expiry_day - rte.transit_time_days < min_usable_shelf_life_days:
                    infeasible_reasons.append({
                        "donor": d_id,
                        "recipient": r.facility_id,
                        "batch_id": lot.lot_id,
                        "reason": f"Insufficient remaining shelf life after {rte.transit_time_days}d transit ({lot.expiry_day}d left).",
                    })
                    continue
                usable_days_at_recip = lot.expiry_day - rte.transit_time_days
                recip_consume_cap = sum(r.d_phys_schedule[: min(len(r.d_phys_schedule), usable_days_at_recip)])
                if usable_days_at_recip > len(r.d_phys_schedule):
                    avg_r = int(round(sum(r.d_phys_schedule) / max(1, len(r.d_phys_schedule))))
                    recip_consume_cap += avg_r * (usable_days_at_recip - len(r.d_phys_schedule))
                if recip_consume_cap <= 0:
                    continue

                w_exp = sim["expired"].get(lot.lot_id, 0)
                c_b = lot.free_quanta - w_exp
                max_sur = 0 if d_info["is_short"] else c_b
                if w_exp == 0 and max_sur == 0:
                    continue
                arcs.append((d_id, r.facility_id, lot, rte, w_exp, max_sur, recip_consume_cap))

    if not arcs:
        return OptimizationResult(
            medicine_id=medicine_id,
            solver_status="LEXICOGRAPHIC_OPTIMAL",
            recommendations=[],
            unmet_deficits={r.facility_id: r.target_deficit_quanta for r in recipients},
            infeasible_reasons=infeasible_reasons,
        )

    # Build variable index map
    var_names: List[str] = []
    lb: List[float] = []
    ub: List[float] = []
    integrality: List[int] = []

    def add_var(name: str, low: float, high: float, is_int: bool) -> int:
        idx = len(var_names)
        var_names.append(name)
        lb.append(low)
        ub.append(high)
        integrality.append(1 if is_int else 0)
        return idx

    x_exp_idx: Dict[int, int] = {}
    x_sur_idx: Dict[int, int] = {}
    for a_i, (_, _, lot, rte, w_exp, max_sur, recip_cap) in enumerate(arcs):
        cap = min(lot.free_quanta, rte.max_capacity_quanta, recip_cap)
        x_exp_idx[a_i] = add_var(f"x_exp_{a_i}", 0, min(w_exp, cap), True)
        x_sur_idx[a_i] = add_var(f"x_sur_{a_i}", 0, min(max_sur, cap), True)

    active_routes: List[Tuple[str, str, RouteOptProfile]] = []
    seen_rtes = set()
    for d_id, r_id, _, rte, _, _, _ in arcs:
        if (d_id, r_id) not in seen_rtes:
            seen_rtes.add((d_id, r_id))
            active_routes.append((d_id, r_id, rte))
    y_idx: Dict[Tuple[str, str], int] = {
        (d_id, r_id): add_var(f"y_{d_id}_{r_id}", 0, 1, True)
        for d_id, r_id, _ in active_routes
    }

    u_idx: Dict[str, int] = {
        r.facility_id: add_var(f"u_{r.facility_id}", 0, r.target_deficit_quanta, True)
        for r in recipients
    }

    # Donor daily FEFO balance variables (s_pre, s_close, u_lot, z_lot) for donors with outgoing arcs
    active_donors = sorted({d_id for d_id, _, _, _, _, _, _ in arcs})
    s_close_idx: Dict[Tuple[str, str, int], int] = {}
    s_pre_idx: Dict[Tuple[str, str, int], int] = {}
    u_lot_idx: Dict[Tuple[str, str, int], int] = {}
    z_lot_idx: Dict[Tuple[str, str, int], int] = {}
    d_served_idx: Dict[Tuple[str, int], int] = {}

    for d_id in active_donors:
        d_info = donor_pre[d_id]
        h_d = d_info["h_donor"]
        ordered = donor_lots[d_id]
        for t in range(1, h_d + 1):
            d_served_idx[(d_id, t)] = add_var(f"d_srv_{d_id}_{t}", 0, float(facilities[d_id].d_phys_schedule[t - 1]), False)
        for lot in ordered:
            if lot.arrival_day == 0:
                s_close_idx[(d_id, lot.lot_id, 0)] = add_var(f"sc_{d_id}_{lot.lot_id}_0", 0, float(lot.free_quanta), False)
            for t in range(1, h_d + 1):
                if lot.arrival_day <= t <= lot.expiry_day:
                    s_pre_idx[(d_id, lot.lot_id, t)] = add_var(f"sp_{d_id}_{lot.lot_id}_{t}", 0, float(lot.free_quanta), False)
                    u_lot_idx[(d_id, lot.lot_id, t)] = add_var(f"ul_{d_id}_{lot.lot_id}_{t}", 0, float(facilities[d_id].d_phys_schedule[t - 1]), False)
                    z_lot_idx[(d_id, lot.lot_id, t)] = add_var(f"z_{d_id}_{lot.lot_id}_{t}", 0, 1, True)
                    if t < lot.expiry_day:
                        s_close_idx[(d_id, lot.lot_id, t)] = add_var(f"sc_{d_id}_{lot.lot_id}_{t}", 0, float(lot.free_quanta), False)

    n_vars = len(var_names)
    rows: List[np.ndarray] = []
    row_lb: List[float] = []
    row_ub: List[float] = []

    def add_con(coeffs: Dict[int, float], low: float, high: float) -> None:
        r_arr = np.zeros(n_vars, dtype=float)
        for idx, val in coeffs.items():
            r_arr[idx] += val
        rows.append(r_arr)
        row_lb.append(low)
        row_ub.append(high)

    # 1. Batch availability limits: sum_r (x_exp + x_sur) <= free_quanta
    arcs_by_donor_lot: Dict[Tuple[str, str], List[int]] = {}
    for a_i, (d_id, _, lot, _, _, _, _) in enumerate(arcs):
        arcs_by_donor_lot.setdefault((d_id, lot.lot_id), []).append(a_i)
    for (d_id, lot_id), a_list in arcs_by_donor_lot.items():
        lot_obj = next(l for l in donor_lots[d_id] if l.lot_id == lot_id)
        c = {}
        for a_i in a_list:
            c[x_exp_idx[a_i]] = 1.0
            c[x_sur_idx[a_i]] = 1.0
        add_con(c, -np.inf, float(lot_obj.free_quanta))

    # 2. Recipient deficit balance & consumption cap & storage capacity
    for r in recipients:
        r_arcs = [a_i for a_i, (_, r_id, _, _, _, _, _) in enumerate(arcs) if r_id == r.facility_id]
        # u_r + sum(x) >= target_deficit
        c_def = {u_idx[r.facility_id]: 1.0}
        c_vol: Dict[int, float] = {}
        for a_i in r_arcs:
            c_def[x_exp_idx[a_i]] = 1.0
            c_def[x_sur_idx[a_i]] = 1.0
            v_b = float(arcs[a_i][2].storage_volume_per_quantum_ml)
            c_vol[x_exp_idx[a_i]] = v_b
            c_vol[x_sur_idx[a_i]] = v_b
        add_con(c_def, float(r.target_deficit_quanta), np.inf)
        if c_vol:
            add_con(c_vol, -np.inf, float(r.remaining_capacity_ml))

    # 3. Route capacity & activation linking
    for d_id, r_id, rte in active_routes:
        rt_arcs = [a_i for a_i, (di, ri, _, _, _, _, _) in enumerate(arcs) if di == d_id and ri == r_id]
        c_rt = {y_idx[(d_id, r_id)]: -float(rte.max_capacity_quanta)}
        for a_i in rt_arcs:
            c_rt[x_exp_idx[a_i]] = 1.0
            c_rt[x_sur_idx[a_i]] = 1.0
        add_con(c_rt, -np.inf, 0.0)

    # 4. Donor daily FEFO balance & SafetyBuffer_eff constraints
    for d_id in active_donors:
        d_info = donor_pre[d_id]
        h_d = d_info["h_donor"]
        ordered = donor_lots[d_id]
        sim = d_info["sim"]
        safety_buf = d_info["safety_buf"]
        d_sched = facilities[d_id].d_phys_schedule

        for lot in ordered:
            if lot.arrival_day == 0:
                # s_close[b, 0] + sum_r (x_exp + x_sur) = free_quanta
                c0 = {s_close_idx[(d_id, lot.lot_id, 0)]: 1.0}
                for a_i in arcs_by_donor_lot.get((d_id, lot.lot_id), []):
                    c0[x_exp_idx[a_i]] = 1.0
                    c0[x_sur_idx[a_i]] = 1.0
                add_con(c0, float(lot.free_quanta), float(lot.free_quanta))

        for t in range(1, h_d + 1):
            active_lots_t = [l for l in ordered if l.arrival_day <= t <= l.expiry_day]
            # sum u[b, t] == d_served[d, t]
            c_dem = {d_served_idx[(d_id, t)]: -1.0}
            for l in active_lots_t:
                c_dem[u_lot_idx[(d_id, l.lot_id, t)]] = 1.0
            add_con(c_dem, 0.0, 0.0)

            # d_served[d, t] >= d_served_pre[t-1]
            min_srv = float(sim["d_served_pre"][t - 1]) if d_info["is_short"] else float(d_sched[t - 1])
            add_con({d_served_idx[(d_id, t)]: 1.0}, min_srv, float(d_sched[t - 1]))

            # Daily batch balance & FEFO Big-M
            for k_idx, l in enumerate(active_lots_t):
                arr_t = float(l.free_quanta) if l.arrival_day == t else 0.0
                c_bal = {
                    s_pre_idx[(d_id, l.lot_id, t)]: 1.0,
                    u_lot_idx[(d_id, l.lot_id, t)]: 1.0,
                }
                if (d_id, l.lot_id, t - 1) in s_close_idx:
                    c_bal[s_close_idx[(d_id, l.lot_id, t - 1)]] = -1.0
                add_con(c_bal, arr_t, arr_t)

                if t < l.expiry_day:
                    add_con(
                        {s_close_idx[(d_id, l.lot_id, t)]: 1.0, s_pre_idx[(d_id, l.lot_id, t)]: -1.0},
                        0.0,
                        0.0,
                    )

                # Exhaustion linking: s_pre[b_k, t] + free_quanta * z[b_k, t] <= free_quanta
                add_con(
                    {s_pre_idx[(d_id, l.lot_id, t)]: 1.0, z_lot_idx[(d_id, l.lot_id, t)]: float(l.free_quanta)},
                    -np.inf,
                    float(l.free_quanta),
                )
                # FEFO precedence: u[b_m, t] - d_sched[t] * z[b_k, t] <= 0 for all m > k
                for l_later in active_lots_t[k_idx + 1 :]:
                    add_con(
                        {u_lot_idx[(d_id, l_later.lot_id, t)]: 1.0, z_lot_idx[(d_id, l.lot_id, t)]: -float(d_sched[t - 1])},
                        -np.inf,
                        0.0,
                    )

            # Closing usable inventory >= SafetyBuffer_eff[d, t]
            sb_eff = float(min(safety_buf, sim["i_usable_pre"][t - 1])) if d_info["is_short"] else float(safety_buf)
            c_sb: Dict[int, float] = {}
            for l in ordered:
                if (d_id, l.lot_id, t) in s_close_idx:
                    c_sb[s_close_idx[(d_id, l.lot_id, t)]] = 1.0
            if c_sb:
                add_con(c_sb, sb_eff, np.inf)
            elif sb_eff > 0:
                # Impossible to meet safety buffer if zero lots survive past t
                return OptimizationResult(
                    medicine_id=medicine_id,
                    solver_status="LEXICOGRAPHIC_OPTIMAL",
                    recommendations=[],
                    unmet_deficits={r.facility_id: r.target_deficit_quanta for r in recipients},
                    infeasible_reasons=infeasible_reasons,
                )

    A_mat = np.vstack(rows)
    constraints = LinearConstraint(A_mat, np.array(row_lb), np.array(row_ub))
    bounds = Bounds(np.array(lb), np.array(ub))
    integ_arr = np.array(integrality, dtype=int)
    opts = {"time_limit": settings.milp_stage_time_limit_sec}

    # --- STAGE 1: Minimize clinically & urgency-weighted unmet demand ---
    c1 = np.zeros(n_vars, dtype=float)
    for r in recipients:
        omega = 1.0 / max(0.5, r.days_remaining)
        c1[u_idx[r.facility_id]] = clinical_criticality_weight * omega

    res1 = milp(c=c1, integrality=integ_arr, bounds=bounds, constraints=constraints, options=opts)
    if res1.status == 2:  # Infeasible
        return OptimizationResult(
            medicine_id=medicine_id,
            solver_status="INFEASIBLE",
            recommendations=[],
            unmet_deficits={r.facility_id: r.target_deficit_quanta for r in recipients},
            infeasible_reasons=infeasible_reasons,
        )
    if res1.x is None:
        return OptimizationResult(
            medicine_id=medicine_id,
            solver_status="SOLVER_ERROR",
            recommendations=[],
            unmet_deficits={r.facility_id: r.target_deficit_quanta for r in recipients},
            infeasible_reasons=infeasible_reasons,
        )
    if res1.status != 0:  # Time limit or non-optimal incumbent
        return _extract_solution(
            medicine_id, storage_requirement, "FEASIBLE_STAGE1_TIMEOUT",
            res1.x, arcs, x_exp_idx, x_sur_idx, u_idx, recipients, infeasible_reasons,
        )

    z1_star = float(np.dot(c1, res1.x))
    rows.append(c1.copy())
    row_lb.append(-np.inf)
    row_ub.append(z1_star + settings.milp_tolerance)
    constraints2 = LinearConstraint(np.vstack(rows), np.array(row_lb), np.array(row_ub))

    # --- STAGE 2: Maximize expiry-excess recovery (locking Z1*) ---
    c2 = np.zeros(n_vars, dtype=float)
    for a_i in range(len(arcs)):
        c2[x_exp_idx[a_i]] = -1.0  # maximize sum(x_exp)

    res2 = milp(c=c2, integrality=integ_arr, bounds=bounds, constraints=constraints2, options=opts)
    if res2.x is None:
        return _extract_solution(
            medicine_id, storage_requirement, "FEASIBLE_STAGE2_TIMEOUT",
            res1.x, arcs, x_exp_idx, x_sur_idx, u_idx, recipients, infeasible_reasons,
        )
    if res2.status != 0:
        return _extract_solution(
            medicine_id, storage_requirement, "FEASIBLE_STAGE2_TIMEOUT",
            res2.x, arcs, x_exp_idx, x_sur_idx, u_idx, recipients, infeasible_reasons,
        )

    z2_star = float(np.dot(c2, res2.x))
    rows.append(c2.copy())
    row_lb.append(-np.inf)
    row_ub.append(z2_star + settings.milp_tolerance)
    constraints3 = LinearConstraint(np.vstack(rows), np.array(row_lb), np.array(row_ub))

    # --- STAGE 3: Minimize fixed dispatch + transport + handling cost (locking Z1*, Z2*) ---
    c3 = np.zeros(n_vars, dtype=float)
    for d_id, r_id, rte in active_routes:
        c3[y_idx[(d_id, r_id)]] = rte.fixed_dispatch_cost_inr
    for a_i, (_, _, _, rte, _, _, _) in enumerate(arcs):
        unit_cost = rte.cost_per_quantum_inr + rte.handling_cost_per_quantum_inr
        c3[x_exp_idx[a_i]] = unit_cost
        c3[x_sur_idx[a_i]] = unit_cost

    res3 = milp(c=c3, integrality=integ_arr, bounds=bounds, constraints=constraints3, options=opts)
    if res3.x is None:
        return _extract_solution(
            medicine_id, storage_requirement, "FEASIBLE_STAGE3_TIMEOUT",
            res2.x, arcs, x_exp_idx, x_sur_idx, u_idx, recipients, infeasible_reasons,
        )
    final_status = "LEXICOGRAPHIC_OPTIMAL" if res3.status == 0 else "FEASIBLE_STAGE3_TIMEOUT"
    return _extract_solution(
        medicine_id, storage_requirement, final_status,
        res3.x, arcs, x_exp_idx, x_sur_idx, u_idx, recipients, infeasible_reasons,
    )


def _extract_solution(
    medicine_id: str,
    storage_class: str,
    solver_status: str,
    x_vec: np.ndarray,
    arcs: List[Tuple[str, str, UnifiedLot, RouteOptProfile, int, int, int]],
    x_exp_idx: Dict[int, int],
    x_sur_idx: Dict[int, int],
    u_idx: Dict[str, int],
    recipients: List[FacilityOptProfile],
    infeasible_reasons: List[Dict[str, Any]],
) -> OptimizationResult:
    grouped: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for a_i, (d_id, r_id, lot, rte, _, _, _) in enumerate(arcs):
        q_exp = int(round(x_vec[x_exp_idx[a_i]]))
        q_sur = int(round(x_vec[x_sur_idx[a_i]]))
        tot = q_exp + q_sur
        if tot <= 0:
            continue
        key = (d_id, r_id)
        if key not in grouped:
            grouped[key] = {
                "route": rte,
                "batch_allocations": [],
                "total_quanta": 0,
                "exp_quanta": 0,
                "sur_quanta": 0,
            }
        grouped[key]["batch_allocations"].append({
            "batch_id": lot.lot_id,
            "allocated_quanta": tot,
            "expiry_excess_quanta": q_exp,
            "surplus_quanta": q_sur,
            "conversion_config_id": lot.conversion_config_id,
            "conversion_version": lot.conversion_version,
            "storage_volume_per_quantum_ml": lot.storage_volume_per_quantum_ml,
            "expiry_day": lot.expiry_day,
        })
        grouped[key]["total_quanta"] += tot
        grouped[key]["exp_quanta"] += q_exp
        grouped[key]["sur_quanta"] += q_sur

    recs: List[TransferRecommendation] = []
    for (d_id, r_id), g in grouped.items():
        rte = g["route"]
        q = g["total_quanta"]
        t_cost = round(rte.fixed_dispatch_cost_inr + q * rte.cost_per_quantum_inr, 2)
        h_cost = round(q * rte.handling_cost_per_quantum_inr, 2)
        recs.append(
            TransferRecommendation(
                medicine_id=medicine_id,
                donor_facility_id=d_id,
                recipient_facility_id=r_id,
                route_id=rte.route_id,
                storage_class=storage_class,
                transit_time_days=rte.transit_time_days,
                transport_cost_inr=t_cost,
                handling_cost_inr=h_cost,
                batch_allocations=g["batch_allocations"],
                total_quanta=q,
                expiry_excess_quanta=g["exp_quanta"],
                surplus_quanta=g["sur_quanta"],
                solver_status=solver_status,
            )
        )

    unmet = {r.facility_id: int(round(x_vec[u_idx[r.facility_id]])) for r in recipients}
    return OptimizationResult(
        medicine_id=medicine_id,
        solver_status=solver_status,
        recommendations=recs,
        unmet_deficits=unmet,
        infeasible_reasons=infeasible_reasons,
    )
