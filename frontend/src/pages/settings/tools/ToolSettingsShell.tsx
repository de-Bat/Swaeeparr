import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";
import { ApiError, apiGet, apiSend } from "../../../api";
import candStyles from "../../../candidates/Candidates.module.css";
import ConfirmDialog from "../../../components/ConfirmDialog";
import styles from "../Settings.module.css";
import SaveToolbar from "../SaveToolbar";
import { useDraft } from "../useDraft";

export type Obj = Record<string, unknown>;

interface SettingsView {
  values: Obj;
  writable: boolean;
  reason: string | null;
}
interface SaveResult {
  values: Obj;
  mismatches: string[];
}
interface StatusView {
  version: string | null;
}
export interface ToolConfigView {
  url: string | null;
  apiKey: string | null;
  username: string | null;
  password: string | null;
  enabled: boolean;
  yamlWarningAck?: boolean;
}

export const configKey = (toolId: string) => ["tools", toolId, "config"];
export const statusKey = (toolId: string) => ["tools", toolId, "status"];
const settingsKey = (toolId: string) => ["tools", toolId, "settings"];

// --- value helpers ------------------------------------------------------------------------

export const isObj = (v: unknown): v is Obj => typeof v === "object" && v !== null && !Array.isArray(v);

/** Text lists are edited one item per line: blank lines and surrounding spaces are not values. */
function clean(v: unknown): unknown {
  return Array.isArray(v) && v.every((x) => typeof x === "string") ? v.map((x) => x.trim()).filter(Boolean) : v;
}

/** The changed leaves of `draft` against `server`, nested like the settings (lists compare whole). */
export function diffValues(server: Obj, draft: Obj): Obj {
  const out: Obj = {};
  for (const [key, raw] of Object.entries(draft)) {
    const before = server[key];
    const after = clean(raw);
    if (isObj(before) && isObj(after)) {
      const sub = diffValues(before, after);
      if (Object.keys(sub).length) out[key] = sub;
    } else if (JSON.stringify(before) !== JSON.stringify(after)) {
      out[key] = after;
    }
  }
  return out;
}

function getIn(v: unknown, path: string[]): unknown {
  return path.reduce<unknown>((cur, k) => (isObj(cur) ? cur[k] : undefined), v);
}

function setIn(obj: Obj, path: string[], value: unknown): Obj {
  const [head, ...rest] = path;
  const child = obj[head];
  return { ...obj, [head]: rest.length ? setIn(isObj(child) ? child : {}, rest, value) : value };
}

/** A field that had a value and was emptied (a number or time box): nothing to send. */
function hasBlank(server: unknown, draft: unknown): boolean {
  if (isObj(server)) return Object.keys(server).some((k) => hasBlank(server[k], isObj(draft) ? draft[k] : undefined));
  return server !== null && draft === null;
}

const show = (v: unknown) => (typeof v === "string" ? v : JSON.stringify(v));

// --- fields -------------------------------------------------------------------------------

export interface FieldSpec {
  label?: string;
  help?: string;
  /** time: text that may also be plain minutes; plain numbers are sent as numbers. */
  kind?: "time";
  options?: string[];
}
/** Dotted path -> spec; a "*" segment matches any one key (share-limit groups, arr names). */
export type FieldSpecs = Record<string, FieldSpec>;

export interface SettingsContext {
  values: Obj;
  server: Obj;
  disabled: boolean;
  toolUrl: string | null;
  set: (path: string[], value: unknown) => void;
}

function specFor(specs: FieldSpecs, path: string[]): FieldSpec {
  const exact = specs[path.join(".")];
  if (exact) return exact;
  for (let i = 1; i < path.length; i++) {
    const spec = specs[[...path.slice(0, i), "*", ...path.slice(i + 1)].join(".")];
    if (spec) return spec;
  }
  return {};
}

const humanize = (key: string) => {
  const words = key.replace(/_/g, " ").replace(/([a-z])([A-Z])/g, "$1 $2").toLowerCase();
  return words.charAt(0).toUpperCase() + words.slice(1);
};

const fieldId = (path: string[]) => path.join("-").replace(/[^\w-]/g, "_");

