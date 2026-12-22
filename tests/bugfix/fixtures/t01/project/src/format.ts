export function formatNames(names: string[]): string {
  if (names.length === 0) return "Nobody yet";
  if (names.length === 1) return names[0]!;
  const head = names.slice(0, names.length - 2);
  const tail = names[names.length - 2]!;
  return head.length ? `${head.join(", ")} and ${tail}` : tail;
}
