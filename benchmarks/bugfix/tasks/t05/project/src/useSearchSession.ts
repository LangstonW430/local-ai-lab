import { useState, useSyncExternalStore } from "react";
import { SearchSession } from "./SearchSession.js";
import type { Catalog } from "./types.js";

export function useSearchSession(catalog: Catalog) {
  const [session] = useState(() => new SearchSession(catalog));
  const state = useSyncExternalStore(session.subscribe, session.getState);
  return { state, setQuery: (query: string) => void session.setQuery(query) };
}
