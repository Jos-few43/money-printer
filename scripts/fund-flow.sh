#!/usr/bin/env bash
# fund-flow.sh — Unified fund flow management across exchanges and wallets
#
# Usage:
#   fund-flow.sh status                         Show all balances across venues
#   fund-flow.sh rebalance [--dry-run|--live]    Evaluate thresholds, propose transfers
#   fund-flow.sh withdraw <asset> <amount> <exchange> [--dry-run|--live]
#   fund-flow.sh deposit-address <exchange> <asset>
#   fund-flow.sh history                        Show transfer log
#   fund-flow.sh check-permissions              Verify exchange API withdrawal capabilities

set -euo pipefail

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PYTHONPATH="$BASE_DIR:${PYTHONPATH:-}"

# Source .env for API keys (line-by-line to handle values with spaces)
if [[ -f "$BASE_DIR/.env" ]]; then
    while IFS='=' read -r key value; do
        [[ "$key" =~ ^#.*$ || -z "$key" ]] && continue
        export "$key"="$value"
    done < "$BASE_DIR/.env"
fi

# Try to activate venv
if [[ -f /opt/finops/venv/bin/activate ]]; then
    source /opt/finops/venv/bin/activate 2>/dev/null || true
fi

CMD="${1:-help}"
shift || true

case "$CMD" in
    status)
        python3 -c "
from fund_flow.manager import FundFlowManager
m = FundFlowManager()
m.cmd_status()
"
        ;;

    rebalance)
        DRY_RUN="True"
        for arg in "$@"; do
            [[ "$arg" == "--live" ]] && DRY_RUN="False"
        done
        python3 -c "
from fund_flow.manager import FundFlowManager
m = FundFlowManager()
m.cmd_rebalance(dry_run=$DRY_RUN)
"
        ;;

    withdraw)
        ASSET="${1:?Usage: fund-flow.sh withdraw <asset> <amount> <exchange>}"
        AMOUNT="${2:?Missing amount}"
        EXCHANGE="${3:?Missing exchange}"
        shift 3 || true
        DRY_RUN="True"
        for arg in "$@"; do
            [[ "$arg" == "--live" ]] && DRY_RUN="False"
        done
        python3 -c "
from fund_flow.manager import FundFlowManager
m = FundFlowManager()
m.cmd_withdraw('$ASSET', $AMOUNT, '$EXCHANGE', dry_run=$DRY_RUN)
"
        ;;

    deposit-address|deposit)
        EXCHANGE="${1:?Usage: fund-flow.sh deposit-address <exchange> <asset>}"
        ASSET="${2:?Missing asset}"
        python3 -c "
from fund_flow.manager import FundFlowManager
m = FundFlowManager()
m.cmd_deposit_address('$EXCHANGE', '$ASSET')
"
        ;;

    history)
        python3 -c "
from fund_flow.manager import FundFlowManager
m = FundFlowManager()
m.cmd_history()
"
        ;;

    check-permissions|check)
        python3 -c "
from fund_flow.transfers import check_withdrawal_capability
for exchange in ['binanceus', 'kraken']:
    try:
        caps = check_withdrawal_capability(exchange)
        print(f'{exchange}:')
        for k, v in caps.items():
            status = 'YES' if v else 'NO'
            print(f'  {k}: {status}')
    except Exception as e:
        print(f'{exchange}: ERROR - {e}')
    print()
"
        ;;

    swap-rates|rates)
        FROM="${1:-XMR}"
        TO="${2:-USDT}"
        AMOUNT="${3:-0.5}"
        python3 -c "
from fund_flow.manager import FundFlowManager
m = FundFlowManager()
m.cmd_swap_rates('$FROM', '$TO', $AMOUNT)
"
        ;;

    swap-execute|swap)
        FROM="${1:?Usage: fund-flow.sh swap-execute <from> <to> <amount> <address> [service] [--live]}"
        TO="${2:?Missing to_currency}"
        AMOUNT="${3:?Missing amount}"
        ADDRESS="${4:?Missing receive_address}"
        SERVICE="${5:-changenow}"
        DRY_RUN="True"
        for arg in "$@"; do
            [[ "$arg" == "--live" ]] && DRY_RUN="False"
        done
        python3 -c "
from fund_flow.manager import FundFlowManager
m = FundFlowManager()
m.cmd_swap_execute('$FROM', '$TO', $AMOUNT, '$ADDRESS', service='$SERVICE', dry_run=$DRY_RUN)
"
        ;;

    swap-status)
        ORDER_ID="${1:?Usage: fund-flow.sh swap-status <order_id> [service]}"
        SERVICE="${2:-changenow}"
        python3 -c "
from fund_flow.manager import FundFlowManager
m = FundFlowManager()
m.cmd_swap_status('$ORDER_ID', service='$SERVICE')
"
        ;;

    xmr-send)
        ADDRESS="${1:?Usage: fund-flow.sh xmr-send <address> <amount_xmr> [--live]}"
        AMOUNT="${2:?Missing amount_xmr}"
        DRY_RUN="True"
        for arg in "$@"; do
            [[ "$arg" == "--live" ]] && DRY_RUN="False"
        done
        python3 -c "
from fund_flow.xmr_wallet import XMRWalletClient
from fund_flow.transfers import send_from_xmr_wallet
from fund_flow.config import load_config

xmr = XMRWalletClient()
if not xmr.is_available():
    print('XMR wallet RPC not available. Start with: bash scripts/run-xmr-wallet.sh start')
    exit(1)

bal = xmr.get_balance()
print(f'XMR Wallet: {bal[\"balance_xmr\"]:.6f} XMR (unlocked: {bal[\"unlocked_xmr\"]:.6f})')
print(f'Send {$AMOUNT} XMR to $ADDRESS')

if $DRY_RUN:
    print('DRY RUN — no transfer executed.')
else:
    cfg = load_config()
    result = send_from_xmr_wallet('$ADDRESS', $AMOUNT, config=cfg, reason='Manual XMR send')
    if result.success:
        print(f'Sent! TX: {result.tx_id}')
    else:
        print(f'FAILED: {result.error}')
"
        ;;

    help|--help|-h)
        echo "Fund Flow Manager — cross-venue balance management"
        echo ""
        echo "Usage:"
        echo "  fund-flow.sh status                              Show all balances"
        echo "  fund-flow.sh rebalance [--dry-run|--live]        Evaluate thresholds"
        echo "  fund-flow.sh withdraw <asset> <amount> <exchange> [--live]"
        echo "  fund-flow.sh deposit-address <exchange> <asset>  Get deposit address"
        echo "  fund-flow.sh history                             Show transfer log"
        echo "  fund-flow.sh check-permissions                   Check API capabilities"
        echo ""
        echo "  Swap Services:"
        echo "  fund-flow.sh swap-rates [from] [to] [amount]     Compare rates across services"
        echo "  fund-flow.sh swap-execute <from> <to> <amount> <address> [service] [--live]"
        echo "  fund-flow.sh swap-status <order_id> [service]    Check swap order status"
        echo ""
        echo "  XMR Wallet:"
        echo "  fund-flow.sh xmr-send <address> <amount> [--live]  Send XMR from wallet"
        ;;

    *)
        echo "Unknown command: $CMD" >&2
        echo "Run 'fund-flow.sh help' for usage." >&2
        exit 1
        ;;
esac
