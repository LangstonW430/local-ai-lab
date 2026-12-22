import { useState } from "react";
import { RecipeView } from "./RecipeView.js";
import type { Recipe } from "./types.js";

export function RecipeBox({ recipes }: { recipes: Recipe[] }) {
  const [openId, setOpenId] = useState<string | null>(null);
  const open = recipes.find((r) => r.id === openId);
  return (
    <main>
      <nav>
        {recipes.map((r) => (
          <button key={r.id} onClick={() => setOpenId(r.id)}>
            {r.title}
          </button>
        ))}
      </nav>
      {open ? <RecipeView recipe={open} /> : <p>Pick a recipe</p>}
    </main>
  );
}
