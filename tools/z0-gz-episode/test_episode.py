#!/usr/bin/env python3
"""Checks on the GROUND ZERO episode maker.

    python3 tools/z0-gz-episode/test_episode.py

The folder rules run anywhere.  The picture and sound checks build a short
episode from generated clips and need ffmpeg; without it they are reported as
SKIPPED, not as passes.
"""
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

FAILS = []
SKIPPED = []
NEEDS_FFMPEG = shutil.which("ffmpeg") is None
LOUDNESS_SPREAD = 2.0       # LU between clips after levelling


def check(cond, msg):
    if not cond:
        FAILS.append(msg)


def touch(root, *names):
    for name in names:
        path = os.path.join(root, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(name)


# ── the folder rules ─────────────────────────────────────────────────────────
def test_running_order(tmp):
    import plan
    ep = os.path.join(tmp, "episode-01")
    touch(ep, "5 The Verdict/z.mov", "2 The Interview/IMG_10.MOV",
          "2 The Interview/IMG_9.MOV", "1 Contact/a.mp4")
    order = [(p.kind, p.label) for p in plan.running_order(ep)]
    check(order == [
        ("titles", "Opening titles"),
        ("card", "CONTACT"), ("clip", "a.mp4"),
        ("card", "THE INTERVIEW"), ("clip", "IMG_9.MOV"), ("clip", "IMG_10.MOV"),
        ("card", "THE VERDICT"), ("clip", "z.mov"),
        ("card", "NEXT CONTACT")], "running order is %r" % order)


def test_empty_segments_have_no_card(tmp):
    import plan
    ep = os.path.join(tmp, "episode-01")
    plan.make_folder(ep)
    check(plan.running_order(ep) == [], "an empty folder has a running order")
    touch(ep, "3 The Baguette Test/x.mp4")
    cards = [p.label for p in plan.running_order(ep) if p.kind == "card"]
    check(cards == ["THE BAGUETTE TEST", "NEXT CONTACT"], "cards are %r" % cards)


def test_loose_clips_are_the_interview(tmp):
    import plan
    ep = os.path.join(tmp, "episode-01")
    touch(ep, "b.mp4", "2 The Interview/a.mp4")
    labels = [p.label for p in plan.running_order(ep)]
    check(labels == ["Opening titles", "THE INTERVIEW", "a.mp4", "b.mp4",
                     "NEXT CONTACT"], "loose clips: %r" % labels)


def test_junk_is_reported_not_used(tmp):
    import plan
    ep = os.path.join(tmp, "episode-01")
    touch(ep, "1 Contact/a.mp4", "1 Contact/._a.mp4", "1 Contact/.DS_Store",
          "1 Contact/Thumbs.db", "notes.docx", "STATUS.txt", "Bloopers/c.mp4")
    clips = [p.label for p in plan.running_order(ep) if p.kind == "clip"]
    check(clips == ["a.mp4"], "clips are %r" % clips)
    check(plan.ignored(ep) == ["Bloopers/c.mp4", "notes.docx"],
          "ignored is %r" % plan.ignored(ep))


def test_folder_name_is_forgiving(tmp):
    import plan
    ep = os.path.join(tmp, "episode-01")
    touch(ep, "2/a.mp4", "field notes/b.mp4")
    labels = [p.label for p in plan.running_order(ep) if p.kind == "card"]
    check(labels == ["THE INTERVIEW", "FIELD NOTES", "NEXT CONTACT"],
          "cards are %r" % labels)


def test_crop_is_a_word_in_the_name(tmp):
    import plan
    ep = os.path.join(tmp, "episode-01")
    touch(ep, "1 Contact/a crop.mp4", "1 Contact/b-CROP.mov",
          "1 Contact/cropduster.mp4", "1 Contact/d.mp4")
    fits = {p.label: p.framing.name for p in plan.running_order(ep)
            if p.kind == "clip"}
    check(fits == {"a crop.mp4": "FILL", "b-CROP.mov": "FILL",
                   "cropduster.mp4": "WHOLE", "d.mp4": "WHOLE"},
          "framing is %r" % fits)


# ── the drop folder ──────────────────────────────────────────────────────────
def test_drop_waits_then_builds_once(tmp):
    import drop
    ep = os.path.join(tmp, "episode-01")
    touch(ep, "1 Contact/a.mp4")
    changed = drop.last_change(ep)
    early, late = changed + drop.SETTLE_S - 1, changed + drop.SETTLE_S + 1
    check(drop.verdict(ep, None, early).name == "WAIT", "did not wait")
    check(drop.verdict(ep, None, late).name == "BUILD", "did not build")
    mark = drop.fingerprint(ep)
    check(drop.verdict(ep, mark, late).name == "NOTHING", "built twice")
    touch(ep, "1 Contact/b.mp4")
    check(drop.fingerprint(ep) != mark, "a new clip did not change the mark")


def test_old_file_dates_still_wait(tmp):
    """Windows keeps a clip's own date when it copies, so the date the clip
    was shot says nothing about whether the copy is finished."""
    import drop
    ep = os.path.join(tmp, "episode-01")
    touch(ep, "1 Contact/a.mp4")
    clip = os.path.join(ep, "1 Contact/a.mp4")
    os.utime(clip, (0, 0))
    now = os.stat(clip).st_ctime + 1
    check(drop.verdict(ep, None, now).name == "WAIT", "trusted the shoot date")


def test_there_is_always_an_empty_episode(tmp):
    import drop
    import plan
    drop.ensure_spare(tmp)
    check(sorted(os.listdir(tmp)) == ["episode-01"], "no first folder")
    check(len(os.listdir(os.path.join(tmp, "episode-01"))) == 5, "not 5 segments")
    drop.ensure_spare(tmp)
    check(sorted(os.listdir(tmp)) == ["episode-01"], "made a second spare")
    touch(tmp, "episode-01/1 Contact/a.mp4")
    drop.ensure_spare(tmp)
    check(plan.running_order(os.path.join(tmp, "episode-02")) == []
          and os.path.isdir(os.path.join(tmp, "episode-02")), "no spare after use")


def test_a_pass_over_the_folder(tmp):
    """Build, report, and try again only when trying again can help."""
    import drop
    import node
    root, stage = os.path.join(tmp, "share"), os.path.join(tmp, "media/.z0-episodes")
    ep, video = root + "/episode-01", root + "/EPISODE 01.mp4"
    touch(ep, "1 Contact/a.mp4")
    calls, answer = [], {}

    def build(tool, *args):
        calls.append(sorted(os.listdir(os.path.join(stage, "episode-01/clips"))))
        if "error" in answer:
            raise node.NodeError(answer["error"])
        if "problem" in answer:
            raise node.BadInput(answer["problem"])
        touch(os.path.join(stage, "episode-01"), "out.mp4")
        return {"seconds": 60.0, "parts": [], "ignored": [], "warnings": []}

    real = (node.run, node.MEDIA_ON_X, drop.STATE, drop.SETTLE_S, drop.os.chown)
    node.run, node.MEDIA_ON_X = build, os.path.join(tmp, "media")
    drop.STATE, drop.SETTLE_S = os.path.join(tmp, "state/state.json"), 0
    drop.os.chown = lambda *a: None

    def one_pass():
        drop.run(root)
        with open(ep + "/STATUS.txt", encoding="utf-8-sig") as fh:
            return fh.read()

    try:
        answer["error"] = "node is down"
        check("tries again" in one_pass(), "a machine fault is not explained")
        one_pass()
        check(len(calls) == 1, "a machine fault is retried at once")
        os.unlink(drop.STATE)

        answer.clear()
        answer["problem"] = "1 Contact/a.mp4 cannot be read."
        check(one_pass() == "PROBLEM. 1 Contact/a.mp4 cannot be read.\n", "wrong problem")
        check(not os.path.exists(video), "a problem left a video")
        one_pass()
        check(len(calls) == 2, "a bad clip is rebuilt without a change")

        answer.clear()
        touch(ep, "1 Contact/b.mp4")
        check(one_pass().startswith("READY. EPISODE 01"), "not ready")
        check(os.path.isfile(video), "no video")
        check(os.stat(video).st_mode & 0o777 == 0o664, "the share cannot edit the video")
        check(os.listdir(stage) == [], "copies of the clips are left behind")
        check(sorted(os.listdir(root)) == ["EPISODE 01.mp4", "HOW TO.txt",
              "episode-01", "episode-02"], "the folder holds %r" % os.listdir(root))
    finally:
        node.run, node.MEDIA_ON_X, drop.STATE, drop.SETTLE_S, drop.os.chown = real


def test_links_are_not_followed(tmp):
    import plan
    ep = os.path.join(tmp, "episode-01")
    touch(tmp, "secret.mp4")
    plan.make_folder(ep)
    os.symlink(os.path.join(tmp, "secret.mp4"), ep + "/1 Contact/a.mp4")
    check(plan.running_order(ep) == [], "a link was used as a clip")


def test_status_is_plain(tmp):
    import drop
    text = drop.ready_text("episode-01", {
        "seconds": 754.0, "ignored": ["notes.docx"], "warnings": [],
        "parts": [{"start": 0.0, "kind": "titles", "label": "Opening titles"},
                  {"start": 60.0, "kind": "card", "label": "CONTACT"},
                  {"start": 64.0, "kind": "clip", "label": "a.mp4"}]})
    check(text.splitlines()[0] == "READY. EPISODE 01 runs 12:34.", text)
    check("01:04    a.mp4" in text, text)
    check("Not used: notes.docx" in text, text)


# ── picture and sound ────────────────────────────────────────────────────────
def ff(*args):
    subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", *args],
                   check=True)


