"""Private launch adapter for this experiment only."""
import importlib.util
import math
import os
import struct
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile
from types import SimpleNamespace
from raven.engine import ora, server
from experiments.web_v3_1.runner import ModelSettings, ADVANCED_MODEL, workspace_lock, digest

RECORD=struct.Struct("<iIffQ")
BINARY="acf857389139f45150e3dea14bb5740105f7a8c77dc3e6e218414f2286dd0d3d"


def read_rows(fd, offset, expected):
    raw=os.pread(fd, RECORD.size*expected+1, offset)
    if len(raw)!=expected*RECORD.size:
        raise ValueError(("unexpected observer length",len(raw),expected))
    out=[]
    for idx,n,l,s,ns in RECORD.iter_unpack(raw):
        if idx<0 or n!=248320 or not all(map(math.isfinite,(l,s))):
            raise ValueError(("invalid tensor",idx,n,l,s))
        out.append(dict(index=idx,n=n,LOCAL=l,SEARCH=s,ns=ns))
    return out


@contextmanager
def launch(binary=None):
    with workspace_lock() as lock, TemporaryDirectory() as tmp, TemporaryFile() as f:
        module=server
        fd=f.fileno()
        if binary:
            lib=Path(tmp).resolve()/"tap.dylib"
            lib.write_bytes(Path(binary).read_bytes())
            lib.chmod(0o500)
            if ":" in str(lib) or digest(lib.read_bytes())!=BINARY:
                raise ValueError("Unverified experiment library")
            # Isolate the launcher binding. Production module and subprocess remain untouched.
            spec=importlib.util.spec_from_file_location("raven.engine._v33",server.__file__)
            module=importlib.util.module_from_spec(spec)
            sys.modules[spec.name]=module
            try:
                spec.loader.exec_module(module)
            finally:
                del sys.modules[spec.name]
            def start(cmd, *,env,pass_fds,**kw):
                if not ora.direct_prefill(env) or cmd[cmd.index("--host")+1]!="127.0.0.1":
                    raise ValueError("Requires verified Ora direct prefill on loopback")
                private=dict(env,V33_FD=str(fd),DYLD_INSERT_LIBRARIES=env["DYLD_INSERT_LIBRARIES"]+":"+str(lib))
                return subprocess.Popen(cmd,env=private,pass_fds=(*pass_fds,fd),**kw)
            module.subprocess=SimpleNamespace(**{**vars(subprocess),"Popen":start})
        settings=ModelSettings(ADVANCED_MODEL,runtime="llama.cpp")
        srv=None
        try:
            with module._managed_server_locked(lock,settings=settings) as srv:
                yield srv,fd
        finally:
            if srv and srv.connection[2].poll() is None:
                raise RuntimeError("Server cleanup failed")
