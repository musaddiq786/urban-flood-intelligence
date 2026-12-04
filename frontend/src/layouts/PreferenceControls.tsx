import { useTranslation } from "react-i18next";
import { LANGUAGES, setLanguage, type Language } from "../i18n";
import { useTheme, type ThemeChoice } from "../theme/ThemeContext";

const selectClass =
  "rounded border border-slate-300 bg-white px-2 py-1 text-sm text-slate-900 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100";

/** Language and theme pickers, used in the shell header and on the login page. */
export default function PreferenceControls() {
  const { t, i18n } = useTranslation();
  const { choice, setChoice } = useTheme();
  return (
    <div className="flex items-center gap-2">
      <label className="flex items-center gap-1 text-sm">
        <span className="sr-only sm:not-sr-only">{t("language.label")}</span>
        <select
          aria-label={t("language.label")}
          className={selectClass}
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
      <label className="flex items-center gap-1 text-sm">
        <span className="sr-only sm:not-sr-only">{t("theme.label")}</span>
        <select
          aria-label={t("theme.label")}
          className={selectClass}
          value={choice}
          onChange={(e) => setChoice(e.target.value as ThemeChoice)}
        >
          {(["system", "light", "dark"] as const).map((c) => (
            <option key={c} value={c}>
              {t(`theme.${c}`)}
            </option>
          ))}
        </select>
      </label>
    </div>
  );
}
