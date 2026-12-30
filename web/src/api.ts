// Thin client over the public API. The UI uses nothing the API doesn't expose to agents.
import { upload, uploadPresigned } from "@vercel/blob/client";
import { space } from "./workspace";

export type Json = any; // eslint-disable-line @typescript-eslint/no-explicit-any

const MB = 1024 * 1024;
let limits = { blob: false, presigned: false, directBytes: 4 * MB, maxBytes: 4 * MB, hosted: true, renderer: null as string | null, assistant: false };

/** Called with /api/health: decides whether big files go straight to Vercel Blob. */
export function setLimits(h: Json) {
  limits = { blob: !!h?.blob, presigned: h?.blob_mode === "oidc", directBytes: (h?.direct_upload_mb ?? 4) * MB, maxBytes: (h?.max_upload_mb ?? 4) * MB, hosted: !!h?.hosted, renderer: h?.renderer ?? null, assistant: !!h?.assistant };
  rendererListeners.forEach((f) => f());
}
/** The high-fidelity renderer the server offers ("libreoffice" | "gotenberg"), or null: then slides are drawn in the browser. */
/** Whether /api/assist is configured (an Anthropic API key on the server). */
export function assistantAvailable(): boolean { return limits.assistant; }
export function serverRenderer(): string | null { return limits.renderer; }
const rendererListeners = new Set<() => void>();
export function onRendererKnown(f: () => void) { rendererListeners.add(f); return () => { rendererListeners.delete(f); }; }
export function uploadLimitLabel(): string {
  if (!limits.hosted) return `${Math.round(limits.maxBytes / MB)} MB (local)`;
  return limits.blob ? `${Math.round(limits.maxBytes / MB)} MB` : `${Math.round(limits.directBytes / MB)} MB (connect Blob storage for 30 MB)`;
}

const uploaded = new WeakMap<Blob, string>();
async function toBlobRef(file: Blob, field: string): Promise<string> {
  const cached = uploaded.get(file);
  if (cached) return cached;
  const name = ((file as File).name || `${field}.pptx`).replace(/[^A-Za-z0-9._-]+/g, "-");
  // Stores connected with a read-write token use client tokens; newer token-less (OIDC) stores use presigned URLs.
  const send = limits.presigned ? uploadPresigned : upload;
  const res = await send(`uploads/${name}`, file, {
    access: "private", handleUploadUrl: "/api/blob/upload", multipart: file.size > 8 * MB, contentType: file.type || undefined,
  });
  uploaded.set(file, res.pathname);
  return res.pathname;
}

/** Every request says which workspace it is for. */
export const call = (path: string, init: RequestInit = {}) => fetch(path, { ...init, headers: { ...init.headers, "X-Workspace": space } });

export class ApiError extends Error {}

async function handle(res: Response): Promise<Response> {
  if (res.ok) return res;
  let detail = await res.text(); // a server error may not be JSON
  try {
    const body = JSON.parse(detail);
    detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail ?? body, null, 2);
  } catch { /* plain text: show it as it is */ }
  throw new ApiError(`${res.status}: ${detail}`);
}

export async function getJson(path: string): Promise<Json> {
  return (await handle(await call(path))).json();
}

export async function postJson(path: string, body: Json): Promise<Json> {
  const res = await call(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  return (await handle(res)).json();
}

export async function postJsonBlob(path: string, body: Json): Promise<Blob> {
  const res = await call(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  return (await handle(res)).blob();
}

export async function postForm(path: string, fields: Record<string, string | Blob | File | undefined | null>): Promise<Json> {
  return (await handle(await call(path, { method: "POST", body: await formData(fields) }))).json();
}

export async function postFormBlob(path: string, fields: Record<string, string | Blob | File | undefined | null>): Promise<Blob> {
  return (await handle(await call(path, { method: "POST", body: await formData(fields) }))).blob();
}

async function formData(fields: Record<string, string | Blob | File | undefined | null>): Promise<FormData> {
  const fd = new FormData();
  for (const [k, v] of Object.entries(fields)) {
    if (v === undefined || v === null) continue;
    if (v instanceof Blob) {
      const name = (v as File).name || `${k}.bin`;
      if (v.size > limits.maxBytes) throw new ApiError(`${name} is ${(v.size / MB).toFixed(1)} MB; the limit here is ${Math.round(limits.maxBytes / MB)} MB.`);
      if (v.size > limits.directBytes * 0.95) {
        if (!limits.blob) throw new ApiError(`${name} is ${(v.size / MB).toFixed(1)} MB. Direct uploads are limited to ${Math.round(limits.directBytes / MB)} MB on this deployment; connect a Vercel Blob store to the project to allow up to 30 MB.`);
        fd.append(`${k}_blob`, await toBlobRef(v, k));
      } else fd.append(k, v, name);
    } else fd.append(k, v);
  }
  return fd;
}

export function b64ToFile(b64: string, name: string, mime: string): File {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return new File([bytes], name, { type: mime });
}

export function download(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

export const PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation";
export const XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";

/** JSON request with any method (PUT/DELETE/POST); returns null for 204. */
export async function sendJson(method: string, path: string, body?: Json): Promise<Json> {
  const res = await call(path, {
    method, headers: body === undefined ? {} : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const ok = await handle(res);
  return ok.status === 204 ? null : ok.json();
}

export async function getBlob(path: string): Promise<Blob> {
  return (await handle(await call(path))).blob();
}
