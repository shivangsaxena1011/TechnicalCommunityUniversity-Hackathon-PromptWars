"""Unit tests for adaptive forecasting, RidgeCV fold gating, SBA, cumulative-ceiling, and FEFO."""

from datetime import date, timedelta
from decimal import Decimal

from app.engines.expiry import UnifiedLot, simulate_pre_transfer_fefo, sort_lots_fefo
from app.engines.forecasting import (
    _predict_sba,
    count_valid_ridge_rows,
    cumulative_ceiling_schedule,
    run_forecast_for_pair,
)
import numpy as np


def test_ridgecv_fold1_30_valid_rows_on_t82_censored():
    """T=82 with censored days 15..24 (0-idx 14..23) yields 47 - 17 = 30 valid rows in Fold 1 (< 45)."""
    vals = np.ones(82, dtype=float)
    vals[14:24] = np.nan  # Days 15..24 (10 censored days)
    # Fold 1 training window is days 1..54 (0-idx 0..53), nominal targets 7..53 (47 rows)
    valid = count_valid_ridge_rows(vals, 7, 53)
    assert len(valid) == 30


def test_sba_initialization_and_sparse_fallback():
    """Uncensored [0,0,6,0,0,0,0,10,0,0] -> z0=8.0, p0=4.0, rate = 0.875 * 2 = 1.75/day."""
    arr = np.array([0, 0, 6, 0, 0, 0, 0, 10, 0, 0], dtype=float)
    rate, tag = _predict_sba(arr, alpha=0.25)
    assert tag == "SBA_INITIALIZED"
    assert abs(rate - 1.75) < 1e-6

    sparse = np.array([0, 0, 5, 0, 0], dtype=float)
    s_rate, s_tag = _predict_sba(sparse, alpha=0.25)
    assert s_tag == "LOW_CONFIDENCE_SPARSE"
    assert abs(s_rate - 1.0) < 1e-6


def test_dormant_zero_consumption_not_healthy():
    today = date(2026, 12, 6)
    dates = [today - timedelta(days=30 - i) for i in range(30)]
    fc_zero_stock = run_forecast_for_pair("FAC-A", "MED-X", dates, [0.0] * 30, ["NONE"] * 30, 0, 5, Decimal("1"), today)
    assert fc_zero_stock.demand_pattern == "DORMANT"
    assert fc_zero_stock.risk_class == "HIGH"

    fc_with_stock = run_forecast_for_pair("FAC-A", "MED-X", dates, [0.0] * 30, ["NONE"] * 30, 10, 5, Decimal("1"), today)
    assert fc_with_stock.risk_class == "MODERATE"


def test_cumulative_ceiling_indivisible_and_divisible():
    sched_int = cumulative_ceiling_schedule([1.5, 1.5, 1.5, 1.5], Decimal("1"))
    assert sched_int == [2, 1, 2, 1]

    sched_div = cumulative_ceiling_schedule([1.23, 1.23, 1.23, 1.23], Decimal("0.1"))
    assert sched_div == [13, 12, 12, 13]  # 1.3, 1.2, 1.2, 1.3 L in 0.1L quanta


def test_unified_fefo_replenishment_expiring_before_existing():
    """R1 arrives Day 2 expiring Day 4; must drain before B1 expiring Day 10, preserving exact conservation."""
    lots = [
        UnifiedLot("B1", "FAC-A", "MED-X", arrival_day=0, expiry_day=10, free_quanta=10, storage_class="COLD_CHAIN", conversion_config_id="C1", conversion_version=1, storage_volume_per_quantum_ml=180, unit_cost_inr=450.0),
        UnifiedLot("R1", "FAC-A", "MED-X", arrival_day=2, expiry_day=4, free_quanta=6, storage_class="COLD_CHAIN", conversion_config_id="C1", conversion_version=1, storage_volume_per_quantum_ml=180, unit_cost_inr=450.0),
    ]
    d_sched = [2, 2, 2, 1, 2, 2]  # Day 4 demand=1 leaves 1 unit of R1 to expire at EOD 4
    sim = simulate_pre_transfer_fefo(lots, d_sched, horizon=4)
    assert sim["consumed"]["R1"] == 5
    assert sim["expired"]["R1"] == 1
    assert sim["i_usable_pre"][0] == 8  # Day 1 consumed 2 from B1 -> 8 left
    assert sim["i_usable_pre"][3] == 8  # End of Day 4: B1 still has 8 left (Days 2-4 used R1)


def test_deterministic_fefo_tiebreaker():
    l1 = UnifiedLot("B-2", "F", "M", arrival_day=0, expiry_day=10, free_quanta=5, storage_class="AMBIENT", conversion_config_id="C", conversion_version=1, storage_volume_per_quantum_ml=100, unit_cost_inr=10.0)
    l2 = UnifiedLot("B-1", "F", "M", arrival_day=0, expiry_day=10, free_quanta=5, storage_class="AMBIENT", conversion_config_id="C", conversion_version=1, storage_volume_per_quantum_ml=100, unit_cost_inr=10.0)
    l3 = UnifiedLot("R-1", "F", "M", arrival_day=2, expiry_day=10, free_quanta=5, storage_class="AMBIENT", conversion_config_id="C", conversion_version=1, storage_volume_per_quantum_ml=100, unit_cost_inr=10.0)
    ordered = sort_lots_fefo([l3, l1, l2])
    assert [x.lot_id for x in ordered] == ["B-1", "B-2", "R-1"]
