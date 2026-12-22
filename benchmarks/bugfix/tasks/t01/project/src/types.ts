export interface Ingredient {
  item: string;
  amount: string;
}

export interface Nutrition {
  calories: number;
  proteinGrams: number;
}

export interface Recipe {
  id: string;
  title: string;
  servings: number;
  ingredients: Ingredient[];
  steps: string[];
  nutrition?: Nutrition;
}
