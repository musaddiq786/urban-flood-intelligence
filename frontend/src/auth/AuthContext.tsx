import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { authEvents, clearTokens, get, hasRefreshToken, post, refreshSession, setTokens } from "../services/api";
import type { Role, TokenResponse, User } from "../types/api";

const LEVEL: Record<Role, number> = { VIEWER: 1, OPERATOR: 2, ADMIN: 3 };

export function userLevel(user: User | null): number {
  return Math.max(0, ...(user?.roles ?? []).map((r) => LEVEL[r] ?? 0));
}

export function hasRole(user: User | null, minimum: Role): boolean {
  return userLevel(user) >= LEVEL[minimum];
}

interface AuthState {
  user: User | null;
  /** True until we know whether a stored session is valid (avoids flashing the login page). */
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  can: (minimum: Role) => boolean;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState<boolean>(hasRefreshToken());
  const queryClient = useQueryClient();

  // Restore the session after a page reload.
  useEffect(() => {
    if (!hasRefreshToken()) return;
    let cancelled = false;
    (async () => {
      if (await refreshSession()) {
        const me = await get<User>("/auth/me").catch(() => null);
        if (!cancelled && me) setUser(me.data);
      }
      if (!cancelled) setLoading(false);
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  // The API client reports a dead session (refresh token rejected).
  useEffect(() => {
    const onLogout = () => {
      setUser(null);
      queryClient.clear();
    };
    authEvents.addEventListener("logout", onLogout);
    return () => authEvents.removeEventListener("logout", onLogout);
  }, [queryClient]);

  const login = useCallback(async (email: string, password: string) => {
    const res = await post<TokenResponse>("/auth/login", { email, password });
    setTokens(res.data.access_token, res.data.refresh_token);
    setUser(res.data.user);
  }, []);

  const logout = useCallback(async () => {
    const refresh = localStorage.getItem("ufi.refresh");
    if (refresh) await post("/auth/logout", { refresh_token: refresh }).catch(() => undefined);
    clearTokens();
    setUser(null);
    queryClient.clear();
  }, [queryClient]);

  const value = useMemo<AuthState>(
    () => ({ user, loading, login, logout, can: (m) => hasRole(user, m) }),
    [user, loading, login, logout],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}
