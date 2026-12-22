export interface Item {
  id: number;
  label: string;
  packed: boolean;
}

export type Action =
  | { type: "add"; label: string }
  | { type: "toggle"; id: number }
  | { type: "remove"; id: number };
