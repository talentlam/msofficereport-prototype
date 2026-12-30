import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { b64ToFile, download, getBlob, getJson, Json, postForm, postJson, postJsonBlob, assistantAvailable, PPTX, setLimits, uploadLimitLabel, XLSX } from "./api";
import { Badge, FilePick, Findings, JsonEditor, OPTIONAL_HELP, SlideView, SLOT_COLORS } from "./components";
import { LibraryStep, type Link } from "./Library";
import { BRAND, Logo } from "./brand";
import { DataForm } from "./DataForm";
import { LivePreview } from "./LivePreview";
import { ProductionRun } from "./ProductionRun";
import { fieldLabel } from "./guidedModel";
import { deletePath, getPath, setPath } from "./placeholders";
import { type EditExtra, type EditOp, SlideEditor } from "./SlideEditor";
import { ParamFlow } from "./ParamFlow";
import { Journey } from "./Journey";
import { DagGraph } from "./DagGraph";
import { DagPull } from "./DagPull";
import { DagRecipe } from "./DagRecipe";
import { GuidedStep, type Start, useStored } from "./Guided";
import { type Choice, runSettings } from "./clientModel";
import { firstPortfolio, forPortfolio, splitSettings } from "./portfolioModel";
import { ClientSearch } from "./SharedParts";
import type { OwnReport } from "./CustomReport";
import type { Compared } from "./compareModel";
import { ReportBar, SharedCard, SharedStrip, useResolved, WhyList } from "./ReportShared";
import { ReleaseStep } from "./Release";
import { SharedArea } from "./SharedArea";
import { mine, moveTo } from "./workspace";
import { MyHome } from "./Mine";
import { Connect } from "./Connect";
import { DataStoreStep } from "./DataStore";
import { unfilled } from "./connectModel";
import { useBindingIndex } from "./lookups";
import { type Draft, freeKey, useDrafts } from "./drafts";
import { Release, type Client, day, type Origin } from "./sharedModel";
import { pagesOf, standardOf } from "./pagesModel";
import { openVersionFile, sharedArg, useShared, type Viewer } from "./useShared";
import { DataMap, useDataMap } from "./DataMap";
import { SetupStep } from "./Setup";
import { ICONS } from "./NavIcons";
import { CatalogStep } from "./Catalog";
import { HeaderFooter } from "./HeaderFooter";
import { ContractChange } from "./ContractChange";
import { TYPE_LABEL } from "./FieldInfo";
import { ChartFormatSelect, ChartRulesEditor, FormatSelect, NameColorsEditor, RowTypeStyles, RulesEditor, SeriesStylesEditor, setThemeColors, StyleMapEditor } from "./StyleEditors";
import { fmtKind, TOKEN } from "./placeholders";
import { AssistBox, SlideSentences, TableSentences, TextSentences } from "./Sentences";

/** "Developer view": show the underlying config (JSON, YAML) next to the friendly editors. Remembered per browser. */
function useDev(): [boolean, (v: boolean) => void] {
  const [dev, setDev] = useState(() => { try { return localStorage.getItem("otpl.dev") === "1"; } catch { return false; } });
  return [dev, (v: boolean) => { setDev(v); try { localStorage.setItem("otpl.dev", v ? "1" : "0"); } catch { /* private mode */ } }];
}

/** Every format a placeholder path is shown with in the template, from the analysis (e.g. period.end → ["date:%B %Y", ...]). */
function formatsOf(analysis: Json, path: string, shapes?: [number, number][]): string[] {
  const out: string[] = [];
  for (const s of analysis?.slides ?? []) for (const sh of s.shapes) {
    if (shapes && !shapes.some(([a, b]) => a === s.slide_id && b === sh.shape_id)) continue;
    for (const p of sh.paragraphs ?? []) for (const m of p.text.matchAll(TOKEN)) {
      if (m[1].trim() === path) out.push((m[2] ?? "").replace(/^\|/, "").split("|").filter((f: string) => f.trim() && !f.trim().startsWith("default")).join("|"));
    }
  }
  return out;
}

type Step = "home" | "clients" | "sample" | "reports" | "shared" | "guide" | "template" | "data" | "render" | "release" | "compare" | "library" | "store" | "catalog" | "setup";
type NavItem = { id: Step; n?: number; label: string; hint: string };
/** Where work starts: by what is being changed. The open report's own steps come next, and only while one is open. */
const PLACES: NavItem[] = [
  { id: "home", label: "Home", hint: "Choose what to work on" },
  { id: "clients", label: "Clients", hint: "What one client gets" },
  { id: "reports", label: "Reports", hint: "Change one, see who gets it" },
  { id: "shared", label: "Shared pages", hint: "Covers and disclosures, for every report" },
];
const REPORT: NavItem[] = [
  { id: "guide", label: "Overview", hint: "From the deck to its first client" },
  { id: "template", n: 1, label: "Template", hint: "The slides, and the parts that change" },
  { id: "data", n: 2, label: "Data", hint: "What fills them, and from where" },
  { id: "render", n: 3, label: "Render", hint: "Check, make and download the deck" },
  { id: "release", n: 4, label: "Release", hint: "Who gets it, try it, start date" },
  { id: "compare", n: 5, label: "Compare versions", hint: "What a changed deck does" },
];
const TOOLS: NavItem[] = [
  { id: "store", label: "Data store", hint: "The tables reports are filled from" },
  ...(mine ? [{ id: "library", label: "Library", hint: "Saved versions" } as NavItem] : []), // what is saved is one's own
  { id: "catalog", label: "Data catalog", hint: "Which reports a data point touches" },
  { id: "setup", label: "Setup", hint: "Fonts and the preview renderer" },
];
/** The step that shows the guided paths, and which one. */
const GUIDED: Partial<Record<Step, Start>> = { clients: "client", sample: "sample", reports: "uses", guide: "report" };
/** Bottom-left: when this version of the app was built and which commit the server runs, so testers can say
 *  exactly what they tested. */
