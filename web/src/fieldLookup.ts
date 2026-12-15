// Where a data field's value comes from, answered in the browser. The SQL bindings are fetched once as an index
// (POST /api/bindings/fields) and looked up here with the same rule as `otpl.bindings_edit.lookup`, so the
// placeholder popover shows the right source the moment it opens instead of after a server round trip.
// No imports: tests run this file directly under `node --test` (web/tests).

export type Brief = { query?: string; shape?: string; value?: unknown; source?: string; param?: string; plain?: boolean };
export type BindingIndex = Record<string, Brief>;
export type Binding = { field: string; exact: boolean; query?: string; shape?: string; value?: unknown; source?: string; param?: string };

const out = (field: string, b: Brief, exact: boolean): Binding => {
  const { plain: _plain, ...rest } = b;
  return { field, exact, ...rest };
};

/** The binding that supplies `path`: the field itself, or a group above it (e.g. `client` with shape row). */
export function bindingFor(index: BindingIndex, path: string): Binding | null {
  if (Object.prototype.hasOwnProperty.call(index, path)) return out(path, index[path], true);
  const parts = path.split(".");
  for (let k = parts.length - 1; k > 0; k--) {
    const head = parts.slice(0, k).join(".");
    const b = Object.prototype.hasOwnProperty.call(index, head) ? index[head] : undefined;
    if (b && !b.plain && (((b.shape === "row" || b.shape === undefined || b.shape === null) && "query" in b) || "value" in b)) return out(head, b, false);
  }
  return null;
}

/** The source the popover should pick for a field: a SQL query, a fixed value, or a parameter (typed each run). */
export function sourceFor(b: Binding | null): { source: "sql" | "value" | "typed"; sql?: string; value?: string } {
  if (b?.exact && b.query) return { source: "sql", sql: b.query };
  if (b?.exact && "value" in b) return { source: "value", value: b.value != null && typeof b.value !== "object" ? String(b.value) : undefined };
  return { source: "typed" };
}

/** A small cache of answers by key, with the requests in flight shared: asking twice costs one call. */
export function makeCache<T>(fetcher: (key: string) => Promise<T>, max = 200) {
  const done = new Map<string, T>();
  const flying = new Map<string, Promise<T>>();
  return {
    peek: (key: string): T | undefined => done.get(key),
    get(key: string): Promise<T> {
      if (done.has(key)) return Promise.resolve(done.get(key)!);
      let p = flying.get(key);
      if (!p) {
        p = fetcher(key).then((v) => {
          done.set(key, v);
          if (done.size > max) done.delete(done.keys().next().value as string);
          return v;
        }).finally(() => flying.delete(key));
        flying.set(key, p);
      }
      return p;
    },
  };
}
