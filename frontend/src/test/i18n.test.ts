import { describe, expect, it } from "vitest";
import en from "../i18n/en.json";
import mr from "../i18n/mr.json";

type Tree = { [k: string]: string | Tree };

function flatten(tree: Tree, prefix = ""): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(tree)) {
    const key = prefix ? `${prefix}.${k}` : k;
    if (typeof v === "string") out[key] = v;
    else Object.assign(out, flatten(v, key));
  }
  return out;
}

const EN = flatten(en as Tree);
const MR = flatten(mr as Tree);
const placeholders = (s: string) => [...s.matchAll(/{{\s*(\w+)\s*}}/g)].map((m) => m[1]).sort();

describe("translations", () => {
  it("English and Marathi have exactly the same keys", () => {
    const onlyEn = Object.keys(EN).filter((k) => !(k in MR));
    const onlyMr = Object.keys(MR).filter((k) => !(k in EN));
    expect({ onlyEn, onlyMr }).toEqual({ onlyEn: [], onlyMr: [] });
  });

  it("has no empty strings", () => {
    const empty = [...Object.entries(EN), ...Object.entries(MR)].filter(([, v]) => v.trim() === "").map(([k]) => k);
    expect(empty).toEqual([]);
  });

  it("uses the same {{placeholders}} in both languages", () => {
    const mismatched = Object.keys(EN).filter((k) => JSON.stringify(placeholders(EN[k])) !== JSON.stringify(placeholders(MR[k])));
    expect(mismatched).toEqual([]);
  });

  it("Marathi text is really translated (not a copy of English) except names and units", () => {
    const allowed = new Set(["language.en", "language.mr"]);
    const copied = Object.keys(EN).filter((k) => !allowed.has(k) && EN[k] === MR[k]);
    expect(copied).toEqual([]);
  });

  it("every static t('key') used in the source exists", () => {
    const files = import.meta.glob("../**/*.{ts,tsx}", { query: "?raw", import: "default", eager: true }) as Record<string, string>;
    const missing: string[] = [];
    for (const [file, src] of Object.entries(files)) {
      if (file.includes("/test/") || file.includes(".test.")) continue;
      for (const m of src.matchAll(/\bt\(\s*"([A-Za-z0-9_.]+)"/g)) {
        if (!(m[1] in EN)) missing.push(`${file}: ${m[1]}`);
      }
    }
    expect(missing).toEqual([]);
  });

  it("covers every dynamic key family the UI builds at runtime", () => {
    const families: Record<string, string[]> = {
      category: ["LOW", "MODERATE", "HIGH", "CRITICAL", "NO_DATA"],
      alertStatus: ["ACTIVE", "ACKNOWLEDGED", "RESOLVED"],
      roles: ["VIEWER", "OPERATOR", "ADMIN"],
      factor: ["rainfall", "water_level", "elevation", "drainage", "historical", "complaints"],
      "risk.status": ["OK", "STALE", "MISSING"],
      "sources.statusValue": ["OK", "STALE", "ERROR", "NO_DATA"],
      "spool.state": ["PENDING", "PROCESSED", "FAILED", "DEAD"],
      dataCategory: ["RAINFALL", "WATER_LEVEL", "ELEVATION", "DRAINAGE", "HISTORICAL_FLOOD", "COMPLAINT"],
      age: ["s", "m", "h", "d"],
      nav: ["overview", "map", "alerts", "analytics", "model", "sources", "guide"],
      "shell.stream": ["live", "connecting", "offline"],
      theme: ["system", "light", "dark"],
      language: ["en", "mr"],
      "guide.meaning": ["LOW", "MODERATE", "HIGH", "CRITICAL", "NO_DATA"],
      "guide.todo": ["step1", "step2", "step3", "step4"],
      "guide.pages": ["overview", "map", "alerts", "analytics", "model", "sources"],
      "model.error": ["negative", "notNumber", "total", "order", "alertDelta", "lowConfidence", "alertCategory"],
    };
    const missing = Object.entries(families).flatMap(([prefix, names]) =>
      names.map((n) => `${prefix}.${n}`).filter((k) => !(k in EN) || !(k in MR)),
    );
    expect(missing).toEqual([]);
  });
});
