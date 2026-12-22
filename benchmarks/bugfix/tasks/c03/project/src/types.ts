export interface Parcel {
  code: string;
  status: string;
  lastSeen: string;
}

export type Lookup = (code: string) => Promise<Parcel>;
