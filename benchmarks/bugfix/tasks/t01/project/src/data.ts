import type { Recipe } from "./types.js";

export const starterRecipes: Recipe[] = [
  {
    id: "pancakes",
    title: "Buttermilk pancakes",
    servings: 4,
    ingredients: [
      { item: "flour", amount: "2 cups" },
      { item: "buttermilk", amount: "2 cups" },
    ],
    steps: ["Whisk everything", "Cook on a hot griddle"],
    nutrition: { calories: 310, proteinGrams: 9 },
  },
  {
    id: "lentil-soup",
    title: "Gran's lentil soup",
    servings: 6,
    ingredients: [{ item: "red lentils", amount: "300 g" }],
    steps: ["Simmer for half an hour"],
  },
];
