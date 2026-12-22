"""A minimal general tool-using agent: call the model, run its tool calls, repeat.

Nothing here knows about TypeScript or bugs. It does handle:
- bad arguments and unknown tools (the tool layer answers with an error the model reads);
- the same call repeated with nothing changed in between;
- a growing history (old tool output is dropped in large, infrequent steps, because every
  trim makes the engine re-read the prompt);
- the step limit: after the last allowed reply its tool calls still run, then the harness
  returns, so the workspace is graded as it stands.

This module is part of the recorded harness hash, so it imports nothing else from
lab.harnesses.
"""

from __future__ import annotations

import json
from dataclasses import replace

from lab.core.context import HarnessContext
from lab.core.types import ContextOverflow, HarnessResult, Message, ToolCall

HISTORY_CHARS = 60_000  # about 20k tokens, leaving room for the reply in a 32k context
KEEP_RECENT = 4  # tool results never trimmed
MAX_SKIPPED = 4  # skipped repeats in a row before giving up
WRITERS = ("edit_file", "write_file")
DROPPED = "[older output removed to save context; call the tool again if you need it]"
CUT_OFF = "Your reply was cut off before any tool call. Continue, using the tools."


def size(messages: list[Message]) -> int:
    return sum(len(m.content) + sum(len(c.raw_arguments or json.dumps(c.arguments)) for c in m.tool_calls)
               for m in messages)


def _short_call(call: ToolCall) -> ToolCall:
    if call.arguments is None:
        return replace(call, raw_arguments="")
    arguments = {
        k: "[removed]" if isinstance(v, str) and len(v) > 200 and k in ("content", "old_text", "new_text") else v
        for k, v in call.arguments.items()
    }
    return replace(call, arguments=arguments, raw_arguments=json.dumps(arguments))


def trim(messages: list[Message], budget: int, keep_recent: int = KEEP_RECENT) -> list[Message]:
    """Over budget: drop old tool output, oldest first, down to 60% of the budget."""
    if size(messages) <= budget:
        return messages
    out = list(messages)
    tool_rows = [i for i, m in enumerate(out) if m.role == "tool"]
    protected = tool_rows[-keep_recent:] if keep_recent else []
    first_protected = protected[0] if protected else len(out)
    for index, message in enumerate(out):
        if size(out) <= budget * 0.6 or index >= first_protected:
            break
        if message.role == "tool" and len(message.content) > len(DROPPED):
            out[index] = replace(message, content=DROPPED)
        elif message.tool_calls:
            out[index] = replace(message, tool_calls=tuple(_short_call(c) for c in message.tool_calls))
    return out


class ToolAgent:
    def run(self, ctx: HarnessContext) -> HarnessResult:
        options = ctx.config.options
        budget = options.get("history_chars", HISTORY_CHARS)
        keep = options.get("keep_recent", KEEP_RECENT)
        system = ctx.config.prompt("system", ctx.task.bench).strip()
        messages = [Message("system", system)] if system else []
        messages.append(Message("user", f"{ctx.task.instructions}\n\n{ctx.task.content}"))

        seen: dict[str, int] = {}  # call signature -> times made since the last change
        changes = skipped = 0
        overflowed = False
        while ctx.metrics.steps < ctx.config.max_steps:
            messages = trim(messages, budget, keep)
            try:
                reply = ctx.chat(messages, tools=True)
            except ContextOverflow:
                if overflowed:
                    raise
                overflowed = True
                budget = max(1, size(messages) // 2)
                keep = 1
                ctx.log("overflow_trim", budget=budget)
                continue
            messages.append(Message("assistant", reply.content, tool_calls=reply.tool_calls))
            if not reply.tool_calls:
                if reply.finish_reason == "length":
                    messages.append(Message("user", CUT_OFF))
                    continue
                return HarnessResult(reply.content)
            for call in reply.tool_calls:
                signature = f"{changes}|{call.name}|{json.dumps(call.arguments, sort_keys=True)}|{call.raw_arguments if call.arguments is None else ''}"
                seen[signature] = count = seen.get(signature, 0) + 1
                if count > 2:
                    skipped += 1
                    output = "Skipped: you already made this exact call twice and nothing changed. Try something else."
                else:
                    skipped = 0
                    result = ctx.call_tool(call)
                    output = result.output
                    if result.ok and call.name in WRITERS:
                        changes += 1
                    if count == 2:
                        output += "\n[note: you made this exact call before and nothing has changed since]"
                messages.append(Message("tool", output, tool_call_id=call.id))
            if skipped >= MAX_SKIPPED:
                ctx.log("stopped", why="repeated calls")
                return HarnessResult()
        ctx.log("stopped", why="step limit")
        return HarnessResult()
