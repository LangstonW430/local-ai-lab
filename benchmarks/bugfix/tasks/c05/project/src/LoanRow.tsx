import { formatDay, parseDay } from "./dates.js";
import { dueDate, standing } from "./loans.js";
import type { Loan } from "./types.js";

export function LoanRow({ loan, today }: { loan: Loan; today: string }) {
  return (
    <tr>
      <td>{loan.title}</td>
      <td>{formatDay(parseDay(loan.borrowedOn))}</td>
      <td>{formatDay(dueDate(loan))}</td>
      <td>{standing(loan, today)}</td>
    </tr>
  );
}
