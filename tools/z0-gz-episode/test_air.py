#!/usr/bin/env python3
"""Checks on the On Air folder: what plays at 19:00, and when it may change.

    python3 tools/z0-gz-episode/test_air.py

The picture checks need ffmpeg; without it they are reported as SKIPPED.
"""
import os
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_episode import NEEDS_FFMPEG, clip, furniture, is_colour, pixel, touch

FAILS = []


def check(cond, msg):
    if not cond:
        FAILS.append(msg)


def at(day, clock):
    """A January 2027 moment, as seconds."""
    hour, minute = map(int, clock.split(":"))
    return datetime(2027, 1, day, hour, minute).timestamp()


class Station:
    """Stands in for the node: remembers which reel was put in place."""

    def __init__(self, tmp):
        import air
        self.air, self.root = air, os.path.join(tmp, "share")
        self.folder = os.path.join(self.root, "On Air")
        self.reels, self.bad, self.booked, self.down = [], {}, [], False
        media = os.path.join(tmp, "media")
        touch(media, air.plan.TITLES_FILE, air.plan.HOLD_FILE)
        self.swap = {(air, "STATE"): os.path.join(tmp, "state/air.json"),
                     (air, "SETTLE_S"): -10**12,        # files here are new
                     (air.node, "MEDIA_ON_X"): media,
                     (air.node, "stage"): lambda name, clips, **k: list(clips)[0],
                     (air.node, "clear"): lambda name: None,
                     (air.node, "workdir"): lambda name: name,
                     (air.node, "run"): self._run}

    def _run(self, tool, *args):
        if args[0] == "when":
            return {"airs": self.booked}
        if os.path.exists(self.folder + "/STATUS.txt"):
            with open(self.folder + "/STATUS.txt", encoding="utf-8-sig") as fh:
                self.during = fh.read()
        if self.down:
            raise self.air.node.NodeError("node is down")
        name = os.path.basename(args[-1]) if args[-1].endswith(".mp4") else "card"
        if name in self.bad:
            raise self.air.node.BadInput(self.bad[name])
        self.reels.append(name)
        return {"seconds": 720.0}

    def __enter__(self):
        self.real = {k: getattr(*k) for k in self.swap}
        for (where, name), value in self.swap.items():
            setattr(where, name, value)
        os.makedirs(self.root)
        return self

    def __exit__(self, *exc):
        for (where, name), value in self.real.items():
            setattr(where, name, value)

    def approve(self, *names):
        touch(self.folder, *names)

    def pull(self, name):
        os.unlink(os.path.join(self.folder, name))

    def look(self, now):
        """One pass.  Returns what is in place and what STATUS.txt says."""
        self.air.run(self.root, now)
        with open(self.folder + "/STATUS.txt", encoding="utf-8-sig") as fh:
            return self.reels[-1] if self.reels else None, fh.read()


# ── what plays ───────────────────────────────────────────────────────────────
def test_an_empty_folder_plays_the_card(tmp):
    with Station(tmp) as z0:
        reel, text = z0.look(at(2, "12:00"))
        check(reel == "card", "an empty folder put %r in place" % reel)
        check(text.startswith("EMPTY."), text)
        z0.look(at(2, "12:01"))
        check(z0.reels == ["card"], "the card was built twice")


def test_an_approved_episode_replaces_the_card(tmp):
    with Station(tmp) as z0:
        z0.look(at(2, "12:00"))
        z0.approve("EPISODE 01.mp4")
        z0.booked = [at(2, "18:58"), at(3, "18:59")]
        reel, text = z0.look(at(2, "12:05"))
        check(reel == "EPISODE 01.mp4", "%r is in place" % reel)
        check(text.splitlines()[0] == "ON AIR. EPISODE 01 plays Sat 2 Jan 19:00.", text)


def test_status_does_not_promise_an_unbooked_slot(tmp):
    with Station(tmp) as z0:
        z0.approve("EPISODE 01.mp4")
        _, text = z0.look(at(2, "12:00"))
        check(text.startswith("READY.") and "not booked" in text, text)


def test_new_episodes_go_first_then_take_turns(tmp):
    with Station(tmp) as z0:
        z0.approve("EPISODE 01.mp4")
        night = lambda day: z0.look(at(day, "12:00"))[0]
        check(night(2) == "EPISODE 01.mp4", "first night")
        check(night(3) == "EPISODE 01.mp4", "one episode repeats")
        z0.approve("EPISODE 02.mp4")
        check(night(4) == "EPISODE 02.mp4", "the new one waits")
        check([night(5), night(6), night(7)] == ["EPISODE 01.mp4", "EPISODE 02.mp4",
              "EPISODE 01.mp4"], "turns are %r" % z0.reels)


