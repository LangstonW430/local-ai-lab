import "../setup.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { fireEvent, render, screen } from "@testing-library/react";
import { QuoteBuilder } from "../../src/QuoteBuilder.js";

const line = (description: string, quantity: number, unitPrice: number) => ({ description, quantity, unitPrice });
const fields = (label: string) => screen.queryAllByLabelText(label).map((e) => (e as HTMLInputElement).value);
const remove = (index: number) => fireEvent.click(screen.getAllByText("Remove")[index]!);
const total = () => screen.getByText(/^Total:/).textContent;

test("keeps each row's figures after taking one out of the middle", () => {
  render(<QuoteBuilder initialLines={[line("Paint", 2, 10), line("Labour", 5, 30), line("Skip", 1, 90)]} />);
  remove(1);
  assert.deepEqual(fields("Description"), ["Paint", "Skip"]);
  assert.deepEqual(fields("Quantity"), ["2", "1"]);
  assert.deepEqual(fields("Unit price"), ["10", "90"]);
  assert.equal(total(), "Total: 110.00");
});

test("works for rows with the same or no description", () => {
  render(<QuoteBuilder initialLines={[line("", 1, 1), line("", 2, 2), line("", 3, 3)]} />);
  remove(0);
  assert.deepEqual(fields("Quantity"), ["2", "3"]);
  assert.deepEqual(fields("Unit price"), ["2", "3"]);
});

test("gives a fresh row after removing a typed one", () => {
  render(<QuoteBuilder />);
  fireEvent.click(screen.getByText("Add line"));
  fireEvent.change(screen.getAllByLabelText("Unit price")[0]!, { target: { value: "55" } });
  fireEvent.change(screen.getAllByLabelText("Unit price")[1]!, { target: { value: "8" } });
  remove(0);
  fireEvent.click(screen.getByText("Add line"));
  assert.deepEqual(fields("Unit price"), ["8", "0"]);
  assert.equal(total(), "Total: 8.00");
});

test("keeps partly typed numbers while other rows change", () => {
  render(<QuoteBuilder initialLines={[line("a", 1, 4), line("b", 1, 6)]} />);
  fireEvent.change(screen.getAllByLabelText("Unit price")[1]!, { target: { value: "7." } });
  remove(0);
  assert.deepEqual(fields("Unit price"), ["7."]);
  fireEvent.change(screen.getByLabelText("Description"), { target: { value: "bee" } });
  assert.deepEqual(fields("Unit price"), ["7."]);
});
