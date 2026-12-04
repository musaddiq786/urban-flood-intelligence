import { useQuery } from "@tanstack/react-query";
import { get, qs } from "../services/api";
import type {
  AlertItem,
  CityInfo,
  DataSource,
  GridDetail,
  GridFeatureCollection,
  ModelConfig,
  RiskItem,
  SpoolHealth,
  SpoolRecord,
  Summary,
  Thresholds,
} from "../types/api";

/** Query keys start with a short name; the SSE handler invalidates by that first element. */
export const useSummary = () =>
  useQuery({ queryKey: ["summary"], queryFn: ({ signal }) => get<Summary>("/dashboard/summary", signal) });

export const useGeojson = () =>
  useQuery({ queryKey: ["geojson"], queryFn: ({ signal }) => get<GridFeatureCollection>("/grids/geojson", signal) });

export const useCity = () =>
  useQuery({ queryKey: ["city"], queryFn: ({ signal }) => get<CityInfo>("/config/city", signal), staleTime: 3_600_000 });

export const useGridDetail = (h3: string | null) =>
  useQuery({
    queryKey: ["grid", h3],
    queryFn: ({ signal }) => get<GridDetail>(`/grids/${h3}`, signal),
    enabled: h3 !== null,
  });

export const useRiskLatest = (params: { page?: number; page_size?: number; sort?: string; category?: string }) =>
  useQuery({
    queryKey: ["risk", params],
    queryFn: ({ signal }) => get<RiskItem[]>(`/risk/latest${qs(params)}`, signal),
  });

export const useHistory = (h3: string | null) =>
  useQuery({
    queryKey: ["history", h3],
    queryFn: ({ signal }) => get<RiskItem[]>(`/risk/grids/${h3}/history?page_size=100`, signal),
    enabled: h3 !== null,
  });

export const useAlerts = (params: Record<string, string | number | boolean | undefined>) =>
  useQuery({
    queryKey: ["alerts", params],
    queryFn: ({ signal }) => get<AlertItem[]>(`/alerts${qs(params)}`, signal),
  });

export const useAlert = (id: number | null) =>
  useQuery({
    queryKey: ["alerts", "detail", id],
    queryFn: ({ signal }) => get<AlertItem>(`/alerts/${id}`, signal),
    enabled: id !== null,
  });

export const useModelConfig = () =>
  useQuery({ queryKey: ["config", "model"], queryFn: ({ signal }) => get<ModelConfig>("/config/model", signal) });

export const useModelHistory = () =>
  useQuery({
    queryKey: ["config", "history"],
    queryFn: ({ signal }) => get<ModelConfig[]>("/config/model/history?page_size=20", signal),
  });

export const useThresholds = () =>
  useQuery({ queryKey: ["config", "thresholds"], queryFn: ({ signal }) => get<Thresholds>("/config/thresholds", signal) });

export const useSources = () =>
  useQuery({ queryKey: ["sources"], queryFn: ({ signal }) => get<DataSource[]>("/health/data-sources", signal) });

export const useOfflineHealth = () =>
  useQuery({
    queryKey: ["sources", "offline"],
    queryFn: ({ signal }) => get<SpoolHealth>("/offline/health", signal),
    refetchInterval: 10_000,
  });

export const useSpoolRecords = (state: string | undefined, page: number) =>
  useQuery({
    queryKey: ["sources", "records", state, page],
    queryFn: ({ signal }) => get<SpoolRecord[]>(`/offline/records${qs({ state, page, page_size: 10 })}`, signal),
    refetchInterval: 10_000,
  });
