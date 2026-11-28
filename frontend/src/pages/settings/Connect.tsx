import { faCircleCheck, faCircleXmark, faSpinner } from "@fortawesome/free-solid-svg-icons";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import { useMutation, useQueries, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { apiGet, apiSend } from "../../api";
import candStyles from "../../candidates/Candidates.module.css";
import pageStyles from "../Pages.module.css";
import styles from "./Settings.module.css";
import SaveToolbar from "./SaveToolbar";
import { useDraft } from "./useDraft";

const SERVICES = [
  { name: "jellyfin", label: "Jellyfin", required: "required" },
  { name: "radarr", label: "Radarr", required: "required for movies" },
  { name: "sonarr", label: "Sonarr", required: "required for TV" },
  { name: "tmdb", label: "TMDB", keyOnly: true },
  { name: "jellyseerr", label: "Jellyseerr" },
  { name: "bazarr", label: "Bazarr" },
] as const;

type Name = (typeof SERVICES)[number]["name"];
interface ConnView {
  url: string | null;
  apiKey: string | null;
}
interface Entry {
  url: string;
  apiKey: string;
}
type Form = Record<Name, Entry>;
interface TestResult {
  ok: boolean;
  message: string;
}

const connKey = (name: string) => ["settings", "connections", name];
const toEntry = (c: ConnView): Entry => ({ url: c.url ?? "", apiKey: c.apiKey ?? "" });

export default function Connect() {
  const queryClient = useQueryClient();
  const queries = useQueries({
    queries: SERVICES.map((s) => ({
      queryKey: connKey(s.name),
      queryFn: () => apiGet<ConnView>(`/settings/connections/${s.name}`),
    })),
  });
  const loaded = queries.every((q) => q.data);
  const server = useMemo(
    () =>
      loaded
        ? (Object.fromEntries(SERVICES.map((s, i) => [s.name, toEntry(queries[i].data as ConnView)])) as Form)
        : undefined,
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [loaded, ...queries.map((q) => q.data)],
  );
  const { value, dirty, patch, reset } = useDraft<Form>(server);
  const [results, setResults] = useState<Partial<Record<Name, TestResult | "pending">>>({});

  const save = useMutation({
    mutationFn: async (form: Form) => {
      const saved: Partial<Record<Name, ConnView>> = {};
      for (const s of SERVICES) {
        if (JSON.stringify(form[s.name]) === JSON.stringify(server?.[s.name])) continue;
        saved[s.name] = await apiSend<ConnView>("PUT", `/settings/connections/${s.name}`, form[s.name]);
      }
      return saved;
    },
    onSuccess: (saved) => {
      for (const [name, view] of Object.entries(saved)) queryClient.setQueryData(connKey(name), view);
      reset();
    },
  });

  const edit = (name: Name, field: keyof Entry, text: string) => {
    if (!value) return;
    patch({ [name]: { ...value[name], [field]: text } } as Partial<Form>);
    setResults((r) => ({ ...r, [name]: undefined }));
  };

  const test = async (name: Name) => {
    setResults((r) => ({ ...r, [name]: "pending" }));
    try {
      const res = await apiSend<TestResult>("POST", `/settings/connections/${name}/test`);
      setResults((r) => ({ ...r, [name]: res }));
    } catch (e) {
      setResults((r) => ({ ...r, [name]: { ok: false, message: (e as Error).message } }));
    }
  };

  const error = queries.find((q) => q.error)?.error as Error | undefined;

  return (
    <div className={candStyles.page}>
      <SaveToolbar
        disabled={!dirty}
        busy={save.isPending}
        onSave={() => value && save.mutate(value)}
      />
      <div className={candStyles.content}>
        {error && <p role="alert">Could not load connections: {error.message}</p>}
        {save.error && <p role="alert">Could not save: {(save.error as Error).message}</p>}
        {!value && !error && <p>Loading…</p>}
        {value && (
          <div className={styles.form}>
            {SERVICES.map((s) => {
              const entry = value[s.name];
              const result = results[s.name];
              const cardDirty = JSON.stringify(entry) !== JSON.stringify(server?.[s.name]);
              return (
                <fieldset key={s.name} className={styles.card} aria-label={s.label}>
                  <legend>
                    {s.label}
                    {"required" in s && <span className={styles.tag}>{s.required}</span>}
                  </legend>
                  {!("keyOnly" in s) && (
                    <label className={styles.field}>
                      <span>URL</span>
                      <input
                        type="url"
                        value={entry.url}
                        placeholder="http://host:port"
                        onChange={(e) => edit(s.name, "url", e.target.value)}
                      />
                    </label>
                  )}
                  <label className={styles.field}>
                    <span>API key</span>
                    <input
                      type="password"
                      autoComplete="off"
                      value={entry.apiKey}
                      onChange={(e) => edit(s.name, "apiKey", e.target.value)}
                    />
                  </label>
                  <div className={styles.actions}>
                    <button
                      type="button"
                      className={candStyles.btn}
                      disabled={cardDirty || result === "pending"}
                      title={cardDirty ? "Save changes before testing" : undefined}
                      onClick={() => test(s.name)}
                    >
                      Test
                    </button>
                    {result === "pending" && (
                      <span role="status" aria-label="Testing" className={pageStyles.spinner}>
                        <FontAwesomeIcon icon={faSpinner} spin aria-hidden="true" />
                      </span>
                    )}
                    {result && result !== "pending" && (
                      <span className={styles.result}>
                        <span
                          role="img"
                          aria-label={result.ok ? "ok" : "failed"}
                          className={result.ok ? pageStyles.ok : pageStyles.fail}
                        >
                          <FontAwesomeIcon icon={result.ok ? faCircleCheck : faCircleXmark} aria-hidden="true" />
                        </span>
                        <span>{result.message}</span>
                      </span>
                    )}
                  </div>
                </fieldset>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
