import { useState } from "react";
import type { Lookup, Parcel } from "./types.js";

export function useTracking(lookup: Lookup) {
  const [parcel, setParcel] = useState<Parcel | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function track(code: string) {
    setLoading(true);
    setError("");
    setParcel(null);
    try {
      setParcel(await lookup(code));
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "Something went wrong");
    } finally {
      setLoading(false);
    }
  }

  return { parcel, error, loading, track };
}
