import type { QuoteLine } from "./types.js";

export const emptyLine = (): QuoteLine => ({ description: "", quantity: 1, unitPrice: 0 });

export function lineTotal(line: QuoteLine): number {
  return line.quantity * line.unitPrice;
}

export function quoteTotal(lines: QuoteLine[]): number {
  return lines.reduce((sum, line) => sum + lineTotal(line), 0);
}
