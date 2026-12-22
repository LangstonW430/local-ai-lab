import { useState } from "react";
import { LineRow } from "./LineRow.js";
import { emptyLine, quoteTotal } from "./quote.js";
import type { QuoteLine } from "./types.js";

export function QuoteBuilder({ initialLines = [emptyLine()] }: { initialLines?: QuoteLine[] }) {
  const [rows, setRows] = useState(() => initialLines.map((line, id) => ({ id, line })));
  const lines = rows.map((row) => row.line);

  return (
    <section>
      <ul>
        {rows.map(({ id, line }) => (
          <LineRow
            key={id}
            line={line}
            onChange={(next) => setRows(rows.map((r) => (r.id === id ? { id, line: next } : r)))}
            onRemove={() => setRows(rows.filter((r) => r.id !== id))}
          />
        ))}
      </ul>
      <button
        onClick={() => {
          const id = Math.max(-1, ...rows.map((r) => r.id)) + 1;
          setRows([...rows, { id, line: emptyLine() }]);
        }}
      >
        Add line
      </button>
      <p role="status">Total: {quoteTotal(lines).toFixed(2)}</p>
    </section>
  );
}