function Field({ ctx, specs, path }: { ctx: SettingsContext; specs: FieldSpecs; path: string[] }) {
  const spec = specFor(specs, path);
  const label = spec.label ?? humanize(path[path.length - 1]);
  const before = getIn(ctx.server, path);
  const value = getIn(ctx.values, path);
  const id = fieldId(path);
  const hintId = `${id}-help`;
  const set = (v: unknown) => ctx.set(path, v);
  const common = { id, disabled: ctx.disabled, "aria-describedby": spec.help ? hintId : undefined };
  const help = spec.help && (
    <p id={hintId} className={styles.hint}>
      {spec.help}
    </p>
  );
  const blank = before !== null && value === null && <p className={styles.error}>Enter a value</p>;

  if (typeof before === "boolean") {
    return (
      <div>
        <label className={styles.check}>
          <input type="checkbox" checked={value === true} onChange={(e) => set(e.target.checked)} {...common} />
          {label}
        </label>
        {help}
      </div>
    );
  }

  let input: ReactNode;
  if (spec.options) {
    const options = spec.options.includes(String(value)) ? spec.options : [String(value ?? ""), ...spec.options];
    input = (
      <select value={String(value ?? "")} onChange={(e) => set(e.target.value)} {...common}>
        {options.map((o) => (
          <option key={o} value={o}>
            {o}
          </option>
        ))}
      </select>
    );
  } else if (spec.kind === "time") {
    input = (
      <input
        type="text"
        value={value === null || value === undefined ? "" : String(value)}
        onChange={(e) => {
          const text = e.target.value.trim();
          set(text === "" ? null : /^-?\d+$/.test(text) ? Number(text) : e.target.value);
        }}
        {...common}
      />
    );
  } else if (typeof before === "number") {
    input = (
      <input
        type="number"
        step="any"
        value={typeof value === "number" ? value : ""}
        onChange={(e) => set(e.target.value === "" ? null : Number(e.target.value))}
        {...common}
      />
    );
  } else if (Array.isArray(before)) {
    input = (
      <textarea
        rows={Math.max(2, Array.isArray(value) ? value.length : 0)}
        value={Array.isArray(value) ? value.join("\n") : ""}
        onChange={(e) => set(e.target.value.split("\n"))}
        {...common}
      />
    );
  } else {
    input = (
      <input
        type="text"
        value={value === null || value === undefined ? "" : String(value)}
        // an empty box over a missing value stays missing
        onChange={(e) => set(e.target.value === "" && before === null ? null : e.target.value)}
        {...common}
      />
    );
  }
  return (
    <div className={styles.field}>
      <label htmlFor={id}>
        <span>{label}</span>
      </label>
      {input}
      {blank}
      {help}
    </div>
  );
}

/** One arr-style card: a field per key the tool returned; nested objects become nested cards. */
export function SettingsSection({
  ctx,
  specs,
  path,
  title,
  description,
}: {
  ctx: SettingsContext;
  specs: FieldSpecs;
  path: string[];
  title?: string;
  description?: ReactNode;
}) {
  const section = getIn(ctx.server, path);
  if (!isObj(section)) return null;
  const name = title ?? specFor(specs, path).label ?? humanize(path[path.length - 1]);
  return (
    <fieldset className={styles.card} aria-label={name}>
      <legend>{name}</legend>
      {description && <p className={styles.hint}>{description}</p>}
      {Object.entries(section).map(([key, v]) =>
        isObj(v) ? (
          <SettingsSection key={key} ctx={ctx} specs={specs} path={[...path, key]} />
        ) : (
          <Field key={key} ctx={ctx} specs={specs} path={[...path, key]} />
        ),
      )}
    </fieldset>
  );
}

// --- shell --------------------------------------------------------------------------------

interface Props {
  toolId: string;
  name: string;
  supportedMajor: number;
  render: (ctx: SettingsContext) => ReactNode;
  /** Extra buttons in the header (e.g. qbit_manage's command runner). */
  actions?: ReactNode;
  /** Shown before saving until accepted; `accept` records the acknowledgement. */
  saveWarning?: { text: string; accept: () => Promise<unknown> };
}

function conflict(e: unknown): { needsConfirm?: string[]; readOnly?: string } | undefined {
  if (!(e instanceof ApiError) || e.status !== 409 || !isObj(e.body)) return undefined;
  const body = isObj(e.body.detail) ? e.body.detail : e.body;
  const needsConfirm = Array.isArray(body.needsConfirm) ? (body.needsConfirm as string[]) : undefined;
  const readOnly = typeof body.readOnly === "string" ? body.readOnly : undefined;
  return needsConfirm || readOnly ? { needsConfirm, readOnly } : undefined;
}

