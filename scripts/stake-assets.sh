#!/bin/bash
# Deploy idle capital to Kraken Earn flexible staking (ETH, SOL).
# Usage: stake-assets.sh [--tier <starter|growth|scale|full>] [--dry-run] [--help]
#
# Queries Kraken for available Earn strategies, checks spot balance,
# and stakes flexible positions for ETH and SOL. Results are logged
# to user_data/logs/staking.log.
#
# Prerequisites:
#   1. secrets inject money-printer      # sets KRAKEN_API_KEY / KRAKEN_API_SECRET
#   2. Kraken API key must have "Earn Funds" permission
#   3. ETH or SOL held in Kraken spot account
set -euo pipefail

DRY_RUN=false
TIER="starter"

while [[ $# -gt 0 ]]; do
    case "$1" in
        --dry-run|-n)
            DRY_RUN=true
            shift
            ;;
        --tier)
            TIER="$2"
            shift 2
            ;;
        --help|-h)
            echo "Kraken Earn Staking Manager"
            echo ""
            echo "Usage: stake-assets.sh [--tier <starter|growth|scale|full>] [--dry-run|-n]"
            echo ""
            echo "Stakes ETH and SOL into Kraken Earn flexible strategies."
            echo "Monthly cadence recommended."
            echo ""
            echo "Tier stake amounts:"
            echo "  starter  \$50/cycle"
            echo "  growth   \$200/cycle"
            echo "  scale    \$500/cycle"
            echo "  full     \$1000/cycle"
            echo ""
            echo "Results logged to: user_data/logs/staking.log"
            echo ""
            echo "Prerequisites:"
            echo "  1. secrets inject money-printer"
            echo "  2. Kraken API key with Earn Funds permission"
            echo "  3. ETH or SOL held in Kraken spot account"
            exit 0
            ;;
        *)
            echo "Unknown option: $1"
            exit 1
            ;;
    esac
done

BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
LOG_FILE="$BASE_DIR/user_data/logs/staking.log"
mkdir -p "$(dirname "$LOG_FILE")"

echo "==> Kraken Earn Staking"
echo "    Tier:     $TIER"
echo "    Dry run:  $DRY_RUN"
echo "    Log:      $LOG_FILE"
echo ""

ENV_FILE="$BASE_DIR/.env"
if [[ -f "$ENV_FILE" ]]; then
    set -a
    # shellcheck source=/dev/null
    source "$ENV_FILE"
    set +a
fi

if [[ -f "/opt/finops/venv/bin/activate" ]]; then
    source /opt/finops/venv/bin/activate
elif [[ -f "$HOME/.local/bin/activate" ]]; then
    source "$HOME/.local/bin/activate"
fi

DRY_FLAG=()
if [[ "$DRY_RUN" == true ]]; then
    DRY_FLAG=(--dry-run)
fi

python -m monitoring.staking_manager --tier "$TIER" "${DRY_FLAG[@]+"${DRY_FLAG[@]}"}"
