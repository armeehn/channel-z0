#!/bin/bash
# Channel Z0 — the encoder wrapper must tighten a same-size clip's frames, and
# must hand every other command to ffmpeg exactly as ErsatzTV wrote it.
#
#   test ──args──▶ playout/z0-ffmpeg ──exec──▶ stub that prints what it got
#
# No GPU needed: the graphs below are the ones ErsatzTV 26.7.1 really built,
# read from the running node on 2026-12-31.
set -uo pipefail

cd "$(dirname "$0")/.." || exit 1
WRAP=playout/z0-ffmpeg
STUB_RC=42
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
fails=0

# Prints each argument on its own line, then stdin, then a known exit code.
cat > "$TMP/ffmpeg" <<STUB
#!/bin/bash
printf '%s\n' "\$@"
cat
exit $STUB_RC
STUB
chmod +x "$TMP/ffmpeg"

wrapped() { Z0_REAL_FFMPEG="$TMP/ffmpeg" "$WRAP" "$@" < /dev/null; }

expect() {   # name, wanted, got
  if [[ "$2" == "$3" ]]; then
    echo "ok    $1"
    return
  fi
  echo "FAIL  $1"
  echo "  wanted: $2"
  echo "  got:    $3"
  fails=$((fails + 1))
}

TAIL='[v];[v][2:0]overlay=format=0[vge];[vge]setparams=range=tv,format=nv12,hwupload[vpf]'
AUDIO='[1:1]loudnorm=I=-16:TP=-1.5:LRA=11,apad[a];'
PAD='pad_vaapi=w=854:h=480:x=-1:y=-1:color=black,'
TIGHT=',crop=iw:ih:0:0'

SAME="${AUDIO}[0:0]hwdownload,format=nv12"
expect "a clip the channel's own size is tightened" \
  "-filter_complex
${SAME}${TIGHT}${TAIL}" \
  "$(wrapped -filter_complex "${SAME}${TAIL}")"

TEN="[0:0]scale_vaapi=854:480,hwdownload,format=vaapi|p010le"
expect "a scaled 10-bit clip with no pad is tightened" \
  "-filter_complex
${TEN}${TIGHT}${TAIL}" \
  "$(wrapped -filter_complex "${TEN}${TAIL}")"

PADDED="${AUDIO}[0:0]${PAD}hwdownload,format=nv12${TAIL}"
expect "a padded 4:3 clip is left alone" \
  "-filter_complex
${PADDED}" \
  "$(wrapped -filter_complex "$PADDED")"

SOFT='[0:0]scale=854:480,format=yuv420p[v];[v][2:0]overlay=format=0[vpf]'
expect "a software graph is left alone" \
  "-filter_complex
${SOFT}" \
  "$(wrapped -filter_complex "$SOFT")"

expect "a file name that looks like a graph is left alone" \
  "-i
/media/hwdownload,format=nv12[v].mp4" \
  "$(wrapped -i '/media/hwdownload,format=nv12[v].mp4')"

expect "odd names keep their spaces and empties" \
  "-i
/media/Kum I  Kuma's \$5 *.mp4

-version" \
  "$(wrapped -i "/media/Kum I  Kuma's \$5 *.mp4" '' -version)"

# The graphics engine feeds raw frames down stdin; kill and exit code must
# reach ffmpeg, so the wrapper has to become it and not sit in front of it.
expect "stdin reaches ffmpeg" "-i
-
frames" "$(printf frames | Z0_REAL_FFMPEG="$TMP/ffmpeg" "$WRAP" -i -)"

wrapped -version > /dev/null 2>&1
expect "ffmpeg's exit code comes back" "$STUB_RC" "$?"

printf '#!/bin/bash\necho $$\n' > "$TMP/pid" && chmod +x "$TMP/pid"
Z0_REAL_FFMPEG="$TMP/pid" "$WRAP" > "$TMP/seen" 2>/dev/null &
child=$!
wait "$child"
expect "the wrapper becomes ffmpeg, same pid" "$child" "$(cat "$TMP/seen")"

echo
if (( fails > 0 )); then
  echo "$fails failed"
  exit 1
fi
echo "all passed"
