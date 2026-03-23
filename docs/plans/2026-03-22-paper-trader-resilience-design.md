# Paper Trader Crash Resilience

> Design doc — 2026-03-22

## Problem

Paper traders die on CCXT `NetworkError: Connection closed by remote server` (WebSocket disconnect). The `nohup` approach in `run-paper.sh` doesn't restart on crash, so all 6 paper traders went down on 2026-03-21 and stayed down.

## Constraints

- No auto-start on boot — all services start manually
- Once started, should run continuously until explicitly stopped
- Must work inside `finops-dev` distrobox container
- Keep existing PID-file controller pattern (start/stop/status/logs)

## Design

Modify `run-paper.sh` `start` action to wrap the freqtrade process in a retry loop with exponential backoff. The loop runs inside the `nohup` background process, so the PID file tracks the wrapper (not freqtrade directly).

### Retry Logic

- **Freqtrade exits non-zero:** Log crash, wait with backoff, restart
- **Freqtrade exits 0** (clean shutdown): Don't retry — exit wrapper
- **SIGTERM/SIGINT** (from `run-paper.sh stop`): Kill freqtrade, exit wrapper cleanly
- **Backoff reset:** After freqtrade runs for 5+ minutes, reset delay to initial (crash was transient)

### Backoff Schedule

| Attempt | Delay |
|---|---|
| 1 | 10s |
| 2 | 30s |
| 3 | 60s |
| 4+ | 300s (cap) |

Sequence: 10 → 30 → 60 → 300 → 300 → ...

### Max Retries

Unlimited (with backoff cap). If exchange is down for hours, keeps trying every 5 minutes.

### Logging

Crash/restart events logged to the existing log file with `[SUPERVISOR]` prefix:
```
[SUPERVISOR] freqtrade exited with code 1, restarting in 10s (attempt 1)
[SUPERVISOR] freqtrade running for 47m, resetting backoff
```

### No Changes To

- `stop` action — sends SIGTERM to wrapper PID, wrapper traps and kills freqtrade
- `status` action — checks wrapper PID (same PID file)
- `logs` action — same log file, supervisor messages are inline

## Alternatives Considered

1. **Separate supervisor script** — cleaner separation but adds a file and extra PID tracking
2. **systemd user units** — `Restart=on-failure` is elegant but unreliable inside distrobox containers
