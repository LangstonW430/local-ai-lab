import "./setup.js";
import { test, mock } from "node:test";
import assert from "node:assert/strict";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { Notebook } from "../src/Notebook.js";

const notes = [
  { id: "a", title: "Groceries", body: "eggs" },
  { id: "b", title: "Ideas", body: "" },
];
const box = () => screen.getByLabelText("Note text") as HTMLTextAreaElement;

test("opens the first note", () => {
  render(<Notebook notes={notes} store={{ save() {} }} />);
  assert.equal(box().value, "eggs");
});

test("switches notes", () => {
  render(<Notebook notes={notes} store={{ save() {} }} />);
  fireEvent.click(screen.getByText("Ideas"));
  assert.equal(box().value, "");
});

test("does not save an untouched note", () => {
  mock.timers.enable({ apis: ["setInterval"] });
  const save = mock.fn();
  render(<Notebook notes={notes} store={{ save }} />);
  act(() => mock.timers.tick(20000));
  assert.equal(save.mock.callCount(), 0);
  mock.timers.reset();
});
