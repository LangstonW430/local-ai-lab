import "../setup.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { BookingService } from "../../src/BookingService.js";
import { memoryRepository } from "../../src/memoryRepository.js";
import type { Session, SessionRepository } from "../../src/types.js";

const session = (id: string, capacity: number, attendees: string[] = []): Session =>
  ({ id, title: id, capacity, attendees });
const make = (...rows: Session[]) => new BookingService(memoryRepository(rows));

test("gives the last place to only one person", async () => {
  const service = make(session("spin", 1));
  const results = await Promise.all([service.book("spin", "A"), service.book("spin", "B")]);
  assert.deepEqual(results.sort(), ["booked", "full"]);
  assert.equal((await service.load("spin")).attendees.length, 1);
});

test("records everybody who was told they are in", async () => {
  const service = make(session("row", 5));
  const names = ["a", "b", "c", "d", "e", "f", "g", "h"];
  const results = await Promise.all(names.map((n) => service.book("row", n)));
  const accepted = names.filter((_, i) => results[i] === "booked");
  assert.equal(accepted.length, 5);
  assert.deepEqual((await service.load("row")).attendees.sort(), accepted);
});

test("handles a double click and a swap arriving together", async () => {
  const service = make(session("box", 3, ["old"]));
  const results = await Promise.all([
    service.book("box", "Ana"),
    service.book("box", "Ana"),
    service.cancel("box", "old"),
    service.book("box", "Bo"),
  ]);
  assert.deepEqual(results, ["booked", "already-booked", "cancelled", "booked"]);
  assert.deepEqual((await service.load("box")).attendees, ["Ana", "Bo"]);
});

test("keeps working after a failed save", async () => {
  const inner = memoryRepository([session("hiit", 1)]);
  let broken = true;
  const repository: SessionRepository = {
    get: (id) => inner.get(id),
    async put(row) {
      if (broken) {
        broken = false;
        throw new Error("disk");
      }
      await inner.put(row);
    },
  };
  const service = new BookingService(repository);
  const first = service.book("hiit", "A");
  const second = service.book("hiit", "B");
  await assert.rejects(first, /disk/);
  assert.equal(await second, "booked");
});

test("does not make one class wait for another", async () => {
  const inner = memoryRepository([session("slow", 2), session("quick", 2)]);
  let open!: () => void;
  const gate = new Promise<void>((resolve) => (open = resolve));
  const service = new BookingService({
    get: async (id) => {
      if (id === "slow") await gate;
      return inner.get(id);
    },
    put: (row) => inner.put(row),
  });
  const slow = service.book("slow", "A");
  assert.equal(await service.book("quick", "B"), "booked");
  open();
  assert.equal(await slow, "booked");
});
