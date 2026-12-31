"""The lockup on the COMING SOON card, drawn by gzlogo rather than redrawn.

    python3 card_art.py OUT.png

A transparent strip, 640 px wide: GROUND over ZERØ with the horizon and its
dent underneath.  playout/cards/ground-zero.html lays it over the ink field.
Drawn at 320 and doubled, like the opening titles, so the card and the titles
that run into it are the same pixels.
"""
import os
import sys

from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gzlogo
import gzpal as P

DOUBLE = 2             # logical pixel -> card pixel
CARD_W = 640
ART_H = 200

# Logical pixels (320 wide).
LEFT = 20              # the card's 40 px margin
WORD_GAP = 2           # between GROUND and ZERØ
MARK_SCALE = 3         # gzlogo.lockup draws ZERØ at three times GROUND
HORIZON_Y = 88
DENT_W, DENT_D = 30, 6


def _place():
    """The two words and where they go, in logical pixels."""
    top, mark, top_dx = gzlogo.lockup(1)
    x = LEFT - mark.info["letters"][0]
    return top, (x + top_dx, 0), mark, (x, top.height + WORD_GAP)


def mark_origin():
    """Top-left of the ZERØ image on the card strip, in card pixels."""
    x, y = _place()[3]
    return x * DOUBLE, y * DOUBLE


def draw():
    w, h = CARD_W // DOUBLE, ART_H // DOUBLE
    art = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    top, top_at, mark, mark_at = _place()
    art.alpha_composite(top, top_at)
    art.alpha_composite(mark, mark_at)

    # The dent sits under the zero: that is where it came down.
    letters_x, _, letters_w, _ = mark.info["letters"]
    zero_w = gzlogo.last_cell_w() * MARK_SCALE
    zero_cx = mark_at[0] + letters_x + letters_w - zero_w // 2
    gzlogo.horizon(ImageDraw.Draw(art), LEFT, w - LEFT - 1, HORIZON_Y, zero_cx,
                   DENT_W, DENT_D, P.BONE[2], P.INK_DEEP)
    return art.resize((CARD_W, ART_H), Image.NEAREST)


if __name__ == "__main__":
    draw().save(sys.argv[1])
    print(sys.argv[1])
