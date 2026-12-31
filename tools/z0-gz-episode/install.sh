#!/usr/bin/env bash
# Install the GROUND ZERO folder watchers on x.  Run as root on x, again after
# any change to plan.py, node.py, drop.py or air.py.
#
#   install.sh           copy the code, make the folder, start the timers
#   install.sh --off     stop the timers; the folder and its videos stay
#
# Two timers, so that a long build never delays taking an episode off air:
#   z0-episodes   clips in episode-NN/  ->  EPISODE NN.mp4     (drop.py)
#   z0-on-air     videos in On Air/     ->  the 19:00 slot     (air.py)
#
# They run as root, so their code is copied to a folder only root can write.
# The node's tool copy, which the container can write, is not run here.
set -euo pipefail
cd "$(dirname "$0")"

LIB=/usr/local/lib/z0-episodes
ROOT="${Z0_EPISODES:-/z1-pool/share/channel-z0/ground-zero}"
UNITS=/etc/systemd/system

if [ "${1:-}" = "--off" ]; then
  systemctl disable --now z0-episodes.timer z0-on-air.timer
  exit 0
fi

command -v pct >/dev/null || { echo "run this on x, the Proxmox host" >&2; exit 1; }

install -d "$LIB/z0-gz-episode" "$LIB/z0-transitions"
install -m 644 plan.py node.py drop.py air.py "$LIB/z0-gz-episode/"
install -m 644 ../z0-transitions/segments.json "$LIB/z0-transitions/"
install -d -m 2775 -g smbshare "$ROOT"

# watcher NAME SCRIPT WHAT
watcher() {
  cat > "$UNITS/$1.service" <<UNIT
[Unit]
Description=Channel Z0 — $3
[Service]
Type=oneshot
ExecStart=/usr/bin/python3 $LIB/z0-gz-episode/$2 $ROOT
TimeoutStartSec=3h
UNIT

  cat > "$UNITS/$1.timer" <<UNIT
[Unit]
Description=Channel Z0 — $3, every minute
[Timer]
OnBootSec=3min
OnUnitInactiveSec=1min
AccuracySec=10s
[Install]
WantedBy=timers.target
UNIT
}

watcher z0-episodes drop.py "build GROUND ZERO episodes from the drop folder"
watcher z0-on-air air.py "put GROUND ZERO's On Air folder on air"

systemctl daemon-reload
systemctl enable --now z0-episodes.timer z0-on-air.timer
echo "watching $ROOT"
