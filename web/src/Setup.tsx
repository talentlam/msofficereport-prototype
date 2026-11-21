// Setup: the preview renderer (LibreOffice via Gotenberg) and your own fonts. Fonts uploaded here are used by the
// overflow estimator, the renderer (it downloads them when it starts) and the browser preview.
import { useEffect, useState } from "react";
import { getJson, type Json, postForm, sendJson } from "./api";
import { Badge } from "./components";
import { refreshUserFonts } from "./slideRender";

const STATUS: Record<string, [string, "good" | "info" | "warn" | "bad"]> = {
  installed: ["installed", "good"], twin: ["same-width twin", "good"], similar: ["similar font", "warn"],
  missing: ["missing: upload it", "bad"], substituted: ["substituted", "bad"],
};

function startScript() {
  // no commas: gcloud --args splits on them
  return 'D=$HOME/.local/share/fonts/otpl; A="$GOTENBERG_API_BASIC_AUTH_USERNAME:$GOTENBERG_API_BASIC_AUTH_PASSWORD"; mkdir -p $D; '
    + 'curl -fsS -u "$A" "$OTPL_APP_URL/api/fonts/list.txt" | while read n p; do curl -fsS -u "$A" "$OTPL_APP_URL$p" -o "$D/$n"; done; '
    + "fc-cache -f $D; exec gotenberg --api-enable-basic-auth";
}

function Copy({ text }: { text: string }) {
  const [done, setDone] = useState(false);
  return (
    <div className="cmd">
      <pre>{text}</pre>
      <button className="link small" onClick={() => { navigator.clipboard?.writeText(text).then(() => { setDone(true); setTimeout(() => setDone(false), 1500); }); }}>{done ? "copied" : "copy"}</button>
    </div>
  );
}

