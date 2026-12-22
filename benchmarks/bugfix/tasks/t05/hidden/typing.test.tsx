import "../setup.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { CatalogPage } from "../../src/CatalogPage.js";
import type { Book, Catalog } from "../../src/types.js";

function fake() {
  const pending: { query: string; done: () => Promise<void>; fail: () => Promise<void> }[] = [];
  const catalog: Catalog = {
    search(query) {
      return new Promise<Book[]>((resolve, reject) => {
        const book = { id: query, title: `About ${query}`, author: "A", available: false };
        pending.push({
          query,
          done: () => act(async () => resolve([book])),
          fail: () => act(async () => reject(new Error("x"))),
        });
      });
    },
  };
  const latest = (query: string) => pending.filter((p) => p.query === query).at(-1)!;
  return { catalog, latest };
}
const type = (value: string) =>
  act(async () => void fireEvent.change(screen.getByLabelText("Search the library"), { target: { value } }));
const titles = () => screen.queryAllByRole("listitem").map((li) => li.textContent?.split(" by ")[0]);

test("keeps the answer for what is in the box when replies arrive out of order", async () => {
  const { catalog, latest } = fake();
  render(<CatalogPage catalog={catalog} />);
  await type("du");
  await type("dune");
  await latest("dune").done();
  await latest("du").done();
  assert.deepEqual(titles(), ["About dune"]);
  assert.equal(Boolean(screen.queryByText("Searching")), false);
});

test("copes with deleting letters", async () => {
  const { catalog, latest } = fake();
  render(<CatalogPage catalog={catalog} />);
  await type("persuasion");
  await type("pe");
  await latest("pe").done();
  await latest("persuasion").done();
  assert.deepEqual(titles(), ["About pe"]);
});

test("stays empty once the box is cleared", async () => {
  const { catalog, latest } = fake();
  render(<CatalogPage catalog={catalog} />);
  await type("ulys");
  await type("");
  await latest("ulys").done();
  assert.deepEqual(titles(), []);
  assert.equal(Boolean(screen.queryByText("Searching")), false);
});

test("is not spoiled by a late failure", async () => {
  const { catalog, latest } = fake();
  render(<CatalogPage catalog={catalog} />);
  await type("ma");
  await type("mary");
  await latest("mary").done();
  await latest("ma").fail();
  assert.deepEqual(titles(), ["About mary"]);
  assert.equal(Boolean(screen.queryByRole("alert")), false);
});

test("still shows results for replies that arrive in order", async () => {
  const { catalog, latest } = fake();
  render(<CatalogPage catalog={catalog} />);
  await type("ja");
  await latest("ja").done();
  await type("jane");
  await latest("jane").done();
  assert.deepEqual(titles(), ["About jane"]);
});
