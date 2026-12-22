import "./setup.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { render } from "@testing-library/react";
import { StockTable } from "../src/StockTable.js";
import { importCsv } from "../src/importCsv.js";

const csv = "sku,name,quantity,price\nA1,Washers,8,0.10\nA2,Bolts,5,0.25\n";

test("reads a spreadsheet export", () => {
  assert.deepEqual(importCsv(csv)[0], { sku: "A1", name: "Washers", quantity: 8, price: 0.1 });
});

test("starts alphabetically", () => {
  const { container } = render(<StockTable products={importCsv(csv)} />);
  const names = [...container.querySelectorAll("tbody tr td:first-child")].map((td) => td.textContent);
  assert.deepEqual(names, ["Bolts", "Washers"]);
});
