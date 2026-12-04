import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router-dom";
import { vi } from "vitest";
import { AuthProvider } from "../auth/AuthContext";
import { ThemeProvider } from "../theme/ThemeContext";
import type { Role, User } from "../types/api";
import "../i18n";

export const jsonResponse = (data: unknown, status = 200, meta?: unknown): Response =>
  new Response(JSON.stringify(status >= 400 ? data : { data, meta, disclaimer: "x" }), {
    status,
    headers: { "Content-Type": "application/json" },
  });

export const errorResponse = (status: number, code: string, message: string): Response =>
  jsonResponse({ error: { code, message, details: null, request_id: "req1" } }, status);

type Handler = (req: { url: string; method: string; body: unknown }) => Response | unknown;

/** Replace fetch with a router. Keys are "METHOD /path-prefix" (path after /api/v1). */
export function mockApi(routes: Record<string, Handler>) {
  const calls: { method: string; path: string; body: unknown }[] = [];
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const path = url.replace(/^.*\/api\/v1/, "");
    const method = (init?.method ?? "GET").toUpperCase();
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : init?.body;
    calls.push({ method, path, body });
    const key = Object.keys(routes)
      .filter((k) => k.startsWith(`${method} `) && path.startsWith(k.slice(method.length + 1)))
      .sort((a, b) => b.length - a.length)[0];
    if (!key) return errorResponse(404, "NOT_FOUND", `no mock for ${method} ${path}`);
    const out = routes[key]({ url, method, body });
    return out instanceof Response ? out : jsonResponse(out);
  });
  vi.stubGlobal("fetch", fn);
  return { fn, calls };
}

export const makeUser = (role: Role = "ADMIN"): User => ({
  id: 1,
  email: `${role.toLowerCase()}@example.com`,
  full_name: "Test User",
  roles: [role],
  is_active: true,
  preferred_language: "en",
});

/** Routes that make AuthProvider restore a signed-in session for `role`. */
export function sessionRoutes(role: Role = "ADMIN"): Record<string, Handler> {
  localStorage.setItem("ufi.refresh", "stored-refresh");
  const user = makeUser(role);
  return {
    "POST /auth/refresh": () => ({ access_token: "a1", refresh_token: "r2", token_type: "bearer", expires_in: 900, user }),
    "GET /auth/me": () => user,
    "POST /auth/logout": () => ({ logged_out: true }),
  };
}

export function renderApp(ui: ReactElement, { route = "/" }: { route?: string } = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 0 } } });
  const result = render(
    <QueryClientProvider client={client}>
      <ThemeProvider>
        <MemoryRouter initialEntries={[route]}>
          <AuthProvider>{ui}</AuthProvider>
        </MemoryRouter>
      </ThemeProvider>
    </QueryClientProvider>,
  );
  return { ...result, client };
}
