import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { authEvents, clearTokens, get, hasRefreshToken, post, refreshSessionDetailed, setTokens } from "../services/api";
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
  /** A stored session exists but the server did not answer, so we cannot tell if it is valid. */
  unreachable: boolean;
  /** Try to restore the stored session again (used by the "Try again" button). */
  retrySession: () => void;
  login: (email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  can: (minimum: Role) => boolean;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState<boolean>(hasRefreshToken());
  const [unreachable, setUnreachable] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const queryClient = useQueryClient();

  // Restore the session after a page reload (and again whenever the user presses "Try again").
  useEffect(() => {
    if (!hasRefreshToken()) return;
    let cancelled = false;
    (async () => {
      const result = await refreshSessionDetailed();
      if (cancelled) return;
      if (result === "ok") {
        const me = await get<User>("/auth/me").catch(() => null);
        if (cancelled) return;
        if (me) {
          setUser(me.data);
          setUnreachable(false);
        } else {
          setUnreachable(true); // refreshed fine, but the profile call failed
        }
      } else {
        setUnreachable(result === "unreachable");
      }
      setLoading(false);
    })();
    return () => {
      cancelled = true;
    };
  }, [attempt]);

  // The API client reports a dead session (refresh token rejected).
  useEffect(() => {
    const onLogout = () => {
      setUser(null);
      setUnreachable(false);
      queryClient.clear();
    };
    authEvents.addEventListener("logout", onLogout);
    return () => authEvents.removeEventListener("logout", onLogout);
  }, [queryClient]);

  const retrySession = useCallback(() => {
    setLoading(true);
    setAttempt((n) => n + 1);
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    const res = await post<TokenResponse>("/auth/login", { email, password });
    setTokens(res.data.access_token, res.data.refresh_token);
    setUser(res.data.user);
    setUnreachable(false);
  }, []);

  const logout = useCallback(async () => {
    const refresh = localStorage.getItem("ufi.refresh");
    if (refresh) await post("/auth/logout", { refresh_token: refresh }).catch(() => undefined);
    clearTokens();
    setUser(null);
    queryClient.clear();
  }, [queryClient]);

  const value = useMemo<AuthState>(
    () => ({ user, loading, unreachable, retrySession, login, logout, can: (m) => hasRole(user, m) }),
    [user, loading, unreachable, retrySession, login, logout],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}
