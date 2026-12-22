import "../setup.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { fireEvent, render, screen } from "@testing-library/react";
import { RecipeBox } from "../../src/RecipeBox.js";
import { starterRecipes } from "../../src/data.js";
import type { Recipe } from "../../src/types.js";

const plain: Recipe = {
  id: "x1",
  title: "Toast",
  servings: 1,
  ingredients: [{ item: "bread", amount: "2 slices" }],
  steps: ["Toast the bread"],
};

test("shows a saved recipe that has only the basics", () => {
  render(<RecipeBox recipes={starterRecipes} />);
  fireEvent.click(screen.getByText("Gran's lentil soup"));
  assert.ok(screen.getByText("Serves 6"));
  assert.ok(screen.getByText("Simmer for half an hour"));
});

test("shows a newly added recipe without inventing numbers", () => {
  const { container } = render(<RecipeBox recipes={[plain]} />);
  fireEvent.click(screen.getByText("Toast", { selector: "button" }));
  assert.ok(screen.getByText("Toast the bread"));
  assert.doesNotMatch(container.textContent ?? "", /kcal per|g protein|undefined|NaN|null/);
});

test("can move between recipes with and without nutrition", () => {
  render(<RecipeBox recipes={[...starterRecipes, plain]} />);
  fireEvent.click(screen.getByText("Buttermilk pancakes", { selector: "button" }));
  fireEvent.click(screen.getByText("Toast", { selector: "button" }));
  assert.ok(screen.getByText("Toast the bread"));
  fireEvent.click(screen.getByText("Buttermilk pancakes", { selector: "button" }));
  assert.ok(screen.getByText("310 kcal per serving"));
  assert.ok(screen.getByText("9 g protein"));
});

test("still shows zero values that were entered", () => {
  const water: Recipe = { ...plain, id: "w", title: "Iced water", nutrition: { calories: 0, proteinGrams: 0 } };
  render(<RecipeBox recipes={[water]} />);
  fireEvent.click(screen.getByText("Iced water", { selector: "button" }));
  assert.ok(screen.getByText("0 kcal per serving"));
});
