import { NumberField } from "./NumberField.js";
import { lineTotal } from "./quote.js";
import type { QuoteLine } from "./types.js";

interface Props {
  line: QuoteLine;
  onChange: (next: QuoteLine) => void;
  onRemove: () => void;
}

export function LineRow({ line, onChange, onRemove }: Props) {
  return (
    <li>
      <input
        aria-label="Description"
        value={line.description}
        onChange={(e) => onChange({ ...line, description: e.target.value })}
      />
      <NumberField label="Quantity" initial={line.quantity} onCommit={(quantity) => onChange({ ...line, quantity })} />
      <NumberField label="Unit price" initial={line.unitPrice} onCommit={(unitPrice) => onChange({ ...line, unitPrice })} />
      <output>{lineTotal(line).toFixed(2)}</output>
      <button onClick={onRemove}>Remove</button>
    </li>
  );
}
