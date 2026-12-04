/**
 * Fetch wrapper with bearer auth and transparent token refresh.
 *
 * Storage: the access token lives only in memory. The refresh token is kept in localStorage so a
 * page reload keeps you signed in. Trade-off: anything that can run script on the page (XSS) could
 * read it; the app renders no untrusted HTML and the server rotates refresh tokens on every use
 * and revokes the whole family if an old one is replayed.
 */
import type { Envelope, TokenResponse } from "../types/api";

const REFRESH_KEY = "ufi.refresh";
let accessToken: string | null = null;
let refreshInFlight: Promise<boolean> | null = null;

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

/**
 * Exchange the refresh token for a new pair. Concurrent callers share one request, because the
 * server accepts each refresh token only once.
 * Returns false when the session is over (token rejected) or the server cannot be reached.
 */
export function refreshSession(): Promise<boolean> {
  if (refreshInFlight) return refreshInFlight;
  const token = localStorage.getItem(REFRESH_KEY);
  if (!token) return Promise.resolve(false);
  refreshInFlight = (async () => {
    try {
      const res = await fetch("/api/v1/auth/refresh", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: token }),
      });
      if (res.ok) {
        const body = (await res.json()) as Envelope<TokenResponse>;
        setTokens(body.data.access_token, body.data.refresh_token);
        return true;
      }
      if (res.status === 401 || res.status === 422) {
        clearTokens();
        authEvents.dispatchEvent(new Event("logout"));
      }
      return false;
    } catch {
      return false; // offline: keep the token and let the caller show a network error
    } finally {
      refreshInFlight = null;
    }
  })();
  return refreshInFlight;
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
    return fetch(`/api/v1${path}`, {
      method,
      headers,
      signal,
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
