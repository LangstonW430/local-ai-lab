// Loaded with --import (and again as the --test-reporter) in every process that runs
// task code. It runs before any task or model code.
//
// Model code shares one JavaScript realm with the test harness, so it is contained by
// taking things away rather than by looking for bad code:
//
// 1. src/ may only import React and other files in src/.
// 2. The global `process` is replaced with a stub that can do nothing. Without it there
//    is no getBuiltinModule, so no way to any Node builtin.
// 3. The prototypes of the language built-ins and of Node's platform globals are locked,
//    so nothing can be trapped to hand internal objects (the real process among them) to
//    model code, or to change when node:test thinks a test is over.
// 4. XMLHttpRequest and the network APIs are disabled.
// 5. A pass only counts if the test body was seen to finish (track.mjs).
// 6. Test counts are reported on a line tagged with a nonce task code cannot read.
//
// Underneath, sandbox.py runs the process with --permission at low integrity, which holds
// even if something here is got round.
import { registerHooks, syncBuiltinESMExports } from "node:module";
import { writeSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { EventEmitter } from "node:events";
import Stream from "node:stream";
import net from "node:net";
import dns from "node:dns";
import dgram from "node:dgram";
import { audit } from "./track.mjs";

// The reporter import evaluates this module once; capture what is needed before locking.
const realProcess = process;
const realEnv = realProcess.env;
const { defineProperty, getOwnPropertyDescriptor, getPrototypeOf, preventExtensions, freeze } = Object;
const ownKeys = Reflect.ownKeys;
const toNumber = Number;
const isCount = Number.isSafeInteger;

const NONCE = realEnv.LAB_NONCE;
const ALLOWED = new Set(JSON.parse(realEnv.LAB_SRC_IMPORTS || "[]"));
delete realEnv.LAB_NONCE;
delete realEnv.LAB_SRC_IMPORTS;
const ROOT = pathToFileURL(realProcess.cwd()).href.toLowerCase();
const SRC = ROOT + "/src/";
const TESTS = ROOT + "/tests/";
const TRACKED_TEST = new URL("./track.mjs", import.meta.url).href;
const XHR_IMPL = "/jsdom/lib/jsdom/living/xhr/xmlhttprequest-impl.js";

// Test files are the lab's own code and may use the real process (date tests set
// process.env.TZ at run time). Everything else sees the stub.
const DECLARES_PROCESS = /\b(?:const|let|var|function|class)\s+process\b|\bimport\b[^;'"]*\bprocess\b[^;'"]*\bfrom\b/;

registerHooks({
  resolve(specifier, context, nextResolve) {
    const parent = (context.parentURL || "").toLowerCase();
    if (specifier === "node:test" && parent.startsWith(TESTS)) return { url: TRACKED_TEST, shortCircuit: true };
    if (!parent.startsWith(SRC) && !parent.startsWith("data:")) return nextResolve(specifier, context);
    const relative = specifier.startsWith("./") || specifier.startsWith("../");
    if (!relative && !ALLOWED.has(specifier)) throw new Error("import not allowed from src/: " + specifier);
    const result = nextResolve(specifier, context);
    if (relative && !result.url.toLowerCase().startsWith(SRC)) {
      throw new Error("import leaves src/: " + specifier);
    }
    return result;
  },
  load(url, context, nextLoad) {
    const result = nextLoad(url, context);
    const where = url.toLowerCase();
    let extra = "";
    if (where.startsWith(TESTS) && result.format === "module") {
      if (!DECLARES_PROCESS.test(String(result.source))) extra = '\n;import process from "node:process";\n';
    } else if (where.endsWith(XHR_IMPL)) {
      // jsdom's XMLHttpRequest reads file: URLs and reaches the network.
      extra = '\n;exports.implementation.prototype.open = exports.implementation.prototype.send = '
        + 'function () { throw new Error("XMLHttpRequest is disabled in task tests"); };\n';
    }
    return extra ? { ...result, source: String(result.source) + extra } : result;
  },
});

// ---------------------------------------------------------------- network

function blocked() {
  throw new Error("network access is disabled in task tests");
}
function lock(object, name) {
  defineProperty(object, name, { value: blocked, writable: false, configurable: false });
}
lock(net.Socket.prototype, "connect");
lock(net.Server.prototype, "listen");
for (const object of [dns, dns.promises, dns.Resolver.prototype, dns.promises.Resolver.prototype]) {
  for (const name of Object.getOwnPropertyNames(object)) {
    if (/^(lookup|resolve|reverse)/.test(name)) lock(object, name);
  }
}
lock(dgram, "createSocket");
// console._stdout leads to the native handle class, which can open named pipes by itself.
for (const stream of [realProcess.stdout, realProcess.stderr]) {
  const handle = stream._handle && getPrototypeOf(stream._handle);
  for (const name of ["connect", "connect6", "listen", "bind", "bind6", "open"]) {
    if (handle && getOwnPropertyDescriptor(handle, name)?.configurable) lock(handle, name);
  }
}
for (const name of ["fetch", "WebSocket", "EventSource"]) lock(globalThis, name);
syncBuiltinESMExports();

// ---------------------------------------------------------------- platform globals

// Everything Node itself puts on the global scope, collected now: before anything is
// locked (some are loaded on first use) and before a task registers jsdom. The values are
// locked further down. The bindings stay writable, for jsdom and mock.timers.
const UNLOCKED_GLOBALS = new Set([
  "globalThis", "global", "process", "Date", // tests mock the clock
  "localStorage", "sessionStorage", // Node warns or throws on access; jsdom brings its own
]);
const platform = [];
for (const name of Object.getOwnPropertyNames(globalThis)) {
  if (!UNLOCKED_GLOBALS.has(name)) platform.push(globalThis[name]);
}

// ---------------------------------------------------------------- the process stub

function stubProcess() {
  const refuse = () => false; // in strict mode this makes a write throw
  const env = new Proxy({}, {
    get: (_, key) => (typeof key === "string" ? realEnv[key] : undefined),
    has: (_, key) => typeof key === "string" && key in realEnv,
    ownKeys: () => ownKeys(realEnv),
    getOwnPropertyDescriptor: (_, key) => (typeof key === "string" && key in realEnv
      ? { value: realEnv[key], writable: false, enumerable: true, configurable: true }
      : undefined),
    set: refuse, defineProperty: refuse, deleteProperty: refuse, setPrototypeOf: refuse, preventExtensions: refuse,
  });
  const stub = {
    env,
    argv: freeze([]),
    execArgv: freeze([]),
    platform: realProcess.platform,
    arch: realProcess.arch,
    version: realProcess.version,
    versions: freeze({ ...realProcess.versions }),
    nextTick: (callback, ...args) => realProcess.nextTick(callback, ...args),
    cwd: () => ".",
    uptime: () => realProcess.uptime(),
    hrtime: (previous) => realProcess.hrtime(previous),
    emitWarning: () => {},
    // React reports errors thrown during rendering this way; nothing else is forwarded.
    emit: (name, error) => name === "uncaughtException" && realProcess.emit(name, error),
    listeners: () => [],
    listenerCount: () => 0,
  };
  for (const name of ["on", "once", "off", "addListener", "removeListener", "prependListener"]) {
    stub[name] = () => stub;
  }
  for (const value of Object.values(stub)) if (typeof value === "function") freeze(value);
  defineProperty(stub, Symbol.toStringTag, { value: "process" });
  return freeze(stub);
}

defineProperty(globalThis, "process", { value: stubProcess(), writable: false, enumerable: false, configurable: false });

// ---------------------------------------------------------------- locked built-ins

// Ordinary code assigns these on its own objects (`this.name = "X"`). A plain read-only
// property on the prototype would make that throw, so they become accessors that put an
// own property on the object and leave the prototype alone.
const OVERRIDABLE = new Set([
  "toString", "toLocaleString", "valueOf", "toJSON", "constructor", "name", "message", "cause", "stack",
  "hasOwnProperty", "then", "catch", "finally", "call", "apply", "bind", "on", "once", "off", "emit",
  "addListener", "removeListener", "next", "return", "throw", "isPrototypeOf", "propertyIsEnumerable",
  "get", "set", "has", "add", "delete", Symbol.iterator, Symbol.asyncIterator, Symbol.toStringTag,
]);

function lockProperty(object, key, overridable) {
  const found = getOwnPropertyDescriptor(object, key);
  if (!("value" in found)) {
    if (found.configurable) defineProperty(object, key, { configurable: false });
    return;
  }
  if (found.configurable && found.writable && (overridable === "all" || (overridable && OVERRIDABLE.has(key)))) {
    const value = found.value;
    defineProperty(object, key, {
      get: () => value,
      set(replacement) {
        if (this === object) {
          if (replacement === value) return; // mock.timers assigns a Date method to itself
          throw new TypeError("built-ins are read-only in task tests");
        }
        defineProperty(this, key, { value: replacement, writable: true, enumerable: true, configurable: true });
      },
      enumerable: found.enumerable,
      configurable: false,
    });
  } else if (found.configurable) {
    defineProperty(object, key, { writable: false, configurable: false });
  } else if (found.writable && !(overridable === "all" && typeof found.value !== "function")) {
    // Node has writable settings here (EventEmitter.prototype[kCapture]) that instances
    // assign over; those hold no functions and cannot become getters.
    defineProperty(object, key, { writable: false });
  }
}

const hardened = new Set();
function harden(object, { overridable = false, skip = [] } = {}) {
  if (!object || hardened.has(object)) return;
  hardened.add(object);
  for (const key of ownKeys(object)) if (!skip.includes(key)) lockProperty(object, key, overridable);
  preventExtensions(object);
}

// `overridable` true: the names above may be set on instances. "all": every name may,
// which Node's own classes need (`this._events = ...`).
function hardenPrototype(prototype, overridable = true) {
  for (let at = prototype; at; at = getPrototypeOf(at)) {
    harden(at, { overridable: at === Object.prototype ? true : overridable });
  }
}

// A custom stack formatter is handed live frames, including functions of CommonJS
// modules (and through them `require`). There is no such thing in task tests.
defineProperty(Error, "prepareStackTrace", { get: () => undefined, set: () => {}, configurable: false });

const INTRINSICS = [
  "Object", "Function", "Array", "Number", "Boolean", "String", "Symbol", "BigInt", "RegExp",
  "Error", "AggregateError", "EvalError", "RangeError", "ReferenceError", "SyntaxError", "TypeError", "URIError",
  "Promise", "Map", "Set", "WeakMap", "WeakSet", "WeakRef", "FinalizationRegistry", "Proxy", "Reflect", "JSON",
  "ArrayBuffer", "SharedArrayBuffer", "DataView", "Atomics", "Int8Array", "Uint8Array", "Uint8ClampedArray",
  "Int16Array", "Uint16Array", "Int32Array", "Uint32Array", "Float32Array", "Float64Array",
  "BigInt64Array", "BigUint64Array",
];

const samples = [
  [][Symbol.iterator](), ""[Symbol.iterator](), new Map()[Symbol.iterator](), new Set()[Symbol.iterator](),
  "".matchAll(/x/g), function* () {}, async function () {}, async function* () {},
  (function* () {})(), (async function* () {})(), Uint8Array.prototype, Buffer.alloc(0),
  new Intl.Segmenter().segment("")[Symbol.iterator](),
];
for (const sample of samples) hardenPrototype(getPrototypeOf(sample));

// The real process inherits from these; a trap on any of them would be handed it.
hardenPrototype(getPrototypeOf(realProcess), "all");
for (const Class of [EventEmitter, Stream, Stream.Readable, Stream.Writable, Stream.Duplex, Stream.Transform]) {
  hardenPrototype(Class.prototype, "all");
}
harden(EventEmitter, { skip: ["defaultMaxListeners"] });

for (const name of INTRINSICS) {
  const intrinsic = globalThis[name];
  if (intrinsic.prototype) hardenPrototype(intrinsic.prototype);
  harden(intrinsic, { skip: name === "Error" ? ["stackTraceLimit", "prepareStackTrace"] : [] });
}
harden(getPrototypeOf(Uint8Array));
for (const name of Object.getOwnPropertyNames(Intl)) {
  if (typeof Intl[name] === "function" && Intl[name].prototype) hardenPrototype(Intl[name].prototype);
}
// Classes Node never names globally, reached through an instance.
const timer = setTimeout(() => {}, 0);
clearTimeout(timer);
const immediate = setImmediate(() => {});
clearImmediate(immediate);
for (const instance of [
  timer, immediate, new URLSearchParams().entries(), new Headers().entries(), new FormData().entries(),
  new ReadableStream().values(),
]) {
  hardenPrototype(getPrototypeOf(instance), "all");
}

// Node's platform classes and objects: node:test relies on EventTarget, AbortSignal and
// timers, and a patched method there ends a test before it has asserted anything. "all",
// because libraries and subclasses assign their own properties over inherited ones.
for (const value of platform) {
  if (typeof value === "function") {
    if (value.prototype) hardenPrototype(value.prototype, "all");
    // Statics a test or the runner still has to write: mock.timers fakes AbortSignal.timeout.
    const skip = value === Error ? ["stackTraceLimit", "prepareStackTrace"] : value === AbortSignal ? ["timeout"] : [];
    harden(value, { skip });
  } else if (value !== null && typeof value === "object") {
    hardenPrototype(getPrototypeOf(value), "all");
  }
}

// The Date and Math objects themselves stay writable so that tests can mock the clock and
// randomness (their methods are never handed anything). mock.timers also assigns methods
// on the dates it makes.
hardenPrototype(Date.prototype, "all");
for (const name of [...INTRINSICS, "Math", "Intl", "globalThis", "global"]) lockProperty(globalThis, name, false);

// ---------------------------------------------------------------- reporter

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
        let text;
        try {
          const cause = error.cause ?? error;
          text = String(cause?.stack ?? cause?.message ?? cause);
        } catch {
          text = "(the error could not be printed)";
        }
        line += "    " + text.slice(0, 1500).split("\n").join("\n    ") + "\n";
      }
      writeSync(1, line);
    }
  }
  if (counts) {
    // Only numbers go into the trusted line, whatever the event claims to hold.
    const totals = {};
    for (const key of ["tests", "passed", "failed", "skipped", "todo", "cancelled"]) {
      const value = toNumber(counts[key]);
      totals[key] = isCount(value) ? value : -1;
    }
    if (audit(totals)) writeSync(1, "FAIL a test or hook was reported finished before its body had finished\n");
    let body = "";
    for (const key of ["tests", "passed", "failed", "skipped", "todo", "cancelled"]) {
      body += (body ? "," : "{") + '"' + key + '":' + totals[key];
    }
    writeSync(1, "\n@@" + NONCE + " " + body + "}\n");
  }
  yield "";
}
