import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { apiGet, setUnauthorizedHandler } from "../api";
import { mockMatchMedia } from "../test/setup";
import Layout from "./Layout";

function Where() {
  const loc = useLocation();
  return <div data-testid="where">{loc.pathname + loc.search}</div>;
}

function renderLayout(path = "/candidates") {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route element={<Layout />}>
            <Route path="*" element={<Where />} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("Layout desktop", () => {
  beforeEach(() => mockMatchMedia(false));

  it("renders five sidebar items", () => {
    renderLayout();
    const nav = screen.getByRole("navigation");
    for (const name of ["Dashboard", "Candidates", "Library", "History", "Settings", "System"]) {
      expect(nav).toHaveTextContent(name);
    }
    expect(screen.getByRole("link", { name: /candidates/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /library/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /history/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /settings/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /system/i })).toBeInTheDocument();
  });

  it("lists Tools entries only for enabled tools", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(
          JSON.stringify([
            { id: "cleanuparr", name: "Cleanuparr", enabled: true, configured: true },
            { id: "qbit_manage", name: "qbit_manage", enabled: false, configured: false },
          ]),
        ),
      ),
    );
    renderLayout();
    await userEvent.click(screen.getByRole("button", { name: /settings/i }));
    const link = await screen.findByRole("link", { name: "Cleanuparr" });
    expect(link).toHaveAttribute("href", "/settings/tools/cleanuparr");
    expect(screen.queryByRole("link", { name: "qbit_manage" })).toBeNull();
    vi.unstubAllGlobals();
  });

  it("expands Settings and System sub-items", async () => {
    renderLayout();
    await userEvent.click(screen.getByRole("button", { name: /settings/i }));
    for (const name of ["Connect", "Subscriptions", "Rules", "General"]) {
      expect(screen.getByRole("link", { name })).toBeInTheDocument();
    }
    await userEvent.click(screen.getByRole("button", { name: /system/i }));
    expect(screen.getByRole("link", { name: "Tasks" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Status" })).toBeInTheDocument();
  });

  it("search submit navigates to library with q", async () => {
    renderLayout();
    await userEvent.type(screen.getByRole("searchbox"), "dune{enter}");
    expect(screen.getByTestId("where")).toHaveTextContent("/library?q=dune");
  });

  it("theme toggle stores localStorage.theme", async () => {
    renderLayout();
    await userEvent.click(screen.getByRole("button", { name: /switch to light/i }));
    expect(localStorage.getItem("theme")).toBe("light");
    expect(document.documentElement.dataset.theme).toBe("light");
  });
});

describe("Layout mobile", () => {
  beforeEach(() => mockMatchMedia(true));

  it("mobile: sidebar hidden until hamburger clicked", async () => {
    renderLayout();
    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /open menu/i }));
    expect(screen.getByRole("navigation")).toBeInTheDocument();
  });

  it("drawer closes after navigation", async () => {
    renderLayout();
    await userEvent.click(screen.getByRole("button", { name: /open menu/i }));
    await userEvent.click(screen.getByRole("link", { name: /history/i }));
    expect(screen.getByTestId("where")).toHaveTextContent("/history");
    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
  });
});

describe("api", () => {
  it("401 redirects to login", async () => {
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 401 })));
    await expect(apiGet("/candidates")).rejects.toMatchObject({ status: 401 });
    await waitFor(() => expect(handler).toHaveBeenCalledTimes(1));
  });

  it("401 from /auth/state does not redirect", async () => {
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 401 })));
    await expect(apiGet("/auth/state")).rejects.toBeDefined();
    expect(handler).not.toHaveBeenCalled();
  });

  it("non-GET sends CSRF header and json content type", async () => {
    const fetchMock = vi.fn(async () => new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    const { apiSend } = await import("../api");
    await apiSend("POST", "/auth/login", { username: "a", password: "b" });
    const init = (fetchMock.mock.calls[0] as unknown as [string, RequestInit])[1];
    expect(init.headers).toMatchObject({
      "X-Sweeparr-Request": "1",
      "Content-Type": "application/json",
    });
    expect(init.credentials).toBe("include");
  });
});
