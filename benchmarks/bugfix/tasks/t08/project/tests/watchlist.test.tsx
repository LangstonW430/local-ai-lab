import "./setup.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { fireEvent, render, screen } from "@testing-library/react";
import { Watchlist } from "../src/Watchlist.js";

const films = Array.from({ length: 12 }, (_, i) => ({ id: i, title: `Film ${i + 1}`, year: 2000 + i }));

test("counts the films and pages", () => {
  render(<Watchlist films={films} />);
  assert.ok(screen.getByText("To watch (12)"));
  assert.ok(screen.getByText("Page 1 of 3"));
});

test("moves forward", () => {
  render(<Watchlist films={films} />);
  fireEvent.click(screen.getByText("Next"));
  assert.ok(screen.getByText("Page 2 of 3"));
  assert.ok(screen.getByText("Film 6 (2005)"));
});
