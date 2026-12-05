import { useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { backoffDelay, SseParser, type SseMessage } from "../lib/sse";
import { getAccessToken, refreshSession } from "../services/api";
import { apiUrl } from "../services/apiBase";
import type { GridFeatureCollection } from "../types/api";

export type StreamStatus = "connecting" | "live" | "offline";
const SILENCE_LIMIT_MS = 45_000; // server heartbeat is 15 s; three missed = dead connection

/** Apply one server event to the query cache. Exported for tests. */
export function applyEvent(queryClient: QueryClient, msg: SseMessage): void {
  let data: Record<string, unknown> = {};
  try {
    data = msg.data ? (JSON.parse(msg.data) as Record<string, unknown>) : {};
  } catch {
    return; // ignore a malformed frame, keep the stream
  }
  switch (msg.event) {
    case "category_change":
      // Patch the map data in place so the cell recolours without a refetch.
      queryClient.setQueryData<{ data: GridFeatureCollection } | undefined>(["geojson"], (old) => {
        if (!old) return old;
        return {
          ...old,
          data: {
            ...old.data,
            features: old.data.features.map((f) =>
              f.id === data.h3_index
                ? { ...f, properties: { ...f.properties, category: data.to as never, score: data.score as number } }
                : f,
            ),
          },
        };
      });
      break;
    case "risk_update":
      for (const key of ["summary", "geojson", "risk", "grid", "history"]) {
        void queryClient.invalidateQueries({ queryKey: [key] });
      }
      break;
    case "alert":
      void queryClient.invalidateQueries({ queryKey: ["alerts"] });
      void queryClient.invalidateQueries({ queryKey: ["summary"] });
      void queryClient.invalidateQueries({ queryKey: ["grid"] });
      break;
    case "source_health":
      void queryClient.invalidateQueries({ queryKey: ["sources"] });
      void queryClient.invalidateQueries({ queryKey: ["summary"] });
      break;
    case "resync":
      void queryClient.invalidateQueries(); // we may have missed events: refetch everything
      break;
    default:
      break; // heartbeat
  }
}

/** Keeps one SSE connection open while mounted, reconnecting with backoff and Last-Event-ID. */
export function useRiskStream(enabled: boolean): StreamStatus {
  const queryClient = useQueryClient();
  const [status, setStatus] = useState<StreamStatus>("connecting");
  const [epoch, setEpoch] = useState(0);
  const lastId = useRef<string | undefined>(undefined);

  useEffect(() => {
    if (!enabled) return;
    const stop = new AbortController();
    let attempt = 0;

    async function connect(): Promise<void> {
      while (!stop.signal.aborted) {
        const attemptController = new AbortController();
        const abort = () => attemptController.abort();
        stop.signal.addEventListener("abort", abort, { once: true });
        let watchdog: ReturnType<typeof setTimeout> | undefined;
        const arm = () => {
          clearTimeout(watchdog);
          watchdog = setTimeout(() => attemptController.abort(), SILENCE_LIMIT_MS);
        };
        try {
          setStatus((s) => (s === "live" ? s : "connecting"));
          const headers: Record<string, string> = { Accept: "text/event-stream" };
          const token = getAccessToken();
          if (token) headers.Authorization = `Bearer ${token}`;
          if (lastId.current) headers["Last-Event-ID"] = lastId.current;
          const streamUrl = apiUrl("/stream/risk");
          let res = await fetch(streamUrl, { headers, signal: attemptController.signal });
          if (res.status === 401 && (await refreshSession())) {
            headers.Authorization = `Bearer ${getAccessToken()}`;
            res = await fetch(streamUrl, { headers, signal: attemptController.signal });
          }
          if (!res.ok || !res.body) throw new Error(`stream HTTP ${res.status}`);
          setStatus("live");
          attempt = 0;
          arm();
          const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
          const parser = new SseParser();
          for (;;) {
            const { value, done } = await reader.read();
            if (done) break;
            arm();
            for (const msg of parser.push(value)) {
              if (msg.id) lastId.current = msg.id;
              applyEvent(queryClient, msg);
            }
          }
        } catch {
          /* fall through to reconnect */
        } finally {
          clearTimeout(watchdog);
          stop.signal.removeEventListener("abort", abort);
        }
        if (stop.signal.aborted) return;
        setStatus("offline");
        await new Promise((r) => setTimeout(r, backoffDelay(attempt++)));
      }
    }

    void connect();

    // Close the connection when the page is hidden for navigation/reload. Otherwise the browser
    // may keep a cached copy of the old page alive, and its open stream uses up one of the few
    // connections allowed per host until the site stops loading at all.
    const onHide = () => stop.abort();
    const onShow = (e: PageTransitionEvent) => {
      if (e.persisted) setEpoch((n) => n + 1); // page restored from the back/forward cache
    };
    window.addEventListener("pagehide", onHide);
    window.addEventListener("pageshow", onShow);
    return () => {
      window.removeEventListener("pagehide", onHide);
      window.removeEventListener("pageshow", onShow);
      stop.abort();
    };
  }, [enabled, queryClient, epoch]);

  return status;
}
