import { useRef, useState } from "react";
import type { NoteStore } from "./types.js";
import { useEvery } from "./useEvery.js";

export function useAutosave(id: string, body: string, store: NoteStore, ms = 5000) {
  const saved = useRef(body);
  const [savedCount, setSavedCount] = useState(0);

  useEvery(ms, () => {
    if (body === saved.current) return;
    store.save(id, body);
    saved.current = body;
    setSavedCount((c) => c + 1);
  });

  return savedCount;
}
