#!/bin/bash
# Install systemd user timers for money-printer periodic tasks.
# All units are installed DISABLED — start them manually when ready.
#
# Usage:
#   bash scripts/install-timers.sh          # install all units
#   bash scripts/install-timers.sh status   # show timer status
#   bash scripts/install-timers.sh remove   # remove all units
#
# After installing, enable timers with:
#   systemctl --user enable --now money-printer-digest.timer
#   systemctl --user enable --now money-printer-reserve-rebalance.timer
#   systemctl --user enable --now money-printer-staking.timer
#   systemctl --user start money-printer-health.service
set -euo pipefail

BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
UNIT_DIR="$HOME/.config/systemd/user"
MONITORING_DIR="$BASE_DIR/monitoring"

UNITS=(
    money-printer-health.service
    money-printer-digest.service
    money-printer-digest.timer
    money-printer-reserve-rebalance.service
    money-printer-reserve-rebalance.timer
    money-printer-staking.service
    money-printer-staking.timer
    money-printer-graduation.service
    money-printer-graduation.timer
)

ACTION="${1:-install}"

case "$ACTION" in
    install)
        mkdir -p "$UNIT_DIR"

        for unit in "${UNITS[@]}"; do
            src="$MONITORING_DIR/$unit"
            dst="$UNIT_DIR/$unit"
            if [[ ! -f "$src" ]]; then
                echo "SKIP: $unit (not found in monitoring/)"
                continue
            fi
            ln -sf "$src" "$dst"
            echo "  OK: $unit -> $dst"
        done

        systemctl --user daemon-reload
        echo ""
        echo "Units installed (all disabled). Enable with:"
        echo "  systemctl --user enable --now money-printer-digest.timer"
        echo "  systemctl --user enable --now money-printer-reserve-rebalance.timer"
        echo "  systemctl --user enable --now money-printer-staking.timer"
        echo "  systemctl --user start money-printer-health.service"
        ;;

    status)
        echo "=== Money Printer Timers ==="
        for unit in "${UNITS[@]}"; do
            if systemctl --user is-active "$unit" &>/dev/null; then
                status="ACTIVE"
            elif systemctl --user is-enabled "$unit" &>/dev/null; then
                status="ENABLED (not running)"
            elif [[ -f "$UNIT_DIR/$unit" ]]; then
                status="INSTALLED (disabled)"
            else
                status="NOT INSTALLED"
            fi
            printf "  %-45s %s\n" "$unit" "$status"
        done

        echo ""
        echo "=== Timer Schedule ==="
        systemctl --user list-timers 'money-printer-*' 2>/dev/null || echo "  No active timers"
        ;;

    remove)
        for unit in "${UNITS[@]}"; do
            systemctl --user stop "$unit" 2>/dev/null || true
            systemctl --user disable "$unit" 2>/dev/null || true
            rm -f "$UNIT_DIR/$unit"
            echo "  Removed: $unit"
        done
        systemctl --user daemon-reload
        echo "All money-printer units removed."
        ;;

    *)
        echo "Usage: $0 {install|status|remove}"
        exit 1
        ;;
esac
