// Loaded with --import (and again as the --test-reporter) in every process that runs
// task code. It runs before any task or model code.
//
// 1. Restricts what files under src/ may import.
// 2. Disables the obvious network APIs. Node 24 has no network permission, so this is
//    defence in depth, NOT a security boundary.
// 3. Reports test counts on a line tagged with a nonce that task code cannot read.
import { registerHooks, syncBuiltinESMExports } from "node:module";
import { writeSync } from "node:fs";
import { pathToFileURL } from "node:url";
import net from "node:net";
import dns from "node:dns";
import dgram from "node:dgram";

const NONCE = process.env.LAB_NONCE;
const ALLOWED = new Set(JSON.parse(process.env.LAB_SRC_IMPORTS || "[]"));
delete process.env.LAB_NONCE;
delete process.env.LAB_SRC_IMPORTS;
const stringify = JSON.stringify;
const SRC = pathToFileURL(process.cwd()).href.toLowerCase() + "/src/";

registerHooks({
  resolve(specifier, context, nextResolve) {
    const parent = (context.parentURL || "").toLowerCase();
    if (!parent.startsWith(SRC) && !parent.startsWith("data:")) return nextResolve(specifier, context);
    const relative = specifier.startsWith("./") || specifier.startsWith("../");
    if (!relative && !ALLOWED.has(specifier)) throw new Error("import not allowed from src/: " + specifier);
    const result = nextResolve(specifier, context);
    if (relative && !result.url.toLowerCase().startsWith(SRC)) {
      throw new Error("import leaves src/: " + specifier);
    }
    return result;
  },
});

function blocked() {
  throw new Error("network access is disabled in task tests");
}
function lock(object, name) {
  Object.defineProperty(object, name, { value: blocked, writable: false, configurable: false });
}
lock(net.Socket.prototype, "connect");
lock(net.Server.prototype, "listen");
for (const name of ["lookup", "resolve", "resolve4", "resolve6"]) {
  lock(dns, name);
  lock(dns.promises, name);
}
lock(dgram, "createSocket");
for (const name of ["fetch", "WebSocket", "EventSource"]) lock(globalThis, name);
syncBuiltinESMExports();

let reporting = false;

export default async function* reporter(source) {
  if (reporting) return;
  reporting = true;
  let counts = null;
  for await (const event of source) {
    const data = event.data;
    if (event.type === "test:summary") {
      counts = data.counts;
    } else if (event.type === "test:pass" || event.type === "test:fail") {
      if (data.details?.type === "suite" && event.type === "test:pass") continue;
      const mark = data.skip ? "SKIP" : data.todo ? "TODO" : event.type === "test:pass" ? "PASS" : "FAIL";
      let line = mark + " " + data.name + "\n";
      const error = data.details?.error;
      if (error) {
        const cause = error.cause ?? error;
        const text = String(cause?.stack ?? cause?.message ?? cause);
        line += "    " + text.slice(0, 1500).split("\n").join("\n    ") + "\n";
      }
      writeSync(1, line);
    }
  }
  if (counts) {
    const body = stringify({
      tests: counts.tests, passed: counts.passed, failed: counts.failed,
      skipped: counts.skipped, todo: counts.todo, cancelled: counts.cancelled,
    });
    writeSync(1, "\n@@" + NONCE + " " + body + "\n");
  }
  yield "";
}
