import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { mockMatchMedia } from "../test/setup";
import Candidates from "./Candidates";

const offer = {
  service: "Netflix",
  presentation: "UHD",
  hdr: true,
  subtitles: ["he"],
  url: "https://netflix.example/title/1",
};

function unit(over: Record<string, unknown>) {
  return {
    unitId: 1,
    titleId: 10,
    kind: "movie",
    title: "Alpha",
    year: 2020,
    season: null,
    posterUrl: null,
    sizeBytes: 4_200_000_000,
    local: { res: "UHD", hdr: true, hebrewSubs: true },
    offer,
    checks: [{ name: "subtitles", confidence: "verified", reason: "listed" }],
    verdict: "remove",
    reason: "Streaming on Netflix",
    ...over,
  };
}

interface State {
  movies: ReturnType<typeof unit>[];
  groups: unknown[];
  deleteResult?: unknown;
}

function mockApi(state: State) {
  const fn = vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    const json = (b: unknown) => new Response(JSON.stringify(b));
    if (url.includes("/candidates/grouped")) return json(state.groups);
    if (url.includes("/candidates")) return json(state.movies);
    if (url.includes("/settings/general")) return json({ addExclusion: true });
    if (method === "POST" && url.endsWith("/confirm")) {
      state.movies = state.movies.map((m) => (m.unitId === 2 ? { ...m, verdict: "remove" } : m));
      return json({});
    }
    if (method === "POST" && url.endsWith("/delete")) return json(state.deleteResult ?? []);
    return json({});
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

function renderPage() {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <Candidates />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const A = unit({});
const B = unit({ unitId: 2, titleId: 11, title: "Bravo", sizeBytes: 1_000_000_000, verdict: "likely_remove" });
const C = unit({ unitId: 3, titleId: 12, title: "Charlie", sizeBytes: 1_000_000_000 });

afterEach(() => mockMatchMedia(false));

describe("Candidates page", () => {
  it("candidate row shows badges and subtitle reason", async () => {
    mockApi({
      movies: [
        unit({
          badges: [{ service: "Netflix", presentation: "UHD", url: null }],
          checks: [{ name: "subtitles", confidence: "fail", reason: "No Hebrew subtitles on Netflix" }],
        }),
      ],
      groups: [],
    });
    renderPage();
    expect(await screen.findByText("Netflix 4K")).toBeInTheDocument();
    expect(screen.getByText(/No Hebrew subtitles on Netflix/)).toBeInTheDocument();
  });

  it("likely rows have no checkbox", async () => {
    mockApi({ movies: [A, B], groups: [] });
    renderPage();
    await screen.findByText("Bravo");
    expect(screen.getByLabelText("Select Alpha")).toBeInTheDocument();
    expect(screen.queryByLabelText("Select Bravo")).not.toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Confirm" })).toHaveLength(1);
  });

  it("selection bar shows count and GB", async () => {
    mockApi({ movies: [A, C], groups: [] });
    renderPage();
    await userEvent.click(await screen.findByLabelText("Select Alpha"));
    await userEvent.click(screen.getByLabelText("Select Charlie"));
    expect(screen.getByText("2 selected · 5.2 GB")).toBeInTheDocument();
  });

  it("confirm action calls endpoint and row becomes selectable", async () => {
    const fetchMock = mockApi({ movies: [A, B], groups: [] });
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Confirm" }));
    const link = screen.getByRole("link", { name: "Check on Netflix" });
    expect(link).toHaveAttribute("href", offer.url);
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    await userEvent.click(screen.getByRole("button", { name: "I checked — confirm" }));
    await screen.findByLabelText("Select Bravo");
    expect(
      fetchMock.mock.calls.some((c) => String(c[0]).endsWith("/units/2/confirm") && c[1]?.method === "POST"),
    ).toBe(true);
  });

  it("never suggest posts value true", async () => {
    const fetchMock = mockApi({ movies: [B], groups: [] });
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Never suggest" }));
    await waitFor(() => {
      const call = fetchMock.mock.calls.find((c) => String(c[0]).endsWith("/units/2/never-suggest"));
      expect(JSON.parse(String(call?.[1]?.body))).toEqual({ value: true });
    });
  });

  it("dialog lists titles and warning text, then deletes with exclusion default", async () => {
    const fetchMock = mockApi({
      movies: [A],
      groups: [],
      deleteResult: [{ unitId: 1, titleId: 10, status: "deleted", message: "ok", freedBytes: 4_200_000_000 }],
    });
    renderPage();
    await userEvent.click(await screen.findByLabelText("Select Alpha"));
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/Alpha/)).toBeInTheDocument();
    expect(
      within(dialog).getByText("Files will be deleted through Radarr/Sonarr. This cannot be undone."),
    ).toBeInTheDocument();
    await waitFor(() => expect(within(dialog).getByLabelText("Add to import exclusions")).toBeChecked());
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
    await screen.findByText(/Deleted Alpha/);
    const call = fetchMock.mock.calls.find((c) => String(c[0]).endsWith("/delete"));
    expect(JSON.parse(String(call?.[1]?.body))).toEqual({
      unitIds: [1],
      wholeSeries: [],
      addExclusion: true,
    });
  });

  it("skipped outcome shows reason toast", async () => {
    mockApi({
      movies: [A],
      groups: [],
      deleteResult: [
        { unitId: 1, titleId: 10, status: "skipped", message: "No longer streaming", freedBytes: 0 },
      ],
    });
    renderPage();
    await userEvent.click(await screen.findByLabelText("Select Alpha"));
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
    expect(await screen.findByText(/No longer streaming/)).toBeInTheDocument();
  });

  it("series group collapses, offers whole series only when eligible, maps outcome by titleId", async () => {
    const mk = (id: number, season: number) =>
      unit({ unitId: id, titleId: 20, kind: "series", title: "Show", season, sizeBytes: 1e9 });
    const fetchMock = mockApi({
      movies: [],
      groups: [
        {
          titleId: 20,
          title: "Show",
          year: 2015,
          posterUrl: null,
          ended: true,
          wholeSeriesEligible: true,
          sizeBytes: 2e9,
          units: [mk(31, 1), mk(32, 2)],
        },
        {
          titleId: 21,
          title: "Other",
          year: 2016,
          posterUrl: null,
          ended: false,
          wholeSeriesEligible: false,
          sizeBytes: 1e9,
          units: [unit({ unitId: 41, titleId: 21, kind: "series", title: "Other", season: 1 })],
        },
      ],
      deleteResult: [{ unitId: null, titleId: 20, status: "deleted", message: "ok", freedBytes: 2e9 }],
    });
    renderPage();
    const toggle = await screen.findByRole("button", { name: /Show/ });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByLabelText("Select Show season 1")).not.toBeInTheDocument();
    await userEvent.click(toggle);
    expect(screen.getByLabelText("Select Show season 1")).toBeInTheDocument();
    expect(screen.getAllByLabelText("Delete whole series")).toHaveLength(1);
    await userEvent.click(screen.getByLabelText("Delete whole series"));
    expect(screen.getByText("1 selected · 2.0 GB")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
    await screen.findByText(/Deleted Show/);
    const call = fetchMock.mock.calls.find((c) => String(c[0]).endsWith("/delete"));
    expect(JSON.parse(String(call?.[1]?.body))).toMatchObject({ unitIds: [], wholeSeries: [20] });
  });

  it("refetch flipping a selected unit to likely_remove drops it from the delete body", async () => {
    const state: State = { movies: [A, C], groups: [], deleteResult: [] };
    const fetchMock = mockApi(state);
    renderPage();
    await userEvent.click(await screen.findByLabelText("Select Alpha"));
    await userEvent.click(screen.getByLabelText("Select Charlie"));
    expect(screen.getByText("2 selected · 5.2 GB")).toBeInTheDocument();
    // Alpha flips to likely_remove server-side; changing the sort refetches.
    state.movies = [{ ...A, verdict: "likely_remove" } as typeof A, C];
    await userEvent.selectOptions(screen.getByLabelText("Sort"), "title");
    await waitFor(() => expect(screen.getByText("1 selected · 1.0 GB")).toBeInTheDocument());
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).queryByText(/Alpha/)).not.toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(fetchMock.mock.calls.some((c) => String(c[0]).endsWith("/delete"))).toBe(true));
    const call = fetchMock.mock.calls.find((c) => String(c[0]).endsWith("/delete"));
    expect(JSON.parse(String(call?.[1]?.body))).toMatchObject({ unitIds: [3], wholeSeries: [] });
  });

  it("mobile renders cards and sticky bar", async () => {
    mockMatchMedia(true);
    mockApi({ movies: [A], groups: [] });
    renderPage();
    await screen.findByText("Alpha");
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    await userEvent.click(screen.getByText("Alpha"));
    expect(screen.getByLabelText("Select Alpha")).toBeChecked();
    expect(screen.getByTestId("selection-bar")).toHaveAttribute("data-sticky", "true");
  });

  it("desktop table view by default", async () => {
    mockApi({ movies: [A], groups: [] });
    renderPage();
    await screen.findByText("Alpha");
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(screen.getByText("4K HDR")).toBeInTheDocument();
    expect(screen.getAllByLabelText("verified").length).toBeGreaterThan(0);
  });
});
