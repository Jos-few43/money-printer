"""
Tests for llm_client module.
"""

import pytest
from unittest.mock import patch, MagicMock
from arbitrage.llm_client import (
    analyze_market,
    score_signal,
    generate_commentary,
    health_check,
    LLMMResponse,
    DEFAULT_MODEL,
)


class TestLLMMResponse:
    """Tests for LLMMResponse dataclass."""
    
    def test_success_response(self):
        resp = LLMMResponse(success=True, content="Test content", model="mistral-nemo")
        assert resp.success is True
        assert resp.content == "Test content"
        assert resp.model == "mistral-nemo"
        assert resp.error is None
    
    def test_failure_response(self):
        resp = LLMMResponse(success=False, error="Connection refused")
        assert resp.success is False
        assert resp.error == "Connection refused"
        assert resp.content is None


class TestAnalyzeMarket:
    """Tests for analyze_market function."""
    
    @patch("arbitrage.llm_client._call_llm")
    def test_empty_opportunities(self, mock_call):
        """Should return success with no-content message for empty list."""
        result = analyze_market([])
        assert result.success is True
        assert "No opportunities" in result.content
        mock_call.assert_not_called()
    
    @patch("arbitrage.llm_client._call_llm")
    def test_analyze_multiple_opportunities(self, mock_call):
        """Should call LLM with formatted opportunities."""
        mock_call.return_value = LLMMResponse(
            success=True,
            content="Analysis complete.",
            model=DEFAULT_MODEL,
        )
        
        opp1 = MagicMock()
        opp1.type = "cross"
        opp1.route = "BTC/USDT:binanceus->bybit"
        opp1.net_profit_pct = 0.5
        opp1.volume_usd = 50000
        
        result = analyze_market([opp1])
        
        assert result.success is True
        mock_call.assert_called_once()
        call_args = mock_call.call_args
        assert "BTC/USDT:binanceus->bybit" in call_args[0][0]
        assert "0.500%" in call_args[0][0]


class TestScoreSignal:
    """Tests for score_signal function."""
    
    @patch("arbitrage.llm_client._call_llm")
    def test_score_signal_calls_llm(self, mock_call):
        """Should call LLM with signal details."""
        mock_call.return_value = LLMMResponse(
            success=True,
            content="SCORE: 85 | REASON: High volume, good spread",
            model=DEFAULT_MODEL,
        )
        
        opp = MagicMock()
        opp.type = "triangular"
        opp.route = "USDT->BTC->ETH->USDT@binanceus"
        opp.net_profit_pct = 0.8
        opp.volume_usd = 100000
        opp.exchange_a = "binanceus"
        opp.exchange_b = "binanceus"
        
        result = score_signal(opp)
        
        assert result.success is True
        mock_call.assert_called_once()
        call_kwargs = mock_call.call_args[1]
        assert call_kwargs["temperature"] == 0.3
    
    @patch("arbitrage.llm_client._call_llm")
    def test_score_signal_with_historical(self, mock_call):
        """Should include historical performance when provided."""
        mock_call.return_value = LLMMResponse(success=True, content="SCORE: 70")
        
        opp = MagicMock()
        opp.type = "cross"
        opp.route = "ETH/USDT:bybit->kraken"
        opp.net_profit_pct = 0.3
        opp.volume_usd = 25000
        opp.exchange_a = "bybit"
        opp.exchange_b = "kraken"
        
        historical = {"success_rate": 0.75, "avg_profit": 0.4}
        
        result = score_signal(opp, historical_performance=historical)
        
        assert result.success is True
        call_args = mock_call.call_args
        assert "success_rate" in call_args[0][0]


class TestGenerateCommentary:
    """Tests for generate_commentary function."""
    
    @patch("arbitrage.llm_client._call_llm")
    def test_generate_commentary(self, mock_call):
        """Should generate natural language commentary."""
        mock_call.return_value = LLMMResponse(
            success=True,
            content="Strong cross-exchange arbitrage detected on BTC/USDT between Binance and Bybit.",
            model=DEFAULT_MODEL,
        )
        
        opp = MagicMock()
        opp.type = "cross"
        opp.route = "BTC/USDT:binanceus->bybit"
        opp.spread_pct = 0.45
        opp.net_profit_pct = 0.35
        opp.volume_usd = 75000
        opp.exchange_a = "binanceus"
        opp.exchange_b = "bybit"
        
        result = generate_commentary(opp)
        
        assert result.success is True
        mock_call.assert_called_once()
        call_kwargs = mock_call.call_args[1]
        assert call_kwargs["temperature"] == 0.8
