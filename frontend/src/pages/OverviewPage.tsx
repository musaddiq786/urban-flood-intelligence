import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import DemoTools from "../components/demo/DemoTools";
import QuickGuidePanel from "../components/guide/QuickGuidePanel";
import { CATEGORIES, Button, Card, CardTitle, CategoryBadge, ErrorBox, Loading, LowConfidenceBadge } from "../components/ui/kit";
import { useRiskLatest, useSummary } from "../hooks/queries";
import { formatDateTime, formatNumber } from "../lib/format";
import { post } from "../services/api";

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <Card>
      <div className="text-sm text-slate-500 dark:text-slate-400">{label}</div>
      <div className="mt-1 text-2xl font-semibold">{value}</div>
      {hint && <div className="mt-1 text-xs text-slate-500">{hint}</div>}
    </Card>
  );
}

export default function OverviewPage() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const { can } = useAuth();
  const qc = useQueryClient();
  const summary = useSummary();
  const top = useRiskLatest({ page_size: 5, sort: "-score" });
  const recalc = useMutation({
    mutationFn: () => post("/risk/recalculate"),
    onSuccess: () => void qc.invalidateQueries(),
  });

  if (summary.isPending) return <Loading />;
  if (summary.isError) return <ErrorBox error={summary.error} onRetry={() => void summary.refetch()} />;
  const s = summary.data.data;
  const noData = s.risk_counts.NO_DATA === s.total_grids;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-2xl font-semibold">{t("overview.title")}</h1>
          <p className="text-sm text-slate-600 dark:text-slate-300">
            {s.city.name} · {t("overview.lastCalculated")}: {formatDateTime(s.last_calculated_at, lang)}
          </p>
        </div>
        {can("OPERATOR") && (
          <Button onClick={() => recalc.mutate()} disabled={recalc.isPending}>
            {recalc.isPending ? t("overview.recalculating") : t("overview.recalculate")}
          </Button>
        )}
      </div>
      {recalc.isError && <ErrorBox error={recalc.error} />}

      <QuickGuidePanel />

      {noData && (
        <div role="status" className="rounded border border-slate-300 bg-slate-100 p-3 text-sm dark:border-slate-600 dark:bg-slate-800">
          <p>{t("overview.noDataYet")}</p>
          <p className="mt-1">{t("demo.loadHint")}</p>
        </div>
      )}

      <section aria-label={t("overview.categories")} className="grid grid-cols-2 gap-3 md:grid-cols-5">
        {CATEGORIES.map((c) => (
          <Card key={c}>
            <CategoryBadge category={c} />
            <div className="mt-2 text-3xl font-semibold" data-testid={`count-${c}`}>
              {formatNumber(s.risk_counts[c], lang)}
            </div>
            <div className="text-xs text-slate-500">{t("overview.cells")}</div>
          </Card>
        ))}
      </section>

      <section className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat
          label={t("overview.activeAlerts")}
          value={formatNumber(s.open_alerts.ACTIVE, lang)}
          hint={t("overview.acknowledgedHint", { count: formatNumber(s.open_alerts.ACKNOWLEDGED, lang), eased: formatNumber(s.open_alerts.condition_eased, lang) })}
        />
        <Stat label={t("overview.maxScore")} value={formatNumber(s.max_score, lang)} />
        <Stat
          label={t("overview.avgConfidence")}
          value={s.average_confidence === null ? "—" : `${formatNumber(s.average_confidence, lang)}%`}
          hint={t("overview.lowConfidenceCells", { count: formatNumber(s.low_confidence_grids, lang) })}
        />
        <Stat
          label={t("overview.sourcesUnhealthy")}
          value={`${formatNumber(s.sources.unhealthy, lang)} / ${formatNumber(s.sources.total, lang)}`}
          hint={t("overview.backlog", { count: formatNumber(s.offline_buffer.backlog, lang) })}
        />
      </section>

      <Card>
        <CardTitle>{t("overview.topCells")}</CardTitle>
        {top.isPending && <Loading />}
        {top.isError && <ErrorBox error={top.error} />}
        {top.data && (
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-slate-200 text-left text-slate-500 dark:border-slate-700">
                <th className="py-1 pr-2">{t("map.cell")}</th>
                <th className="pr-2">{t("risk.score")}</th>
                <th className="pr-2">{t("risk.category")}</th>
                <th>{t("risk.confidence")}</th>
              </tr>
            </thead>
            <tbody>
              {top.data.data
                .filter((r) => r.category !== "NO_DATA")
                .map((r) => (
                  <tr key={r.h3_index} className="border-b border-slate-100 dark:border-slate-700">
                    <td className="py-1.5 pr-2 font-mono text-xs">
                      <Link className="text-sky-700 underline dark:text-sky-300" to={`/map?cell=${r.h3_index}`}>
                        {r.h3_index}
                      </Link>
                    </td>
                    <td className="pr-2">{formatNumber(r.score, lang)}</td>
                    <td className="pr-2">
                      <CategoryBadge category={r.category} />
                    </td>
                    <td>
                      {formatNumber(r.confidence, lang)}% {r.low_confidence && <LowConfidenceBadge />}
                    </td>
                  </tr>
                ))}
            </tbody>
          </table>
        )}
        {top.data && top.data.data.every((r) => r.category === "NO_DATA") && (
          <p className="p-3 text-sm text-slate-500">{t("overview.noScored")}</p>
        )}
      </Card>

      <DemoTools />
    </div>
  );
}
