import { screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { mockMatchMedia } from "../test/setup";
import { json, stubFetch, wrap } from "../test/render";

afterEach(() => vi.unstubAllGlobals());

describe("routing", () => {
  it("root redirects to dashboard", async () => {
    mockMatchMedia(false);
    stubFetch(
      (u) => (u.endsWith("/auth/state") ? json({ authenticated: true, needsSetup: false }) : undefined),
      (u) => (u.endsWith("/dashboard") ? json({ totals: {}, sweeparr: {}, items: [], tools: [] }) : undefined),
      (u) => (u.endsWith("/tools") ? json([]) : undefined),
    );
    wrap(<App />);
    expect(await screen.findByTestId("dashboard-page")).toBeInTheDocument();
  });
});
