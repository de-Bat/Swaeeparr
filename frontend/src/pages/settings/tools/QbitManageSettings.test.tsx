import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { calls, json, stubFetch, wrap } from "../../../test/render";
import QbitManageSettings from "./QbitManageSettings";

const YAML_WARNING = "Saving from Sweeparr removes comments from qbit_manage's config.yml.";
const BASE = "/tools/qbit_manage";

const values = {
  commands: { dry_run: true, recheck: false, share_limits: true },
  settings: { tracker_error_tag: "issue", private_tag: null, rem_unregistered_grace_minutes: 10 },
  share_limits: {
    noHL: { priority: 1, max_ratio: 2.5, max_seeding_time: "90d", cleanup: false, share_limit_action: "Default" },
  },
  recyclebin: { enabled: true, empty_after_x_days: 60 },
  orphaned: { empty_after_x_days: 60, exclude_patterns: ["**/.DS_Store"] },
};

const config = (ack: boolean) => ({
  url: "http://qbm:8080",
  apiKey: "********",
  username: null,
  password: null,
  enabled: true,
  needsLogin: false,
  yamlWarningAck: ack,
});

function server(ack = false) {
  return stubFetch(qbmHandler(ack));
}

function qbmHandler(ack: boolean) {
  let acked = ack;
  return (u: string, i?: RequestInit) => {
    if (u.endsWith(`${BASE}/settings`)) {
      if (i?.method === "PUT") return json({ values, mismatches: [] });
      return json({ values, writable: true, reason: null });
    }
    if (u.endsWith(`${BASE}/config`)) {
      if (i?.method === "PUT") {
        acked = acked || JSON.parse(String(i.body)).ackYamlWarning === true;
      }
      return json(config(acked));
    }
    if (u.endsWith(`${BASE}/status`))
      return json({
        reachable: true,
        version: "5.0.0",
        jobs: [
          { id: "recheck", name: "Recheck paused torrents", enabled: false, canToggle: false, canRun: true },
          { id: "share_limits", name: "Apply share limits", enabled: true, canToggle: false, canRun: true },
        ],
      });
    if (u.endsWith(`${BASE}/run`) && i?.method === "POST") return json({ message: "recheck: success" });
  };
}

const loaded = () => screen.findByLabelText("Dry run");

async function editGraceMinutes(value: string) {
  const grace = screen.getByLabelText("Unregistered grace (minutes)");
  await userEvent.clear(grace);
  await userEvent.type(grace, value);
}

