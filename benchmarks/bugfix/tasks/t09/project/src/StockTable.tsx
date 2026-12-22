import { useState } from "react";
import { sortProducts } from "./sortProducts.js";
import type { Product, SortKey, SortSpec } from "./types.js";

const columns: [SortKey, string][] = [
  ["name", "Item"],
  ["quantity", "In stock"],
  ["price", "Unit price"],
];

export function StockTable({ products }: { products: Product[] }) {
  const [sort, setSort] = useState<SortSpec>({ key: "name", ascending: true });
  const toggle = (key: SortKey) => setSort({ key, ascending: sort.key === key ? !sort.ascending : true });

  return (
    <table>
      <thead>
        <tr>
          {columns.map(([key, label]) => (
            <th key={key}>
              <button onClick={() => toggle(key)}>{label}</button>
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {sortProducts(products, sort).map((p) => (
          <tr key={p.sku}>
            <td>{p.name}</td>
            <td>{p.quantity}</td>
            <td>{p.price.toFixed(2)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
