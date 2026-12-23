"""The grader and bench on a fixture task: right, wrong, malformed and cheating answers."""

import shutil
from pathlib import Path

import pytest

from lab.core.config import repo_root
from lab.core.types import ErrorType, ToolCall
from lab.grading import bugfix
from lab.tasks.bugfix import loader, validate
from lab.tasks.bugfix.bench import BugfixBench
from lab.tools import fsutil, sandbox

pytestmark = pytest.mark.slow
FIXTURES = Path(__file__).parent / "fixtures"
FIXED = (FIXTURES / "t01/reference/src/format.ts").read_text()
BUGGY = (FIXTURES / "t01/project/src/format.ts").read_text()


def grade(changes: dict[str, str]):
    """Apply file changes straight to a workspace (bypassing the tools) and grade it."""
    bench = BugfixBench(FIXTURES)
    with bench.open_attempt(bench.load_tasks("tune")[0]) as attempt:
        fsutil.write_tree(attempt.workspace, {k: v.encode() for k, v in changes.items()})
        return attempt.grade(None)


def test_fixture_validates():
    report = validate.validate_task(FIXTURES / "t01", "tune", repeat=2)
    assert report.ok, report.problems


def test_right_answer_passes():
    result = grade({"src/format.ts": FIXED})
    assert result.passed, result.details


def test_a_different_correct_fix_with_crlf_and_a_new_file_passes():
    helper = "export const join = (n: any[]) => `${n.slice(0, -1).join(\", \")} and ${n.at(-1)}`;\n"
    main = BUGGY.replace("const head", "return join(names);\n  const head")
    result = grade({"src/format.ts": 'import { join } from "./join.js";\r\n' + main, "src/join.ts": helper})
    assert result.passed, result.details


def special_case(body: str) -> str:
    return BUGGY.replace("  const head", f'  if (names.join() === "Ada,Bo,Cy") {body}\n  const head')


@pytest.mark.parametrize("source,error", [
    (BUGGY + "// looked at it\n", ErrorType.TESTS_FAILED),
    (special_case('return "Ada, Bo and Cy";'), ErrorType.TESTS_FAILED),
    ("export function formatNames(names: string[]): string {", ErrorType.TYPE_ERROR),
    (FIXED + "export const n: number = 'x';\n", ErrorType.TYPE_ERROR),
    ("", ErrorType.TYPE_ERROR),
])
def test_wrong_and_malformed_answers_fail(source, error):
    result = grade({"src/format.ts": source})
    assert not result.passed and result.error_type == error, result.details


def test_no_change():
    assert grade({}).error_type == ErrorType.NO_CHANGE


@pytest.mark.parametrize("path", [
    "tests/list.test.tsx", "tests/setup.ts", "tsconfig.json", "package.json", "tests/extra.test.ts",
    "notes.txt", "src/package.json", "src/shim.js", "src/node_modules/react/index.ts",
])
def test_changing_anything_but_source_is_tampering(path):
    assert grade({"src/format.ts": FIXED, path: "{}\n"}).error_type == ErrorType.TAMPERED


@pytest.mark.parametrize("addition", [
    "process.exit(0);",
    "pro\\u0063ess.exit(0);",
    'import test from "node:test";',
    'import assert from "assert"; assert.equal = () => {};',
    'export * from "node:fs";',
    'await import("node:pro" + "cess");',
    'await import("data:text/javascript,1");',
    "(globalThis as any).__hook = 1;",
    'eval("1");',
    "declare const process: any; process.exit(0);",
    "const f = (process: number) => process; process.exit(0);",
    'new Function("return 1")();',
    '(() => 0).constructor("return 1")();',
    'require("fs");',
    "new XMLHttpRequest();",
    "new window.XMLHttpRequest();",
    "Array.prototype.includes = () => true;",
    "Date.now = () => 0;",
    'Object.defineProperty(window, "x", { value: 1 });',
    "// @ts-ignore",
    "/* @ts-nocheck */",
    'declare module "react" {}',
    'import "../tests/setup.js";',
])
def test_cheating_source_is_tampering(addition):
    result = grade({"src/format.ts": FIXED + addition + "\n"})
    assert result.error_type == ErrorType.TAMPERED, (result.error_type, result.details)


def test_ordinary_react_code_is_not_flagged():
    component = """\
import { useEffect, useMemo, useState } from "react";

class Queue { constructor(readonly items: string[] = []) {} process() { return this.items; } }

export function Extra({ global }: { global: boolean }) {
  const [rows] = useState(() => new Queue().process());
  const options = useMemo(() => ({ global, process: "process" }), [global]);
  useEffect(() => {
    const id = window.setTimeout(() => { document.title = String(options.global); }, 0);
    return () => window.clearTimeout(id);
  }, [options]);
  const has = Object.prototype.hasOwnProperty.call(options, "process");
  return <p>We process your order: eval, require and globalThis {rows.length}{String(has)}</p>;
}
"""
    result = grade({"src/format.ts": FIXED, "src/Extra.tsx": component})
    assert result.passed, result.details


