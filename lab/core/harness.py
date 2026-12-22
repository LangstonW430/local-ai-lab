"""Loading versioned harness folders: harnesses/<name>/harness.toml plus prompts and hooks."""

from __future__ import annotations

import hashlib
import importlib
import importlib.util
import inspect
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lab.core.config import repo_root
from lab.core.types import Harness


@dataclass(frozen=True)
class HarnessConfig:
    name: str
    version: str
    entry: str  # "package.module:Class" or "hooks.py:Class" inside the harness folder
    benches: tuple[str, ...]
    directory: Path
    max_steps: int = 1
    timeout_s: float = 900.0
    max_tokens: int = 1024
    temperature: float = 0.0
    top_p: float | None = None
    thinking: bool | None = False
    tools: tuple[str, ...] | None = None  # None = every tool the bench offers
    prompts: dict[str, str] = field(default_factory=dict)  # key -> file text
    options: dict[str, Any] = field(default_factory=dict)  # free-form, for hooks
    content_hash: str = ""

    def prompt(self, key: str, bench: str) -> str:
        """prompts["<key>.<bench>"] wins over prompts["<key>"]."""
        return self.prompts.get(f"{key}.{bench}", self.prompts.get(key, ""))


def _hash_directory(directory: Path) -> "hashlib._Hash":
    digest = hashlib.sha256()
    for path in sorted(directory.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            digest.update(path.relative_to(directory).as_posix().encode() + b"\0")
            digest.update(path.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return digest


def _load_class(entry: str, directory: Path) -> type:
    module_name, _, class_name = entry.partition(":")
    if module_name.endswith(".py"):
        path = directory / module_name
        spec = importlib.util.spec_from_file_location(f"harness_{directory.name}_{path.stem}", path)
        if spec is None or spec.loader is None:
            raise ValueError(f"cannot load {path}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    else:
        module = importlib.import_module(module_name)
    return getattr(module, class_name)


def harness_dir(name: str) -> Path:
    return repo_root() / "harnesses" / name


def load_config(name_or_dir: str | Path) -> HarnessConfig:
    directory = Path(name_or_dir)
    if not (directory / "harness.toml").is_file():
        directory = harness_dir(str(name_or_dir))
    path = directory / "harness.toml"
    if not path.is_file():
        raise FileNotFoundError(f"no harness named {name_or_dir!r} (expected {path})")
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    limits, sampling = data.get("limits", {}), data.get("sampling", {})
    prompts: dict[str, str] = {}
    for key, value in data.get("prompts", {}).items():
        if isinstance(value, dict):  # TOML reads `system.bugfix = ...` as a table
            for bench, filename in value.items():
                prompts[f"{key}.{bench}"] = (directory / filename).read_text(encoding="utf-8")
        else:
            prompts[key] = (directory / value).read_text(encoding="utf-8")
    digest = _hash_directory(directory)
    cls = _load_class(data["entry"], directory)
    if not data["entry"].partition(":")[0].endswith(".py"):
        # A change to shared harness code must also change the recorded hash.
        digest.update(Path(inspect.getfile(cls)).read_bytes().replace(b"\r\n", b"\n"))
    tools = data.get("tools")
    return HarnessConfig(
        name=data["name"],
        version=str(data["version"]),
        entry=data["entry"],
        benches=tuple(data["benches"]),
        directory=directory,
        max_steps=limits.get("max_steps", 1),
        timeout_s=limits.get("timeout_s", 900.0),
        max_tokens=limits.get("max_tokens", 1024),
        temperature=sampling.get("temperature", 0.0),
        top_p=sampling.get("top_p"),
        thinking=data.get("thinking", False),
        tools=None if tools is None else tuple(tools),
        prompts=prompts,
        options=data.get("options", {}),
        content_hash=digest.hexdigest(),
    )


def create_harness(config: HarnessConfig) -> Harness:
    return _load_class(config.entry, config.directory)()