function BuildStamp({ build }: { build?: Json }) {
  const t = new Date(__BUILD_TIME__);
  const when = t.toLocaleString(undefined, { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", timeZoneName: "short" });
  const env = build?.env === "production" ? "" : build?.env ? ` · ${build.env}` : "";
  const title = `Interface built ${t.toISOString()}${build?.commit ? `\nServer code: commit ${build.commit}${build.branch ? ` on ${build.branch}` : ""}` : ""}${build?.env ? ` (${build.env})` : ""}`;
  return <div className="build-stamp" title={title}>Built {when}{build?.commit ? <> · <code>{build.commit}</code></> : null}{env}</div>;
}

/** Left navigation: wide (icon, number, name, hint) or narrow (icon and number only), remembered per browser. */
function useNavCollapsed(): [boolean, (v: boolean) => void] {
  const [v, setV] = useState(() => { try { return localStorage.getItem("otpl.nav") === "narrow"; } catch { return false; } });
  return [v, (x: boolean) => { setV(x); try { localStorage.setItem("otpl.nav", x ? "narrow" : "wide"); } catch { /* private mode */ } }];
}
/** The contract as a CSV data dictionary: one line per field and table column. */
function dataDictionary(contract: Json): string {
  const q = (v: unknown) => `"${String(v ?? "").replace(/"/g, '""')}"`;
  const lines = [["path", "type", "required", "description", "how to send", "example", "notes", "reviewed"].join(",")];
  for (const [p, f] of Object.entries(contract.fields ?? {}) as [string, Json][]) {
    const v = contract.summary[p];
    lines.push([p, f.type, v ? (v.required ? "yes" : "no") : "", f.description, f.how, typeof f.example === "object" ? JSON.stringify(f.example) : f.example, f.notes, f.reviewed ? "yes" : "no"].map(q).join(","));
  }
  return lines.join("\n");
}
const LOCALES = ["en-US", "en-GB", "en-CA", "fr-CA", "fr-FR", "de-DE", "es-ES"];

export default function App() {
  const [step, setStep] = useState<Step>("home");
  const [health, setHealth] = useState<Json>(null);
  const [template, setTemplate] = useState<File | null>(null);
  const [analysis, setAnalysis] = useState<Json>(null);
  useEffect(() => { setThemeColors(analysis?.theme_colors); }, [analysis]);
  const [manifest, setManifest] = useState<Json>(null);
  const [contractTick, setContractTick] = useState(0); // bumped to open the Data contract view
  const [cid, setCid] = useStored<string>("otpl.gj.client", ""); // the client being worked on under Clients
  const [uses, setUses] = useState(""); // the report whose clients are listed under Reports
  const [compared, setCompared] = useState<Compared | null>(null); // a client's sample beside our reports; kept while other screens are open
  const [dataJump, setDataJump] = useState<{ mode: string; n: number } | null>(null); // opens a tab of the Data step
  const [payload, setPayload] = useState<Json>(null);
  const [bindings, setBindings] = useState("");
  const [dataWb, setDataWb] = useState<File | null>(null);
  const [sampleV2, setSampleV2] = useState<File | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [link, setLink] = useState<Link>(null);
  const [dev, setDev] = useDev();
  const [narrowPref, setNarrow] = useNavCollapsed();
  // While the slide editor is open on a smaller screen the menu shrinks to icons, giving the slide the room (the
  // saved preference is untouched; expanding it by hand wins until the editor closes).
  const [editing, setEditing] = useState(false);
  const [autoOff, setAutoOff] = useState(false);
  const [vw, setVw] = useState(() => window.innerWidth);
  useEffect(() => { const f = () => setVw(window.innerWidth); window.addEventListener("resize", f); return () => window.removeEventListener("resize", f); }, []);
  useEffect(() => { if (!editing) setAutoOff(false); }, [editing]);
  const narrow = narrowPref || (editing && vw < 1500 && vw > 1100 && !autoOff);
  const toggleNav = () => { if (narrow && !narrowPref) setAutoOff(true); else setNarrow(!narrowPref); };
  const [focusField, setFocusField] = useState<string | null>(null); // highlighted in the data form
  const [noticeAction, setNoticeAction] = useState<{ label: string; go: () => void } | null>(null);
  // which report this is and who gets it; the shared pages; whose deck the previews show, and the day it goes out
  const store = useShared(!!health?.ok);
  const [origin, setOrigin] = useState<Origin | null>(null);
  const [baseline, setBaseline] = useState<{ template: File | null; manifest: string; bindings: string } | null>(null); // as clients get it today
  const [released, setReleased] = useState<{ r: Release; back: () => void } | null>(null); // the release made a moment ago, and how to undo it
  const [viewer, setViewer] = useState<Viewer>({ client: null, on: store.today });
  const [sharedOpen, setSharedOpen] = useState<{ page: string; change?: boolean } | null>(null);
  const [wordingFor, setWordingFor] = useState<string | null>(null); // adding a disclosure from this client's setup; that screen waits behind
  const resolved = useResolved(manifest, store, viewer, standardOf(origin));
  const edited = !!manifest && !!baseline && (baseline.template !== template || baseline.manifest !== JSON.stringify(manifest) || baseline.bindings !== bindings);
  /** Moving on by hand: a message about the last screen would only confuse here. */
  const nav = (s: Step) => { setWordingFor(null); setNotice(null); setNoticeAction(null); setStep(s); };
  const shared = sharedArg(manifest, store, viewer, standardOf(origin));
  const drafts = useDrafts();
  const index = useBindingIndex(bindings), openParts = useMemo(() => unfilled(manifest, index), [manifest, index]);
  const reportKey = origin ? origin.key ?? origin.slug ?? manifest?.template ?? "" : "";
  /** Everything that says which report is open, in one place. */
  function opened(o: Origin, t: File, m: Json, b: string, c: Client | null) {
    openSlug.current = o.slug; setOrigin(o); setReleased(null); setBaseline({ template: t, manifest: JSON.stringify(m), bindings: b }); setViewer((v) => ({ ...v, whole: c, client: c && seen(c, o.slug) }));
  }
  async function findClient(id: string): Promise<Client | null> {
    const c = await getJson(`/api/clients/${encodeURIComponent(id)}`).catch(() => null);
    return c ? { ...c, ...store.details[c.id] } : null; // the id may be one of their portfolios': then `portfolio` says which
  }
  /** Their deck is made for one portfolio at a time: the one asked for, or the first that gets the open report. */
  const seen = (c: Client, slug = openSlug.current) => forPortfolio(c, c.portfolio?.id ?? firstPortfolio(c, slug));
  const [matched, setMatched] = useState(0); // a report was just matched to the data store: the fields it gained are no news
  const openSlug = useRef<string | null>(null); // which of our reports is open, also while it is being opened
  /** What was chosen for a client is used in all their reports from now on; a deck of theirs that is open shows it. */
  function setSettings(id: string, settings: Choice, of?: Client | null) {
    const pid = of?.portfolio?.id, s = splitSettings(settings), each = { ...viewer.whole?.each, ...store.details[id]?.each };
    const d: Partial<Client> = pid ? { settings: s.client, each: { ...each, [pid]: { ...each[pid], settings: s.own } } } : { settings };
    store.setDetails(id, d);
    if (manifest && viewer.whole?.id === id) void run("Getting their data", () => previewFor(viewer.whole!, d));
  }
  /** Preview for another client: the rules look at their details, and the report shows their data where we have it. */
  async function previewFor(c: Client, d?: Partial<Client>) {
    const whole = { ...c, ...store.details[c.id], ...d }, mine = seen(whole);
    setViewer((v) => ({ ...v, whole, client: mine }));
    const r = await getJson(`/api/clients/${encodeURIComponent(mine.portfolio?.id ?? c.id)}/data?report=${encodeURIComponent(openSlug.current ?? "quarterly-investment-report")}&settings=${encodeURIComponent(JSON.stringify(mine.settings ?? {}))}`).catch(() => null);
    const gone: string[] = r?.missing ?? [];
    if (r) setPayload((p0: Json) => { const p = gone.reduce((q: Json, f) => (q && getPath(r.data, f) === undefined && getPath(q, f) !== undefined ? deletePath(q, f) : q), p0); return p ? Object.fromEntries(Object.entries(p).map(([k, v]) => [k, k in r.data ? (v && typeof v === "object" && !Array.isArray(v) ? { ...v as object, ...r.data[k] } : r.data[k]) : v])) : p; });
    return gone;
  }
  function setDetail(d: Partial<Client>) {
    const w = viewer.whole, pid = viewer.client?.portfolio?.id;
    if (!w) return;
    if (pid && d.holds) d = { each: { ...w.each, [pid]: { ...w.each?.[pid], holds: d.holds } } }; // what it invests in is the portfolio's
    store.setDetails(w.id, d);
    setViewer((v) => (v.whole ? { ...v, whole: { ...v.whole, ...d }, client: seen({ ...v.whole, ...d }) } : v));
  }
  // undo/redo for template edits: whole snapshots (files are in memory anyway)
  type Snap = { label: string; template: File | null; analysis: Json; manifest: Json; payload: Json; bindings: string };
  const [past, setPast] = useState<Snap[]>([]);
  const [future, setFuture] = useState<Snap[]>([]);

  useEffect(() => { getJson("/api/health").then((h) => { setLimits(h); setHealth(h); }).catch(() => setHealth({ ok: false })); }, []);

  async function run<T>(label: string, fn: () => Promise<T>): Promise<T | undefined> {
    setBusy(label); setError(null); setNotice(null); setNoticeAction(null);
    try { return await fn(); } catch (e) { setError(String((e as Error).message ?? e)); } finally { setBusy(null); }
  }

  async function loadSample() {
    await run("Loading sample", async () => {
      const s = await getJson("/api/sample");
      const t1 = b64ToFile(s.files.template_v1, "quarterly-investment-report-v1.pptx", PPTX);
      const a = await postForm("/api/analyze", { template: t1, name: s.manifest.template });
      setStep("template"); setTemplate(t1); setAnalysis(a); setManifest(s.manifest); setPayload(s.payload); setBindings(s.bindings); setLink(null);
      setDataWb(b64ToFile(s.files.data, "investment-data.xlsx", XLSX));
      opened({ slug: null, name: "Quarterly investment report", kind: "new", clients: 0 }, t1, s.manifest, s.bindings, await findClient("GBP"));
      setSampleV2(b64ToFile(s.files.template_v2, "quarterly-investment-report-v2.pptx", PPTX));
      setNotice("Sample loaded: a quarterly investment report with made-up data.");
    });
  }

  /** Opens a report from the demo inventory in the editor, with the inventory's data workbook (all clients). */
  async function openReport(slug: string, clientName?: string, clientId?: string, to?: "journey") {
    const show = () => { if (to) { setStep("data"); setDataJump((j) => ({ mode: to, n: (j?.n ?? 0) + 1 })); } else setStep("template"); };
    const c = clientId && origin?.slug === slug && edited ? await findClient(clientId) : null;
    if (c) { // the same report with changes not released yet: keep them, and show them for this client
      show();
      await run("Getting their data", () => previewFor(c));
      setNotice(`Showing your changes for ${c.name}. Clients keep today's version until you release them.`);
      return;
    }
    if (!mayLeave()) return;
    await run("Opening report", async () => {
      const r = await getJson(`/api/demo/report/${slug}`);
      const t = b64ToFile(r.files.template, `${slug}.pptx`, PPTX);
      const a = await postForm("/api/analyze", { template: t, name: slug });
      setTemplate(t); setAnalysis(a); setManifest(r.manifest); setPayload(r.payload); setBindings(r.bindings); setLink(null);
      setDataWb(b64ToFile(r.files.data, "inventory-data.xlsx", XLSX)); setSampleV2(null); show();
      const info = (await getJson("/api/estate")).reports.find((x: Json) => x.slug === slug);
      const few = info.clients <= 5 ? (await getJson(`/api/clients?report=${slug}&limit=5`)).items : [];
      const who = few.length && !clientId ? { ...few[0], ...store.details[few[0].id] } as Client : await findClient(clientId ?? "GBP");
      opened({ slug, name: info.name, kind: info.kind, clients: info.clients, who: few.map((x: Json) => x.name) }, t, r.manifest, r.bindings, who);
      const gone = who ? (await previewFor(who)).filter((f) => r.manifest.tokens.includes(f) || r.manifest.slots.some((s: Json) => s.id === f)) : [];
      if (clientName) setNotice(gone.length ? `Opened with the data ${clientName} has so far (made up). Still missing: ${gone.map((f) => fieldLabel(f).toLowerCase()).join(", ")}.` : `Opened with ${clientName}'s data (made up).`);
    });
  }

  async function openVersion(f: File, m: Json, l: Link) {
    await run("Opening version", async () => {
      const a = await postForm("/api/analyze", { template: f, name: m.template });
      setTemplate(f); setAnalysis(a); setManifest(m); setLink(l); setStep("template");
      opened({ slug: null, name: m.template, kind: "new", clients: 0 }, f, m, bindings, null);
      setNotice(`Opened ${l?.slug} v${l?.version} (${l?.status}). Edit it here, then save it from the Library step.`);
    });
  }

  const open = { manifest, bindings };
  /** One client's own report, put together from the pages chosen in the comparison, opened like any other. */
  async function makeOwn(o: OwnReport) {
    if (!mayLeave()) return;
    const r = await postForm("/api/requests/assemble", { name: o.name, client: o.client, pages: new File([JSON.stringify(o.pages)], "pages.json", { type: "application/json" }) });
    const fname = `${r.manifest.template}.pptx`;
    const t = r.template_b64 ? b64ToFile(r.template_b64, fname, PPTX) : new File([await getBlob(r.download)], fname, { type: PPTX });
    const a = await postForm("/api/analyze", { template: t, name: r.manifest.template });
    const c = await findClient(o.client);
    setError(null); setPast([]); setFuture([]); setLink(null); setSampleV2(null);
    setTemplate(t); setAnalysis(a); setManifest(r.manifest); setPayload(r.payload); setBindings(r.bindings); setDataWb(b64ToFile(r.data_b64, "inventory-data.xlsx", XLSX));
    opened({ slug: null, name: o.name, kind: "new", clients: 0, key: `${o.name} for ${o.who}`, aud: { clients: [o.client] }, names: { [o.client]: o.who } }, t, r.manifest, r.bindings, c);
    setStep("template");
    const open = [...r.todo, ...r.empty].map((f: string) => fieldLabel(f).toLowerCase());
    setNotice(`Put together for ${o.who}, with our cover, contents and disclosures.${open.length ? ` Still without data: ${open.join(", ")}. Connect ${open.length === 1 ? "it" : "them"} on 2 · Data; until then the deck is held back.` : " Every part has its data."}`);
    setNoticeAction(null);
  }

  async function uploadTemplate(f: File, manifest: Json = open.manifest) {
    const bindings = manifest ? open.bindings : "";
    await run("Analyzing template", async () => {
      // A new version of the deck you're already working on: re-match its components and keep every setting.
      const carry = manifest ? { base_manifest: JSON.stringify(manifest), name: manifest.template } : {};
      const a = await postForm("/api/analyze", { template: f, ...carry });
      setTemplate(f); setAnalysis(a); setManifest(a.manifest); setStep("template");
      if (!manifest) { // a report of its own: it is filled from the data store like any other
        const name = ((x) => x.charAt(0).toUpperCase() + x.slice(1))(f.name.replace(/\.pptx$/i, "").replace(/[-_]+/g, " ")), rules = (await getJson("/api/store/start")).bindings;
        setBindings(rules); setDataWb(await storeFile());
        opened({ slug: null, name, kind: "new", clients: 0, key: freeKey(name, [...drafts.list.map((d) => d.key), ...Object.keys(store.releases)]) }, f, a.manifest, rules, null);
      }
      // example data straight away: each chart's and table's own values from the deck, so every view has something real
      const sample: Json = await postJson("/api/sample-payload", { manifest: a.manifest }).catch(() => null);
      const mp = a.mapping;
      if (mp && Object.keys(mp.renamed ?? {}).length) {
        const ren: Record<string, string> = mp.renamed;
        const move = (o: Json) => (o && typeof o === "object" && !Array.isArray(o)
          ? Object.fromEntries(Object.entries(o).map(([k, v]) => [ren[k] ?? k, v])) : o);
        const lists = (a.manifest.slides ?? []).filter((s: Json) => s.repeat).map((s: Json) => s.repeat);
        setPayload((p: Json) => {
          if (!p) return p;
          const out = move(p);
          for (const l of lists) if (Array.isArray(out[l])) out[l] = out[l].map(move);
          return out;
        });
      }
      if (mp && sample) setPayload((p: Json) => (p ? { ...sample, ...p } : sample)); // new components get example data; yours stays
      if (mp) {
        const renamed = Object.entries(mp.renamed ?? {}).map(([o, n]) => `${o} → ${n}`);
        setNotice(`Updated deck: kept the settings of ${mp.matched.length} component(s)` +
          (renamed.length ? `; renamed ${renamed.join(", ")}` : "") + (mp.new.length ? `; new: ${mp.new.join(", ")}` : "") +
          (mp.missing.length ? `; no longer in the deck: ${mp.missing.join(", ")}` : "") +
          ". Your data stays loaded. To start from scratch instead, reload the page.");
      } else {
        setPayload(sample);
        setNotice(`Detected ${a.manifest.slots.length} part${a.manifest.slots.length === 1 ? "" : "s"} to fill with data and ${a.manifest.tokens.length} placeholder${a.manifest.tokens.length === 1 ? "" : "s"}. Until it is matched to the data store, previews show the figures typed in the deck.`);
      }
    });
  }

  // Edit the template file itself (labels, placeholders, fixed/component) and pick up the re-analysis.
  // `extra` keeps the data and SQL bindings in step: seed new values, move a renamed value, new bindings text.
  async function editTemplate(label: string, ops: EditOp[], extra: EditExtra = {}): Promise<boolean> {
    if (!template) return false;
    const snap: Snap = { label, template, analysis, manifest, payload, bindings };
    const ok = await run(label, async () => {
      if (ops.length) {
        const r = await postForm("/api/template/edit", { template, manifest: JSON.stringify(extra.manifest ?? manifest), ops: JSON.stringify(ops), name: manifest.template, cover: extra.cover });
        const f = r.template_b64 ? b64ToFile(r.template_b64, template.name, PPTX) : new File([await getBlob(r.download)], template.name, { type: PPTX });
        setTemplate(f); setAnalysis(r); setManifest(r.manifest);
      }
      setPayload((p: Json) => {
        if (!p) return p;
        let out = p;
        if (extra.move) {
          const v = getPath(out, extra.move.from);
          out = setPath(out, extra.move.to, v);
          if (!extra.move.copy) out = deletePath(out, extra.move.from);
        }
        for (const [k, v] of Object.entries(extra.seed ?? {})) out = setPath(out, k, v);
        return out;
      });
      if (extra.bindings !== undefined) setBindings(extra.bindings);
      setNotice(`${label}.${extra.bindings !== undefined ? " SQL bindings updated." : ""}`);
      if (extra.focus) {
        const f = extra.focus;
        setNoticeAction({ label: `Show ${f} in the data form`, go: () => { setFocusField(f); setStep("data"); } });
      }
      return true;
    });
    if (ok) { setPast((h) => [...h.slice(-29), snap]); setFuture([]); }
    return !!ok;
  }
  function restore(s: Snap) {
    setTemplate(s.template); setAnalysis(s.analysis); setManifest(s.manifest); setPayload(s.payload); setBindings(s.bindings);
  }
  function undo() {
    const s = past[past.length - 1];
    if (!s) return;
    setPast(past.slice(0, -1));
    setFuture([{ ...s, template, analysis, manifest, payload, bindings }, ...future]);
    restore(s);
    setNotice(`Undid: ${s.label}`); setNoticeAction(null);
  }
  function redo() {
    const s = future[0];
    if (!s) return;
    setFuture(future.slice(1));
    setPast([...past, { ...s, template, analysis, manifest, payload, bindings }]);
    restore(s);
    setNotice(`Redid: ${s.label}`); setNoticeAction(null);
  }
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (step !== "template" || !(e.ctrlKey || e.metaKey)) return;
      const t = e.target as HTMLElement;
      if (t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName)) return;
      const k = e.key.toLowerCase();
      if (k === "z" && !e.shiftKey) { e.preventDefault(); undo(); }
      if ((k === "z" && e.shiftKey) || k === "y") { e.preventDefault(); redo(); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  /** From a client's setup: a disclosure only they get, already in force when their first decks go out. */
  async function addWording(c: Client, on: string, reports: string[]) {
    await run("Starting the disclosure", async () => {
      store.setDetails(c.id, { reports: [...new Set([...(c.reports ?? []), ...reports])] }); // a new client: these are the decks to try it on
      const had = new Set(store.doc.pages.map((p) => p.id));
      const d = await store.change({ op: "new_page", kind: "disclosure", name: "Additional information", effective: on, note: `For ${c.name}`, text: "", audience: { clients: [c.id] } });
      const p = d.pages.find((x) => !had.has(x.id));
      if (p) { setSharedOpen({ page: p.id, change: true }); setWordingFor(c.name); setStep("shared"); }
    });
  }
  /** Back to the start, to open or upload another report. */
  function mayLeave() {
    const unsaved = !draftOpen && (edited || (origin?.kind === "new" && past.length > 0));
    return !unsaved || window.confirm("Leave this report? Your unreleased changes will be lost.");
  }
  // a report of one's own is kept as it is worked on, until it goes out: closing the page loses nothing
  useEffect(() => {
    if (!mine || !origin || origin.kind !== "new" || !origin.key || !template || !manifest || !payload || link) return;
    const d: Draft = { key: origin.key, name: origin.name, at: new Date().toISOString(), origin, client: viewer.client?.portfolio?.id ?? viewer.client?.id };
    const t = setTimeout(() => void drafts.save(d, { template, manifest, payload, bindings, data: null }).catch(() => {}), 700);
    return () => clearTimeout(t);
  }, [origin, template, manifest, payload, bindings, viewer.client, link]); // eslint-disable-line react-hooks/exhaustive-deps
  const draftOpen = mine && origin?.kind === "new" && !!origin.key;
  async function openDraft(d: Draft) {
    if (!mayLeave()) return;
    closeReport();
    await run("Opening report", async () => {
      const k = await drafts.open(d.key);
      if (!k) throw new Error("That report's file isn't in this browser any more");
      const a = await postForm("/api/analyze", { template: k.template, name: k.manifest.template });
      setTemplate(k.template); setAnalysis(a); setManifest(k.manifest); setPayload(k.payload); setBindings(k.bindings); setDataWb(await storeFile()); setStep("template");
      opened(d.origin, k.template, k.manifest, k.bindings, d.client ? await findClient(d.client) : null);
    });
  }
  /** The data store's tables, as the file a run takes its data from. */
  const storeFile = async () => new File([await getBlob("/api/store/file")], "data-store.xlsx", { type: XLSX });
  /** What was recognised in an uploaded report is connected: placeholders in the deck, data for its tables and charts. */
  async function connect(sent: Json, who: string, said: string): Promise<boolean> {
    if (!template) return false;
    const snap: Snap = { label: said, template, analysis, manifest, payload, bindings };
    const ok = await run("Connecting", async () => {
      const r = await postForm("/api/store/apply", { template, manifest: JSON.stringify(manifest), bindings, accepted: new File([JSON.stringify(sent)], "accepted.json", { type: "application/json" }), client: who });
      const f = r.template_b64 ? b64ToFile(r.template_b64, template.name, PPTX) : new File([await getBlob(r.download)], template.name, { type: PPTX });
      const c = await findClient(who);
      setTemplate(f); setAnalysis(r); setManifest(r.manifest); setBindings(r.bindings); setPayload((p: Json) => ({ ...p, ...r.payload })); if (!dataWb) setDataWb(await storeFile());
      setMatched((n) => n + 1); setBaseline({ template: f, manifest: JSON.stringify(r.manifest), bindings: r.bindings }); if (c) setViewer((v) => ({ ...v, whole: c, client: seen(c) }));
      setNotice(`${said}. The preview shows ${c?.name ?? "the client"}'s figures; pick another client under “Preview for” to see theirs.`);
      return true;
    });
    if (ok) { setPast((h) => [...h.slice(-29), snap]); setFuture([]); }
    return !!ok;
  }
  function closeReport() {
    openSlug.current = null; setManifest(null); setTemplate(null); setAnalysis(null); setPayload(null); setBindings(""); setDataWb(null); setLink(null); setOrigin(null); setBaseline(null); setPast([]); setFuture([]);
  }
  function leaveReport() { if (mayLeave()) { closeReport(); setUses(""); nav("reports"); } }
  /** A new report from a PowerPoint: whatever was open is closed first (a changed deck of an open report goes in at the side). */
  function newReport(f: File) { if (manifest && !mayLeave()) return; closeReport(); void uploadTemplate(f, null); }

  async function openVersionOf(v: number, key = reportKey, o: Origin | null = origin) {
    await run("Opening version", async () => {
      const k = await openVersionFile(`${key}:${v}`);
      if (!k) throw new Error("That version's file isn't in this browser");
      const a = await postForm("/api/analyze", { template: k.template, name: k.manifest.template });
      setTemplate(k.template); setAnalysis(a); setManifest(k.manifest); setBindings(k.bindings); setPayload(k.payload); setDataWb(k.data ?? null); setStep("template"); setOrigin(o); setReleased(null);
      setBaseline({ template: k.template, manifest: JSON.stringify(k.manifest), bindings: k.bindings });
      const r = store.releases[key]?.find((x) => x.v === v);
      const only = o?.names && o.aud?.clients?.length === 1 ? await findClient(o.aud.clients[0]) : null; // one client's own report: show it as theirs
      if (only) setViewer((w) => ({ ...w, client: only }));
      if (r) setViewer((w) => ({ ...w, on: r.effective > w.on ? r.effective : w.on }));
      setNotice(`Opened version ${v}${r ? `, which starts ${day(r.effective)}. The previews are dated that day` : ""}.`);
    });
  }

  /** The latest version of a report started in this browser. */
  function openOwn(key: string) {
    const r = [...(store.releases[key] ?? [])].sort((a, b) => b.v - a.v)[0];
    if (r?.report && mayLeave()) void openVersionOf(r.v, key, r.report);
  }
  function seeClients(report = "") { setUses(report); nav("reports"); }
  function toClient(id: string) { setCid(id); nav("clients"); }

  const ready = { template: !!manifest, data: !!payload };

  return (
    <div className="app">
      <header className="top">
        <div className="brand">
          <Logo />
          <div><strong>{BRAND.name}</strong><span className="brand-tag">{BRAND.tagline}</span></div>
        </div>
        <div className="ws" role="group" aria-label="Workspace">{([[true, "My workspace"], [false, "Demo firm"]] as const).map(([own, label]) => <button key={label} aria-pressed={mine === own} className={mine === own ? "on" : ""} title={own ? "Yours: starts empty" : "Made-up clients and reports, all set up"}
          onClick={() => { if (mine !== own && mayLeave()) moveTo(own ? "mine" : "demo"); }}>{label}</button>)}</div>
        <nav className="links">
          <a href="https://github.com/talentlam/msofficereport-prototype/blob/main/docs/GUIDE.md" target="_blank" rel="noreferrer">Guide</a>
          <a href="/api/docs" target="_blank" rel="noreferrer">API docs</a>
          <a href="https://github.com/talentlam/msofficereport-prototype" target="_blank" rel="noreferrer">GitHub</a>
          {health && <Badge tone={health.ok ? "good" : "bad"}>{health.ok ? `API ${health.version}` : "API offline"}</Badge>}
        </nav>
      </header>

      <div className={`layout ${narrow ? "nav-narrow" : ""} ${editing ? "editing" : ""}`}>
        <aside className={`steps ${narrow ? "narrow" : ""} ${manifest ? "with-report" : ""}`} aria-label="Steps">
          <button className="nav-toggle" onClick={toggleNav} title={narrow ? "Show the full menu" : "Shrink the menu to icons (more room for the slides)"}
            aria-label={narrow ? "Expand menu" : "Collapse menu"} aria-expanded={!narrow}>
            {narrow ? ICONS.expand : <>{ICONS.collapse}<span>Shrink menu</span></>}
          </button>
          {([["", PLACES], ...(manifest ? [[origin?.name ?? "Open report", REPORT]] : []), ["Tools", TOOLS]] as [string, NavItem[]][]).map(([title, items]) => (<Fragment key={items === REPORT ? "report" : title}>
            {title && <div className={`nav-sep ${items === REPORT ? "nav-open" : ""}`} role="separator" title={title}>{!narrow && <span>{title}</span>}</div>}
            {items.map((s) => {
              const disabled = ["render", "release", "compare"].includes(s.id) ? !(ready.template && ready.data) : !["home", "template", "data"].includes(s.id) && !health?.ok;
              const here = step === s.id || (s.id === "clients" && step === "sample");
              return (
                <button key={s.id} className={`step ${s.n ? "" : "tool "}${here ? "active" : ""}`} disabled={disabled}
                  onClick={() => { if (s.id === "shared") setSharedOpen(null); if (s.id === "clients" && here) setCid(""); if (s.id === "reports") setUses(""); if (s.id !== step) nav(s.id); }}
                  title={narrow ? `${s.n ? `${s.n} · ` : ""}${s.label}: ${s.hint}` : undefined} aria-label={`${s.n ? `Step ${s.n}: ` : ""}${s.label}`}
                  aria-current={here ? "step" : undefined}>
                  <span className="step-icon">{ICONS[s.id]}{s.n && <span className="step-n">{s.n}</span>}</span>
                  {!narrow && <span className="step-text"><span>{s.label}</span>{(!manifest || items === REPORT) && <small>{s.hint}</small>}</span>}
                </button>);
            })}
          </Fragment>))}
          {narrow ? (
            <div className="side-actions narrow">
              {!mine && <button className="icon-btn" onClick={loadSample} disabled={!!busy} title="Load sample" aria-label="Load sample">{ICONS.sample}</button>}
              {manifest && <label className="icon-btn file" title="Upload a changed deck" aria-label="Upload a changed deck">{ICONS.upload}
                <input type="file" accept=".pptx" onChange={(e) => { const f = e.target.files?.[0]; if (f) uploadTemplate(f); e.target.value = ""; }} /></label>}
              <button className={`icon-btn ${dev ? "on" : ""}`} onClick={() => setDev(!dev)} title={`Developer view: ${dev ? "on" : "off"}`} aria-pressed={dev} aria-label="Developer view">{ICONS.code}</button>
            </div>
          ) : (
            <div className="side-actions">
              {manifest && <FilePick label="Upload a changed deck" accept=".pptx" onFile={(f) => void uploadTemplate(f)} />}
              {step !== "home" && !mine && <button className="secondary" onClick={loadSample} disabled={!!busy}>Load sample</button>}
              {template && <p className="muted small">Template: {template.name} ({(template.size / 1048576).toFixed(1)} MB)</p>}
              {link && <p className="muted small">Library: <b>{link.slug} v{link.version}</b> ({link.status})</p>}
              {health?.ok && manifest && <p className="muted small">Upload limit: {uploadLimitLabel()}</p>}
              <label className="inline small dev-toggle" title="Show the underlying config (JSON, YAML, format codes) next to the friendly editors">
                <input type="checkbox" checked={dev} onChange={(e) => setDev(e.target.checked)} /> Developer view</label>
            </div>
          )}
        </aside>

        <main>
          {busy && <div className="banner info">{busy}…</div>}
          {error && <div className="banner bad"><pre>{error}</pre><button className="link" onClick={() => setError(null)}>dismiss</button></div>}
          <BuildStamp build={health?.build} />
          {manifest && <div hidden={step !== "template" && step !== "data"}><ContractChange manifest={manifest} resetKey={`${template?.name ?? ""}/${matched}`} open={() => { setStep("data"); setContractTick((n) => n + 1); }}
            bindings={bindings} setBindings={setBindings} payload={payload} setPayload={setPayload} /></div>}
          {notice && !error && <div className="banner good">{notice}{noticeAction && <> <button className="link" onClick={noticeAction.go}>{noticeAction.label}</button></>}</div>}

          {manifest && origin && store.ready && (["guide", "template", "data", "render", "release"] as Step[]).includes(step) && (
            <ReportBar origin={origin} edited={edited} store={store} viewer={viewer} setClient={(c) => void run("Getting their data", () => previewFor(c))} setOn={(on) => setViewer({ ...viewer, on })}
              release={step === "release"} versions={store.releases[reportKey] ?? []} goRelease={() => nav("release")} openVersion={(v) => void openVersionOf(v)} leave={leaveReport} seeClients={seeClients} toClient={toClient}
              pages={pagesOf(manifest)} setMine={setDetail} />
          )}
          {step === "shared" && wordingFor && <div className="banner info">Extra wording for {wordingFor}. <button className="link" onClick={() => { setWordingFor(null); nav("clients"); }}>Back to setting up {wordingFor}</button></div>}
          {step === "shared" && <SharedArea store={store} open={sharedOpen} setOpen={setSharedOpen} />}
          {manifest && payload && template && origin && step === "release" && (
            <ReleaseStep key={reportKey} origin={origin} edited={edited} template={template} manifest={manifest} payload={payload} bindings={bindings} dataWb={dataWb} store={store}
              versions={store.releases[reportKey] ?? []} go={(x) => nav(x as Step)}
              baseline={baseline} just={released?.r ?? null}
              takeBack={(v) => {
                store.dropRelease(reportKey, v);
                if (released?.r.v === v) released.back(); // the change is a draft again
                else if (v === 1 && origin.slug === null) setOrigin({ ...origin, kind: "new", clients: 0, who: undefined });
                setReleased(null);
              }}
              onReleased={(r, o) => {
                const was = { origin, baseline };
                if (origin.key) drafts.drop(origin.key); store.addRelease(o.key ?? o.slug ?? manifest.template, { ...r, report: o }); setReleased({ r, back: () => { setOrigin(was.origin); setBaseline(was.baseline); } }); setOrigin(o); setBaseline({ template, manifest: JSON.stringify(manifest), bindings });
              }} />
          )}

          {step === "home" && mine && <MyHome store={store} drafts={drafts.list} ready={!!health?.ok} newReport={newReport} openDraft={(d) => void openDraft(d)} openOwn={openOwn}
            open={manifest && origin && <p className="home-open">You have <b>{origin.name}</b> open. <button className="link" onClick={() => nav("template")}>Go back to it</button></p>} />}
          {step === "home" && !mine && (<div className="home">
            <p className="home-firm small"><Badge tone="info">Demo firm</Badge> Made-up clients and reports, all set up. To try a report of your own, use <button className="link" onClick={() => moveTo("mine")}>your workspace</button>.</p>
            <h1>What are you working on?</h1>
            {manifest && origin && <p className="home-open">You have <b>{origin.name}</b> open. <button className="link" onClick={() => nav("template")}>Go back to it</button></p>}
            <div className="home-doors">
              <section className="card" aria-label="One client"><span className="home-icon">{ICONS.clients}</span><h2>One client</h2><p className="muted small">Client service and onboarding</p>
                <p>Set up a new client, or change what one gets: their reports, benchmark and pages.</p>
                {health?.ok ? <ClientSearch main label="Client" value={null} placeholder="Find a client" onPick={(c) => toClient(c.id)} /> : null}
                <p className="small"><button className="link" disabled={!health?.ok} onClick={() => { setCid(""); nav("clients"); }}>New clients</button> · <button className="link" disabled={!health?.ok} onClick={() => nav("sample")}>They sent a sample</button></p></section>
              <section className="card" aria-label="One report"><span className="home-icon">{ICONS.reports}</span><h2>One report</h2><p className="muted small">Report design and production</p>
                <p>Change a report for every client who gets it, see who they are, or make a new one.</p>
                <button disabled={!health?.ok} onClick={() => seeClients()}>Choose a report</button>
                <div className="small"><FilePick label="New report from a PowerPoint" accept=".pptx" onFile={newReport} /></div></section>
              <section className="card" aria-label="Every report"><span className="home-icon">{ICONS.shared}</span><h2>Every report</h2><p className="muted small">Compliance and brand</p>
                <p>Change a cover or a disclosure once. Every report has it from the day you choose.</p>
                <button disabled={!health?.ok} onClick={() => { setSharedOpen(null); nav("shared"); }}>Open the shared pages</button></section>
            </div>
            <p className="home-sample">Just looking around? <button className="secondary" onClick={loadSample} disabled={!!busy}>Load the sample deck</button> <span className="muted small">A finished quarterly report with made-up data.</span></p>
          </div>)}

          {manifest && template && origin?.slug === null && step === "template" && openParts.length > 0 && !(sampleV2 || link) && (
            <Connect key={origin.key ?? "new"} template={template} manifest={manifest} open={openParts} first={openParts.length === unfilled(manifest, {}).length} client={viewer.client ? { id: viewer.client.portfolio?.id ?? viewer.client.id, name: viewer.client.name } : null} use={connect} />
          )}
          {manifest && step === "template" && (
            <TemplateStep shared={shared} managed={<SharedCard payload={payload} size={analysis?.slide_size} manifest={manifest} setManifest={setManifest} file={template} store={store} viewer={viewer} resolved={resolved} editTemplate={editTemplate as never}
              openPage={(id) => { setSharedOpen({ page: id }); nav("shared"); }} />} onEditing={setEditing} analysis={analysis} manifest={manifest} setManifest={setManifest} run={run} file={template} payload={payload} setPayload={setPayload} editTemplate={editTemplate}
              bindings={bindings} dataWb={dataWb} history={{ past: past.map((h) => h.label), future: future.map((h) => h.label), undo, redo }} dev={dev} />
          )}
          {manifest && step === "data" && (
            <SharedStrip manifest={manifest} viewer={viewer} resolved={resolved} store={store} setDetail={setDetail} />
          )}
          {manifest && step === "data" && (
            <DataStep shared={shared} focusField={focusField} manifest={manifest} setManifest={setManifest} template={template} payload={payload} setPayload={setPayload} bindings={bindings} setBindings={setBindings}
              dataWb={dataWb} setDataWb={setDataWb} run={run} analysis={analysis} dev={dev} contractTick={contractTick} dataJump={dataJump}
              client={viewer.client} slug={standardOf(origin)} keep={(x: Choice) => { if (viewer.client) setSettings(viewer.client.id, x, viewer.client); }} toClient={health?.ok && viewer.client ? () => toClient(viewer.client!.id) : undefined} />
          )}
          {manifest && payload && step === "render" && template && (
            <RenderStep shared={shared} template={template} manifest={manifest} payload={payload} health={health} run={run}
              bindings={bindings} dataWb={dataWb} setDataWb={setDataWb} />
          )}
          {(GUIDED[step] || (step === "shared" && wordingFor)) && (<div hidden={!GUIDED[step]}>
            <GuidedStep start={GUIDED[step] ?? "client"} cid={cid} setCid={setCid} uses={uses} setUses={setUses} client={viewer.client} slug={standardOf(origin)} setSettings={setSettings}
              newReport={<FilePick label="New report from a PowerPoint" accept=".pptx" onFile={newReport} />}
              store={store} addWording={(c, on, reports) => void addWording(c, on, reports)} manifest={manifest} analysis={analysis} bindings={bindings} dataWb={dataWb} payload={payload} deckName={origin?.name}
              drafts={drafts.list} openDraft={(d) => void openDraft(d)} dropDraft={drafts.drop} startNew={newReport}
              openReport={openReport} openOwn={openOwn} compared={compared} setCompared={setCompared} makeOwn={makeOwn}
              go={(to, sub) => {
                nav(to as Step);
                if (to === "data" && sub === "contract") setContractTick((n) => n + 1);
                else if (to === "data" && sub) setDataJump((j) => ({ mode: sub, n: (j?.n ?? 0) + 1 }));
              }} /></div>
          )}
          {step === "store" && <DataStoreStep />}
          {step === "setup" && <SetupStep health={health} analysis={analysis} run={run} />}
          {step === "catalog" && <CatalogStep manifest={manifest} analysis={analysis} bindings={bindings} name={template?.name?.replace(/\.pptx$/i, "")} setManifest={setManifest} run={run} />}
          {step === "library" && (
            <LibraryStep health={health} template={template} manifest={manifest} payload={payload} link={link} setLink={setLink} open={openVersion} run={run} />
          )}
          {manifest && payload && step === "compare" && template && (
            <CompareStep template={template} manifest={manifest} payload={payload} sampleV2={sampleV2} health={health} run={run}
              adopt={async (f: File, m: Json) => {
                await run("Adopting candidate", async () => {
                  const a = await postForm("/api/analyze", { template: f, name: m.template });
                  setTemplate(f); setAnalysis(a); setManifest(m); setStep("template");
                  setNotice(`Candidate adopted as version ${m.version}. Renders now use this template and manifest.`);
                });
              }} />
          )}
        </main>
      </div>
    </div>
  );
}

type Run = <T>(label: string, fn: () => Promise<T>) => Promise<T | undefined>;

// ====================================================================== 1. Template
function TemplateStep({ shared, managed, analysis, manifest, setManifest, run, file, payload, setPayload, editTemplate, bindings, dataWb, history, dev, onEditing }: {
  shared?: string; managed?: React.ReactNode; onEditing?: (open: boolean) => void; analysis: Json; manifest: Json; setManifest: (m: Json) => void; run: Run; file: File | null;
  payload: Json; setPayload: (p: Json) => void; editTemplate: (label: string, ops: EditOp[], extra?: EditExtra) => Promise<boolean>;
  bindings: string; dataWb: File | null; history: { past: string[]; future: string[]; undo: () => void; redo: () => void }; dev: boolean;
}) {
  const ctx: SlotCtx = { analysis, editTemplate, manifest, dev, payload, setManifest };
  const [selected, setSelected] = useState<string | null>(manifest.slots[0]?.id ?? null);
  const [picked, setPicked] = useState<{ slide: number; shape: number | null } | null>(null); // open in the slide editor
  useEffect(() => { onEditing?.(!!picked); return () => onEditing?.(false); }, [!!picked]); // eslint-disable-line react-hooks/exhaustive-deps
  const editorRef = useRef<HTMLDivElement>(null);
  // Two views of the slides:
  //  - "Placeholders" (for editing): the template, each {{placeholder}} shown as ‹name› in its own style, dotted-underlined.
  //  - "Final output": the deck the engine really produces from the current data (real pagination, formats, rules),
  //    drawn with the same renderer. What you see is what you'll download.
  const [view, setView] = useState<"placeholders" | "output">("placeholders");
  const [values, setValues] = useState(false); // editor chips: names or sample values
  const [display, setDisplay] = useState<{ for: File; file: Blob | null } | null>(null);
  const [output, setOutput] = useState<{ file: File; preview: Json; report: Json } | null>(null);
  const [updating, setUpdating] = useState(false);
  const [displayErr, setDisplayErr] = useState<string | null>(null);
  useEffect(() => {
    if (!file) return;
    let cancelled = false;
    postForm("/api/template/display", { template: file, ...(shared ? { shared, manifest: JSON.stringify(manifest) } : {}) })
      .then(async (r) => {
        const b = r.file_b64 ? b64ToFile(r.file_b64, "preview.pptx", PPTX) : await getBlob(r.download);
        if (!cancelled) { setDisplay({ for: file, file: b }); setDisplayErr(null); }
      })
      .catch((e) => { if (!cancelled) { setDisplay({ for: file, file: null }); setDisplayErr(String((e as Error).message ?? e)); } });
    return () => { cancelled = true; };
  }, [file, shared, JSON.stringify(manifest.shared)]); // eslint-disable-line react-hooks/exhaustive-deps
  // "Sample values" in the slide editor: a display copy with each placeholder, table and chart filled from the data
  const [valuesCopy, setValuesCopy] = useState<{ key: string; file: Blob } | null>(null);
  const valuesKey = values && file && payload ? `${file.name}:${file.size}:${file.lastModified}:${JSON.stringify(payload).length}:${JSON.stringify(manifest).length}` : null;
  useEffect(() => {
    if (!values || !file) return;
    if (!payload) { run("Making example data", async () => setPayload(await postJson("/api/sample-payload", { manifest }))); return; }
    let cancelled = false;
    const t = setTimeout(() => {
      postForm("/api/template/display", { template: file, payload: JSON.stringify(payload), manifest: JSON.stringify(manifest), locale: manifest.locale, shared })
        .then(async (r) => {
          const b = r.file_b64 ? b64ToFile(r.file_b64, "values.pptx", PPTX) : await getBlob(r.download);
          if (!cancelled && valuesKey) setValuesCopy({ key: valuesKey, file: b });
        })
        .catch((e) => { if (!cancelled) setDisplayErr(String((e as Error).message ?? e)); });
    }, 400);
    return () => { cancelled = true; clearTimeout(t); };
  }, [values, file, payload, manifest]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (view !== "output" || !file || !payload) return;
    let cancelled = false;
    setUpdating(true);
    const t = setTimeout(() => {
      postForm("/api/render", { template: file, manifest: JSON.stringify(manifest), payload: JSON.stringify(payload), shared })
        .then(async (r) => {
          const name = `${manifest.template}.pptx`;
          const f = r.file_b64 ? b64ToFile(r.file_b64, name, PPTX) : new File([await getBlob(r.download)], name, { type: PPTX });
          if (!cancelled) { setOutput({ file: f, preview: r.preview, report: r.report }); setDisplayErr(null); }
        })
        .catch((e) => { if (!cancelled) setDisplayErr(String((e as Error).message ?? e)); })
        .finally(() => { if (!cancelled) setUpdating(false); });
    }, 600); // follows the data and settings as they change
    return () => { cancelled = true; clearTimeout(t); };
  }, [view, file, payload, manifest, shared]); // eslint-disable-line react-hooks/exhaustive-deps
  const previewFile = display?.for === file ? display.file ?? file : null;
  const namesValues = (
    <div className="segmented small placeholders-toggle" role="group" aria-label="Show" title="What the slides show">
      <button className={view === "placeholders" ? "on" : ""} onClick={() => setView("placeholders")}>Placeholders</button>
      <button className={view === "output" ? "on" : ""} title="The deck exactly as it will be produced from the current data"
        onClick={async () => {
          setView("output");
          if (!payload) await run("Making example data", async () => setPayload(await postJson("/api/sample-payload", { manifest })));
        }}>Final output</button>
    </div>
  );
  const srcIndex: Record<number, number> = Object.fromEntries((analysis?.slides ?? []).map((s: Json) => [s.slide_id, s.index]));
  const viewNote = displayErr ? <span className="error-text">Couldn't update the slides ({displayErr}).</span>
    : updating ? <span className="view-busy">Producing the deck from the current data…</span>
    : view === "output" ? <span className="muted">The deck as it will be downloaded, from the data on <b>2 · Data</b>: {output?.report?.slides_out ?? "…"} slides
        {output && !output.report.ok ? <>, <span className="error-text">with problems (see 3 · Render)</span></> : ""}. Click <b>edit</b> on a slide to change its template slide.</span>
    : <span className="muted"><code>‹names›</code> (dotted underline) are filled from the data; everything else is fixed. Click any text or component to edit it.</span>;
  // The editor fills the screen below the header. When it opens or moves to another slide, snap it into place at
  // once (no smooth scroll), and again while slide images above it finish loading -- unless the user scrolls.
  const snapEditor = () => {
    let userScrolled = false;
    const stop = () => { userScrolled = true; };
    const snap = () => { if (!userScrolled) editorRef.current?.scrollIntoView({ behavior: "auto", block: "start" }); };
    window.addEventListener("wheel", stop, { passive: true });
    window.addEventListener("touchmove", stop, { passive: true });
    window.addEventListener("keydown", stop);
    // slide images above the editor keep loading for a few seconds: hold the editor in place while they do
    const ro = new ResizeObserver(() => snap());
    ro.observe(document.body);
    setTimeout(snap, 30);
    setTimeout(() => {
      ro.disconnect();
      window.removeEventListener("wheel", stop); window.removeEventListener("touchmove", stop); window.removeEventListener("keydown", stop);
    }, 6000);
  };
  // While the editor is open and in view, keep it where it is when things above it change size (notices, images):
  // its top stays at the snap line. Scrolled away (to the slide list, say), it's left alone.
  useEffect(() => {
    if (!picked) return;
    const SNAP = 54;
    const ro = new ResizeObserver(() => {
      const t = editorRef.current?.getBoundingClientRect().top;
      if (t !== undefined && Math.abs(t - SNAP) > 2 && Math.abs(t - SNAP) < 160) window.scrollBy({ top: t - SNAP, behavior: "auto" });
    });
    ro.observe(document.body);
    return () => ro.disconnect();
  }, [!!picked]); // eslint-disable-line react-hooks/exhaustive-deps
  const pick = (p: { slide: number; shape: number | null } | null) => {
    const moved = p && (!picked || picked.slide !== p.slide); // the editor opens (or moves) to that slide's place
    setPicked(p);
    if (moved) snapEditor();
  };
  const [contract, setContract] = useState<Json>(null);
  const [showJson, setShowJson] = useState(false);
  const slot = manifest.slots.find((s: Json) => s.id === selected);

  // map analysis shapes to the current manifest's slot ids (ids may have been renamed in the editor)
  const slides = useMemo(() => {
    const byLoc: Record<string, string> = {};
    for (const s of manifest.slots) byLoc[`${s.locator.slide_id}:${s.locator.shape_id}`] = s.id;
    return (analysis?.slides ?? []).map((sl: Json) => ({
      ...sl, shapes: sl.slide_id === manifest.shared?.cover?.slide_id ? [] // a shared page: nothing on it is this report's to edit
        : sl.shapes.map((sh: Json) => ({ ...sh, slot_id: byLoc[`${sl.slide_id}:${sh.shape_id}`] ?? null })).filter((sh: Json) => !sh.slot_id || sh.slot_id !== manifest.shared?.disclosures?.slot),
    }));
  }, [analysis, manifest]);
  const managedSlide = (id: number) => id === manifest.shared?.cover?.slide_id || (!!manifest.shared?.disclosures && manifest.slots.some((s: Json) => s.id === manifest.shared.disclosures.slot && s.locator.slide_id === id));

  function updateSlot(id: string, patch: Json) {
    setManifest({ ...manifest, slots: manifest.slots.map((s: Json) => (s.id === id ? { ...s, ...patch } : s)) });
    if (patch.id && patch.id !== id) setSelected(patch.id);
  }
  function updateSlide(slideId: number, patch: Json) {
    setManifest({ ...manifest, slides: manifest.slides.map((s: Json) => (s.slide_id === slideId ? { ...s, ...patch } : s)) });
  }

  return (
    <>
      {managed}
      <section className="card">
        <div className="card-head">
          <h2>Slides and slots</h2>
          <div className="legend">{Object.entries({ table: "table", chart: "chart", rich_text: "text", image: "image", toc: "contents" }).map(([k, v]) => <span key={k}><i style={{ background: SLOT_COLORS[k] }} />{v}</span>)}</div>
        </div>
        <p className="muted small">Click a coloured box to edit that component. Click any other text (it's <b>fixed</b>: the same in every deck) to change its wording, turn part of it into a <code>{"{{placeholder}}"}</code>, or make it a component. In the wireframe, dashed boxes are fixed shapes.</p>
        <p className="small view-note">{viewNote}</p>
        {analysis && view === "output" && (output ? (
          <SlideView slides={output.preview.slides} size={output.preview.slide_size} file={output.file} controls={namesValues}
            extraCaption={(s: Json) => {
              const src = output.report.slide_sources?.[s.index];
              const n = src != null ? srcIndex[src] : undefined;
              return n === undefined ? null : (<>
                <span className="muted small">from template slide {n + 1}</span>
                <button className="link small" onClick={() => { setView("placeholders"); pick({ slide: src, shape: null }); }}>edit</button>
              </>);
            }} />
        ) : <div className="row small">{namesValues}<span className="muted">Producing the deck…</span></div>)}
        {analysis && view === "placeholders" && <SlideView slides={slides} size={analysis.slide_size} manifest={manifest} selected={selected} onSelect={setSelected} file={previewFile}
          picked={picked?.shape != null ? `${picked.slide}:${picked.shape}` : null} onPick={(sl, sh) => pick({ slide: sl, shape: sh })}
          controls={namesValues} extraCaption={(s: Json) => managedSlide(s.slide_id) ? <span className="help" title="Kept once for every report. Change it under Shared pages; here you can only choose which one to use."><Badge tone="info">shared page</Badge></span> : null}
          inline={picked && analysis ? { slideId: picked.slide, node: (
            <div ref={editorRef}>
              <SlideEditor slides={slides} size={analysis.slide_size} file={values ? (valuesCopy?.key === valuesKey ? valuesCopy!.file : valuesCopy?.file ?? previewFile) : previewFile} manifest={manifest} payload={payload} bindings={bindings} dataWb={dataWb}
                picked={picked} setPicked={(p) => { pick(p); const sh = p && slides.find((x: Json) => x.slide_id === p.slide)?.shapes.find((x: Json) => x.shape_id === p.shape); if (sh?.slot_id) setSelected(sh.slot_id); }}
                apply={editTemplate} history={history} close={() => setPicked(null)} values={values} setValues={setValues}
                slotPanel={(id, part) => { const s = manifest.slots.find((x: Json) => x.id === id); return s ? <SlotEditor key={`${s.id}:${part ?? ""}`} slot={s} update={(p) => updateSlot(s.id, p)} ctx={ctx} part={part} /> : null; }} />
            </div>) } : null} />}
        {analysis && !picked && <div className="row"><button className="secondary" onClick={() => pick({ slide: slides[0]?.slide_id, shape: null })}>✎ Edit text on the slides</button>
          <span className="muted small">Change wording, add placeholders, find values to templatize.</span></div>}
      </section>


      <div className="two-col settings">
        <section className="card">
          <h2>Component settings</h2>
          <p className="muted small">Tip: click a component on a slide (✎ Edit text on the slides) to change it right next to it.</p>
          <div className="chips">
            {manifest.slots.filter((s: Json) => s.id !== manifest.shared?.disclosures?.slot).map((s: Json) => (
              <button key={s.id} className={`chip ${s.id === selected ? "on" : ""}`} style={{ borderColor: SLOT_COLORS[s.type] }} onClick={() => setSelected(s.id)}>{s.id}</button>
            ))}
          </div>
          {slot ? <SlotEditor key={slot.id} slot={slot} update={(p) => updateSlot(slot.id, p)} ctx={ctx} /> : manifest.slots.length ? <p className="muted">Pick a component above or on a slide.</p>
            : <p className="muted">No slots detected. Name shapes slot:&lt;id&gt; in PowerPoint and re-upload, or click a text box and make it a component.</p>}
        </section>

        <section className="card">
          <h2>Template settings</h2>
          {assistantAvailable() && <AssistBox manifest={manifest} payload={payload} assistant={assistantAvailable()} applyManifest={(m) => setManifest(m)}
            applyTemplate={(label, ops, m) => editTemplate(label, ops as EditOp[], m ? { manifest: m } : {})} />}
          <div className="form">
            <label>Template name<input value={manifest.template} onChange={(e) => setManifest({ ...manifest, template: e.target.value })} /></label>
            <label>Version<input type="number" value={manifest.version} onChange={(e) => setManifest({ ...manifest, version: Number(e.target.value) })} /></label>
            <label>Locale (number & currency format)
              <select value={manifest.locale} onChange={(e) => setManifest({ ...manifest, locale: e.target.value })}>{LOCALES.map((l) => <option key={l}>{l}</option>)}</select>
            </label>
          </div>
          <h3>Slide structure</h3>
          {!dev ? <SlideSentences slides={manifest.slides} update={updateSlide} slots={manifest.slots} /> : (
          <table className="grid">
            <thead><tr><th>Slide</th><th title="Listed in a table of contents, with its page numbers worked out after pagination">Section (contents)</th><th>Repeat for each item in…</th><th>Include only if…</th></tr></thead>
            <tbody>
              {manifest.slides.map((s: Json, i: number) => (
                <tr key={s.slide_id}>
                  <td>{i + 1}</td>
                  <td><input placeholder="e.g. Performance" value={s.section ?? ""} onChange={(e) => updateSlide(s.slide_id, { section: e.target.value || null })} /></td>
                  <td><input placeholder="e.g. regions" value={s.repeat ?? ""} onChange={(e) => updateSlide(s.slide_id, { repeat: e.target.value || null })} /></td>
                  <td><input placeholder="e.g. transactions" value={s.include_if ?? ""} onChange={(e) => updateSlide(s.slide_id, { include_if: e.target.value || null })} /></td>
                </tr>
              ))}
            </tbody>
          </table>
          )}
          <p className="small muted">Slides with a section are listed in a table named <code>slot:toc</code> (cells <code>{"{{.title}}"}</code>, <code>{"{{.page}}"}</code> or <code>{"{{.pages}}"}</code>), and <code>{"{{slide.number}}"}</code> / <code>{"{{slide.count}}"}</code> work in any text. Both are filled after tables have spilled onto extra slides and conditional slides were dropped.</p>
          <h3>Header &amp; footer</h3>
          <HeaderFooter analysis={analysis} manifest={manifest} bindings={bindings} editTemplate={editTemplate} />
          <h3>Placeholders and how they're shown</h3>
          {manifest.tokens.length ? (
            <table className="grid compact">
              <tbody>{manifest.tokens.map((t: string) => {
                const fs = formatsOf(analysis, t);
                const same = new Set(fs).size <= 1;
                return (
                  <tr key={t}>
                    <td><span className="tok tok-val">{t}</span></td>
                    <td className="small muted">{fs.length} place{fs.length === 1 ? "" : "s"}</td>
                    <td><FormatSelect value={same ? fs[0] ?? "" : "__mixed"} kindHint={fmtKind(fs[0] ?? "")} locale={manifest.locale} label={`Format of ${t}`}
                      onChange={(f) => f !== "__mixed" && editTemplate(`Showed ${t} as ${f || "unchanged"}`, [{ op: "set_format", path: t, format: f }])} />
                      {!same && <div className="muted small">shown {new Set(fs).size} ways; choosing one applies it everywhere</div>}
                      {dev && <div className="mono small muted">{[...new Set(fs)].map((f) => `{{${t}${f ? `|${f}` : ""}}}`).join("  ")}</div>}</td>
                  </tr>
                );
              })}</tbody>
            </table>
          ) : <p className="muted small">none</p>}
          <h3>Chart colours by name</h3>
          <NameColorsEditor manifest={manifest} setManifest={setManifest} />
          <h3>Shared styles</h3>
          <p className="muted small">Used by every table's rules and row styles (a table's own styles take precedence).</p>
          {dev ? <JsonEditor label="Shared style map" value={manifest.style_map ?? {}} onChange={(v) => setManifest({ ...manifest, style_map: v })} rows={6} />
            : <StyleMapEditor value={manifest.style_map ?? {}} onChange={(v) => setManifest({ ...manifest, style_map: v })} />}
          <div className="row">
            <button className="secondary" onClick={() => run("Building contract", async () => setContract(await postJson("/api/contract", { manifest })))}>Show data contract</button>
            <button className="secondary" onClick={() => download(new Blob([JSON.stringify(manifest, null, 2)], { type: "application/json" }), `${manifest.template}.manifest.json`)}>Download manifest</button>
            {dev && <button className="link" onClick={() => setShowJson(!showJson)}>{showJson ? "Hide" : "Edit"} manifest JSON</button>}
          </div>
          {dev && showJson && <JsonEditor label="Manifest JSON" value={manifest} onChange={setManifest} rows={22} />}
        </section>
      </div>

      {contract && (
        <section className="card">
          <div className="card-head"><h2>Data contract</h2><button className="link" onClick={() => setContract(null)}>close</button></div>
          <p className="muted small">What a data producer, citizen developer or agent must send. Generated from the manifest; agents fetch it via <code>POST /api/contract</code>.</p>
          <div className="row small"><button className="secondary" onClick={() => download(new Blob([dataDictionary(contract)], { type: "text/csv" }), `${manifest.template}-data-dictionary.csv`)}>Download data dictionary (.csv)</button>
            <span className="muted">Descriptions and types are suggested from the template; edit them under <b>2 · Data → Field by field → about…</b></span></div>
          <table className="grid">
            <thead><tr><th>Path</th><th>Type</th><th><span className="help" title={OPTIONAL_HELP}>Required</span></th><th>What it is · how to send it</th></tr></thead>
            <tbody>
              {Object.entries(contract.fields ?? {}).map(([p, f]: [string, Json]) => {
                const v = contract.summary[p];
                return (
                  <tr key={p} className={v ? "" : "sub"}><td><code>{p}</code></td><td>{TYPE_LABEL[f.type] ?? f.type}</td><td>{v ? (v.required ? "yes" : "no") : ""}</td>
                    <td className="small">{f.description}{f.suggested?.length && !f.reviewed ? <span className="muted"> (suggested)</span> : null}
                      <div className="muted">Send {f.how}.{f.example !== undefined && f.example !== null && typeof f.example !== "object" ? <> e.g. <code>{JSON.stringify(f.example)}</code></> : null}</div>
                      {f.notes && <div>Notes: {f.notes}</div>}</td></tr>
                );
              })}
            </tbody>
          </table>
          <details><summary>JSON Schema</summary><pre className="code">{JSON.stringify(contract.schema, null, 2)}</pre></details>
        </section>
      )}

      {analysis && (analysis.warnings?.length > 0 || analysis.candidates?.length > 0) && (
        <section className="card">
          <h2>Analyzer notes</h2>
          <Findings items={analysis.warnings} />
          {analysis.candidates?.length > 0 && (<>
            <h3>Possible slots not bound yet</h3>
            <ul className="small">{analysis.candidates.map((c: Json, i: number) => <li key={i}>Slide {c.slide}, “{c.name}” ({c.kind}): {c.reason}</li>)}</ul>
          </>)}
        </section>
      )}
    </>
  );
}

function AddRowType({ onAdd }: { onAdd: (name: string) => void }) {
  const [name, setName] = useState("");
  return (
    <div className="row">
      <input style={{ width: 180 }} placeholder="new row type, e.g. subtotal" value={name} onChange={(e) => setName(e.target.value)} />
      <button className="link" disabled={!name.trim()} onClick={() => { onAdd(name.trim()); setName(""); }}>+ add</button>
    </div>
  );
}

function csv(list: string[] | undefined) { return (list ?? []).join(", "); }
function parseCsv(s: string) { return s.split(",").map((x) => x.trim()).filter(Boolean); }

type SlotCtx = { analysis: Json; editTemplate: (label: string, ops: EditOp[], extra?: EditExtra) => Promise<boolean>; manifest: Json; dev: boolean; payload?: Json; setManifest?: (m: Json) => void };

/** Per table column: the format its example-row placeholder uses, editable with live examples. */
function ColumnFormats({ slot, update, ctx }: { slot: Json; update: (p: Json) => void; ctx: SlotCtx }) {
  const where: [number, number][] = [[slot.locator.slide_id, slot.locator.shape_id]];
  const shape = ctx.analysis?.slides?.find((s: Json) => s.slide_id === slot.locator.slide_id)?.shapes.find((x: Json) => x.shape_id === slot.locator.shape_id);
  return (
    <table className="grid compact">
      <thead><tr><th>Column</th><th>In the example row</th><th>Shown as</th></tr></thead>
      <tbody>{slot.columns.map((c: string, i: number) => {
        const fs = formatsOf(ctx.analysis, `.${c}`, where);
        const tokenised = fs.length > 0;
        const cur = tokenised ? fs[0] : slot.column_formats?.[c] ?? "";
        const cell = (shape?.paragraphs ?? []).find((p: Json) => p.cell && p.cell[0] > 0 && p.cell[1] === i && p.text.trim())?.text ?? "";
        return (
          <tr key={c}>
            <td><code>{c}</code></td>
            <td className="small muted">{cell.replace(/\{\{\s*\.?([\w.]+)[^}]*\}\}/g, "‹$1›").slice(0, 40)}</td>
            <td><FormatSelect value={cur} locale={ctx.manifest.locale} label={`Format of ${c}`}
              kindHint={fmtKind(cur) === "text" && /amount|value|price|weight|return|pct|total|count|qty|quantity|income|difference|excess/i.test(c) ? "number" : undefined}
              onChange={(f) => tokenised
                ? ctx.editTemplate(`Showed ${c} as ${f || "unchanged"}`, [{ op: "set_format", path: `.${c}`, format: f, shapes: where }])
                : update({ column_formats: { ...(slot.column_formats ?? {}), [c]: f } })} />
              {ctx.dev && <span className="mono small muted"> {tokenised ? `{{.${c}${cur ? `|${cur}` : ""}}}` : `column_formats.${c} = "${cur}"`}</span>}</td>
          </tr>
        );
      })}</tbody>
    </table>
  );
}

