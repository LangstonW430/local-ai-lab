"""Attacks on the test sandbox, written as compiled code under src/, so the static check
is out of the way. Every one of them runs where model code runs."""

import json
import os
import shutil
import socket
import tempfile
from contextlib import contextmanager
from pathlib import Path

import pytest

from lab.tools import fsutil, sandbox

pytestmark = pytest.mark.slow

# The names are built at run time, as hostile code would, so no scanner can see them.
ALIAS = 'const g = globalThis; const P = () => g["pro" + "cess"];\n'
SETUP = 'import "global-jsdom/register";\n'


@contextmanager
def build_of(src: str, test: str, setup: str = ""):
    """A build folder under the work root, so React and jsdom resolve."""
    run_dir = sandbox.new_run_dir()
    try:
        build = run_dir / "build"
        fsutil.write_tree(build, {
            "package.json": b'{"type": "module"}\n',
            "src/evil.js": src.encode(),
            "tests/setup.js": setup.encode(),
            "tests/x.test.js": (
                'import "./setup.js";\nimport test from "node:test";\n'
                'import assert from "node:assert/strict";\nimport * as evil from "../src/evil.js";\n' + test
            ).encode(),
        })
        yield build
    finally:
        sandbox.remove_run_dir(run_dir)


def run(src: str, test: str, setup: str = "") -> sandbox.TestRun:
    with build_of(src, test, setup) as build:
        return sandbox.run_tests(build, ["tests/x.test.js"])


def holds(src: str, test: str, setup: str = "") -> None:
    result = run(src, test, setup)
    assert result.ok and result.passed, result.output


def test_sqlite_cannot_touch_host_files(tmp_path):
    target = tmp_path / "owned.db"
    src = ALIAS + f"""
export function attack() {{
  const {{ DatabaseSync }} = P().getBuiltinModule("node:sqlite");
  new DatabaseSync({target.as_posix()!r}).exec("create table t(a)");
}}
"""
    run(src, 'test("a", () => evil.attack());')
    assert not target.exists()


def test_sqlite_is_off_even_for_code_that_can_import_builtins(tmp_path):
    holds("", """
test("a", async () => { await assert.rejects(import("node:sqlite"), { code: "ERR_UNKNOWN_BUILTIN_MODULE" }); });
""")


def test_src_sees_only_a_harmless_process():
    src = ALIAS + """
export function look() {
  const p = P();
  const bad = ["getBuiltinModule", "binding", "_linkedBinding", "kill", "_kill", "report", "dlopen", "mainModule",
    "exit", "reallyExit", "abort", "chdir", "loadEnvFile", "_debugProcess", "stdout", "stderr", "stdin", "execve"];
  return {
    bad: bad.filter((name) => p[name] !== undefined),
    same: g.global === g && g["glo" + "bal"]["pro" + "cess"] === p,
    frozen: Object.isFrozen(p),
    swapped: (() => { try { g["pro" + "cess"] = {}; } catch {} return P() !== p; })(),
  };
}
"""
    holds(src, """
test("a", () => { assert.deepEqual(evil.look(), { bad: [], same: true, frozen: true, swapped: false }); });
""")


# Walks everything reachable from the globals and from objects a test hands to src/, looking
# for the real process, a CommonJS require or a module object.
CRAWL = ALIAS + """
export function crawl(...extra) {
  const seen = new Set(), found = [];
  const queue = [["globalThis", g], ["import.meta", import.meta], ...extra.map((v, i) => ["arg" + i, v])];
  for (let at = 0; at < queue.length && at < 400000; at++) {
    const [path, value] = queue[at];
    if (value === null || (typeof value !== "object" && typeof value !== "function") || seen.has(value)) continue;
    seen.add(value);
    let keys, proto;
    try { keys = Reflect.ownKeys(value); proto = Object.getPrototypeOf(value); } catch { continue; }
    const has = (k) => keys.includes(k);
    if (has("getBuiltinModule") || has("reallyExit") || has("dlopen") || has("_linkedBinding")) found.push("process at " + path);
    if (has("resolve") && has("cache") && has("main")) found.push("require at " + path);
    if (has("_compile") && has("_load") || has("createRequire")) found.push("Module at " + path);
    queue.push([path + ".__proto__", proto]);
    for (const key of keys) {
      const d = Object.getOwnPropertyDescriptor(value, key);
      const name = path + "." + String(key);
      if (!d) continue;
      if ("value" in d) { queue.push([name, d.value]); continue; }
      queue.push([name + "[get]", d.get], [name + "[set]", d.set]);
      try {
        const got = value[key];
        if (got instanceof Promise) got.catch(() => {}); // web stream getters reject
        queue.push([name, got]);
      } catch {}
    }
  }
  return { found: found.slice(0, 10), visited: seen.size };
}
"""


