import { useState } from "react";
import { DepartureList } from "./DepartureList.js";
import { DirectionToggle } from "./DirectionToggle.js";
import type { Direction, Stop, TransitApi } from "./types.js";
import { useDepartures } from "./useDepartures.js";

export function Board({ api, stops }: { api: TransitApi; stops: Stop[] }) {
  const [stopId, setStopId] = useState(stops[0]!.id);
  const [direction, setDirection] = useState<Direction>("inbound");
  const departures = useDepartures(api, stopId, direction);

  return (
    <main>
      <select aria-label="Stop" value={stopId} onChange={(e) => setStopId(e.target.value)}>
        {stops.map((s) => (
          <option key={s.id} value={s.id}>
            {s.name}
          </option>
        ))}
      </select>
      <DirectionToggle value={direction} onChange={setDirection} />
      {departures ? <DepartureList departures={departures} /> : <p>Loading</p>}
    </main>
  );
}
