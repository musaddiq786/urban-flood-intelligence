import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Bar, BarChart, CartesianGrid, Cell, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { CATEGORIES, CATEGORY_COLOR, Card, CardTitle, Empty, ErrorBox, Loading } from "../components/ui/kit";
import { useHistory, useRiskLatest, useSummary } from "../hooks/queries";
import { formatDateTime, formatNumber } from "../lib/format";
import { scoreBins } from "../lib/stats";
import type { Category } from "../types/api";

export default function AnalyticsPage() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const summary = useSummary();
  const latest = useRiskLatest({ page_size: 200, sort: "-score" });
  const [cell, setCell] = useState<string | null>(null);

  const scored = useMemo(() => (latest.data?.data ?? []).filter((r) => r.score !== null), [latest.data]);
  const selected = cell ?? scored[0]?.h3_index ?? null;
  const history = useHistory(selected);

  const categoryData = useMemo(
    () =>
      CATEGORIES.map((c) => ({
        category: c,
        label: t(`category.${c}`),
        count: summary.data?.data.risk_counts[c] ?? 0,
      })),
    [summary.data, t],
  );
  const histogram = useMemo(() => scoreBins(scored), [scored]);
  const top = useMemo(
    () => scored.slice(0, 10).map((r) => ({ cell: r.h3_index.slice(5, 11), score: r.score as number, category: r.category })),
    [scored],
  );
  const trend = useMemo(
    () =>
      [...(history.data?.data ?? [])]
        .reverse()
        .filter((r) => r.score !== null)
        .map((r) => ({ at: formatDateTime(r.calculated_at, lang), score: r.score, confidence: r.confidence })),
    [history.data, lang],
  );

  if (summary.isPending || latest.isPending) return <Loading />;
  if (summary.isError) return <ErrorBox error={summary.error} />;
  if (latest.isError) return <ErrorBox error={latest.error} />;

  const grid = "var(--chart-grid, #cbd5e1)";

  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-semibold">{t("analytics.title")}</h1>
      {scored.length === 0 && <Empty>{t("analytics.noScores")}</Empty>}

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardTitle>{t("analytics.categoryDistribution")}</CardTitle>
          <div role="img" aria-label={t("analytics.categoryDistribution")} className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={categoryData}>
                <CartesianGrid stroke={grid} strokeDasharray="3 3" />
                <XAxis dataKey="label" />
                <YAxis allowDecimals={false} />
                <Tooltip />
                <Bar dataKey="count" name={t("overview.cells")}>
                  {categoryData.map((d) => (
                    <Cell key={d.category} fill={CATEGORY_COLOR[d.category as Category]} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
          <details className="mt-2 text-sm">
            <summary className="cursor-pointer">{t("analytics.showTable")}</summary>
            <ul className="mt-1">
              {categoryData.map((d) => (
                <li key={d.category}>
                  {d.label}: {formatNumber(d.count, lang)}
                </li>
              ))}
            </ul>
          </details>
        </Card>

        <Card>
          <CardTitle>{t("analytics.scoreHistogram")}</CardTitle>
          <div role="img" aria-label={t("analytics.scoreHistogram")} className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={histogram}>
                <CartesianGrid stroke={grid} strokeDasharray="3 3" />
                <XAxis dataKey="range" interval={0} tick={{ fontSize: 11 }} />
                <YAxis allowDecimals={false} />
                <Tooltip />
                <Bar dataKey="count" name={t("overview.cells")} fill="#0369a1" />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Card>

        <Card>
          <CardTitle>{t("analytics.topCells")}</CardTitle>
          <div role="img" aria-label={t("analytics.topCells")} className="h-72">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={top} layout="vertical" margin={{ left: 12 }}>
                <CartesianGrid stroke={grid} strokeDasharray="3 3" />
                <XAxis type="number" domain={[0, 100]} />
                <YAxis type="category" dataKey="cell" width={64} interval={0} tick={{ fontSize: 11 }} />
                <Tooltip />
                <Bar dataKey="score" name={t("risk.score")}>
                  {top.map((d) => (
                    <Cell key={d.cell} fill={CATEGORY_COLOR[d.category]} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Card>

        <Card>
          <CardTitle>{t("analytics.trend")}</CardTitle>
          <label className="mb-2 block text-sm">
            {t("map.cell")}{" "}
            <select
              className="rounded border border-slate-300 bg-white px-2 py-1 font-mono text-xs dark:border-slate-600 dark:bg-slate-800"
              value={selected ?? ""}
              onChange={(e) => setCell(e.target.value)}
            >
              {scored.map((r) => (
                <option key={r.h3_index} value={r.h3_index}>
                  {r.h3_index} ({formatNumber(r.score, lang)})
                </option>
              ))}
            </select>
          </label>
          {history.isPending && selected && <Loading />}
          {history.isError && <ErrorBox error={history.error} />}
          {history.data && trend.length < 2 && <Empty>{t("analytics.needMoreHistory")}</Empty>}
          {trend.length >= 2 && (
            <div role="img" aria-label={t("analytics.trend")} className="h-56">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={trend}>
                  <CartesianGrid stroke={grid} strokeDasharray="3 3" />
                  <XAxis dataKey="at" hide />
                  <YAxis domain={[0, 100]} />
                  <Tooltip />
                  <Legend />
                  <Line type="monotone" dataKey="score" name={t("risk.score")} stroke="#c62828" dot={false} />
                  <Line type="monotone" dataKey="confidence" name={t("risk.confidence")} stroke="#0369a1" strokeDasharray="5 4" dot={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}