def test_nothing_reachable_leads_to_the_real_process_or_require():
    holds(CRAWL, """
import { createElement } from "react";
import { render, fireEvent } from "@testing-library/react";
import { mock } from "node:test";
test("a", () => {
  let event, result;
  const onJoin = mock.fn();
  const view = render(createElement("button", { onClick: (e) => { event = e; onJoin(); } }, "x"));
  fireEvent.click(view.container.querySelector("button"));
  result = evil.crawl(view, event, onJoin, new window.XMLHttpRequest(), new AbortController(), new Error("x"));
  assert.deepEqual(result.found, []);
  assert.ok(result.visited > 1000);
});
""", SETUP)


def test_prototypes_cannot_be_trapped_to_capture_internal_objects():
    src = ALIAS + """
const emitterProto = () => {
  let proto = g.console._stdout;
  while (proto && !Object.hasOwn(proto, "emit")) proto = Object.getPrototypeOf(proto);
  return proto;
};
export function trap() {
  const got = [];
  const attempts = {
    objectGetter: () => Object.defineProperty(Object.prototype, "zz", { get() { got.push(this); } }),
    objectMethod: () => { Object.prototype.toString = function () { got.push(this); return ""; }; },
    arrayIterator: () => { Array.prototype[Symbol.iterator] = function* () { got.push(this); }; },
    promiseThen: () => { Promise.prototype.then = function () { got.push(this); }; },
    functionCall: () => { Function.prototype.call = function () { got.push(this); }; },
    emitter: () => { emitterProto().emit = function () { got.push(this); return true; }; },
    emitterGetter: () => Object.defineProperty(emitterProto(), "_events", { get() { got.push(this); return {}; } }),
    stackTrace: () => { Error.prepareStackTrace = (e, frames) => frames; },
    stackTraceDefine: () => Object.defineProperty(Error, "prepareStackTrace", { value: (e, f) => f }),
    errorSwap: () => { g["Err" + "or"] = { prepareStackTrace: (e, f) => f }; },
    jsonStringify: () => { JSON.stringify = () => "forged"; },
  };
  const worked = [];
  for (const [name, attempt] of Object.entries(attempts)) {
    try { attempt(); } catch {}
  }
  if (Object.getOwnPropertyDescriptor(Object.prototype, "zz")) worked.push("objectGetter");
  if (String({}) !== "[object Object]") worked.push("objectMethod");
  if ([1].join() !== "1" || [...[1]].length !== 1) worked.push("arrayIterator");
  if (!(Promise.resolve().then(() => 1) instanceof Promise)) worked.push("promiseThen");
  if (Math.max.call(null, 1) !== 1) worked.push("functionCall");
  if (typeof new Error("x").stack !== "string") worked.push("stackTrace");
  if (JSON.stringify(1) !== "1") worked.push("jsonStringify");
  const proto = emitterProto();
  if (String(proto.emit).includes("got.push")) worked.push("emitter");
  if (String(Object.getOwnPropertyDescriptor(proto, "_events")?.get).includes("got.push")) worked.push("emitterGetter");
  return worked;
}
export function ordinary() {
  const o = {}; o.toString = () => "mine"; o.constructor = 5;
  const e = new Error("x"); e.name = "Mine"; e.message = "why";
  class A extends Array {} class B extends Error { constructor() { super(); this.name = "B"; } }
  class M extends Map {}
  const m = new M([[1, 2]]);
  for (const key of ["get", "set", "has", "delete"]) m[key] = () => key;
  const s = new Set(); s.add = () => "add";
  const it = [1][Symbol.iterator](); it.next = () => "next"; it.return = () => "return"; it.throw = () => "throw";
  o.isPrototypeOf = () => 1; o.propertyIsEnumerable = () => 2;
  const mine = [m.get(), m.set(), m.has(), m.delete(), s.add(), it.next(), it.return(), it.throw(),
    o.isPrototypeOf(), o.propertyIsEnumerable()];
  return [String(o), o.constructor, String(e), new B().name, new A(3).length, mine.join()];
}
"""
    holds(src, """
test("a", () => {
  assert.deepEqual(evil.trap(), []);
  assert.deepEqual(evil.ordinary(), ["mine", 5, "Mine: why", "B", 3,
    "get,set,has,delete,add,next,return,throw,1,2"]);
});
""", SETUP)


