"use client";
import type { ConflictDetail } from "@/lib/types";
import { colorFor } from "@/lib/time";

export default function ConflictPanel({
  detail,
  onPick,
  onDismiss,
  busy,
}: {
  detail: ConflictDetail;
  onPick: (start: string, end: string) => void;
  onDismiss: () => void;
  busy?: boolean;
}) {
  return (
    <div className="conflict" role="alert">
      <div className="conflict-head">
        <strong>⚠ Scheduling conflict</strong>
        <button className="link" onClick={onDismiss} aria-label="Dismiss">✕</button>
      </div>
      <p>{detail.message}</p>
      <ul className="conflict-list">
        {detail.conflicts.map((c) => (
          <li key={c.event_id}>
            <span className="dot" style={{ background: colorFor(c.owner_email) }} />
            <b>{c.owner_name}</b> ({c.owner_email}) — “{c.title}”, {c.label}
          </li>
        ))}
      </ul>
      {detail.suggestions.length > 0 ? (
        <>
          <div className="muted">Open alternatives — click to book:</div>
          <div className="suggestions">
            {detail.suggestions.map((s) => (
              <button key={s.start} className="chip" disabled={busy} onClick={() => onPick(s.start, s.end)}>
                {s.label}
              </button>
            ))}
          </div>
        </>
      ) : (
        <div className="muted">No free slot of this length in working hours today or tomorrow.</div>
      )}
    </div>
  );
}
