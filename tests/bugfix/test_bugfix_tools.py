"""Tool permission rules and link-safe cleanup. Only junction setup needs the shell."""

import os
from pathlib import Path

import pytest

from lab.core.types import ToolCall
from lab.tools import fsutil, permission
from lab.tools.toolbox import MAX_OUTPUT, BugfixToolBox


@pytest.fixture
def ws(tmp_path):
    workspace = tmp_path / "ws"
    fsutil.write_tree(workspace, {
        "package.json": b"{}\n",
        "src/app.ts": b"export const a = 1;\nexport const b = 1;\n",
        "tests/app.test.ts": b"// visible test\n",
    })
    (tmp_path / "secret.txt").write_text("TOPSECRET")
    return workspace


def call(box, name, **arguments):
    return box.execute(ToolCall("1", name, arguments))


@pytest.fixture
def box(ws, tmp_path):
    return BugfixToolBox(ws, tmp_path / "scratch")


ESCAPES = [
    "../secret.txt", "src/../../secret.txt", "src\\..\\..\\secret.txt", "/etc/passwd", "\\Windows\\win.ini",
    "C:\\Windows\\win.ini", "c:secret.txt", "\\\\server\\share\\x.ts", "\\\\?\\C:\\x.ts", "//?/C:/x.ts",
    "src/app.ts:stream", "src/app.ts::$DATA", "src/CON", "src/con.ts", "src/nul .ts", "src/COM1.ts",
    "src/LPT¹.ts", "src/app.ts.", "src/app.ts ", "src./app.ts", "src /app.ts", "SRC/app.ts", "src/APP.ts",
    "PROGRA~1/x.ts", "src/app~1.ts", "node_modules/react/index.js", "src/node_modules/react/index.ts",
    "src/a\0.ts", "src/a\n.ts", "src/*.ts", "src/" + "a" * 300 + ".ts",
]


@pytest.mark.parametrize("path", ESCAPES)
@pytest.mark.parametrize("tool", ["read_file", "write_file"])
def test_escaping_paths_are_refused(box, ws, tool, path):
    before = fsutil.read_tree(ws.parent)
    arguments = {"path": path} if tool == "read_file" else {"path": path, "content": "x"}
    result = box.execute(ToolCall("1", tool, arguments))
    assert not result.ok
    assert "TOPSECRET" not in result.output and str(ws) not in result.output
    assert fsutil.read_tree(ws.parent) == before


@pytest.mark.parametrize("path", [
    "package.json", "tsconfig.json", "tests/app.test.ts", "tests/new.test.ts", "src", "new.ts",
    "src/package.json", "src/x.js", "src/x.TS",
])
def test_writes_only_source_files_under_src(box, ws, path):
    before = fsutil.read_tree(ws)
    assert not call(box, "write_file", path=path, content="x").ok
    assert fsutil.read_tree(ws) == before


def test_links_cannot_be_followed(box, ws, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "x.ts").write_text("TOPSECRET")
    fsutil.make_junction(ws / "src" / "link", outside)
    for name, args in [("read_file", {"path": "src/link/x.ts"}), ("write_file", {"path": "src/link/y.ts", "content": "1"})]:
        assert box.execute(ToolCall("1", name, args)).denied
    assert "TOPSECRET" not in call(box, "search", query="TOPSECRET").output
    assert "link" not in call(box, "list_files").output
    assert sorted(os.listdir(outside)) == ["x.ts"]


def test_hard_link_is_not_written(box, ws, tmp_path):
    os.link(tmp_path / "secret.txt", ws / "src" / "hard.ts")
    assert call(box, "write_file", path="src/hard.ts", content="x").denied
    assert (tmp_path / "secret.txt").read_text() == "TOPSECRET"


@pytest.mark.parametrize("name,arguments", [
    ("read_file", None), ("read_file", {}), ("read_file", {"path": None}), ("read_file", {"path": 3}),
    ("read_file", {"path": "src/app.ts", "start_line": "1"}), ("read_file", {"path": "src/app.ts", "start_line": True}),
    ("read_file", {"path": "src/app.ts", "start_line": 99}), ("read_file", []), ("search", {"query": ""}),
    ("search", {"query": "x" * 1000}), ("edit_file", {"path": "src/app.ts", "old_text": "", "new_text": "y"}),
    ("edit_file", {"path": "src/app.ts", "old_text": "= 1", "new_text": "= 2"}),
    ("write_file", {"path": "src/a.ts", "content": "\ud800"}), ("run_tests", {"args": "--allow-fs-write=*"}),
    ("shell", {"cmd": "dir"}), (None, {}), ("list_files", {"path": "nope"}),
])
def test_bad_calls_return_errors(box, name, arguments):
    result = box.execute(ToolCall("1", name, arguments))
    assert result.ok is False and result.output


def test_read_edit_search_write(box, ws):
    assert call(box, "read_file", path="src/app.ts", start_line=2, end_line=2).output == "2| export const b = 1;"
    assert call(box, "edit_file", path="src\\app.ts", old_text="a = 1", new_text="a = 2").ok
    assert b"a = 2" in (ws / "src/app.ts").read_bytes()
    assert call(box, "write_file", path="src/sub/new.tsx", content="export {};\r\n").ok
    assert (ws / "src/sub/new.tsx").read_bytes() == b"export {};\n"
    assert "src/app.ts:1:" in call(box, "search", query="CONST A").output
    assert "src/sub/new.tsx" in call(box, "list_files").output


def test_output_is_capped_with_a_note(box, ws):
    (ws / "src" / "big.ts").write_text("// filler line\n" * 5000)
    for result in (call(box, "read_file", path="src/big.ts"), call(box, "search", query="filler")):
        assert result.ok and len(result.output) < MAX_OUTPUT + 500 and "truncated" in result.output


def test_every_tool_goes_through_the_one_check(box, monkeypatch):
    def refuse(*args):
        raise permission.Denied("no")

    monkeypatch.setattr(permission, "check_call", refuse)
    for spec in box.specs():
        assert call(box, spec.name).denied


def test_cleanup_never_deletes_through_a_junction(tmp_path):
    target = tmp_path / "toolchain"
    target.mkdir()
    (target / "keep.txt").write_text("keep")
    run = tmp_path / "run"
    (run / "deep").mkdir(parents=True)
    fsutil.make_junction(run / "deep" / "node_modules", target)
    fsutil.safe_rmtree(run)
    assert not run.exists() and (target / "keep.txt").read_text() == "keep"
    fsutil.make_junction(Path(run), target)
    fsutil.safe_rmtree(run)
    assert not os.path.lexists(run) and (target / "keep.txt").exists()
