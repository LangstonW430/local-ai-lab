import { BookList } from "./BookList.js";
import type { Catalog } from "./types.js";
import { useSearchSession } from "./useSearchSession.js";

export function CatalogPage({ catalog }: { catalog: Catalog }) {
  const { state, setQuery } = useSearchSession(catalog);
  const empty = !state.busy && !state.failed && state.query.trim() !== "" && state.books.length === 0;
  return (
    <main>
      <input aria-label="Search the library" value={state.query} onChange={(e) => setQuery(e.target.value)} />
      {state.busy && <p>Searching</p>}
      {state.failed && <p role="alert">Search is unavailable</p>}
      {empty && <p>No matching books</p>}
      <BookList books={state.books} />
    </main>
  );
}
