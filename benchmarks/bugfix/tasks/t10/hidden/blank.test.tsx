import "../setup.js";
import { test, mock } from "node:test";
import assert from "node:assert/strict";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MembershipForm } from "../../src/MembershipForm.js";

const labels = ["Full name", "Email", "Emergency contact"] as const;
const good = { "Full name": "Ann Lee", Email: "ann@example.org", "Emergency contact": "Bo 555" };

function attempt(overrides: Partial<Record<(typeof labels)[number] | "Notes (optional)", string>>) {
  const onJoin = mock.fn((_: { fullName: string }) => {});
  render(<MembershipForm onJoin={onJoin} />);
  for (const [label, value] of Object.entries({ ...good, ...overrides })) {
    fireEvent.change(screen.getByLabelText(label), { target: { value } });
  }
  fireEvent.click(screen.getByText("Join"));
  const result = {
    joined: onJoin.mock.callCount(),
    alerts: screen.queryAllByRole("alert").length,
    sent: onJoin.mock.calls[0]?.arguments[0],
  };
  cleanup();
  return result;
}

test("turns away a blank value in any required box", () => {
  for (const label of labels) {
    for (const blank of [" ", "     ", " \u00a0 "]) {
      const { joined, alerts } = attempt({ [label]: blank });
      assert.deepEqual([joined, alerts], [0, 1], `${label} ${JSON.stringify(blank)}`);
    }
  }
});

test("turns away a form that is all spaces", () => {
  const { joined, alerts } = attempt({ "Full name": "  ", Email: "  ", "Emergency contact": "  " });
  assert.deepEqual([joined, alerts], [0, 3]);
});

test("lets the optional box stay blank", () => {
  assert.equal(attempt({ "Notes (optional)": "   " }).joined, 1);
  assert.equal(attempt({ "Notes (optional)": "" }).joined, 1);
});

test("accepts real answers with stray spaces around them", () => {
  const { joined, sent } = attempt({ "Full name": "  Ann Lee ", Email: " ann@example.org " });
  assert.equal(joined, 1);
  assert.equal(sent?.fullName.trim(), "Ann Lee");
});
