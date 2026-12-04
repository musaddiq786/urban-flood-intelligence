import { useTranslation } from "react-i18next";
import { ageParts, formatNumber } from "../../lib/format";

/** "5 min", "2 h" ... in the current language; "—" when unknown. */
export default function Age({ seconds }: { seconds: number | null | undefined }) {
  const { t, i18n } = useTranslation();
  const p = ageParts(seconds);
  return <>{p ? t(`age.${p.unit}`, { count: formatNumber(p.value, i18n.language) }) : "—"}</>;
}
