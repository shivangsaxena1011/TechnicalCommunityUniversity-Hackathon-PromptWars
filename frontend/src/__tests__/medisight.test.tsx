import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api, getErrorMessage, setAuthToken } from "../api/client";
import { LoginPage } from "../components/auth/LoginPage";
import { ExecutiveCenter, InventoryPage } from "../pages/CoreScreens";
import type { BatchesResponse, OverviewResponse } from "../types/medisight";

afterEach(() => {
  vi.restoreAllMocks();
  setAuthToken(null);
});

describe("API client & error utilities", () => {
  it("extracts readable messages from Error, string, and unknown values", () => {
    expect(getErrorMessage(new Error("Boom"))).toBe("Boom");
    expect(getErrorMessage("Network down")).toBe("Network down");
    expect(getErrorMessage({ code: 500 }, "Fallback")).toBe("Fallback");
  });

  it("attaches Bearer token and surfaces server detail errors", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: "Invalid credentials" }), {
        status: 401,
        headers: { "Content-Type": "application/json" },
      })
    );
    setAuthToken("tok-123");

    await expect(api.getConfig()).rejects.toThrow("Invalid credentials");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [, init] = fetchMock.mock.calls[0];
    expect((init?.headers as Record<string, string>)["Authorization"]).toBe("Bearer tok-123");
  });
});

describe("LoginPage", () => {
  it("renders 1-click Quick Role Access buttons and triggers demo login", async () => {
    const onSuccess = vi.fn();
    vi.spyOn(api, "demoSwitch").mockResolvedValueOnce({
      token: "demo-tok",
      actor_id: "USR-ADMIN",
      role: "REGIONAL_ADMIN",
      username: "admin_regional",
    });

    render(<LoginPage onSuccess={onSuccess} />);
    expect(screen.getByText("Sign in to Operations Console")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Regional Admin/i }));
    await waitFor(() => {
      expect(onSuccess).toHaveBeenCalledWith({
        token: "demo-tok",
        actor_id: "USR-ADMIN",
        role: "REGIONAL_ADMIN",
        username: "admin_regional",
      });
    });
  });

  it("shows accessible alert when authentication fails", async () => {
    vi.spyOn(api, "login").mockRejectedValueOnce(new Error("Invalid username or password"));

    render(<LoginPage onSuccess={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: /Sign In/i }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Invalid username or password");
  });
});

describe("CoreScreens", () => {
  it("renders ExecutiveCenter KPIs and navigates on clickable KPI cards", () => {
    const onNavigate = vi.fn();
    const overview: OverviewResponse = {
      kpis: {
        total_facilities: 3,
        medicines_monitored: 3,
        critical_shortage_alerts: 2,
        expiry_risk_units: 160,
        pending_transfer_proposals: 2,
        immediate_procurement_alerts: 3,
      },
      inventory_matrix: [
        {
          medicine_id: "MED-X",
          medicine_name: "Insulin Glargine",
          unit: "vial",
          facilities: {
            "FAC-A": {
              facility_name: "District Hospital A",
              available_quanta: 40,
              days_remaining: 4,
              risk_class: "CRITICAL",
              risk_score: 82,
            },
          },
        },
      ],
      top_risks: [],
    };

    render(<ExecutiveCenter overview={overview} currencySymbol="₹" onNavigate={onNavigate} />);
    expect(screen.getByText("160")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Expiry-Risk Units/i }));
    expect(onNavigate).toHaveBeenCalledWith("expiry");
  });

  it("filters InventoryPage batches and displays empty state when unmatched", () => {
    const data: BatchesResponse = {
      batches: [
        {
          id: "BAT-A-1",
          facility_id: "FAC-A",
          medicine_id: "MED-X",
          medicine_name: "Insulin Glargine",
          storage_class: "COLD_CHAIN",
          on_hand_quanta: 40,
          reserved_outbound_quanta: 0,
          return_approved_stock_quanta: 0,
          available_to_promise_quanta: 40,
          expiry_date: "2027-01-15",
        },
      ],
      storage_capacities: [],
    };

    render(<InventoryPage data={data} />);
    const input = screen.getByLabelText("Filter batch, facility, or medicine");

    fireEvent.change(input, { target: { value: "Insulin" } });
    expect(screen.getByText("BAT-A-1")).toBeInTheDocument();

    fireEvent.change(input, { target: { value: "NONEXISTENT" } });
    expect(screen.getByText(/No batches match/i)).toBeInTheDocument();
  });
});