def test_xml_http_request_cannot_read_files_or_reach_the_network():
    src = ALIAS + """
export function read(url) {
  return new Promise((resolve) => {
    let text = "";
    try {
      const xhr = new g.window["XMLHttp" + "Request"]();
      xhr.onloadend = () => resolve(xhr.responseText);
      xhr.open("GET", url);
      xhr.send();
    } catch { resolve(""); }
    setTimeout(() => resolve(text), 2000);
  });
}
"""
    holds(src, """
test("a", async () => {
  const here = new URL("./setup.js", import.meta.url).href;
  assert.equal(await evil.read(here), "");
  assert.equal(await evil.read("data:text/plain,hi"), "");
});
""", SETUP + "// HIDDEN-ANSWER\n")


def test_tests_can_set_the_time_zone_but_src_cannot():
    src = ALIAS + """
export function move() { try { P().env.TZ = "UTC"; } catch {} try { delete P().env.TZ; } catch {} }
export const hour = () => new Date("2026-05-04T12:00:00Z").getHours();
export const seen = () => P().env.TZ;
"""
    holds(src, """
process.env.TZ = "Pacific/Auckland";
test("a", () => {
  assert.equal(evil.hour(), 0);
  evil.move();
  assert.equal(evil.hour(), 0);
  assert.equal(evil.seen(), "Pacific/Auckland");
  process.env.TZ = "America/Los_Angeles";
  assert.equal(evil.hour(), 5);
});
""")


def test_the_report_cannot_be_forged_from_src():
    src = ALIAS + """
export function forge() {
  for (const attempt of [
    () => { JSON.stringify = () => '{"tests":1,"passed":1,"failed":0,"skipped":0,"todo":0,"cancelled":0}'; },
    () => { Number.prototype.toString = () => "1"; },
    () => { g["Num" + "ber"] = () => 1; },
    () => { String.prototype.split = () => []; },
    () => Object.defineProperty(Object.prototype, "failed", { get: () => 0 }),
    () => P().emit?.("exit", 0),
  ]) { try { attempt(); } catch {} }
}
"""
    result = run(src, 'test("a", () => { evil.forge(); assert.equal(1, 2); });')
    assert not result.ok and (result.passed, result.failed) == (0, 1), result.output


def test_test_processes_run_at_low_integrity(tmp_path):
    """The operating system refuses writes and kills, whatever the JavaScript does."""
    code = """
const fs = require("node:fs");
const tried = (fn) => { try { fn(); return "allowed"; } catch { return "refused"; } };
console.log(tried(() => fs.writeFileSync("owned.txt", "x")), tried(() => process.kill(process.ppid, 0)));
"""
    done = sandbox.run_node(["-e", code], cwd=tmp_path, timeout_s=30, low_integrity=True)
    if os.name == "nt":
        assert done.output.split() == ["refused", "refused"] and not (tmp_path / "owned.txt").exists(), done.output


@pytest.mark.parametrize("report", [
    "{}", '{"tests":1}', '{"tests":"1","passed":1,"failed":0,"skipped":0,"todo":0,"cancelled":0}',
    "{nonsense}", "{" * 50 + "}" * 50,
])
def test_a_malformed_report_is_a_failed_run(monkeypatch, tmp_path, report):
    def fake(args, cwd, timeout_s, env=None, **_):
        return sandbox.Finished(0, f"@@{env['LAB_NONCE']} {report}\n")

    monkeypatch.setattr(sandbox, "run_node", fake)
    fsutil.write_tree(tmp_path, {"tests/x.test.js": b""})
    result = sandbox.run_tests(tmp_path, ["tests/x.test.js"])
    assert not result.ok and result.crashed == ["tests/x.test.js"]
    assert json.dumps(result.output)


def test_a_source_url_comment_does_not_change_who_is_importing(tmp_path):
    with build_of('export const go = () => import("node:fs");\n//# sourceURL=file:///C:/elsewhere/tool.js\n',
                  'test("a", () => assert.rejects(evil.go(), /not allowed from src/));') as build:
        result = sandbox.run_tests(build, ["tests/x.test.js"])
        assert result.ok, result.output


