import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { calls, json, stubFetch, wrap } from "../../../test/render";
import CleanuparrSettings from "./CleanuparrSettings";

const DRY_RUN_TEXT =
  "Dry run off: Cleanuparr will really remove downloads from your arrs and download clients, and purges its stored dry-run history";
const READ_ONLY = "Cleanuparr 3.x is not supported by this Sweeparr — edit in Cleanuparr";

const values = {
  general: {
    dryRun: true,
    httpTimeout: 100,
    httpCertificateValidation: "Enabled",
    ignoredDownloads: ["keep-me"],
    log: { level: "Information", rollingSizeMB: 10 },
  },
  queue_cleaner: {
    enabled: true,
    cronExpression: "0 0/5 * * * ?",
    failedImport: { maxStrikes: 3, deletePrivate: false },
  },
};

const PATH = "/tools/cleanuparr/settings";

function server(opts: { writable?: boolean; reason?: string | null; put?: (body: any, n: number) => Response } = {}) {
  let puts = 0;
  return stubFetch((u, i) => {
    if (u.endsWith(PATH)) {
      if (i?.method === "PUT") return opts.put?.(JSON.parse(String(i.body)), ++puts) ?? json({ values, mismatches: [] });
      return json({ values, writable: opts.writable ?? true, reason: opts.reason ?? null });
    }
    if (u.endsWith("/tools/cleanuparr/status")) return json({ reachable: true, version: "2.11.3", jobs: [] });
    if (u.endsWith("/tools/cleanuparr/config"))
      return json({ url: "http://cleanuparr:11011", apiKey: "********", enabled: true, needsLogin: false });
  });
}

const loaded = () => screen.findByLabelText("Dry run");

describe("Cleanuparr settings", () => {
  it("renders the header and one fieldset per section with labels and help", async () => {
    server();
    wrap(<CleanuparrSettings />);
    await loaded();
    expect(await screen.findByText("Version 2.11.3")).toBeInTheDocument();
    expect(screen.getByText("Supported: 2.x")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open in Cleanuparr" })).toHaveAttribute("href", "http://cleanuparr:11011");
    const general = screen.getByRole("group", { name: "General" });
    expect(within(general).getByLabelText("HTTP timeout (seconds)")).toHaveValue(100);
    expect(within(general).getByText(/Simulate cleaning/)).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Queue cleaner" })).toBeInTheDocument();
    expect(screen.getByLabelText("Ignored downloads", { selector: "#general-ignoredDownloads" })).toHaveValue("keep-me");
    // only exposed sections are rendered
    expect(screen.queryByRole("group", { name: "Malware blocker" })).toBeNull();
  });

  it("read-only banner disables inputs", async () => {
    server({ writable: false, reason: READ_ONLY });
    wrap(<CleanuparrSettings />);
    await loaded();
    expect(screen.getByText(READ_ONLY)).toBeInTheDocument();
    for (const el of screen.getAllByRole("checkbox")) expect(el).toBeDisabled();
    for (const el of screen.getAllByRole("spinbutton")) expect(el).toBeDisabled();
    for (const el of screen.getAllByRole("textbox")) expect(el).toBeDisabled();
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  });

  it("sends only changed fields", async () => {
    const fn = server();
    wrap(<CleanuparrSettings />);
    await loaded();
    const timeout = screen.getByLabelText("HTTP timeout (seconds)");
    await userEvent.clear(timeout);
    await userEvent.type(timeout, "200");
    // an edit put back to the server value is not sent
    const cron = screen.getByLabelText("Schedule (cron)", { selector: "#queue_cleaner-cronExpression" });
    await userEvent.type(cron, "x");
    await userEvent.type(cron, "{backspace}");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls(fn, "PUT", PATH)).toHaveLength(1));
    expect(JSON.parse(String(calls(fn, "PUT", PATH)[0][1]?.body))).toEqual({
      changes: { general: { httpTimeout: 200 } },
      confirmed: [],
    });
  });

  it("blocks save while a number field is empty", async () => {
    server();
    wrap(<CleanuparrSettings />);
    await loaded();
    await userEvent.clear(screen.getByLabelText("HTTP timeout (seconds)"));
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  });

  it("destructive change asks confirm then saves", async () => {
    const fn = server({
      put: (_body, n) =>
        n === 1 ? json({ needsConfirm: [DRY_RUN_TEXT] }, 409) : json({ values: { ...values, general: { ...values.general, dryRun: false } }, mismatches: [] }),
    });
    wrap(<CleanuparrSettings />);
    await userEvent.click(await loaded());
    const save = screen.getByRole("button", { name: "Save" });
    await userEvent.click(save);
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(DRY_RUN_TEXT)).toBeInTheDocument();
    expect(calls(fn, "PUT", PATH)).toHaveLength(1);
    await userEvent.click(within(dialog).getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(calls(fn, "PUT", PATH)).toHaveLength(2));
    expect(JSON.parse(String(calls(fn, "PUT", PATH)[1][1]?.body))).toEqual({
      changes: { general: { dryRun: false } },
      confirmed: [DRY_RUN_TEXT],
    });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await waitFor(() => expect(save).toBeDisabled());
  });

  it("cancelling the confirm does not save", async () => {
    const fn = server({ put: () => json({ needsConfirm: [DRY_RUN_TEXT] }, 409) });
    wrap(<CleanuparrSettings />);
    await userEvent.click(await loaded());
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(calls(fn, "PUT", PATH)).toHaveLength(1);
    expect(screen.getByLabelText("Dry run")).not.toBeChecked();
  });

  it("mismatch shown after save", async () => {
    server({
      put: () =>
        json({
          values: { ...values, queue_cleaner: { ...values.queue_cleaner, cronExpression: "0 0/10 * * * ?" } },
          mismatches: ["queue_cleaner.cronExpression"],
        }),
    });
    wrap(<CleanuparrSettings />);
    await loaded();
    const cron = screen.getByLabelText("Schedule (cron)", { selector: "#queue_cleaner-cronExpression" });
    await userEvent.clear(cron);
    await userEvent.type(cron, "0 0/7 * * * ?");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("queue_cleaner.cronExpression: tool stored 0 0/10 * * * ?")).toBeInTheDocument();
    expect(cron).toHaveValue("0 0/10 * * * ?");
  });

  it("a read-only answer on save shows the banner", async () => {
    server({ put: () => json({ readOnly: READ_ONLY }, 409) });
    wrap(<CleanuparrSettings />);
    await userEvent.click(await loaded());
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText(READ_ONLY)).toBeInTheDocument();
    expect(screen.getByLabelText("Dry run")).toBeDisabled();
  });

  it("shows the server 422 message", async () => {
    server({ put: () => json({ detail: "Changes don't match Cleanuparr settings: general.x" }, 422) });
    wrap(<CleanuparrSettings />);
    await userEvent.click(await loaded());
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Changes don't match Cleanuparr settings: general.x");
  });
});
