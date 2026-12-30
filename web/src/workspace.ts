/** Which workspace this browser is in: a firm's own ("mine", empty to start with) or the made-up demo firm ("demo"). They share
 *  the data store and nothing else: every request says which one it is for, and what is kept in the browser is kept apart. */
export type Space = "mine" | "demo";
const KEY = "otpl.workspace";

function read(): Space {
  try {
    const asked = new URLSearchParams(window.location.search).get("workspace");
    if (asked === "mine" || asked === "demo") return asked; // a link into one of them
    return localStorage.getItem(KEY) === "demo" ? "demo" : "mine";
  } catch { return "mine"; }
}
export const space: Space = read();
export const mine = space === "mine";
/** The name something is kept under in this browser. The demo keeps the names it always had. */
export const kept = (key: string) => (mine ? key.replace(/^otpl\./, "otpl.mine.") : key);
export const DATABASE = mine ? "otpl-mine" : "otpl";

/** Moving over starts afresh: nothing that is open here comes along. */
export function moveTo(to: Space): void {
  try { localStorage.setItem(KEY, to); } catch { /* private mode: the address says it instead */ }
  const u = new URL(window.location.href);
  u.searchParams.delete("workspace");
  let saved = false;
  try { saved = localStorage.getItem(KEY) === to; } catch { /* as above */ }
  if (!saved) u.searchParams.set("workspace", to);
  if (u.href === window.location.href) window.location.reload(); else window.location.assign(u.href);
}
