const collator = new Intl.Collator("en", { sensitivity: "base" });

export function compareValues(a: unknown, b: unknown): number {
  return collator.compare(String(a), String(b));
}
