import "./setup.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { fireEvent, render, screen } from "@testing-library/react";
import { RecipeBox } from "../src/RecipeBox.js";
import { starterRecipes } from "../src/data.js";

test("asks the reader to pick a recipe", () => {
  render(<RecipeBox recipes={starterRecipes} />);
  assert.ok(screen.getByText("Pick a recipe"));
});

test("opens a recipe with its details", () => {
  render(<RecipeBox recipes={starterRecipes} />);
  fireEvent.click(screen.getByText("Buttermilk pancakes"));
  assert.ok(screen.getByText("Serves 4"));
  assert.ok(screen.getByText("310 kcal per serving"));
});
