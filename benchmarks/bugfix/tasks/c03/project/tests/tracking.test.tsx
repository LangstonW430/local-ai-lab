import "./setup.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { TrackingPage } from "../src/TrackingPage.js";

const found = async (code: string) => ({ code, status: "In transit", lastSeen: "Leeds" });

test("needs a number first", () => {
  render(<TrackingPage lookup={found} />);
  assert.equal((screen.getByText("Track") as HTMLButtonElement).disabled, true);
});

test("shows where a parcel is", async () => {
  render(<TrackingPage lookup={found} />);
  fireEvent.change(screen.getByLabelText("Tracking number"), { target: { value: " ab12 " } });
  await act(async () => void fireEvent.click(screen.getByText("Track")));
  assert.ok(screen.getByText("AB12"));
  assert.ok(screen.getByText("Last seen in Leeds"));
});
