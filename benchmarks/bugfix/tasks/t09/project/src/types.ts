export interface Product {
  sku: string;
  name: string;
  quantity: number;
  price: number;
}

export type SortKey = "name" | "quantity" | "price";

export interface SortSpec {
  key: SortKey;
  ascending: boolean;
}
