import "./setup.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { formatPounds, largestFirst, totalRaised } from "../src/summary.js";

const gifts = [
  { id: "1", donor: "A", amount: 5, message: "" },
  { id: "2", donor: "B", amount: 20, message: "" },
];

test("totals and ranks gifts", () => {
  assert.equal(totalRaised(gifts), 25);
  assert.deepEqual(largestFirst(gifts).map((g) => g.donor), ["B", "A"]);
});

test("formats pounds", () => {
  assert.equal(formatPounds(1234.5), "£1,234.50");
});
