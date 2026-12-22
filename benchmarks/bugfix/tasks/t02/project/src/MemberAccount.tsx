import { amountOwed, statement } from "./ledger.js";
import { formatCents } from "./money.js";
import { StatementTable } from "./StatementTable.js";
import type { Entry } from "./types.js";

export function MemberAccount({ name, entries }: { name: string; entries: Entry[] }) {
  const owed = amountOwed(entries);
  return (
    <section>
      <h1>{name}</h1>
      <p role="status">
        {owed > 0 ? `Amount due: ${formatCents(owed)}` : owed < 0 ? `Credit: ${formatCents(-owed)}` : "All settled"}
      </p>
      <StatementTable lines={statement(entries)} />
    </section>
  );
}
