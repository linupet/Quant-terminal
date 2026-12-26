"""Kommandoraden `qt`."""

import argparse
import contextlib
import json
import logging
import sys
import time as time_module
from collections.abc import Callable
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import ValidationError

from quant_terminal import __version__
from quant_terminal.cli_bt import add_bt_parser
from quant_terminal.data.lake import DataLake
from quant_terminal.data.quality import QualityConfig, run_checks
from quant_terminal.data.sync import evaluate_snapshot, read_status, run_sync, schedule_loop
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


def _local_time_converter(tz_name: str) -> Callable[[float | None], time_module.struct_time]:
    tz = ZoneInfo(tz_name)

    def convert(ts: float | None) -> time_module.struct_time:
        return datetime.fromtimestamp(ts or time_module.time(), tz).timetuple()

    return convert


class _StdoutHandler(logging.Handler):
    """Skriver till den sys.stdout som gäller vid varje utskrift, inte vid start."""

    def emit(self, record: logging.LogRecord) -> None:
        print(self.format(record), file=sys.stdout, flush=True)


def _progress_logging() -> None:
    """Lägesrader från datalagret till terminalen, så att långa körningar inte ser döda ut."""
    data_log = logging.getLogger("quant_terminal.data")
    if not any(isinstance(h, _StdoutHandler) for h in data_log.handlers):
        handler = _StdoutHandler()
        formatter = logging.Formatter("%(asctime)s  %(message)s", "%H:%M:%S")
        # Utan giltig konfiguration behålls systemets tid.
        with contextlib.suppress(Exception):
            formatter.converter = _local_time_converter(get_settings().display_tz)
        handler.setFormatter(formatter)
        data_log.addHandler(handler)
    data_log.setLevel(logging.INFO)
    data_log.propagate = False


INTERRUPTED = 130


def _do_sync(universe_name: str, *, full: bool, control: bool) -> int:
    _progress_logging()
    settings = get_settings()
    sources = load_sources()
    budget = BudgetGuard(settings.budget_db_path)
    lake = DataLake(settings.lake_dir)
    try:
        with SafeHttpClient(sources, budget) as client:
            result = run_sync(
                universe=load_universe(universe_name),
                lake=lake,
                tiingo=TiingoAdapter(client, settings.tiingo_api_key),
                sources=sources,
                budget=budget,
                report_dir=settings.quality_report_dir,
                status_path=settings.sync_status_path,
                quality_config=QualityConfig.load(),
                yahoo=YahooControl(sources, budget) if control else None,
                full=full,
            )
    except KeyboardInterrupt:
        print(
            "\nAvbruten. Det som redan hämtats finns kvar i datasjön. Kör `qt data sync` igen "
            "för att fortsätta: en okontrollerad version kontrolleras och godkänns då utan "
            "att hämtas om.",
            file=sys.stderr,
        )
        return INTERRUPTED
    print(result.format())
    return 0 if result.ok else 1


def _data_sync(args: argparse.Namespace) -> int:
    """Hämtar nya dagar, kontrollerar och godkänner en ny version."""
    return _do_sync(args.universe, full=args.full, control=not args.no_control)


def _data_evaluate(args: argparse.Namespace) -> int:
    """Kontrollerar och godkänner en befintlig version utan anrop mot Tiingo."""
    _progress_logging()
    settings = get_settings()
    lake = DataLake(settings.lake_dir)
    snapshot = lake.info(args.snapshot)
    current_id = lake.current()
    if current_id and current_id != snapshot.id and not args.force:
        current = lake.info(current_id)
        missing = sorted(set(current.tickers) - set(snapshot.tickers))
        older = (snapshot.last_day or "") < (current.last_day or "")
        if missing or older:
            print(
                f"Vägrar: {snapshot.id} saknar data som gällande version {current_id} har "
                f"({'tickers ' + ', '.join(missing) if missing else 'senare dagar'}). "
                "Använd --force om det är avsiktligt.",
                file=sys.stderr,
            )
            return 1
    sources = load_sources()
    budget = BudgetGuard(settings.budget_db_path)
    report, control_summary = evaluate_snapshot(
        lake,
        snapshot,
        universe=load_universe(args.universe),
        report_dir=settings.quality_report_dir,
        quality_config=QualityConfig.load(),
        yahoo=None if args.no_control else YahooControl(sources, budget),
    )
    if control_summary:
        print(control_summary)
    print(report.format())
    approved = lake.current() == snapshot.id
    print(f"\n{snapshot.id} är {'GODKÄND (CURRENT)' if approved else 'INTE godkänd'}.")
    return 0 if approved else 1


