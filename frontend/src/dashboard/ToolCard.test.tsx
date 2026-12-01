import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import ToolCard from "./ToolCard";
import type { DashboardTool } from "./types";

const job = (id: string, name: string) => ({ id, name, enabled: true, canToggle: true, canRun: true });
const tool = (jobs: ReturnType<typeof job>[]): DashboardTool => ({
  id: "qbit_manage",
  name: "qbit_manage",
  at: null,
  summary: null,
  error: null,
  status: {
    reachable: true, version: "1", supported: true, writable: true, dryRun: false, running: false,
    lastRun: null, nextRun: null, lastResult: null, jobs, error: null,
  },
});

function setup(jobs: ReturnType<typeof job>[]) {
  const onRun = vi.fn();
  render(
    <MemoryRouter>
      <ToolCard tool={tool(jobs)} onRun={onRun} onToggleJob={vi.fn()} />
    </MemoryRouter>,
  );
  return onRun;
}

describe("ToolCard run now", () => {
  it("single runnable job sends its jobId", async () => {
    const onRun = setup([job("a", "Alpha")]);
    await userEvent.click(screen.getByRole("button", { name: /run now/i }));
    expect(onRun).toHaveBeenCalledWith("qbit_manage", "a");
  });

  it("multi-job menu runs one job or all enabled", async () => {
    const onRun = setup([job("a", "Alpha"), job("b", "Beta")]);
    await userEvent.click(screen.getByRole("button", { name: /run now/i }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Beta" }));
    expect(onRun).toHaveBeenLastCalledWith("qbit_manage", "b");
    await userEvent.click(screen.getByRole("button", { name: /run now/i }));
    await userEvent.click(screen.getByRole("menuitem", { name: "All enabled jobs" }));
    expect(onRun).toHaveBeenLastCalledWith("qbit_manage");
  });
});
