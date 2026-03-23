# Money-Printer Trading System
# Python 3.11-slim base with Freqtrade and dependencies

FROM python:3.11-slim

# Environment variables
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    git \
    libffi-dev \
    libssl-dev \
    && rm -rf /var/lib/apt/lists/* \
    && apt-get clean

# Install Python dependencies
COPY requirements.txt .
RUN pip install --upgrade pip setuptools wheel && \
    pip install -r requirements.txt

# Copy application code
COPY strategies/ ./strategies/
COPY config/ ./config/
COPY arbitrage/ ./arbitrage/
COPY analytics/ ./analytics/
COPY automation/ ./automation/
COPY correlation_trading/ ./correlation_trading/
COPY cross_exchange/ ./cross_exchange/
COPY dashboard/ ./dashboard/
COPY factor_analysis/ ./factor_analysis/
COPY insurance/ ./insurance/
COPY journal/ ./journal/
COPY macro_indicators/ ./macro_indicators/
COPY ml_pipeline/ ./ml_pipeline/
COPY monitoring/ ./monitoring/
COPY notifications/ ./notifications/
COPY onchain/ ./onchain/
COPY optimization/ ./optimization/
COPY order_flow/ ./order_flow/
COPY order_routing/ ./order_routing/
COPY regime/ ./regime/
COPY risk_management/ ./risk_management/
COPY rotation/ ./rotation/
COPY sentiment/ ./sentiment/
COPY scripts/ ./scripts/
COPY user_data/ ./user_data/

# Create non-root user with explicit UID 1000
RUN groupadd --gid 1000 trader && \
    useradd --uid 1000 --gid trader --home /app --shell /bin/bash trader && \
    chown -R trader:trader /app

USER trader

# Default command
CMD ["freqtrade", "--version"]