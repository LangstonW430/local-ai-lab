"""The model's tools for the bug-fixing benchmark. No shell, and no argument ever
reaches a command line."""

from __future__ import annotations

import os
from pathlib import Path

from lab.core.types import ToolCall, ToolResult, ToolSpec
from lab.tools import permission, sandbox
from lab.tools.fsutil import is_link

MAX_OUTPUT = 6000  # characters, about 2k tokens
MAX_READ_LINES = 200
MAX_MATCHES = 60
MAX_LISTED = 200


def clip(text: str, limit: int = MAX_OUTPUT, hint: str = "") -> str:
    if len(text) <= limit:
        return text
    head, tail = text[: limit * 2 // 3], text[-limit // 3 :]
    return f"{head}\n[... truncated {len(text) - len(head) - len(tail)} characters{hint} ...]\n{tail}"


def _spec(name: str, description: str, **properties: tuple[str, str]) -> ToolSpec:
    required = [k for k, (_, req) in permission.ARGUMENTS[name].items() if req]
    return ToolSpec(
        name,
        description,
        {
            "type": "object",
            "properties": {k: {"type": t, "description": d} for k, (t, d) in properties.items()},
            "required": required,
            "additionalProperties": False,
        },
    )


_PATH = ("string", "Relative path inside the project, such as src/app.ts")
SPECS = (
    _spec("list_files", "List the project files.", path=("string", "Folder to list; default is the whole project")),
    _spec("search", "Find lines containing a piece of text (plain text, not a pattern; ignores case).",
          query=("string", "Text to look for"), path=("string", "File or folder; default is the whole project")),
    _spec("read_file", "Read a file with line numbers. Long files are returned in parts.", path=_PATH,
          start_line=("integer", "First line, from 1"), end_line=("integer", "Last line, inclusive")),
    _spec("edit_file", "Replace one exact piece of text in a file under src/. old_text must occur exactly once.",
          path=_PATH, old_text=("string", "Exact text to replace, without line numbers"),
          new_text=("string", "Replacement text")),
    _spec("write_file", "Create or overwrite a whole .ts or .tsx file under src/.", path=_PATH,
          content=("string", "Full file content")),
    _spec("run_typecheck", "Run the TypeScript type check."),
    _spec("run_tests", "Run the project's tests."),
)


class BugfixToolBox:
    def __init__(self, workspace: Path, scratch: Path, src_imports: tuple[str, ...] = sandbox.RUNTIME_IMPORTS):
        self.workspace = workspace
        self.scratch = scratch  # outside the workspace, for build output
        self.src_imports = src_imports
        self._builds = 0

    def specs(self) -> tuple[ToolSpec, ...]:
        return SPECS

    def execute(self, call: ToolCall) -> ToolResult:
        name = call.name if isinstance(call.name, str) else ""
        try:
            if call.arguments is None:
                raise permission.BadCall("the arguments were not valid JSON")
            permit = permission.check_call(self.workspace, name, call.arguments)
            return getattr(self, f"_{name}")(permit)
        except permission.Denied as exc:
            return ToolResult(False, f"Denied: {exc}", denied=True)
        except permission.BadCall as exc:
            return ToolResult(False, f"Error: {exc}")
        except sandbox.SandboxError:
            raise  # the lab is broken; the runner must see it
        except (OSError, ValueError, RecursionError) as exc:
            # Never echo the OS message: it contains the real folder.
            return ToolResult(False, f"Error: the operation failed ({type(exc).__name__})")

    # -- files

    def _files(self, start: Path) -> list[Path]:
        if start.is_file():
            return [start]
        out: list[Path] = []
        for folder, folders, files in os.walk(start):
            folders[:] = sorted(d for d in folders if d != "node_modules" and not is_link(os.path.join(folder, d)))
            out += [Path(folder, f) for f in sorted(files) if not is_link(os.path.join(folder, f))]
        return out

    def _relative(self, path: Path) -> str:
        return path.relative_to(os.path.realpath(self.workspace)).as_posix()

    @staticmethod
    def _text(path: Path) -> str:
        return path.read_bytes().decode("utf-8", errors="replace").replace("\r\n", "\n")

    def _list_files(self, permit: permission.Permit) -> ToolResult:
        if not permit.path.exists():
            return ToolResult(False, "Error: no such folder")
        files = self._files(permit.path)
        lines = [f"{self._relative(p)} ({len(self._text(p).splitlines())} lines)" for p in files[:MAX_LISTED]]
        if len(files) > MAX_LISTED:
            lines.append(f"[truncated: {len(files) - MAX_LISTED} more files; list a folder]")
        return ToolResult(True, clip("\n".join(lines) or "(empty)"))

    def _search(self, permit: permission.Permit) -> ToolResult:
        query = permit.args["query"].casefold()
        if not query:
            return ToolResult(False, "Error: query is empty")
        if not permit.path.exists():
            return ToolResult(False, "Error: no such file or folder")
        matches = []
        for path in self._files(permit.path):
            for number, line in enumerate(self._text(path).split("\n"), 1):
                if query in line.casefold():
                    matches.append(f"{self._relative(path)}:{number}: {line.strip()[:160]}")
        shown = matches[:MAX_MATCHES]
        if len(matches) > MAX_MATCHES:
            shown.append(f"[truncated: {len(matches) - MAX_MATCHES} more matches; narrow the search]")
        return ToolResult(True, clip("\n".join(shown) or "no matches"))

    def _read_file(self, permit: permission.Permit) -> ToolResult:
        if not permit.path.is_file():
            return ToolResult(False, "Error: no such file")
        lines = self._text(permit.path).split("\n")
        if lines and lines[-1] == "":
            lines.pop()
        start = max(1, permit.args.get("start_line", 1))
        end = min(len(lines), permit.args.get("end_line", len(lines)))
        if lines and (start > len(lines) or end < start):
            return ToolResult(False, f"Error: the file has {len(lines)} lines")
        out, size, last = [], 0, start - 1
        for number in range(start, min(end, start + MAX_READ_LINES - 1) + 1):
            row = f"{number}| {lines[number - 1]}"
            if size + len(row) > MAX_OUTPUT:
                if not out:
                    out.append(row[:MAX_OUTPUT] + " [truncated line]")
                    last = number
                break
            out.append(row)
            size += len(row) + 1
            last = number
        if last < end:
            out.append(f"[truncated: showing lines {start}-{last} of {len(lines)}; read from line {last + 1}]")
        return ToolResult(True, "\n".join(out) or "(empty file)")

    def _edit_file(self, permit: permission.Permit) -> ToolResult:
        if not permit.path.is_file():
            return ToolResult(False, "Error: no such file (use write_file to create one)")
        old = permit.args["old_text"].replace("\r\n", "\n")
        new = permit.args["new_text"].replace("\r\n", "\n")
        text = self._text(permit.path)
        count = text.count(old) if old else 0
        if count != 1:
            why = "was not found" if count == 0 else f"occurs {count} times; include more surrounding lines"
            return ToolResult(False, f"Error: old_text {why}")
        return self._save(permit, text.replace(old, new, 1))

    def _write_file(self, permit: permission.Permit) -> ToolResult:
        if permit.path.is_dir():
            return ToolResult(False, "Error: that is a folder")
        return self._save(permit, permit.args["content"].replace("\r\n", "\n"))

    def _save(self, permit: permission.Permit, text: str) -> ToolResult:
        if len(text) > permission.MAX_CONTENT:
            return ToolResult(False, "Error: the file would be too large")
        permit.path.parent.mkdir(parents=True, exist_ok=True)
        permit.path.write_bytes(text.encode("utf-8"))
        return ToolResult(True, f"Saved {permit.relative}")

    # -- node

    def _build(self) -> sandbox.Compiled:
        self._builds += 1
        return sandbox.compile_project(self.workspace, self.scratch / f"build-{self._builds}")

    def _run_typecheck(self, permit: permission.Permit) -> ToolResult:
        compiled = self._build()
        try:
            if compiled.crashed:
                return ToolResult(False, "Error: " + clip(compiled.output.strip()))
            if compiled.ok:
                return ToolResult(True, "Type check passed.")
            return ToolResult(True, "Type check failed:\n" + clip(compiled.output.strip()))
        finally:
            sandbox.remove_run_dir(compiled.build)

    def _run_tests(self, permit: permission.Permit) -> ToolResult:
        compiled = self._build()
        try:
            if compiled.crashed:
                return ToolResult(False, "Error: " + clip(compiled.output.strip()))
            files = sandbox.test_outputs(self.workspace)
            run = sandbox.run_tests(compiled.build, files, self.src_imports)
            summary = f"{run.passed} passed, {run.failed} failed, {run.other} skipped or cancelled"
            if run.crashed:
                summary += f", {len(run.crashed)} test file(s) did not finish"
            if not compiled.ok:
                summary += " (note: the type check fails)"
            return ToolResult(True, f"{summary}\n{clip(run.output)}")
        finally:
            sandbox.remove_run_dir(compiled.build)
