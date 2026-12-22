import "../setup.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { render, screen } from "@testing-library/react";
import { MemberAccount } from "../../src/MemberAccount.js";
import type { Entry, EntryKind } from "../../src/types.js";

let n = 0;
const e = (kind: EntryKind, cents: number): Entry => ({ id: String(++n), kind, cents, note: `n${n}` });
const status = (entries: Entry[]) => {
  const view = render(<MemberAccount name="M" entries={entries} />);
  const text = screen.getByRole("status").textContent;
  view.unmount();
  return text;
};

test("is settled after an overpayment is handed back", () => {
  assert.equal(status([e("charge", 3000), e("payment", 5000), e("refund", 2000)]), "All settled");
});

test("keeps the remaining credit after a partial hand-back", () => {
  assert.equal(status([e("payment", 9000), e("refund", 2500)]), "Credit: $65.00");
});

test("shows running balances line by line", () => {
  const { container } = render(
    <MemberAccount name="M" entries={[e("charge", 1000), e("payment", 1800), e("refund", 800), e("charge", 250)]} />,
  );
  const balances = [...container.querySelectorAll("tr")].map((r) => r.lastElementChild?.textContent);
  assert.deepEqual(balances, ["$10.00", "-$8.00", "$0.00", "$2.50"]);
});

test("handles charges and payments as before", () => {
  assert.equal(status([e("charge", 700), e("charge", 800), e("payment", 500)]), "Amount due: $10.00");
  assert.equal(status([e("charge", 700), e("payment", 900)]), "Credit: $2.00");
});

test("keeps the amounts in the rows unchanged", () => {
  const { container } = render(<MemberAccount name="M" entries={[e("payment", 1200), e("refund", 1200)]} />);
  const amounts = [...container.querySelectorAll("tr")].map((r) => r.children[2]?.textContent);
  assert.deepEqual(amounts, ["$12.00", "$12.00"]);
});
