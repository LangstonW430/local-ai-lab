import type { Donation } from "./types.js";

export function totalRaised(donations: Donation[]): number {
  return donations.reduce((sum, d) => sum + d.amount, 0);
}

export function largestFirst(donations: Donation[]): Donation[] {
  return [...donations].sort((a, b) => (b.amount > a.amount ? 1 : b.amount < a.amount ? -1 : 0));
}

const pounds = new Intl.NumberFormat("en-GB", { style: "currency", currency: "GBP" });

export function formatPounds(value: number): string {
  return pounds.format(value);
}
