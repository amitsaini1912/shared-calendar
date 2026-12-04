export type CalEvent = {
  id: string;
  title: string;
  description?: string | null;
  start: string | null;
  end: string | null;
  all_day: boolean;
  timezone?: string | null;
  owner_email: string;
  owner_name: string;
  last_modified_by?: string | null;
  source: string;
  html_link?: string | null;
};

export type SlotOut = { start: string; end: string; label: string };

export type ConflictDetail = {
  error: "conflict";
  message: string;
  requested: SlotOut & { title: string };
  conflicts: (SlotOut & { event_id: string; title: string; owner_email: string; owner_name: string })[];
  suggestions: SlotOut[];
};

/** What to re-send when the user clicks a suggested slot. */
export type PendingAction =
  | { kind: "create"; body: Record<string, unknown> }
  | { kind: "update"; id: string; body: Record<string, unknown> };