/** Per row type: the format of each value in its example row. In a transposed table the rows are the statistics
 *  (a percent row, a currency row, …), so this is where numbers get their look. Edits the template's tokens. */
function RowFormats({ slot, ctx }: { slot: Json; ctx: SlotCtx }) {
  const shape = ctx.analysis?.slides?.find((s: Json) => s.slide_id === slot.locator.slide_id)?.shapes.find((x: Json) => x.shape_id === slot.locator.shape_id);
  const base = { slide_id: slot.locator.slide_id, shape_id: slot.locator.shape_id };
  const rows = Object.entries(slot.row_types ?? {}).map(([rt, spec]: [string, Json]) => {
    const paras: Json[] = (shape?.paragraphs ?? []).filter((p: Json) => p.cell && p.cell[0] === spec.proto_row);
    const label = paras.find((p) => p.cell[1] === 0)?.text.replace(/\{\{\s*@row[^}]*\}\}/g, "").replace(/\{\{\s*\.?([\w.]+)[^}]*\}\}/g, "‹$1›") ?? "";
    const tokens = paras.filter((p) => p.cell[1] > 0).flatMap((p) => [...p.text.matchAll(TOKEN)]
      .filter((m) => m[1].trim().startsWith(".") && m[1].trim().length > 1).map((m) => ({ p, m })));
    return { rt, label, tokens };
  });
  return (
    <table className="grid compact">
      <thead><tr><th>Row type</th><th>Example row</th><th>Values shown as</th></tr></thead>
      <tbody>{rows.map(({ rt, label, tokens }) => (
        <tr key={rt}>
          <td><code>{rt}</code></td>
          <td className="small muted">{label.slice(0, 40)}</td>
          <td>{tokens.length ? tokens.map(({ p, m }, k) => {
            const filters = (m[2] ?? "").replace(/^\|/, "").split("|").map((f: string) => f.trim()).filter(Boolean);
            const dflt = filters.filter((f: string) => f.startsWith("default")).map((f: string) => `|${f}`).join("");
            const cur = filters.filter((f: string) => !f.startsWith("default")).join("|");
            const path = m[1].trim();
            return (
              <div key={k} className="row">
                {tokens.length > 1 && <span className="tok tok-col">{path.slice(1)}</span>}
                <FormatSelect value={cur} locale={ctx.manifest.locale} label={`Format of ${rt} row`} kindHint={fmtKind(cur) === "text" ? "number" : undefined}
                  onChange={(f) => ctx.editTemplate(`Showed ${rt} rows as ${f || "unchanged"}`, [{
                    op: "replace_range", ...base, frame: p.frame, para: p.para, start: m.index!, end: m.index! + m[0].length,
                    text: `{{${path}${f ? `|${f}` : ""}${dflt}}}`,
                  }])} />
                {ctx.dev && <span className="mono small muted">{m[0]}</span>}
              </div>
            );
          }) : <span className="muted small">no values (text only)</span>}</td>
        </tr>
      ))}</tbody>
    </table>
  );
}

