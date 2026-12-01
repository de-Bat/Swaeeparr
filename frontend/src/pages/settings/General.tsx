import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { apiGet, apiSend } from "../../api";
import candStyles from "../../candidates/Candidates.module.css";
import { applyTheme, type Theme, useTheme } from "../../hooks/useTheme";
import styles from "./Settings.module.css";
import { type GeneralSettings, type PathMapping, useGeneralQuery, useSaveGeneral } from "./generalSettings";
import SaveToolbar from "./SaveToolbar";
import { useDraft } from "./useDraft";

type Form = Pick<GeneralSettings, "scanTime" | "authMethod" | "localBypass" | "mediaPathMappings"> & {
  allowedHosts: string; // comma-separated text; split on save
};

const PORT = "7979";
const MASK = "********";
const SCAN_RE = /^([01]\d|2[0-3]):[0-5]\d$/;
const WARNING = "Anyone who can reach Sweeparr can delete files.";
const HELP =
  "Mount your movies folder into the Sweeparr container and map Jellyfin's path to it. Needed to delete duplicate copies.";
interface MapResult extends PathMapping {
  ok: boolean;
  message: string;
}
const KEY_QUERY = ["settings", "general", "apikey"];

function ApiKeyField() {
  const queryClient = useQueryClient();
  const key = useQuery({
    queryKey: KEY_QUERY,
    queryFn: () => apiGet<{ apiKey: string | null }>("/settings/general/apikey"),
  });
  const [shown, setShown] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [copied, setCopied] = useState(false);
  const regenerate = useMutation({
    mutationFn: () => apiSend<{ apiKey: string }>("POST", "/settings/general/apikey/regenerate"),
    onSuccess: (data) => {
      queryClient.setQueryData(KEY_QUERY, data);
      setConfirming(false);
      setShown(true);
    },
  });
  const apiKey = key.data?.apiKey ?? "";

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(apiKey);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      /* clipboard unavailable */
    }
  };

  return (
    <div className={styles.field}>
      <label htmlFor="general-api-key">
        <span>API key</span>
      </label>
      <div className={styles.keyRow}>
        <input
          id="general-api-key"
          readOnly
          type="text"
          value={key.isPending ? "" : shown ? apiKey : MASK}
        />
        <button type="button" className={candStyles.btn} onClick={() => setShown((s) => !s)}>
          {shown ? "Hide" : "Show"}
        </button>
        <button type="button" className={candStyles.btn} disabled={!apiKey} onClick={copy}>
          {copied ? "Copied" : "Copy"}
        </button>
        <button type="button" className={candStyles.btn} onClick={() => setConfirming(true)}>
          Regenerate
        </button>
      </div>
      {key.error && <p role="alert">Could not load API key: {(key.error as Error).message}</p>}
      {regenerate.error && <p role="alert">{(regenerate.error as Error).message}</p>}
      {confirming && (
        <div className={styles.confirm} role="group" aria-label="Confirm regenerate API key">
          <p>Regenerate the API key? Anything using the current key will stop working.</p>
          <div className={styles.actions}>
            <button type="button" className={candStyles.btn} onClick={() => setConfirming(false)}>
              Cancel
            </button>
            <button
              type="button"
              className={`${candStyles.btn} ${candStyles.primary}`}
              disabled={regenerate.isPending}
              onClick={() => regenerate.mutate()}
            >
              Confirm regenerate
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

function MediaPathMappings({
  rows,
  onChange,
}: {
  rows: PathMapping[];
  onChange: (rows: PathMapping[]) => void;
}) {
  const [results, setResults] = useState<MapResult[] | undefined>();
  const test = useMutation({
    mutationFn: () => apiSend<MapResult[]>("POST", "/settings/general/media-paths/test", rows),
    onSuccess: setResults,
  });
  const change = (next: PathMapping[]) => {
    setResults(undefined);
    onChange(next);
  };
  const edit = (i: number, field: keyof PathMapping, text: string) =>
    change(rows.map((r, j) => (j === i ? { ...r, [field]: text } : r)));

  return (
    <fieldset className={styles.card} aria-label="Media path mappings">
      <legend>Media path mappings</legend>
      <p className={styles.hint}>{HELP}</p>
      {rows.map((r, i) => {
        const res = results?.[i];
        return (
          <div key={i} className={styles.mapRow} role="group" aria-label={`Mapping ${i + 1}`}>
            <input
              type="text"
              aria-label={`Jellyfin path prefix ${i + 1}`}
              placeholder="/data/movies"
              value={r.jellyfinPrefix}
              onChange={(e) => edit(i, "jellyfinPrefix", e.target.value)}
            />
            <span aria-hidden="true">→</span>
            <input
              type="text"
              aria-label={`Path inside Sweeparr ${i + 1}`}
              placeholder="/media/movies"
              value={r.localPrefix}
              onChange={(e) => edit(i, "localPrefix", e.target.value)}
            />
            <button
              type="button"
              className={candStyles.btn}
              aria-label={`Remove mapping ${i + 1}`}
              onClick={() => change(rows.filter((_, j) => j !== i))}
            >
              Remove
            </button>
            {res && (
              <span className={res.ok ? undefined : styles.error} role="status">
                {res.ok ? "OK" : res.message}
              </span>
            )}
          </div>
        );
      })}
      <div className={styles.actions}>
        <button
          type="button"
          className={candStyles.btn}
          onClick={() => change([...rows, { jellyfinPrefix: "", localPrefix: "" }])}
        >
          Add mapping
        </button>
        <button
          type="button"
          className={candStyles.btn}
          disabled={rows.length === 0 || test.isPending}
          onClick={() => test.mutate()}
        >
          Test
        </button>
      </div>
      {test.error && <p role="alert">{(test.error as Error).message}</p>}
    </fieldset>
  );
}

export default function General() {
  const general = useGeneralQuery();
  const { theme } = useTheme();
  const server = useMemo<Form | undefined>(
    () =>
      general.data && {
        scanTime: general.data.scanTime,
        authMethod: general.data.authMethod,
        localBypass: general.data.localBypass,
        allowedHosts: general.data.allowedHosts.join(", "),
        mediaPathMappings: general.data.mediaPathMappings ?? [],
      },
    [general.data],
  );
  const { value, dirty, patch, reset } = useDraft<Form>(server);
  const save = useSaveGeneral(reset);

  const scanOk = !value || SCAN_RE.test(value.scanTime);
  const onSave = () => {
    if (value && general.data) {
      const allowedHosts = value.allowedHosts
        .split(",")
        .map((h) => h.trim())
        .filter(Boolean);
      save.mutate({ ...general.data, ...value, allowedHosts });
    }
  };

  return (
    <div className={candStyles.page}>
      <SaveToolbar disabled={!dirty || !scanOk} busy={save.isPending} onSave={onSave} />
      <div className={candStyles.content}>
        {general.error && <p role="alert">Could not load settings: {(general.error as Error).message}</p>}
        {save.error && <p role="alert">{(save.error as Error).message}</p>}
        {general.isPending && <p>Loading…</p>}
        {value && (
          <div className={styles.form}>
            <fieldset className={styles.card} aria-label="Host">
              <legend>Host</legend>
              <label className={styles.field}>
                <span>Port</span>
                <input type="text" readOnly value={PORT} />
              </label>
              <p className={styles.hint}>Set with the container environment; restart to change.</p>
              <label className={styles.field}>
                <span>Scan time</span>
                <input
                  type="time"
                  value={value.scanTime}
                  onChange={(e) => patch({ scanTime: e.target.value })}
                />
              </label>
              {!scanOk && <p className={styles.error}>Scan time must be HH:MM</p>}
            </fieldset>
            <fieldset className={styles.card} aria-label="Security">
              <legend>Security</legend>
              <label className={styles.field}>
                <span>Authentication</span>
                <select
                  value={value.authMethod}
                  onChange={(e) => patch({ authMethod: e.target.value as Form["authMethod"] })}
                >
                  <option value="forms">Forms (login page)</option>
                  <option value="none">None</option>
                </select>
              </label>
              <label className={styles.check}>
                <input
                  type="checkbox"
                  checked={value.localBypass}
                  onChange={(e) => patch({ localBypass: e.target.checked })}
                />
                Local bypass
              </label>
              {(value.authMethod === "none" || value.localBypass) && (
                <p className={styles.warning} role="note">
                  {WARNING}
                </p>
              )}
              <label className={styles.field}>
                <span>Allowed hosts</span>
                <input
                  type="text"
                  value={value.allowedHosts}
                  placeholder="sweeparr.lan, nas.local"
                  onChange={(e) => patch({ allowedHosts: e.target.value })}
                />
              </label>
              <p className={styles.hint}>
                Hostnames allowed when login is off or local addresses skip login
              </p>
              <ApiKeyField />
            </fieldset>
            <MediaPathMappings
              rows={value.mediaPathMappings}
              onChange={(rows) => patch({ mediaPathMappings: rows })}
            />
            <fieldset className={styles.card} aria-label="Appearance">
              <legend>Appearance</legend>
              <label className={styles.field}>
                <span>Theme</span>
                <select value={theme} onChange={(e) => applyTheme(e.target.value as Theme)}>
                  <option value="dark">Dark</option>
                  <option value="light">Light</option>
                </select>
              </label>
            </fieldset>
          </div>
        )}
      </div>
    </div>
  );
}
