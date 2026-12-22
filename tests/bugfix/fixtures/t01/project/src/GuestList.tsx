import { formatNames } from "./format.js";

export function GuestList({ guests }: { guests: string[] }) {
  return (
    <section>
      <p data-testid="summary">{formatNames(guests)}</p>
      <ul>
        {guests.map((guest) => (
          <li key={guest}>{guest}</li>
        ))}
      </ul>
    </section>
  );
}
