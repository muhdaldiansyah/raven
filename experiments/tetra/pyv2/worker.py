"""Single-use macOS worker. Read candidate only after kernel sandbox activation."""
# ruff: noqa: F401 -- preload standard modules before disabling filesystem access

import json
import bisect
import collections
import copy
import ctypes
import datetime  # noqa: F401  preloaded before file reads are denied
import decimal
import fractions
import functools
import hashlib
import heapq
import itertools
import math
import operator
import os
import random
import re
import resource
import socket
import statistics
import string
import sys
import typing

resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
lib = ctypes.CDLL("/usr/lib/libsandbox.dylib")
err = ctypes.c_char_p()
if lib.sandbox_init(b"(version 1)(deny default)", 0, ctypes.byref(err)):
    print(err.value, flush=True)
    sys.exit(91)
for probe in (
    lambda: open("/etc/hosts"),
    lambda: os.kill(os.getppid(), 0),
    lambda: socket.socket().connect(("127.0.0.1", 1)),
    lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM).connect(("127.0.0.1", 1)),
    lambda: open("/dev/null", "w"),
):
    try:
        probe()
    except PermissionError:
        continue
    print(probe, flush=True)
    sys.exit(92)
os.write(1, b"locked\n")
source = sys.stdin.buffer.read()
try:
    code = compile(source, "<candidate>", "exec")
except SyntaxError:
    os._exit(2)
try:
    exec(code, {"__name__": "__main__"})
except AssertionError:
    os._exit(4)
except BaseException:
    os._exit(3)
os.write(1, b"passed\n")
os._exit(0)
