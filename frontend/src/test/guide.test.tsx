import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import DemoTools from "../components/demo/DemoTools";
import QuickGuidePanel from "../components/guide/QuickGuidePanel";
import i18n from "../i18n";
import GuidePage from "../pages/GuidePage";
import OverviewPage from "../pages/OverviewPage";
import type { SimulatorStatus } from "../types/api";
import { errorResponse, mockApi, renderApp, sessionRoutes } from "./utils";

const sim = (over: Partial<SimulatorStatus> = {}): SimulatorStatus => ({
  available: true, running: false, interval_seconds: 10, ticks: 0, cycle_length_ticks: 24, phase: 0,
  storm_intensity: 0.1, started_at: null, last_tick_at: null, last_error: null, label: "SIMULATED synthetic data", ...over,
});

describe("quick guide", () => {
  it("explains the main ideas in plain words, including that grey is not safe", async () => {
    renderApp(<GuidePage />);
    expect(await screen.findByRole("heading", { name: "Quick guide" })).toBeInTheDocument();
    for (const heading of ["What is this tool?", "How is the score worked out?", "Colours and shapes", "Alerts", "What should I do?"]) {
      expect(screen.getByRole("heading", { name: heading })).toBeInTheDocument();
    }
    expect(screen.getByText(/This does NOT mean it is safe/)).toBeInTheDocument();
    expect(screen.getByText(/A missing piece is never counted as "no risk"/)).toBeInTheDocument();
    expect(screen.getByText(/synthetic \(made up\)/)).toBeInTheDocument();
  });

  it("is fully available in Marathi", async () => {
    await i18n.changeLanguage("mr");
    renderApp(<GuidePage />);
    expect(await screen.findByRole("heading", { name: "झटपट मार्गदर्शक" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "मी काय करावे?" })).toBeInTheDocument();
    expect(screen.getByText(/सुरक्षित आहे असा नाही/)).toBeInTheDocument();
  });

  it("the Overview box can be hidden, stays hidden after a reload, and can be shown again", async () => {
    const first = renderApp(<QuickGuidePanel />);
    expect(screen.getByText(/Grey means "no data"/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the full guide" })).toHaveAttribute("href", "/guide");
    await userEvent.click(screen.getByRole("button", { name: "Got it, hide this" }));
    expect(screen.queryByText(/Grey means/)).toBeNull();
    first.unmount();

    const second = renderApp(<QuickGuidePanel />); // "reload": same localStorage
    expect(screen.queryByText(/Grey means/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: /Show the guide/ }));
    expect(screen.getByText(/Grey means/)).toBeInTheDocument();
    second.unmount();
  });

  it("shows on the Overview page", async () => {
    mockApi({
      ...sessionRoutes("VIEWER"),
      "GET /dashboard/summary": () => ({
        city: { slug: "x", name: "City", is_synthetic: true }, mode: "demo", total_grids: 1,
        risk_counts: { LOW: 0, MODERATE: 0, HIGH: 0, CRITICAL: 0, NO_DATA: 1 }, max_score: null,
        average_confidence: null, low_confidence_grids: 0, last_calculated_at: null,
        open_alerts: { ACTIVE: 0, ACKNOWLEDGED: 0, condition_eased: 0 }, sources: { total: 0, unhealthy: 0 },
        offline_buffer: { counts: { PENDING: 0, PROCESSED: 0, FAILED: 0, DEAD: 0 }, oldest_pending_age_seconds: null, next_retry_at: null, backlog: 0 },
      }),
      "GET /risk/latest": () => new Response(JSON.stringify({ data: [], meta: { page: 1, page_size: 5, total: 0, total_pages: 1, sort: null }, disclaimer: "x" })),
    });
    renderApp(<OverviewPage />);
    expect(await screen.findByText(/Grey means "no data"/)).toBeInTheDocument();
    expect(screen.getByText(/can load the demo data/)).toBeInTheDocument();
  });
});

describe("demo tools", () => {
  it("are not shown to non-admins", async () => {
    const api = mockApi({ ...sessionRoutes("OPERATOR"), "GET /demo/simulator": () => sim() });
    renderApp(<DemoTools />);
    await waitFor(() => expect(api.calls.some((c) => c.path === "/auth/me")).toBe(true));
    await new Promise((r) => setTimeout(r, 50));
    expect(screen.queryByText("Demo tools")).toBeNull();
    expect(api.calls.some((c) => c.path === "/demo/simulator")).toBe(false);
  });

  it("are hidden when the server is not in demo mode", async () => {
    mockApi({ ...sessionRoutes("ADMIN"), "GET /demo/simulator": () => sim({ available: false }) });
    renderApp(<DemoTools />);
    await waitFor(() => expect(screen.queryByText("Demo tools")).toBeNull());
    await new Promise((r) => setTimeout(r, 100));
    expect(screen.queryByText("Demo tools")).toBeNull();
  });

  it("let an admin load the demo data and see what happened", async () => {
    const api = mockApi({
      ...sessionRoutes("ADMIN"),
      "GET /demo/simulator": () => sim(),
      "POST /demo/seed": () => ({ records: 321, scored_cells: 58, alerts_created: 9, rejected: 0 }),
    });
    renderApp(<DemoTools />);
    await userEvent.click(await screen.findByRole("button", { name: "Load demo data" }));
    expect(await screen.findByText("Loaded 321 records and scored 58 cells.")).toBeInTheDocument();
    expect(api.calls.filter((c) => c.method === "POST" && c.path === "/demo/seed")).toHaveLength(1);
  });

  it("start the simulator with the chosen interval, then stop it", async () => {
    let running = false;
    const api = mockApi({
      ...sessionRoutes("ADMIN"),
      "GET /demo/simulator": () => sim({ running, phase: 3, storm_intensity: 0.84 }),
      "POST /demo/simulator/start": () => ((running = true), sim({ running })),
      "POST /demo/simulator/stop": () => ((running = false), sim({ running })),
    });
    renderApp(<DemoTools />);
    expect(await screen.findByText(/Simulator is stopped/)).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Seconds between readings"), "30");
    await userEvent.click(screen.getByRole("button", { name: "Start storm simulator" }));
    await waitFor(() => expect(api.calls.find((c) => c.path === "/demo/simulator/start")?.body).toEqual({ interval_seconds: 30 }));

    expect(await screen.findByText(/Simulating a storm: step 4 of 24, strength 0.84/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Stop simulator" }));
    await waitFor(() => expect(api.calls.some((c) => c.path === "/demo/simulator/stop")).toBe(true));
    expect(await screen.findByRole("button", { name: "Start storm simulator" })).toBeInTheDocument();
  });

  it("show the server's reason when it refuses", async () => {
    mockApi({
      ...sessionRoutes("ADMIN"),
      "GET /demo/simulator": () => sim(),
      "POST /demo/seed": () => errorResponse(403, "DEMO_MODE_REQUIRED", "Demo data is only available with APP_MODE=demo"),
    });
    renderApp(<DemoTools />);
    await userEvent.click(await screen.findByRole("button", { name: "Load demo data" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("only available with APP_MODE=demo");
  });
});
