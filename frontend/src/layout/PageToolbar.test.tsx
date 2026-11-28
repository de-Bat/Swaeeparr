import { faRotate } from "@fortawesome/free-solid-svg-icons";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import PageToolbar from "./PageToolbar";

describe("PageToolbar", () => {
  it("renders buttons with labels, fires onClick and shows right content", async () => {
    const onClick = vi.fn();
    render(
      <PageToolbar
        buttons={[{ icon: faRotate, label: "Scan", onClick, active: true }]}
        right={<span>filters</span>}
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: "Scan" }));
    expect(onClick).toHaveBeenCalled();
    expect(screen.getByText("filters")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Scan" })).toHaveAttribute("aria-pressed", "true");
  });
});
