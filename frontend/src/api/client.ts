import type {
  ActionResponse,
  AuditLogItem,
  AuthSession,
  BatchesResponse,
  ConfigResponse,
  DecisionItem,
  ExpiryResponse,
  ForecastsResponse,
  ImpactComparison,
  OverviewResponse,
  ProcurementItem,
  ProposalItem,
  SimulationEventResponse,
  TwinResponse,
} from "../types/medisight";

const API_ORIGIN = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/+$/, "");
const BASE = `${API_ORIGIN}/api/v1`;

let authToken: string | null = null;

export function setAuthToken(tok: string | null) {
  authToken = tok;
}

export function getErrorMessage(err: unknown, fallback = "Unexpected error"): string {
  if (err instanceof Error && err.message) return err.message;
  if (typeof err === "string" && err) return err;
  return fallback;
}

async function req<T>(path: string, opts: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(opts.headers as Record<string, string> | undefined),
  };
  if (authToken) {
    headers["Authorization"] = `Bearer ${authToken}`;
  }
  const res = await fetch(`${BASE}${path}`, { ...opts, headers });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `HTTP ${res.status}`);
  }
  return res.json();
}

export const api = {
  login: (username: string, password: string) =>
    req<AuthSession>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),
  logout: () => req<ActionResponse>("/auth/logout", { method: "POST" }),
  demoSwitch: (role: string) =>
    req<AuthSession>("/auth/demo-switch", {
      method: "POST",
      body: JSON.stringify({ role }),
    }),
  getOverview: () => req<OverviewResponse>("/dashboard/overview"),
  getBatches: () => req<BatchesResponse>("/inventory/batches"),
  getForecasts: () => req<ForecastsResponse>("/forecasts"),
  getExpiry: () => req<ExpiryResponse>("/expiry/analysis"),
  getRisks: () => req<{ assessments: OverviewResponse["top_risks"] }>("/risk/assessments"),
  getProposals: () => req<{ proposals: ProposalItem[] }>("/redistribution/proposals"),
  optimize: () => req<ActionResponse>("/redistribution/optimize", { method: "POST" }),
  approveProposal: (id: string) => req<ActionResponse>(`/redistribution/proposals/${id}/approve`, { method: "POST" }),
  rejectProposal: (id: string, reason: string) =>
    req<ActionResponse>(`/redistribution/proposals/${id}/reject`, { method: "POST", body: JSON.stringify({ reason }) }),
  cancelProposal: (id: string, reason: string) =>
    req<ActionResponse>(`/redistribution/proposals/${id}/cancel`, { method: "POST", body: JSON.stringify({ reason }) }),
  dispatchProposal: (id: string) => req<ActionResponse>(`/redistribution/proposals/${id}/dispatch`, { method: "POST" }),
  receiveProposal: (id: string, received_good_quanta: number) =>
    req<ActionResponse>(`/redistribution/proposals/${id}/receive`, {
      method: "POST",
      body: JSON.stringify({ event_id: `ev-${Date.now()}`, received_good_quanta, discrepancy_quanta: 0, may_still_arrive: true }),
    }),
  getProcurement: () => req<{ recommendations: ProcurementItem[] }>("/procurement/recommendations"),
  getDecisions: () => req<{ decisions: DecisionItem[] }>("/decisions/traces"),
  getImpact: () => req<ImpactComparison>("/impact/comparison"),
  getTwin: () => req<TwinResponse>("/simulation/twin"),
  simulateEvent: (event_type: string, target_id?: string, magnitude?: number) =>
    req<SimulationEventResponse>("/simulation/event", { method: "POST", body: JSON.stringify({ event_type, target_id, magnitude }) }),
  resetSimulation: () => req<ActionResponse>("/simulation/reset", { method: "POST" }),
  getAuditLogs: () => req<{ audit_logs: AuditLogItem[] }>("/audit-logs"),
  getConfig: () => req<ConfigResponse>("/config"),
};
