export interface Session {
  id: string;
  title: string;
  capacity: number;
  attendees: string[];
}

export interface SessionRepository {
  get(id: string): Promise<Session | undefined>;
  put(session: Session): Promise<void>;
}

export type BookingOutcome = "booked" | "full" | "already-booked";
export type CancelOutcome = "cancelled" | "not-booked";
