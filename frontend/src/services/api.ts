/**
 * Fetch wrapper with bearer auth and transparent token refresh.
 *
 * Storage: the access token lives only in memory. The refresh token is kept in localStorage so a
 * page reload keeps you signed in. Trade-off: anything that can run script on the page (XSS) could
 * read it; the app renders no untrusted HTML and the server rotates refresh tokens on every use
 * and revokes the whole family if an old one is replayed.
 */
import type { Envelope, TokenResponse } from "../types/api";
import { apiUrl } from "./apiBase";

/** Never wait forever on a server that does not answer (milliseconds; tests shorten these). */
export const timeouts = { request: 20_000, refresh: 15_000 };

const REFRESH_KEY = "ufi.refresh";
let accessToken: string | null = null;

/** Fired when the session can no longer be refreshed (the UI sends the user to /login). */
export const authEvents = new EventTarget();

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public requestId?: string,
    public details?: unknown,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export function setTokens(access: string, refresh: string): void {
  accessToken = access;
  localStorage.setItem(REFRESH_KEY, refresh);
}

export function clearTokens(): void {
  accessToken = null;
  localStorage.removeItem(REFRESH_KEY);
}

export const getAccessToken = (): string | null => accessToken;
export const hasRefreshToken = (): boolean => localStorage.getItem(REFRESH_KEY) !== null;

async function parseError(res: Response): Promise<ApiError> {
  const body = await res.json().catch(() => null);
  const err = body?.error;
  return new ApiError(res.status, err?.code ?? "HTTP_ERROR", err?.message ?? res.statusText,
    err?.request_id, err?.details);
}

export type RefreshResult = "ok" | "rejected" | "unreachable";
let refreshInFlight: Promise<RefreshResult> | null = null;

/**
 * Exchange the refresh token for a new pair. Concurrent callers share one request, because the
 * server accepts each refresh token only once.
 *  - "ok": new tokens stored.
 *  - "rejected": the server said the token is no good (session over, tokens cleared).
 *  - "unreachable": no answer or a server/proxy error. The token is kept so the user can retry.
 */
export function refreshSessionDetailed(): Promise<RefreshResult> {
  if (refreshInFlight) return refreshInFlight;
  const token = localStorage.getItem(REFRESH_KEY);
  if (!token) return Promise.resolve("rejected");
  refreshInFlight = (async (): Promise<RefreshResult> => {
    try {
      const res = await fetch(apiUrl("/auth/refresh"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: token }),
        signal: AbortSignal.timeout(timeouts.refresh),
      });
      if (res.ok) {
        const body = (await res.json()) as Envelope<TokenResponse>;
        setTokens(body.data.access_token, body.data.refresh_token);
        return "ok";
      }
      if (res.status === 401 || res.status === 422) {
        clearTokens();
        authEvents.dispatchEvent(new Event("logout"));
        return "rejected";
      }
      return "unreachable"; // 5xx, 502 from the proxy, etc.
    } catch {
      return "unreachable"; // offline: keep the token and let the caller show a network error
    } finally {
      refreshInFlight = null;
    }
  })();
  return refreshInFlight;
}

export async function refreshSession(): Promise<boolean> {
  return (await refreshSessionDetailed()) === "ok";
}

export interface RequestOptions {
  method?: string;
  body?: unknown;
  /** Send the Authorization header and refresh once on 401. Default true. */
  auth?: boolean;
  signal?: AbortSignal;
  formData?: FormData;
}

export async function request<T>(path: string, opts: RequestOptions = {}): Promise<Envelope<T>> {
  const { method = "GET", body, auth = true, signal, formData } = opts;

  const send = () => {
    const headers: Record<string, string> = {};
    if (body !== undefined) headers["Content-Type"] = "application/json";
    if (auth && accessToken) headers.Authorization = `Bearer ${accessToken}`;
    const timeout = AbortSignal.timeout(timeouts.request);
    return fetch(apiUrl(path), {
      method,
      headers,
      signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
      body: formData ?? (body === undefined ? undefined : JSON.stringify(body)),
    });
  };

  let res: Response;
  try {
    res = await send();
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    throw new ApiError(0, "NETWORK_ERROR", "Cannot reach the server");
  }
  if (res.status === 401 && auth && hasRefreshToken() && (await refreshSession())) {
    res = await send();
  }
  if (!res.ok) throw await parseError(res);
  return (await res.json()) as Envelope<T>;
}

export const get = <T>(path: string, signal?: AbortSignal) => request<T>(path, { signal });
export const post = <T>(path: string, body?: unknown) => request<T>(path, { method: "POST", body });
export const put = <T>(path: string, body?: unknown) => request<T>(path, { method: "PUT", body });
export const patch = <T>(path: string, body?: unknown) => request<T>(path, { method: "PATCH", body });

/** Build a query string, skipping empty values. */
export function qs(params: Record<string, string | number | boolean | undefined | null>): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== "") sp.set(k, String(v));
  }
  const s = sp.toString();
  return s ? `?${s}` : "";
}
