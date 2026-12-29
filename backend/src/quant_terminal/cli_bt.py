"""Kommandot `qt bt`: backtester, svep och körregistret."""

from __future__ import annotations

import argparse
import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from quant_terminal.backtest.lookahead import check_no_lookahead
from quant_terminal.backtest.registry import RegistryError, RunRegistry, load_data, spec_from_run
from quant_terminal.backtest.runner import ENGINES, RunSpec
from quant_terminal.backtest.service import (
    build_spec,
    check_engines,
    format_metrics,
    format_significance,
    format_value,
    open_lake,
    open_registry,
    parse_params,
    reproduce_walkforward,
    run_report,
    run_significance,
    validation_policy,
)
from quant_terminal.backtest.strategy import ParamValue, get_strategy, list_strategies
from quant_terminal.backtest.sweep import SweepError, expand_grid, parse_grid, run_sweep
from quant_terminal.backtest.validation import apply_holdout
from quant_terminal.backtest.walkforward import SELECT_BY, WalkForwardConfig, run_walkforward
from quant_terminal.db.models import WalkForward
from quant_terminal.settings import Settings, get_settings


@contextmanager
def _registry(settings: Settings | None = None) -> Iterator[RunRegistry]:
    """Registret för ett kommando; anslutningarna stängs när kommandot är klart."""
    registry = open_registry(settings or get_settings())
    try:
        yield registry
    finally:
        registry.engine.dispose()


def _local(ts: datetime) -> str:
    return ts.astimezone(ZoneInfo(get_settings().display_tz)).strftime("%Y-%m-%d %H:%M")


def _spec_from_args(args: argparse.Namespace, *, holdout_rules: bool = True) -> RunSpec:
    """Specifikationen från argumenten, med testperioden avskild om inte --holdout anges."""
    spec = _raw_spec(args)
    if not holdout_rules:
        return spec
    policy = validation_policy(get_settings())
    return apply_holdout(spec, policy, use_holdout=getattr(args, "holdout", False))


def _raw_spec(args: argparse.Namespace) -> RunSpec:
    return build_spec(
        args.strategy,
        parse_params(args.param),
        universe=args.universe,
        snapshot=args.snapshot,
        start=args.start,
        end=args.end,
        delay_days=args.delay,
        commission_bps=args.commission_bps,
        slippage_bps=args.slippage_bps,
        max_gross=args.max_gross,
        allow_short=args.allow_short,
        benchmark=None if args.no_benchmark else args.benchmark,
        engine=getattr(args, "engine", "vectorized"),
        capital=getattr(args, "capital", None),
    )


def _engine_label(run: Any) -> str:
    """Motorn i ord, med startkapital för NautilusTrader."""
    if run.engine == "nautilus":
        capital = f"{run.capital:,.0f}".replace(",", " ") if run.capital else "-"
        return f"NautilusTrader, hela aktier, startkapital {capital} USD"
    return "vektoriserad"


def _strategies(args: argparse.Namespace) -> int:
    """Listar strategierna och deras parametrar."""
    for cls in list_strategies():
        short = " (blankar)" if cls.allow_short else ""
        print(f"{cls.name}{short}: {cls.description}")
        for p in cls.params:
            limits = []
            if p.minimum is not None:
                limits.append(f"min {p.minimum:g}")
            if p.maximum is not None:
                limits.append(f"max {p.maximum:g}")
            if p.choices:
                limits.append("ett av " + ", ".join(p.choices))
            extra = f" [{', '.join(limits)}]" if limits else ""
            print(f"  {p.name}={p.default}  {p.type.__name__}, {p.description}{extra}")
        print()
    return 0


