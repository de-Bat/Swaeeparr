import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { apiGet, apiSend } from "../api";
import { unitLabel, type CandidateUnit } from "../candidates/types";
import UnitDetails from "../candidates/UnitDetails";
import { Badge, VerdictPill } from "../components/Badge";
import PosterCard from "../components/PosterCard";
import { formatGB } from "../format";
import { useIsMobile } from "../hooks/useIsMobile";
import PageToolbar from "../layout/PageToolbar";
import candStyles from "../candidates/Candidates.module.css";
import styles from "./Pages.module.css";

type LibraryUnit = CandidateUnit & { neverSuggest: boolean; userConfirmed: boolean };

function Verdict({ verdict }: { verdict: string }) {
  return verdict === "not_candidate" ? <Badge>Not a candidate</Badge> : <VerdictPill verdict={verdict} />;
}

function NeverToggle({ unit, checked, onChange }: { unit: LibraryUnit; checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className={candStyles.checkbox}>
      <input
        type="checkbox"
        aria-label={`Never suggest ${unitLabel(unit)}`}
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
      />
      <span className={candStyles.muted}>Never suggest</span>
    </label>
  );
}

export default function Library() {
  const mobile = useIsMobile();
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const verdict = params.get("verdict") ?? "";
  const queryClient = useQueryClient();

  const setParam = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  };

  const units = useQuery({
    queryKey: ["library", q, verdict],
    queryFn: () =>
      apiGet<LibraryUnit[]>(
        `/library?q=${encodeURIComponent(q)}&verdict=${encodeURIComponent(verdict)}`,
      ),
  });

  const never = useMutation({
    mutationFn: ({ unit, value }: { unit: LibraryUnit; value: boolean }) =>
      apiSend("POST", `/units/${unit.unitId}/never-suggest`, { value }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["library"] }),
  });

  // Server value, shown optimistically while the toggle request is in flight.
  const isNever = (u: LibraryUnit) =>
    never.isPending && never.variables.unit.unitId === u.unitId ? never.variables.value : u.neverSuggest;
  const toggle = (u: LibraryUnit) => (value: boolean) => never.mutate({ unit: u, value });
  const rows = units.data ?? [];

  return (
    <div className={candStyles.page}>
      <PageToolbar
        buttons={[]}
        right={
          <div className={candStyles.controls}>
            <input
              type="search"
              className={styles.input}
              placeholder="Filter titles"
              aria-label="Filter library"
              value={q}
              onChange={(e) => setParam("q", e.target.value)}
            />
            <label className={candStyles.sort}>
              <span className={candStyles.srOnly}>Verdict</span>
              <select aria-label="Verdict" value={verdict} onChange={(e) => setParam("verdict", e.target.value)}>
                <option value="">All verdicts</option>
                <option value="remove">Remove</option>
                <option value="likely_remove">Likely remove</option>
                <option value="keep">Keep</option>
                <option value="not_candidate">Not a candidate</option>
              </select>
            </label>
          </div>
        }
      />
      <div className={candStyles.content}>
        {units.error && <p role="alert">Could not load library: {(units.error as Error).message}</p>}
        {units.isPending && <p>Loading…</p>}
        {units.data && rows.length === 0 && <p>No titles match.</p>}
        {rows.length > 0 &&
          (mobile ? (
            <div className={candStyles.cardList}>
              {rows.map((u) => (
                <PosterCard key={u.unitId} title={unitLabel(u)} year={u.year} posterUrl={u.posterUrl} variant="card">
                  <div className={candStyles.cardHead}>
                    <span className={candStyles.muted}>{formatGB(u.sizeBytes)} GB</span>
                    <Verdict verdict={u.verdict} />
                  </div>
                  <UnitDetails unit={u} showVerdict={false} />
                  <NeverToggle unit={u} checked={isNever(u)} onChange={toggle(u)} />
                </PosterCard>
              ))}
            </div>
          ) : (
            <table className={candStyles.table}>
              <thead>
                <tr>
                  <th scope="col">Title</th>
                  <th scope="col">Verdict</th>
                  <th scope="col">Quality &amp; availability</th>
                  <th scope="col" className={candStyles.num}>Size</th>
                  <th scope="col">Never suggest</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((u) => (
                  <tr key={u.unitId}>
                    <td>
                      <span className={candStyles.titleText}>{unitLabel(u)}</span>
                      {u.year != null && <span className={candStyles.muted}> {u.year}</span>}
                    </td>
                    <td>
                      <Verdict verdict={u.verdict} />
                    </td>
                    <td>
                      <UnitDetails unit={u} showVerdict={false} />
                    </td>
                    <td className={candStyles.num}>{formatGB(u.sizeBytes)} GB</td>
                    <td>
                      <NeverToggle unit={u} checked={isNever(u)} onChange={toggle(u)} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ))}
      </div>
    </div>
  );
}
