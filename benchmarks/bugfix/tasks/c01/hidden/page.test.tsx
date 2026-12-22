import "../setup.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { act, render, screen } from "@testing-library/react";
import { CampaignPage } from "../../src/CampaignPage.js";
import { demoTransport } from "../../src/demoTransport.js";
import type { Transport } from "../../src/types.js";

const server = (...amounts: string[]): Transport => async () =>
  JSON.stringify({ donations: amounts.map((amount, i) => ({ id: `${i}`, donor: `p${i}`, amount, message: "" })) });

async function mount(transport: Transport, goal: number) {
  let view!: ReturnType<typeof render>;
  await act(async () => void (view = render(<CampaignPage transport={transport} campaign="roof" goal={goal} />)));
  const rows = () => screen.queryAllByRole("listitem").map((li) => li.textContent);
  return { rows, heading: screen.getByRole("heading").textContent, view };
}

test("adds up the gifts from the server", async () => {
  const { heading, view } = await mount(demoTransport, 100);
  assert.equal(heading, "£55.50 raised");
  assert.ok(screen.getByText("£44.50 to go"));
  assert.equal(view.container.querySelector("progress")!.getAttribute("value"), "55.5");
});

test("puts the biggest gift first", async () => {
  const { rows } = await mount(server("9.00", "100.00", "25.00"), 500);
  assert.deepEqual(rows(), ["p1: £100.00", "p2: £25.00", "p0: £9.00"]);
});

test("announces when the goal is met", async () => {
  const { heading } = await mount(server("600.00", "400.25", "0.75"), 1000);
  assert.equal(heading, "£1,001.00 raised");
  assert.ok(screen.getByText("Goal reached!"));
});

test("copes with no gifts yet", async () => {
  const { heading, rows } = await mount(server(), 50);
  assert.equal(heading, "£0.00 raised");
  assert.deepEqual(rows(), []);
});
