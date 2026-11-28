import PageToolbar from "../../layout/PageToolbar";
import candStyles from "../../candidates/Candidates.module.css";

interface Props {
  disabled: boolean;
  busy?: boolean;
  onSave: () => void;
}

/** Sonarr-style toolbar: Save is enabled only when the form is dirty and valid. */
export default function SaveToolbar({ disabled, busy, onSave }: Props) {
  return (
    <PageToolbar
      buttons={[]}
      right={
        <button
          type="button"
          className={`${candStyles.btn} ${candStyles.primary}`}
          disabled={disabled || busy}
          onClick={onSave}
        >
          Save
        </button>
      }
    />
  );
}
