import "./setup.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { BookingService } from "../src/BookingService.js";
import { memoryRepository } from "../src/memoryRepository.js";

const make = () => new BookingService(memoryRepository([{ id: "yoga", title: "Yoga", capacity: 2, attendees: [] }]));

test("books a free place", async () => {
  const service = make();
  assert.equal(await service.book("yoga", "Sam"), "booked");
  assert.deepEqual((await service.load("yoga")).attendees, ["Sam"]);
});

test("refuses when the class is full", async () => {
  const service = make();
  await service.book("yoga", "Sam");
  await service.book("yoga", "Kai");
  assert.equal(await service.book("yoga", "Lee"), "full");
});

test("frees a place on cancellation", async () => {
  const service = make();
  await service.book("yoga", "Sam");
  assert.equal(await service.cancel("yoga", "Sam"), "cancelled");
  assert.equal(await service.cancel("yoga", "Sam"), "not-booked");
});