def _run(args: argparse.Namespace) -> int:
    """Kör en backtest och sparar den i registret."""
    settings = get_settings()
    spec = _spec_from_args(args)
    get_strategy(spec.strategy).resolve_params(spec.params)  # fel parametrar före dataladdning
    lake = open_lake(settings)
    policy = validation_policy(settings)
    with _registry(settings) as registry:
        data = load_data(spec, lake)
        outcome = registry.run(spec, data, holdout_start=policy.holdout_start)
        engine = "" if spec.engine == "vectorized" else f" i {_engine_label(outcome.spec)}"
        print(f"Körning {outcome.run_id}: {spec.strategy} på {data.snapshot}{engine}")
        if spec.holdout:
            print(f"Testperioden (från {policy.holdout_start}) ingår. Tittan har registrerats.")
        elif policy.holdout_start is not None:
            print(
                f"Testperioden från {policy.holdout_start} ingår inte (--holdout för att ta med)."
            )
        print("Parametrar: " + ", ".join(f"{k}={v}" for k, v in outcome.spec.params.items()))
        if spec.start:
            print(f"Signalerna har data från {data.days[0].date()}, handeln börjar {spec.start}.")
        for line in format_metrics(outcome.metrics.to_dict()):
            print(line)
        for warning in outcome.warnings:
            print(f"Varning: {warning}")
        print(f"Visa igen: qt bt show {outcome.run_id}")
        return 0


def _list(args: argparse.Namespace) -> int:
    """Listar sparade körningar, nyast först."""
    with _registry() as registry:
        runs = registry.list_runs(strategy=args.strategy, limit=args.limit)
        if not runs:
            print("Inga körningar än. Kör till exempel: qt bt run momentum")
            return 0
        print(
            f"{'Id':<24} {'Tid':<16} {'Strategi':<15} {'Status':<7} "
            + f"{'Sharpe':>7} {'CAGR':>9} {'Max DD':>9}"
        )
        for r in runs:
            m = r.metrics or {}
            print(
                f"{r.id:<24} {_local(r.created_at):<16} {r.strategy:<15} {r.status:<7} "
                f"{format_value('sharpe', m.get('sharpe')):>7} "
                f"{format_value('cagr', m.get('cagr')):>9} "
                f"{format_value('max_drawdown', m.get('max_drawdown')):>9}"
            )
        return 0


def _show(args: argparse.Namespace) -> int:
    """Visar en körning i detalj."""
    with _registry() as registry:
        run = registry.get(args.id)
        c = run.engine_config
        print(f"Körning {run.id} ({run.status}), {_local(run.created_at)}")
        print(f"Strategi:   {run.strategy}")
        print("Parametrar: " + ", ".join(f"{k}={v}" for k, v in run.params.items()))
        print(f"Data:       {run.universe}, version {run.snapshot}")
        period = f"{run.start or 'början'} till {run.end or 'slutet'}"
        if run.holdout:
            period += " (med testperioden)"
        print(f"Period:     {period}")
        if run.start:
            note = (
                "data före start användes för signalerna" if run.warmup else "data klippt vid start"
            )
            print(f"            ({note})")
        print(
            f"Handel:     {c['delay_days']} dag efter signal, "
            + f"courtage {c['commission_bps']:g} bp, slippage {c['slippage_bps']:g} bp, "
            + f"max exponering {c['max_gross']:g}, "
            + f"blankning {'ja' if c['allow_short'] else 'nej'}"
        )
        print(f"Motor:      {_engine_label(run)}")
        print(
            f"Kod:        git {run.git_commit or 'okänd'}, "
            + f"strategi {run.code_hash[:12]}, motor {run.engine_hash[:12]}"
        )
        if run.error:
            print(f"Fel:        {run.error}")
        if run.metrics:
            for line in format_metrics(run.metrics):
                print(line)
        for warning in run.warnings:
            print(f"Varning: {warning}")
        if run.engine_check:
            check = run.engine_check
            status = (
                "inom gränserna" if check["ok"] else "skiljer sig: " + "; ".join(check["problems"])
            )
            print(f"Motorjämförelse: {status}")
        if run.status == "done":
            for line in format_significance(run_significance(registry, run)):
                print(line)
            trades = registry.artifacts(run.id)["trades"]
            print(f"Affärer:    {len(trades)} (filer i {registry.artifacts_dir(run.id)})")
        return 0


_MONTHS = ("jan", "feb", "mar", "apr", "maj", "jun", "jul", "aug", "sep", "okt", "nov", "dec")


