"""Verify and retry.

internships, study: is the reply one JSON object with the keys the instructions name?
bugfix: do the type check and the visible tests pass?

On failure the reason goes back to the model. A passing check does NOT mean the answer is
right: hidden tests and gold labels stay hidden.
"""

import json

from lab.core.context import HarnessContext, strip_thinking
from lab.core.types import HarnessResult, Message, ToolCall

KEYS = {"internships": ("eligible", "deadline", "fit", "reason"), "study": ("answer", "document", "page")}


def format_problem(reply: str, keys: tuple[str, ...]) -> str | None:
    text = strip_thinking(reply)
    start, end = text.find("{"), text.rfind("}")
    try:
        value = json.loads(text[start:end + 1]) if 0 <= start < end else None
    except ValueError as exc:
        return f"the JSON does not parse ({exc})"
    if not isinstance(value, dict):
        return "there is no JSON object"
    missing = [k for k in keys if k not in value]
    return f"keys are missing: {', '.join(missing)}" if missing else None


def project_problem(ctx: HarnessContext) -> str | None:
    typecheck = ctx.call_tool(ToolCall("verify-types", "run_typecheck", {}))
    if not typecheck.output.startswith("Type check passed"):
        return typecheck.output
    tests = ctx.call_tool(ToolCall("verify-tests", "run_tests", {}))
    summary = tests.output.split("\n", 1)[0]
    if " 0 failed, 0 skipped" not in summary or "did not finish" in summary or summary.startswith("0 passed"):
        return tests.output
    return None


class VerifyAndRetry:
    def run(self, ctx: HarnessContext) -> HarnessResult:
        attempts = ctx.config.options.get("attempts", 3)
        if ctx.task.bench == "bugfix":
            return self._bugfix(ctx, attempts)
        return self._answer(ctx, attempts)

    def _start(self, ctx: HarnessContext, extra: str = "") -> list[Message]:
        return [
            Message("system", ctx.config.prompt("system", ctx.task.bench)),
            Message("user", f"{ctx.task.instructions}\n\n{extra}{ctx.task.content}"),
        ]

    def _answer(self, ctx: HarnessContext, attempts: int) -> HarnessResult:
        extra = ""
        if ctx.task.bench == "study":
            pages = ctx.resources["corpus"].search(ctx.task.content, 6)
            extra = "".join(f"--- document: {p.document} | page: {p.page} ---\n{p.text}\n\n" for p in pages)
            extra += "Question:\n"
        messages = self._start(ctx, extra)
        reply = ""
        for attempt in range(attempts):
            reply = ctx.chat(messages).content
            problem = format_problem(reply, KEYS[ctx.task.bench])
            ctx.log("check", attempt=attempt, problem=problem)
            if problem is None:
                break
            messages += [Message("assistant", reply),
                         Message("user", f"Your reply cannot be used: {problem}. Reply again in the required format.")]
        return HarnessResult(reply)

    def _bugfix(self, ctx: HarnessContext, rounds: int) -> HarnessResult:
        messages = self._start(ctx)
        for round_number in range(rounds):
            # Let the model use the tools until it says it is done.
            while True:
                reply = ctx.chat(messages, tools=True)
                messages.append(Message("assistant", reply.content, tool_calls=reply.tool_calls))
                if not reply.tool_calls:
                    break
                for call in reply.tool_calls:
                    result = ctx.call_tool(call)
                    messages.append(Message("tool", result.output, tool_call_id=call.id))
            problem = project_problem(ctx)
            ctx.log("check", attempt=round_number, problem=problem and problem[:500])
            if problem is None:
                break
            messages.append(Message("user", f"A check still fails. Fix it.\n\n{problem}"))
        return HarnessResult()