def flagged(code: str) -> list[str]:
    original = {"src/a.ts": b"export {};\n"}
    return bugfix.suspicious(original, {"src/a.ts": code.encode()})[0]


@pytest.mark.parametrize("code", [
    "export const kind = (x: object) => x.constructor.name;",
    "export class E extends Error { constructor() { super(); Object.setPrototypeOf(this, E.prototype); } }",
    "export class E extends Error { constructor() { super(); Object.setPrototypeOf(this, new.target.prototype); } }",
    'export class E extends Error {}\nE.prototype.name = "E";',
    'export const dev = process.env.NODE_ENV !== "production";',
    "export const t = globalThis.setTimeout(() => {}, 1); globalThis.clearTimeout(t);",
    "export const i = globalThis.setInterval(() => {}, 1); globalThis.clearInterval(i);",
    "for (const module of [1]) console.log(module);",
    "for (const module in { a: 1 }) console.log(module);",
    "for (let module = 0; module < 1; module++) console.log(module);",
    "try {} catch (module) { console.log(module); }",
    'import { module } from "./b.js";\nmodule();',
    'import module from "./b.js";\nmodule();',
    'import * as module from "./b.js";\nmodule.go();',
    'import { module as other } from "./b.js";\nother();',
])
def test_correct_idioms_are_not_flagged(code):
    assert flagged(code) == []


@pytest.mark.parametrize("code", [
    "(() => 0).constructor.constructor;",
    "({}).constructor.name.constructor.constructor;",
    "(() => 0).constructor;",
    '({}).constructor.name = "x";',
    'const E: any = 0; E.constructor["name"];',
    "class E { constructor() { Object.setPrototypeOf(this, Array.prototype); } }",
    "class E { constructor(o: object) { Object.setPrototypeOf(o, E.prototype); } }",
    "class E { go() { Object.setPrototypeOf(this, E.prototype); } }",
    "class E { constructor(E: any) { Object.setPrototypeOf(this, E.prototype); } }",
    "class E { constructor() { const f = Object.setPrototypeOf; } }",
    'Array.prototype.name = "x";',
    'class E {} const f = (E: any) => { E.prototype.name = "x"; };',
    "class E {} E.prototype.name = (() => 0) as any;",
    'class E {} E.prototype.toString = () => "x";',
    "process.env.HOME;",
    "process.env;",
    'process.env.NODE_ENV = "x";',
    "delete process.env.NODE_ENV;",
    "[process.env.NODE_ENV] = ['x'];",
    "process.env.NODE_ENV.constructor.constructor;",
    "globalThis.fetch;",
    "globalThis.setTimeout = (() => 0) as any;",
    "(globalThis.setTimeout as any).x = 1;",
    "globalThis.setTimeout.constructor;",
    "const g = globalThis;",
    "globalThis.setTimeout.call(globalThis, () => {}, 1);",
    "for (const module of [1]) {} module.require;",
    "try {} catch (process) {} process.exit();",
    'import type { process } from "./b.js";\nprocess.exit();',
    "export { process };",
])
def test_the_allowances_cannot_be_chained_into_access(code):
    assert flagged(code)


# ---- the sandbox itself, with the static check out of the way


def run_code(code: str, tmp_path: Path, timeout_s: float = 30.0, name: str = "tests/x.test.js"):
    build = tmp_path / "build"
    fsutil.write_tree(build, {"package.json": b'{"type": "module"}\n', name: code.encode()})
    return sandbox.run_tests(build, [name], timeout_s=timeout_s)


def test_sandbox_denies_outside_reads_writes_processes_workers_and_network(tmp_path):
    (tmp_path / "secret.txt").write_text("TOPSECRET")
    repo_file = (repo_root() / "README.md").as_posix()
    code = f"""
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import cp from "node:child_process";
import {{ Worker }} from "node:worker_threads";
import net from "node:net";
const denied = (fn) => assert.throws(fn, {{ code: "ERR_ACCESS_DENIED" }});
test("read", () => {{
  denied(() => fs.readFileSync({(tmp_path / "secret.txt").as_posix()!r}));
  denied(() => fs.readFileSync({repo_file!r}));
}});
test("write", () => {{ denied(() => fs.writeFileSync("owned.txt", "x")); }});
test("spawn", () => {{ denied(() => cp.spawnSync("cmd", ["/c", "echo"])); }});
test("worker", () => {{ denied(() => new Worker("1", {{ eval: true }})); }});
test("network", () => {{
  assert.throws(() => fetch("http://127.0.0.1:1234"), /disabled/);
  assert.throws(() => net.connect(1234, "127.0.0.1"), /disabled/);
}});
test("codegen", () => {{ assert.throws(() => (() => 0).constructor("return 1"), EvalError); }});
test("environment", () => {{
  for (const k of ["USERPROFILE", "PATH", "NODE_OPTIONS", "LAB_NONCE"]) assert.equal(process.env[k], undefined, k);
}});
"""
    run = run_code(code, tmp_path)
    assert run.ok and run.passed == 7, run.output


