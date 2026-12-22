import type { Entry } from "./types.js";

export function effect(entry: Entry): number {
  return entry.kind === "payment" ? -entry.cents : entry.cents;
}

export interface Line {
  entry: Entry;
  balance: number;
}

export function statement(entries: Entry[]): Line[] {
  let balance = 0;
  return entries.map((entry) => {
    balance += effect(entry);
    return { entry, balance };
  });
}

export function amountOwed(entries: Entry[]): number {
  return statement(entries).at(-1)?.balance ?? 0;
}
