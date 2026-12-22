import { useState } from "react";
import { LineRow } from "./LineRow.js";
import { emptyLine, quoteTotal } from "./quote.js";
import type { QuoteLine } from "./types.js";

export function QuoteBuilder({ initialLines = [emptyLine()] }: { initialLines?: QuoteLine[] }) {
  const [lines, setLines] = useState(initialLines);

  return (
    <section>
      <ul>
        {lines.map((line, index) => (
          <LineRow
            key={index}
            line={line}
            onChange={(next) => setLines(lines.map((l, i) => (i === index ? next : l)))}
            onRemove={() => setLines(lines.filter((_, i) => i !== index))}
          />
        ))}
      </ul>
      <button onClick={() => setLines([...lines, emptyLine()])}>Add line</button>
      <p role="status">Total: {quoteTotal(lines).toFixed(2)}</p>
    </section>
  );
}
