import { useState, type FormEvent } from "react";

export function AddItem({ onAdd }: { onAdd: (label: string) => void }) {
  const [text, setText] = useState("");

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!text.trim()) return;
    onAdd(text.trim());
    setText("");
  }

  return (
    <form onSubmit={submit}>
      <input aria-label="New item" value={text} onChange={(e) => setText(e.target.value)} />
      <button>Add</button>
    </form>
  );
}
