"""llama.cpp server.

Reference (read 2026-12-22), GET /health, GET /props, /v1/chat/completions:
  https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/server/README.md
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlsplit

from lab.clients.openai_compat import request_body, stream_chat
from lab.clients.transport import LOCAL_HOSTS, get_json, warn_if_unencrypted
from lab.core.types import ChatRequest, ChatResponse, ClientError, ServerInfo


def _network_path(path: str) -> bool:
    """A UNC or device path. Merely opening one can send Windows credentials to its host."""
    return path.replace("\\", "/").startswith(("//", "/??/"))


class LlamaCppClient:
    name = "llamacpp"

    def __init__(self, url: str = "http://localhost:8080"):
        self.url = url.rstrip("/")
        warn_if_unencrypted(self.url)
        self._local = urlsplit(self.url).hostname in LOCAL_HOSTS
        self._model_id: str | None = None

    def server_info(self) -> ServerInfo:
        self._model_id = None
        try:
            status, _ = get_json(f"{self.url}/health")
            if status != 200:
                return ServerInfo(self.name, True, detail=f"server is not ready (GET /health: HTTP {status})")
            status, props = get_json(f"{self.url}/props")
            _, listing = get_json(f"{self.url}/v1/models")
        except ClientError as exc:
            return ServerInfo(self.name, False, detail=str(exc))
        if status != 200 or not isinstance(props, dict):
            return ServerInfo(self.name, True, detail=f"GET /props returned HTTP {status}")
        path = props.get("model_path") if isinstance(props.get("model_path"), str) else None
        # The server names the file we hash, so only a local server's local paths are opened.
        openable = bool(path) and self._local and not _network_path(path)
        model_id = None
        try:
            model_id = str(listing["data"][0]["id"])
        except (TypeError, KeyError, IndexError):
            pass
        if path:
            model_id = Path(path).name  # /v1/models may report a full path or an alias
        defaults = props.get("default_generation_settings")
        context = defaults.get("n_ctx") if isinstance(defaults, dict) else None
        build = props.get("build_info")
        self._model_id = model_id
        return ServerInfo(
            client=self.name,
            reachable=True,
            model_id=model_id,
            context_length=context if isinstance(context, int) else None,
            engine="llama.cpp",
            engine_version=build if isinstance(build, str) else None,
            model_path=str(Path(path).resolve()) if openable and Path(path).is_file() else None,
            detail="" if model_id else "server did not report a model",
        )

    def chat(self, request: ChatRequest, timeout_s: float) -> ChatResponse:
        if self._model_id is None:
            info = self.server_info()
            if self._model_id is None:
                raise ClientError(info.detail or "llama.cpp server has no model")
        return stream_chat(f"{self.url}/v1/chat/completions", request_body(request, self._model_id), timeout_s)
