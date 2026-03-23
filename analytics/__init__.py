"""
Analytics Package

Portfolio performance tracking and reporting.

Modules:
    dashboard: Portfolio analytics and HTML reports

Usage:
    from analytics import PortfolioDashboard

    dashboard = PortfolioDashboard()
    summary = dashboard.get_portfolio_summary()
    dashboard.generate_html_report()
"""

from analytics.dashboard import PortfolioDashboard

__all__ = [
    "PortfolioDashboard",
]
