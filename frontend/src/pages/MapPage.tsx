import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router-dom";
import CellDetails from "../components/map/CellDetails";
import RiskMap, { Legend } from "../components/map/RiskMap";
import { CATEGORIES, Card, CategoryBadge, Empty, ErrorBox, Loading } from "../components/ui/kit";
import { useCity, useGeojson } from "../hooks/queries";
import type { Category } from "../types/api";

const ALL_VISIBLE = Object.fromEntries(CATEGORIES.map((c) => [c, true])) as Record<Category, boolean>;

export default function MapPage() {
  const { t } = useTranslation();
  const [params, setParams] = useSearchParams();
  const selected = params.get("cell");
  const geo = useGeojson();
  const city = useCity();
  const [visible, setVisible] = useState(ALL_VISIBLE);
  const [stations, setStations] = useState(true);
  const [lowOnly, setLowOnly] = useState(false);

  const select = (h3: string) => setParams({ cell: h3 }, { replace: true });

  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-semibold">{t("map.title")}</h1>

      <Card>
        <fieldset>
          <legend className="mb-1 text-sm font-semibold">{t("map.layers")}</legend>
          <div className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
            {CATEGORIES.map((c) => (
              <label key={c} className="flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={visible[c]}
                  onChange={(e) => setVisible((v) => ({ ...v, [c]: e.target.checked }))}
                />
                <CategoryBadge category={c} />
              </label>
            ))}
            <label className="flex items-center gap-1.5">
              <input type="checkbox" checked={stations} onChange={(e) => setStations(e.target.checked)} />
              {t("map.stations")}
            </label>
            <label className="flex items-center gap-1.5">
              <input type="checkbox" checked={lowOnly} onChange={(e) => setLowOnly(e.target.checked)} />
              {t("map.lowConfidenceOnly")}
            </label>
          </div>
        </fieldset>
        <div className="mt-3 border-t border-slate-200 pt-3 dark:border-slate-700">
          <Legend />
        </div>
      </Card>

      <div className="grid gap-4 lg:grid-cols-[1fr_22rem]">
        <div>
          {geo.isPending && <Loading />}
          {geo.isError && <ErrorBox error={geo.error} onRetry={() => void geo.refetch()} />}
          {geo.data && geo.data.data.features.length === 0 && <Empty>{t("map.noCells")}</Empty>}
          {geo.data && geo.data.data.features.length > 0 && (
            <RiskMap
              data={geo.data.data}
              city={city.data?.data}
              visible={visible}
              showStations={stations}
              lowConfidenceOnly={lowOnly}
              selected={selected}
              onSelect={select}
            />
          )}
          <p className="mt-1 text-xs text-slate-500">{t("map.attribution")}</p>
        </div>
        <aside>{selected ? <CellDetails h3={selected} /> : <Card><p className="text-sm">{t("map.selectHint")}</p></Card>}</aside>
      </div>
    </div>
  );
}
