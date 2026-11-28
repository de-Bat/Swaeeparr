import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import Login from "./Login";

function mockFetch(needsSetup: boolean) {
  const fn = vi.fn(async (url: string) => {
    if (url.endsWith("/auth/state")) {
      return new Response(JSON.stringify({ needsSetup, authenticated: false, method: "forms" }));
    }
    return new Response('{"ok":true}');
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

function renderLogin() {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={["/login"]}>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route path="/candidates" element={<div>home</div>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("Login", () => {
  it("shows create-account form on first run and posts setup", async () => {
    const fetchMock = mockFetch(true);
    renderLogin();
    await screen.findByRole("heading", { name: "Create account" });
    await userEvent.type(screen.getByLabelText("Username"), "owner");
    await userEvent.type(screen.getByLabelText("Password"), "pw12345");
    await userEvent.type(screen.getByLabelText("Confirm password"), "pw12345");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    await screen.findByText("home");
    expect(fetchMock.mock.calls.some((c) => c[0].endsWith("/auth/setup"))).toBe(true);
  });

  it("rejects mismatched passwords", async () => {
    mockFetch(true);
    renderLogin();
    await screen.findByRole("heading", { name: "Create account" });
    await userEvent.type(screen.getByLabelText("Username"), "owner");
    await userEvent.type(screen.getByLabelText("Password"), "a");
    await userEvent.type(screen.getByLabelText("Confirm password"), "b");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("do not match");
  });

  it("shows normal sign-in and posts login", async () => {
    const fetchMock = mockFetch(false);
    renderLogin();
    await screen.findByRole("heading", { name: "Sign in" });
    expect(screen.queryByLabelText("Confirm password")).not.toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Username"), "owner");
    await userEvent.type(screen.getByLabelText("Password"), "pw");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() =>
      expect(fetchMock.mock.calls.some((c) => c[0].endsWith("/auth/login"))).toBe(true),
    );
  });
});
