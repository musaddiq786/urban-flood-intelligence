import L, { type PathOptions } from "leaflet";
import "leaflet/dist/leaflet.css";
import { useEffect, useMemo } from "react";
import { useTranslation } from "react-i18next";
import { CircleMarker, GeoJSON, MapContainer, TileLayer, Tooltip, useMap } from "react-leaflet";
import { CATEGORIES, CATEGORY_COLOR, CATEGORY_SHAPE } from "../ui/kit";
import type { Category, CityInfo, GridFeatureCollection, GridFeatureProps } from "../../types/api";

const MUMBAI: [number, number] = [19.07, 72.88];

export function cellStyle(p: GridFeatureProps, selected: boolean): PathOptions {
  return {
    fillColor: CATEGORY_COLOR[p.category],
    fillOpacity: p.category === "NO_DATA" ? 0.25 : 0.6,
    // Low-confidence cells get a dashed amber outline so they are not mistaken for solid readings.
    color: selected ? "#000000" : p.low_confidence ? "#b45309" : "#37474f",
    weight: selected ? 4 : p.low_confidence ? 3 : 1,
    dashArray: p.low_confidence ? "5 4" : undefined,
  };
}

function FitToData({ data }: { data: GridFeatureCollection | undefined }) {
  const map = useMap();
  const count = data?.features.length ?? 0;
  useEffect(() => {
    if (!data || count === 0) return;
    const bounds = L.geoJSON(data as never).getBounds();
    if (bounds.isValid()) map.fitBounds(bounds, { padding: [20, 20] });
    // Only on first load: re-fitting on every live update would fight the user's panning.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [count, map]);
  return null;
}

export default function RiskMap({
  data,
  city,
  visible,
  showStations,
  lowConfidenceOnly,
  selected,
  onSelect,
}: {
  data: GridFeatureCollection;
  city: CityInfo | undefined;
  visible: Record<Category, boolean>;
  showStations: boolean;
  lowConfidenceOnly: boolean;
  selected: string | null;
  onSelect: (h3: string) => void;
}) {
  const { t, i18n } = useTranslation();

  const shown = useMemo<GridFeatureCollection>(
    () => ({
      ...data,
      features: data.features.filter(
        (f) => visible[f.properties.category] && (!lowConfidenceOnly || f.properties.low_confidence),
      ),
    }),
    [data, visible, lowConfidenceOnly],
  );

  // react-leaflet's <GeoJSON> does not restyle on prop changes, so a changing key rebuilds it.
  const signature = useMemo(
    () =>
      [i18n.language, selected, ...shown.features.map((f) => `${f.id}:${f.properties.category}:${f.properties.score}:${f.properties.low_confidence}`)].join("|"),
    [shown, selected, i18n.language],
  );

  return (
    <MapContainer center={MUMBAI} zoom={12} className="h-[60vh] min-h-[22rem] w-full rounded-lg" scrollWheelZoom>
      <TileLayer
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
        url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
      />
      <FitToData data={data} />
      <GeoJSON
        key={signature}
        data={shown as never}
        style={(f) => {
          const p = f?.properties as GridFeatureProps | undefined;
          return p ? cellStyle(p, p.h3_index === selected) : {};
        }}
        onEachFeature={(f, layer) => {
          const p = f.properties as GridFeatureProps;
          const score = p.score === null ? "—" : Math.round(p.score);
          layer.bindTooltip(
            `${CATEGORY_SHAPE[p.category]} ${t(`category.${p.category}`)} · ${score}${p.low_confidence ? ` · ⚠ ${t("risk.lowConfidence")}` : ""}`,
          );
          layer.on("click", () => onSelect(p.h3_index));
        }}
      />
      {showStations &&
        city?.water_stations.map((w) => (
          <CircleMarker key={w.id} center={[w.lat, w.lon]} radius={7} pathOptions={{ color: "#0d47a1", fillColor: "#42a5f5", fillOpacity: 0.9 }}>
            <Tooltip>
              {w.name} · {t("map.dangerLevel")}: {w.danger_level_m} m
            </Tooltip>
          </CircleMarker>
        ))}
    </MapContainer>
  );
}

export function Legend() {
  const { t } = useTranslation();
  return (
    <ul aria-label={t("map.legend")} className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
      {CATEGORIES.map((c) => (
        <li key={c} className="flex items-center gap-1.5">
          <span aria-hidden="true" className="inline-block h-3 w-3 rounded-sm border border-slate-500" style={{ background: CATEGORY_COLOR[c] }} />
          <span aria-hidden="true">{CATEGORY_SHAPE[c]}</span>
          {t(`category.${c}`)}
        </li>
      ))}
      <li className="flex items-center gap-1.5">
        <span aria-hidden="true" className="inline-block h-3 w-3 rounded-sm border-2 border-dashed border-amber-700" />
        {t("risk.lowConfidence")}
      </li>
      <li className="flex items-center gap-1.5">
        <span aria-hidden="true" className="inline-block h-3 w-3 rounded-full border border-blue-900 bg-blue-400" />
        {t("map.station")}
      </li>
    </ul>
  );
}
