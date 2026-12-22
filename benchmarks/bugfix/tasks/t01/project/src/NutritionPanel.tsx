import type { Recipe } from "./types.js";

export function NutritionPanel({ recipe }: { recipe: Recipe }) {
  const facts = recipe.nutrition!;
  return (
    <aside aria-label="Nutrition">
      <p>{facts.calories} kcal per serving</p>
      <p>{facts.proteinGrams} g protein</p>
    </aside>
  );
}
