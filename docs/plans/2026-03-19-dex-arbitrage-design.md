# DEX Arbitrage Monitor Design

## Goal

Extend the existing arbitrage tracker to include DEX prices from Uniswap v3 (Ethereum), Uniswap v3/Aerodrome (Base), and Jupiter (Solana). Monitor CEX-DEX and DEX-DEX spread opportunities alongside existing CEX-CEX spreads. Architecture supports future on-chain auto-execution.

## Approach

**Hybrid: Direct SDK (Approach A) + CCXT where available (Approach C)**

CCXT has no meaningful DEX support (only dYdX). All three target DEXs require direct integration:
- **Jupiter (Solana):** HTTP API via `httpx` (no new deps)
- **Uniswap v3 (Ethereum L1):** `web3.py` read-only Quoter v2 contract call
- **Uniswap v3 / Aerodrome (Base L2):** Same `web3.py` pattern, different RPC URL

A `DexPriceFetcher` wraps all three chains and returns the same `{exchange: {pair: {bid, ask, volume, timestamp}}}` format as the existing `PriceFetcher`. A `UnifiedPriceFetcher` merges CEX + DEX tickers so the spread calculation logic stays identical.

## Architecture

```
                    ┌─────────────────────┐
                    │  ArbitrageStrategy  │
                    │  (unchanged logic)  │
                    └────────┬────────────┘
                             │
                    ┌────────▼────────────┐
                    │ UnifiedPriceFetcher  │
                    │  merges all sources  │
                    └──┬──────────────┬───┘
                       │              │
              ┌────────▼──────┐  ┌────▼──────────────┐
              │ PriceFetcher  │  │  DexPriceFetcher   │
              │ (CCXT - CEXs) │  │  (SDK - DEXs)      │
              │ binanceus     │  │  uniswap_eth       │
              │ bybit         │  │  uniswap_base      │
              │ kraken        │  │  jupiter_sol        │
              └───────────────┘  └────────────────────┘
```

## DEX Price Sources

### Jupiter (Solana)

- **API:** `https://api.jup.ag/price/v2?ids=TOKEN_MINT,...`
- Free, no auth, no RPC needed
- Returns best-route prices across all Solana DEXs
- Gas cost: ~$0.001 per swap (negligible)

### Uniswap v3 (Ethereum L1)

- **Method:** Read-only call to Quoter v2 contract (`quoteExactInputSingle`)
- Requires Ethereum RPC endpoint (Alchemy/Infura free tier: 300 req/min)
- Gas cost: ~$2-15 per swap (only viable for $10k+ trades)

### Uniswap v3 / Aerodrome (Base L2)

- **Method:** Same Quoter v2 contract call as Ethereum
- Requires Base RPC endpoint (Alchemy free tier)
- Gas cost: ~$0.01-0.10 per swap

## Pair Mapping

DEX pairs use wrapped/native tokens. Normalize to CEX-equivalent names for unified comparison.

| CEX Pair | Jupiter (SOL) | Uniswap ETH | Uniswap/Aero Base |
|---|---|---|---|
| BTC/USDT | wBTC/USDC | WBTC/USDT | WBTC/USDC |
| ETH/USDT | wETH/USDC | WETH/USDT | WETH/USDC |
| SOL/USDT | SOL/USDC | — | — |
| LINK/USDT | LINK/USDC | LINK/WETH→USDT | LINK/USDC |

Stablecoin differences (USDT vs USDC) are treated as equivalent for spread calculation — the USDT/USDC peg is tight enough (<0.01%) to ignore for monitoring.

> **XMR note:** Monero is its own chain and doesn't exist natively on EVM/Solana DEXs. Wrapped XMR has very low liquidity. Deferred to future integration.

## Fee Model

### Swap Fees (percentage)

| DEX | Typical Pool Fee |
|---|---|
| Uniswap v3 (ETH) | 0.05% / 0.30% (pool-specific) |
| Uniswap v3 (Base) | 0.05% / 0.30% |
| Aerodrome (Base) | 0.05% (stable) / 0.30% (volatile) |
| Jupiter (Solana) | ~0.25% (varies by route) |

### Gas Costs (fixed $ per trade)

| Chain | Est. Gas/Swap | As % of $1k | As % of $10k |
|---|---|---|---|
| Ethereum L1 | ~$5.00 | 0.50% | 0.05% |
| Base L2 | ~$0.05 | 0.005% | 0.0005% |
| Solana | ~$0.001 | 0.0001% | 0.00001% |

### Total Cost Formula

```
total_cost = swap_fee_pct + (gas_cost_usd / trade_size_usd) + slippage_pct
```

