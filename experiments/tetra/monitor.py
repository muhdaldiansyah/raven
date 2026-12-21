import ctypes as c
import os
import re
import subprocess
import time

import mlx.core as mx

c.CDLL("/System/Library/Frameworks/Foundation.framework/Foundation")
objc = c.CDLL("/usr/lib/libobjc.A.dylib")
objc.objc_getClass.restype = objc.sel_registerName.restype = c.c_void_p
send = objc.objc_msgSend
send.argtypes = [c.c_void_p, c.c_void_p]
send.restype = c.c_void_p
info = send(objc.objc_getClass(b"NSProcessInfo"), objc.sel_registerName(b"processInfo"))
thermal = objc.sel_registerName(b"thermalState")


def read(*args):
    return subprocess.check_output(args, text=True)


def sample():
    return dict(
        time=time.time(),
        rss_kib=int(read("ps", "-o", "rss=", "-p", str(os.getpid()))),
        swap_mib=float(
            re.search(r"used =\s*([\d.]+)M", read("sysctl", "vm.swapusage"))[1]
        ),
        pressure=int(read("sysctl", "-n", "kern.memorystatus_vm_pressure_level")),
        thermal=send(info, thermal) or 0,
        active=mx.get_active_memory(),
        pool=mx.get_cache_memory(),
        peak=mx.get_peak_memory(),
    )


class Monitor:
    def __init__(self, out):
        self.out = out
        self.start = sample()["swap_mib"]
        self.next = 0
        self.check()

    def check(self, force=False):
        if not force and time.monotonic() < self.next:
            return
        m = sample()
        with (self.out / "health.jsonl").open("a") as f:
            import json

            print(json.dumps(m), file=f)
        if (
            m["pressure"] >= 4
            or m["thermal"] >= 2
            or m["swap_mib"] - self.start > 1024
            or m["active"] > 8 * 2**30
        ):
            raise RuntimeError(m)
        self.next = time.monotonic() + 2
        return m
