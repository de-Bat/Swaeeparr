import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import History from "./History";

function row(over: Record<string, unknown>) {
  return {
    id: 1,
    at: "2026-11-20T10:00:00Z",
    titleName: "Alpha",
    season: null,
    sizeBytes: 4_200_000_000,
    serviceName: "Netflix",
    actions: ["Deleted from Radarr"],
    warnings: [],
    ...over,
  };
}

function mockApi(total = 2) {
  const fn = vi.fn(async (url: string) => {
    const page = Number(/page=(\d+)/.exec(url)?.[1] ?? 1);
    const items =
      page === 1
        ? [row({}), row({ id: 2, titleName: "Bravo", season: 2, warnings: ["Exclusion not added"] })]
        : [row({ id: 3, titleName: "Charlie" })];
    return new Response(JSON.stringify({ items, total, page, pageSize: 50 }));
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

function renderPage() {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <History />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("History page", () => {
  it("history renders warning icon when warnings", async () => {
    mockApi();
    renderPage();
    await screen.findByText("Bravo");
    expect(screen.getAllByRole("img", { name: "Warnings" })).toHaveLength(1);
    expect(screen.getByText("Season 2")).toBeInTheDocument();
    expect(screen.getAllByText("4.2 GB")).toHaveLength(2);
    expect(screen.getByTitle("Exclusion not added")).toBeInTheDocument();
  });

  it("requests pageSize 50 and pages with Next/Prev", async () => {
    const fn = mockApi(51);
    renderPage();
    await screen.findByText("Alpha");
    expect(String(fn.mock.calls[0][0])).toContain("pageSize=50");
    expect(screen.getByRole("button", { name: "Prev" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Next" }));
    await screen.findByText("Charlie");
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Prev" }));
    await waitFor(() => expect(screen.getByText("Alpha")).toBeInTheDocument());
  });
});
