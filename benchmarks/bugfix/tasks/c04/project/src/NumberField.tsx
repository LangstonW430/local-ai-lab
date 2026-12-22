import { useState } from "react";

interface Props {
  label: string;
  initial: number;
  onCommit: (value: number) => void;
}

export function NumberField({ label, initial, onCommit }: Props) {
  const [text, setText] = useState(String(initial));

  function change(next: string) {
    setText(next);
    const value = Number(next);
    if (next.trim() !== "" && Number.isFinite(value)) onCommit(value);
  }

  return <input aria-label={label} inputMode="decimal" value={text} onChange={(e) => change(e.target.value)} />;
}
