# DEX Execution — Expansion Backlog

**Status:** Deferred until sufficient capital accumulated
**Prerequisite:** Paper trade data validation + live CEX trading profits

## What Exists Today
- Price monitoring: Jupiter (Solana), Uniswap (Ethereum + Base)
- Spread detection: CEX-DEX and DEX-DEX, gas-aware fee calculation
- Logging: arb-opportunities.csv with timestamps, routes, profit %
- Finding 0.02-0.22% net spreads after fees

## What's Needed to Execute
1. Funded wallets (ETH + SOL private keys via secrets store)
2. Transaction execution (Jupiter swap API, Web3.py send_transaction)
3. MEV protection (Flashbots for ETH, Jito for Solana)
4. Token approvals + balance management
5. Error recovery for failed/reverted swaps
6. Pair expansion beyond BTC/ETH/LINK/SOL

## Priority Order
1. **Jupiter/Solana first** — $0.001 gas, simplest API, best economics at small sizes
2. **Uniswap Base second** — $0.05 gas, L2 economics work
3. **Uniswap Ethereum last** — $5+ gas, only viable at larger trade sizes

## Also Deferred
- **Bisq integration** — P2P marketplace, hours-long settlement, 3-10% spreads, requires Bitcoin full node. Not viable for algo trading. Only use case is automated market-making (standalone daemon, not Freqtrade).
- **Telegram trading bots** — Security risk (give up private keys), no proper API, closed-source contracts. Not trustworthy for automated stack.
- **XMR on DEXes** — No wrapped XMR on major DEXes. Would need atomic swaps or Secret Network bridge.

## Trigger to Revisit
- Live CEX trading generating consistent weekly profits
- Capital sufficient for meaningful DEX trade sizes ($500+ per swap)
- Solana wallet funded and ready
