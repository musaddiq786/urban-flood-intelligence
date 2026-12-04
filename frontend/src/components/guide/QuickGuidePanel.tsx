import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { Button } from "../ui/kit";

const KEY = "ufi.guide.hidden";

/** Short "how to read this page" box on the Overview. Can be hidden; the full guide stays in the menu. */
export default function QuickGuidePanel() {
  const { t } = useTranslation();
  const [hidden, setHidden] = useState(() => localStorage.getItem(KEY) === "1");

  const set = (value: boolean) => {
    if (value) localStorage.setItem(KEY, "1");
    else localStorage.removeItem(KEY);
    setHidden(value);
  };

  if (hidden) {
    return (
      <Button variant="ghost" onClick={() => set(false)}>
        ? {t("guide.show")}
      </Button>
    );
  }
  return (
    <aside
      aria-label={t("guide.title")}
      className="rounded-lg border border-sky-300 bg-sky-50 p-4 text-sm text-sky-950 dark:border-sky-700 dark:bg-sky-950 dark:text-sky-50"
    >
      <h2 className="font-semibold">{t("guide.title")}</h2>
      <p className="mt-1">{t("guide.short")}</p>
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <Link className="font-medium underline" to="/guide">
          {t("guide.openFull")}
        </Link>
        <Button variant="secondary" onClick={() => set(true)}>
          {t("guide.gotIt")}
        </Button>
      </div>
    </aside>
  );
}
