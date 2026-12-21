import numpy as np
from mlx_lm.models.cache import ArraysCache

from .checkpoint import require
from .runtime import start, state, step


def main():
    r, m, t, _check, end, _ = start("probe")
    c = m.make_cache()
    require(
        len(c) == 32
        and [i for i, x in enumerate(c) if isinstance(x, ArraysCache)]
        == [i for i in range(32) if i % 4 != 3],
        "layers",
    )
    ids = t.encode("Tina tidak hadir. Budi tidak absen. Siapa yang hadir?")
    step(m, c, ids)
    np.save(r / "actual.npy", np.array(state(c)))
    end(ids=ids)


if __name__ == "__main__":
    main()
