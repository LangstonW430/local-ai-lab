import type { Catalog, SearchState } from "./types.js";

export class SearchSession {
  private state: SearchState = { query: "", books: [], busy: false, failed: false };
  private listeners = new Set<() => void>();
  private latest = 0;

  constructor(private readonly catalog: Catalog) {}

  getState = (): SearchState => this.state;

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  async setQuery(query: string): Promise<void> {
    const term = query.trim();
    const ticket = ++this.latest;
    if (!term) {
      this.update({ query, books: [], busy: false, failed: false });
      return;
    }
    this.update({ query, busy: true, failed: false });
    try {
      const books = await this.catalog.search(term);
      if (ticket === this.latest) this.update({ books, busy: false });
    } catch {
      if (ticket === this.latest) this.update({ books: [], busy: false, failed: true });
    }
  }

  private update(patch: Partial<SearchState>): void {
    this.state = { ...this.state, ...patch };
    this.listeners.forEach((listener) => listener());
  }
}
