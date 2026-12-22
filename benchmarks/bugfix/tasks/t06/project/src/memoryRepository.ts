import type { Session, SessionRepository } from "./types.js";

const pause = () => new Promise<void>((resolve) => setImmediate(resolve));

export function memoryRepository(seed: Session[]): SessionRepository {
  const rows = new Map(seed.map((s) => [s.id, structuredClone(s)]));
  return {
    async get(id) {
      await pause();
      const row = rows.get(id);
      return row && structuredClone(row);
    },
    async put(session) {
      await pause();
      rows.set(session.id, structuredClone(session));
    },
  };
}
