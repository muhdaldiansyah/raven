"""Read-only host sampler and termination of a child process group owned by PIRA."""
import os
from pathlib import Path
import signal
import subprocess
import sys

INV_HARNESS = Path.home() / "inv/iterations/070-comparative-runtime-qualification"
if not (INV_HARNESS / 'harness.py').is_file():
    raise RuntimeError("The preserved INV 070 harness is required for host sampling")
sys.path.insert(0, str(INV_HARNESS))
import harness as inv


def sample(pid):
    mem = inv.host.mem()
    native = inv.system_footprint()
    tree = inv.tree_memory_usage(pid)
    pids = tree.get("pids", [])
    if not pids or tree.get("process_count") != len(pids):
        raise RuntimeError("Incomplete runtime process-tree telemetry")
    return {"utc": mem["utc"], "pressure": mem["pressure"], "native_bytes": native["sys_footprint"],
            "nonfile_carveout_bytes": mem["non_file_vm_bytes"] + inv.G["boot_carveout_bytes"],
            "process_footprint_bytes": max(tree["phys_footprint_bytes"], tree["peak_footprint_bytes"]),
            "rss_bytes": tree["rss_bytes"], "pids": pids, "compressor_bytes": mem["compressor_bytes"],
            "swapouts": mem["swapouts"], "swap_mib": mem["swap_mib"], "gpu_driver": mem["gpu_driver"]}


def terminate_owned(process):
    """Terminate only the new process group created with start_new_session=True."""
    if process.poll() is not None:
        return
    try:
        if os.getpgid(process.pid) != process.pid:
            raise RuntimeError("Refusing to signal a process outside its own group")
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        try:
            if os.getpgid(process.pid) != process.pid:
                raise RuntimeError("Owned process group changed")
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait(timeout=3)
