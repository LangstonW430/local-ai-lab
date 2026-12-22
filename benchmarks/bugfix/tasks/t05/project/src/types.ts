export interface Book {
  id: string;
  title: string;
  author: string;
  available: boolean;
}

export interface Catalog {
  search(query: string): Promise<Book[]>;
}

export interface SearchState {
  query: string;
  books: Book[];
  busy: boolean;
  failed: boolean;
}