def _data_status(_: argparse.Namespace) -> int:
    """Senaste synk, gällande version och budgetförbrukning."""
    settings = get_settings()
    status = read_status(settings.sync_status_path)
    lake = DataLake(settings.lake_dir)
    if status is None:
        print("Ingen synk har körts än. Kör: qt data sync")
    else:
        print(
            f"Senaste synk: {status['started_at']} till {status['finished_at']} "
            f"({status['mode']}, {status['universe']})"
        )
        print(f"  Resultat: {status['message']}")
        print(f"  Kvalitet: {status['quality'] or '-'}, {status['new_rows']} nya rader")
        failures = status.get("failures") or {}
        if isinstance(failures, dict) and failures:
            print(f"  Ej hämtade: {', '.join(sorted(failures))}")
        if status.get("stopped_reason"):
            print(f"  Avbruten: {status['stopped_reason']}")
    current = lake.current()
    if current:
        info = lake.info(current)
        print(
            f"Gällande version: {current} ({info.rows} rader, {len(info.tickers)} tickers, "
            f"{info.first_day} till {info.last_day})"
        )
    else:
        print("Gällande version: ingen")
    sources = load_sources()
    budget = BudgetGuard(settings.budget_db_path)
    for name in ("tiingo", "yahoo"):
        u = budget.usage(sources.get(name))
        print(
            f"Budget {name}: {u.hour_used}/{u.hour_budget} senaste timmen, "
            f"{u.day_used}/{u.day_budget} senaste dygnet"
        )
    return 0


def _data_verify(_: argparse.Namespace) -> int:
    """Kontrollerar kontrollsumman för alla versioner i datasjön."""
    lake = DataLake(get_settings().lake_dir)
    snapshots = lake.snapshots()
    if not snapshots:
        print("Datasjön är tom.")
        return 0
    bad = 0
    for s in snapshots:
        try:
            lake.verify(s.id)
            print(f"  ok   {s.id}")
        except Exception as exc:
            bad += 1
            print(f"  FEL  {s.id}: {exc}")
    print(f"{len(snapshots) - bad} av {len(snapshots)} versioner är oförändrade.")
    return 1 if bad else 0


def _data_schedule(args: argparse.Namespace) -> int:
    """Kör synken en gång per dygn efter angiven lokal tid (långlivad process)."""
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    settings = get_settings()
    hour, minute = (int(x) for x in settings.sync_at.split(":"))
    tz = ZoneInfo(settings.sync_tz)

    def last_run() -> datetime | None:
        status = read_status(settings.sync_status_path)
        return datetime.fromisoformat(str(status["started_at"])) if status else None

    print(
        f"Schemalagd synk efter kl. {settings.sync_at} ({settings.sync_tz}) varje dygn.", flush=True
    )
    schedule_loop(
        lambda: _do_sync(args.universe, full=False, control=True),
        last_run,
        at=time(hour, minute),
        tz=tz,
        sleep=time_module.sleep,
        max_checks=args.max_checks,
    )
    return 0


def _openapi_schema() -> dict[str, object]:
    from quant_terminal.api.app import create_app  # noqa: PLC0415 (undviker cirkulär import)
    from quant_terminal.settings import Settings  # noqa: PLC0415

    schema: dict[str, object] = create_app(Settings.model_construct()).openapi()
    return schema


def _write_or_print(text: str, output: str | None) -> None:
    if output:
        Path(output).write_text(text, encoding="utf-8")
    else:
        print(text, end="")


