import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { calls, json, stubFetch, wrap } from "../../test/render";
import Subscriptions from "./Subscriptions";

const rows = () => [
  { providerId: "8", name: "Netflix", subscribed: false, hebrewDefault: "yes", uhdImpliesHdr: true, showBadge: true },
  { providerId: "119", name: "Prime Video", subscribed: false, hebrewDefault: "usually", uhdImpliesHdr: false, showBadge: false },
];

describe("Subscriptions settings", () => {
  it("subscriptions toggles persist", async () => {
    let current = rows();
    const fn = stubFetch((u, i) => {
      if (!u.endsWith("/settings/services")) return;
      if (i?.method === "PUT") {
        current = JSON.parse(String(i.body));
        return json(current);
      }
      return json(current);
    });
    wrap(<Subscriptions />);
    const netflix = await screen.findByRole("row", { name: /Netflix/ });
    const save = screen.getByRole("button", { name: "Save" });
    expect(save).toBeDisabled();
    await userEvent.click(within(netflix).getByRole("checkbox", { name: "Netflix subscribed" }));
    await userEvent.selectOptions(
      within(netflix).getByRole("combobox", { name: "Netflix Hebrew default" }),
      "unknown",
    );
    await userEvent.click(within(netflix).getByRole("checkbox", { name: "Netflix 4K implies HDR" }));
    expect(save).toBeEnabled();
    await userEvent.click(save);
    await waitFor(() => expect(calls(fn, "PUT", "/settings/services")).toHaveLength(1));
    const sent = JSON.parse(String(calls(fn, "PUT", "/settings/services")[0][1]?.body));
    expect(sent[0]).toEqual({
      providerId: "8",
      name: "Netflix",
      subscribed: true,
      hebrewDefault: "unknown",
      uhdImpliesHdr: false,
      showBadge: true,
    });
    expect(sent[1].subscribed).toBe(false);
    await waitFor(() => expect(save).toBeDisabled());
    expect(
      within(screen.getByRole("row", { name: /Netflix/ })).getByRole("checkbox", { name: "Netflix subscribed" }),
    ).toBeChecked();
  });

  it("show badge column saves", async () => {
    let current = rows();
    const fn = stubFetch((u, i) => {
      if (!u.endsWith("/settings/services")) return;
      if (i?.method === "PUT") {
        current = JSON.parse(String(i.body));
        return json(current);
      }
      return json(current);
    });
    wrap(<Subscriptions />);
    const prime = await screen.findByRole("row", { name: /Prime Video/ });
    expect(screen.getByRole("columnheader", { name: "Show badge" })).toBeInTheDocument();
    const box = within(prime).getByRole("checkbox", { name: "Prime Video show badge" });
    expect(box).not.toBeChecked();
    await userEvent.click(box);
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls(fn, "PUT", "/settings/services")).toHaveLength(1));
    const sent = JSON.parse(String(calls(fn, "PUT", "/settings/services")[0][1]?.body));
    expect(sent[1].showBadge).toBe(true);
    expect(sent[0].showBadge).toBe(true);
  });
});
