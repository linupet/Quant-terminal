"""Kommandoraden `qt`."""

import argparse
import sys

from quant_terminal import __version__
from quant_terminal.universe import UniverseError, list_universes, load_universe


def _universe_list(_: argparse.Namespace) -> int:
    for name in list_universes():
        print(name)
    return 0


def _universe_show(args: argparse.Namespace) -> int:
    u = load_universe(args.name)
    print(f"{u.name}: {u.description}")
    print(f"Valuta {u.currency}, kalender {u.calendar}")
    for s in u.sources:
        print(f"Källa {s.etf}: {s.provider} (per {s.as_of})")
    print(f"\n{len(u.members)} bolag:")
    width = max(len(m.ticker) for m in u.members)
    for m in u.members:
        print(f"  {m.ticker:<{width}}  {m.name}  [{', '.join(m.in_etfs)}]")
    if u.benchmarks:
        print(f"\n{len(u.benchmarks)} referenser:")
        for b in u.benchmarks:
            print(f"  {b.ticker:<{width}}  {b.name}  ({b.role})")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Bygger argumenttolken med alla underkommandon."""
    parser = argparse.ArgumentParser(prog="qt", description="Quant Terminal")
    parser.add_argument("--version", action="version", version=f"qt {__version__}")
    sub = parser.add_subparsers(dest="command")

    universe = sub.add_parser("universe", help="universum av instrument")
    usub = universe.add_subparsers(dest="action", required=True)
    usub.add_parser("list", help="lista alla universum").set_defaults(func=_universe_list)
    show = usub.add_parser("show", help="visa ett universum")
    show.add_argument("name")
    show.set_defaults(func=_universe_show)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Startpunkt för kommandoraden."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        parser.print_help()
        return 0
    try:
        result: int = args.func(args)
    except UniverseError as exc:
        print(f"Fel: {exc}", file=sys.stderr)
        return 1
    return result
