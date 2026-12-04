import { useTranslation } from "react-i18next";
import { ageParts } from "../../lib/format";

/** "5 min", "2 h" ... in the current language; "—" when unknown. */
export default function Age({ seconds }: { seconds: number | null | undefined }) {
  const { t } = useTranslation();
  const p = ageParts(seconds);
  return <>{p ? t(`age.${p.unit}`, { count: p.value }) : "—"}</>;
}
