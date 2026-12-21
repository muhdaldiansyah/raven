import gzip
import json

from judge import test_code as run_code


def test_isolation():
    for code, status in [
        ("assert True", "pass"),
        ("assert False", "failed"),
        ("return 1", "syntax"),
        ("open('/etc/hosts')", "failed"),
        ("import socket; socket.socket().connect(('127.0.0.1',1))", "failed"),
    ]:
        assert run_code(code) == status


def test_references():
    for i, line in enumerate(gzip.open("artifacts/he.gz")):
        if i >= 80 and i % 7 in (3, 6):
            row = json.loads(line)
            assert (
                run_code(
                    row["prompt"]
                    + row["canonical_solution"]
                    + "\n"
                    + row["test"]
                    + "\ncheck("
                    + row["entry_point"]
                    + ")"
                )
                == "pass"
            ), i


if __name__ == "__main__":
    test_isolation()
    test_references()
