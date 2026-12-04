"use client";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { signIn, signOut, useSession } from "next-auth/react";
import FullCalendar from "@fullcalendar/react";
import timeGridPlugin from "@fullcalendar/timegrid";
import dayGridPlugin from "@fullcalendar/daygrid";
import interactionPlugin from "@fullcalendar/interaction";
import type { DateSelectArg, EventChangeArg, EventClickArg, DatesSetArg } from "@fullcalendar/core";
import EventModal, { type FormState } from "./EventModal";
import ConflictPanel from "./ConflictPanel";
import { browserTz, colorFor, toLocalInput } from "@/lib/time";
import type { CalEvent, ConflictDetail, PendingAction } from "@/lib/types";

const POLL_MS = 5000;

export default function CalendarApp() {
  const { data: session, status } = useSession();
  const [events, setEvents] = useState<CalEvent[]>([]);
  const [range, setRange] = useState<{ start: Date; end: Date } | null>(null);
  const [lastSync, setLastSync] = useState<Date | null>(null);
  const [loading, setLoading] = useState(false);
  const [modal, setModal] = useState<FormState | null>(null);
  const [conflict, setConflict] = useState<ConflictDetail | null>(null);
  const [pending, setPending] = useState<PendingAction | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const tz = useMemo(browserTz, []);
  const inflight = useRef(false);

  const load = useCallback(
    async (showSpinner = false) => {
      if (!range || inflight.current) return;
      inflight.current = true;
      if (showSpinner) setLoading(true);
      try {
        const qs = new URLSearchParams({ start: range.start.toISOString(), end: range.end.toISOString(), tz });
        const r = await fetch(`/api/events?${qs}`, { cache: "no-store" });
        if (r.ok) {
          setEvents(await r.json());
          setLastSync(new Date());
        }
      } finally {
        inflight.current = false;
        setLoading(false);
      }
    },
    [range, tz],
  );

  // Initial load + polling so changes from Gemini/Claude/Google Calendar show up automatically.
  useEffect(() => {
    if (status !== "authenticated") return;
    load(true);
    const id = setInterval(() => document.visibilityState === "visible" && load(), POLL_MS);
    const onFocus = () => load();
    window.addEventListener("focus", onFocus);
    return () => {
      clearInterval(id);
      window.removeEventListener("focus", onFocus);
    };
  }, [status, load]);

  const flash = (msg: string) => {
    setToast(msg);
    setTimeout(() => setToast(null), 2500);
  };

  /** Runs a create/update; on 409 shows the conflict UI with clickable suggestions. */
  const run = async (action: PendingAction): Promise<boolean> => {
    setSaving(true);
    setError(null);
    try {
      let r: Response;
      try {
        r =
          action.kind === "create"
            ? await fetch("/api/events", { method: "POST", body: JSON.stringify(action.body) })
            : await fetch(`/api/events/${action.id}`, { method: "PATCH", body: JSON.stringify(action.body) });
      } catch {
        setError("Network error: could not reach the server. Check your connection and try again.");
        return false;
      }
      const text = await r.text();
      let d: any = null;
      try {
        d = text ? JSON.parse(text) : null;
      } catch {
        /* non-JSON body (e.g. a platform error page) */
      }
      if (r.status === 409 && d?.conflicts) {
        setConflict(d);
        setPending(action);
        return false;
      }
      if (!r.ok) {
        const msg =
          typeof d?.detail === "string" ? d.detail
          : d?.detail ? JSON.stringify(d.detail)
          : d?.message ?? (text.trim().slice(0, 200) || r.statusText || "no response body");
        setError(`Error ${r.status}: ${msg}`);
        return false;
      }
      setConflict(null);
      setPending(null);
      flash(action.kind === "create" ? "Event created" : "Event updated");
      await load();
      return true;
    } finally {
      setSaving(false);
    }
  };

  const pickSuggestion = async (start: string, end: string) => {
    if (!pending) return;
    const ok = await run({ ...pending, body: { ...pending.body, start, end } } as PendingAction);
    if (ok) setModal(null);
  };

  const save = async (f: FormState) => {
    const body = { title: f.title, start: f.start, end: f.end, timezone: f.timezone, description: f.description || null };
    const ok = await run(f.id ? { kind: "update", id: f.id, body } : { kind: "create", body });
    if (ok) setModal(null);
  };

  const remove = async () => {
    if (!modal?.id) return;
    setSaving(true);
    const r = await fetch(`/api/events/${modal.id}`, { method: "DELETE" });
    setSaving(false);
    if (r.ok || r.status === 404) {
      setModal(null);
      flash("Event deleted");
      load();
    } else setError("Delete failed");
  };

  const openNew = (start: Date, end: Date) => {
    setConflict(null);
    setError(null);
    setModal({ title: "", start: toLocalInput(start, tz), end: toLocalInput(end, tz), timezone: tz, description: "" });
  };

  const onSelect = (s: DateSelectArg) => {
    let start = s.start, end = s.end;
    if (s.allDay) {
      // clicking a day in month view -> default 10:00–11:00
      start = new Date(s.start);
      start.setHours(10, 0, 0, 0);
      end = new Date(start.getTime() + 3600000);
    }
    openNew(start, end);
    s.view.calendar.unselect();
  };

  const onClick = (a: EventClickArg) => {
    const e = events.find((x) => x.id === a.event.id);
    if (!e || !e.start || !e.end) return;
    const etz = e.timezone || tz;
    setConflict(null);
    setError(null);
    setModal({
      id: e.id,
      title: e.title,
      start: toLocalInput(e.start, etz),
      end: toLocalInput(e.end, etz),
      timezone: etz,
      description: e.description || "",
      owner: `${e.owner_name} (${e.owner_email})`,
    });
  };

  // Drag & drop / resize -> PATCH; revert on conflict and show suggestions.
  const onChange = async (c: EventChangeArg) => {
    const ev = events.find((x) => x.id === c.event.id);
    const ok = await run({
      kind: "update",
      id: c.event.id,
      body: { start: c.event.start!.toISOString(), end: c.event.end!.toISOString(), timezone: ev?.timezone || tz },
    });
    if (!ok) c.revert();
  };

  const owners = useMemo(() => {
    const m = new Map<string, string>();
    events.forEach((e) => m.set(e.owner_email, e.owner_name));
    return [...m.entries()];
  }, [events]);

  const fcEvents = useMemo(
    () =>
      events
        .filter((e) => e.start && e.end)
        .map((e) => ({
          id: e.id,
          title: `${e.title} · ${e.owner_name}`,
          start: e.all_day ? e.start!.slice(0, 10) : e.start!,
          end: e.all_day ? e.end!.slice(0, 10) : e.end!,
          allDay: e.all_day,
          backgroundColor: colorFor(e.owner_email),
          borderColor: colorFor(e.owner_email),
          editable: !e.all_day,
          extendedProps: { owner: e.owner_email, source: e.source },
        })),
    [events],
  );

  if (status === "loading") return <div className="center">Loading…</div>;
  if (status !== "authenticated")
    return (
      <div className="center">
        <div className="card">
          <h1>Shared Team Calendar</h1>
          <p className="muted">Sign in with an allowed Google account to view and book the shared calendar.</p>
          <button className="primary" onClick={() => signIn("google")}>
            Sign in with Google
          </button>
        </div>
      </div>
    );

  return (
    <div className="app">
      <header>
        <div>
          <h1>Shared Team Calendar</h1>
          <div className="muted small">
            Live sync every {POLL_MS / 1000}s · last synced {lastSync ? lastSync.toLocaleTimeString() : "—"} · shown in {tz}
          </div>
        </div>
        <div className="header-actions">
          <div className="legend">
            {owners.map(([email, name]) => (
              <span key={email} className="legend-item">
                <span className="dot" style={{ background: colorFor(email) }} />
                {name}
              </span>
            ))}
          </div>
          <button className="secondary" onClick={() => load(true)} disabled={loading}>
            {loading ? "Refreshing…" : "⟳ Refresh"}
          </button>
          <button
            className="primary"
            onClick={() => {
              const s = new Date();
              s.setMinutes(s.getMinutes() < 30 ? 30 : 60, 0, 0);
              openNew(s, new Date(s.getTime() + 3600000));
            }}
          >
            + New event
          </button>
          <span className="user">
            {session.user?.image && <img src={session.user.image} alt="" />}
            {session.user?.email}
          </span>
          <button className="link" onClick={() => signOut()}>
            Sign out
          </button>
        </div>
      </header>

      {conflict && !modal && (
        <ConflictPanel
          detail={conflict}
          busy={saving}
          onPick={pickSuggestion}
          onDismiss={() => {
            setConflict(null);
            setPending(null);
          }}
        />
      )}
      {error && !modal && <div className="error">{error}</div>}

      <main>
        <FullCalendar
          plugins={[timeGridPlugin, dayGridPlugin, interactionPlugin]}
          initialView="timeGridWeek"
          headerToolbar={{ left: "prev,next today", center: "title", right: "timeGridDay,timeGridWeek,dayGridMonth" }}
          height="auto"
          nowIndicator
          selectable
          selectMirror
          editable
          eventResizableFromStart
          slotMinTime="07:00:00"
          slotMaxTime="22:00:00"
          businessHours={{ daysOfWeek: [1, 2, 3, 4, 5, 6, 0], startTime: "09:00", endTime: "18:00" }}
          events={fcEvents}
          select={onSelect}
          eventClick={onClick}
          eventChange={onChange}
          datesSet={(a: DatesSetArg) => setRange({ start: a.start, end: a.end })}
        />
      </main>

      {modal && (
        <EventModal
          key={modal.id || "new"}
          initial={modal}
          conflict={conflict}
          saving={saving}
          error={error}
          onSave={save}
          onDelete={modal.id ? remove : undefined}
          onPickSuggestion={pickSuggestion}
          onClearConflict={() => setConflict(null)}
          onClose={() => {
            setModal(null);
            setConflict(null);
            setError(null);
          }}
        />
      )}
      {toast && <div className="toast">{toast}</div>}
    </div>
  );
}
