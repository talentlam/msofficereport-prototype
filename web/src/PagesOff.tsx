/** Which pages of a standard report one client gets. They stay on the standard report: this only leaves pages out. */
import { Badge } from "./components";
import { names, type ReportPage } from "./pagesModel";

export function PagesOff({ pages, off, set, who, noData }: { pages: ReportPage[]; off: number[]; set: (off: number[]) => void; who: string; noData?: Set<number> }) {
  const mine = pages.filter((p) => !p.fixed), on = mine.filter((p) => !off.includes(p.id));
  const always = pages.filter((p) => p.fixed).map((p) => p.fixed as string);
  return (<fieldset className="po"><legend>Pages {who} gets</legend>
    {mine.map((p) => { const yes = !off.includes(p.id); return (
      <label key={p.id}><input type="checkbox" checked={yes} disabled={yes && on.length === 1} title={yes && on.length === 1 ? "A report needs at least one page" : undefined}
        onChange={() => set(yes ? [...off, p.id] : off.filter((x) => x !== p.id))} /> <span className={yes ? "" : "po-off"}>{p.title}</span>{noData?.has(p.id) && <> <Badge tone="warn">data missing</Badge></>}</label>); })}
    <p className="muted small">{names(always).replace(/^./, (x) => x.toUpperCase())} {always.length === 1 ? "is" : "are"} always included. {who} stays on the standard report and still gets later changes to the other pages, and any page added to it.</p>
  </fieldset>);
}
