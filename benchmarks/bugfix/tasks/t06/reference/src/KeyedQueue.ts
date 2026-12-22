export class KeyedQueue {
  private tails = new Map<string, Promise<void>>();

  async run<T>(key: string, task: () => Promise<T>): Promise<T> {
    const previous = this.tails.get(key) ?? Promise.resolve();
    let release!: () => void;
    this.tails.set(key, new Promise<void>((resolve) => (release = resolve)));
    await previous;
    try {
      return await task();
    } finally {
      release();
    }
  }
}
