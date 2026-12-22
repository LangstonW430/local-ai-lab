import "./setup.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { render, screen } from "@testing-library/react";
import { MemberAccount } from "../src/MemberAccount.js";
import { amountOwed } from "../src/ledger.js";
import { formatCents } from "../src/money.js";

test("formats money", () => {
  assert.equal(formatCents(4500), "$45.00");
  assert.equal(formatCents(-5), "-$0.05");
});

test("subtracts payments from charges", () => {
  assert.equal(
    amountOwed([
      { id: "1", kind: "charge", cents: 4000, note: "March" },
      { id: "2", kind: "payment", cents: 1500, note: "Cash" },
    ]),
    2500,
  );
});

test("shows a settled account", () => {
  render(<MemberAccount name="Ada" entries={[]} />);
  assert.equal(screen.getByRole("status").textContent, "All settled");
});
