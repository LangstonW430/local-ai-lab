"""Baseline 4: the Pi coding agent (an existing, general agent) on the lab's model.

What Pi keeps: its agent loop, system prompt, context compaction and argument checking.
What the lab replaces:
- the model: Pi talks to a proxy on 127.0.0.1 that turns each request into ctx.chat(), so
  sampling, seed, limits, token counts and the transcript match every other harness;
- the tools: Pi's own are off; the extension forwards each tool call to ctx.call_tool().

Confinement: Pi runs under `node --permission` with no child processes, native addons or
workers, can read only its own install and an empty temporary folder, and never gets a path
to the task copy. Its HOME and config folder are that temporary folder and its environment
holds no secrets. Node does not restrict the network.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from lab.clients.openai_compat import parse_arguments
from lab.core.config import repo_root, work_root
from lab.core.context import HarnessContext, LimitReached
from lab.core.types import (
    ContextOverflow,
    ErrorType,
    HarnessResult,
    Message,
    ToolCall,
    ToolSpec,
)
from lab.tools.fsutil import safe_rmtree
from lab.tools.sandbox import SandboxError, _pid_alive

PACKAGE = "@earendil-works/pi-coding-agent"
INSTALL = "npm ci --ignore-scripts --prefix lab/harnesses/pi_node"
MODEL = "lab-model"
MAX_BODY = 20_000_000
PING_S = 5.0


def pi_home() -> Path:
    return repo_root() / "lab" / "harnesses" / "pi_node"


def _text(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text")
    return ""


# Pi's prompt points at its own documentation by absolute path. No tool can read it, and the
# paths differ between machines, so it is removed before the model sees the prompt.
_PI_DOCS = re.compile(r"\n*<docs>.*?</docs>", re.DOTALL)


def to_messages(wire: list) -> list[Message]:
    messages: list[Message] = []
    for item in wire:
        role = item.get("role")
        if role in ("system", "developer"):
            # Chat templates accept a system message only at the start.
            role = "system" if all(m.role == "system" for m in messages) else "user"
        calls = tuple(
            ToolCall(
                str(c.get("id", "")), str(c.get("function", {}).get("name", "")),
                parse_arguments(str(c.get("function", {}).get("arguments", ""))),
                str(c.get("function", {}).get("arguments", "")),
            )
            for c in item.get("tool_calls") or ()
        )
        content = _text(item.get("content"))
        if role == "system":
            content = _PI_DOCS.sub("", content)
        messages.append(Message(role, content, calls, item.get("tool_call_id")))
    return messages


def to_specs(wire: list) -> tuple[ToolSpec, ...]:
    return tuple(
        ToolSpec(t["function"]["name"], t["function"].get("description", ""), t["function"].get("parameters", {}))
        for t in wire
        if isinstance(t, dict) and isinstance(t.get("function"), dict)
    )


class Bridge:
    """What the proxy threads share. One lock: ctx is not made for parallel use."""

    def __init__(self, ctx: HarnessContext):
        self.ctx = ctx
        self.token = secrets.token_urlsafe(24)
        self.lock = threading.Lock()
        self.stop = threading.Event()  # set when Pi must be ended
        self.fatal: BaseException | None = None
        self.overflow: ContextOverflow | None = None
        self.closed = False
        self.calls = 0  # model calls attempted

    def chat(self, body: dict):
        with self.lock:
            if self.closed or self.fatal is not None:
                raise RuntimeError("the run is over")
            self.calls += 1
            try:
                response = self.ctx.chat(to_messages(body["messages"]), tools=to_specs(body.get("tools") or []))
            except ContextOverflow as exc:
                self.overflow = exc  # Pi may compact and try again
                raise
            except BaseException as exc:
                self.fatal = exc
                self.stop.set()
                raise
            self.overflow = None
            return response

    def call_tool(self, body: dict) -> dict:
        arguments = body.get("arguments")
        with self.lock:
            if self.closed or self.fatal is not None:
                return {"ok": False, "output": "the run is over"}
            try:
                result = self.ctx.call_tool(ToolCall(
                    str(body.get("id", "")), str(body.get("name", "")),
                    arguments if isinstance(arguments, dict) else None,
                ))
            except BaseException as exc:
                self.fatal = exc
                self.stop.set()
                return {"ok": False, "output": "the run is over"}
            return {"ok": result.ok, "output": result.output}


def _chunks(response) -> list[dict]:
    base = {"id": "lab", "object": "chat.completion.chunk", "created": 0, "model": MODEL}

    def choice(delta: dict, finish: str | None = None) -> dict:
        return {**base, "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}

    out = [choice({"role": "assistant", "content": response.content})]
    for index, call in enumerate(response.tool_calls):
        arguments = call.raw_arguments or json.dumps(call.arguments if call.arguments is not None else {})
        out.append(choice({"tool_calls": [{
            "index": index, "id": call.id, "type": "function",
            "function": {"name": call.name, "arguments": arguments},
        }]}))
    out.append(choice({}, response.finish_reason or ("tool_calls" if response.tool_calls else "stop")))
    prompt, completion = response.usage.prompt_tokens, response.usage.completion_tokens
    if prompt is not None and completion is not None:
        usage = {"prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": prompt + completion}
        out.append({**base, "choices": [], "usage": usage})
    return out


def _error(exc: BaseException) -> tuple[int, dict]:
    if isinstance(exc, ContextOverflow):
        # Pi recognises this wording and answers by compacting its history.
        return 400, {"error": {"message": "This model's maximum context length was exceeded",
                               "code": "context_length_exceeded"}}
    return 400, {"error": {"message": "lab: the run has ended", "code": "lab_stop"}}


def make_handler(bridge: Bridge):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: object) -> None:
            pass

        def _json(self, status: int, value: object) -> None:
            data = json.dumps(value).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self) -> None:
            try:
                length = int(self.headers.get("Content-Length", 0))
                if self.headers.get("Authorization") != f"Bearer {bridge.token}" or not 0 <= length <= MAX_BODY:
                    self._json(401, {"error": {"message": "unauthorised"}})
                    return
                body = json.loads(self.rfile.read(length) or b"{}")
                if self.path == "/lab/tools":
                    self._json(200, [
                        {"name": s.name, "description": s.description, "parameters": s.parameters}
                        for s in bridge.ctx.tool_specs()
                    ])
                elif self.path == "/lab/call":
                    self._json(200, bridge.call_tool(body))
                elif self.path == "/v1/chat/completions":
                    self._completion(body)
                else:
                    self._json(404, {"error": {"message": "not found"}})
            except OSError:
                pass  # Pi was killed while we were replying

        def _completion(self, body: dict) -> None:
            box: dict = {}

            def work() -> None:
                try:
                    box["response"] = bridge.chat(body)
                except BaseException as exc:
                    box["error"] = exc

            worker = threading.Thread(target=work, daemon=True)
            worker.start()
            worker.join(1.0)
            if "error" in box:
                self._json(*_error(box["error"]))
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            while worker.is_alive():  # a CPU model can take minutes; keep the stream open
                self.wfile.write(b": waiting\n\n")
                self.wfile.flush()
                worker.join(PING_S)
            if "error" in box:
                events = [_error(box["error"])[1]]
            else:
                events = _chunks(box["response"])
            for event in events:
                self.wfile.write(f"data: {json.dumps(event)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")

    return Handler


def installed_version() -> str | None:
    manifest = pi_home() / "node_modules" / PACKAGE / "package.json"
    if not manifest.is_file():
        return None
    return json.loads(manifest.read_text(encoding="utf-8"))["version"]


def command(ctx: HarnessContext, node: str, temp: Path, extension: Path) -> list[str]:
    modules = pi_home() / "node_modules"
    entry = modules / PACKAGE / "dist" / "bundle" / "cli.js"
    readable = [f"{os.path.realpath(folder)}{os.sep}*" for folder in (pi_home(), temp, extension.parent)]
    # At start-up Pi asks whether `.agents/skills` exists in each folder above its working
    # folder and crashes if it may not ask. It loads none of them (--no-skills).
    readable += [str(parent / ".agents" / "skills") for parent in (temp, *temp.parents)]
    return [
        node, "--permission",
        *[f"--allow-fs-read={path}" for path in readable],
        f"--allow-fs-write={temp}{os.sep}*",
        str(entry),
        "--mode", "json", "--offline", "--no-session", "--no-approve",
        "--no-extensions", "-e", str(extension),
        "--no-skills", "--no-prompt-templates", "--no-themes", "--no-context-files", "--no-mcp",
        "--no-builtin-tools", "--tools", ",".join(s.name for s in ctx.tool_specs()),
        "--provider", "lab", "--model", MODEL, "--thinking", "off",
    ]


def write_config(ctx: HarnessContext, agent_dir: Path, url: str, token: str) -> None:
    window = ctx.config.options.get("context_window", 32768)
    models = {"providers": {"lab": {
        "baseUrl": f"{url}/v1", "apiKey": token, "api": "openai-completions",
        "compat": {"supportsDeveloperRole": False, "supportsReasoningEffort": False},
        "models": [{"id": MODEL, "contextWindow": window, "maxTokens": ctx.config.max_tokens}],
    }}}
    settings = {
        "retry": {"enabled": False},
        "compaction": {
            "enabled": True,
            "reserveTokens": ctx.config.max_tokens + 1024,
            "keepRecentTokens": ctx.config.options.get("keep_recent_tokens", 8000),
        },
        "httpIdleTimeoutMs": "disabled",
        "enableInstallTelemetry": False,
    }
    agent_dir.mkdir(parents=True)
    (agent_dir / "models.json").write_text(json.dumps(models), encoding="utf-8")
    (agent_dir / "settings.json").write_text(json.dumps(settings), encoding="utf-8")


def environment(temp: Path, agent_dir: Path, url: str, token: str) -> dict[str, str]:
    """Nothing is inherited except what Windows needs to start a process."""
    env = {k: os.environ[k] for k in ("SystemRoot", "SYSTEMROOT", "windir") if k in os.environ}
    home = str(temp / "home")
    env.update({
        "HOME": home, "USERPROFILE": home, "APPDATA": home, "LOCALAPPDATA": home,
        "TEMP": str(temp), "TMP": str(temp), "PATH": "",
        "PI_CODING_AGENT_DIR": str(agent_dir), "PI_OFFLINE": "1", "PI_SKIP_VERSION_CHECK": "1",
        "LAB_BRIDGE_URL": url, "LAB_BRIDGE_TOKEN": token,
    })
    return env


def _drain(stream, keep: list[bytes]) -> None:
    size = 0
    for line in iter(stream.readline, b""):
        keep.append(line[:20_000])
        size += len(keep[-1])
        while size > 200_000 and len(keep) > 1:
            size -= len(keep.pop(0))


def sweep_stale(root: Path) -> None:
    """Remove pi-* folders left by processes that died (as the sandbox does for run-*)."""
    for path in root.glob("pi-*"):
        try:
            owner = path / "owner"
            if owner.is_file():
                if _pid_alive(int(owner.read_text())):
                    continue
            elif time.time() - path.stat().st_mtime < 3600:
                continue
            safe_rmtree(path)
        except (OSError, ValueError):
            continue  # someone else is using or removing it


class PiHarness:
    def run(self, ctx: HarnessContext) -> HarnessResult:
        node = shutil.which("node")
        wanted = ctx.config.options["pi_version"]
        found = installed_version()
        # A broken setup is the lab's fault, not a result for the model.
        if not node:
            raise SandboxError("node is not on PATH")
        if found != wanted:
            raise SandboxError(f"Pi {wanted} is needed, found {found}. Run: {INSTALL}")

        root = work_root()
        root.mkdir(parents=True, exist_ok=True)
        sweep_stale(root)
        temp = Path(os.path.realpath(tempfile.mkdtemp(prefix="pi-", dir=root)))
        (temp / "owner").write_text(str(os.getpid()))
        bridge = Bridge(ctx)
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(bridge))
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            return self._run_pi(ctx, bridge, node, temp, f"http://127.0.0.1:{server.server_address[1]}")
        finally:
            # Wait for a call that is still running, then refuse any later one.
            if bridge.lock.acquire(timeout=max(1.0, ctx.time_left() + 5)):
                bridge.closed = True
                bridge.lock.release()
            bridge.closed = True
            server.shutdown()
            server.server_close()
            try:
                safe_rmtree(temp)
            except OSError:
                pass

    def _run_pi(self, ctx, bridge: Bridge, node: str, temp: Path, url: str) -> HarnessResult:
        agent_dir, cwd = temp / "agent", temp / "cwd"  # cwd is empty: files only via the bridge
        cwd.mkdir()
        (temp / "home").mkdir()
        write_config(ctx, agent_dir, url, bridge.token)
        extension = ctx.config.directory.resolve() / "extension.ts"
        prompt = f"{ctx.task.instructions}\n\n{ctx.task.content}"
        process = subprocess.Popen(
            command(ctx, node, temp, extension), cwd=cwd, env=environment(temp, agent_dir, url, bridge.token),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        out: list[bytes] = []
        err: list[bytes] = []
        readers = [threading.Thread(target=_drain, args=(s, k), daemon=True)
                   for s, k in ((process.stdout, out), (process.stderr, err))]
        for reader in readers:
            reader.start()
        try:
            try:
                process.stdin.write(prompt.encode("utf-8"))
                process.stdin.close()
            except OSError:
                pass  # it exited at once; reported below
            while process.poll() is None and not bridge.stop.is_set() and ctx.time_left() > 0:
                time.sleep(0.05)
            ended_alone = process.poll() is not None
        finally:
            if process.poll() is None:
                process.kill()  # it cannot have children: --permission forbids them
            process.wait()
            for reader in readers:
                reader.join(5)
            process.stdout.close()
            process.stderr.close()

        stderr = b"".join(err).decode("utf-8", errors="replace")[-3000:]
        ctx.log("pi_exit", code=process.returncode, ended_alone=ended_alone, stderr=stderr,
                stdout_tail=b"".join(out).decode("utf-8", errors="replace")[-3000:])
        if isinstance(bridge.fatal, LimitReached) and bridge.fatal.error_type == ErrorType.STEP_LIMIT:
            ctx.log("stopped", why="step limit")
            return HarnessResult()  # as in `agent`: the workspace is graded as it stands
        if bridge.fatal is not None:
            raise bridge.fatal
        ctx.check_limits()
        if bridge.overflow is not None:
            raise bridge.overflow
        if bridge.calls == 0:
            raise SandboxError(f"Pi exited with code {process.returncode} before calling the model: {stderr[-500:]}")
        if process.returncode != 0:
            raise RuntimeError(f"Pi exited with code {process.returncode}: {stderr[-500:]}")
        return HarnessResult()
