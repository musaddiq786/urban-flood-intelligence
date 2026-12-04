import { useTranslation } from "react-i18next";
import { formatNumber } from "../../lib/format";
import type { PageMeta } from "../../types/api";
import { Button } from "./kit";

export default function Pagination({ meta, onPage }: { meta: PageMeta; onPage: (page: number) => void }) {
  const { t, i18n } = useTranslation();
  if (meta.total_pages <= 1) return null;
  return (
    <nav aria-label={t("common.pagination")} className="mt-3 flex items-center justify-between text-sm">
      <span>{t("common.pageOf", { page: formatNumber(meta.page, i18n.language), total: formatNumber(meta.total_pages, i18n.language) })}</span>
      <span className="flex gap-2">
        <Button variant="secondary" disabled={meta.page <= 1} onClick={() => onPage(meta.page - 1)}>
          {t("common.previous")}
        </Button>
        <Button variant="secondary" disabled={meta.page >= meta.total_pages} onClick={() => onPage(meta.page + 1)}>
          {t("common.next")}
        </Button>
      </span>
    </nav>
  );
}
