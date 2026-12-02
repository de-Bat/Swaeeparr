import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { calls, json, stubFetch, wrap } from "../../test/render";
import Connect from "./Connect";

const conn = (url: string | null, apiKey: string | null) => json({ url, apiKey });

const toolList = [
  { id: "cleanuparr", name: "Cleanuparr", enabled: false, configured: false },
  { id: "qbit_manage", name: "qbit_manage", enabled: false, configured: false },
];
const toolCfg = (needsLogin: boolean, over = {}) => ({
  url: null,
  apiKey: null,
  username: null,
  password: null,
  enabled: false,
  needsLogin,
  ...over,
});

function toolsHandler(u: string, i?: RequestInit) {
  const method = i?.method ?? "GET";
  if (method === "GET" && u.endsWith("/tools")) return json(toolList);
  if (method === "GET" && u.endsWith("/tools/cleanuparr/config")) return json(toolCfg(true, { url: "http://c:11011", apiKey: "********" }));
  if (method === "GET" && u.endsWith("/tools/qbit_manage/config")) return json(toolCfg(false));
  if (method === "PUT" && u.includes("/tools/")) return json(toolCfg(true, JSON.parse(String(i?.body))));
}

function server(extra?: (url: string, init?: RequestInit) => Response | undefined) {
  return stubFetch(
    (u, i) => extra?.(u, i),
    toolsHandler,
    (u, i) => {
      if ((i?.method ?? "GET") === "GET" && u.includes("/settings/connections/")) {
        if (u.endsWith("/radarr")) return conn("http://radarr:7878", "********");
        return conn(null, null);
      }
    },
    (u, i) => {
      if (i?.method === "PUT" && u.includes("/settings/connections/")) return conn("x", "********");
    },
  );
}

const card = (name: string) => screen.getByRole("group", { name });

async function radarrLoaded() {
  const radarr = await screen.findByRole("group", { name: "Radarr" });
  await waitFor(() => expect(within(radarr).getByLabelText("URL")).toHaveValue("http://radarr:7878"));
  return radarr;
}