def _pct(x: float | None, width: int = 7) -> str:
    return f"{'-':>{width}}" if x is None else f"{x * 100:>{width}.1f}"


def _report(args: argparse.Namespace) -> int:
    """Visar resultatrapporten för en körning."""
    settings = get_settings()
    try:
        lake = open_lake(settings)
    except RegistryError:
        lake = None
    with _registry(settings) as registry:
        run = registry.get(args.id)
        report = run_report(registry, run, lake)
    if args.json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
        return 0
    print(f"Rapport för {run.id}: {run.strategy}, {report.start} till {report.end}")
    print(
        f"Brutto {report.gross_return * 100:.2f} %, netto {report.net_return * 100:.2f} %, "
        f"kostnader {report.cost_drag * 100:.2f} procentenheter"
    )
    print()
    print("Avkastning per månad (%)")
    print(
        "År    "
        + "".join(f"{m:>7}" for m in _MONTHS)
        + f"{'År':>8}"
        + (f"{report.benchmark:>8}" if report.benchmark else "")
    )
    by_year: dict[int, dict[int, float]] = {}
    for p in report.monthly:
        by_year.setdefault(p.year, {})[p.month or 0] = p.strategy
    for y in report.yearly:
        row = by_year.get(y.year, {})
        cells = "".join(_pct(row.get(m)) for m in range(1, 13))
        bench = _pct(y.benchmark, 8) if report.benchmark else ""
        print(f"{y.year:<6}{cells}{_pct(y.strategy, 8)}{bench}")
    print()
    print("Djupaste drawdowns")
    for d in report.drawdowns:
        back = d.recovery or "ej återhämtad"
        print(
            f"  {d.depth * 100:7.1f} %  topp {d.peak}  botten {d.trough}  åter {back}"
            f"  ({d.days} dagar)"
        )
    if report.contributions:
        print()
        print("Störst bidrag till bruttoavkastningen")
        for c in report.contributions[: args.top]:
            print(
                f"  {c.ticker:<6} {c.contribution * 100:8.2f} %  snittvikt "
                f"{c.average_weight * 100:5.1f} %  {c.days_held} dagar"
            )
    print()
    for line in format_significance(report.significance):
        print(line)
    print()
    print(
        f"{len(report.positions)} positioner, {len(report.rebalances)} ombalanseringar, "
        f"{len(report.trades)} affärer. Hela listan: qt bt report {run.id} --json"
    )
    for note in report.notes:
        print(f"Obs: {note}")
    return 0


def _engine_name(engine: str) -> str:
    return "NautilusTrader" if engine == "nautilus" else "Vektoriserad"


def _check_engines(args: argparse.Namespace) -> int:
    """Kör en sparad körning i den andra motorn och jämför. Ger 1 om skillnaden är för stor."""
    settings = get_settings()
    policy = validation_policy(settings)
    with _registry(settings) as registry:
        run = registry.get(args.id)
        print(f"Jämför {run.id} ({run.strategy}) i båda motorerna …", flush=True)
        check = check_engines(registry, run, open_lake(settings), policy, capital=args.capital)
    a, b = check.base, check.other
    width = 22
    print(f"{'':<{width}} {_engine_name(a.engine):>15} {_engine_name(b.engine):>15}")
    for label, key in (
        ("Total avkastning", "total_return"),
        ("CAGR", "cagr"),
        ("Sharpe", "sharpe"),
        ("Kostnader", "costs_per_year"),
    ):
        left = getattr(a, key) if key != "costs_per_year" else a.costs
        right = getattr(b, key) if key != "costs_per_year" else b.costs
        fmt = "total_return" if key in ("total_return", "cagr", "costs_per_year") else key
        print(f"{label:<{width}} {format_value(fmt, left):>15} {format_value(fmt, right):>15}")
    print(f"{'Omsättning':<{width}} {a.turnover:>15.2f} {b.turnover:>15.2f}")
    corr = "-" if check.correlation is None else f"{check.correlation:.5f}"
    print(f"Korrelation per dag: {corr}. Största skillnad i kapitalkurvan: "
          f"{check.max_equity_difference * 100:.3f} %.")  # fmt: skip
    if check.capital:
        capital = f"{check.capital:,.0f}".replace(",", " ")
        print(f"NautilusTrader {check.nautilus_version}, startkapital {capital} USD.")
    for warning in check.warnings:
        print(f"Obs: {warning}")
    if check.ok:
        print("Inom gränserna (config/validation.toml): motorerna ger samma bild.")
        return 0
    print("Varning: motorerna skiljer sig mer än gränserna tillåter:")
    for problem in check.problems:
        print(f"  - {problem}")
    print("Vanliga orsaker:")
    for cause in check.causes:
        print(f"  - {cause}")
    return 1


