import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { LANGUAGES, setLanguage, type Language } from "../i18n";
import { api } from "../services/api";

export default function HomePage() {
  const { t, i18n } = useTranslation();
  const health = useQuery({
    queryKey: ["health"],
    queryFn: () => api<{ status: string }>("/health"),
    refetchInterval: 15_000,
    retry: false,
  });

  const status = health.isPending ? t("home.checking") : health.isError ? t("home.down") : t("home.ok");

  return (
    <div className="mx-auto max-w-3xl p-6">
      <div role="note" className="mb-4 rounded bg-amber-100 px-3 py-2 text-sm text-amber-900">
        {t("app.demo")}
      </div>
      <h1 className="text-2xl font-semibold">{t("app.title")}</h1>
      <p className="mt-2 text-slate-600 dark:text-slate-300">{t("home.heading")}</p>
      <p className="mt-4">
        {t("home.apiStatus")}: <strong data-testid="api-status">{status}</strong>
      </p>
      <label className="mt-4 block text-sm">
        {t("language.label")}{" "}
        <select
          className="rounded border border-slate-300 bg-white px-2 py-1 text-slate-900"
          value={i18n.language}
          onChange={(e) => setLanguage(e.target.value as Language)}
        >
          {LANGUAGES.map((l) => (
            <option key={l} value={l}>
              {t(`language.${l}`)}
            </option>
          ))}
        </select>
      </label>
      <p className="mt-8 text-xs text-slate-500">{t("disclaimer")}</p>
    </div>
  );
}
