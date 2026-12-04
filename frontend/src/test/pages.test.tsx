import { QueryClient } from "@tanstack/react-query";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { CategoryBadge, LowConfidenceBadge } from "../components/ui/kit";
import { applyEvent } from "../hooks/useRiskStream";
import AlertsPage from "../pages/AlertsPage";
import ModelConfigPage from "../pages/ModelConfigPage";
import OverviewPage from "../pages/OverviewPage";
import SourcesPage from "../pages/SourcesPage";
import type { AlertItem, GridFeatureCollection, Summary } from "../types/api";
import { errorResponse, mockApi, renderApp, sessionRoutes } from "./utils";
import i18n from "../i18n";
import PreferenceControls from "../layouts/PreferenceControls";

const spool = { counts: { PENDING: 0, PROCESSED: 3, FAILED: 1, DEAD: 0 }, oldest_pending_age_seconds: 120, next_retry_at: null, backlog: 1 };
const summary = (over: Partial<Summary> = {}): Summary => ({
  city: { slug: "x", name: "Demo City", is_synthetic: true },
  mode: "demo",
  total_grids: 58,
  risk_counts: { LOW: 20, MODERATE: 10, HIGH: 5, CRITICAL: 3, NO_DATA: 20 },
  max_score: 91,
  average_confidence: 72.4,
  low_confidence_grids: 4,
  last_calculated_at: "2026-12-04T10:00:00+00:00",
  open_alerts: { ACTIVE: 4, ACKNOWLEDGED: 2, condition_eased: 1 },
  sources: { total: 3, unhealthy: 1 },
  offline_buffer: spool,
  ...over,
});

const alert = (over: Partial<AlertItem> = {}): AlertItem => ({
  id: 1,
  h3_index: "88608b0b61fffff",
  grid_id: 5,
  score: 82,
  severity: "CRITICAL",
  trigger_reason: "Category CRITICAL reached alert level HIGH (score 82)",
  confidence: 64,
  low_confidence: false,
  status: "ACTIVE",
  assigned_operator_id: null,
  condition_eased: false,
  is_synthetic: true,
  created_at: "2026-12-04T09:00:00+00:00",
  history: [{ id: 1, from_status: null, to_status: "ACTIVE", actor_id: null, note: "created", at: "2026-12-04T09:00:00+00:00" }],
  ...over,
});
const meta = { page: 1, page_size: 15, total: 1, total_pages: 1, sort: null };
const list = (items: unknown[]) => new Response(JSON.stringify({ data: items, meta, disclaimer: "x" }), { status: 200 });

describe("badges", () => {
  it("never rely on colour alone: every category has a text label and a shape", async () => {
    const { container } = renderApp(
      <>
        {(["LOW", "MODERATE", "HIGH", "CRITICAL", "NO_DATA"] as const).map((c) => (
          <CategoryBadge key={c} category={c} />
        ))}
      </>,
    );
    for (const label of ["Low", "Moderate", "High", "Critical", "No data"]) expect(screen.getByText(label)).toBeInTheDocument();
    expect(container.textContent).toMatch(/●.*▲.*◆.*■.*○/);
  });

  it("translates category labels to Marathi", async () => {
    await i18n.changeLanguage("mr");
    renderApp(<><CategoryBadge category="CRITICAL" /><LowConfidenceBadge /></>);
    expect(screen.getByText("अतिगंभीर")).toBeInTheDocument();
    expect(screen.getByText("कमी विश्वासार्हता")).toBeInTheDocument();
  });
});

describe("preferences", () => {
  it("uses the dark theme by default and lets the user change it", async () => {
    renderApp(<PreferenceControls />);
    expect(document.documentElement).toHaveClass("dark");
    expect(screen.getByLabelText("Theme")).toHaveValue("dark");
  });

  it("switches the theme and remembers it", async () => {
    renderApp(<PreferenceControls />);
    await userEvent.selectOptions(screen.getByLabelText("Theme"), "dark");
    expect(document.documentElement).toHaveClass("dark");
    expect(localStorage.getItem("ufi.theme")).toBe("dark");
    await userEvent.selectOptions(screen.getByLabelText("Theme"), "light");
    expect(document.documentElement).not.toHaveClass("dark");
  });
});

