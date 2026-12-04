import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { CATEGORIES, CATEGORY_COLOR, CATEGORY_SHAPE, Card, CategoryBadge, LowConfidenceBadge } from "../components/ui/kit";

const PAGES = [
  ["overview", "/"],
  ["map", "/map"],
  ["alerts", "/alerts"],
  ["analytics", "/analytics"],
  ["model", "/model"],
  ["sources", "/sources"],
] as const;

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <Card>
      <h2 className="text-lg font-semibold">{title}</h2>
      <div className="mt-2 space-y-2 text-sm leading-relaxed">{children}</div>
    </Card>
  );
}

/** Plain-language explanation of the whole tool. No data is fetched here. */
export default function GuidePage() {
  const { t } = useTranslation();
  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <div>
        <h1 className="text-2xl font-semibold">{t("guide.title")}</h1>
        <p className="mt-1 text-slate-600 dark:text-slate-300">{t("guide.intro")}</p>
      </div>

      <Section title={t("guide.what.title")}>
        <p>{t("guide.what.body")}</p>
      </Section>

      <Section title={t("guide.how.title")}>
        <p>{t("guide.how.body")}</p>
      </Section>

      <Section title={t("guide.colours.title")}>
        <p>{t("guide.colours.body")}</p>
        <ul className="space-y-2">
          {CATEGORIES.map((c) => (
            <li key={c} className="flex items-center gap-3">
              <span aria-hidden="true" className="inline-block h-4 w-4 shrink-0 rounded-sm border border-slate-500" style={{ background: CATEGORY_COLOR[c] }} />
              <span aria-hidden="true" className="w-4 text-center">
                {CATEGORY_SHAPE[c]}
              </span>
              <CategoryBadge category={c} />
              <span>{t(`guide.meaning.${c}`)}</span>
            </li>
          ))}
        </ul>
      </Section>

      <Section title={t("guide.confidence.title")}>
        <p>{t("guide.confidence.body")}</p>
        <p>
          <LowConfidenceBadge />
        </p>
      </Section>

      <Section title={t("guide.alerts.title")}>
        <p>{t("guide.alerts.body")}</p>
      </Section>

      <Section title={t("guide.todo.title")}>
        <ol className="list-decimal space-y-1 pl-5">
          {(["step1", "step2", "step3", "step4"] as const).map((s) => (
            <li key={s}>{t(`guide.todo.${s}`)}</li>
          ))}
        </ol>
      </Section>

      <Section title={t("guide.pages.title")}>
        <ul className="space-y-1">
          {PAGES.map(([key, to]) => (
            <li key={key}>
              <Link className="font-medium text-sky-700 underline dark:text-sky-300" to={to}>
                {t(`nav.${key}`)}
              </Link>
              : {t(`guide.pages.${key}`)}
            </li>
          ))}
        </ul>
      </Section>

      <p className="rounded bg-amber-100 p-3 text-sm text-amber-900">{t("guide.synthetic")}</p>
    </div>
  );
}
