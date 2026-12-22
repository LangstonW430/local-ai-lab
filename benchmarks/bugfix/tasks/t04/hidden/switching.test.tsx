import "../setup.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { Board } from "../../src/Board.js";
import type { Direction, TransitApi } from "../../src/types.js";

const stops = [
  { id: "elm", name: "Elm Street" },
  { id: "oak", name: "Oak Park" },
];

function fake() {
  let calls = 0;
  const api: TransitApi = {
    async departures(stopId: string, direction: Direction) {
      if (++calls > 40) return new Promise(() => {});
      return [{ id: `${stopId}-${direction}`, line: "7", destination: `${stopId}/${direction}`, minutes: 5 }];
    },
  };
  return { api, calls: () => calls };
}
const shown = () => screen.queryAllByRole("listitem").map((li) => li.textContent).join("|");
const click = (name: string) => act(async () => void fireEvent.click(screen.getByText(name)));
const pick = (id: string) =>
  act(async () => void fireEvent.change(screen.getByLabelText("Stop"), { target: { value: id } }));
const mount = async (api: TransitApi) => act(async () => void render(<Board api={api} stops={stops} />));

test("changes the list when the direction changes", async () => {
  await mount(fake().api);
  await click("From city");
  assert.equal(shown(), "7 to elm/outbound in 5 min");
});

test("changes back again", async () => {
  await mount(fake().api);
  await click("From city");
  await click("To city");
  await click("From city");
  assert.equal(shown(), "7 to elm/outbound in 5 min");
});

test("keeps the chosen direction across stops", async () => {
  await mount(fake().api);
  await pick("oak");
  await click("From city");
  assert.equal(shown(), "7 to oak/outbound in 5 min");
  await pick("elm");
  assert.equal(shown(), "7 to elm/outbound in 5 min");
});

test("asks the server only when a choice changes", async () => {
  const { api, calls } = fake();
  await mount(api);
  await click("From city");
  await click("From city");
  await pick("oak");
  assert.ok(calls() <= 3, `made ${calls()} requests`);
  assert.equal(shown(), "7 to oak/outbound in 5 min");
});
