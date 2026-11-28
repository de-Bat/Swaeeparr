import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { mockMatchMedia } from "../test/setup";
import Library from "./Library";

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
    local: { res: "HD", hdr: false, hebrewSubs: true },
    offer: null,
    checks: [],
    verdict: "keep",
    reason: "Not in Hebrew on any service",
    neverSuggest: false,
    userConfirmed: false,
    ...over,
  };
}

function mockApi(units: unknown[]) {
  const fn = vi.fn(async (url: string, init?: RequestInit) => {
    void init;
    if (url.includes("/library")) return new Response(JSON.stringify(units));
    return new Response(JSON.stringify({}));
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

function renderPage(initial = "/library") {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[initial]}>
        <Library />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const called = (fn: ReturnType<typeof mockApi>, part: string) =>
  fn.mock.calls.some(([u]) => String(u).includes(part));

afterEach(() => mockMatchMedia(false));

describe("Library page", () => {
  it("library shows keep reason", async () => {
    mockApi([
      unit({}),
      unit({
        unitId: 2,
        titleId: 11,
        title: "Bravo",
        verdict: "not_candidate",
        reason: "Not available on a subscribed service",
      }),
    ]);
    renderPage();
    expect(await screen.findByText("Not in Hebrew on any service")).toBeInTheDocument();
    expect(screen.getByText("Not available on a subscribed service")).toBeInTheDocument();
    expect(within(screen.getByRole("table")).getByText("Keep")).toBeInTheDocument();
  });

  it("reads q from the URL and keeps the search box in sync", async () => {
    const fn = mockApi([unit({})]);
    renderPage("/library?q=alp");
    const box = screen.getByLabelText("Filter library");
    expect(box).toHaveValue("alp");
    await screen.findByText("Alpha");
    expect(called(fn, "q=alp")).toBe(true);
    await userEvent.clear(box);
    await userEvent.type(box, "br");
    await waitFor(() => expect(called(fn, "q=br")).toBe(true));
  });

  it("verdict filter is sent to the API", async () => {
    const fn = mockApi([unit({})]);
    renderPage();
    await screen.findByText("Alpha");
    await userEvent.selectOptions(screen.getByLabelText("Verdict"), "keep");
    await waitFor(() => expect(called(fn, "verdict=keep")).toBe(true));
  });

  it("never-suggest toggle posts the new value", async () => {
    const fn = mockApi([unit({})]);
    renderPage();
    await userEvent.click(await screen.findByRole("checkbox", { name: "Never suggest Alpha" }));
    await waitFor(() => {
      const call = fn.mock.calls.find(([u]) => String(u).endsWith("/units/1/never-suggest"));
      expect(call).toBeTruthy();
      expect(JSON.parse(String(call?.[1]?.body))).toEqual({ value: true });
    });
  });

  it("checkbox reflects the server neverSuggest value", async () => {
    mockApi([unit({ neverSuggest: true })]);
    renderPage();
    expect(await screen.findByRole("checkbox", { name: "Never suggest Alpha" })).toBeChecked();
  });

  it("renders cards on mobile", async () => {
    mockMatchMedia(true);
    mockApi([unit({})]);
    renderPage();
    await screen.findByText("Alpha");
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });
});
