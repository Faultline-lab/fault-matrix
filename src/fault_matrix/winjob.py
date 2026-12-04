"""Windows Job Object helper: one kill-on-close job per run, stdlib ctypes only.

Imports cleanly on every platform; not a single Windows type is created off win32.
"""
from __future__ import annotations

import ctypes
import sys

import psutil

JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
PROCESS_SET_QUOTA = 0x0100
PROCESS_TERMINATE = 0x0001
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_STILL_ACTIVE = 259
_ERROR_INVALID_PARAMETER = 87

if sys.platform == "win32":
    import ctypes.wintypes as w

    class IO_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_ulonglong),
            ("WriteOperationCount", ctypes.c_ulonglong),
            ("OtherOperationCount", ctypes.c_ulonglong),
            ("ReadTransferCount", ctypes.c_ulonglong),
            ("WriteTransferCount", ctypes.c_ulonglong),
            ("OtherTransferCount", ctypes.c_ulonglong),
        ]

    class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", w.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", w.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", w.DWORD),
            ("SchedulingClass", w.DWORD),
        ]

    class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
            ("IoInfo", IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    _CreateJobObjectW = _kernel32.CreateJobObjectW
    _CreateJobObjectW.argtypes = [ctypes.c_void_p, w.LPCWSTR]
    _CreateJobObjectW.restype = w.HANDLE

    _SetInformationJobObject = _kernel32.SetInformationJobObject
    _SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    _SetInformationJobObject.restype = w.BOOL

    _AssignProcessToJobObject = _kernel32.AssignProcessToJobObject
    _AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    _AssignProcessToJobObject.restype = w.BOOL

    _TerminateJobObject = _kernel32.TerminateJobObject
    _TerminateJobObject.argtypes = [w.HANDLE, w.UINT]
    _TerminateJobObject.restype = w.BOOL

    _OpenProcess = _kernel32.OpenProcess
    _OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    _OpenProcess.restype = w.HANDLE

    _GetExitCodeProcess = _kernel32.GetExitCodeProcess
    _GetExitCodeProcess.argtypes = [w.HANDLE, ctypes.POINTER(w.DWORD)]
    _GetExitCodeProcess.restype = w.BOOL

    _CloseHandle = _kernel32.CloseHandle
    _CloseHandle.argtypes = [w.HANDLE]
    _CloseHandle.restype = w.BOOL


if sys.platform == "win32":

    def _check(result, what: str):
        if not result:
            err = ctypes.get_last_error()
            raise OSError(err, f"{what} failed (Windows error {err})")
        return result

    def _alive(pid: int) -> bool:
        try:
            return psutil.Process(pid).is_running()
        except psutil.Error:
            return False

    def _exited(pid: int) -> bool:
        """True only when the kernel already has an exit code for pid; False when it cannot say."""
        handle = _OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        try:
            code = w.DWORD(_STILL_ACTIVE)
            return bool(_GetExitCodeProcess(handle, ctypes.byref(code))) and code.value != _STILL_ACTIVE
        finally:
            _CloseHandle(handle)  # cleanup: a failure here must not fail the run

    def create_kill_job():
        """New unnamed job whose processes die when its last handle closes."""
        job = _check(_CreateJobObjectW(None, None), "CreateJobObjectW")
        info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        try:
            _check(
                _SetInformationJobObject(
                    job,
                    JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
                    ctypes.byref(info),
                    ctypes.sizeof(info),
                ),
                "SetInformationJobObject",
            )
        except OSError:
            _CloseHandle(job)
            raise
        return job

    def assign(job, pid: int) -> bool:
        """Put an existing process in the job; False when it had already exited."""
        handle = _OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, False, pid)
        if not handle:
            err = ctypes.get_last_error()
            if err == _ERROR_INVALID_PARAMETER and not _alive(pid):
                return False
            raise OSError(err, f"OpenProcess(pid={pid}) failed (Windows error {err})")
        try:
            ok = _AssignProcessToJobObject(job, handle)
            err = 0 if ok else ctypes.get_last_error()
        finally:
            _CloseHandle(handle)  # cleanup: a failure here must not fail the run
        if ok:
            return True
        if _exited(pid) or not _alive(pid):
            return False
        raise OSError(err, f"AssignProcessToJobObject(pid={pid}) failed (Windows error {err})")

    def terminate(job) -> None:
        _check(_TerminateJobObject(job, 0), "TerminateJobObject")

    def close(job) -> bool:
        """Close the job handle; cleanup never raises. False when the close failed."""
        try:
            return bool(_CloseHandle(job))
        except OSError:
            return False
