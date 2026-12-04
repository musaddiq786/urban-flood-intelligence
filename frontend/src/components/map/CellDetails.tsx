import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { Card, CardTitle, CategoryBadge, ErrorBox, Loading, LowConfidenceBadge, Pill } from "../ui/kit";
import { useGridDetail } from "../../hooks/queries";
import { formatDateTime, formatNumber } from "../../lib/format";
import type { RiskItem } from "../../types/api";
import Age from "../ui/Age";

const STATUS_CLASS = {
  OK: "bg-green-100 text-green-900 dark:bg-green-900 dark:text-green-100",
  STALE: "bg-yellow-100 text-yellow-900 dark:bg-yellow-900 dark:text-yellow-100",
  MISSING: "bg-slate-200 text-slate-800 dark:bg-slate-700 dark:text-slate-100",
} as const;

/** Why this cell has this score: explanation text plus the per-factor breakdown. */
export function RiskBreakdown({ risk }: { risk: RiskItem }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language as "en" | "mr";
  const text = risk.explanation[lang] ?? risk.explanation.en;
  return (
    <div className="space-y-3">
      {risk.low_confidence && (
        <div role="alert" className="rounded border border-amber-500 bg-amber-50 p-2 text-sm text-amber-900 dark:bg-amber-950 dark:text-amber-100">
          <strong>⚠ {t("risk.lowConfidence")}.</strong> {t("risk.lowConfidenceHelp")}
        </div>
      )}
      {text && <p className="text-sm">{text}</p>}
      {risk.factors && risk.factors.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <caption className="sr-only">{t("risk.factors")}</caption>
            <thead>
              <tr className="border-b border-slate-200 text-left text-slate-500 dark:border-slate-700">
                <th className="py-1 pr-2">{t("risk.factor")}</th>
                <th className="pr-2">{t("risk.factorScore")}</th>
                <th className="pr-2">{t("risk.weight")}</th>
                <th className="pr-2">{t("risk.contribution")}</th>
                <th>{t("risk.dataStatus")}</th>
              </tr>
            </thead>
            <tbody>
              {risk.factors.map((f) => (
                <tr key={f.factor} className="border-b border-slate-100 align-top dark:border-slate-700">
                  <td className="py-1 pr-2 font-medium">{t(`factor.${f.factor}`, { defaultValue: f.factor })}</td>
                  <td className="pr-2">{formatNumber(f.factor_score, lang, 0)}</td>
                  <td className="pr-2">{formatNumber(f.weight_effective, lang, 1)}%</td>
                  <td className="pr-2">{formatNumber(f.contribution, lang, 1)}</td>
                  <td>
                    <Pill className={STATUS_CLASS[f.status]}>{t(`risk.status.${f.status}`)}</Pill>
                    {f.age_seconds !== null && (
                      <span className="ml-1 text-slate-500">
                        <Age seconds={f.age_seconds} />
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

export default function CellDetails({ h3 }: { h3: string }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const q = useGridDetail(h3);

  return (
    <Card aria-live="polite">
      <CardTitle>{t("map.cellDetails")}</CardTitle>
      <p className="mb-2 break-all font-mono text-xs text-slate-500">{h3}</p>
      {q.isPending && <Loading />}
      {q.isError && <ErrorBox error={q.error} onRetry={() => void q.refetch()} />}
      {q.data &&
        (() => {
          const d = q.data.data;
          if (!d.risk) return <p className="text-sm">{t("map.notScored")}</p>;
          const r = d.risk;
          return (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center gap-2">
                <CategoryBadge category={r.category} />
                {r.low_confidence && <LowConfidenceBadge />}
              </div>
              <dl className="grid grid-cols-2 gap-2 text-sm">
                <div>
                  <dt className="text-xs text-slate-500">{t("risk.score")}</dt>
                  <dd className="text-xl font-semibold">{r.score === null ? "—" : formatNumber(r.score, lang)}</dd>
                </div>
                <div>
                  <dt className="text-xs text-slate-500">{t("risk.confidence")}</dt>
                  <dd className="text-xl font-semibold">{formatNumber(r.confidence, lang)}%</dd>
                </div>
                <div className="col-span-2 text-xs text-slate-500">
                  {t("risk.calculatedAt")}: {formatDateTime(r.calculated_at, lang)} · {r.model_name} v{r.model_version}
                </div>
              </dl>
              {d.open_alert && (
                <p className="text-sm">
                  <Link className="text-sky-700 underline dark:text-sky-300" to={`/alerts?alert=${d.open_alert.id}`}>
                    {t("map.openAlert", { status: t(`alertStatus.${d.open_alert.status}`) })}
                  </Link>
                  {d.open_alert.condition_eased && <span className="ml-2 text-xs text-slate-500">({t("alerts.eased")})</span>}
                </p>
              )}
              <RiskBreakdown risk={r} />
            </div>
          );
        })()}
    </Card>
  );
}
