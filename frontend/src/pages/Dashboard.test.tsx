import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { calls, json, stubFetch, wrap } from "../test/render";
import Dashboard from "./Dashboard";

const status = (over: Record<string, unknown> = {}) => ({
  reachable: true,
  version: "2.1.0",
  supported: true,
  writable: true,
  dryRun: false,
  running: false,
  lastRun: "2026-11-30T10:00:00Z",
  nextRun: null,
  lastResult: null,
  jobs: [{ id: "all", name: "Cleanup", enabled: true, canToggle: true, canRun: true }],
  error: null,
  ...over,
});

const tool = (over: Record<string, unknown> = {}) => ({
  id: "cleanuparr",
  name: "Cleanuparr",
  at: "2026-11-30T10:00:00Z",
  status: status(),
  summary: { stats: [{ label: "Removed", value: 2_000_000_000, format: "bytes" }] },
  error: null,
  ...over,
});

const data = (over: Record<string, unknown> = {}) => ({
  totals: { reclaimableBytes: 5_000_000_000, likelyBytes: 1_000_000_000, duplicatesBytes: 2_000_000_000, freed30dBytes: 9_000_000_000 },
  sweeparr: {
    removeCount: 2, removeBytes: 5e9, likelyCount: 1, likelyBytes: 1e9,
    duplicateGroups: 1, duplicatesBytes: 2e9, lastScan: null, lastResult: null,
  },
  items: [
    {
      titleId: 1, kind: "movie", title: "Alpha", year: 2020, season: null, sizeBytes: 4e9,
      badges: [{ service: "Netflix", presentation: "HD", url: null }],
      verdict: "remove", sources: ["streaming", "duplicates"],
    },
    {
      titleId: 2, kind: "movie", title: "Bravo", year: 2019, season: null, sizeBytes: 2e9,
      badges: [], verdict: null, sources: ["duplicates"],
    },
  ],
  tools: [tool()],
  ...over,
});

afterEach(() => vi.unstubAllGlobals());

