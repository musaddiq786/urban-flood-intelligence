import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";
import { useRiskStream } from "../hooks/useRiskStream";
import { setTokens } from "../services/api";

function openStream() {
  let controller!: ReadableStreamDefaultController<Uint8Array>;
  const body = new ReadableStream<Uint8Array>({ start: (c) => (controller = c) });
  const enc = new TextEncoder();
  return {
    response: () => new Response(body, { status: 200, headers: { "Content-Type": "text/event-stream" } }),
    push: (text: string) => controller.enqueue(enc.encode(text)),
    end: () => controller.close(),
  };
}

function wrapper(client: QueryClient) {
  return ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

describe("useRiskStream", () => {
  it("connects with the bearer token, goes live and applies events to the cache", async () => {
    setTokens("tok", "ref");
    const s = openStream();
    const fetchMock = vi.fn(async () => s.response());
    vi.stubGlobal("fetch", fetchMock);
    const client = new QueryClient();
    client.setQueryData(["summary"], 1);

    const { result, unmount } = renderHook(() => useRiskStream(true), { wrapper: wrapper(client) });
    await waitFor(() => expect(result.current).toBe("live"));
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/v1/stream/risk");
    expect((init.headers as Record<string, string>).Authorization).toBe("Bearer tok");

    await act(async () => s.push('id: 7\nevent: risk_update\ndata: {"grids":1}\n\n'));
    await waitFor(() => expect(client.getQueryState(["summary"])?.isInvalidated).toBe(true));
    unmount();
  });

  it("reconnects after the stream drops, resuming from the last event id", async () => {
    setTokens("tok", "ref");
    const first = openStream();
    const second = openStream();
    const fetchMock = vi.fn().mockResolvedValueOnce(first.response()).mockResolvedValue(second.response());
    vi.stubGlobal("fetch", fetchMock);

    const { result, unmount } = renderHook(() => useRiskStream(true), { wrapper: wrapper(new QueryClient()) });
    await waitFor(() => expect(result.current).toBe("live"));
    await act(async () => first.push("id: 3f9a1c2b7d4e-42\nevent: heartbeat\ndata: {}\n\n"));
    await act(async () => first.end());
    await waitFor(() => expect(result.current).toBe("offline"));

    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2), { timeout: 3000 });
    const headers = (fetchMock.mock.calls[1] as unknown as [string, RequestInit])[1].headers as Record<string, string>;
    expect(headers["Last-Event-ID"]).toBe("3f9a1c2b7d4e-42"); // sent back unchanged (opaque)
    await waitFor(() => expect(result.current).toBe("live"));
    unmount();
  });

  it("closes the connection when the page is hidden, so reloads do not pile up open streams", async () => {
    setTokens("tok", "ref");
    const s = openStream();
    let signal: AbortSignal | undefined;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (_url: string, init: RequestInit) => {
        signal = init.signal ?? undefined;
        return s.response();
      }),
    );
    const { result, unmount } = renderHook(() => useRiskStream(true), { wrapper: wrapper(new QueryClient()) });
    await waitFor(() => expect(result.current).toBe("live"));
    expect(signal?.aborted).toBe(false);
    act(() => window.dispatchEvent(new Event("pagehide")));
    expect(signal?.aborted).toBe(true);
    unmount();
  });

  it("does nothing when disabled", () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    renderHook(() => useRiskStream(false), { wrapper: wrapper(new QueryClient()) });
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