describe("overview page", () => {
  const routes = (over: Partial<Summary> = {}) => ({
    "GET /dashboard/summary": () => summary(over),
    "GET /risk/latest": () => list([]),
  });

  it("shows counts per category and the alert numbers", async () => {
    mockApi({ ...sessionRoutes("VIEWER"), ...routes() });
    renderApp(<OverviewPage />);
    expect(await screen.findByTestId("count-CRITICAL")).toHaveTextContent("3");
    expect(screen.getByTestId("count-NO_DATA")).toHaveTextContent("20");
    expect(screen.getByText("4")).toBeInTheDocument(); // active alerts
    expect(screen.getByText(/2 acknowledged, 1 eased/)).toBeInTheDocument();
    expect(screen.getByText(/Demo City/)).toBeInTheDocument();
  });

  it("explains that no data is not low risk", async () => {
    mockApi({ ...sessionRoutes("VIEWER"), ...routes({ risk_counts: { LOW: 0, MODERATE: 0, HIGH: 0, CRITICAL: 0, NO_DATA: 58 }, max_score: null, average_confidence: null }) });
    renderApp(<OverviewPage />);
    expect(await screen.findByText(/never as low risk/)).toBeInTheDocument();
  });

  it("only operators get the recalculate button, and it calls the API", async () => {
    const api = mockApi({ ...sessionRoutes("VIEWER"), ...routes() });
    const first = renderApp(<OverviewPage />);
    await screen.findByTestId("count-LOW");
    expect(screen.queryByRole("button", { name: "Recalculate now" })).toBeNull();
    first.unmount();

    localStorage.clear();
    const api2 = mockApi({ ...sessionRoutes("OPERATOR"), ...routes(), "POST /risk/recalculate": () => ({ grids: 58 }) });
    renderApp(<OverviewPage />);
    await userEvent.click(await screen.findByRole("button", { name: "Recalculate now" }));
    await waitFor(() => expect(api2.calls.some((c) => c.method === "POST" && c.path === "/risk/recalculate")).toBe(true));
    expect(api.calls.some((c) => c.path === "/risk/recalculate")).toBe(false);
  });

  it("shows an error with a retry button when the API fails", async () => {
    mockApi({ ...sessionRoutes("VIEWER"), "GET /dashboard/summary": () => errorResponse(500, "INTERNAL_ERROR", "boom"), "GET /risk/latest": () => list([]) });
    renderApp(<OverviewPage />);
    expect(await screen.findByRole("alert")).toHaveTextContent("boom");
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});

describe("alerts page", () => {
  const base = (role: "VIEWER" | "OPERATOR", extra: Record<string, () => unknown> = {}) =>
    mockApi({
      ...sessionRoutes(role),
      "GET /alerts?": () => list([alert()]),
      "GET /alerts/1": () => alert(),
      ...extra,
    });

  it("lets a viewer read alerts and history but not change them", async () => {
    base("VIEWER");
    renderApp(<AlertsPage />, { route: "/alerts?alert=1" });
    expect(await screen.findByText(/Category CRITICAL reached alert level HIGH/)).toBeInTheDocument();
    expect(screen.getByText("History")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Acknowledge" })).toBeNull();
    expect(screen.queryByLabelText("Operator note")).toBeNull();
  });

  it("an operator acknowledges an active alert", async () => {
    const api = base("OPERATOR", { "PATCH /alerts/1": () => alert({ status: "ACKNOWLEDGED" }) });
    renderApp(<AlertsPage />, { route: "/alerts?alert=1" });
    await userEvent.type(await screen.findByLabelText("Operator note"), "crew sent");
    await userEvent.click(screen.getByRole("button", { name: "Acknowledge" }));
    await waitFor(() => expect(api.calls.find((c) => c.method === "PATCH")?.body).toEqual({ status: "ACKNOWLEDGED", note: "crew sent" }));
  });

  it("resolving needs a confirmation and is not offered on an active alert", async () => {
    const api = base("OPERATOR", {
      "GET /alerts/1": () => alert({ status: "ACKNOWLEDGED" }),
      "PATCH /alerts/1": () => alert({ status: "RESOLVED" }),
    });
    renderApp(<AlertsPage />, { route: "/alerts?alert=1" });
    await userEvent.click(await screen.findByRole("button", { name: "Resolve" }));
    expect(api.calls.some((c) => c.method === "PATCH")).toBe(false); // nothing sent yet
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Resolve this alert?")).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Resolve" }));
    await waitFor(() => expect(api.calls.find((c) => c.method === "PATCH")?.body).toEqual({ status: "RESOLVED" }));
  });

  it("shows the server's message when a transition is refused", async () => {
    base("OPERATOR", { "PATCH /alerts/1": () => errorResponse(409, "INVALID_ALERT_TRANSITION", "Cannot move alert from RESOLVED to ACKNOWLEDGED") });
    renderApp(<AlertsPage />, { route: "/alerts?alert=1" });
    await userEvent.click(await screen.findByRole("button", { name: "Acknowledge" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Cannot move alert");
  });

  it("marks an alert whose condition eased, but keeps it open", async () => {
    base("VIEWER", { "GET /alerts/1": () => alert({ condition_eased: true }), "GET /alerts?": () => list([alert({ condition_eased: true })]) });
    renderApp(<AlertsPage />, { route: "/alerts?alert=1" });
    expect(await screen.findByText(/still needs to resolve this alert/)).toBeInTheDocument();
    expect(screen.getAllByText(/Condition eased/).length).toBeGreaterThan(0);
  });

  it("flags low-confidence alerts", async () => {
    base("VIEWER", { "GET /alerts?": () => list([alert({ low_confidence: true })]) });
    renderApp(<AlertsPage />);
    expect(await screen.findByText("Low confidence")).toBeInTheDocument();
  });

  it("asks the API for only open alerts by default", async () => {
    const api = base("VIEWER");
    renderApp(<AlertsPage />);
    await screen.findByText("Alerts");
    await waitFor(() => expect(api.calls.some((c) => c.path.startsWith("/alerts?") && c.path.includes("open_only=true"))).toBe(true));
  });
});

describe("model settings page", () => {
  const weights = { rainfall: 30, water_level: 20, elevation: 15, drainage: 15, historical: 15, complaints: 5 };
  const model = { id: 1, version: 1, weights, factor_params: {}, is_active: true, note: null, created_by: null, created_at: "2026-12-01T00:00:00+00:00" };
  const thresholds = { id: 1, low_max: 24, moderate_max: 49, high_max: 74, alert_min_category: "HIGH", alert_delta: 15, low_confidence_threshold: 50 };
  const routes = (role: "VIEWER" | "ADMIN", extra: Record<string, () => unknown> = {}) =>
    mockApi({
      ...sessionRoutes(role),
      "GET /config/model/history": () => list([model]),
      "GET /config/model": () => model,
      "GET /config/thresholds": () => thresholds,
      ...extra,
    });

  it("is read-only for non-admins", async () => {
    routes("VIEWER");
    renderApp(<ModelConfigPage />);
    expect(await screen.findByLabelText("Rainfall")).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Save as new version" })).toBeNull();
    expect(screen.getAllByText("Only an administrator can change these settings.").length).toBe(2);
  });

  it("blocks saving until the weights total exactly 100", async () => {
    routes("ADMIN");
    renderApp(<ModelConfigPage />);
    const rain = await screen.findByLabelText("Rainfall");
    const save = screen.getByRole("button", { name: "Save as new version" });
    expect(screen.getByTestId("weights-total")).toHaveTextContent("100.0 / 100");
    expect(save).toBeDisabled(); // nothing changed

    await userEvent.clear(rain);
    await userEvent.type(rain, "31");
    expect(screen.getByTestId("weights-total")).toHaveTextContent("101.0 / 100");
    expect(screen.getByText("Weights must total exactly 100.")).toBeInTheDocument();
    expect(save).toBeDisabled();

    await userEvent.click(screen.getByRole("button", { name: "Scale to 100" }));
    expect(screen.getByTestId("weights-total")).toHaveTextContent("100.0 / 100");
    expect(save).toBeEnabled();
  });

  it("asks for confirmation, then saves a new version", async () => {
    const api = routes("ADMIN", { "PUT /config/model": () => ({ ...model, id: 2, version: 2, recalculation: "queued" }) });
    renderApp(<ModelConfigPage />);
    const rain = await screen.findByLabelText("Rainfall");
    const complaints = screen.getByLabelText("Citizen complaints");
    await userEvent.clear(rain);
    await userEvent.type(rain, "35");
    await userEvent.clear(complaints);
    await userEvent.type(complaints, "0");
    await userEvent.click(screen.getByRole("button", { name: "Save as new version" }));

    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/creates version 2/)).toBeInTheDocument();
    expect(api.calls.some((c) => c.method === "PUT")).toBe(false);
    await userEvent.click(within(dialog).getByRole("button", { name: "Save as new version" }));

    await waitFor(() => expect(api.calls.some((c) => c.method === "PUT")).toBe(true));
    const sent = api.calls.find((c) => c.method === "PUT")?.body as { weights: Record<string, number> };
    expect(sent.weights).toMatchObject({ rainfall: 35, complaints: 0 });
    expect(Object.values(sent.weights).reduce((a, b) => a + b, 0)).toBe(100);
    expect(await screen.findByText(/Saved as version 2/)).toBeInTheDocument();
  });

  it("shows the server's validation message if it still refuses", async () => {
    routes("ADMIN", { "PUT /config/model": () => errorResponse(422, "VALIDATION_ERROR", "weights must total 100, got 99") });
    renderApp(<ModelConfigPage />);
    const rain = await screen.findByLabelText("Rainfall");
    await userEvent.clear(rain);
    await userEvent.type(rain, "20");
    await userEvent.clear(screen.getByLabelText("Citizen complaints"));
    await userEvent.type(screen.getByLabelText("Citizen complaints"), "15");
    await userEvent.click(screen.getByRole("button", { name: "Save as new version" }));
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Save as new version" }));
    expect(await screen.findByText(/weights must total 100, got 99/)).toBeInTheDocument();
  });

  it("validates threshold ordering before saving", async () => {
    routes("ADMIN");
    renderApp(<ModelConfigPage />);
    const mod = await screen.findByLabelText("Moderate up to");
    await userEvent.clear(mod);
    await userEvent.type(mod, "20");
    expect(screen.getByText(/Limits must satisfy/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save thresholds" })).toBeDisabled();
  });

  it("lists every saved version", async () => {
    routes("VIEWER", { "GET /config/model/history": () => list([{ ...model, id: 2, version: 2, created_by: 1, created_by_name: "Priya Admin" }, { ...model, is_active: false, note: "first" }]) });
    renderApp(<ModelConfigPage />);
    expect(await screen.findByText("v2")).toBeInTheDocument();
    expect(screen.getByText("v1")).toBeInTheDocument();
    expect(screen.getByText("first")).toBeInTheDocument();
    expect(screen.getByText("Priya Admin")).toBeInTheDocument(); // who made the change
    expect(screen.getByText("System (default)")).toBeInTheDocument();
  });
});

describe("data sources page", () => {
  const src = (over = {}) => ({
    id: 1, key: "gauge-1", name: "Rain gauge 1", category: "RAINFALL", kind: "REST", is_synthetic: true, enabled: true,
    status: "STALE", freshness_seconds: 7200, max_age_seconds: 3600, error_count: 2, last_success_at: null, last_record_at: null,
    last_error_at: null, last_error: null, ...over,
  });
  const record = (over = {}) => ({
    event_id: "evt-1", category: "RAINFALL", source: "gauge-1", state: "FAILED", attempts: 3, received_at: "2026-12-04T09:00:00+00:00",
    next_retry_at: null, failure_class: "DATABASE_UNAVAILABLE", last_error: "down", outcome: null, ...over,
  });
  const routes = (role: "VIEWER" | "OPERATOR", extra: Record<string, () => unknown> = {}) =>
    mockApi({
      ...sessionRoutes(role),
      "GET /health/data-sources": () => list([src()]),
      "GET /offline/health": () => spool,
      "GET /offline/records": () => list([record(), record({ event_id: "evt-2", state: "PROCESSED", failure_class: null, last_error: null })]),
      ...extra,
    });

  it("shows each source's status as text, with its age and synthetic label", async () => {
    routes("VIEWER");
    renderApp(<SourcesPage />);
    expect(await screen.findByText("Rain gauge 1")).toBeInTheDocument();
    expect(screen.getByText("Stale", { selector: "span" })).toBeInTheDocument();
    expect(screen.getByText("2 h")).toBeInTheDocument();
    expect(screen.getByText("Synthetic")).toBeInTheDocument();
  });

  it("shows spool counts and the oldest waiting record", async () => {
    routes("VIEWER");
    renderApp(<SourcesPage />);
    expect(await screen.findByTestId("spool-PROCESSED")).toHaveTextContent("3");
    expect(screen.getByTestId("spool-FAILED")).toHaveTextContent("1");
    expect(screen.getByText("2 min")).toBeInTheDocument();
  });

  it("offers retry only to operators, and only for failed or dead records", async () => {
    routes("VIEWER");
    const viewer = renderApp(<SourcesPage />);
    await screen.findByText(/DATABASE_UNAVAILABLE/);
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
    viewer.unmount();

    localStorage.clear();
    const api = routes("OPERATOR", { "POST /offline/records/evt-1/retry": () => record({ state: "PENDING" }) });
    renderApp(<SourcesPage />);
    const buttons = await screen.findAllByRole("button", { name: "Retry" });
    expect(buttons).toHaveLength(1); // the PROCESSED row has none
    await userEvent.click(buttons[0]);
    await waitFor(() => expect(api.calls.some((c) => c.method === "POST" && c.path === "/offline/records/evt-1/retry")).toBe(true));
  });
});

describe("live updates (SSE events applied to the cache)", () => {
  const fc = (): GridFeatureCollection => ({
    type: "FeatureCollection",
    features: ["a", "b"].map((id) => ({
      type: "Feature" as const,
      id,
      geometry: { type: "Polygon" as const, coordinates: [] },
      properties: { h3_index: id, score: 10, category: "LOW" as const, confidence: 90, low_confidence: false, calculated_at: null },
    })),
  });

  it("category_change recolours one cell in place without a refetch", () => {
    const qc = new QueryClient();
    qc.setQueryData(["geojson"], { data: fc(), disclaimer: "x" });
    applyEvent(qc, { id: "1", event: "category_change", data: JSON.stringify({ h3_index: "b", from: "LOW", to: "CRITICAL", score: 88 }) });
    const out = qc.getQueryData<{ data: GridFeatureCollection }>(["geojson"])!;
    expect(out.data.features.map((f) => f.properties.category)).toEqual(["LOW", "CRITICAL"]);
    expect(out.data.features[1].properties.score).toBe(88);
  });

  it("risk_update marks summary, map and risk queries stale", () => {
    const qc = new QueryClient();
    for (const k of ["summary", "geojson", "risk", "alerts"]) qc.setQueryData([k], 1);
    applyEvent(qc, { id: "2", event: "risk_update", data: "{}" });
    expect(qc.getQueryState(["summary"])?.isInvalidated).toBe(true);
    expect(qc.getQueryState(["geojson"])?.isInvalidated).toBe(true);
    expect(qc.getQueryState(["alerts"])?.isInvalidated).toBe(false);
  });

  it("alert events refresh alerts and the summary", () => {
    const qc = new QueryClient();
    for (const k of ["summary", "alerts", "geojson"]) qc.setQueryData([k], 1);
    applyEvent(qc, { id: "3", event: "alert", data: "{}" });
    expect(qc.getQueryState(["alerts"])?.isInvalidated).toBe(true);
    expect(qc.getQueryState(["summary"])?.isInvalidated).toBe(true);
    expect(qc.getQueryState(["geojson"])?.isInvalidated).toBe(false);
  });

  it("resync refetches everything; heartbeat and garbage change nothing", () => {
    const qc = new QueryClient();
    qc.setQueryData(["summary"], 1);
    applyEvent(qc, { id: "4", event: "heartbeat", data: "{}" });
    applyEvent(qc, { id: "5", event: "risk_update", data: "{not json" });
    expect(qc.getQueryState(["summary"])?.isInvalidated).toBe(false);
    applyEvent(qc, { id: "6", event: "resync", data: "{}" });
    expect(qc.getQueryState(["summary"])?.isInvalidated).toBe(true);
  });
});