# ── when it may change ───────────────────────────────────────────────────────
def test_the_evening_is_left_alone(tmp):
    """The encore repeats the 19:00 episode, whatever arrives in between."""
    with Station(tmp) as z0:
        z0.approve("EPISODE 01.mp4")
        z0.look(at(2, "12:00"))
        z0.look(at(3, "12:00"))
        z0.approve("EPISODE 02.mp4")
        for clock in ("18:50", "19:30", "21:00", "22:30"):
            check(z0.look(at(3, clock))[0] == "EPISODE 01.mp4", "changed at " + clock)
        check(z0.look(at(3, "23:05"))[0] == "EPISODE 02.mp4", "not ready for tomorrow")


def test_the_card_can_give_way_between_the_slots(tmp):
    with Station(tmp) as z0:
        z0.look(at(4, "12:00"))
        z0.approve("EPISODE 01.mp4")
        check(z0.look(at(4, "19:30"))[0] == "card", "changed during the slot")
        check(z0.look(at(4, "20:30"))[0] == "EPISODE 01.mp4", "missed the encore")


def test_pulling_an_episode_works_at_once(tmp):
    with Station(tmp) as z0:
        z0.approve("EPISODE 01.mp4")
        z0.look(at(2, "12:00"))
        z0.pull("EPISODE 01.mp4")
        reel, text = z0.look(at(2, "19:10"))
        check(reel == "card", "a pulled episode stays on air")
        check(text.startswith("EMPTY."), text)


def test_a_new_card_reaches_the_reel(tmp):
    with Station(tmp) as z0:
        z0.look(at(2, "12:00"))
        with open(os.path.join(z0.air.node.MEDIA_ON_X, z0.air.plan.HOLD_FILE), "a") as fh:
            fh.write("redrawn")
        z0.look(at(2, "12:01"))
        check(z0.reels == ["card", "card"], "the reel kept the old card")


# ── when something is wrong ──────────────────────────────────────────────────
def test_a_bad_file_is_named_and_skipped(tmp):
    with Station(tmp) as z0:
        z0.approve("EPISODE 01.mp4", "EPISODE 02.mp4")
        z0.bad = {"EPISODE 01.mp4": "EPISODE 01.mp4 cannot be read."}
        z0.booked = [at(2, "18:58")]
        reel, text = z0.look(at(2, "12:00"))
        check(reel == "EPISODE 02.mp4", "%r is in place" % reel)
        check("PROBLEM. EPISODE 01.mp4 cannot be read." in text, text)


def test_status_says_when_it_is_working(tmp):
    # A build takes minutes.  STATUS.txt said EMPTY for all of them.
    with Station(tmp) as z0:
        z0.look(at(2, "12:00"))
        z0.approve("EPISODE 01.mp4")
        _, text = z0.look(at(2, "12:05"))
        check(z0.during.startswith("WORKING. EPISODE 01 "), z0.during)
        check(text.startswith("READY."), text)
        z0.pull("EPISODE 01.mp4")
        _, text = z0.look(at(2, "12:10"))
        check(z0.during.startswith("WORKING.") and "coming soon" in z0.during, z0.during)
        check(text.startswith("EMPTY."), text)


def test_a_machine_fault_keeps_the_old_reel(tmp):
    with Station(tmp) as z0:
        z0.look(at(2, "12:00"))
        z0.approve("EPISODE 01.mp4")
        z0.down = True
        _, text = z0.look(at(2, "12:05"))
        check(text.startswith("PROBLEM.") and "tries again" in text, text)
        z0.down = False
        check(z0.look(at(2, "12:06"))[0] == "card", "retried at once")
        check(z0.look(at(2, "12:20"))[0] == "EPISODE 01.mp4", "did not retry")


def test_a_folder_is_not_an_episode(tmp):
    with Station(tmp) as z0:
        z0.approve("episode-01/1 Contact/a.mp4", "notes.txt")
        reel, text = z0.look(at(2, "12:00"))
        check(reel == "card", "%r is in place" % reel)
        check("Not used: episode-01, notes.txt" in text, text)


# ── the reel itself ──────────────────────────────────────────────────────────
REEL_S = 8


def build_reel(tmp, episode_colour=None, seconds=3, art=()):
    import plan
    import reel
    media_dir = os.path.join(tmp, "media")
    furniture(media_dir)
    clip(os.path.join(media_dir, plan.HOLD_FILE), "red", "640x480", 2, "-12dB")
    for i, colour in enumerate(("blue", "green")):
        clip(os.path.join(media_dir, "generative/z0-%d.mp4" % i), colour, "854x480", 3, *art)
    args = []
    if episode_colour:
        args = [os.path.join(tmp, "EPISODE 01.mp4")]
        clip(args[0], episode_colour, "640x480", seconds, "-12dB")

    before, reel.REEL_S = reel.REEL_S, REEL_S
    try:
        report = reel.build(media_dir, os.path.join(tmp, "work"), *args)
    finally:
        reel.REEL_S = before
    return os.path.join(media_dir, plan.REEL_FILE), report


