"""Independent binary oracle for an explicitly reviewed experiment. Never runs program code."""
import math
from pathlib import Path
import sys


def verify(output, observed):
    lines = output.splitlines()
    assert lines == observed.splitlines() and len(lines) == 4
    scores = list(map(float, lines))
    assert all(math.isfinite(v) and 0 <= v <= 1 for v in scores)
    correct = 0
    for (left, right), score in zip(((0, 0), (0, 1), (1, 0), (1, 1)), scores, strict=True):
        expected = left ^ right
        print(left, right, score, int(score >= .5), expected)
        correct += (score >= .5) == expected
    print("accuracy", correct/4)
    return correct == 4


if __name__ == "__main__":
    sys.exit(not verify(Path(sys.argv[1]).read_text(), Path(sys.argv[2]).read_text()))
