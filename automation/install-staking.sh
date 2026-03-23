#!/bin/bash
set -e

UNIT_DIR="$HOME/.config/systemd/user"
SRC_DIR="$(dirname "$0")/systemd"

mkdir -p "$UNIT_DIR"

echo "=== Linking money-printer unit files ==="
for unit in "$SRC_DIR"/money-printer-*.{service,timer}; do
    [ -f "$unit" ] || continue
    name=$(basename "$unit")
    ln -sf "$(realpath "$unit")" "$UNIT_DIR/$name"
    echo "  Linked: $name"
done

systemctl --user daemon-reload

echo ""
echo "=== Enabling money-printer staking timer ==="
systemctl --user enable --now money-printer-staking.timer
echo "  $(systemctl --user is-active money-printer-staking.timer)"

echo ""
echo "=== Timer Status ==="
systemctl --user list-timers 'money-printer-*'
