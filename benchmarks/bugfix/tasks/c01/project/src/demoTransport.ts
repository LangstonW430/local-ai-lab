import type { Transport } from "./types.js";

export const demoTransport: Transport = async () =>
  `{
    "donations": [
      { "id": "d1", "donor": "Priya", "amount": "40.00", "message": "Good luck!" },
      { "id": "d2", "donor": "Marek", "amount": "15.50", "message": "" }
    ]
  }`;