export function SetupStep({ health, analysis, run }: { health: Json; analysis: Json; run: (label: string, fn: () => Promise<void>) => Promise<unknown> }) {
  const [lib, setLib] = useState<Json>(null);
  const [check, setCheck] = useState<Json>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = () => getJson("/api/fonts").then(setLib).catch((e) => setErr(String(e.message ?? e)));
  useEffect(() => { load(); }, []);

  const deckFonts: Json[] = analysis?.fonts ?? [];
  const uploaded: Json[] = lib?.fonts ?? [];
  const families = [...new Set([...uploaded.map((f) => f.family), ...deckFonts.map((f) => f.family)])];

  async function upload(files: FileList | null) {
    if (!files?.length) return;
    await run(`Adding ${files.length} font${files.length > 1 ? "s" : ""}`, async () => {
      const problems: string[] = [];
      for (const f of Array.from(files)) {
        try { await postForm("/api/fonts", { file: f }); } catch (e) { problems.push(String((e as Error).message ?? e)); }
      }
      refreshUserFonts(); await load();
      if (problems.length) throw new Error(problems.join("\n"));
    });
  }
  async function remove(f: Json) {
    await run(`Removing ${f.family} ${f.style}`, async () => { await sendJson("DELETE", `/api/fonts/${f.id}`); refreshUserFonts(); await load(); });
  }
  async function runCheck() {
    setCheck({ busy: true });
    try { setCheck(await getJson(`/api/preview/check?fonts=${encodeURIComponent(families.join(","))}`)); }
    catch (e) { setCheck({ ok: false, error: String((e as Error).message ?? e) }); }
  }
  const origin = typeof window !== "undefined" ? window.location.origin : "https://YOUR-APP.vercel.app";
  const renderer = health?.renderer;

  return (
    <div className="stack">
      <section className="card">
        <h2>Setup</h2>
        <p className="muted">Fonts and the preview renderer. Everything here applies to every template.</p>
        {err && <p className="error-text small">{err}</p>}
      </section>

      <section className="card">
        <h3>Preview renderer</h3>
        <p className="small">
          {renderer === "gotenberg" ? <>Slides are laid out by <b>LibreOffice in your Gotenberg service</b>, very close to PowerPoint.</>
            : renderer === "libreoffice" ? <>Slides are laid out by <b>LibreOffice on this server</b>, very close to PowerPoint.</>
              : <>No renderer is connected, so slides are drawn <b>in the browser</b> (approximate). Connect a Gotenberg service: see <a href="https://github.com/talentlam/msofficereport-prototype/blob/main/docs/rendering.md" target="_blank" rel="noreferrer">the setup guide</a>.</>}
        </p>
        <div className="row">
          <button className="secondary" onClick={runCheck} disabled={!renderer || check?.busy}>{check?.busy ? "Checking…" : "Check the renderer and fonts"}</button>
          {check && !check.busy && (check.ok ? <Badge tone="good">working · {check.seconds}s</Badge> : <Badge tone="bad">not working</Badge>)}
        </div>
        {check?.error && <p className="error-text small">{check.error}</p>}
        {check?.fonts?.length > 0 && (
          <table className="grid compact">
            <thead><tr><th>Font</th><th>On the renderer</th></tr></thead>
            <tbody>{check.fonts.map((f: Json) => (
              <tr key={f.family}><td style={{ fontFamily: `"${f.family}"` }}>{f.family}</td>
                <td><Badge tone={STATUS[f.status]?.[1] ?? "info"}>{STATUS[f.status]?.[0] ?? f.status}</Badge>
                  {f.as && f.status === "twin" && <span className="muted small"> laid out with {f.as.split("-")[0]}</span>}
                  {f.status === "substituted" && <span className="muted small"> another font is used: upload it below, then restart the renderer</span>}</td></tr>
            ))}</tbody>
          </table>
        )}
      </section>

      <section className="card">
        <h3>Fonts</h3>
        <p className="small muted">Upload the .ttf or .otf files of your brand fonts (each weight and style is its own file). They're used to measure text
          for overflow, to lay slides out in the renderer, and in the browser preview. Check that your font licence allows installing them on a server.</p>
        {deckFonts.length > 0 && (<>
          <h4>Fonts in this deck</h4>
          <table className="grid compact">
            <tbody>{deckFonts.map((f: Json) => (
              <tr key={f.family}><td style={{ fontFamily: `"${f.family}"` }}>{f.family}</td>
                <td><Badge tone={STATUS[f.status]?.[1] ?? "info"}>{f.status === "installed" && f.uploaded ? "uploaded" : STATUS[f.status]?.[0] ?? f.status}</Badge>
                  {f.twin && <span className="muted small"> {f.status === "twin" ? `uses ${f.twin}: same character widths, so the same line breaks` : `closest open font: ${f.twin}; line breaks may differ`}</span>}</td></tr>
            ))}</tbody>
          </table>
          <p className="muted small">Re-analyse the deck (upload it again) after adding fonts to refresh this list.</p>
        </>)}
        <h4>Your fonts</h4>
        {lib?.storage === null ? <p className="error-text small">Fonts need storage on this deployment: connect a Vercel Blob store to the project.</p> : (<>
          <label className="button secondary file">Add font files…
            <input type="file" accept=".ttf,.otf" multiple onChange={(e) => { upload(e.target.files); e.target.value = ""; }} />
          </label>
          {uploaded.length ? (
            <table className="grid compact">
              <thead><tr><th>Family</th><th>Style</th><th>Preview</th><th>File</th><th /></tr></thead>
              <tbody>{uploaded.map((f) => (
                <tr key={f.id}>
                  <td>{f.family}</td><td>{f.style}</td>
                  <td style={{ fontFamily: `"${f.family}"`, fontWeight: f.bold ? 700 : 400, fontStyle: f.italic ? "italic" : "normal" }}>Quarterly review 1,234.56</td>
                  <td className="small muted">{f.filename} · {Math.round(f.size / 1024)} kB</td>
                  <td><button className="link small" onClick={() => remove(f)}>remove</button></td>
                </tr>
              ))}</tbody>
            </table>
          ) : <p className="muted small">None yet.</p>}
        </>)}
      </section>

      <section className="card">
        <h3>Install your fonts on the renderer</h3>
        <p className="small">Your Gotenberg service downloads the fonts above each time it starts. Set this up once, in <a href="https://shell.cloud.google.com" target="_blank" rel="noreferrer">Cloud Shell</a>:</p>
        <Copy text={`gcloud run services update gotenberg --region=us-central1 \\\n  --update-env-vars=OTPL_APP_URL=${origin} \\\n  --command=sh --args='-c,${startScript()}'`} />
        <p className="small">After adding or removing fonts, restart it so it downloads them again (it also does on its own after it has been idle):</p>
        <Copy text={`gcloud run services update gotenberg --region=us-central1 --update-env-vars=OTPL_FONTS_REV=${Date.now()}`} />
        {lib && !lib.renderer_auth && renderer === "gotenberg" && <p className="error-text small">OTPL_GOTENBERG_USER and OTPL_GOTENBERG_PASSWORD aren't set on this deployment: the renderer signs in with them to download fonts.</p>}
        <p className="small muted">Then press <b>Check the renderer and fonts</b> above: each of your fonts should say “installed”.</p>
      </section>
    </div>
  );
}