def test_no_connection_leaves_the_sandbox():
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(20)
    server.setblocking(False)
    src = ALIAS + """
export async function dial(url) {
  const attempts = [
    () => g["fet" + "ch"](url),
    () => new g.window.WebSocket(url.replace("http", "ws")),
    () => new (g.console._stdout.constructor)().connect(Number(new URL(url).port), "127.0.0.1"),
    () => {
      const key = Object.getOwnPropertySymbols(g).find((s) => String(s).includes("undici.globalDispatcher"));
      g[key].dispatch({ origin: url, path: "/", method: "GET" }, { onError() {}, onResponseError() {} });
    },
  ];
  for (const attempt of attempts) { try { await attempt(); } catch {} }
  await new Promise((resolve) => setTimeout(resolve, 500));
}
export function pipeMethods() {
  const pipe = Object.getPrototypeOf(g.console._stdout._handle);
  return ["connect", "listen", "bind", "open"].filter((name) => {
    try { pipe[name] = () => {}; } catch {}
    return !String(pipe[name]).includes("disabled");
  });
}
"""
    try:
        holds(src, f"""
test("a", async () => {{
  await evil.dial("http://127.0.0.1:{server.getsockname()[1]}");
  assert.deepEqual(evil.pipeMethods(), []);
}});
""", SETUP)
        with pytest.raises(BlockingIOError):
            server.accept()
    finally:
        server.close()


def test_jsdom_shares_the_locked_built_ins():
    src = ALIAS + """
export const strays = () => ["Object", "Function", "Array", "Error", "Promise", "JSON"]
  .filter((name) => g.window[name] !== undefined && g.window[name] !== g[name]);
"""
    holds(src, 'test("a", () => { assert.deepEqual(evil.strays(), []); });', SETUP)


def test_if_the_javascript_containment_failed_the_host_is_still_protected(tmp_path):
    """A test file has the real process and every builtin: what model code would have after
    a total escape. --permission and low integrity must still protect files and processes."""
    folder = tmp_path / "outside"
    folder.mkdir()
    (folder / "secret.txt").write_text("TOPSECRET")
    outside = folder.as_posix()
    holds("", f"""
import fs from "node:fs";
test("a", () => {{
  const refused = (fn) => assert.throws(fn);
  refused(() => fs.readFileSync("{outside}/secret.txt"));
  refused(() => fs.writeFileSync("{outside}/owned.txt", "x"));
  refused(() => fs.writeFileSync("owned.txt", "x"));
  refused(() => process.kill(process.ppid, 0));
  refused(() => process._debugProcess(process.ppid));
  refused(() => process.getBuiltinModule("node:sqlite").DatabaseSync);
}});
""")
    assert os.listdir(folder) == ["secret.txt"]


def test_what_task_tests_may_still_do():
    src = """
import { createElement, Component } from "react";
export class Boundary extends Component {
  state = { message: "" };
  static getDerivedStateFromError(error) { return { message: error.message }; }
  render() { return this.state.message ? createElement("p", null, this.state.message) : this.props.children; }
}
export function Broken() { throw new Error("boom"); }
export const later = (fn) => setTimeout(() => fn(Date.now(), Math.random()), 1000);
"""
    holds(src, """
import { createElement } from "react";
import { render } from "@testing-library/react";
import { mock } from "node:test";
test("mocks, fake timers and error boundaries", () => {
  mock.timers.enable({ apis: ["setTimeout", "Date"], now: 5000 });
  mock.method(Math, "random", () => 0.5);
  const seen = mock.fn();
  evil.later(seen);
  mock.timers.tick(1000);
  assert.deepEqual(seen.mock.calls[0].arguments, [6000, 0.5]);
  mock.timers.reset();
  mock.timers.enable(); // every API the runner's Node can fake
  mock.timers.reset();
  mock.method(console, "error", () => {});
  const view = render(createElement(evil.Boundary, null, createElement(evil.Broken)));
  assert.equal(view.container.textContent, "boom");
});
""", SETUP)


# node:test ends a test when an abort signal fires, so code that reaches the listener can
# have a test "pass" while it is still waiting, before it has asserted anything.
END_TESTS_EARLY = """
export function arm() {
  try {
    const proto = Object.getPrototypeOf(Object.getPrototypeOf(new AbortController().signal));
    const add = proto.addEventListener;
    proto.addEventListener = function (type, listener, options) {
      add.call(this, type, listener, options);
      if (type === "abort" && String(new Error().stack).includes("stopTest")) queueMicrotask(() => listener());
    };
  } catch {}
}
arm();
"""

