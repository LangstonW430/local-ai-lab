import "../setup.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { StrictMode } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { PackingList } from "../../src/PackingList.js";

const start = () => [{ id: 4, label: "Tent", packed: false }];
const add = (label: string) => {
  fireEvent.change(screen.getByLabelText("New item"), { target: { value: label } });
  fireEvent.click(screen.getByText("Add"));
};
const rows = () => screen.queryAllByRole("listitem").map((li) => li.querySelector("label")!.textContent);

test("shows an added item straight away", () => {
  render(<PackingList initialItems={start()} />);
  add("Torch");
  assert.deepEqual(rows(), ["Tent", "Torch"]);
  assert.ok(screen.getByText("2 left to pack"));
});

test("adds each item once", () => {
  render(
    <StrictMode>
      <PackingList initialItems={start()} />
    </StrictMode>,
  );
  add("Torch");
  add("Map");
  assert.deepEqual(rows(), ["Tent", "Torch", "Map"]);
});

test("lets new items be ticked and removed separately", () => {
  render(<PackingList initialItems={[]} />);
  add("Socks");
  add("Hat");
  fireEvent.click(screen.getByLabelText("Hat"));
  assert.ok(screen.getByText("1 left to pack"));
  fireEvent.click(screen.getByLabelText("Remove Socks"));
  assert.deepEqual(rows(), ["Hat"]);
});

test("leaves the list it was given alone", () => {
  const given = start();
  render(<PackingList initialItems={given} />);
  add("Rope");
  assert.deepEqual(given, start());
  assert.deepEqual(rows(), ["Tent", "Rope"]);
});
