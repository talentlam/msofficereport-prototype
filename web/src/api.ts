// Thin client over the public API. The UI uses nothing the API doesn't expose to agents.
export type Json = any; // eslint-disable-line @typescript-eslint/no-explicit-any

export class ApiError extends Error {}

async function handle(res: Response): Promise<Response> {
  if (res.ok) return res;
  let detail: string;
  try {
    const body = await res.json();
    detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail ?? body, null, 2);
  } catch {
    detail = await res.text();
  }
  throw new ApiError(`${res.status}: ${detail}`);
}

export async function getJson(path: string): Promise<Json> {
  return (await handle(await fetch(path))).json();
}

export async function postJson(path: string, body: Json): Promise<Json> {
  const res = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  return (await handle(res)).json();
}

export async function postJsonBlob(path: string, body: Json): Promise<Blob> {
  const res = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  return (await handle(res)).blob();
}

export async function postForm(path: string, fields: Record<string, string | Blob | File | undefined | null>): Promise<Json> {
  const fd = new FormData();
  for (const [k, v] of Object.entries(fields)) {
    if (v === undefined || v === null) continue;
    if (v instanceof Blob) fd.append(k, v, (v as File).name || `${k}.bin`);
    else fd.append(k, v);
  }
  return (await handle(await fetch(path, { method: "POST", body: fd }))).json();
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
