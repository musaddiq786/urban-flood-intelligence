import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useRiskStream } from "../hooks/useRiskStream";
import { get, refreshSession, setTokens } from "../services/api";
import { apiUrl, normalizeApiBase } from "../services/apiBase";
import { mockApi } from "./utils";

afterEach(() => vi.unstubAllEnvs());

const API = "https://flood-api.example.com";

describe("normalizeApiBase", () => {
  it("is empty (same origin) when unset or blank", () => {
    expect(normalizeApiBase(undefined)).toBe("");
    expect(normalizeApiBase("")).toBe("");
    expect(normalizeApiBase("   ")).toBe("");
  });

  it("keeps only the origin and drops a trailing slash", () => {
    expect(normalizeApiBase(API)).toBe(API);
    expect(normalizeApiBase(`${API}/`)).toBe(API);
    expect(normalizeApiBase(" https://API.example.com:8443 ")).toBe("https://api.example.com:8443");
    expect(normalizeApiBase("http://localhost:8000")).toBe("http://localhost:8000");
  });

  it.each([
    ["flood-api.example.com", /not a valid URL/],
    ["ftp://flood-api.example.com", /https:\/\/ or http:\/\//],
    ["javascript:alert(1)", /https:\/\/ or http:\/\//],
    [`${API}/api/v1`, /origin only/],
    [`${API}?x=1`, /origin only/],
    ["https://user:pw@flood-api.example.com", /origin only/],
  ])("rejects %s", (value, message) => {
    expect(() => normalizeApiBase(value)).toThrow(message);
  });
});

describe("apiUrl", () => {
  it("is same-origin by default", () => {
    vi.stubEnv("VITE_API_BASE_URL", "");
    expect(apiUrl("/grids")).toBe("/api/v1/grids");
  });

  it("uses the configured backend origin", () => {
    vi.stubEnv("VITE_API_BASE_URL", `${API}/`);
    expect(apiUrl("/grids?page=2")).toBe(`${API}/api/v1/grids?page=2`);
  });
});

describe("requests use the configured backend", () => {
  it("sends API calls and the token refresh to VITE_API_BASE_URL", async () => {
    vi.stubEnv("VITE_API_BASE_URL", API);
    setTokens("a0", "r0");
    const { fn } = mockApi({
      "GET /dashboard": () => ({ ok: true }),
      "POST /auth/refresh": () => ({ access_token: "a1", refresh_token: "r1", token_type: "bearer", expires_in: 900, user: {} }),
    });
    await get("/dashboard/summary");
    expect(await refreshSession()).toBe(true);
    expect(fn.mock.calls.map((c) => String(c[0]))).toEqual([
      `${API}/api/v1/dashboard/summary`,
      `${API}/api/v1/auth/refresh`,
    ]);
    // No cookies are involved, so the cross-origin requests need no credentials mode.
    expect(fn.mock.calls.every((c) => (c[1] as RequestInit).credentials === undefined)).toBe(true);
  });

  it("keeps relative URLs when VITE_API_BASE_URL is empty (Docker/nginx, Vite proxy)", async () => {
    vi.stubEnv("VITE_API_BASE_URL", "");
    const { fn } = mockApi({ "GET /dashboard": () => ({ ok: true }) });
    await get("/dashboard/summary");
    expect(String(fn.mock.calls[0][0])).toBe("/api/v1/dashboard/summary");
  });

  it("opens the live-update stream on the configured backend", async () => {
    vi.stubEnv("VITE_API_BASE_URL", API);
    setTokens("tok", "ref");
    const body = new ReadableStream<Uint8Array>({ start: () => undefined });
    const fetchMock = vi.fn(async () => new Response(body, { status: 200, headers: { "Content-Type": "text/event-stream" } }));
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={new QueryClient()}>{children}</QueryClientProvider>;
    const { result, unmount } = renderHook(() => useRiskStream(true), { wrapper });
    await waitFor(() => expect(result.current).toBe("live"));
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe(`${API}/api/v1/stream/risk`);
    expect((init.headers as Record<string, string>).Authorization).toBe("Bearer tok");
    unmount();
  });
});
