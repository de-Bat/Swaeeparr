import { faTriangleExclamation } from "@fortawesome/free-solid-svg-icons";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { apiGet } from "../api";
import candStyles from "../candidates/Candidates.module.css";
import { formatGB } from "../format";
import PageToolbar from "../layout/PageToolbar";
import styles from "./Pages.module.css";

const PAGE_SIZE = 50;

interface HistoryRow {
  id: number;
  at: string | null;
  titleName: string;
  season: number | null;
  sizeBytes: number;
  serviceName: string | null;
  actions: string[];
  warnings: string[];
  source: string;
  kind: string;
}

interface HistoryPage {
  items: HistoryRow[];
  total: number;
  page: number;
  pageSize: number;
}

export default function History() {
  const [page, setPage] = useState(1);
  const [source, setSource] = useState("");
  const tools = useQuery({
    queryKey: ["tools"],
    queryFn: () => apiGet<{ id: string; name: string }[]>("/tools"),
  });
  const history = useQuery({
    queryKey: ["history", page, source],
    queryFn: () => apiGet<HistoryPage>(`/history?page=${page}&pageSize=${PAGE_SIZE}${source ? `&source=${encodeURIComponent(source)}` : ""}`),
    placeholderData: keepPreviousData,
  });
  const items = history.data?.items ?? [];
  const lastPage = Math.max(1, Math.ceil((history.data?.total ?? 0) / PAGE_SIZE));

  return (
    <div className={candStyles.page}>
      <PageToolbar
        buttons={[]}
        right={
          <label className={candStyles.sort}>
            Source
            <select
              value={source}
              onChange={(e) => {
                setSource(e.target.value);
                setPage(1);
              }}
            >
              <option value="">All</option>
              <option value="sweeparr">Sweeparr</option>
              {(tools.data ?? []).map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </select>
          </label>
        }
      />
      <div className={candStyles.content}>
        {history.error && <p role="alert">Could not load history: {(history.error as Error).message}</p>}
        {history.isPending && <p>Loading…</p>}
        {history.data && items.length === 0 && <p>No deletions yet.</p>}
        {items.length > 0 && (
          <div className={styles.scroll}>
            <table className={candStyles.table}>
              <thead>
                <tr>
                  <th scope="col">Date</th>
                  <th scope="col">Title</th>
                  <th scope="col" className={candStyles.num}>Size</th>
                  <th scope="col">Source</th>
                  <th scope="col">Kind</th>
                  <th scope="col">Service</th>
                  <th scope="col">Actions</th>
                  <th scope="col"><span className={candStyles.srOnly}>Warnings</span></th>
                </tr>
              </thead>
              <tbody>
                {items.map((r) => (
                  <tr key={r.id}>
                    <td>{r.at ? new Date(r.at).toLocaleString() : ""}</td>
                    <td>
                      <span className={candStyles.titleText}>{r.titleName}</span>
                      {r.season != null && <span className={candStyles.muted}> Season {r.season}</span>}
                    </td>
                    <td className={candStyles.num}>{formatGB(r.sizeBytes)} GB</td>
                    <td>{r.source}</td>
                    <td>{r.kind}</td>
                    <td>{r.serviceName}</td>
                    <td>{r.actions.join(", ")}</td>
                    <td>
                      {r.warnings.length > 0 && (
                        <span
                          role="img"
                          aria-label="Warnings"
                          title={r.warnings.join("\n")}
                          className={styles.warn}
                        >
                          <FontAwesomeIcon icon={faTriangleExclamation} aria-hidden="true" />
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <div className={styles.pager}>
          <button type="button" className={candStyles.btn} disabled={page <= 1} onClick={() => setPage(page - 1)}>
            Prev
          </button>
          <span className={candStyles.muted}>
            Page {page} of {lastPage}
          </span>
          <button type="button" className={candStyles.btn} disabled={page >= lastPage} onClick={() => setPage(page + 1)}>
            Next
          </button>
        </div>
      </div>
    </div>
  );
}
