"""One prompt, one model call. The `plain` and `careful` baselines both run this.

The mechanics (what data goes into the prompt, how the reply is used) are identical for
both; only the harness folder's system prompts differ, so a comparison between them
measures prompt wording and nothing else.

study:       the pages are found by searching with the question only (BM25).
internships: the task instructions and the posting.
bugfix:      every project file goes into the prompt; the model replies with complete
             new files, which are written through the normal tools.

This module is part of the recorded harness hash, so it imports nothing else from
lab.harnesses.
"""

from __future__ import annotations

import re

from lab.core.context import HarnessContext, strip_thinking
from lab.core.types import HarnessResult, Message, ToolCall

STUDY_PAGES = 6  # matches the study bench's context estimate
STUDY_MAX_CHARS = 24_000
READ_CALLS_PER_FILE = 20

BUGFIX_NOTE = """\
In this setup you have no tools and only one reply, so ignore what is said above about using
tools or replying with a short note. All project files are below.
For each file you change, write a line `FILE: <path>` followed by one fenced code block
holding the complete new content of that file, like this:

FILE: src/example.ts
```ts
(the whole file)
```

Do not include files you did not change."""

_FILE_HEADER = re.compile(r"^[ \t]*(?:#{1,6}[ \t]*)?(?:\*\*)?FILE:[ \t]*(.+?)[ \t]*(?:\*\*)?[ \t]*$")
_FENCE = re.compile(r"^(`{3,}|~{3,})[^`]*$")
_LISTED = re.compile(r"^(.+) \(\d+ lines\)$")
_NUMBERED = re.compile(r"^\d+\| ?")


def read_project(ctx: HarnessContext) -> dict[str, str]:
    """Every file the list_files tool shows, read through read_file."""
    listing = ctx.call_tool(ToolCall("list", "list_files", {}))
    files: dict[str, str] = {}
    for row in listing.output.split("\n"):
        match = _LISTED.match(row)
        if not match:
            continue
        path, lines, start = match[1], [], 1
        for _ in range(READ_CALLS_PER_FILE):
            result = ctx.call_tool(ToolCall("read", "read_file", {"path": path, "start_line": start}))
            if not result.ok:
                break
            rows = result.output.split("\n")
            more = rows[-1].startswith("[truncated:")
            body = [r for r in (rows[:-1] if more else rows) if _NUMBERED.match(r)]
            lines += [_NUMBERED.sub("", r, count=1) for r in body]
            if not more or not body:
                break
            start += len(body)
        files[path] = "\n".join(lines) + "\n"
    return files


def _unfenced(lines: list[str]) -> dict[str, str]:
    """For a reply with no fence anywhere: each file runs to the next header or the end.
    Without this a correct fix is lost over its formatting."""
    files: dict[str, list[str]] = {}
    body: list[str] | None = None
    for line in lines:
        if header := _FILE_HEADER.match(line):
            body = files[header[1].strip().strip("`*").strip()] = []
        elif body is not None:
            body.append(line)
    return {path: text + "\n" for path, body in files.items() if (text := "\n".join(body).strip("\n"))}


def parse_files(reply: str) -> dict[str, str]:
    """`FILE: path` + fenced block pairs. The last block for a path wins."""
    lines = strip_thinking(reply).replace("\r\n", "\n").split("\n")
    if not any(_FENCE.match(line) for line in lines):
        return _unfenced(lines)
    files: dict[str, str] = {}
    path = None
    index = 0
    while index < len(lines):
        header = _FILE_HEADER.match(lines[index])
        fence = _FENCE.match(lines[index])
        if header:
            path = header[1].strip().strip("`*").strip()
        elif fence and path:
            closing, body = fence[1], []
            index += 1
            while index < len(lines) and not (
                lines[index].startswith(closing) and not lines[index].strip(closing[0]).strip()
            ):
                body.append(lines[index])
                index += 1
            if index < len(lines):  # an unclosed block is a cut-off file: do not write it
                files[path] = "\n".join(body) + "\n"
            path = None
        elif lines[index].strip():
            path = None
        index += 1
    return files


def study_context(ctx: HarnessContext) -> str:
    options = ctx.config.options
    corpus = ctx.resources["corpus"]
    # Retrieval sees the question and nothing else.
    pages = corpus.search(ctx.task.content, options.get("pages", STUDY_PAGES))
    room = options.get("max_chars", STUDY_MAX_CHARS)
    parts = []
    for page in pages:
        if room <= 0:
            break
        text = page.text[:room]
        room -= len(text)
        parts.append(f"--- document: {page.document} | page: {page.page} ---\n{text}")
    ctx.log("retrieved", pages=[[p.document, p.page] for p in pages[: len(parts)]])
    return "\n\n".join(parts) if parts else "(no page matched the question)"


def user_message(ctx: HarnessContext) -> str:
    task = ctx.task
    if task.bench == "study":
        return f"{task.instructions}\n\nDocuments:\n\n{study_context(ctx)}\n\nQuestion:\n{task.content}"
    if task.bench == "bugfix":
        files = "\n".join(f"=== {path} ===\n{text}" for path, text in read_project(ctx).items())
        return f"{task.instructions}\n\n{BUGFIX_NOTE}\n\nBug report:\n{task.content}\n\nProject files:\n\n{files}"
    return f"{task.instructions}\n\nPosting:\n{task.content}"


class PromptHarness:
    def run(self, ctx: HarnessContext) -> HarnessResult:
        system = ctx.config.prompt("system", ctx.task.bench).strip()
        messages = [Message("system", system)] if system else []
        messages.append(Message("user", user_message(ctx)))
        reply = ctx.chat(messages)
        if ctx.task.bench != "bugfix":
            return HarnessResult(reply.content)
        for path, content in parse_files(reply.content).items():
            result = ctx.call_tool(ToolCall("write", "write_file", {"path": path, "content": content}))
            if not result.ok:
                ctx.log("write_refused", path=path[:200], why=result.output[:200])
        return HarnessResult()
