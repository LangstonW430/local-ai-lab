import "../setup.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { render, screen } from "@testing-library/react";
import { WorkoutCard } from "../../src/WorkoutCard.js";

const rows = () => screen.getAllByRole("listitem").map((li) => li.textContent?.trim());
const card = (...e: [string, number, number, number][]) =>
  render(
    <WorkoutCard workout={{ date: "Fri", exercises: e.map(([name, sets, reps, addedKg]) => ({ name, sets, reps, addedKg })) }} />,
  );

test("shows nothing extra after a move without added weight", () => {
  card(["Pull-up", 3, 8, 0]);
  assert.deepEqual(rows(), ["Pull-up 3 x 8"]);
});

test("mixes loaded and unloaded moves", () => {
  card(["Dip", 4, 6, 0], ["Deadlift", 1, 5, 100], ["Plank", 3, 1, 0]);
  assert.deepEqual(rows(), ["Dip 4 x 6", "Deadlift 1 x 5 at 100 kg", "Plank 3 x 1"]);
});

test("keeps small plates visible", () => {
  card(["Curl", 2, 12, 1.25]);
  assert.deepEqual(rows(), ["Curl 2 x 12 at 1.25 kg"]);
});

test("labels a session with no weights", () => {
  card(["Push-up", 3, 15, 0]);
  assert.ok(screen.getByText("Bodyweight session"));
  assert.deepEqual(rows(), ["Push-up 3 x 15"]);
});