def test_reel_without_an_episode(tmp):
    import media
    path, _ = build_reel(tmp)
    check(abs(media.probe(path).seconds - REEL_S) < 0.02, "wrong length")
    check(is_colour(pixel(path, 0.5, 320, 240), "white"), "no titles")
    for t in (1.5, 4, 7.5):
        check(is_colour(pixel(path, t, 320, 240), "red"), "no card at %s" % t)
    with open(path[:-4] + ".nfo", encoding="utf-8") as fh:
        nfo = fh.read()
    check("<tag>tonight</tag>" in nfo and "<tag>groundzero</tag>" in nfo, nfo)
    left = sorted(os.listdir(os.path.dirname(path)))
    check(len(left) == 2, "the folder holds %r" % left)


def test_reel_with_an_episode(tmp):
    import media
    path, report = build_reel(tmp, "white")
    check(report["seconds"] == 3, "the episode is %r" % report)
    check(abs(media.probe(path).seconds - REEL_S) < 0.02, "wrong length")
    check(is_colour(pixel(path, 1.5, 320, 240), "white"), "no episode")
    for t in (3.5, 5.5, 7.5):
        rgb = pixel(path, t, 320, 240)
        check(is_colour(rgb, "blue") or is_colour(rgb, "green"),
              "%r at %s is not station art" % (rgb, t))


def test_a_long_episode_is_cut_to_the_reel(tmp):
    import media
    path, _ = build_reel(tmp, "white", seconds=10)
    check(abs(media.probe(path).seconds - REEL_S) < 0.02, "wrong length")
    check(is_colour(pixel(path, 7.5, 320, 240), "white"), "the episode stops early")


def test_a_late_picture_leaves_no_gap(tmp):
    # Ten of the station's own clips start their picture one frame after
    # their sound.  Joined, each one left a hole and made the reel longer.
    late = ("-12dB", 30, ("-vf", "setpts=PTS+1/(30*TB)", "-pix_fmt", "yuv420p"))
    path, _ = build_reel(tmp, "white", art=late)
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v",
                          "-show_entries", "packet=pts_time", "-of", "csv=p=0", path],
                         capture_output=True, text=True, check=True).stdout.split()
    times = sorted(float(t.strip(",")) for t in out)
    check(len(times) == REEL_S * 30, "%d pictures, not %d" % (len(times), REEL_S * 30))
    widest = max(b - a for a, b in zip(times, times[1:]))
    check(widest < 0.034, "a hole of %.3f s" % widest)


def test_airings_come_from_the_playout(tmp):
    import plan
    import reel
    db = os.path.join(tmp, "db.sqlite3")
    conn = sqlite3.connect(db)
    conn.executescript("""
        create table PlayoutItem (Start text, MediaItemId int);
        create table MediaVersion (Id int, OtherVideoId int);
        create table MediaFile (Path text, MediaVersionId int);
        insert into MediaVersion values (1, 10), (2, 20);
        insert into MediaFile values ('/media/%s', 1), ('/media/other.mp4', 2);
        insert into PlayoutItem values
          ('2027-01-03 01:58:03.48', 10), ('2027-01-03 01:59:00', 20),
          ('2027-01-04 01:59:51', 10), ('2027-01-01 01:58:00', 10);
    """ % plan.REEL_FILE)
    conn.commit()
    conn.close()
    day2 = 1798761600 + 86400          # 2027-01-02 00:00 UTC
    check(reel.airings(db, day2) == [day2 + 86400 + 7083, day2 + 2 * 86400 + 7191],
          "airings are %r" % reel.airings(db, day2))


FFMPEG_TESTS = (test_reel_without_an_episode, test_reel_with_an_episode,
                test_a_long_episode_is_cut_to_the_reel,
                test_a_late_picture_leaves_no_gap)

if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    if len(sys.argv) > 1:
        tests = [t for t in tests if t.__name__ in sys.argv[1:]]
    ran = 0
    for t in tests:
        if t in FFMPEG_TESTS and NEEDS_FFMPEG:
            print("SKIPPED (no ffmpeg)", t.__name__)
            continue
        ran += 1
        with tempfile.TemporaryDirectory(prefix="gz-air-") as tmp:
            try:
                t(tmp)
            except Exception as err:
                FAILS.append("%s: %s: %s" % (t.__name__, type(err).__name__, err))
    for f in FAILS:
        print("FAIL", f)
    print("%d ran, %d skipped, %d failures" % (ran, len(tests) - ran, len(FAILS)))
    sys.exit(1 if FAILS else 0)