def _holdout(args: argparse.Namespace) -> int:
    """Visar testperioden och vilka tittar som har gjorts på den."""
    policy = validation_policy(get_settings())
    if policy.holdout_start is None:
        print("Ingen testperiod är satt (config/validation.toml, [holdout] start).")
    else:
        print(
            f"Testperioden börjar {policy.holdout_start}. Utveckling och svep slutar "
            f"{policy.last_development_day}."
        )
    with _registry() as registry:
        looks = registry.holdout_looks(args.strategy)
    if not looks:
        who = f" för {args.strategy}" if args.strategy else ""
        print(f"Inga tittar{who} än.")
        return 0
    counts: dict[str, int] = {}
    for look in looks:
        counts[look.strategy] = counts.get(look.strategy, 0) + 1
    print(f"{'Tid':<16} {'Strategi':<15} {'Körning':<24} {'Kod':<12} Parametrar")
    for look in looks:
        params = ", ".join(f"{k}={v}" for k, v in look.params.items())
        print(
            f"{_local(look.created_at):<16} {look.strategy:<15} {look.run_id:<24} "
            f"{look.code_hash[:12]:<12} {params}"
        )
    for strategy, n in sorted(counts.items()):
        if n > 1:
            print(
                f"Varning: {strategy} har tittat på testperioden {n} gånger. "
                "Den är inte längre ett oberoende test för strategin."
            )
    return 0


def _reproduce(args: argparse.Namespace) -> int:
    """Kör om en körning och jämför resultatet byte för byte."""
    settings = get_settings()
    with _registry(settings) as registry:
        spec = spec_from_run(registry.get(args.id))
        report = registry.reproduce(args.id, load_data(spec, open_lake(settings)))
        print(report.format())
        return 0 if report.identical else 1


def _grid_from_args(args: argparse.Namespace) -> dict[str, list[ParamValue]]:
    """Rutnätet från --grid, med --param som fasta värden."""
    strategy = get_strategy(args.strategy)
    if not args.grid:
        msg = "ange minst en parameter att svepa, till exempel --grid top_n=3,5,8"
        raise SweepError(msg)
    grid = parse_grid(args.grid, strategy)
    fixed = parse_params(args.param)
    overlap = sorted(set(fixed) & set(grid))
    if overlap:
        msg = f"{', '.join(overlap)} anges både som --param och --grid"
        raise SweepError(msg)
    for name, value in fixed.items():
        grid[name] = [strategy.resolve_params({name: value})[name]]
    return grid


