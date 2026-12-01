import { useMemo } from "react";
import candStyles from "../../candidates/Candidates.module.css";
import styles from "./Settings.module.css";
import { type GeneralSettings, useGeneralQuery, useSaveGeneral } from "./generalSettings";
import SaveToolbar from "./SaveToolbar";
import { useDraft } from "./useDraft";

interface Form {
  ttl: string;
  rate: string;
  addExclusion: boolean;
  subtitleEnabled: boolean;
  subtitleDays: string;
}

const TTL_ERROR = "Cache TTL must be between 1 and 30 days";
const DAYS_ERROR = "Days must be between 1 and 3650";
const RATE_ERROR = "Throttle must be between 0.2 and 5 requests/sec";

function validTtl(s: string): boolean {
  const n = Number(s);
  return s.trim() !== "" && Number.isInteger(n) && n >= 1 && n <= 30;
}
function validDays(s: string): boolean {
  const n = Number(s);
  return s.trim() !== "" && Number.isInteger(n) && n >= 1 && n <= 3650;
}
function validRate(s: string): boolean {
  const n = Number(s);
  return s.trim() !== "" && Number.isFinite(n) && n >= 0.2 && n <= 5;
}

export default function Rules() {
  const general = useGeneralQuery();
  const server = useMemo<Form | undefined>(
    () =>
      general.data && {
        ttl: String(general.data.cacheTtlDays),
        rate: String(general.data.throttleRate),
        addExclusion: general.data.addExclusion,
        subtitleEnabled: general.data.subtitleRuleEnabled,
        subtitleDays: String(general.data.subtitleRuleDays),
      },
    [general.data],
  );
  const { value, dirty, patch, reset } = useDraft<Form>(server);
  const save = useSaveGeneral(reset);

  const ttlOk = !value || validTtl(value.ttl);
  const rateOk = !value || validRate(value.rate);
  const daysOk = !value || validDays(value.subtitleDays);

  const onSave = () => {
    if (!value || !general.data) return;
    const body: GeneralSettings = {
      ...general.data,
      cacheTtlDays: Number(value.ttl),
      throttleRate: Number(value.rate),
      addExclusion: value.addExclusion,
      subtitleRuleEnabled: value.subtitleEnabled,
      subtitleRuleDays: Number(value.subtitleDays),
    };
    save.mutate(body);
  };

  return (
    <div className={candStyles.page}>
      <SaveToolbar disabled={!dirty || !ttlOk || !rateOk || !daysOk} busy={save.isPending} onSave={onSave} />
      <div className={candStyles.content}>
        {general.error && <p role="alert">Could not load rules: {(general.error as Error).message}</p>}
        {save.error && <p role="alert">{(save.error as Error).message}</p>}
        {general.isPending && <p>Loading…</p>}
        {value && (
          <div className={styles.form}>
            <fieldset className={styles.card} aria-label="Deletion">
              <legend>Deletion</legend>
              <label className={styles.check}>
                <input
                  type="checkbox"
                  checked={value.addExclusion}
                  onChange={(e) => patch({ addExclusion: e.target.checked })}
                />
                Add to import exclusions by default
              </label>
            </fieldset>
            <fieldset className={styles.card} aria-label="No Hebrew subtitles">
              <legend>No Hebrew subtitles</legend>
              <label className={styles.check}>
                <input
                  type="checkbox"
                  checked={value.subtitleEnabled}
                  onChange={(e) => patch({ subtitleEnabled: e.target.checked })}
                />
                Flag movies without Hebrew subtitles
              </label>
              <label className={styles.field}>
                <span>Days</span>
                <input
                  type="number"
                  min={1}
                  max={3650}
                  step={1}
                  value={value.subtitleDays}
                  onChange={(e) => patch({ subtitleDays: e.target.value })}
                />
              </label>
              {!daysOk && <p className={styles.error}>{DAYS_ERROR}</p>}
              <p className={styles.hint}>
                Bazarr has had {value.subtitleDays} days to find subtitles. Hebrew-language movies are skipped.
              </p>
            </fieldset>
            <fieldset className={styles.card} aria-label="Streaming lookups">
              <legend>Streaming lookups</legend>
              <label className={styles.field}>
                <span>Cache TTL (days)</span>
                <input
                  type="number"
                  min={1}
                  max={30}
                  step={1}
                  value={value.ttl}
                  onChange={(e) => patch({ ttl: e.target.value })}
                />
              </label>
              {!ttlOk && <p className={styles.error}>{TTL_ERROR}</p>}
              <label className={styles.field}>
                <span>Throttle (requests/sec)</span>
                <input
                  type="number"
                  min={0.2}
                  max={5}
                  step={0.1}
                  value={value.rate}
                  onChange={(e) => patch({ rate: e.target.value })}
                />
              </label>
              {!rateOk && <p className={styles.error}>{RATE_ERROR}</p>}
            </fieldset>
          </div>
        )}
      </div>
    </div>
  );
}
