export type Role = "REGIONAL_ADMIN" | "LOGISTICS_OPERATOR" | "PHARMACY_OFFICER" | "AUDITOR";

export interface OverviewResponse {
  kpis: {
    total_facilities: number;
    medicines_monitored: number;
    critical_shortage_alerts: number;
    expiry_risk_units: number;
    pending_transfer_proposals: number;
    immediate_procurement_alerts: number;
  };
  inventory_matrix: Array<{
    medicine_id: string;
    medicine_name: string;
    unit: string;
    facilities: Record<
      string,
      {
        facility_name: string;
        available_quanta: number;
        days_remaining: number;
        risk_class: string;
        risk_score: number;
      }
    >;
  }>;
  top_risks: Array<{
    facility_id: string;
    medicine_id: string;
    overall_score: number;
    risk_category: string;
    days_remaining_score: number;
    deficit_score: number;
    lead_time_score: number;
    volatility_score: number;
    history_score: number;
    recommended_action: string;
  }>;
}

export interface ForecastItem {
  id: string;
  facility_id: string;
  medicine_id: string;
  selected_model: string;
  demand_pattern: string;
  predicted_daily_demand: number;
  residual_std_dev: number;
  days_remaining: number;
  estimated_stockout_date: string | null;
  safety_stock_breach_date: string | null;
  stockout_prob_3d: number;
  stockout_prob_7d: number;
  stockout_prob_14d: number;
  risk_class: string;
  cv_mae: number | null;
  cv_wape: number | null;
  cv_bias: number | null;
  holdout_mae: number | null;
  holdout_wape: number | null;
  holdout_bias: number | null;
  baseline_wape: number | null;
  validation_method: string;
  ridge_eligibility: string;
  trajectory: Array<{
    day: number;
    date: string;
    predicted_stock: number;
    p10_stock: number;
    p90_stock: number;
    daily_demand: number;
    d_phys_quanta: number;
  }>;
}

export interface ProposalItem {
  id: string;
  root_shipment_id: string;
  medicine_id: string;
  donor_facility_id: string;
  recipient_facility_id: string;
  storage_class: string;
  proposed_quanta: number;
  dispatched_quanta: number;
  received_good_quanta: number;
  in_transit_to_recipient_quanta: number;
  expiry_excess_quanta: number;
  surplus_quanta: number;
  transit_time_days: number;
  transport_cost_inr: number;
  handling_cost_inr: number;
  expected_arrival_date: string;
  status: string;
  solver_status: string;
  batch_allocations: Array<{
    batch_id: string;
    allocated_quanta: number;
    storage_volume_per_quantum_ml: number;
    expiry_date: string;
  }>;
}
