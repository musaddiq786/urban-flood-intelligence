import { useTranslation } from "react-i18next";
import { NavLink, Outlet } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import { Button, cn } from "../components/ui/kit";
import { useSummary } from "../hooks/queries";
import { useRiskStream, type StreamStatus } from "../hooks/useRiskStream";
import PreferenceControls from "./PreferenceControls";

const NAV = [
  { to: "/", key: "overview", end: true },
  { to: "/map", key: "map" },
  { to: "/alerts", key: "alerts" },
  { to: "/analytics", key: "analytics" },
  { to: "/model", key: "model" },
  { to: "/sources", key: "sources" },
  { to: "/guide", key: "guide" },
] as const;

const STREAM_STYLE: Record<StreamStatus, string> = {
  live: "bg-green-600",
  connecting: "bg-amber-500",
  offline: "bg-red-600",
};

export default function AppShell() {
  const { t } = useTranslation();
  const { user, logout } = useAuth();
  const stream = useRiskStream(true);
  const summary = useSummary();
  const demo = summary.data?.data.mode === "demo" || summary.data?.data.city.is_synthetic;

  return (
    <div className="flex min-h-screen flex-col">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-50 focus:rounded focus:bg-white focus:p-2 focus:text-slate-900"
      >
        {t("shell.skip")}
      </a>
      {demo && (
        <div role="note" className="bg-amber-100 px-4 py-1.5 text-center text-sm font-medium text-amber-900">
          {t("app.demo")}
        </div>
      )}
      <header className="border-b border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-800">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-2">
          <div className="flex items-center gap-3">
            <span className="text-lg font-semibold">{t("app.title")}</span>
            <span
              role="status"
              className="flex items-center gap-1.5 rounded-full border border-slate-300 px-2 py-0.5 text-xs dark:border-slate-600"
            >
              <span className={cn("h-2 w-2 rounded-full", STREAM_STYLE[stream])} aria-hidden="true" />
              {t(`shell.stream.${stream}`)}
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <PreferenceControls />
            <span className="text-sm" title={user?.email}>
              {user?.full_name} <span className="text-slate-500">({user?.roles.map((r) => t(`roles.${r}`)).join(", ")})</span>
            </span>
            <Button variant="secondary" onClick={() => void logout()}>
              {t("shell.logout")}
            </Button>
          </div>
        </div>
        <nav aria-label={t("shell.navigation")} className="mx-auto max-w-7xl overflow-x-auto px-4">
          <ul className="flex gap-1">
            {NAV.map((item) => (
              <li key={item.to}>
                <NavLink
                  to={item.to}
                  end={"end" in item}
                  className={({ isActive }) =>
                    cn(
                      "block whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium",
                      isActive
                        ? "border-sky-700 text-sky-800 dark:border-sky-400 dark:text-sky-300"
                        : "border-transparent text-slate-600 hover:text-slate-900 dark:text-slate-300 dark:hover:text-white",
                    )
                  }
                >
                  {t(`nav.${item.key}`)}
                </NavLink>
              </li>
            ))}
          </ul>
        </nav>
      </header>
      <main id="main" className="mx-auto w-full max-w-7xl flex-1 p-4">
        <Outlet />
      </main>
      <footer className="border-t border-slate-200 px-4 py-3 text-center text-xs text-slate-500 dark:border-slate-700">
        {t("disclaimer")}
      </footer>
    </div>
  );
}
