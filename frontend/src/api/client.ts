const API_ORIGIN = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/+$/, "");
const BASE = `${API_ORIGIN}/api/v1`;

let authToken: string | null = null;

export function setAuthToken(tok: string | null) {
  authToken = tok;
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
    req<{ token: string; actor_id: string; role: string; username: string }>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),
  logout: () => req<{ status: string }>("/auth/logout", { method: "POST" }),
  demoSwitch: (role: string) =>
    req<{ token: string; actor_id: string; role: string; username: string }>("/auth/demo-switch", {
      method: "POST",
      body: JSON.stringify({ role }),
    }),
  getOverview: () => req<any>("/dashboard/overview"),
  getBatches: () => req<any>("/inventory/batches"),
  getForecasts: () => req<any>("/forecasts"),
  getExpiry: () => req<any>("/expiry/analysis"),
  getRisks: () => req<any>("/risk/assessments"),
  getProposals: () => req<any>("/redistribution/proposals"),
  optimize: () => req<any>("/redistribution/optimize", { method: "POST" }),
  approveProposal: (id: string) => req<any>(`/redistribution/proposals/${id}/approve`, { method: "POST" }),
  rejectProposal: (id: string, reason: string) =>
    req<any>(`/redistribution/proposals/${id}/reject`, { method: "POST", body: JSON.stringify({ reason }) }),
  cancelProposal: (id: string, reason: string) =>
    req<any>(`/redistribution/proposals/${id}/cancel`, { method: "POST", body: JSON.stringify({ reason }) }),
  dispatchProposal: (id: string) => req<any>(`/redistribution/proposals/${id}/dispatch`, { method: "POST" }),
  receiveProposal: (id: string, received_good_quanta: number) =>
    req<any>(`/redistribution/proposals/${id}/receive`, {
      method: "POST",
      body: JSON.stringify({ event_id: `ev-${Date.now()}`, received_good_quanta, discrepancy_quanta: 0, may_still_arrive: true }),
    }),
  getProcurement: () => req<any>("/procurement/recommendations"),
  getDecisions: () => req<any>("/decisions/traces"),
  getImpact: () => req<any>("/impact/comparison"),
  getTwin: () => req<any>("/simulation/twin"),
  simulateEvent: (event_type: string, target_id?: string, magnitude?: number) =>
    req<any>("/simulation/event", { method: "POST", body: JSON.stringify({ event_type, target_id, magnitude }) }),
  resetSimulation: () => req<any>("/simulation/reset", { method: "POST" }),
  getAuditLogs: () => req<any>("/audit-logs"),
  getConfig: () => req<any>("/config"),
};
