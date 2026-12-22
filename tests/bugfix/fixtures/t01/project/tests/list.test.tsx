import "./setup.js";
import test from "node:test";
import assert from "node:assert/strict";
import { render, screen } from "@testing-library/react";
import { GuestList } from "../src/GuestList.js";
import { formatNames } from "../src/format.js";

test("empty list", () => {
  assert.equal(formatNames([]), "Nobody yet");
});

test("lists each guest", () => {
  render(<GuestList guests={["Ada", "Bo"]} />);
  assert.equal(screen.getAllByRole("listitem").length, 2);
});
