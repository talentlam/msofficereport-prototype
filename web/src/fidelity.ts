// How close is the preview to PowerPoint? Score each slide of the preview against PowerPoint's own PDF export.
// Same measure as otpl/fidelity.py (keep them in step): the share of drawn pixels (not slide background in either
// picture) that agree, both drawn 640 px wide; a pixel agrees when one within a pixel in the other picture has every
// colour channel within 48. Anti-aliasing and half-pixel shifts pass; a missing point, colour or axis doesn't.
import { loadPdfJs } from "./slideRender";

export const WIDTH = 640;
export const TOLERANCE = 48;
export const BAR = 0.95;
export type SlideMatch = { slide: number; match: number; ok: boolean; note?: string };

async function pages(data: Uint8Array, width: number): Promise<ImageData[]> {
  const lib = await loadPdfJs();
  const doc = await lib.getDocument({ data: data.slice() }).promise;
  const out: ImageData[] = [];
  for (let i = 1; i <= doc.numPages; i++) {
    const page = await doc.getPage(i);
    const vp = page.getViewport({ scale: width / page.getViewport({ scale: 1 }).width });
    const c = document.createElement("canvas");
    c.width = width; c.height = Math.round(vp.height);
    const ctx = c.getContext("2d", { willReadFrequently: true })!;
    ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, c.width, c.height);
    await page.render({ canvasContext: ctx, viewport: vp }).promise;
    out.push(ctx.getImageData(0, 0, c.width, c.height));
  }
  await doc.destroy();
  return out;
}

function fit(img: ImageData, w: number, h: number): ImageData {
  if (img.width === w && img.height === h) return img;
  const src = document.createElement("canvas"); src.width = img.width; src.height = img.height;
  src.getContext("2d")!.putImageData(img, 0, 0);
  const dst = document.createElement("canvas"); dst.width = w; dst.height = h;
  const ctx = dst.getContext("2d", { willReadFrequently: true })!;
  ctx.drawImage(src, 0, 0, w, h);
  return ctx.getImageData(0, 0, w, h);
}

/** Largest channel difference between pixel i of a and the closest pixel of b within one step. */
function near(a: Uint8ClampedArray, b: Uint8ClampedArray, w: number, h: number, x: number, y: number): number {
  const i = (y * w + x) * 4;
  let best = 255;
  for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
    const xx = x + dx, yy = y + dy;
    if (xx < 0 || yy < 0 || xx >= w || yy >= h) continue;
    const j = (yy * w + xx) * 4;
    const d = Math.max(Math.abs(a[i] - b[j]), Math.abs(a[i + 1] - b[j + 1]), Math.abs(a[i + 2] - b[j + 2]));
    if (d < best) best = d;
    if (best <= TOLERANCE) return best;
  }
  return best;
}

export function score(ref: ImageData, prev: ImageData): number {
  const p = fit(prev, ref.width, ref.height);
  const { width: w, height: h } = ref, a = ref.data, b = p.data;
  const bg = [a[(w + 1) * 4], a[(w + 1) * 4 + 1], a[(w + 1) * 4 + 2]];
  const inked = (d: Uint8ClampedArray, i: number) => Math.max(Math.abs(d[i] - bg[0]), Math.abs(d[i + 1] - bg[1]), Math.abs(d[i + 2] - bg[2])) > TOLERANCE;
  let ink = 0, wrong = 0;
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    const i = (y * w + x) * 4;
    if (!inked(a, i) && !inked(b, i)) continue;
    ink++;
    if (near(a, b, w, h, x, y) > TOLERANCE || near(b, a, w, h, x, y) > TOLERANCE) wrong++;
  }
  return ink ? 1 - wrong / ink : 1;
}

/** Each slide of the preview PDF against PowerPoint's PDF export of the same deck. */
export async function compareWithPowerPoint(reference: Blob, preview: Uint8Array): Promise<SlideMatch[]> {
  const [ref, prev] = await Promise.all([pages(new Uint8Array(await reference.arrayBuffer()), WIDTH), pages(preview, WIDTH)]);
  const out: SlideMatch[] = [];
  for (let i = 0; i < Math.max(ref.length, prev.length); i++) {
    if (!ref[i] || !prev[i]) { out.push({ slide: i + 1, match: 0, ok: false, note: `missing in the ${prev[i] ? "PowerPoint export" : "preview"}` }); continue; }
    const m = Math.round(score(ref[i], prev[i]) * 1000) / 1000;
    out.push({ slide: i + 1, match: m, ok: m >= BAR });
  }
  return out;
}
