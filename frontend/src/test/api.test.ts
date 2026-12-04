import { beforeEach, describe, expect, it } from "vitest";
import { ApiError, authEvents, clearTokens, get, getAccessToken, hasRefreshToken, setTokens, timeouts } from "../services/api";
import { errorResponse, jsonResponse, mockApi } from "./utils";

const pair = (n: number) => ({ access_token: `access${n}`, refresh_token: `refresh${n}`, token_type: "bearer", expires_in: 900, user: {} });

beforeEach(() => clearTokens());

describe("api client", () => {
  it("sends the bearer token and unwraps nothing it should not", async () => {
    setTokens("access0", "refresh0");
    const { fn } = mockApi({ "GET /ping": () => ({ ok: true }) });
    const res = await get<{ ok: boolean }>("/ping");
    expect(res.data.ok).toBe(true);
    const headers = (fn.mock.calls[0][1] as RequestInit).headers as Record<string, string>;
    expect(headers.Authorization).toBe("Bearer access0");
  });

  it("refreshes once on 401 and retries with the new token", async () => {
    setTokens("expired", "refresh0");
    let first = true;
    const { fn, calls } = mockApi({
      "GET /data": () => {
        if (first) {
          first = false;
          return errorResponse(401, "TOKEN_EXPIRED", "expired");
        }
        return { value: 1 };
      },
      "POST /auth/refresh": () => pair(1),
    });
    const res = await get<{ value: number }>("/data");
    expect(res.data.value).toBe(1);
    expect(calls.map((c) => `${c.method} ${c.path}`)).toEqual(["GET /data", "POST /auth/refresh", "GET /data"]);
    expect(calls[1].body).toEqual({ refresh_token: "refresh0" });
    const retryHeaders = (fn.mock.calls[2][1] as RequestInit).headers as Record<string, string>;
    expect(retryHeaders.Authorization).toBe("Bearer access1");
    expect(localStorage.getItem("ufi.refresh")).toBe("refresh1"); // rotated token stored
  });

  it("shares one refresh between concurrent requests (the server accepts a refresh token once)", async () => {
    setTokens("expired", "refresh0");
    let refreshed = false;
    const { calls } = mockApi({
      "GET /a": () => (refreshed ? { n: "a" } : errorResponse(401, "TOKEN_EXPIRED", "x")),
      "GET /b": () => (refreshed ? { n: "b" } : errorResponse(401, "TOKEN_EXPIRED", "x")),
      "POST /auth/refresh": () => {
        refreshed = true;
        return pair(1);
      },
    });
    const [a, b] = await Promise.all([get<{ n: string }>("/a"), get<{ n: string }>("/b")]);
    expect([a.data.n, b.data.n]).toEqual(["a", "b"]);
    expect(calls.filter((c) => c.path === "/auth/refresh")).toHaveLength(1);
  });

  it("ends the session when the refresh token is rejected", async () => {
    setTokens("expired", "stolen");
    mockApi({
      "GET /data": () => errorResponse(401, "TOKEN_EXPIRED", "expired"),
      "POST /auth/refresh": () => errorResponse(401, "INVALID_TOKEN", "no"),
    });
    let loggedOut = false;
    authEvents.addEventListener("logout", () => (loggedOut = true), { once: true });
    await expect(get("/data")).rejects.toMatchObject({ status: 401 });
    expect(loggedOut).toBe(true);
    expect(hasRefreshToken()).toBe(false);
    expect(getAccessToken()).toBeNull();
  });

  it("does not loop forever when the retry is also 401", async () => {
    setTokens("expired", "refresh0");
    const { calls } = mockApi({
      "GET /data": () => errorResponse(401, "NOT_AUTHENTICATED", "no"),
      "POST /auth/refresh": () => pair(1),
    });
    await expect(get("/data")).rejects.toBeInstanceOf(ApiError);
    expect(calls.filter((c) => c.path === "/auth/refresh")).toHaveLength(1);
  });

  it("turns a network failure into a clear error and keeps the session", async () => {
    setTokens("a", "refresh0");
    globalThis.fetch = (() => Promise.reject(new TypeError("Failed to fetch"))) as typeof fetch;
    await expect(get("/data")).rejects.toMatchObject({ code: "NETWORK_ERROR", status: 0 });
    expect(hasRefreshToken()).toBe(true);
  });

  it("gives up on a server that never answers instead of loading forever", async () => {
    setTokens("a", "refresh0");
    timeouts.request = 50;
    try {
      globalThis.fetch = ((_url: string, init: RequestInit) =>
        new Promise((_resolve, reject) => {
          init.signal?.addEventListener("abort", () => reject(init.signal?.reason));
        })) as unknown as typeof fetch;
      await expect(get("/slow")).rejects.toMatchObject({ code: "NETWORK_ERROR", status: 0 });
      expect(hasRefreshToken()).toBe(true);
    } finally {
      timeouts.request = 20_000;
    }
  });

  it("surfaces the server error code, message and request id", async () => {
    mockApi({ "GET /bad": () => errorResponse(409, "INVALID_ALERT_TRANSITION", "Cannot move alert") });
    await expect(get("/bad")).rejects.toMatchObject({ status: 409, code: "INVALID_ALERT_TRANSITION", requestId: "req1" });
  });

  it("does not send auth to a non-auth request", async () => {
    setTokens("access0", "refresh0");
    const { fn } = mockApi({ "POST /auth/login": () => jsonResponse(pair(1)) });
    const { request } = await import("../services/api");
    await request("/auth/login", { method: "POST", body: {}, auth: false });
    const headers = (fn.mock.calls[0][1] as RequestInit).headers as Record<string, string>;
    expect(headers.Authorization).toBeUndefined();
  });
});
