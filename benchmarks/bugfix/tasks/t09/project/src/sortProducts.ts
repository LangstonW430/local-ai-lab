import { compareValues } from "./compare.js";
import type { Product, SortSpec } from "./types.js";

export function sortProducts(products: Product[], { key, ascending }: SortSpec): Product[] {
  const direction = ascending ? 1 : -1;
  return [...products].sort((a, b) => direction * compareValues(a[key], b[key]));
}
