"use client";
import { useState } from "react";
import ConflictPanel from "./ConflictPanel";
import { COMMON_TIMEZONES } from "@/lib/time";
import type { ConflictDetail } from "@/lib/types";

export type FormState = {
  id?: string;
  title: string;
  start: string; // datetime-local in `timezone`
  end: string;
  timezone: string;
  description: string;
  owner?: string;
};

export default function EventModal({
  initial,
  conflict,
  saving,
  error,
  onSave,
  onDelete,
  onPickSuggestion,
  onClearConflict,
  onClose,
}: {
  initial: FormState;
  conflict: ConflictDetail | null;
  saving: boolean;
  error: string | null;
  onSave: (f: FormState) => void;
  onDelete?: () => void;
  onPickSuggestion: (start: string, end: string) => void;
  onClearConflict: () => void;
  onClose: () => void;
}) {
  const [f, setF] = useState<FormState>(initial);
  const set = (k: keyof FormState) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) =>
    setF({ ...f, [k]: e.target.value });
  const zones = COMMON_TIMEZONES.includes(f.timezone) ? COMMON_TIMEZONES : [f.timezone, ...COMMON_TIMEZONES];

  return (
    <div className="backdrop" onMouseDown={onClose}>
      <form
        className="modal"
        onMouseDown={(e) => e.stopPropagation()}
        onSubmit={(e) => {
          e.preventDefault();
          onSave(f);
        }}
      >
        <h2>{f.id ? "Edit event" : "New event"}</h2>
        {f.owner && <div className="muted">Booked by {f.owner}</div>}
        <label>
          Title
          <input required value={f.title} onChange={set("title")} autoFocus maxLength={200} />
        </label>
        <div className="row">
          <label>
            Start
            <input type="datetime-local" required value={f.start} onChange={set("start")} />
          </label>
          <label>
            End
            <input type="datetime-local" required value={f.end} onChange={set("end")} />
          </label>
        </div>
        <label>
          Time zone
          <select value={f.timezone} onChange={set("timezone")}>
            {zones.map((z) => (
              <option key={z}>{z}</option>
            ))}
          </select>
        </label>
        <label>
          Description
          <textarea rows={3} value={f.description} onChange={set("description")} maxLength={4000} />
        </label>

        {conflict && (
          <ConflictPanel detail={conflict} busy={saving} onPick={onPickSuggestion} onDismiss={onClearConflict} />
        )}
        {error && <div className="error">{error}</div>}

        <div className="actions">
          {onDelete && (
            <button type="button" className="danger" disabled={saving} onClick={onDelete}>
              Delete
            </button>
          )}
          <span style={{ flex: 1 }} />
          <button type="button" className="secondary" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="primary" disabled={saving}>
            {saving ? "Saving…" : "Save"}
          </button>
        </div>
      </form>
    </div>
  );
}
