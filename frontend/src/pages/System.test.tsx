import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { SystemStatus, SystemTasks } from "./System";

function wrap(ui: ReactNode) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

const task = (running: boolean, over: Record<string, unknown> = {}) => ({
  name: "Scan library",
  lastRun: "2026-11-20T10:00:00Z",
  lastResult: "5 titles, 7 units, 7 refreshed",
  nextRun: "2026-11-21T10:00:00Z",
  running,
  ...over,
});

describe("System Tasks", () => {
  it("scan now posts and shows running", async () => {
    let running = false;
    const fn = vi.fn(async (url: string, init?: RequestInit) => {
      if (init?.method === "POST" && url.endsWith("/system/tasks/scan")) {
        running = true;
        return new Response(JSON.stringify({ started: true }), { status: 202 });
      }
      return new Response(JSON.stringify([task(running)]));
    });
    vi.stubGlobal("fetch", fn);
    wrap(<SystemTasks />);
    expect(await screen.findByText("Scan library")).toBeInTheDocument();
    expect(screen.getByText("5 titles, 7 units, 7 refreshed")).toBeInTheDocument();
    expect(screen.queryByRole("status", { name: "Running" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Scan now" }));
    expect(
      fn.mock.calls.some(([u, i]) => String(u).endsWith("/system/tasks/scan") && i?.method === "POST"),
    ).toBe(true);
    expect(await screen.findByRole("status", { name: "Running" })).toBeInTheDocument();
  });

  it("polls every 3s only while running", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      let running = true;
      const fn = vi.fn(async () => new Response(JSON.stringify([task(running)])));
      vi.stubGlobal("fetch", fn);
      wrap(<SystemTasks />);
      await screen.findByRole("status", { name: "Running" });
      const before = fn.mock.calls.length;
      await vi.advanceTimersByTimeAsync(3100);
      await waitFor(() => expect(fn.mock.calls.length).toBeGreaterThan(before));
      running = false;
      await vi.advanceTimersByTimeAsync(3100);
      await waitFor(() =>
        expect(screen.queryByRole("status", { name: "Running" })).not.toBeInTheDocument(),
      );
      const settled = fn.mock.calls.length;
      await vi.advanceTimersByTimeAsync(10000);
      expect(fn.mock.calls.length).toBe(settled);
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("System Status", () => {
  it("shows version and per-connection health", async () => {
    const fn = vi.fn(async (url: string, init?: RequestInit) => {
      void init;
      const json = (b: unknown) => new Response(JSON.stringify(b));
      if (url.endsWith("/system/status")) return json({ appName: "Sweeparr", version: "1.2.3" });
      if (url.includes("/connections/radarr/test")) return json({ ok: true, message: "Radarr 5.0" });
      if (url.includes("/connections/sonarr/test")) return json({ ok: false, message: "Connection refused" });
      return json({ ok: false, message: "Not configured" });
    });
    vi.stubGlobal("fetch", fn);
    wrap(<SystemStatus />);
    expect(await screen.findByText("1.2.3")).toBeInTheDocument();
    expect(await screen.findByText("Radarr 5.0")).toBeInTheDocument();
    expect(screen.getByText("Connection refused")).toBeInTheDocument();
    expect(screen.getAllByText("not configured")).toHaveLength(4);
    const posts = fn.mock.calls.filter(([, i]) => i?.method === "POST");
    expect(posts).toHaveLength(6);
    expect(screen.getByRole("img", { name: "Radarr ok" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Sonarr failed" })).toBeInTheDocument();
  });
});
