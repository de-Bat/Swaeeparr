import { faChevronDown, faChevronRight } from "@fortawesome/free-solid-svg-icons";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import { useState, type ReactNode } from "react";
import { Badge } from "../components/Badge";
import PosterCard from "../components/PosterCard";
import { formatGB } from "../format";
import styles from "./Candidates.module.css";
import UnitActions from "./UnitActions";
import UnitDetails from "./UnitDetails";
import type { CandidateUnit, SeriesGroup } from "./types";

export type Item = { kind: "movie"; unit: CandidateUnit } | { kind: "series"; group: SeriesGroup };

export interface ViewProps {
  items: Item[];
  selected: Set<number>;
  wholeSeries: Set<number>;
  onToggle: (unit: CandidateUnit) => void;
  onToggleWhole: (group: SeriesGroup, on: boolean) => void;
  onConfirm: (unit: CandidateUnit) => void;
  onNeverSuggest: (unit: CandidateUnit) => void;
}

type Handlers = Omit<ViewProps, "items">;

function actionsFor(unit: CandidateUnit, h: Handlers) {
  return (
    <UnitActions
      unit={unit}
      selected={h.selected.has(unit.unitId)}
      onToggle={() => h.onToggle(unit)}
      onConfirm={() => h.onConfirm(unit)}
      onNeverSuggest={() => h.onNeverSuggest(unit)}
    />
  );
}

function WholeSeriesBox({ group, h }: { group: SeriesGroup; h: Handlers }) {
  if (!group.wholeSeriesEligible) return null;
  return (
    <label className={styles.whole} onClick={(e) => e.stopPropagation()}>
      <input
        type="checkbox"
        aria-label="Delete whole series"
        checked={h.wholeSeries.has(group.titleId)}
        onChange={(e) => h.onToggleWhole(group, e.target.checked)}
      />
      <span>Whole series</span>
    </label>
  );
}

function GroupToggle({
  group,
  open,
  onClick,
  compact = false,
}: {
  group: SeriesGroup;
  open: boolean;
  onClick: () => void;
  /** Cards already show the title; the toggle then only carries the season count. */
  compact?: boolean;
}) {
  return (
    <button
      type="button"
      className={styles.groupToggle}
      aria-expanded={open}
      aria-label={compact ? `${group.title} seasons` : undefined}
      onClick={onClick}
    >
      <FontAwesomeIcon icon={open ? faChevronDown : faChevronRight} aria-hidden="true" />
      {!compact && <span className={styles.titleText}>{group.title}</span>}
      {!compact && group.year != null && <span className={styles.muted}>{group.year}</span>}
      <Badge>{group.units.length === 1 ? "1 season" : `${group.units.length} seasons`}</Badge>
    </button>
  );
}

// ---------- Table (desktop) ----------

function TableUnitRow({ unit, h, label }: { unit: CandidateUnit; h: Handlers; label: ReactNode }) {
  return (
    <tr className={h.selected.has(unit.unitId) ? styles.rowSelected : undefined}>
      <td className={styles.cellAction}>{actionsFor(unit, h)}</td>
      <td>{label}</td>
      <td>
        <UnitDetails unit={unit} />
      </td>
      <td className={styles.num}>{formatGB(unit.sizeBytes)} GB</td>
    </tr>
  );
}

function TableSeries({ group, h }: { group: SeriesGroup; h: Handlers }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <tr className={styles.groupRow}>
        <td className={styles.cellAction}>
          <WholeSeriesBox group={group} h={h} />
        </td>
        <td colSpan={2}>
          <GroupToggle group={group} open={open} onClick={() => setOpen(!open)} />
        </td>
        <td className={styles.num}>{formatGB(group.sizeBytes)} GB</td>
      </tr>
      {open &&
        group.units.map((u) => (
          <TableUnitRow key={u.unitId} unit={u} h={h} label={`Season ${u.season}`} />
        ))}
    </>
  );
}

export function TableView({ items, ...h }: ViewProps) {
  return (
    <table className={styles.table}>
      <thead>
        <tr>
          <th scope="col" className={styles.cellAction}>
            <span className={styles.srOnly}>Select</span>
          </th>
          <th scope="col">Title</th>
          <th scope="col">Quality &amp; availability</th>
          <th scope="col" className={styles.num}>
            Size
          </th>
        </tr>
      </thead>
      <tbody>
        {items.map((it) =>
          it.kind === "movie" ? (
            <TableUnitRow
              key={`m${it.unit.unitId}`}
              unit={it.unit}
              h={h}
              label={
                <>
                  <span className={styles.titleText}>{it.unit.title}</span>
                  {it.unit.year != null && <span className={styles.muted}> {it.unit.year}</span>}
                </>
              }
            />
          ) : (
            <TableSeries key={`s${it.group.titleId}`} group={it.group} h={h} />
          ),
        )}
      </tbody>
    </table>
  );
}

// ---------- Cards (mobile) and posters (desktop grid) ----------

function SeasonBlock({ unit, h }: { unit: CandidateUnit; h: Handlers }) {
  return (
    <div
      className={`${styles.season} ${h.selected.has(unit.unitId) ? styles.rowSelected : ""}`}
      onClick={unit.verdict === "remove" ? () => h.onToggle(unit) : undefined}
    >
      <div className={styles.seasonHead}>
        <strong>Season {unit.season}</strong>
        <span className={styles.muted}>{formatGB(unit.sizeBytes)} GB</span>
        {actionsFor(unit, h)}
      </div>
      <UnitDetails unit={unit} />
    </div>
  );
}

function SeriesCard({ group, h, variant }: { group: SeriesGroup; h: Handlers; variant: "poster" | "card" }) {
  const [open, setOpen] = useState(false);
  return (
    <PosterCard title={group.title} year={group.year} posterUrl={group.posterUrl} variant={variant}>
      <div className={styles.cardHead}>
        <GroupToggle group={group} open={open} compact onClick={() => setOpen(!open)} />
        <span className={styles.muted}>{formatGB(group.sizeBytes)} GB</span>
      </div>
      <WholeSeriesBox group={group} h={h} />
      {open && group.units.map((u) => <SeasonBlock key={u.unitId} unit={u} h={h} />)}
    </PosterCard>
  );
}

export function CardView({ items, variant, ...h }: ViewProps & { variant: "poster" | "card" }) {
  return (
    <div className={variant === "poster" ? styles.posterGrid : styles.cardList}>
      {items.map((it) =>
        it.kind === "movie" ? (
          <PosterCard
            key={`m${it.unit.unitId}`}
            title={it.unit.title}
            year={it.unit.year}
            posterUrl={it.unit.posterUrl}
            variant={variant}
            selected={h.selected.has(it.unit.unitId)}
            onClick={it.unit.verdict === "remove" ? () => h.onToggle(it.unit) : undefined}
          >
            <div className={styles.cardHead}>
              <span className={styles.muted}>{formatGB(it.unit.sizeBytes)} GB</span>
              {actionsFor(it.unit, h)}
            </div>
            <UnitDetails unit={it.unit} />
          </PosterCard>
        ) : (
          <SeriesCard key={`s${it.group.titleId}`} group={it.group} h={h} variant={variant} />
        ),
      )}
    </div>
  );
}
