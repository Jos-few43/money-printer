# Trading Bot Monitoring Runbook

> Operational guide for monitoring the strategy ensemble.

## Quick Status Check

```bash
bash scripts/monitor-ensemble.sh
```

## Current Ensemble (6 Bots)

| Bot | Exchange | Mode | Type | Timeframe | Status |
|-----|----------|------|------|-----------|--------|
| BollingerBounceStrategy | Kraken | **LIVE** | Mean Reversion | 15m | ✅ Running |
| SupertrendMomentumStrategy | Kraken | PAPER | Trend Following | 1h | ✅ Running (validation) |
| MACDCrossStrategy | Kraken | PAPER | Momentum | 1h | ✅ Running |
| DonchianBreakoutStrategy | Kraken | PAPER | Breakout | 4h | ✅ Running |
| TTMSqueezeStrategy | Binance.US | PAPER | Volatility | 1h | ✅ Running |
| ArbitrageStrategy | Binance.US | PAPER | Arbitrage | 1m | ✅ Running |

## Daily Monitoring Checklist

### 1. Check All Bots Running
```bash
ps aux | grep freqtrade | grep -v grep | wc -l
# Should show 6 processes
```

### 2. View Recent Trades
```bash
# All bots
bash scripts/monitor-ensemble.sh

# Specific bot
sqlite3 user_data/live-BollingerBounceStrategy-kraken.sqlite "SELECT * FROM trades ORDER BY close_date DESC LIMIT 5;"
```

### 3. Check for Errors
```bash
# Recent errors across all bots
tail -100 logs/live-kraken.log | grep -i error
tail -100 logs/paper-supertrend-kraken.log | grep -i error
```

### 4. Monitor Live Bot Performance
```bash
# BollingerBounceStrategy (LIVE)
sqlite3 user_data/live-BollingerBounceStrategy-kraken.sqlite <<EOF
SELECT 
    COUNT(*) as total_trades,
    SUM(CASE WHEN close_profit > 0 THEN 1 ELSE 0 END) as wins,
    SUM(CASE WHEN close_profit <= 0 THEN 1 ELSE 0 END) as losses,
    ROUND(AVG(close_profit) * 100, 2) as avg_profit_pct,
    ROUND(SUM(close_profit_abs), 2) as total_profit
FROM trades WHERE close_date IS NOT NULL;
EOF
```

## Log Locations

| Bot | Log File |
|-----|----------|
| BollingerBounce (Live) | `logs/live-kraken.log` |
| Supertrend (Paper) | `logs/paper-supertrend-kraken.log` |
| MACD (Paper) | `logs/paper-macd-kraken.log` |
| Donchian (Paper) | `logs/paper-donchian-kraken.log` |
| TTM (Paper) | `logs/paper-ttm-v2.log` |
| Arbitrage (Paper) | `logs/paper-arbitrage-v2.log` |

## Common Operations

### Restart a Bot
```bash
# Find PID
ps aux | grep BollingerBounceStrategy

# Kill and restart
kill <PID>
bash scripts/run-kraken-live.sh
```

### View Real-time Logs
```bash
# Live bot
tail -f logs/live-kraken.log

# Specific paper bot
tail -f logs/paper-supertrend-kraken.log
```

### Check Balance
```bash
# View current balance
sqlite3 user_data/live-BollingerBounceStrategy-kraken.sqlite "SELECT * FROM trades WHERE is_open=1;"
```

### Manual Trade Close
```bash
# Force close all open trades (emergency only)
freqtrade force-exit --all --config config/tiers/starter-live.json
```

## Alert Conditions

### Critical (Immediate Action)
- Live bot stops running
- Unexpected large losses (>10%)
- Exchange API errors persisting >1 hour

### Warning (Investigate)
- Paper bot stops running
- No trades for 24+ hours (live bot)
- Strategy load errors

### Info (Monitor)
- High volatility warnings
- ROI threshold reached
- New version available

## Weekly Tasks

### 1. Performance Review
```bash
# Run for each bot
sqlite3 user_data/<DB>.sqlite <<EOF
SELECT 
    DATE(close_date) as date,
    COUNT(*) as trades,
    ROUND(SUM(close_profit_abs), 2) as daily_pnl
FROM trades 
WHERE close_date > date('now', '-7 days')
GROUP BY DATE(close_date)
ORDER BY date DESC;
EOF
```

### 2. Review Paper Trading Results
- Check SupertrendMomentumStrategy (ready for live promotion Tue Mar 24)
- Validate MACD and Donchian performance
- Determine which paper bots to promote

### 3. Check for Updates
```bash
freqtrade --version
# Compare with latest release
```

## Emergency Procedures

### Stop All Bots
```bash
pkill -f freqtrade
```

### Restore from Backup
```bash
# Backup DBs before changes
cp user_data/*.sqlite user_data/backups/

# Restore
sqlite3 user_data/<DB>.sqlite ".restore user_data/backups/<DB>-<date>.bak"
```

### Contact
- Issues: Check logs first
- Strategy problems: Review `docs/plans/`
- Exchange issues: Check exchange status page

---

*Last Updated: 2026-03-23*
