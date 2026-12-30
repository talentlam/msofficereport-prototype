/** The shared pages for the whole app: loaded once, changed through /api/shared/change. Where this server has no
 *  database the set is kept in this browser and sent along with each request (`doc`). */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { getJson, Json, postJson } from "./api";
import { DATABASE, kept } from "./workspace";
import { Client, Doc, FieldDef, Release, todayIso } from "./sharedModel";

function read<T>(key: string, fallback: T): T { try { return JSON.parse(localStorage.getItem(kept(key)) ?? "null") ?? fallback; } catch { return fallback; } }
function write(key: string, v: unknown) { try { localStorage.setItem(kept(key), JSON.stringify(v)); } catch { /* private mode */ } }

export type Details = Record<string, Partial<Pick<Client, "region" | "type" | "holds" | "reports" | "off" | "inserts" | "settings" | "each">>>;
/** Whose deck the previews show. `client` is as seen for one portfolio when they have several; `whole` is their own record. */
export type Viewer = { client: Client | null; whole?: Client | null; on: string };
export type SharedStore = {
  ready: boolean; error: string | null; doc: Doc; saved: boolean; today: string; fields: Record<string, FieldDef>; designs: Record<string, string>;
  /** One change; throws with a plain message when it isn't allowed yet. Returns the new set. */
  change: (op: Json) => Promise<Doc>;
  /** Take over a whole set (the starter set, in a workspace that has none). */
  replace: (d: Doc) => void;
  /** What to send with a request so the server uses this set (nothing when the server keeps it). */
  sent: Doc | undefined;
  details: Details; setDetails: (id: string, d: Details[string]) => void;
  releases: Record<string, Release[]>; addRelease: (key: string, r: Release) => void; dropRelease: (key: string, v: number) => void;
};

export function useShared(on: boolean): SharedStore {
  const [state, setState] = useState<{ doc: Doc; rev: number; saved: boolean; fields: Record<string, FieldDef>; designs: Record<string, string> } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [details, setDetailsState] = useState<Details>(() => read("otpl.clientDetails", {}));
  const [releases, setReleases] = useState<Record<string, Release[]>>(() => read("otpl.releases", {}));
  const today = todayIso();
  const latest = useRef(state);
  latest.current = state;
  useEffect(() => {
    if (!on) return;
    getJson("/api/shared").then((r) => setState({ ...r, doc: r.saved ? r.doc : read<Doc | null>("otpl.shared.doc", null) ?? r.doc })).catch((e) => setError(String(e.message ?? e)));
  }, [on]);
  const change = useCallback(async (op: Json) => {
    const cur = latest.current!;
    const r = await postJson("/api/shared/change", { op, on: todayIso(), ...(cur.saved ? { rev: cur.rev } : { doc: cur.doc }) })
      .catch((e) => { throw new Error(String(e.message ?? e).replace(/^\d+: /, "")); });
    const next = { ...cur, doc: r.doc, rev: r.rev };
    latest.current = next;
    setState(next);
    if (!cur.saved) write("otpl.shared.doc", r.doc);
    return r.doc as Doc;
  }, []);
  const replace = useCallback((d: Doc) => { if (latest.current?.saved) return; const next = { ...latest.current!, doc: d }; latest.current = next; setState(next); write("otpl.shared.doc", d); }, []);
  const setDetails = useCallback((id: string, d: Details[string]) => setDetailsState((o) => { const n = { ...o, [id]: { ...o[id], ...d } }; write("otpl.clientDetails", n); return n; }), []);
  const putReleases = (f: (o: Record<string, Release[]>) => Record<string, Release[]>) => setReleases((o) => { const n = f(o); write("otpl.releases", n); return n; });
  return useMemo(() => ({
    ready: !!state, error, doc: state?.doc ?? { pages: [] }, saved: state?.saved ?? false, today, fields: state?.fields ?? {}, designs: state?.designs ?? {},
    change, replace, sent: state && !state.saved ? state.doc : undefined, details, setDetails, releases,
    addRelease: (k: string, r: Release) => putReleases((o) => ({ ...o, [k]: [...(o[k] ?? []).filter((x) => x.v !== r.v), r] })),
    dropRelease: (k: string, v: number) => putReleases((o) => ({ ...o, [k]: (o[k] ?? []).filter((x) => x.v !== v) })),
  }), [state, error, today, details, releases, change, replace, setDetails]);
}

/** The `shared` form field of a render: who the deck is for, the day it goes out, and which standard report it is. */
export function sharedArg(manifest: Json, store: SharedStore, viewer: Viewer, report?: string): string | undefined {
  const details = Object.keys(store.details).length ? store.details : undefined;
  return manifest?.shared || report ? JSON.stringify({ client: viewer.client, on: viewer.on, doc: store.sent, report, details }) : undefined;
}

// Report versions released from this browser keep their file here, so they can be opened again.
function db(): Promise<IDBDatabase> {
  return new Promise((ok, no) => {
    const r = indexedDB.open(DATABASE, 1);
    r.onupgradeneeded = () => r.result.createObjectStore("versions");
    r.onsuccess = () => ok(r.result); r.onerror = () => no(r.error);
  });
}
export type Kept = { template: File; manifest: Json; payload: Json; bindings: string; data?: File | null };
export async function keepVersion(key: string, v: Kept): Promise<void> {
  const d = await db();
  await new Promise<void>((ok, no) => { const t = d.transaction("versions", "readwrite"); t.objectStore("versions").put(v, key); t.oncomplete = () => ok(); t.onerror = () => no(t.error); });
}
export async function dropVersion(key: string): Promise<void> {
  const d = await db();
  await new Promise<void>((ok, no) => { const t = d.transaction("versions", "readwrite"); t.objectStore("versions").delete(key); t.oncomplete = () => ok(); t.onerror = () => no(t.error); });
}
export async function openVersionFile(key: string): Promise<Kept | undefined> {
  const d = await db();
  return new Promise((ok, no) => { const r = d.transaction("versions").objectStore("versions").get(key); r.onsuccess = () => ok(r.result); r.onerror = () => no(r.error); });
}
