export type EntryKind = "charge" | "payment" | "refund";

export interface Entry {
  id: string;
  kind: EntryKind;
  cents: number;
  note: string;
}
