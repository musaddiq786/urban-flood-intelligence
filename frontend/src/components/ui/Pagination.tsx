import { useTranslation } from "react-i18next";
import type { PageMeta } from "../../types/api";
import { Button } from "./kit";

export default function Pagination({ meta, onPage }: { meta: PageMeta; onPage: (page: number) => void }) {
  const { t } = useTranslation();
  if (meta.total_pages <= 1) return null;
  return (
    <nav aria-label={t("common.pagination")} className="mt-3 flex items-center justify-between text-sm">
      <span>{t("common.pageOf", { page: meta.page, total: meta.total_pages })}</span>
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
