import "./setup.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { fireEvent, render, screen } from "@testing-library/react";
import { PackingList } from "../src/PackingList.js";

const start = () => [
  { id: 1, label: "Tent", packed: false },
  { id: 2, label: "Stove", packed: false },
];

test("ticks an item off", () => {
  render(<PackingList initialItems={start()} />);
  fireEvent.click(screen.getByLabelText("Tent"));
  assert.ok(screen.getByText("1 left to pack"));
});

test("removes an item", () => {
  render(<PackingList initialItems={start()} />);
  fireEvent.click(screen.getByLabelText("Remove Stove"));
  assert.equal(screen.getAllByRole("listitem").length, 1);
});
