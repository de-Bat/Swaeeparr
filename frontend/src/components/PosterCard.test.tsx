import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import PosterCard from "./PosterCard";

describe("PosterCard", () => {
  it("renders title, year, poster and fires onClick", async () => {
    const onClick = vi.fn();
    render(
      <PosterCard title="Dune" year={2021} posterUrl="/p.jpg" selected onClick={onClick}>
        <span>body</span>
      </PosterCard>,
    );
    expect(screen.getByText("Dune")).toBeInTheDocument();
    expect(screen.getByText("2021")).toBeInTheDocument();
    expect(screen.getByAltText("Dune poster")).toHaveAttribute("src", "/p.jpg");
    expect(screen.getByText("body")).toBeInTheDocument();
    await userEvent.click(screen.getByText("Dune"));
    expect(onClick).toHaveBeenCalled();
  });
});
