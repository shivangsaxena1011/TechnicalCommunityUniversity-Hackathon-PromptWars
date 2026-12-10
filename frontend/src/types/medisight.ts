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

export interface AuthSession {
  token: string;
  actor_id: string;
  role: Role;
  username: string;
}

export interface BatchItem {
  id: string;
  facility_id: string;
  medicine_id: string;
  medicine_name: string;
  storage_class: string;
  on_hand_quanta: number;
  reserved_outbound_quanta: number;
  return_approved_stock_quanta: number;
  available_to_promise_quanta: number;
  expiry_date: string;
  storage_volume_per_quantum_ml?: number;
}

export interface StorageCapacity {
  facility_id: string;
  storage_class: string;
  max_volume_ml: number;
  used_volume_ml: number;
  committed_inbound_vol_ml: number;
}

export interface BatchesResponse {
  batches: BatchItem[];
  storage_capacities: StorageCapacity[];
}

export interface ForecastsResponse {
  forecasts: ForecastItem[];
  synthetic_data_disclaimer: string;
}

export interface ExpiryItem {
  batch_id: string;
  facility_id: string;
  medicine_id: string;
  medicine_name: string;
  days_to_expiry: number;
  units_at_risk: number;
  financial_exposure_inr: number;
  status: string;
}

export interface QuarantineRecord {
  id: string;
  facility_id: string;
  medicine_id: string;
  storage_class: string;
  quanta: number;
  status: string;
}

export interface ExpiryResponse {
  expiry_items: ExpiryItem[];
  quarantine_records: QuarantineRecord[];
}

export interface ProcurementItem {
  id: string;
  facility_id: string;
  medicine_id: string;
  medicine_name: string;
  supplier_name: string;
  base_lead_time_days: number;
  quantity_quanta: number;
  estimated_cost_inr: number;
  priority: string;
}

export interface DecisionTraceStep {
  step: string;
  detail: string;
}

export interface DecisionItem {
  id: string;
  summary: string;
  what_happening: string;
  why_happening: string;
  expected_impact?: {
    outcome_type: string;
    stockout_days_prevented: number;
    units_saved_from_expiry: number;
    net_estimated_value_inr: number;
  };
  decision_trace?: DecisionTraceStep[];
}

export interface ImpactComparison {
  outcome_type: string;
  stockout_days_prevented: number;
  units_saved_from_expiry: number;
  transportation_expenses_inr: number;
  handling_expenses_inr: number;
  net_estimated_savings_inr: number;
  methodology_note: string;
}

export interface TwinFacility {
  id: string;
  name: string;
  facility_type: string;
  latitude: number;
  longitude: number;
  is_active: boolean;
  status_badge: string;
  max_risk_score: number;
  total_stock_quanta: number;
}

export interface TwinRoute {
  id: string;
  origin_facility_id: string;
  destination_facility_id: string;
  is_active?: boolean;
  is_available?: boolean;
}

export interface TwinEvent {
  id: string;
  event_type: string;
  target_id: string | null;
}

export interface TwinResponse {
  facilities: TwinFacility[];
  routes: TwinRoute[];
  active_transfers: ProposalItem[];
  active_events: TwinEvent[];
}

export interface SimulationEventResponse {
  event_id: string;
  event_type: string;
  before: OverviewResponse["kpis"];
  after: OverviewResponse["kpis"];
}

export interface AuditLogItem {
  id: string;
  timestamp: string;
  actor_id: string;
  actor_role: string;
  action_type: string;
  entity_type: string;
  entity_id: string;
  previous_state: string | null;
  new_state: string | null;
}

export interface ConfigResponse {
  currency_symbol: string;
  currency_code?: string;
  date_format?: string;
}

export interface ActionResponse {
  status: string;
  proposal_id?: string;
  new_token?: string;
}
