/** Reports of one's own that aren't sent to anyone yet, kept in this browser so closing the page loses nothing. */
import { useCallback, useState } from "react";
import { dropVersion, type Kept, keepVersion, openVersionFile } from "./useShared";
import type { Origin } from "./sharedModel";
import { kept } from "./workspace";

export type Draft = { key: string; name: string; at: string; origin: Origin; client?: string };
const LIST = kept("otpl.drafts");
const read = (): Draft[] => { try { return JSON.parse(localStorage.getItem(LIST) ?? "[]"); } catch { return []; } };

export function useDrafts() {
  const [list, setList] = useState<Draft[]>(read);
  const put = useCallback((f: (x: Draft[]) => Draft[]) => setList(() => { const n = f(read()); try { localStorage.setItem(LIST, JSON.stringify(n)); } catch { /* private mode */ } return n; }), []);
  const save = useCallback(async (d: Draft, v: Kept) => { await keepVersion(`draft:${d.key}`, v); put((x) => [d, ...x.filter((y) => y.key !== d.key)]); }, [put]);
  const drop = useCallback((key: string) => { put((x) => x.filter((y) => y.key !== key)); void dropVersion(`draft:${key}`).catch(() => {}); }, [put]);
  const open = useCallback((key: string) => openVersionFile(`draft:${key}`), []);
  return { list, save, drop, open };
}
/** A name nothing here has yet: "Wealth review", "Wealth review 2". */
export function freeKey(name: string, taken: string[]): string {
  const base = name.replace(/:/g, " ");
  for (let n = 1; ; n++) { const k = n === 1 ? base : `${base} ${n}`; if (!taken.includes(k)) return k; }
}
