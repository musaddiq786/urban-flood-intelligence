/**
 * Where the backend is. VITE_API_BASE_URL is read at build time:
 *  - empty or unset (default): same origin. nginx (Docker) or the Vite dev proxy forwards /api.
 *  - "https://api.example.com": the API runs on another origin (for example a Render static site
 *    plus a separate web service). Origin only, no path; the backend must allow this site in
 *    CORS_ORIGINS.
 */
export function normalizeApiBase(raw: string | undefined): string {
  const value = (raw ?? "").trim();
  if (!value) return "";
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    throw new Error(`VITE_API_BASE_URL is not a valid URL: "${value}"`);
  }
  if (url.protocol !== "https:" && url.protocol !== "http:") {
    throw new Error("VITE_API_BASE_URL must start with https:// or http://");
  }
  if ((url.pathname !== "/" && url.pathname !== "") || url.search || url.hash || url.username || url.password) {
    throw new Error('VITE_API_BASE_URL must be an origin only, like "https://api.example.com" (no path)');
  }
  return url.origin;
}

/** Full URL for an API path such as "/auth/refresh" or "/stream/risk". */
export function apiUrl(path: string): string {
  return `${normalizeApiBase(import.meta.env.VITE_API_BASE_URL)}/api/v1${path}`;
}
