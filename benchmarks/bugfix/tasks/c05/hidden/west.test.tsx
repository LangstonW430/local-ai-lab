import "../setup.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { render } from "@testing-library/react";
import { LoanTable } from "../../src/LoanTable.js";

process.env.TZ = "America/Los_Angeles";

const row = (borrowedOn: string, days: number, today: string) => {
  const view = render(<LoanTable loans={[{ id: "a", title: "T", borrowedOn, days }]} today={today} />);
  const cells = [...view.container.querySelectorAll("tbody td")].slice(1).map((td) => td.textContent);
  view.unmount();
  return cells;
};

test("shows the dates on the slip", () => {
  assert.deepEqual(row("2026-05-04", 14, "2026-05-10"), ["4 May 2026", "18 May 2026", "8 days left"]);
  assert.deepEqual(row("2026-01-01", 30, "2026-02-02"), ["1 Jan 2026", "31 Jan 2026", "Overdue by 2 days"]);
});

test("handles loans that span a clock change", () => {
  assert.deepEqual(row("2026-03-05", 28, "2026-04-02"), ["5 Mar 2026", "2 Apr 2026", "Due today"]);
  assert.deepEqual(row("2026-09-20", 49, "2026-11-07"), ["20 Sep 2026", "8 Nov 2026", "1 day left"]);
});
