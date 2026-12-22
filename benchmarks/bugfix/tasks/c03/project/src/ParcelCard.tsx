import type { Parcel } from "./types.js";

export function ParcelCard({ parcel }: { parcel: Parcel }) {
  return (
    <article>
      <h2>{parcel.code}</h2>
      <p>{parcel.status}</p>
      <p>Last seen in {parcel.lastSeen}</p>
    </article>
  );
}
