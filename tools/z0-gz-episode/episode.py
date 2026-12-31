#!/usr/bin/env python3
"""Build one GROUND ZERO episode from a folder of clips.

    episode.py EPISODE_DIR MEDIA_DIR WORK_DIR OUT.mp4

    clips ──▶ same shape, same loudness ──▶ joined with the titles and cards

MEDIA_DIR is the station's media folder, where the titles and cards live.
Prints a JSON report.  Exit 3 means a clip is at fault and the message on
stderr is fit to show to whoever dropped it.
"""
import json
import os
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import media
import plan

TARGET_LUFS = -16.0         # tools/normalize-ad.sh uses the same
MAX_GAIN_DB = 24.0          # past this it is mostly hiss
NO_SOUND_LUFS = -55.0
SLOT_S = 56 * 60           # the encore, the shorter of the two
WORKERS = 2
EXIT_CLIP = 3               # 2 is what python says when it cannot find a script


class ClipError(Exception):
    """A clip that cannot be used.  The message names it."""


def _name(ep, part):
    return os.path.relpath(part.path, ep) if part.kind == "clip" else part.label


def _gain(part, level):
    """Clips are recorded at any level and go through a limiter.  The titles
    are quiet on purpose and the cards are finished, so those move only as
    far as their own peaks allow."""
    wanted = TARGET_LUFS - level.lufs
    if part.kind == "clip":
        return min(wanted, MAX_GAIN_DB)
    return min(wanted, media.PEAK_DB - level.peak)


def _prepare(ep, media_dir, work, index, part):
    """One part, encoded.  Returns (file, frames, warnings)."""
    src = part.path if part.kind == "clip" else os.path.join(media_dir, part.path)
    dst = os.path.join(work, "part-%03d.mov" % index)
    name, warnings, gain = _name(ep, part), [], 0.0

    try:
        shape = media.probe(src)
        frames = max(1, round(shape.seconds * media.FPS))

        silent = shape.audio_codec is None
        if not silent:
            level = media.levels(src)
            silent = level.lufs < NO_SOUND_LUFS
            gain = 0.0 if silent else _gain(part, level)
        if silent and part.kind == "clip":
            warnings.append("%s has no sound." % name)

        media.encode(src, dst, shape, frames, part.framing, gain)
        made = media.probe(dst).seconds
    except media.MediaError as err:
        if part.kind != "clip":
            raise
        raise ClipError("%s cannot be read (%s). Copy it again, or take it out."
                        % (name, err)) from err

    # A file cut off half way still opens, and then runs out of picture.
    if abs(made - frames / media.FPS) > 1.5 / media.FPS:
        raise ClipError("%s stops after %d of %d seconds. Copy it again, or take it out."
                        % (name, made, shape.seconds))

    return dst, frames, warnings


def _gate(path, frames):
    shape = media.probe(path)
    house = ("h264", media.WIDTH, media.HEIGHT, "%d/1" % media.FPS, "aac", media.RATE, 2)
    if shape[:7] != house:
        raise media.MediaError("the episode came out as %r" % (shape,))
    if abs(shape.seconds - frames / media.FPS) > 0.1:
        raise media.MediaError("the episode is %.2f s, not %.2f"
                               % (shape.seconds, frames / media.FPS))


def build(ep, media_dir, work, out):
    order = plan.running_order(ep)
    if not order:
        raise ClipError("There are no clips in the folders yet.")

    # ffmpeg reads the parts list relative to the list, not to us.
    work = os.path.abspath(work)
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work)

    with ThreadPoolExecutor(WORKERS) as pool:
        jobs = [pool.submit(_prepare, ep, media_dir, work, i, part)
                for i, part in enumerate(order)]
        try:
            made = [job.result() for job in jobs]
        except Exception:
            pool.shutdown(cancel_futures=True)
            raise

    total = sum(frames for _, frames, _ in made)
    joined = os.path.join(work, "joined.mp4")
    media.join([path for path, _, _ in made], os.path.join(work, "parts.txt"), joined)
    _gate(joined, total)

    # Where each part starts, so a clip in the wrong place is easy to find.
    at, parts = 0, []
    for part, (_, frames, _) in zip(order, made):
        parts.append({"start": at / media.FPS, "kind": part.kind, "label": part.label})
        at += frames

    warnings = [w for _, _, some in made for w in some]
    if total > SLOT_S * media.FPS:
        warnings.append("It is longer than its 56 minute slot. The end is cut.")

    shutil.copyfile(joined, out + ".part")
    os.replace(out + ".part", out)
    shutil.rmtree(work)
    return {"seconds": total / media.FPS, "parts": parts,
            "ignored": plan.ignored(ep), "warnings": warnings}


def main(argv):
    if len(argv) != 5:
        sys.exit(__doc__)
    try:
        report = build(*argv[1:])
    except ClipError as err:
        print(err, file=sys.stderr)
        return EXIT_CLIP

    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
