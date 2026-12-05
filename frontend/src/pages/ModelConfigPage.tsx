import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useAuth } from "../auth/AuthContext";
import ConfirmDialog from "../components/ui/ConfirmDialog";
import { Button, Card, CardTitle, ErrorBox, Loading, Pill } from "../components/ui/kit";
import { useModelConfig, useModelHistory, useThresholds } from "../hooks/queries";
import { formatDateTime, formatNumber } from "../lib/format";
import {
  FACTORS,
  normalizeWeights,
  validateThresholds,
  validateWeights,
  type ThresholdForm,
  type Weights,
} from "../lib/validation";
import { put } from "../services/api";
import type { ModelConfig, Thresholds } from "../types/api";

const input =
  "w-24 rounded border border-slate-300 bg-white px-2 py-1 text-right text-slate-900 disabled:bg-slate-100 dark:border-slate-600 dark:bg-slate-900 dark:text-slate-100 dark:disabled:bg-slate-800";

const toWeights = (w: Record<string, number>): Weights =>
  Object.fromEntries(FACTORS.map((f) => [f, w[f] ?? 0])) as Weights;

function WeightsEditor({ config, canEdit, onSaved }: { config: ModelConfig; canEdit: boolean; onSaved: (msg: string) => void }) {
  const { t, i18n } = useTranslation();
  const qc = useQueryClient();
  const [weights, setWeights] = useState<Weights>(toWeights(config.weights));
  const [note, setNote] = useState("");
  const [confirm, setConfirm] = useState(false);

  const check = validateWeights(weights);
  const dirty = FACTORS.some((f) => weights[f] !== config.weights[f]);
  const save = useMutation({
    mutationFn: () => put<ModelConfig>("/config/model", { weights, note: note.trim() || undefined }),
    onSuccess: (res) => {
      onSaved(t("model.saved", { version: formatNumber(res.data.version, i18n.language) }));
      setNote("");
      setConfirm(false);
      void qc.invalidateQueries({ queryKey: ["config"] });
    },
    onError: () => setConfirm(false),
  });

  return (
    <Card>
      <CardTitle>{t("model.weights")}</CardTitle>
      <p className="mb-3 text-sm text-slate-600 dark:text-slate-300">{t("model.weightsHelp")}</p>
      <div className="space-y-2">
        {FACTORS.map((f) => (
          <div key={f} className="flex items-center justify-between gap-3">
            <label htmlFor={`w-${f}`} className="text-sm">
              {t(`factor.${f}`)}
            </label>
            <input
              id={`w-${f}`}
              className={input}
              type="number"
              min={0}
              max={100}
              step={0.5}
              disabled={!canEdit}
              value={Number.isNaN(weights[f]) ? "" : weights[f]}
              onChange={(e) => {
                setWeights((w) => ({ ...w, [f]: e.target.value === "" ? NaN : Number(e.target.value) }));
              }}
            />
          </div>
        ))}
      </div>
      <p
        data-testid="weights-total"
        role="status"
        className={`mt-3 text-sm font-semibold ${check.ok ? "text-green-700 dark:text-green-400" : "text-red-700 dark:text-red-400"}`}
      >
        {t("model.total")}: {formatNumber(check.total, i18n.language, 1)} / 100 {check.ok ? "✓" : "✕"}
      </p>
      {check.errors.map((e) => (
        <p key={e} role="alert" className="text-sm text-red-700 dark:text-red-400">
          {t(`model.error.${e}`)}
        </p>
      ))}

      {canEdit ? (
        <>
          <label className="mt-3 block text-sm">
            {t("model.note")}
            <input
              className="mt-1 w-full rounded border border-slate-300 bg-white px-2 py-1 dark:border-slate-600 dark:bg-slate-900"
              maxLength={500}
              value={note}
              onChange={(e) => setNote(e.target.value)}
            />
          </label>
          <div className="mt-3 flex flex-wrap gap-2">
            <Button variant="secondary" disabled={FACTORS.every((f) => Number.isNaN(weights[f]))} onClick={() => setWeights(normalizeWeights(weights))}>
              {t("model.normalize")}
            </Button>
            <Button variant="secondary" disabled={!dirty} onClick={() => setWeights(toWeights(config.weights))}>
              {t("common.reset")}
            </Button>
            <Button disabled={!check.ok || !dirty || save.isPending} onClick={() => setConfirm(true)}>
              {t("model.save")}
            </Button>
          </div>
        </>
      ) : (
        <p className="mt-3 text-sm text-slate-500">{t("model.readOnly")}</p>
      )}
      {save.isError && (
        <div className="mt-3">
          <ErrorBox error={save.error} />
        </div>
      )}
      <ConfirmDialog
        open={confirm}
        busy={save.isPending}
        title={t("model.confirmTitle")}
        confirmLabel={t("model.save")}
        onCancel={() => setConfirm(false)}
        onConfirm={() => save.mutate()}
      >
        <p>{t("model.confirmBody", { version: formatNumber(config.version + 1, i18n.language) })}</p>
      </ConfirmDialog>
    </Card>
  );
}

