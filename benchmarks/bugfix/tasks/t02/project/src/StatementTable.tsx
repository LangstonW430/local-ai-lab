import type { Line } from "./ledger.js";
import { formatCents } from "./money.js";
import type { EntryKind } from "./types.js";

const labels: Record<EntryKind, string> = {
  charge: "Charge",
  payment: "Payment",
  refund: "Refund to member",
};

export function StatementTable({ lines }: { lines: Line[] }) {
  return (
    <table>
      <tbody>
        {lines.map(({ entry, balance }) => (
          <tr key={entry.id}>
            <td>{labels[entry.kind]}</td>
            <td>{entry.note}</td>
            <td>{formatCents(entry.cents)}</td>
            <td>{formatCents(balance)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