describe("Dashboard", () => {
  it("renders totals and tool cards", async () => {
    stubFetch((u) => (u.endsWith("/dashboard") ? json(data()) : undefined));
    wrap(<Dashboard />);
    expect(await screen.findByText("Cleanuparr")).toBeInTheDocument();
    expect(screen.getByText("5.0 GB")).toBeInTheDocument(); // reclaimable
    expect(screen.getByText("9.0 GB")).toBeInTheDocument(); // freed 30d
    expect(screen.getByText("2.1.0")).toBeInTheDocument();
    expect(screen.getByText("Removed")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /settings/i })).toHaveAttribute("href", "/settings/tools/cleanuparr");
  });

  it("tool error card shows message and other cards render", async () => {
    stubFetch((u) =>
      u.endsWith("/dashboard")
        ? json(data({ tools: [tool({ id: "qbit_manage", name: "qbit_manage", status: null, summary: null, error: "boom" }), tool()] }))
        : undefined,
    );
    wrap(<Dashboard />);
    expect(await screen.findByText("boom")).toBeInTheDocument();
    expect(screen.getByText("Cleanuparr")).toBeInTheDocument();
  });

  it("run now posts to tool and toasts result", async () => {
    const fn = stubFetch(
      (u) => (u.endsWith("/dashboard") ? json(data()) : undefined),
      (u, i) => (u.endsWith("/tools/cleanuparr/run") && i?.method === "POST" ? json({ message: "Started" }) : undefined),
    );
    wrap(<Dashboard />);
    await userEvent.click(await screen.findByRole("button", { name: /run now/i }));
    expect(await screen.findByText(/Started/)).toBeInTheDocument();
    const [, init] = calls(fn, "POST", "/tools/cleanuparr/run")[0];
    expect(JSON.parse(String(init?.body))).toEqual({ jobId: "all" });
  });

  it("combined list shows one row per title with source badges", async () => {
    stubFetch((u) => (u.endsWith("/dashboard") ? json(data()) : undefined));
    wrap(<Dashboard />);
    const alpha = (await screen.findByText("Alpha")).closest("tr") as HTMLElement;
    expect(screen.getAllByText("Alpha")).toHaveLength(1);
    expect(within(alpha).getByText("Streaming")).toBeInTheDocument();
    expect(within(alpha).getByText("Duplicate")).toBeInTheDocument();
    expect(within(alpha).getByText(/Netflix/)).toBeInTheDocument();
  });

  it("refresh button posts to dashboard/refresh", async () => {
    const fn = stubFetch(
      (u, i) => (u.endsWith("/dashboard/refresh") && i?.method === "POST" ? json(data()) : undefined),
      (u) => (u.endsWith("/dashboard") ? json(data()) : undefined),
    );
    wrap(<Dashboard />);
    await userEvent.click(await screen.findByRole("button", { name: /refresh/i }));
    await waitFor(() => expect(calls(fn, "POST", "/dashboard/refresh")).toHaveLength(1));
  });

  it("Sweeparr card comes first with counts, Scan and Open", async () => {
    const fn = stubFetch(
      (u, i) => (u.endsWith("/system/tasks/scan") && i?.method === "POST" ? json({ started: true }) : undefined),
      (u) =>
        u.endsWith("/dashboard")
          ? json(data({ sweeparr: { ...data().sweeparr, lastScan: "2026-11-30T03:00:00Z", lastResult: "120 titles" } }))
          : undefined,
    );
    wrap(<Dashboard />);
    const card = await screen.findByRole("region", { name: "Sweeparr" });
    const cards = card.parentElement as HTMLElement;
    expect(cards.firstElementChild).toBe(card);
    expect(within(card).getByText("2 · 5.0 GB")).toBeInTheDocument(); // Remove
    expect(within(card).getByText("1 · 1.0 GB")).toBeInTheDocument(); // Likely
    expect(within(card).getByText("1 · 2.0 GB")).toBeInTheDocument(); // duplicate groups
    expect(within(card).getByText(/120 titles/)).toBeInTheDocument();
    expect(within(card).getByRole("link", { name: "Open" })).toHaveAttribute("href", "/candidates");
    await userEvent.click(within(card).getByRole("button", { name: "Scan" }));
    await waitFor(() => expect(calls(fn, "POST", "/system/tasks/scan")).toHaveLength(1));
  });

  it("tool not refreshed yet shows a grey 'Not checked yet' dot", async () => {
    stubFetch((u) =>
      u.endsWith("/dashboard") ? json(data({ tools: [tool({ at: null, status: null, summary: null, error: null })] })) : undefined,
    );
    wrap(<Dashboard />);
    const card = await screen.findByRole("region", { name: "Cleanuparr" });
    expect(within(card).getByRole("img", { name: "Not checked yet" })).toBeInTheDocument();
    expect(within(card).queryByRole("img", { name: "Error" })).toBeNull();
  });

  it("run that needs confirm asks and resends with the confirm texts", async () => {
    const TEXT = "Running Cleanup: dry run is off, so Cleanuparr will really remove downloads";
    const fn = stubFetch(
      (u) => (u.endsWith("/dashboard") ? json(data()) : undefined),
      (u, i) => {
        if (!(u.endsWith("/tools/cleanuparr/run") && i?.method === "POST")) return undefined;
        const body = JSON.parse(String(i.body));
        return body.confirmed ? json({ message: "Started" }) : json({ needsConfirm: [TEXT] }, 409);
      },
    );
    wrap(<Dashboard />);
    await userEvent.click(await screen.findByRole("button", { name: /run now/i }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(TEXT)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Run now" }));
    expect(await screen.findByText(/Started/)).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    const bodies = calls(fn, "POST", "/tools/cleanuparr/run").map(([, init]) => JSON.parse(String(init?.body)));
    expect(bodies).toEqual([{ jobId: "all" }, { jobId: "all", confirmed: [TEXT] }]);
  });

  it("toggle refused for an unsupported version toasts the reason", async () => {
    stubFetch(
      (u) => (u.endsWith("/dashboard") ? json(data()) : undefined),
      (u, i) =>
        u.endsWith("/tools/cleanuparr/jobs/all") && i?.method === "POST"
          ? json({ readOnly: "Cleanuparr 3.0 is not supported by this Sweeparr — use Cleanuparr directly" }, 409)
          : undefined,
    );
    wrap(<Dashboard />);
    await userEvent.click(await screen.findByRole("button", { name: "Pause Cleanup" }));
    expect(await screen.findByText(/3.0 is not supported/)).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("rows of one title's seasons get distinct keys", async () => {
    const err = vi.spyOn(console, "error").mockImplementation(() => {});
    const season = (n: number) => ({
      titleId: 7, kind: "series", title: "Show", year: 2019, season: n, sizeBytes: 1e9,
      badges: [], verdict: "remove", sources: ["streaming"],
    });
    stubFetch((u) => (u.endsWith("/dashboard") ? json(data({ items: [season(1), season(2)] })) : undefined));
    wrap(<Dashboard />);
    expect(await screen.findByText("Season 2")).toBeInTheDocument();
    expect(screen.getByText("Season 1")).toBeInTheDocument();
    expect(err.mock.calls.some((c) => String(c[0]).includes("same key"))).toBe(false);
    err.mockRestore();
  });
});
