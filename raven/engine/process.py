"""Platform-specific process termination and Windows Job Objects."""
from contextlib import suppress
import ctypes
import os
import subprocess

from raven.errors import RavenError

_STOP_SECONDS = 4


class _WinBasicLimit(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", ctypes.c_uint32), ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", ctypes.c_uint32),
        ("Affinity", ctypes.c_size_t), ("PriorityClass", ctypes.c_uint32), ("SchedulingClass", ctypes.c_uint32),
    ]


class _WinExtendedLimit(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _WinBasicLimit), ("IoInfo", ctypes.c_uint64 * 6),
        ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


def _win_kernel32():
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.argtypes, k32.CreateJobObjectW.restype = [ctypes.c_void_p, ctypes.c_wchar_p], ctypes.c_void_p
    k32.SetInformationJobObject.argtypes, k32.SetInformationJobObject.restype = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32], ctypes.c_int
    k32.AssignProcessToJobObject.argtypes, k32.AssignProcessToJobObject.restype = [ctypes.c_void_p, ctypes.c_void_p], ctypes.c_int
    k32.CloseHandle.argtypes, k32.CloseHandle.restype = [ctypes.c_void_p], ctypes.c_int
    return k32


def _attach_windows_job(child: subprocess.Popen, *, memory_limit: int = 0) -> int | None:
    """Bind a runtime child to a kill-on-close Job Object on Windows."""
    if os.name != "nt":
        return None
    k32 = _win_kernel32()
    job = k32.CreateJobObjectW(None, None)
    if not job:
        raise RavenError(f"Failed to create Windows Job Object (error {ctypes.get_last_error()})")
    info = _WinExtendedLimit()
    info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if memory_limit:
        info.BasicLimitInformation.LimitFlags |= 0x100  # JOB_OBJECT_LIMIT_PROCESS_MEMORY
        info.ProcessMemoryLimit = memory_limit
    if not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
        err = ctypes.get_last_error()
        k32.CloseHandle(job)
        raise RavenError(f"Failed to configure Windows Job Object (error {err})")
    if not k32.AssignProcessToJobObject(job, int(child._handle)):
        err = ctypes.get_last_error()
        k32.CloseHandle(job)
        if child.poll() is not None:
            return None
        raise RavenError(f"Failed to assign runtime to Windows Job Object (error {err})")
    return job


def _close_windows_job(job: int | None) -> None:
    if job is not None and os.name == "nt":
        with suppress(OSError, AttributeError):
            _win_kernel32().CloseHandle(job)


def _stop(child: subprocess.Popen) -> None:
    if child.poll() is not None:
        return
    try:
        child.terminate()
        child.wait(timeout=_STOP_SECONDS)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait()
    except BaseException:
        child.kill()
        child.wait()
        raise
