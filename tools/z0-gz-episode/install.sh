#!/usr/bin/env bash
# Install the GROUND ZERO drop-folder watcher on x.  Run as root on x, again
# after any change to drop.py or plan.py.
#
#   install.sh           copy the code, make the folder, start the timer
#   install.sh --off     stop the timer; the folder and its clips stay
#
# The watcher runs as root, so its code is copied to a folder only root can
# write.  The node's tool copy, which the container can write, is not run here.
set -euo pipefail
cd "$(dirname "$0")"

LIB=/usr/local/lib/z0-episodes
ROOT="${Z0_EPISODES:-/z1-pool/share/channel-z0/ground-zero}"
UNITS=/etc/systemd/system

if [ "${1:-}" = "--off" ]; then
  systemctl disable --now z0-episodes.timer
  exit 0
fi

command -v pct >/dev/null || { echo "run this on x, the Proxmox host" >&2; exit 1; }

install -d "$LIB/z0-gz-episode" "$LIB/z0-transitions"
install -m 644 plan.py drop.py "$LIB/z0-gz-episode/"
install -m 644 ../z0-transitions/segments.json "$LIB/z0-transitions/"
install -d -m 2775 -g smbshare "$ROOT"

cat > "$UNITS/z0-episodes.service" <<UNIT
[Unit]
Description=Channel Z0 — build GROUND ZERO episodes from the drop folder
[Service]
Type=oneshot
ExecStart=/usr/bin/python3 $LIB/z0-gz-episode/drop.py $ROOT
TimeoutStartSec=3h
UNIT

cat > "$UNITS/z0-episodes.timer" <<UNIT
[Unit]
Description=Channel Z0 — look in the GROUND ZERO drop folder every minute
[Timer]
OnBootSec=3min
OnUnitInactiveSec=1min
[Install]
WantedBy=timers.target
UNIT

systemctl daemon-reload
systemctl enable --now z0-episodes.timer
echo "watching $ROOT"
