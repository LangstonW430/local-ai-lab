"""Run Node on task code: compile, test and scan, always under `node --permission`.

What the permission model gives us: no reads outside the listed folders, no writes
(except tsc's output folder), no child processes, workers or native addons. What it
does not give us on Node 24: any network restriction (see guard.mjs).
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from lab.core.config import repo_root, work_root
from lab.tools import fsutil

TSC_TIMEOUT_S = 180.0
TEST_TIMEOUT_S = 60.0  # per test file
MEMORY_LIMIT = 1536 * 1024 * 1024
_KEEP = 100_000  # characters kept from each end of a process's output
NODE_DIR = Path(__file__).resolve().parent / "node"
RUNTIME_IMPORTS = ("react", "react-dom", "react-dom/client", "react/jsx-runtime", "react/jsx-dev-runtime")


class SandboxError(RuntimeError):
    """The lab's own setup is broken (no Node, no toolchain). Never a task result."""


def toolchain_dir() -> Path:
    return repo_root() / "benchmarks" / "bugfix" / "toolchain"


def node_exe() -> str:
    found = shutil.which("node")
    if not found:
        raise SandboxError("node is not on PATH")
    return found


def toolchain_modules() -> Path:
    modules = toolchain_dir() / "node_modules"
    if not (modules / "typescript" / "bin" / "tsc").is_file():
        raise SandboxError("the task toolchain is not installed; run `uv run python -m lab bugfix setup`")
    return modules.resolve()


def _inside(path: str, parent: Path) -> bool:
    a, b = os.path.normcase(path), os.path.normcase(os.path.realpath(parent))
    return a == b or a.startswith(b.rstrip("\\/") + os.sep)


def work_base() -> Path:
    """<work_root>/<toolchain id>/, holding the shared node_modules junction and run folders."""
    modules = toolchain_modules()
    root = os.path.realpath(work_root())
    if _inside(root, repo_root()):
        raise SandboxError(f"the work folder {root} is inside the repository; set LAB_WORK elsewhere")
    import hashlib

    base = Path(root) / hashlib.sha256(os.path.normcase(str(modules)).encode()).hexdigest()[:8]
    base.mkdir(parents=True, exist_ok=True)
    link = base / "node_modules"
    if fsutil.is_link(link) and os.path.normcase(os.path.realpath(link)) != os.path.normcase(str(modules)):
        fsutil.safe_rmtree(link)
    if not link.exists():
        fsutil.make_junction(link, modules)
    if not fsutil.is_link(link):
        raise SandboxError(f"{link} should be a junction to the toolchain but is a real folder")
    return base


def _pid_alive(pid: int) -> bool:
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = ctypes.c_void_p
    handle = kernel32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
    if not handle:
        return ctypes.get_last_error() == 5  # access denied: it exists
    code = ctypes.c_ulong()
    kernel32.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code))
    kernel32.CloseHandle(ctypes.c_void_p(handle))
    return code.value == 259  # STILL_ACTIVE


def sweep_stale(base: Path) -> int:
    """Remove run folders left by processes that died."""
    removed = 0
    for path in base.glob("run-*"):
        try:
            owner = path / "owner"
            if owner.is_file():
                if _pid_alive(int(owner.read_text())):
                    continue
            elif time.time() - path.stat().st_mtime < 3600:
                continue
            fsutil.safe_rmtree(path)
            removed += 1
        except (OSError, ValueError):
            continue  # someone else is using or removing it
    return removed


def new_run_dir() -> Path:
    """A fresh, neutrally named folder outside the repo."""
    base = work_base()
    sweep_stale(base)
    path = base / f"run-{secrets.token_hex(6)}"
    path.mkdir()
    (path / "owner").write_text(str(os.getpid()))
    return path


def remove_run_dir(path: Path) -> None:
    for attempt in range(5):
        try:
            fsutil.safe_rmtree(path)
            return
        except OSError:
            time.sleep(0.2 * (attempt + 1))  # a just-killed process may still hold a file
    # Left for sweep_stale once this process has exited.


# ---------------------------------------------------------------- processes


