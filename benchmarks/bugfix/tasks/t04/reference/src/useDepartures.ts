import { useEffect, useState } from "react";
import type { Departure, Direction, TransitApi } from "./types.js";

export function useDepartures(api: TransitApi, stopId: string, direction: Direction) {
  const [departures, setDepartures] = useState<Departure[] | null>(null);

  useEffect(() => {
    let active = true;
    setDepartures(null);
    api.departures(stopId, direction).then((list) => {
      if (active) setDepartures([...list].sort((a, b) => a.minutes - b.minutes));
    });
    return () => {
      active = false;
    };
  }, [api, stopId, direction]);

  return departures;
}
