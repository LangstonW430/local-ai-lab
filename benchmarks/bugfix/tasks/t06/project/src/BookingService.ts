import { KeyedQueue } from "./KeyedQueue.js";
import type { BookingOutcome, CancelOutcome, Session, SessionRepository } from "./types.js";

export class BookingService {
  private readonly queue = new KeyedQueue();

  constructor(private readonly repository: SessionRepository) {}

  book(sessionId: string, member: string): Promise<BookingOutcome> {
    return this.queue.run(sessionId, async () => {
      const session = await this.load(sessionId);
      if (session.attendees.includes(member)) return "already-booked";
      if (session.attendees.length >= session.capacity) return "full";
      await this.repository.put({ ...session, attendees: [...session.attendees, member] });
      return "booked";
    });
  }

  cancel(sessionId: string, member: string): Promise<CancelOutcome> {
    return this.queue.run(sessionId, async () => {
      const session = await this.load(sessionId);
      if (!session.attendees.includes(member)) return "not-booked";
      await this.repository.put({ ...session, attendees: session.attendees.filter((a) => a !== member) });
      return "cancelled";
    });
  }

  async load(sessionId: string): Promise<Session> {
    const session = await this.repository.get(sessionId);
    if (!session) throw new Error(`Unknown session ${sessionId}`);
    return session;
  }
}
