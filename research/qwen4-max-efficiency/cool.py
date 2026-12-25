"""Bounded recovery wait. Never start work while a safety guard is active."""

from bench import sample, time, guard, json, sys

base = sample()
for attempt in range(121):
    s = sample()
    guard(s, base)
    with open("reports/cooldown.jsonl", "a") as f:
        print(json.dumps(s), file=f)
    if s["thermal"] == 0:
        sys.exit(0)
    time.sleep(5)
sys.exit("nominal state not restored")
