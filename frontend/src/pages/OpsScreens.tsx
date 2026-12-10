import { useState } from "react";
import { DigitalTwinMap } from "../components/map/DigitalTwinMap";
import type {
  AuditLogItem,
  DecisionItem,
  ImpactComparison,
  ProcurementItem,
  Role,
  SimulationEventResponse,
  TwinResponse,
} from "../types/medisight";

export function ProcurementPage({ recommendations, currencySymbol }: { recommendations: ProcurementItem[]; currencySymbol: string }) {
  return (
    <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5">
      <h2 className="text-base font-semibold mb-3">Intelligent Procurement Center (MOQ & Pack-Size Rounded)</h2>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <caption className="sr-only">Recommended purchase orders rounded to minimum order quantities and pack sizes</caption>
          <thead>
            <tr className="border-b border-slate-200 dark:border-slate-800 text-left text-xs uppercase text-slate-500">
              <th scope="col" className="py-2 pr-3">Facility</th>
              <th scope="col" className="py-2 px-3">Medicine</th>
              <th scope="col" className="py-2 px-3">Supplier</th>
              <th scope="col" className="py-2 px-3 text-right">Lead Time</th>
              <th scope="col" className="py-2 px-3 text-right">Order Qty</th>
              <th scope="col" className="py-2 px-3 text-right">Est. Cost ({currencySymbol})</th>
              <th scope="col" className="py-2 px-3">Priority</th>
            </tr>
          </thead>
          <tbody>
            {recommendations.map((po) => (
              <tr key={po.id} className="border-b border-slate-100 dark:border-slate-800/60">
                <td className="py-2.5 pr-3">{po.facility_id}</td>
                <td className="py-2.5 px-3">{po.medicine_name}</td>
                <td className="py-2.5 px-3 text-xs">{po.supplier_name}</td>
                <td className="py-2.5 px-3 text-right font-mono-num">{po.base_lead_time_days}d</td>
                <td className="py-2.5 px-3 text-right font-mono-num font-semibold">{po.quantity_quanta}</td>
                <td className="py-2.5 px-3 text-right font-mono-num">{currencySymbol}{po.estimated_cost_inr.toLocaleString()}</td>
                <td className="py-2.5 px-3">
                  <span className={`text-[11px] px-2 py-0.5 rounded border font-medium ${
                    po.priority === "IMMEDIATE" ? "bg-red-100 text-red-800 border-red-200" : "bg-amber-100 text-amber-800 border-amber-200"
                  }`}>{po.priority}</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function DigitalTwinPage({
  twin,
  role,
  onSimulate,
}: {
  twin: TwinResponse | null;
  role: Role;
  onSimulate: (eventType: string, targetId?: string, mag?: number) => void;
}) {
  if (!twin) return null;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-base font-semibold">Live Healthcare Supply Chain Digital Twin</h2>
          <p className="text-xs text-slate-500">Interactive network map · Red = Critical · Amber = Warning · Emerald = Healthy · Blue = Redistribution Route</p>
        </div>
        {role === "REGIONAL_ADMIN" && (
          <div className="flex flex-wrap gap-2">
            <button type="button" onClick={() => onSimulate("DEMAND_SPIKE", "FAC-A", 1.4)} className="px-2.5 py-1.5 rounded bg-rose-600 hover:bg-rose-700 text-white text-xs font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-500">+40% Demand (FAC-A)</button>
            <button type="button" onClick={() => onSimulate("SUPPLIER_DELAY", undefined, 7)} className="px-2.5 py-1.5 rounded bg-amber-600 hover:bg-amber-700 text-white text-xs font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-500">+7d Supplier Delay</button>
            <button type="button" onClick={() => onSimulate("ROUTE_DISRUPTION", "RTE-B-A")} className="px-2.5 py-1.5 rounded bg-slate-700 hover:bg-slate-800 text-white text-xs font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-slate-500">Disrupt Route B→A</button>
          </div>
        )}
      </div>
      <DigitalTwinMap facilities={twin.facilities} routes={twin.routes} activeTransfers={twin.active_transfers} />
    </div>
  );
}

export function DecisionIntelPage({ decisions, currencySymbol }: { decisions: DecisionItem[]; currencySymbol: string }) {
  return (
    <div className="space-y-4">
      <h2 className="text-base font-semibold">AI Decision Intelligence & Constraint Traces</h2>
      {decisions.map((d) => (
        <div key={d.id} className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-3">
          <div className="font-semibold text-sm text-blue-700 dark:text-blue-400">{d.summary}</div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
            <div className="rounded bg-slate-50 dark:bg-slate-800/50 p-3">
              <div className="font-semibold mb-1">What & Why</div>
              <p className="text-slate-600 dark:text-slate-300">{d.what_happening} {d.why_happening}</p>
            </div>
            <div className="rounded bg-slate-50 dark:bg-slate-800/50 p-3">
              <div className="font-semibold mb-1">Expected Impact ({d.expected_impact?.outcome_type})</div>
              <p className="text-slate-600 dark:text-slate-300">
                Stockout Prevented: <b>{d.expected_impact?.stockout_days_prevented}d</b> ·
                Expiry Saved: <b>{d.expected_impact?.units_saved_from_expiry} units</b> ·
                Net Value: <b>{currencySymbol}{d.expected_impact?.net_estimated_value_inr?.toLocaleString()}</b>
              </p>
            </div>
          </div>
          <div className="text-xs text-slate-500">
            <b>Constraint Trace:</b> {d.decision_trace?.map((t) => `${t.step}: ${t.detail}`).join(" | ")}
          </div>
        </div>
      ))}
    </div>
  );
}

export function SimulatorPage({
  impact,
  currencySymbol,
  role,
  onSimulate,
  onReset,
}: {
  impact: ImpactComparison | null;
  currencySymbol: string;
  role: Role;
  onSimulate: (eventType: string, targetId?: string, mag?: number) => Promise<SimulationEventResponse | null>;
  onReset: () => Promise<void> | void;
}) {
  const [lastDiff, setLastDiff] = useState<SimulationEventResponse | null>(null);

  const runScenario = async (ev: string, tgt?: string, mag?: number) => {
    const res = await onSimulate(ev, tgt, mag);
    if (res) setLastDiff(res);
  };

  const handleResetClick = async () => {
    await onReset();
    setLastDiff(null);
  };

  return (
    <div className="space-y-6">
      <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold">What-If Crisis Simulator</h2>
            <p className="text-xs text-slate-500">Inject live disruptions and trigger full backend MILP + forecast recalculation</p>
          </div>
          {role === "REGIONAL_ADMIN" && (
            <button type="button" onClick={handleResetClick} className="px-3 py-1.5 rounded border border-slate-300 dark:border-slate-700 text-xs font-medium hover:bg-slate-50 dark:hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500">
              Reset Simulation
            </button>
          )}
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-2">
          <button type="button" disabled={role !== "REGIONAL_ADMIN"} onClick={() => runScenario("DEMAND_SPIKE", "FAC-A", 1.4)} className="p-2.5 rounded border border-slate-200 dark:border-slate-700 text-left text-xs hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500">
            <b>1. Demand Spike (+40%)</b><div className="text-slate-500">Surge at Facility A</div>
          </button>
          <button type="button" disabled={role !== "REGIONAL_ADMIN"} onClick={() => runScenario("SUPPLIER_DELAY", undefined, 7)} className="p-2.5 rounded border border-slate-200 dark:border-slate-700 text-left text-xs hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500">
            <b>2. Supplier Delay (+7d)</b><div className="text-slate-500">Extends replenishment lead time</div>
          </button>
          <button type="button" disabled={role !== "REGIONAL_ADMIN"} onClick={() => runScenario("FACILITY_OUTAGE", "FAC-C")} className="p-2.5 rounded border border-slate-200 dark:border-slate-700 text-left text-xs hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500">
            <b>3. Facility Outage</b><div className="text-slate-500">Takes Facility C offline</div>
          </button>
          <button type="button" disabled={role !== "REGIONAL_ADMIN"} onClick={() => runScenario("BATCH_EXPIRY_ACCELERATION", "BAT-B-X1", 10)} className="p-2.5 rounded border border-slate-200 dark:border-slate-700 text-left text-xs hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500">
            <b>4. Expiry Acceleration</b><div className="text-slate-500">Pulls Batch B-X1 expiry by 10d</div>
          </button>
          <button type="button" disabled={role !== "REGIONAL_ADMIN"} onClick={() => runScenario("MULTI_FACILITY_SHORTAGE")} className="p-2.5 rounded border border-slate-200 dark:border-slate-700 text-left text-xs hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500">
            <b>5. Multi-Facility Surge</b><div className="text-slate-500">+50% demand at A & C</div>
          </button>
          <button type="button" disabled={role !== "REGIONAL_ADMIN"} onClick={() => runScenario("ROUTE_DISRUPTION", "RTE-B-A")} className="p-2.5 rounded border border-slate-200 dark:border-slate-700 text-left text-xs hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500">
            <b>6. Route Disruption</b><div className="text-slate-500">Closes Route B → A</div>
          </button>
        </div>
        {lastDiff && (
          <div className="rounded bg-slate-50 dark:bg-slate-800/60 p-3 text-xs">
            <b>Before vs After ({lastDiff.event_type}):</b> Critical Alerts{" "}
            <span className="font-mono-num">{lastDiff.before.critical_shortage_alerts} → {lastDiff.after.critical_shortage_alerts}</span> ·
            Immediate POs <span className="font-mono-num">{lastDiff.before.immediate_procurement_alerts} → {lastDiff.after.immediate_procurement_alerts}</span>
          </div>
        )}
      </div>

      {impact && (
        <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-base font-semibold">Impact Analytics: Without MEDISIGHT AI vs. With MEDISIGHT AI</h3>
            <span className="text-[11px] px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 font-mono-num">{impact.outcome_type}</span>
          </div>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-sm">
            <div className="p-3 rounded border border-slate-200 dark:border-slate-800">
              <div className="text-xs text-slate-500">Stockout Days Prevented</div>
              <div className="text-xl font-semibold font-mono-num text-emerald-600">{impact.stockout_days_prevented}d</div>
            </div>
            <div className="p-3 rounded border border-slate-200 dark:border-slate-800">
              <div className="text-xs text-slate-500">Units Saved from Expiry</div>
              <div className="text-xl font-semibold font-mono-num text-blue-600">{impact.units_saved_from_expiry}</div>
            </div>
            <div className="p-3 rounded border border-slate-200 dark:border-slate-800">
              <div className="text-xs text-slate-500">Logistics & Handling</div>
              <div className="text-xl font-semibold font-mono-num">{currencySymbol}{(impact.transportation_expenses_inr + impact.handling_expenses_inr).toLocaleString()}</div>
            </div>
            <div className="p-3 rounded border border-slate-200 dark:border-slate-800">
              <div className="text-xs text-slate-500">Net Estimated Savings</div>
              <div className="text-xl font-semibold font-mono-num text-emerald-600">{currencySymbol}{impact.net_estimated_savings_inr.toLocaleString()}</div>
            </div>
          </div>
          <p className="text-xs text-slate-500">{impact.methodology_note}</p>
        </div>
      )}
    </div>
  );
}

export function AuditTrailPage({ logs }: { logs: AuditLogItem[] }) {
  return (
    <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
        <div>
          <h2 className="text-base font-semibold">Immutable Compliance &amp; RBAC Audit Trail</h2>
          <p className="text-xs text-slate-500">Authenticated ledger of approvals, dispatches, receipts, simulations, and governance events</p>
        </div>
        <span className="text-xs px-2.5 py-1 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200 dark:bg-emerald-950/60 dark:text-emerald-300 dark:border-emerald-900 font-medium">
          {logs.length} Recorded Events
        </span>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <caption className="sr-only">Immutable compliance and RBAC audit trail of system actions</caption>
          <thead>
            <tr className="border-b border-slate-200 dark:border-slate-800 text-left text-xs uppercase text-slate-500">
              <th scope="col" className="py-2 pr-3">Timestamp</th>
              <th scope="col" className="py-2 px-3">Actor</th>
              <th scope="col" className="py-2 px-3">Role</th>
              <th scope="col" className="py-2 px-3">Action</th>
              <th scope="col" className="py-2 px-3">Entity</th>
              <th scope="col" className="py-2 px-3">Transition</th>
            </tr>
          </thead>
          <tbody>
            {logs.length === 0 ? (
              <tr>
                <td colSpan={6} className="py-8 text-center text-xs text-slate-500">
                  No audit events recorded yet. Perform an approval, dispatch, or simulation action to populate the ledger.
                </td>
              </tr>
            ) : (
              logs.map((log) => (
                <tr key={log.id} className="border-b border-slate-100 dark:border-slate-800/60">
                  <td className="py-2.5 pr-3 font-mono-num text-xs text-slate-500">{log.timestamp}</td>
                  <td className="py-2.5 px-3 font-mono-num text-xs">{log.actor_id}</td>
                  <td className="py-2.5 px-3">
                    <span className="text-[11px] px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 font-medium">
                      {log.actor_role}
                    </span>
                  </td>
                  <td className="py-2.5 px-3 font-medium text-xs">{log.action_type}</td>
                  <td className="py-2.5 px-3 font-mono-num text-xs">{log.entity_type} · {log.entity_id}</td>
                  <td className="py-2.5 px-3 text-xs text-slate-600 dark:text-slate-400">
                    {log.previous_state ? `${log.previous_state} → ${log.new_state}` : log.new_state || "—"}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
