import { lazy, Suspense } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import ProtectedRoute from "./auth/ProtectedRoute";
import { Loading } from "./components/ui/kit";
import AppShell from "./layouts/AppShell";
import AlertsPage from "./pages/AlertsPage";
import GuidePage from "./pages/GuidePage";
import LoginPage from "./pages/LoginPage";
import ModelConfigPage from "./pages/ModelConfigPage";
import OverviewPage from "./pages/OverviewPage";
import SourcesPage from "./pages/SourcesPage";

// Map and charts pull in large libraries, so they load only when opened.
const MapPage = lazy(() => import("./pages/MapPage"));
const AnalyticsPage = lazy(() => import("./pages/AnalyticsPage"));

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route
        element={
          <ProtectedRoute>
            <AppShell />
          </ProtectedRoute>
        }
      >
        <Route index element={<OverviewPage />} />
        <Route
          path="map"
          element={
            <Suspense fallback={<Loading />}>
              <MapPage />
            </Suspense>
          }
        />
        <Route path="alerts" element={<AlertsPage />} />
        <Route
          path="analytics"
          element={
            <Suspense fallback={<Loading />}>
              <AnalyticsPage />
            </Suspense>
          }
        />
        <Route path="model" element={<ModelConfigPage />} />
        <Route path="sources" element={<SourcesPage />} />
        <Route path="guide" element={<GuidePage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
