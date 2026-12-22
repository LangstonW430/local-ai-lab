import type { Action, Item } from "./types.js";

export function packingReducer(items: Item[], action: Action): Item[] {
  switch (action.type) {
    case "add": {
      const id = Math.max(0, ...items.map((i) => i.id)) + 1;
      return [...items, { id, label: action.label, packed: false }];
    }
    case "toggle":
      return items.map((i) => (i.id === action.id ? { ...i, packed: !i.packed } : i));
    case "remove":
      return items.filter((i) => i.id !== action.id);
  }
}
