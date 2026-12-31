#!/usr/bin/env bash
# Render the COMING SOON cards long enough to HOLD their slot.
#
# The slot is padded from the card pool, so the card must be long enough that
# padding an hour does not schedule dozens of items — a 60-second card would be
# booked ~60 times. Five minutes tiles the hour in ~12 plays, which is the same
# order as an ordinary SHORT SUBJECTS block, and `trim: true` on the pad cuts
# the last one so the slot lands exactly on the clock.
#
# The sliding accent marker exists so an hour of card does not read as a frozen
# channel. It is a hard-edged brand-colour block on a track, no blur, no fade —
# consistent with the rest of the station's furniture.
#
#   ./make-long-cards.sh                 both cards, into $Z0_CARDS_WORK
#   ./make-long-cards.sh ground-zero     one of them
#
# Runs in LXC 111: chromium, ffmpeg, Pillow and the JetBrains Mono TTFs.
set -euo pipefail
CARDS="$(cd "$(dirname "$0")" && pwd)"
WORK="${Z0_CARDS_WORK:-/var/tmp/z0-cards}"
mkdir -p "$WORK"
cd "$WORK"

# HTML -> PNG at 2x. The page is copied next to its art so the relative
# <img> resolves; `render` scales it back to 640x480.
shoot() {
  local name="$1"
  cp "$CARDS/${name}.html" .
  if [ "$name" = ground-zero ]; then
    python3 "$CARDS/../../tools/z0-gz-open/card_art.py" ground-zero-art.png
  fi
  chromium --headless --no-sandbox --disable-gpu --hide-scrollbars \
    --window-size=640,480 --force-device-scale-factor=2 \
    --screenshot="$WORK/${name}.png" "file://$WORK/${name}.html" 2>/dev/null
}

# The marker is an `overlay`, not a `drawbox`. drawbox works its x out once, so
# for four months the marker sat still and the hour did read as frozen.
#
# It crosses 712 px in 20 s and nothing else on the card moves, so one pass is
# encoded and then repeated without re-encoding:
#
#   |-- 20 s, x264 --|-- copy --|-- copy --| ... x15 = 300 s
PASS_SECONDS=20
PASSES=15

render() {
  local name="$1" y="$2" colour="$3"
  ffmpeg -hide_banner -loglevel error -y \
    -framerate 30 -i "${name}.png" \
    -f lavfi -i "color=c=${colour}:s=72x4:r=30" \
    -filter_complex "[0:v]scale=640:480:flags=lanczos,setsar=1,format=yuv420p,loop=loop=-1:size=1[card];[card][1:v]overlay=x='-72+712*t/${PASS_SECONDS}':y=${y}:eval=frame[v]" \
    -map '[v]' -t "$PASS_SECONDS" \
    -c:v libx264 -profile:v high -pix_fmt yuv420p \
    -b:v 1200k -maxrate 1500k -bufsize 2400k -preset medium -r 30 -g 60 \
    "${name}-pass.mp4"
  ffmpeg -hide_banner -loglevel error -y \
    -stream_loop $((PASSES - 1)) -i "${name}-pass.mp4" \
    -f lavfi -i anullsrc=r=48000:cl=stereo \
    -map 0:v -map 1:a -t $((PASS_SECONDS * PASSES)) \
    -c:v copy -c:a aac -b:a 192k -ar 48000 -ac 2 \
    -movflags +faststart "${name}-5min.mp4"
  moves "${name}-5min.mp4" || { echo "${name}: the marker does not move" >&2; return 1; }
  echo "encoded ${name}-5min.mp4"
}

# Compare the top 20 rows, where the marker runs, five seconds apart. By
# difference and not by checksum: x264 noise alone changes a checksum, and a
# checksum passed the frozen card.
MOVED_LEVEL=64      # out of 255; coding noise on a still card stays under 20

band() {
  ffmpeg -hide_banner -loglevel error -y -ss "$2" -i "$1" -frames:v 1 \
    -vf crop=640:20:0:0 "$3"
}

moves() {
  band "$1" 4 band-a.png
  band "$1" 9 band-b.png
  python3 - "$MOVED_LEVEL" <<'PY'
import sys
from PIL import Image, ImageChops
a, b = (Image.open("band-%s.png" % n).convert("L") for n in "ab")
peak = ImageChops.difference(a, b).getextrema()[1]
print("marker check: peak difference %d" % peak)
sys.exit(0 if peak >= int(sys.argv[1]) else 1)
PY
}

# The marker track sits just under the tri-band, at the TOP. Its first home
# (y 430-440) was inside the band the up-next strip and channel bug occupy,
# so the one element whose whole job was to prove the channel is alive was
# the element most likely to be covered up.
card() {
  case "$1" in
    lab-hour)    shoot "$1"; render "$1" 13 0xf0477d ;;   # Riposte pink on the bone field
    ground-zero) shoot "$1"; render "$1" 11 0xfe9a0d ;;   # marigold on the ink field
    *) echo "no such card: $1" >&2; return 1 ;;
  esac
}

[ $# -gt 0 ] || set -- lab-hour ground-zero
for name in "$@"; do card "$name"; done
ls -la ./*-5min.mp4
