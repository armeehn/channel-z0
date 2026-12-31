#!/usr/bin/env python3
"""Put on air what is in the On Air folder, and nothing else.

    air.py ROOT        one pass, as root on x; a timer runs it every minute

    ROOT/On Air/EPISODE 01.mp4 ──▶ reel.py on the node ──▶ the 19:00 slot

Moving a video into the folder is the approval.  Taking it out withdraws it.
With several in the folder they take turns, one a night, new ones first.  With
none, the slot plays the titles and the COMING SOON card.
"""
import fcntl
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import drop
import node
import plan

FOLDER = "On Air"
STATE = os.environ.get("Z0_AIR_STATE", "/var/lib/z0-episodes/air.json")
DB = "/mnt/solid-state/ersatztv/ersatztv.sqlite3"
STAGE = "on-air"
WORK = "reel"

SETTLE_S = 30               # a move is instant; a copy is still growing
RETRY_S = 600
CARD = "card"

# Clock times as "HH:MM", which compare as text.  The slots are 19:00 and
# 22:00, with room before each for a reel to be built.
SLOTS = (("18:45", "20:00"), ("21:45", "23:00"))
EVENING = ("18:45", "23:00")
DAY_ENDS_H = 23             # after the encore the next night is prepared


def _clips(folder):
    """What is approved, and what is in the folder but cannot be used."""
    good, other = [], []
    for entry in sorted(os.scandir(folder), key=lambda e: e.name):
        name = entry.name
        if name.startswith(".") or name.lower() in plan.NOT_WORTH_NAMING:
            continue
        video = os.path.splitext(name)[1].lower() in plan.CLIP_TYPES
        usable = video and entry.is_file(follow_symlinks=False)
        (good if usable else other).append(name)
    return good, other


def _mark(*paths):
    """Changes when any of the files does."""
    stats = [os.stat(p) for p in paths]
    return " ".join("%d:%d" % (s.st_size, s.st_mtime_ns) for s in stats)


def _card_mark():
    return CARD + " " + _mark(*(os.path.join(node.MEDIA_ON_X, f)
                                for f in (plan.TITLES_FILE, plan.HOLD_FILE)))


def _held(seen, good, clock):
    """Whether what is in place has to stay for now."""
    if "mark" not in seen:
        return False
    if seen["name"] is None:
        return any(a <= clock < b for a, b in SLOTS)
    # The encore repeats the 19:00 episode.  One that was taken out goes now.
    return seen["name"] in good and EVENING[0] <= clock < EVENING[1]


def _choose(folder, good, seen, now):
    """The episode for tonight: the one that aired longest ago, or never."""
    settled = []
    for name in good:
        path = os.path.join(folder, name)
        bad = seen["bad"].get(name)
        if bad and bad[0] == _mark(path):
            continue
        if now - os.stat(path).st_ctime >= SETTLE_S:
            settled.append(name)

    return min(settled, key=lambda n: (seen["aired"].get(n, ""), n), default=None)


def _put_in_place(folder, name):
    """Build the reel on the node, which swaps it in."""
    args = ["build", node.MEDIA, node.workdir(WORK)]
    try:
        if name:
            node.stage(STAGE, {name: os.path.join(folder, name)})
            args.append("%s/clips/%s" % (node.there(STAGE), name))
        node.run("reel.py", *args)
    finally:
        node.clear(STAGE)


def _say_when(start):
    """The playout books the slot a minute or two early.  People know it as
    19:00, so the time is given to the nearest five minutes."""
    return datetime.fromtimestamp(round(start / 300) * 300).strftime("%a %-d %b %H:%M")


def status_text(seen, good, other, airs):
    lines = [seen["bad"][n][1] for n in good if n in seen["bad"]]
    lines = ["PROBLEM. " + text for text in lines]

    if seen["name"] is None:
        lines.append("EMPTY. The coming soon card plays. "
                     "Move a finished episode here to put it on air.")
    else:
        name = os.path.splitext(seen["name"])[0]
        if airs:
            lines.append("ON AIR. %s plays %s." % (name, _say_when(airs[0])))
        else:
            lines.append("READY. %s is in place. The station has not booked "
                         "its next slot yet." % name)
        lines.append("Take it out of this folder to stop it.")

    waiting = [os.path.splitext(n)[0] for n in good
               if n != seen["name"] and n not in seen["bad"]]
    if waiting:
        lines.append("Waiting for a turn: " + ", ".join(waiting))
    if other:
        lines.append("Not used: %s. Only videos play." % ", ".join(other))
    return "\n".join(lines) + "\n"


def working_text(name):
    """What STATUS.txt says for the minutes a build takes."""
    if name is None:
        return "WORKING. The coming soon card is going back in place.\n"
    return ("WORKING. %s is being prepared. It takes a few minutes. "
            "Until then nothing changes on air.\n" % os.path.splitext(name)[0])


def _visit(folder, seen, now):
    """One pass.  Changes `seen`."""
    local = datetime.fromtimestamp(now)
    good, other = _clips(folder)
    status = os.path.join(folder, plan.STATUS_FILE)

    # A new broadcast day: what was in place has had its night.
    day = (local + timedelta(hours=24 - DAY_ENDS_H)).strftime("%Y-%m-%d")
    if seen.get("day") != day:
        if seen.get("name"):
            seen["aired"][seen["name"]] = seen["day"]
        seen["day"] = day

    seen["bad"] = {n: b for n, b in seen["bad"].items()
                   if n in good and b[0] == _mark(os.path.join(folder, n))}

    if now < seen.get("retry_at", 0):
        return

    while not _held(seen, good, local.strftime("%H:%M")):
        name = _choose(folder, good, seen, now)
        mark = _mark(os.path.join(folder, name)) if name else _card_mark()
        if mark == seen.get("mark") and name == seen.get("name"):
            break
        drop.say(status, working_text(name))
        seen.pop("told", None)
        try:
            _put_in_place(folder, name)
        except node.BadInput as err:
            seen["bad"][name] = [mark, str(err)]
            continue
        except (node.NodeError, OSError, subprocess.CalledProcessError, ValueError) as err:
            print("on air: %s" % err, file=sys.stderr)
            drop.say(status, "PROBLEM. The build machine failed. What was on air "
                             "stays on air. It tries again in 10 minutes.\n")
            seen["retry_at"] = now + RETRY_S
            seen.pop("told", None)
            return
        seen.update(mark=mark, name=name)
        print("in place: %s" % (name or CARD))
        break

    # The booked times move on by themselves, so they are read again hourly.
    told = [local.strftime("%Y-%m-%d %H"), seen["mark"], good, other, seen["bad"]]
    if seen.get("told") == told:
        return
    try:
        airs = node.run("reel.py", "when", DB)["airs"] if seen["name"] else []
    except (node.NodeError, ValueError) as err:
        print("on air: %s" % err, file=sys.stderr)
        return
    drop.say(status, status_text(seen, good, other, airs))
    seen["told"] = told


def run(root, now=None):
    folder = os.path.join(root, FOLDER)
    if not os.path.isdir(folder):
        os.mkdir(folder)
        os.chmod(folder, 0o2775)

    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(STATE + ".lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return

        seen = {"aired": {}, "bad": {}, "name": None}
        if os.path.exists(STATE):
            with open(STATE, encoding="utf-8") as fh:
                seen = json.load(fh)
        _visit(folder, seen, time.time() if now is None else now)
        with open(STATE + ".new", "w", encoding="utf-8") as fh:
            json.dump(seen, fh, indent=1)
        os.replace(STATE + ".new", STATE)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    run(sys.argv[1])
