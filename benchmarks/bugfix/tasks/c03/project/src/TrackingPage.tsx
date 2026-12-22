import { useState, type FormEvent } from "react";
import { ParcelCard } from "./ParcelCard.js";
import type { Lookup } from "./types.js";
import { useTracking } from "./useTracking.js";

export function TrackingPage({ lookup }: { lookup: Lookup }) {
  const [code, setCode] = useState("");
  const { parcel, error, loading, track } = useTracking(lookup);

  function submit(event: FormEvent) {
    event.preventDefault();
    void track(code.trim().toUpperCase());
  }

  return (
    <main>
      <form onSubmit={submit}>
        <input aria-label="Tracking number" value={code} onChange={(e) => setCode(e.target.value)} />
        <button disabled={loading || !code.trim()}>Track</button>
      </form>
      {loading && <p role="status">Looking up your parcel</p>}
      {error && <p role="alert">{error}</p>}
      {parcel && <ParcelCard parcel={parcel} />}
    </main>
  );
}
