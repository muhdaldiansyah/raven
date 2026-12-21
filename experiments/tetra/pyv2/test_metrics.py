from .analysis import paired


def test():
    def row(k, v):
        return dict(id=str(k), normalized=["wrong", "pass"][v])

    base = [row(i, int(i < 2)) for i in range(4)]
    test = [row(i, int(i % 2 == 0)) for i in range(4)]
    r = paired(test, base)
    assert (
        r["gain"] == ["2"]
        and r["loss"] == ["1"]
        and r["both"] == ["0"]
        and r["neither"] == ["3"]
        and r["exact"] == 1
    )
    assert paired(base, base)["ci"] == [0.0, 0.0]


if __name__ == "__main__":
    test()
