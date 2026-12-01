import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo } from "react";
import { apiGet, apiSend } from "../../api";
import candStyles from "../../candidates/Candidates.module.css";
import styles from "./Settings.module.css";
import SaveToolbar from "./SaveToolbar";
import { useDraft } from "./useDraft";

interface Service {
  providerId: string;
  name: string;
  subscribed: boolean;
  hebrewDefault: "yes" | "usually" | "unknown";
  uhdImpliesHdr: boolean;
  showBadge: boolean;
}

const KEY = ["settings", "services"];
const HEBREW = [
  ["yes", "Yes"],
  ["usually", "Usually"],
  ["unknown", "Unknown"],
] as const;

export default function Subscriptions() {
  const queryClient = useQueryClient();
  const services = useQuery({ queryKey: KEY, queryFn: () => apiGet<Service[]>("/settings/services") });
  const server = useMemo(
    () => (services.data ? Object.fromEntries(services.data.map((s) => [s.providerId, s])) : undefined),
    [services.data],
  );
  const { value, dirty, patch, reset } = useDraft<Record<string, Service>>(server);

  const save = useMutation({
    mutationFn: (list: Service[]) => apiSend<Service[]>("PUT", "/settings/services", list),
    onSuccess: (saved) => {
      queryClient.setQueryData(KEY, saved);
      reset();
    },
  });

  const update = (s: Service, change: Partial<Service>) => patch({ [s.providerId]: { ...s, ...change } });
  // Preserve the server's row order.
  const rows = value && services.data ? services.data.map((s) => value[s.providerId]) : [];

  return (
    <div className={candStyles.page}>
      <SaveToolbar disabled={!dirty} busy={save.isPending} onSave={() => save.mutate(rows)} />
      <div className={candStyles.content}>
        {services.error && <p role="alert">Could not load services: {(services.error as Error).message}</p>}
        {save.error && <p role="alert">Could not save: {(save.error as Error).message}</p>}
        {services.isPending && <p>Loading…</p>}
        {rows.length > 0 && (
          <div style={{ overflowX: "auto" }}>
            <table className={styles.table}>
              <thead>
                <tr>
                  <th scope="col">Service</th>
                  <th scope="col">Subscribed</th>
                  <th scope="col">Hebrew default</th>
                  <th scope="col">4K implies HDR</th>
                  <th scope="col">Show badge</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((s) => (
                  <tr key={s.providerId}>
                    <td>
                      <span className={candStyles.titleText}>{s.name}</span>
                    </td>
                    <td>
                      <label className={styles.check}>
                        <input
                          type="checkbox"
                          aria-label={`${s.name} subscribed`}
                          checked={s.subscribed}
                          onChange={(e) => update(s, { subscribed: e.target.checked })}
                        />
                      </label>
                    </td>
                    <td className={styles.row}>
                      <select
                        aria-label={`${s.name} Hebrew default`}
                        value={s.hebrewDefault}
                        onChange={(e) => update(s, { hebrewDefault: e.target.value as Service["hebrewDefault"] })}
                      >
                        {HEBREW.map(([v, label]) => (
                          <option key={v} value={v}>
                            {label}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td>
                      <label className={styles.check}>
                        <input
                          type="checkbox"
                          aria-label={`${s.name} 4K implies HDR`}
                          checked={s.uhdImpliesHdr}
                          onChange={(e) => update(s, { uhdImpliesHdr: e.target.checked })}
                        />
                      </label>
                    </td>
                    <td>
                      <label className={styles.check}>
                        <input
                          type="checkbox"
                          aria-label={`${s.name} show badge`}
                          checked={s.showBadge}
                          onChange={(e) => update(s, { showBadge: e.target.checked })}
                        />
                      </label>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
