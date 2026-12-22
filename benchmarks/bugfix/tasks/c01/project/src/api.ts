import type { Donation, Transport } from "./types.js";

export async function fetchDonations(transport: Transport, campaign: string): Promise<Donation[]> {
  const body = await transport(`/campaigns/${encodeURIComponent(campaign)}/donations`);
  const payload = JSON.parse(body) as { donations: Donation[] };
  return payload.donations;
}