describe("Connect settings", () => {
  it("test button shows server message", async () => {
    server((u, i) => {
      if (i?.method === "POST" && u.endsWith("/connections/radarr/test"))
        return json({ ok: false, message: "Connection refused" });
    });
    wrap(<Connect />);
    const radarr = await radarrLoaded();
    await userEvent.click(within(radarr).getByRole("button", { name: "Test" }));
    expect(await within(radarr).findByText("Connection refused")).toBeInTheDocument();
    expect(within(radarr).getByRole("img", { name: "failed" })).toBeInTheDocument();
  });

  it("test button shows success tick", async () => {
    server((u, i) => {
      if (i?.method === "POST" && u.endsWith("/connections/radarr/test"))
        return json({ ok: true, message: "Radarr 5.0" });
    });
    wrap(<Connect />);
    const radarr = await radarrLoaded();
    await userEvent.click(within(radarr).getByRole("button", { name: "Test" }));
    expect(await within(radarr).findByText("Radarr 5.0")).toBeInTheDocument();
    expect(within(radarr).getByRole("img", { name: "ok" })).toBeInTheDocument();
  });

  it("save disabled until dirty", async () => {
    const fn = server();
    wrap(<Connect />);
    const radarr = await radarrLoaded();
    const save = screen.getByRole("button", { name: "Save" });
    expect(save).toBeDisabled();
    await userEvent.type(within(radarr).getByLabelText("URL"), "/x");
    expect(save).toBeEnabled();
    await userEvent.click(save);
    await waitFor(() => expect(save).toBeDisabled());
    expect(calls(fn, "PUT", "/settings/connections/radarr")).toHaveLength(1);
  });

  it("masked key not overwritten on save", async () => {
    const fn = server();
    wrap(<Connect />);
    const radarr = await radarrLoaded();
    await userEvent.type(within(radarr).getByLabelText("URL"), "9");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls(fn, "PUT", "/settings/connections/radarr")).toHaveLength(1));
    const body = JSON.parse(String(calls(fn, "PUT", "/settings/connections/radarr")[0][1]?.body));
    expect(body).toEqual({ url: "http://radarr:78789", apiKey: "********" });
    // untouched connections are not written
    expect(calls(fn, "PUT", "/settings/connections/sonarr")).toHaveLength(0);
  });

  it("marks required services and TMDB has key only", async () => {
    server();
    wrap(<Connect />);
    await radarrLoaded();
    expect(within(card("Radarr")).getByText("required for movies")).toBeInTheDocument();
    expect(within(card("Sonarr")).getByText("required for TV")).toBeInTheDocument();
    expect(within(card("Jellyfin")).getByText("required")).toBeInTheDocument();
    expect(within(card("TMDB")).queryByLabelText("URL")).not.toBeInTheDocument();
    expect(within(card("TMDB")).getByLabelText("API key")).toBeInTheDocument();
  });

  it("warns on unload while dirty", async () => {
    server();
    wrap(<Connect />);
    const radarr = await radarrLoaded();
    const clean = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(clean);
    expect(clean.defaultPrevented).toBe(false);
    await userEvent.type(within(radarr).getByLabelText("URL"), "/x");
    const dirty = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(dirty);
    expect(dirty.defaultPrevented).toBe(true);
  });

  it("tool card saves config and toggles enabled", async () => {
    const fn = server((u, i) => {
      if (i?.method === "POST" && u.endsWith("/tools/cleanuparr/test"))
        return json({ ok: true, message: "Cleanuparr 2.1" });
    });
    wrap(<Connect />);
    const cleanup = await screen.findByRole("group", { name: "Cleanuparr" });
    await waitFor(() => expect(within(cleanup).getByLabelText("URL")).toHaveValue("http://c:11011"));
    expect(screen.getByText("Cleanup tools")).toBeInTheDocument();
    const toggle = within(cleanup).getByRole("switch", { name: "Enabled in Sweeparr" });
    expect(toggle).not.toBeChecked();
    expect(within(cleanup).getByRole("button", { name: "Test" })).toBeDisabled();
    await userEvent.click(toggle);
    await userEvent.type(within(cleanup).getByLabelText("URL"), "/x");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls(fn, "PUT", "/tools/cleanuparr/config")).toHaveLength(1));
    expect(JSON.parse(String(calls(fn, "PUT", "/tools/cleanuparr/config")[0][1]?.body))).toEqual({
      url: "http://c:11011/x",
      apiKey: "********",
      username: "",
      password: "",
      enabled: true,
    });
    expect(calls(fn, "PUT", "/tools/qbit_manage/config")).toHaveLength(0);
    // the tool list is refetched so the dashboard/History see the tool switched on
    await waitFor(() => expect(calls(fn, "GET", "/tools").length).toBeGreaterThan(1));
    await waitFor(() => expect(screen.getByRole("button", { name: "Save" })).toBeDisabled());
    const test = within(screen.getByRole("group", { name: "Cleanuparr" })).getByRole("button", { name: "Test" });
    await waitFor(() => expect(test).toBeEnabled());
    await userEvent.click(test);
    expect(await within(screen.getByRole("group", { name: "Cleanuparr" })).findByText("Cleanuparr 2.1")).toBeInTheDocument();
  });

  it("cleanuparr login fields only when needed", async () => {
    server();
    wrap(<Connect />);
    const cleanup = await screen.findByRole("group", { name: "Cleanuparr" });
    const qbit = await screen.findByRole("group", { name: "qbit_manage" });
    await waitFor(() => expect(within(cleanup).getByLabelText("Username")).toBeInTheDocument());
    expect(within(cleanup).getByLabelText("Password")).toBeInTheDocument();
    expect(within(qbit).queryByLabelText("Username")).not.toBeInTheDocument();
    expect(within(qbit).queryByLabelText("Password")).not.toBeInTheDocument();
  });
});