def _sweep(args: argparse.Namespace) -> int:
    """Kör ett parametersvep och sparar det."""
    settings = get_settings()
    strategy = get_strategy(args.strategy)
    grid = _grid_from_args(args)
    spec = _spec_from_args(args)
    lake = open_lake(settings)
    with _registry(settings) as registry:
        data = load_data(spec, lake)
        count = 1
        for values in grid.values():
            count *= len(set(values))
        print(f"Svep: {count} varianter av {strategy.name} på {data.snapshot} …", flush=True)
        result = run_sweep(
            strategy.name,
            grid,
            data,
            config=spec.config,
            benchmark=spec.benchmark,
            workers=args.workers,
            start=spec.trading_start,
        )
        sweep = registry.record_sweep(
            result, universe=spec.universe, start=spec.start, end=spec.end
        )
        print(f"Klart på {result.seconds:.1f} s med {result.workers} processer. Svep {sweep.id}.")
        if result.failed:
            print(f"{result.failed} varianter misslyckades (se kolumnen error).")
        best = result.best(args.by, args.top)
        names = [c for c in best.columns if c.startswith("p_")]
        header = "  ".join(f"{n.removeprefix('p_'):>10}" for n in names)
        print(f"{header}  {'Sharpe':>7} {'CAGR':>9} {'Max DD':>9} {'Oms/år':>7}")
        for _, row in best.iterrows():
            cells = "  ".join(f"{row[n]!s:>10}" for n in names)
            print(
                f"{cells}  {format_value('sharpe', row['sharpe']):>7} "
                f"{format_value('cagr', row['cagr']):>9} "
                f"{format_value('max_drawdown', row['max_drawdown']):>9} "
                f"{format_value('turnover_per_year', row['turnover_per_year']):>7}"
            )
        for warning in result.warnings:
            print(f"Varning: {warning}")
        return 0


def _params_text(params: dict[str, Any], grid: dict[str, Any]) -> str:
    """Bara parametrarna som varierar i rutnätet, så att tabellen blir läsbar."""
    varying = [k for k, v in grid.items() if len(v) > 1] or list(params)
    return " ".join(f"{k}={params[k]}" for k in varying if k in params)


def _print_walkforward(wf: WalkForward) -> None:
    kind = "växande" if wf.anchored else "rullande"
    print(
        f"Walk-forward {wf.id}: {wf.strategy} på {wf.snapshot}, {kind} fönster, "
        f"{wf.train_months} mån träning och {wf.test_months} mån test, val på {wf.select_by}"
    )
    print(
        f"{'#':>2}  {'Träning':<23}  {'Test':<23}  {'Vald variant':<28} "
        f"{'Sharpe in':>9} {'Sharpe ut':>9} {'Avk ut':>8}"
    )
    for w in wf.windows:
        test = w["test"]
        print(
            f"{w['index'] + 1:>2}  {w['train_start']} - {w['train_end']}  "
            f"{w['test_start']} - {w['test_end']}  "
            f"{_params_text(w['params'], wf.grid)[:28]:<28} "
            f"{format_value('sharpe', w['train']['sharpe']):>9} "
            f"{format_value('sharpe', test.get('sharpe')):>9} "
            f"{format_value('total_return', test.get('total_return')):>8}"
        )
    print()
    print("Utanför urvalet (testperioderna ihopsatta):")
    for line in format_metrics(wf.metrics):
        print(line)
    eff = "-" if wf.efficiency is None else f"{wf.efficiency:.2f}"
    train = format_value("sharpe", wf.train_sharpe_mean)
    print(f"Sharpe i träningen, snitt: {train}. Effektivitet (ut / in): {eff}.")
    print(f"Olika valda varianter: {wf.distinct_params} av {len(wf.windows)} fönster.")
    for warning in wf.warnings:
        print(f"Varning: {warning}")


def _wf_run(args: argparse.Namespace) -> int:
    """Kör en walk-forward-analys och sparar den."""
    settings = get_settings()
    grid = _grid_from_args(args)
    wf_settings = WalkForwardConfig(
        train_months=args.train_months,
        test_months=args.test_months,
        anchored=args.anchored,
        select_by=args.by,
    )
    spec = _spec_from_args(args)  # slutar före testperioden (#71)
    lake = open_lake(settings)
    with _registry(settings) as registry:
        data = load_data(spec, lake)
        count = len(expand_grid(grid))
        print(f"Walk-forward: {count} varianter per fönster, {data.snapshot} …", flush=True)
        result = run_walkforward(
            spec.strategy,
            grid,
            data,
            wf_settings,
            config=spec.config,
            benchmark=spec.benchmark,
            start=spec.start,
            end=spec.end,
            workers=args.workers,
        )
        record = registry.record_walkforward(
            result, universe=spec.universe, start=spec.start, end=spec.end
        )
        print(f"Klart på {result.seconds:.1f} s.")
        _print_walkforward(record)
        print(f"Visa igen: qt bt wf show {record.id}")
    return 0


