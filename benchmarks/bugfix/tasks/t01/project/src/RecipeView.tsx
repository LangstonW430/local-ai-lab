import { NutritionPanel } from "./NutritionPanel.js";
import type { Recipe } from "./types.js";

export function RecipeView({ recipe }: { recipe: Recipe }) {
  return (
    <article>
      <h2>{recipe.title}</h2>
      <p>Serves {recipe.servings}</p>
      <ul>
        {recipe.ingredients.map((ingredient) => (
          <li key={ingredient.item}>
            {ingredient.amount} {ingredient.item}
          </li>
        ))}
      </ul>
      <ol>
        {recipe.steps.map((step) => (
          <li key={step}>{step}</li>
        ))}
      </ol>
      <NutritionPanel recipe={recipe} />
    </article>
  );
}
