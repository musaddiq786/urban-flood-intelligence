import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useAuth } from "../auth/AuthContext";
import Age from "../components/ui/Age";
import Pagination from "../components/ui/Pagination";
import { Button, Card, CardTitle, Empty, ErrorBox, Loading, Pill } from "../components/ui/kit";
import { useOfflineHealth, useSources, useSpoolRecords } from "../hooks/queries";
import { formatDateTime, formatNumber } from "../lib/format";
import { post } from "../services/api";
import type { SourceStatus, SpoolState } from "../types/api";

const STATUS_CLASS: Record<SourceStatus, string> = {
  OK: "bg-green-100 text-green-900 dark:bg-green-900 dark:text-green-100",
  STALE: "bg-yellow-100 text-yellow-900 dark:bg-yellow-900 dark:text-yellow-100",
  ERROR: "bg-red-100 text-red-900 dark:bg-red-900 dark:text-red-100",
  NO_DATA: "bg-slate-200 text-slate-800 dark:bg-slate-700 dark:text-slate-100",
};
const STATUS_SHAPE: Record<SourceStatus, string> = { OK: "✓", STALE: "⏱", ERROR: "✕", NO_DATA: "○" };
const STATES: SpoolState[] = ["PENDING", "FAILED", "DEAD", "PROCESSED"];

export default function SourcesPage() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const { can } = useAuth();
  const qc = useQueryClient();
  const sources = useSources();
  const health = useOfflineHealth();
  const [state, setState] = useState<SpoolState | "">("FAILED");
  const [page, setPage] = useState(1);
  const records = useSpoolRecords(state || undefined, page);
  const retry = useMutation({
    mutationFn: (id: string) => post(`/offline/records/${id}/retry`),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["sources"] }),
  });

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold">{t("sources.title")}</h1>

      <Card>
        <CardTitle>{t("sources.dataSources")}</CardTitle>
        {sources.isPending && <Loading />}
        {sources.isError && <ErrorBox error={sources.error} onRetry={() => void sources.refetch()} />}
        {sources.data && sources.data.data.length === 0 && <Empty>{t("sources.none")}</Empty>}
        {sources.data && sources.data.data.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-slate-200 text-left text-slate-500 dark:border-slate-700">
                  <th className="py-1 pr-2">{t("sources.source")}</th>
                  <th className="pr-2">{t("sources.category")}</th>
                  <th className="pr-2">{t("sources.status")}</th>
                  <th className="pr-2">{t("sources.freshness")}</th>
                  <th className="pr-2">{t("sources.errors")}</th>
                  <th>{t("sources.lastError")}</th>
                </tr>
              </thead>
              <tbody>
                {sources.data.data.map((s) => (
                  <tr key={s.id} className="border-b border-slate-100 align-top dark:border-slate-700">
                    <td className="py-1.5 pr-2">
                      <span className="font-medium">{s.name}</span>
                      {s.is_synthetic && <Pill className="ml-2 bg-amber-100 text-amber-900">{t("sources.synthetic")}</Pill>}
                    </td>
                    <td className="pr-2">{t(`dataCategory.${s.category}`, { defaultValue: s.category })}</td>
                    <td className="pr-2">
                      <Pill className={STATUS_CLASS[s.status]}>
                        <span aria-hidden="true" className="mr-1">
                          {STATUS_SHAPE[s.status]}
                        </span>
                        {t(`sources.statusValue.${s.status}`)}
                      </Pill>
                    </td>
                    <td className="pr-2">
                      <Age seconds={s.freshness_seconds} />
                    </td>
                    <td className="pr-2">{formatNumber(s.error_count, lang)}</td>
                    <td className="max-w-xs break-words text-xs text-slate-500">
                      {s.last_error ? `${formatDateTime(s.last_error_at, lang)}: ${s.last_error}` : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Card>
        <CardTitle>{t("sources.offlineBuffer")}</CardTitle>
        <p className="mb-3 text-sm text-slate-600 dark:text-slate-300">{t("sources.offlineHelp")}</p>
        {health.isPending && <Loading />}
        {health.isError && <ErrorBox error={health.error} />}
        {health.data && (
          <>
            <dl className="grid grid-cols-2 gap-3 md:grid-cols-5">
              {STATES.map((st) => (
                <div key={st}>
                  <dt className="text-xs text-slate-500">{t(`spool.state.${st}`)}</dt>
                  <dd className="text-xl font-semibold" data-testid={`spool-${st}`}>
                    {formatNumber(health.data.data.counts[st], lang)}
                  </dd>
                </div>
              ))}
              <div>
                <dt className="text-xs text-slate-500">{t("sources.oldestPending")}</dt>
                <dd className="text-xl font-semibold">
                  <Age seconds={health.data.data.oldest_pending_age_seconds} />
                </dd>
              </div>
            </dl>

            <div className="mt-4 flex items-center gap-2 text-sm">
              <label>
                {t("sources.showRecords")}{" "}
                <select
                  className="rounded border border-slate-300 bg-white px-2 py-1 dark:border-slate-600 dark:bg-slate-800"
                  value={state}
                  onChange={(e) => {
                    setState(e.target.value as SpoolState | "");
                    setPage(1);
                  }}
                >
                  <option value="">{t("common.all")}</option>
                  {STATES.map((st) => (
                    <option key={st} value={st}>
                      {t(`spool.state.${st}`)}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            {retry.isError && <ErrorBox error={retry.error} />}
            {records.isPending && <Loading />}
            {records.isError && <ErrorBox error={records.error} />}
            {records.data && records.data.data.length === 0 && <Empty>{t("sources.noRecords")}</Empty>}
            {records.data && records.data.data.length > 0 && (
              <div className="mt-2 overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-slate-200 text-left text-slate-500 dark:border-slate-700">
                      <th className="py-1 pr-2">{t("sources.received")}</th>
                      <th className="pr-2">{t("sources.category")}</th>
                      <th className="pr-2">{t("sources.status")}</th>
                      <th className="pr-2">{t("sources.attempts")}</th>
                      <th className="pr-2">{t("sources.failure")}</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {records.data.data.map((r) => (
                      <tr key={r.event_id} className="border-b border-slate-100 align-top dark:border-slate-700">
                        <td className="py-1.5 pr-2">{formatDateTime(r.received_at, lang)}</td>
                        <td className="pr-2">{t(`dataCategory.${r.category}`, { defaultValue: r.category })}</td>
                        <td className="pr-2">{t(`spool.state.${r.state}`)}</td>
                        <td className="pr-2">{formatNumber(r.attempts, lang)}</td>
                        <td className="max-w-xs break-words pr-2 text-xs text-slate-500">
                          {r.failure_class ? `${r.failure_class}${r.last_error ? `: ${r.last_error}` : ""}` : "—"}
                        </td>
                        <td>
                          {can("OPERATOR") && (r.state === "FAILED" || r.state === "DEAD") && (
                            <Button
                              variant="secondary"
                              disabled={retry.isPending}
                              onClick={() => retry.mutate(r.event_id)}
                            >
                              {t("sources.retry")}
                            </Button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {records.data?.meta && <Pagination meta={records.data.meta} onPage={setPage} />}
          </>
        )}
      </Card>
    </div>
  );
}
