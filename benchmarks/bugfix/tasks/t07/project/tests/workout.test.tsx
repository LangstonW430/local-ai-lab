import "./setup.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { render, screen } from "@testing-library/react";
import { WorkoutCard } from "../src/WorkoutCard.js";
import { totalVolume } from "../src/volume.js";

const workout = { date: "Monday", exercises: [{ name: "Squat", sets: 5, reps: 5, addedKg: 80 }] };

test("adds up the weight moved", () => {
  assert.equal(totalVolume(workout), 2000);
});

test("shows the load on a lift", () => {
  render(<WorkoutCard workout={workout} />);
  assert.equal(screen.getByRole("listitem").textContent, "Squat 5 x 5 at 80 kg");
});
