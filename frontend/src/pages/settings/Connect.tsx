import { faCircleCheck, faCircleXmark, faSpinner } from "@fortawesome/free-solid-svg-icons";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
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

interface ToolListItem {
  id: string;
  name: string;
}
interface ToolView {
  url: string | null;
  apiKey: string | null;
  username: string | null;
  password: string | null;
  enabled: boolean;
  needsLogin: boolean;
}
interface ToolEntry {
  url: string;
  apiKey: string;
  username: string;
  password: string;
  enabled: boolean;
}
type ToolForm = Record<string, ToolEntry>;

const toolKey = (id: string) => ["tools", id, "config"];
const toToolEntry = (t: ToolView): ToolEntry => ({
  url: t.url ?? "",
  apiKey: t.apiKey ?? "",
  username: t.username ?? "",
  password: t.password ?? "",
  enabled: t.enabled,
});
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
  const { value, dirty: connDirty, patch, reset: resetConn } = useDraft<Form>(server);
  const [results, setResults] = useState<Partial<Record<string, TestResult | "pending">>>({});

  const toolList = useQuery({ queryKey: ["tools"], queryFn: () => apiGet<ToolListItem[]>("/tools") });
  const tools = toolList.data ?? [];
  const toolQueries = useQueries({
    queries: tools.map((t) => ({
      queryKey: toolKey(t.id),
      queryFn: () => apiGet<ToolView>(`/tools/${t.id}/config`),
    })),
  });
  const toolsLoaded = !!toolList.data && toolQueries.every((q) => q.data);
  const toolServer = useMemo(
    () =>
      toolsLoaded
        ? (Object.fromEntries(tools.map((t, i) => [t.id, toToolEntry(toolQueries[i].data as ToolView)])) as ToolForm)
        : undefined,
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [toolsLoaded, toolList.data, ...toolQueries.map((q) => q.data)],
  );
  const toolDraft = useDraft<ToolForm>(toolServer);
  const dirty = connDirty || toolDraft.dirty;
  const reset = () => {
    resetConn();
    toolDraft.reset();
  };

  const save = useMutation({
    mutationFn: async (form: Form) => {
      const savedTools: Record<string, ToolView> = {};
      const toolValue = toolDraft.value;
      for (const t of tools) {
        if (!toolValue || JSON.stringify(toolValue[t.id]) === JSON.stringify(toolServer?.[t.id])) continue;
        savedTools[t.id] = await apiSend<ToolView>("PUT", `/tools/${t.id}/config`, toolValue[t.id]);
      }
      const saved: Partial<Record<Name, ConnView>> = {};
      for (const s of SERVICES) {
        if (JSON.stringify(form[s.name]) === JSON.stringify(server?.[s.name])) continue;
        saved[s.name] = await apiSend<ConnView>("PUT", `/settings/connections/${s.name}`, form[s.name]);
      }
      return { saved, savedTools };
    },
    onSuccess: ({ saved, savedTools }) => {
      for (const [name, view] of Object.entries(saved)) queryClient.setQueryData(connKey(name), view);
      for (const [id, view] of Object.entries(savedTools)) queryClient.setQueryData(toolKey(id), view);
      // enabling/disabling a tool changes the tool list and the dashboard's tool cards
      void queryClient.invalidateQueries({ queryKey: ["tools"], exact: true }); // the list; configs were just set
      void queryClient.invalidateQueries({ queryKey: ["dashboard"] });
      reset();
    },
  });

  const edit = (name: Name, field: keyof Entry, text: string) => {
    if (!value) return;
    patch({ [name]: { ...value[name], [field]: text } } as Partial<Form>);
    setResults((r) => ({ ...r, [name]: undefined }));
  };

  const editTool = (id: string, change: Partial<ToolEntry>) => {
    if (!toolDraft.value) return;
    toolDraft.patch({ [id]: { ...toolDraft.value[id], ...change } });
    setResults((r) => ({ ...r, [id]: undefined }));
  };

  const test = async (name: string, path = `/settings/connections/${name}/test`) => {
    setResults((r) => ({ ...r, [name]: "pending" }));
    try {
      const res = await apiSend<TestResult>("POST", path);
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
            <h2 className={styles.section}>Cleanup tools</h2>
            {toolList.error && <p role="alert">Could not load tools: {(toolList.error as Error).message}</p>}
            {toolList.isPending && <p>Loading tools…</p>}
            {toolDraft.value &&
              tools.map((t, idx) => {
                const entry = toolDraft.value?.[t.id];
                if (!entry) return null;
                const needsLogin = toolQueries[idx]?.data?.needsLogin;
                const result = results[t.id];
                const cardDirty = JSON.stringify(entry) !== JSON.stringify(toolServer?.[t.id]);
                const blocked = cardDirty
                  ? "Save changes before testing"
                  : !toolServer?.[t.id]?.enabled
                    ? "Enable the tool first"
                    : undefined;
                return (
                  <fieldset key={t.id} className={styles.card} aria-label={t.name}>
                    <legend>{t.name}</legend>
                    <label className={styles.check}>
                      <input
                        type="checkbox"
                        role="switch"
                        checked={entry.enabled}
                        onChange={(e) => editTool(t.id, { enabled: e.target.checked })}
                      />
                      Enabled in Sweeparr
                    </label>
                    <label className={styles.field}>
                      <span>URL</span>
                      <input
                        type="url"
                        value={entry.url}
                        placeholder="http://host:port"
                        onChange={(e) => editTool(t.id, { url: e.target.value })}
                      />
                    </label>
                    <label className={styles.field}>
                      <span>API key</span>
                      <input
                        type="password"
                        autoComplete="off"
                        value={entry.apiKey}
                        onChange={(e) => editTool(t.id, { apiKey: e.target.value })}
                      />
                    </label>
                    {needsLogin && (
                      <>
                        <label className={styles.field}>
                          <span>Username</span>
                          <input
                            type="text"
                            autoComplete="off"
                            value={entry.username}
                            onChange={(e) => editTool(t.id, { username: e.target.value })}
                          />
                        </label>
                        <label className={styles.field}>
                          <span>Password</span>
                          <input
                            type="password"
                            autoComplete="off"
                            value={entry.password}
                            onChange={(e) => editTool(t.id, { password: e.target.value })}
                          />
                        </label>
                      </>
                    )}
                    <div className={styles.actions}>
                      <button
                        type="button"
                        className={candStyles.btn}
                        disabled={!!blocked || result === "pending"}
                        title={blocked}
                        onClick={() => test(t.id, `/tools/${t.id}/test`)}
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
