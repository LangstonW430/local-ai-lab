import { addDays, daysBetween, parseDay } from "./dates.js";
import type { Loan } from "./types.js";

export function dueDate(loan: Loan): Date {
  return addDays(parseDay(loan.borrowedOn), loan.days);
}

export function standing(loan: Loan, today: string): string {
  const left = daysBetween(parseDay(today), dueDate(loan));
  if (left < 0) return `Overdue by ${-left} ${left === -1 ? "day" : "days"}`;
  if (left === 0) return "Due today";
  return `${left} ${left === 1 ? "day" : "days"} left`;
}

export function byDueDate(loans: Loan[]): Loan[] {
  return [...loans].sort((a, b) => dueDate(a).getTime() - dueDate(b).getTime());
}