describe("qbit_manage settings", () => {
  it("renders config sections, the share-limit group and the edit-elsewhere note", async () => {
    server();
    wrap(<QbitManageSettings />);
    await loaded();
    expect(await screen.findByText("Supported: 5.x")).toBeInTheDocument();
    for (const name of ["Commands", "Settings", "Recycle bin", "Orphaned files"])
      expect(screen.getByRole("group", { name })).toBeInTheDocument();
    const group = screen.getByRole("group", { name: "Share-limit group: noHL" });
    expect(within(group).getByLabelText("Max seeding time")).toHaveValue("90d");
    expect(within(group).getByLabelText("Share limit action")).toHaveValue("Default");
    expect(screen.getByText("Edit categories, trackers and no-hardlinks rules in qbit_manage")).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Open in qbit_manage" })[0]).toHaveAttribute("href", "http://qbm:8080");
  });

  it("qbit yaml warning shown once", async () => {
    const fn = server(false);
    wrap(<QbitManageSettings />);
    await loaded();
    await editGraceMinutes("15");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(YAML_WARNING)).toBeInTheDocument();
    expect(calls(fn, "PUT", `${BASE}/settings`)).toHaveLength(0);
    await userEvent.click(within(dialog).getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(calls(fn, "PUT", `${BASE}/settings`)).toHaveLength(1));
    const ack = JSON.parse(String(calls(fn, "PUT", `${BASE}/config`)[0][1]?.body));
    // the whole config goes back (masked secrets are kept by the server) plus the acknowledgement
    expect(ack).toEqual({ url: "http://qbm:8080", apiKey: "********", username: null, password: null, enabled: true, ackYamlWarning: true });
    expect(JSON.parse(String(calls(fn, "PUT", `${BASE}/settings`)[0][1]?.body)).changes).toEqual({
      settings: { rem_unregistered_grace_minutes: 15 },
    });

    await editGraceMinutes("20");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls(fn, "PUT", `${BASE}/settings`)).toHaveLength(2));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(calls(fn, "PUT", `${BASE}/config`)).toHaveLength(1);
  });

  it("no yaml warning once acknowledged", async () => {
    const fn = server(true);
    wrap(<QbitManageSettings />);
    await loaded();
    await waitFor(() => expect(calls(fn, "GET", `${BASE}/config`).length).toBeGreaterThan(0));
    await editGraceMinutes("15");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls(fn, "PUT", `${BASE}/settings`)).toHaveLength(1));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("time fields keep text and turn plain numbers into numbers", async () => {
    const fn = server(true);
    wrap(<QbitManageSettings />);
    await loaded();
    const field = within(screen.getByRole("group", { name: "Share-limit group: noHL" })).getByLabelText("Max seeding time");
    await userEvent.clear(field);
    await userEvent.type(field, "-1");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls(fn, "PUT", `${BASE}/settings`)).toHaveLength(1));
    expect(JSON.parse(String(calls(fn, "PUT", `${BASE}/settings`)[0][1]?.body)).changes).toEqual({
      share_limits: { noHL: { max_seeding_time: -1 } },
    });
  });

  it("command run dialog lists commands and runs one", async () => {
    const fn = server(true);
    wrap(<QbitManageSettings />);
    await loaded();
    await userEvent.click(await screen.findByRole("button", { name: "Run commands" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Recheck paused torrents")).toBeInTheDocument();
    expect(within(dialog).getByText("Apply share limits")).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Run Recheck paused torrents" }));
    expect(await within(dialog).findByText("recheck: success")).toBeInTheDocument();
    expect(JSON.parse(String(calls(fn, "POST", `${BASE}/run`)[0][1]?.body))).toEqual({ jobId: "recheck" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("run that needs confirm shows the texts and resends them", async () => {
    const TEXT = "Running Apply share limits now: dry run is off, so qbit_manage will really apply share limits";
    const fn = stubFetch(
      (u, i) => {
        if (u.endsWith(`${BASE}/run`) && i?.method === "POST") {
          const body = JSON.parse(String(i.body));
          return body.confirmed ? json({ message: "share_limits: success" }) : json({ needsConfirm: [TEXT] }, 409);
        }
      },
      qbmHandler(true),
    );
    wrap(<QbitManageSettings />);
    await loaded();
    await userEvent.click(await screen.findByRole("button", { name: "Run commands" }));
    await userEvent.click(await screen.findByRole("button", { name: "Run Apply share limits" }));
    expect(await screen.findByText(TEXT)).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Run now" }));
    expect(await screen.findByText("share_limits: success")).toBeInTheDocument();
    const bodies = calls(fn, "POST", `${BASE}/run`).map(([, init]) => JSON.parse(String(init?.body)));
    expect(bodies).toEqual([{ jobId: "share_limits" }, { jobId: "share_limits", confirmed: [TEXT] }]);
  });

  it("run refused for an unsupported version shows the reason", async () => {
    stubFetch(
      (u, i) =>
        u.endsWith(`${BASE}/run`) && i?.method === "POST"
          ? json({ readOnly: "qbit_manage 6.0.0 is not supported by this Sweeparr — use qbit_manage directly" }, 409)
          : undefined,
      qbmHandler(true),
    );
    wrap(<QbitManageSettings />);
    await loaded();
    await userEvent.click(await screen.findByRole("button", { name: "Run commands" }));
    await userEvent.click(await screen.findByRole("button", { name: "Run Recheck paused torrents" }));
    expect(await screen.findByText(/6.0.0 is not supported/)).toBeInTheDocument();
  });
});
