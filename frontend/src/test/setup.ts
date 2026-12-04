import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";
import i18n from "../i18n";
import { clearTokens } from "../services/api";

// jsdom has no matchMedia or ResizeObserver.
Object.defineProperty(window, "matchMedia", {
  writable: true,
  value: (query: string) => ({
    matches: false,
    media: query,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
    addListener: () => undefined,
    removeListener: () => undefined,
    dispatchEvent: () => false,
    onchange: null,
  }),
});

const originalFetch = globalThis.fetch;

afterEach(async () => {
  cleanup();
  clearTokens(); // forget the in-memory access token between tests
  localStorage.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  globalThis.fetch = originalFetch;
  await i18n.changeLanguage("en");
});
