import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import ConfirmDialog from "./ConfirmDialog";

const items = [
  { key: "a", label: "Movie A (2020)", bytes: 4_200_000_000 },
  { key: "b", label: "Show B — Season 2", bytes: 1_000_000_000 },
];

describe("ConfirmDialog", () => {
  it("lists titles, total GB and warning text", () => {
    render(
      <ConfirmDialog items={items} defaultAddExclusion={false} onConfirm={() => {}} onCancel={() => {}} />,
    );
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(screen.getByText("Movie A (2020)")).toBeInTheDocument();
    expect(screen.getByText("Show B — Season 2")).toBeInTheDocument();
    expect(screen.getByText(/5\.2 GB/)).toBeInTheDocument();
    expect(
      screen.getByText("Files will be deleted through Radarr/Sonarr. This cannot be undone."),
    ).toBeInTheDocument();
  });

  it("passes the exclusion checkbox (default from settings) on confirm", async () => {
    const onConfirm = vi.fn();
    render(<ConfirmDialog items={items} defaultAddExclusion onConfirm={onConfirm} onCancel={() => {}} />);
    const box = screen.getByLabelText("Add to import exclusions");
    expect(box).toBeChecked();
    await userEvent.click(box);
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(onConfirm).toHaveBeenCalledWith(false);
  });

  it("custom title and button; no sizes for items without bytes", async () => {
    const onConfirm = vi.fn();
    render(
      <ConfirmDialog
        title="Confirm changes"
        confirmLabel="Save changes"
        items={[{ key: "x", label: "Dry run off" }]}
        warning="Check these changes."
        defaultAddExclusion={false}
        onConfirm={onConfirm}
        onCancel={() => {}}
      />,
    );
    expect(screen.getByRole("heading", { name: "Confirm changes" })).toBeInTheDocument();
    expect(screen.getByText("Dry run off")).toBeInTheDocument();
    expect(screen.queryByText(/GB/)).toBeNull();
    expect(screen.queryByLabelText("Add to import exclusions")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(onConfirm).toHaveBeenCalled();
  });
});