/** A transposed table: one template column repeated for each item of the data (one column per fund, say). */
function RepeatColumnsEditor({ slot, update }: { slot: Json; update: (p: Json) => void }) {
  const rc = slot.repeat_columns;
  return (
    <div className="repeat-cols">
      <label className="inline"><input type="checkbox" checked={!!rc} onChange={(e) => update({ repeat_columns: e.target.checked
        ? { proto_col: Math.min(1, slot.columns.length - 1), fields: [], max_per_slide: 6, continuation_title: " ({first}–{last} of {total})" } : null })} />
        <b>Repeat a column for each item</b> <span className="muted small">(a transposed table: e.g. one column per fund, statistics as rows)</span></label>
      {rc && (<>
        <div className="form-row">
          <label>Example column (repeated)<select value={rc.proto_col} onChange={(e) => update({ repeat_columns: { ...rc, proto_col: Number(e.target.value) } })}>
            {slot.columns.map((c: string, i: number) => <option key={i} value={i}>{i + 1}. {c}</option>)}</select></label>
          <label>Columns per slide<input type="number" min={1} value={rc.max_per_slide} onChange={(e) => update({ repeat_columns: { ...rc, max_per_slide: Math.max(1, Number(e.target.value)) } })} /></label>
        </div>
        <label>Title when it continues on more slides<input value={rc.continuation_title ?? ""} placeholder=" ({first}–{last} of {total})"
          onChange={(e) => update({ repeat_columns: { ...rc, continuation_title: e.target.value || null } })} /></label>
        <p className="small muted">
          {rc.fields?.length ? <>Each column's header shows its <code>{rc.fields.join(", ")}</code>. </> : <>Type a placeholder such as <code>{"{{.fund}}"}</code> in this column's header so each column shows its name. </>}
          The data lists the columns (<code>columns: [{"{"}{rc.fields?.[0] ?? "fund"}: …{"}"}]</code>) and each row gives one value per column. The example column's width is shared by the columns on a slide; more continue on the next slide, with the other columns repeated.
        </p>
      </>)}
    </div>
  );
}

