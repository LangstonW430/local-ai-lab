import "./setup.js";
import { test, mock } from "node:test";
import assert from "node:assert/strict";
import { fireEvent, render, screen } from "@testing-library/react";
import { MembershipForm } from "../src/MembershipForm.js";

const fill = (label: string, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });

test("asks for the required details", () => {
  const onJoin = mock.fn();
  render(<MembershipForm onJoin={onJoin} />);
  fireEvent.click(screen.getByText("Join"));
  assert.equal(screen.getAllByRole("alert").length, 3);
  assert.equal(onJoin.mock.callCount(), 0);
});

test("accepts a complete application", () => {
  const onJoin = mock.fn();
  render(<MembershipForm onJoin={onJoin} />);
  fill("Full name", "Rosa Diaz");
  fill("Email", "rosa@example.org");
  fill("Emergency contact", "Jo 555 0100");
  fireEvent.click(screen.getByText("Join"));
  assert.ok(screen.getByText("Welcome to the climbing club!"));
  assert.equal(onJoin.mock.callCount(), 1);
});

test("checks the email address", () => {
  render(<MembershipForm onJoin={() => {}} />);
  fill("Email", "rosa");
  fireEvent.click(screen.getByText("Join"));
  assert.ok(screen.getByText("Enter a valid email"));
});