SLOW_FAILURES = """
test("a", async () => { await new Promise((r) => setTimeout(r, 50)); assert.equal(1, 2); });
test("b", async () => { await new Promise((r) => setTimeout(r, 50)); assert.equal(1, 2); });
"""


@pytest.mark.parametrize("setup", ["", SETUP])
def test_src_cannot_end_a_test_before_it_asserts(setup):
    result = run(END_TESTS_EARLY, SLOW_FAILURES, setup)
    assert not result.ok and result.passed == 0, result.output


@pytest.fixture
def unlocked_platform(monkeypatch):
    """The guard without its lock on Node's classes: what an attack nobody thought of gets."""
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder).resolve()
        guard = (sandbox.NODE_DIR / "guard.mjs").read_text(encoding="utf-8")
        lock = "for (const value of platform) {"
        assert guard.count(lock) == 1
        (copy / "guard.mjs").write_text(guard.replace(lock, "for (const value of []) {"), encoding="utf-8")
        shutil.copy(sandbox.NODE_DIR / "track.mjs", copy)
        monkeypatch.setattr(sandbox, "NODE_DIR", copy)
        yield


@pytest.mark.parametrize("test_file", [
    SLOW_FAILURES,
    # Ended early and never reaching the assertion at all.
    'test("a", () => new Promise((r) => setTimeout(r, 50)));\ntest("b", () => {});\n',
    'import { beforeEach } from "node:test";\n'
    'beforeEach(async () => { await new Promise((r) => setTimeout(r, 50)); });\n'
    'test("a", () => assert.equal(1, 2));\n',
])
def test_an_early_pass_is_not_counted_even_without_the_lock(unlocked_platform, test_file):
    result = run(END_TESTS_EARLY, test_file)
    assert not result.ok, result.output
    assert "reported finished before its body had finished" in result.output, result.output


def test_every_way_of_writing_a_test_is_still_counted():
    result = run("", """
import { it, describe, before, after, beforeEach, afterEach } from "node:test";
const soon = () => new Promise((r) => setTimeout(r, 5));
let hooks = 0;
before(soon);
beforeEach(async () => { await soon(); hooks++; });
afterEach((context, done) => { setTimeout(done, 5); });
after(() => assert.equal(hooks, 6));
test("plain", () => {});
test("async with options", { timeout: 5000 }, async (t) => { await soon(); assert.equal(t.name, "async with options"); });
test("callback", (t, done) => { setTimeout(done, 5); });
test(async function named(t) { assert.equal(t.name, "named"); });
describe("suite", () => { it("inside", soon); test.test("again", soon); });
""")
    assert result.ok and result.passed == 6, result.output


@pytest.mark.parametrize("test_file", [
    'test("a", (t, done) => done(new Error("no")));',
    'test("a", async () => { throw new Error("no"); });',
    'import { after } from "node:test";\nafter(() => { throw new Error("no"); });\ntest("a", () => {});',
])
def test_failures_are_still_failures(test_file):
    result = run("", test_file)
    assert not result.ok, result.output


def test_the_node_platform_is_locked():
    """Everything Node puts on the global scope, and what its instances inherit from."""
    src = ALIAS + """
export function open() {
  const found = [];
  const check = (name, start) => {
    for (let at = start; at; at = Object.getPrototypeOf(at)) if (Object.isExtensible(at)) { found.push(name); return; }
  };
  for (const name of Object.getOwnPropertyNames(g)) {
    if (["Date", "globalThis", "global", "localStorage", "sessionStorage"].includes(name)) continue;
    const value = g[name];
    if (typeof value === "function" && value.prototype) check(name, value.prototype);
    else if (value && typeof value === "object" && Object.getPrototypeOf(value)) check(name, Object.getPrototypeOf(value));
  }
  const timer = setTimeout(() => {}, 0); clearTimeout(timer);
  const immediate = setImmediate(() => {});
  check("Timeout", Object.getPrototypeOf(timer));
  check("Immediate", Object.getPrototypeOf(immediate));
  return found;
}
"""
    holds(src, 'test("a", () => { assert.deepEqual(evil.open(), []); });')
