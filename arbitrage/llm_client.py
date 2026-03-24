"""
LLM client for AI-powered trading decisions.

Connects to local LiteLLM server (http://127.0.0.1:4000) for:
- Market analysis summarization
- Signal confidence scoring
- Natural language commentary generation
"""

import logging
from typing import Optional
from dataclasses import dataclass

logger = logging.getLogger(__name__)

# Default model to use via LiteLLM
DEFAULT_MODEL = "mistral-nemo"


@dataclass
class LLMMResponse:
    """Response from LLM analysis."""
    success: bool
    content: Optional[str] = None
    error: Optional[str] = None
    model: Optional[str] = None


def _call_llm(
    prompt: str,
    model: str = DEFAULT_MODEL,
    max_tokens: int = 500,
    temperature: float = 0.7,
) -> LLMMResponse:
    """Make a call to the LiteLLM server."""
    try:
        import litellm
        # Use litellm to call local LiteLLM server
        # LiteLLM server exposes OpenAI-compatible /v1/chat/completions endpoint
        response = litellm.completion(
            model=f"openai/{model}",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=max_tokens,
            temperature=temperature,
            api_base="http://127.0.0.1:4000",
        )
        content = response.choices[0].message.content
        return LLMMResponse(
            success=True,
            content=content,
            model=model,
        )
    except Exception as e:
        logger.warning("LLM call failed: %s", e)
        return LLMMResponse(
            success=False,
            error=str(e),
            model=model,
        )


def analyze_market(
    opportunities: list,
    market_context: str = "",
) -> LLMMResponse:
    """
    Generate market analysis from arbitrage opportunities.
    
    Args:
        opportunities: List of ArbOpportunity objects
        market_context: Optional context about current market conditions
    
    Returns:
        LLMMResponse with analysis text
    """
    if not opportunities:
        return LLMMResponse(success=True, content="No opportunities to analyze.")
    
    # Build summary of opportunities
    opp_summaries = []
    for opp in opportunities[:5]:  # Top 5
        opp_summaries.append(
            f"- {opp.type} {opp.route}: {opp.net_profit_pct:.3f}% net, ${opp.volume_usd:,.0f} vol"
        )
    
    opp_text = "\n".join(opp_summaries)
    
    prompt = f"""You are a crypto trading analyst. Analyze these arbitrage opportunities:

{opp_text}

Context: {market_context or 'No additional context provided.'}

Provide a brief (2-3 sentence) market analysis covering:
1. Overall profitability outlook
2. Risk assessment
3. Recommended action
"""
    
    return _call_llm(prompt)


def score_signal(
    opportunity,
    historical_performance: Optional[dict] = None,
) -> LLMMResponse:
    """
    Score confidence level for a trading signal.
    
    Args:
        opportunity: ArbOpportunity object
        historical_performance: Optional dict with historical metrics
    
    Returns:
        LLMMResponse with confidence score and reasoning
    """
    prompt = f"""Rate this arbitrage signal's confidence score (0-100) and provide a one-line rationale.

Signal Details:
- Type: {opportunity.type}
- Route: {opportunity.route}
- Net profit: {opportunity.net_profit_pct:.3f}%
- Volume: ${opportunity.volume_usd:,.0f}
- Exchanges: {opportunity.exchange_a} -> {opportunity.exchange_b}

{f"Historical performance: {historical_performance}" if historical_performance else ""}

Format: "SCORE: <number> | REASON: <short reason>" """

    return _call_llm(prompt, temperature=0.3)


def generate_commentary(
    opportunity,
    include_reasoning: bool = True,
) -> LLMMResponse:
    """
    Generate natural language commentary for an opportunity.
    
    Args:
        opportunity: ArbOpportunity object
        include_reasoning: Whether to include reasoning in output
    
    Returns:
        LLMMResponse with commentary text
    """
    prompt = f"""Generate a brief trading commentary for this arbitrage signal:

Type: {opportunity.type}
Route: {opportunity.route}
Spread: {opportunity.spread_pct:.4f}%
Net Profit: {opportunity.net_profit_pct:.3f}%
Volume: ${opportunity.volume_usd:,.0f}
Exchange A: {opportunity.exchange_a}
Exchange B: {opportunity.exchange_b}

Generate a 1-sentence professional trading update suitable for a trading journal or alert.
{"Explain your reasoning briefly." if include_reasoning else ""}"""

    return _call_llm(prompt, temperature=0.8)


def health_check() -> bool:
    """Check if LiteLLM server is available."""
    try:
        import litellm
        # Quick health check - try a minimal completion
        litellm.completion(
            model=f"openai/{DEFAULT_MODEL}",
            messages=[{"role": "user", "content": "ping"}],
            max_tokens=1,
            api_base="http://127.0.0.1:4000",
        )
        return True
    except Exception:
        return False
