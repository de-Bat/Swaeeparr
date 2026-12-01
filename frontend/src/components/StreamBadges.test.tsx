import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import StreamBadges from "./StreamBadges";

describe("StreamBadges", () => {
  it("badges render presentation and link", () => {
    render(
      <StreamBadges
        badges={[
          { service: "Netflix", presentation: "UHD", url: "https://n.example/1" },
          { service: "Disney+", presentation: null, url: null },
        ]}
      />,
    );
    const link = screen.getByRole("link", { name: /Netflix/ });
    expect(link).toHaveAttribute("href", "https://n.example/1");
    expect(link).toHaveTextContent("Netflix 4K");
    expect(screen.queryByRole("link", { name: /Disney/ })).toBeNull();
    expect(screen.getByText("Disney+")).toBeInTheDocument();
  });
});
