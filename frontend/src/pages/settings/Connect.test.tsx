import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { calls, json, stubFetch, wrap } from "../../test/render";
import Connect from "./Connect";

const conn = (url: string | null, apiKey: string | null) => json({ url, apiKey });

function server(extra?: (url: string, init?: RequestInit) => Response | undefined) {
  return stubFetch(
    (u, i) => extra?.(u, i),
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
});
