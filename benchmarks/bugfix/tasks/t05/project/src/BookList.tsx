import type { Book } from "./types.js";

export function BookList({ books }: { books: Book[] }) {
  return (
    <ul>
      {books.map((book) => (
        <li key={book.id}>
          {book.title} by {book.author} ({book.available ? "on shelf" : "on loan"})
        </li>
      ))}
    </ul>
  );
}