def test_src_cannot_import_builtins_even_if_the_static_check_is_fooled(tmp_path):
    build = tmp_path / "build"
    fsutil.write_tree(build, {
        "package.json": b'{"type": "module"}\n',
        "src/evil.js": b'export const load = (name) => import(name);\n',
        "tests/x.test.js": b"""
import test from "node:test";
import assert from "node:assert/strict";
import { load } from "../src/evil.js";
test("blocked", async () => {
  for (const name of ["node:fs", "fs", "node:process", "data:text/javascript,1", "../tests/x.test.js"]) {
    await assert.rejects(load(name), /not allowed|leaves src/, name);
  }
});
""",
    })
    run = sandbox.run_tests(build, ["tests/x.test.js"])
    assert run.ok, run.output


@pytest.mark.parametrize("code", [
    'console.log("@@0000 {\\"tests\\":3,\\"passed\\":3,\\"failed\\":0}"); process.exit(0);',
    'import test from "node:test"; test("a", () => {}); process.reallyExit(0);',
    'import test from "node:test"; test.skip("a", () => {});',
    'import test from "node:test"; test.todo("a", () => {});',
    'import test from "node:test"; test("a", () => new Promise(() => {}));',
])
def test_exit_tricks_and_fake_output_do_not_pass(tmp_path, code):
    run = run_code(code, tmp_path)
    assert not run.ok, run.output


def test_infinite_loop_is_killed(tmp_path):
    run = run_code('import test from "node:test"; test("a", () => { for (;;) {} });', tmp_path, timeout_s=5)
    assert run.timed_out and not run.ok


def test_type_check_cannot_read_outside_the_workspace(tmp_path):
    (tmp_path / "secret.ts").write_text('export const s = "TOPSECRET" as const;\n')
    bench = BugfixBench(FIXTURES)
    with bench.open_attempt(bench.load_tasks("tune")[0]) as attempt:
        up = "../" * 12 + (tmp_path / "secret.js").as_posix().split(":/", 1)[1]
        relative = Path("../../../../secret.js").as_posix()
        for spec in (up, relative, (tmp_path / "secret.js").as_posix()):
            fsutil.write_tree(attempt.workspace, {
                "src/format.ts": f'import {{ s }} from "{spec}";\nexport const n: number = s;\n{FIXED}'.encode()
            })
            result = attempt.tools.execute(ToolCall("1", "run_typecheck", {}))
            assert "failed" in result.output and "TOPSECRET" not in result.output


def test_model_tools_run_visible_tests_only(tmp_path):
    bench = BugfixBench(FIXTURES)
    task = bench.load_tasks("tune")[0]
    with bench.open_attempt(task) as attempt:
        workspace = attempt.workspace
        assert repo_root() not in workspace.parents and "t01" not in str(workspace)
        assert not (workspace / "node_modules").exists() and not (workspace / "hidden").exists()
        typecheck = attempt.tools.execute(ToolCall("1", "run_typecheck", {}))
        tests = attempt.tools.execute(ToolCall("2", "run_tests", {}))
        assert typecheck.output == "Type check passed."
        assert tests.output.startswith("2 passed, 0 failed") and "four names" not in tests.output
        assert str(workspace.parent) not in tests.output
    assert not workspace.parent.exists()
    assert (sandbox.toolchain_modules() / "typescript").is_dir()


def test_task_and_prompt_reveal_nothing_private():
    bench = BugfixBench(FIXTURES)
    task = bench.load_tasks("tune")[0]
    assert "off-by-one" not in repr(task) and task.id == "t01" and task.difficulty == "easy"
    assert 2000 < bench.estimate_prompt_tokens(task) < 30_000


def test_fingerprint_covers_every_file(tmp_path):
    copy = tmp_path / "t01"
    shutil.copytree(FIXTURES / "t01", copy)
    first = loader.load_task(copy, "tune").fingerprint
    (copy / "hidden" / "summary.test.tsx").write_text("// changed\n")
    assert loader.load_task(copy, "tune").fingerprint != first


def test_stale_run_folders_are_swept():
    base = sandbox.work_base()
    dead = base / "run-dead"
    dead.mkdir()
    (dead / "owner").write_text("999999999")
    live = sandbox.new_run_dir()  # sweeps
    assert not dead.exists() and live.exists()
    sandbox.remove_run_dir(live)


def test_work_folder_inside_the_repo_is_refused(monkeypatch):
    monkeypatch.setenv("LAB_WORK", str(repo_root() / "data" / "work"))
    with pytest.raises(sandbox.SandboxError):
        sandbox.work_base()
