"""Run Node on task code: compile, test and scan, always under `node --permission`.

What the permission model gives us: no reads outside the listed folders, no writes
(except tsc's output folder), no child processes, workers or native addons. What it
does not give us on Node 24: any network restriction, and no restriction on node:sqlite
(switched off here), trace files or signalling other processes. So processes that run
task code are also started at Windows low integrity, where the operating system itself
refuses writes to the user's files and access to the user's processes. docs/bugfix.md
states what is and is not guaranteed.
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
SCAN_TIMEOUT_S = 60.0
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


def _lower_integrity(proc: subprocess.Popen) -> None:
    """Drop a not-yet-started process to low integrity, then let it run.

    A low integrity process cannot write to ordinary files or registry keys, or open
    ordinary processes. It can still read what the user can read, and use the network.
    """
    from ctypes import wintypes

    class SidAndAttributes(ctypes.Structure):
        _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", wintypes.DWORD)]

    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    ntdll = ctypes.WinDLL("ntdll")
    advapi.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi.ConvertStringSidToSidW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)]
    advapi.GetLengthSid.argtypes = [ctypes.c_void_p]
    advapi.SetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    ntdll.NtResumeProcess.argtypes = [wintypes.HANDLE]

    token, sid = wintypes.HANDLE(), ctypes.c_void_p()
    handle = int(proc._handle)
    try:
        # TOKEN_ADJUST_DEFAULT | TOKEN_QUERY, then TokenIntegrityLevel = low.
        if not advapi.OpenProcessToken(handle, 0x80 | 0x08, ctypes.byref(token)):
            raise SandboxError(f"cannot open the sandbox token (error {ctypes.get_last_error()})")
        if not advapi.ConvertStringSidToSidW("S-1-16-4096", ctypes.byref(sid)):
            raise SandboxError(f"cannot build the integrity label (error {ctypes.get_last_error()})")
        label = SidAndAttributes(sid, 0x20)  # SE_GROUP_INTEGRITY
        size = ctypes.sizeof(label) + advapi.GetLengthSid(sid)
        if not advapi.SetTokenInformation(token, 25, ctypes.byref(label), size):
            raise SandboxError(f"cannot lower integrity (error {ctypes.get_last_error()})")
        if ntdll.NtResumeProcess(handle) != 0:
            raise SandboxError("cannot start the sandboxed process")
    finally:
        if sid:
            kernel32.LocalFree(sid)
        if token:
            kernel32.CloseHandle(token)


class _Job:
    """A Windows job object: kills the whole process tree and caps its memory.

    With `confine`, it also forbids a second process and the clipboard, desktop and
    other user-interface calls.
    """

    def __init__(self, proc: subprocess.Popen, confine: bool = False) -> None:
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
            if confine:
                raise SandboxError("cannot create a job object")
            return
        info = Extended()
        info.Basic.LimitFlags = 0x2000 | 0x200  # KILL_ON_JOB_CLOSE | JOB_MEMORY
        info.JobMemoryLimit = MEMORY_LIMIT
        if confine:
            info.Basic.LimitFlags |= 0x8  # ACTIVE_PROCESS
            info.Basic.ActiveProcessLimit = 1
        done = k.SetInformationJobObject(self.handle, 9, ctypes.byref(info), ctypes.sizeof(info))
        if confine:
            ui = wintypes.DWORD(0xFF)  # every JOB_OBJECT_UILIMIT_*
            done = done and k.SetInformationJobObject(self.handle, 4, ctypes.byref(ui), ctypes.sizeof(ui))
        done = k.AssignProcessToJobObject(self.handle, int(proc._handle)) and done
        if confine and not done:
            self.close()
            raise SandboxError(f"cannot confine the process (error {ctypes.get_last_error()})")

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
             stdin: bytes | None = None, low_integrity: bool = False) -> Finished:
    """Run node with a minimal environment: nothing is inherited but what Windows needs.

    `low_integrity` is for processes that execute task code. It has no effect off Windows.
    """
    clean = {k: os.environ[k] for k in ("SystemRoot", "SYSTEMROOT", "windir") if k in os.environ}
    clean.update({"TZ": "UTC", "TEMP": str(cwd), "TMP": str(cwd), "NODE_DISABLE_COLORS": "1"})
    clean.update(env or {})
    confine = low_integrity and os.name == "nt"
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | (0x4 if confine else 0)  # CREATE_SUSPENDED
    proc = subprocess.Popen(
        [node_exe(), *args], cwd=cwd, env=clean,
        stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        creationflags=flags,
    )
    job = capture = None
    try:
        job = _Job(proc, confine)
        capture = _Capture(proc.stdout)
        if confine:
            _lower_integrity(proc)  # also resumes it, already inside the job
        if stdin is not None:
            proc.stdin.write(stdin)
            proc.stdin.close()
        try:
            code: int | None = proc.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            code = None
    finally:
        if job:
            job.close()
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        if capture:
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
    crashed: bool = False  # the compiler itself fell over, with no diagnostics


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
    crashed = done.code != 0 and not done.timed_out and "error TS" not in output
    if crashed and ("RangeError" in output or "heap out of memory" in output):
        # The stack trace is the compiler's own and says nothing about the code.
        output = "the type checker crashed: the source is too deeply nested or too large to check"
    return Compiled(done.code == 0, output, build, done.timed_out, crashed)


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


_COUNT_KEYS = ("tests", "passed", "failed", "skipped", "todo", "cancelled")


def _counts(report: str) -> dict[str, int] | None:
    """The reporter's totals, or None if the line is not exactly what the reporter writes."""
    try:
        counts = json.loads(report)
    except (ValueError, RecursionError):
        return None
    if not isinstance(counts, dict) or not all(
        type(counts.get(key)) is int and counts[key] >= 0 for key in _COUNT_KEYS
    ):
        return None
    return counts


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
                "--no-experimental-sqlite",  # node:sqlite ignores --permission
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
            low_integrity=True,
        )
        reports = re.findall(rf"^@@{nonce} (\{{.*\}})\r?$", done.output, flags=re.M)
        shown = re.sub(rf"\n?@@{nonce}[^\n]*\n?", "\n", done.output)
        chunks.append(f"== {name} ==\n{scrub(shown, build).strip()}")
        if done.timed_out:
            result.ok, result.timed_out = False, True
            result.crashed.append(name)
            chunks.append(f"{name}: timed out after {timeout_s:.0f}s")
            continue
        counts = _counts(reports[0]) if len(reports) == 1 else None
        if counts is None:
            result.ok = False
            result.crashed.append(name)
            chunks.append(f"{name}: ended without a test report (exit code {done.code})")
            continue
        other = counts["skipped"] + counts["todo"] + counts["cancelled"]
        result.passed += counts["passed"]
        result.failed += counts["failed"]
        result.other += other
        if done.code != 0 or counts["failed"] or other or counts["passed"] != counts["tests"]:
            result.ok = False
    result.output = "\n".join(chunks)
    return result


