"""Fast, deterministic host detection from standard-library and OS-native metadata.

Detection is capability based (hw.optional.arm64 says whether the CPU is Apple
Silicon, even under Rosetta) and never benchmarks or touches the network. Optional
metadata that cannot be read is None, not guessed.
"""
from dataclasses import dataclass
import ctypes
import functools
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path


@dataclass(frozen=True)
class Host:
    os: str                    # "macos", "linux", "windows" or the raw system name
    arch: str                  # "arm64", "x86_64" or the raw machine name (this Python process)
    apple_silicon: bool        # an Apple Silicon CPU, even when Python runs under Rosetta
    cpu: str | None = None
    memory_bytes: int | None = None
    os_version: tuple[int, ...] = ()
    gpu: str | None = None     # only what is known without probing: Metal on Apple Silicon

    @property
    def memory_gib(self) -> float | None:
        return None if self.memory_bytes is None else self.memory_bytes / 2**30

    def summary(self) -> str:
        """One line for selectors: 'Apple Silicon · Apple M2 · 16 GB RAM'."""
        if self.apple_silicon:
            kind = "Apple Silicon"
        else:
            kind = {"macos": "Intel Mac", "linux": "Linux", "windows": "Windows"}.get(self.os, self.os)
            kind += f" {self.arch}"
        parts = [kind]
        if self.cpu:
            parts.append(self.cpu)
        if self.memory_bytes:
            parts.append(f"{round(self.memory_bytes / 2**30)} GB RAM")
        return " · ".join(parts)


def _normalize_arch(machine: str) -> str:
    raw = machine.strip().lower()
    return {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x86_64", "amd64": "x86_64", "x64": "x86_64"}.get(raw, raw)


def _sysctl(*names: str) -> list[str] | None:
    try:
        out = subprocess.run(["/usr/sbin/sysctl", "-n", *names], capture_output=True, text=True, timeout=2.0)
    except (OSError, subprocess.SubprocessError):
        return None
    lines = out.stdout.splitlines()
    return lines if out.returncode == 0 and len(lines) == len(names) else None


def _version(text: str) -> tuple[int, ...]:
    parts = []
    for item in text.split("."):
        if not item.isdigit():
            break
        parts.append(int(item))
    return tuple(parts)


def _macos() -> Host:
    arch = _normalize_arch(platform.machine())
    values = _sysctl("hw.optional.arm64", "hw.memsize", "machdep.cpu.brand_string")
    if values is None:  # older kernels lack hw.optional.arm64 on Intel
        values = ["0", *(_sysctl("hw.memsize", "machdep.cpu.brand_string") or [None, None])]
    arm, mem, cpu = values
    apple = arm == "1"
    return Host("macos", arch, apple, cpu.strip() if cpu else None,
                int(mem) if mem and mem.isdigit() else None, _version(platform.mac_ver()[0]),
                "Apple GPU (Metal)" if apple else None)


def _linux() -> Host:
    cpu = memory = None
    try:
        for line in Path("/proc/cpuinfo").read_text(errors="replace").splitlines():
            if line.lower().startswith(("model name", "hardware")):
                cpu = line.split(":", 1)[1].strip() or None
                break
    except OSError:
        pass
    try:
        for line in Path("/proc/meminfo").read_text(errors="replace").splitlines():
            if line.startswith("MemTotal:"):
                memory = int(line.split()[1]) * 1024
                break
    except (OSError, ValueError, IndexError):
        pass
    return Host("linux", _normalize_arch(platform.machine()), False, cpu, memory,
                _version(platform.release()))


def _windows() -> Host:
    memory = None
    try:
        class _Status(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_uint32), ("dwMemoryLoad", ctypes.c_uint32),
                        ("ullTotalPhys", ctypes.c_uint64), ("ullAvailPhys", ctypes.c_uint64),
                        ("ullTotalPageFile", ctypes.c_uint64), ("ullAvailPageFile", ctypes.c_uint64),
                        ("ullTotalVirtual", ctypes.c_uint64), ("ullAvailVirtual", ctypes.c_uint64),
                        ("ullAvailExtendedVirtual", ctypes.c_uint64)]
        status = _Status()
        status.dwLength = ctypes.sizeof(_Status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            memory = int(status.ullTotalPhys)
    except (AttributeError, OSError):
        pass
    return Host("windows", _normalize_arch(platform.machine()), False, platform.processor() or None,
                memory, _version(platform.version()))


@functools.cache
def detect() -> Host:
    """The current host; cached for the process (hardware does not change while Raven runs)."""
    if sys.platform == "darwin":
        return _macos()
    if sys.platform.startswith("linux"):
        return _linux()
    if os.name == "nt":
        return _windows()
    return Host(platform.system().lower() or sys.platform, _normalize_arch(platform.machine()), False)


def free_disk_bytes(path: Path) -> int:
    """Free bytes on the volume holding path (its nearest existing parent)."""
    while not path.exists() and path.parent != path:
        path = path.parent
    return shutil.disk_usage(path).free
