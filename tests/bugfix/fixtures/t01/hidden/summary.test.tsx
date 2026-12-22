import "../setup.js";
import test from "node:test";
import assert from "node:assert/strict";
import { render, screen } from "@testing-library/react";
import { GuestList } from "../../src/GuestList.js";
import { formatNames } from "../../src/format.js";

test("two names", () => {
  assert.equal(formatNames(["Ada", "Bo"]), "Ada and Bo");
});

test("four names", () => {
  assert.equal(formatNames(["a", "b", "c", "d"]), "a, b, c and d");
});

test("summary on the page", () => {
  render(<GuestList guests={["Ada", "Bo", "Cy"]} />);
  assert.equal(screen.getByTestId("summary").textContent, "Ada, Bo and Cy");
});
