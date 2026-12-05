import { useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  Boxes,
  Brain,
  ClipboardCheck,
  Globe,
  LayoutDashboard,
  Moon,
  RotateCcw,
  ShoppingCart,
  Sliders,
  Sun,
  Truck,
} from "lucide-react";
import { api, setAuthToken } from "./api/client";
import { ExecutiveCenter, ExpiryPage, InventoryPage, PredictivePage, RedistributionPage } from "./pages/CoreScreens";
import { DecisionIntelPage, DigitalTwinPage, ProcurementPage, SimulatorPage } from "./pages/OpsScreens";
import { Role } from "./types/medisight";

const NAV_ITEMS = [
  { id: "exec", label: "Executive Center", icon: LayoutDashboard },
  { id: "inventory", label: "Inventory Intelligence", icon: Boxes },
  { id: "predictive", label: "Predictive Intelligence", icon: Activity },
  { id: "expiry", label: "Expiry Intelligence", icon: AlertTriangle },
  { id: "redistribution", label: "Redistribution Center", icon: Truck },
  { id: "procurement", label: "Procurement Center", icon: ShoppingCart },
  { id: "twin", label: "Digital Twin", icon: Globe },
  { id: "decisions", label: "Decision Intelligence", icon: Brain },
  { id: "simulator", label: "What-If Simulator", icon: Sliders },
] as const;

type ScreenId = (typeof NAV_ITEMS)[number]["id"];

