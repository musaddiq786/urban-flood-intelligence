import { describe, expect, it } from "vitest";
import { ageParts, formatNumber } from "../lib/format";
import { backoffDelay, SseParser } from "../lib/sse";
import { normalizeWeights, validateThresholds, validateWeights, weightsTotal, type Weights } from "../lib/validation";
import { scoreBins } from "../lib/stats";

const W: Weights = { rainfall: 30, water_level: 20, elevation: 15, drainage: 15, historical: 15, complaints: 5 };

describe("weight validation", () => {
  it("accepts the default weights", () => {
    expect(validateWeights(W)).toEqual({ ok: true, total: 100, errors: [] });
  });
  it("rejects a total other than 100", () => {
    const r = validateWeights({ ...W, rainfall: 31 });
    expect(r.ok).toBe(false);
    expect(r.errors).toContain("total");
    expect(r.total).toBe(101);
  });
  it("rejects negative and missing numbers", () => {
    expect(validateWeights({ ...W, rainfall: -5, complaints: 40 }).errors).toContain("negative");
    expect(validateWeights({ ...W, rainfall: NaN }).errors).toContain("notNumber");
  });
  it("tolerates tiny floating point error", () => {
    expect(validateWeights({ ...W, rainfall: 29.999, complaints: 5.001 }).ok).toBe(true);
  });
  it("normalizes to exactly 100", () => {
    const n = normalizeWeights({ rainfall: 1, water_level: 1, elevation: 1, drainage: 1, historical: 1, complaints: 1 });
    expect(weightsTotal(n)).toBeCloseTo(100, 5);
    expect(validateWeights(n).ok).toBe(true);
    expect(normalizeWeights({ ...W, rainfall: 60 })).toSatisfy((w: Weights) => Math.abs(weightsTotal(w) - 100) < 0.01);
  });
  it("leaves all-zero weights alone instead of dividing by zero", () => {
    const zero = Object.fromEntries(Object.keys(W).map((k) => [k, 0])) as Weights;
    expect(normalizeWeights(zero)).toEqual(zero);
  });
});

describe("threshold validation", () => {
  const ok = { low_max: 24, moderate_max: 49, high_max: 74, alert_min_category: "HIGH", alert_delta: 15, low_confidence_threshold: 50 };
  it("accepts defaults", () => expect(validateThresholds(ok)).toEqual([]));
  it("requires increasing limits below 100", () => {
    expect(validateThresholds({ ...ok, moderate_max: 24 })).toContain("order");
    expect(validateThresholds({ ...ok, high_max: 100 })).toContain("order");
    expect(validateThresholds({ ...ok, low_max: -1 })).toContain("order");
  });
  it("checks alert delta, confidence and category", () => {
    expect(validateThresholds({ ...ok, alert_delta: -1 })).toContain("alertDelta");
    expect(validateThresholds({ ...ok, low_confidence_threshold: 101 })).toContain("lowConfidence");
    expect(validateThresholds({ ...ok, alert_min_category: "SEVERE" })).toContain("alertCategory");
  });
  it("zero alert delta (disabled) is valid", () => expect(validateThresholds({ ...ok, alert_delta: 0 })).toEqual([]));
});

describe("SSE parser", () => {
  it("parses complete messages", () => {
    const p = new SseParser();
    const out = p.push('id: 3\nevent: risk_update\ndata: {"a":1}\n\n');
    expect(out).toEqual([{ id: "3", event: "risk_update", data: '{"a":1}' }]);
  });
  it("handles messages split across chunks and CRLF", () => {
    const p = new SseParser();
    expect(p.push("id: 1\r\nevent: al")).toEqual([]);
    expect(p.push("ert\r\ndata: x\r\n\r\nid: 2\nevent: heart")).toEqual([{ id: "1", event: "alert", data: "x" }]);
    expect(p.push("beat\ndata: {}\n\n")).toEqual([{ id: "2", event: "heartbeat", data: "{}" }]);
  });
  it("ignores comments and joins multi-line data", () => {
    const out = new SseParser().push(": keep-alive\n\nevent: m\ndata: a\ndata: b\n\n");
    expect(out).toEqual([{ id: undefined, event: "m", data: "a\nb" }]);
  });
});

describe("reconnect backoff", () => {
  it("doubles from 1 s and caps at 30 s", () => {
    const full = (n: number) => backoffDelay(n, () => 1);
    expect([0, 1, 2, 3, 4, 5, 6, 10].map(full)).toEqual([1000, 2000, 4000, 8000, 16000, 30000, 30000, 30000]);
  });
  it("jitter keeps 75-100% of the delay", () => {
    expect(backoffDelay(2, () => 0)).toBe(3000);
  });
});

describe("formatting", () => {
  it("ageParts picks a readable unit", () => {
    expect(ageParts(null)).toBeNull();
    expect(ageParts(30)).toEqual({ value: 30, unit: "s" });
    expect(ageParts(300)).toEqual({ value: 5, unit: "m" });
    expect(ageParts(7200)).toEqual({ value: 2, unit: "h" });
    expect(ageParts(3 * 86400)).toEqual({ value: 3, unit: "d" });
  });
  it("formatNumber shows a dash for missing values", () => {
    expect(formatNumber(null, "en")).toBe("—");
    expect(formatNumber(1234.5, "en", 1)).toBe("1,234.5");
  });
});

describe("score histogram", () => {
  it("bins scores in tens and ignores missing scores", () => {
    const bins = scoreBins([{ score: 0 }, { score: 9.9 }, { score: 10 }, { score: 55 }, { score: 100 }, { score: null }]);
    expect(bins.map((b) => b.count)).toEqual([2, 1, 0, 0, 0, 1, 0, 0, 0, 1]);
    expect(bins[9].range).toBe("90–100");
  });
});
