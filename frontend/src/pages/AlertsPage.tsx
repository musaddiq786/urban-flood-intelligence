import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import ConfirmDialog from "../components/ui/ConfirmDialog";
import Pagination from "../components/ui/Pagination";
import { Button, Card, CardTitle, CategoryBadge, Empty, ErrorBox, Loading, LowConfidenceBadge, Pill } from "../components/ui/kit";
import { useAlert, useAlerts } from "../hooks/queries";
import { formatDateTime, formatNumber } from "../lib/format";
import { patch } from "../services/api";
import type { AlertItem, AlertStatus } from "../types/api";

const STATUS_CLASS: Record<AlertStatus, string> = {
  ACTIVE: "bg-red-100 text-red-900 dark:bg-red-900 dark:text-red-100",
  ACKNOWLEDGED: "bg-blue-100 text-blue-900 dark:bg-blue-900 dark:text-blue-100",
  RESOLVED: "bg-slate-200 text-slate-800 dark:bg-slate-700 dark:text-slate-100",
};
const STATUS_SHAPE: Record<AlertStatus, string> = { ACTIVE: "!", ACKNOWLEDGED: "◔", RESOLVED: "✓" };

export function StatusPill({ status }: { status: AlertStatus }) {
  const { t } = useTranslation();
  return (
    <Pill className={STATUS_CLASS[status]}>
      <span aria-hidden="true" className="mr-1">
        {STATUS_SHAPE[status]}
      </span>
      {t(`alertStatus.${status}`)}
    </Pill>
  );
}

function AlertDetail({ id }: { id: number }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const { can } = useAuth();
  const qc = useQueryClient();
  const q = useAlert(id);
  const [note, setNote] = useState("");
  const [confirmResolve, setConfirmResolve] = useState(false);

  const update = useMutation({
    mutationFn: (body: { status?: string; note?: string }) => patch<AlertItem>(`/alerts/${id}`, body),
    onSuccess: () => {
      setNote("");
      setConfirmResolve(false);
      void qc.invalidateQueries({ queryKey: ["alerts"] });
      void qc.invalidateQueries({ queryKey: ["summary"] });
    },
    onError: () => setConfirmResolve(false),
  });

  if (q.isPending) return <Loading />;
  if (q.isError) return <ErrorBox error={q.error} onRetry={() => void q.refetch()} />;
  const a = q.data.data;
  const canAct = can("OPERATOR");

  return (
    <Card aria-live="polite">
      <CardTitle>{t("alerts.detail", { id: a.id })}</CardTitle>
      <div className="flex flex-wrap items-center gap-2">
        <CategoryBadge category={a.severity} />
        <StatusPill status={a.status} />
        {a.low_confidence && <LowConfidenceBadge />}
        {a.condition_eased && a.status !== "RESOLVED" && (
          <Pill className="bg-teal-100 text-teal-900 dark:bg-teal-900 dark:text-teal-100">↘ {t("alerts.eased")}</Pill>
        )}
      </div>
      <p className="mt-2 text-sm">{a.trigger_reason}</p>
      {a.condition_eased && a.status !== "RESOLVED" && <p className="mt-1 text-xs text-slate-500">{t("alerts.easedHelp")}</p>}
      <p className="mt-2 text-sm">
        <Link className="text-sky-700 underline dark:text-sky-300" to={`/map?cell=${a.h3_index}`}>
          {t("alerts.viewOnMap")}
        </Link>
      </p>

      {update.isError && (
        <div className="mt-3">
          <ErrorBox error={update.error} />
        </div>
      )}

      {canAct && a.status !== "RESOLVED" && (
        <div className="mt-3 flex gap-2">
          {a.status === "ACTIVE" && (
            <Button disabled={update.isPending} onClick={() => update.mutate({ status: "ACKNOWLEDGED", note: note.trim() || undefined })}>
              {t("alerts.acknowledge")}
            </Button>
          )}
          {a.status === "ACKNOWLEDGED" && (
            <Button variant="danger" disabled={update.isPending} onClick={() => setConfirmResolve(true)}>
              {t("alerts.resolve")}
            </Button>
          )}
        </div>
      )}

      {canAct && (
        <form
          className="mt-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (note.trim()) update.mutate({ note: note.trim() });
          }}
        >
          <label className="block text-sm">
            {t("alerts.note")}
            <textarea
              className="mt-1 w-full rounded border border-slate-300 bg-white p-2 text-slate-900 dark:border-slate-600 dark:bg-slate-900 dark:text-slate-100"
              rows={3}
              maxLength={2000}
              value={note}
              onChange={(e) => setNote(e.target.value)}
            />
          </label>
          <Button type="submit" variant="secondary" className="mt-2" disabled={!note.trim() || update.isPending}>
            {t("alerts.addNote")}
          </Button>
        </form>
      )}

      <h3 className="mt-5 text-sm font-semibold">{t("alerts.history")}</h3>
      <ol className="mt-2 space-y-2 border-l-2 border-slate-200 pl-3 text-sm dark:border-slate-600">
        {a.history?.map((h) => (
          <li key={h.id}>
            <div className="text-xs text-slate-500">{formatDateTime(h.at, lang)}</div>
            <div>
              {h.from_status === h.to_status
                ? t("alerts.noteAdded")
                : `${h.from_status ? t(`alertStatus.${h.from_status}`) : t("alerts.created")} → ${t(`alertStatus.${h.to_status}`)}`}
            </div>
            {h.note && <div className="mt-0.5 whitespace-pre-wrap rounded bg-slate-100 p-1.5 dark:bg-slate-700">{h.note}</div>}
          </li>
        ))}
      </ol>

      <ConfirmDialog
        open={confirmResolve}
        danger
        busy={update.isPending}
        title={t("alerts.resolveTitle")}
        confirmLabel={t("alerts.resolve")}
        onCancel={() => setConfirmResolve(false)}
        onConfirm={() => update.mutate({ status: "RESOLVED", note: note.trim() || undefined })}
      >
        {t("alerts.resolveBody")}
      </ConfirmDialog>
    </Card>
  );
}

