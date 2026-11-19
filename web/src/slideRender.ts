// In-browser slide rendering with PptxViewJS (MIT, canvas). Approximate: good for previews and spotting
// layout problems, not a substitute for PowerPoint. Loaded on demand so the main bundle stays small.
import { useEffect, useState } from "react";

type Viewer = {
  loadFile(input: ArrayBuffer): Promise<unknown>;
  getSlideCount(): number;
  renderSlide(i: number, canvas: HTMLCanvasElement): Promise<unknown>;
  destroy?: () => void;
};

type ViewerOpts = { canvas: HTMLCanvasElement; autoChartRerenderDelayMs?: number };
let lib: Promise<new (opts: ViewerOpts) => Viewer> | null = null;

// Slides are drawn on a canvas with the deck's own font names. A browser without that font (Calibri or Aptos on a
// Mac without Office, say) falls back to a serif like Times New Roman. Register look-alikes under those names:
// the installed font wins when there is one (local()), otherwise an open substitute is used.
import carlito400 from "@fontsource/carlito/files/carlito-latin-400-normal.woff2";
import carlito400i from "@fontsource/carlito/files/carlito-latin-400-italic.woff2";
import carlito700 from "@fontsource/carlito/files/carlito-latin-700-normal.woff2";
import carlito700i from "@fontsource/carlito/files/carlito-latin-700-italic.woff2";
import inter400 from "@fontsource/inter/files/inter-latin-400-normal.woff2";
import inter400i from "@fontsource/inter/files/inter-latin-400-italic.woff2";
import inter700 from "@fontsource/inter/files/inter-latin-700-normal.woff2";
import inter700i from "@fontsource/inter/files/inter-latin-700-italic.woff2";

const SUBSTITUTES: [string[], Record<string, string>][] = [
  [["Calibri", "Calibri Light", "Carlito"], { "400normal": carlito400, "400italic": carlito400i, "700normal": carlito700, "700italic": carlito700i }],
  [["Aptos", "Aptos Display", "Segoe UI", "Helvetica Neue", "Arial"], { "400normal": inter400, "400italic": inter400i, "700normal": inter700, "700italic": inter700i }],
];
let fontsReady: Promise<void> | null = null;
function loadFonts() {
  fontsReady ??= (async () => {
    const faces: FontFace[] = [];
    for (const [names, files] of SUBSTITUTES) {
      for (const name of names) {
        for (const [key, url] of Object.entries(files)) {
          const weight = key.slice(0, 3), style = key.slice(3);
          faces.push(new FontFace(name, `local("${name}"), url(${url}) format("woff2")`, { weight, style }));
        }
      }
    }
    await Promise.all(faces.map((f) => f.load().then((l) => document.fonts.add(l)).catch(() => {})));
  })();
  return fontsReady;
}

function loadViewer() {
  lib ??= (async () => {
    const [{ Chart }, mod] = await Promise.all([import("chart.js/auto"), import("pptxviewjs")]);
    Chart.defaults.animation = false; // draw charts completely before the canvas is captured
    return (mod as unknown as { PPTXViewer: new (opts: ViewerOpts) => Viewer }).PPTXViewer;
  })();
  return lib;
}

/** Render every slide of a .pptx to a PNG data URL, `width` pixels wide. */
export async function renderSlides(file: Blob, size: [number, number], width = 960): Promise<string[]> {
  const [PPTXViewer] = await Promise.all([loadViewer(), loadFonts()]);
  const height = Math.round((width * size[1]) / size[0]);
  // Canvases must be in the document for Chart.js; keep them off-screen.
  const holder = document.createElement("div");
  holder.style.cssText = "position:fixed;left:-20000px;top:0;width:0;height:0;overflow:hidden";
  document.body.appendChild(holder);
  const make = () => {
    const c = document.createElement("canvas");
    c.width = width; c.height = height;
    holder.appendChild(c);
    return c;
  };
  try {
    // No delayed "re-render for late charts": we render each slide explicitly, and the timer would fire
    // after destroy() and throw.
    const viewer = new PPTXViewer({ canvas: make(), autoChartRerenderDelayMs: 0 });
    await viewer.loadFile(await file.arrayBuffer());
    const out: string[] = [];
    for (let i = 0; i < viewer.getSlideCount(); i++) {
      const c = make(); // a fresh canvas per slide: reusing one leaves chart remnants behind
      await viewer.renderSlide(i, c);
      await new Promise((r) => setTimeout(r, 0));
      out.push(c.toDataURL("image/png"));
    }
    viewer.destroy?.();
    return out;
  } finally {
    holder.remove();
  }
}

// Several views show the same file (slide grid, slide editor): render each file once per width.
const cache = new WeakMap<Blob, Map<string, Promise<string[]>>>();
export function renderSlidesCached(file: Blob, size: [number, number], width = 960): Promise<string[]> {
  let m = cache.get(file);
  if (!m) { m = new Map(); cache.set(file, m); }
  const key = `${width}:${size[0]}x${size[1]}`;
  let p = m.get(key);
  if (!p) {
    p = renderSlides(file, size, width);
    p.catch(() => m!.delete(key));
    m.set(key, p);
  }
  return p;
}

export type SlideImages = { images: string[] | null; status: "idle" | "rendering" | "ready" | "failed"; error?: string };

/** Render `file` whenever it changes; null file = nothing to render. */
export function useSlideImages(file: Blob | null | undefined, size: [number, number] | undefined, width = 960): SlideImages {
  const [state, setState] = useState<SlideImages>({ images: null, status: "idle" });
  useEffect(() => {
    if (!file || !size) { setState({ images: null, status: "idle" }); return; }
    let cancelled = false;
    setState({ images: null, status: "rendering" });
    renderSlidesCached(file, size, width)
      .then((images) => { if (!cancelled) setState({ images, status: "ready" }); })
      .catch((e) => { if (!cancelled) setState({ images: null, status: "failed", error: String((e as Error)?.message ?? e) }); });
    return () => { cancelled = true; };
  }, [file, size?.[0], size?.[1], width]);
  return state;
}