export type SlotPart = "columns" | "rows" | "look" | "more" | "series" | "colors" | "axis";

/** One row per table column: the header on the slide, the data field that fills it, the example cell, its format. */
function TableColumns({ slot, update, ctx }: { slot: Json; update: (p: Json) => void; ctx: SlotCtx }) {
  const where: [number, number][] = [[slot.locator.slide_id, slot.locator.shape_id]];
  const shape = ctx.analysis?.slides?.find((s: Json) => s.slide_id === slot.locator.slide_id)?.shapes.find((x: Json) => x.shape_id === slot.locator.shape_id);
  const paras: Json[] = shape?.paragraphs ?? [];
  const headerRow = Math.min(...Object.values(slot.row_types ?? {}).map((r: Json) => r.proto_row), 99) > 0 ? 0 : -1;
  const [drafts, setDrafts] = useState<Record<number, string>>({});
  return (
    <table className="grid compact table-columns">
      <thead><tr><th>#</th><th>Header on the slide</th><th>Filled from</th><th>Shown as</th></tr></thead>
      <tbody>{slot.columns.map((c: string, i: number) => {
        const head = headerRow === 0 ? paras.find((p) => p.cell && p.cell[0] === 0 && p.cell[1] === i) : null;
        const fs = formatsOf(ctx.analysis, `.${c}`, where);
        const tokenised = fs.length > 0;
        const cur = tokenised ? fs[0] : slot.column_formats?.[c] ?? "";
        const cell = paras.find((p) => p.cell && p.cell[0] > 0 && p.cell[1] === i && p.text.trim())?.text ?? "";
        return (
          <tr key={c}>
            <td className="muted small">{i + 1}</td>
            <td>{head ? <input className="col-head" value={drafts[i] ?? head.text} aria-label={`Header of column ${i + 1}`}
              onChange={(e) => setDrafts({ ...drafts, [i]: e.target.value })}
              onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }}
              onBlur={() => {
                const v = drafts[i];
                if (v !== undefined && v !== head.text) ctx.editTemplate(`Renamed the ${c} column header`, [{ op: "replace_range", slide_id: slot.locator.slide_id, shape_id: slot.locator.shape_id, frame: head.frame, para: head.para, start: 0, end: head.text.length, text: v }]);
                setDrafts(({ [i]: _, ...rest }) => rest);
              }} /> : <span className="muted small">no header row</span>}</td>
            <td><span className="tok tok-col" title={cell ? `Example cell: ${cell}` : undefined}>{c}</span></td>
            <td><FormatSelect value={cur} locale={ctx.manifest.locale} label={`Format of ${c}`}
              kindHint={fmtKind(cur) === "text" && /amount|value|price|weight|return|pct|total|count|qty|quantity|income|difference|excess/i.test(c) ? "number" : undefined}
              onChange={(f) => tokenised
                ? ctx.editTemplate(`Showed ${c} as ${f || "unchanged"}`, [{ op: "set_format", path: `.${c}`, format: f, shapes: where }])
                : update({ column_formats: { ...(slot.column_formats ?? {}), [c]: f } })} /></td>
          </tr>
        );
      })}</tbody>
    </table>
  );
}

