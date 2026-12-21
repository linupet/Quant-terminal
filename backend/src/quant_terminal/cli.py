"""Kommandoraden `qt`. Byggs ut med fler kommandon i Fas 1."""

import argparse

from quant_terminal import __version__


def main(argv: list[str] | None = None) -> int:
    """Startpunkt för kommandoraden."""
    parser = argparse.ArgumentParser(prog="qt", description="Quant Terminal")
    parser.add_argument("--version", action="version", version=f"qt {__version__}")
    parser.parse_args(argv)
    parser.print_help()
    return 0
