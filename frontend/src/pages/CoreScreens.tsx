import { useState } from "react";
import { api } from "../api/client";
import { TrajectoryChart } from "../components/charts/TrajectoryChart";
import type {
  BatchesResponse,
  ExpiryResponse,
  ForecastItem,
  OverviewResponse,
  ProposalItem,
  Role,
} from "../types/medisight";

const badgeCls = (risk: string) => {
  if (risk === "CRITICAL" || risk === "CONFIRMED_EXPIRED") return "bg-red-100 text-red-800 border-red-200 dark:bg-red-950/60 dark:text-red-300 dark:border-red-900";
  if (risk === "HIGH") return "bg-amber-100 text-amber-800 border-amber-200 dark:bg-amber-950/60 dark:text-amber-300 dark:border-amber-900";
  if (risk === "MODERATE") return "bg-sky-100 text-sky-800 border-sky-200 dark:bg-sky-950/60 dark:text-sky-300 dark:border-sky-900";
  return "bg-emerald-100 text-emerald-800 border-emerald-200 dark:bg-emerald-950/60 dark:text-emerald-300 dark:border-emerald-900";
};

export function ExecutiveCenter({
  overview,
  currencySymbol,
  onNavigate,
}: {
  overview: OverviewResponse | null;
  currencySymbol: string;
  onNavigate?: (screen: "expiry" | "redistribution" | "procurement" | "predictive") => void;
}) {
  if (!overview) return null;
  const k = overview.kpis;
  const kpiCards = [
    { label: "Facilities Monitored", value: k.total_facilities, accent: "text-slate-900 dark:text-slate-100", target: undefined },
    { label: "Medicines Tracked", value: k.medicines_monitored, accent: "text-slate-900 dark:text-slate-100", target: undefined },
    { label: "Critical/High Alerts", value: k.critical_shortage_alerts, accent: "text-red-600 dark:text-red-400", target: "predictive" as const },
    { label: "Expiry-Risk Units (30d)", value: k.expiry_risk_units, accent: "text-amber-600 dark:text-amber-400", target: "expiry" as const },
    { label: "Pending Transfers", value: k.pending_transfer_proposals, accent: "text-blue-600 dark:text-blue-400", target: "redistribution" as const },
    { label: "Immediate PO Alerts", value: k.immediate_procurement_alerts, accent: "text-rose-600 dark:text-rose-400", target: "procurement" as const },
  ];

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3">
        {kpiCards.map((c) => {
          const clickable = Boolean(c.target && onNavigate);
          return (
            <button
              key={c.label}
              type="button"
              disabled={!clickable}
              onClick={() => c.target && onNavigate?.(c.target)}
              className={`text-left rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-sm transition ${
                clickable
                  ? "hover:border-blue-400 dark:hover:border-blue-600 cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
                  : "cursor-default"
              }`}
            >
              <div className="text-xs font-medium text-slate-500 dark:text-slate-400">{c.label}</div>
              <div className={`mt-1 text-2xl font-semibold font-mono-num ${c.accent}`}>{c.value}</div>
            </button>
          );
        })}
      </div>

      <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5">
        <div className="flex items-center justify-between mb-4">
          <div>
            <h2 className="text-base font-semibold">Network Inventory Matrix (Available-to-Promise)</h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">Live facility-by-medicine stock, days of cover, and 0–100 risk score ({currencySymbol})</p>
          </div>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm border-collapse">
            <caption className="sr-only">Network Inventory Matrix showing available-to-promise quantities and risk class by facility</caption>
            <thead>
              <tr className="border-b border-slate-200 dark:border-slate-800 text-left text-xs uppercase text-slate-500">
                <th scope="col" className="py-2 pr-4">Medicine</th>
                {Object.keys(overview.inventory_matrix[0]?.facilities || {}).map((fid) => (
                  <th scope="col" key={fid} className="py-2 px-3">{fid}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {overview.inventory_matrix.map((row) => (
                <tr key={row.medicine_id} className="border-b border-slate-100 dark:border-slate-800/60">
                  <td className="py-3 pr-4 font-medium">{row.medicine_name}</td>
                  {Object.entries(row.facilities).map(([fid, cell]) => (
                    <td key={fid} className="py-3 px-3">
                      <div className="flex items-center gap-2">
                        <span className="font-mono-num font-semibold">{cell.available_quanta}</span>
                        <span className={`text-[11px] px-2 py-0.5 rounded border font-medium ${badgeCls(cell.risk_class)}`}>
                          {cell.days_remaining}d · {cell.risk_class}
                        </span>
                      </div>
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5">
        <h2 className="text-base font-semibold mb-3">Top Network Vulnerability Alerts (0–100 Risk Score)</h2>
        <div className="space-y-2">
          {overview.top_risks.map((r) => (
            <div key={`${r.facility_id}-${r.medicine_id}`} className="flex flex-wrap items-center justify-between gap-2 rounded border border-slate-200 dark:border-slate-800 px-3 py-2.5 text-sm">
              <div className="flex items-center gap-3">
                <span className={`text-xs px-2 py-0.5 rounded border font-mono-num font-semibold ${badgeCls(r.risk_category)}`}>
                  {r.overall_score}
                </span>
                <span className="font-medium">{r.facility_id} · {r.medicine_id}</span>
              </div>
              <span className="text-xs text-slate-600 dark:text-slate-400">{r.recommended_action}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

export function InventoryPage({ data }: { data: BatchesResponse | null }) {
  const [search, setSearch] = useState("");
  if (!data) return null;
  const filtered = data.batches.filter(
    (b) =>
      b.facility_id.toLowerCase().includes(search.toLowerCase()) ||
      b.medicine_name.toLowerCase().includes(search.toLowerCase()) ||
      b.id.toLowerCase().includes(search.toLowerCase())
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-base font-semibold">Batch-Level Inventory Ledger (On-Hand / Reserved / ATP)</h2>
        <div className="w-full sm:w-auto">
          <label htmlFor="batch-search" className="sr-only">Filter batch, facility, or medicine</label>
          <input
            id="batch-search"
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Filter batch, facility, medicine..."
            aria-label="Filter batch, facility, or medicine"
            className="w-full sm:w-72 rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-1.5 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
          />
        </div>
      </div>
      <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 overflow-x-auto">
        <table className="w-full text-sm">
          <caption className="sr-only">Batch-level inventory ledger with on-hand, reserved, return-reserved, and available-to-promise quantities</caption>
          <thead>
            <tr className="border-b border-slate-200 dark:border-slate-800 text-left text-xs uppercase text-slate-500">
              <th scope="col" className="p-3">Batch ID</th>
              <th scope="col" className="p-3">Facility</th>
              <th scope="col" className="p-3">Medicine</th>
              <th scope="col" className="p-3">Class</th>
              <th scope="col" className="p-3 text-right">On-Hand</th>
              <th scope="col" className="p-3 text-right">Reserved Out</th>
              <th scope="col" className="p-3 text-right">Return Res.</th>
              <th scope="col" className="p-3 text-right">ATP</th>
              <th scope="col" className="p-3">Expiry</th>
            </tr>
          </thead>
          <tbody>
            {filtered.length === 0 ? (
              <tr>
                <td colSpan={9} className="p-6 text-center text-xs text-slate-500">
                  No batches match &ldquo;{search}&rdquo;.
                </td>
              </tr>
            ) : (
              filtered.map((b) => (
                <tr key={b.id} className="border-b border-slate-100 dark:border-slate-800/60">
                  <td className="p-3 font-mono-num text-xs">{b.id}</td>
                  <td className="p-3">{b.facility_id}</td>
                  <td className="p-3">{b.medicine_name}</td>
                  <td className="p-3 text-xs">{b.storage_class}</td>
                  <td className="p-3 text-right font-mono-num">{b.on_hand_quanta}</td>
                  <td className="p-3 text-right font-mono-num text-slate-500">{b.reserved_outbound_quanta}</td>
                  <td className="p-3 text-right font-mono-num text-slate-500">{b.return_approved_stock_quanta}</td>
                  <td className="p-3 text-right font-mono-num font-semibold">{b.available_to_promise_quanta}</td>
                  <td className="p-3 font-mono-num text-xs">{b.expiry_date}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function PredictivePage({ forecasts, disclaimer }: { forecasts: ForecastItem[]; disclaimer: string }) {
  const [selectedIdx, setSelectedIdx] = useState(0);
  if (!forecasts.length) return null;
  const active = forecasts[selectedIdx] || forecasts[0];

  return (
    <div className="space-y-6">
      <div className="rounded-md border border-slate-200 dark:border-slate-800 bg-slate-100 dark:bg-slate-900/70 px-4 py-2 text-xs text-slate-600 dark:text-slate-400">
        {disclaimer}
      </div>
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 space-y-2">
          <h3 className="text-sm font-semibold mb-2">Facility × Medicine Forecasts</h3>
          {forecasts.map((f, i) => (
            <button
              key={f.id}
              type="button"
              aria-pressed={i === selectedIdx}
              onClick={() => setSelectedIdx(i)}
              className={`w-full text-left rounded px-3 py-2 text-xs border transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 ${
                i === selectedIdx
                  ? "border-blue-600 bg-blue-50 dark:bg-blue-950/40"
                  : "border-slate-200 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-800/50"
              }`}
            >
              <div className="flex justify-between font-medium">
                <span>{f.facility_id} · {f.medicine_id}</span>
                <span className="font-mono-num">{f.days_remaining}d</span>
              </div>
              <div className="text-slate-500 mt-0.5">{f.selected_model} · {f.demand_pattern}</div>
            </button>
          ))}
        </div>
        <div className="lg:col-span-2 rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-base font-semibold">{active.facility_id} — {active.medicine_id} Depletion Trajectory</h3>
              <p className="text-xs text-slate-500">
                Model: <b>{active.selected_model}</b> · Daily Burn: <span className="font-mono-num">{active.predicted_daily_demand}</span> ·
                7d Stockout Prob: <span className="font-mono-num">{(active.stockout_prob_7d * 100).toFixed(1)}%</span>
              </p>
            </div>
            <span className={`text-xs px-2.5 py-1 rounded border font-medium ${badgeCls(active.risk_class)}`}>{active.risk_class}</span>
          </div>
          <TrajectoryChart trajectory={active.trajectory} />
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 pt-2 border-t border-slate-100 dark:border-slate-800 text-xs">
            <div><span className="text-slate-500">CV MAE:</span> <b className="font-mono-num">{active.cv_mae ?? "N/A"}</b></div>
            <div><span className="text-slate-500">CV WAPE:</span> <b className="font-mono-num">{active.cv_wape ?? "N/A"}</b></div>
            <div><span className="text-slate-500">7d Holdout WAPE:</span> <b className="font-mono-num">{active.holdout_wape ?? "N/A"}</b></div>
            <div><span className="text-slate-500">Baseline WAPE:</span> <b className="font-mono-num">{active.baseline_wape ?? "N/A"}</b></div>
          </div>
        </div>
      </div>
    </div>
  );
}

export function ExpiryPage({ data, currencySymbol }: { data: ExpiryResponse | null; currencySymbol: string }) {
  if (!data) return null;
  return (
    <div className="space-y-6">
      <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5">
        <h2 className="text-base font-semibold mb-3">FEFO Expiry Exposure & Financial Risk</h2>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <caption className="sr-only">FEFO expiry exposure and financial risk per medicine batch</caption>
            <thead>
              <tr className="border-b border-slate-200 dark:border-slate-800 text-left text-xs uppercase text-slate-500">
                <th scope="col" className="py-2 pr-3">Batch</th>
                <th scope="col" className="py-2 px-3">Facility</th>
                <th scope="col" className="py-2 px-3">Medicine</th>
                <th scope="col" className="py-2 px-3 text-right">Days Left</th>
                <th scope="col" className="py-2 px-3 text-right">Units at Risk</th>
                <th scope="col" className="py-2 px-3 text-right">Exposure ({currencySymbol})</th>
                <th scope="col" className="py-2 px-3">Status</th>
              </tr>
            </thead>
            <tbody>
              {data.expiry_items.map((x) => (
                <tr key={x.batch_id} className="border-b border-slate-100 dark:border-slate-800/60">
                  <td className="py-2.5 pr-3 font-mono-num text-xs">{x.batch_id}</td>
                  <td className="py-2.5 px-3">{x.facility_id}</td>
                  <td className="py-2.5 px-3">{x.medicine_name}</td>
                  <td className="py-2.5 px-3 text-right font-mono-num">{x.days_to_expiry}d</td>
                  <td className="py-2.5 px-3 text-right font-mono-num font-semibold">{x.units_at_risk}</td>
                  <td className="py-2.5 px-3 text-right font-mono-num">{currencySymbol}{x.financial_exposure_inr.toLocaleString()}</td>
                  <td className="py-2.5 px-3"><span className={`text-[11px] px-2 py-0.5 rounded border ${badgeCls(x.status)}`}>{x.status}</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

export function RedistributionPage({
  proposals,
  role,
  currencySymbol,
  busy = false,
  onAction,
}: {
  proposals: ProposalItem[];
  role: Role;
  currencySymbol: string;
  busy?: boolean;
  onAction: (fn: () => Promise<void>, successMessage?: string) => void;
}) {
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold">Smart Redistribution Center (3-Stage Lexicographic MILP)</h2>
          <p className="text-xs text-slate-500">Role-gated workflow: REGIONAL_ADMIN approves/rejects · LOGISTICS_OPERATOR dispatches/receives</p>
        </div>
        {role === "REGIONAL_ADMIN" && (
          <button
            type="button"
            disabled={busy}
            onClick={() => onAction(async () => { await api.optimize(); }, "MILP optimization refreshed redistribution proposals.")}
            className="px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-medium shadow-sm disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
          >
            {busy ? "Updating..." : "Re-run MILP Optimizer"}
          </button>
        )}
      </div>
      <div className="space-y-3">
        {proposals.length === 0 ? (
          <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-8 text-center text-xs text-slate-500">
            No redistribution proposals currently in the queue.
          </div>
        ) : (
          proposals.map((p) => (
            <div key={p.id} className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 flex flex-wrap items-center justify-between gap-4 shadow-sm">
              <div className="space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono-num text-xs font-semibold text-blue-600">{p.id}</span>
                  <span className="text-sm font-semibold">{p.donor_facility_id} → {p.recipient_facility_id}</span>
                  <span className="text-xs px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 font-medium">{p.status}</span>
                  <span className="text-[11px] text-slate-500">{p.solver_status}</span>
                </div>
                <div className="text-xs text-slate-600 dark:text-slate-400">
                  Medicine: <b>{p.medicine_id}</b> · Qty: <b className="font-mono-num">{p.proposed_quanta}</b> (Expiry-Excess: {p.expiry_excess_quanta}, Surplus: {p.surplus_quanta}) ·
                  Transit: {p.transit_time_days}d · Logistics Cost: {currencySymbol}{(p.transport_cost_inr + p.handling_cost_inr).toLocaleString()}
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {p.status === "PENDING" && role === "REGIONAL_ADMIN" && (
                  <>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => onAction(async () => { await api.approveProposal(p.id); }, `Approved transfer ${p.id}.`)}
                      className="px-3 py-1.5 rounded-md bg-blue-600 hover:bg-blue-700 text-white text-xs font-medium disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
                    >
                      Approve
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => onAction(async () => { await api.rejectProposal(p.id, "Manual review"); }, `Rejected transfer ${p.id}.`)}
                      className="px-3 py-1.5 rounded-md border border-slate-300 dark:border-slate-700 text-xs font-medium hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
                    >
                      Reject
                    </button>
                  </>
                )}
                {p.status === "APPROVED" && role === "REGIONAL_ADMIN" && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => onAction(async () => { await api.cancelProposal(p.id, "Cancelled before dispatch"); }, `Cancelled transfer ${p.id}.`)}
                    className="px-3 py-1.5 rounded-md border border-slate-300 dark:border-slate-700 text-xs font-medium hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
                  >
                    Cancel
                  </button>
                )}
                {p.status === "APPROVED" && role === "LOGISTICS_OPERATOR" && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => onAction(async () => { await api.dispatchProposal(p.id); }, `Dispatched shipment ${p.id}.`)}
                    className="px-3 py-1.5 rounded-md bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-medium disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500"
                  >
                    Dispatch Shipment
                  </button>
                )}
                {(p.status === "IN_TRANSIT" || p.status === "PARTIAL_RECEIVED") && role === "LOGISTICS_OPERATOR" && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => onAction(async () => { await api.receiveProposal(p.id, p.in_transit_to_recipient_quanta); }, `Confirmed receipt for ${p.id}.`)}
                    className="px-3 py-1.5 rounded-md bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-medium disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500"
                  >
                    Confirm Receipt ({p.in_transit_to_recipient_quanta})
                  </button>
                )}
                {p.status === "APPROVED" && role !== "LOGISTICS_OPERATOR" && (
                  <span className="text-[11px] text-slate-500">Awaiting Logistics Operator dispatch</span>
                )}
                {(p.status === "IN_TRANSIT" || p.status === "PARTIAL_RECEIVED") && role !== "LOGISTICS_OPERATOR" && (
                  <span className="text-[11px] text-slate-500">Awaiting Logistics Operator receipt</span>
                )}
              </div>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
