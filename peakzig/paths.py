"""Filesystem locations owned by the peakzig project."""

from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_ROOT.parent
WEB_ROOT = PROJECT_ROOT / "web"
STATIC_ROOT = PROJECT_ROOT / "static"
STRATEGIES_ROOT = PROJECT_ROOT / "strategies"
TEMPLATES_ROOT = PROJECT_ROOT / "templates"
