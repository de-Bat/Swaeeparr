import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import SelectionBar from "./SelectionBar";

describe("SelectionBar", () => {
  it("shows count and GB", () => {
    render(<SelectionBar count={2} bytes={5_200_000_000} onDelete={() => {}} />);
    expect(screen.getByText("2 selected · 5.2 GB")).toBeInTheDocument();
  });

  it("is hidden with nothing selected and fires delete", async () => {
    const onDelete = vi.fn();
    const { rerender } = render(<SelectionBar count={0} bytes={0} onDelete={onDelete} />);
    expect(screen.queryByTestId("selection-bar")).not.toBeInTheDocument();
    rerender(<SelectionBar count={1} bytes={1e9} onDelete={onDelete} sticky />);
    expect(screen.getByTestId("selection-bar")).toHaveAttribute("data-sticky", "true");
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(onDelete).toHaveBeenCalled();
  });
});
