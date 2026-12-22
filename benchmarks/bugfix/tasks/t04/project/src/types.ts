export type Direction = "inbound" | "outbound";

export interface Departure {
  id: string;
  line: string;
  destination: string;
  minutes: number;
}

export interface TransitApi {
  departures(stopId: string, direction: Direction): Promise<Departure[]>;
}

export interface Stop {
  id: string;
  name: string;
}
