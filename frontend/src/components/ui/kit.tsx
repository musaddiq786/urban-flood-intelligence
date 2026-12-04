import type { ButtonHTMLAttributes, HTMLAttributes, ReactNode } from "react";
import { useTranslation } from "react-i18next";
import type { Category } from "../../types/api";

export const cn = (...parts: (string | false | null | undefined)[]) => parts.filter(Boolean).join(" ");

/* ------------------------------ Button ------------------------------ */
type Variant = "primary" | "secondary" | "danger" | "ghost";
const VARIANTS: Record<Variant, string> = {
  primary: "bg-sky-700 text-white hover:bg-sky-800 disabled:bg-sky-400",
  secondary: "border border-slate-300 bg-white text-slate-900 hover:bg-slate-100 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100 dark:hover:bg-slate-700",
  danger: "bg-red-700 text-white hover:bg-red-800 disabled:bg-red-400",
  ghost: "text-slate-700 hover:bg-slate-200 dark:text-slate-200 dark:hover:bg-slate-700",
};

export function Button({
  variant = "primary",
  className,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant }) {
  return (
    <button
      type="button"
      className={cn(
        "inline-flex items-center justify-center gap-2 rounded px-3 py-1.5 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sky-600 disabled:cursor-not-allowed disabled:opacity-70",
        VARIANTS[variant],
        className,
      )}
      {...props}
    />
  );
}

/* ------------------------------- Card ------------------------------- */
export function Card({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn("rounded-lg border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-700 dark:bg-slate-800", className)}
      {...props}
    />
  );
}

export function CardTitle({ children }: { children: ReactNode }) {
  return <h2 className="mb-2 text-sm font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">{children}</h2>;
}

/* ------------------------- Category / badges ------------------------ */
/** Colours are never the only signal: every category also has a text label and a distinct shape. */
export const CATEGORY_COLOR: Record<Category, string> = {
  LOW: "#2e7d32",
  MODERATE: "#f9a825",
  HIGH: "#ef6c00",
  CRITICAL: "#c62828",
  NO_DATA: "#757575",
};
export const CATEGORY_SHAPE: Record<Category, string> = {
  LOW: "●",
  MODERATE: "▲",
  HIGH: "◆",
  CRITICAL: "■",
  NO_DATA: "○",
};
export const CATEGORIES: Category[] = ["LOW", "MODERATE", "HIGH", "CRITICAL", "NO_DATA"];

const CATEGORY_CLASS: Record<Category, string> = {
  LOW: "bg-green-100 text-green-900 dark:bg-green-900 dark:text-green-100",
  MODERATE: "bg-yellow-100 text-yellow-900 dark:bg-yellow-900 dark:text-yellow-100",
  HIGH: "bg-orange-100 text-orange-900 dark:bg-orange-900 dark:text-orange-100",
  CRITICAL: "bg-red-100 text-red-900 dark:bg-red-900 dark:text-red-100",
  NO_DATA: "bg-slate-200 text-slate-800 dark:bg-slate-700 dark:text-slate-100",
};

export function CategoryBadge({ category }: { category: Category }) {
  const { t } = useTranslation();
  return (
    <span className={cn("inline-flex items-center gap-1 rounded px-2 py-0.5 text-xs font-semibold", CATEGORY_CLASS[category])}>
      <span aria-hidden="true">{CATEGORY_SHAPE[category]}</span>
      {t(`category.${category}`)}
    </span>
  );
}

export function LowConfidenceBadge() {
  const { t } = useTranslation();
  return (
    <span
      title={t("risk.lowConfidenceHelp")}
      className="inline-flex items-center gap-1 rounded border border-dashed border-amber-600 bg-amber-50 px-2 py-0.5 text-xs font-semibold text-amber-900 dark:bg-amber-950 dark:text-amber-100"
    >
      <span aria-hidden="true">⚠</span>
      {t("risk.lowConfidence")}
    </span>
  );
}

export function Pill({ className, ...props }: HTMLAttributes<HTMLSpanElement>) {
  return <span className={cn("inline-flex items-center rounded px-2 py-0.5 text-xs font-semibold", className)} {...props} />;
}

/* ------------------------------ States ------------------------------ */
export function Loading() {
  const { t } = useTranslation();
  return (
    <p role="status" className="p-4 text-sm text-slate-500">
      {t("common.loading")}
    </p>
  );
}

export function ErrorBox({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { t } = useTranslation();
  const message = error instanceof Error ? error.message : String(error);
  return (
    <div role="alert" className="rounded border border-red-300 bg-red-50 p-3 text-sm text-red-900 dark:border-red-800 dark:bg-red-950 dark:text-red-100">
      <p className="font-medium">{t("common.error")}</p>
      <p className="mt-1 break-words">{message}</p>
      {onRetry && (
        <Button variant="secondary" className="mt-2" onClick={onRetry}>
          {t("common.retry")}
        </Button>
      )}
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="p-4 text-center text-sm text-slate-500">{children}</p>;
}
