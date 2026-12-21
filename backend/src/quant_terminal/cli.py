"""Kommandoraden `qt`."""

import argparse
import sys
from datetime import UTC, datetime, timedelta

from pydantic import ValidationError

from quant_terminal import __version__
from quant_terminal.data.lake import DataLake
from quant_terminal.data.quality import QualityConfig, run_checks
from quant_terminal.data.tiingo import TiingoAdapter
from quant_terminal.data.yahoo import YahooControl
from quant_terminal.net import BudgetGuard, SafeHttpClient, load_sources
from quant_terminal.settings import get_settings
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


def _data_check_tiingo(args: argparse.Namespace) -> int:
    """Ett enda anrop mot Tiingo för att kontrollera att nyckeln fungerar."""
    settings = get_settings()
    sources = load_sources()
    budget = BudgetGuard(settings.budget_db_path)
    today = datetime.now(UTC).date()
    with SafeHttpClient(sources, budget) as client:
        adapter = TiingoAdapter(client, settings.tiingo_api_key)
        result = adapter.fetch_daily(args.ticker, start=today - timedelta(days=10))
    print(f"Tiingo {args.ticker}: {result.status}{': ' + result.message if result.message else ''}")
    for bar in result.bars[-5:]:
        print(
            f"  {bar.day}  öppning {bar.open:>10.2f}  stängning {bar.close:>10.2f}  "
            f"volym {bar.volume:>14,.0f}"
        )
    usage = budget.usage(sources.get("tiingo"))
    print(
        f"Budget: {usage.hour_used}/{usage.hour_budget} senaste timmen, "
        f"{usage.day_used}/{usage.day_budget} senaste dygnet"
    )
    return 0 if result.ok else 1


def _data_compare(args: argparse.Namespace) -> int:
    """Jämför Tiingo och Yahoo för en ticker de senaste dagarna (ett anrop mot vardera)."""
    settings = get_settings()
    sources = load_sources()
    budget = BudgetGuard(settings.budget_db_path)
    start = datetime.now(UTC).date() - timedelta(days=args.days)
    with SafeHttpClient(sources, budget) as client:
        result = TiingoAdapter(client, settings.tiingo_api_key).fetch_daily(
            args.ticker, start=start
        )
    if not result.ok or not result.bars:
        print(f"Tiingo {args.ticker}: {result.status} {result.message}")
        return 1
    report = YahooControl(sources, budget).check_many(
        {args.ticker: result.bars}, window_days=args.days, tolerance=args.tolerance / 100
    )
    print(report.format())
    if report.checked and not report.deviations:
        print(
            f"  {args.ticker}: alla {report.compared_days} dagar stämmer mellan Tiingo och Yahoo."
        )
    return 0


def _data_snapshots(_: argparse.Namespace) -> int:
    """Listar datasjöns ögonblicksbilder och markerar den godkända."""
    lake = DataLake(get_settings().lake_dir)
    current = lake.current()
    snapshots = lake.snapshots()
    if not snapshots:
        print("Datasjön är tom. Kör en synk först.")
        return 0
    for s in snapshots:
        mark = "*" if s.id == current else " "
        print(
            f"{mark} {s.id}  {s.rows:>8} rader  {len(s.tickers):>3} tickers  "
            f"{s.first_day} till {s.last_day}  {s.note}"
        )
    print(
        "\n* = senaste godkända (CURRENT)" if current else "\nIngen ögonblicksbild är godkänd än."
    )
    return 0


def _data_quality(args: argparse.Namespace) -> int:
    """Kör kvalitetskontrollerna på en version (standard: senaste godkända) utan att godkänna."""
    settings = get_settings()
    lake = DataLake(settings.lake_dir)
    snapshot_id = args.snapshot or lake.current()
    if snapshot_id is None:
        print("Datasjön har ingen godkänd version. Ange --snapshot eller kör en synk först.")
        return 1
    universe = load_universe(args.universe)
    report = run_checks(
        snapshot_id,
        lake.prices(snapshot=snapshot_id),
        universe_tickers=universe.all_tickers,
        config=QualityConfig.load(),
    )
    print(report.format())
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

    data = sub.add_parser("data", help="datakällor och datasjö")
    dsub = data.add_subparsers(dest="action", required=True)
    check = dsub.add_parser(
        "check-tiingo", help="ett enda anrop mot Tiingo för att kontrollera API-nyckeln"
    )
    check.add_argument("--ticker", default="SPY")
    check.set_defaults(func=_data_check_tiingo)
    compare = dsub.add_parser(
        "compare", help="jämför Tiingo och Yahoo för en ticker (ett anrop mot vardera)"
    )
    compare.add_argument("--ticker", default="SPY")
    compare.add_argument("--days", type=int, default=15, help="kalenderdagar bakåt")
    compare.add_argument("--tolerance", type=float, default=0.5, help="tolerans i procent")
    compare.set_defaults(func=_data_compare)
    dsub.add_parser("snapshots", help="lista datasjöns ögonblicksbilder").set_defaults(
        func=_data_snapshots
    )
    quality = dsub.add_parser("quality", help="kvalitetsrapport för en version (godkänner inte)")
    quality.add_argument("--snapshot", help="id, standard är senaste godkända")
    quality.add_argument("--universe", default="us_semiconductors")
    quality.set_defaults(func=_data_quality)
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
    except (UniverseError, PermissionError) as exc:
        print(f"Fel: {exc}", file=sys.stderr)
        return 1
    except ValidationError as exc:
        fields = ", ".join(str(e["loc"][0]) for e in exc.errors())
        print(
            f"Fel: konfigurationen i .env är ofullständig eller ogiltig ({fields})", file=sys.stderr
        )
        return 1
    except Exception as exc:
        # Kända fel från datalagret har begripliga meddelanden. Visa dem utan stackspår.
        if type(exc).__module__.startswith("quant_terminal"):
            print(f"Fel: {exc}", file=sys.stderr)
            return 1
        raise
    return result
