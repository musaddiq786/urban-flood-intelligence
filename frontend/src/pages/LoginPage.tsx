import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import { Button, Card } from "../components/ui/kit";
import PreferenceControls from "../layouts/PreferenceControls";
import { ApiError } from "../services/api";

export default function LoginPage() {
  const { t } = useTranslation();
  const { user, login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const from = (location.state as { from?: string } | null)?.from ?? "/";

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (user) return <Navigate to={from} replace />;

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await login(email.trim(), password);
      navigate(from, { replace: true });
    } catch (err) {
      const e2 = err as ApiError;
      if (e2.status === 429) setError(t("login.tooMany"));
      else if (e2.status === 401) setError(t("login.invalid"));
      else if (e2.code === "NETWORK_ERROR") setError(t("login.network"));
      else setError(t("login.failed"));
    } finally {
      setBusy(false);
    }
  }

  const input =
    "mt-1 w-full rounded border border-slate-300 bg-white px-3 py-2 text-slate-900 dark:border-slate-600 dark:bg-slate-900 dark:text-slate-100";

  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col justify-center gap-4 p-4">
      <div className="flex justify-end">
        <PreferenceControls />
      </div>
      <div role="note" className="rounded bg-amber-100 px-3 py-2 text-sm text-amber-900">
        {t("app.demo")}
      </div>
      <Card>
        <h1 className="text-xl font-semibold">{t("app.title")}</h1>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">{t("login.subtitle")}</p>
        <form onSubmit={onSubmit} className="mt-4 space-y-3" noValidate>
          <label className="block text-sm">
            {t("login.email")}
            <input
              className={input}
              type="email"
              autoComplete="username"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </label>
          <label className="block text-sm">
            {t("login.password")}
            <input
              className={input}
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>
          {error && (
            <p role="alert" className="rounded bg-red-50 p-2 text-sm text-red-900 dark:bg-red-950 dark:text-red-100">
              {error}
            </p>
          )}
          <Button type="submit" className="w-full" disabled={busy || !email || !password}>
            {busy ? t("login.signingIn") : t("login.submit")}
          </Button>
        </form>
      </Card>
      <p className="text-xs text-slate-500">{t("disclaimer")}</p>
    </main>
  );
}
