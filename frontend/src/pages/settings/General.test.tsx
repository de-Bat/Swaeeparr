import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { calls, json, stubFetch, wrap } from "../../test/render";
import General from "./General";

const general = {
  scanTime: "03:30",
  cacheTtlDays: 7,
  throttleRate: 1,
  addExclusion: false,
  authMethod: "forms",
  localBypass: false,
  allowedHosts: [],
};
const WARNING = "Anyone who can reach Sweeparr can delete files.";

function server(putResponse?: Response) {
  return stubFetch((u, i) => {
    if (u.endsWith("/settings/general/apikey/regenerate") && i?.method === "POST")
      return json({ apiKey: "newkey456" });
    if (u.endsWith("/settings/general/apikey")) return json({ apiKey: "abc123" });
    if (u.endsWith("/settings/general")) {
      if (i?.method === "PUT") return putResponse ?? json(JSON.parse(String(i.body)));
      return json(general);
    }
    if (u.endsWith("/system/status")) return json({ appName: "Sweeparr", version: "1.0" });
  });
}

async function loaded() {
  const scan = await screen.findByLabelText("Scan time");
  await waitFor(() => expect(scan).toHaveValue("03:30"));
  return scan;
}

describe("General settings", () => {
  it("port is read-only", async () => {
    server();
    wrap(<General />);
    await loaded();
    const port = screen.getByLabelText("Port");
    expect(port).toHaveValue("7979");
    expect(port).toHaveAttribute("readonly");
  });

  it("save disabled until dirty; saves general", async () => {
    const fn = server();
    wrap(<General />);
    const scan = await loaded();
    const save = screen.getByRole("button", { name: "Save" });
    expect(save).toBeDisabled();
    await userEvent.clear(scan);
    await userEvent.type(scan, "04:15");
    await userEvent.click(save);
    await waitFor(() => expect(calls(fn, "PUT", "/settings/general")).toHaveLength(1));
    expect(JSON.parse(String(calls(fn, "PUT", "/settings/general")[0][1]?.body))).toEqual({
      ...general,
      scanTime: "04:15",
    });
    await waitFor(() => expect(save).toBeDisabled());
  });

  it("shows the server 422 message", async () => {
    server(json({ detail: "scan time must be HH:MM" }, 422));
    wrap(<General />);
    const scan = await loaded();
    await userEvent.clear(scan);
    await userEvent.type(scan, "04:15");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("scan time must be HH:MM");
  });

  it("warns when auth none or local bypass", async () => {
    server();
    wrap(<General />);
    await loaded();
    expect(screen.queryByText(WARNING)).not.toBeInTheDocument();
    await userEvent.click(screen.getByLabelText("Local bypass"));
    expect(screen.getByText(WARNING)).toBeInTheDocument();
    await userEvent.click(screen.getByLabelText("Local bypass"));
    expect(screen.queryByText(WARNING)).not.toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Authentication"), "none");
    expect(screen.getByText(WARNING)).toBeInTheDocument();
  });

  it("allowed hosts: comma-separated text saved as a list", async () => {
    const fn = server();
    wrap(<General />);
    await loaded();
    expect(
      screen.getByText("Hostnames allowed when login is off or local addresses skip login"),
    ).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Allowed hosts"), "sweeparr.lan, nas.local ,");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls(fn, "PUT", "/settings/general")).toHaveLength(1));
    expect(JSON.parse(String(calls(fn, "PUT", "/settings/general")[0][1]?.body)).allowedHosts).toEqual([
      "sweeparr.lan",
      "nas.local",
    ]);
  });

  it("api key masked, show, copy, regenerate with confirm", async () => {
    const fn = server();
    const writeText = vi.fn(async () => {});
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });
    wrap(<General />);
    await loaded();
    const key = screen.getByLabelText("API key");
    await waitFor(() => expect(key).toHaveValue("********"));
    await userEvent.click(screen.getByRole("button", { name: "Show" }));
    expect(key).toHaveValue("abc123");
    await userEvent.click(screen.getByRole("button", { name: "Copy" }));
    expect(writeText).toHaveBeenCalledWith("abc123");

    await userEvent.click(screen.getByRole("button", { name: "Regenerate" }));
    expect(calls(fn, "POST", "/settings/general/apikey/regenerate")).toHaveLength(0);
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(calls(fn, "POST", "/settings/general/apikey/regenerate")).toHaveLength(0);
    await userEvent.click(screen.getByRole("button", { name: "Regenerate" }));
    await userEvent.click(screen.getByRole("button", { name: "Confirm regenerate" }));
    await waitFor(() => expect(key).toHaveValue("newkey456"));
    expect(calls(fn, "POST", "/settings/general/apikey/regenerate")).toHaveLength(1);
  });

  it("theme select mirrors the header toggle storage", async () => {
    server();
    wrap(<General />);
    await loaded();
    await userEvent.selectOptions(screen.getByLabelText("Theme"), "light");
    expect(localStorage.getItem("theme")).toBe("light");
    expect(document.documentElement.dataset.theme).toBe("light");
  });
});
