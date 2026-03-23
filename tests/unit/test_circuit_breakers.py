from pathlib import Path

from risk_management.circuit_breakers import CircuitBreaker


def test_position_reduction_after_consecutive_losses(tmp_path: Path):
    breaker = CircuitBreaker(state_file=tmp_path / "cb_state.json")

    breaker.record_trade_result(-10.0)
    breaker.record_trade_result(-5.0)
    assert breaker.get_position_size_multiplier() == 1.0

    breaker.record_trade_result(-3.0)
    assert breaker.get_position_size_multiplier() == 0.5


def test_position_reduction_to_75_percent_after_five_losses(tmp_path: Path):
    breaker = CircuitBreaker(state_file=tmp_path / "cb_state.json")

    for _ in range(5):
        breaker.record_trade_result(-1.0)

    assert breaker.get_position_size_multiplier() == 0.25


def test_pause_after_more_than_five_losses(tmp_path: Path):
    breaker = CircuitBreaker(state_file=tmp_path / "cb_state.json")

    for _ in range(6):
        breaker.record_trade_result(-1.0)

    allowed, reason = breaker.can_open_new_position()
    assert allowed is False
    assert reason is not None
    assert breaker.state.paused is True


def test_daily_loss_limit_blocks_new_entries(tmp_path: Path):
    breaker = CircuitBreaker(
        state_file=tmp_path / "cb_state.json", daily_loss_limit_pct=0.05
    )
    breaker.set_daily_baseline(1000.0)
    breaker.update_equity(940.0)

    allowed, reason = breaker.can_open_new_position()
    assert allowed is False
    assert reason is not None
    assert breaker.state.stop_new_entries is True


def test_manual_kill_switch_blocks_entries_without_script(tmp_path: Path):
    breaker = CircuitBreaker(
        state_file=tmp_path / "cb_state.json",
        emergency_stop_script=tmp_path / "missing-emergency-stop.sh",
    )

    stopped = breaker.activate_manual_kill_switch(stop_all_bots=True)
    assert stopped is False

    allowed, reason = breaker.can_open_new_position()
    assert allowed is False
    assert reason == "Manual kill switch active"


def test_vix_spike_detection(tmp_path: Path):
    breaker = CircuitBreaker(state_file=tmp_path / "cb_state.json")

    breaker.update_market_volatility(vix_value=42.0, rolling_vix_average=20.0)
    assert breaker.state.vix_spike_detected is True
