import "./setup.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { byDueDate, standing } from "../src/loans.js";

const loan = { id: "1", title: "Kim", borrowedOn: "2026-05-04", days: 14 };

test("counts the days remaining", () => {
  assert.equal(standing(loan, "2026-05-10"), "8 days left");
  assert.equal(standing(loan, "2026-05-18"), "Due today");
});

test("counts overdue days", () => {
  assert.equal(standing(loan, "2026-05-19"), "Overdue by 1 day");
});

test("lists the most urgent first", () => {
  const short = { ...loan, id: "2", days: 7 };
  assert.deepEqual(byDueDate([loan, short]).map((l) => l.id), ["2", "1"]);
});
