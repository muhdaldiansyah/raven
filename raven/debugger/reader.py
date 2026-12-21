"""Strict opt-in CLI. Never dispatch unrecognized requests to a model."""

import argparse
import json
import sys

from .m7 import prepare


def read_revision(text):
    _, result = prepare(text, "reader")
    if result is None:
        raise ValueError("Format atau entitas tidak dikenali")
    initialized = set()
    family = None
    for line in text.splitlines()[:-1]:
        kind = line.split()[0]
        ledger = kind in ("Catatan", "Pembaruan")
        name = line.split()[1].rstrip(":") if ledger else line.split()[3]
        if family is not None and ledger != family:
            raise ValueError("Format catatan bercampur")
        family = ledger
        if kind in ("Catatan", "Awal"):
            if name in initialized:
                raise ValueError("Nilai awal ganda")
            initialized.add(name)
        elif name not in initialized:
            raise ValueError("Revisi tanpa nilai awal")
    return result


def main():
    p = argparse.ArgumentParser(description="Baca revisi dari stdin tanpa model")
    p.parse_args()
    try:
        obj = read_revision(sys.stdin.read())
    except ValueError as exc:
        p.error(str(exc))
    print(json.dumps(obj, ensure_ascii=False))