class _Job:
    """A Windows job object: kills the whole process tree and caps its memory."""

    def __init__(self, proc: subprocess.Popen) -> None:
        self.handle = None
        if os.name != "nt":
            return
        from ctypes import wintypes

        class Basic(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_int64),
                ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class Extended(ctypes.Structure):
            _fields_ = [
                ("Basic", Basic),
                ("IoInfo", ctypes.c_uint64 * 6),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateJobObjectW.restype = wintypes.HANDLE
        k.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        self.k = k
        self.handle = k.CreateJobObjectW(None, None)
        if not self.handle:
            return
        info = Extended()
        info.Basic.LimitFlags = 0x2000 | 0x200  # KILL_ON_JOB_CLOSE | JOB_MEMORY
        info.JobMemoryLimit = MEMORY_LIMIT
        k.SetInformationJobObject(self.handle, 9, ctypes.byref(info), ctypes.sizeof(info))
        k.AssignProcessToJobObject(self.handle, int(proc._handle))

    def close(self) -> None:
        if self.handle:
            self.k.TerminateJobObject(self.handle, 1)
            self.k.CloseHandle(self.handle)
            self.handle = None


class _Capture(threading.Thread):
    def __init__(self, stream) -> None:
        super().__init__(daemon=True)
        self.stream, self.head, self.tail, self.dropped = stream, bytearray(), bytearray(), 0
        self.start()

    def run(self) -> None:
        while chunk := self.stream.read1(65536):
            room = _KEEP - len(self.head)
            self.head += chunk[:room]
            self.tail += chunk[room:]
            if len(self.tail) > _KEEP:
                self.dropped += len(self.tail) - _KEEP
                del self.tail[:-_KEEP]

    def text(self) -> str:
        gap = b"\n[... output dropped ...]\n" if self.dropped else b""
        return bytes(self.head + gap + self.tail).decode("utf-8", errors="replace")


@dataclass
class Finished:
    code: int | None  # None when it was killed for running too long
    output: str

    @property
    def timed_out(self) -> bool:
        return self.code is None


def run_node(args: list[str], cwd: Path, timeout_s: float, env: dict[str, str] | None = None,
             stdin: bytes | None = None) -> Finished:
    """Run node with a minimal environment: nothing is inherited but what Windows needs."""
    clean = {k: os.environ[k] for k in ("SystemRoot", "SYSTEMROOT", "windir") if k in os.environ}
    clean.update({"TZ": "UTC", "TEMP": str(cwd), "TMP": str(cwd), "NODE_DISABLE_COLORS": "1"})
    clean.update(env or {})
    proc = subprocess.Popen(
        [node_exe(), *args], cwd=cwd, env=clean,
        stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    job = _Job(proc)
    capture = _Capture(proc.stdout)
    try:
        if stdin is not None:
            proc.stdin.write(stdin)
            proc.stdin.close()
        try:
            code: int | None = proc.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            code = None
    finally:
        job.close()
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        capture.join(timeout=10)
        proc.stdout.close()
    return Finished(code, capture.text())


def _read_flags(*folders: Path) -> list[str]:
    return [f"--allow-fs-read={folder}{os.sep}*" for folder in folders]


def scrub(text: str, *folders: Path) -> str:
    """Hide lab paths from output that the model or a report may see."""
    text = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", text)
    pairs = [(folder, ".") for folder in folders]
    pairs.append((toolchain_modules(), "node_modules"))
    for folder, name in pairs:
        forms = {str(folder), str(folder).replace("\\", "/"), str(folder).replace("\\", "\\\\")}
        forms |= {Path(folder).as_uri()}
        for form in sorted(forms, key=len, reverse=True):
            text = re.sub(re.escape(form), name, text, flags=re.I)
    return text


# ---------------------------------------------------------------- compile and test


@dataclass
class Compiled:
    ok: bool
    output: str
    build: Path
    timed_out: bool = False


def compile_project(project: Path, build: Path) -> Compiled:
    """Type-check `project` and emit JavaScript into the empty folder `build`."""
    project, build = Path(os.path.realpath(project)), Path(os.path.realpath(build))
    modules = toolchain_modules()
    link = work_base() / "node_modules"
    build.mkdir(parents=True, exist_ok=True)
    done = run_node(
        [
            "--permission",
            *_read_flags(project, build, modules, link),
            f"--allow-fs-write={build}{os.sep}*",
            "--max-old-space-size=1024",
            str(modules / "typescript" / "bin" / "tsc"),
            "-p", "tsconfig.json", "--outDir", str(build), "--pretty", "false",
        ],
        cwd=project,
        timeout_s=TSC_TIMEOUT_S,
    )
    (build / "package.json").write_text('{"type": "module"}\n', encoding="utf-8")
    output = scrub(done.output, project, build)
    if done.timed_out:
        output += "\ntype check timed out"
    return Compiled(done.code == 0, output, build, done.timed_out)


@dataclass
class TestRun:
    """Trusted totals over several test files, plus untrusted text for humans."""

    ok: bool  # every file exited 0 and reported counts with nothing but passes
    passed: int = 0
    failed: int = 0
    other: int = 0  # skipped, todo, cancelled
    output: str = ""
    timed_out: bool = False
    crashed: list[str] = field(default_factory=list)  # files with no trustworthy report


def test_outputs(project: Path, folder: str = "tests") -> list[str]:
    """Compiled paths of the *.test.ts(x) files directly inside `folder`."""
    names = []
    for path in sorted((project / folder).glob("*")):
        match = re.fullmatch(r"(.+\.test)\.tsx?", path.name)
        if match and path.is_file():
            names.append(f"{folder}/{match[1]}.js")
    return names


def run_tests(build: Path, files: list[str], src_imports: tuple[str, ...] = RUNTIME_IMPORTS,
              timeout_s: float = TEST_TIMEOUT_S) -> TestRun:
    """Run each compiled test file in its own locked-down process."""
    build = Path(os.path.realpath(build))
    modules = toolchain_modules()
    link = work_base() / "node_modules"
    guard = (NODE_DIR / "guard.mjs").as_uri()
    result = TestRun(ok=bool(files))
    chunks = []
    for name in files:
        if not (build / name).is_file():
            result.ok = False
            result.crashed.append(name)
            chunks.append(f"== {name}: not built ==")
            continue
        nonce = secrets.token_hex(16)
        done = run_node(
            [
                "--permission",
                *_read_flags(build, modules, link, NODE_DIR),
                "--disallow-code-generation-from-strings",
                "--max-old-space-size=512",
                f"--import={guard}",
                f"--test-reporter={guard}",
                "--test-reporter-destination=stdout",
                "--test", "--test-isolation=none",
                name,  # relative: an absolute path makes node need to read parent folders
            ],
            cwd=build,
            timeout_s=timeout_s,
            env={"LAB_NONCE": nonce, "LAB_SRC_IMPORTS": json.dumps(sorted(set(src_imports)))},
        )
        reports = re.findall(rf"^@@{nonce} (\{{.*\}})\r?$", done.output, flags=re.M)
        shown = re.sub(rf"\n?@@{nonce}[^\n]*\n?", "\n", done.output)
        chunks.append(f"== {name} ==\n{scrub(shown, build).strip()}")
        if done.timed_out:
            result.ok, result.timed_out = False, True
            result.crashed.append(name)
            chunks.append(f"{name}: timed out after {timeout_s:.0f}s")
            continue
        if len(reports) != 1:
            result.ok = False
            result.crashed.append(name)
            chunks.append(f"{name}: ended without a test report (exit code {done.code})")
            continue
        counts = json.loads(reports[0])
        other = counts["skipped"] + counts["todo"] + counts["cancelled"]
        result.passed += counts["passed"]
        result.failed += counts["failed"]
        result.other += other
        if done.code != 0 or counts["failed"] or other or counts["passed"] != counts["tests"]:
            result.ok = False
    result.output = "\n".join(chunks)
    return result


def scan_sources(files: dict[str, str]) -> dict[str, dict[str, list[str]]]:
    """Parse TypeScript sources: {path: {"imports": [...], "found": [...]}}."""
    modules = toolchain_modules()
    script = NODE_DIR / "scan.mjs"
    compiler = modules / "typescript" / "lib" / "typescript.js"
    payload = json.dumps({"typescript": str(compiler), "files": files}).encode("utf-8")
    cwd = Path(os.path.realpath(work_base()))
    done = run_node(
        ["--permission", *_read_flags(NODE_DIR, modules), str(script)],
        cwd=cwd, timeout_s=TSC_TIMEOUT_S, stdin=payload,
    )
    if done.code != 0:
        raise SandboxError(f"source scan failed: {done.output[-500:]}")
    return json.loads(done.output[done.output.index("{"):])
