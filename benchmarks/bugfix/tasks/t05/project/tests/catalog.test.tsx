import "./setup.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { CatalogPage } from "../src/CatalogPage.js";
import type { Catalog } from "../src/types.js";

const emma = { id: "1", title: "Emma", author: "Austen", available: true };
const type = (value: string) =>
  act(async () => void fireEvent.change(screen.getByLabelText("Search the library"), { target: { value } }));

test("lists what the catalogue returns", async () => {
  render(<CatalogPage catalog={{ search: async () => [emma] }} />);
  await type("emm");
  assert.equal(screen.getByRole("listitem").textContent, "Emma by Austen (on shelf)");
});

test("says when nothing matches", async () => {
  render(<CatalogPage catalog={{ search: async () => [] }} />);
  await type("zzz");
  assert.ok(screen.getByText("No matching books"));
});

test("reports an unavailable catalogue", async () => {
  const catalog: Catalog = { search: () => Promise.reject(new Error("down")) };
  render(<CatalogPage catalog={catalog} />);
  await type("emm");
  assert.equal(screen.getByRole("alert").textContent, "Search is unavailable");
});