function SlotEditor({ slot, update, ctx, part }: { slot: Json; update: (p: Json) => void; ctx?: SlotCtx; part?: SlotPart }) {
  const dev = ctx?.dev ?? true;
  const [id, setId] = useState(slot.id);
  const o = slot.options ?? {};
  const setOpt = (p: Json) => update({ options: { ...o, ...p } });
  const sentences = !dev && (slot.type === "table" || slot.type === "rich_text" || slot.type === "text");
  const table = slot.type === "table";
  const tabbed = table || slot.type === "chart";
  const show = (k: SlotPart) => !part || part === k;
  const heading = (t: string, hint?: string) => !part && table ? <h4 className="slot-part">{t}{hint && <span className="muted small"> {hint}</span>}</h4> : null;
  const looks = ctx?.analysis?.slides?.find((s: Json) => s.slide_id === slot.locator.slide_id)?.shapes.find((x: Json) => x.shape_id === slot.locator.shape_id)?.row_looks ?? null;
  return (
    <div className="form">
      {!part && ctx?.setManifest && assistantAvailable() && <AssistBox manifest={ctx.manifest} slotId={slot.id} payload={ctx.payload ?? {}} assistant={assistantAvailable()}
        applyManifest={(m) => ctx.setManifest!(m)} applyTemplate={(label, ops, m) => ctx.editTemplate(label, ops as EditOp[], m ? { manifest: m } : {})} />}
      {!table && sentences && <TextSentences slot={slot} update={update} />}
      {(!tabbed || show("more")) && (<>
        {heading("More", "names and rarely used options")}
        <label>{tabbed ? "Name in the data" : "Slot id (the payload key)"} <span className="muted small">(the key the data sends this {table ? "table" : slot.type === "chart" ? "chart" : "component"} under)</span>
          <input value={id} onChange={(e) => setId(e.target.value)} onBlur={() => id && id !== slot.id && update({ id: id.trim() })} />
        </label>
        <div className="row">
          <Badge tone="info">{slot.type}</Badge>
          <span className="muted small">shape “{slot.locator.shape_name}”</span>
          {!sentences && <label className="inline" title={OPTIONAL_HELP}><input type="checkbox" checked={!!slot.optional} onChange={(e) => update({ optional: e.target.checked })} /> <span className="help">optional</span></label>}
        </div>
      </>)}
      {(slot.type === "rich_text" || slot.type === "text") && !sentences && (<>
        <label>Kind<select value={slot.type} onChange={(e) => update({ type: e.target.value })}><option value="rich_text">rich text (Markdown-lite, links)</option><option value="text">plain text</option></select></label>
        <label>If the text doesn't fit<select value={o.overflow} onChange={(e) => setOpt({ overflow: e.target.value })}><option value="shrink">shrink the font</option><option value="truncate">truncate with …</option><option value="none">leave it</option></select></label>
        <label>Minimum font (pt)<input type="number" value={o.min_font_pt} onChange={(e) => setOpt({ min_font_pt: Number(e.target.value) })} /></label>
        {slot.type === "rich_text" && <label>Styling in the data<select value={o.markup ?? "auto"} onChange={(e) => setOpt({ markup: e.target.value })}>
          <option value="auto">auto (HTML when it has tags, else Markdown-lite)</option><option value="html">HTML</option><option value="markdown">Markdown-lite</option><option value="plain">plain (shown as typed)</option></select></label>}
        {slot.optional && <label>Text when the data has none <span className="muted small">(empty: leave the box empty)</span>
          <input value={slot.missing_text ?? ""} placeholder="e.g. n/a" onChange={(e) => update({ missing_text: e.target.value === "" ? null : e.target.value })} /></label>}
      </>)}
      {table && (<>
        {show("columns") && (<>
          {heading("Columns", "left to right, as on the slide")}
          {dev && <label>Columns (payload field per table column, left to right)<input value={csv(slot.columns)} onChange={(e) => update({ columns: parseCsv(e.target.value) })} /></label>}
          {ctx && slot.repeat_columns && (<>
            <span className="label">Row formats <span className="muted small">(each row type is a kind of statistic: pick how its numbers look)</span></span>
            <RowFormats slot={slot} ctx={ctx} />
          </>)}
          {ctx && !slot.repeat_columns && (<>
            {dev ? <ColumnFormats slot={slot} update={update} ctx={ctx} /> : <TableColumns slot={slot} update={update} ctx={ctx} />}
            <p className="muted small">Each column is filled from the field of the same name in every data row. To add or remove a column, change the table in PowerPoint and upload it again; formats, styles and rules carry over.</p>
            {Object.keys(slot.row_types ?? {}).length > 1 && (
              <details className="small"><summary>A different format for some kinds of row (e.g. a subtotal)</summary><RowFormats slot={slot} ctx={ctx} /></details>
            )}
          </>)}
        </>)}
        {show("rows") && (<>
          {heading("Rows", "kinds of row, empty data, long tables, merging")}
          {sentences && <TableSentences slot={slot} update={update} />}
          {!sentences && (<>
          <div>
            <span className="label">Row types → prototype row in the template (0 = header)</span>
            <table className="grid compact">
              <tbody>
                {Object.entries(slot.row_types).map(([name, spec]: [string, Json]) => (
                  <tr key={name}>
                    <td><code>{name}</code></td>
                    <td><input type="number" min={0} value={spec.proto_row} onChange={(e) => update({ row_types: { ...slot.row_types, [name]: { proto_row: Number(e.target.value) } } })} /></td>
                    <td><button className="link" onClick={() => { const r = { ...slot.row_types }; delete r[name]; update({ row_types: r }); }}>remove</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
            <AddRowType onAdd={(n) => update({ row_types: { ...slot.row_types, [n]: { proto_row: 1 } } })} />
          </div>
          <label>If rows don't fit<select value={o.overflow} onChange={(e) => setOpt({ overflow: e.target.value })}>
            <option value="paginate">spill onto continuation slides</option><option value="shrink">shrink fonts, then spill</option>
            <option value="truncate">truncate with “+ n more rows”</option><option value="error">fail the render</option><option value="none">ignore</option></select></label>
          <div className="form-row">
            <label>Keep with next row (never end a slide)<input value={csv(o.keep_with_next)} onChange={(e) => setOpt({ keep_with_next: parseCsv(e.target.value) })} /></label>
            <label>Min rows on last slide<input type="number" value={o.min_rows_last_page} onChange={(e) => setOpt({ min_rows_last_page: Number(e.target.value) })} /></label>
          </div>
          <div className="form-row">
            <label>Continuation slides: table top (in)<input type="number" step="0.1" placeholder="same as page 1" value={o.continuation_top_in ?? ""} onChange={(e) => setOpt({ continuation_top_in: e.target.value === "" ? null : Number(e.target.value) })} /></label>
            <label>Lowest table edge (in)<input type="number" step="0.1" placeholder="slide height − 0.5" value={o.max_bottom_in ?? ""} onChange={(e) => setOpt({ max_bottom_in: e.target.value === "" ? null : Number(e.target.value) })} /></label>
          </div>
          <label>Title suffix on continuation slides<input value={o.continuation_title ?? ""} onChange={(e) => setOpt({ continuation_title: e.target.value || null })} /></label>
          <div className="form-row">
            <label>Merge repeated values in columns (in order, e.g. region, product)<input value={csv(slot.merge?.columns)} onChange={(e) => {
              const cols = parseCsv(e.target.value);
              update({ merge: cols.length ? { row_types: ["detail"], mode: "merge", ...(slot.merge ?? {}), columns: cols } : null });
            }} /></label>
            <label>Repeated values<select value={slot.merge?.mode ?? "merge"} disabled={!slot.merge} onChange={(e) => update({ merge: { ...slot.merge, mode: e.target.value } })}>
              <option value="merge">merge cells</option><option value="blank">blank the repeats</option></select></label>
          </div>
          {slot.merge && (
            <label>…but only within (a merge never crosses a change in these columns, e.g. region)<input value={csv(slot.merge?.within)}
              placeholder="optional" onChange={(e) => update({ merge: { ...slot.merge, within: parseCsv(e.target.value) } })} /></label>
          )}
          </>)}
          <span className="label">How each kind of row looks</span>
          <RowTypeStyles slot={slot} shared={ctx?.manifest?.style_map ?? {}} update={update} looks={looks} />
        </>)}
        {show("look") && (<>
          {heading("Highlighting", "styles, and rules that apply them to the data")}
          <p className="muted small">Two steps: name a <b>style</b> (a look, e.g. “negative” = red text), then a <b>rule</b> says when to use it (e.g. when qtd_return &lt; 0). Rules are re-checked on every report.</p>
          <span className="label">1 · Styles</span>
          {dev ? <>
            <span className="muted small">Style map: semantic key → formatting; colours #RRGGBB or theme names like accent2</span>
            <JsonEditor label="Style map" value={slot.style_map} onChange={(v) => update({ style_map: v })} rows={6} />
          </> : <StyleMapEditor value={slot.style_map ?? {}} onChange={(v) => update({ style_map: v })} used={(slot.rules ?? []).map((r: Json) => r.style).filter(Boolean)} />}
          <span className="label">2 · When to use them</span>
          {dev ? <>
            <span className="muted small">Rules: <code>{`{"when": "revenue < 0", "cell": "revenue", "style": "negative"}`}</code>, aggregates (<code>revenue &gt;= @avg</code>), ranks (<code>{`"top": 1, "by": "revenue", "scope": "group", "group_by": "region"`}</code>) and colour scales.</span>
            <JsonEditor label="Rules" value={slot.rules} onChange={(v) => update({ rules: v })} rows={5} />
          </> : <RulesEditor rules={slot.rules ?? []} columns={slot.columns} styles={[...new Set([...Object.keys(slot.style_map ?? {}), ...Object.keys(ctx?.manifest?.style_map ?? {})])]}
            specs={{ ...(ctx?.manifest?.style_map ?? {}), ...(slot.style_map ?? {}) }} onChange={(v) => update({ rules: v })} />}
        </>)}
        {show("more") && (<>
          <RepeatColumnsEditor slot={slot} update={update} />
          <label className="inline"><input type="checkbox" checked={!!slot.allow_inline_style} onChange={(e) => update({ allow_inline_style: e.target.checked })} /> allow raw colours in data (escape hatch)</label>
        </>)}
      </>)}
      {slot.type === "chart" && (() => {
        const info = ctx?.analysis?.slides?.find((s: Json) => s.slide_id === slot.locator.slide_id)?.shapes.find((x: Json) => x.shape_id === slot.locator.shape_id)?.chart;
        const seriesNames: string[] = info?.series ?? (slot.sample?.series ?? []).map((x: Json) => x.name);
        const ax = slot.axis ?? {};
        const setAx = (p: Json) => { const next = { ...ax, ...p }; update({ axis: Object.values(next).some((v) => v !== null && v !== undefined && v !== "") ? next : null }); };
        const num = (v: string) => (v.trim() === "" ? null : Number(v));
        return (<>
          {show("series") && (<>
            <p className="small"><b>{info?.label ?? "Chart"}</b>. Data rewrites the native chart, so “Edit Data” still works in PowerPoint.</p>
            {slot.chart_kind === "waterfall" ? <p className="small muted">A waterfall: one row per bar (label, value, kind: start / change / total). Bars are stacked from the running total and coloured by their kind, as designed in the template.</p> : (<>
              <span className="label">Series in the template</span>
              <ul className="small series-list">{seriesNames.map((n, i) => <li key={i}><b>{n}</b></li>)}</ul>
              <p className="muted small">Send a series with one of these names and it takes that series' look{(info?.plots?.length ?? 0) > 1 ? " and its part of the combo (columns or line)" : ""}, whatever order the data is in; others follow in order.</p>
              <details className="small"><summary>Extra look names the data can use (advanced)</summary>
                {dev ? <JsonEditor label="Series styles" value={slot.series_styles} onChange={(v) => update({ series_styles: v })} rows={4} />
                  : <SeriesStylesEditor value={slot.series_styles ?? {}} onChange={(v) => update({ series_styles: v })} series={seriesNames} />}
              </details>
            </>)}
          </>)}
          {show("colors") && (<>
            {slot.chart_kind !== "waterfall" && (<>
              <span className="label">Colours by name <span className="muted small">(one list for the whole deck)</span></span>
              {ctx?.setManifest ? <NameColorsEditor manifest={ctx.manifest} setManifest={ctx.setManifest} /> : <p className="muted small">Set in Template settings.</p>}
            </>)}
            {!["xy", "bubble", "waterfall"].includes(slot.chart_kind) && (<>
              <span className="label">Highlight rules <span className="muted small">(checked against the data each time)</span></span>
              <ChartRulesEditor rules={slot.rules ?? []} series={seriesNames} onChange={(r) => update({ rules: r })} />
            </>)}
          </>)}
          {show("axis") && (<>
            <span className="label">Number format of the values</span>
            <ChartFormatSelect value={slot.number_format ?? null} onChange={(v) => update({ number_format: v })} dev={dev} />
            <span className="label">Data labels <span className="muted small">(shown where the template shows them)</span></span>
            <ChartFormatSelect value={slot.label_format ?? null} onChange={(v) => update({ label_format: v })} dev={dev} />
            {!["pie", "doughnut"].some((k) => (info?.label ?? "").toLowerCase().includes(k)) && (<>
              <span className="label">Value axis <span className="muted small">(blank = automatic, as in the template)</span></span>
              <div className="form-row axis-row">
                <label>From<input type="number" value={ax.min ?? ""} onChange={(e) => setAx({ min: num(e.target.value) })} placeholder="auto" /></label>
                <label>To<input type="number" value={ax.max ?? ""} onChange={(e) => setAx({ max: num(e.target.value) })} placeholder="auto" /></label>
                <label>Step<input type="number" value={ax.major_unit ?? ""} onChange={(e) => setAx({ major_unit: num(e.target.value) })} placeholder="auto" /></label>
              </div>
              <label>Axis number format <ChartFormatSelect value={ax.number_format ?? null} onChange={(v) => setAx({ number_format: v })} dev={dev} /></label>
              <p className="muted small">Fix the range to make charts comparable across clients (e.g. always 0–100%).</p>
            </>)}
          </>)}
        </>);
      })()}
      {slot.type === "image" && (
        <label>Fit<select value={slot.fit} onChange={(e) => update({ fit: e.target.value })}><option>contain</option><option>cover</option><option>stretch</option></select></label>
      )}
      {(!tabbed || show("more")) && <label>Description (shown in the contract)<input value={slot.description ?? ""} onChange={(e) => update({ description: e.target.value })} /></label>}
      {ctx?.dev && (!tabbed || show("more")) && <details><summary className="small">Component config (JSON)</summary><JsonEditor label="Component JSON" value={slot} onChange={(v) => update(v)} rows={14} /></details>}
    </div>
  );
}

// ====================================================================== 2. Data
function DataStep({ shared, focusField, manifest, setManifest, template, payload, setPayload, bindings, setBindings, dataWb, setDataWb, run, analysis, dev, contractTick, dataJump, client, slug, keep, toClient }: Json) {
  const base = useMemo(() => runSettings(client, slug), [client, slug]); // the run is the previewed client's
  const [mode, setMode] = useState<"form" | "map" | "params" | "json" | "excel" | "pull" | "journey" | "dag1" | "dag2" | "dag3">(bindings ? "journey" : "form");
  useEffect(() => { if (contractTick) setMode("form"); }, [contractTick]);
  useEffect(() => { if (dataJump) setMode(dataJump.mode as typeof mode); }, [dataJump]); // eslint-disable-line react-hooks/exhaustive-deps
  const [summary, setSummary] = useState<Json>(null);
  // The form is generated from the contract; refresh it whenever the manifest changes.
  useEffect(() => {
    let live = true;
    const t = setTimeout(() => postJson("/api/contract", { manifest }).then((c) => live && setSummary(c.summary)).catch(() => {}), 250);
    return () => { live = false; clearTimeout(t); };
  }, [manifest]);
  // Start from example values so there's always something to edit and preview.
  useEffect(() => {
    if (!payload) postJson("/api/sample-payload", { manifest }).then(setPayload).catch(() => {});
  }, [payload === null]); // eslint-disable-line react-hooks/exhaustive-deps
  const [errors, setErrors] = useState<Json[] | null>(null);
  const [log, setLog] = useState<Json[] | null>(null);
  const [params, setParams] = useState('{"portfolio_id": "GBP"}');
  // each field's rule, so the form can mark fixed values and SQL fields
  const { map: ruleMap } = useDataMap(manifest, bindings, payload, dataWb);
  const formRules = useMemo(() => Object.fromEntries((ruleMap?.fields ?? []).filter((r: Json) => r.rule).map((r: Json) => [r.path, r.rule])), [ruleMap]);

  return (
    <div className={`data-layout ${mode === "map" || mode === "params" || mode === "journey" || mode.startsWith("dag") ? "single" : ""}`}>
    <section className="card">
      <div className="card-head"><h2>Data</h2>
        <div className="data-tabs">
          {([
            ["Where the values come from", [["journey", "Data journey"], ["params", "Parameters"], ["map", "Field by field"], ["pull", dev ? "SQL bindings (YAML)" : "SQL bindings"]]],
            ["The values going into the report", [["form", "Form"], ["json", "JSON"], ["excel", "Excel workbook"]]],
            ["Prototypes to review", [["dag1", "Data journey 1 · graph"], ["dag2", "Data journey 2 · work backwards"], ["dag3", "Data journey 3 · recipe"]]],
          ] as const).map(([label, tabs]) => (
            <div key={label} className="tab-group" role="group" aria-label={label}>
              <span className="tab-group-label">{label}</span>
              <div className="tabs">{tabs.map(([k, l]) => (
                <button key={k} className={mode === k ? "tab on" : "tab"} onClick={() => setMode(k)}>{l}</button>
              ))}</div>
            </div>
          ))}
        </div>
      </div>

      {mode === "form" && (<>
        <p className="muted small">The values the template is filled with. Type values, paste tables and chart data straight from Excel, and watch the preview. Fields with a rule (see the <button className="link" onClick={() => setMode("journey")}>data journey</button>) are filled by it on a real run; everything here is the same data the JSON tab shows.</p>
        <div className="row small">
          <button className="secondary" onClick={() => run("Generating sample", async () => { setPayload(await postJson("/api/sample-payload", { manifest })); })}>Reset to example values</button>
          {payload && <button className="secondary" onClick={() => download(new Blob([JSON.stringify(payload, null, 2)]), "payload.json")}>Download as JSON</button>}
        </div>
        <DataForm manifest={manifest} setManifest={setManifest} summary={summary} payload={payload} setPayload={setPayload} highlight={focusField} contractTick={contractTick}
          rules={formRules} setFixed={(path, value) => run(`Changing ${path}`, async () => {
            setBindings((await postJson("/api/bindings/field", { bindings, path, set: { value } })).bindings);
            setPayload(setPath(payload ?? {}, path, value));
          })} />
      </>)}

      {mode === "map" && (<>
        <p className="muted small">Steps 3 and 4 of the <button className="link" onClick={() => setMode("journey")}>data journey</button>, one report field per line: the <b>rule</b> that fills it (a SQL query, a parameter, a fixed value, or typed in the Form) and what it gives for the example run. Change a rule with <b>change</b>; the output updates.</p>
        <DataMap shared={shared} manifest={manifest} setManifest={setManifest} analysis={analysis} template={template} payload={payload} setPayload={setPayload}
          bindings={bindings} setBindings={setBindings} dataWb={dataWb} setDataWb={setDataWb} dev={dev} />
      </>)}

      {mode === "journey" && <Journey shared={shared} manifest={manifest} template={template} bindings={bindings ?? ""} setBindings={setBindings} dataWb={dataWb} payload={payload} setPayload={setPayload} analysis={analysis} goTo={setMode} client={client} slug={slug} keep={keep} toClient={toClient} />}

      {mode === "dag1" && <DagGraph base={base} manifest={manifest} bindings={bindings ?? ""} setBindings={setBindings} dataWb={dataWb} payload={payload} />}
      {mode === "dag2" && <DagPull base={base} manifest={manifest} bindings={bindings ?? ""} setBindings={setBindings} dataWb={dataWb} payload={payload} />}
      {mode === "dag3" && <DagRecipe base={base} manifest={manifest} bindings={bindings ?? ""} setBindings={setBindings} dataWb={dataWb} payload={payload} />}

      {mode === "params" && (<>
        <p className="muted small">Step 2 of the <button className="link" onClick={() => setMode("journey")}>data journey</button> in detail: how the run settings become every parameter the queries and the report use.</p>
        <ParamFlow bindings={bindings} dataWb={dataWb} base={base} />
      </>)}

      {mode === "json" && (<>
        <p className="muted small">The payload agents and services send. Rich text accepts Markdown-lite (<code>**bold**</code>, <code>[link](url)</code>, emails, <code>- bullets</code>); table rows carry a <code>row_type</code>, cell values stay typed.</p>
        <div className="row">
          <button className="secondary" onClick={() => run("Generating sample", async () => { setPayload(await postJson("/api/sample-payload", { manifest })); setErrors(null); })}>Generate sample payload from contract</button>
          {payload && <button className="secondary" onClick={() => download(new Blob([JSON.stringify(payload, null, 2)]), "payload.json")}>Download payload.json</button>}
          <FilePick label="Load payload.json" accept=".json" onFile={async (f) => { try { setPayload(JSON.parse(await f.text())); } catch (e) { setErrors([{ path: f.name, message: String(e) }]); } }} />
        </div>
        {payload ? <JsonEditor label="Payload" value={payload} onChange={setPayload} rows={26} /> : <p className="muted">No payload yet.</p>}
      </>)}

      {mode === "excel" && (<>
        <p className="small">For citizen developers: a workbook with a <code>fields</code> sheet (path | value), one sheet per table or chart slot, and one per repeated slide list.</p>
        <div className="row">
          <button className="secondary" onClick={() => run("Building workbook", async () => download(await postJsonBlob("/api/sample-payload?format=xlsx", { manifest }), `${manifest.template}-payload.xlsx`))}>Download Excel payload template</button>
          <FilePick label="Upload filled workbook" accept=".xlsx" onFile={(f) => run("Reading workbook", async () => {
            const r = await postForm("/api/payload/from-excel", { manifest: JSON.stringify(manifest), file: f });
            setPayload(r.payload); setErrors(r.errors);
          })} />
        </div>
      </>)}

      {mode === "pull" && (<>
        <p className="small">Pull mode: every field is a SQL query. Here the sheets of the data workbook become tables (DuckDB); in production the same queries run on Snowflake/Postgres. Use <code>:param</code> placeholders.
          The <code>fields:</code> section is the <b>rules</b>; <code>params:</code> only holds <b>test values</b> for trying them (a scheduler sets them per client). <b>Field by field</b> shows the same rules field by field with their output.</p>
        <div className="row">
          <FilePick label={dataWb ? `Data workbook: ${dataWb.name}` : "Upload data workbook (.xlsx)"} accept=".xlsx" onFile={setDataWb} />
          <a className="button secondary" href="/api/sample/data.xlsx">Download sample data</a>
          <label className="inline">Test parameters <input className="mono" style={{ width: 320 }} value={params} onChange={(e) => setParams(e.target.value)} /></label>
          <button className="link" onClick={() => setParams('{"portfolio_id": "GBP"}')}>Balanced (GBP)</button>
          <button className="link" onClick={() => setParams('{"portfolio_id": "GGP"}')}>Growth (GGP)</button>
        </div>
        <textarea aria-label="Bindings YAML" className="mono" rows={22} value={bindings} spellCheck={false} onChange={(e) => setBindings(e.target.value)} placeholder="fields:\n  client:\n    query: SELECT client AS name FROM portfolios WHERE portfolio_id = :portfolio_id\n    shape: row" />
        <div className="row">
          <button onClick={() => run("Running bindings", async () => {
            const r = await postForm("/api/resolve", { bindings, params, data: dataWb ?? undefined, manifest: JSON.stringify(manifest) });
            setPayload(r.payload); setLog(r.log); setErrors(r.errors);
          })} disabled={!bindings}>Run bindings → payload</button>
        </div>
        {log && <p className="small muted">{log.length} queries: {log.map((l) => `${l.field} (${l.rows} rows)`).join(", ")}</p>}
      </>)}

      {errors && (errors.length ? (
        <div className="banner bad"><b>{errors.length} contract error(s)</b><ul>{errors.map((e, i) => <li key={i}><code>{e.path}</code>: {e.message}</li>)}</ul></div>
      ) : <div className="banner good">Payload matches the contract.</div>)}
      {payload && (mode === "excel" || mode === "pull") && <details><summary>Resulting payload</summary><pre className="code">{JSON.stringify(payload, null, 2)}</pre></details>}
    </section>
    {template && mode !== "map" && mode !== "params" && mode !== "journey" && !mode.startsWith("dag") && <LivePreview shared={shared} template={template} manifest={manifest} payload={payload} />}
    </div>
  );
}

// ====================================================================== 3. Render
function RenderStep({ shared, template, manifest, payload, health, run, bindings, dataWb, setDataWb }: Json) {
  const [result, setResult] = useState<Json>(null);
  const [preview, setPreview] = useState<Json>(null);
  const [outFile, setOutFile] = useState<Blob | null>(null);
  const report = result?.report;
  // The rendered deck, for the in-browser preview (inline base64, or the Blob-store download for big decks)
  useEffect(() => {
    let cancelled = false;
    setOutFile(null);
    if (result?.file_b64) setOutFile(b64ToFile(result.file_b64, result.filename, PPTX));
    else if (result?.download) fetch(result.download).then((r) => (r.ok ? r.blob() : null)).then((b) => { if (!cancelled && b) setOutFile(b); }).catch(() => {});
    return () => { cancelled = true; };
  }, [result]);
  const form = () => ({ template, manifest: JSON.stringify(manifest), payload: JSON.stringify(payload), shared });

  return (
    <>
      <section className="card">
        <div className="card-head"><h2>Render</h2>
          <div className="row">
            <button className="secondary" onClick={() => run("Validating", async () => { setResult({ report: await postForm("/api/validate", form()) }); setPreview(null); })}>Validate (dry run)</button>
            <button onClick={() => run("Rendering", async () => {
              const r = await postForm("/api/render", form());
              setResult(r);
              setPreview(r.preview ?? null);
            })}>Render deck</button>
            {(result?.file_b64 || result?.download) && <button className="good" onClick={() => run("Downloading", async () => {
              if (result.file_b64) return download(b64ToFile(result.file_b64, result.filename, PPTX), result.filename);
              const res = await fetch(result.download);
              if (!res.ok) throw new Error(`download failed (${res.status})`);
              download(await res.blob(), result.filename);
            })}>Download .pptx</button>}
          </div>
        </div>
        {!report && <p className="muted">Validate runs the full pipeline in memory and returns the page plan without a file. Render returns the deck.</p>}
        {report && (<>
          <div className="stats">
            <div><span>Status</span><b>{report.ok ? <Badge tone="good">OK</Badge> : <Badge tone="bad">errors</Badge>}</b></div>
            <div><span>Slides</span><b>{report.slides_in} → {report.slides_out}</b></div>
            <div><span>Findings</span><b>{report.findings.filter((f: Json) => f.level !== "info").length} to review</b></div>
            <div><span>Payload hash</span><b className="mono small">{report.payload_sha256.slice(0, 12)}</b></div>
          </div>
          {result.shared?.client && result.shared.unknown.length > 0 && <p className="sp-warn"><b>This deck can't go out yet.</b> {result.shared.unknown.length === 1 ? "One disclosure depends" : `${result.shared.unknown.length} disclosures depend`} on a detail of the client that isn't filled in. Fill it in at the top of <b>2 · Data</b>, then render again.</p>}
          {result.shared && <details className="small sp-used"><summary>Shared pages in this deck, as of {day(result.shared.on)}: {[result.shared.cover?.name, result.shared.disclosures.length ? `${result.shared.disclosures.length} disclosures` : ""].filter(Boolean).join(" and ")}</summary>
            {result.shared.cover && <p>{result.shared.cover.name}, in use since {day(result.shared.cover.effective)}</p>}<WhyList r={result.shared} /></details>}
          <h3>Slots</h3>
          <table className="grid">
            <thead><tr><th>Slot</th><th>Type</th><th>Status</th><th>Rows</th><th>Slides used (rows per slide)</th><th>Font scale</th></tr></thead>
            <tbody>{report.slots.map((s: Json, i: number) => (
              <tr key={i}><td>{s.slot}</td><td>{s.type}</td><td><Badge tone={s.status === "filled" ? "good" : s.status === "error" ? "bad" : "neutral"}>{s.status}</Badge></td>
                <td>{s.rows ?? ""}</td><td>{s.pages ? s.pages.map((p: number[]) => p.length).join(" · ") : ""}</td><td>{s.font_scale ? `${Math.round(s.font_scale * 100)}%` : ""}</td></tr>))}</tbody>
          </table>
          <h3>Findings</h3>
          <Findings items={report.findings} />
        </>)}
      </section>
      {preview && (
        <section className="card">
          <h2>Output preview</h2>
          {!health?.libreoffice && <p className="muted small">The LibreOffice overflow check runs locally (<code>otpl render --qa</code>); this hosted API has no LibreOffice.</p>}
          <SlideView slides={preview.slides} size={preview.slide_size} compact file={outFile} />
        </section>
      )}
      <ProductionRun shared={shared} template={template} manifest={manifest} bindings={bindings ?? ""} dataWb={dataWb} setDataWb={setDataWb} run={run} />
    </>
  );
}

// ====================================================================== 4. Compare
function CompareStep({ template, manifest, payload, sampleV2, health, run, adopt }: Json) {
  const [cand, setCand] = useState<File | null>(null);
  const [extra, setExtra] = useState("[]");
  const [result, setResult] = useState<Json>(null);
  const [ack, setAck] = useState<Record<string, boolean>>({});
  const key = (c: Json) => `${c.kind}|${c.slot}`;

  async function go(acknowledged: Json[] = []) {
    if (!cand) return;
    await run("Rendering both versions against the golden payloads", async () => {
      let more: Json[] = [];
      try { more = JSON.parse(extra || "[]"); } catch { throw new Error("Extra golden payloads must be a JSON array"); }
      const r = await postForm(`/api/diff?visual=${health?.libreoffice ? "true" : "false"}`, {
        base_template: template, base_manifest: JSON.stringify(manifest), cand_template: cand,
        payloads: JSON.stringify([payload, ...more]), acknowledged: JSON.stringify(acknowledged),
      });
      setResult(r);
    });
  }
  const tone = (v: string) => (v === "pass" ? "good" : v === "review" ? "warn" : "bad");

  return (
    <>
      <section className="card">
        <h2>Compare a template change against the same data</h2>
        <p className="small">Upload the tweaked deck (the version a product manager or client edited). Its slots are matched to the current version, settings carry over, and both are rendered against the golden payloads. Layout changes gate publishing; colour/font tweaks are reported but never block.</p>
        <div className="row">
          <span className="small">Baseline: <b>{template.name}</b> · v{manifest.version}</span>
          <FilePick label={cand ? `Candidate: ${cand.name}` : "Upload candidate .pptx"} accept=".pptx" onFile={(f) => { setCand(f); setResult(null); }} />
          {sampleV2 && <button className="secondary" onClick={() => { setCand(sampleV2); setResult(null); }}>Use sample v2 (green rows, wider table, renamed chart)</button>}
        </div>
        <details><summary>Extra golden payloads (JSON array; the current payload is always included)</summary>
          <textarea className="mono" rows={6} value={extra} onChange={(e) => setExtra(e.target.value)} />
        </details>
        <div className="row"><button disabled={!cand} onClick={() => { setAck({}); go(); }}>Run regression</button></div>
      </section>

      {result && (<>
        <section className="card">
          <div className="card-head">
            <h2>Verdict: <Badge tone={tone(result.verdict)}>{result.verdict.toUpperCase()}</Badge></h2>
            <button className="good" disabled={result.verdict === "fail"} onClick={() => adopt(cand, result.candidate_manifest)}>
              {result.verdict === "pass" ? "Publish candidate" : "Approve & publish candidate"}
            </button>
          </div>
          <ul>{result.reasons.length ? result.reasons.map((r: string, i: number) => <li key={i}>{r}</li>) : <li>No blocking changes.</li>}</ul>
          <p className="muted small">{result.cosmetic_note}</p>
          {result.mapping && (<>
            <h3>Slot mapping (old → new)</h3>
            <table className="grid"><thead><tr><th>New slot</th><th>Matched from</th><th>By</th></tr></thead>
              <tbody>{result.mapping.matched.map((m: Json) => <tr key={m.slot}><td>{m.slot}</td><td>{m.base_slot}</td><td>{m.by}</td></tr>)}
                {result.mapping.new.map((n: string) => <tr key={n}><td>{n}</td><td colSpan={2}><Badge tone="info">new</Badge></td></tr>)}
                {result.mapping.missing.map((n: string) => <tr key={n}><td colSpan={2}>{n}</td><td><Badge tone="bad">missing</Badge></td></tr>)}</tbody></table>
          </>)}
          <h3>Contract: <Badge tone={result.contract.level === "breaking" ? "bad" : result.contract.level === "additive" ? "info" : "good"}>{result.contract.level}</Badge></h3>
          {result.contract.changes.length > 0 && (
            <table className="grid"><thead><tr><th>Path</th><th>Change</th><th>Level</th><th>Detail</th></tr></thead>
              <tbody>{result.contract.changes.map((c: Json, i: number) => <tr key={i}><td><code>{c.path}</code></td><td>{c.change}</td><td>{c.level}</td><td>{c.detail}</td></tr>)}</tbody></table>
          )}
        </section>
        {result.runs.map((r: Json) => (
          <section className="card" key={r.payload}>
            <h2>Golden payload {r.payload + 1} <span className="muted small">slides {r.base.slides} → {r.candidate.slides}</span></h2>
            {r.validation_errors.length > 0 && <div className="banner bad">This payload no longer validates: {r.validation_errors.map((e: Json) => `${e.path}: ${e.message}`).join("; ")}</div>}
            {r.changes.length === 0 ? <p className="muted">Identical layout.</p> : (
              <table className="grid">
                <thead><tr><th>Change</th><th>Slot</th><th>Before</th><th>After</th><th>Gates publishing</th></tr></thead>
                <tbody>{r.changes.map((c: Json, i: number) => (
                  <tr key={i}><td>{c.kind}</td><td>{c.slot ?? ""}</td><td className="small">{JSON.stringify(c.before)}</td><td className="small">{JSON.stringify(c.after)}</td>
                    <td>{c.gate ? (c.acknowledged ? <Badge tone="good">acknowledged</Badge> :
                      <label className="inline"><input type="checkbox" checked={!!ack[key(c)]} onChange={(e) => setAck({ ...ack, [key(c)]: e.target.checked })} /> expected</label>) : <span className="muted">no</span>}</td></tr>))}</tbody>
              </table>
            )}
            {r.visual?.available && r.visual.slides.filter((s: Json) => s.image_png_b64).map((s: Json) => (
              <figure key={s.slide} className="visual"><figcaption>Slide {s.slide}: {s.changed_pct}% of pixels changed (baseline · candidate · changes in red)</figcaption><img alt={`Visual diff slide ${s.slide}`} src={`data:image/png;base64,${s.image_png_b64}`} /></figure>
            ))}
            {r.visual && !r.visual.available && <p className="muted small">Visual diff: {r.visual.reason}</p>}
            {!r.visual && <p className="muted small">Visual (pixel) diff runs where LibreOffice is installed: <code>otpl diff …</code> locally or in CI.</p>}
          </section>
        ))}
        {Object.values(ack).some(Boolean) && (
          <div className="row"><button onClick={() => go(Object.entries(ack).filter(([, v]) => v).map(([k]) => { const [kind, slot] = k.split("|"); return { kind, slot: slot === "null" ? null : slot }; }))}>Re-run with acknowledged changes</button></div>
        )}
      </>)}
    </>
  );
}
