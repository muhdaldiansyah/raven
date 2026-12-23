"""Chance that the Stage 14 replication rule is met under assumed error patterns. No model is involved."""
import random
from collections import Counter


def draw(source, right, shared):
    """0 is correct, 1 the shared wrong value, anything else a unique wrong value."""
    return 0 if source.random() < right else 1 if source.random() < shared else source.random() + 2


def met(source, tasks, samples, mean, strength, shared):
    greedy = vote = single = 0
    for _ in range(tasks):
        right = source.betavariate(mean * strength, (1 - mean) * strength)
        answers = [draw(source, right, shared) for _ in range(samples)]
        greedy += draw(source, right, shared) == 0
        vote += Counter(answers).most_common(1)[0][0] == 0  # ties go to the earliest answer
        single += answers.count(0) / samples
    return vote - greedy >= 2 and vote - single >= 1


if __name__ == "__main__":
    for label, strength, shared in (("repeated errors", 1, .8), ("repeated errors", 3, .8),
                                    ("varied errors", 3, .3), ("varied errors", 8, .3)):
        for mean in (.55, .7):
            chance = {k: sum(met(random.Random(i), 8, k, mean, strength, shared) for i in range(6000)) / 6000 for k in (3, 5)}
            print(f"{label}, strength {strength}, mean accuracy {mean}: 3 samples {chance[3]:.2f}, 5 samples {chance[5]:.2f}")
