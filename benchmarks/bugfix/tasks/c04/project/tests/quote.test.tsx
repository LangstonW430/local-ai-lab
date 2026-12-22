import "./setup.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { fireEvent, render, screen } from "@testing-library/react";
import { QuoteBuilder } from "../src/QuoteBuilder.js";

test("totals a line as it is typed", () => {
  render(<QuoteBuilder />);
  fireEvent.change(screen.getByLabelText("Quantity"), { target: { value: "3" } });
  fireEvent.change(screen.getByLabelText("Unit price"), { target: { value: "2.5" } });
  assert.ok(screen.getByText("Total: 7.50"));
});

test("adds a blank line", () => {
  render(<QuoteBuilder />);
  fireEvent.click(screen.getByText("Add line"));
  assert.equal(screen.getAllByRole("listitem").length, 2);
});
