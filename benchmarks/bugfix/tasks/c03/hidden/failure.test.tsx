import "../setup.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { TrackingPage } from "../../src/TrackingPage.js";
import type { Lookup, Parcel } from "../../src/types.js";

const lookup: Lookup = async (code) => {
  if (code.startsWith("X")) throw new Error(`No parcel ${code}`);
  return { code, status: "Delivered", lastSeen: "York" };
};
const button = () => screen.getByText("Track") as HTMLButtonElement;
async function track(value: string) {
  fireEvent.change(screen.getByLabelText("Tracking number"), { target: { value } });
  await act(async () => void fireEvent.click(button()));
}

test("stops waiting when the number is unknown", async () => {
  render(<TrackingPage lookup={lookup} />);
  await track("x1");
  assert.equal(screen.getByRole("alert").textContent, "No parcel X1");
  assert.equal(Boolean(screen.queryByRole("status")), false);
  assert.equal(button().disabled, false);
});

test("lets the reader try another number", async () => {
  render(<TrackingPage lookup={lookup} />);
  await track("x1");
  await track("ok7");
  assert.ok(screen.getByText("OK7"));
  assert.equal(Boolean(screen.queryByRole("alert")), false);
  assert.equal(Boolean(screen.queryByRole("status")), false);
});

test("stops waiting whatever went wrong", async () => {
  render(<TrackingPage lookup={() => Promise.reject("offline")} />);
  await track("a");
  assert.equal(screen.getByRole("alert").textContent, "Something went wrong");
  assert.equal(Boolean(screen.queryByRole("status")), false);
});

test("still waits while the answer is on its way", async () => {
  let finish!: (p: Parcel) => void;
  render(<TrackingPage lookup={() => new Promise((resolve) => (finish = resolve))} />);
  await track("slow");
  assert.ok(screen.getByRole("status"));
  assert.equal(button().disabled, true);
  await act(async () => finish({ code: "SLOW", status: "Held", lastSeen: "Hull" }));
  assert.equal(Boolean(screen.queryByRole("status")), false);
  assert.equal(button().disabled, false);
});
