"""ffmpeg and ffprobe, and nothing about episodes."""
import json
import re
import subprocess
from collections import namedtuple

from plan import Framing

WIDTH, HEIGHT, FPS, RATE = 640, 480, 30, 48000
SAMPLES = RATE // FPS           # per frame, exactly
PEAK_DB = -1.5
SILENCE_LUFS = -70.0            # what ebur128 says when there is nothing
THREADS = "2"                   # the playout node is on air while this runs
HDR = ("arib-std-b67", "smpte2084")

Shape = namedtuple("Shape", "codec width height rate audio_codec audio_rate "
                            "channels seconds transfer")
Levels = namedtuple("Levels", "lufs peak")

# HDR white is 203 nits (BT.2408), so that is what becomes SDR white.  mobius
# leaves everything below 60% alone and rolls off above.  Measured on HLG bars:
# 18% grey 110, white 234, peak 252.  The default 0.3 left white at 217.
TONEMAP = ("zscale=t=linear:npl=203,format=gbrpf32le,zscale=p=bt709,"
           "tonemap=mobius:param=0.6:desat=0,zscale=t=bt709:m=bt709:r=tv,")


class MediaError(Exception):
    pass


def _run(args):
    done = subprocess.run(args, capture_output=True, text=True, errors="replace")
    if done.returncode != 0:
        lines = done.stderr.strip().splitlines()
        raise MediaError(lines[-1] if lines else "%s failed" % args[0])
    return done


def _seconds(video, whole):
    """The picture's own length.  Matroska keeps it in a tag or not at all."""
    for value in (video.get("duration"), whole.get("duration")):
        if value not in (None, "N/A"):
            return float(value)
    raise MediaError("it has no length")


def probe(path):
    out = _run(["ffprobe", "-v", "error", "-show_streams", "-show_format",
                "-of", "json", path]).stdout
    info = json.loads(out)
    streams = info.get("streams", [])

    # A cover picture is a video stream too.
    video = next((s for s in streams if s["codec_type"] == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    audio = next((s for s in streams if s["codec_type"] == "audio"), {})
    if video is None:
        raise MediaError("it has no picture")

    return Shape(video["codec_name"], video["width"], video["height"],
                 video["r_frame_rate"], audio.get("codec_name"),
                 int(audio.get("sample_rate", 0)), audio.get("channels", 0),
                 _seconds(video, info["format"]), video.get("color_transfer"))


def levels(path, start=None, seconds=None):
    cut = []
    if start is not None:
        cut += ["-ss", str(start)]
    if seconds is not None:
        cut += ["-t", str(seconds)]

    log = _run(["ffmpeg", "-nostdin", "-hide_banner", "-nostats", *cut, "-i", path, "-vn",
                "-map", "0:a:0", "-af",
                "aformat=channel_layouts=stereo,ebur128=peak=true:framelog=quiet",
                "-f", "null", "-"]).stderr
    lufs = re.findall(r"I:\s+(-?[\d.]+|-?inf|nan) LUFS", log)
    peak = re.findall(r"Peak:\s+(-?[\d.]+|-?inf|nan) dBFS", log)
    if not lufs or not peak:
        raise MediaError("its sound could not be measured")

    return Levels(max(float(lufs[-1]), SILENCE_LUFS), float(peak[-1]))


def loudness(path, start=None, seconds=None):
    return levels(path, start, seconds).lufs


def _picture(framing, transfer):
    """Square the pixels, fit the frame, and only then tone-map, because
    640x480 is a thirtieth of the work of 4K."""
    fit = "decrease" if framing is Framing.WHOLE else "increase"
    # `start_time=0`: a picture that starts after its sound would leave a hole.
    edge = ("pad=%d:%d:(ow-iw)/2:(oh-ih)/2" if framing is Framing.WHOLE
            else "crop=%d:%d") % (WIDTH, HEIGHT)
    return ("scale=trunc(iw*sar/2)*2:ih,setsar=1,"
            "scale=%d:%d:force_original_aspect_ratio=%s:force_divisible_by=2,"
            "%sformat=yuv420p,%s,fps=%d:start_time=0,tpad=stop_mode=clone:stop_duration=1"
            % (WIDTH, HEIGHT, fit, TONEMAP if transfer in HDR else "", edge, FPS))


def _sound(gain, frames):
    samples = frames * SAMPLES
    return ("aresample=%d:async=1:first_pts=0,aformat=channel_layouts=stereo,"
            "volume=%.2fdB,alimiter=limit=%.4f:level=disabled:latency=1,"
            "apad=whole_len=%d,atrim=end_sample=%d"
            % (RATE, gain, 10 ** (PEAK_DB / 20), samples, samples))


def encode(src, dst, shape, frames, framing, gain):
    """One part in the house shape: exactly `frames` pictures and exactly as
    much sound.  The sound stays PCM, because AAC pads every file it starts
    and forty joins would drift."""
    inputs = ["-threads", THREADS, "-i", src]
    sound_from = "0:a:0"
    if shape.audio_codec is None:
        inputs += ["-f", "lavfi", "-i", "anullsrc=r=%d:cl=stereo" % RATE]
        sound_from = "1:a:0"

    _run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
          "-filter_complex_threads", THREADS, *inputs,
          "-filter_complex", "[0:v:0]%s[v];[%s]%s[a]" % (
              _picture(framing, shape.transfer), sound_from, _sound(gain, frames)),
          "-map", "[v]", "-map", "[a]", "-frames:v", str(frames),
          "-c:v", "libx264", "-profile:v", "high", "-preset", "medium",
          "-crf", "18", "-bf", "0", "-g", str(2 * FPS), "-threads", THREADS,
          "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
          "-video_track_timescale", "15360", "-c:a", "pcm_s16le", "-f", "mov", dst])


def join(parts, listing, dst, seconds=None):
    """The picture is copied, so it is encoded once and not twice.  With
    `seconds` the end is cut there, to the frame."""
    with open(listing, "w", encoding="utf-8") as fh:
        for path in parts:
            fh.write("file '%s'\n" % path.replace("'", "'\\''"))

    _run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
          "-f", "concat", "-safe", "0", "-i", listing, "-c:v", "copy",
          "-c:a", "aac", "-b:a", "160k", *([] if seconds is None else ["-t", str(seconds)]),
          "-movflags", "+faststart", dst])
