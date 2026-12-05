"""Application configuration, localization defaults, and optimization/risk weights."""

import os
from dataclasses import dataclass, field
from typing import Dict, List


@dataclass
class LocalizationConfig:
    currency_code: str = "INR"
    currency_symbol: str = "₹"
    date_format: str = "YYYY-MM-DD"
    default_timezone: str = "Asia/Kolkata"


@dataclass
class RiskWeights:
    """Documented 0-100 risk scoring weights (sum = 1.0)."""
    days_remaining: float = 0.35
    safety_deficit: float = 0.20
    lead_time_exposure: float = 0.20
    demand_volatility: float = 0.15
    historical_breaches: float = 0.10


@dataclass
class AppSettings:
    db_path: str = "medisight.db"
    demo_mode: bool = field(default_factory=lambda: os.getenv("MEDISIGHT_DEMO_MODE", "true").lower() == "true")
    cors_origins: List[str] = field(
        default_factory=lambda: [
            o.strip()
            for o in os.getenv(
                "MEDISIGHT_CORS_ORIGINS",
                "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000",
            ).split(",")
            if o.strip()
        ]
    )
    session_ttl_hours: int = 8
    milp_stage_time_limit_sec: float = 5.0
    milp_tolerance: float = 1e-6
    bootstrap_paths: int = 500
    bootstrap_seed: int = 42
    target_coverage_days: int = 21
    holdout_days: int = 7
    cv_folds: int = 3
    ridge_min_days: int = 80
    ridge_min_fold_rows: int = 45
    sba_alpha: float = 0.25
    ewma_alpha: float = 0.30
    localization: LocalizationConfig = field(default_factory=LocalizationConfig)
    risk_weights: RiskWeights = field(default_factory=RiskWeights)


settings = AppSettings()

# Role permission matrix (v3.1+ RBAC)
ROLE_PERMISSIONS: Dict[str, set] = {
    "REGIONAL_ADMIN": {
        "VIEW",
        "OPTIMIZE",
        "APPROVE_TRANSFER",
        "REJECT_TRANSFER",
        "CANCEL_TRANSFER",
        "APPROVE_RETURN",
        "CANCEL_RETURN",
        "CONFIRM_RETURN_ARRIVAL",
        "CONFIRM_LOSS",
        "ABORT_RETURN",
        "REDIRECT_TRANSFER",
        "FINAL_RECONCILE",
        "APPROVE_DISPOSAL",
        "REVOKE_DISPOSAL",
        "ADMIT_QUARANTINE_HOLD",
        "SIMULATE",
        "UPDATE_CONFIG",
    },
    "LOGISTICS_OPERATOR": {
        "VIEW",
        "DISPATCH_TRANSFER",
        "RECEIVE_TRANSFER",
        "FAIL_TRANSFER",
        "COLLECT_RETURN",
        "REPORT_DISCREPANCY",
        "LOCATE_DISCREPANCY",
        "EXECUTE_DISPOSAL",
    },
    "PHARMACY_OFFICER": {
        "VIEW",
        "RECORD_CONSUMPTION",
        "CONFIRM_LOCAL_PO",
        "EXECUTE_DISPOSAL",
    },
    "AUDITOR": {
        "VIEW",
    },
    "SYSTEM": {
        "VIEW",
        "OPTIMIZE",
        "EXPIRE_STOCK",
        "SIMULATE",
    },
}
