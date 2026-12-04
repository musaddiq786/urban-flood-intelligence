import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Navigate, useLocation } from "react-router-dom";
import { useAuth } from "./AuthContext";
import { Button } from "../components/ui/kit";
import type { Role } from "../types/api";

/** Redirects to /login when signed out; shows "no access" when the role is too low. */
export default function ProtectedRoute({ children, minimum = "VIEWER" }: { children: ReactNode; minimum?: Role }) {
  const { user, loading, can, unreachable, retrySession } = useAuth();
  const location = useLocation();
  const { t } = useTranslation();

  if (loading) {
    return (
      <p role="status" className="p-8 text-center text-slate-500">
        {t("common.loading")}
      </p>
    );
  }
  if (!user && unreachable) {
    // A saved session exists, but the server is not answering. Do not send the user to the login
    // page (that would look like they were signed out); let them retry instead.
    return (
      <div role="alert" className="mx-auto mt-16 max-w-md rounded-lg border border-amber-400 bg-amber-50 p-5 text-amber-950 dark:bg-amber-950 dark:text-amber-50">
        <h1 className="text-lg font-semibold">{t("common.serverUnreachable")}</h1>
        <p className="mt-1 text-sm">{t("common.serverUnreachableHelp")}</p>
        <Button className="mt-3" onClick={retrySession}>
          {t("common.retry")}
        </Button>
      </div>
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
