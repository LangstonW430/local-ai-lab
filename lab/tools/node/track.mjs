// What test files get when they import "node:test" (guard.mjs redirects them here; src/
// cannot reach this file).
//
// node:test decides that a test passed with timers, abort signals and events that live in
// the same JavaScript realm as the code under test. This is a second opinion that uses
// none of them: it watches each test and hook body itself. A pass only counts if the body
// really ran to its end, which a failed or skipped-over assertion never lets it do.
import * as runner from "node:test";

const apply = Reflect.apply;
const { defineProperty } = Object;

let open = 0; // bodies that started and have not completed successfully
let completed = 0; // test bodies that completed successfully
let overlapped = false; // a body started while another was still running

function watch(body, isTest) {
  if (typeof body !== "function") return body;
  const start = () => {
    if (open > 0) overlapped = true; // bodies run one at a time unless something is wrong
    open++;
    let settled = false;
    return () => {
      if (settled) return;
      settled = true;
      open--;
      if (isTest) completed++;
    };
  };
  // node:test tells the two styles apart by the number of parameters, so keep it.
  const watched = body.length >= 2
    ? function (context, done) {
      const settle = start();
      return apply(body, this, [context, (error) => {
        if (!error) settle();
        done(error);
      }]);
    }
    : async function (context) {
      const settle = start();
      const value = await apply(body, this, [context]);
      settle();
      return value;
    };
  defineProperty(watched, "name", { value: body.name, configurable: true });
  return watched;
}

function watching(register, isTest) {
  return (...args) => register(...args.map((arg) => watch(arg, isTest)));
}

export const test = watching(runner.test, true);
for (const variant of ["skip", "todo", "only"]) test[variant] = watching(runner.test[variant], true);
export default test;
export const it = test;
export const { describe, suite, mock, run, snapshot, assert } = runner;
export const before = watching(runner.before, false);
export const after = watching(runner.after, false);
export const beforeEach = watching(runner.beforeEach, false);
export const afterEach = watching(runner.afterEach, false);
Object.assign(test, { test, it, describe, suite, mock, before, after, beforeEach, afterEach });

// Lower node:test's totals to what was seen to happen. True if anything had to change.
export function audit(counts) {
  const early = counts.passed - completed;
  const abnormal = early > 0 || overlapped || (open > 0 && counts.failed === 0);
  if (!abnormal) return false;
  if (early > 0) counts.passed = completed;
  counts.failed += early > 0 ? early : 1;
  return true;
}