function ThresholdsEditor({ current, canEdit, onSaved }: { current: Thresholds; canEdit: boolean; onSaved: (msg: string) => void }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [form, setForm] = useState<ThresholdForm>(current);
  const [confirm, setConfirm] = useState(false);

  const errors = validateThresholds(form);
  const dirty = (Object.keys(form) as (keyof ThresholdForm)[]).some((k) => form[k] !== current[k]);
  const save = useMutation({
    mutationFn: () => put<Thresholds>("/config/thresholds", form),
    onSuccess: () => {
      onSaved(t("model.thresholdsSaved"));
      setConfirm(false);
      void qc.invalidateQueries({ queryKey: ["config"] });
    },
    onError: () => setConfirm(false),
  });

  const num = (key: keyof ThresholdForm, label: string) => (
    <div className="flex items-center justify-between gap-3">
      <label htmlFor={`t-${key}`} className="text-sm">
        {label}
      </label>
      <input
        id={`t-${key}`}
        className={input}
        type="number"
        disabled={!canEdit}
        value={Number.isNaN(form[key] as number) ? "" : (form[key] as number)}
        onChange={(e) => {
          setForm((f) => ({ ...f, [key]: e.target.value === "" ? NaN : Number(e.target.value) }));
        }}
      />
    </div>
  );

  return (
    <Card>
      <CardTitle>{t("model.thresholds")}</CardTitle>
      <p className="mb-3 text-sm text-slate-600 dark:text-slate-300">{t("model.thresholdsHelp")}</p>
      <div className="space-y-2">
        {num("low_max", t("model.lowMax"))}
        {num("moderate_max", t("model.moderateMax"))}
        {num("high_max", t("model.highMax"))}
        <div className="flex items-center justify-between gap-3">
          <label htmlFor="t-alert-cat" className="text-sm">
            {t("model.alertMin")}
          </label>
          <select
            id="t-alert-cat"
            disabled={!canEdit}
            className="rounded border border-slate-300 bg-white px-2 py-1 dark:border-slate-600 dark:bg-slate-900"
            value={form.alert_min_category}
            onChange={(e) => setForm((f) => ({ ...f, alert_min_category: e.target.value }))}
          >
            {["LOW", "MODERATE", "HIGH", "CRITICAL"].map((c) => (
              <option key={c} value={c}>
                {t(`category.${c}`)}
              </option>
            ))}
          </select>
        </div>
        {num("alert_delta", t("model.alertDelta"))}
        {num("low_confidence_threshold", t("model.lowConfidence"))}
      </div>
      {errors.map((e) => (
        <p key={e} role="alert" className="mt-2 text-sm text-red-700 dark:text-red-400">
          {t(`model.error.${e}`)}
        </p>
      ))}
      {canEdit ? (
        <div className="mt-3 flex gap-2">
          <Button variant="secondary" disabled={!dirty} onClick={() => setForm(current)}>
            {t("common.reset")}
          </Button>
          <Button disabled={errors.length > 0 || !dirty || save.isPending} onClick={() => setConfirm(true)}>
            {t("model.saveThresholds")}
          </Button>
        </div>
      ) : (
        <p className="mt-3 text-sm text-slate-500">{t("model.readOnly")}</p>
      )}
      {save.isError && (
        <div className="mt-3">
          <ErrorBox error={save.error} />
        </div>
      )}
      <ConfirmDialog
        open={confirm}
        busy={save.isPending}
        title={t("model.confirmThresholdsTitle")}
        confirmLabel={t("model.saveThresholds")}
        onCancel={() => setConfirm(false)}
        onConfirm={() => save.mutate()}
      >
        <p>{t("model.confirmThresholdsBody")}</p>
      </ConfirmDialog>
    </Card>
  );
}

