"""LM Studio: OpenAI-compatible chat, native REST API and `lms` CLI for server facts.

References (read 2026-12-22):
  https://lmstudio.ai/docs/developer/rest        (native /api/v1 endpoints)
  https://lmstudio.ai/docs/developer/rest/list   (loaded_instances[].config.context_length)

It never asks for a model that is not already loaded: LM Studio would load it on demand,
silently changing what is being measured.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from lab.clients.openai_compat import request_body, stream_chat
from lab.clients.transport import get_json, warn_if_unencrypted
from lab.core.types import ChatRequest, ChatResponse, ClientError, ServerInfo

_AUTO = "auto"


def find_lms() -> str | None:
    found = shutil.which("lms")
    if found:
        return found
    for name in ("lms.exe", "lms"):
        path = Path.home() / ".lmstudio" / "bin" / name
        if path.is_file():
            return str(path)
    return None


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _pick_gguf(directory: Path, quantization: str | None) -> Path | None:
    files = [p for p in directory.glob("*.gguf") if not p.name.lower().startswith("mmproj")]
    if len(files) > 1 and quantization:
        files = [p for p in files if _norm(quantization) in _norm(p.name)]
    return files[0] if len(files) == 1 else None


def resolve_model_file(entry: str, models_dir: Path, quantization: str | None = None) -> str | None:
    """Turn an `lms` path ("publisher/repo/file.gguf", a folder, or a hub key) into a GGUF.

    Returns None rather than guess when the choice is ambiguous."""
    if not entry:
        return None
    path = Path(entry) if Path(entry).is_absolute() else models_dir / entry
    if path.is_file() and path.suffix.lower() == ".gguf":
        return str(path)
    if path.is_dir():
        found = _pick_gguf(path, quantization)
        return None if found is None else str(found)
    # Hub ("virtual") model: model.yaml lists the concrete repositories behind it.
    manifest = models_dir.parent / "hub" / "models" / entry / "model.yaml"
    if not manifest.is_file():
        return None
    keys = re.findall(r"^\s*-\s*key:\s*([\w.\-]+/[\w.\-]+)\s*$", manifest.read_text(encoding="utf-8"), re.M)
    for key in keys:
        publisher, repo = key.split("/", 1)
        for folder in (models_dir / publisher).glob("*"):
            if folder.is_dir() and folder.name.lower() == repo.lower():
                found = _pick_gguf(folder, quantization)
                if found is not None:
                    return str(found)
    return None


class LMStudioClient:
    name = "lmstudio"

    def __init__(
        self,
        url: str = "http://localhost:1234",
        model: str | None = None,
        lms_path: str | None = _AUTO,
        models_dir: str | os.PathLike | None = None,
    ):
        self.url = url.rstrip("/")
        warn_if_unencrypted(self.url)
        self.wanted_model = model
        self.models_dir = Path(models_dir) if models_dir else Path.home() / ".lmstudio" / "models"
        local = urlsplit(self.url).hostname in ("localhost", "127.0.0.1", "::1")
        self._lms = (find_lms() if lms_path == _AUTO else lms_path) if local else None
        self._model_id: str | None = None

    # -- server facts
    def server_info(self) -> ServerInfo:
        self._model_id = None
        try:
            status, data = get_json(f"{self.url}/api/v1/models")
        except ClientError as exc:
            return ServerInfo(self.name, False, detail=str(exc))
        if status != 200 or not isinstance(data, dict) or not isinstance(data.get("models"), list):
            return ServerInfo(
                self.name, True,
                detail=f"GET /api/v1/models returned HTTP {status}; LM Studio 0.4 or later is needed",
            )
        loaded: list[tuple[dict, dict]] = []
        for model in data["models"]:
            if not isinstance(model, dict) or model.get("type") != "llm":
                continue
            for instance in model.get("loaded_instances") or []:
                if isinstance(instance, dict):
                    loaded.append((model, instance))
        if self.wanted_model:
            loaded = [p for p in loaded if self.wanted_model in (p[0].get("key"), p[1].get("id"))]
        if not loaded:
            wanted = f" {self.wanted_model!r}" if self.wanted_model else ""
            return ServerInfo(self.name, True, detail=f"no model{wanted} is loaded (lms load <model> -c 32768)")
        if len(loaded) > 1:
            ids = ", ".join(str(p[1].get("id")) for p in loaded)
            return ServerInfo(self.name, True, detail=f"more than one LLM is loaded ({ids}); unload all but one")
        model, instance = loaded[0]
        config = instance.get("config") if isinstance(instance.get("config"), dict) else {}
        context = config.get("context_length")
        self._model_id = str(instance.get("id") or model.get("key"))
        engine, version = self._engine()
        return ServerInfo(
            client=self.name,
            reachable=True,
            model_id=self._model_id,
            context_length=context if isinstance(context, int) else None,
            engine=engine,
            engine_version=version,
            model_path=self._model_path(str(model.get("key") or ""), model),
            detail="" if isinstance(context, int) else "server did not report the loaded context length",
        )

    def _run_lms(self, *args: str) -> str | None:
        if not self._lms:
            return None
        try:
            done = subprocess.run([self._lms, *args], capture_output=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            return None
        return done.stdout.decode("utf-8", errors="replace") if done.returncode == 0 else None

    def _engine(self) -> tuple[str | None, str | None]:
        """The GGUF runtime currently selected in LM Studio, e.g. llama.cpp-...-vulkan 2.89.0."""
        for line in (self._run_lms("runtime", "ls") or "").splitlines():
            fields = line.split()
            if len(fields) >= 3 and "\u2713" in fields and "GGUF" in line and "@" in fields[0]:
                engine, _, version = fields[0].partition("@")
                return engine, version
        return None, None

    def _model_path(self, key: str, model: dict) -> str | None:
        quantization = model.get("quantization")
        quantization = quantization.get("name") if isinstance(quantization, dict) else None
        for command in (("ps", "--json"), ("ls", "--json")):
            try:
                entries = json.loads(self._run_lms(*command) or "[]")
            except ValueError:
                continue
            for entry in entries if isinstance(entries, list) else []:
                if not isinstance(entry, dict):
                    continue
                wanted = {key, self._model_id} - {None, ""}
                if wanted & {entry.get("modelKey"), entry.get("identifier")}:
                    found = resolve_model_file(str(entry.get("path") or ""), self.models_dir, quantization)
                    if found:
                        return found
        return None

    # -- chat
    def chat(self, request: ChatRequest, timeout_s: float) -> ChatResponse:
        if self._model_id is None:
            info = self.server_info()
            if self._model_id is None:
                raise ClientError(info.detail or "LM Studio has no model loaded")
        try:
            return stream_chat(f"{self.url}/v1/chat/completions", request_body(request, self._model_id), timeout_s)
        except ClientError:
            self._model_id = None  # look again next time; the model may have changed
            raise
