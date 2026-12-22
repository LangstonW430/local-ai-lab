import { useState } from "react";
import type { Note, NoteStore } from "./types.js";
import { useAutosave } from "./useAutosave.js";

export function Editor({ note, store }: { note: Note; store: NoteStore }) {
  const [body, setBody] = useState(note.body);
  const savedCount = useAutosave(note.id, body, store);
  return (
    <section>
      <h2>{note.title}</h2>
      <textarea aria-label="Note text" value={body} onChange={(e) => setBody(e.target.value)} />
      <p>{savedCount === 0 ? "No changes saved yet" : "Changes saved"}</p>
    </section>
  );
}
