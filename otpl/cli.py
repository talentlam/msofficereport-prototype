"""otpl command line: works on local files, no server needed.

  otpl sample -o sample/                       write a sample template, manifest, payload, data workbook, bindings
  otpl analyze deck.pptx -o manifest.json      detect slots and write a draft manifest (+ --base old.json to carry over)
  otpl contract manifest.json                  print the payload JSON Schema
  otpl sample-payload manifest.json [--xlsx f] print a sample payload (or write an Excel payload workbook)
  otpl render -t deck.pptx -m manifest.json -p payload.json -o out.pptx [--qa]
  otpl render -t deck.pptx -m manifest.json --bindings b.yaml --data data.xlsx --param client_id=ACME -o out.pptx
  otpl diff --base-template v1.pptx --base-manifest m1.json --cand-template v2.pptx [--cand-manifest m2.json] -p payload.json -o report.html
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .models import Manifest


def _manifest(path: str) -> Manifest:
    return Manifest.model_validate_json(Path(path).read_text())


def _payload(args, manifest: Manifest) -> dict:
    if getattr(args, "bindings", None):
        from .data import resolve_bindings

        params = dict(kv.split("=", 1) for kv in (args.param or []))
        data = Path(args.data).read_bytes() if args.data else None
        payload, log = resolve_bindings(Path(args.bindings).read_text(), data, params)
        print(f"resolved {len(log)} queries", file=sys.stderr)
        return payload
    p = Path(args.payload)
    if p.suffix.lower() in (".xlsx", ".xlsm"):
        from .data import payload_from_excel

        return payload_from_excel(p.read_bytes(), manifest)
    return json.loads(p.read_text())


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="otpl", description="Office template engine (PowerPoint prototype)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("sample", help="write the sample bundle")
    s.add_argument("-o", "--out", default="sample")

    s = sub.add_parser("analyze", help="detect slots and write a draft manifest")
    s.add_argument("template")
    s.add_argument("-o", "--out")
    s.add_argument("--name")
    s.add_argument("--base", help="previous manifest: carry its slot settings over")

    s = sub.add_parser("contract", help="print the payload JSON Schema")
    s.add_argument("manifest")

    s = sub.add_parser("sample-payload", help="print a sample payload")
    s.add_argument("manifest")
    s.add_argument("--xlsx", help="write an Excel payload workbook instead")

    for name in ("render", "validate"):
        s = sub.add_parser(name, help=f"{name} a deck")
        s.add_argument("-t", "--template", required=True)
        s.add_argument("-m", "--manifest", required=True)
        s.add_argument("-p", "--payload", help="payload .json or .xlsx (payload convention)")
        s.add_argument("--bindings", help="bindings .yaml (pull mode)")
        s.add_argument("--data", help="data workbook for the bindings")
        s.add_argument("--param", action="append", help="binding parameter key=value")
        s.add_argument("-o", "--out", default="out.pptx")
        s.add_argument("--qa", action="store_true", help="LibreOffice render check")
        s.add_argument("--no-validate-ooxml", dest="validate_ooxml", action="store_false",
                       help="skip Open XML schema validation (openxml-audit)")
        s.add_argument("--report", help="write the render report JSON here")

    s = sub.add_parser("diff", help="regression: baseline vs candidate template on the same payloads")
    s.add_argument("--base-template", required=True)
    s.add_argument("--base-manifest", required=True)
    s.add_argument("--cand-template", required=True)
    s.add_argument("--cand-manifest", help="default: analyze the candidate and carry the baseline's settings over")
    s.add_argument("-p", "--payload", action="append", required=True, help="payload .json (repeatable)")
    s.add_argument("--no-visual", action="store_true")
    s.add_argument("-o", "--out", default="regression.html")

    s = sub.add_parser("fidelity", help="score the preview against PowerPoint's own PDF export, slide by slide")
    s.add_argument("deck", help="the .pptx")
    s.add_argument("powerpoint_pdf", help="the same deck exported to PDF from PowerPoint (File > Export > PDF)")

    args = ap.parse_args(argv)

    if args.cmd == "fidelity":
        from .fidelity import BAR, compare
        from .preview import to_pdf_report

        pdf, notes = to_pdf_report(Path(args.deck).read_bytes())
        rows = compare(Path(args.powerpoint_pdf).read_bytes(), pdf)
        risky = {r["slide"]: r["what"] for r in notes["risks"]}
        for r in rows:
            flag = "ok  " if r["ok"] else "DIFF"
            print(f"{flag} slide {r['slide']:>3}  {r['match']:.1%}  {r.get('note') or risky.get(r['slide'], '')}")
        bad = [r for r in rows if not r["ok"]]
        print(f"{len(rows) - len(bad)}/{len(rows)} slides at or above {BAR:.0%}")
        return 1 if bad else 0


    if args.cmd == "sample":
        from .sample import sample_bundle

        b = sample_bundle()
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "template_v1.pptx").write_bytes(b["template_v1"])
        (out / "template_v2.pptx").write_bytes(b["template_v2"])
        (out / "manifest.json").write_text(json.dumps(b["manifest"], indent=2))
        (out / "payload.json").write_text(json.dumps(b["payload"], indent=2))
        (out / "data.xlsx").write_bytes(b["data"])
        (out / "bindings.yaml").write_text(b["bindings"])
        print(f"sample written to {out}/")
        return 0

    if args.cmd == "analyze":
        from .analyze import analyze

        base = _manifest(args.base) if args.base else None
        res = analyze(Path(args.template).read_bytes(), args.name or Path(args.template).stem, base)
        for w in res["warnings"]:
            print(f"[{w['level']}] {w['message']}", file=sys.stderr)
        if res.get("mapping"):
            print(json.dumps(res["mapping"], indent=2), file=sys.stderr)
        text = json.dumps(res["manifest"], indent=2)
        if args.out:
            Path(args.out).write_text(text)
            print(f"manifest with {len(res['manifest']['slots'])} slots -> {args.out}")
        else:
            print(text)
        return 0

    if args.cmd == "contract":
        from .contract import contract_schema

        print(json.dumps(contract_schema(_manifest(args.manifest)), indent=2))
        return 0

    if args.cmd == "sample-payload":
        m = _manifest(args.manifest)
        if args.xlsx:
            from .data import excel_payload_template

            Path(args.xlsx).write_bytes(excel_payload_template(m))
            print(f"Excel payload workbook -> {args.xlsx}")
        else:
            from .contract import sample_payload

            print(json.dumps(sample_payload(m), indent=2))
        return 0

    if args.cmd in ("render", "validate"):
        from .engine import render

        m = _manifest(args.manifest)
        payload = _payload(args, m)
        data, rep = render(Path(args.template).read_bytes(), m, payload, qa=args.qa, validate_ooxml=getattr(args, "validate_ooxml", True))
        for f in rep.findings:
            print(f"[{f.level}] {f.code}{' ' + f.slot if f.slot else ''}: {f.message}", file=sys.stderr)
        if args.report:
            Path(args.report).write_text(rep.model_dump_json(indent=2))
        if args.cmd == "render":
            Path(args.out).write_bytes(data)
            print(f"{'OK' if rep.ok else 'RENDERED WITH ERRORS'}: {rep.slides_in} -> {rep.slides_out} slides -> {args.out}")
        else:
            print("valid" if rep.ok else "invalid")
        return 0 if rep.ok else 1

    if args.cmd == "diff":
        from .analyze import analyze
        from .diff import html_report, regress

        bm = _manifest(args.base_manifest)
        ct = Path(args.cand_template).read_bytes()
        renames = {}
        if args.cand_manifest:
            cm = _manifest(args.cand_manifest)
        else:
            res = analyze(ct, bm.template, bm)
            cm = Manifest.model_validate(res["manifest"])
            renames = res["mapping"]["renamed"]
        payloads = [json.loads(Path(p).read_text()) for p in args.payload]
        result = regress(Path(args.base_template).read_bytes(), bm, ct, cm, payloads, renames, visual=not args.no_visual)
        Path(args.out).write_text(html_report(result))
        print(f"{result['verdict'].upper()}: {'; '.join(result['reasons']) or 'no blocking changes'} -> {args.out}")
        return {"pass": 0, "review": 2, "fail": 1}[result["verdict"]]
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