def _scan(files: dict[str, str]) -> dict | None:
    """One run of the scanner, or None if it died, hung or printed something else."""
    modules = toolchain_modules()
    script = NODE_DIR / "scan.mjs"
    compiler = modules / "typescript" / "lib" / "typescript.js"
    payload = json.dumps({"typescript": str(compiler), "files": files}).encode("utf-8")
    cwd = Path(os.path.realpath(work_base()))
    done = run_node(
        ["--permission", *_read_flags(NODE_DIR, modules), str(script)],
        cwd=cwd, timeout_s=SCAN_TIMEOUT_S, stdin=payload,
    )
    if done.code != 0:
        return None
    try:
        return json.loads(done.output[done.output.index("{"):])
    except (ValueError, RecursionError):
        return None


def scan_sources(files: dict[str, str]) -> dict[str, dict]:
    """Parse TypeScript sources: {path: {"imports": [...], "found": [...]}}.

    A file the scanner cannot get through (the source is model output) also has "error".
    SandboxError means the scanner does not work at all.
    """
    result = _scan(files)
    if result is not None:
        return result
    if _scan({"probe.ts": "export {};"}) is None:
        raise SandboxError("the source scan does not run")
    failed = {"imports": [], "found": [], "error": "could not be parsed"}
    return {name: (_scan({name: source}) or {}).get(name, failed) for name, source in files.items()}
