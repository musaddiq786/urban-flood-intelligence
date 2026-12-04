const BINS = Array.from({ length: 10 }, (_, i) => i * 10);

/** Count scores into ten 10-point bins (0-9, 10-19, ..., 90-100). Missing scores are skipped. */
export function scoreBins(items: { score: number | null }[]): { range: string; count: number }[] {
  const counts = BINS.map(() => 0);
  for (const { score } of items) {
    if (score === null) continue;
    counts[Math.min(9, Math.floor(score / 10))] += 1;
  }
  return BINS.map((start, i) => ({ range: i === 9 ? "90–100" : `${start}–${start + 9}`, count: counts[i] }));
}
