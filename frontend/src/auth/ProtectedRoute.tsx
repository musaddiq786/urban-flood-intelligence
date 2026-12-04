import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Navigate, useLocation } from "react-router-dom";
import { useAuth } from "./AuthContext";
import type { Role } from "../types/api";

/** Redirects to /login when signed out; shows "no access" when the role is too low. */
export default function ProtectedRoute({ children, minimum = "VIEWER" }: { children: ReactNode; minimum?: Role }) {
  const { user, loading, can } = useAuth();
  const location = useLocation();
  const { t } = useTranslation();

  if (loading) {
    return (
      <p role="status" className="p-8 text-center text-slate-500">
        {t("common.loading")}
      </p>
    );
  }
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  if (!can(minimum)) {
    return (
      <div role="alert" className="m-6 rounded border border-red-300 bg-red-50 p-4 text-red-900 dark:bg-red-950 dark:text-red-100">
        {t("common.forbidden", { role: t(`roles.${minimum}`) })}
      </div>
    );
  }
  return <>{children}</>;
}