def clip(path, colour, size, seconds, volume=None, rate=30, extra=()):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    args = ["-f", "lavfi", "-i", "color=%s:s=%s:r=%s:d=%s" % (colour, size, rate, seconds)]
    if volume is not None:
        args += ["-f", "lavfi", "-i",
                 "sine=f=440:r=44100:d=%s,volume=%s" % (seconds, volume)]
    ff(*args, *(extra or ("-pix_fmt", "yuv420p")), path)


def furniture(root):
    import plan
    first = os.path.join(root, plan.TITLES_FILE)
    clip(first, "white", "640x480", 1, volume="-12dB")
    for slug in plan.CARD_SLUGS:
        card = os.path.join(root, plan.card_file(slug))
        os.makedirs(os.path.dirname(card), exist_ok=True)
        shutil.copyfile(first, card)


def pixel(path, at, x, y):
    out = subprocess.run(
        ["ffmpeg", "-nostdin", "-loglevel", "error", "-ss", str(at), "-i", path, "-frames:v", "1",
         "-vf", "crop=2:2:%d:%d,scale=1:1" % (x, y), "-f", "rawvideo",
         "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    return tuple(out[:3])


def is_colour(rgb, name):
    high = {"red": (1, 0, 0), "green": (0, 1, 0), "blue": (0, 0, 1),
            "black": (0, 0, 0), "white": (1, 1, 1)}[name]
    return all((v > 90) if h else (v < 70) for v, h in zip(rgb, high))


def test_builds_a_whole_episode(tmp):
    import episode
    import media
    ep, furn = os.path.join(tmp, "episode-01"), os.path.join(tmp, "furniture")
    furniture(furn)
    # What people really drop: an upright phone clip, a loud wide one at 25
    # fps, a quiet one, and one with no sound at all.
    # lavfi's sine starts 18 dB down, so these are about -7 and -34 LUFS.
    clip(ep + "/1 Contact/a.mp4", "red", "360x640", 4, "15dB")
    clip(ep + "/2 The Interview/1.mov", "green", "1280x720", 4, "-12dB", rate=25)
    clip(ep + "/2 The Interview/2 crop.mov", "blue", "1280x720", 2)
    out = os.path.join(tmp, "out.mp4")
    report = episode.build(ep, furn, os.path.join(tmp, "work"), out)

    shape = media.probe(out)
    check((shape.codec, shape.width, shape.height, shape.rate)
          == ("h264", 640, 480, "30/1"), "video is %r" % (shape,))
    check((shape.audio_codec, shape.audio_rate, shape.channels)
          == ("aac", 48000, 2), "audio is %r" % (shape,))
    # titles 1, card 1, a 4, card 1, 1.mov 4, 2.mov 2, card 1
    check(abs(shape.seconds - 14) < 0.1, "runs %.2f s, not 14" % shape.seconds)
    check(abs(report["seconds"] - 14) < 0.1, "reports %r" % report["seconds"])

    check(is_colour(pixel(out, 4, 320, 240), "red"), "contact clip is missing")
    check(is_colour(pixel(out, 4, 20, 240), "black"), "upright clip has no bars")
    check(is_colour(pixel(out, 9, 320, 240), "green"), "interview is missing")
    check(is_colour(pixel(out, 9, 320, 20), "black"), "wide clip has no bars")
    check(is_colour(pixel(out, 12, 320, 20), "blue"), "crop did not fill the frame")
    check(is_colour(pixel(out, 13.5, 320, 240), "white"), "no closing card")

    loud = media.loudness(out, start=2.2, seconds=3.6)
    quiet = media.loudness(out, start=7.2, seconds=3.6)
    check(abs(loud - quiet) < LOUDNESS_SPREAD,
          "clips are %.1f and %.1f LUFS" % (loud, quiet))


def test_hdr_is_not_left_grey(tmp):
    """Phones film in HLG by default.  Its white sits at 75% signal, so played
    as SDR a white wall is grey.  Mid grey is no test: HLG keeps it in place."""
    import episode
    import media
    ep, furn = os.path.join(tmp, "episode-01"), os.path.join(tmp, "furniture")
    furniture(furn)
    clip(ep + "/1 Contact/1 hdr.mov", "0xC0C0C0", "640x360", 1, extra=(
        # The tags go on the frames.  Given only as output options, the
        # transfer never reached the file and this tested nothing.
        "-vf", "format=yuv420p10le,setparams=color_trc=arib-std-b67:"
        "color_primaries=bt2020:colorspace=bt2020nc:range=tv",
        "-c:v", "libx265", "-preset", "ultrafast", "-x265-params", "log-level=none",
        "-tag:v", "hvc1"))
    check(media.probe(ep + "/1 Contact/1 hdr.mov").transfer == "arib-std-b67",
          "the test clip is not HDR")
    clip(ep + "/1 Contact/2 sdr.mov", "0xC0C0C0", "640x360", 1)
    out = os.path.join(tmp, "out.mp4")
    episode.build(ep, furn, os.path.join(tmp, "work"), out)
    hdr, sdr = pixel(out, 2.5, 320, 240), pixel(out, 3.5, 320, 240)
    check(is_colour(pixel(out, 2.5, 320, 10), "black"), "bars are not black")
    check(abs(sdr[0] - 192) < 8, "an ordinary clip changed: %r" % (sdr,))
    check(min(hdr) > 215, "HDR white is still grey: %r" % (hdr,))
    check(max(hdr) - min(hdr) < 12, "white is no longer white: %r" % (hdr,))


def test_colours_survive(tmp):
    """HD is BT.709, old SD is BT.601, and some phones record full range.
    Mixed up, greens shift and blacks turn grey."""
    import episode
    ep, furn = os.path.join(tmp, "episode-01"), os.path.join(tmp, "furniture")
    furniture(furn)
    clip(ep + "/1 Contact/1 hd.mov", "0x30A040", "1280x720", 1, extra=(
        "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,"
        "setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709"))
    clip(ep + "/1 Contact/2 sd.mov", "0x30A040", "640x480", 1, extra=(
        "-vf", "scale=out_color_matrix=bt601:out_range=tv,format=yuv420p"))
    clip(ep + "/1 Contact/3 full.mov", "0x30A040", "1280x720", 1, extra=(
        "-vf", "scale=out_color_matrix=bt709:out_range=pc,format=yuv420p,"
        "setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=pc"))
    out = os.path.join(tmp, "out.mp4")
    # A relative work folder, as typed by hand.
    before = os.getcwd()
    os.chdir(tmp)
    try:
        episode.build(ep, furn, "work", out)
    finally:
        os.chdir(before)
    for at, name in ((2.5, "HD"), (3.5, "SD"), (4.5, "full range")):
        got = pixel(out, at, 320, 240)
        off = max(abs(a - b) for a, b in zip(got, (0x30, 0xA0, 0x40)))
        check(off < 8, "%s green came out as %r" % (name, got))


def test_a_broken_clip_is_named(tmp):
    import episode
    ep, furn = os.path.join(tmp, "episode-01"), os.path.join(tmp, "furniture")
    furniture(furn)
    touch(ep, "1 Contact/half copied.mov")
    out = os.path.join(tmp, "out.mp4")
    try:
        episode.build(ep, furn, os.path.join(tmp, "work"), out)
        check(False, "a broken clip built an episode")
    except episode.ClipError as err:
        check("1 Contact/half copied.mov" in str(err), "error is %r" % str(err))
    check(not os.path.exists(out), "a broken build left a file behind")


FFMPEG_TESTS = (test_builds_a_whole_episode, test_hdr_is_not_left_grey,
                test_colours_survive,
                test_a_broken_clip_is_named)

if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    if len(sys.argv) > 1:
        tests = [t for t in tests if t.__name__ in sys.argv[1:]]
    ran = 0
    for t in tests:
        if t in FFMPEG_TESTS and NEEDS_FFMPEG:
            SKIPPED.append(t.__name__)
            continue
        ran += 1
        with tempfile.TemporaryDirectory(prefix="gz-episode-") as tmp:
            try:
                t(tmp)
            except Exception as err:
                FAILS.append("%s: %s: %s" % (t.__name__, type(err).__name__, err))
    for f in FAILS:
        print("FAIL", f)
    for s in SKIPPED:
        print("SKIPPED (no ffmpeg)", s)
    print("%d ran, %d skipped, %d failures" % (ran, len(SKIPPED), len(FAILS)))
    sys.exit(1 if FAILS else 0)
