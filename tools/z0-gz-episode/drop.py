#!/usr/bin/env python3
"""Watch the GROUND ZERO drop folder and build what is dropped in it.

    drop.py ROOT        one pass, as root on x; a timer runs it every minute

    ROOT/episode-01/ ──cp──▶ media/.z0-episodes/episode-01/
     (share, on x)             │  seen by x and by the playout node
                               ▼
                       episode.py, on the node (x has no ffmpeg)
                               │
    ROOT/EPISODE 01.mp4 ◀──────┘   and ROOT/episode-01/STATUS.txt

x only copies files.  The clips are opened inside the container.
Nothing here puts an episode on air: air.py does, from the On Air folder.
"""
import enum
import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import node
import plan

SETTLE_S = 120              # nothing has changed for this long: copying is over
RETRY_S = 1800
STATE = os.environ.get("Z0_EPISODE_STATE", "/var/lib/z0-episodes/state.json")

HOW_TO = """\
Put clips in the episode folder. Two minutes later the build starts.

1. Open the newest episode folder.
2. Drop clips into the numbered folders. Leave any folder empty to skip it.
   Clips dropped outside the folders go in The Interview.
3. Open STATUS.txt in that folder. It says when the episode is ready.
4. Watch the finished video. It appears next to this file.
5. To put it on air, move the video into the On Air folder. It plays at the
   next 19:00. Take it out again to stop it.

Clips play in name order. Put 1, 2, 3 at the front of a name to change it.
Put the word crop in a name to fill the screen. Otherwise the whole picture
shows, with black bars.
Change any clip and the episode builds again. Move the new video to the
On Air folder to replace the old one.
"""


class Verdict(enum.Enum):
    NOTHING = "no clips, or already built"
    WAIT = "still being copied"
    BUILD = "ready to build"


# ── looking at the folder ────────────────────────────────────────────────────
def fingerprint(ep):
    marks = []
    for rel in plan.clips(ep):
        st = os.stat(os.path.join(ep, rel))
        marks.append((rel, st.st_size, st.st_mtime_ns))
    return hashlib.sha256(json.dumps(marks).encode()).hexdigest()


def last_change(ep):
    """By ctime.  A copied clip keeps the date it was shot as its mtime."""
    return max(os.stat(os.path.join(ep, rel)).st_ctime for rel in plan.clips(ep))


def verdict(ep, built, now):
    if not plan.clips(ep) or fingerprint(ep) == built:
        return Verdict.NOTHING
    if now - last_change(ep) < SETTLE_S:
        return Verdict.WAIT
    return Verdict.BUILD


def episodes(root):
    return sorted(e.name for e in os.scandir(root)
                  if e.is_dir(follow_symlinks=False)
                  and e.name.lower().startswith("episode"))


def title(name):
    return name.replace("-", " ").upper()


# ── writing to the share ─────────────────────────────────────────────────────
def _publish(dst, fill):
    """Whole or not at all, and never through a link someone left there."""
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(dst), prefix=".z0-")
    try:
        with os.fdopen(fd, "wb") as fh:
            fill(fh)
        os.chmod(tmp, 0o664)
        os.replace(tmp, dst)
    except BaseException:
        os.unlink(tmp)
        raise


def say(path, text):
    # Windows Notepad reads this, so it gets a byte-order mark.
    data = text.encode("utf-8-sig")
    if os.path.isfile(path):
        with open(path, "rb") as fh:
            if fh.read() == data:
                return
    _publish(path, lambda fh: fh.write(data))


def ensure_spare(root):
    """There is always one empty episode to drop into."""
    names = episodes(root)
    if any(not plan.clips(os.path.join(root, n)) for n in names):
        return

    numbers = [int(d) for n in names
               if (d := "".join(c for c in n.split(" ")[0] if c.isdigit()))]
    ep = os.path.join(root, "episode-%02d" % (max(numbers, default=0) + 1))
    plan.make_folder(ep)
    for path in [ep] + [os.path.join(ep, s.folder) for s in plan.SEGMENTS]:
        os.chmod(path, 0o2775)


def _clock(seconds):
    whole = int(seconds)
    h, m, s = whole // 3600, whole // 60 % 60, whole % 60
    return "%d:%02d:%02d" % (h, m, s) if h else "%02d:%02d" % (m, s)


def ready_text(name, report):
    lines = ["READY. %s runs %s." % (title(name), _clock(report["seconds"])), ""]
    lines += ["%s    %s" % (_clock(p["start"]), p["label"]) for p in report["parts"]]
    if report["warnings"] or report["ignored"]:
        lines.append("")
    lines += report["warnings"]
    if report["ignored"]:
        lines.append("Not used: " + ", ".join(report["ignored"]))
    return "\n".join(lines) + "\n"


# ── building ─────────────────────────────────────────────────────────────────
def _build(root, name):
    """Returns what STATUS.txt should say."""
    ep = os.path.join(root, name)
    clips = {rel: os.path.join(ep, rel) for rel in plan.clips(ep)}
    base = node.stage(name, clips, names_only=plan.ignored(ep))
    there = node.there(name)
    try:
        report = node.run("episode.py", there + "/clips", node.MEDIA,
                          there + "/work", there + "/out.mp4")
        with open(os.path.join(base, "out.mp4"), "rb") as made:
            _publish(os.path.join(root, title(name) + ".mp4"),
                     lambda fh: shutil.copyfileobj(made, fh))
        return ready_text(name, report)
    except node.BadInput as err:
        return "PROBLEM. %s\n" % err
    finally:
        node.clear(name)


def _visit(root, name, seen, now):
    """One episode.  Returns its new state."""
    ep = os.path.join(root, name)
    status = os.path.join(ep, plan.STATUS_FILE)
    what = verdict(ep, seen.get("built"), now)
    if what is Verdict.NOTHING or now < seen.get("retry_at", 0):
        return seen
    if what is Verdict.WAIT:
        say(status, "WAITING. The build starts 2 minutes after the last clip arrives.\n")
        return seen

    # Taken before the copy: a clip that changes during the build is noticed.
    mark = fingerprint(ep)
    say(status, "BUILDING. Started at %s.\n" % time.strftime("%H:%M"))
    try:
        text = _build(root, name)
    except (node.NodeError, OSError, subprocess.CalledProcessError, ValueError) as err:
        print("%s: %s" % (name, err), file=sys.stderr)
        say(status, "PROBLEM. The build machine failed, not your clips. "
                    "It tries again in 30 minutes.\n")
        return {"built": seen.get("built"), "retry_at": time.time() + RETRY_S}

    say(status, text)
    print("%s: %s" % (name, text.splitlines()[0]))
    return {"built": mark}


def run(root):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(STATE + ".lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return

        state = {}
        if os.path.exists(STATE):
            with open(STATE, encoding="utf-8") as fh:
                state = json.load(fh)

        say(os.path.join(root, "HOW TO.txt"), HOW_TO)
        ensure_spare(root)
        for name in episodes(root):
            state[name] = _visit(root, name, state.get(name, {}), time.time())
            with open(STATE + ".new", "w", encoding="utf-8") as fh:
                json.dump(state, fh, indent=1)
            os.replace(STATE + ".new", STATE)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    run(sys.argv[1])
