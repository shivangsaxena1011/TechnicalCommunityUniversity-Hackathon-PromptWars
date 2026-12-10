import { useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  Boxes,
  Brain,
  ClipboardCheck,
  FileText,
  Globe,
  LayoutDashboard,
  LogOut,
  Menu,
  Moon,
  RotateCcw,
  ShieldCheck,
  ShoppingCart,
  Sliders,
  Sun,
  Truck,
  X,
} from "lucide-react";
import { api, setAuthToken } from "./api/client";
import { LoginPage } from "./components/auth/LoginPage";
import { ExecutiveCenter, ExpiryPage, InventoryPage, PredictivePage, RedistributionPage } from "./pages/CoreScreens";
import { AuditTrailPage, DecisionIntelPage, DigitalTwinPage, ProcurementPage, SimulatorPage } from "./pages/OpsScreens";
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
  { id: "audit", label: "Audit Trail", icon: FileText },
] as const;

type ScreenId = (typeof NAV_ITEMS)[number]["id"];

interface AuthSession {
  token: string;
  actor_id: string;
  role: Role;
  username: string;
}

export function App() {
  const [session, setSession] = useState<AuthSession | null>(null);
  const [screen, setScreen] = useState<ScreenId>("exec");
  const [dark, setDark] = useState(false);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [currencySymbol, setCurrencySymbol] = useState("₹");
  const [loading, setLoading] = useState(false);
  const [actionBusy, setActionBusy] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const showToast = (msg: string) => {
    setToast(msg);
    window.setTimeout(() => {
      setToast((prev) => (prev === msg ? null : prev));
    }, 3500);
  };

  const [overview, setOverview] = useState<any>(null);
  const [batches, setBatches] = useState<any>(null);
  const [forecasts, setForecasts] = useState<any>({ forecasts: [], synthetic_data_disclaimer: "" });
  const [expiry, setExpiry] = useState<any>(null);
  const [proposals, setProposals] = useState<any[]>([]);
  const [procurement, setProcurement] = useState<any[]>([]);
  const [decisions, setDecisions] = useState<any[]>([]);
  const [impact, setImpact] = useState<any>(null);
  const [twin, setTwin] = useState<any>(null);
  const [auditLogs, setAuditLogs] = useState<any[]>([]);

  const loadAll = async () => {
    setLoading(true);
    try {
      const [cfg, ov, bt, fc, ex, pr, po, dc, im, tw, al] = await Promise.all([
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
        api.getAuditLogs().catch(() => ({ audit_logs: [] })),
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
      setAuditLogs(al.audit_logs || []);
      setError(null);
    } catch (e: any) {
      setError(e.message || "Failed to load data from backend");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (session) {
      setAuthToken(session.token);
      loadAll();
    }
  }, [session]);

  useEffect(() => {
    if (!mobileNavOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMobileNavOpen(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [mobileNavOpen]);

  const handleLoginSuccess = (res: AuthSession) => {
    setAuthToken(res.token);
    setSession(res);
    setScreen("exec");
    setError(null);
  };

  const switchRole = async (newRole: Role) => {
    try {
      const res = await api.demoSwitch(newRole);
      setAuthToken(res.token);
      setSession({
        token: res.token,
        actor_id: res.actor_id,
        role: res.role as Role,
        username: res.username,
      });
    } catch (e: any) {
      setError(e.message);
    }
  };

  const handleLogout = async () => {
    try {
      await api.logout();
    } catch {
      // Clear local session even if token already expired
    } finally {
      setAuthToken(null);
      setSession(null);
      setOverview(null);
      setScreen("exec");
      setError(null);
    }
  };

  const handleAction = async (fn: () => Promise<void>, successMessage?: string) => {
    if (actionBusy) return;
    setActionBusy(true);
    try {
      setError(null);
      await fn();
      await loadAll();
      if (successMessage) showToast(successMessage);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setActionBusy(false);
    }
  };

  const handleSimulate = async (eventType: string, targetId?: string, mag?: number) => {
    try {
      setError(null);
      const res = await api.simulateEvent(eventType, targetId, mag);
      await loadAll();
      showToast(`Simulation applied: ${eventType}`);
      return res;
    } catch (e: any) {
      setError(e.message);
      return null;
    }
  };

  const handleReset = async () => {
    try {
      const res = await api.resetSimulation();
      if (res.new_token && session) {
        setAuthToken(res.new_token);
        setSession({ ...session, token: res.new_token });
      }
      await loadAll();
      showToast("Canonical scenario reset complete.");
    } catch (e: any) {
      setError(e.message);
    }
  };

  if (!session) {
    return <LoginPage onSuccess={handleLoginSuccess} />;
  }

  const role = session.role;

  return (
    <div className={dark ? "dark" : ""}>
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:px-3 focus:py-1.5 focus:rounded focus:bg-blue-600 focus:text-white focus:text-xs font-medium"
      >
        Skip to main content
      </a>
      <div className="min-h-screen flex bg-slate-50 dark:bg-slate-950 text-slate-900 dark:text-slate-100">
        {/* Mobile Slide-Over Sidebar */}
        {mobileNavOpen && (
          <div className="fixed inset-0 z-40 flex md:hidden" role="dialog" aria-modal="true" aria-label="Mobile navigation">
            <div
              className="fixed inset-0 bg-slate-950/60 backdrop-blur-xs"
              aria-hidden="true"
              onClick={() => setMobileNavOpen(false)}
            />
            <aside
              id="mobile-sidebar"
              aria-label="Mobile sidebar"
              className="relative z-50 w-64 max-w-[80vw] bg-white dark:bg-slate-900 border-r border-slate-200 dark:border-slate-800 flex flex-col h-full shadow-2xl"
            >
              <div className="p-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between gap-2">
                <div className="flex items-center gap-2.5 font-bold tracking-tight text-slate-900 dark:text-white">
                  <div className="p-1.5 rounded-lg bg-gradient-to-br from-blue-600 to-emerald-500 text-white shadow-sm">
                    <ClipboardCheck className="w-4 h-4" aria-hidden="true" />
                  </div>
                  <span>MEDISIGHT AI</span>
                </div>
                <button
                  type="button"
                  onClick={() => setMobileNavOpen(false)}
                  aria-label="Close navigation menu"
                  className="p-1.5 rounded-md text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
                >
                  <X className="w-4 h-4" aria-hidden="true" />
                </button>
              </div>
              <nav aria-label="Mobile primary navigation" className="flex-1 overflow-y-auto p-2.5 space-y-1">
                {NAV_ITEMS.map((item) => {
                  const Icon = item.icon;
                  const active = screen === item.id;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => {
                        setScreen(item.id);
                        setMobileNavOpen(false);
                      }}
                      aria-current={active ? "page" : undefined}
                      className={`w-full flex items-center gap-2.5 px-3 py-2.5 rounded-lg text-sm transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 ${
                        active
                          ? "bg-gradient-to-r from-blue-50 to-emerald-50/60 text-blue-700 font-semibold border border-blue-200/70 dark:from-blue-950/70 dark:to-emerald-950/30 dark:text-blue-300 dark:border-blue-900/60"
                          : "text-slate-600 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800"
                      }`}
                    >
                      <Icon className="w-4 h-4 shrink-0" aria-hidden="true" />
                      <span>{item.label}</span>
                    </button>
                  );
                })}
              </nav>
              <div className="p-3 border-t border-slate-200 dark:border-slate-800 space-y-1.5">
                <div className="flex items-center gap-1.5 text-[11px] font-medium text-emerald-600 dark:text-emerald-400">
                  <ShieldCheck className="w-3.5 h-3.5" aria-hidden="true" />
                  <span>v4.1 · Authenticated RBAC Active</span>
                </div>
                <div className="text-[11px] text-slate-500 truncate">
                  Signed in as <b className="text-slate-700 dark:text-slate-300">{session.username}</b>
                </div>
              </div>
            </aside>
          </div>
        )}

        {/* Desktop Sidebar */}
        <aside aria-label="Sidebar" className="hidden md:flex w-64 shrink-0 border-r border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 flex-col max-h-screen sticky top-0">
          <div className="p-4 border-b border-slate-200 dark:border-slate-800">
            <div className="flex items-center gap-2.5 font-bold tracking-tight text-slate-900 dark:text-white">
              <div className="p-1.5 rounded-lg bg-gradient-to-br from-blue-600 to-emerald-500 text-white shadow-sm">
                <ClipboardCheck className="w-4 h-4" aria-hidden="true" />
              </div>
              <span>MEDISIGHT AI</span>
            </div>
            <p className="text-[11px] text-slate-500 mt-1">See shortages before they happen.</p>
          </div>
          <nav aria-label="Primary navigation" className="flex-1 overflow-y-auto p-2.5 space-y-1">
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const active = screen === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setScreen(item.id)}
                  aria-current={active ? "page" : undefined}
                  className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-sm transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 ${
                    active
                      ? "bg-gradient-to-r from-blue-50 to-emerald-50/60 text-blue-700 font-semibold border border-blue-200/70 dark:from-blue-950/70 dark:to-emerald-950/30 dark:text-blue-300 dark:border-blue-900/60"
                      : "text-slate-600 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800"
                  }`}
                >
                  <Icon className="w-4 h-4 shrink-0" aria-hidden="true" />
                  <span>{item.label}</span>
                </button>
              );
            })}
          </nav>
          <div className="p-3 border-t border-slate-200 dark:border-slate-800 space-y-1.5">
            <div className="flex items-center gap-1.5 text-[11px] font-medium text-emerald-600 dark:text-emerald-400">
              <ShieldCheck className="w-3.5 h-3.5" aria-hidden="true" />
              <span>v4.1 · Authenticated RBAC Active</span>
            </div>
            <div className="text-[11px] text-slate-500 truncate">
              Signed in as <b className="text-slate-700 dark:text-slate-300">{session.username}</b>
            </div>
          </div>
        </aside>

        {/* Main Content */}
        <div className="flex-1 flex flex-col min-w-0">
          <header className="min-h-14 py-2 border-b border-slate-200 dark:border-slate-800 bg-white/90 dark:bg-slate-900/90 backdrop-blur-md px-4 sm:px-6 flex flex-wrap items-center justify-between gap-2 sm:gap-4">
            <div className="flex items-center gap-2 sm:gap-3 min-w-0">
              <button
                type="button"
                onClick={() => setMobileNavOpen(true)}
                aria-label="Open navigation menu"
                aria-expanded={mobileNavOpen}
                aria-controls="mobile-sidebar"
                className="md:hidden p-1.5 rounded-md border border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
              >
                <Menu className="w-4 h-4" aria-hidden="true" />
              </button>
              <h1 className="text-sm font-semibold truncate">
                {NAV_ITEMS.find((n) => n.id === screen)?.label}
              </h1>
              {loading && (
                <span className="text-[11px] px-2 py-0.5 rounded-full bg-blue-50 text-blue-600 dark:bg-blue-950/60 dark:text-blue-300 shrink-0">
                  Syncing...
                </span>
              )}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <label htmlFor="role-selector" className="sr-only">Active user role</label>
              <select
                id="role-selector"
                aria-label="Active user role"
                value={role}
                onChange={(e) => switchRole(e.target.value as Role)}
                className="rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 px-2.5 py-1 text-xs font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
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
                  className="flex items-center gap-1.5 px-2.5 py-1 rounded-md border border-slate-300 dark:border-slate-700 text-xs font-medium hover:bg-slate-50 dark:hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
                >
                  <RotateCcw className="w-3.5 h-3.5" aria-hidden="true" />
                  Reset
                </button>
              )}
              <button
                type="button"
                onClick={() => setDark(!dark)}
                className="p-1.5 rounded-md border border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
                aria-label="Toggle theme"
                aria-pressed={dark}
              >
                {dark ? <Sun className="w-4 h-4" aria-hidden="true" /> : <Moon className="w-4 h-4" aria-hidden="true" />}
              </button>
              <button
                type="button"
                onClick={handleLogout}
                aria-label="Sign out"
                className="flex items-center gap-1.5 px-2.5 py-1 rounded-md border border-slate-300 dark:border-slate-700 text-xs font-medium text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
              >
                <LogOut className="w-3.5 h-3.5" aria-hidden="true" />
                Sign Out
              </button>
            </div>
          </header>

          <main id="main-content" tabIndex={-1} className="flex-1 p-3 sm:p-6 overflow-y-auto focus:outline-none">
            {toast && (
              <div role="status" aria-live="polite" className="mb-4 rounded-lg border border-emerald-300 bg-emerald-50 dark:bg-emerald-950/50 dark:border-emerald-900 px-4 py-2.5 text-xs font-medium text-emerald-800 dark:text-emerald-200">
                {toast}
              </div>
            )}
            {error && (
              <div role="alert" aria-live="polite" className="mb-4 rounded-lg border border-red-300 bg-red-50 dark:bg-red-950/50 dark:border-red-900 px-4 py-2.5 text-xs text-red-700 dark:text-red-300">
                {error}
              </div>
            )}
            {screen === "exec" && <ExecutiveCenter overview={overview} currencySymbol={currencySymbol} onNavigate={(s) => setScreen(s)} />}
            {screen === "inventory" && <InventoryPage data={batches} />}
            {screen === "predictive" && <PredictivePage forecasts={forecasts.forecasts} disclaimer={forecasts.synthetic_data_disclaimer} />}
            {screen === "expiry" && <ExpiryPage data={expiry} currencySymbol={currencySymbol} />}
            {screen === "redistribution" && <RedistributionPage proposals={proposals} role={role} currencySymbol={currencySymbol} busy={actionBusy} onAction={handleAction} />}
            {screen === "procurement" && <ProcurementPage recommendations={procurement} currencySymbol={currencySymbol} />}
            {screen === "twin" && <DigitalTwinPage twin={twin} role={role} onSimulate={handleSimulate} />}
            {screen === "decisions" && <DecisionIntelPage decisions={decisions} currencySymbol={currencySymbol} />}
            {screen === "simulator" && <SimulatorPage impact={impact} currencySymbol={currencySymbol} role={role} onSimulate={handleSimulate} onReset={handleReset} />}
            {screen === "audit" && <AuditTrailPage logs={auditLogs} />}
          </main>
        </div>
      </div>
    </div>
  );
}

export default App;
