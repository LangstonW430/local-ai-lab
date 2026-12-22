import { useState, type FormEvent } from "react";
import type { BookingService } from "./BookingService.js";
import type { BookingOutcome } from "./types.js";

const messages: Record<BookingOutcome, string> = {
  booked: "You're in!",
  full: "Sorry, this class is full",
  "already-booked": "You already have a place",
};

export function BookingForm({ service, sessionId }: { service: BookingService; sessionId: string }) {
  const [name, setName] = useState("");
  const [message, setMessage] = useState("");

  async function submit(event: FormEvent) {
    event.preventDefault();
    const outcome = await service.book(sessionId, name.trim());
    setMessage(messages[outcome]);
  }

  return (
    <form onSubmit={submit}>
      <input aria-label="Your name" value={name} onChange={(e) => setName(e.target.value)} />
      <button disabled={!name.trim()}>Book a place</button>
      <p role="status">{message}</p>
    </form>
  );
}
