import "../setup.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { fireEvent, render, screen } from "@testing-library/react";
import { StockTable } from "../../src/StockTable.js";
import { importCsv } from "../../src/importCsv.js";

const csv = [
  "sku,name,quantity,price",
  "1,hinge 10mm,9,12.5",
  "2,Anchor,100,9",
  "3,hinge 9mm,25,100",
  "4,Zip tie,3,1.05",
  "5,cable,0,1.5",
  "6,Glue,-2,20",
].join("\n");

function mount() {
  const { container } = render(<StockTable products={importCsv(csv)} />);
  return (column: number) =>
    [...container.querySelectorAll(`tbody tr td:nth-child(${column})`)].map((td) => td.textContent);
}
const click = (label: string) => fireEvent.click(screen.getByText(label));

test("orders stock levels from fewest to most", () => {
  const read = mount();
  click("In stock");
  assert.deepEqual(read(2), ["-2", "0", "3", "9", "25", "100"]);
});

test("orders stock levels from most to fewest on the second click", () => {
  const read = mount();
  click("In stock");
  click("In stock");
  assert.deepEqual(read(2), ["100", "25", "9", "3", "0", "-2"]);
});

test("orders prices by value", () => {
  const read = mount();
  click("Unit price");
  assert.deepEqual(read(3), ["1.05", "1.50", "9.00", "12.50", "20.00", "100.00"]);
});

test("keeps names alphabetical regardless of capitals", () => {
  const read = mount();
  const names = read(1);
  assert.deepEqual([names[0], names[1], names[2], names[5]], ["Anchor", "cable", "Glue", "Zip tie"]);
});

test("can reverse the names", () => {
  const read = mount();
  click("Item");
  assert.equal(read(1)[0], "Zip tie");
  assert.equal(read(1).at(-1), "Anchor");
});
