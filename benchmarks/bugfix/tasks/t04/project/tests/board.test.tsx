import "./setup.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { act, render, screen } from "@testing-library/react";
import { Board } from "../src/Board.js";
import type { TransitApi } from "../src/types.js";

const stops = [{ id: "elm", name: "Elm Street" }];

test("lists the soonest departure first", async () => {
  const api: TransitApi = {
    departures: async () => [
      { id: "1", line: "4", destination: "Harbour", minutes: 12 },
      { id: "2", line: "9", destination: "Museum", minutes: 3 },
    ],
  };
  await act(async () => void render(<Board api={api} stops={stops} />));
  const items = screen.getAllByRole("listitem").map((li) => li.textContent);
  assert.deepEqual(items, ["9 to Museum in 3 min", "4 to Harbour in 12 min"]);
});

test("says when nothing is due", async () => {
  await act(async () => void render(<Board api={{ departures: async () => [] }} stops={stops} />));
  assert.ok(screen.getByText("No departures"));
});
