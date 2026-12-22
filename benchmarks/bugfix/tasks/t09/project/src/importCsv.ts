import type { Product } from "./types.js";

export function importCsv(text: string): Product[] {
  return text
    .trim()
    .split(/\r?\n/)
    .slice(1)
    .map((line) => {
      const [sku = "", name = "", quantity = "", price = ""] = line.split(",").map((cell) => cell.trim());
      return { sku, name, quantity: Number(quantity), price: Number(price) };
    });
}
