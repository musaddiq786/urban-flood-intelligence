/** Client-side checks that mirror the backend rules, so mistakes are caught before saving. */
export const FACTORS = ["rainfall", "water_level", "elevation", "drainage", "historical", "complaints"] as const;
export type Factor = (typeof FACTORS)[number];
export type Weights = Record<Factor, number>;

export function weightsTotal(w: Record<string, number>): number {
  return FACTORS.reduce((sum, f) => sum + (Number.isFinite(w[f]) ? w[f] : 0), 0);
}

export type WeightError = "negative" | "notNumber" | "total";

export function validateWeights(w: Record<string, number>): { ok: boolean; total: number; errors: WeightError[] } {
  const errors: WeightError[] = [];
  const total = weightsTotal(w);
  if (FACTORS.some((f) => typeof w[f] !== "number" || Number.isNaN(w[f]))) errors.push("notNumber");
  if (FACTORS.some((f) => w[f] < 0)) errors.push("negative");
  if (Math.abs(total - 100) > 0.01) errors.push("total");
  return { ok: errors.length === 0, total, errors };
}

/** Scale weights proportionally so they total 100 (rounded to 1 decimal, remainder on the largest). */
export function normalizeWeights(w: Weights): Weights {
  const total = weightsTotal(w);
  if (total <= 0) return w;
  const out = { ...w };
  for (const f of FACTORS) out[f] = Math.round(((w[f] * 100) / total) * 10) / 10;
  const diff = Math.round((100 - weightsTotal(out)) * 10) / 10;
  if (diff !== 0) {
    const largest = FACTORS.reduce((a, b) => (out[b] > out[a] ? b : a));
    out[largest] = Math.round((out[largest] + diff) * 10) / 10;
  }
  return out;
}

export interface ThresholdForm {
  low_max: number;
  moderate_max: number;
  high_max: number;
  alert_min_category: string;
  alert_delta: number;
  low_confidence_threshold: number;
}

export type ThresholdError = "order" | "alertDelta" | "lowConfidence" | "alertCategory";

export function validateThresholds(t: ThresholdForm): ThresholdError[] {
  const errors: ThresholdError[] = [];
  const nums = [t.low_max, t.moderate_max, t.high_max];
  if (nums.some((n) => !Number.isFinite(n)) || !(0 <= t.low_max && t.low_max < t.moderate_max && t.moderate_max < t.high_max && t.high_max < 100)) {
    errors.push("order");
  }
  if (!Number.isFinite(t.alert_delta) || t.alert_delta < 0) errors.push("alertDelta");
  if (!Number.isFinite(t.low_confidence_threshold) || t.low_confidence_threshold < 0 || t.low_confidence_threshold > 100) {
    errors.push("lowConfidence");
  }
  if (!["LOW", "MODERATE", "HIGH", "CRITICAL"].includes(t.alert_min_category)) errors.push("alertCategory");
  return errors;
}