Gas prices fetched live per chain (`eth_gasPrice` RPC for EVM, static for Solana).

**Minimum profitable spreads (for a $1,000 trade):**
- CEX-DEX via Solana: >0.35% (CEX taker + Jupiter fee + negligible gas)
- CEX-DEX via Base: >0.35% (CEX taker + Uniswap fee + ~0 gas)
- CEX-DEX via Ethereum L1: >0.80% (CEX taker + Uniswap fee + 0.50% gas)
- DEX-DEX (Solana↔Base): >0.35% (both swap fees + negligible gas)

## Components

### 1. DexPriceFetcher (`arbitrage/dex_price_fetcher.py`)

```python
class DexPriceFetcher:
    def __init__(self, chains: list[str], rpc_config: dict):
        # Initialize per-chain clients

    def fetch_all_tickers(self, pairs: list[str]) -> dict:
        # Returns {"uniswap_eth": {"ETH/USDT": {bid, ask, volume, timestamp}}, ...}

    def get_gas_cost_usd(self, chain: str) -> float:
        # Live gas price converted to USD
```

Chain-specific fetchers internally:
- `_fetch_jupiter(pairs)` — HTTP GET to Jupiter Price API
- `_fetch_uniswap(pairs, chain)` — web3.py Quoter v2 calls (shared for ETH and Base)

### 2. UnifiedPriceFetcher (`arbitrage/unified_fetcher.py`)

```python
class UnifiedPriceFetcher:
    def __init__(self, cex_fetcher: PriceFetcher, dex_fetcher: DexPriceFetcher):
        pass

    def fetch_all_tickers(self, pairs) -> dict:
        # Merges CEX + DEX tickers, normalizes pair names

    def get_all_spreads(self, tickers, ...) -> list[ArbOpportunity]:
        # Reuses existing cross-exchange spread logic
        # Adds gas-aware fee calculation for DEX venues
```

### 3. Config (`config/dex/rpc-endpoints.json`)

```json
{
    "ethereum": {"rpc_url": "", "quoter_address": "0x..."},
    "base": {"rpc_url": "", "quoter_address": "0x..."},
    "solana": {"jupiter_api_url": "https://api.jup.ag/price/v2"}
}
```

RPC URLs managed via `secrets set` + `secrets inject`.

### 4. Modified ArbitrageStrategy

Swap `PriceFetcher` for `UnifiedPriceFetcher` in constructor. No logic changes needed.

### 5. ArbOpportunity type expansion

`type` field expands: `"cross"` → `"cex_cex"`, `"cex_dex"`, `"dex_dex"` for analysis.

## Data Flow

```
Every 1m candle:
  PriceFetcher.fetch_all_tickers()     → {binanceus, bybit, kraken}
  DexPriceFetcher.fetch_all_tickers()  → {uniswap_eth, uniswap_base, jupiter_sol}
      ↓ merge + normalize pair names
  UnifiedPriceFetcher → {all 6 venues}
      ↓
  get_all_spreads() → CEX-DEX + DEX-DEX + CEX-CEX opportunities
      ↓
  Log to CSV (tagged with venue type)
  Alert via Telegram (if above threshold)
```

## Error Handling

- RPC timeouts/rate limits: skip that chain for current candle, log warning
- Jupiter API down: fall back gracefully, continue with available venues
- Gas price spike (ETH L1 >100 gwei): flag opportunities as "gas-impacted" in CSV
- Pair mapping misses: skip silently if DEX doesn't have a pair

## Dependencies

- `web3` — Ethereum/Base RPC calls (new install)
- `httpx` — Jupiter API calls (already installed)
- No wallet/key dependencies (monitoring only)

## Testing

- Unit tests: mock RPC/API responses, test gas-aware fee calculation, test pair name normalization
- Integration test: run for 10 minutes, verify CSV logs from all 6 venues
- No backtesting (no historical cross-venue data)

## Future: Auto-Execution (Phase 2)

When ready to execute DEX arb on-chain:
1. Add funded wallets per chain (private keys via secrets store)
2. Add transaction building to DexPriceFetcher (swap calls instead of quote calls)
3. Add MEV protection (Flashbots for ETH, Jito for Solana)
4. Add balance checks and slippage limits
5. XMR integration via atomic swaps or Secret Network bridge

## Future: Additional DEXs

- dYdX (via CCXT — perpetuals arb)
- Curve (stablecoin-optimized pools)
- Raydium (Solana — additional liquidity alongside Jupiter)
- THORChain (cross-chain native swaps — potential XMR path)
