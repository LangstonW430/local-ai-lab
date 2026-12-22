export interface Donation {
  id: string;
  donor: string;
  amount: number;
  message: string;
}

export type Transport = (path: string) => Promise<string>;
