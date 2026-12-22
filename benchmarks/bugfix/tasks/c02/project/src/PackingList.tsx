import { useReducer } from "react";
import { AddItem } from "./AddItem.js";
import { packingReducer } from "./packingReducer.js";
import type { Item } from "./types.js";

export function PackingList({ initialItems }: { initialItems: Item[] }) {
  const [items, dispatch] = useReducer(packingReducer, initialItems);
  const left = items.filter((i) => !i.packed).length;

  return (
    <section>
      <h2>{left} left to pack</h2>
      <ul>
        {items.map((item) => (
          <li key={item.id}>
            <label>
              <input type="checkbox" checked={item.packed} onChange={() => dispatch({ type: "toggle", id: item.id })} />
              {item.label}
            </label>
            <button aria-label={`Remove ${item.label}`} onClick={() => dispatch({ type: "remove", id: item.id })}>
              x
            </button>
          </li>
        ))}
      </ul>
      <AddItem onAdd={(label) => dispatch({ type: "add", label })} />
    </section>
  );
}