def _wf_list(args: argparse.Namespace) -> int:
    """Listar sparade walk-forward-analyser."""
    with _registry() as registry:
        found = registry.list_walkforwards(strategy=args.strategy, limit=args.limit)
    if not found:
        print("Inga walk-forward-analyser än. Kör till exempel: qt bt wf run momentum --grid ...")
        return 0
    print(f"{'Id':<24} {'Tid':<16} {'Strategi':<15} {'Fönster':>7} {'Sharpe ut':>9} {'Effekt':>7}")
    for wf in found:
        eff = "-" if wf.efficiency is None else f"{wf.efficiency:.2f}"
        print(
            f"{wf.id:<24} {_local(wf.created_at):<16} {wf.strategy:<15} {len(wf.windows):>7} "
            f"{format_value('sharpe', wf.metrics.get('sharpe')):>9} {eff:>7}"
        )
    return 0


def _wf_show(args: argparse.Namespace) -> int:
    with _registry() as registry:
        _print_walkforward(registry.get_walkforward(args.id))
    return 0


def _wf_reproduce(args: argparse.Namespace) -> int:
    """Kör om en walk-forward och jämför kurvan byte för byte."""
    settings = get_settings()
    with _registry(settings) as registry:
        same, message = reproduce_walkforward(registry, args.id, open_lake(settings))
    print(message)
    return 0 if same else 1


def _lookahead(args: argparse.Namespace) -> int:
    """Kontrollerar att strategin inte tittar framåt, på riktig data."""
    settings = get_settings()
    spec = _spec_from_args(args, holdout_rules=False)  # visar inga resultat, bara besluten
    data = load_data(spec, open_lake(settings))
    report = check_no_lookahead(get_strategy(spec.strategy), data, spec.params, cuts=args.cuts)
    print(report.format())
    return 0 if report.ok else 1


def _add_spec_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("strategy", help="strategins namn (se qt bt strategies)")
    p.add_argument(
        "--param", action="append", default=[], metavar="NAMN=VÄRDE", help="parameter, kan upprepas"
    )
    p.add_argument("--universe", default="us_semiconductors")
    p.add_argument("--snapshot", help="datasjöns version (standard: senaste godkända)")
    p.add_argument("--start", type=date.fromisoformat, help="första dag, ÅÅÅÅ-MM-DD")
    p.add_argument("--end", type=date.fromisoformat, help="sista dag, ÅÅÅÅ-MM-DD")
    p.add_argument(
        "--delay", type=int, default=1, help="handelsdagar mellan signal och handel (minst 1)"
    )
    p.add_argument("--commission-bps", type=float, default=1.0, help="courtage i baspunkter")
    p.add_argument("--slippage-bps", type=float, default=5.0, help="slippage i baspunkter")
    p.add_argument("--max-gross", type=float, default=1.0, help="högsta summa av absoluta vikter")
    p.add_argument("--allow-short", action="store_true", help="tillåt negativa vikter")
    p.add_argument("--benchmark", default="SMH", help="referens för beta och alfa")
    p.add_argument("--no-benchmark", action="store_true", help="räkna inte mot någon referens")


