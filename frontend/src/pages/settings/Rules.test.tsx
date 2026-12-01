import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { calls, json, stubFetch, wrap } from "../../test/render";
import Rules from "./Rules";

const general = {
  scanTime: "03:30",
  cacheTtlDays: 7,
  throttleRate: 1,
  addExclusion: false,
  authMethod: "forms",
  localBypass: false,
  allowedHosts: [],
  subtitleRuleEnabled: false,
  subtitleRuleDays: 30,
  mediaPathMappings: [],
};

function server(putResponse?: Response) {
  return stubFetch((u, i) => {
    if (!u.endsWith("/settings/general")) return;
    if (i?.method === "PUT") return putResponse ?? json(JSON.parse(String(i.body)));
    return json(general);
  });
}

async function loaded() {
  const ttl = await screen.findByLabelText("Cache TTL (days)");
  await waitFor(() => expect(ttl).toHaveValue(7));
  return ttl;
}

describe("Rules settings", () => {
  it("save disabled until dirty, then saves full general body", async () => {
    const fn = server();
    wrap(<Rules />);
    const ttl = await loaded();
    const save = screen.getByRole("button", { name: "Save" });
    expect(save).toBeDisabled();
    await userEvent.clear(ttl);
    await userEvent.type(ttl, "14");
    await userEvent.click(screen.getByLabelText("Add to import exclusions by default"));
    await userEvent.click(save);
    await waitFor(() => expect(calls(fn, "PUT", "/settings/general")).toHaveLength(1));
    expect(JSON.parse(String(calls(fn, "PUT", "/settings/general")[0][1]?.body))).toEqual({
      ...general,
      cacheTtlDays: 14,
      addExclusion: true,
    });
    await waitFor(() => expect(save).toBeDisabled());
  });

  it("validates bounds client side", async () => {
    server();
    wrap(<Rules />);
    const ttl = await loaded();
    await userEvent.clear(ttl);
    await userEvent.type(ttl, "31");
    expect(screen.getByText("Cache TTL must be between 1 and 30 days")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    await userEvent.clear(ttl);
    await userEvent.type(ttl, "7");
    const rate = screen.getByLabelText("Throttle (requests/sec)");
    await userEvent.clear(rate);
    await userEvent.type(rate, "0.1");
    expect(screen.getByText("Throttle must be between 0.2 and 5 requests/sec")).toBeInTheDocument();
  });

  it("shows the server 422 message", async () => {
    server(json({ detail: "throttle rate must be positive" }, 422));
    wrap(<Rules />);
    const ttl = await loaded();
    await userEvent.clear(ttl);
    await userEvent.type(ttl, "9");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("throttle rate must be positive");
  });

  it("subtitle rule fields validate and save", async () => {
    const fn = server();
    wrap(<Rules />);
    await loaded();
    const box = screen.getByLabelText("Flag movies without Hebrew subtitles");
    const days = screen.getByLabelText("Days");
    expect(box).not.toBeChecked();
    expect(days).toHaveValue(30);
    expect(
      screen.getByText("Bazarr has had 30 days to find subtitles. Hebrew-language movies are skipped."),
    ).toBeInTheDocument();
    await userEvent.clear(days);
    await userEvent.type(days, "0");
    expect(screen.getByText("Days must be between 1 and 3650")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    await userEvent.clear(days);
    await userEvent.type(days, "3651");
    expect(screen.getByText("Days must be between 1 and 3650")).toBeInTheDocument();
    await userEvent.clear(days);
    await userEvent.type(days, "45");
    expect(screen.queryByText("Days must be between 1 and 3650")).not.toBeInTheDocument();
    expect(screen.getByText(/Bazarr has had 45 days/)).toBeInTheDocument();
    await userEvent.click(box);
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls(fn, "PUT", "/settings/general")).toHaveLength(1));
    expect(JSON.parse(String(calls(fn, "PUT", "/settings/general")[0][1]?.body))).toEqual({
      ...general,
      subtitleRuleEnabled: true,
      subtitleRuleDays: 45,
    });
  });
});
