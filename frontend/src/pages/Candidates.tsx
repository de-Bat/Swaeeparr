import { faBorderAll, faTableList } from "@fortawesome/free-solid-svg-icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { apiGet, apiSend } from "../api";
import Duplicates from "../candidates/Duplicates";
import { CardView, TableView, type Item } from "../candidates/views";
import { unitLabel, type CandidateUnit, type DeleteOutcome, type SeriesGroup } from "../candidates/types";
import ConfirmDialog, { type DialogItem } from "../components/ConfirmDialog";
import SelectionBar from "../components/SelectionBar";
import ToastList, { useToasts } from "../components/Toasts";
import { formatGB } from "../format";
import { useIsMobile } from "../hooks/useIsMobile";
import { effectiveSelection } from "../hooks/effectiveSelection";
import { useSelection } from "../hooks/useSelection";
import PageToolbar from "../layout/PageToolbar";
import styles from "../candidates/Candidates.module.css";

type SortKey = "size" | "title" | "year";
type View = "table" | "posters";

const SORTS: Record<SortKey, { dir: "asc" | "desc"; cmp: (a: Item, b: Item) => number }> = {
  size: { dir: "desc", cmp: (a, b) => itemSize(b) - itemSize(a) },
  title: { dir: "asc", cmp: (a, b) => itemTitle(a).localeCompare(itemTitle(b)) },
  year: { dir: "desc", cmp: (a, b) => (itemYear(b) ?? 0) - (itemYear(a) ?? 0) },
};

const itemSize = (i: Item) => (i.kind === "movie" ? i.unit.sizeBytes : i.group.sizeBytes);
const itemTitle = (i: Item) => (i.kind === "movie" ? i.unit.title : i.group.title);
const itemYear = (i: Item) => (i.kind === "movie" ? i.unit.year : i.group.year);

