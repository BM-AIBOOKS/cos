/**
 * Next.js instrumentation hook — runs once on server startup.
 *
 * Node.js 22+ ships a built-in `localStorage` (Web Storage API) that can be
 * present but non-functional (getItem / setItem undefined) when the underlying
 * SQLite backend fails to initialise. This polyfill detects that broken state
 * and replaces the global with a simple in-memory implementation so that any
 * library or Next.js internal that calls localStorage.getItem() doesn't crash
 * during server-side rendering.
 */
export async function register() {
  if (
    typeof globalThis.localStorage !== "undefined" &&
    typeof globalThis.localStorage.getItem !== "function"
  ) {
    const store = new Map<string, string>();
    (globalThis as unknown as Record<string, unknown>).localStorage = {
      getItem: (key: string) => store.get(key) ?? null,
      setItem: (key: string, value: string) => { store.set(key, String(value)); },
      removeItem: (key: string) => { store.delete(key); },
      clear: () => { store.clear(); },
      key: (index: number) => Array.from(store.keys())[index] ?? null,
      get length() { return store.size; },
    };
  }
}
