import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import Candidates from "../pages/Candidates";
import { calls, json, stubFetch, wrap } from "../test/render";
import { mockMatchMedia } from "../test/setup";
import Duplicates from "./Duplicates";

function copy(over: Record<string, unknown>) {
  return {
    copyId: 1,
    path: "/movies/Alpha (2020)/Alpha.2160p.mkv",
    res: "UHD",
    hdr: true,
    hebrewSubs: false,
    sizeBytes: 8_000_000_000,
    tracked: true,
    keep: true,
    deletable: false,
    reason: "Managed by Radarr",
    ...over,
  };
}

function group(over: Record<string, unknown>) {
  return {
    titleId: 10,
    title: "Alpha",
    year: 2020,
    posterUrl: null,
    status: "ok",
    reclaimableBytes: 5_000_000_000,
    badges: [],
    copies: [
      copy({}),
      copy({
        copyId: 2,
        path: "/movies/extra/Alpha.1080p.mkv",
        res: "HD",
        hdr: false,
        sizeBytes: 5_000_000_000,
        tracked: false,
        keep: false,
        deletable: true,
        reason: null,
      }),
      copy({
        copyId: 3,
        path: "/other/Alpha.sd.mkv",
        res: "SD",
        hdr: false,
        sizeBytes: 1_000_000_000,
        tracked: false,
        keep: false,
        deletable: false,
        reason: "Media folder not mounted in Sweeparr — see README",
      }),
    ],
    ...over,
  };
}

const FIRST = group({ status: "import_first", titleId: 11, title: "Bravo", reclaimableBytes: 1 });
const NONE = group({ status: "no_tracked", titleId: 12, title: "Charlie", reclaimableBytes: 1 });

function api(groups: unknown[], deleteResult: unknown = []) {
  return stubFetch(
    (u, i) => (u.endsWith("/duplicates") && (i?.method ?? "GET") === "GET" ? json(groups) : undefined),
    (u, i) => (i?.method === "POST" && u.endsWith("/keep") ? json(group({})) : undefined),
    (u, i) => (i?.method === "POST" && u.endsWith("/duplicates/delete") ? json(deleteResult) : undefined),
    (u) => (u.includes("/settings/general") ? json({ addExclusion: false }) : undefined),
    (u) => (u.includes("/candidates") ? json([]) : undefined),
  );
}

afterEach(() => mockMatchMedia(false));

describe("Duplicates", () => {
  it("lists groups with status text", async () => {
    api([group({}), FIRST, NONE]);
    wrap(<Duplicates />);
    await screen.findByText("Alpha");
    expect(
      screen.getByText("Better copy isn't managed by Radarr — import it in Radarr (Manual Import), then rescan"),
    ).toBeInTheDocument();
    expect(screen.getByText("Can't tell which copy Radarr manages — nothing can be deleted")).toBeInTheDocument();
    expect(screen.getAllByText("Media folder not mounted in Sweeparr — see README").length).toBeGreaterThan(0);
  });

  it("keep switch posts and refetches", async () => {
    const fetchMock = api([group({})]);
    wrap(<Duplicates />);
    const radios = await screen.findAllByRole("radio", { name: /Keep this one/ });
    await userEvent.click(radios[1]);
    await waitFor(() => expect(calls(fetchMock, "POST", "/duplicates/10/keep")).toHaveLength(1));
    expect(JSON.parse(String(calls(fetchMock, "POST", "/duplicates/10/keep")[0][1]?.body))).toEqual({ copyId: 2 });
    await waitFor(() => expect(calls(fetchMock, "GET", "/duplicates").length).toBeGreaterThan(1));
  });

  it("only deletable copies selectable", async () => {
    api([group({})]);
    wrap(<Duplicates />);
    await screen.findByText("Alpha");
    expect(screen.getAllByRole("checkbox")).toHaveLength(1);
  });

  it("delete confirms and reports outcomes", async () => {
    const fetchMock = api([group({})], [
      { unitId: null, titleId: 10, copyId: 2, status: "deleted", message: "ok", freedBytes: 5_000_000_000 },
    ]);
    wrap(<Duplicates />);
    await userEvent.click(await screen.findByRole("checkbox"));
    expect(screen.getByText("1 copies · 5.0 GB")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Alpha.1080p.mkv")).toBeInTheDocument();
    expect(
      within(dialog).getByText("Files are deleted from disk by Sweeparr. This cannot be undone."),
    ).toBeInTheDocument();
    expect(within(dialog).queryByLabelText("Add to import exclusions")).not.toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
    await screen.findByText(/Deleted Alpha.1080p.mkv — freed 5\.0 GB/);
    expect(JSON.parse(String(calls(fetchMock, "POST", "/duplicates/delete")[0][1]?.body))).toEqual({
      copyIds: [2],
    });
  });

  it("pairs mixed outcomes of one title to their own copy", async () => {
    const two = group({});
    (two.copies as { deletable: boolean; reason: string | null }[])[2].deletable = true;
    (two.copies as { deletable: boolean; reason: string | null }[])[2].reason = null;
    api([two], [
      { unitId: null, titleId: 10, copyId: 2, status: "deleted", message: "ok", freedBytes: 5_000_000_000 },
      { unitId: null, titleId: 10, copyId: 3, status: "skipped", message: "managed by Radarr", freedBytes: 0 },
    ]);
    wrap(<Duplicates />);
    await userEvent.click(await screen.findByLabelText("Select Alpha.1080p.mkv"));
    await userEvent.click(screen.getByLabelText("Select Alpha.sd.mkv"));
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Delete" }));
    await screen.findByText("Deleted Alpha.1080p.mkv — freed 5.0 GB");
    expect(screen.getByText("Skipped Alpha.sd.mkv: managed by Radarr")).toBeInTheDocument();
  });

  it("stacks groups as cards on mobile", async () => {
    mockMatchMedia(true);
    api([group({})]);
    wrap(<Duplicates />);
    await screen.findByText("Alpha");
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("Candidates toolbar filter switches to duplicates", async () => {
    api([group({})]);
    wrap(<Candidates />);
    await userEvent.click(await screen.findByLabelText("Duplicates"));
    await screen.findByText("Alpha");
  });
});