export default function ToolSettingsShell({ toolId, name, supportedMajor, render, actions, saveWarning }: Props) {
  const queryClient = useQueryClient();
  const settings = useQuery({
    queryKey: settingsKey(toolId),
    queryFn: () => apiGet<SettingsView>(`/tools/${toolId}/settings`),
  });
  const status = useQuery({ queryKey: statusKey(toolId), queryFn: () => apiGet<StatusView>(`/tools/${toolId}/status`) });
  const config = useQuery({
    queryKey: configKey(toolId),
    queryFn: () => apiGet<ToolConfigView>(`/tools/${toolId}/config`),
  });
  const server = settings.data?.values;
  // useDraft's own dirty flag only drives the leave-page warning (BrowserRouter has no useBlocker)
  const { value, patch, reset } = useDraft<Obj>(server);
  const [confirmTexts, setConfirmTexts] = useState<string[] | null>(null);
  const [warning, setWarning] = useState(false);
  const [readOnly, setReadOnly] = useState<string | null>(null);
  const [mismatches, setMismatches] = useState<string[]>([]);

  const changes = server && value ? diffValues(server, value) : {};
  const changed = Object.keys(changes).length > 0;
  const blank = !!server && hasBlank(server, value);

  const save = useMutation({
    mutationFn: (body: { changes: Obj; confirmed: string[] }) =>
      apiSend<SaveResult>("PUT", `/tools/${toolId}/settings`, body),
    onMutate: () => setMismatches([]),
    onSuccess: (res) => {
      queryClient.setQueryData<SettingsView>(settingsKey(toolId), { values: res.values, writable: true, reason: null });
      reset();
      setConfirmTexts(null);
      setMismatches(res.mismatches.map((p) => `${p}: tool stored ${show(getIn(res.values, p.split(".")))}`));
    },
    onError: (e) => {
      const c = conflict(e);
      setConfirmTexts(c?.needsConfirm ?? null);
      if (c?.readOnly) setReadOnly(c.readOnly);
    },
  });
  const ack = useMutation({
    mutationFn: () => saveWarning?.accept() ?? Promise.resolve(),
    onSuccess: () => {
      setWarning(false);
      save.mutate({ changes, confirmed: [] });
    },
  });

  const reason = readOnly ?? (settings.data && !settings.data.writable ? settings.data.reason ?? "Read-only" : null);
  const disabled = reason !== null;
  const ctx: SettingsContext | undefined =
    server && value
      ? {
          values: value,
          server,
          disabled,
          toolUrl: config.data?.url ?? null,
          set: (path, v) => {
            const [section, ...rest] = path;
            patch({ [section]: rest.length ? setIn(isObj(value[section]) ? (value[section] as Obj) : {}, rest, v) : v });
          },
        }
      : undefined;
  const onSave = () => (saveWarning ? setWarning(true) : save.mutate({ changes, confirmed: [] }));
  const saveError = save.error && !conflict(save.error) ? (save.error as Error).message : null;
  const toolUrl = config.data?.url;

  return (
    <div className={candStyles.page}>
      <SaveToolbar disabled={!changed || blank || disabled} busy={save.isPending || ack.isPending} onSave={onSave} />
      <div className={candStyles.content}>
        <div className={styles.form}>
          <div className={styles.card}>
            <div className={styles.actions}>
              <strong>{name}</strong>
              {status.data && <span>Version {status.data.version ?? "unknown"}</span>}
              <span className={styles.tag}>Supported: {supportedMajor}.x</span>
              {toolUrl && (
                <a className={candStyles.btn} href={toolUrl} target="_blank" rel="noreferrer">
                  Open in {name}
                </a>
              )}
              {actions}
            </div>
          </div>
          {reason && (
            <p className={styles.warning} role="note">
              {reason}
            </p>
          )}
          {settings.error && (
            <p role="alert">
              Could not load {name} settings: {(settings.error as Error).message}
            </p>
          )}
          {saveError && <p role="alert">{saveError}</p>}
          {ack.error && <p role="alert">{(ack.error as Error).message}</p>}
          {mismatches.length > 0 && (
            <div className={styles.warning} role="status">
              <p>{name} stored some values differently:</p>
              <ul>
                {mismatches.map((m) => (
                  <li key={m}>{m}</li>
                ))}
              </ul>
            </div>
          )}
          {settings.isPending && <p>Loading…</p>}
          {ctx && render(ctx)}
        </div>
      </div>
      {confirmTexts && (
        <ConfirmDialog
          title="Confirm changes"
          items={confirmTexts.map((t) => ({ key: t, label: t }))}
          warning={`These changes make ${name} remove downloads or files.`}
          confirmLabel="Save changes"
          defaultAddExclusion={false}
          busy={save.isPending}
          onConfirm={() => save.mutate({ changes, confirmed: confirmTexts })}
          onCancel={() => setConfirmTexts(null)}
        />
      )}
      {warning && saveWarning && (
        <ConfirmDialog
          title={`Save to ${name}?`}
          items={[]}
          warning={saveWarning.text}
          confirmLabel="Save changes"
          defaultAddExclusion={false}
          busy={ack.isPending}
          onConfirm={() => ack.mutate()}
          onCancel={() => setWarning(false)}
        />
      )}
    </div>
  );
}
