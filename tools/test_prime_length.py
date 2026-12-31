#!/usr/bin/env python3
"""No prime-time pool may hold a film that runs past midnight.

`pad_until` names a time on the day it is reached.  A film from 20:00 that
ends at 00:55 leaves "pad until 22:30" twenty-one hours away, and SHORT
SUBJECTS fills them: all of Sunday, GROUND ZERO included.  A rehearsal on
2026-12-31 did that with a serial stored as one 4 h 55 min film.

    python3 tools/test_prime_length.py
"""
import importlib.util
import os
import re
import sys

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)

# 20:00 plus three hours plus the breaks is well short of midnight.
MAX_MINUTES = 180
SLOTS = ("prime", "second_feature")

FAILS = []


def load(*parts):
    with open(os.path.join(REPO, *parts), encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def week():
    spec = importlib.util.spec_from_file_location(
        "z0_build_schedule", os.path.join(HERE, "z0-build-schedule.py"))
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    return gen.WEEK


pools = {row["key"]: row.get("smart_collection")
         for row in load("playout", "_content.yml")["content"]}
queries = {row["name"]: row["query"]
           for row in load("lists", "z0-lists.yml")["smart_collections"]}

checked = 0
for day, slots in week().items():
    for slot in SLOTS:
        if slot not in slots:
            continue
        name = pools.get(slots[slot][1])
        cap = re.search(r"minutes:\[\d+ TO (\d+)\]", queries.get(name, ""))
        checked += 1
        if not cap or int(cap.group(1)) > MAX_MINUTES:
            FAILS.append("%s %s: %r has no cap of %d minutes or less"
                         % (day, slot, name, MAX_MINUTES))

for f in FAILS:
    print("FAIL", f)
print("%d slots, %d failures" % (checked, len(FAILS)))
sys.exit(1 if FAILS or not checked else 0)
