"""Windows Job Object helper: structure layout and the small public API."""
import ctypes
import subprocess
import sys
import time

import psutil
import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")


def winjob():
    from fault_matrix import winjob as module

    return module


def test_structures_match_the_documented_64_bit_sizes():
    if ctypes.sizeof(ctypes.c_void_p) != 8:
        pytest.skip("documented sizes are for 64-bit Python only")
    module = winjob()
    assert ctypes.sizeof(module.IO_COUNTERS) == 48
    assert ctypes.sizeof(module.JOBOBJECT_BASIC_LIMIT_INFORMATION) == 64
    assert ctypes.sizeof(module.JOBOBJECT_EXTENDED_LIMIT_INFORMATION) == 144


def test_terminate_kills_an_assigned_process():
    module = winjob()
    job = module.create_kill_job()
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        assert module.assign(job, proc.pid) is True
        module.terminate(job)
        proc.wait(timeout=5)
        assert module.assign(job, proc.pid) is False
    finally:
        module.close(job)
        try:
            psutil.Process(proc.pid).kill()
        except (OSError, psutil.Error):
            pass


def test_assign_of_an_exited_process_returns_false_instead_of_raising():
    module = winjob()
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait(timeout=10)
    job = module.create_kill_job()
    try:
        assert module.assign(job, proc.pid) is False
    finally:
        module.close(job)


def test_a_terminated_process_is_exited_not_an_access_denied(monkeypatch):
    module = winjob()
    job = module.create_kill_job()
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        assert psutil.Process(proc.pid).is_running()
        assert module._exited(proc.pid) is False
        monkeypatch.setattr(module, "_AssignProcessToJobObject", lambda job, handle: False)
        # raising=False: before the fix the probe does not exist and the bug must surface as OSError.
        monkeypatch.setattr(module, "_exited", lambda pid: True, raising=False)
        assert module.assign(job, proc.pid) is False
    finally:
        module.close(job)
        try:
            proc.kill()
        except (OSError, psutil.Error):
            pass


def test_closing_the_job_kills_its_processes():
    module = winjob()
    job = module.create_kill_job()
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        assert module.assign(job, proc.pid) is True
        module.close(job)
        deadline = time.monotonic() + 5
        alive = True
        while time.monotonic() < deadline:
            try:
                alive = psutil.Process(proc.pid).is_running()
            except psutil.Error:
                alive = False
            if not alive:
                break
            time.sleep(0.02)
        assert not alive
        proc.wait(timeout=5)
    finally:
        try:
            proc.kill()
        except (OSError, psutil.Error):
            pass
        module.close(job)