def _api_openapi(args: argparse.Namespace) -> int:
    """Skriver API:ets OpenAPI-schema (JSON)."""
    text = json.dumps(_openapi_schema(), indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    _write_or_print(text, args.output)
    return 0


def _api_types(args: argparse.Namespace) -> int:
    """Skriver TypeScript-typer för frontend, genererade från OpenAPI-schemat."""
    from quant_terminal.tooling.ts_types import generate  # noqa: PLC0415

    _write_or_print(generate(_openapi_schema()), args.output)
    return 0


def _db_connect_error(exc: Exception) -> int:
    # Visa bara första raden: drivrutinens text innehåller värd och port, aldrig lösenordet.
    first = str(getattr(exc, "orig", exc)).strip().splitlines()[0]
    print(f"Fel: kan inte ansluta till databasen ({first})", file=sys.stderr)
    return 1


def _db_upgrade(args: argparse.Namespace) -> int:
    """Kör databasmigreringarna fram till senaste versionen."""
    from sqlalchemy.exc import OperationalError  # noqa: PLC0415

    from quant_terminal.db.session import head_revision, upgrade  # noqa: PLC0415

    try:
        upgrade(get_settings().database_url)
    except OperationalError as exc:
        return _db_connect_error(exc)
    print(f"Databasen är uppdaterad (migrering {head_revision()}).")
    return 0


def _db_status(args: argparse.Namespace) -> int:
    """Visar databasens migrering jämfört med koden."""
    from sqlalchemy.exc import OperationalError  # noqa: PLC0415

    from quant_terminal.db.session import current_revision, head_revision, make_engine  # noqa: PLC0415

    engine = make_engine(get_settings().database_url)
    try:
        current = current_revision(engine)
    except OperationalError as exc:
        return _db_connect_error(exc)
    finally:
        engine.dispose()
    head = head_revision()
    print(f"Databasens migrering: {current or 'ingen'}")
    print(f"Kodens senaste:       {head}")
    if current != head:
        print("Kör: qt db upgrade")
        return 1
    print("Databasen är uppdaterad.")
    return 0


def _add_db_parser(sub: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    db = sub.add_parser("db", help="databasen för körregistret")
    dbsub = db.add_subparsers(dest="action", required=True)
    dbsub.add_parser("upgrade", help="kör migreringar").set_defaults(func=_db_upgrade)
    dbsub.add_parser("status", help="visa migrering").set_defaults(func=_db_status)


def _add_api_parser(sub: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    api = sub.add_parser("api", help="API-verktyg")
    asub = api.add_subparsers(dest="action", required=True)
    openapi = asub.add_parser("openapi", help="skriv OpenAPI-schemat (JSON)")
    openapi.add_argument("--output", help="fil att skriva till (standard: stdout)")
    openapi.set_defaults(func=_api_openapi)
    types = asub.add_parser("types", help="skriv TypeScript-typer för frontend")
    types.add_argument("--output", help="fil att skriva till (standard: stdout)")
    types.set_defaults(func=_api_types)


def build_parser() -> argparse.ArgumentParser:
    """Bygger argumenttolken med alla underkommandon."""
    parser = argparse.ArgumentParser(prog="qt", description="Quant Terminal")
    parser.add_argument("--version", action="version", version=f"qt {__version__}")
    sub = parser.add_subparsers(dest="command")

    _add_api_parser(sub)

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

    sync = dsub.add_parser("sync", help="hämta nya dagar, kontrollera och godkänn")
    sync.add_argument("--universe", default="us_semiconductors")
    sync.add_argument("--full", action="store_true", help="hämta hela historiken igen")
    sync.add_argument("--no-control", action="store_true", help="hoppa över kontrollen mot Yahoo")
    sync.set_defaults(func=_data_sync)
    dsub.add_parser("status", help="senaste synk, gällande version och budget").set_defaults(
        func=_data_status
    )
    dsub.add_parser("verify", help="kontrollsumma för alla versioner").set_defaults(
        func=_data_verify
    )
    evaluate = dsub.add_parser(
        "evaluate", help="kontrollera och godkänn en befintlig version (inga Tiingo-anrop)"
    )
    evaluate.add_argument("--snapshot", required=True)
    evaluate.add_argument("--universe", default="us_semiconductors")
    evaluate.add_argument(
        "--no-control", action="store_true", help="hoppa över kontrollen mot Yahoo"
    )
    evaluate.add_argument("--force", action="store_true", help="godkänn även om data saknas")
    evaluate.set_defaults(func=_data_evaluate)
    schedule = dsub.add_parser("schedule", help="kör synken en gång per dygn (långlivad)")
    schedule.add_argument("--universe", default="us_semiconductors")
    schedule.add_argument("--max-checks", type=int, default=None, help=argparse.SUPPRESS)
    schedule.set_defaults(func=_data_schedule)
    _add_db_parser(sub)
    add_bt_parser(sub)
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
        if type(exc).__name__ == "OperationalError" and type(exc).__module__.startswith(
            "sqlalchemy"
        ):
            return _db_connect_error(exc)
        # Kända fel från datalagret har begripliga meddelanden. Visa dem utan stackspår.
        if type(exc).__module__.startswith("quant_terminal"):
            print(f"Fel: {exc}", file=sys.stderr)
            return 1
        raise
    return result
