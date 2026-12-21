"""Explicit, single-process laboratory commands. Never imported by chat."""
import argparse
import os
from pathlib import Path
import runpy
import sys

from raven.paths import workspace_lock

ROOT = Path(__file__).resolve().parents[1]
TETRA = ROOT / "experiments/tetra"
DEBUG = ("neural-replay", "writesae", "inspect-backend", "baseline", "capture", "verify",
         "patch", "hybrid", "e1", "e2", "m6", "m6-controls", "receiver", "m7")
EVALUATE = {
    "v3": ("task_recovery_v3.controlled",),
    "v4": ("verified_completion_v4.faults",),
    "v4-validate": ("verified_completion_v4.live", "--validate"),
    "v5": ("execution_v5.panel", "faults"),
    "v5-live": ("execution_v5.panel", "live"),
}
PYTHON = {
    "python-tests": "tests", "metrics": "test_metrics", "python": "benchmark",
    "report": "report", "history": "history", "edges": "edges",
}
RESEARCH = ("s0", "orientation", "data", "lab", "sensitivity", "train", "feedback")
HELP = {
    "debug": (DEBUG, "Independent offline MLX experiments. Use neural-replay --help for recorded text."),
    "evaluate": ((*EVALUATE, *PYTHON, "profile", "v3-live", "v4-live"),
                 "V3–V5 controls are offline. *-live and profile start Raven. "
                 "Use v3-live OUTPUT dev or v4-live OUTPUT new. Tetra python RUN V|lock|K|K2 uses local assets."),
    "research": (RESEARCH, "Optional Tetra on Apple Silicon. Paths relative to experiments/tetra. "
                 "Use s0 STAGE --out runs/NAME, data runs/NAME/data, train runs/NAME H1|H2|H3|J."),
}


def benchmark(p, name, args):
    if name in EVALUATE:
        module, *params = EVALUATE[name]
        if args:
            p.error(f"{name} takes no arguments")
    elif name == "profile":
        if not args or any(a not in ("off", "normal", "verbose", "trace", "record") for a in args[1:]):
            p.error("profile DIRECTORY [off normal verbose trace record]")
        module = "observability.measure"
        Path(args[0]).mkdir(mode=0o700, parents=True, exist_ok=False)
        params = args if len(args) > 1 else [*args, "off", "normal"]
    else:
        module, panel = (("task_recovery_v3.live", "dev") if name == "v3-live"
                         else ("verified_completion_v4.live", "new"))
        if len(args) not in (1, 2) or len(args) == 2 and args[1] not in (panel, "history", "protected", "dev"):
            p.error(f"{name} OUTPUT [{panel}|history|dev|protected]")
        params = args if len(args) == 2 else [*args, panel]
    sys.argv = [p.prog, *params]
    runpy.run_module("benchmarks." + module, run_name="__main__")


def tetra(p, name, args):
    os.chdir(TETRA)
    sys.path.insert(0, str(TETRA))
    if name in ("orientation", "metrics", "edges", "python-tests"):
        if args:
            p.error(f"{name} takes no arguments")
    elif name != "s0":
        stages = {"train": ("H1", "H2", "H3", "J"), "python": ("V", "lock", "K", "K2")}
        if name in stages:
            if len(args) != 2 or args[1] not in stages[name]:
                p.error(f"{name} runs/NAME " + "|".join(stages[name]))
        elif len(args) != 1:
            p.error(f"{name} runs/NAME")
        if not Path(args[0]).resolve().is_relative_to(TETRA / "runs"):
            p.error("Choose a local directory under experiments/tetra/runs")
    sys.argv = [p.prog, *args]
    if name == "s0":
        runpy.run_path("run.py", run_name="__main__")
    elif name == "orientation":
        runpy.run_path("test_orientation.py", run_name="__main__")
    else:
        runpy.run_module("pyv2." + PYTHON.get(name, name), run_name="__main__")


def launch(argv):
    group, *rest = argv
    commands, description = HELP[group]
    p = argparse.ArgumentParser(prog="run.py " + group, description=description, allow_abbrev=False)
    p.add_argument("command", choices=commands)
    p.add_argument("args", nargs=argparse.REMAINDER)
    opts = p.parse_args(rest or ["--help"])
    name, args = opts.command, opts.args
    if name == "neural-replay":
        from raven.observability.__main__ import run
        return run(rest)
    if name == "writesae" and any(a in ("-h", "--help") for a in args):
        from raven.debugger.writesae.__main__ import parser
        parser().print_help()
        return 0
    if any(arg in ("-h", "--help") for arg in args):
        p.print_help()
        return 0
    if not __debug__:
        p.error("Experimental checks require Python without -O")
    os.chdir(ROOT)
    os.umask(0o077)
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TOKENIZERS_PARALLELISM"] = "false"
    try:
        if group == "evaluate" and name not in PYTHON:
            benchmark(p, name, args)
            return 0
        with workspace_lock():
            if group != "debug":
                tetra(p, name, args)
            elif name == "writesae":
                sys.argv = [p.prog + " writesae", *args]
                runpy.run_module("raven.debugger.writesae", run_name="__main__")
            else:
                from raven.debugger.cli import main
                sys.argv = [p.prog, *rest]
                main()
    except ImportError as exc:
        p.exit(1, f"{exc}. See docs/architecture/unified-v1 for optional environments.\n")
    except (OSError, ValueError, RuntimeError) as exc:
        p.exit(1, f"{p.prog}: {exc}\n")
    return 0