export default function ModelConfigPage() {
  const { t, i18n } = useTranslation();
  const { can } = useAuth();
  const model = useModelConfig();
  const thresholds = useThresholds();
  const history = useModelHistory();
  const canEdit = can("ADMIN");
  const [notice, setNotice] = useState<string | null>(null);

  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-semibold">{t("model.title")}</h1>
      {notice && (
        <p role="status" className="rounded border border-green-600 bg-green-50 p-3 text-sm text-green-900 dark:bg-green-950 dark:text-green-100">
          {notice}
        </p>
      )}
      <div role="note" className="rounded border border-amber-400 bg-amber-50 p-3 text-sm text-amber-900 dark:bg-amber-950 dark:text-amber-100">
        {t("model.baselineWarning")}
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        {model.isPending && <Loading />}
        {model.isError && <ErrorBox error={model.error} onRetry={() => void model.refetch()} />}
        {/* key = version id: a newly saved version remounts the editor with fresh values */}
        {model.data && <WeightsEditor key={`model-${model.data.data.id}`} config={model.data.data} canEdit={canEdit} onSaved={setNotice} />}
        {thresholds.isPending && <Loading />}
        {thresholds.isError && <ErrorBox error={thresholds.error} />}
        {thresholds.data && (
          <ThresholdsEditor key={`thresholds-${thresholds.data.data.id}`} current={thresholds.data.data} canEdit={canEdit} onSaved={setNotice} />
        )}
      </div>

      <Card>
        <CardTitle>{t("model.history")}</CardTitle>
        {history.isPending && <Loading />}
        {history.isError && <ErrorBox error={history.error} />}
        {history.data && (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-slate-200 text-left text-slate-500 dark:border-slate-700">
                  <th className="py-1 pr-2">{t("model.version")}</th>
                  <th className="pr-2">{t("model.createdAt")}</th>
                  <th className="pr-2">{t("model.changedBy")}</th>
                  {FACTORS.map((f) => (
                    <th key={f} className="pr-2">
                      {t(`factor.${f}`)}
                    </th>
                  ))}
                  <th>{t("model.note")}</th>
                </tr>
              </thead>
              <tbody>
                {history.data.data.map((v) => (
                  <tr key={v.id} className="border-b border-slate-100 align-top dark:border-slate-700">
                    <td className="py-1.5 pr-2 font-medium">
                      v{v.version} {v.is_active && <Pill className="ml-1 bg-green-100 text-green-900">{t("model.active")}</Pill>}
                    </td>
                    <td className="pr-2">{formatDateTime(v.created_at, i18n.language)}</td>
                    <td className="pr-2">{v.created_by_name ?? t("model.bySystem")}</td>
                    {FACTORS.map((f) => (
                      <td key={f} className="pr-2">
                        {formatNumber(v.weights[f], i18n.language, 1)}
                      </td>
                    ))}
                    <td>{v.note ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
