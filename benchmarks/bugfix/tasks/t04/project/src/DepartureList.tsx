import type { Departure } from "./types.js";

export function DepartureList({ departures }: { departures: Departure[] }) {
  if (departures.length === 0) return <p>No departures</p>;
  return (
    <ul>
      {departures.map((d) => (
        <li key={d.id}>
          {d.line} to {d.destination} in {d.minutes} min
        </li>
      ))}
    </ul>
  );
}
