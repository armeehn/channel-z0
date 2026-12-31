"""What goes in a GROUND ZERO episode, and in what order.

    episode-01/
      1 Contact/            clips, in name order
      2 The Interview/
      3 The Baguette Test/
      4 Field Notes/
      5 The Verdict/

    titles, then for each folder that has clips: its card, its clips.
    The NEXT CONTACT card closes.

Only names are looked at here.  Nothing in this file opens a clip.
"""
import enum
import json
import os
import re
from collections import namedtuple

HERE = os.path.dirname(os.path.abspath(__file__))
MANIFEST = os.path.join(os.path.dirname(HERE), "z0-transitions", "segments.json")
SHOW = "groundzero"

# Relative to the station's media folder.
TITLES_FILE = "opens/groundzero/GROUND ZERO - OPENING TITLES.mp4"
CARD_FILE = "transitions/groundzero/z0-tr-groundzero-%s.mp4"
HOLD_FILE = "cards/groundzero/GROUND ZERO - COMING SOON.mp4"
REEL_FILE = "tonight/groundzero/GROUND ZERO - TONIGHT.mp4"
ART_DIR = "generative"
TITLES_LABEL = "Opening titles"

CLIP_TYPES = {".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm", ".mts", ".m2ts",
              ".mpg", ".mpeg", ".wmv", ".3gp"}
STATUS_FILE = "STATUS.txt"
NOT_WORTH_NAMING = {STATUS_FILE.lower(), "thumbs.db", "desktop.ini"}

Segment = namedtuple("Segment", "slug title folder")
Part = namedtuple("Part", "kind label path framing")


class Framing(enum.Enum):
    WHOLE = "the whole picture, with black bars where it does not fit"
    FILL = "the whole frame, with the edges of the picture cut"


def _load():
    """The segments come from the cards' own manifest, so a card that is
    renamed there renames its folder here."""
    with open(MANIFEST, encoding="utf-8") as fh:
        rows = json.load(fh)[SHOW]["segments"]

    segments, closing = [], None
    for row in rows:
        title = " ".join(row["lines"])
        kind = row.get("kind")
        if kind == "close":
            closing = Segment(row["slug"], title, None)
        if kind is None:
            folder = "%d %s" % (len(segments) + 1, title.title())
            segments.append(Segment(row["slug"], title, folder))

    return segments, closing


SEGMENTS, CLOSING = _load()
CARD_SLUGS = [s.slug for s in SEGMENTS] + [CLOSING.slug]

# Clips left outside the folders are what an episode is mostly made of.
LOOSE = next(i for i, s in enumerate(SEGMENTS) if s.slug == "interview")


def card_file(slug):
    return CARD_FILE % slug


def _natural(name):
    """IMG_9 before IMG_10."""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


def _plain(text):
    words = re.findall(r"[a-z0-9]+", text.lower())
    return [w for w in words if w != "the"]


def _segment_of(folder):
    """Which segment a folder is: by its number, or else by its name."""
    number = re.match(r"\s*(\d+)", folder)
    if number:
        index = int(number.group(1)) - 1
        return index if 0 <= index < len(SEGMENTS) else None

    for i, seg in enumerate(SEGMENTS):
        if _plain(folder) == _plain(seg.title):
            return i

    return None


def _files(ep):
    """Every real file under the episode.  Links are not followed: the folder
    is on a network share and is read by root."""
    found = []
    for base, dirs, names in os.walk(ep):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for name in names:
            path = os.path.join(base, name)
            if name.startswith(".") or name.lower() in NOT_WORTH_NAMING:
                continue
            if os.path.islink(path) or not os.path.isfile(path):
                continue
            found.append(os.path.relpath(path, ep))

    return sorted(found, key=_natural)


def _place(rel):
    """The segment index a file belongs to, or None when it is not used."""
    if os.path.splitext(rel)[1].lower() not in CLIP_TYPES:
        return None
    top, _, rest = rel.partition(os.sep)
    return _segment_of(top) if rest else LOOSE


def _framing(rel):
    words = _plain(os.path.splitext(os.path.basename(rel))[0])
    return Framing.FILL if "crop" in words else Framing.WHOLE


def clips(ep):
    """The clips that are used, as paths relative to the episode."""
    return [rel for rel in _files(ep) if _place(rel) is not None]


def ignored(ep):
    return [rel for rel in _files(ep) if _place(rel) is None]


def _card(seg):
    return Part("card", seg.title, card_file(seg.slug), Framing.WHOLE)


def running_order(ep):
    rows = [[] for _ in SEGMENTS]
    for rel in clips(ep):
        rows[_place(rel)].append(rel)
    if not any(rows):
        return []

    # Clips in a segment's folder come before loose ones given to it.
    rows[LOOSE].sort(key=lambda rel: os.sep not in rel)

    order = [Part("titles", TITLES_LABEL, TITLES_FILE, Framing.WHOLE)]
    for seg, rels in zip(SEGMENTS, rows):
        if not rels:
            continue
        order.append(_card(seg))
        for rel in rels:
            order.append(Part("clip", os.path.basename(rel),
                              os.path.join(ep, rel), _framing(rel)))

    return order + [_card(CLOSING)]


def make_folder(ep):
    for seg in SEGMENTS:
        os.makedirs(os.path.join(ep, seg.folder), exist_ok=True)
