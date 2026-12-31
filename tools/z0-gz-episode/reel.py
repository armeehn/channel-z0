#!/usr/bin/env python3
"""The one file the GROUND ZERO slots play.

    reel.py build MEDIA_DIR WORK_DIR [EPISODE.mp4]
    reel.py when DB

    no episode:  titles ─ COMING SOON card ─ card ─ card ─ ...
    an episode:  episode ─ station art ─ art ─ art ─ ...      always 70:00

The schedule is built two days ahead, so it cannot be told tonight that an
episode has arrived.  It always books this file and trims it to the slot.
The file is swapped instead, and always has the same length, so nothing the
station knows about it changes.

`build` prints a JSON report.  Exit 3 means the episode itself is at fault.
`when` prints the next times the playout has this file booked.
"""
import hashlib
import itertools
import json
import os
import random
import shutil
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import media
import plan
from episode import EXIT_CLIP, TARGET_LUFS, WORKERS, ClipError

REEL_S = 70 * 60            # longer than the longest slot, which is an hour
MEDIA_IN_ETV = "/media/"    # how the station's own database spells the folder
NEXT_AIRINGS = 2

NFO = """<?xml version="1.0" encoding="utf-8" standalone="yes"?>
<movie>
  <title>GROUND ZERO - TONIGHT</title>
  <sorttitle>ground zero - tonight</sorttitle>
  <mpaa>Z0-GENERAL</mpaa>
  <outline>What the GROUND ZERO slots play.</outline>
  <plot>Built by tools/z0-gz-episode/reel.py. Swapped in place, never by hand.</plot>
  <tag>media</tag>
  <tag>tonight</tag>
  <tag>groundzero</tag>
</movie>
"""


def _part(src, folder):
    """One source in the house shape, kept under a name that changes when the
    source does.  Returns (file, frames)."""
    shape = media.probe(src)
    frames = max(1, round(shape.seconds * media.FPS))
    st = os.stat(src)
    key = "%s %d %d" % (os.path.realpath(src), st.st_size, st.st_mtime_ns)
    dst = os.path.join(folder, hashlib.sha256(key.encode()).hexdigest()[:24] + ".mov")
    if os.path.exists(dst):
        return dst, frames

    gain = 0.0
    if shape.audio_codec is not None:
        level = media.levels(src)
        gain = min(TARGET_LUFS - level.lufs, media.PEAK_DB - level.peak)
        if level.lufs <= media.SILENCE_LUFS:
            gain = 0.0

    media.encode(src, dst + ".new", shape, frames, plan.Framing.WHOLE, gain)
    if abs(media.probe(dst + ".new").seconds - shape.seconds) > 1.5 / media.FPS:
        raise media.MediaError("it is cut short")
    os.replace(dst + ".new", dst)
    return dst, frames


def _art(media_dir, seed):
    """Station art in an order that is the same every time for one episode."""
    folder = os.path.join(media_dir, plan.ART_DIR)
    names = sorted(n for n in os.listdir(folder) if n.endswith(".mp4"))
    random.Random(seed).shuffle(names)
    return [os.path.join(folder, n) for n in names]


def _fill(sources, seconds):
    """Enough of `sources`, repeated if it takes that, to cover `seconds`."""
    lengths = {}
    for src in itertools.cycle(sources):
        if seconds <= 0:
            return
        if src not in lengths:
            lengths[src] = media.probe(src).seconds
        seconds -= lengths[src]
        yield src


def _nfo(path):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            if fh.read() == NFO:
                return
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(NFO)


def build(media_dir, work, episode=None):
    cache, now = (os.path.join(os.path.abspath(work), d) for d in ("cache", "now"))
    shutil.rmtree(now, ignore_errors=True)
    os.makedirs(cache, exist_ok=True)
    os.makedirs(now)

    head, folder = os.path.join(media_dir, plan.TITLES_FILE), cache
    rest = [os.path.join(media_dir, plan.HOLD_FILE)]
    if episode:
        head, folder = episode, now
        rest = _art(media_dir, os.path.basename(episode))

    try:
        first, frames = _part(head, folder)
    except media.MediaError as err:
        if not episode:
            raise
        raise ClipError("%s cannot be read (%s). Copy it again, or take it out."
                        % (os.path.basename(episode), err)) from err

    # Each source is encoded once, however often it is used.
    order = list(_fill(rest, REEL_S - frames / media.FPS))
    with ThreadPoolExecutor(WORKERS) as pool:
        made = dict(zip(set(order), pool.map(lambda src: _part(src, cache)[0], set(order))))

    joined = os.path.join(now, "reel.mp4")
    media.join([first] + [made[src] for src in order], os.path.join(now, "parts.txt"),
               joined, seconds=REEL_S)
    shape = media.probe(joined)
    if abs(shape.seconds - REEL_S) > 0.5 / media.FPS:
        raise media.MediaError("the reel is %.3f s, not %d" % (shape.seconds, REEL_S))

    # In one move: the station may be reading the old one.
    out = os.path.join(media_dir, plan.REEL_FILE)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    _nfo(os.path.splitext(out)[0] + ".nfo")
    os.replace(joined, out)
    shutil.rmtree(now)
    return {"seconds": frames / media.FPS}


def airings(db, now):
    """When the playout has the reel booked next, in seconds since 1970."""
    conn = sqlite3.connect("file:%s?mode=ro" % db, uri=True)
    try:
        rows = conn.execute(
            "select i.Start from PlayoutItem i "
            "join MediaVersion v on v.OtherVideoId = i.MediaItemId "
            "join MediaFile f on f.MediaVersionId = v.Id "
            "where f.Path = ? order by i.Start", (MEDIA_IN_ETV + plan.REEL_FILE,)).fetchall()
    finally:
        conn.close()

    starts = [int(datetime.strptime(start[:19], "%Y-%m-%d %H:%M:%S")
                  .replace(tzinfo=timezone.utc).timestamp()) for (start,) in rows]
    return [s for s in starts if s > now][:NEXT_AIRINGS]


def main(argv):
    if len(argv) == 3 and argv[1] == "when":
        print(json.dumps({"airs": airings(argv[2], time.time())}))
        return 0
    if len(argv) not in (4, 5) or argv[1] != "build":
        sys.exit(__doc__)

    try:
        report = build(*argv[2:])
    except ClipError as err:
        print(err, file=sys.stderr)
        return EXIT_CLIP
    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
