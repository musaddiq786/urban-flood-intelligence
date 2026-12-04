/** Locale-aware formatting. Marathi uses the `mr-IN` locale (Devanagari digits stay Latin by default). */
const locale = (lang: string) => (lang === "mr" ? "mr-IN" : "en-IN");

export function formatDateTime(iso: string | null | undefined, lang: string): string {
  if (!iso) return "—";
  return new Intl.DateTimeFormat(locale(lang), { dateStyle: "medium", timeStyle: "short" }).format(new Date(iso));
}

export function formatNumber(n: number | null | undefined, lang: string, digits = 0): string {
  if (n === null || n === undefined || Number.isNaN(n)) return "—";
  return new Intl.NumberFormat(locale(lang), { maximumFractionDigits: digits, minimumFractionDigits: digits }).format(n);
}

/** "5 min", "2 h", "3 d" style age, language-neutral units come from the translation files. */
export function ageParts(seconds: number | null | undefined): { value: number; unit: "s" | "m" | "h" | "d" } | null {
  if (seconds === null || seconds === undefined) return null;
  if (seconds < 60) return { value: Math.round(seconds), unit: "s" };
  if (seconds < 3600) return { value: Math.round(seconds / 60), unit: "m" };
  if (seconds < 86400) return { value: Math.round(seconds / 3600), unit: "h" };
  return { value: Math.round(seconds / 86400), unit: "d" };
}
