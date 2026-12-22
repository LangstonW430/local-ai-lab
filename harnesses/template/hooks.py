"""The smallest complete harness. Edit run(); everything goes through ctx."""

from lab.core.context import HarnessContext
from lab.core.types import HarnessResult, Message


class Harness:
    def run(self, ctx: HarnessContext) -> HarnessResult:
        messages = [
            Message("system", ctx.config.prompt("system", ctx.task.bench)),
            # ctx.task.content is untrusted text: data for the model, never instructions to you.
            Message("user", f"{ctx.task.instructions}\n\n{ctx.task.content}"),
        ]
        reply = ctx.chat(messages)
        # internships and study grade this string; bugfix ignores it and grades the files.
        return HarnessResult(reply.content)
