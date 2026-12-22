import { useState } from "react";
import { Editor } from "./Editor.js";
import type { Note, NoteStore } from "./types.js";

export function Notebook({ notes, store }: { notes: Note[]; store: NoteStore }) {
  const [currentId, setCurrentId] = useState(notes[0]?.id);
  const current = notes.find((n) => n.id === currentId);
  return (
    <main>
      <nav>
        {notes.map((n) => (
          <button key={n.id} onClick={() => setCurrentId(n.id)}>
            {n.title}
          </button>
        ))}
      </nav>
      {current && <Editor key={current.id} note={current} store={store} />}
    </main>
  );
}
