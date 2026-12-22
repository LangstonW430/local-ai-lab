import { useState } from "react";
import { Pager } from "./Pager.js";
import { paginate } from "./paginate.js";

export interface Film {
  id: number;
  title: string;
  year: number;
}

export function Watchlist({ films, pageSize = 5 }: { films: Film[]; pageSize?: number }) {
  const [wanted, setWanted] = useState(1);
  const page = paginate(films, wanted, pageSize);
  return (
    <section>
      <h2>To watch ({films.length})</h2>
      <ul>
        {page.items.map((film) => (
          <li key={film.id}>
            {film.title} ({film.year})
          </li>
        ))}
      </ul>
      <Pager number={page.number} total={page.total} onGo={setWanted} />
    </section>
  );
}
