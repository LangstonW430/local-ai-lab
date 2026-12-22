import { LoanRow } from "./LoanRow.js";
import { byDueDate } from "./loans.js";
import type { Loan } from "./types.js";

export function LoanTable({ loans, today }: { loans: Loan[]; today: string }) {
  return (
    <table>
      <thead>
        <tr>
          <th>Title</th>
          <th>Borrowed</th>
          <th>Due</th>
          <th>Status</th>
        </tr>
      </thead>
      <tbody>
        {byDueDate(loans).map((loan) => (
          <LoanRow key={loan.id} loan={loan} today={today} />
        ))}
      </tbody>
    </table>
  );
}
