#!/usr/bin/env python3
"""Checks on the GROUND ZERO slot: the card that holds it and what it books.

The COMING SOON card kept the first identity's reticle on air from 2026-08-14,
months after the titles had dropped it.  The rule was only written as a test
for the lockup (test_logo.py), so nothing failed.  This covers the card.

    python3 tools/z0-gz-open/test_card.py
"""
import importlib.util
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
CARD = os.path.join(REPO, "playout", "cards", "ground-zero.html")
CONTENT = os.path.join(REPO, "playout", "_content.yml")
sys.path[:0] = [HERE, os.path.join(REPO, "tools")]

SLOT_KEY = "gz_tonight"
# Class names and words of the old mark: rings, arms, dot, strapline.
TARGET_WORDS = r"reticle|crosshair|epicentre|\bcross\b|\bc[xy]\b"
# 19:00 every night, 22:00 Monday to Friday.
SLOTS_PER_WEEK = 7 + 5

FAILS = []


def check(cond, msg):
    if not cond:
        FAILS.append(msg)


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def strip_comments(html):
    return re.sub(r"<!--.*?-->|/\*.*?\*/", "", html, flags=re.S)


def week():
    """Every day's instruction list, as the generator writes it."""
    path = os.path.join(REPO, "tools", "z0-build-schedule.py")
    spec = importlib.util.spec_from_file_location("z0_build_schedule", path)
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    return [gen.z0_intervals.splice(gen.day_plan(name, day))
            for name, day in gen.WEEK.items()]


def test_card_has_no_target():
    found = re.findall(TARGET_WORDS, strip_comments(read(CARD)), flags=re.I)
    check(not found, "the card still draws a target: %s" % sorted(set(found)))


def test_card_wears_the_lockup():
    check('src="ground-zero-art.png"' in read(CARD),
          "the card does not use the lockup drawn by card_art.py")


def test_art_is_the_lockup():
    """The card's art is gzlogo's drawing, doubled: no second copy to drift."""
    from PIL import ImageChops

    import card_art
    import gzlogo

    art = card_art.draw()
    check(art.size == (card_art.CARD_W, card_art.ART_H),
          "the art is %r" % (art.size,))
    mark = gzlogo.lockup(1)[1]
    big = mark.resize((mark.width * 2, mark.height * 2), 0)
    left, top = card_art.mark_origin()
    crop = art.crop((left, top, left + big.width, top + big.height))
    solid = big.getchannel("A").point(lambda a: 255 if a else 0)
    off = ImageChops.difference(big.convert("RGB"), crop.convert("RGB"))
    off.paste((0, 0, 0), (0, 0), ImageChops.invert(solid))
    check(off.getbbox() is None, "the mark differs from the lockup in %r"
          % (off.getbbox(),))


def test_slots_play_tonights_file():
    """One file, cut on the clock, and nothing else under the title."""
    slots = 0
    for day in week():
        for i, ins in enumerate(day):
            if not str(ins.get("custom_title", "")).startswith("GROUND ZERO"):
                continue
            slots += 1
            name = ins["custom_title"]
            check(ins.get("content") == SLOT_KEY, "%s plays %r" % (name, ins.get("content")))
            check("pad_until" in ins and ins.get("trim") is True,
                  "%s is not cut on the clock" % name)
            check("COMING SOON" not in name, "the guide says COMING SOON over an episode")
            check(day[i - 1] == {"epg_group": True} and day[i + 1] == {"epg_group": False},
                  "%s is not one guide entry" % name)
    check(slots == SLOTS_PER_WEEK, "%d GROUND ZERO slots, not %d"
          % (slots, SLOTS_PER_WEEK))


def test_the_file_is_the_one_the_reel_builder_writes():
    """The key finds it by the tags reel.py gives it."""
    text = read(CONTENT)
    check(re.search(r"^\s+key: %s\n\s+query: 'type:other_video AND tag:tonight "
                    r"AND tag:groundzero'" % SLOT_KEY, text, flags=re.M),
          "_content.yml has no %s key" % SLOT_KEY)
    sys.path.insert(0, os.path.join(REPO, "tools", "z0-gz-episode"))
    import reel
    for tag in ("tonight", "groundzero"):
        check("<tag>%s</tag>" % tag in reel.NFO, "the reel is not tagged %s" % tag)
    check(reel.REEL_S > 65 * 60, "the reel can run out before its slot does")


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        try:
            t()
        except Exception as err:  # a missing module is a failure, not a crash
            FAILS.append("%s: %s: %s" % (t.__name__, type(err).__name__, err))
    for f in FAILS:
        print("FAIL", f)
    print("%d tests, %d failures" % (len(tests), len(FAILS)))
    sys.exit(1 if FAILS else 0)
