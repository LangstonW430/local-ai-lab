import "../setup.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { Watchlist } from "../../src/Watchlist.js";
import { paginate } from "../../src/paginate.js";

const list = (n: number) => Array.from({ length: n }, (_, i) => ({ id: i, title: `T${i}`, year: 1990 }));

function walk(count: number, size: number): string[][] {
  render(<Watchlist films={list(count)} pageSize={size} />);
  const pages: string[][] = [];
  for (;;) {
    pages.push(screen.queryAllByRole("listitem").map((li) => li.textContent!.split(" ")[0]!));
    const next = screen.getByText("Next") as HTMLButtonElement;
    if (next.disabled) break;
    fireEvent.click(next);
  }
  cleanup();
  return pages;
}

test("shows every film exactly once across the pages", () => {
  for (const [count, size] of [[12, 5], [10, 5], [7, 3], [4, 1]] as const) {
    assert.deepEqual(walk(count, size).flat(), list(count).map((f) => f.title));
  }
});

test("fills each page except possibly the last", () => {
  assert.deepEqual(walk(11, 4).map((p) => p.length), [4, 4, 3]);
});

test("handles an empty list", () => {
  assert.deepEqual(walk(0, 5), [[]]);
});

test("clamps page numbers out of range", () => {
  assert.deepEqual(paginate([1, 2, 3, 4, 5], 9, 2), { items: [5], number: 3, total: 3 });
  assert.deepEqual(paginate([1, 2, 3], 0, 2), { items: [1, 2], number: 1, total: 2 });
});
