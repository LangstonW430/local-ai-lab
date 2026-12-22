import { useEffect, useState } from "react";
import { fetchDonations } from "./api.js";
import { formatPounds, largestFirst, totalRaised } from "./summary.js";
import type { Donation, Transport } from "./types.js";

export function CampaignPage({ transport, campaign, goal }: { transport: Transport; campaign: string; goal: number }) {
  const [donations, setDonations] = useState<Donation[]>([]);

  useEffect(() => {
    void fetchDonations(transport, campaign).then(setDonations);
  }, [transport, campaign]);

  const total = totalRaised(donations);
  return (
    <main>
      <h1>{formatPounds(total)} raised</h1>
      <progress max={goal} value={Math.min(total, goal) || 0} />
      <p>{total >= goal ? "Goal reached!" : `${formatPounds(goal - total)} to go`}</p>
      <ol>
        {largestFirst(donations).map((d) => (
          <li key={d.id}>
            {d.donor}: {formatPounds(d.amount)}
          </li>
        ))}
      </ol>
    </main>
  );
}
