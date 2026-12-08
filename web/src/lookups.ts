// Server answers the slide editor needs often, cached and fetched ahead of time so popovers open complete:
// the bindings index (where each field comes from) and format examples (how a value looks in each format).
import { useEffect, useState } from "react";
import { postJson } from "./api";
import { type BindingIndex, makeCache } from "./fieldLookup";
import { FORMATS, detectFormat, fmtKind, seedValue } from "./placeholders";

const indexes = makeCache<BindingIndex>(async (bindings) => (await postJson("/api/bindings/fields", { bindings })).fields ?? {}, 20);

/** The bindings index for this YAML: null until it arrives (then callers fall back to asking per field). */
export function useBindingIndex(bindings: string): BindingIndex | null {
  const [state, setState] = useState<{ for: string; index: BindingIndex } | null>(() => {
    const hit = indexes.peek(bindings ?? "");
    return hit ? { for: bindings ?? "", index: hit } : null;
  });
  useEffect(() => {
    let live = true;
    indexes.get(bindings ?? "").then((index) => { if (live) setState({ for: bindings ?? "", index }); }).catch(() => {});
    return () => { live = false; };
  }, [bindings]);
  return state && state.for === (bindings ?? "") ? state.index : indexes.peek(bindings ?? "") ?? null;
}

type Examples = Record<string, string | null>;
const examples = makeCache<Examples>(async (key) => {
  const { value, formats, locale } = JSON.parse(key);
  return (await postJson("/api/format", { value, formats, locale })).results ?? {};
});
export const exampleKey = (value: unknown, formats: string[], locale?: string) => JSON.stringify({ value: value ?? "", formats, locale: locale ?? null });
export const peekExamples = (key: string) => examples.peek(key);
export const getExamples = (key: string) => examples.get(key);

/** The formats the popover lists for a value of this format's kind (all of them when `all`). */
export function shownFormats(fmt: string, all = false) {
  const kind = fmtKind(fmt);
  return FORMATS.filter((f) => all || f.kind === kind || f.value === "" || f.value === fmt);
}

/** Start fetching what the "Make placeholder" popover will show for this selected text, before it's opened. */
export function prefetchForSelection(text: string, locale?: string) {
  const fmt = detectFormat(text);
  getExamples(exampleKey(seedValue(text, fmt), shownFormats(fmt).map((f) => f.value), locale)).catch(() => {});
}