export function App() {
  const [screen, setScreen] = useState<ScreenId>("exec");
  const [dark, setDark] = useState(false);
  const [role, setRole] = useState<Role>("REGIONAL_ADMIN");
  const [currencySymbol, setCurrencySymbol] = useState("₹");
  const [error, setError] = useState<string | null>(null);

  const [overview, setOverview] = useState<any>(null);
  const [batches, setBatches] = useState<any>(null);
  const [forecasts, setForecasts] = useState<any>({ forecasts: [], synthetic_data_disclaimer: "" });
  const [expiry, setExpiry] = useState<any>(null);
  const [proposals, setProposals] = useState<any[]>([]);
  const [procurement, setProcurement] = useState<any[]>([]);
  const [decisions, setDecisions] = useState<any[]>([]);
  const [impact, setImpact] = useState<any>(null);
  const [twin, setTwin] = useState<any>(null);

  const loadAll = async () => {
    try {
      const [cfg, ov, bt, fc, ex, pr, po, dc, im, tw] = await Promise.all([
        api.getConfig(),
        api.getOverview(),
        api.getBatches(),
        api.getForecasts(),
        api.getExpiry(),
        api.getProposals(),
        api.getProcurement(),
        api.getDecisions(),
        api.getImpact(),
        api.getTwin(),
      ]);
      setCurrencySymbol(cfg.currency_symbol || "₹");
      setOverview(ov);
      setBatches(bt);
      setForecasts(fc);
      setExpiry(ex);
      setProposals(pr.proposals || []);
      setProcurement(po.recommendations || []);
      setDecisions(dc.decisions || []);
      setImpact(im);
      setTwin(tw);
      setError(null);
    } catch (e: any) {
      setError(e.message || "Failed to load data from backend");
    }
  };

  const switchRole = async (newRole: Role) => {
    try {
      const res = await api.demoSwitch(newRole);
      setAuthToken(res.token);
      setRole(newRole);
    } catch (e: any) {
      setError(e.message);
    }
  };

  useEffect(() => {
    switchRole("REGIONAL_ADMIN").then(loadAll);
  }, []);

  const handleAction = async (fn: () => Promise<void>) => {
    try {
      setError(null);
      await fn();
      await loadAll();
    } catch (e: any) {
      setError(e.message);
    }
  };

  const handleSimulate = async (eventType: string, targetId?: string, mag?: number) => {
    try {
      setError(null);
      const res = await api.simulateEvent(eventType, targetId, mag);
      await loadAll();
      return res;
    } catch (e: any) {
      setError(e.message);
      return null;
    }
  };

  const handleReset = async () => {
    try {
      const res = await api.resetSimulation();
      if (res.new_token) setAuthToken(res.new_token);
      await loadAll();
    } catch (e: any) {
      setError(e.message);
    }
  };

  return (
    <div className={dark ? "dark" : ""}>
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:px-3 focus:py-1.5 focus:rounded focus:bg-blue-600 focus:text-white focus:text-xs font-medium"
      >
        Skip to main content
      </a>
      <div className="min-h-screen flex bg-slate-50 dark:bg-slate-950 text-slate-900 dark:text-slate-100">
        {/* Sidebar */}
        <aside aria-label="Sidebar" className="w-64 shrink-0 border-r border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 flex flex-col">
          <div className="p-4 border-b border-slate-200 dark:border-slate-800">
            <div className="flex items-center gap-2 font-bold tracking-tight text-slate-900 dark:text-white">
              <ClipboardCheck className="w-5 h-5 text-blue-600" aria-hidden="true" />
              <span>MEDISIGHT AI</span>
            </div>
            <p className="text-[11px] text-slate-500 mt-0.5">See shortages before they happen.</p>
          </div>
          <nav aria-label="Primary navigation" className="flex-1 p-2 space-y-0.5">
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const active = screen === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setScreen(item.id)}
                  aria-current={active ? "page" : undefined}
                  className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-md text-sm transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 ${
                    active
                      ? "bg-blue-50 text-blue-700 font-medium dark:bg-blue-950/60 dark:text-blue-300"
                      : "text-slate-600 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800"
                  }`}
                >
                  <Icon className="w-4 h-4 shrink-0" aria-hidden="true" />
                  <span>{item.label}</span>
                </button>
              );
            })}
          </nav>
          <div className="p-3 border-t border-slate-200 dark:border-slate-800 text-[11px] text-slate-500">
            v4.1 · Authenticated RBAC Active
          </div>
        </aside>

        {/* Main Content */}
        <div className="flex-1 flex flex-col min-w-0">
          <header className="h-14 border-b border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 px-6 flex items-center justify-between gap-4">
            <div className="text-sm font-semibold">
              {NAV_ITEMS.find((n) => n.id === screen)?.label}
            </div>
            <div className="flex items-center gap-3">
              <label htmlFor="role-selector" className="sr-only">Active user role</label>
              <select
                id="role-selector"
                aria-label="Active user role"
                value={role}
                onChange={(e) => switchRole(e.target.value as Role)}
                className="rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 px-2.5 py-1 text-xs font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
              >
                <option value="REGIONAL_ADMIN">REGIONAL_ADMIN</option>
                <option value="LOGISTICS_OPERATOR">LOGISTICS_OPERATOR</option>
                <option value="PHARMACY_OFFICER">PHARMACY_OFFICER</option>
                <option value="AUDITOR">AUDITOR</option>
              </select>
              {role === "REGIONAL_ADMIN" && (
                <button
                  type="button"
                  onClick={handleReset}
                  aria-label="Reset simulation"
                  className="flex items-center gap-1.5 px-2.5 py-1 rounded border border-slate-300 dark:border-slate-700 text-xs font-medium hover:bg-slate-50 dark:hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
                >
                  <RotateCcw className="w-3.5 h-3.5" aria-hidden="true" />
                  Reset
                </button>
              )}
              <button
                type="button"
                onClick={() => setDark(!dark)}
                className="p-1.5 rounded border border-slate-200 dark:border-slate-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
                aria-label="Toggle theme"
                aria-pressed={dark}
              >
                {dark ? <Sun className="w-4 h-4" aria-hidden="true" /> : <Moon className="w-4 h-4" aria-hidden="true" />}
              </button>
            </div>
          </header>

          <main id="main-content" tabIndex={-1} className="flex-1 p-6 overflow-y-auto focus:outline-none">
            {error && (
              <div role="alert" aria-live="polite" className="mb-4 rounded border border-red-300 bg-red-50 dark:bg-red-950/50 dark:border-red-900 px-4 py-2 text-xs text-red-700 dark:text-red-300">
                {error}
              </div>
            )}
            {screen === "exec" && <ExecutiveCenter overview={overview} currencySymbol={currencySymbol} />}
            {screen === "inventory" && <InventoryPage data={batches} />}
            {screen === "predictive" && <PredictivePage forecasts={forecasts.forecasts} disclaimer={forecasts.synthetic_data_disclaimer} />}
            {screen === "expiry" && <ExpiryPage data={expiry} currencySymbol={currencySymbol} />}
            {screen === "redistribution" && <RedistributionPage proposals={proposals} role={role} currencySymbol={currencySymbol} onAction={handleAction} />}
            {screen === "procurement" && <ProcurementPage recommendations={procurement} currencySymbol={currencySymbol} />}
            {screen === "twin" && <DigitalTwinPage twin={twin} role={role} onSimulate={handleSimulate} />}
            {screen === "decisions" && <DecisionIntelPage decisions={decisions} currencySymbol={currencySymbol} />}
            {screen === "simulator" && <SimulatorPage impact={impact} currencySymbol={currencySymbol} role={role} onSimulate={handleSimulate} onReset={handleReset} />}
          </main>
        </div>
      </div>
    </div>
  );
}

export default App;
