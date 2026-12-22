import "../setup.js";
import { afterEach, beforeEach, mock, test } from "node:test";
import assert from "node:assert/strict";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { Notebook } from "../../src/Notebook.js";

beforeEach(() => mock.timers.enable({ apis: ["setInterval", "setTimeout"] }));
afterEach(() => mock.timers.reset());

const notes = [
  { id: "a", title: "Groceries", body: "eggs" },
  { id: "b", title: "Ideas", body: "" },
];
const type = (value: string) => fireEvent.change(screen.getByLabelText("Note text"), { target: { value } });
const wait = (ms: number) => {
  for (let t = 0; t < ms; t += 500) act(() => mock.timers.tick(500));
};
function setup() {
  const calls: [string, string][] = [];
  render(<Notebook notes={notes} store={{ save: (id, body) => calls.push([id, body]) }} />);
  return calls;
}

test("saves what was typed", () => {
  const calls = setup();
  type("eggs and milk");
  wait(11000);
  assert.deepEqual(calls.at(-1), ["a", "eggs and milk"]);
  assert.ok(screen.getByText("Changes saved"));
});

test("saves later edits too", () => {
  const calls = setup();
  type("one");
  wait(6000);
  type("two");
  wait(6000);
  type("three");
  wait(6000);
  assert.deepEqual(calls.map((c) => c[1]), ["one", "two", "three"]);
});

test("keeps saving while the writer never pauses", () => {
  const calls = setup();
  for (let i = 1; i <= 20; i++) {
    type("x".repeat(i));
    wait(1000);
  }
  assert.ok(calls.length >= 3, `saved ${calls.length} times`);
  assert.ok(calls.at(-1)![1].length >= 14);
});

test("does not write the same text over and over", () => {
  const calls = setup();
  type("bread");
  wait(30000);
  assert.equal(calls.length, 1);
});

test("saves under the note being edited", () => {
  const calls = setup();
  fireEvent.click(screen.getByText("Ideas"));
  type("kite");
  wait(6000);
  assert.deepEqual(calls, [["b", "kite"]]);
});
