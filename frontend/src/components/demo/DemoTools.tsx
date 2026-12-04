import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useAuth } from "../../auth/AuthContext";
import { formatNumber } from "../../lib/format";
import { get, post } from "../../services/api";
import type { DemoSeedSummary, SimulatorStatus } from "../../types/api";
import { Button, Card, CardTitle, ErrorBox } from "../ui/kit";

/** Admin-only box with the demo buttons. Hidden when the server is not in demo mode. */
export default function DemoTools() {
  const { t, i18n } = useTranslation();
  const { can } = useAuth();
  const qc = useQueryClient();
  const [interval, setIntervalSeconds] = useState(10);
  const [loaded, setLoaded] = useState<string | null>(null);
  const isAdmin = can("ADMIN");

  const status = useQuery({
    queryKey: ["demo"],
    queryFn: ({ signal }) => get<SimulatorStatus>("/demo/simulator", signal),
    refetchInterval: 5000,
    enabled: isAdmin,
  });
  const refresh = () => void qc.invalidateQueries();

  const seed = useMutation({
    mutationFn: () => post<DemoSeedSummary>("/demo/seed"),
    onSuccess: (res) => {
      setLoaded(t("demo.loaded", { records: formatNumber(res.data.records, i18n.language), cells: formatNumber(res.data.scored_cells, i18n.language) }));
      refresh();
    },
  });
  const start = useMutation({
    mutationFn: () => post<SimulatorStatus>("/demo/simulator/start", { interval_seconds: interval }),
    onSuccess: refresh,
  });
  const stop = useMutation({ mutationFn: () => post<SimulatorStatus>("/demo/simulator/stop"), onSuccess: refresh });

  if (!isAdmin || !status.data?.data.available) return null;
  const s = status.data.data;
  const error = seed.error ?? start.error ?? stop.error;

  return (
    <Card>
      <CardTitle>{t("demo.title")}</CardTitle>
      <p className="mb-3 text-sm text-slate-600 dark:text-slate-300">{t("demo.help")}</p>
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="secondary" disabled={seed.isPending} onClick={() => seed.mutate()}>
          {seed.isPending ? t("demo.loading") : t("demo.load")}
        </Button>
        {s.running ? (
          <Button variant="danger" disabled={stop.isPending} onClick={() => stop.mutate()}>
            {t("demo.stop")}
          </Button>
        ) : (
          <>
            <label className="flex items-center gap-1.5 text-sm">
              {t("demo.interval")}
              <select
                className="rounded border border-slate-300 bg-white px-2 py-1 dark:border-slate-600 dark:bg-slate-800"
                value={interval}
                onChange={(e) => setIntervalSeconds(Number(e.target.value))}
              >
                {[5, 10, 30].map((n) => (
                  <option key={n} value={n}>
                    {n}
                  </option>
                ))}
              </select>
            </label>
            <Button disabled={start.isPending} onClick={() => start.mutate()}>
              {t("demo.start")}
            </Button>
          </>
        )}
      </div>
      <p role="status" className="mt-3 text-sm">
        {s.running
          ? t("demo.running", {
              phase: formatNumber(s.phase + 1, i18n.language),
              total: formatNumber(s.cycle_length_ticks, i18n.language),
              intensity: formatNumber(s.storm_intensity, i18n.language, 2),
            })
          : t("demo.stopped")}
      </p>
      {loaded && <p className="mt-2 text-sm text-green-700 dark:text-green-400">{loaded}</p>}
      {s.last_error && <p className="mt-2 text-sm text-red-700">{s.last_error}</p>}
      {error && (
        <div className="mt-3">
          <ErrorBox error={error} />
        </div>
      )}
    </Card>
  );
}