export default function AlertsPage() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const [params, setParams] = useSearchParams();
  const selected = params.get("alert") ? Number(params.get("alert")) : null;
  const [view, setView] = useState<"open" | AlertStatus | "all">("open");
  const [severity, setSeverity] = useState("");
  const [lowOnly, setLowOnly] = useState(false);
  const [page, setPage] = useState(1);

  const alerts = useAlerts({
    page,
    page_size: 15,
    open_only: view === "open" ? true : undefined,
    status: view === "open" || view === "all" ? undefined : view,
    severity: severity || undefined,
    low_confidence: lowOnly ? true : undefined,
  });

  const select = (id: number) => setParams({ alert: String(id) }, { replace: true });
  const sel = "rounded border border-slate-300 bg-white px-2 py-1 text-sm dark:border-slate-600 dark:bg-slate-800";

  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-semibold">{t("alerts.title")}</h1>
      <p className="text-sm text-slate-600 dark:text-slate-300">{t("alerts.intro")}</p>

      <div className="flex flex-wrap items-center gap-3 text-sm">
        <label>
          {t("alerts.filterStatus")}{" "}
          <select
            className={sel}
            value={view}
            onChange={(e) => {
              setView(e.target.value as typeof view);
              setPage(1);
            }}
          >
            <option value="open">{t("alerts.open")}</option>
            <option value="ACTIVE">{t("alertStatus.ACTIVE")}</option>
            <option value="ACKNOWLEDGED">{t("alertStatus.ACKNOWLEDGED")}</option>
            <option value="RESOLVED">{t("alertStatus.RESOLVED")}</option>
            <option value="all">{t("common.all")}</option>
          </select>
        </label>
        <label>
          {t("alerts.filterSeverity")}{" "}
          <select
            className={sel}
            value={severity}
            onChange={(e) => {
              setSeverity(e.target.value);
              setPage(1);
            }}
          >
            <option value="">{t("common.all")}</option>
            {(["MODERATE", "HIGH", "CRITICAL", "LOW"] as const).map((c) => (
              <option key={c} value={c}>
                {t(`category.${c}`)}
              </option>
            ))}
          </select>
        </label>
        <label className="flex items-center gap-1.5">
          <input
            type="checkbox"
            checked={lowOnly}
            onChange={(e) => {
              setLowOnly(e.target.checked);
              setPage(1);
            }}
          />
          {t("map.lowConfidenceOnly")}
        </label>
      </div>

      <div className="grid gap-4 lg:grid-cols-[1fr_24rem]">
        <Card>
          {alerts.isPending && <Loading />}
          {alerts.isError && <ErrorBox error={alerts.error} onRetry={() => void alerts.refetch()} />}
          {alerts.data && alerts.data.data.length === 0 && <Empty>{t("alerts.none")}</Empty>}
          {alerts.data && alerts.data.data.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-slate-200 text-left text-slate-500 dark:border-slate-700">
                    <th className="py-1 pr-2">#</th>
                    <th className="pr-2">{t("alerts.severity")}</th>
                    <th className="pr-2">{t("risk.score")}</th>
                    <th className="pr-2">{t("risk.confidence")}</th>
                    <th className="pr-2">{t("sources.status")}</th>
                    <th>{t("alerts.created")}</th>
                  </tr>
                </thead>
                <tbody>
                  {alerts.data.data.map((a) => (
                    <tr
                      key={a.id}
                      className={`border-b border-slate-100 dark:border-slate-700 ${a.id === selected ? "bg-sky-50 dark:bg-slate-700" : ""}`}
                    >
                      <td className="py-1.5 pr-2">
                        <button
                          type="button"
                          className="font-medium text-sky-700 underline dark:text-sky-300"
                          onClick={() => select(a.id)}
                          aria-label={t("alerts.openDetail", { id: a.id })}
                        >
                          {a.id}
                        </button>
                      </td>
                      <td className="pr-2">
                        <CategoryBadge category={a.severity} />
                      </td>
                      <td className="pr-2">{formatNumber(a.score, lang)}</td>
                      <td className="pr-2">
                        {formatNumber(a.confidence, lang)}% {a.low_confidence && <LowConfidenceBadge />}
                      </td>
                      <td className="pr-2">
                        <StatusPill status={a.status} />
                        {a.condition_eased && a.status !== "RESOLVED" && <span className="ml-1 text-xs">↘ {t("alerts.eased")}</span>}
                      </td>
                      <td>{formatDateTime(a.created_at, lang)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {alerts.data?.meta && <Pagination meta={alerts.data.meta} onPage={setPage} />}
        </Card>
        <aside>{selected ? <AlertDetail key={selected} id={selected} /> : <Card><p className="text-sm">{t("alerts.selectHint")}</p></Card>}</aside>
      </div>
    </div>
  );
}