export default function Candidates() {
  const mobile = useIsMobile();
  const queryClient = useQueryClient();
  const { toasts, push, dismiss } = useToasts();
  const selection = useSelection();
  const [view, setView] = useState<View>("table");
  const [sort, setSort] = useState<SortKey>("size");
  const [showRemove, setShowRemove] = useState(true);
  const [showLikely, setShowLikely] = useState(true);
  const [showDuplicates, setShowDuplicates] = useState(false);
  const [wholeSeries, setWholeSeries] = useState<Set<number>>(new Set());
  const [dialogOpen, setDialogOpen] = useState(false);

  const verdict = [showRemove && "remove", showLikely && "likely_remove"].filter(Boolean).join(",");
  const query = `?verdict=${verdict}&sort=${sort}&dir=${SORTS[sort].dir}`;

  const flat = useQuery({
    queryKey: ["candidates", "flat", verdict, sort],
    queryFn: () => apiGet<CandidateUnit[]>(`/candidates${query}`),
  });
  const grouped = useQuery({
    queryKey: ["candidates", "grouped", verdict, sort],
    queryFn: () => apiGet<SeriesGroup[]>(`/candidates/grouped${query}`),
  });
  const general = useQuery({
    queryKey: ["settings", "general"],
    queryFn: () => apiGet<{ addExclusion: boolean }>("/settings/general"),
  });

  const items = useMemo<Item[]>(() => {
    const movies: Item[] = (flat.data ?? [])
      .filter((u) => u.kind === "movie")
      .map((unit) => ({ kind: "movie", unit }));
    const series: Item[] = (grouped.data ?? []).map((group) => ({ kind: "series", group }));
    return [...movies, ...series].sort(SORTS[sort].cmp);
  }, [flat.data, grouped.data, sort]);

  const allUnits = useMemo(
    () => items.flatMap((i) => (i.kind === "movie" ? [i.unit] : i.group.units)),
    [items],
  );
  const groupById = useMemo(() => {
    const m = new Map<number, SeriesGroup>();
    for (const i of items) if (i.kind === "series") m.set(i.group.titleId, i.group);
    return m;
  }, [items]);

  const refresh = () => queryClient.invalidateQueries({ queryKey: ["candidates"] });

  const confirmMut = useMutation({
    mutationFn: (u: CandidateUnit) => apiSend("POST", `/units/${u.unitId}/confirm`),
    onSuccess: refresh,
    onError: (e: Error) => push("error", `Confirm failed: ${e.message}`),
  });
  const neverMut = useMutation({
    mutationFn: (u: CandidateUnit) => apiSend("POST", `/units/${u.unitId}/never-suggest`, { value: true }),
    onSuccess: refresh,
    onError: (e: Error) => push("error", `Never suggest failed: ${e.message}`),
  });

  const movies = useMemo(() => (flat.data ?? []).filter((u) => u.kind === "movie"), [flat.data]);
  const groups = grouped.data;
  // One result drives the bar, the dialog and the request body.
  const effective = useMemo(
    () => effectiveSelection(selection.selected, wholeSeries, movies, groups ?? []),
    [selection.selected, wholeSeries, movies, groups],
  );
  const dialogItems: DialogItem[] = effective.items.map((i) => ({
    key: i.key,
    label: i.label,
    bytes: i.sizeBytes,
  }));

  // When fresh data drops or changes a selected row, forget it.
  const dataReady = flat.data !== undefined && groups !== undefined;
  useEffect(() => {
    if (!dataReady) return;
    const removable = new Set(allUnits.filter((u) => u.verdict === "remove").map((u) => u.unitId));
    const stale = [...selection.selected].filter((id) => !removable.has(id));
    if (stale.length > 0) selection.setMany(stale, false);
    const keep = new Set(effective.wholeSeries);
    if ([...wholeSeries].some((id) => !keep.has(id))) setWholeSeries(keep);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dataReady, allUnits, effective.wholeSeries]);

  const deleteMut = useMutation({
    mutationFn: (addExclusion: boolean) =>
      apiSend<DeleteOutcome[]>("POST", "/delete", {
        unitIds: effective.unitIds,
        wholeSeries: effective.wholeSeries,
        addExclusion,
      }),
    onSuccess: (outcomes) => {
      const byUnit = new Map(allUnits.map((u) => [u.unitId, u]));
      for (const o of outcomes) {
        // A whole-series outcome has no unitId: map it back to the group by titleId.
        const name =
          o.unitId == null
            ? (groupById.get(o.titleId)?.title ?? `title ${o.titleId}`)
            : byUnit.get(o.unitId)
              ? unitLabel(byUnit.get(o.unitId) as CandidateUnit)
              : `item ${o.unitId}`;
        if (o.status === "deleted") push("success", `Deleted ${name} — freed ${formatGB(o.freedBytes)} GB`);
        else push(o.status === "skipped" ? "warn" : "error", `${o.status === "skipped" ? "Skipped" : "Failed"} ${name}: ${o.message}`);
      }
      setDialogOpen(false);
      selection.clear();
      setWholeSeries(new Set());
      void refresh();
    },
    onError: (e: Error) => {
      setDialogOpen(false);
      push("error", `Delete failed: ${e.message}`);
    },
  });

  const onToggle = (unit: CandidateUnit) => {
    // Hand-picking a season breaks a whole-series selection.
    if (wholeSeries.has(unit.titleId)) {
      setWholeSeries((prev) => {
        const next = new Set(prev);
        next.delete(unit.titleId);
        return next;
      });
    }
    selection.toggle(unit.unitId);
  };
  const onToggleWhole = (group: SeriesGroup, on: boolean) => {
    selection.setMany(
      group.units.filter((u) => u.verdict === "remove").map((u) => u.unitId),
      on,
    );
    setWholeSeries((prev) => {
      const next = new Set(prev);
      if (on) next.add(group.titleId);
      else next.delete(group.titleId);
      return next;
    });
  };

  const viewProps = {
    items,
    selected: selection.selected,
    wholeSeries,
    onToggle,
    onToggleWhole,
    onConfirm: (u: CandidateUnit) => confirmMut.mutate(u),
    onNeverSuggest: (u: CandidateUnit) => neverMut.mutate(u),
  };

  const loading = flat.isPending || grouped.isPending;
  const error = flat.error ?? grouped.error;

  return (
    <div className={styles.page}>
      <PageToolbar
        buttons={
          mobile
            ? []
            : [
                { icon: faTableList, label: "Table", onClick: () => setView("table"), active: view === "table" },
                { icon: faBorderAll, label: "Posters", onClick: () => setView("posters"), active: view === "posters" },
              ]
        }
        right={
          <div className={styles.controls}>
            <label className={styles.filter}>
              <input type="checkbox" checked={showRemove} onChange={(e) => setShowRemove(e.target.checked)} />
              Remove
            </label>
            <label className={styles.filter}>
              <input type="checkbox" checked={showLikely} onChange={(e) => setShowLikely(e.target.checked)} />
              Likely remove
            </label>
            <label className={styles.filter}>
              <input type="checkbox" checked={showDuplicates} onChange={(e) => setShowDuplicates(e.target.checked)} />
              Duplicates
            </label>
            <label className={styles.sort}>
              Sort
              <select value={sort} onChange={(e) => setSort(e.target.value as SortKey)}>
                <option value="size">Size</option>
                <option value="title">Title</option>
                <option value="year">Year</option>
              </select>
            </label>
          </div>
        }
      />
      <div className={styles.content}>
        {showDuplicates && <Duplicates />}
        {!showDuplicates && error && <p role="alert">Could not load candidates: {(error as Error).message}</p>}
        {!showDuplicates && loading && !error && <p>Loading…</p>}
        {!showDuplicates && !loading && !error && items.length === 0 && <p>Nothing to remove right now.</p>}
        {!showDuplicates && !loading && items.length > 0 &&
          (mobile ? (
            <CardView {...viewProps} variant="card" />
          ) : view === "table" ? (
            <TableView {...viewProps} />
          ) : (
            <CardView {...viewProps} variant="poster" />
          ))}
      </div>
      <SelectionBar
        count={showDuplicates ? 0 : effective.count}
        bytes={effective.totalBytes}
        sticky={mobile}
        onDelete={() => setDialogOpen(true)}
      />
      {dialogOpen && !showDuplicates && (
        <ConfirmDialog
          items={dialogItems}
          defaultAddExclusion={general.data?.addExclusion ?? false}
          busy={deleteMut.isPending}
          onConfirm={(add) => deleteMut.mutate(add)}
          onCancel={() => setDialogOpen(false)}
        />
      )}
      <ToastList toasts={toasts} onDismiss={dismiss} />
    </div>
  );
}