def _add_wf_parser(bsub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """`qt bt wf run|list|show|reproduce`."""
    wf = bsub.add_parser("wf", help="walk-forward: välj i träningen, pröva på data utanför")
    wsub = wf.add_subparsers(dest="wf_action", required=True)
    wrun = wsub.add_parser("run", help="kör en walk-forward-analys och spara den")
    _add_spec_arguments(wrun)
    wrun.add_argument(
        "--grid", action="append", default=[], metavar="NAMN=VÄRDEN", help="som i qt bt sweep"
    )
    wrun.add_argument("--train-months", type=int, default=36, help="träningens längd (månader)")
    wrun.add_argument("--test-months", type=int, default=12, help="testets längd (månader)")
    wrun.add_argument(
        "--anchored", action="store_true", help="växande träning från start i stället för rullande"
    )
    wrun.add_argument(
        "--by", default="sharpe", choices=SELECT_BY, help="nyckeltal att välja variant på"
    )
    wrun.add_argument("--workers", type=int, help="antal processer (standard: alla kärnor)")
    wrun.set_defaults(func=_wf_run)
    wlist = wsub.add_parser("list", help="lista sparade walk-forward-analyser")
    wlist.add_argument("--strategy")
    wlist.add_argument("--limit", type=int, default=20)
    wlist.set_defaults(func=_wf_list)
    wshow = wsub.add_parser("show", help="visa en walk-forward-analys")
    wshow.add_argument("id")
    wshow.set_defaults(func=_wf_show)
    wrep = wsub.add_parser("reproduce", help="kör om och jämför byte för byte")
    wrep.add_argument("id")
    wrep.set_defaults(func=_wf_reproduce)


def add_bt_parser(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Lägger till `qt bt` med underkommandon."""
    bt = sub.add_parser("bt", help="backtester, svep och körregistret")
    bsub = bt.add_subparsers(dest="action", required=True)

    bsub.add_parser("strategies", help="lista strategier och parametrar").set_defaults(
        func=_strategies
    )

    run = bsub.add_parser("run", help="kör en backtest och spara den")
    _add_spec_arguments(run)
    run.add_argument(
        "--engine",
        choices=ENGINES,
        default="vectorized",
        help="motor: den vektoriserade (standard) eller NautilusTrader med hela aktier",
    )
    run.add_argument(
        "--capital", type=float, help="startkapital i USD för NautilusTrader (standard 1 000 000)"
    )
    run.add_argument(
        "--holdout",
        action="store_true",
        help="ta med den avskilda testperioden (registreras som en titt)",
    )
    run.set_defaults(func=_run)

    chk = bsub.add_parser("check-engines", help="jämför en körning med den andra motorn")
    chk.add_argument("id")
    chk.add_argument(
        "--capital", type=float, help="startkapital i USD för NautilusTrader (standard 1 000 000)"
    )
    chk.set_defaults(func=_check_engines)

    hold = bsub.add_parser("holdout", help="testperioden och tittarna på den")
    hold.add_argument("strategy", nargs="?", help="bara en strategi")
    hold.set_defaults(func=_holdout)

    lst = bsub.add_parser("list", help="lista sparade körningar")
    lst.add_argument("--strategy")
    lst.add_argument("--limit", type=int, default=20)
    lst.set_defaults(func=_list)

    show = bsub.add_parser("show", help="visa en körning")
    show.add_argument("id")
    show.set_defaults(func=_show)

    report = bsub.add_parser("report", help="resultatrapport: månader, drawdowns och bidrag")
    report.add_argument("id")
    report.add_argument("--json", action="store_true", help="hela rapporten som JSON")
    report.add_argument("--top", type=int, default=10, help="antal tickers med störst bidrag")
    report.set_defaults(func=_report)

    rep = bsub.add_parser("reproduce", help="kör om en körning och jämför byte för byte")
    rep.add_argument("id")
    rep.set_defaults(func=_reproduce)

    sweep = bsub.add_parser("sweep", help="parametersvep, parallellt")
    _add_spec_arguments(sweep)
    sweep.add_argument(
        "--grid",
        action="append",
        default=[],
        metavar="NAMN=VÄRDEN",
        help="till exempel top_n=3,5,8 eller lookback=60:252:21",
    )
    sweep.add_argument("--workers", type=int, help="antal processer (standard: alla kärnor)")
    sweep.add_argument("--top", type=int, default=10, help="antal varianter att visa")
    sweep.add_argument("--by", default="sharpe", help="nyckeltal att sortera på")
    sweep.set_defaults(func=_sweep)

    _add_wf_parser(bsub)

    look = bsub.add_parser("lookahead", help="kontrollera att strategin inte tittar framåt")
    _add_spec_arguments(look)
    look.add_argument("--cuts", type=int, default=8, help="antal brytdagar")
    look.set_defaults(func=_lookahead)
